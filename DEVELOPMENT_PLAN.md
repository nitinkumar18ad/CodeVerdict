# RepoLens AI | Development plan

**Phase 11 offline evaluation is complete. Live GitHub App publication is unverified. Phase 12 pilot tooling is implemented. See the release workflow for current verification status. Live Gemini verification remains deferred by request.** Phase 1 was approved for initialization. Review external spending and retention before deployment.

## Phase 12 pilot checks

- Build non-root API and web images with restricted privileges. Run the worker separately from web processes and verify a restricted database role.
- Check queue contention, hourly limits, stale-worker recovery and the disposable demo. Restore a separate database, compare report contents and verify vector retrieval and session revocation.
- Follow the [deployment and rollback guide](release/DEPLOYMENT.md). Review [dependency declarations](release/DEPENDENCIES.md) before distributing artifacts.
- Keep public hosting and release licensing separate from the pilot. Live OAuth credentials are required for interactive sign-in.

## Phase 11 checks

- [x] [Publish the frozen comparison](evaluations/RESULTS.md) with separate scripted variants, real scanners and local retrieval. Record per-case ranks, prompts as hashes, citation checks, retries and timing.
- [x] Check parity between web and MCP default static results. Exercise duplicate matching and trusted regression examples. Review the privacy limits of optional tracing.
- [x] Retain static defaults. Keep human judgments, unseen-project generalization, live model quality and hosted trace delivery explicitly unmeasured.

## Phase 10 checks

- Compare incremental chunks and dependency edges against a fresh build. Check scope isolation on PostgreSQL and Qdrant.
- Exercise report citations, policy snapshots, severity thresholds and mobile layout. Keep Gemini offline.
- Simulate signed events, authentication, expiration, replay, changed heads and one approved review. Run the integration suite on SQLite and disposable PostgreSQL.
- Retain the Phase 11 evaluation and Phase 12 release checks before deployment.

## Phase 9 checks

- Verify GitHub state and PKCE, session expiry rules, CSRF rejection and owner boundaries through FastAPI. Use simulated identities for automated tests. Live OAuth still requires configured credentials.
- Exercise import, duplicate submissions, review status, cancellation, degraded scanner coverage, filtering, settings and deletion. Run against SQLite locally and disposable PostgreSQL in CI.
- Build the frontend and use Playwright for the browser flow and mobile layout. Keep external model calls disabled.

## Phase 8 checks

- [x] Package an independent FastMCP stdio process on the official Python SDK with 11 read-only tools.
- [x] Restrict imports to configured public repositories and bind anonymous session handles to immutable snapshots.
- [x] Reuse the shared scanner, verification, scoring, dependency and embedding code. Withhold unscreened files.
- [x] Exercise the tool contract and report parity with a separate SDK client. CI also runs a pinned public repository against Docker and MiniLM.
- [x] Document local setup, permissions, limits and client configuration in [the MCP guide](mcp-server/README.md).
- Deferred per design: hosted transports, GitHub writes, PR and coverage tools. Gemini stays offline.

## Phase 7 checks

- [x] Validate immutable evidence and ranges, reject contradictory measurements and keep unsupported model interpretations out of scores.
- [x] Apply versioned, configurable severity deductions with exact arithmetic, measured-weight coverage and critical gate precedence.
- [x] Produce JSON and text reports and test citation integrity, duplicate penalties, incomplete scans and the 96.3 example.
- Independent security adjudication is external to the current scanner set. No automatic critical escalation is inferred from suspected secrets.

## Phase 6 checks

- [x] Add a single LangGraph reviewer, provider interface, Pydantic decision schema and read-only LangChain search tool.
- [x] Implement scoped retrieval, evidence lookup, status reporting, local SQLite checkpoints, cancellation, resume and budget reservations.
- [x] Exercise malformed decisions, invalid evidence IDs, prompt injection, retries, missing credentials, interruption and budget exhaustion with offline test cases.
- [ ] Live provider smoke test deferred by user choice. Only the local replay and mock HTTP contract are covered. No Gemini accuracy or actual billing results are claimed.
- Model claims require independent evidence before promotion.

## Phase 5 checks

