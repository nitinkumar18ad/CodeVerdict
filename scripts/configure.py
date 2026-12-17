"""Create a local password once without changing existing settings."""

import secrets
from pathlib import Path

if __name__ == "__main__":
    template = Path(".env.example").read_text(encoding="utf-8")
    try:
        with Path(".env").open("x", encoding="utf-8") as output:
            password = secrets.token_hex(32)
            output.write(template.replace("POSTGRES_PASSWORD=", f"POSTGRES_PASSWORD={password}"))
    except FileExistsError:
        print("Keeping existing .env")
