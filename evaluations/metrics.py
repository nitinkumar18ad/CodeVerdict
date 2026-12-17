"""One-to-one evidence matching and aggregate counts, independent of execution."""

from collections import Counter
from math import ceil
from statistics import median


def resolve(item, sha, files):
    from hashlib import sha256

    path = item["path"]
    if item["sha"] != sha or path not in files:
        return False
    data = files[path]
    evidence = item["evidence"]
    start, end = item["start_line"], item["end_line"]
    lines = data.decode().splitlines()
    if evidence["sha256"] != sha256(data).hexdigest() or not 1 <= start <= end <= len(lines):
        return False
    excerpt = "\n".join(lines[start - 1 : end])
    return bool(excerpt.strip()) and (
        item["rule"] != "model-interpretation"
        or evidence.get("excerpt_sha256") == sha256(excerpt.encode()).hexdigest()
    )


def grade(labels, predictions):
    """Maximum bipartite matching. Prefer confirmed findings for duplicate claims."""
    owners = {}

    def place(i, seen):
        p = predictions[i]
        if not p["resolved"]:
            return False
        for j, (rule, path, start, end) in enumerate(labels):
            if j in seen or (rule, path) != (p["rule"], p["path"]):
                continue
            if start > p["end"] or end < p["start"]:
                continue
            seen.add(j)
            if j not in owners or place(owners[j], seen):
                owners[j] = i
                return True
        return False

    for i in sorted(range(len(predictions)), key=lambda i: predictions[i]["status"] != "confirmed"):
        place(i, set())
    return dict(
        tp=len(owners),
        fp=len(predictions) - len(owners),
        fn=len(labels) - len(owners),
        unmatched=[label[0] for j, label in enumerate(labels) if j not in owners],
        extra=[p["rule"] for i, p in enumerate(predictions) if i not in owners.values()],
    )


def ratio(n, d):
    return round(n / d, 4) if d else None


def counts(rows, labels, status=None):
    tp = fp = fn = clean = false_alerts = 0
    missed = Counter()
    extra = Counter()
    for row in rows:
        expected = labels[row["case"]]
        pred = [p for p in row["predictions"] if not status or p["status"] == status]
        scored = grade(expected, pred)
        tp += scored["tp"]
        fp += scored["fp"]
        fn += scored["fn"]
        missed.update(scored["unmatched"])
        extra.update(scored["extra"])
        if not expected:
            clean += 1
            false_alerts += bool(pred)
    return dict(
        tp=tp,
        fp=fp,
        fn=fn,
        precision=ratio(tp, tp + fp),
        recall=ratio(tp, tp + fn),
        f1=ratio(2 * tp, 2 * tp + fp + fn),
        clean=clean,
        false_alerts=false_alerts,
        fpr=ratio(false_alerts, clean),
        missed=dict(missed),
        extra=dict(extra),
    )


def summary(rows, labels):
    complete = [r for r in rows if r["state"] == "completed"]
    times = sorted(r["ms"] for r in complete)
    preds = [p for r in complete for p in r["predictions"]]
    assessed = [p["fix"] for p in preds if p.get("fix") is not None]
    return dict(
        completed=len(complete),
        failed=len(rows) - len(complete),
        median_ms=round(median(times), 2) if times else None,
        p95_ms=times[ceil(0.95 * len(times)) - 1] if times else None,
        combined=counts(complete, labels),
        confirmed=counts(complete, labels, "confirmed"),
        suspected=counts(complete, labels, "suspected"),
        resolved=sum(p["resolved"] for p in preds),
        citations=len(preds),
        unassessed_fixes=len(preds) - len(assessed),
        assessed_fixes=len(assessed),
        correct_fixes=sum(assessed) if assessed else None,
        human_support=None,
        retries=sum(r["retries"] for r in rows),
        billed_input_tokens=0,
        billed_output_tokens=0,
        usd=0,
        usd_per_complete=ratio(0, len(complete)),
    )
