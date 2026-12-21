import json
import tempfile
import unittest
from pathlib import Path
from extensions.gateway import Gateway,Principal
from extensions.knowledge import CodingKnowledge
from extensions.project_ingest import import_reviewed

class ProjectIngestTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"memory.sqlite3"
        self.catalog=CodingKnowledge(self.path)
        self.catalog.configure("synthetic","python","example")
        self.gateway=Gateway(self.path,Principal("worker","synthetic","worker"))
        self.record=dict(project="synthetic",event="initial",claim_key="design",
                         value="synthetic reviewed design",reviewer="operator",
                         reference="synthetic document revision 1")

    def test_reviewed_import_replay_and_scope(self):
        self.gateway.observe("observation","design","untrusted")
        self.assertEqual(json.loads(self.gateway.bootstrap())["claims"],[])
        self.assertTrue(import_reviewed(self.path,self.record)["created"])
        self.assertFalse(import_reviewed(self.path,self.record)["created"])
        self.assertEqual(json.loads(self.gateway.bootstrap())["claims"][0]["value"],
                         self.record["value"])
        other=Gateway(self.path,Principal("worker","other","worker"))
        self.assertEqual(json.loads(other.bootstrap())["claims"],[])

    def test_conflict_and_event_collision(self):
        import_reviewed(self.path,self.record)
        with self.assertRaises(ValueError):
            import_reviewed(self.path,dict(self.record,value="changed"))
        import_reviewed(self.path,dict(self.record,event="second",value="changed"))
        claim=json.loads(self.gateway.bootstrap())["claims"][0]
        self.assertEqual(claim["status"],"conflict")
        self.assertIsNone(claim["value"])

    def test_unconfigured_and_invalid(self):
        with self.assertRaises(PermissionError):
            import_reviewed(self.path,dict(self.record,project="other"))
        with self.assertRaises(ValueError):
            import_reviewed(self.path,dict(self.record,reference=""))
        with self.assertRaises(ValueError):
            import_reviewed(self.path,dict(self.record,verified=True))
        with self.assertRaises(PermissionError):
            self.gateway.observe("review:initial","design","spoof")
