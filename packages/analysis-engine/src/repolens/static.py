"""Normalize bounded scanner output. Neither tool messages nor file contents enter reports."""

import hashlib
import json
import subprocess
import uuid
from pathlib import PurePosixPath

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from repolens.ingest import ingest
from repolens.verification import finalize

IMAGE = "repolens-scanners:1"
VERSIONS = {"ruff": "0.13.0", "radon": "6.0.1", "eslint": "9.35.0", "gitleaks": "8.24.3"}
RULES = {
    "gitleaks": {"secret": "secret"},
    "ruff": {"F401": "unused-import", "F601": "duplicate-key", "F821": "undefined",
             "F841": "unused-local", "C901": "complexity"},
    "radon": {"complexity": "complexity"},
    "eslint": {"complexity": "complexity", "no-dupe-keys": "duplicate-key",
               "no-unreachable": "unreachable", "no-constant-condition": "constant",
               "no-debugger": "debugger"},
}
# category, severity, observation, impact, remediation
POLICY = {
    "secret": ("security", "high", "Possible credential detected", "Potential disclosure",
               "Review privately and rotate any exposed credential."),
    "complexity": ("maintainability", "medium", "Cyclomatic complexity exceeds 10",
                   "More paths need testing", "Extract independent branches and add tests."),
    "unused-import": ("readability", "low", "Unused import", "Unclear dependencies",
                      "Check side effects and remove the unnecessary import."),
    "unused-local": ("readability", "low", "Unused local variable", "Possible missing use",
                     "Use the result or remove the binding."),
    "duplicate-key": ("reliability", "medium", "Repeated key", "Earlier value may be lost",
                      "Keep one definition per key."),
    "undefined": ("reliability", "medium", "Unresolved name", "Possible runtime failure",
                  "Check spelling and define or import the name."),
    "unreachable": ("reliability", "medium", "Unreachable statement", "Skipped behavior",
                    "Review the preceding return or throw."),
    "constant": ("reliability", "medium", "Constant condition", "Branch may never run",
                 "Check the intended condition."),
    "debugger": ("maintainability", "low", "Debugger statement", "Unexpected pauses",
                 "Remove debugging statements from shipped code."),
}
ROWS = TypeAdapter(list[tuple[str, int, int, int | None]])


class Finding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: uuid.UUID
    sha: str
    path: str
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)
    rule: str
    category: str
    severity: str
    description: str
    impact: str
    suggested_fix: str
    evidence: dict[str, str]
    status: str = "suspected"
    provenance: list[dict[str, str]]


def sandbox(ext: str, source: bytes) -> dict:
    if ext not in {"py", "js", "jsx", "ts", "tsx", "manifest"}:
        raise ValueError("Unsupported file type")
    name = "repolens-" + uuid.uuid4().hex
    args = ["docker", "run", "--rm", "--pull=never", "--name", name, "--network=none",
            "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges",
            "--user=65532:65532", "--memory=512m", "--cpus=1", "--pids-limit=64",
            "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=16m", "-i", IMAGE, ext]
    try:
        proc = subprocess.run(args, input=source, capture_output=True, timeout=35, check=True)
        result = json.loads(proc.stdout)
        return result if isinstance(result, dict) else {}
    except subprocess.TimeoutExpired:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=5)
        raise


def normalize(tool, raw, source):
    rows = ROWS.validate_python(raw)
    if len(rows) > 2000:
        raise ValueError("Too many results")
    count = source.count(b"\n") + 1
    result = []
    for code, start, end, value in rows:
        rule = RULES[tool][code]
        if not 1 <= start <= end <= count:
            raise ValueError("Invalid line range")
        metric = rule == "complexity" and tool != "ruff"
        if metric != (value is not None) or (metric and value < 1):
            raise ValueError("Invalid metric")
        result.append((code, rule, start, end, value))
    return result


def analyze(snapshot: dict, sources: dict[str, bytes], runner=sandbox) -> dict:
    findings, metrics, coverage = {}, [], []
    revision = snapshot["sha"]
    missing = []
    unavailable = False
    for entry in snapshot["files"]:
        path = entry["path"]
        if path not in sources:
            if not entry.get('exclusion'):
                missing.append(path)
            continue
        data = sources[path]
        digest = hashlib.sha256(data).hexdigest()
        if digest != entry["sha256"]:
            raise ValueError("Snapshot digest mismatch")
        ext = PurePosixPath(path).suffix.lower()[1:] if "language" in entry else "manifest"
        tools = ["gitleaks"]
        if ext == "py":
            tools.extend(["ruff", "radon"])
        elif ext != "manifest":
            tools.append("eslint")
        try:
            result = {} if unavailable else runner(ext, data)
        except OSError:
            unavailable = True
            result = {}
        except (subprocess.SubprocessError, ValueError):
            result = {}
        for tool in tools:
            check = {"path": path, "tool": tool, "status": "failed"}
            coverage.append(check)
            try:
                rows = normalize(tool, result[tool], data)
            except (ValueError, KeyError, TypeError):
                continue
            check["status"] = "ok"
            for code, rule, start, end, value in rows:
                if value is not None:
                    metrics.append(dict(path=path, start_line=start, end_line=end,
                                        tool=tool, complexity=value))
                    if value <= 10:
                        continue
                key = (revision, path, rule, start)
                if key not in findings:
                    category, severity, description, impact, fix = POLICY[rule]
                    findings[key] = Finding(
                        id=uuid.uuid5(uuid.NAMESPACE_URL, json.dumps(key)), sha=revision,
                        path=path, rule=rule, start_line=start, end_line=end, category=category,
                        severity=severity, description=description, impact=impact,
                        suggested_fix=fix, provenance=[],
                        evidence={"sha256": digest, "excerpt": "[REDACTED]"},
                    )
                finding = findings[key]
                finding.end_line = max(end, finding.end_line)
                origin = {"tool": tool, "version": VERSIONS[tool], "rule": code}
                if origin not in finding.provenance:
                    finding.provenance.append(origin)
    failed = bool(missing) or any(c["status"] != "ok" for c in coverage)
    excluded = [{"path": f["path"], "reason": f["exclusion"]} for f in snapshot["files"]
                if f.get("exclusion")]
    status = "partial" if failed else "complete" if coverage else "empty"
    report = {"sha": revision, "status": status, "missing_sources": missing,
            "versions": VERSIONS, "checks": coverage, "exclusions": excluded,
            "metrics": metrics, "findings": [f.model_dump(mode="json") for f in findings.values()]}
    return finalize(report, snapshot, sources)


def review(url: str, ref: str | None = None) -> dict:
    sources = {}
    snapshot = ingest(url, ref, on_source=sources.__setitem__)
    return analyze(snapshot, sources)
