# RepoLens AI

RepoLens provides local command-line review and a [standalone MCP server](mcp-server/README.md) with 11 read-only tools. The Next.js dashboard uses FastAPI and a PostgreSQL worker to review public GitHub repositories.

## Phase 12 pilot release

Use the [deployment and rollback guide](release/DEPLOYMENT.md) for the loopback pilot with restricted API and web containers, a host worker and isolated restoration. See the [dependency review](release/DEPENDENCIES.md) before distributing builds. The GitHub Actions workflow exercises a disposable installation, queue contention, a pinned public review and recovery. This profile leaves external model calls and PR posting disabled.

## Phase 11 evaluation

[Read the comparison](evaluations/RESULTS.md), [inspect the raw counts](evaluations/results.json) or [reproduce the run](evaluations/README.md). Static review matched 8 of 13 labels in the 19-case suite. Both scripted hybrid variants increased recall and produced duplicate findings. Static remains the default. Gemini was offline.

## Phase 10 integrations

Apply `alembic upgrade head` from the root after updating the Python environment. Restart the API and worker together. Older jobs retain their original weights.

- **Incremental search**. After indexing a base commit, run `repolens-search index https://github.com/OWNER/REPO --ref NEW_SHA --base BASE_SHA` using full commit IDs. The CLI still fetches and checks the snapshot. It reuses screened chunks by scope, path, digest and version, recomputes import edges, reuses embeddings and writes an independent index. A missing base falls back to a full build. Purge old revisions separately.
- **Review chat**. Ask about a rule, severity or file from a report, or choose a cited finding for follow-up. Local matching returns up to three findings with links to the reviewed lines. It cannot answer general questions about unseen code. The conversation stays in browser memory.
- **Custom policy**. Settings can require a minimum score, measured coverage or a severity cutoff for confirmed findings. Defaults preserve the original gate. A positive minimum score rejects an unknown score. Rules are captured at queue time.

### Optional GitHub App

The default configuration accepts no webhooks and posts nothing. For a pilot, import a public repository under the designated GitHub user. Configure the app to deliver pull request events as JSON to the HTTPS endpoint `/api/v1/github/events`. Set REPOLENS_WEBHOOK_SECRET, REPOLENS_INSTALLATION_ID, REPOLENS_REPOSITORY_ID and REPOLENS_OPERATOR_ID in the API environment. The operator value is the numeric GitHub user ID. One installation, repository and operator are supported per instance. Forks are excluded.

Open, reopen, synchronize and close events update the pull request list. Refresh Repositories and select a PR to review its pinned revision. Incoming events never trigger publication. To enable manual comments, grant the app pull request write access, set REPOLENS_APP_ID and REPOLENS_APP_KEY_PATH to the app ID and a protected PEM path outside the checkout, then set REPOLENS_ALLOW_COMMENTS=true and restart the API.

Preview the exact summary on a completed report. Approval lasts five minutes and is consumed once. Publication rechecks the live PR and targets the reviewed commit. A subsequent push may make the review outdated. An ambiguous send is reserved against retry, so check GitHub directly. Delivery identifiers and deduplication hashes survive repository deletion to prevent replay. The test suite uses simulated GitHub responses. No live installation is required.

## Run the Phase 9 web app

Complete the Python install, Docker setup and scanner build below. Run `alembic upgrade head` from the project root. Refresh the editable backend install if upgrading from Phase 8.

Register a GitHub OAuth app with homepage `http://127.0.0.1:3000` and callback `http://127.0.0.1:3000/api/v1/auth/github/callback`. Add GITHUB_CLIENT_ID and GITHUB_CLIENT_SECRET to the root .env. Keep APP_ORIGIN equal to the homepage and use the same host in the browser. Keep secrets out of frontend files. GitHub sign-in uses PKCE and an eight-hour session. The API discards the GitHub token after reading identity.

Start each process in its own terminal from the root with the Python environment active. Use Node 24 for the frontend.

1. Run `python -m uvicorn repolens_api.main:app --host 127.0.0.1 --port 8000 --no-access-log`.
2. Run `python -m repolens_api.worker`.
3. Change into `frontend`, then run `npm ci`, `npm run build` and `npm start`.

