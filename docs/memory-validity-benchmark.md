# MV6 — synthetic regression and resource gate (2026-12-22)

Baseline: reconciled pre-MV revision `7607a270e6d9118a3eb72f46e8e2062e0cfbf608`.
Candidate: MV5 merged `0898dd910f7efb9073f51fbad80eecf182965ccb` plus
the incremental JSON budget accounting change in this PR. Sources used by
both workloads were checked against GitHub blob hashes; isolated Linux
scratch, Python 3.12.16, local SQLite/WAL, no production data or network.
No old validator was run. CI at MV5 exact head passed four checks; after
the scoped context change, 13 focused context/temporal/remote tests passed,
including exact byte-budget/Unicode and stale/isolation behavior. Full CI
on this PR is still required.

## Workload

`scripts/benchmark_validity.py` runs via PYTHONPATH against an exact source
checkout; use baseline for pre-MV, raw for upgraded legacy calls, typed for
upgraded calls with one atomic assertion. Each fresh process bulk seeds
1k/10k/100k distinct verified keys in one project, replays the actual fold,
then times actual gateway observe and default bootstrap calls (64 claims,
12,000 byte limit). Typed seeds include one claim per evidence. Seed and
fold replay are not part of timed calls. The same fixture size and raw text
are used; typed representation is not a semantic-equivalence test.
After the initial 30-call comparison and one optimization, small datasets
were repeated with 100 calls because shared-host p95 jitter was visible.
Use 100-call results for 1k/10k, 30 for 100k below. These are single runs
per mode, not production capacity or sustained load tests. Run each mode
in a fresh process; e.g. `PYTHONPATH=/path/to/checkout python scripts/benchmark_validity.py --mode typed --rows 100000 --repeats 30`.

## Latency and CPU

Milliseconds per call; each cell is p50 / p95; CPU is process CPU per
bootstrap call, not wall time or idle service CPU.

| Rows | Mode | Observe p50 / p95 ms | Bootstrap p50 / p95 ms | Bootstrap CPU ms |
|---:|---|---:|---:|---:|
| 1,000 | baseline | 0.510 / 1.683 | 3.118 / 7.863 | 3.759 |
| 1,000 | raw | 0.644 / 1.789 | 1.618 / 3.540 | 1.856 |
| 1,000 | typed | 0.755 / 1.647 | 3.667 / 8.589 | 4.157 |
| 10,000 | baseline | 0.401 / 1.528 | 3.552 / 7.967 | 4.213 |
| 10,000 | raw | 0.618 / 2.191 | 1.737 / 3.785 | 2.007 |
| 10,000 | typed | 0.672 / 1.535 | 4.233 / 8.876 | 4.739 |
| 100,000 | baseline | 0.556 / 1.451 | 10.712 / 16.293 | 11.729 |
| 100,000 | raw | 0.722 / 1.299 | 1.139 / 2.994 | 1.308 |
| 100,000 | typed | 0.792 / 0.949 | 3.679 / 4.293 | 3.775 |

| Rows | Fixed examined | Candidate p95 ms | Hot examined / continuation | Narrow bootstrap p95 ms | Narrow bytes | Guardian cycle p95 ms |
|---:|---:|---:|---|---:|---:|---:|
| 1,000 | 4 | 0.124 | 16 / yes | 3.499 | 346 | 7.441 |
| 10,000 | 4 | 0.086 | 16 / yes | 3.350 | 352 | 6.546 |
| 100,000 | 4 | 0.024 | 16 / yes | 1.241 | 358 | 6.135 |

All candidate plans used covering index `claim_candidates
(project,subject,predicate,qualifier,id)`. Fixed candidate work stayed
4 rows from 1k to 100k; hot key with 80 observations returned 16 examined
and continuation, and exact-key bootstrap returned temporal_incomplete.
No pairwise scan. The guardian measurement is one pending observation,
three authenticated dispatch calls (batch/propose/apply), deferred
resolution; 542 bytes of batch payload at 100k. It excludes AI reasoning
latency, TLS and model tokens.

Before the incremental JSON fix, typed bootstrap p95 at 100k was 8.931 ms
and CPU 6.811 ms/call; after it was 4.293 ms and 3.775 ms/call. Raw
bootstrap emits the same legacy JSON; the fix accounts each ASCII-encoded
item and comma once rather than reencoding the growing array per item.

## Bytes and memory (100k, 30 calls)

| Mode | SQLite file MiB after checkpoint | Bootstrap response bytes / claims | Worker tools / schema bytes | Idle RSS MiB before workload | Peak RSS MiB |
|---|---:|---:|---:|---:|---:|
| Baseline | 28.93 | 6,114 / 64 | 8 / 4,130 | 47.68 | 50.09 |
| Raw | 34.53 | 6,114 / 64 | 8 / 4,537 | 47.72 | 49.81 |
| Typed | 48.90 | 11,932 / 58 | 8 / 4,537 | 47.73 | 49.81 |

