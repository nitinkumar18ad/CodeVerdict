import json
from pathlib import Path

import pytest
from codeverdict.github import QuotaExceeded
from codeverdict.parsing import parse
from codeverdict.static import analyze
from test_static import snapshot
from test_web import BASE, SHA, TestClient, auth, fixture_db, load, main, scanner, sign, web, worker

SOURCE = b"""
const avg = (rows: number[]) => rows.length > 0 ? sum(rows) / rows.length : 0.0;
const temp = avg(input);
const score = temp * 0.5;
const label = score < 0.4 ? "Low" : "High";
"""


def logic_report(source):
    files = {"source.ts": source}
    snap = snapshot(files)
    snap["files"][0].update(parse("source.ts", source))
    return analyze(snap, files, lambda *_: dict(eslint=[], gitleaks=[]))


def test_empty_average_is_suspected_only():
    result = logic_report(SOURCE)
    (finding,) = result["findings"]
    assert (finding["start_line"], finding["end_line"]) == (2, 5)
    assert finding["status"] == "suspected"
    assert result["quality"]["categories"]["reliability"]["penalty_points"] == 0


@pytest.mark.parametrize(
    "source",
    [
        SOURCE.replace(b"0.0", b"null"),
        SOURCE.replace(b"score <", b"unrelated <"),
        b"/*" + SOURCE + b"*/",
        SOURCE.replace(b'"Low"', b'"Unknown"'),
        SOURCE.replace(b"const label", b"}\nfunction other(){const label").join(
            [b"function f(){", b"}"]
        ),
    ],
)
def test_no_unrelated_hints(source):
    assert not logic_report(source)["findings"]


@pytest.fixture
def dashboard(monkeypatch, tmp_path):
    db = fixture_db()
    for mod in (web, worker, auth):
        monkeypatch.setattr(mod, "engine", db)
    monkeypatch.setenv("GITHUB_CLIENT_ID", "test")
    monkeypatch.setenv("GITHUB_CLIENT_SECRET", "test")
    monkeypatch.delenv("CODEVERDICT_RELEASE", raising=False)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(auth, "identity", lambda code, v: (int(code), "testing"))
    monkeypatch.setattr(web, "resolve", lambda *_: (123, "owner/demo", "main", SHA))
    client = TestClient(main.app)
    sign(client, 77)
    repo = client.post(BASE + "/repositories", json={"url": "https://github.com/owner/demo"}).json()

    def start(mode="static", consent=False):
        return client.post(
            BASE + "/repositories/" + repo["repository_id"] + "/runs",
            headers={"Idempotency-Key": "review"},
            json={
                "snapshot_id": repo["snapshot_id"],
                "mode": mode,
                **({"external_consent": True} if consent else {}),
            },
        )

    return client, start


def test_static_only(dashboard, monkeypatch):
    client, start = dashboard
    assert start("hybrid").status_code == 403
    assert start("static", True).status_code == 422
    assert start().status_code == 202
    assert worker.work(load, scanner)


def test_quota_message_and_progress(dashboard, monkeypatch):
    client, start = dashboard

    def denied(*args, **kwargs):
        raise QuotaExceeded("GitHub rate limit reached. Retry after reset.")

    monkeypatch.setattr(web, "resolve", denied)
    assert (
        client.post(
            BASE + "/repositories", json={"url": "https://github.com/owner/demo"}
        ).status_code
        == 429
    )
    run = BASE + "/runs/" + start("static", False).json()["run_id"]

    def fail(url, sha, on_source):
        on_source("first", b"ok")
        denied()

    worker.work(fail, scanner)
    status = client.get(run).json()
    assert status["completed"] == 1 and status["state"] == "failed"
    assert "rate limit" in status["error"]


def test_repository_picker(dashboard, monkeypatch):
    client, _ = dashboard
    path = BASE + "/github/repositories"
    assert TestClient(main.app).get(path).status_code == 401
    assert client.get(path + "?page=0").status_code == 422

    def respond(client, url, limit):
        assert url.startswith("https://api.github.com/users/testing/repos?")
        assert "per_page=100" in url
        item = dict(name="project", owner={"id": 77}, default_branch="main", private=False)
        if url.endswith("&page=1"):
            return json.dumps([dict(item, name=f"repo{i}") for i in range(100)]).encode()
        assert url.endswith("&page=2")
        return json.dumps([item, dict(item, private=True), dict(item, owner={"id": 88})]).encode()

    monkeypatch.setattr(web, "download", respond)
    data = client.get(path).json()
    assert len(data["items"]) == 100 and data["more"]
    assert client.get(path + "?page=2").json() == {
        "items": [dict(name="project", default_branch="main", homepage=None)],
        "more": False,
    }

    def denied(*args):
        raise QuotaExceeded("Rate limit")

    monkeypatch.setattr(web, "download", denied)
    assert client.get(path).status_code == 429


@pytest.mark.parametrize("has_small_file", [True, False])
def test_size_limited_review_returns_a_report(dashboard, has_small_file):
    client, start = dashboard
    run = BASE + "/runs/" + start("static", False).json()["run_id"]

    def limited(url, sha, on_source):
        snapshot = (
            load(url, sha, on_source)
            if has_small_file
            else dict(sha=sha, github_id=123, languages={}, frameworks=[], files=[])
        )
        snapshot["files"].append(dict(path="big.ts", exclusion="oversized"))
        return snapshot

    assert worker.work(limited, scanner)
    result = client.get(run).json()
    assert (result["state"], result["error"]) == ("partial", None)
    report = client.get(run + "/report").json()
    assert report["size_limits"]["oversized"] == 1
    assert (report["quality"]["overall"] is not None) == has_small_file
    assert report["quality"]["gate"] == "indeterminate"
    assert len(report["files"]) == int(has_small_file)
