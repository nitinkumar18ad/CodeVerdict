"""Deterministic project measurements. Never import or execute the reviewed code."""

import hashlib
import re
from collections import Counter, defaultdict
from pathlib import PurePosixPath

from tree_sitter import Parser

from codeverdict.formats import check_text
from codeverdict.imports import dependencies
from codeverdict.parsing import GRAMMARS

RULES = {
    "nested-loop": (
        "performance",
        "medium",
        "Loop nested inside another loop",
        "Work can grow with both input sizes.",
        "Check input bounds and consider indexing.",
    ),
    "request-in-loop": (
        "performance",
        "medium",
        "Network request inside a loop",
        "The call may repeat for every item.",
        "Check for batching or caching.",
    ),
    "repeat-request": (
        "performance",
        "medium",
        "Repeated literal GET in one block",
        "Duplicate reads may increase latency.",
        "Consider reusing the first response.",
    ),
    "provider-value": (
        "performance",
        "low",
        "Context provider receives a new object literal",
        "A new identity can rerender consumers.",
        "Measure renders and consider a stable value.",
    ),
    "render-sort": (
        "performance",
        "low",
        "Sort call in a React component body",
        "Sorting may repeat on rerender.",
        "Profile and consider memoizing derived data.",
    ),
    "long-function": (
        "readability",
        "medium",
        "Function spans more than 80 lines",
        "Long functions can hide responsibilities.",
        "Extract a named helper and test it.",
    ),
    "generic-name": (
        "readability",
        "low",
        "Placeholder function name",
        "The name does not describe its task.",
        "Name the operation and its subject.",
    ),
    "duplicate-body": (
        "readability",
        "low",
        "Repeated nontrivial function body",
        "Copies may drift apart.",
        "Check whether these functions should share a helper.",
    ),
    "cycle": (
        "architecture",
        "medium",
        "Module belongs to a local import cycle",
        "Circular dependencies couple changes across modules.",
        "Move shared definitions into a lower-level module.",
    ),
    "coupling": (
        "architecture",
        "medium",
        "Module imports more than 12 local modules",
        "Changes can span many dependencies.",
        "Consider separating responsibilities.",
    ),
    "root-layout": (
        "architecture",
        "low",
        "More than 12 production modules in the root",
        "A flat layout can make navigation harder.",
        "Group related modules into packages.",
    ),
}
LOOPS = {"for_statement", "for_in_statement", "while_statement", "do_statement"}
FUNCTIONS = {
    "function_definition",
    "function_declaration",
    "function_expression",
    "arrow_function",
    "method_definition",
    "generator_function_declaration",
    "lambda",
}
GETS = {b"fetch", b"axios.get", b"requests.get", b"httpx.get", b"window.fetch"}
TEST_CALLS = {b"test", b"it", b"test.only", b"it.only", b"Deno.test", b"test.concurrent"}


def cyclic_modules(graph):
    """Iterative strongly connected components, including cycles longer than two hops."""
    seen, order, reverse = set(), [], defaultdict(list)
    for path, targets in graph.items():
        for target in targets:
            reverse[target].append(path)
    for start in graph:
        stack = [(start, False)]
        while stack:
            path, done = stack.pop()
            if done:
                order.append(path)
            elif path not in seen:
                seen.add(path)
                stack.append((path, True))
                stack.extend((p, False) for p in graph[path] if p not in seen)
    result = set()
    for start in reversed(order):
        if start not in seen:
            continue
        group, todo = set(), [start]
        while todo:
            path = todo.pop()
            if path in seen:
                seen.remove(path)
                group.add(path)
                todo.extend(reverse[path])
        if len(group) > 1:
            result.update(group)
    return result


def function_name(node):
    name = node.child_by_field_name("name")
    if name is None and node.parent and node.parent.type == "variable_declarator":
        name = node.parent.child_by_field_name("name")
    return name.text if name and name.end_byte - name.start_byte <= 100 else b""


