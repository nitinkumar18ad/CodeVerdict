"""Local development service connections."""

import os
from pathlib import Path

import httpx
from dotenv import load_dotenv
from sqlalchemy import URL, create_engine, text

load_dotenv(Path.cwd() / ".env")
engine = create_engine(
    URL.create(
        "postgresql+psycopg",
        username="repolens",
        password=os.getenv("POSTGRES_PASSWORD"),
        host="127.0.0.1",
        port=int(os.getenv("POSTGRES_PORT", "55432")),
        database="repolens",
    ),
    connect_args={"connect_timeout": 3, "options": "-c statement_timeout=3000"},
    pool_timeout=3,
    pool_pre_ping=True,
)
COLLECTION = "repolens_code_v1"


def database_ready() -> bool:
    with engine.connect() as conn:
        return conn.scalar(text("SELECT version_num FROM alembic_version")) == "0001"


def vector_ready(*, initialize: bool = False) -> bool:
    port = int(os.getenv("QDRANT_PORT", "56333"))
    url = f"http://127.0.0.1:{port}/collections/{COLLECTION}"
    expected = {"size": 384, "distance": "Cosine"}
    with httpx.Client(timeout=3, trust_env=False) as client:
        response = client.get(url)
        if initialize and response.status_code == 404:
            created = client.put(url, json={"vectors": expected})
            if created.status_code != 409:
                created.raise_for_status()
            response = client.get(url)
        response.raise_for_status()
        actual = response.json()["result"]["config"]["params"]["vectors"]
        return all(actual.get(key) == value for key, value in expected.items())
