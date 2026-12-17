import logging

from fastapi import FastAPI, Response
from repolens import LANGUAGES
from repolens_storage import database_ready, vector_ready

app = FastAPI(title="RepoLens AI", version="0.1.0")
logger = logging.getLogger(__name__)


@app.get("/api/v1/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": app.version}


@app.get("/api/v1/ready")
def ready(response: Response) -> dict[str, bool]:
    checks = {"engine": bool(LANGUAGES)}
    for name, check in (("postgres", database_ready), ("qdrant", vector_ready)):
        try:
            checks[name] = check()
        except Exception as exc:
            logger.warning("%s unavailable (%s)", name, type(exc).__name__)
            checks[name] = False
    if not all(checks.values()):
        response.status_code = 503
    return checks
