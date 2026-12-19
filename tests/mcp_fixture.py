"""Offline stdio child process with labeled source and scanner fixtures."""

import hashlib

from codeverdict.parsing import parse
from codeverdict_mcp.server import create_server
from codeverdict_mcp.session import Session

FILES = {
    "app.py": b"import os\nfrom helper import add\ndef total(x):\n    return add(x, 1)\n",
    "helper.py": b"def add(a,b):\n    return a+b\n",
    "private.py": b"key='canary_do_not_return'",
    "missing.py": b"unknown='must_be_withheld'",
}


def load(url, ref, on_source):
    files = []
    for path, source in FILES.items():
        on_source(path, source)
        files.append(
            dict(
                path=path,
                sha256=hashlib.sha256(source).hexdigest(),
                size=len(source),
                **parse(path, source),
            )
        )
    return dict(
        sha="a" * 40,
        repository="demo/example",
        files=files,
        languages={"python": len(files)},
        frameworks=[],
    )


def scan(ext, data):
    result = dict(ruff=[], radon=[], gitleaks=[])
    if data == FILES["app.py"]:
        result["ruff"] = [["F401", 1, 1, None]]
    if data == FILES["private.py"]:
        result["gitleaks"] = [["secret", 1, 1, None]]
    if data == FILES["missing.py"]:
        result["gitleaks"] = None
    return result


class FixtureEncoder:
    def count(self, text):
        return len(text)

    def encode(self, texts):
        return [[1.0, 0.0] if "total" in t else [0.0, 1.0] for t in texts]


if __name__ == "__main__":
    instance = Session("demo/example", loader=load, runner=scan)
    instance.encoder = FixtureEncoder()
    create_server(instance).run(transport="stdio")
