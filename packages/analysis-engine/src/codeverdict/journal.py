"""Local, transactional job checkpoints and conservative spend reservations."""

import json
import sqlite3
import uuid
from contextlib import closing, contextmanager
from datetime import UTC, datetime

# Micro-USD. Four capped attempts per review, including retries.
RESERVE = 5000
JOB_LIMIT = 20000
MONTH_LIMIT = 5000000


def reserve_charge(conn, job, *, limit=JOB_LIMIT):
    """Reserve before dispatch, including prior attempts after a worker restart."""
    month = datetime.now(UTC).strftime("%Y-%m")
    spent, job_cost = conn.execute(
        """SELECT coalesce(sum(CASE WHEN month=? THEN amount ELSE 0 END),0),
                  coalesce(sum(CASE WHEN job=? THEN amount ELSE 0 END),0) FROM charges""",
        (month, job),
    ).fetchone()
    if spent + RESERVE > MONTH_LIMIT or job_cost + RESERVE > limit:
        raise PermissionError("Budget exhausted")
    conn.execute("INSERT INTO charges VALUES (?,?,?)", (job, month, RESERVE))


class Conflict(Exception):
    pass


class Journal:
    def __init__(self, path):
        self.path = path
        with self.transaction() as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, rev INT, data TEXT)")
            conn.execute("CREATE TABLE IF NOT EXISTS charges(job TEXT, month TEXT, amount INT)")

    @contextmanager
    def transaction(self):
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            yield conn

    def create(self, report, repo, focus):
        job = str(uuid.uuid4())
        data = dict(
            job=job,
            revision=0,
            repo=repo,
            sha=report["sha"],
            static=report,
            focus=focus,
            stage="retrieve",
            status="running",
            evidence={},
            searches=0,
            malformed=0,
            transient=0,
            attempts=0,
            input_tokens=0,
            output_tokens=0,
            findings=[],
            usage=[],
            reason="",
            query="",
        )
        with self.transaction() as conn:
            conn.execute("INSERT INTO jobs VALUES (?,0,?)", (job, json.dumps(data)))
        return data

    def load(self, job):
        with self.transaction() as conn:
            row = conn.execute("SELECT data FROM jobs WHERE id=?", (job,)).fetchone()
        if not row:
            raise ValueError("Unknown review")
        return json.loads(row[0])

    def save(self, state, *, reserve=False):
        job = state["job"]
        revision = state["revision"]
        with self.transaction() as conn:
            if reserve:
                reserve_charge(conn, job)
                state["attempts"] += 1
            state["revision"] += 1
            result = conn.execute(
                "UPDATE jobs SET rev=?,data=? WHERE id=? AND rev=?",
                (revision + 1, json.dumps(state), job, revision),
            )
            if result.rowcount != 1:
                raise Conflict

    def cancel(self, job):
        with self.transaction() as conn:
            row = conn.execute("SELECT data FROM jobs WHERE id=?", (job,)).fetchone()
            if not row:
                raise ValueError("Unknown review")
            state = json.loads(row[0])
            if state["status"] == "running":
                state.update(
                    status="cancelled",
                    stage="end",
                    revision=state["revision"] + 1,
                    evidence={},
                    query="",
                )
                conn.execute(
                    "UPDATE jobs SET rev=rev+1,data=? WHERE id=?", (json.dumps(state), job)
                )
        return state
