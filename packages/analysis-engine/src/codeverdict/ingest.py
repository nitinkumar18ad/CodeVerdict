"""Bounded read-only GitHub ingestion for public repositories."""

import hashlib
import json
import re
import tomllib
from collections import Counter, deque
from pathlib import PurePosixPath
from urllib.parse import quote

import httpx

from codeverdict import github, source_language
from codeverdict.formats import text_format
from codeverdict.github import ImportFailure, download
from codeverdict.parsing import parse

MAX_FILE = 256 * 1024
MAX_TOTAL = 10 * 1024 * 1024
MAX_FILES = 500
MAX_METADATA = 12 * 1024 * 1024
MAX_TREE_REQUESTS = 24
SKIP = {".git", ".venv", "node_modules", "vendor", "dist", "build", ".next", "__pycache__"}
MANIFESTS = {"package.json", "requirements.txt", "pyproject.toml"}
FRAMEWORKS = {"react", "next", "vue", "express", "fastapi", "django", "flask", "svelte",
              "@angular/core", "@nestjs/core"}


def validate(url: str, ref: str | None) -> str:
    match = re.fullmatch(r"https://github\.com/([a-zA-Z0-9-]{1,39})/([\w.-]{1,104})/?",
                         url, re.ASCII)
    if not match or match[2].removesuffix(".git") in {"", ".", ".."}:
        raise ImportFailure("Use the GitHub source URL, e.g. https://github.com/owner/repository.")
    if ref is not None and (
        not re.fullmatch(r"[\w.-]+(?:/[\w.-]+)*", ref, re.ASCII)
        or ".." in ref or "." in ref.split("/") or len(ref) > 255
    ):
        raise ImportFailure("Invalid branch or commit")
    return match[1] + "/" + match[2].removesuffix(".git")


def request(client, path, *, raw=False):
    accept = "application/vnd.github.raw+json" if raw else "application/json"
    data = download(client, "https://api.github.com/repos/" + path,
                    MAX_FILE if raw else MAX_METADATA, accept=accept)
    if raw:
        return data
    try:
        return json.loads(data)
    except ValueError as exc:
        raise ImportFailure("Malformed GitHub response. Retry the review.") from exc


def digest(value):
    if not re.fullmatch("[0-9a-f]{40}", value):
        raise ImportFailure("Invalid Git object ID")
    return value


def validate_path(path):
    parts = path.split("/")
    if any(p in {"", ".", ".."} for p in parts) or re.search(r"[\\:\x00-\x1f]", path):
        raise ImportFailure("Unsafe repository path")
    return parts


def classify(item):
    parts = validate_path(item["path"])
    path = item["path"]
    name = parts[-1].lower()
    if item["mode"] not in {"100644", "100755"} or item["type"] != "blob":
        return "link or submodule"
    if SKIP.intersection(parts[:-1]) or name.endswith((".min.js", ".generated.ts")):
        return "generated or vendored"
    if name == ".gitkeep":
        return "directory placeholder"
    if not source_language(path) and not text_format(path):
        if name.endswith((".png", ".jpg", ".jpeg", ".webp", ".gif", ".glb", ".mp4")):
            return "binary asset"
        return "unsupported"
    if type(item["size"]) is not int or item["size"] < 0:
        raise ImportFailure("Invalid Git blob size")
    if item["size"] > MAX_FILE:
        return "oversized"
    return None


def inventory(client, repo, tree):
    """Use only complete, SHA-matched listings. Bound fallback work on huge trees."""
    base = f"{repo}/git/trees/"
    try:
        data = request(client, base + tree + "?recursive=1")
    except github.DownloadLimit:
        pass
    else:
        if data["sha"] != tree:
            raise ImportFailure("Mismatched repository tree")
        if not data["truncated"]:
            return data["tree"], False

    # A truncated recursive listing can end in the middle of a directory.
    # Start over at the pinned root, preferring application code to asset trees.
    pending = deque([("", tree)])
    items = []
    remaining = MAX_METADATA
    omitted = False
    for _ in range(MAX_TREE_REQUESTS):
        if not pending or remaining <= 0:
            break
        prefix, oid = pending.popleft()
        try:
            raw = download(client, "https://api.github.com/repos/" + base + oid, remaining)
        except github.DownloadLimit:
            omitted = True
            break
        remaining -= len(raw)
        try:
            directory = json.loads(raw)
        except ValueError as exc:
            raise ImportFailure("Malformed GitHub tree. Retry the review.") from exc
        if directory["sha"] != oid:
            raise ImportFailure("Mismatched repository tree")
        if directory["truncated"]:
            omitted = True
            continue
        for item in directory["tree"]:
            name = item["path"]
            if len(validate_path(name)) != 1:
                raise ImportFailure("Invalid Git directory entry")
            path = prefix + name
            if item["type"] != "tree":
                items.append({**item, "path": path})
            elif name not in SKIP:
                child = (path + "/", digest(item["sha"]))
                if name in {"src", "app", "lib", "backend", "frontend", "packages"}:
                    pending.appendleft(child)
                else:
                    pending.append(child)
    return items, omitted or bool(pending)


