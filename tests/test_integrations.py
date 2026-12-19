import hmac
import json
import os
from uuid import uuid4

import httpx
import jwt
import pytest
from codeverdict.retrieval import prepare
from codeverdict_api import github_app as app
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlalchemy import text
from test_retrieval import entry
from test_web import BASE, SHA, auth, fixture_db, load, main, scanner, sign, web, worker


def test_incremental():
    def build(data, previous=()):
        count = []

        def scan(_, content):
            count.append(content)
            return {"gitleaks": []}

        snap = {"files": [entry(p, b) for p, b in data.items()]}
        return prepare(snap, data, len, scan, previous=previous), count

    before = {
        "app.py": b"from helper import f\nf()",
        "helper.py": b"def f(): pass",
        "modify.py": b"x=1",
    }
    (base, _), _ = build(before)
    after = {"app.py": before["app.py"], "other.py": before["helper.py"], "modify.py": b"x=2"}
    previous = [{k: v for k, v in c.items() if k != "representation"} for c in base]
    delta, scanned = build(after, previous)
    assert delta == build(after)[0]
    assert len(scanned) == 2 and before["app.py"] not in scanned
    assert base[0]["imports"] == ["helper.py"] and not delta[0][0]["imports"]
    assert build(after, [dict(c, screen="obsolete") for c in previous])[1] == list(after.values())


