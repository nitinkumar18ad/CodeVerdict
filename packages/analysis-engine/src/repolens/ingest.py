"""Bounded read-only GitHub ingestion for public repositories."""

import hashlib
import json
import re
import tomllib
from collections import Counter
from pathlib import PurePosixPath
from urllib.parse import quote

import httpx

from repolens import source_language
from repolens.parsing import parse

MAX_FILE = 256 * 1024
MAX_TOTAL = 10 * 1024 * 1024
MAX_FILES = 500
SKIP = {".git", ".venv", "node_modules", "vendor", "dist", "build", ".next", "__pycache__"}
MANIFESTS = {"package.json", "requirements.txt", "pyproject.toml"}
CONFIG = {"tsconfig.json", "jsconfig.json", "dockerfile", "setup.cfg", "ruff.toml",
          "package-lock.json", "yarn.lock", "uv.lock", "pnpm-lock.yaml"}
FRAMEWORKS = {"react", "next", "vue", "express", "fastapi", "django", "flask", "svelte",
              "@angular/core", "@nestjs/core"}


class ImportFailure(ValueError):
    """Safe, user-facing import failure."""


def validate(url: str, ref: str | None) -> str:
    match = re.fullmatch(r"https://github\.com/([a-zA-Z0-9-]{1,39})/([\w.-]{1,104})/?",
                         url, re.ASCII)
    if not match or match[2].removesuffix(".git") in {"", ".", ".."}:
        raise ImportFailure("Expected https://github.com/owner/repository")
    if ref is not None and (
        not re.fullmatch(r"[\w.-]+(?:/[\w.-]+)*", ref, re.ASCII)
        or ".." in ref or "." in ref.split("/") or len(ref) > 255
    ):
        raise ImportFailure("Invalid branch or commit")
    return match[1] + "/" + match[2].removesuffix(".git")


def request(client, path, *, raw=False):
    headers = {"Accept": "application/vnd.github.raw+json" if raw else "application/json"}
    with client.stream("GET", "https://api.github.com/repos/" + path, headers=headers,
                       follow_redirects=False) as response:
        if response.status_code in {403, 429}:
            raise ImportFailure("GitHub denied access or rate limit reached. Retry later.")
        if response.status_code != 200:
            raise ImportFailure(f"GitHub returned HTTP {response.status_code}")
        limit = MAX_FILE if raw else 12 * 1024 * 1024
        data = bytearray()
        for chunk in response.iter_bytes(65536):
            if len(data) + len(chunk) > limit:
                raise ImportFailure("GitHub response too large")
            data.extend(chunk)
        return bytes(data) if raw else json.loads(data)


def digest(value):
    if not re.fullmatch("[0-9a-f]{40}", value):
        raise ImportFailure("Invalid Git object ID")
    return value


def classify(item):
    path = item["path"]
    parts = path.split("/")
    if any(p in {"", ".", ".."} for p in parts) or re.search(r"[\\:\x00-\x1f]", path):
        raise ImportFailure("Unsafe repository path")
    name = parts[-1].lower()
    if item["mode"] not in {"100644", "100755"} or item["type"] != "blob":
        return "link or submodule"
    if SKIP.intersection(parts[:-1]) or name.endswith((".min.js", ".generated.ts")):
        return "generated or vendored"
    if not source_language(path) and name not in MANIFESTS:
        return "configuration" if name in CONFIG else "unsupported"
    if item["size"] > MAX_FILE:
        return "oversized"
    return None


def dependencies(name, text):
    if name == "package.json":
        data = json.loads(text)
        groups = ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies")
        names = [key for group in groups for key in data.get(group, {}).keys()]
    else:
        lines = text.splitlines()
        if name == "pyproject.toml":
            data = tomllib.loads(text)
            lines = data.get("project", {}).get("dependencies", [])
            lines += list(data.get("tool", {}).get("poetry", {}).get("dependencies", {}))
        names = [m[0] for line in lines if (m := re.match(r"[\w.-]+", line.strip()))]
    return sorted({n.lower() for n in names if re.fullmatch(r"@?[\w.-]+(?:/[\w.-]+)?", n)})


def ingest(url: str, ref: str | None = None, *, transport=None, on_source=None) -> dict:
    repo = validate(url, ref)
    with httpx.Client(timeout=15, trust_env=False, transport=transport) as client:
        meta = request(client, repo)
        if meta["private"] or meta.get("visibility", "public") != "public":
            raise ImportFailure("Only public repositories are supported")
        revision = ref or meta["default_branch"]
        validate(url, revision)
        commit = request(client, repo + "/commits/" + quote(revision, safe=""))
        sha = digest(commit["sha"])
        if re.fullmatch("[0-9a-fA-F]{40}", revision) and sha != revision.lower():
            raise ImportFailure("Commit does not match requested SHA")
        tree = digest(commit["commit"]["tree"]["sha"])
        inventory = request(client, f"{repo}/git/trees/{tree}?recursive=1")
        if inventory["truncated"] or inventory["sha"] != tree:
            raise ImportFailure("Incomplete or mismatched repository tree")
        files, selected = [], {}
        for item in inventory["tree"]:
            if item["type"] == "tree":
                continue
            reason = classify(item)
            entry = {"path": item["path"], "sha": digest(item["sha"]),
                     "size": item.get("size"), "exclusion": reason}
            files.append(entry)
            if not reason:
                selected.setdefault(entry["sha"], []).append(entry)
        eligible = [f for f in files if not f["exclusion"]]
        if len(eligible) > MAX_FILES or sum(f["size"] for f in eligible) > MAX_TOTAL:
            raise ImportFailure("Repository exceeds file count or byte budget")
        languages = Counter()
        packages = set()
        for oid, entries in selected.items():
            data = request(client, f"{repo}/git/blobs/{oid}", raw=True)
            header = f"blob {len(data)}\0".encode()
            if hashlib.sha1(header + data, usedforsecurity=False).hexdigest() != oid:
                raise ImportFailure("Git blob verification failed")
            for entry in entries:
                if entry["size"] != len(data):
                    raise ImportFailure("Git blob size mismatch")
                try:
                    text = data.decode("utf-8")
                except UnicodeDecodeError:
                    entry["exclusion"] = "non-UTF-8"
                    continue
                if "\0" in text:
                    entry["exclusion"] = "binary"
                    continue
                entry["sha256"] = hashlib.sha256(data).hexdigest()
                entry["lines"] = len(text.splitlines())
                path = entry["path"]
                if on_source is not None:
                    on_source(path, data)
                if source_language(path):
                    entry.update(parse(path, data))
                    languages[entry["language"]] += 1
                else:
                    try:
                        entry["dependencies"] = dependencies(PurePosixPath(path).name.lower(), text)
                        packages.update(entry["dependencies"])
                    except (ValueError, TypeError, AttributeError, RecursionError):
                        entry["exclusion"] = "invalid manifest"
        return {"repository": meta["full_name"], "github_id": meta["id"], "ref": revision,
                "sha": sha, "tree": tree, "languages": dict(languages),
                "frameworks": sorted(packages & FRAMEWORKS), "dependencies": sorted(packages),
                "files": files}
