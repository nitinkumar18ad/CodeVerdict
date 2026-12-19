"""Back up the local Compose database or restore into fresh names only."""

import argparse
import hashlib
import os
import re
import subprocess
from itertools import batched
from pathlib import Path

import httpx
from codeverdict_storage import engine
from sqlalchemy import create_engine, text

COMMAND = ["docker", "compose", "exec", "-T", "postgres"]


def run(*args, **kwargs):
    subprocess.run([*COMMAND, *args], check=True, **kwargs)


def checksum(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def backup(path):
    if path.suffix != ".dump":
        raise ValueError("Use a new .dump filename")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as out:
        run(
            "pg_dump",
            "-U",
            engine.url.username,
            "-Fc",
            "--no-owner",
            "--no-acl",
            "--exclude-table-data=public.web_sessions",
            "--exclude-table-data=public.web_workers",
            "-d",
            engine.url.database,
            stdout=out,
        )
    with path.with_suffix(".sha256").open("x") as out:
        out.write(checksum(path) + "\n")


def rebuild(db, collection):
    port = int(os.getenv("QDRANT_PORT", "56333"))
    url = f"http://127.0.0.1:{port}/collections/{collection}"
    count = 0
    with httpx.Client(timeout=30, trust_env=False) as client, db.connect() as conn:
        # Creating the collection fails if a previous restore already used this name.
        client.put(url, json={"vectors": {"size": 384, "distance": "Cosine"}}).raise_for_status()
        rows = conn.execution_options(stream_results=True).execute(
            text("SELECT id,scope,path,first_line,embedding FROM search_chunks")
        )
        for batch in batched(rows, 64, strict=False):
            points = [
                dict(
                    id=str(row.id),
                    vector=row.embedding,
                    payload=dict(scope=row.scope, path=row.path, line=row.first_line),
                )
                for row in batch
            ]
            client.put(url + "/points?wait=true", json={"points": points}).raise_for_status()
            count += len(points)
        result = client.post(url + "/points/count", json={"exact": True}).raise_for_status().json()
        if result["result"]["count"] != count:
            raise RuntimeError("Vector count mismatch")
    return count


def restore(path, target):
    if not re.fullmatch("restore_[a-z0-9_]{1,40}", target):
        raise ValueError("Use a fresh restore_ name")
    if checksum(path) != path.with_suffix(".sha256").read_text().strip():
        raise ValueError("Backup checksum mismatch")
    run("createdb", "-U", engine.url.username, target)
    with path.open("rb") as stream:
        run(
            "pg_restore",
            "-U",
            engine.url.username,
            "--no-owner",
            "--no-acl",
            "--single-transaction",
            "--exit-on-error",
            "-d",
            target,
            stdin=stream,
        )
    restored = create_engine(engine.url.set(database=target))
    try:
        with restored.begin() as db:
            if db.scalar(text("SELECT version_num FROM alembic_version")) != "0005":
                raise RuntimeError("Restore with the matching release version")
            db.execute(text("DELETE FROM web_sessions"))
            db.execute(text("UPDATE web_pulls SET approval=NULL,expires=NULL,active=0"))
            db.execute(
                text("""UPDATE web_runs SET state='cancelled',stage='Restored',
                lease=NULL WHERE state IN ('queued','running')""")
            )
        print("Restored", target, "vectors", rebuild(restored, target))
    finally:
        restored.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("backup").add_argument("archive", type=Path)
    load = commands.add_parser("restore")
    load.add_argument("archive", type=Path)
    load.add_argument("target")
    args = parser.parse_args()
    if args.command == "backup":
        backup(args.archive)
    else:
        restore(args.archive, args.target)