def inspect_source(entry, data, bodies, record):
    path = entry["path"]
    language = entry["language"]
    tsx = path.lower().endswith((".tsx", ".jsx"))
    grammar = "tsx" if path.lower().endswith(".tsx") else language
    root = Parser(GRAMMARS[grammar]).parse(data).root_node
    calls = set()
    has_test = False
    public = documented = 0
    stack = [(root, 0, False)]
    while stack:
        node, depth, component = stack.pop()
        kind = node.type
        line = node.start_point.row + 1
        parent = node.parent
        if kind in FUNCTIONS:
            depth = 0
            name = function_name(node)
            component = tsx and name[:1].isupper()
            if kind == "function_definition" and name.startswith(b"test_"):
                has_test = True
            if name.lower() in {b"foo", b"bar", b"baz", b"func", b"temp", b"do_stuff", b"dostuff"}:
                record(path, "generic-name", line)
            body = node.child_by_field_name("body")
            span = node.end_point.row + 1 - line + 1
            if span > 80 and name:
                record(path, "long-function", line)
            if name and body and span >= 8 and 150 <= body.end_byte - body.start_byte <= 32768:
                key = (language, hashlib.sha256(body.text).digest())
                if key in bodies:
                    record(path, "duplicate-body", line)
                else:
                    bodies.add(key)
            owner = parent
            if parent and parent.type == "variable_declarator":
                owner = parent.parent.parent
            if language == "python" and parent and parent.type == "decorated_definition":
                owner = parent.parent
            if name and not name.startswith(b"_") and owner:
                if language == "python" and owner.type == "module":
                    public += 1
                    first = body.named_child(0) if body and body.named_child_count else None
                    documented += int(
                        bool(
                            first
                            and first.type == "expression_statement"
                            and first.named_child_count
                            and first.named_child(0).type == "string"
                        )
                    )
                elif owner.type == "export_statement":
                    public += 1
                    prev = owner.prev_named_sibling
                    documented += int(
                        bool(
                            prev
                            and prev.type == "comment"
                            and data[prev.start_byte : prev.start_byte + 3] == b"/**"
                        )
                    )
        elif kind in LOOPS:
            if depth:
                record(path, "nested-loop", line)
            depth += 1
        elif kind in {"call", "call_expression"}:
            callee = node.child_by_field_name("function")
            args = node.child_by_field_name("arguments")
            fn = callee.text if callee and callee.end_byte - callee.start_byte <= 128 else b""
            if fn in TEST_CALLS and args and args.named_child_count >= 2:
                has_test = True
            if component and fn.endswith(b".sort"):
                record(path, "render-sort", line)
            if fn in GETS and args:
                if depth:
                    record(path, "request-in-loop", line)
                if args.named_child_count == 1 and args.end_byte - args.start_byte <= 512:
                    arg = args.named_child(0)
                    if arg.type == "string" and arg.text.startswith((b"'", b'"')):
                        block = parent
                        for _ in range(6):
                            if not block or block.type in {
                                "statement_block",
                                "program",
                                "module",
                                "block",
                                *FUNCTIONS,
                            }:
                                break
                            block = block.parent
                        if block:
                            key = (fn, block.start_byte, arg.text[1:-1])
                            if key in calls:
                                record(path, "repeat-request", line)
                            calls.add(key)
        elif kind == "jsx_attribute" and parent and node.named_child_count == 2:
            name = parent.child_by_field_name("name")
            value = node.named_child(1)
            if (
                name
                and name.text.endswith(b".Provider")
                and node.named_child(0).text == b"value"
                and value.named_child_count
                and value.named_child(0).type == "object"
            ):
                record(path, "provider-value", line)
        stack.extend((child, depth, component) for child in reversed(node.named_children))
    return has_test, public, documented


def test_name(path):
    file = PurePosixPath(path.lower())
    return bool(
        {"test", "tests", "__tests__", "spec", "e2e"}.intersection(file.parts[:-1])
        or re.search(r"(^test_|_test$|\.(spec|test)$|^tests?$)", file.stem)
    )


def test_evidence(production, tests, graph):
    # Only accept a unique sibling name or a resolved direct import.
    names = defaultdict(list)
    for path in sorted(production):
        names[PurePosixPath(path).stem.lower()].append(path)
    covered = set()
    for path in tests:
        covered.update(production.intersection(graph[path]))
        file = PurePosixPath(path)
        base = re.sub(r"^test_|_test$|\.(spec|test)$", "", file.stem.lower())
        matches = names[base]
        nearby = [p for p in matches if PurePosixPath(p).parent == file.parent]
        if len(nearby or matches) == 1:
            covered.update(nearby or matches)
    return covered


