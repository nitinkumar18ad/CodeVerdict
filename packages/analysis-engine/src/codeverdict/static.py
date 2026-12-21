"""Normalize bounded scanner output. Neither tool messages nor file contents enter reports."""

import hashlib
import json
import os
import subprocess
import uuid
from collections import Counter
from pathlib import Path, PurePosixPath

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from codeverdict import audit, formats
from codeverdict.ingest import ingest
from codeverdict.verification import finalize

IMAGE = "codeverdict-scanners:1"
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


def scanner_environment():
    # Do not pass OAuth, database or provider secrets even to the Docker CLI.
    allowed = {
        "PATH", "HOME", "USERPROFILE", "SYSTEMROOT", "TEMP", "TMP", "WINDIR", "PATHEXT",
        "PROGRAMDATA", "APPDATA", "LOCALAPPDATA", "XDG_RUNTIME_DIR", "LANG",
    }
    return {k:v for k,v in os.environ.items() if k.upper() in allowed or k.startswith("DOCKER_")}


def scanner_limits(cgroup=Path("/sys/fs/cgroup")):
    """Use container-wide quotas by default, including all non-Sandbox workers."""
    standard = ["--memory=512m", "--cpus=1", "--pids-limit=64"]
    if os.getenv("CODEVERDICT_VERCEL_SANDBOX") != "1":
        return standard
    kind = cgroup / "cgroup.type"
    if not kind.exists() or kind.read_text().strip() not in {"threaded", "domain threaded"}:
        return standard

    # The threaded cgroup in a Vercel microVM rejects Docker's CFS and memory
    # quotas. Bind to one allowed CPU and cap process data, time and PID usage.
    # V8's JIT reserves a large address range even when linting tiny files.
    first = (cgroup / "cpuset.cpus.effective").read_text().strip().split(",")[0].split("-")[0]
    if not first.isascii() or not first.isdecimal():
        raise RuntimeError("No usable CPU in the scanner cgroup")
    return [
        "--cpuset-cpus=" + first, "--pids-limit=64",
        "--ulimit", "data=402653184:402653184",
        "--ulimit", "cpu=25:25", "--ulimit", "core=0:0",
        "--env", "NODE_OPTIONS=--jitless --max-old-space-size=224",
    ]


def sandbox(ext: str, source: bytes) -> dict:
    if ext not in {"py", "js", "jsx", "ts", "tsx", "manifest"}:
        raise ValueError("Unsupported file type")
    name = "codeverdict-" + uuid.uuid4().hex
    args = ["docker", "run", "--rm", "--pull=never", "--name", name, "--network=none",
            "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges",
            "--user=65532:65532", *scanner_limits(),
            "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=16m", "-i", IMAGE, ext]
    try:
        proc = subprocess.run(args, input=source, capture_output=True, timeout=35, check=True,
                              env=scanner_environment())
        result = json.loads(proc.stdout)
        return result if isinstance(result, dict) else {}
    except subprocess.TimeoutExpired:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=5,
                       env=scanner_environment())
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
        ext = {"mjs": "js", "cjs": "js", "mts": "ts", "cts": "ts"}.get(ext, ext)
        for start, end in entry.get("missing_data", []):
            key = (revision, path, "missing-data-low", start)
            findings[key] = Finding(
                id=uuid.uuid5(uuid.NAMESPACE_URL, json.dumps(key)), sha=revision, path=path,
                start_line=start, end_line=end, rule="missing-data-low",
                category="reliability", severity="medium",
                description="Missing data may be classified as low risk",
                impact="A numeric fallback for an empty collection feeds a low classification.",
                suggested_fix="Check for missing observations before scoring. Return an explicit "
                              "insufficient-data result and test empty and partial inputs.",
                provenance=[{"tool":"codeverdict","version":"1","rule":"missing-data-low"}],
                evidence={"sha256":digest,"excerpt":"[REDACTED]"},
            )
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
    reasons = Counter(f["reason"] for f in excluded)
    limited = {
        "oversized": reasons["oversized"],
        "file_limit": reasons["review file limit"],
        "byte_limit": reasons["review byte limit"],
        "incomplete_tree": snapshot.get("incomplete_tree", False),
    }
    details = {}
    # Repository metrics require a pinned inventory, unlike isolated scanner snippets.
    if snapshot.get("tree") and sources:
        checks, observations, lines, evidence, ratios = audit.audit(
            snapshot, sources, not missing and not any(limited.values())
        )
        coverage.extend(checks)
        failed |= any(c["status"] != "ok" for c in checks)
        details.update(assessment=evidence, ratios=ratios, additional_lines=lines)
        metadata = {entry["path"]: entry for entry in snapshot["files"]}
        policy = audit.RULES | formats.RULES
        for path, rule, start in observations:
            key = (revision, path, rule, start)
            category, severity, description, impact, fix = policy[rule]
            findings[key] = Finding(
                id=uuid.uuid5(uuid.NAMESPACE_URL, json.dumps(key)), sha=revision,
                path=path, rule=rule, start_line=start, end_line=start, category=category,
                severity=severity, description=description, impact=impact, suggested_fix=fix,
                provenance=[{"tool": "codeverdict", "version": "2", "rule": rule}],
                evidence={"sha256": metadata[path]["sha256"], "excerpt": "[REDACTED]"},
            )
    status = "partial" if failed or any(limited.values()) else "complete" if coverage else "empty"
    report = {"sha": revision, "status": status, "missing_sources": missing,
            "versions": VERSIONS, "checks": coverage, "exclusions": excluded,
            "metrics": metrics, "findings": [f.model_dump(mode="json") for f in findings.values()]}
    if details:
        report.update(details)
        report["versions"] = dict(VERSIONS, codeverdict="2")
    if any(limited.values()):
        report["size_limits"] = limited
    return finalize(report, snapshot, sources)


def review(url: str, ref: str | None = None) -> dict:
    sources = {}
    snapshot = ingest(url, ref, on_source=sources.__setitem__)
    return analyze(snapshot, sources)
