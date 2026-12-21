import json
import tempfile
import unittest
from pathlib import Path
from contextlib import closing
from extensions.gateway import Gateway,Principal
from extensions.project_ingest import import_reviewed
from extensions.project_versions import supersede
from extensions.knowledge_versions import KnowledgeVersions
from extensions.backup import snapshot
from extensions.restore import restore_memory
from extensions.integrity import audit
from extensions.review_queue import ReviewQueue

class VersionedRecoveryTests(unittest.TestCase):
    def test_snapshot_restore_and_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            path=root/"memory.sqlite3"
            g=Gateway(path,Principal("operator","synthetic","supervisor"))
            g.knowledge.configure("synthetic","python","example")
            record=dict(project="synthetic",event="initial",claim_key="design",
                value="old context",reviewer="operator",reference="example revision one")
            import_reviewed(path,record)
            seq=json.loads(g.bootstrap())["claims"][0]["seq"]
            g.knowledge.publish_reviewed("project/synthetic","guard","architecture","oldtoken","ref-one")
            snapshot(path,root/"before")
            supersede(path,"synthetic","design","next",expected_seq=seq,value="new context",
                reviewer="operator",reference="example revision two")
            KnowledgeVersions(g.knowledge).supersede("synthetic","guard","next",
                expected_reference="ref-one",category="architecture",summary="newtoken",
                reference="ref-two",reviewer="operator")
            g.observe("observation","guard","untrusted")
            q=ReviewQueue(g.ledger)
            obs=q.pending("synthetic")["items"][0]
            q.decide("synthetic",obs["seq"],"rejected","operator","reviewed example")
            g.enqueue("task","example")
            g.bootstrap()
            self.assertTrue(audit(path)["ok"])
            snapshot(path,root/"after")
            restored=root/"restored.sqlite3"
            self.assertEqual(restore_memory(root/"after",restored)["quarantined"],1)
            r=Gateway(restored,Principal("replacement","synthetic","worker"))
            self.assertEqual(json.loads(r.bootstrap())["claims"][0]["value"],"new context")
            self.assertEqual(json.loads(r.recall_knowledge("oldtoken"))["items"],[])
            self.assertEqual(json.loads(r.recall_knowledge("newtoken"))["items"][0]["reference"],"ref-two")
            self.assertEqual(KnowledgeVersions(r.knowledge).history("synthetic","guard")[0]["old_summary"],"oldtoken")
            self.assertEqual(ReviewQueue(r.ledger).pending("synthetic")["items"],[])
            r.fold.reset_projection()
            self.assertEqual(json.loads(r.bootstrap())["claims"][0]["value"],"new context")
            self.assertTrue(audit(restored)["ok"])
            rollback=root/"rollback.sqlite3"
            restore_memory(root/"before",rollback)
            old=Gateway(rollback,Principal("replacement","synthetic","worker"))
            self.assertEqual(json.loads(old.bootstrap())["claims"][0]["value"],"old context")
            self.assertEqual(json.loads(old.recall_knowledge("oldtoken"))["items"][0]["reference"],"ref-one")
            self.assertTrue(audit(rollback)["ok"])
