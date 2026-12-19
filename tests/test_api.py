import os

import pytest
from codeverdict_api import main
from fastapi.testclient import TestClient

client = TestClient(main.app)


def test_health():
    assert client.get("/api/v1/health").json()["status"] == "ok"


def test_unavailable(monkeypatch, caplog):
    def fail():
        raise RuntimeError("private-detail")

    monkeypatch.setattr(main, "database_ready", fail)
    monkeypatch.setattr(main, "vector_ready", lambda: True)
    response = client.get("/api/v1/ready")
    assert response.status_code == 503
    assert response.json() == {"engine": True, "postgres": False, "qdrant": True}
    assert "private-detail" not in response.text + caplog.text


@pytest.mark.skipif(os.getenv("LIVE_TESTS") != "1", reason="Requires migrated local services")
def test_live():
    response = client.get("/api/v1/ready")
    assert response.status_code == 200
    assert response.json() == {"engine": True, "postgres": True, "qdrant": True}
