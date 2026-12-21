# Architecture baseline and project state — 2026-12-17
Status: design baseline established for review; no deployment authorization.
Repository: armanrahmanto/MCP-Memory-Server. Integration base commit: 2334693 (original M12 series).
Do not renumber historical milestones. The local M8.1–M8.9 extension series was developed on top of M12; treat it as an uncommitted integration workstream, not a rollback or release.
## Purpose
Shared bounded project context, reviewed coding knowledge, evidence, task coordination and recovery across agents and sessions. Computer automation is an optional client integration, not the core.
## Architecture
Authenticated MCP gateway binds agent/project/role. SQLite evidence ledger is authoritative; folded project context and reviewed versioned knowledge are derived. Observations are untrusted until reviewed. Task queue, leases, fencing and checkpoints support coordinated tasks. Local trusted administration handles review, promotion, integrity, backup and recovery. GitHub/CI evidence is external verification, not automatic semantic proof. Agentmem index is optional, not authoritative.
Computer: direct email instruction via send-only Gmail adapter; unique instruction ID; authenticated memory_observe markers received/completed/failed; independent evidence verification before a next instruction. Do not require Gmail read or task claim for this direct-instruction mode. Queue wake-up planner remains a separate optional mode, disabled, not a second active controller. No automatic scheduler until live acceptance. Operator controls start/pause/stop and budgets; stop cannot cancel external work already running.
## Evidence and current status
- MCP connectivity verified; exact deployed revision not verified.
- Local suite: 103 tests passed in 6.094 seconds on 2026-12-17; synthetic integration test covers two instruction cycles, not live Gmail or Computer.
- Integration source changes remain local and uncommitted; no integration release.
- Operator confirms OAuth authorization blockage resolved; token persistence and live send not independently verified.
- ProjectControl currently stores state but gateway and InstructionController do not enforce it. TriggerPlanner and InstructionController have separate state/budget controls. InstructionController uses separate DB; recovery and global budget integration not demonstrated. Same-project observation event collisions can block a legitimate marker; no claim of robust live coordination.
## Release gates / order
1. Reconcile local diff against baseline; preserve functioning code, audit secret-free diff and tests, record commits by workstream.
2. Verify actual deployed version and private configuration without reading or exposing credentials; no production change without explicit approval.
3. Validate direct instruction control policy, single outstanding instruction, pause/stop, budgets, recovery and marker collision handling. Do not introduce parallel dispatch paths.
4. Verify OAuth token presence securely and one real authorized Gmail send; Gmail acceptance is not delivery or execution.
5. Verify one Computer instruction with authenticated receipt and independently checked evidence, then two sequential cycles with stop and timeout checks. Scheduler remains disabled until approved.
## Governance
Update this file for every completed work unit: objective, decision, changes, commit, test evidence, deployed revision (if verified), actual blockers and one next action. Distinguish implemented/tested/deployed/live verified. Never claim a milestone from a passing synthetic test alone. Keep private records outside public repository. Do not push or deploy unreviewed changes.
Next action: reconcile worktree and review existing code against this baseline, starting with the control-policy gaps; no feature expansion.

## Agent protocol checkpoint — 2026-12-17
Mandatory continuity, architecture lock, evidence-first, non-regression, fail-safe and checkpoint rules are now defined in AGENTS.md. Every agent must read both files before work; AGENTS.md governs procedure and this file governs design/progress. This documentation-only work unit does not advance the integration milestone. The prior 103-test result remains historical evidence, not a fresh test run. Next action remains the existing worktree reconciliation. No source, deployment or credential changes authorized or performed in this work unit.


## Memory validity design audit — 2026-12-21
Objective: assess the temporal claim/guardian upgrade against the real public gateway, preserving existing architecture. Decision: additive MV workstream, no historical milestone renumbering; design for review in [docs/memory-validity-upgrade.md](docs/memory-validity-upgrade.md). Existing authoritative evidence ledger, bounded fold and reviewed FTS catalogue remain; optional pinned Agentmem is not authoritative. Confirmed gap: repeated verified corrections remain conflict without a temporal resolution event. Audit base a6673a5c402c794b371c15f40e0127ec3ac9da1d; docs-only change includes this checkpoint and the linked audit/design. Local focused synthetic tests 8/8 passed; separate probe reproduced sticky conflict. No fresh full suite, benchmark, deployment, production DB read, configuration, credentials, scheduler or legacy validator changes. Blockers: deployed revision/private integration diff, reported validator and its disabling cutoff, and actual validation debt are unverified. Public repository has no realtime semantic validator; do not infer that private deployment lacks one.
Next action (MV0, incorporating existing reconciliation gate): reconcile actual deployed revision/local integration diff and establish legacy-validator inventory and validation-debt boundary using read-only, authorized evidence. Keep private details outside GitHub. Do not implement or deploy before reconciliation; existing non-MV control-policy and live acceptance gates remain intact.
