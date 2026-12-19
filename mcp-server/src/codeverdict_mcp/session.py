"""Process-scoped handles. No file paths from clients reach the host filesystem."""

import re
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from secrets import token_hex
from threading import Event, Lock
from time import monotonic

from codeverdict.embedding import Encoder
from codeverdict.ingest import ingest, validate
from codeverdict.retrieval import windows, words
from codeverdict.static import analyze, sandbox


class Denied(Exception):
    """A message safe to display to a client."""


def check_path(path):
    if (
        len(path) > 1024
        or re.search(r"[\\:%\x00-\x1f]", path)
        or any(p in ("", ".", "..") for p in path.split("/"))
    ):
        raise Denied("Invalid snapshot path")


@dataclass
class Snapshot:
    handle: str
    metadata: dict
    sources: dict
    run: str | None = None
    future: Future | None = None
    semantic: tuple | None = None
    _safe: dict | None = None
    _lock: Lock = field(default_factory=Lock)

    @property
    def sha(self):
        return self.metadata["sha"]

    def report(self):
        if self.future is None:
            raise Denied("Start run_static_analysis first")
        if not self.future.done():
            raise Denied("Analysis in progress")
        if self.future.exception():
            raise Denied("Analysis failed")
        return self.future.result()

    def safe(self):
        if self._safe is None:
            report = self.report()
            clean = {
                c["path"]
                for c in report["checks"]
                if c["tool"] == "gitleaks" and c["status"] == "ok"
            }
            clean.difference_update(
                f["path"] for f in report["findings"] if f["category"] == "security"
            )
            if report["rejected"]:
                raise Denied("Source withheld because evidence validation failed")
            self._safe = {
                f["path"]: f
                for f in self.metadata["files"]
                if f["path"] in clean and "language" in f and not f.get("exclusion")
            }
        return self._safe

    def file(self, path):
        check_path(path)
        if path not in self.safe():
            raise Denied("Path unavailable or withheld")
        return self.sources[path].decode().split("\n")[: self.report()["files"][path]["lines"]]

    def vectors(self, encoder):
        with self._lock:
            if self.semantic is None:
                chunks = []
                for path, entry in self.safe().items():
                    if entry["syntax_errors"]:
                        continue
                    try:
                        parts = list(windows(entry, self.sources[path].decode(), encoder.count))
                    except ValueError:
                        continue
                    chunks.extend(parts)
                    if len(chunks) > 2048:
                        raise Denied("Semantic limit exceeded. Use a smaller snapshot.")
                embeddings = []
                for start in range(0, len(chunks), 16):
                    batch = chunks[start : start + 16]
                    embeddings.extend(encoder.encode([c["representation"] for c in batch]))
                self.semantic = (chunks, embeddings)
            return self.semantic


class Session:
    def __init__(self, allow: str, *, loader=ingest, runner=sandbox):
        self.allow = {
            validate("https://github.com/" + name.strip(), None).lower()
            for name in allow.split(",")
            if name.strip()
        }
        self.handles = {}
        self.runs = {}
        self.loader = loader
        self.runner = runner
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.lock = Lock()
        self.encoder = None
        self.stopping = Event()

    def close(self):
        self.stopping.set()
        self.pool.shutdown(wait=False, cancel_futures=True)

    def _analyze(self, snap):
        deadline = monotonic() + 600

        def bounded(extension, source):
            if self.stopping.is_set() or monotonic() >= deadline:
                raise Denied("Analysis stopped")
            return self.runner(extension, source)

        return analyze(snap.metadata, snap.sources, bounded)

    def resolve(self, url, ref):
        repo = validate(url, ref).lower()
        if repo not in self.allow:
            raise Denied("Repository is not allowlisted")
        with self.lock:
            if len(self.handles) >= 3:
                raise Denied("Snapshot capacity reached. Restart the session.")
            sources = {}
            data = self.loader(url, ref, on_source=sources.__setitem__)
            if data["repository"].lower() != repo:
                raise Denied("Repository identity changed")
            for snap in self.handles.values():
                if (snap.metadata["repository"].lower(), snap.sha) == (repo, data["sha"]):
                    return snap
            snap = Snapshot(token_hex(16), data, sources)
            self.handles[snap.handle] = snap
            return snap

    def get(self, handle):
        if handle not in self.handles:
            raise Denied("Unknown snapshot handle")
        return self.handles[handle]

    def start(self, handle):
        snap = self.get(handle)
        with self.lock:
            if snap.run is None:
                snap.run = token_hex(16)
                snap.future = self.pool.submit(self._analyze, snap)
                self.runs[snap.run] = snap
        return snap

    def run(self, run_id):
        if run_id not in self.runs:
            raise Denied("Unknown run ID")
        return self.runs[run_id]

    def rank(self, snap, query):
        with self.lock:
            if self.encoder is None:
                self.encoder = Encoder()
            encoder = self.encoder
        query = words(query)
        if encoder.count(query) > 256:
            raise Denied("Query too long")
        chunks, vectors = snap.vectors(encoder)
        target = encoder.encode([query])[0]
        return sorted(
            (
                (sum(a * b for a, b in zip(target, v, strict=True)), c)
                for c, v in zip(chunks, vectors, strict=True)
            ),
            key=lambda x: -x[0],
        )
