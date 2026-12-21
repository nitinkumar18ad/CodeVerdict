import logging
import os
import secrets
from uuid import uuid4

from codeverdict import LANGUAGES
from codeverdict_storage import database_ready, engine, vector_ready
from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException

from codeverdict_api import auth, github_app, operations, web

proxy_token = ""
release = os.getenv("CODEVERDICT_RELEASE") == "1"
if release and not (auth.SECURE or auth.ORIGIN == "http://127.0.0.1:3000"):
    raise RuntimeError("Use HTTPS or the loopback pilot origin")
if operations.PUBLIC:
    operations.validate_origin(auth.ORIGIN)
    proxy_token = os.getenv("CODEVERDICT_PROXY_TOKEN", "")
    operations.validate_token(proxy_token)
    if not release or not auth.configured():
        raise RuntimeError("Public deployment requires release mode and GitHub OAuth")
limits = operations.AddressLimits()
app = FastAPI(
    title="CodeVerdict", version="0.1.0", openapi_url=None if release else "/openapi.json"
)
logger = logging.getLogger(__name__)
app.include_router(auth.router)
app.include_router(web.router)
if not operations.PUBLIC:
    app.include_router(github_app.router)
else:

    @app.get("/api/v1/pulls")
    def no_publication(user: web.User):
        return {"items": []}


@app.middleware("http")
async def private(request: Request, call_next):
    if operations.PUBLIC and request.url.path not in ("/api/v1/health", "/api/v1/ready"):
        supplied = request.headers.get("x-codeverdict-proxy", "")
        if not secrets.compare_digest(supplied.encode(), proxy_token.encode()):
            return JSONResponse({"message": "Use the public site"}, status_code=403)

        client = request.headers.get("x-codeverdict-client", "loopback")
        if not limits.allow(client[:64], request.url.path):
            return JSONResponse(
                {"message": "Too many requests. Try again in a minute."},
                status_code=429,
                headers={"Retry-After": "60", "Cache-Control": "no-store"},
            )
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
        headers=exc.headers if isinstance(exc, HTTPException) else None,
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
    if operations.PUBLIC:
        try:
            with engine.connect() as db:
                checks["worker"] = operations.worker_ready(db)
        except SQLAlchemyError:
            checks["worker"] = False
    if not all(checks.values()):
        response.status_code = 503
    return checks
