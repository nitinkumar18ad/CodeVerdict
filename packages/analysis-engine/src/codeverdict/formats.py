"""Bounded checks on text formats. No evaluation of scripts, tags or repository config."""

import configparser
import json
import re
import tomllib
from html.parser import HTMLParser
from pathlib import PurePosixPath

import yaml

EXTENSIONS = {
    ".html": "html",
    ".htm": "html",
    ".svg": "svg",
    ".css": "css",
    ".sql": "sql",
    ".yml": "yaml",
    ".yaml": "yaml",
    ".toml": "toml",
    ".json": "json",
    ".jsonc": "jsonc",
    ".ini": "ini",
    ".cfg": "ini",
    ".md": "markdown",
    ".markdown": "markdown",
    ".sh": "shell",
    ".bash": "shell",
    ".zsh": "shell",
    ".dockerfile": "dockerfile",
}
NAMES = {
    ".gitignore": "ignore",
    ".dockerignore": "ignore",
    ".npmrc": "properties",
    ".editorconfig": "properties",
    "requirements.txt": "requirements",
    "yarn.lock": "lockfile",
    "uv.lock": "toml",
    "dockerfile": "dockerfile",
    "containerfile": "dockerfile",
}


def text_format(path):
    file = PurePosixPath(path.lower())
    name = file.name
    if name.startswith(("dockerfile.", "containerfile.")):
        return "dockerfile"
    if name.endswith(".json") and (
        name.startswith(("tsconfig", "jsconfig")) or ".vscode" in file.parts
    ):
        return "jsonc"
    return NAMES.get(name) or EXTENSIONS.get(file.suffix)


class Markup(HTMLParser):
    def __init__(self, svg):
        super().__init__()
        self.svg = svg
        self.ids = set()
        self.issues = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        line = self.getpos()[0]
        if tag == "img" and "alt" not in attrs:
            self.issues.append(("missing-alt", line))
        if self.svg and tag == "svg" and not any(k in attrs for k in ("viewbox", "width")):
            self.issues.append(("svg-size", line))
        if attrs.get("id"):
            if attrs["id"] in self.ids:
                self.issues.append(("duplicate-id", line))
            self.ids.add(attrs["id"])


# Rule metadata contains trusted descriptions only. Never include parser diagnostics or values.
RULES = {
    "invalid-config": (
        "reliability",
        "medium",
        "Configuration could not be parsed",
        "A reader may reject these settings.",
        "Check syntax and duplicate keys.",
    ),
    "missing-alt": (
        "readability",
        "low",
        "Image has no alt attribute",
        "The image may be unclear to screen readers.",
        'Provide alt text or alt="".',
    ),
    "duplicate-id": (
        "reliability",
        "medium",
        "Duplicate element ID",
        "Selectors may reach the wrong element.",
        "Use unique IDs.",
    ),
    "svg-size": (
        "maintainability",
        "low",
        "SVG lacks width and viewBox",
        "Sizing may depend on its container.",
        "Define a viewBox.",
    ),
    "css-import": (
        "performance",
        "low",
        "CSS imports another stylesheet",
        "This can delay resource discovery.",
        "Consider bundling or a stylesheet link.",
    ),
    "css-important": (
        "maintainability",
        "low",
        "CSS uses !important",
        "Overrides become harder to reason about.",
        "Check selector specificity.",
    ),
    "select-all": (
        "performance",
        "low",
        "SQL selects all columns",
        "Extra fields may be fetched.",
        "List the required columns when practical.",
    ),
    "floating-image": (
        "maintainability",
        "low",
        "Container build uses a floating base tag",
        "Rebuilds may change unexpectedly.",
        "Pin a version or image digest.",
    ),
    "missing-base": (
        "reliability",
        "medium",
        "No FROM instruction found",
        "The image may fail to build.",
        "Declare a base image.",
    ),
    "shell-cd": (
        "reliability",
        "low",
        "Standalone cd without an error guard",
        "Later commands could run in the previous directory.",
        "Check the return status.",
    ),
    "heading-jump": (
        "readability",
        "low",
        "Markdown heading skips a level",
        "The outline can be difficult to navigate.",
        "Nest headings one level at a time.",
    ),
    "duplicate-setting": (
        "maintainability",
        "low",
        "Repeated configuration entry",
        "Precedence may be unclear.",
        "Check the earlier entry before removing it.",
    ),
}


