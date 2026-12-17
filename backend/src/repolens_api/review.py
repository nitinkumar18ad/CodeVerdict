"""Local entry point. No automatic remote calls or repository writes."""

import argparse
import json
import os
import sys
from pathlib import Path

import httpx
from repolens.embedding import VERSION, Encoder
from repolens.ingest import digest, request, validate
from repolens.journal import RESERVE, Journal
from repolens.provider import Gemini
from repolens.scoring import score, validate_weights
from repolens.static import review
from repolens.verification import verify_excerpt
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

    blobs = {}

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
                        rows = [anchor, *rows]
                        break
        secret_paths = {
            f["path"] for f in state["static"]["findings"] if f["category"] == "security"
        }
        safe = {
            c["path"]
            for c in state["static"].get("checks", [])
            if c["tool"] == "gitleaks" and c["status"] == "ok"
        } - secret_paths
        screened = []
        for row in rows:
            if row["path"] not in safe:
                continue
            info = state["static"]["files"][row["path"]]
            oid = digest(info["blob"])
            if oid not in blobs:
                with httpx.Client(timeout=15, trust_env=False) as client:
                    blobs[oid] = request(client, state["repo"] + "/git/blobs/" + oid, raw=True)
            if row["end_line"] == info["lines"] + 1 and row["excerpt"].endswith("\n"):
                row = dict(row, end_line=info["lines"], excerpt=row["excerpt"][:-1])
            verify_excerpt(info, blobs[oid], row)
            screened.append(dict(row, sha256=info["sha256"]))
        return screened

    return execute(journal, job, provider, retrieve, consent=args.consent)


def render(result):
    report = result["static"]
    quality = report["quality"]
    value = quality["overall"]
    lines = [
        f"RepoLens | {report['sha']}",
        f"Gate {quality['gate']} | {result['status']}",
        f"Score {value if value is not None else 'unknown'} | "
        f"measured weight {quality['measured_weight']}%",
    ]
    lines.extend(quality["reasons"])
    for category, item in quality["categories"].items():
        number = item["score"]
        lines.append(
            f"{category}: {number if number is not None else 'unknown'} | "
            f"{item['confirmed']} confirmed | {item['penalty_points']} penalty points"
        )
    for issue in report["findings"] + result.get("findings", []):
        location = f"{issue['path']}:{issue['start_line']}-{issue['end_line']}"
        lines.append(
            f"{issue['status']} {issue['severity']} {ascii(location)} "
            f"{ascii(issue['description'])} | {ascii(issue['suggested_fix'])}"
        )
    return "\n".join(lines)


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
    for cmd in (start, resume, cancel):
        cmd.add_argument("--weights", type=Path, help="JSON object with all eight scoring weights")
        cmd.add_argument("--format", choices=("json", "text"), default="json")
    args = parser.parse_args()
    folder = Path.home() / ".repolens"
    try:
        weights = (
            validate_weights(json.loads(args.weights.read_text(encoding="utf8")))
            if args.weights
            else None
        )
        folder.mkdir(mode=0o700, exist_ok=True)
        journal = Journal(folder / "reviews.sqlite3")
        state = run_review(args, journal)
        report = state["static"]
        complete = report["status"] == "complete" and state["status"] in {
            "static_only",
            "completed",
        }
        report["quality"] = score(
            report["findings"], report.get("measured_lines", {}), complete=complete, weights=weights
        )
    except KeyboardInterrupt:
        parser.exit(130, "Interrupted. Resume with the printed job ID if one was issued.\n")
    except Exception as exc:
        parser.exit(1, f"{type(exc).__name__}: unable to run review. Check setup and job ID.\n")
    result = {k: v for k, v in state.items() if k not in ("evidence", "query", "revision")}
    result["reserved_micro_usd"] = RESERVE * state.get("attempts", 0)
    if args.format == "text":
        print(render(result))
    else:
        print(json.dumps(result, indent=2))
    if report["quality"]["gate"] == "fail":
        return 3
    if report["quality"]["gate"] == "indeterminate":
        return 2
    return 0 if state["status"] in {"completed", "static_only", "cancelled"} else 2
