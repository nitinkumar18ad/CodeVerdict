import hashlib
import os
import runpy
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from codeverdict_api import auth, main, web, worker
from codeverdict_mcp.session import Session
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.pool import StaticPool

BASE = "/api/v1"
SHA = "a" * 40
SOURCE = b"import os\n"


def fixture_db(path=None):
    db = (
        create_engine("sqlite:///" + path)
        if path
        else create_engine(
            "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
        )
    )

    @event.listens_for(db, "connect")
    def foreign(conn, _):
        conn.execute("PRAGMA foreign_keys=ON")

    with db.begin() as conn:
        conn.execute(text("CREATE TABLE users(id TEXT PRIMARY KEY,github_id BIGINT UNIQUE)"))
        for name in ("0003_web", "0004_integrations", "0005_operations"):
            for sql in runpy.run_path(f"packages/storage/migrations/versions/{name}.py")["DDL"]:
                conn.execute(text(sql))
    return db


def load(url, sha, on_source):
    on_source("app.py", SOURCE)
    return dict(
        sha=sha,
        github_id=123,
        languages={"python": 1},
        frameworks=[],
        files=[dict(path="app.py", language="python", sha256=hashlib.sha256(SOURCE).hexdigest())],
    )


def scanner(ext, data):
    return dict(ruff=[["F401", 1, 1, None]], radon=[], gitleaks=[])


def sign(client, number):
    resp = client.get(BASE + "/auth/github", follow_redirects=False)
    query = parse_qs(urlsplit(resp.headers["location"]).query)
    assert query["code_challenge_method"] == ["S256"]
    callback = BASE + "/auth/github/callback"
    assert client.get(callback + "?code=evil&state=bad").status_code == 403
    result = client.get(
        callback, params={"code": str(number), "state": query["state"][0]}, follow_redirects=False
    )
    assert result.status_code == 303 and "HttpOnly" in result.headers["set-cookie"]
    token = client.get(BASE + "/auth/session").json()["csrf"]
    client.headers.update({"origin": auth.ORIGIN, "x-csrf-token": token})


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
def test_two_owners(live, monkeypatch):
    db = auth.engine if live else fixture_db()
    for mod in (web, worker, auth):
        monkeypatch.setattr(mod, "engine", db)
    monkeypatch.setenv("GITHUB_CLIENT_ID", "test")
    monkeypatch.setenv("GITHUB_CLIENT_SECRET", "test")
    monkeypatch.setattr(auth, "identity", lambda code, verifier: (int(code), "test-user"))
    monkeypatch.setattr(web, "resolve", lambda url, ref: (123, "owner/demo", "main", SHA))
    a = TestClient(main.app)
    b = TestClient(main.app)
    repos = BASE + "/repositories"
    assert a.get(repos).status_code == 401
    sign(a, uuid4().int % 10**15)
    sign(b, uuid4().int % 10**15)
    settings = BASE + "/settings"
    defaults = a.get(settings).json()["weights"]
    custom = dict(defaults, security=25, reliability=15)
    assert a.put(settings, json=custom).status_code == 200
    assert a.get(settings).json()["weights"] == custom
    assert b.get(settings).json()["weights"] == defaults
    assert a.put(settings, json=defaults).status_code == 200
    body = {"url": "https://github.com/owner/demo"}
    assert a.post(repos, json=body, headers={"origin": "https://bad.example"}).status_code == 403
    row = a.post(repos, json=body)
    assert row.status_code == 201, row.text
    repo = row.json()
    assert a.post(repos, json=body).status_code == 200
    assert b.get(repos).json()["items"] == []
    path = repos + "/" + repo["repository_id"]
    snapshot = {"snapshot_id": repo["snapshot_id"]}
    assert b.delete(path).status_code == 404
    assert b.get(path + "/runs").status_code == 404

    def start(key, client=a):
        return client.post(path + "/runs", headers={"Idempotency-Key": key}, json=snapshot)

    assert start("a", b).status_code == 404
    run = start("a").json()["run_id"]
    assert start("a").json()["run_id"] == run
    status = BASE + "/runs/" + run
    assert b.get(status).status_code == 404
    assert b.post(status + "/cancel").status_code == 404
    assert a.get(status + "/report").status_code == 409
    assert worker.work(load, scanner)
    assert a.get(status).json()["state"] == "completed"
    assert a.get(status + "/report").json()["quality"]["gate"] == "pass"

    def mcp_snapshot(*args, **kwargs):
        return dict(load(*args, **kwargs), repository="owner/demo")

    session = Session("owner/demo", loader=mcp_snapshot, runner=scanner)
    try:
        handle = session.resolve(body["url"], SHA).handle
        result = session.start(handle).future.result(timeout=10)
        quality = a.get(status + "/report").json()["quality"]
        quality.pop("rules")
        assert quality == result["quality"]
        assert a.get(status + "/findings").json()["items"] == result["findings"]
    finally:
        session.close()
    assert a.get(repos).json()["items"][0]["latest"]["score"] is not None
    assert a.get(status + "/findings?severity=high").json()["total"] == 0
    issue = a.get(status + "/findings?q=unused").json()["items"][0]
    detail = status + "/findings/" + issue["id"]
    assert a.get(detail).json()["evidence"]["excerpt"] == "[REDACTED]"
    for route in [detail, status + "/report", status + "/findings"]:
        assert b.get(route).status_code == 404
    assert a.post(status + "/cancel").status_code == 409
    cancelled = BASE + "/runs/" + start("b").json()["run_id"]
    assert a.post(cancelled + "/cancel").status_code == 202
    assert a.get(cancelled).json()["state"] == "cancelled"
    partial = BASE + "/runs/" + start("c").json()["run_id"]
    assert worker.work(load, lambda *_: {})
    assert a.get(partial).json()["state"] == "partial"
    assert a.get(partial + "/report").json()["quality"]["gate"] == "indeterminate"
    active = BASE + "/runs/" + start("d").json()["run_id"]

    def interrupt(*args):
        a.post(active + "/cancel")
        return scanner(*args)

    assert worker.work(load, interrupt)
    assert a.get(active).json()["state"] == "cancelled"
    assert a.delete(path).status_code == 202
    assert a.get(status).status_code == 404
    assert a.post(BASE + "/auth/logout").status_code == 204
    assert a.get(repos).status_code == 401
