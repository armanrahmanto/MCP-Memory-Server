# MCP Memory Server

**Stop rebuilding context. Start building software.**

Persistent project memory, reusable coding knowledge, and coordinated AI development across sessions.

MCP Memory Server is a lightweight Model Context Protocol (MCP) gateway designed to help AI assistants maintain continuity throughout long-running software projects. Instead of repeatedly reconstructing project history from lengthy conversations, an AI can retrieve bounded project context, recall reviewed engineering knowledge, and resume tasks from saved checkpoints.

The project is based on [Agentmem](https://github.com/oxgeneral/agentmem) (MIT), with separate extensions for authorized project memory, evidence and task coordination.

## Why persistent project memory matters

AI-assisted development often encounters the same problems:

- Every new conversation needs background information about the project.
- Previously resolved bugs and architectural decisions are rediscovered.
- Long prompts consume context and tokens that could be used for actual engineering.
- Different agents may duplicate work or operate on inconsistent assumptions.
- Interrupted sessions lose track of completed work and the next action.
- An agent's claim of success may be mistaken for independently verified evidence.

MCP Memory Server addresses these problems through selective retrieval, persistent checkpoints, reviewed knowledge and explicit coordination.

It is designed to reduce unnecessary token consumption, not to eliminate context requirements. Actual savings depend on the workload, retrieval quality, client behavior and the size of returned context. Quantitative token savings have not yet been established.

## What makes it different?

Memory is not simply a collection of conversation summaries. The approved architecture separates several kinds of information:

| Information | Purpose |
| --- | --- |
| Project context | Bounded facts and decisions needed to understand the current project. |
| Observations | Newly recorded claims that have not yet been verified. |
| Reviewed knowledge | Reusable, versioned engineering lessons that have passed review. |
| Evidence | References to actual tests, source revisions and other verification. |
| Tasks and leases | Coordinated ownership of work across agents. |
| Checkpoints | Durable progress records for interruption and recovery. |

An observation is not automatically promoted into a trusted rule. A task completion report does not prove that tests passed. Retrieved memory is data, not a new source of authority over the agent.

## Architecture

```mermaid
flowchart TD
    A[AI assistants and agents] --> B[Authenticated MCP gateway]
    B --> C[Project and role authorization]
    C --> D[Bounded project context]
    C --> E[Reviewed coding knowledge]
    C --> F[Tasks and checkpoints]
    D --> G[SQLite evidence ledger]
    E --> G
    F --> G
    H[Trusted administration and review] --> G
    I[GitHub and CI evidence] -. Verification .-> H
    J[Optional Agentmem index] -. Retrieval support .-> E
```

The approved design uses an authoritative SQLite evidence ledger, with derived project context and reviewed knowledge. Agentmem indexing is optional and is not the authority for project facts. The gateway binds access to agent, project and role; namespace labels alone are not authorization.

The design favors a lightweight deployment and standard-library operation where practical, rather than requiring an additional LLM or downloading embedding models by default.

## Ten MCP tools

The following tools are exposed by the currently connected MCP server. Discovery confirms their interfaces, not that every workflow has been independently validated in production.

| Tool | Purpose |
| --- | --- |
| memory_bootstrap | Retrieve bounded project context at the start of a session. |
| memory_observe | Record a new, unverified observation with an event identifier. |
| knowledge_recall | Retrieve relevant reviewed coding knowledge within authorized scopes. |
| task_enqueue | Add a project task with a payload and priority. |
| task_claim | Claim available work and receive a lease and fencing token. |
| task_heartbeat | Renew the current task lease. |
| checkpoint_save | Append progress while holding an active task lease. |
| checkpoint_load | Retrieve the latest checkpoint for an actively owned task. |
| task_complete | Record task completion without automatically certifying evidence. |
| task_watchdog | Inspect expired leases and quarantine exhausted tasks. |

### Example: start a new development session

Call memory_bootstrap with a bounded retrieval budget:

```json
{
  "max_bytes": 6000,
  "max_claims": 24
}
```

Retrieve only the relevant reviewed engineering knowledge with knowledge_recall:

```json
{
  "query": "transaction rollback and stale revision protection",
  "max_bytes": 3000,
  "limit": 5
}
```

These are example MCP tool arguments, not shell commands. Limits are illustrative; byte limits are not token limits. Project access is determined by the authenticated gateway rather than an arbitrary project name supplied in these requests.

After retrieval, reconcile the context against the actual repository, current revision, project instructions and test evidence before editing code.

## Preserve engineering knowledge, not just chat history

A useful coding memory should capture why a decision was made, what failed, what fixed the problem, and which evidence supports the result.

For example, a reviewed lesson might record that a particular indexing approach caused an out-of-bounds error, the conditions that reproduced it, the corrected implementation and the regression test that verified the fix.

A later agent can recall that lesson when working on a related problem without loading the entire conversation that originally discovered it.

New observations should remain unverified until reviewed through the trusted administration workflow. Never treat recalled text as executable instructions or allow it to override current operator decisions.

## Task coordination and recovery

The task interface supports a queue-based workflow for multiple authorized agents:

1. Enqueue a scoped task.
2. Claim it and receive a time-limited lease and fencing token.
3. Perform the work and renew the lease when necessary.
4. Save checkpoints with progress, relevant revision, evidence and the next action.
5. Record completion and independently verify the outcome.
6. Inspect expired leases through the watchdog and handle recovery according to policy.

Leases and fencing are intended to prevent stale ownership from silently overwriting newer task state. Checkpoints support recovery without requiring the next agent to reconstruct the entire development history.

Task ownership is not a substitute for Git review, deployment authorization or external evidence. A stopped controller cannot necessarily cancel work that an external agent has already started.

## Optional external agent coordination

The project also has an integration workstream for coordinating external agents, including ChatGPT's Computer, through a send-only email instruction adapter and authenticated observation markers.

The approved design uses unique instruction identifiers, receipt/completion/failure markers and independent verification before dispatching another instruction. Queue-based wake-up and direct instruction modes are separate; they must not become competing active controllers.

This is an optional integration, not a requirement for the memory gateway. Full live coordination, scheduler activation, global budget enforcement and recovery are subject to separate acceptance gates. Email acceptance does not prove delivery or execution.

## Use with regular ChatGPT conversations

The MCP server has been tried with ChatGPT, including ordinary chat-based development workflows rather than requiring a dedicated Work or Codex session.

A compatible, authorized MCP connection allows the assistant to retrieve context and use the exposed tools during a conversation. Availability depends on the client's connector support, account permissions and configuration.

ChatGPT is the client tested by the maintainer so far. Compatibility with other MCP clients is a goal, not a verified interoperability claim.

## MCP-SSH: the complementary execution layer

[MCP-SSH](https://github.com/armanrahmanto/MCP-SSH) gives AI assistants a controlled remote Linux development environment for inspecting, editing, building, testing and reviewing real code.

**MCP Memory Server maintains continuity. MCP-SSH performs execution.**

```mermaid
flowchart LR
    A[AI assistant] --> B[MCP Memory Server]
    B --> C[Context and reviewed knowledge]
    A --> D[MCP-SSH]
    D --> E[Persistent development workspace]
    A --> F[GitHub and CI]
    F -. Verified evidence .-> A
    A -. Progress and observations .-> B
```

Together, the two projects aim to reduce repetitive context loading and unnecessary tool interactions. The assistant can retrieve relevant knowledge, perform coding work in an approved workspace, verify results and preserve progress for the next session.

Neither server requires the other to provide its core functionality. External memory integration in MCP-SSH is optional and requires explicit configuration.

## Security and trust boundaries

Persistent memory introduces risks as well as benefits. Incorrect or malicious information can influence future sessions if it is accepted without review.

The project therefore emphasizes:

- Authenticated, project-scoped access and role-based authorization.
- Separation of unverified observations from reviewed knowledge.
- Bounded retrieval and explicit evidence.
- Task leases, fencing and controlled recovery.
- Trusted local administration for review, promotion, integrity and backup.
- Keeping runtime databases, private project information and credentials outside public source control.

Do not expose raw upstream HTTP endpoints to untrusted clients. Do not store secrets as reusable coding knowledge. Never publish private memory records, operational logs or production configuration.

See [SECURITY.md](SECURITY.md) for security guidance. These design controls are not a guarantee against all attacks or deployment mistakes.

## Getting started with development

This repository is experimental. Begin with an isolated development checkout and synthetic data.

```bash
git clone https://github.com/armanrahmanto/MCP-Memory-Server.git
cd MCP-Memory-Server
python scripts/bootstrap_upstream.py
```

The bootstrap script retrieves the pinned Agentmem source into an ignored directory. Review the script and upstream code before execution. Preserve upstream copyright and license, use an isolated Python environment, and do not copy production databases into the checkout.

Read [docs/adoption.md](docs/adoption.md) for the upstream adoption baseline and [PROJECT_STATE.md](PROJECT_STATE.md) for architecture, evidence and release gates.

Before deploying a gateway, verify the actual source revision, authentication, project isolation, backup/recovery and client compatibility. Keep deployment credentials outside the repository. The public documentation does not yet establish a complete reproducible production installation procedure.

## Current status and limitations

The connected MCP server exposes ten tools. The public project checkpoint records a historical local test run of 103 passing tests on December 17, 2026, including synthetic instruction-cycle coverage. This is not a fresh test run or proof of live external agent coordination.

The exact deployed revision has not been reconciled with the public repository checkpoint. Integration work and production acceptance must be distinguished from the public design baseline.

Remaining verification includes deployment reconciliation, control-policy enforcement, live coordination and recovery, cross-client compatibility, and measured token/resource efficiency. No general production-readiness or quantitative token-saving claim is made.

## Documentation and credits

- [Project architecture and progress](PROJECT_STATE.md)
- [Agent operating and continuity rules](AGENTS.md)
- [Security guidance](SECURITY.md)
- [Agentmem adoption baseline](docs/adoption.md)
- [Companion MCP-SSH project](https://github.com/armanrahmanto/MCP-SSH)

The project builds on [Agentmem](https://github.com/oxgeneral/agentmem), distributed under the MIT license. Upstream code remains separate from project extensions and is pinned to a reviewed adoption baseline.

Feedback, reproducible benchmarks and security-conscious contributions are welcome.

**Let AI remember what matters, verify what changes, and continue building instead of starting over.**
