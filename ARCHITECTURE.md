# RepoLens AI | Architecture

Phase 1 design for review. Scope and scoring are defined in [PROJECT_SPEC.md](PROJECT_SPEC.md).

## Service boundaries

Next.js (TypeScript, Tailwind, shadcn/ui) calls FastAPI over a same-origin API. FastAPI authenticates, validates Pydantic requests and commits jobs. A separate Python worker claims PostgreSQL jobs with row locks, renewable leases and bounded concurrency. SQLAlchemy and Alembic own persistence. The local FastMCP process invokes the same Python engine directly with a local owner profile and local storage services. It needs neither Next.js nor FastAPI.

Use a modular monorepo. Keep the engine independent of HTTP and MCP. Clients supply authorized snapshot handles, policy and storage adapters. Both receive identical versioned Pydantic results. Local services add installation effort but avoid a second persistence implementation.

| Proposed path | Responsibility |
|---|---|
| frontend/ | Landing, sign-in, history, progress, report, finding detail, settings |
| backend/app/api/ and backend/app/worker/ | HTTP sessions, authorization, scheduling, lease recovery |
| packages/analysis-engine/src/repolens/ | ingestion, parsers, analyzers, retrieval, workflow, verification, scoring, schemas |
| packages/storage/src/repolens_storage/ | SQL models, migrations, vector adapter and cleanup |
| mcp-server/ | stdio entry point, client configuration, permission checks |
| evaluations/ and tests/ | Labeled manifests, runners, integration and contract suites |
| docs/ and .github/workflows/ | Operations, decisions and CI |
| Root | README.md, Python workspace and locks, frontend lock, docker-compose.yml, .env.example, .gitignore |

## Analysis lifecycle

1. Validate the import, resolve the public revision via a fixed GitHub API host and enumerate blobs by SHA. Reject truncated inventories. Hash content and record exclusions. Tree-sitter extracts symbols, imports and 1-based inclusive line ranges.
2. Scan for secrets before indexing. Exclude sensitive spans from downstream context. Run Ruff, ESLint with trusted TypeScript configuration, Gitleaks and Radon where applicable. Import existing authorized defensive scanner reports through validated adapters. Track tool version, applicable files, errors and coverage separately.
3. Chunk by symbol, retaining parent signatures and import edges. Split long symbols into bounded windows. Cache local embeddings by owner, redacted content hash, chunker and model version. Store vectors in Qdrant with owner, snapshot, file and range. PostgreSQL full-text search provides lexical candidates.
4. Seed retrieval with rule hits and a bounded sample of unflagged changed or complex symbols. On first import use complexity and exported entry points. Filter both searches by owner and SHA before ranking. Fuse results by sum of 1/(60 + rank) per list, expand one resolved import hop, deduplicate and keep at most eight excerpts within the token budget.
5. A single LangGraph review loop uses a provider interface backed initially by Gemini. Use LangChain adapters only if they simplify structured output. Permit at most two read-only context requests per candidate. A policy layer validates each request independently. Give the model only redacted evidence IDs and text. Reject malformed responses after one bounded retry.
6. Resolve citations against the immutable source and validate ranges and excerpt hashes. A matching quote establishes location only. Confirm claims only with a mapped deterministic predicate or independently recorded reproduction. Keep supported but unproven interpretations suspected. Reject missing or contradictory evidence. Never run submitted code to confirm a claim.
7. Merge matching canonical rule, path, symbol and overlapping ranges within a revision. Keep all provenance and the strongest supported status. Score using the frozen policy, persist the report and expose it to both clients.

Persist stage, completed work units and checkpoint after each step. States are queued, running, cancelling, cancelled, completed, partial and failed. Retry transient service errors twice with jitter and respect provider backoff and remaining budget. Resume expired leases from the last checkpoint using idempotent writes and a lease generation check. Check cancellation before each external call and batch. Stop subprocesses and remove scratch data on exit. An invalid snapshot fails the run. Missing optional stages yield a partial report with explanations.

## PostgreSQL schema

UUID primary keys named id unless indicated. All rows have created_at in UTC. Arrows below denote foreign keys. Enforce ownership through repository joins and row policies. Use composite foreign keys wherever a child references two objects from the same snapshot.

| Table | Principal fields and constraints |
|---|---|
| users | github_id bigint unique nullable, local_profile unique nullable, exactly one identity |
| sessions | user_id → users, token_hash unique, expires_at, revoked_at |
| repositories | owner_id → users, github_repo_id bigint, full_name, unique(owner_id, github_repo_id) |
| snapshots | repo_id → repositories, sha text, requested_ref, manifest_hash, expires_at, unique(repo_id, sha) |
| files | snapshot_id → snapshots, path, blob_hash, language, lines, exclusion, unique(snapshot_id, path) |
| chunks | file_id → files, symbol, kind, start_line, end_line, redacted_text, search_vector, vector_key unique |
| imports | from_file → files, to_file → files nullable, specifier, line |
| runs | snapshot_id → snapshots, mode, state, stage, progress, checkpoint jsonb, lease_until, generation, policy jsonb, versions jsonb, request_key, error_code, unique(snapshot_id, request_key) |
| findings | run_id → runs, file_id → files, fingerprint, category, severity, status, start_line, end_line, body jsonb, unique(run_id, fingerprint) |
| reports | run_id PK → runs, scores jsonb, coverage jsonb, gate, exclusions jsonb, schema_version |
| usage_events | run_id → runs, call_key unique, model, input_tokens, output_tokens, reserved_usd numeric, actual_usd numeric, latency_ms |
| audit_events | actor_id → users, action, resource_id, outcome, trace_id |

