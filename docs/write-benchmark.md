# SQLite write benchmark

Hosted Linux CI, Python 3.14, synthetic database with 100000 initial observations, 16 workers and 1600 additional writes. All writes committed; SQLite integrity and all three quota counter scopes reconciled.

| Metric | Result |
|---|---:|
| Writes/s | 1641.43 |
| P50 ms | 0.451 |
| P95 ms | 18.824 |
| P99 ms | 229.426 |
| Write wall seconds | 0.975 |
| Write CPU seconds | 0.503 |
| Fold events | 101600 |
| Fold seconds | 0.813 |
| Peak RSS MiB | 28.24 |

[CI evidence](https://github.com/armanrahmanto/MCP-Memory-Server/actions/runs/49804795276). Single synthetic run; no network, VPS, mixed read/write or sustained capacity claim. Tail latency remains a contention indicator.
