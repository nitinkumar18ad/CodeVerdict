# CodeVerdict evaluation v1

## Reproduce the run

Use a full Git clone with both historical commits. Follow the root README to install the pinned Python environment, start disposable PostgreSQL and Qdrant services, apply migrations, initialize the collection, build the isolated scanner image and run `codeverdict-search setup`. The review provider is a local fixture. No model service or hosted tracing account is needed.

Run these commands from the repository root.

```sh
python -m pytest tests/test_evaluation.py tests/test_web.py
python -m evaluations.run --output outputs/evaluation.json
```

The first command exercises scoring, evidence binding, replay, trace filtering and static web/MCP parity. The second uses real containerized scanners, MiniLM, PostgreSQL and Qdrant. Run it against a disposable stack. Each invocation uses a fresh owner scope and attempts to purge its indexes even on failure. CI also records a compressed JSON copy in its logs. The checked-in results retain the evaluated commit, raw predictions, source identities, retrieval ranks, prompt hashes, trial durations and all counts. Compare counts first. Latency varies by host and equal retrieval scores may reorder.

## What is frozen

- `cases.json` contains 17 synthetic examples and two historical CodeVerdict snapshots. The historical pair uses the complete search module from each Git commit. Line 22 determines the request method. The call with a query-only suffix needs PUT. The prior implementation chose POST. Both revisions are in this evaluation together.
- Synthetic revisions are SHA-1 fingerprints of canonical file maps, distinct from Git commit identifiers. Labels are issue class, relative file and inclusive line interval. An empty list denotes a clean control for the selected rules. The zero-default case assumes explicit zero is valid. The mean contract returns zero on empty input. The membership cases use integer IDs. A missing feed value must be unknown. The synthetic feed examples are independent of Crisis-Scope.
- `freeze.json` pins the suite, code, tool versions, screening policy, embedding model, system instructions, decision schema, weights and per-job budget ceiling. Per-call payload hashes are in the raw results. Version changes require review and a new freeze. These examples are visible to the replay author. There is no blind test of a trained model or external project.
- Each case uses six neutral distractor modules for retrieval, excluded from the static defect corpus. Hit@5 requires the target file and line in the first five returned chunks. The query and target are fixed before execution. History cases also have other competing functions in the real file.

## How to read the comparison

Static uses the actual scanner report. Fixed replay gets one preselected, verified chunk containing the target line. Hybrid combines the same static report with a replay over the top five retrieved chunks, including dependency expansion. This benchmark uses a fixed query and no static anchor to isolate retrieval. It differs from the interactive CLI's default query and anchoring. The two replay variants use scripted excerpt matches in `replay.json`. Variant B abstains on debugger and empty-mean markers. Cross-file claims require a second marker. Both pass through the production journal, LangGraph, decision schema and citation validation. They are deterministic test scenarios, not independent model samples.

A matched finding needs a verified reference, matching class and file, and an overlapping range. Maximum one-to-one matching counts duplicates as extra predictions. Unmatched labels count as misses. The clean false positive rate counts clean cases with at least one alert, once each. Confirmed and suspected subsets each use the full label set as denominator. Do not add their match counts together. Undefined rates are null. Failed or partial trials are counted separately and fail the check. CI also blocks unresolved citations and unmatched confirmed findings.

Timings exclude setup, indexing and embedding downloads. Hybrid duration adds the measured scanner duration to the retrieval and graph duration. Both hybrid variants reuse the measured scan. The median and nearest-rank p95 summarize completed cases. Replay consumes zero billable generation tokens. No estimate of live model latency, cost or accuracy follows from these timings. The USD amounts exclude local compute and CI costs.

## Evidence, fixes and tracing

A resolved citation establishes revision, file digest and valid nonempty lines. Replay also checks the exact excerpt digest. Label agreement is an automated proxy. Independent human claim support remains unassessed. `regressions.py` tests trusted implementations of three exact suggestions for specific cases. These are checks of advice on small examples. They do not apply patches, execute submitted repositories or certify a complete fix. All other suggestions stay unassessed.

Hosted Langfuse export remains off. For this pilot the local JSON supplies the needed counts and timings. The trace projection test permits only numeric mode, completion, elapsed time, retries and finding count. It excludes code, prompts, identifiers, file paths and free-form error messages. Before any hosted pilot, review retention, access, costs and consent and verify redaction at the destination. No Langfuse connection or live transmission was tested.

The published results retain the original runner fingerprint in `freeze.v1.json`. The new fingerprint in `freeze.json` accounts for the Python package rename. These cases use individual snippets and v1 scoring. Repository-level v2 scores are checked separately with a pinned repository. Paths in historical fixtures refer to their original Git commits.