- [x] Bound Tree-sitter windows by symbol, lines and tokenizer size. Reject failed scans and omit flagged files.
- [x] Run local 384-dimensional MiniLM embeddings and reuse content within an owner scope.
- [x] Combine PostgreSQL full-text and Qdrant cosine rankings with reciprocal rank fusion. Include one import hop and source ranges.
- [x] Test isolated owners, revisions, evidence, cache reuse and purge retries against live services.
- [x] [Run 49972860112](https://github.com/nitinkumar18ad/RepoLens-AI/actions/runs/49972860112) measured 5/8 lexical, 8/8 semantic and 8/8 hybrid file hits at rank five. This synthetic smoke benchmark cannot establish production accuracy or distinguish semantic from hybrid quality. Repeat with held-out real projects during evaluation.

## Phase 4 checks

- [x] Integrate isolated Ruff, Radon, ESLint and Gitleaks checks through the shared engine and CLI.
- [x] Normalize findings, retain provenance, deduplicate rule hits and report complexity and coverage.
- [x] Add fixture checks for tool failures, invalid locations, missing input, secret redaction, language support and the end-to-end CLI.
- Require the scanner job in [CI](https://github.com/nitinkumar18ad/RepoLens-AI/actions/workflows/checks.yml) to pass before advancing. The Windows machine has no running Docker daemon.

## Phase 3 checks

- [x] Implement public repository imports, immutable tree and blob verification, exclusions and limits.
- [x] Extract symbols and import references with Tree-sitter and report dependency and framework hints.
- [x] Add mixed-language, malformed source, integrity, quota, path and size tests.
- [x] Passed 23 tests and imported five Python files from pypa/sampleproject at 621e4974 in [CI run 49970603572](https://github.com/nitinkumar18ad/RepoLens-AI/actions/runs/49970603572).

## Phase 2 checks

- [x] Created package layouts, dependency pins, FastAPI probes, local configuration, Compose, migration, vector initializer and CI.
- [x] Built and installed three local packages without external dependencies. Engine tests, syntax compilation and Compose configuration validation passed.
- [x] Installed pinned dependencies and passed pip check, Ruff and API tests on GitHub Actions.
- [x] Verified PostgreSQL migration round trip, repeated Qdrant initialization and service readiness. All four live-suite tests passed in [run 49969588987](https://github.com/nitinkumar18ad/RepoLens-AI/actions/runs/49969588987). Local Windows Docker execution remains unverified.

## Phase 1 checklist

- [x] Define MVP, exclusions, cost assumptions, scoring and acceptance tests in [PROJECT_SPEC.md](PROJECT_SPEC.md).
- [x] Document boundaries, trade-offs, schema, finding contract, HTTP API, workflow, MCP tools, threat model and folder layout in [ARCHITECTURE.md](ARCHITECTURE.md).
- [x] Sequence implementation and define evidence needed to advance.
- [x] Received authorization to start Phase 2. External model calls remain disabled.

## Implementation sequence

Each phase starts after its dependencies pass. Update this file and the README with commands, tested versions, limitations and results at each milestone. Keep the engine runnable before starting UI work.

| Phase | Work in order | Evidence to advance |
|---|---|---|
| 2 · Initialization (complete) | Check official compatibility matrices, select stable Python and Node versions, lock dependencies, create shared package, FastAPI health route, PostgreSQL migration, Qdrant collection, Compose profile, env template, lint and CI | Clean install, health checks, migration up/down and package import tests pass |
| 3 · Ingestion (complete) | Validate GitHub URL, pin SHA, enforce limits, classify files, parse symbols and imports, record exclusions | Fixture trees for all languages, moving branch, invalid paths, rate limits and truncated trees pass |
| 4 · Static baseline (implemented) | Isolate trusted scanners, implement redaction, normalize results, map complexity rules, deduplicate and record coverage | Local command produces real findings on labeled fixtures and reports missing tools without false passes |
| 5 · Retrieval (complete) | Chunk symbols, cache local embeddings, index redacted text, combine lexical and dense results, expand imports | Record top-five retrieval hits against lexical baseline and test owner isolation and purge |
| 6 · AI review | Implement provider interface, Gemini consent and budget controls, typed output, bounded LangGraph loop, cancellation and resume | Replay fixtures cover malformed responses, injection, timeouts and retries. Run a separately authorized live smoke test before claiming live support |
| 7 · Verification (implemented) | Resolve evidence, distinguish suspected from confirmed, merge findings, apply versioned scoring and generate reports | Engine milestone passes citation, duplicate, critical gate, unknown metric and arithmetic tests |
| 8 · MCP (implemented) | Package stdio server, implement read tools and static runs, document installation and permissions | Independent client lists and invokes tools without web processes. Verify denied paths and report parity |
| 9 · Web (implemented) | Add OAuth, owner-scoped routes, worker, Next.js landing, dashboards, detail filters, settings and deletion | Two-account end-to-end tests cover import through deletion, cancellation and degraded service |
| 10 · Advanced integrations (implemented) | After MVP validation, prioritize incremental indexing, cited chat, GitHub App events, approved comments and custom policy | Incremental and full results agree. Duplicate deliveries and stale approvals cause no writes |
| 11 · Evaluation (offline complete) | Run frozen comparative suite, review failure clusters, publish metrics and evaluate optional redacted Langfuse tracing | Reproducible results with raw counts, token costs and limitations |
| 12 · Release (pilot) | Harden images, verify restoration, load-test worker limits, check licensing, choose open-source license with owner, document deployment and rollback | Fresh-machine installation, recovery drill, CI and live demonstration pass |

Phase 10 is outside the MVP. Run Phase 11 evaluation and the essential Phase 12 release checks immediately after Phase 9 for the first release. Repeat them after advanced integrations.

## Evaluation protocol

Begin labels in Phase 3. Include known defects, clean controls, ambiguous lookalikes, cross-file logic, performance cases, approved defensive fixtures and historical before/after revisions. Use Crisis-Scope only when access is supplied. For its missing-data case, inspect the pinned implementation and expected behavior before assigning a label. Keep related revisions together when separating tuning and held-out cases.

Freeze SHA, policy, tool and model versions, prompt digest, budget and reference ranges. Run static only, model only with fixed excerpts, and hybrid retrieval on the same cases. Record repeated model trials separately. Match predictions one-to-one by issue class, file and overlapping labeled range. Count extra predictions as false positives and unmatched labels as false negatives. Report suspected and confirmed results separately.

- Precision = TP / (TP + FP). Recall = TP / (TP + FN). F1 = 2TP / (2TP + FP + FN).
- False positive rate = clean cases with any false alert / labeled clean cases. Mark undefined denominators unknown.
- Measure citation resolution and human-judged claim support separately. Record correct fixes / assessed fixes using trusted regression fixtures, and list unassessed fixes.
- Report retrieval hit@5, median and p95 elapsed time, token totals, retry counts and actual cost per completed analysis. Include failed runs separately.

The [offline benchmark](evaluations/RESULTS.md) records measured results and outstanding risks. Repeat it after changes to scanners, retrieval or scoring.
