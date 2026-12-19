import hashlib

import httpx
import pytest
from codeverdict import ingest as api
from codeverdict.ingest import ImportFailure, ingest, validate
from codeverdict.parsing import parse

URL = "https://github.com/demo/project"
SHA = "a" * 40
TREE = "b" * 40


def fixture(files, *, truncated=False, corrupt=False):
    calls, items, blobs = [], [], {}
    for path, data in files.items():
        oid = hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()
        blobs[oid] = data
        mode = "120000" if path == "link.py" else "100644"
        items.append(dict(path=path, type="blob", size=len(data), mode=mode, sha=oid))

    def handler(request):
        assert request.url.host == "api.github.com"
        assert request.method == "GET"
        path = request.url.path.removeprefix("/repos/demo/project")
        calls.append(path)
        if not path:
            return httpx.Response(200, json=dict(private=False, full_name="demo/project",
                                                 id=42, default_branch="main"))
        if path.startswith("/commits/"):
            return httpx.Response(200, json={"sha": SHA, "commit": {"tree": {"sha": TREE}}})
        if path == f"/git/trees/{TREE}":
            if "recursive" not in request.url.params:
                assert truncated
                # A truncated recursive response cannot legitimize a wrong root.
                return httpx.Response(200, json=dict(tree=items, truncated=False, sha="c" * 40))
            assert request.url.params["recursive"] == "1"
            return httpx.Response(200, json=dict(tree=items, truncated=truncated, sha=TREE))
        assert path.startswith("/git/blobs/")
        return httpx.Response(200, content=b"wrong" if corrupt else blobs[path.split("/")[-1]])

    return httpx.MockTransport(handler), calls


def test_snapshot():
    transport, calls = fixture({
        "src/app.py": b"from core import task\nclass App:\n    pass\n",
        "app.js": b"import x from 'react';\nexport const run = () => x;",
        "types.ts": b"interface Config { value: number }",
        "package.json": b'{"dependencies":{"react":"18"}}',
        "requirements.txt": b"fastapi>=0.1",
        "link.py": b"../secret",
        "dist/app.js": b"skip",
        "test.py": b"\x00",
        "large.ts": b"x" * (api.MAX_FILE + 1),
        "bad.py": b"\xff",
        "tsconfig.json": b"{}",
    })
    report = ingest(URL, "feature/x", transport=transport)
    assert calls[:3] == ["", "/commits/feature/x", "/git/trees/" + TREE]
    assert report["sha"] == SHA
    assert report["languages"] == {"python": 1, "typescript": 1, "javascript": 1}
    assert report["frameworks"] == ["fastapi", "react"]
    py, js, ts = report["files"][:3]
    assert py["symbols"] == [dict(name="App", kind="class", start_line=2, end_line=3)]
    assert py["imports"][0]["module"] == "core"
    assert js["symbols"][0]["name"] == "run"
    assert js["imports"][0]["module"] == "react"
    assert ts["symbols"][0]["kind"] == "interface"
    assert all(f["exclusion"] for f in report["files"][5:-1])
    config = report["files"][-1]
    assert not config["exclusion"] and config["format"] == "jsonc"
    assert len(calls) == 11


def test_default_branch_and_duplicates():
    transport, calls = fixture({"a.py": b"import os", "b.py": b"import os"})
    result = ingest(URL, transport=transport)
    assert calls[1] == "/commits/main" and len(calls) == 4
    assert result["files"][1]["imports"][0]["module"] == "os"


@pytest.mark.parametrize("path", ["a.tsx", "a.jsx"])
def test_components(path):
    result = parse(path, b"function Card(){ return <div/>; }")
    assert not result["syntax_errors"]
    assert result["symbols"][0]["name"] == "Card"


def test_parse_error():
    assert parse("x.py", b"def broken(:")["syntax_errors"]


@pytest.mark.parametrize("url", ["http://github.com/a/b", URL + "?x", URL + "/tree/main",
                                 "https://github.com.evil/a/b", "https://github.com/a/.."])
def test_invalid_url(url):
    with pytest.raises(ImportFailure):
        validate(url, None)


@pytest.mark.parametrize("status", [302, 403, 404, 429])
def test_http_error(status):
    transport = httpx.MockTransport(lambda req: httpx.Response(status))
    with pytest.raises(ImportFailure):
        ingest(URL, transport=transport)


@pytest.mark.parametrize("options", [{"truncated": True}, {"corrupt": True}])
def test_incomplete(options):
    with pytest.raises(ImportFailure):
        ingest(URL, transport=fixture({"x.py": b"hello"}, **options)[0])


@pytest.mark.parametrize("limit", ["MAX_TOTAL", "MAX_FILES"])
def test_budget_before_download(monkeypatch, limit):
    monkeypatch.setattr(api, limit, 0)
    transport, calls = fixture({"x.js": b"hello"})
    with pytest.raises(ImportFailure):
        ingest(URL, transport=transport)
    assert len(calls) == 3


def test_traversal():
    with pytest.raises(ImportFailure):
        ingest(URL, transport=fixture({"../x.py": b""})[0])


def test_commit_pinning_and_branch_movement():
    original, calls = fixture({"app.py": b"def run(): pass"})
    revisions = iter([SHA, "c" * 40])

    def changing(request):
        response = original.handle_request(request)
        if request.url.path.endswith("/commits/main"):
            payload = response.json()
            payload["sha"] = next(revisions)
            return httpx.Response(200, json=payload)
        return response

    transport = httpx.MockTransport(changing)
    first = ingest(URL, transport=transport)
    second = ingest(URL, transport=transport)
    assert first["sha"] == SHA and second["sha"] == "c" * 40
    assert ingest(URL, SHA, transport=transport)["sha"] == SHA
    assert calls.count("/commits/main") == 2
    assert calls.count("/git/trees/" + TREE) == 3


def test_wrong_commit_rejected():
    transport, calls = fixture({"x.py": b""})
    with pytest.raises(ImportFailure, match="requested SHA"):
        ingest(URL, "f" * 40, transport=transport)
    assert len(calls) == 2


def test_private_repo_rejected_before_tree():
    def private(request):
        assert request.url.path == "/repos/demo/project"
        return httpx.Response(200, json={"private": True})

    with pytest.raises(ImportFailure, match="public"):
        ingest(URL, transport=httpx.MockTransport(private))


def test_bad_manifest_does_not_drop_source():
    transport, _ = fixture({"package.json": b"{", "main.ts": b"export const f = () => 1"})
    manifest, code = ingest(URL, transport=transport)["files"]
    assert manifest["exclusion"] == "invalid manifest"
    assert code["symbols"][0]["name"] == "f"
