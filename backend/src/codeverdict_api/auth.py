"""Server-side OAuth with PKCE, session rotation and same-origin mutations."""

import base64
import hashlib
import os
import secrets
import time
from typing import Annotated
from urllib.parse import urlencode
from uuid import uuid4

import httpx
from codeverdict_storage import engine
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy import text

router = APIRouter(prefix="/api/v1/auth")
ORIGIN = os.getenv("APP_ORIGIN", "http://127.0.0.1:3000").rstrip("/")
CALLBACK = ORIGIN + "/api/v1/auth/github/callback"
SECURE = ORIGIN.startswith("https://")
COOKIE = "codeverdict_session"


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def now():
    return int(time.time())


def configured():
    return bool(os.getenv("GITHUB_CLIENT_ID") and os.getenv("GITHUB_CLIENT_SECRET"))


def session(request: Request):
    token = request.cookies.get(COOKIE, "")
    if not token:
        raise HTTPException(401, "Sign in to continue")
    with engine.connect() as db:
        row = (
            db.execute(
                text("SELECT owner,login FROM web_sessions WHERE digest=:d AND expires>:n"),
                dict(d=digest(token), n=now()),
            )
            .mappings()
            .first()
        )
    if not row:
        raise HTTPException(401, "Sign in to continue")
    csrf = digest("csrf/" + token)
    if request.method != "GET" and (
        request.headers.get("origin") != ORIGIN
        or not secrets.compare_digest(request.headers.get("x-csrf-token", ""), csrf)
    ):
        raise HTTPException(403, "Refresh your session and try again")
    return dict(row, csrf=csrf)


@router.get("/session")
def current(request: Request):
    try:
        info = session(request)
    except HTTPException:
        return {"login": None, "configured": configured()}
    return {"login": info["login"], "csrf": info["csrf"], "configured": configured()}


@router.get("/github")
def github():
    if not configured():
        raise HTTPException(503, "GitHub sign-in is not configured")
    verifier = secrets.token_urlsafe(48)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    )
    query = urlencode(
        dict(
            client_id=os.environ["GITHUB_CLIENT_ID"],
            redirect_uri=CALLBACK,
            state=digest("state/" + verifier),
            code_challenge=challenge,
            code_challenge_method="S256",
            scope="read:user",
        )
    )
    result = RedirectResponse("https://github.com/login/oauth/authorize?" + query, 302)
    result.set_cookie(
        "codeverdict_oauth",
        verifier,
        max_age=600,
        httponly=True,
        secure=SECURE,
        samesite="lax",
        path="/api/v1/auth",
    )
    return result


def identity(code, verifier):
    with httpx.Client(timeout=12, trust_env=False) as client:
        response = client.post(
            "https://github.com/login/oauth/access_token",
            headers={"Accept": "application/json"},
            data=dict(
                client_id=os.environ["GITHUB_CLIENT_ID"],
                client_secret=os.environ["GITHUB_CLIENT_SECRET"],
                code=code,
                redirect_uri=CALLBACK,
                code_verifier=verifier,
            ),
        )
        token = response.raise_for_status().json()["access_token"]
        user = client.get(
            "https://api.github.com/user", headers={"Authorization": f"Bearer {token}"}
        )
        data = user.raise_for_status().json()
        return int(data["id"]), data["login"]


@router.get("/github/callback")
def callback(request: Request, code: str = "", state: str = ""):
    verifier = request.cookies.get("codeverdict_oauth")
    if (
        not configured()
        or not code
        or not verifier
        or not secrets.compare_digest(state.encode(), digest("state/" + verifier).encode())
    ):
        raise HTTPException(403, "Sign-in expired or invalid")
    try:
        owner, login = identity(code, verifier)
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        raise HTTPException(502, "GitHub sign-in failed") from None
    token = secrets.token_urlsafe(40)
    with engine.begin() as db:
        db.execute(
            text(
                "INSERT INTO users(id,github_id) VALUES (:id,:o) ON CONFLICT(github_id) DO NOTHING"
            ),
            dict(id=str(uuid4()), o=owner),
        )
        db.execute(
            text("DELETE FROM web_sessions WHERE digest=:d OR expires<=:n"),
            dict(d=digest(request.cookies.get(COOKIE, "")), n=now()),
        )
        db.execute(
            text("INSERT INTO web_sessions VALUES (:d,:o,:l,:e)"),
            dict(d=digest(token), o=owner, l=login, e=now() + 28800),
        )
    result = RedirectResponse(ORIGIN + "/", 303)
    result.delete_cookie("codeverdict_oauth", path="/api/v1/auth")
    result.set_cookie(COOKIE, token, max_age=28800, httponly=True, secure=SECURE, samesite="lax")
    return result


@router.post("/logout", status_code=204)
def logout(request: Request, user: Annotated[dict, Depends(session)]):
    with engine.begin() as db:
        db.execute(
            text("DELETE FROM web_sessions WHERE digest=:d"),
            dict(d=digest(request.cookies[COOKIE])),
        )
    result = Response(status_code=204)
    result.delete_cookie(COOKIE)
    return result
