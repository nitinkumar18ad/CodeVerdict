# RepoLens AI

Phase 3 adds public GitHub ingestion through the shared engine and local CLI. FastAPI exposes health and readiness only. Authenticated web import is scheduled for Phase 9.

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

GET /api/v1/health returns the process version. GET /api/v1/ready returns 503 unless the engine, migration revision and vector configuration are ready. The initial collection uses 384-dimensional cosine vectors as a provisional local embedding contract. Initialization refuses incompatible settings. No embedding model has been selected.

Stop with docker compose down to keep data. The CI workflow also runs alembic downgrade base on a disposable database and upgrades again. Downgrading removes the users table. Never run that check against data you need.

## Verification status

[Phase 3 CI](https://github.com/nitinkumar18ad/RepoLens-AI/actions/runs/49970603572) verified the importer against pypa/sampleproject at 621e4974ca25ce531773def586ba3ed8e736b3fc. The CLI reported five Python files. Fixtures exercise JS, JSX, TS and TSX as well as Python. Run python -m pytest tests/test_ingest.py for network-free checks after installing dependencies.

[Phase 2 CI](https://github.com/nitinkumar18ad/RepoLens-AI/actions/runs/49969588987) passed on Ubuntu with Python 3.13 at commit 60f0214. The pinned dependencies installed, pip check and Ruff passed, and both Compose services became healthy. The migration upgrade, downgrade and second upgrade succeeded. Repeated vector initialization succeeded and all four tests passed with live services. This verifies the development setup on Linux. Windows service startup remains untested locally.

See [development plan](DEVELOPMENT_PLAN.md), [design](ARCHITECTURE.md) and [requirements](PROJECT_SPEC.md).
