"""Start the host worker with only the runtime credential and no OAuth or model keys."""

import os

from dotenv import dotenv_values

if __name__ == "__main__":
    settings = {**dotenv_values(".env"), **os.environ}
    os.environ.update(
        POSTGRES_USER="repolens_app",
        POSTGRES_PASSWORD=settings["APP_DB_PASSWORD"],
        PYTHON_DOTENV_DISABLED="1",
    )
    for key in ("POSTGRES_DB", "POSTGRES_PORT", "POSTGRES_HOST"):
        if settings.get(key):
            os.environ[key] = settings[key]
    for key in list(os.environ):
        if key.startswith(("GITHUB_", "GEMINI_", "REPOLENS_", "APP_DB_PASSWORD")):
            os.environ.pop(key)
    from repolens_api.worker import main

    main()
