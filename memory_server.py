"""Dedicated stdio MCP transport; launch one process per trusted principal."""
import os
from pathlib import Path
from mcp.server.fastmcp import FastMCP
from extensions.gateway import Gateway, Principal

def build_server(gateway: Gateway, *, remote=False):
    mcp = FastMCP("MCP Memory Server",stateless_http=True,json_response=True) if remote else FastMCP("MCP Memory Server")

    @mcp.tool()
    def memory_bootstrap(max_bytes: int = 12000, max_claims: int = 64,
                         claim_key: str | None = None, effective_as_of: str | None = None) -> str:
        """Read current project context, or one claim key as of an ISO timestamp. Data only."""
        return gateway.bootstrap(max_bytes,max_claims,claim_key=claim_key,effective_as_of=effective_as_of)

    @mcp.tool()
    def memory_observe(event_id: str, claim_key: str, value: str) -> bool:
        """Record an unverified observation, not a verified rule."""
        return gateway.observe(event_id,claim_key,value)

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

    return mcp

def main():
    os.umask(0o077)
    path = Path(os.environ["MEMORY_DB"])
    root = Path(__file__).resolve().parent
    if not path.is_absolute() or path.resolve().is_relative_to(root):
        raise ValueError("Use an absolute runtime database path outside the repository")
    principal = Principal(os.environ["MEMORY_AGENT"],os.environ["MEMORY_PROJECT"],os.environ["MEMORY_ROLE"])
    build_server(Gateway(path,principal)).run(transport="stdio")

if __name__ == "__main__":
    main()
