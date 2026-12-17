# RepoLens AI

Phase 3 adds public GitHub ingestion through the shared engine and local CLI. FastAPI exposes health and readiness only. Authenticated web import is scheduled for Phase 9.

## Search a snapshot

Run local setup below through the migration and Qdrant initialization, including reinstalling the updated packages. Then build the scanner and download the pinned model once. The sample uses an existing public revision so the result is reproducible.

```powershell
docker build -t repolens-scanners:1 scanners
repolens-search setup
$url = "https://github.com/pypa/sampleproject"
$sha = "621e4974ca25ce531773def586ba3ed8e736b3fc"
repolens-search index $url --ref $sha
repolens-search search $url $sha "sample function"
repolens-search search $url $sha "sample" --mode lexical
repolens-search search $url $sha "sample" --mode semantic
repolens-search purge $url $sha
```

The CLI uses a single trusted local profile. Indexing requires access to GitHub. Setup downloads the tokenizer and ONNX weights of sentence-transformers/all-MiniLM-L6-v2 at revision 1110a243fdf4706b3f48f1d95db1a4f5529b4d41 under ~/.cache/repolens or REPOLENS_MODELS. Queries and source stay local. No Gemini key is needed. Keep local database volumes private. PostgreSQL retains selected excerpts until purge. Purge can be retried if Qdrant was offline.

### What gets indexed

- The importer checks blob identity. Gitleaks scans eligible source before embedding. A scanner failure aborts indexing. Any hit excludes that file. Detection is heuristic and can miss sensitive text.
- Tree-sitter declaration ranges define windows with parent symbol names, up to 40 lines and 256 model tokens. Files with syntax errors or oversized lines are reported and skipped.
- Python module imports and relative JavaScript and TypeScript imports resolve against indexed paths. Dynamic resolution, package aliases and type analysis are outside this baseline.
- Model inference uses CPU mean pooling, attention masking and unit normalization. Cache reuse is scoped to owner, model revision, chunk format and content. Reindexing refreshes the whole snapshot while reusing unchanged embeddings.
- PostgreSQL full-text search and Qdrant cosine search each return at most 32 candidates. Reciprocal rank fusion adds 1/(60 + rank) per list. Hybrid mode adds a single hop of imported context. Results include the repository, SHA, paths, symbol names and inclusive line numbers. The default limit is eight excerpts and 1,200 excerpt tokens.
- To repeat the benchmark with services up and the scanner image and model installed, set $env:RETRIEVAL_TESTS="1" and run python -m pytest -s tests/test_retrieval.py. The eight queries test file hits in the first five results on a small synthetic repository.

## Run Phase 4 static checks

Install the updated engine as described below. With Linux containers enabled, build the trusted scanner image from this checkout and run the CLI on an authorized public repository.

```powershell
docker build -t repolens-scanners:1 scanners
repolens-import https://github.com/OWNER/REPOSITORY --ref main --static
$env:SCANNER_TESTS="1"
python -m pytest tests/test_static.py
```

Each selected file is streamed into a separate non-root container with no network, host mounts or repository configuration. The container has a read-only root filesystem, a 16 MiB disposable temporary filesystem, one CPU, 512 MiB memory and a 35-second timeout. Build only from a trusted checkout. The scanner never installs dependencies from imported repositories.

| Tool | Scope |
|---|---|
| Ruff 0.13.0 | Python unused imports and locals, unresolved names, repeated keys and complexity |
| Radon 6.0.1 | Python function and method complexity |
| ESLint 9.35.0 | JS, JSX, TS and TSX complexity, duplicate keys, unreachable code, constant conditions and debugger statements |
| Gitleaks 8.24.3 | Potential secrets in eligible source files and selected manifests |

The report lists each attempted check, exclusions, missing sources, metrics and suspected findings. Complexity above 10 triggers a finding. Matching revision, file, canonical rule and starting line merge into one observation with combined tool provenance. This can combine separate same-line occurrences. Locations and file digests identify evidence. All source excerpts and raw scanner messages are withheld, including on failure.

