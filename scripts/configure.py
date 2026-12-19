"""Initialize only missing secret values, preserving existing environment settings."""

import os
import secrets
from pathlib import Path


def configure(path: Path, template: Path):
    data = (path if path.exists() else template).read_text(encoding="utf-8")
    lines = data.splitlines()
    changed = not path.exists()
    for name in ("POSTGRES_PASSWORD", "APP_DB_PASSWORD", "CODEVERDICT_PROXY_TOKEN"):
        present = [i for i, line in enumerate(lines) if line.startswith(name + "=")]
        if present and lines[present[-1]].strip() != name + "=":
            continue
        value = name + "=" + secrets.token_hex(32)
        if present:
            lines[present[-1]] = value
        else:
            lines.append(value)
        changed = True
    if changed:
        temp = path.with_name(".env." + secrets.token_hex(6))
        with os.fdopen(
            os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w", encoding="utf8"
        ) as out:
            out.write("\n".join(lines) + "\n")
        temp.replace(path)
    print("Local settings ready")


if __name__ == "__main__":
    configure(Path(".env"), Path(".env.example"))
