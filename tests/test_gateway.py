import json
import tempfile
import unittest
from pathlib import Path
from extensions.gateway import Gateway, Principal

class GatewayTests(unittest.TestCase):
    def test_bound_identity_and_roles(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"gateway.sqlite3"
            admin=Gateway(path,Principal("admin","a","supervisor"))
            worker=Gateway(path,Principal("worker","a","worker"))
            outsider=Gateway(path,Principal("worker","b","worker"))
            with self.assertRaises(PermissionError):
                worker.enqueue("t","synthetic")
            with self.assertRaises(PermissionError):
                worker.watchdog()
            admin.enqueue("t","synthetic")
            self.assertIsNone(outsider.claim())
            claim=worker.claim()
            self.assertEqual(claim["task"],"t")
            fence=claim["fence"]
            worker.save_checkpoint("t",fence,"e","step")
            with self.assertRaises(PermissionError):
                outsider.load_checkpoint("t",fence)
            self.assertFalse(outsider.complete("t",fence,"wrong"))
            self.assertEqual(worker.load_checkpoint("t",fence)["state"],"step")
            self.assertTrue(worker.complete("t",fence,"done"))
            worker.observe("event","rule","guess")
            self.assertEqual(json.loads(worker.bootstrap())["claims"],[])
            admin.ledger.append("a","verified","rule","confirmed","synthetic",verified=True)
            self.assertEqual(json.loads(worker.bootstrap())["claims"][0]["value"],"confirmed")
            self.assertEqual(json.loads(outsider.bootstrap())["claims"],[])
            with self.assertRaises(PermissionError):
                Gateway(path,Principal("x","a","unknown"))
