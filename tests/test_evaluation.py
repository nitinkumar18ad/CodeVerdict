import json
from hashlib import sha256

from codeverdict.journal import Journal
from codeverdict.retrieval import prepare
from codeverdict.static import analyze

from evaluations.metrics import counts, grade, resolve, summary
from evaluations.run import CASES, ROOT, TRIALS, freeze, rank, screened, source, trace, trial


def test_matching():
    labels = [("a", "p", 1, 1), ("a", "p", 2, 2)]
    wide = dict(rule="a", path="p", status="confirmed", start=1, end=2, resolved=True)
    first = dict(wide, end=1)
    assert grade(labels, [wide, first])["tp"] == 2
    assert grade(labels, [first, first])["fp"] == 1
    for invalid in [
        dict(first, path="x"),
        dict(first, rule="b"),
        dict(first, resolved=False),
        dict(first, start=3, end=4),
    ]:
        assert grade(labels, [invalid])["fn"] == 2
    row = dict(case="x", predictions=[wide, first], ms=4, state="completed", retries=0)
    result = summary([row, dict(row, state="partial")], {"x": []})
    assert result["combined"]["fpr"] == 1 and result["combined"]["false_alerts"] == 1
    assert result["combined"]["recall"] is None and result["failed"] == 1
    assert counts([], {}, None)["precision"] is None
    assert (
        rank(
            [dict(path="x", start_line=1, end_line=1)] * 5
            + [dict(path="p", start_line=1, end_line=2)],
            ["p", 1],
        )
        is None
    )


def test_citation_integrity():
    files = {"p": b"one\ntwo"}
    item = dict(
        start_line=1,
        end_line=1,
        path="p",
        sha="rev",
        rule="model-interpretation",
        evidence=dict(
            sha256=sha256(files["p"]).hexdigest(), excerpt_sha256=sha256(b"one").hexdigest()
        ),
    )
    assert resolve(item, "rev", files)
    assert not resolve(item, "old", files)
    assert not resolve(item, "rev", {"p": b"one"})
    assert not resolve(dict(item, end_line=2), "rev", files)
    assert not resolve(dict(item, start_line=0), "rev", files)


def test_freeze_and_replay(tmp_path):
    assert freeze() == json.loads((ROOT / "freeze.json").read_text())
    assert len(set(c["id"] for c in CASES)) == len(CASES)
    journal = Journal(tmp_path / "replay.db")

    def clean(*args):
        return dict(gitleaks=[], radon=[], ruff=[], eslint=[])

    for case in CASES:
        snapshot, files = source(case)
        assert all(not f["syntax_errors"] for f in snapshot["files"])
        report = analyze(snapshot, files, clean)
        parts, skips = prepare(snapshot, files, len, clean)
        assert not skips
        context = [screened(c, files, report["files"]) for c in parts]
        path, line = case["target"]
        target = next(
            c for c in context if c["path"] == path and c["start_line"] <= line <= c["end_line"]
        )
        for mode in TRIALS[1:]:
            selected = context if mode.startswith("hybrid") else [target]

            def retrieve(_, rows=selected, target=target):
                return rows[:8] if target in rows[:8] else [target]

            row = trial(case, mode, journal, report, files, retrieve, 0)
            assert row["state"] == "completed"
            assert all(p["resolved"] and p["status"] == "suspected" for p in row["predictions"])
            assert "CANARY" not in json.dumps(row)
            if case["id"] == "fallback":
                assert bool(row["predictions"]) == mode.startswith("hybrid")
            if case["id"] == "zero" and mode.endswith("A"):
                assert row["predictions"][0]["fix"]
            safe = trace(dict(row, secret="CANARY", prompt="CANARY"))
            assert set(safe) == {"mode", "completed", "ms", "retries", "findings"}
            assert "CANARY" not in json.dumps(safe)


def test_published_results():
    from evaluations.run import aggregate, passed, source

    report = json.loads((ROOT / "results.json").read_text())
    # Historical results remain bound to the exact runner that produced them.
    published = json.loads((ROOT / "freeze.v1.json").read_text())
    assert report["freeze"] == published
    assert freeze() == dict(published, runner=freeze()["runner"])
    assert passed(report) and not report["failures"]
    assert len(report["runs"]) == len(CASES) * len(TRIALS)
    assert {(r["case"], r["mode"]) for r in report["runs"]} == {
        (c["id"], mode) for c in CASES for mode in TRIALS
    }
    for k, v in aggregate(report["cases"], report["runs"]).items():
        assert report[k] == v
    expected = {c["id"]: source(c) for c in CASES}
    assert {c["case"]: c["sha"] for c in report["cases"]} == {
        name: snap["sha"] for name, (snap, _) in expected.items()
    }
    for row in report["runs"]:
        _, files = expected[row["case"]]
        assert row["state"] == "completed"
        for hit in row["predictions"]:
            assert hit["resolved"]
            assert 1 <= hit["start"] <= hit["end"] <= len(files[hit["path"]].splitlines())
