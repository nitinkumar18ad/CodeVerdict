"""End-to-end coverage of pinned imports, static signals and scoring policy v2."""

import json

import httpx
import pytest
from codeverdict.audit import cyclic_modules
from codeverdict.formats import check_text, text_format
from codeverdict.ingest import ingest
from codeverdict.scoring import WEIGHTS, score
from codeverdict.static import analyze
from test_archive import packed
from test_ingest import SHA, URL, fixture


def project(files, *, runner=None):
    api, _ = fixture(files)

    def respond(request):
        if request.url.host == "codeload.github.com":
            return httpx.Response(200, content=packed(files))
        return api.handle_request(request)

    seen = {}
    snap = ingest(URL, SHA, transport=httpx.MockTransport(respond), on_source=seen.__setitem__)
    if runner is None:

        def runner(ext, data):
            assert ext in {"jsx", "js", "ts", "tsx", "py", "manifest"}
            return dict(ruff=[], radon=[], gitleaks=[], eslint=[])

    return analyze(snap, seen, runner)


def test_all_categories_and_evidence():
    report = project(
        {
            "src/main.ts": b"/** Public entry */\nexport function main() { return 1 }",
            "src/next.ts": b"export function next() { return 0 }",
            "tests/main.test.ts": b'import {main} from "../src/main.js"; it("x",()=>main());',
            "README.md": b"# Sample\nA sample repository with an API.\nInstall, run, test.",
        }
    )
    quality = report["quality"]
    assert quality["policy"] == "v2" and quality["measured_weight"] == 100
    assert all(c["score"] is not None for c in quality["categories"].values())
    assert quality["categories"]["testing"]["score"] == 50
    assert quality["categories"]["documentation"]["score"] == 75
    assert report["assessment"]["untested_modules"] == ["src/next.ts"]
    assert report["assessment"]["local_imports"] == 1
    assert report["status"] == "complete"
    custom = dict(WEIGHTS, testing=25, security=0)
    result = score(
        report["findings"],
        report["measured_lines"],
        complete=True,
        weights=custom,
        ratios=report["ratios"],
    )
    assert result["overall"] < quality["overall"]


def test_missing_evidence_scores_zero_in_complete_repo():
    report = project(
        {
            "src/foo.js": b"export const foo = () => 0;",
            "tests/foo.test.js": b"// test('fake', () => {})",
        }
    )
    assert report["quality"]["categories"]["testing"]["score"] == 0
    assert report["quality"]["categories"]["documentation"]["score"] == 0
    assert report["assessment"]["test_files"] == []


def test_python_and_cycles():
    result = project(
        {
            "a.py": b'import b\ndef foo():\n    """A docstring."""\n    return 1',
            "b.py": b"import a",
            "tests/test_a.py": b"import a\ndef test_a():\n    assert a.foo() == 1",
        }
    )
    assert result["assessment"]["documented_functions"] == 1
    assert result["assessment"]["cyclic_modules"] == ["a.py", "b.py"]
    assert result["ratios"]["testing"] == {"met": 1, "total": 2}
    assert result["quality"]["categories"]["architecture"]["score"] == 90
    assert cyclic_modules({"x": ["y", "z"], "y": ["z"], "z": []}) == set()
    assert cyclic_modules({"x": ["y"], "y": ["z"], "z": ["x"], "other": ["x"]}) == {"x", "y", "z"}


def test_actual_structure_and_no_strings_or_comments():
    source = b"""
    export function Card({ list }) {
        const a = fetch("/x");
        const b = fetch("/x");
        for (const x of list) {
            for (const y of list) { fetch("/path"); }
        }
        list.sort();
        return <Ctx.Provider value={{list}} />;
    }"""
    result = project({"Card.tsx": source})
    assert {f["rule"] for f in result["findings"]} == {
        "nested-loop",
        "repeat-request",
        "render-sort",
        "request-in-loop",
        "provider-value",
    }
    assert all(f["status"] == "confirmed" for f in result["findings"])
    assert all(f["evidence"]["excerpt"] == "[REDACTED]" for f in result["findings"])
    assert "/path" not in json.dumps(result)
    other = project({"x.js": b"// fetch('/x')\nconst t = 'for(;;){for(;;){}}';"})
    assert not other["findings"]


def test_missing_scanner_results_cannot_pass():
    result = project({"x.py": b"import os"}, runner=lambda *_: {})
    assert result["quality"]["categories"]["security"]["score"] is None
    assert result["status"] == "partial" and result["quality"]["gate"] == "indeterminate"


def test_config_and_text_file_coverage():
    files = {
        "README.md": b"# Title\n### Nested",
        "index.html": b"<img src='x.png'>",
        "style.css": b"@import 'theme.css';",
        "migration.sql": b"SELECT * FROM demo",
        "docker-compose.yml": b"name: one\nname: two",
        "Dockerfile": b"FROM node:latest",
        "tsconfig.json": b'{// note\n"url": "https://example.com",}',
        "app.toml": b"invalid",
        "app.json": b'{"a":1,"a":2}',
        "install.sh": b"cd somewhere",
        "index.mjs": b"export function f(){}",
        "demo.cts": b"export const x = 1",
        "logo.svg": b'<svg viewBox="0 0 12 12"/>',
        "assets/logo.png": b"binary",
        ".gitkeep": b"",
    }
    report = project(files)
    assert len(report["files"]) == len(files) - 2
    assert {c["reason"] for c in report["exclusions"]} == {"directory placeholder", "binary asset"}
    assert sum(c["tool"] == "gitleaks" for c in report["checks"]) == len(files) - 2
    assert {f["rule"] for f in report["findings"]} == {
        "heading-jump",
        "missing-alt",
        "css-import",
        "select-all",
        "invalid-config",
        "floating-image",
        "shell-cd",
    }
    assert not report["rejected"]
    assert not any(f["path"] == "tsconfig.json" for f in report["findings"])


@pytest.mark.parametrize(
    "path,source",
    [
        ("Dockerfile.dev", "FROM scratch"),
        ("config.ini", "[Main]\nPort=5"),
        ("example.yml", "name: user\nmeta: {count: 3}"),
        ("demo.sh", "set -e\ncd dir"),
        (".dockerignore", "*.bin"),
        ("foo.sql", "-- SELECT * FROM demo"),
    ],
)
def test_supported_clean_text(path, source):
    assert text_format(path)
    assert not check_text(text_format(path), source)


@pytest.mark.parametrize("ext", ["tsx", "jsx", "js"])
def test_jsx_ampersands_are_text_and_preserve_source(ext):
    from codeverdict.parsing import parse, syntax_tree

    path = "src/Menu." + ext
    source = (
        'import link from "./link";\n'
        'export function Menu() { return <a href="/?style=abc&family=Sans;600&display=swap">'
        'Play & drift {link && link.name}</a> }\n'
        'export function Next() { return 1 }'
    ).encode()
    entry = parse(path, source)
    assert not entry["syntax_errors"]
    assert entry["imports"][0]["module"] == "./link"
    assert entry["symbols"][-1]["start_line"] == 3
    assert syntax_tree(path, source).end_byte == len(source)
    assert b"Play & drift" in source
    report = project({path: source, "README.md": b"# Menu\nInstall and run."})
    assert report["status"] == "complete"
    assert all(c["score"] is not None for c in report["quality"]["categories"].values())


def test_unrelated_jsx_syntax_errors_are_still_reported():
    from codeverdict.parsing import parse

    for bad in [b"<p>Play & drift {x & }</p>", b"<p>Play & drift</p> + ;"]:
        assert parse("broken.tsx", b"const Page = () => " + bad)["syntax_errors"]
