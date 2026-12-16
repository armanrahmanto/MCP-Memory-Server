# MCP Memory Server
Experimental lightweight shared memory and coordination gateway for AI agents, based on [Agentmem](https://github.com/oxgeneral/agentmem) (MIT). Initial adoption uses the standard-library mode and a pinned upstream revision. Upstream code remains separate from extensions. No production deployment or benchmark claims yet.

## Development
Run `python scripts/bootstrap_upstream.py` in a clean development checkout to retrieve the pinned upstream into an ignored directory. Review upstream before execution. Use isolated virtual environments and synthetic databases. See SECURITY.md and docs/adoption.md.

## Roadmap
1. Reproduce upstream tests and measure resources.
2. Add authorized, bounded memory gateway.
3. Preserve evidence-backed lessons and checkpoints.
4. Add atomic task claims, leases and agent coordination.
5. Test compatibility and rollback before deployment.
