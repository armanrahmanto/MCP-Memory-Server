# Remote gateway benchmark

Synthetic ASGI workload, GitHub-hosted Linux runner, Python 3.14, 16 principals, 320 knowledge recalls, concurrency 32. No external network or production data.

| Metric | Before | After bounded gateway cache |
|---|---:|---:|
| Throughput req/s | 87.63 | 220.40 |
| P50 ms | 283.78 | 116.86 |
| P95 ms | 515.31 | 200.79 |
| P99 ms | 519.30 | 205.78 |
| Peak RSS MiB | 65.41 | 65.37 |
| CPU seconds | 1.93 | 1.43 |
| Isolation checks | 320/320 | 320/320 |

Runs: [before](https://github.com/armanrahmanto/MCP-Memory-Server/actions/runs/49803420419), [after](https://github.com/armanrahmanto/MCP-Memory-Server/actions/runs/49803639636).

Single runs on hosted infrastructure, not controlled repeated trials. No sustained rate, write-heavy, TLS or VPS capacity claim. Cache is bounded to 64 principals; authentication still occurs on every call.
