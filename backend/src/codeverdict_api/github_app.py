"""Signed GitHub App events and explicitly approved, commit-specific reviews."""

import hashlib
import hmac
import json
import os
import re
import secrets
import time
from datetime import datetime
from pathlib import Path

import httpx
import jwt
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import text

from codeverdict_api import web
from codeverdict_api.web import User, one, required

router = APIRouter(prefix="/api/v1")


def setting(key):
    return os.getenv("CODEVERDICT_" + key, "")


def linked(owner, repo, installation):
    return all(
        str(value) == setting(key) and int(value) > 0
        for value, key in (
            (owner, "OPERATOR_ID"),
            (repo, "REPOSITORY_ID"),
            (installation, "INSTALLATION_ID"),
        )
    )


def enabled():
    return setting("ALLOW_COMMENTS") == "true" and bool(
        setting("APP_ID") and setting("APP_KEY_PATH") and setting("WEBHOOK_SECRET")
    )


@router.post("/github/events")
async def receive(request: Request):
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 2_000_000:
            raise HTTPException(413, "Delivery too large")
        body.extend(chunk)
    secret = setting("WEBHOOK_SECRET")
    signature = request.headers.get("x-hub-signature-256", "")
    expected = "sha256=" + hmac.digest(secret.encode(), body, "sha256").hex()
    if not secret or not hmac.compare_digest(signature.encode(), expected.encode()):
        raise HTTPException(403, "Invalid signature")
    if request.headers.get("x-github-event") != "pull_request":
        return {"status": "ignored"}
    delivery = request.headers.get("x-github-delivery", "")
    if not re.fullmatch("[a-zA-Z0-9-]{1,100}", delivery):
        raise HTTPException(422, "Invalid delivery")
    try:
        event = json.loads(body)
        if event["action"] not in {"opened", "reopened", "synchronize", "closed"}:
            return {"status": "ignored"}
        repo = event["repository"]
        pull = event["pull_request"]
        install = event["installation"]["id"]
        owner = int(setting("OPERATOR_ID"))
        if (
            repo["private"] is not False
            or not linked(owner, repo["id"], install)
            or pull["base"]["repo"]["id"] != repo["id"]
            or pull["head"]["repo"]["id"] != repo["id"]
        ):
            return {"status": "ignored"}
        number = int(event["number"])
        sha = pull["head"]["sha"]
        stamp = datetime.fromisoformat(pull["updated_at"])
        if not 0 < number < 2**31 or not stamp.tzinfo or not re.fullmatch("[0-9a-f]{40}", sha):
            raise ValueError
    except (KeyError, ValueError, TypeError, AttributeError, OverflowError):
        raise HTTPException(422, "Invalid pull request") from None
    with web.engine.begin() as db:
        repo_id = db.scalar(
            text("SELECT id FROM web_repos WHERE github_id=:g AND owner=:o AND name=:name"),
            dict(g=repo["id"], o=owner, name=repo["full_name"]),
        )
        if not repo_id:
            return {"status": "ignored"}
        if not db.execute(
            text("INSERT INTO webhook_receipts VALUES (:d,:p) ON CONFLICT DO NOTHING"),
            dict(d=delivery, p=hashlib.sha256(body).hexdigest()),
        ).rowcount:
            return {"status": "duplicate"}
        changed = db.execute(
            text("""INSERT INTO web_pulls(repo,number,sha,installation,active,stamp)
        VALUES (:r,:n,:s,:i,:a,:t) ON CONFLICT(repo,number) DO UPDATE SET
        sha=excluded.sha, active=excluded.active, installation=excluded.installation,
        stamp=excluded.stamp,approval=NULL,expires=NULL
        WHERE web_pulls.stamp<excluded.stamp OR
        (web_pulls.stamp=excluded.stamp AND excluded.active=0)"""),
            dict(
                r=repo_id,
                n=number,
                s=sha,
                i=install,
                a=int(event["action"] != "closed"),
                t=str(int(stamp.timestamp() * 1000000)).zfill(20),
            ),
        )
        return {"status": "recorded" if changed.rowcount else "outdated"}


@router.get("/pulls")
def inbox(user: User):
    with web.engine.connect() as db:
        rows = db.execute(
            text("""SELECT p.number,p.sha,p.installation,r.name,r.github_id
        FROM web_pulls p JOIN web_repos r ON r.id=p.repo
        WHERE r.owner=:o AND p.active=1 ORDER BY p.stamp DESC LIMIT 100"""),
            dict(o=user["owner"]),
        ).mappings()
        return {
            "items": [
                dict(number=r["number"], sha=r["sha"], name=r["name"])
                for r in rows
                if linked(user["owner"], r["github_id"], r["installation"])
            ]
        }


