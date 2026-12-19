"""Local public repository importer."""

import argparse
import json
import sys

import httpx

from codeverdict.ingest import ImportFailure, ingest


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect a public GitHub snapshot")
    parser.add_argument("url")
    parser.add_argument("--ref", help="Branch or commit SHA")
    parser.add_argument("--static", action="store_true", help="Run isolated static checks")
    args = parser.parse_args()
    try:
        if args.static:
            from codeverdict.static import review

            report = review(args.url, args.ref)
        else:
            report = ingest(args.url, args.ref)
    except ImportFailure as exc:
        parser.exit(1, f"Import failed: {exc}\n")
    except (httpx.HTTPError, ValueError, KeyError, TypeError, RecursionError):
        parser.exit(1, "Import failed: network or invalid GitHub response\n")
    json.dump(report, sys.stdout, indent=2)
    print()
    return 2 if args.static and report['status'] != 'complete' else 0
