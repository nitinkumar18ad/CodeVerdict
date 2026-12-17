# Phase 11 evaluation results

**Keep static review as the default.** It found 8 of 13 labeled issues without flagging a clean case. Adding scripted responses caught more issues, but repeated some scanner findings. This test measures how RepoLens handles evidence and findings. It cannot establish the performance of Gemini.

[Measured run](https://github.com/nitinkumar18ad/RepoLens-AI/actions/runs/50074047827) · [Raw results](results.json) · [Reproduction instructions](README.md) · [Cases and labels](cases.json)

The frozen run at commit `420d72294aee589a9c795222d5271ab61b7d3030` included 12 positive cases with 13 labels and 7 clean controls. All 95 case runs completed, with zero retries and zero failures. The same 19 cases were used in each row. A and B are scripted variants. The hybrid rows include static results.

| Mode | True positives | False positives | Missed | Precision | Recall | F1 | Clean cases flagged |
|---|---:|---:|---:|---:|---:|---:|---:|
| Static | 8 | 0 | 5 | 100% | 61.5% | 76.2% | 0/7 |
| Fixed excerpt A | 8 | 2 | 5 | 80.0% | 61.5% | 69.6% | 2/7 |
| Fixed excerpt B | 6 | 0 | 7 | 100% | 46.2% | 63.2% | 0/7 |
| Hybrid A | 13 | 6 | 0 | 68.4% | 100% | 81.3% | 2/7 |
| Hybrid B | 12 | 3 | 1 | 80.0% | 92.3% | 85.7% | 0/7 |

## What went wrong

1. **Missing context.** Static checks missed empty input, repeated list lookup, a missing reading classified as safe, a valid zero replaced by a default, and the historical Qdrant request bug. Both fixed-excerpt variants missed the reading case because the return value lived in another file. Both hybrid variants received that file and matched the label.
2. **Lookalikes.** Variant A flagged a guarded mean and a debugger statement inside a string. B skipped both patterns entirely, so it also lost valid matches. The scanner still found the real debugger in hybrid B. Two false alerts on seven clean cases give A a 28.6% clean-case false positive rate.
3. **Repeated alerts.** Four of hybrid A's six extras repeated two undefined names, a duplicate key and a debugger statement. All three extras in B were duplicates. The one-to-one scorer counts them as false positives even when the underlying observation is valid. The next improvement is to group matching scanner and model claims by rule, path and overlapping range while retaining provenance. Repeat the comparison on unseen inputs before changing defaults.

## Evidence, cost and time

| Mode | Confirmed TP / FP / FN | Suspected TP / FP / FN | Resolved citations | Advice checks passed / assessed | Unassessed | Median ms | p95 ms |
|---|---|---|---:|---:|---:|---:|---:|
| Static | 8 / 0 / 5 | 0 / 0 / 13 | 8/8 | No assessments | 8 | 299.29 | 989.36 |
| Fixed A | 0 / 0 / 13 | 8 / 2 / 5 | 10/10 | 3/3 | 7 | 23.50 | 75.34 |
| Fixed B | 0 / 0 / 13 | 6 / 0 / 7 | 6/6 | 2/2 | 4 | 13.28 | 30.37 |
| Hybrid A | 8 / 0 / 5 | 9 / 2 / 4 | 19/19 | 3/3 | 16 | 350.61 | 1035.72 |
| Hybrid B | 8 / 0 / 5 | 7 / 0 / 6 | 15/15 | 2/2 | 13 | 343.65 | 1026.86 |

All 58 displayed references resolved. Every confirmed finding matched a label. Independent human review of claim support is still unmeasured. The ten advice checks repeat three trusted regression examples across modes. No repository patch was applied. The remaining 48 suggestions are unassessed.

All three search modes retrieved the target line first on 19/19 queries, so hit@5 was also 19/19. These queries share vocabulary with their targets and the comparison uses just six neutral distractors per case. It cannot distinguish the retrieval methods. The earlier eight-query paraphrase benchmark remains a separate result.

Generation used zero billed input tokens, zero billed output tokens and $0 per completed trial. Local embeddings ran in CI. Timings exclude installation and indexing, and replay has no provider latency. No costs for live inference can be inferred. Hosted tracing stayed off. See the [trace review and limitations](README.md#evidence-fixes-and-tracing).

## Release decision

The automated evidence and confirmed-label checks passed on these fixtures. The two historical revisions come from the same project, and scripted responses were authored for the examples. Before enabling hybrid review by default, obtain independent support judgments, evaluate unseen repositories and run a separately authorized live comparison. Phase 12 operational checks remain open.
