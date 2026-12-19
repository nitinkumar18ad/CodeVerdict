"""Run one worker per process. Stale jobs are reclaimed after their lease expires."""

import json
import logging
import subprocess
import threading
import time

from codeverdict.ingest import ImportFailure, ingest
from codeverdict.scoring import score
from codeverdict.static import IMAGE, analyze, sandbox, scanner_environment
from codeverdict_storage import engine
from sqlalchemy import text

from codeverdict_api import operations
from codeverdict_api.policy import evaluate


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
    sources = {}
    done = 0
    phase = "Fetching source"
    try:

        def source(path, data):
            sources[path] = data
            update(job, "Fetching source", len(sources))

        snap = loader("https://github.com/" + job["name"], job["sha"], on_source=source)
        if snap["sha"] != job["sha"] or snap["github_id"] != job["github_id"]:
            raise ImportFailure("Repository changed")
        phase = "Checking files"

        def scan(ext, data):
            nonlocal done
            update(job, "Checking files", done, len(sources))
            try:
                return runner(ext, data)
            finally:
                done += 1

        data = analyze(snap, sources, scan)
        phase = "Verifying evidence"
        update(job, phase, done, len(sources))
        data.update(languages=snap["languages"], frameworks=snap["frameworks"])
        config = json.loads(job["weights"])
        data["quality"] = score(
            data["findings"],
            data["measured_lines"],
            complete=data["status"] == "complete",
            weights=config.get("weights", config),
            ratios=data.get("ratios"),
        )
        evaluate(data, config.get("rules", {}))
        final = "completed" if data["status"] == "complete" else "partial"
        if data["status"] == "empty":
            raise ImportFailure("No supported source, documentation or configuration files found.")
        update(job, "Report ready", done, len(sources), state=final, report=data)
    except Stopped:
        pass
    except Exception as exc:
        logging.warning("Job failed: %s", type(exc).__name__)
        try:
            update(
                job,
                "Review failed",
                done=len(sources) if phase == "Fetching source" else done,
                total=0 if phase == "Fetching source" else len(sources),
                state="failed",
                error=str(exc)
                if isinstance(exc, ImportFailure)
                else f"{phase} failed. Check the worker log and retry.",
            )
        except Stopped:
            pass
    return True


def announce(available):
    with engine.begin() as db:
        db.execute(
            text("""INSERT INTO web_workers(name,seen,scanner_ok)
            VALUES ('primary',:seen,:ok) ON CONFLICT(name) DO UPDATE
            SET seen=excluded.seen,scanner_ok=excluded.scanner_ok"""),
            dict(
                seen=int(time.time()),
                ok=int(available),
            ),
        )


def heartbeat(ready):
    while True:
        try:
            reachable = (
                subprocess.run(
                    ["docker", "image", "inspect", IMAGE],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=8,
                    env=scanner_environment(),
                ).returncode
                == 0
            )
            announce(reachable)
            if reachable:
                ready.set()
            else:
                ready.clear()
        except Exception as exc:
            ready.clear()
            logging.error("Worker heartbeat failed (%s)", type(exc).__name__)
        time.sleep(20)


def main():
    ready = threading.Event()
    if operations.PUBLIC:
        # Check actual sandbox execution before advertising capacity.
        for ext, code, required in [
            ("py", b"pass", {"gitleaks", "ruff", "radon"}),
            ("ts", b"const ok = 1;", {"gitleaks", "eslint"}),
        ]:
            result = sandbox(ext, code)
            if not all(isinstance(result.get(key), list) for key in required):
                raise RuntimeError("Scanner self-test failed")
        threading.Thread(target=heartbeat, args=(ready,), daemon=True).start()
    else:
        ready.set()
    try:
        while True:
            if ready.wait(timeout=5) and not work():
                time.sleep(1)
    finally:
        if operations.PUBLIC:
            announce(False)


if __name__ == "__main__":
    main()