@pytest.mark.parametrize(
    "live",
    [
        False,
        pytest.param(
            True,
            marks=pytest.mark.skipif(
                os.getenv("WEB_DB_TESTS") != "1", reason="Requires PostgreSQL"
            ),
        ),
    ],
)
def test_integrations(monkeypatch, live, tmp_path):
    db = auth.engine if live else fixture_db()
    owner = uuid4().int % 10**15
    gid = uuid4().int % 10**15
    for mod in (web, worker, auth):
        monkeypatch.setattr(mod, "engine", db)
    for k, v in dict(
        GITHUB_CLIENT_ID="test",
        GITHUB_CLIENT_SECRET="test",
        CODEVERDICT_OPERATOR_ID=owner,
        CODEVERDICT_REPOSITORY_ID=gid,
        CODEVERDICT_INSTALLATION_ID=99,
        CODEVERDICT_WEBHOOK_SECRET="fixture",
        CODEVERDICT_APP_ID=5,
        CODEVERDICT_APP_KEY_PATH="fixture",
        CODEVERDICT_ALLOW_COMMENTS="false",
    ).items():
        monkeypatch.setenv(k, str(v))
    monkeypatch.setattr(auth, "identity", lambda code, verifier: (int(code), "demo"))
    monkeypatch.setattr(web, "resolve", lambda url, ref: (gid, "owner/demo", "main", SHA))
    client, other = TestClient(main.app), TestClient(main.app)
    sign(client, owner)
    sign(other, owner + 1)
    settings = BASE + "/settings"
    defaults = client.get(settings).json()["weights"]
    assert (
        client.put(settings, json=dict(defaults, rules={"minimum_score": 101})).status_code == 422
    )
    config = dict(minimum_coverage=95, minimum_score=100, block_severity="low")
    assert client.put(settings, json=dict(defaults, rules=config)).status_code == 200
    assert other.get(settings).json()["rules"]["minimum_score"] == 0
    repos = BASE + "/repositories"
    row = client.post(repos, json={"url": "https://github.com/owner/demo"}).json()
    path = repos + "/" + row["repository_id"]
    run = client.post(
        path + "/runs",
        headers={"Idempotency-Key": "test"},
        json={"snapshot_id": row["snapshot_id"]},
    ).json()["run_id"]
    assert client.put(settings, json=dict(defaults, rules={})).status_code == 200

    def source(*a, **kw):
        return dict(load(*a, **kw), github_id=gid)

    assert worker.work(source, scanner)
    url = BASE + "/runs/" + run
    quality = client.get(url + "/report").json()["quality"]
    assert quality["gate"] == "fail" and quality["rules"] == config
    assert set(quality["reasons"]) == {"minimum_score", "minimum_coverage", "blocked_severity"}
    question = {"question": "unused import"}
    assert other.post(url + "/chat", json=question).status_code == 404
    cite = client.post(url + "/chat", json=question).json()["citations"][0]
    assert cite["path"] == "app.py" and cite["sha"] == SHA and cite["start"] == 1
    assert not client.post(url + "/chat", json={"question": "unrelated"}).json()["citations"]

    repo = dict(id=gid, full_name="owner/demo", private=False)
    pull = dict(
        state="open",
        head=dict(sha=SHA, repo=repo),
        base=dict(repo=repo),
        updated_at="2026-12-17T12:00:00Z",
    )
    event = dict(
        action="opened", repository=repo, pull_request=pull, installation={"id": 99}, number=7
    )
    delivery = str(uuid4())

    def send(d=delivery, secret=b"fixture"):
        raw = json.dumps(event).encode()
        return client.post(
            BASE + "/github/events",
            content=raw,
            headers={
                "X-GitHub-Delivery": d,
                "X-GitHub-Event": "pull_request",
                "X-Hub-Signature-256": "sha256=" + hmac.digest(secret, raw, "sha256").hex(),
            },
        )

    assert send(secret=b"wrong").status_code == 403
    assert send().json()["status"] == "recorded"
    assert send().json()["status"] == send(str(uuid4())).json()["status"] == "duplicate"
    assert not other.get(BASE + "/pulls").json()["items"]
    assert client.get(BASE + "/pulls").json()["items"][0]["number"] == 7
    endpoint = url + "/pulls/7/"
    assert client.post(endpoint + "preview").status_code == 403
    monkeypatch.setenv("CODEVERDICT_ALLOW_COMMENTS", "true")
    assert other.post(endpoint + "preview").status_code == 404

    def preview():
        return client.post(endpoint + "preview").json()

    def publish(draft, confirm=True):
        return client.post(endpoint + "publish", json=dict(token=draft["token"], confirm=confirm))

    sent = []

    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    keyfile = tmp_path / "fixture.pem"
    keyfile.write_bytes(
        private.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    monkeypatch.setenv("CODEVERDICT_APP_KEY_PATH", str(keyfile))
    real_connect = app.connect

    def connect(client, row):
        def respond(req):
            if req.url.path == "/app/installations/99/access_tokens":
                token = req.headers["Authorization"].split()[1]
                assert jwt.decode(token, private.public_key(), algorithms=["RS256"])["iss"] == "5"
                assert json.loads(req.content) == dict(
                    repository_ids=[gid], permissions={"pull_requests": "write"}
                )
                return httpx.Response(201, json={"token": "fixture"})
            assert req.headers["authorization"] == "Bearer fixture"
            if req.method == "GET":
                return httpx.Response(200, json=pull)
            sent.append(json.loads(req.content))
            return httpx.Response(201)

        monkeypatch.setattr(client, "_transport", httpx.MockTransport(respond))
        real_connect(client, row)

    monkeypatch.setattr(app, "connect", connect)
    draft = preview()
    assert publish(draft, False).status_code == 403
    with db.begin() as conn:
        conn.execute(
            text("UPDATE web_pulls SET expires=0 WHERE repo=:r"), {"r": row["repository_id"]}
        )
    assert publish(draft).status_code == 409
    draft = preview()
    pull["head"]["sha"] = "b" * 40
    assert publish(draft).status_code == 409
    pull["head"]["sha"] = SHA
    assert publish(draft).status_code == 409 and sent == []
    draft = preview()
    assert publish(draft).status_code == 200
    assert publish(draft).status_code == 409
    assert sent == [dict(commit_id=SHA, event="COMMENT", body=draft["body"])]
    assert client.post(endpoint + "preview").status_code == 409
    event["action"] = "closed"
    assert send(str(uuid4())).json()["status"] == "recorded"
    assert not client.get(BASE + "/pulls").json()["items"]
    assert client.delete(path).status_code == 202
