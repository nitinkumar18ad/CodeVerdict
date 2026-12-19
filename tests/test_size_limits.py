"""Reviews should degrade to verified, explicitly partial coverage on oversized inputs."""

import httpx
import pytest
from codeverdict import ingest as api
from codeverdict.ingest import ImportFailure, ingest
from codeverdict.static import analyze
from test_ingest import SHA, TREE, URL, fixture


def checked(files):
    transport, calls = fixture(files)
    seen = {}
    snap = ingest(URL, SHA, transport=transport, on_source=seen.__setitem__)
    report = analyze(snap, seen, lambda *_: dict(gitleaks=[], eslint=[], ruff=[], radon=[]))
    assert report["status"] == "partial"
    assert report["quality"]["gate"] == "indeterminate"
    return seen, report, calls


def test_real_file_count_cap_keeps_small_code_first():
    files = {f"src/{n:03}.js": b"const x = 1;" for n in range(500, -1, -1)}
    files.update({"package.json": b"{}", "empty.py": b"", "tiny.py": b"pass"})
    seen, report, calls = checked(files)
    assert len(seen) == 500 and len(calls) == 5  # two distinct blobs
    assert "tiny.py" in seen and "src/498.js" in seen
    assert "src/499.js" not in seen and "empty.py" not in seen
    assert report["size_limits"]["file_limit"] == 4
    assert {item["reason"] for item in report["exclusions"]} == {"review file limit"}
    assert report["quality"]["overall"] == 100  # measured subset only


def test_real_byte_cap_keeps_whole_files_and_skips_oversized():
    full = b"//" + b"x" * (api.MAX_FILE - 2)
    files = {f"src/{n:02}.ts": full for n in range(41)}
    files["huge.py"] = full + b"!"
    files["small.py"] = b"pass"
    seen, report, calls = checked(files)
    assert len(calls) == 5
    assert seen["small.py"] == b"pass"
    assert len(seen) == 40 and seen["src/38.ts"] == full
    assert sum(map(len, seen.values())) <= api.MAX_TOTAL
    assert report["size_limits"] == {
        "file_limit": 0,
        "byte_limit": 2,
        "oversized": 1,
        "incomplete_tree": False,
    }
    assert {item["path"] for item in report["exclusions"]} == {
        "huge.py",
        "src/39.ts",
        "src/40.ts",
    }


def test_all_supported_files_too_large():
    seen, report, calls = checked({"big.py": b"x" * (api.MAX_FILE + 1), "asset.png": b"png"})
    assert not seen and len(calls) == 3
    assert report["quality"]["overall"] is None
    assert not report["checks"]
    assert report["size_limits"]["oversized"] == 1


@pytest.mark.parametrize("case", ["truncated", "oversize", "bounded", "wrong", "unsafe"])
def test_tree_recovery(monkeypatch, case):
    original, _ = fixture({"app.py": b"pass"})
    requests = []
    if case == "bounded":
        monkeypatch.setattr(api, "MAX_TREE_REQUESTS", 2)
    if case == "oversize":
        monkeypatch.setattr(api, "MAX_METADATA", 2048)

    def handler(req):
        if "/git/trees/" not in req.url.path:
            return original.handle_request(req)
        if req.url.params.get("recursive"):
            if case == "oversize":
                return httpx.Response(200, content=b" " * 2049)
            return httpx.Response(200, json=dict(sha=TREE, truncated=True, tree=[{}]))
        oid = req.url.path.split("/")[-1]
        requests.append(oid)
        if oid == TREE:
            items = [
                dict(type="tree", path="assets", sha="d" * 40),
                dict(type="tree", path="src", sha="c" * 40),
                dict(type="tree", path="node_modules", sha="e" * 40),
            ]
        elif oid == "c" * 40:
            items = original.handle_request(
                httpx.Request("GET", str(req.url).replace(oid, TREE) + "?recursive=1")
            ).json()["tree"]
            if case == "wrong":
                oid = "f" * 40
            if case == "unsafe":
                items[0]["path"] = "../src/app.py"
        else:
            assert oid == "d" * 40
            items = []
        return httpx.Response(200, json=dict(sha=oid, truncated=False, tree=items))

    seen = {}
    transport = httpx.MockTransport(handler)
    if case in {"unsafe", "wrong"}:
        with pytest.raises(ImportFailure):
            ingest(URL, SHA, transport=transport, on_source=seen.__setitem__)
        assert not seen
        return
    snap = ingest(URL, SHA, transport=transport, on_source=seen.__setitem__)
    assert seen == {"src/app.py": b"pass"}
    assert requests[:2] == [TREE, "c" * 40]
    report = analyze(snap, seen, lambda *_: dict(ruff=[], radon=[], gitleaks=[]))
    if case == "bounded":
        assert len(requests) == 2
        assert report["size_limits"]["incomplete_tree"]
        assert report["status"] == "partial" and report["quality"]["gate"] == "indeterminate"
    else:
        assert len(requests) == 3
        assert report["status"] == "complete"
        assert "size_limits" not in report
