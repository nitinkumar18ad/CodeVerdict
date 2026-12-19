"""Resolve static local imports against a pinned inventory."""

import posixpath


def dependencies(entry, paths):
    path = entry["path"]
    folder = posixpath.dirname(path)
    found = set()
    for ref in entry.get("imports", []):
        name = ref["module"]
        if entry["language"] == "python":
            dots = len(name) - len(name.lstrip("."))
            base = posixpath.join(folder, "../" * (dots - 1)) if dots else ""
            stem = posixpath.join(base, name[dots:].replace(".", "/"))
            candidates = [stem + ".py", stem + "/__init__.py"]
        elif name.startswith(("./", "../")):
            stem = posixpath.join(folder, name)
            extensions = (".ts", ".tsx", ".js", ".jsx", ".mts", ".cts", ".mjs", ".cjs")
            candidates = [stem]
            if stem.endswith((".js", ".mjs", ".cjs", ".jsx")):
                candidates.extend(posixpath.splitext(stem)[0] + ext for ext in extensions)
            candidates.extend(
                stem + suffix + ext for suffix in ("", "/index") for ext in extensions
            )
        else:
            continue
        for candidate in candidates:
            target = posixpath.normpath(candidate)
            if target in paths and target != path:
                found.add(target)
                break
    return sorted(found)
