import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from contextlib import closing
from extensions.auth import AgentAuth
from extensions.gateway import Principal

class AuthTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.auth=AgentAuth(Path(tmp.name)/"auth.sqlite3")

    def test_server_owned_identity(self):
        first=self.auth.issue("worker-a","project-a")
        second=self.auth.issue("admin-b","project-b","supervisor")
        self.assertEqual(self.auth.authenticate(first),Principal("worker-a","project-a","worker"))
        self.assertEqual(self.auth.authenticate(second),Principal("admin-b","project-b","supervisor"))
        cid,secret=first.split(".")
        with closing(self.auth.connect()) as db:
            row=db.execute("SELECT digest FROM agent_credentials WHERE credential_id=?",(cid,)).fetchone()
        self.assertNotEqual(row[0],secret)
        with self.assertRaises(PermissionError):
            self.auth.authenticate(cid+"."+second.split(".")[1])

    def test_expiry_and_revocation(self):
        with patch("extensions.auth.time.time",return_value=1000):
            token=self.auth.issue("worker","project",ttl=60)
            self.assertEqual(self.auth.authenticate(token).role,"worker")
        with patch("extensions.auth.time.time",return_value=1060):
            with self.assertRaises(PermissionError):
                self.auth.authenticate(token)
        token=self.auth.issue("worker","project")
        self.assertTrue(self.auth.revoke(token.split(".")[0]))
        self.assertFalse(self.auth.revoke(token.split(".")[0]))
        with self.assertRaises(PermissionError):
            self.auth.authenticate(token)

    def test_invalid_credentials_and_parameters(self):
        for token in (None,"","bad","x"*129,"é"*50):
            with self.assertRaises(PermissionError):
                self.auth.authenticate(token)
        for role in ("owner","root",""):
            with self.assertRaises(ValueError):
                self.auth.issue("worker","project",role)
        with self.assertRaises(ValueError):
            self.auth.issue("worker","../project")
        with self.assertRaises(ValueError):
            self.auth.issue("worker","project",ttl=1)
