"""Start CodeVerdict dependencies and the real review worker in the foreground."""

import os
import subprocess
import sys
from pathlib import Path


def main(*, setup_only=False):
    root = Path(__file__).resolve().parents[1]
    os.chdir(root)
    python = str(root / ".venv" / "Scripts" / "python.exe")
    commands = [
        ["docker", "compose", "config", "-q"],
        ["docker", "compose", "up", "-d", "--wait", "--wait-timeout", "120"],
        [python, "-m", "alembic", "upgrade", "head"],
        [python, "-m", "codeverdict_storage.init_vectors"],
        ["docker", "build", "-t", "codeverdict-scanners:1", "scanners"],
        [python, "-m", "codeverdict_api.worker"],
    ]
    if setup_only:
        commands.pop()
    for cmd in commands:
        print("Running", subprocess.list2cmdline(cmd), flush=True)
        result = subprocess.run(cmd, check=False)
        if result.returncode:
            return result.returncode
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
