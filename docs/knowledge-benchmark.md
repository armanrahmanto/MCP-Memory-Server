# Hierarchical knowledge baseline
Evidence: https://github.com/armanrahmanto/MCP-Memory-Server/actions/runs/49797628233
Source: 60afd727c5244979f143d8c8ce38c40aaea35557

100000 synthetic records, 10 scopes, 100 narrow queries, 10 broad queries.
Python 3.12 hosted Linux, o200k_base tokenizer.
Fixture load: 2.584 s. Narrow P95 1.189 ms; broad P95 68.934 ms.
Exact-topic precision 1.0; observed scope leakage 0.
Mean bounded retrieval 501 tokens versus 2042 matching tokens (75.47% reduction).
Bootstrap 749 tokens for both budgets; fixture did not saturate either budget.
Peak RSS 119.45 MiB: misses 100 MiB goal; includes tokenizer and fixture loading.
CI success is not a pass of every performance target.
No semantic relevance, recall completeness, transport overhead, remote authentication or production resource guarantee.
Next: isolate engine RSS from tokenizer process, measure broad-query and saturation cases, then integrate Agentmem safely.
