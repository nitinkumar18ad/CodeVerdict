import hashlib
import json

import pytest
from codeverdict.scoring import WEIGHTS, score
from codeverdict.static import analyze
from codeverdict.verification import verify_excerpt
from codeverdict_api import review as cli


def finding(**changes):
    return dict(
        dict(
            sha="a" * 40,
            path="a.py",
            rule="example",
            start_line=1,
            end_line=1,
            category="reliability",
            severity="high",
            status="confirmed",
        ),
        **changes,
    )


def test_spec_and_duplicates():
    result = score(
        [finding(), finding(end_line=3), finding(status="suspected")],
        {"security": 2000, "reliability": 2000},
        complete=True,
    )
    assert result["overall"] == 96.3 and result["measured_weight"] == 40
    assert result["categories"]["reliability"]["score"] == 92.5
    assert result["categories"]["testing"]["score"] is None
    assert result["gate"] == "pass"


def test_gate_independent_of_weights():
    weights = dict(WEIGHTS, security=0, reliability=40)
    issue = finding(category="security", severity="critical")
    result = score([issue], {"reliability": 1000}, complete=False, weights=weights)
    assert result["overall"] == 100 and result["gate"] == "fail"
    issue["status"] = "suspected"
    result = score([issue], {"security": 20}, complete=True)
    assert result["gate"] == "indeterminate" and result["overall"] is None


@pytest.mark.parametrize(
    "weights",
    [
        {},
        dict(WEIGHTS, reliability=21),
        dict(WEIGHTS, architecture=-1, documentation=16),
        dict(WEIGHTS, testing=5.0),
    ],
)
def test_invalid_weights(weights):
    with pytest.raises(ValueError):
        score([], {}, complete=True, weights=weights)


def test_floor_and_zero_coverage():
    issues = [finding(start_line=n) for n in range(1, 20)]
    assert score(issues, {"reliability": 40}, complete=True)["overall"] == 0
    result = score([], {"security": 0}, complete=True)
    assert result["overall"] is None and result["gate"] == "indeterminate"


def fixture(data=b"import os\n\npass\n", **changes):
    return dict(
        dict(path="a.py", sha256=hashlib.sha256(data).hexdigest(), language="python"), **changes
    )


def test_citation():
    data = b"import os\n\npass\n"
    row = dict(path="a.py", start_line=1, end_line=1, excerpt="import os")
    assert verify_excerpt(fixture(), data, row) == hashlib.sha256(b"import os").hexdigest()
    for change in (
        dict(path="b.py"),
        dict(start_line=0),
        dict(end_line=4),
        dict(excerpt="import random"),
    ):
        with pytest.raises(ValueError):
            verify_excerpt(fixture(), data, dict(row, **change))
    with pytest.raises(ValueError):
        verify_excerpt(fixture(), b"modified", row)


def scan(**overrides):
    output = dict(ruff=[["F401", 1, 1, None]], radon=[], gitleaks=[])
    output.update(overrides)
    return analyze(
        dict(sha="a" * 40, files=[fixture()]),
        {"a.py": b"import os\n\npass\n"},
        runner=lambda *_: output,
    )


def test_mapped_rules():
    report = scan()
    assert report["findings"][0]["status"] == "confirmed"
    assert report["quality"]["categories"]["readability"]["score"] == 99
    assert report["measured_lines"]["readability"] == 2
    assert "import os" not in json.dumps(report)
    assert scan(ruff=None)["quality"]["gate"] == "indeterminate"
    assert scan(gitleaks=None)["quality"]["categories"]["security"]["score"] is None
    assert scan(gitleaks=[["secret", 1, 1, None]])["quality"]["gate"] == "indeterminate"
    assert scan(ruff=[["C901", 1, 1, None]])["findings"][0]["status"] == "suspected"


def test_reject_phantom_line():
    report = scan(ruff=[["F401", 4, 4, None]])
    assert not report["findings"] and report["rejected"]
    assert report["quality"]["gate"] == "indeterminate"


def test_conflicting_complexity():
    report = scan(ruff=[["C901", 1, 1, None]], radon=[["complexity", 1, 3, 8]])
    assert not report["findings"]
    assert report["rejected"][0]["reason"] == "contradictory_measurement"
    assert report["quality"]["categories"]["maintainability"]["score"] is None


def test_complexity_single_penalty():
    report = scan(ruff=[["C901", 1, 1, None]], radon=[["complexity", 1, 3, 12]])
    assert len(report["findings"]) == 1
    assert report["quality"]["categories"]["maintainability"]["penalty_points"] == 5


@pytest.mark.parametrize(("style", "missing"), [("text", False), ("json", True)])
def test_cli(style, missing, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli.Path, "home", lambda: tmp_path)
    report = scan(gitleaks=None if missing else [])
    monkeypatch.setattr(cli, "review", lambda *_: report)
    weights = tmp_path / "weights.json"
    weights.write_text(json.dumps(dict(WEIGHTS, readability=20, architecture=0)))
    args = [
        "codeverdict-review",
        "start",
        "https://github.com/a/b",
        "--format",
        style,
        "--weights",
        str(weights),
    ]
    monkeypatch.setattr(cli.sys, "argv", args)
    assert cli.main() == (2 if missing else 0)
    output = capsys.readouterr().out
    if missing:
        assert json.loads(output)["static"]["quality"]["gate"] == "indeterminate"
    else:
        assert "Gate pass" in output and "confirmed" in output and "75%" in output
