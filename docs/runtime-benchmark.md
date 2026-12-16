# Runtime and saturated context baseline
Evidence: https://github.com/armanrahmanto/MCP-Memory-Server/actions/runs/49798023370
Source: ef0d92fd8cee76a56303f7486fe70f2a981f9d31

100000 synthetic coding knowledge entries; Python 3.12 hosted Linux.
Isolated runtime (FastMCP initialized, no tokenizer, fixture preloaded):
- Peak RSS 59.32 MiB.
- Narrow retrieval P95 0.77 ms; broad P95 41.111 ms.
- Normal context 4438 / 4500 bytes, 989 o200k_base tokens.
- Complex context 11816 / 12000 bytes, 2621 o200k_base tokens.
All stated isolated runtime and saturation goals passed in this fixture.
Combined benchmark RSS 119.66 MiB still exceeds the 100 MiB target, but includes tokenizer and fixture loading.
This is not a guarantee for arbitrary text, other tokenizers, remote transport, multiple processes, real coding relevance or production load.
All four CI workflows at the source commit completed successfully.
