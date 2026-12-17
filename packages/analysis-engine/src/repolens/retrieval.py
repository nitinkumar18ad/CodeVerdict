"""Symbol windows, static dependency resolution and reciprocal rank fusion."""

import hashlib
import posixpath
import re
from collections import defaultdict

from repolens.static import normalize, sandbox


def dependencies(entry, paths):
    path = entry["path"]
    folder = posixpath.dirname(path)
    found = set()
    for ref in entry["imports"]:
        name = ref["module"]
        if entry["language"] == "python":
            dots = len(name) - len(name.lstrip("."))
            base = posixpath.join(folder, "../" * (dots - 1)) if dots else ""
            stem = posixpath.join(base, name[dots:].replace(".", "/"))
            candidates = [stem + ".py", stem + "/__init__.py"]
        elif name.startswith(("./", "../")):
            stem = posixpath.join(folder, name)
            candidates = [stem] + [stem + suffix + ext for suffix in ("", "/index")
                                    for ext in (".ts", ".tsx", ".js", ".jsx")]
        else:
            continue
        for candidate in candidates:
            target = posixpath.normpath(candidate)
            if target in paths and target != path:
                found.add(target)
                break
    return sorted(found)


def words(text):
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text.replace("_", " "))


def windows(entry, source, count):
    lines = source.split("\n")
    starts = defaultdict(list)
    for symbol in entry["symbols"]:
        starts[symbol["start_line"]].append(symbol)
    active, block = [], []
    header = ""
    start = 1

    def emit():
        body = "\n".join(block)
        if not body.strip():
            return []
        return [dict(path=entry["path"], language=entry["language"], symbol=header,
                     start_line=start, end_line=start + len(block) - 1, excerpt=body,
                     representation=words(header + "\n" + body))]

    for number, line in enumerate(lines, 1):
        active = [s for s in active if s["end_line"] >= number]
        active.extend(starts.get(number, []))
        context = ".".join(s["name"] for s in active[-3:])[:80]
        if block and (context != header or len(block) >= 40 or
                      count(words(header + "\n" + "\n".join(block + [line]))) > 256):
            yield from emit()
            block = []
        if not block:
            start, header = number, context
        if len(line) > 4096 or count(words(header + "\n" + line)) > 256:
            raise ValueError("Line too long to index without losing evidence")
        block.append(line)
    yield from emit()


def prepare(snapshot, sources, count, scan=sandbox):
    chunks, skipped = [], []
    for item in snapshot["files"]:
        path = item["path"]
        if "language" not in item:
            continue
        data = sources[path]
        if hashlib.sha256(data).hexdigest() != item["sha256"]:
            raise ValueError("Source changed")
        # Discard the whole file on a hit so multiline secrets never enter embeddings.
        result = scan("manifest", data)
        if normalize("gitleaks", result["gitleaks"], data):
            skipped.append({"reason": "secret detected"})
            continue
        if item["syntax_errors"]:
            skipped.append({"reason": "syntax error", "path": path})
            continue
        try:
            parts = list(windows(item, data.decode(), count))
        except ValueError:
            skipped.append({"reason": "oversized line", "path": path})
            continue
        chunks.extend(parts)
        if len(chunks) > 10000:
            raise ValueError("Index exceeds 10000 chunks")
    paths = {part["path"] for part in chunks}
    edges = {f["path"]: dependencies(f, paths) for f in snapshot["files"] if f["path"] in paths}
    for part in chunks:
        part["imports"] = edges[part["path"]]
    return chunks, skipped


def fuse(*lists):
    scores = defaultdict(float)
    for ranking in lists:
        for rank, key in enumerate(dict.fromkeys(ranking), 1):
            scores[key] += 1 / (60 + rank)
    return sorted(scores, key=lambda key: (-scores[key], key))
