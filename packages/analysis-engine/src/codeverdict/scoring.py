"""Versioned scoring over verified evidence. Round only at presentation time."""

from fractions import Fraction

WEIGHTS = {
    "security": 20,
    "reliability": 20,
    "maintainability": 15,
    "performance": 15,
    "architecture": 10,
    "readability": 10,
    "testing": 5,
    "documentation": 5,
}
POINTS = {"critical": 40, "high": 15, "medium": 5, "low": 1, "info": 0}


def validate_weights(weights):
    if (
        not isinstance(weights, dict)
        or weights.keys() != WEIGHTS.keys()
        or any(type(v) is not int or v < 0 for v in weights.values())
        or sum(weights.values()) != 100
    ):
        raise ValueError("Supply all eight integer category weights totaling 100")
    return dict(weights)


def rounded(value):
    return int(value * 10 + Fraction(1, 2)) / 10


def score(findings, lines, *, complete, weights=None, ratios=None):
    """Accept only trusted verification results and fully measured line counts."""
    weights = validate_weights(WEIGHTS if weights is None else weights)
    penalties = {k: {} for k in weights}
    critical = False
    unresolved = False
    for item in findings:
        category = item["category"]
        if item["status"] != "confirmed":
            unresolved |= category == "security"
            continue
        severity = item["severity"]
        critical |= category == "security" and severity == "critical"
        key = (item["sha"], item["path"], item["rule"], item["start_line"])
        group = penalties[category]
        group[key] = max(group.get(key, 0), POINTS[severity])
    total = Fraction(0)
    coverage = 0
    categories = {}
    for name, weight in weights.items():
        count = lines.get(name)
        points = sum(penalties[name].values())
        value = None
        exact = None
        ratio = (ratios or {}).get(name)
        if ratio and name in {"testing", "documentation"}:
            if not (0 <= ratio["met"] <= ratio["total"] and ratio["total"] > 0):
                raise ValueError("Invalid repository measurement")
            exact = Fraction(100 * ratio["met"], ratio["total"])
        elif count and count > 0 and not (name == "security" and unresolved):
            exact = max(Fraction(0), 100 - Fraction(points * 1000, max(1000, count)))
        if exact is not None:
            coverage += weight
            total += exact * weight
            value = rounded(exact)
        categories[name] = dict(
            score=value,
            weight=weight,
            eligible_lines=count,
            penalty_points=points,
            confirmed=len(penalties[name]),
        )
    reasons = []
    if critical:
        reasons.append("confirmed_critical_security")
    if not complete:
        reasons.append("incomplete_required_checks")
    if unresolved:
        reasons.append("unresolved_security_alert")
    if not lines.get("security"):
        reasons.append("missing_security_coverage")
    gate = "fail" if critical else "indeterminate" if reasons else "pass"
    return dict(
        policy="v2" if ratios is not None else "v1",
        severity_points=POINTS.copy(),
        complexity_threshold=10,
        categories=categories,
        measured_weight=coverage,
        overall=rounded(total / coverage) if coverage else None,
        gate=gate,
        reasons=reasons,
    )