def readme_checks(sources):
    paths = {p.lower(): p for p in sources if "/" not in p}
    readme = paths.get("readme.md") or paths.get("readme.markdown")
    text = sources[readme].decode().lower() if readme else ""
    return {
        "README with a title and description": bool(
            re.search(r"^#\s+\S", text, re.M) and re.search(r"^[\w].{15,}", text, re.M)
        ),
        "Setup instructions": bool(
            re.search(r"\b(install|installation|setup|getting started|prerequisites)\b", text)
        ),
        "How to run": bool(re.search(r"\b(run|usage|start|quickstart|serve)\b", text)),
        "How to test": bool(re.search(r"\b(tests?|testing|pytest|vitest|jest)\b", text)),
    }


def audit(snapshot, sources, complete):
    """Return only counts, repository paths, and locations of fixed rule observations."""
    entries = {f["path"]: f for f in snapshot["files"] if f["path"] in sources}
    code = {p: f for p, f in entries.items() if f.get("language")}
    observed, checks, bodies, tests = [], [], set(), set()
    counts = Counter()
    api_count = docs_count = 0
    formats = Counter()
    lines = Counter()
    invalid = False

    def record(path, rule, line):
        if counts[path] < 100:
            observed.append((path, rule, line))
            counts[path] += 1

    for path, entry in entries.items():
        data = sources[path]
        kind = entry.get("format") or entry.get("language")
        if not kind:
            continue
        formats[kind] += 1
        size = sum(bool(line.strip()) for line in data.split(b"\n"))
        check = dict(path=path, tool="codeverdict-" + kind, status="ok")
        checks.append(check)
        if path in code:
            if entry.get("syntax_errors"):
                check["status"] = "failed"
                invalid = True
                continue
            found, public, documented = inspect_source(entry, data, bodies, record)
            if found and (test_name(path) or kind == "python"):
                tests.add(path)
            if not test_name(path):
                api_count += public
                docs_count += documented
            lines["performance"] += size
            lines["architecture"] += size
            if kind != "python":
                lines["readability"] += size
        else:
            for rule, line in check_text(kind, data.decode()):
                record(path, rule, line)
            for category in {
                "html": ["readability", "reliability"],
                "svg": ["reliability", "maintainability"],
                "sql": ["performance"],
                "css": ["maintainability", "performance"],
                "markdown": ["readability"],
                "dockerfile": ["reliability", "maintainability"],
                "shell": ["reliability"],
                "properties": ["maintainability"],
                "ignore": ["maintainability"],
                "requirements": ["maintainability"],
                "lockfile": ["maintainability"],
            }.get(kind, ["reliability"]):
                lines[category] += size

    graph = {p: dependencies(f, code.keys()) for p, f in code.items()}
    cyclic = cyclic_modules(graph)
    for path, targets in graph.items():
        first = next(iter(code[path].get("imports", [])), {}).get("start_line", 1)
        if path in cyclic:
            record(path, "cycle", first)
        if len(targets) > 12:
            record(path, "coupling", first)
    production = {
        p
        for p in code
        if sources[p].strip()
        and not test_name(p)
        and p not in tests
        and not p.endswith(".d.ts")
        and "generated" not in PurePosixPath(p).parts
    }
    flat = sorted(p for p in production if "/" not in p)
    if len(flat) > 12:
        record(flat[0], "root-layout", 1)
    evidence = {
        "formats": dict(formats),
        "modules": len(code),
        "local_imports": sum(map(len, graph.values())),
        "cyclic_modules": sorted(cyclic),
        "test_files": sorted(tests),
        "public_functions": api_count,
        "documented_functions": docs_count,
    }
    ratios = {}
    if complete and not invalid and production:
        matched = test_evidence(production, tests, graph)
        evidence["untested_modules"] = sorted(production - matched)
        ratios["testing"] = {"met": len(matched), "total": len(production)}
        readme = readme_checks(sources)
        evidence["readme"] = readme
        # README checks and API comment coverage have equal weight when APIs exist.
        units = api_count or 1
        ratios["documentation"] = {
            "met": sum(readme.values()) * units + 4 * docs_count,
            "total": 4 * units + 4 * api_count,
        }
    if invalid:
        for category in ("architecture", "performance", "readability"):
            lines.pop(category, None)
    return checks, observed, dict(lines), evidence, ratios
