"""Test-only loopback API. Imported only by the browser suite."""

import os
import threading
import time

import uvicorn
from test_web import SHA, auth, fixture_db, load, main, scanner, web, worker


def process():
    while True:
        if not worker.work(load, scanner):
            time.sleep(0.15)


if __name__ == "__main__":
    os.environ.update(GITHUB_CLIENT_ID="test", GITHUB_CLIENT_SECRET="test")
    auth.engine = web.engine = worker.engine = fixture_db()
    auth.identity = lambda code, verifier: (int(code), "test-user")
    web.resolve = lambda url, ref: (123, "owner/demo", "main", SHA)
    threading.Thread(target=process, daemon=True).start()
    uvicorn.run(main.app, host="127.0.0.1", port=8000, access_log=False)