Exit 0 means all applicable checks completed, even with findings. Exit 2 indicates incomplete or empty coverage, or invalid CLI arguments. Exit 1 indicates an import failure. A complete scan only covers selected files and rules. It is not a security certification or quality score. Large repositories incur one Docker startup per selected file. Scanner tests use synthetic fixtures.

## Import a public repository

After the package installation steps below, run the following without Docker or API keys.

```powershell
repolens-import https://github.com/pypa/sampleproject
repolens-import https://github.com/pypa/sampleproject --ref main
```

Omit --ref for the default branch or supply a branch or full commit SHA. Save stdout as JSON to retain the snapshot. Python clients can call repolens.ingest.ingest(url, ref). Output includes the resolved commit, Git tree, file hashes, exclusions, language counts, declared dependency names, framework hints, import references and 1-based symbol ranges. Syntax errors are flagged. Treat all returned metadata as untrusted.

The importer reads public GitHub REST endpoints without credentials or redirects. Budget three requests plus one per distinct selected blob. Shared IP quotas can stop imports before the 500-file or 10 MiB limits. Files over 256 KiB are skipped. Generated and vendor exclusions are heuristic. Dependency detection covers package.json, requirements.txt and pyproject.toml. Framework hints do not prove use. No source is executed or persisted. Database indexing and import resolution belong to later stages.

## Local setup

Use Python 3.13 and Docker Compose with Linux containers. Run from the project root in PowerShell. Python 3.13.3 and Compose 5.1.0 were used for offline checks. Node 24.14.0 is reserved for the later frontend.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python scripts/configure.py
python -m pip install -r requirements.lock
python -m pip install --no-deps --no-build-isolation -e packages/analysis-engine -e packages/storage -e backend
python -m pip check
ruff check .
python -m pytest
docker compose up -d --wait --wait-timeout 120
alembic upgrade head
python -m repolens_storage.init_vectors
$env:LIVE_TESTS="1"
python -m pytest
python -m uvicorn repolens_api.main:app --host 127.0.0.1 --port 8000
```

If activation is unavailable, use the executables under .venv/Scripts directly. The configuration script creates a random password once. Keep .env private and preserve it alongside the local database volume. PostgreSQL binds to localhost port 55432 and Qdrant to 56333. Override ports in .env before starting services. Use only on a trusted development machine. Qdrant has no authentication in this local profile.

GET /api/v1/health returns the process version. GET /api/v1/ready returns 503 unless the engine, migration revision and vector configuration are ready. The initial collection uses 384-dimensional cosine vectors for MiniLM. Initialization refuses incompatible settings.

Stop with docker compose down to keep data. The CI workflow also runs alembic downgrade base on a disposable database and upgrades again. Downgrading removes the users table. Never run that check against data you need.

## Verification status

[Phase 5 CI](https://github.com/nitinkumar18ad/RepoLens-AI/actions/runs/49972860112) tested real local inference, PostgreSQL, Qdrant and scanner containers. Out of eight fixture queries, the expected file appeared in the first five results for five lexical searches and all eight semantic and hybrid searches. This is a small regression benchmark. No comparative advantage over semantic search alone was measured for hybrid retrieval.

[Phase 3 CI](https://github.com/nitinkumar18ad/RepoLens-AI/actions/runs/49970603572) verified the importer against pypa/sampleproject at 621e4974ca25ce531773def586ba3ed8e736b3fc. The CLI reported five Python files. Fixtures exercise JS, JSX, TS and TSX as well as Python. Run python -m pytest tests/test_ingest.py for network-free checks after installing dependencies.

[Phase 2 CI](https://github.com/nitinkumar18ad/RepoLens-AI/actions/runs/49969588987) passed on Ubuntu with Python 3.13 at commit 60f0214. The pinned dependencies installed, pip check and Ruff passed, and both Compose services became healthy. The migration upgrade, downgrade and second upgrade succeeded. Repeated vector initialization succeeded and all four tests passed with live services. This verifies the development setup on Linux. Windows service startup remains untested locally.

See [development plan](DEVELOPMENT_PLAN.md), [design](ARCHITECTURE.md) and [requirements](PROJECT_SPEC.md).
