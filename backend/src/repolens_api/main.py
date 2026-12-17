import logging
import os
from uuid import uuid4

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from repolens import LANGUAGES
from repolens_storage import database_ready, vector_ready
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException

from repolens_api import auth, github_app, web

release = os.getenv("REPOLENS_RELEASE") == "1"
if release and not (auth.SECURE or auth.ORIGIN == "http://127.0.0.1:3000"):
    raise RuntimeError("Use HTTPS or the loopback pilot origin")
app = FastAPI(
    title="RepoLens AI", version="0.1.0", openapi_url=None if release else "/openapi.json"
)
logger = logging.getLogger(__name__)
app.include_router(auth.router)
app.include_router(web.router)
app.include_router(github_app.router)


@app.middleware("http")
async def private(request: Request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    return response


@app.exception_handler(HTTPException)
@app.exception_handler(RequestValidationError)
@app.exception_handler(SQLAlchemyError)
async def failure(request, exc):
    status = (
        exc.status_code
        if isinstance(exc, HTTPException)
        else (422 if isinstance(exc, RequestValidationError) else 503)
    )
    message = (
        exc.detail
        if isinstance(exc, HTTPException)
        else ("Invalid parameters" if status == 422 else "Database unavailable")
    )
    return JSONResponse(
        dict(
            code=status,
            message=message,
            trace_id=str(uuid4()),
            retryable=status >= 500 or status == 429,
        ),
        status_code=status,
    )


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
