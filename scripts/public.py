"""Manage a separate production stack. Staging never opens an internet-facing port."""

import argparse
import os
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
from codeverdict_api.operations import validate_origin, validate_token
from dotenv import dotenv_values

from scripts.configure import configure
from scripts.worker import environment

ROOT = Path(__file__).resolve().parents[1]
SETTINGS = ROOT / ".env.public"
COMPOSE = [
    "docker",
    "compose",
    "--env-file",
    str(SETTINGS),
    "-f",
    "docker-compose.yml",
    "-f",
    "release.compose.yml",
    "-f",
    "public.compose.yml",
]
PY = sys.executable
URL = "http://127.0.0.1:8001/api/v1"


def initialize():
    if SETTINGS.exists():
        raise ValueError("The public settings file already exists. Keep its generated secrets.")
    configure(SETTINGS, ROOT / ".env.example")
    raw = SETTINGS.read_text(encoding="utf8")
    raw = raw.split("# Optional GitHub App")[0].replace("http://127.0.0.1:3000", "")
    raw = raw.replace("POSTGRES_PORT=55432", "POSTGRES_PORT=55433")
    raw = raw.replace("QDRANT_PORT=56333", "QDRANT_PORT=56334")
    SETTINGS.write_text(raw, encoding="utf8")
    print("Complete APP_ORIGIN, API_DOMAIN and both OAuth fields in .env.public")


def validate(data):
    site = validate_origin(data.get("APP_ORIGIN", ""))
    domain = validate_origin("https://" + data.get("API_DOMAIN", ""))
    if site == domain:
        raise ValueError("The Vercel site and backend must have different hostnames")
    for key in ("APP_DB_PASSWORD", "POSTGRES_PASSWORD", "CODEVERDICT_PROXY_TOKEN"):
        validate_token(data.get(key, ""))
    if (
        len({data["APP_DB_PASSWORD"], data["POSTGRES_PASSWORD"], data["CODEVERDICT_PROXY_TOKEN"]})
        != 3
    ):
        raise ValueError("Use separate database passwords and a unique proxy token")
    if not all(data.get(k, "").strip() for k in ("GITHUB_CLIENT_ID", "GITHUB_CLIENT_SECRET")):
        raise ValueError("Set the production GitHub OAuth client ID and secret")
    for key in ("POSTGRES_PORT", "QDRANT_PORT"):
        if not data.get(key, "").isdigit() or not 1024 <= int(data[key]) <= 65535:
            raise ValueError("Invalid database port")
    if len({int(data["POSTGRES_PORT"]), int(data["QDRANT_PORT"]), 8001}) != 3:
        raise ValueError("Port conflict")
    environment(data, True)
    return {
        k: data[k]
        for k in (
            "APP_ORIGIN",
            "API_DOMAIN",
            "POSTGRES_PASSWORD",
            "APP_DB_PASSWORD",
            "POSTGRES_PORT",
            "QDRANT_PORT",
            "GITHUB_CLIENT_ID",
            "GITHUB_CLIENT_SECRET",
            "CODEVERDICT_PROXY_TOKEN",
        )
    }


def variables():
    data = validate(dotenv_values(SETTINGS, interpolate=False))
    # Keep developer credentials, the local Compose project and shell overrides out.
    inherited = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in {
            "PATH",
            "HOME",
            "USERPROFILE",
            "SYSTEMROOT",
            "WINDIR",
            "APPDATA",
            "LOCALAPPDATA",
            "PROGRAMDATA",
            "PROGRAMFILES",
            "PROGRAMFILES(X86)",
            "PROGRAMW6432",
            "ALLUSERSPROFILE",
            "TEMP",
            "TMP",
            "PATHEXT",
            "LANG",
            "XDG_RUNTIME_DIR",
            "DOCKER_HOST",
            "DOCKER_CONFIG",
            "DOCKER_CONTEXT",
            "SSL_CERT_FILE",
            "SSL_CERT_DIR",
            "COMSPEC",
        }
    }
    return dict(
        inherited,
        **data,
        PYTHON_DOTENV_DISABLED="1",
        POSTGRES_DB="codeverdict",
        POSTGRES_USER="codeverdict",
        COMPOSE_PROJECT_NAME="codeverdict-public",
        RELEASE_TAG="public",
    )


