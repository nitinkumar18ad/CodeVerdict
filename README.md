# RepoLens AI

Phase 2 foundation. The FastAPI service exposes health and readiness only. Repository import begins in Phase 3. No GitHub or Gemini credentials are needed.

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

[Phase 2 CI](https://github.com/nitinkumar18ad/RepoLens-AI/actions/runs/49969588987) passed on Ubuntu with Python 3.13 at commit 60f0214. The pinned dependencies installed, pip check and Ruff passed, and both Compose services became healthy. The migration upgrade, downgrade and second upgrade succeeded. Repeated vector initialization succeeded and all four tests passed with live services. This verifies the development setup on Linux. Windows service startup remains untested locally.

See [development plan](DEVELOPMENT_PLAN.md), [design](ARCHITECTURE.md) and [requirements](PROJECT_SPEC.md).
