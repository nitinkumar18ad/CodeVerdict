"""Test-only loopback API. Imported only by the browser suite."""

import os
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

import uvicorn
from codeverdict.parsing import parse
from fastapi.responses import RedirectResponse
from test_web import SHA, SOURCE, auth, fixture_db, load, main, scanner, web, worker


def pinned_fixture(url, sha, on_source):
    snap = load(url, sha, on_source)
    snap["tree"] = "b" * 40
    snap["files"][0].update(parse("app.py", SOURCE))
    return snap


def process():
    while True:
        if not worker.work(pinned_fixture, scanner):
            time.sleep(0.15)


@main.app.middleware("http")
async def local_provider(request, call_next):
    response = await call_next(request)
    if request.url.path == "/api/v1/auth/github" and response.status_code == 302:
        target = urlsplit(response.headers["location"])
        assert target.hostname == "github.com" and target.path == "/login/oauth/authorize"
        response.headers["location"] = "/api/v1/test-provider?" + target.query
    return response


@main.app.get("/api/v1/test-provider")
def authorize(state: str, redirect_uri: str, code_challenge_method: str, code_challenge: str):
    assert redirect_uri == "http://127.0.0.1:3000/api/v1/auth/github/callback"
    assert code_challenge_method == "S256" and code_challenge
    return RedirectResponse(redirect_uri + "?code=42&state=" + state, status_code=302)


if __name__ == "__main__":
    os.environ.update(GITHUB_CLIENT_ID="test", GITHUB_CLIENT_SECRET="test")
    temp = tempfile.TemporaryDirectory()
    auth.engine = web.engine = worker.engine = fixture_db(temp.name + "/browser.db")
    auth.identity = lambda code, verifier: (int(code), "test-user")
    web.resolve = lambda url, ref: (123, "owner/demo", "main", SHA)
    web.public_repositories = lambda *_: {
        "items": [
            {"name": "example", "default_branch": "main", "homepage": "https://example.org"},
            {"name": "second", "default_branch": "dev", "homepage": None},
        ],
        "more": False,
    }
    with (
        patch.object(Path, "home", return_value=Path(temp.name)),
    ):
        threading.Thread(target=process, daemon=True).start()
        uvicorn.run(main.app, host="127.0.0.1", port=8000, access_log=False)