def target(db, uid, number, user):
    row = required(
        one(
            db,
            """SELECT p.*,r.github_id,r.name,w.report
        FROM web_runs w JOIN web_snapshots s ON s.id=w.snapshot
        JOIN web_repos r ON r.id=s.repo JOIN web_pulls p ON p.repo=r.id AND s.sha=p.sha
        WHERE w.id=:id AND r.owner=:o AND w.owner=:o AND w.state='completed'
        AND p.active=1 AND p.number=:n""",
            id=uid,
            o=user["owner"],
            n=number,
        )
    )
    if not enabled() or not linked(user["owner"], row["github_id"], row["installation"]):
        raise HTTPException(403, "Comment publication disabled")
    return row


def comment(row):
    data = json.loads(row["report"])
    q = data["quality"]
    return (
        f"CodeVerdict static review of `{row['sha']}`\n\n"
        f"Gate: {q['gate']}. Score: {q['overall'] if q['overall'] is not None else 'unknown'}. "
        f"Measured weight: {q['measured_weight']}%. Findings: {len(data['findings'])}."
    )


def fingerprint(row):
    return hashlib.sha256(f"{row['github_id']}/{row['number']}/{row['sha']}".encode()).hexdigest()


def approval(uid, row, token):
    return hashlib.sha256(
        json.dumps([uid, fingerprint(row), comment(row), token]).encode()
    ).hexdigest()


@router.post("/runs/{uid}/pulls/{number}/preview")
def preview(uid: str, number: int, user: User):
    with web.engine.begin() as db:
        row = target(db, uid, number, user)
        token = secrets.token_urlsafe(32)
        if db.scalar(
            text("SELECT 1 FROM posted_reviews WHERE fingerprint=:f"), dict(f=fingerprint(row))
        ):
            raise HTTPException(409, "Already attempted for this commit")
        db.execute(
            text("""UPDATE web_pulls SET approval=:a,expires=:e
        WHERE repo=:r AND number=:n AND sha=:s AND active=1"""),
            dict(
                a=approval(uid, row, token),
                e=int(time.time()) + 300,
                r=row["repo"],
                n=number,
                s=row["sha"],
            ),
        )
        return dict(body=comment(row), token=token, name=row["name"], number=number)


def connect(client, row):
    now = int(time.time())
    key = Path(setting("APP_KEY_PATH")).read_bytes()
    token = jwt.encode(
        {"iat": now - 60, "exp": now + 480, "iss": setting("APP_ID")}, key, algorithm="RS256"
    )
    auth = client.post(
        f"/app/installations/{row['installation']}/access_tokens",
        headers={"Authorization": "Bearer " + token},
        json={"repository_ids": [row["github_id"]], "permissions": {"pull_requests": "write"}},
    )
    client.headers["Authorization"] = "Bearer " + auth.raise_for_status().json()["token"]


class Consent(BaseModel):
    token: str = Field(min_length=40, max_length=64)
    confirm: bool = Field(strict=True)


@router.post("/runs/{uid}/pulls/{number}/publish")
def publish(uid: str, number: int, body: Consent, user: User):
    if not body.confirm:
        raise HTTPException(403, "Explicit approval required")
    with web.engine.begin() as db:
        row = target(db, uid, number, user)
        key = approval(uid, row, body.token)
        if not db.execute(
            text("""UPDATE web_pulls SET approval=NULL,expires=NULL
           WHERE repo=:r AND number=:n AND active=1 AND sha=:s AND approval=:a AND expires>:t"""),
            dict(r=row["repo"], n=number, s=row["sha"], a=key, t=int(time.time())),
        ).rowcount:
            raise HTTPException(409, "Invalid or expired approval")
    path = f"/repos/{row['name']}/pulls/{number}"
    try:
        with httpx.Client(base_url="https://api.github.com", timeout=10, trust_env=False) as client:
            connect(client, row)
            live = client.get(path).raise_for_status().json()
            if (
                live["state"] != "open"
                or live["head"]["sha"] != row["sha"]
                or live["base"]["repo"]["id"] != row["github_id"]
                or live["base"]["repo"]["private"] is not False
                or live["head"]["repo"]["id"] != row["github_id"]
            ):
                raise HTTPException(409, "Pull request changed. Review the new revision.")
            # Reserve before sending. A timeout may mean GitHub already received the review.
            with web.engine.begin() as db:
                current = target(db, uid, number, user)
                if (
                    current["stamp"] != row["stamp"]
                    or row["expires"] <= int(time.time())
                    or not db.execute(
                        text("INSERT INTO posted_reviews VALUES (:f) ON CONFLICT DO NOTHING"),
                        dict(f=fingerprint(row)),
                    ).rowcount
                ):
                    raise HTTPException(409, "Review changed or already attempted")
            client.post(
                path + "/reviews",
                json=dict(commit_id=row["sha"], event="COMMENT", body=comment(row)),
            ).raise_for_status()
    except (httpx.HTTPError, ValueError, KeyError, TypeError, OSError, jwt.PyJWTError):
        raise HTTPException(
            502, "Could not confirm publication. Check GitHub before retrying."
        ) from None
    return {"status": "posted"}
