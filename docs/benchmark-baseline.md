# Agentmem baseline
Pinned upstream: 14a5b85b143285029fb72958424d903d8fe4b08c
Evidence: https://github.com/armanrahmanto/MCP-Memory-Server/actions/runs/49793373745
Source commit: 2cd23327fd00cae2830880a950c3053157d78087

| Metric | Python 3.12 | Python 3.14 |
|---|---:|---:|
| Functional tests passed | 189 | 189 |
| Cold start ms | 2.967 | 3.882 |
| 10000 inserts seconds | 0.913 | 1.028 |
| Recall p95 ms | 0.284 | 0.393 |
| Peak process RSS MiB | 28.91 | 29.75 |
| Synthetic exact-term recall@5 | 1.0 | 1.0 |

FTS5-only, synthetic corpus, GitHub hosted Linux. 107 upstream quality tests remain unrun in the green baseline due to unavailable author-local corpus. Peak RSS is not incremental gateway RAM. Namespace filtering is not authentication. No semantic relevance, production load, or concurrent write guarantee follows from these results.

Decision: retain Agentmem without core changes. Do not invoke global quadratic consolidation or age-based learned-memory archival automatically. Next gates: secret scan, bounded context, evidence retention, concurrency, authenticated project isolation, deployment rollback. No live data or VPS changes.
