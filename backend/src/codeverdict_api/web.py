"""Owner-scoped web API. All submitted repositories must be public."""

import json
import re
import time
from typing import Annotated
from urllib.parse import quote
from uuid import uuid4

import httpx
from codeverdict.github import download
from codeverdict.ingest import ImportFailure, digest, request, validate
from codeverdict.scoring import WEIGHTS, validate_weights
from codeverdict_storage import engine
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from codeverdict_api import operations, policy
from codeverdict_api.auth import session

router = APIRouter(prefix="/api/v1")
User = Annotated[dict, Depends(session)]
Cursor = Annotated[int, Query(ge=0, le=1000000)]
Limit = Annotated[int, Query(ge=1, le=100)]
FIELDS = """r.id AS run_id,r.state,r.stage,r.created,r.completed,r.total,r.error,
 s.sha,s.ref,s.repo AS repository_id,s.id AS snapshot_id,r.report"""
JOIN = " FROM web_runs r JOIN web_snapshots s ON s.id=r.snapshot "
ACTIVE = ("queued", "running")


class ImportBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str = Field(max_length=256)
    ref: str | None = Field(default=None, max_length=255)


class RunBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    snapshot_id: str
    mode: str = "static"


def one(db, sql, **args):
    return db.execute(text(sql), args).mappings().first()


def required(row):
    if not row:
        raise HTTPException(404, "Resource unavailable")
    return row


def page(rows, cursor, limit):
    return {"items": rows[:limit], "next_cursor": cursor + limit if len(rows) > limit else None}


def summary(row):
    out = dict(row)
    report = json.loads(out.pop("report") or "{}")
    quality = report.get("quality", {})
    out.update(
        score=quality.get("overall"),
        gate=quality.get("gate"),
        coverage=quality.get("measured_weight"),
        usage=report.get("ai", {"external_calls": 0, "cost_usd": 0}),
    )
    return out


def resolve(url, ref):
    repo = validate(url, ref)
    with httpx.Client(timeout=12, trust_env=False) as client:
        meta = request(client, repo)
        if meta["private"] or meta["full_name"].lower() != repo.lower():
            raise ImportFailure("Expected a public repository")
        branch = ref or meta["default_branch"]
        validate(url, branch)
        commit = request(client, repo + "/commits/" + quote(branch, safe="") + "?per_page=1")
        sha = digest(commit["sha"])
        if len(branch) == 40 and all(c in "0123456789abcdef" for c in branch.lower()):
            if sha != branch.lower():
                raise ImportFailure("GitHub returned a different revision.")
        return meta["id"], meta["full_name"], branch, sha


def prefs(db, owner):
    row = one(db, "SELECT weights FROM web_preferences WHERE owner=:o", o=owner)
    return json.loads(row["weights"]) if row else WEIGHTS.copy()


def public_repositories(login, owner, page):
    # The session supplies the account. Never accept a client-provided GitHub URL here.
    if not re.fullmatch(r"[a-zA-Z0-9-]{1,39}", login):
        raise ImportFailure("Invalid GitHub username. Sign in again.")
    url = (
        f"https://api.github.com/users/{login}/repos"
        f"?type=owner&sort=full_name&direction=asc&per_page=100&page={page}"
    )
    with httpx.Client(timeout=12, trust_env=False) as client:
        rows = json.loads(download(client, url, 4 * 1024 * 1024))
    if not isinstance(rows, list):
        raise ValueError("Unexpected repository list")
    items = []
    for row in rows:
        if (
            row["owner"]["id"] != owner
            or row["private"] is not False
            or row.get("visibility", "public") != "public"
        ):
            continue
        items.append(
            dict(
                name=row["name"], default_branch=row["default_branch"], homepage=row.get("homepage")
            )
        )
    return {"items": items, "more": len(rows) == 100}


@router.get("/github/repositories")
def github_repositories(user: User, page: Annotated[int, Query(ge=1, le=10000)] = 1):
    if operations.PUBLIC:
        with engine.begin() as db:
            operations.admit(db, user["owner"], "github", public=True)
    try:
        return public_repositories(user["login"], user["owner"], page)
    except ImportFailure as exc:
        raise HTTPException(exc.status, str(exc)) from None
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        raise HTTPException(502, "Could not load your GitHub repositories. Try again.") from None


@router.get("/settings")
def settings(user: User):
    with engine.connect() as db:
        return {
            "weights": prefs(db, user["owner"]),
            "defaults": WEIGHTS,
            "mode": "static",
            "repository_picker": True,
            "rules": policy.current(db, user["owner"]),
        }