def select_files(files):
    """Prefer small whole source files when the whole project cannot fit."""
    candidates = [item for item in files if not item["exclusion"]]
    if MAX_FILES <= 0 or MAX_TOTAL <= 0:
        raise ImportFailure("Review limits must be positive")
    if len(candidates) <= MAX_FILES and sum(f["size"] for f in candidates) <= MAX_TOTAL:
        return candidates

    def priority(item):
        # Keep empty files and manifests from crowding out actual code.
        path = item["path"]
        return (not item["size"], not source_language(path), item["size"], path)

    selected = []
    remaining = MAX_TOTAL
    for item in sorted(candidates, key=priority):
        if len(selected) >= MAX_FILES:
            item["exclusion"] = "review file limit"
        elif item["size"] > remaining:
            item["exclusion"] = "review byte limit"
        else:
            selected.append(item)
            remaining -= item["size"]
    return selected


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
        if meta["full_name"].lower() != repo.lower():
            raise ImportFailure("Repository name changed. Import its current GitHub URL.")
        revision = ref or meta["default_branch"]
        validate(url, revision)
        commit = request(client, repo + "/commits/" + quote(revision, safe="") + "?per_page=1")
        sha = digest(commit["sha"])
        if re.fullmatch("[0-9a-fA-F]{40}", revision) and sha != revision.lower():
            raise ImportFailure("Commit does not match requested SHA")
        tree = digest(commit["commit"]["tree"]["sha"])
        entries, incomplete_tree = inventory(client, repo, tree)
        files = []
        for item in entries:
            if item["type"] == "tree":
                continue
            reason = classify(item)
            entry = {"path": item["path"], "sha": digest(item["sha"]),
                     "size": item.get("size"), "exclusion": reason}
            files.append(entry)
        eligible = select_files(files)
        selected = {}
        for entry in eligible:
            selected.setdefault(entry["sha"], []).append(entry)
        languages = Counter()
        packages = set()
        # Avoid downloading models, media and dependencies just to discard them.
        # The tree estimate excludes tar headers and expanded LFS objects, so handle
        # an unexpectedly large archive too. Integrity failures must still abort.
        small = len(selected) <= 8
        archive = None
        if (not small and not incomplete_tree
                and sum(f["size"] or 0 for f in files) <= github.MAX_DOWNLOAD):
            try:
                archive = github.archive_blobs(client, repo, sha, eligible)
            except github.DownloadLimit:
                pass
        for oid, entries in selected.items():
            if small:
                data = request(client, f"{repo}/git/blobs/{oid}", raw=True)
            elif archive is not None:
                data = archive[oid]
            else:
                path = quote(entries[0]["path"], safe="/")
                data = download(client, f"https://raw.githubusercontent.com/{repo}/{sha}/{path}",
                                MAX_FILE, accept="application/octet-stream")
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
                    entry["format"] = text_format(path)
                    if PurePosixPath(path).name.lower() not in MANIFESTS:
                        continue
                    try:
                        entry["dependencies"] = dependencies(PurePosixPath(path).name.lower(), text)
                        packages.update(entry["dependencies"])
                    except (ValueError, TypeError, AttributeError, RecursionError):
                        entry["exclusion"] = "invalid manifest"
        return {"repository": meta["full_name"], "github_id": meta["id"], "ref": revision,
                "sha": sha, "tree": tree, "languages": dict(languages),
                "frameworks": sorted(packages & FRAMEWORKS), "dependencies": sorted(packages),
                "files": files, "incomplete_tree": incomplete_tree}