Open [the dashboard](http://127.0.0.1:3000), sign in and submit a public repository URL. Each review pins a commit and uses the scoring weights saved at queue time. Missing scanner results can yield a partial review. Cancellation takes effect between units of work. Removing a repository deletes your web history and reports for that repository. CLI and MCP data are separate. Web reviews use static checks only and make no Gemini calls.

For browser tests, stop the services on ports 3000 and 8000. In frontend after building, run `npx playwright install chromium` and `npm test`. The suite starts a loopback fixture with simulated GitHub identity, source and scanner results. Set TEST_CHROMIUM to use an installed Chromium browser. Run `python -m pytest tests/test_web.py` from the root for two-owner tests. Set WEB_DB_TESTS=1 only against a disposable migrated PostgreSQL database because the test claims jobs and creates accounts.

## Phase 7 verification and scoring

After the local install and scanner build below, use an authorized public repository.

```powershell
repolens-review start https://github.com/OWNER/REPOSITORY --ref main --format text
repolens-review start https://github.com/OWNER/REPOSITORY --ref main --weights weights.json
```

The default JSON report contains static.quality with the overall score, measured weight, gate reasons, per-category lines and penalties. Supply an optional JSON object with all eight nonnegative integer weights totaling 100. The defaults are shown below.

```json
{"security":20,"reliability":20,"maintainability":15,"performance":15,"architecture":10,"readability":10,"testing":5,"documentation":5}
```

Policy v1 uses the [scoring formula](PROJECT_SPEC.md). It counts a verified lint observation once per revision, file, rule and starting line. A complexity alert requires a measurement above 10. A scanner match confirms that specific rule, without proving downstream impact. Security currently measures Gitleaks coverage only. Potential credentials are suspected pending independent review. A confirmed critical security finding supplied to the engine fails the gate even with zero security weight. The current scanner does not automatically confirm a critical vulnerability.

Performance, architecture, testing and documentation remain unknown until applicable metrics exist. Readability coverage is Python-only. A fully checked Python snapshot can therefore measure at most 65% of the default weight. Missing checks, unresolved secret alerts and incomplete hybrid reviews prevent a pass. JSON null means unknown. Exit codes for repolens-review are 0 for pass, 1 for command failure, 2 for indeterminate or invalid arguments and 3 for a failed gate.

Hybrid reviews re-fetch the referenced public blobs and verify their SHA-256 digest, inclusive line ranges and exact text before sending context. A failed check leaves the static report available. Model interpretations remain suspected and never affect scores. No source text is printed as static evidence.

## Phase 6 review workflow

After reinstalling the packages, run the offline tests with `python -m pytest -q tests/test_review.py`. They use scripted responses and a mock HTTP transport. No Gemini key is needed. A live Gemini request has not been tested.

The local entry point is `repolens-review start URL --ref SHA`. It returns the static report by default. Run the scanner setup below first. For a future hybrid review, first index the exact same URL and commit with repolens-search. Each job covers one focus, using a static finding when available. Optional --focus values are reliability, maintainability and testing.

External review requires both GEMINI_API_KEY in the environment and --consent on start or resume. That choice sends selected Gitleaks-screened source excerpts and a review focus to Google Gemini. Secret detection can miss sensitive data. Only use excerpts you have permission to share. Do not commit a key. Missing credentials, an unavailable model or missing retrieval data leave the static report available. The model cannot edit files or publish comments.

The local job ID is printed to stderr after static analysis. Use `repolens-review cancel JOB_ID` or `repolens-review resume JOB_ID --consent` for an interrupted job. Cancellation is cooperative and cannot recall an in-flight request. A resumed job may repeat an interrupted call and reserves its cost again. The local SQLite journal under ~/.repolens holds job data, pending evidence and spend reservations. Terminal jobs clear excerpt buffers. Keep the journal private. It is separate from index purge and is intended for a single trusted local profile.

The graph permits two symbol lookups and four provider attempts including retries. Each reserves 5,000 micro-USD against a $0.02 job and $5 UTC monthly limit per journal. The estimate assumes Gemini 3.1 Flash-Lite standard text rates of $0.25 input and $1.50 output per million tokens. Check [current rates](https://ai.google.dev/gemini-api/docs/pricing) before activation. These conservative local reservations are not a provider billing guarantee. Set provider-side quotas separately. Output records successful token counts and latency. Claims are marked suspected, with server-assigned snapshot ranges. Evidence ID checks do not establish correctness.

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

Use Python 3.13 and Docker Compose with Linux containers. Run from the project root in PowerShell. Python 3.13.3 and Compose 5.1.0 were used for offline checks. Use Node 24.14.0 for the frontend.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python scripts/configure.py
python -m pip install -r requirements.lock
python -m pip install --no-deps --no-build-isolation -e packages/analysis-engine -e packages/storage -e backend -e mcp-server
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
