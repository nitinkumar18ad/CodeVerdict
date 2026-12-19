"""Bind scanner results and context windows to immutable source bytes."""

from collections import Counter
from hashlib import sha256

from codeverdict.scoring import score

COVERAGE = {
    "ruff": {"reliability", "readability", "maintainability"},
    "radon": {"maintainability"},
    "eslint": {"reliability", "maintainability"},
    "gitleaks": {"security"},
}


def verify_excerpt(entry, data, row):
    if entry["path"] != row["path"] or sha256(data).hexdigest() != entry["sha256"]:
        raise ValueError("Foreign source")
    start, end = row["start_line"], row["end_line"]
    lines = data.decode().split("\n")
    if data.endswith(b"\n"):
        lines.pop()
    if not 1 <= start <= end <= len(lines):
        raise ValueError("Invalid source range")
    excerpt = "\n".join(lines[start - 1 : end])
    if not excerpt.strip() or row["excerpt"] != excerpt:
        raise ValueError("Citation does not resolve")
    return sha256(excerpt.encode()).hexdigest()


def finalize(report, snapshot, sources):
    """Internal boundary. Only called on freshly normalized trusted tool output."""
    files = {}
    measured = Counter(report.pop("additional_lines", {}))
    incomplete = set()
    checked = {(c["path"], c["tool"]) for c in report["checks"] if c["status"] == "ok"}
    for item in snapshot["files"]:
        path = item["path"]
        if path not in sources and item.get("exclusion"):
            continue
        language = item.get("language")
        tools = ["gitleaks"]
        if language:
            tools.extend(["ruff", "radon"] if language == "python" else ["eslint"])
        data = sources.get(path, b"")
        count = sum(bool(line.strip()) for line in data.split(b"\n"))
        if language:
            for name in set.union(*(COVERAGE[t] for t in tools)):
                measured[name] += count
        elif item.get("format"):
            measured["security"] += count
        if item.get("syntax_errors") and "assessment" in report:
            incomplete.update({"readability", "architecture", "performance", "documentation",
                               "testing"})
        for tool in tools:
            if (path, tool) not in checked or (item.get("syntax_errors") and tool != "gitleaks"):
                incomplete.update(COVERAGE[tool])
        if path in sources:
            files[path] = dict(
                path=path,
                sha256=item["sha256"],
                blob=item.get("sha"),
                lines=data.count(b"\n") + int(bool(data) and not data.endswith(b"\n")),
                nonblank=count,
            )
    metrics = Counter()
    for metric in report["metrics"]:
        key = (metric["path"], metric["start_line"])
        metrics[key] = max(metrics[key], metric["complexity"])
    verified = []
    rejected = []
    for f in report["findings"]:
        path = f["path"]
        info = files[path]
        start, end = f["start_line"], f["end_line"]
        if (
            f["sha"] != snapshot["sha"]
            or f["evidence"]["sha256"] != info["sha256"]
            or not 1 <= start <= end <= info["lines"]
        ):
            rejected.append({"id": f["id"], "reason": "invalid_evidence"})
            incomplete.add(f["category"])
            continue
        f["context"] = []
        f["fix_status"] = "untested"
        if f["rule"] == "missing-data-low":
            reason = "Local data-flow hint. Check upstream guards and intended fallback behavior."
        elif f["rule"] == "secret":
            reason = "Detector match only. Requires independent confirmation."
        elif f["rule"] == "complexity" and (path, start) in metrics and metrics[path, start] <= 10:
            rejected.append({"id": f["id"], "reason": "contradictory_measurement"})
            incomplete.add("maintainability")
            continue
        elif f["category"] in incomplete:
            reason = "Required checks incomplete. No penalty applied."
        elif f["rule"] == "complexity" and metrics.get((path, start), 0) <= 10:
            reason = "No matching complexity measurement above 10."
            incomplete.add("maintainability")
        else:
            f["status"] = "confirmed"
            reason = "Mapped scanner rule on a verified blob and valid source range."
            if f["rule"] == "complexity":
                reason = f"Measured complexity {metrics[path, start]} exceeds 10."
        f["verification_reason"] = reason
        verified.append(f)
    if incomplete or rejected:
        report["status"] = "partial" if report["checks"] else "empty"
    report.update(
        files=files,
        findings=verified,
        rejected=rejected,
        incomplete_categories=sorted(incomplete),
        measured_lines={k: v for k, v in measured.items() if k not in incomplete},
    )
    report["quality"] = score(
        verified, report["measured_lines"], complete=report["status"] == "complete",
        ratios=report.get("ratios"),
    )
    return report
