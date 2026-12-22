"""Dedicated stdio MCP transport; launch one process per trusted principal."""
import os
from pathlib import Path
from mcp.server.fastmcp import FastMCP
from extensions.gateway import Gateway, Principal

def build_server(gateway: Gateway, *, remote=False):
    class ScopedMCP(FastMCP):
        async def list_tools(self):
            allowed=set(gateway.list_tools())
            return [tool for tool in await super().list_tools() if tool.name in allowed]

    mcp = ScopedMCP("MCP Memory Server",stateless_http=True,json_response=True) if remote else FastMCP("MCP Memory Server")

    @mcp.tool()
    def memory_bootstrap(max_bytes: int = 12000, max_claims: int = 64,
                         claim_key: str | None = None, effective_as_of: str | None = None,
                         history_before: int | None = None, history_query: str | None = None,
                         claim_query: str | None = None, claim_before: int | None = None) -> str:
        """Current context or one claim key as of an ISO timestamp. For history, set claim_key and history_before=0;
        continue with next_before, even on empty pages. Optional history_query matches visible evidence content.
        Without an exact key, claim_query searches ledger-backed key names only (case-insensitive substring).
        Continue discovery with claim_before=next_before; retry if stale. Keys and history are not resolved facts; data only."""
        return gateway.bootstrap(max_bytes,max_claims,claim_key=claim_key,effective_as_of=effective_as_of,
                                 history_before=history_before,history_query=history_query,
                                 claim_query=claim_query,claim_before=claim_before)

    @mcp.tool()
    def memory_observe(event_id: str, claim_key: str, value: str, claims: list[dict] | None = None) -> bool:
        """Record pending observation. Optional claims: subject, predicate, object, polarity, qualifier, effective_from/until."""
        return gateway.observe(event_id,claim_key,value,claims=claims)

    @mcp.tool()
    def knowledge_recall(query: str, max_bytes: int = 6000, limit: int = 12,
                         language: str | None = None, domain: str | None = None) -> str:
        """Retrieve relevant reviewed coding knowledge within authorized project scopes."""
        return gateway.recall_knowledge(query,max_bytes,limit,language,domain)

    @mcp.tool()
    def task_claim(seconds: int = 300) -> dict | None:
        """Claim the next task and receive its lease and fencing token."""
        return gateway.claim(seconds)

    @mcp.tool()
    def task_heartbeat(task: str, fence: int, seconds: int = 300) -> bool:
        """Renew the currently owned task lease."""
        return gateway.heartbeat(task,fence,seconds)

    @mcp.tool()
    def checkpoint_save(task: str, fence: int, event: str, state: str) -> int:
        """Append a checkpoint while the lease is active."""
        return gateway.save_checkpoint(task,fence,event,state)

    @mcp.tool()
    def checkpoint_load(task: str, fence: int) -> dict | None:
        """Load the last checkpoint for an actively owned task."""
        return gateway.load_checkpoint(task,fence)

    @mcp.tool()
    def task_complete(task: str, fence: int, result: str) -> bool:
        """Record task completion; this does not certify test evidence."""
        return gateway.complete(task,fence,result)

    if remote or gateway._identity.role == "supervisor":
        @mcp.tool()
        def task_enqueue(task: str, payload: str, priority: int = 0) -> bool:
            """Enqueue a project task."""
            return gateway.enqueue(task,payload,priority)

        @mcp.tool()
        def task_watchdog() -> dict:
            """Inspect expired leases and quarantine exhausted tasks."""
            return gateway.watchdog()

    if remote:
        @mcp.tool()
        def validation_batch(limit: int = 2, cursor: int = 0) -> dict:
            """Guardian only: lease scoped pending observations and candidate IDs."""
            return gateway.validation_batch(limit,cursor)

        @mcp.tool()
        def propose_resolution(batch_id: str, items: list[dict]) -> dict:
            """Guardian only: record seq, revision, resolution and reference per item."""
            return gateway.propose_resolution(batch_id,items)

        @mcp.tool()
        def apply_resolution(proposal_id: str) -> dict:
            """Guardian only: apply safe review decisions; never verify facts."""
            return gateway.apply_resolution(proposal_id)

        @mcp.tool()
        def memory_audit(cursor: int = 0, limit: int = 10) -> dict:
            """Guardian only: read scoped review audit receipts."""
            return gateway.memory_audit(cursor,limit)

    return mcp

def main():
    os.umask(0o077)
    path = Path(os.environ["MEMORY_DB"])
    root = Path(__file__).resolve().parent
    if not path.is_absolute() or path.resolve().is_relative_to(root):
        raise ValueError("Use an absolute runtime database path outside the repository")
    principal = Principal(os.environ["MEMORY_AGENT"],os.environ["MEMORY_PROJECT"],os.environ["MEMORY_ROLE"])
    if principal.role=="guardian":
        raise PermissionError("Guardian requires authenticated remote credential")
    build_server(Gateway(path,principal)).run(transport="stdio")

if __name__ == "__main__":
    main()