def worker_settings(env, destination):
    """Write a limited file for a separate scanner service account."""
    from tempfile import NamedTemporaryFile

    keys = (
        "POSTGRES_PORT",
        "POSTGRES_DB",
        "APP_DB_PASSWORD",
        "GITHUB_CLIENT_ID",
        "GITHUB_CLIENT_SECRET",
    )
    if any(not env[key].isalnum() for key in keys if key != "POSTGRES_DB"):
        raise ValueError("Expected alphanumeric OAuth values and generated passwords")
    with NamedTemporaryFile(
        mode="w", encoding="utf8", dir=destination.parent, prefix=".env.", delete=False
    ) as f:
        for key in keys:
            f.write(f"{key}={env[key]}\n")
    Path(f.name).replace(destination)


def verify(env):
    with httpx.Client(timeout=10, trust_env=False) as client:
        r = client.get(URL + "/ready")
        checks = r.raise_for_status().json()
        if not checks.get("worker") or not all(checks.values()):
            raise ValueError("Worker unavailable")
        if client.get(URL + "/auth/session").status_code != 403:
            raise ValueError("Direct backend access must be blocked")
        headers = {"x-codeverdict-proxy": env["CODEVERDICT_PROXY_TOKEN"]}
        r = client.get(URL + "/auth/github", headers=headers)
        if r.status_code != 302 or not r.headers.get("location", "").startswith(
            "https://github.com/login/oauth/authorize?"
        ):
            raise ValueError("OAuth redirect unavailable")
        target = httpx.URL(r.headers["location"])
        if target.params.get("redirect_uri") != env["APP_ORIGIN"] + "/api/v1/auth/github/callback":
            raise ValueError("Callback URL mismatch")
        if "secure" not in r.headers.get("set-cookie", "").lower():
            raise ValueError("OAuth cookie must require HTTPS")
    print("Backend, worker, access guard and OAuth redirect verified")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=[
            "init",
            "check",
            "stage",
            "worker",
            "worker-settings",
            "start",
            "status",
            "backup",
            "publish",
            "unpublish",
        ],
    )
    action = parser.parse_args().action
    os.chdir(ROOT)
    if action == "init":
        return initialize()
    env = variables()

    def run(*cmd):
        subprocess.run(cmd, env=env, check=True)

    def compose(*cmd):
        run(*COMPOSE, *cmd)

    if action == "worker-settings":
        worker_settings(env, ROOT / ".env.worker")
        return
    if action == "worker":
        # Restart on failure. The worker drops credentials outside its allowlist.
        cmd = [PY, "scripts/worker.py", "--public", "--settings", str(SETTINGS)]
        while True:
            subprocess.run(cmd, env=env, check=False)
            print("Worker exited. Retrying in 15 seconds.", flush=True)
            time.sleep(15)
    if action == "backup":
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        return run(PY, "-m", "scripts.recovery", "backup", f"backups/public/{stamp}.dump")
    if action == "status":
        return verify(env)
    if action == "unpublish":
        return compose("--profile", "publish", "stop", "edge")
    compose("--profile", "publish", "config", "--quiet")
    if action in ("stage", "check"):
        with httpx.Client(timeout=12, trust_env=False) as client:
            response = client.get(
                "https://api.github.com/rate_limit",
                auth=(env["GITHUB_CLIENT_ID"], env["GITHUB_CLIENT_SECRET"]),
            )
            if response.status_code != 200:
                raise ValueError("Check the GitHub OAuth credentials on this server")
            print("Remaining GitHub reads", response.json()["resources"]["core"]["remaining"])
        if action == "check":
            return
        compose("build", "api")
        run("docker", "build", "-t", "codeverdict-scanners:1", "scanners")
        compose("up", "-d", "--wait", "--wait-timeout", "120", "postgres", "qdrant")
        run(PY, "-m", "alembic", "upgrade", "head")
        run(PY, "-m", "codeverdict_storage.init_vectors")
        run(PY, "scripts/runtime_role.py")
        print("Staged. Start the worker, then run the start command separately.")
    elif action == "start":
        compose("up", "-d", "--wait", "--wait-timeout", "150", "api")
        verify(env)
    elif action == "publish":
        verify(env)
        compose("--profile", "publish", "up", "-d", "--wait", "edge")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, subprocess.CalledProcessError, httpx.HTTPError) as exc:
        raise SystemExit(
            str(exc)
            if isinstance(exc, ValueError)
            else f"Public setup failed ({type(exc).__name__}). Check service status."
        ) from None
