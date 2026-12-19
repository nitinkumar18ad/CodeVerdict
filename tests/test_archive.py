import io
import tarfile
import time

import httpx
import pytest
from codeverdict import github
from codeverdict.ingest import ImportFailure, ingest
from test_ingest import SHA, URL, fixture


def packed(files, *, link=False):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w:gz") as bundle:
        for path, data in files.items():
            entry = tarfile.TarInfo("project-" + SHA + "/" + path)
            entry.size = len(data)
            if link:
                entry.type = tarfile.SYMTYPE
            bundle.addfile(entry, io.BytesIO(data))
    return stream.getvalue()


def fetch(files, archive):
    api, calls = fixture(files)

    def handler(req):
        if req.url.host == "api.github.com":
            assert req.headers["Authorization"] == "Basic YTpi"
            return api.handle_request(req)
        assert req.url.host == "codeload.github.com"
        assert req.url.path == "/demo/project/tar.gz/" + SHA
        assert "Authorization" not in req.headers
        calls.append("archive")
        return httpx.Response(200, content=archive)

    seen = {}
    result = ingest(URL, SHA, transport=httpx.MockTransport(handler), on_source=seen.__setitem__)
    assert calls == ["", "/commits/" + SHA, "/git/trees/" + "b" * 40, "archive"]
    assert seen == files
    return result


@pytest.fixture
def corpus(monkeypatch):
    monkeypatch.setenv("GITHUB_CLIENT_ID", "a")
    monkeypatch.setenv("GITHUB_CLIENT_SECRET", "b")
    return {f"src/{i}.ts": f"const x = {i};".encode() for i in range(87)}


def test_archive(corpus):
    corpus["duplicate.ts"] = corpus["src/0.ts"]
    result = fetch(corpus, packed({**corpus, "notes.md": b"ignored"}))
    assert result["languages"] == {"typescript": 88}


@pytest.mark.parametrize("case", ["corrupt", "missing", "wrong", "traversal", "link"])
def test_archive_rejections(corpus, case):
    files = corpus.copy()
    if case == "missing":
        files.pop("src/0.ts")
    elif case == "wrong":
        files["src/0.ts"] = b"const x = 1;"
    elif case == "traversal":
        files["../file.ts"] = b"not selected"
    with pytest.raises(ImportFailure):
        fetch(corpus, b"not gzip" if case == "corrupt" else packed(files, link=case == "link"))


def test_backoff_and_quota(monkeypatch):
    waits = []
    monkeypatch.setattr(github.time, "sleep", waits.append)
    responses = iter(
        [
            httpx.Response(503),
            httpx.Response(429, headers={"retry-after": "1"}),
            httpx.Response(
                403,
                headers={
                    "x-ratelimit-remaining": "0",
                    "x-ratelimit-reset": str(int(time.time()) + 600),
                },
            ),
        ]
    )
    with pytest.raises(github.QuotaExceeded, match="UTC"):
        ingest(URL, transport=httpx.MockTransport(lambda r: next(responses)))
    assert waits == [1, 2]


def test_transient_recovers(monkeypatch):
    monkeypatch.delenv("GITHUB_CLIENT_SECRET", raising=False)
    monkeypatch.setattr(github.time, "sleep", lambda _: None)
    first = True
    api, _ = fixture({"a.ts": b"let a = 1"})

    def retry(req):
        nonlocal first
        assert "Authorization" not in req.headers
        if first:
            first = False
            raise httpx.ConnectError("temporary")
        return api.handle_request(req)

    assert ingest(URL, transport=httpx.MockTransport(retry))["sha"] == SHA


@pytest.mark.parametrize("case", ["assets", "compressed", "expanded", "mismatch", "oversize"])
def test_selective_download(case, corpus, monkeypatch):
    from urllib.parse import unquote

    files = dict(list(corpus.items())[:20])
    files["js/level #1.ts"] = b"export const track = 2"
    files["copy.ts"] = files["src/0.ts"]
    api, calls = fixture(files)
    downloads = []
    archives = []
    if case == "expanded":
        monkeypatch.setattr(github, "MAX_EXPANDED", 100)
    if case == "compressed":
        monkeypatch.setattr(github, "MAX_DOWNLOAD", sum(map(len, files.values())) + 1)

    def handler(req):
        if req.url.host == "api.github.com":
            response = api.handle_request(req)
            if "/git/trees/" in req.url.path and case not in {"expanded", "compressed"}:
                tree = response.json()
                tree["tree"].append(
                    dict(
                        path="public/tree.glb",
                        type="blob",
                        mode="100644",
                        size=53854892,
                        sha="c" * 40,
                    )
                )
                return httpx.Response(200, json=tree)
            return response
        assert "authorization" not in req.headers
        if req.url.host == "codeload.github.com":
            archives.append(req.url.path)
            if case == "compressed":
                return httpx.Response(200, content=b"x" * (github.MAX_DOWNLOAD + 1))
            return httpx.Response(200, content=packed(files))
        assert req.url.host == "raw.githubusercontent.com"
        assert req.url.path.startswith(f"/demo/project/{SHA}/")
        assert not req.url.fragment and not req.url.query
        path = unquote(req.url.raw_path.decode().split("/", 4)[4])
        downloads.append(path)
        if case == "mismatch":
            return httpx.Response(200, content=b"x" * len(files[path]))
        if case == "oversize":
            return httpx.Response(200, content=b"x" * (256 * 1024 + 1))
        return httpx.Response(200, content=files[path])

    seen = {}
    transport = httpx.MockTransport(handler)
    if case in {"mismatch", "oversize"}:
        message = "verification failed" if case == "mismatch" else "256 KiB"
        with pytest.raises(ImportFailure, match=message):
            ingest(URL, SHA, transport=transport, on_source=seen.__setitem__)
        assert not seen
        return
    result = ingest(URL, SHA, transport=transport, on_source=seen.__setitem__)
    assert result["languages"] == {"typescript": len(files)}
    assert len(archives) == int(case != "assets")
    assert len(calls) == 3
    assert len(downloads) == len(set(files.values())) == 21
    assert seen == files
