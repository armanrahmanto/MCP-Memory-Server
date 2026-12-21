import json
import tempfile
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from extensions.gateway import Gateway,Principal
from extensions.project_ingest import import_reviewed
from extensions.project_versions import supersede
from extensions.integrity import audit
from extensions.knowledge import CodingKnowledge

class ProjectVersionTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/"memory.sqlite3"
        CodingKnowledge(self.path).configure("synthetic","python","example")
        self.g=Gateway(self.path,Principal("worker","synthetic","worker"))
        self.record=dict(project="synthetic",event="first",claim_key="design",value="old",reviewer="operator",reference="example revision one")
        import_reviewed(self.path,self.record)

    def claim(self):
        return json.loads(self.g.bootstrap())["claims"][0]

    def replace(self,seq,event="next",value="new"):
        return supersede(self.path,"synthetic","design",event,expected_seq=seq,value=value,reviewer="operator",reference="example reviewed replacement")

    def test_conflict_resolution_replay_and_later_conflict(self):
        import_reviewed(self.path,dict(self.record,event="conflict",value="different"))
        before=self.claim()
        self.assertEqual(before["status"],"conflict")
        self.assertTrue(self.replace(before["seq"])["created"])
        self.assertFalse(self.replace(before["seq"])["created"])
        current=self.claim()
        self.assertEqual(current["value"],"new")
        self.assertEqual(self.g.ledger.resolve("synthetic","design"),{"status":"verified","value":"new"})
        self.g.fold.reset_projection()
        self.assertEqual(self.claim(),current)
        self.assertTrue(audit(self.path)["ok"])
        import_reviewed(self.path,dict(self.record,event="later",value="third"))
        self.assertEqual(self.claim()["status"],"conflict")
        self.assertEqual(self.g.ledger.resolve("synthetic","design")["status"],"conflict")
        self.assertTrue(audit(self.path)["ok"])

    def test_stale_concurrency_and_reserved_namespace(self):
        seq=self.claim()["seq"]
        with ThreadPoolExecutor(max_workers=4) as pool:
            results=list(pool.map(lambda _:self.replace(seq),range(8)))
        self.assertEqual(sum(x["created"] for x in results),1)
        with self.assertRaises(ValueError):
            self.replace(seq,event="stale")
        with self.assertRaises(ValueError):
            self.replace(seq,value="other")
        with self.assertRaises(PermissionError):
            self.g.observe("supersede:fake","design","fake")
        self.g.observe("normal","design","untrusted")
        self.assertEqual(self.claim()["value"],"new")
        self.assertTrue(audit(self.path)["ok"])
