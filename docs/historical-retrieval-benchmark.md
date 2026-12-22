# HI7 — historical retrieval quality and resource comparison

Date: 2026-12-22. Last operator-confirmed deployed source baseline
`922ada416ad9a02367f324de617acc6bd1eabd63`; candidate HI6 merged
`91e69314eb70669accfca040b7f40f8e60c4559e` (PR #15). No production
data, service, credentials, configuration or deployment touched.

## Method

Run `python scripts/benchmark_history.py --source /path/to/checkout --rows 10000 --repeats 100`
against each source separately. MCP-SSH isolated target workspace, Python
3.14.4, fresh synthetic SQLite DB/process per run. The baseline extensions
were reconstructed in a temporary directory from the unchanged candidate
modules and seven exact baseline GitHub blobs (all Git blob hashes
verified); the one added candidate-only module was removed. GitHub
compare confirmed there are no other modified extensions. No MCP SDK,
network, model tokenizer or live daemon measurements. Fixtures have a
pre-migration raw note, dated supersession, cross-key conflict, expiry,
accepted/rejected/pending observations, cross-project data, incident with
40 pending events, and 1k or 10k unrelated keys (every tenth typed).
Identical fixtures and repeat counts per pair; seed and initial fold
replay excluded from timed calls. Timings are single process sequential
measurements; not SLA or capacity tests. Source-level integrity audit
passes in all runs.

## Quality (all three paired runs)

| Criterion | Baseline | HI6 |
|---|---|---|
| Past and current effective values | Pass | Pass |
| Expiry, cross-key conflict | Pass | Pass |
| Pending cannot replace verified value | Pass | Pass |
| Unknown legacy effective time | Pass | Pass |
| Project isolation and no raw poison in broad context | Pass | Pass |
| Exact empty structured replay rejected | Pass | Pass |
| Omitted structured replay rejected | Fail | Pass |
| Selected assertion effective interval | Missing | Pass |
| Ledger verification/legacy unknown provenance labels (2 checks) | Missing | Pass |
| History hides pending, preserves decision receipt, old interval, unknown legacy recording time (4 checks) | Unsupported | Pass |
| Discovery finds recent and buried keys without another project's or pending-only keys | Unsupported | Pass |
| Offline integrity audit | Pass | Pass |

19 checks: baseline 10 pass, 4 fail/missing, 5 unsupported; candidate
19 pass, repeated three times. This is a feature/fixture comparison, not
statistical semantic accuracy or independent factual validation.
Both ordinary bootstrap responses omit the buried historical key.
Exact-key baseline already supports as-of lookup if the key is known.

## Latency, memory, database

Wall latency per call in ms (p50 / p95). RSS is peak benchmark process,
not full service. Shared-host wall variance is substantial; CPU is
reported separately below.

| Distractors | Repeats | Revision | Broad | Narrow | As-of | Typed observe | Peak RSS MiB | DB bytes |
|---:|---:|---|---:|---:|---:|---:|---:|---:|
| 1,000 | 50 | Installed baseline | 6.702 / 56.518 | 3.389 / 53.275 | 3.259 / 53.456 | 2.028 / 3.284 | 28.94 | 557,056 |
| 1,000 | 50 | HI6 | 7.489 / 57.868 | 3.068 / 52.845 | 3.289 / 53.1 | 1.948 / 2.317 | 29.12 | 557,056 |
| 10,000 | 50 | Installed baseline | 6.936 / 57.429 | 3.834 / 54.064 | 3.973 / 54.308 | 1.774 / 2.148 | 31.6 | 3,706,880 |
| 10,000 | 50 | HI6 | 8.318 / 58.221 | 3.927 / 53.592 | 4.125 / 53.767 | 1.974 / 2.598 | 31.75 | 3,706,880 |
| 10,000 | 100 | Installed baseline | 6.856 / 57.427 | 3.92 / 53.663 | 3.87 / 53.209 | 1.929 / 2.357 | 31.59 | 3,731,456 |
| 10,000 | 100 | HI6 | 7.779 / 57.74 | 3.78 / 53.925 | 3.916 / 53.818 | 1.996 / 4.006 | 31.78 | 3,731,456 |

For 10k/100, process CPU ms/call (baseline / candidate): broad
6.923/7.847, narrow 4.080/3.954, as-of 3.755/3.946,
typed observe 1.934/2.021. Broad wall p95 +0.55%; typed observe
p95 +70.0% (+1.649 ms) on the repeat, vs +20.9% (+0.450 ms) in the
50-call pair and -29.4% at 1k. Do not infer consistent write regression
magnitude or waive previous relative 20% gate. Median write change on
10k/100 is +3.5%; peak RSS differs by 0.19 MiB and DB sizes match.

## Encoded bytes and end-to-end search cost

| Retrieval (10k/100) | Baseline bytes | HI6 bytes | HI6 p50 / p95 ms |
|---|---:|---:|---:|
| Broad bootstrap | 6,434 | 8,802 | 7.779 / 57.740 |
| Exact current key | 337 | 374 | 3.780 / 53.925 |
| Exact as-of | 338 | 480 | 3.916 / 53.818 |
| History first page (policy) | unsupported | 799 | 1.956 / 19.365 |
| Discovery first page | unsupported | 195 | 2.419 / 6.783 |

Metadata increases broad byte size 36.8%; narrow 11.0%, as-of 42.0%.
A single known-key call remains much smaller than broad bootstrap.
History of the incident with 40 pending events recovered the one verified
event in two pages, 343 total response bytes, no untrusted content.

**Critical efficiency limitation:** the discovery index bounds each
page, not the entire search. Complete substring search for deployment
(with one recent and one buried matching key) costs:

| Distractors | Calls | Total response bytes | In-process wall ms |
|---:|---:|---:|---:|
| 1,000 | 32 | 4,969 | 131.831 |
| 10,000 (50 repeats elsewhere) | 313 | 48,559 | 1,688.364 |
| 10,000 (100 repeats elsewhere) | 313 | 48,559 | 1,817.766 |

Unrelated keys increase client calls and aggregate bytes nearly linearly.
The first result is cheap; the oldest requires walking the collection.
These are full walks, not equivalent to one broad bootstrap, which
misses the buried key. Extra MCP envelopes, request bytes, network and
model reasoning are excluded; actual token billing is unmeasured.
Do not claim scalable, economical unknown-key discovery based on
bounded per-page cost alone. Discovery is lexical; synonyms, differently
named keys and semantic recall are not evaluated here.

## Decision

Historical correctness, existing fail-closed truth handling and isolation
pass the selected synthetic fixtures. No new runtime code/schema was
changed in HI7. Reuse HI6 exact-head CI (4/4) and earlier synthetic
recovery evidence; this benchmark does not independently validate
semantic truth, private legacy debt or production compatibility at
runtime. Relative write-p95 gate is not consistently met, although
absolute overhead is small and medians/CPU are similar. The new
material blocker for the adaptive feature is unbounded aggregate
discovery cost for sparse old matches. Before an upgrade readiness
decision, address this precise issue proportionately, preserving
historical retrieval and existing authority boundaries, and remeasure
the same sparse workload. No independent validator, scheduler or
automatic production rollout.
