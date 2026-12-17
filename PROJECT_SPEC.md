# RepoLens AI | MVP specification

Phase 1 · Proposed for approval · 17 December 2026

A developer should be able to ask “What should I fix before merging?” and trace every answer to a particular revision. The first release reviews a public GitHub snapshot on demand. It has two clients, a signed-in dashboard and a standalone local MCP server. Neither changes the repository.

## Release boundary

1. Sign in with GitHub for web access. Submit a public github.com owner/repository URL and optionally a branch or commit. Resolve the default branch if omitted. Record the immutable SHA before reading files.
2. Show the file inventory, detected frameworks, manifests, language counts and exclusions. Review Python, JS, JSX, TS and TSX. Proposed limits are 500 eligible files, 256 KiB per file and 10 MiB total selected source. Skip generated, vendored, binary and oversized files with reasons. Reject oversized totals before model calls.
3. Run deterministic checks first. Offer an explicit hybrid mode that sends selected redacted excerpts to Gemini after disclosure and consent. Keep static review usable without an API key. Show progress, cancellation, incomplete stages and history.
4. Display category scores, gate, analyzed files, severity counts and actionable findings. Filter by severity, status, category and path. Compare source with proposed edits when available. Label untested suggestions. Avoid speculative patches when context is insufficient.
5. Expose the same evidence and report to a local MCP client without requiring the web server. Include reproducible evaluation with both products.

Defer private repositories, chat, PR automation, hosted MCP, user-defined rules, multi-agent specialization and incremental indexing. No arbitrary code execution or automated pushes. A score describes measured checks only.

## Scoring policy v1

| Category | Weight | Candidate evidence |
|---|---:|---|
| Security | 20 | Redacted scanner alerts with independent confirmation |
| Reliability | 20 | Validated correctness rules |
| Maintainability | 15 | Complexity threshold violations |
| Performance | 15 | Confirmed inefficient patterns |
| Architecture | 10 | Resolved import cycles |
| Readability | 10 | Named lint rules |
| Testing | 5 | Validated coverage artifact if available |
| Documentation | 5 | Export documentation checks |

Version the rule mapping, weights and thresholds. Require nonnegative weights totaling 100. Assign one primary category per unique confirmed issue. For each category with complete applicable checks and positive eligible source lines, compute max(0, 100 − sum(points) / max(1, eligible nonblank source lines / 1000)). Critical, high, medium and low cost 40, 15, 5 and 1 points respectively. Informational and suspected findings cost zero. Count each metric threshold breach once, including when a scanner also reports it.

Show unknown for absent or incomplete checks. Divide the weighted total by the sum of measured weights and round once to one decimal. Display that weight coverage alongside the score. Zero measured weight means no score. A confirmed critical security issue always fails the gate. Otherwise incomplete required checks or missing security coverage mean indeterminate. Pass only when all required checks finish and no blocking issue remains.

Example fixture for arithmetic only. One high reliability issue across 2,000 lines gives 92.5. With security at 100 and only those categories measured, the result is 96.3 using half-up rounding, with 40% weight coverage.

## Cost envelope

Local pilot on existing hardware using local embeddings, PostgreSQL, Qdrant and open-source tools has an estimated $0 incremental hosting bill, excluding electricity, connectivity and labor. Reserve $25–60/month as a planning allowance for one hosted machine and backups pending sizing and a vendor quote. No managed databases or paid tracing assumed.

Using [Google's Gemini pricing](https://ai.google.dev/gemini-api/docs/pricing) for 2.5 Flash-Lite standard text as a cost example, 30,000 input tokens at $0.10/million plus 3,000 billed output tokens at $0.40/million gives $0.0042 per review, $0.42 per 100 or $4.20 per 1,000. A hosted pilot at 1,000 such reviews would budget $29.20–64.20/month before taxes, extra traffic and retries. Recheck model availability, rates and data terms before activation. Free quota is excluded from estimates. Default external spending to zero until enabled. Enforce a proposed $0.02 per job and $5 monthly ceiling including retries by reserving maximum call cost before dispatch.

## Acceptance tests

- Import one pinned fixture per language and a mixed repository. Verify SHA, symbol ranges, exclusions and isolation across two accounts. A moved branch must leave prior evidence unchanged.
- Reject out-of-scope URLs, over-limit input and traversal paths. Canary secrets must be absent from prompts, logs, reports and MCP responses. Repository instructions must never trigger actions.
- Run without credentials for Gemini, then simulate an outage in hybrid mode. Preserve static results and disclose missing coverage. Cancel a running job and verify cleanup and no subsequent model calls.
- Reject wrong ranges and invented excerpts. Merge duplicate rule hits. Reproduce the arithmetic above and fail a critical security fixture even at high overall score.
- Verify dashboard filters and source links. Compare normalized API and MCP reports for identical input, policy and recorded model output.
- Publish a reproducible three-way evaluation with raw counts, limitations and costs. Require every displayed citation to resolve and zero unsupported confirmed claims on the release fixtures. Review hybrid precision and recall against static before enabling hybrid by default.

See [architecture](ARCHITECTURE.md) and [delivery plan](DEVELOPMENT_PLAN.md). For implementation status and measured limits, see the [Phase 11 evaluation](evaluations/RESULTS.md).
