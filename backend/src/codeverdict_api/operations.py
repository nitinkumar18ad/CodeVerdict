"""Single-host public release. Admission is serialized in PostgreSQL across API processes."""

import os
import re
import time
from collections import OrderedDict
from urllib.parse import urlsplit

from fastapi import HTTPException
from sqlalchemy import text

PUBLIC = os.getenv("CODEVERDICT_PUBLIC") == "1"
TTL = 90
HOBBY = os.getenv("CODEVERDICT_VERCEL_SANDBOX") == "1"
QUEUE_CAP = 24
HOBBY_QUEUE_CAP = 4
HOBBY_REVIEWS_PER_DAY = 30
LIMITS = {"review": (10, 100), "github": (60, 1500)}


def validate_origin(origin):
    url = urlsplit(origin)
    if (
        not url.hostname
        or origin != "https://" + url.hostname
        or len(url.hostname) > 253
        or not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", url.hostname)
        or url.hostname.endswith((".local", ".localhost", ".internal"))
    ):
        raise ValueError("Set an HTTPS origin with a public hostname and no path or port")
    return url.hostname


def validate_token(value):
    if not re.fullmatch("[0-9a-f]{64}", value):
        raise ValueError("Generate a 32-byte proxy token in lowercase hex")


class AddressLimits:
    """Cheap first-stage throttle for a single Uvicorn process behind our trusted proxy."""

    def __init__(self):
        self.clients = OrderedDict()

    def allow(self, ip, path):
        window = int(time.monotonic()) // 60
        if ip not in self.clients and len(self.clients) >= 8192:
            oldest = next(iter(self.clients))
            if self.clients[oldest][0] == window:
                return False
            self.clients.popitem(last=False)
        prior, total, oauth = self.clients.get(ip, (window, 0, 0))
        if window != prior:
            total = oauth = 0
        total += 1
        oauth += int(path.rstrip("/").startswith("/api/v1/auth/github"))
        self.clients[ip] = (window, total, oauth)
        self.clients.move_to_end(ip)
        return total <= 180 and oauth <= 20


def worker_ready(db):
    row = db.execute(
        text("SELECT seen,scanner_ok FROM web_workers WHERE name='primary'")
    ).first()
    return bool(
        row
        and 0 <= int(time.time()) - row.seen < TTL
        and row.scanner_ok
    )


def admit(db, owner, action, *, public):
    """Call inside a transaction. A failed submission rolls back its reservation."""
    if db.dialect.name == "postgresql":
        db.execute(
            text("SELECT pg_advisory_xact_lock(723105, :kind)"),
            {"kind": 1 if action == "review" else 2},
        )
    now = time.time_ns()
    since = now - 3600 * 10**9
    limited = public and HOBBY and action == "review"
    cutoff = now - 86400 * 10**9 if limited else since
    params = dict(o=owner, action=action, since=since, now=now, cutoff=cutoff)
    db.execute(text("DELETE FROM web_usage WHERE action=:action AND created<=:cutoff"), params)
    if limited:
        count, first = db.execute(
            text("SELECT count(*), min(created) FROM web_usage WHERE action='review'")
        ).one()
        if count >= HOBBY_REVIEWS_PER_DAY:
            retry = max(1, (first - cutoff + 10**9 - 1) // 10**9)
            raise HTTPException(
                429,
                "Daily review capacity reached. Saved reports are still available.",
                headers={"Retry-After": str(retry)},
            )
    per_owner, global_limit = LIMITS[action]
    used = db.scalar(
        text(
            "SELECT count(*) FROM web_usage WHERE action=:action AND owner=:o AND created>:since"
        ),
        params,
    )
    if used >= per_owner:
        raise HTTPException(
            429,
            "Hourly review limit reached"
            if action == "review"
            else "Hourly GitHub request limit reached",
        )
    if public:
        if (
            db.scalar(
                text("SELECT count(*) FROM web_usage WHERE action=:action AND created>:since"),
                params,
            )
            >= global_limit
        ):
            raise HTTPException(429, "Service at capacity. Try again later.")
        if action == "review":
            if not worker_ready(db):
                raise HTTPException(503, "Review worker unavailable. Try again shortly.")
            if (
                db.scalar(text("SELECT count(*) FROM web_runs WHERE state IN ('queued','running')"))
                >= (HOBBY_QUEUE_CAP if HOBBY else QUEUE_CAP)
            ):
                raise HTTPException(
                    429, "Review queue full. Try again later.", headers={"Retry-After": "60"}
                )
    db.execute(text("INSERT INTO web_usage(owner,action,created) VALUES (:o,:action,:now)"), params)
