"""Only allow extra restrictions. Existing safety gates always apply."""

import re

from codeverdict.scoring import POINTS
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    minimum_score: int = Field(default=0, ge=0, le=100)
    minimum_coverage: int = Field(default=0, ge=0, le=100)
    block_severity: str = Field(default="off", pattern="^(critical|high|medium|low|off)$")


def current(db, owner):
    value = db.scalar(text("SELECT rules FROM web_rules WHERE owner=:o"), {"o": owner})
    return Policy.model_validate_json(value) if value else Policy()


def evaluate(report, config):
    quality = report["quality"]
    rules = Policy.model_validate(config)
    quality["rules"] = rules.model_dump()
    reasons = []
    if rules.minimum_score and (
        quality["overall"] is None or quality["overall"] < rules.minimum_score
    ):
        reasons.append("minimum_score")
    if quality["measured_weight"] < rules.minimum_coverage:
        reasons.append("minimum_coverage")
    if rules.block_severity != "off" and any(
        f["status"] == "confirmed" and POINTS[f["severity"]] >= POINTS[rules.block_severity]
        for f in report["findings"]
    ):
        reasons.append("blocked_severity")
    if reasons:
        quality["gate"] = "fail"
        quality["reasons"].extend(reasons)


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    finding_id: str | None = Field(default=None, max_length=64)


def answer(report, query):
    """Extract from trusted report fields only. No prompt or source is executed."""

    def tokens(value):
        return set(re.findall(r"[a-z0-9]+", value.lower()))

    terms = tokens(query.question) - set(
        "how do i can we the is a an to in why this and or what are where me please of for".split()
    )
    if not terms:
        raise ValueError("Ask about a finding")
    generic = set("findings issues problems fix fixes review show explain all should first".split())
    search = terms - generic
    ranked = []
    for f in report["findings"]:
        if f["sha"] != report["sha"] or (query.finding_id and query.finding_id != f["id"]):
            continue
        keys = (
            "description",
            "rule",
            "path",
            "severity",
            "category",
            "status",
            "suggested_fix",
            "impact",
        )
        matches = search & tokens(" ".join(f[k] for k in keys))
        if matches or not search or (query.finding_id and terms & generic):
            ranked.append((len(matches), POINTS[f["severity"]], f))
    ranked.sort(key=lambda x: x[:2], reverse=True)
    citations = [
        dict(
            id=f["id"],
            sha=f["sha"],
            path=f["path"],
            start=f["start_line"],
            end=f["end_line"],
            digest=f["evidence"]["sha256"],
            text=f"{f['status'].capitalize()}: "
            f"{f['description']}. {f['impact']}. {f['suggested_fix']}",
        )
        for _, _, f in ranked[:3]
    ]
    return {
        "citations": citations,
        "message": "From this review"
        if citations
        else "No matching evidence in this review. Try a file name or rule.",
    }
