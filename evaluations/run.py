"""Run with python -m evaluations.run on a disposable evaluation stack."""

import argparse
import base64
import gzip
import hashlib
import json
import subprocess
import tempfile
import time
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

from codeverdict.embedding import VERSION, Encoder
from codeverdict.journal import JOB_LIMIT, Journal
from codeverdict.parsing import parse
from codeverdict.provider import SYSTEM, Decision
from codeverdict.retrieval import SCREEN, prepare
from codeverdict.scoring import WEIGHTS
from codeverdict.static import VERSIONS, analyze
from codeverdict.verification import verify_excerpt
from codeverdict.workflow import execute
from codeverdict_api.search import search
from codeverdict_storage.search import Index

from evaluations.metrics import resolve, summary
from evaluations.regressions import assessment

ROOT = Path(__file__).parent
CASES = json.loads((ROOT / "cases.json").read_text())
SCRIPT = json.loads((ROOT / "replay.json").read_text())
CLASSES = {s["description"]: s["rule"] for s in SCRIPT}
NOISE = {
    "mail.py": "def send_mail(message): return message",
    "color.py": "def primary_color(): return 'blue'",
    "tax.py": "def tax(income): return income * .2",
    "photo.py": "def thumbnail(image): return image.resize((10,10))",
    "session.py": "def expired(age): return age > 30",
    "timeutil.py": "def minutes(seconds): return seconds / 60",
}
TRIALS = ["static", "fixed-A", "fixed-B", "hybrid-A", "hybrid-B"]


def digest(value):
    return hashlib.sha256(value).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def freeze():
    return dict(
        suite=digest(canonical([CASES, SCRIPT, NOISE, TRIALS])),
        prompt=digest(canonical([SYSTEM, Decision.model_json_schema()])),
        runner=digest(
            b"".join(
                (ROOT / name).read_text().encode()
                for name in ("run.py", "metrics.py", "regressions.py")
            )
        ),
        tools=VERSIONS,
        policy="v1",
        weights=WEIGHTS,
        screen=SCREEN,
        encoder=VERSION,
        provider=Replay.model,
        budget_micro_usd=JOB_LIMIT,
        external_calls=0,
    )


def source(case):
    if "rev" in case:
        path = case["target"][0]
        ref = case["rev"]
        files = {path: subprocess.check_output(["git", "show", ref + ":" + path])}
    else:
        files = {k: v.encode() for k, v in case["files"].items()}
        ref = hashlib.sha1(canonical(case["files"])).hexdigest()
    entries = [dict(path=k, sha256=digest(v), **parse(k, v)) for k, v in files.items()]
    return {"sha": ref, "files": entries}, files


class Replay:
    """Two scripted variants. Only visible evidence is available to this adapter."""

    model = "offline-fixtures-v1"

    def __init__(self, variant):
        self.variant = variant
        self.prompts = []

    def generate(self, prompt):
        self.prompts.append(digest(prompt.encode()))
        evidence = json.loads(prompt)["evidence"]
        findings = []
        for script in SCRIPT:
            if self.variant == "B" and script["rule"] in {"empty-mean", "debugger"}:
                continue
            if script.get("requires") and not any(
                script["requires"] in excerpt for excerpt in evidence.values()
            ):
                continue
            for key, excerpt in evidence.items():
                if script["marker"] in excerpt:
                    findings.append(
                        dict(
                            evidence_id=key,
                            category="reliability",
                            severity="medium",
                            description=script["description"],
                            impact="Review this behavior.",
                            suggested_fix=script["fix"],
                        )
                    )
                    break
        return json.dumps(dict(action="finish", query="", findings=findings[:3])), 0, 0


def screened(row, files, info):
    path = row["path"]
    data = files[path]
    if row["end_line"] == len(data.splitlines()) + 1 and row["excerpt"].endswith("\n"):
        row = dict(row, end_line=row["end_line"] - 1, excerpt=row["excerpt"][:-1])
    verify_excerpt(info[path], data, row)
    return dict(row, sha256=info[path]["sha256"])


def prediction(item, sha, files):
    rule = item["rule"]
    if rule == "model-interpretation":
        rule = CLASSES[item["description"]]
    return dict(
        rule=rule,
        path=item["path"],
        start=item["start_line"],
        end=item["end_line"],
        status=item["status"],
        resolved=resolve(item, sha, files),
    )


def trial(case, mode, journal, static, files, context, scan_ms):
    start = time.perf_counter()
    hybrid = mode.startswith("hybrid")
    provider = Replay(mode[-1])
    findings = static["findings"].copy() if mode == "static" or hybrid else []
    state = "completed" if static["status"] == "complete" else "partial"
    retries = 0
    if mode != "static":
        report = static if hybrid else dict(status="complete", sha=static["sha"], findings=[])
        job = journal.create(report, "frozen/" + case["id"], case["query"])["job"]
        result = execute(journal, job, provider, context, consent=True)
        findings += result["findings"]
        state = result["status"]
        retries = max(0, result["attempts"] - 1)
    preds = [
        dict(prediction(f, static["sha"], files), fix=assessment(case["id"], f)) for f in findings
    ]
    ms = (time.perf_counter() - start) * 1000 + (scan_ms if mode == "static" or hybrid else 0)
    return dict(
        case=case["id"],
        mode=mode,
        state=state,
        ms=round(ms, 3),
        predictions=preds,
        retries=retries,
        prompts=provider.prompts,
    )


