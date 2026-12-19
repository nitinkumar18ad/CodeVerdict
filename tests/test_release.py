"""The release workflow uses only a disposable Compose stack."""

import os
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from codeverdict_api import web, worker
from codeverdict_storage import engine
from fastapi import HTTPException, Response
from sqlalchemy import text
from test_web import SHA, load, scanner

from scripts.configure import configure
from scripts.recovery import backup, restore


def test_configure_keeps_existing_credentials(tmp_path):
    env = tmp_path / ".env"
    env.write_text("POSTGRES_PASSWORD=existing\nGITHUB_CLIENT_ID=existing\n")
    configure(env, env)
    before = env.read_bytes()
    configure(env, env)
    assert b"POSTGRES_PASSWORD=existing" in before
    assert b"APP_DB_PASSWORD=" in before
    assert env.read_bytes() == before


def test_recovery_rejects_overwrite_and_damage(tmp_path, monkeypatch):
    def capture(*args, stdout):
        stdout.write(b"fixture")

    monkeypatch.setattr("scripts.recovery.run", capture)
    archive = tmp_path / "test.dump"
    backup(archive)
    with pytest.raises(FileExistsError):
        backup(archive)
    with pytest.raises(ValueError, match="fresh"):
        restore(archive, "codeverdict")
    archive.write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="checksum"):
        restore(archive, "restore_drill")


@pytest.mark.skipif(os.getenv("RELEASE_DRILL") != "1", reason="Disposable release stack only")
def test_queue_limits(monkeypatch):
    assert engine.url.database == "codeverdict"
    owners = [uuid4().int % 10**15 for _ in range(24)]
    with engine.begin() as db:
        assert (
            db.scalar(text("SELECT count(*) FROM web_runs WHERE state IN ('queued','running')"))
            == 0
        )
        db.execute(
            text("INSERT INTO users(github_id) VALUES (:owner)"),
            [{"owner": owner} for owner in owners],
        )
    monkeypatch.setattr(web, "resolve", lambda *_: (123, "owner/demo", "main", SHA))
    repos = [
        web.create(web.ImportBody(url="https://github.com/owner/demo"), {"owner": o}, Response())
        for o in owners
    ]

    def submit(i, key):
        repo = repos[i]
        try:
            return web.start(
                repo["repository_id"],
                web.RunBody(snapshot_id=repo["snapshot_id"]),
                {"owner": owners[i]},
                key,
            )["run_id"]
        except HTTPException as exc:
            return exc.status_code

    with ThreadPoolExecutor(max_workers=8) as pool:
        repeats = list(pool.map(lambda _: submit(0, "same"), range(16)))
        assert len(set(repeats)) == 1 and isinstance(repeats[0], str)
        assert submit(0, "other") == 409
        lost = worker.claim()
        assert lost["id"] == repeats[0]
        with engine.begin() as db:
            db.execute(text("UPDATE web_runs SET lease=0 WHERE id=:id"), dict(id=lost["id"]))
        new = worker.claim()
        assert new["id"] == lost["id"] and new["generation"] == lost["generation"] + 1
        with pytest.raises(worker.Stopped):
            worker.update(lost, "stale", state="completed")
        worker.update(new, "interrupted", state="cancelled")
        for i in range(1, 10):
            uid = submit(0, str(i))
            web.cancel(uid, {"owner": owners[0]})
        assert submit(0, "excess") == 429
        ids = list(pool.map(lambda i: submit(i, "load"), range(1, len(owners))))
    assert len(set(ids)) == 23 and all(isinstance(uid, str) for uid in ids)
    start = time.monotonic()

    def drain(_):
        count = 0
        while worker.work(load, scanner):
            count += 1
        return count

    with ThreadPoolExecutor(max_workers=4) as pool:
        counts = list(pool.map(drain, range(4)))
    elapsed = time.monotonic() - start
    assert sum(counts) == len(ids)
    with engine.begin() as db:
        rows = db.execute(
            text("SELECT state,generation,report FROM web_runs WHERE id=ANY(:ids)"), dict(ids=ids)
        ).all()
        assert len(rows) == len(ids)
        assert all(s == "completed" and g == 1 and report for s, g, report in rows)
    print("Queue drill", len(ids), "completed with four consumers in", round(elapsed, 3), "seconds")