@router.put("/settings")
def update(weights: dict, user: User):
    rules = weights.pop("rules", None)
    try:
        if rules is not None:
            rules = policy.Policy.model_validate(rules)
        validate_weights(weights)
    except ValueError:
        raise HTTPException(422, "Invalid weights or rules") from None
    with engine.begin() as db:
        if rules is not None:
            db.execute(
                text("""INSERT INTO web_rules VALUES (:o,:r)
                ON CONFLICT(owner) DO UPDATE SET rules=excluded.rules"""),
                dict(o=user["owner"], r=rules.model_dump_json()),
            )
        db.execute(
            text("""INSERT INTO web_preferences VALUES (:o,:w)
            ON CONFLICT(owner) DO UPDATE SET weights=excluded.weights"""),
            dict(o=user["owner"], w=json.dumps(weights)),
        )
    return {"weights": weights}


@router.post("/repositories", status_code=201)
def create(body: ImportBody, user: User, response: Response):
    owner = user["owner"]
    if operations.PUBLIC:
        with engine.begin() as db:
            operations.admit(db, owner, "github", public=True)
    try:
        gid, name, ref, sha = resolve(body.url, body.ref)
    except ImportFailure as exc:
        raise HTTPException(exc.status, str(exc)) from None
    except (httpx.HTTPError, KeyError, ValueError, TypeError):
        raise HTTPException(502, "Unexpected GitHub response. Retry the import.") from None
    now = time.time_ns()
    with engine.begin() as db:
        repo = db.scalar(
            text("""INSERT INTO web_repos VALUES (:id,:o,:gid,:name,:t)
            ON CONFLICT(owner,github_id) DO UPDATE SET name=excluded.name,updated=excluded.updated
            RETURNING id"""),
            dict(id=str(uuid4()), o=owner, gid=gid, name=name, t=now),
        )
        sid = str(uuid4())
        snapshot = db.scalar(
            text("""INSERT INTO web_snapshots VALUES (:id,:repo,:sha,:ref,:t)
            ON CONFLICT(repo,sha) DO UPDATE SET created=excluded.created,ref=excluded.ref
            RETURNING id"""),
            dict(id=sid, repo=repo, sha=sha, ref=ref, t=now),
        )
        if sid != snapshot:
            response.status_code = 200
    return dict(repository_id=repo, name=name, snapshot_id=snapshot, sha=sha, ref=ref)


@router.get("/repositories")
def repositories(user: User, cursor: Cursor = 0, limit: Limit = 25):
    with engine.connect() as db:
        rows = db.execute(
            text("""SELECT p.id AS repository_id,p.name,s.id AS snapshot_id,s.sha,s.ref
           FROM web_repos p JOIN web_snapshots s ON s.id=(SELECT id FROM web_snapshots
           WHERE repo=p.id ORDER BY created DESC LIMIT 1)
           WHERE p.owner=:o ORDER BY p.updated DESC LIMIT :l OFFSET :c"""),
            dict(o=user["owner"], l=limit + 1, c=cursor),
        ).mappings()
        items = []
        for row in rows:
            last = one(
                db,
                "SELECT "
                + FIELDS
                + JOIN
                + "WHERE s.repo=:repo AND r.owner=:o ORDER BY r.created DESC LIMIT 1",
                repo=row["repository_id"],
                o=user["owner"],
            )
            items.append(dict(row, latest=summary(last) if last else None))
        return page(items, cursor, limit)


@router.delete("/repositories/{repo}", status_code=202)
def delete(repo: str, user: User):
    with engine.begin() as db:
        required(
            one(
                db,
                "DELETE FROM web_repos WHERE id=:id AND owner=:o RETURNING id",
                id=repo,
                o=user["owner"],
            )
        )
    return {"deleted": True}


