import time

import pytest
from codeverdict.static import scanner_environment
from codeverdict_api import main, operations, worker
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import text
from test_web import BASE, fixture_db

from scripts.worker import environment


@pytest.mark.parametrize(
    "host",
    [
        "http://example.com",
        "https://user@example.com",
        "https://localhost",
        "https://127.0.0.1",
        "https://example.com/path",
        "https://example.com:443",
        "https://example.com?user",
        "https://example.com#x",
        "https://-example.com",
    ],
)
def test_strict_origin(host):
    assert operations.validate_origin("https://demo.vercel.app") == "demo.vercel.app"
    with pytest.raises(ValueError):
        operations.validate_origin(host)


def test_gate_and_readiness(monkeypatch):
    db = fixture_db()
    monkeypatch.setattr(main, "engine", db)
    monkeypatch.setattr(worker, "engine", db)
    monkeypatch.setattr(main, "database_ready", lambda: True)
    monkeypatch.setattr(main, "vector_ready", lambda: True)
    monkeypatch.setattr(operations, "PUBLIC", True)
    monkeypatch.setattr(main, "proxy_token", "a" * 64)
    monkeypatch.setattr(main, "limits", operations.AddressLimits())
    client = TestClient(main.app)
    assert client.get(BASE + "/auth/session").status_code == 403
    client.headers.update({"X-CodeVerdict-Proxy": "a" * 64})
    assert client.get(BASE + "/auth/session").status_code == 200
    assert client.get(BASE + "/ready").status_code == 503
    worker.announce(False)
    assert client.get(BASE + "/ready").status_code == 503
    worker.announce(True)
    assert client.get(BASE + "/ready").json()["worker"]
    with db.begin() as conn:
        conn.execute(
            text("UPDATE web_workers SET seen=:seen"), dict(seen=int(time.time()) - operations.TTL)
        )
    assert client.get(BASE + "/ready").status_code == 503


def test_public_queue_and_history():
    db = fixture_db()
    with db.begin() as conn:

        def request():
            operations.admit(conn, 1, "review", public=True)

        with pytest.raises(HTTPException) as error:
            request()
        assert error.value.status_code == 503
        conn.execute(
            text("INSERT INTO web_workers VALUES('primary',:now,1)"), dict(now=int(time.time()))
        )
        for _ in range(10):
            request()
        conn.execute(text("DELETE FROM web_runs"))
        with pytest.raises(HTTPException) as error:
            request()
        assert error.value.status_code == 429
        conn.execute(text("UPDATE web_usage SET created=0"))
        request()


def test_worker_secrets(monkeypatch):
    config = dict(
        APP_DB_PASSWORD="runtime",
        POSTGRES_PASSWORD="admin",
        GITHUB_CLIENT_ID="client",
        GITHUB_CLIENT_SECRET="secret",
        CODEVERDICT_PROXY_TOKEN="token",
    )
    assert "GITHUB_CLIENT_SECRET" not in environment(config, False)
    actual = environment(config, True)
    assert actual["POSTGRES_PASSWORD"] == "runtime"
    assert actual["GITHUB_CLIENT_SECRET"] == "secret"
    assert "CODEVERDICT_PROXY_TOKEN" not in actual
    for key, value in actual.items():
        monkeypatch.setenv(key, value)
    assert not set(config).intersection(scanner_environment())


def test_throttle_and_origin_token(monkeypatch):
    counter = operations.AddressLimits()
    monkeypatch.setattr(operations.time, "monotonic", lambda: 0)
    for _ in range(20):
        assert counter.allow("first", BASE + "/auth/github")
    assert not counter.allow("first", BASE + "/auth/github")
    assert counter.allow("second", BASE + "/auth/github")
    monkeypatch.setattr(operations.time, "monotonic", lambda: 61)
    assert counter.allow("first", BASE + "/auth/github")
    operations.validate_token("b" * 64)
    with pytest.raises(ValueError):
        operations.validate_token("short")
