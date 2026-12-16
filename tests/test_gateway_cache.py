import tempfile
import unittest
from pathlib import Path
from extensions.auth import AgentAuth
from extensions.remote_dispatch import RemoteDispatch

class GatewayCacheTests(unittest.TestCase):
    def test_cache_bound_and_revocation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            auth=AgentAuth(root/"auth.sqlite3")
            remote=RemoteDispatch(root/"memory.sqlite3",auth)
            first=auth.issue("agent-0","project")
            principal=auth.authenticate(first)
            original=remote._gateway(principal)
            self.assertIs(original,remote._gateway(principal))
            auth.revoke(first.split(".")[0])
            with self.assertRaises(PermissionError):
                remote.call(first,"memory_bootstrap",{})
            for i in range(1,66):
                token=auth.issue(f"agent-{i}","project")
                remote._gateway(auth.authenticate(token))
            self.assertEqual(len(remote._cache),64)
            self.assertNotIn(principal,remote._cache)
