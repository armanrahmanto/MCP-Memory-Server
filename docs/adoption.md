# Adoption checkpoint
Selected upstream: https://github.com/oxgeneral/agentmem
Pinned commit: 14a5b85b143285029fb72958424d903d8fe4b08c
Upstream package metadata: agentmem-lite 0.3.0, MIT, alpha classifier.
Decision: use source checkout in an isolated ignored directory, preserve original license, prefer stdlib mode, no embeddings download by default. Upstream is not yet runtime-tested. No production data or deployment.
Acceptance gates: upstream tests, measured RSS and latency, namespace authorization, concurrent writes, non-destructive consolidation, evidence retention, checkpoint recovery and compatibility with existing MCP transport. Do not claim success before observing results.