def rank(rows, target):
    path, line = target
    return next(
        (
            i
            for i, r in enumerate(rows[:5], 1)
            if path == r["path"] and r["start_line"] <= line <= r["end_line"]
        ),
        None,
    )


def benchmark(case, encoder, journal, owner):
    snapshot, files = source(case)
    path, line = case["target"]
    start = time.perf_counter()
    static = analyze(snapshot, files)
    scan_ms = (time.perf_counter() - start) * 1000
    if static["status"] != "complete":
        raise RuntimeError("Incomplete scanner coverage")
    chunks, skips = prepare(snapshot, files, encoder.count)
    if skips:
        raise RuntimeError("Unexpected exclusion")
    # Six neutral decoys keep hit@5 meaningful even for single-file snapshots.
    index = Index(owner, "frozen/" + case["id"], snapshot["sha"], VERSION)
    info = static["files"].copy()
    for name, code in NOISE.items():
        files[name] = code.encode()
        info[name] = dict(path=name, lines=1, sha256=digest(files[name]))
    fixed = next(
        c for c in chunks if c["path"] == path and c["start_line"] <= line <= c["end_line"]
    )
    focus = case["query"]

    def retrieve(query):
        result = search(index, encoder, query, limit=5)
        return [screened(c, files, info) for c in result]

    def excerpt(_):
        return [screened(fixed, files, info)]

    try:
        index.replace(chunks + noise(encoder), encoder)
        ranks = {
            mode: rank(search(index, encoder, focus, mode, limit=5), case["target"])
            for mode in ("lexical", "semantic", "hybrid")
        }
        runs = [
            trial(
                case,
                mode,
                journal,
                static,
                files,
                retrieve if mode.startswith("hybrid") else excerpt,
                scan_ms,
            )
            for mode in TRIALS
        ]
        return dict(
            case=case["id"],
            sha=snapshot["sha"],
            ranks=ranks,
            scan_ms=round(scan_ms, 3),
            fixed=[fixed["start_line"], fixed["end_line"]],
        ), runs
    finally:
        index.purge()


@lru_cache(maxsize=1)
def noise(encoder):
    snap, files = source({"files": NOISE})
    chunks, skipped = prepare(snap, files, encoder.count)
    if skipped:
        raise RuntimeError("Unexpected decoy exclusion")
    return chunks


def trace(row):
    """Only low-cardinality counters are candidates for future telemetry."""
    return dict(
        mode=TRIALS.index(row["mode"]),
        completed=row["state"] == "completed",
        ms=round(float(row["ms"]), 2),
        retries=int(row["retries"]),
        findings=len(row["predictions"]),
    )


def aggregate(cases, rows):
    labels = {c["id"]: c["labels"] for c in CASES}
    return dict(
        metrics={mode: summary([r for r in rows if r["mode"] == mode], labels) for mode in TRIALS},
        hits={
            mode: sum(bool(c["ranks"][mode]) for c in cases)
            for mode in ("lexical", "semantic", "hybrid")
        },
        queries=len(cases),
    )


def passed(report):
    return report["queries"] == len(CASES) and all(
        group["completed"] == len(CASES)
        and group["failed"] == 0
        and group["resolved"] == group["citations"]
        and group["confirmed"]["fp"] == 0
        for group in report["metrics"].values()
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("outputs/evaluation.json"))
    parser.add_argument("--ci", action="store_true")
    args = parser.parse_args()
    lock = json.loads((ROOT / "freeze.json").read_text())
    if lock != freeze():
        raise SystemExit("Suite changed. Review inputs and version the freeze before running.")
    encoder = Encoder()
    cases, rows, failures = [], [], []
    owner = "evaluation-" + uuid4().hex
    with tempfile.TemporaryDirectory() as tmp:
        journal = Journal(Path(tmp) / "evaluation.db")
        for case in CASES:
            try:
                spec, runs = benchmark(case, encoder, journal, owner)
                cases.append(spec)
                rows.extend(runs)
            except Exception as exc:
                failures.append(dict(case=case["id"], error=type(exc).__name__))
                rows.extend(
                    dict(
                        case=case["id"],
                        mode=m,
                        state="failed",
                        predictions=[],
                        retries=0,
                        ms=0,
                        prompts=[],
                    )
                    for m in TRIALS
                )
    report = dict(
        freeze=lock,
        cases=cases,
        runs=rows,
        failures=failures,
        commit=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        **aggregate(cases, rows),
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print("Results", report["hits"], "of", len(cases), "failures", failures)
    for mode, group in report["metrics"].items():
        print(mode, group["combined"])
    if args.ci:
        payload = base64.b64encode(gzip.compress(canonical(report), mtime=0)).decode()
        for pos in range(0, len(payload), 1800):
            print("evaluation-data", payload[pos : pos + 1800])
    if not passed(report):
        raise SystemExit("Review failures, confirmed mismatches or unresolved evidence.")


if __name__ == "__main__":
    main()