Index runs by state and lease, history by snapshot and time, findings by run/status/severity, and search_vector with GIN. Require positive ordered ranges and nonnegative usage. Keep raw blobs only in isolated scratch. Re-fetch by hash when needed. Deletion revokes access immediately and queues vector removal before cascading relational deletion.

## HTTP v1

All routes below use /api/v1. Require owner session and CSRF checks for mutations. Return JSON except OAuth redirects and 204 responses.

| Method and route | Input and output |
|---|---|
| GET /auth/github and GET /auth/github/callback | Start OAuth, validate state and code, rotate session and redirect |
| POST /auth/logout | Revoke cookie session, 204 |
| POST /repositories | {url, ref?} returns 201 {repository_id, snapshot_id, sha} or existing 200 |
| GET /repositories | Cursor page of owned repositories and latest run |
| POST /repositories/{id}/runs | Idempotency-Key header, {snapshot_id, mode, external_consent} returns 202 {run_id, state} |
| GET /repositories/{id}/runs | Cursor history including SHA, coverage and gate |
| GET /runs/{id} | State, stage, completed/total units, safe errors and usage |
| POST /runs/{id}/cancel | Request cancellation, 202 or 409 if terminal |
| GET /runs/{id}/report | Scores, measured weights, gate reasons, versions and counts |
| GET /runs/{id}/findings | Cursor page filtered by category, severity, status, path or query |
| GET /runs/{id}/findings/{finding_id} | Full finding and redacted comparison |
| DELETE /repositories/{id} | Revoke access and schedule purge, 202 |

Default page size 25, maximum 100. Errors contain code, message, trace_id and retryable. Use 401 for missing sessions, 403 for denied consent, 404 for absent or foreign resources, 409 for conflicting idempotency payloads or pending reports, 413 for limits, 422 for validation and 429 for quotas.

### Finding v1

Required fields are id (UUID), run_id, sha, path, start_line, end_line, category (scoring enum), severity (critical/high/medium/low/info), description, evidence (redacted excerpt and source digest), context (array of cited path/range/digest), impact, suggested_fix, status (confirmed/suspected), verification_reason and provenance (tool or agent, version, rule ID). Optional replacement_text carries fix_status of untested or verified with a test reference. Reject extra keys, out-of-range lines and foreign citations. The server assigns IDs, provenance and final status.

## MCP contract

Install as an independent Python distribution with a repolens-mcp stdio command. Configure allowed public repositories and local service credentials outside client prompts. Limit tools to authorized immutable handles. Return typed data, SHA, truncation and safe errors. Write diagnostics to stderr.

| Tools | Inputs and results |
|---|---|
| get_repository_metadata, get_repository_structure | Approved URL and ref resolve a handle, then handle and cursor list paths |
| read_file, get_function_definition, get_file_dependencies | Handle plus indexed path and range or symbol returns redacted excerpts or import edges |
| search_code, semantic_code_search | Handle, query and limit up to 20 return ranked citations |
| run_static_analysis | Approved handle starts bounded local work and returns run ID |
| get_code_quality_report, get_review_findings, suggest_code_improvements | Run ID and optional finding ID return status, report, findings or stored advice |

No shell, arbitrary filesystem access or publishing tool. Defer HTTP transport, diffs, PR reads, coverage and dependency tools until authorization and trustworthy data sources exist. Future publishing requires a human-approved exact diff or comment bound to actor, SHA and expiry. Never push automatically.

## Threat model

| Boundary and threat | Control and test |
|---|---|
| GitHub import redirects, traversal and resource exhaustion | Fixed host, reject credentials, redirects, links, submodules and unsafe paths. Stream with byte caps and test oversized trees |
| Malicious code or config | Rootless isolated scanner, read-only source, trusted config only, no network or credentials, CPU/memory/time caps. Test that repository scripts never run |
| Prompt injection or leaked secrets | Treat every excerpt as data, redact before embedding, fail closed on redaction failure, validate tool scope and escape rendered output. Test malicious comments and canaries |
| Cross-user reads and session theft | Minimal OAuth scopes, state, secure HttpOnly SameSite cookies, owner checks on every query and vector lookup. Replay foreign IDs in tests |
| Cost abuse and stale data | One active run per owner, ten starts per hour, atomic spend reservations, secret-free audit records. Purge derived data after 30 days and test interrupted deletion |
| Future webhooks and writes | Verify signatures on raw bodies, reject replayed deliveries, check current SHA and single-use approval. Keep routes disabled until tested |

## Trade-offs

PostgreSQL leases save Redis and Celery operations at pilot scale but require recovery tests. Introduce a broker only if measured queue contention warrants it. Keep Qdrant for hybrid retrieval experiments despite the extra service. Benchmark against lexical search before adding a learned reranker. Defer jscpd, broad rule packs, OSV enrichment, hosted tracing and multiple agents until measured gaps justify maintenance and privacy cost. Start with local evaluation scripts and structured usage events.
