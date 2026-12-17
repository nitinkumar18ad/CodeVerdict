"""Inventory declared dependency licenses. No compatibility determination is implied."""

import json
from importlib.metadata import distribution
from pathlib import Path

from packaging.requirements import Requirement


def inventory():
    for raw in Path("requirements.lock").read_text().splitlines():
        if not raw.strip() or raw.startswith("#"):
            continue
        req = Requirement(raw)
        if req.marker and not req.marker.evaluate():
            continue
        package = distribution(req.name)
        if package.version not in req.specifier:
            raise ValueError(req.name + " version mismatch")
        m = package.metadata
        classes = [
            c.split(" :: ")[-1] for c in m.get_all("Classifier", []) if c.startswith("License ::")
        ]
        value = m.get("License-Expression") or " / ".join(classes) or m.get("License")
        yield ("python", req.name, package.version, value.splitlines()[0][:140] if value else None)
    for project in ("frontend", "scanners"):
        packages = json.loads(Path(project, "package-lock.json").read_text())["packages"]
        for path, info in packages.items():
            if path:
                yield (project, path, info["version"], info.get("license"))


if __name__ == "__main__":
    rows = list(inventory())
    out = Path("outputs/licenses.json")
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(rows, indent=2) + "\n")
    missing = [name for _, name, _, value in rows if not value]
    print("Dependency records", len(rows), "without license metadata", missing)
    if missing:
        raise SystemExit("Review unclassified packages")