def unique_pairs(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate key")
    return result


def validate_yaml(text):
    # Consume events without expanding aliases, resolving tags or constructing objects.
    stack = []
    for event in yaml.parse(text, Loader=yaml.BaseLoader):
        if isinstance(event, yaml.events.CollectionEndEvent):
            stack.pop()
        elif isinstance(event, yaml.events.NodeEvent):
            if stack and stack[-1] is not None:
                keys, key = stack[-1]
                if key and isinstance(event, yaml.events.ScalarEvent):
                    if event.value in keys:
                        raise ValueError("Duplicate key")
                    keys.add(event.value)
                stack[-1][1] = not key
            if isinstance(event, yaml.events.CollectionStartEvent):
                if len(stack) >= 128:
                    raise ValueError("Nesting limit")
                stack.append(
                    [set(), True] if isinstance(event, yaml.events.MappingStartEvent) else None
                )


def check_text(kind, text):
    if not text.strip():
        return []
    try:
        if kind == "json":
            json.loads(text.lstrip("\ufeff"), object_pairs_hook=unique_pairs)
        elif kind == "jsonc":
            # Preserve quoted strings while removing comments and trailing commas.
            quoted = r'"(?:\\.|[^"\\])*"'
            clean = re.sub(
                quoted + r"|//[^\n]*|/\*.*?\*/",
                lambda m: m[0] if m[0].startswith('"') else " ",
                text,
                flags=re.S,
            )
            clean = re.sub(
                quoted + r"|,\s*(?=[}\]])", lambda m: m[0] if m[0].startswith('"') else "", clean
            )
            json.loads(clean.lstrip("\ufeff"), object_pairs_hook=unique_pairs)
        elif kind == "yaml":
            validate_yaml(text)
        elif kind == "toml":
            tomllib.loads(text)
        elif kind == "ini":
            configparser.ConfigParser(interpolation=None).read_string(text)
        elif kind in ("html", "svg"):
            parser = Markup(kind == "svg")
            parser.feed(text)
            parser.close()
            return parser.issues[:100]
    except (ValueError, RecursionError, yaml.YAMLError, configparser.Error, AssertionError) as exc:
        line = getattr(exc, "lineno", None) or 1
        if getattr(exc, "problem_mark", None):
            line = exc.problem_mark.line + 1
        return [("invalid-config", min(line, text.count("\n") + int(not text.endswith("\n"))))]
    if kind in {"json", "jsonc", "yaml", "toml", "ini"}:
        return []

    issues, seen = [], set()
    heading, fence, base = 0, False, False
    errexit = False
    if kind in {"css", "sql"}:
        text = re.sub(r"/\*.*?\*/", lambda m: "\n" * m[0].count("\n"), text, flags=re.S)
    for line, raw in enumerate(text.split("\n"), 1):
        value = raw.strip()
        if not value or len(value) > 4096:
            continue
        if kind == "css":
            if value.lower().startswith("@import "):
                issues.append(("css-import", line))
            if re.search(r"!important\s*(?:;|}|$)", value, re.I):
                issues.append(("css-important", line))
        elif kind == "sql" and re.match(r"select\s+\*\s+from\b", value, re.I):
            issues.append(("select-all", line))
        elif kind == "dockerfile" and re.match(r"from\s", value, re.I):
            base = True
            image = next((w for w in value.split()[1:] if not w.startswith("--")), "")
            if (
                image
                and image != "scratch"
                and "$" not in image
                and "@" not in image
                and (":" not in image.split("/")[-1] or image.endswith(":latest"))
            ):
                if image.lower() not in seen:
                    issues.append(("floating-image", line))
            if " as " in value.lower():
                seen.add(value.split()[-1].lower())
        elif kind == "shell":
            if re.match(r"set\s+-\w*e", value):
                errexit = True
            if not errexit and re.fullmatch(r"cd\s+[^|&;#]+", value):
                issues.append(("shell-cd", line))
        elif kind == "markdown":
            if value.startswith(("\x60\x60\x60", "~~~")):
                fence = not fence
            match = re.match(r"(#{1,6})\s", value)
            if match and not fence:
                level = len(match[1])
                if heading and level > heading + 1:
                    issues.append(("heading-jump", line))
                heading = level
        elif kind in {"properties", "ignore", "requirements", "lockfile"}:
            if value.startswith(("#", ";", "!")):
                continue
            if kind == "lockfile" and (raw[0].isspace() or not value.endswith(":")):
                continue
            key = value.split("=", 1)[0].strip() if kind == "properties" else value
            if key in seen and not (kind == "properties" and key.endswith("[]")):
                issues.append(("duplicate-setting", line))
            seen.add(key)
        if len(issues) >= 100:
            break
    if kind == "dockerfile" and not base:
        issues.append(("missing-base", 1))
    return issues
