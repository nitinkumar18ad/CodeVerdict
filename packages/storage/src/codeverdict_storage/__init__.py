"""Local development service connections."""

import os
from pathlib import Path

import httpx
from dotenv import load_dotenv
from sqlalchemy import URL, create_engine, text

if os.getenv("PYTHON_DOTENV_DISABLED") != "1":
    load_dotenv(Path.cwd() / ".env")
engine = create_engine(
    URL.create(
        "postgresql+psycopg",
        username=os.getenv("POSTGRES_USER", "codeverdict"),
        password=os.getenv("POSTGRES_PASSWORD"),
        host=os.getenv("POSTGRES_HOST", "127.0.0.1"),
        port=int(os.getenv("POSTGRES_PORT", "55432")),
        database=os.getenv("POSTGRES_DB", "codeverdict"),
    ),
    connect_args={"connect_timeout": 3, "options": "-c statement_timeout=3000"},
    pool_timeout=3,
    pool_pre_ping=True,
)
COLLECTION = os.getenv("QDRANT_COLLECTION", "codeverdict_code_v1")
if not COLLECTION.replace("_", "").isalnum():
    raise ValueError("Invalid collection name")


def database_ready() -> bool:
    with engine.connect() as conn:
        return conn.scalar(text("SELECT version_num FROM alembic_version")) == "0005"


def vector_ready(*, initialize: bool = False) -> bool:
    port = int(os.getenv("QDRANT_PORT", "56333"))
    url = f"http://{os.getenv('QDRANT_HOST', '127.0.0.1')}:{port}/collections/{COLLECTION}"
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
