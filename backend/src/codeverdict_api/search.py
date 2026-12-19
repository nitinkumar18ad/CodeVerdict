"""Single-profile CLI for indexing and searching immutable public snapshots."""

import argparse
import json
import re
import subprocess

import httpx
from codeverdict.embedding import VERSION, Encoder, setup
from codeverdict.ingest import ingest, validate
from codeverdict.retrieval import fuse, prepare, words
from codeverdict_storage.search import Index
from sqlalchemy.exc import SQLAlchemyError


def search(index, encoder, query, mode="hybrid", budget=1200, limit=8):
    if mode not in {"hybrid", "semantic", "lexical"} or not 1 <= limit <= 8:
        raise ValueError("Invalid search mode or limit")
    query = words(query.strip())
    if not query or len(query) > 2048 or encoder.count(query) > 256:
        raise ValueError("Invalid query")
    vector = None if mode == "lexical" else encoder.encode([query])[0]
    lexical, dense = index.candidates(None if mode == "semantic" else query, vector)
    order = fuse(lexical, dense)
    rows = index.read(order)
    selected, seen = [], set()

    def add(key, row, reason):
        nonlocal budget
        if key in seen or len(selected) >= limit:
            return
        size = encoder.count(row["excerpt"])
        if size <= budget:
            budget -= size
            seen.add(key)
            selected.append(dict(row, reason=reason, tokens=size))

    for key in order:
        if key not in rows:
            continue
        row = rows[key]
        add(key, row, mode)
        if len(selected) >= limit:
            break
        if mode == "hybrid" and key in seen and len(selected) <= 3:
            for path in row["imports"][:2]:
                dep = index.dependency(path)
                if dep and dep[0] not in seen:
                    add(dep[0], dep[1], "import")
                    break
    return selected


def main():
    parser = argparse.ArgumentParser(description="Local snapshot retrieval")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("setup")
    build = commands.add_parser("index")
    build.add_argument("url")
    build.add_argument("--ref")
    build.add_argument("--base", help="Reuse screened chunks from this indexed commit SHA")
    lookup = commands.add_parser("search")
    remove = commands.add_parser("purge")
    for cmd in (lookup, remove):
        cmd.add_argument("url")
        cmd.add_argument("sha")
    lookup.add_argument("query")
    lookup.add_argument("--mode", choices=["lexical", "semantic", "hybrid"], default="hybrid")
    args = parser.parse_args()
    try:
        if args.command == "setup":
            setup()
            return
        repo = validate(args.url, None)
        if args.command == "index":
            encoder = Encoder()
            sources = {}
            snap = ingest(args.url, args.ref, on_source=sources.__setitem__)
            previous = ()
            if args.base:
                if not re.fullmatch("[a-f0-9]{40}", args.base):
                    parser.error("Use the full base SHA")
                previous = Index("local", repo, args.base, VERSION).previous()
            chunks, skipped = prepare(snap, sources, encoder.count, previous=previous)
            idx = Index("local", repo, snap["sha"], VERSION)
            output = dict(idx.replace(chunks, encoder), sha=snap["sha"], skipped=skipped)
            prior = {(c["path"], c.get("sha256"), c.get("screen")) for c in previous}
            output["reused_files"] = len(
                {c["path"] for c in chunks if (c["path"], c["sha256"], c["screen"]) in prior}
            )
        else:
            if not re.fullmatch("[a-f0-9]{40}", args.sha):
                parser.error("Use the full snapshot SHA")
            idx = Index("local", repo, args.sha, VERSION)
            if args.command == "purge":
                idx.purge()
                output = {"purged": args.sha}
            else:
                results = search(idx, Encoder(), args.query, args.mode)
                output = {"repository": repo, "sha": args.sha, "results": results}
        print(json.dumps(output, indent=2))
    except (
        ValueError,
        KeyError,
        OSError,
        SQLAlchemyError,
        httpx.HTTPError,
        subprocess.SubprocessError,
    ) as exc:
        parser.exit(1, f"{type(exc).__name__}: check model, source, Docker and services.\n")
