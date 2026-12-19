import hashlib
import json
import os
import subprocess

import pytest
from codeverdict import source_language
from codeverdict.static import analyze

LIVE = pytest.mark.skipif(os.getenv("SCANNER_TESTS") != "1", reason="Needs scanner image")


def snapshot(files):
    items = []
    for path, content in files.items():
        item = {"path": path, "sha256": hashlib.sha256(content).hexdigest()}
        if source_language(path):
            item["language"] = source_language(path)
        items.append(item)
    return {"sha": "a" * 40, "files": items}


def test_duplicate_locations_and_provenance():
    files = {"a.py": b"x\n" * 15, "b.py": b"x\n" * 15}

    def runner(ext, data):
        return {
            "gitleaks": [],
            "ruff": [["C901", 1, 1, None]] * 2,
            "radon": [["complexity", 1, 12, 11], ["complexity", 13, 14, 10]],
        }

    report = analyze(snapshot(files), files, runner)
    assert report == analyze(snapshot(files), files, runner)
    assert len(report["metrics"]) == 4
    a, b = report["findings"]
    assert a["id"] != b["id"]
    assert a["end_line"] == 12
    assert [p["tool"] for p in a["provenance"]] == ["ruff", "radon"]


@pytest.mark.parametrize(
    "bad", [None, [["F821", 0, 1, None]], [["unknown", 1, 1, None]], [["F401", 1, 20, None]]]
)
def test_invalid_report(bad):
    files = {"x.py": b"pass"}
    result = analyze(snapshot(files), files, lambda *_: {"ruff": bad, "radon": []})
    assert result["status"] == "partial"
    assert result["findings"] == []
    assert [c["status"] for c in result["checks"]] == ["failed", "failed", "ok"]


@pytest.mark.parametrize("error", [FileNotFoundError(), subprocess.TimeoutExpired("docker", 1)])
def test_missing_or_slow(error):
    def offline(*args):
        raise error

    files = {"a.ts": b"debugger;"}
    assert analyze(snapshot(files), files, offline)["status"] == "partial"
    assert analyze(snapshot({}), {}, offline)["status"] == "empty"


def test_digest_mismatch():
    with pytest.raises(ValueError, match="digest"):
        analyze(snapshot({"a.py": b"pass"}), {"a.py": b"changed"})


@LIVE
def test_python_scanners():
    code = b"import os\ndef decide(x):\n" + b"    if x: return 1\n" * 11
    files = {"a.py": code}
    report = analyze(snapshot(files), files)
    assert report["status"] == "complete", report["checks"]
    assert {f["rule"] for f in report["findings"]} == {"unused-import", "complexity"}
    assert report["metrics"][0]["complexity"] == 12
    assert report["quality"]["gate"] == "pass"
    assert report["quality"]["categories"]["maintainability"]["score"] == 95
    assert report["quality"]["categories"]["readability"]["score"] == 99


@LIVE
@pytest.mark.parametrize("ext", ["js", "jsx", "tsx", "ts"])
def test_js_scanners(ext):
    arg = "x: boolean" if ext.startswith("ts") else "x"
    source = f"function demo({arg}) {{ debugger; if (x) return 1; return 0; }}"
    files = {"demo." + ext: source.encode()}
    report = analyze(snapshot(files), files)
    assert report["status"] == "complete", report["checks"]
    assert [f["rule"] for f in report["findings"]] == ["debugger"]
    assert report["metrics"][0]["complexity"] == 2


@LIVE
def test_secret_redaction():
    canary = "ghp_" + hashlib.sha256(b"codeverdict-test-only").hexdigest()[:36]
    files = {"package.json": json.dumps({"token": canary}).encode()}
    report = analyze(snapshot(files), files)
    assert canary not in json.dumps(report)
    assert report["status"] == "complete", report["checks"]
    assert report["findings"][0]["category"] == "security"
    assert report["quality"]["gate"] == "indeterminate"
    assert report["findings"][0]["status"] == "suspected"
    assert report["findings"][0]["start_line"] == 1


def test_missing_source_is_incomplete():
    files = {"a.py": b"pass", "b.ts": b"debugger;"}
    report = analyze(
        snapshot(files), {"a.py": b"pass"}, lambda *_: {"ruff": [], "radon": [], "gitleaks": []}
    )
    assert report["status"] == "partial"
    assert report["missing_sources"] == ["b.ts"]


@LIVE
def test_cli_pipeline(monkeypatch, capsys):
    import sys
    from functools import partial

    import httpx
    from codeverdict import static
    from codeverdict.cli import main

    content = b"import os\n"
    oid = hashlib.sha1(b"blob 10\0" + content).hexdigest()
    tree = "c" * 40
    endpoints = {
        "": {"id": 1, "private": False, "default_branch": "main", "full_name": "demo/app"},
        "/commits/main": {"sha": "a" * 40, "commit": {"tree": {"sha": tree}}},
        "/git/trees/" + tree: {
            "truncated": False,
            "sha": tree,
            "tree": [dict(type="blob", mode="100644", path="demo.py", size=10, sha=oid)],
        },
    }

    def get(request):
        path = request.url.path.removeprefix("/repos/demo/app")
        if path == "/git/blobs/" + oid:
            return httpx.Response(200, content=content)
        return httpx.Response(200, json=endpoints[path])

    mock_import = partial(static.ingest, transport=httpx.MockTransport(get))
    monkeypatch.setattr(static, "ingest", mock_import)
    monkeypatch.setattr(
        sys, "argv", ["codeverdict-import", "https://github.com/demo/app", "--static"]
    )
    assert main() == 0
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "complete"
    assert report["findings"][0]["rule"] == "unused-import"