Typed has extra temporal/provenance content and can fit fewer claims in
the same byte budget. At 100k the narrow query returned 358 bytes versus
11,932 for broad typed bootstrap, about 97% fewer serialized bytes for
the narrower result, not equivalent information or guaranteed token
savings. Worker tool count remains 8; schema bytes rise 9.9%. Guardian
tool count 6. No installed model tokenizer or actual billing telemetry:
bytes are reported as a proxy, not token counts. Peak/idle RSS includes
the Python/MCP benchmark process; not production daemon memory.
DB file growth measures existing indexes/metadata and one assertion per
seed, not WAL growth during a real workload.

## Existing remote benchmark reused

One run per source of unchanged `scripts/benchmark_remote.py`, synthetic
ASGI knowledge recall (16 principals, 320 requests, concurrency 32):

| Metric | MV0 | Candidate |
|---|---:|---:|
| p95 latency ms | 225.22 | 200.10 |
| Requests/s | 205.56 | 221.92 |
| CPU seconds | 1.554 | 1.441 |
| Peak RSS MiB | 51.92 | 52.07 |
| Isolation checks | 320/320 | 320/320 |

No external network or private evidence. This verifies the unchanged hot
knowledge path on these runs, not sustained service capacity.

## Gate decision

- Bounded candidate work, hot-key fail closed, byte budgets, tested
  isolation and synthetic recovery: pass on observed workloads.
- Relative p95 latency gate (initial <=20% overhead): **not fully passed**.
  Raw 10k observe p95 was 2.191 ms vs 1.528 ms (+43%); typed recall at
  smaller sizes varies across runs (100-call repeat +9.2% at 1k, +11.4% at
  10k, but earlier 30-call samples exceeded 20%). All default bootstraps
  stayed bounded; raw/typed 100k recall is faster. No claim that every
  workload meets the target. Do not relax the gate or add unrelated code.
- RSS is below proposed ceilings in this synthetic process; target VPS
  headroom, latency, peak/idle CPU and actual token consumption unverified.
- Recommend exact-key recall for targeted coding context and a manual
  guardian. No scheduler, automatic validation, production migration,
  credential provisioning or cutover approved.

Next: after CI, confirm repeatable write/recall and resource headroom in
an isolated authorized target-host workspace (not production); then
request explicit deployment approval only if gates pass. Use disposable
restored snapshot for actual private debt count/extraction only with
authorization. Preserve non-MV live gates. Software rollback to an older
binary may not understand temporal semantics; don't allow old agents to
write during rollback, retain new evidence, block guardian credentials
and use reviewed offline reconciliation/recovery. Do not replace a live
database with an old snapshot that loses newer events.


## Target-host follow-up (2026-12-22)

MV6 PR #8 merged at `9550cf39016356df31d3f281525778f8ef3e8b45`, all four
CI checks passed on `2f54fb48e0cb3a3b99462e617fe856219887c776` and merge
tree matched. MCP-SSH isolated workspace synchronized successfully from
MV0 to that revision; no production DB, service or credential access.
The workspace Python 3.14.4 lacks the MCP SDK. Instead of installing any
dependency, added optional `--skip-tool-schema` to the benchmark only;
schema/RSS for full SDK are not measured in this follow-up. Each mode ran
100 calls, 10k synthetic rows, same existing benchmark, same target-host
sandbox, sequential processes. Baseline used preserved recovery source
`4d5ad6a570cebaf7e35a3899c494e85da00f55d3` (runtime source reconciled
into MV0, not the same Git commit). No changes to that branch's commit.
Temporary benchmark edits were restored/deleted by exact hash and
workspace switched back to clean current main. No real memory copied.

| Mode | Observe p50 / p95 ms | Bootstrap p50 / p95 ms | Observe CPU ms/call | Bootstrap CPU ms/call | Peak RSS MiB (without SDK) |
|---|---:|---:|---:|---:|---:|---:|
| baseline | 1.176 / 1.476 | 9.597 / 60.117 | 1.201 | 9.639 | 25.58 |
| raw | 1.508 / 2.071 | 3.534 / 53.055 | 1.538 | 3.586 | 30.33 |
| typed | 1.914 / 2.555 | 9.611 / 59.777 | 1.954 | 9.350 | 30.60 |

Raw write p95 overhead +40.3%;
typed +73.1%. Absolute p95 increase
0.595 /
1.079 ms, respectively.
Typed narrow retrieval p95 51.889 ms,
CPU 2.948 ms/call and 352
bytes. Fixed candidate p95 0.086 ms, four
examined; hot 16 examined plus continuation and temporal_incomplete.
Guardian cycle three calls p95 59.302 ms,
CPU 8.213 ms and batch 539
bytes. Raw/typed recall wall p95 similar to or better than recovery baseline;
all showed large p50/p95 gaps, suggesting scheduling/IO variance in the
shared sandbox, not an independently established cause. Process CPU is
not host utilization. VPS sandbox results exclude full MCP SDK, real
network, real workload or sustained service measurement.

**Decision:** the proposed relative write-p95 gate remains not passed
despite small absolute cost; no automatic relaxation or production
cutover. Candidate selection, hot-key bound and SQLite-only memory
headroom behave as expected. Recommend avoiding more architecture or
large benchmarks solely to optimize sub-millisecond/millisecond
absolute overhead. Obtain operator decision on whether to retain the
relative target and optimize further, or explicitly accept measured
overhead for a separately authorized controlled pilot with monitoring
and rollback. Full live gates remain. Actual token billing and target
full-service headroom not established by this run.
