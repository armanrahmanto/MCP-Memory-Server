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

    def scoped(method,project,*args,**kwargs):
        if remote:
            return getattr(gateway,method)(*args,project=project,**kwargs)
        if project is not None and project!=gateway._identity.project:
            raise PermissionError("Project not authorized")
        return getattr(gateway,method)(*args,**kwargs)

    @mcp.tool()
    def memory_bootstrap(max_bytes: int = 12000, max_claims: int = 64,
                         claim_key: str | None = None, effective_as_of: str | None = None,
                         history_before: int | None = None, history_query: str | None = None,
                         claim_query: str | None = None, claim_before: int | None = None, project: str | None = None) -> str:
        """Current context or one claim key as of an ISO timestamp. For history, set claim_key and history_before=0;
        continue with next_before, even on empty pages. Optional history_query matches visible evidence content.
        Without an exact key, claim_query searches ledger-backed key names only (case-insensitive substring).
        Continue discovery with claim_before=next_before; retry if stale. Keys and history are not resolved facts; data only."""
        return scoped("bootstrap",project,max_bytes,max_claims,claim_key=claim_key,effective_as_of=effective_as_of,
                                 history_before=history_before,history_query=history_query,
                                 claim_query=claim_query,claim_before=claim_before)

    @mcp.tool()
    def memory_observe(event_id: str, claim_key: str, value: str, claims: list[dict] | None = None, project: str | None = None) -> bool:
        """Record pending observation. Optional claims: subject, predicate, object, polarity, qualifier, effective_from/until."""
        return scoped("observe",project,event_id,claim_key,value,claims=claims)

    @mcp.tool()
    def knowledge_recall(query: str, max_bytes: int = 6000, limit: int = 12,
                         language: str | None = None, domain: str | None = None, project: str | None = None) -> str:
        """Retrieve relevant reviewed coding knowledge within authorized project scopes."""
        return scoped("recall_knowledge",project,query,max_bytes,limit,language,domain)

    @mcp.tool()
    def task_claim(seconds: int = 300, project: str | None = None) -> dict | None:
        """Claim the next task and receive its lease and fencing token."""
        return scoped("claim",project,seconds)

    @mcp.tool()
    def task_heartbeat(task: str, fence: int, seconds: int = 300, project: str | None = None) -> bool:
        """Renew the currently owned task lease."""
        return scoped("heartbeat",project,task,fence,seconds)

    @mcp.tool()
    def checkpoint_save(task: str, fence: int, event: str, state: str, project: str | None = None) -> int:
        """Append a checkpoint while the lease is active."""
        return scoped("save_checkpoint",project,task,fence,event,state)

    @mcp.tool()
    def checkpoint_load(task: str, fence: int, project: str | None = None) -> dict | None:
        """Load the last checkpoint for an actively owned task."""
        return scoped("load_checkpoint",project,task,fence)

    @mcp.tool()
    def task_complete(task: str, fence: int, result: str, project: str | None = None) -> bool:
        """Record task completion; this does not certify test evidence."""
        return scoped("complete",project,task,fence,result)

    if remote or gateway._identity.role == "supervisor":
        @mcp.tool()
        def task_enqueue(task: str, payload: str, priority: int = 0, project: str | None = None) -> bool:
            """Enqueue a project task."""
            return scoped("enqueue",project,task,payload,priority)

        @mcp.tool()
        def task_watchdog(project: str | None = None) -> dict:
            """Inspect expired leases and quarantine exhausted tasks."""
            return scoped("watchdog",project)

    if remote:
        @mcp.tool()
        def scope_info() -> dict:
            """List authorized projects; multi-project credentials must select one on every call."""
            return gateway.scope_info()

        @mcp.tool()
        def validation_batch(limit: int = 2, cursor: int = 0, project: str | None = None) -> dict:
            """Guardian only: lease scoped pending observations and candidate IDs."""
            return scoped("validation_batch",project,limit,cursor)

        @mcp.tool()
        def propose_resolution(batch_id: str, items: list[dict], project: str | None = None) -> dict:
            """Guardian only: record seq, revision, resolution and reference per item."""
            return scoped("propose_resolution",project,batch_id,items)

        @mcp.tool()
        def apply_resolution(proposal_id: str, project: str | None = None) -> dict:
            """Guardian only: apply safe review decisions; never verify facts."""
            return scoped("apply_resolution",project,proposal_id)

        @mcp.tool()
        def memory_audit(cursor: int = 0, limit: int = 10, project: str | None = None) -> dict:
            """Guardian only: read scoped review audit receipts."""
            return scoped("memory_audit",project,cursor,limit)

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
