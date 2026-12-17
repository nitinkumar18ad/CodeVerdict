"""Local public repository importer."""

import argparse
import json
import sys

import httpx

from repolens.ingest import ImportFailure, ingest


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect a public GitHub snapshot")
    parser.add_argument("url")
    parser.add_argument("--ref", help="Branch or commit SHA")
    args = parser.parse_args()
    try:
        report = ingest(args.url, args.ref)
    except ImportFailure as exc:
        parser.exit(1, f"Import failed: {exc}\n")
    except (httpx.HTTPError, ValueError, KeyError, TypeError, RecursionError):
        parser.exit(1, "Import failed: network or invalid GitHub response\n")
    json.dump(report, sys.stdout, indent=2)
    print()
    return 0
