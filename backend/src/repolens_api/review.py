"""Local entry point. No automatic remote calls or repository writes."""

import argparse
import json
import os
import sys
from pathlib import Path

from repolens.embedding import VERSION, Encoder
from repolens.ingest import validate
from repolens.journal import RESERVE, Journal
from repolens.provider import Gemini
from repolens.static import review
from repolens.workflow import execute
from repolens_storage.search import Index

from repolens_api.search import search


def run_review(args, journal):
    if args.command == "cancel":
        return journal.cancel(args.job)
    if args.command == "resume":
        state = journal.load(args.job)
        if state["status"] != "running":
            return state
        if not args.consent:
            raise ValueError("Resume requires consent")
    else:
        repo = validate(args.url, args.ref)
        report = review(args.url, args.ref)
        if not args.consent:
            return {"status": "static_only", "static": report}
        candidates = [f for f in report["findings"] if f["category"] != "security"]
        focus = args.focus or (candidates[0]["description"] if candidates else "main application")
        state = journal.create(report, repo, focus)
    job = state["job"]
    print(f"Review job {job}", file=sys.stderr)
    key = os.getenv("GEMINI_API_KEY")
    provider = Gemini(key) if key else None
    idx = Index("local", state["repo"], state["sha"], VERSION)
    encoder = None

    def retrieve(query):
        nonlocal encoder
        if encoder is None:
            encoder = Encoder()
        rows = search(idx, encoder, query, limit=3)
        if query == state["focus"]:
            for finding in state["static"]["findings"][:8]:
                if finding["category"] != "security":
                    anchor = idx.location(finding["path"], finding["start_line"])
                    if anchor:
                        return [anchor, *rows]
        return rows

    return execute(journal, job, provider, retrieve, consent=args.consent)


def main():
    parser = argparse.ArgumentParser(description="Read-only code review")
    commands = parser.add_subparsers(dest="command", required=True)
    start = commands.add_parser("start")
    start.add_argument("url")
    start.add_argument("--ref")
    start.add_argument("--focus", choices=["reliability", "maintainability", "testing"])
    resume = commands.add_parser("resume")
    resume.add_argument("job")
    cancel = commands.add_parser("cancel")
    cancel.add_argument("job")
    for cmd in (start, resume):
        cmd.add_argument(
            "--consent",
            action="store_true",
            help="Send selected scanned code to Google Gemini, up to $0.02 per job",
        )
    args = parser.parse_args()
    folder = Path.home() / ".repolens"
    try:
        folder.mkdir(mode=0o700, exist_ok=True)
        journal = Journal(folder / "reviews.sqlite3")
        state = run_review(args, journal)
    except KeyboardInterrupt:
        parser.exit(130, "Interrupted. Resume with the printed job ID if one was issued.\n")
    except Exception as exc:
        parser.exit(1, f"{type(exc).__name__}: unable to run review. Check setup and job ID.\n")
    result = {k: v for k, v in state.items() if k not in ("evidence", "query", "revision")}
    result["reserved_micro_usd"] = RESERVE * state.get("attempts", 0)
    print(json.dumps(result, indent=2))
    return 0 if state["status"] in {"completed", "static_only", "cancelled"} else 2
