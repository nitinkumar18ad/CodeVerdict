import hashlib
import json
import os

import pytest
from codeverdict.embedding import Encoder
from codeverdict.parsing import parse
from codeverdict.retrieval import dependencies, fuse, prepare, windows
from codeverdict_api.search import search
from codeverdict_storage.search import Index


def entry(path, source):
    return dict(path=path, sha256=hashlib.sha256(source).hexdigest(), **parse(path, source))


def test_qdrant_methods(monkeypatch):
    from codeverdict_storage.search import qdrant

    calls = []

    class Reply:
        def raise_for_status(self):
            pass

        def json(self):
            return {"result": {}}

    def record(method, url, **kwargs):
        calls.append(method)
        return Reply()

    monkeypatch.setattr("codeverdict_storage.search.httpx.request", record)
    for action in ("?wait=true", "/query", "/delete?wait=true"):
        qdrant(action, {})
    assert calls == ["PUT", "POST", "POST"]


def test_windows_reassemble():
    code = "class Cart:\n    def total(self):\n" + "        n = 1\n" * 70
    chunks = list(windows(entry("a.py", code.encode()), code, len))
    assert len(chunks) > 2
    assert chunks[1]["symbol"] == "Cart.total"
    assert all(len(c["representation"]) <= 256 for c in chunks)
    assert "\n".join(c["excerpt"] for c in chunks).strip() == code.strip()
    assert chunks[-1]["end_line"] == 72


def test_dependencies_and_fusion():
    module = entry("src/app.ts", b"import x from '../lib/foo';")
    assert dependencies(module, {"lib/foo.ts"}) == ["lib/foo.ts"]
    py = entry("src/app.py", b"from .helper import call")
    assert dependencies(py, {"src/helper.py"}) == ["src/helper.py"]
    assert fuse(["a", "b", "a"], ["b", "c"]) == ["b", "a", "c"]


def test_fail_closed():
    code = b"key = 'test'"
    snapshot = {"files": [entry("app.py", code)]}
    data = {"app.py": code}
    with pytest.raises(KeyError):
        prepare(snapshot, data, len, lambda *_: {})
    chunks, skipped = prepare(snapshot, data, len,
                              lambda *_: {"gitleaks": [["secret", 1, 1, None]]})
    assert not chunks and skipped == [{"reason": "secret detected"}]


CASES = [
    ("reset_password", "accounts.py"),
    ("calculate tax", "cart.py"),
    ("mail receipt", "mail.py"),
    ("resize photograph", "image.py"),
    ("delete expired sessions", "sessions.py"),
    ("change forgotten login credentials", "accounts.py"),
    ("shrink a picture", "image.py"),
    ("send payment confirmation by email", "mail.py"),
]


@pytest.mark.skipif(os.getenv("RETRIEVAL_TESTS") != "1", reason="Needs model, scanners and stores")
def test_real_retrieval(monkeypatch):
    sources = {
        "accounts.py": b"from tokens import verify\ndef reset_password(t): return verify(t)",
        "tokens.py": b"def verify(token): return bool(token)",
        "cart.py": b"def calculate_tax(price): return price * 0.1",
        "image.py": b"def resize_photograph(image): return image.thumbnail((64, 64))",
        "sessions.py": b"def delete_expired_sessions(db): return db.cleanup()",
        "mail.py": b"def mail_receipt(order): return order.send_invoice()",
        "colors.ts": b"export const themeColor = () => 'blue';",
        "dates.js": b"export function today() {return new Date();}",
        "utils.py": b"def sort_numbers(items): return sorted(items)",
        "ignored.py": b"key = 'ghp_" + hashlib.sha256(b"codeverdict-test-only").hexdigest()[:36]
                      .encode() + b"'",
    }
    encoder = Encoder()
    snap = {"files": [entry(p, data) for p, data in sources.items()]}
    chunks, skipped = prepare(snap, sources, encoder.count)
    assert skipped == [{"reason": "secret detected"}]
    assert all(c["path"] != "ignored.py" for c in chunks)
    idx = Index("alice", "demo/repo", "a" * 40, encoder.version)
    other = Index("bob", "demo/repo", "a" * 40, encoder.version)
    revision = Index("alice", "demo/repo", "b" * 40, encoder.version)
    assert idx.replace(chunks, encoder)["embedded"] > 0
    assert idx.location("accounts.py", 2)["symbol"] == "reset_password"
    assert not other.location("accounts.py", 2)
    assert idx.replace(chunks, encoder)["embedded"] == 0
    assert not other.previous()
    reused, exclusions = prepare(snap, sources, encoder.count, previous=idx.previous())
    assert reused == chunks and exclusions == skipped
    assert revision.replace(reused, encoder)["embedded"] == 0
    assert not search(other, encoder, "reset password")
    assert other.replace(chunks, encoder)["embedded"] > 0
    assert not other.read(idx.candidates("password", None)[0])
    assert not search(idx, encoder, "password", budget=1)
    results = search(idx, encoder, "reset password")
    assert any(c["reason"] == "import" and c["path"] == "tokens.py" for c in results)
    hits = {}
    for mode in ("lexical", "semantic", "hybrid"):
        correct = []
        for query, target in CASES:
            rows = search(idx, encoder, query, mode, limit=5)
            assert len(rows) <= 5
            for row in rows:
                lines = sources[row["path"]].decode().split("\n")
                assert row["excerpt"] == "\n".join(lines[row["start_line"] - 1:row["end_line"]])
            correct.append(any(row["path"] == target for row in rows))
        hits[mode] = sum(correct)
    print("Retrieval hit@5", json.dumps(hits), "of", len(CASES))
    assert hits["lexical"] >= 5 and hits["hybrid"] >= 5
    with monkeypatch.context() as m:
        def unavailable(*args):
            raise RuntimeError("offline")

        m.setattr("codeverdict_storage.search.qdrant", unavailable)
        with pytest.raises(RuntimeError):
            idx.purge()
        assert not search(idx, encoder, "password", "lexical")
    idx.purge()
    assert idx.candidates("password", encoder.encode(["password"])[0]) == ([], [])
    assert search(revision, encoder, "password")
    assert search(other, encoder, "password")
    revision.purge()
    other.purge()
