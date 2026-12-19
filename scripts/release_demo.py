"""CI-only demo through the release web proxy with a short-lived fixture session."""

import os
import secrets
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

import httpx
from codeverdict_api.auth import COOKIE, digest
from codeverdict_storage import engine
from sqlalchemy import create_engine, text

from scripts.recovery import backup, restore

URL = "http://127.0.0.1:3000"
SHA = "621e4974ca25ce531773def586ba3ed8e736b3fc"


CRISIS = "215d6d9cbef6d0de34bf908915549334d7b295ca"


def demonstrate(repo_name, revision):
    owner = uuid4().int % 10**15
    token = secrets.token_urlsafe(40)
    with engine.begin() as db:
        db.execute(text("INSERT INTO users(github_id) VALUES (:o)"), dict(o=owner))
        db.execute(
            text("INSERT INTO web_sessions VALUES (:d,:o,'demo',:t)"),
            dict(o=owner, d=digest(token), t=int(time.time()) + 1100),
        )
        assert not db.scalar(text("SELECT rolsuper FROM pg_roles WHERE rolname='codeverdict_app'"))
        assert not db.scalar(
            text("SELECT has_table_privilege('codeverdict_app','search_chunks','SELECT')")
        )
    with httpx.Client(base_url=URL, timeout=40, trust_env=False) as client:
        page = client.get("/").raise_for_status()
        assert "Know what to fix" in page.text and page.headers["x-frame-options"] == "DENY"
        assert client.get("/api/v1/repositories").status_code == 401
        assert client.get("/api/v1/ready").raise_for_status().json() == {
            "engine": True,
            "postgres": True,
            "qdrant": True,
        }
        client.cookies.set(COOKIE, token)
        session = client.get("/api/v1/auth/session").raise_for_status().json()
        assert session["login"] == "demo"
        client.headers.update({"Origin": URL, "X-CSRF-Token": session["csrf"]})
        repo = (
            client.post(
                "/api/v1/repositories",
                json={"url": "https://github.com/" + repo_name, "ref": revision},
            )
            .raise_for_status()
            .json()
        )
        assert repo["sha"] == revision
        run = client.post(
            "/api/v1/repositories/" + repo["repository_id"] + "/runs",
            headers={"Idempotency-Key": "pilot"},
            json={"snapshot_id": repo["snapshot_id"]},
        )
        uid = run.raise_for_status().json()["run_id"]
        path = "/api/v1/runs/" + uid
        process = subprocess.Popen([sys.executable, "scripts/worker.py"])
        try:
            for _ in range(900):
                status = client.get(path).raise_for_status().json()
                if status["state"] not in ("running", "queued"):
                    break
                assert process.poll() is None
                time.sleep(1)
            assert status["state"] == "completed", status["state"]
            result = client.get(path + "/report").raise_for_status().json()
            assert result["sha"] == revision and result["files"]
            assert result["quality"]["policy"] == "v2"
            if revision == CRISIS:
                scores = {k: v["score"] for k, v in result["quality"]["categories"].items()}
                assert len(scores) == 8 and all(
                    isinstance(v, (float, int)) for v in scores.values()
                )
                assert len(result["files"]) >= 100
                print("Crisis-Scope", len(result["files"]), "files", scores)
            else:
                assert result["languages"]["python"] > 0
            print("Live review completed", revision, result["counts"], result["quality"]["gate"])
        finally:
            process.terminate()
            process.wait(timeout=10)
    return uid


def drill(uid):
    archive = Path("backups/ci.dump")
    with engine.begin() as db:
        report = db.scalar(text("SELECT report FROM web_runs WHERE id=:id"), dict(id=uid))
        assert report
        point = str(uuid4())
        db.execute(
            text("""INSERT INTO search_chunks
        (id,owner_key,scope,cache_key,path,first_line,metadata,terms,embedding)
        VALUES (:id,'demo','demo','demo','demo.py',1,'{}',to_tsvector('demo'),:v)"""),
            dict(id=point, v=[1.0] + [0.0] * 383),
        )
        db.execute(
            text("""INSERT INTO web_pulls(repo,number,sha,installation,active,stamp,approval)
            SELECT s.repo,1,s.sha,1,1,'1','pending' FROM web_snapshots s JOIN web_runs w
            ON s.id=w.snapshot WHERE w.id=:uid"""),
            dict(uid=uid),
        )
        db.execute(text("INSERT INTO posted_reviews VALUES ('restore-sentinel')"))
    backup(archive)
    restore(archive, "restore_ci")
    restored = create_engine(engine.url.set(database="restore_ci"))
    with restored.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM web_sessions")) == 0
        assert db.scalar(text("SELECT count(*) FROM web_pulls WHERE approval IS NOT NULL")) == 0
        assert db.scalar(text("SELECT count(*) FROM web_pulls WHERE active=0")) > 0
        assert db.scalar(text("SELECT report FROM web_runs WHERE id=:id"), dict(id=uid)) == report
        assert db.scalar(text("SELECT 1 FROM posted_reviews WHERE fingerprint='restore-sentinel'"))
    restored.dispose()
    port = os.getenv("QDRANT_PORT", "56333")
    url = f"http://127.0.0.1:{port}/collections/restore_ci/points/query"
    result = httpx.post(
        url,
        trust_env=False,
        json={
            "query": [1.0] + [0.0] * 383,
            "filter": {"must": [{"key": "scope", "match": {"value": "demo"}}]},
        },
    )
    assert result.raise_for_status().json()["result"]["points"][0]["id"] == point
    print("Recovery verified: exact report, replay record, revoked sessions and vector search")


if __name__ == "__main__":
    if os.getenv("RELEASE_DRILL") != "1" or os.getenv("GITHUB_ACTIONS") != "true":
        raise SystemExit("This fixture is only for the disposable Actions database")
    sample = demonstrate("pypa/sampleproject", SHA)
    demonstrate("nitinkumar18ad/Crisis-Scope", CRISIS)
    drill(sample)
