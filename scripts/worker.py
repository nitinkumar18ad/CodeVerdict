"""Run the restricted host worker. Public mode accepts a minimal, standalone settings file."""

import argparse
import os

from dotenv import dotenv_values


def environment(settings, public):
    config = {
        "POSTGRES_USER": "codeverdict_app",
        "POSTGRES_PASSWORD": settings["APP_DB_PASSWORD"],
        "PYTHON_DOTENV_DISABLED": "1",
        "CODEVERDICT_RELEASE": "1",
    }
    for key in ("POSTGRES_DB", "POSTGRES_PORT", "POSTGRES_HOST"):
        if settings.get(key):
            config[key] = settings[key]
    if public:
        config["CODEVERDICT_PUBLIC"] = "1"
        if settings.get("CODEVERDICT_VERCEL_SANDBOX") == "1":
            config["CODEVERDICT_VERCEL_SANDBOX"] = "1"
        for key in ("GITHUB_CLIENT_ID", "GITHUB_CLIENT_SECRET"):
            if not settings.get(key, "").strip():
                raise ValueError("Public worker needs the GitHub OAuth credentials")
            config[key] = settings[key]
    return config


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--public", action="store_true")
    parser.add_argument("--settings", default=".env")
    args = parser.parse_args()
    settings = {**os.environ, **dotenv_values(args.settings, interpolate=False)}
    if args.public and not settings.get("APP_DB_PASSWORD"):
        raise ValueError("Missing restricted database password")
    config = environment(settings, args.public)
    keep = {
        "PATH",
        "SYSTEMROOT",
        "HOME",
        "USERPROFILE",
        "LANG",
        "XDG_RUNTIME_DIR",
        "APPDATA",
        "LOCALAPPDATA",
        "PROGRAMDATA",
        "PATHEXT",
        "TEMP",
        "TMP",
        "WINDIR",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
        "DOCKER_HOST",
        "DOCKER_CONFIG",
        "DOCKER_CONTEXT",
    }
    for key in list(os.environ):
        if key.upper() not in keep:
            os.environ.pop(key)
    os.environ.update(config)
    from codeverdict_api.worker import main as run

    run()


if __name__ == "__main__":
    main()
