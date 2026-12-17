# RepoLens pilot deployment and rollback

This profile runs on one trusted host. Next.js is the only application port published, on 127.0.0.1 port 3000. The database and vector service expose loopback ports for the local worker and CLI. Use a dedicated machine or VM. Other local users can access the unauthenticated vector port. Keep it off shared networks. No hosted services or Gemini credentials are required.

## Install a specific revision

Use a full Git checkout, Python 3.13, Docker with Linux containers and Compose v2 or later. Node 24 is needed only to run frontend tests outside Docker. Keep the previous checkout, virtual environment, image tags, settings and database backup until acceptance. Run commands in the repository root. Examples use PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.lock
python -m pip install --no-deps --no-build-isolation -e packages/analysis-engine -e packages/storage -e backend -e mcp-server
python -m pip check
python scripts/configure.py
$env:RELEASE_TAG = git rev-parse HEAD
docker compose up -d --wait --wait-timeout 120
alembic upgrade head
python -m repolens_storage.init_vectors
python scripts/runtime_role.py
docker build -t repolens-scanners:1 -t "repolens-scanners:$env:RELEASE_TAG" scanners
docker compose -f docker-compose.yml -f release.compose.yml config --quiet
docker compose -f docker-compose.yml -f release.compose.yml build api web
docker compose -f docker-compose.yml -f release.compose.yml up -d --wait --wait-timeout 150
```

The setup script preserves existing credentials and generates missing database passwords. For interactive login, follow the [OAuth instructions](../README.md#run-the-phase-9-web-app) before starting the release containers. Keep the root .env private. Recreate the API after changing it. Never paste secrets into a terminal log, issue or chat. The API uses a separate database login with no access to indexed source chunks. The database administrator is used for migrations, recovery and local CLI indexing. The release profile leaves GitHub App publication disabled.

Run `python scripts/worker.py` in a separate authenticated host session from the root with the environment active. For unattended operation use a process supervisor configured to restart it on failure. Use a dedicated account with a dedicated Docker daemon. The worker controls Docker and must be trusted. It starts one sandbox per file and processes one job at a time. The web containers receive no Docker socket and run with a read-only root, temporary scratch space, dropped capabilities and resource limits. Avoid running an extra development server on port 3000.

## Verify a rollout

1. Run `docker compose -f docker-compose.yml -f release.compose.yml ps` and inspect health. Use `Invoke-RestMethod http://127.0.0.1:3000/api/v1/ready`. Expect engine, postgres and qdrant to be true. Readiness does not check worker progress.
2. Open [the pilot](http://127.0.0.1:3000). Verify anonymous access cannot list repositories. With a configured OAuth app, sign in and review `https://github.com/pypa/sampleproject` at `621e4974ca25ce531773def586ba3ed8e736b3fc`. Check the revision, source coverage, findings and gate. Verify sign-out.
3. Watch the oldest queued job, failed checks and jobs with expired leases. A stopped worker leaves jobs queued. A replacement can reclaim a running job after its 120-second lease expires. Repeated errors or a growing backlog are reasons to stop admissions and investigate. The API admits one active job per owner and up to ten stored runs per rolling hour. Deleting history also removes those quota records.
4. Review `docker compose -f docker-compose.yml -f release.compose.yml logs --tail 50 api web` locally. Protect logs and avoid recording OAuth callback URLs. If exposing through a reverse proxy later, require TLS, set APP_ORIGIN and callback consistently, limit request size and rate, and review retention and costs before enabling outside traffic.

## Back up and restore

Before an upgrade or rollback, stop web admissions and drain the worker. Pause indexing. Stop the host worker after active jobs finish. Keep the database running. Use an unused archive path and an unused recovery name each time.

```powershell
python scripts/recovery.py backup backups/pilot-001.dump
python scripts/recovery.py restore backups/pilot-001.dump restore_pilot_001
```

Copy both the dump and its .sha256 file to separately protected encrypted storage. They contain private account metadata, findings, screened text and embeddings. The checksum detects corruption, not malicious substitution. Restore only trusted backups. Only retain copies for an approved period. The archive excludes session rows. It does not include secrets, CLI journals or model weights. Store credentials separately. Reload the pinned model with `repolens-search setup` when local semantic retrieval is needed.

Restore provisions a new PostgreSQL database and a new Qdrant collection. PostgreSQL is authoritative for vector IDs, scope, paths and embeddings. The rebuild checks the exact point count. A failed restore may leave partial resources. Keep them isolated and try a fresh name. Never switch traffic after an error. Restored sessions and approvals are invalidated, pull requests deactivated and unfinished jobs cancelled. Review deletion requests since the backup before making restored data accessible. Reconcile any GitHub posts since the backup before considering publication.

To validate and select the recovered pair, set both POSTGRES_DB and QDRANT_COLLECTION to the recovery name in the root .env. Remove conflicting shell overrides. Run `python scripts/runtime_role.py` again against that database. Recreate the containers with the same Compose up command and restart the worker. Sign in again and compare reports to the saved baseline. Search an indexed revision and check the cited files. Keep the original database and collection for reversal.

## Roll back

Stop web and API containers with `docker compose -f docker-compose.yml -f release.compose.yml stop web api`. Stop the host worker. Preserve a fresh backup for investigation. Select the previous checkout and environment, restore its settings, set RELEASE_TAG to its commit and retag the saved scanner image with `docker tag "repolens-scanners:$env:RELEASE_TAG" repolens-scanners:1`. Reuse existing data only when the previous version expects the same schema and index format. Otherwise use that version's matching backup and recovery tooling. Recreate using `docker compose -f docker-compose.yml -f release.compose.yml up -d --no-build --wait` and repeat verification. To return to Phase 11 use its host startup instructions instead of release containers. Never run the CI volume teardown or a destructive schema downgrade against pilot data.
