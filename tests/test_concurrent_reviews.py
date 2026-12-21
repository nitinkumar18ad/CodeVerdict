"""Exercise the real API and PostgreSQL with synthetic GitHub identities in a test DB."""

import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from codeverdict_api import auth, main, operations, web, worker
from fastapi.testclient import TestClient
from sqlalchemy import text
from test_web import BASE, SHA, sign


@pytest.mark.skipif(os.getenv("WEB_DB_TESTS") != "1", reason="Requires idle test PostgreSQL")
def test_simultaneous_review_requests(monkeypatch):
    monkeypatch.setenv("GITHUB_CLIENT_ID", "fixture")
    monkeypatch.setenv("GITHUB_CLIENT_SECRET", "fixture")
    monkeypatch.setattr(operations, "PUBLIC", True)
    monkeypatch.setattr(operations, "HOBBY", True)
    monkeypatch.setattr(main, "limits", operations.AddressLimits())
    monkeypatch.setattr(main, "proxy_token", "test-only")
    monkeypatch.setattr(auth, "identity", lambda code, verifier: (int(code), "test-user"))
    monkeypatch.setattr(web, "resolve", lambda *_: (123, "owner/demo", "main", SHA))
    owners = [uuid4().int % 10**15 for _ in range(12)]
    barrier = Barrier(len(owners), timeout=20)
    repos = BASE + "/repositories"
    worker.announce(True)

    def exercise(owner):
        with TestClient(main.app) as client:
            client.headers.update(
                {"x-codeverdict-proxy": "test-only", "x-codeverdict-client": str(owner)}
            )
            sign(client, owner)
            reply = client.post(repos, json={"url": "https://github.com/owner/demo"})
            assert reply.status_code == 201
            repo = reply.json()
            path = repos + "/" + repo["repository_id"] + "/runs"
            headers = {"Idempotency-Key": "same-key-across-accounts"}
            body = {"snapshot_id": repo["snapshot_id"]}
            barrier.wait()
            response = client.post(path, json=body, headers=headers)
            items = client.get(repos).json()["items"]
            assert [row["repository_id"] for row in items] == [repo["repository_id"]]
            if response.status_code == 429:
                assert response.headers["retry-after"] == "60"
                assert items[0]["latest"] is None
                return None
            assert response.status_code == 202
            uid = response.json()["run_id"]
            assert client.post(path, json=body, headers=headers).json()["run_id"] == uid
            return uid

    try:
        with ThreadPoolExecutor(max_workers=len(owners)) as pool:
            results = list(pool.map(exercise, owners))
        accepted = [uid for uid in results if uid]
        assert len(accepted) == len(set(accepted)) == operations.HOBBY_QUEUE_CAP
    finally:
        with auth.engine.begin() as db:
            for table in ("web_repos", "web_sessions", "web_usage"):
                db.execute(text(f"DELETE FROM {table} WHERE owner = ANY(:ids)"), {"ids": owners})
            db.execute(text("DELETE FROM users WHERE github_id = ANY(:ids)"), {"ids": owners})
