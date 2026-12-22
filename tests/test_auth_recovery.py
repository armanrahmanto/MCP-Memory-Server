import tempfile
import unittest
from pathlib import Path
from extensions.auth import AgentAuth
from extensions.backup import snapshot
from extensions.auth_recovery import restore_auth

class AuthRecoveryTests(unittest.TestCase):
    def test_no_credential_resurrection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            auth=AgentAuth(root/"auth.sqlite3")
            old=auth.issue("worker","project")
            supervisor=auth.issue("admin","project","supervisor")
            guardian=auth.issue("guardian","project","guardian")
            snapshot(root/"auth.sqlite3",root/"backup")
            auth.revoke(old.split(".")[0])
            later=auth.issue("later","project")
            dest=root/"restored.sqlite3"
            self.assertEqual(restore_auth(root/"backup",dest)["revoked"],3)
            restored=AgentAuth(dest)
            for token in (old,supervisor,guardian,later):
                with self.assertRaises(PermissionError):
                    restored.authenticate(token)
            fresh=restored.issue("worker","project")
            self.assertEqual(restored.authenticate(fresh).agent,"worker")
            with self.assertRaises(FileExistsError):
                restore_auth(root/"backup",dest)
