"""One file per sandbox. Never forward source, diagnostics or exception text."""

import json
import subprocess
import sys
from pathlib import Path


def execute(command, source):
    return subprocess.run(
        command, input=source, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        timeout=8, check=True,
    ).stdout


def secrets(source):
    path = Path("/tmp/report.json")
    folder = Path("/tmp/scan")
    folder.mkdir(mode=0o700)
    (folder / "input.txt").write_bytes(source)
    execute(["gitleaks", "dir", "--no-banner", "--redact=100", "--exit-code=0",
             "--report-format=json", "--report-path=" + str(path), str(folder)], b"")
    return [["secret", row["StartLine"], row["EndLine"], None]
            for row in json.loads(path.read_bytes())]


def ruff(source):
    data = execute(["ruff", "check", "--isolated", "--no-cache", "--ignore-noqa",
                    "--output-format=json", "--select=F401,F601,F821,F841,C901",
                    "--exit-zero", "-"], source)
    return [[row["code"], row["location"]["row"], row["end_location"]["row"], None]
            for row in json.loads(data)]


def radon(source):
    from radon.complexity import cc_visit

    return [["complexity", b.lineno, b.endline, b.complexity]
            for b in cc_visit(source.decode()) if b.letter != "C"]


def eslint(source):
    return json.loads(execute(["node", "lint.cjs", sys.argv[1]], source))


def main():
    source = sys.stdin.buffer.read(262145)
    if len(source) > 262144:
        sys.exit(2)
    tools = {"gitleaks": secrets}
    if sys.argv[1] == "py":
        tools.update(ruff=ruff, radon=radon)
    elif sys.argv[1] != "manifest":
        tools.update(eslint=eslint)
    result = {}
    for name, tool in tools.items():
        try:
            rows = tool(source)
            result[name] = rows if len(rows) <= 2000 else None
        except Exception:
            result[name] = None
    print(json.dumps(result))


if __name__ == "__main__":
    main()
