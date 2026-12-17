"""Run one worker per process. Stale jobs are reclaimed after their lease expires."""

import json
import logging
import time

from repolens.ingest import ImportFailure, ingest
from repolens.scoring import score
from repolens.static import analyze, sandbox
from repolens_storage import engine
from sqlalchemy import text

from repolens_api.policy import evaluate


class Stopped(Exception):
    pass


def claim():
    with engine.begin() as db:
        lock = " FOR UPDATE OF r SKIP LOCKED" if db.dialect.name == "postgresql" else ""
        row = (
            db.execute(
                text(
                    """SELECT r.id,r.generation,r.weights,p.name,p.github_id,s.sha
          FROM web_runs r JOIN web_snapshots s ON r.snapshot=s.id JOIN web_repos p ON p.id=s.repo
          WHERE r.state='queued' OR (r.state='running' AND r.lease<:now)
          ORDER BY r.created LIMIT 1"""
                    + lock
                ),
                {"now": int(time.time())},
            )
            .mappings()
            .first()
        )
        if not row:
            return None
        job = dict(row)
        job["generation"] += 1
        db.execute(
            text("""UPDATE web_runs SET state='running',stage='Fetching source',completed=0,total=0,
            generation=:generation,lease=:lease WHERE id=:id"""),
            dict(job, lease=int(time.time()) + 120),
        )
        return job


def update(job, stage, done=0, total=0, state="running", report=None, error=None):
    with engine.begin() as db:
        changed = db.execute(
            text("""UPDATE web_runs SET stage=:stage,completed=:done,total=:total,
        lease=:lease,state=:state,report=:report,error=:error
        WHERE id=:id AND generation=:generation AND state='running'"""),
            dict(
                job,
                stage=stage,
                done=done,
                total=total,
                lease=int(time.time()) + 120,
                state=state,
                report=json.dumps(report) if report else None,
                error=error,
            ),
        )
        if not changed.rowcount:
            raise Stopped


def work(loader=ingest, runner=sandbox):
    job = claim()
    if not job:
        return False
    try:
        sources = {}

        def source(path, data):
            sources[path] = data
            update(job, "Fetching source", len(sources))

        snap = loader("https://github.com/" + job["name"], job["sha"], on_source=source)
        if snap["sha"] != job["sha"] or snap["github_id"] != job["github_id"]:
            raise ImportFailure("Repository changed")
        done = 0

        def scan(ext, data):
            nonlocal done
            update(job, "Checking files", done, len(sources))
            result = runner(ext, data)
            done += 1
            return result

        data = analyze(snap, sources, scan)
        update(job, "Verifying evidence", done, len(sources))
        data.update(languages=snap["languages"], frameworks=snap["frameworks"])
        config = json.loads(job["weights"])
        data["quality"] = score(
            data["findings"],
            data["measured_lines"],
            complete=data["status"] == "complete",
            weights=config.get("weights", config),
        )
        evaluate(data, config.get("rules", {}))
        final = "completed" if data["status"] == "complete" else "partial"
        update(job, "Report ready", done, len(sources), state=final, report=data)
    except Stopped:
        pass
    except Exception as exc:
        logging.warning("Job failed: %s", type(exc).__name__)
        try:
            update(
                job,
                "Review failed",
                state="failed",
                error="Check repository access, size and GitHub quota.",
            )
        except Stopped:
            pass
    return True


def main():
    while True:
        if not work():
            time.sleep(1)


if __name__ == "__main__":
    main()
