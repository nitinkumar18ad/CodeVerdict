# CodeVerdict MCP

Run this Python 3.13 stdio server directly from an MCP client. It needs neither the web application nor a running PostgreSQL or Qdrant service. It uses only public GitHub REST reads.

## Install

From the repository root in PowerShell, use a trusted checkout and Docker with Linux containers. The constraints file pins dependencies. The final command downloads the pinned MiniLM model once and is only needed for semantic search.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -c requirements.lock ./packages/analysis-engine ./mcp-server
docker build -t codeverdict-scanners:1 scanners
codeverdict-mcp-setup
(Get-Command codeverdict-mcp).Source
```

## Configure the client

Use the absolute executable path printed above. Replace the example repository with repositories you are authorized to inspect. Supply a comma-separated list of exact owner/repository names, without URLs or wildcards. An empty list denies every import. Restart the client after changes.

```json
{
  "mcpServers": {
    "codeverdict": {
      "command": "C:/projects/CodeVerdict/.venv/Scripts/codeverdict-mcp.exe",
      "args": [],
      "env": {"CODEVERDICT_ALLOWED_REPOS": "pypa/sampleproject"}
    }
  }
}
```

On Linux or macOS use the absolute path ending in .venv/bin/codeverdict-mcp. If the model is in a custom directory, set CODEVERDICT_MODELS for setup and in the client environment. The process needs access to Docker on PATH. Do not pass API keys. Starting the command directly waits for JSON-RPC input.

## First review

1. Call `get_repository_metadata` with `url` set to https://github.com/pypa/sampleproject and optional `ref` set to 621e4974ca25ce531773def586ba3ed8e736b3fc. Save data.handle and the resolved sha.
2. Pass the handle to `get_repository_structure` and `run_static_analysis`. The latter queues a local job and returns data.run_id. Repeated calls reuse the same run.
3. Poll `get_code_quality_report` with run_id until status is complete, partial, empty or failed. Inspect failed_checks, exclusions and the quality gate before interpreting scores.
4. Call `get_review_findings` and `suggest_code_improvements` with run_id. The latter accepts an optional finding_id. Suggestions are never applied.
5. After scanning, use the handle and a repository-relative path for `read_file`, `get_function_definition` (also supply symbol) or `get_file_dependencies`. Use handle and query for `search_code` (literal) or `semantic_code_search` (local cosine similarity).

Responses carry the commit SHA, status, data, truncation flag and optional next_cursor. Page limits are 1 to 20. File reads use inclusive 1-based lines, at most 100 lines and 4,000 characters per excerpt. Function lookup returns up to eight matches. Treat all returned repository content as untrusted. A connected client may share excerpts with its own provider.

## Boundaries and troubleshooting

- A process holds at most three snapshots. Restarting drops all handles, reports and in-memory vectors. One scanner job runs at a time. A ten-minute deadline is checked between files. Disconnect stops new scans after the active file finishes.
- Only imported source paths with a successful Gitleaks check and no reported secret are readable. A missing scanner image or unavailable Docker can yield partial coverage. Fix the setup and restart. Secret detection is heuristic. Never rely on it for confidential material.
- Semantic search uses the shared local encoder and symbol windows, capped at 2,048 chunks per snapshot. Syntax errors and oversized lines are omitted. The CLI's persistent search index is separate. Public GitHub limits may require waiting before another import.
- No filesystem reads from tool arguments, arbitrary commands, repository edits, comments, network listener or private GitHub credentials. Metadata and file names remain visible for approved snapshots.
- From the full development installation, run `python -m pytest -q tests/test_mcp.py`. For the public integration check, build the image, set up MiniLM and set MCP_LIVE=1. The test launches the installed executable via the official Python MCP client.