@router.post("/repositories/{repo}/runs", status_code=202)
def start(
    repo: str,
    body: RunBody,
    user: User,
    key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)],
):
    if body.mode != "static":
        raise HTTPException(403, "Only static reviews are supported.")
    owner = user["owner"]
    with engine.begin() as db:
        if db.dialect.name == "postgresql":
            db.execute(
                text("SELECT github_id FROM users WHERE github_id=:o FOR UPDATE"), dict(o=owner)
            )
        required(
            one(
                db,
                """SELECT s.id FROM web_snapshots s JOIN web_repos p ON p.id=s.repo
          WHERE s.id=:s AND p.id=:p AND p.owner=:o""",
                s=body.snapshot_id,
                p=repo,
                o=owner,
            )
        )
        prior = one(
            db,
            "SELECT id,snapshot,state,weights FROM web_runs WHERE owner=:o AND request_key=:k",
            o=owner,
            k=key,
        )
        if prior:
            if (
                prior["snapshot"] != body.snapshot_id
                or json.loads(prior["weights"]).get("mode", "static") != body.mode
            ):
                raise HTTPException(409, "Idempotency key already used")
            return dict(run_id=prior["id"], state=prior["state"])
        now = time.time_ns()
        if one(
            db, "SELECT id FROM web_runs WHERE owner=:o AND state IN ('queued','running')", o=owner
        ):
            raise HTTPException(409, "Wait for your active review or cancel it first")
        operations.admit(db, owner, "review", public=operations.PUBLIC)
        uid = str(uuid4())
        db.execute(
            text("""INSERT INTO web_runs(id,snapshot,owner,request_key,state,stage,created,weights)
           VALUES (:id,:s,:o,:key,'queued','Waiting for worker',:t,:w)"""),
            dict(
                id=uid,
                s=body.snapshot_id,
                o=owner,
                key=key,
                t=now,
                w=json.dumps(
                    dict(
                        weights=prefs(db, owner),
                        rules=policy.current(db, owner).model_dump(),
                        mode=body.mode,
                    )
                ),
            ),
        )
        return dict(run_id=uid, state="queued")


@router.get("/repositories/{repo}/runs")
def history(repo: str, user: User, cursor: Cursor = 0, limit: Limit = 25):
    with engine.connect() as db:
        required(
            one(db, "SELECT id FROM web_repos WHERE owner=:o AND id=:p", o=user["owner"], p=repo)
        )
        rows = db.execute(
            text(
                "SELECT "
                + FIELDS
                + JOIN
                + """WHERE s.repo=:p AND r.owner=:o
              ORDER BY r.created DESC LIMIT :l OFFSET :c"""
            ),
            dict(o=user["owner"], p=repo, l=limit + 1, c=cursor),
        ).mappings()
        return page([summary(row) for row in rows], cursor, limit)


def lookup(uid, user):
    with engine.connect() as db:
        return required(
            one(
                db,
                "SELECT " + FIELDS + JOIN + "WHERE r.id=:id AND r.owner=:o",
                id=uid,
                o=user["owner"],
            )
        )


@router.get("/runs/{uid}")
def status(uid: str, user: User):
    return summary(lookup(uid, user))


@router.post("/runs/{uid}/cancel", status_code=202)
def cancel(uid: str, user: User):
    lookup(uid, user)
    with engine.begin() as db:
        result = db.execute(
            text("""UPDATE web_runs SET state='cancelled',stage='Cancelled'
         WHERE id=:id AND owner=:o AND state IN ('queued','running')"""),
            dict(id=uid, o=user["owner"]),
        )
        if not result.rowcount:
            raise HTTPException(409, "Review already finished")
    return {"state": "cancelled"}


def report_for(uid, user):
    raw = lookup(uid, user)["report"]
    if not raw:
        raise HTTPException(409, "Report unavailable")
    return json.loads(raw)


@router.post("/runs/{uid}/chat")
def chat(uid: str, body: policy.Question, user: User):
    try:
        return policy.answer(report_for(uid, user), body)
    except ValueError:
        raise HTTPException(422, "Ask about a finding") from None


@router.get("/runs/{uid}/report")
def report(uid: str, user: User):
    data = report_for(uid, user)
    issues = data.pop("findings")
    data["counts"] = {
        s: sum(f["severity"] == s for f in issues)
        for s in ("critical", "high", "medium", "low", "info")
    }
    return data


@router.get("/runs/{uid}/findings")
def findings(
    uid: str,
    user: User,
    cursor: Cursor = 0,
    limit: Limit = 25,
    category: str = "",
    severity: str = "",
    status: str = "",
    path: str = "",
    q: str = "",
):
    rows = report_for(uid, user)["findings"]
    filters = dict(category=category, severity=severity, status=status, path=path)
    items = [
        f
        for f in rows
        if all(not v or f[k] == v for k, v in filters.items())
        and q.casefold() in (f["description"] + " " + f["path"] + " " + f["rule"]).casefold()
    ]
    return dict(page(items[cursor:], cursor, limit), total=len(items))


@router.get("/runs/{uid}/findings/{fid}")
def finding(uid: str, fid: str, user: User):
    return required(next((f for f in report_for(uid, user)["findings"] if f["id"] == fid), None))
