# Coding knowledge architecture (M7-K)

Separate reusable programming knowledge from project state. Authorized read scopes are global, language, domain, language+domain, and project. Scope selection comes from trusted project configuration, never arbitrary caller namespaces. Global/language/domain knowledge is explicitly promoted after review and must be sanitized for reuse; private project evidence remains private. No implicit promotion from a passing test.

Initial languages: Python, Rust, MQL4, MQL5; extensible identifiers. Domains include office administration, crypto trading, forex EA and infrastructure. Categories: regression, anti-pattern, proven-code, architecture, API, optimization, standard, domain-rule, compiler, preference, test. Version-specific applicability must be checked before reuse. Project state and checkpoints remain separate.

Bootstrap target: 1500 tokens normally, 4000 for complex work. These are design targets, not measured results. Enforce serialized byte limits independently, then measure actual tokenizer counts and cumulative tool overhead. Use lazy task-specific retrieval; prioritize relevant verified claims and explicit conflict warnings, not entire scopes. Keep source references and short summaries, fetch full source only when needed. Unverified observations never become shared rules by default.

Implementation sequence: scoped taxonomy and trusted project profiles; evidence-backed promotion and revocation; bounded FTS retrieval and deduplication; MCP integration; independent retrieval quality/token benchmark; authorization and leakage tests. Agentmem remains pinned; evidence ledger is authoritative. No production data in this public repository.
