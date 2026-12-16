import json
import tempfile
import unittest
from pathlib import Path
from extensions.auth import AgentAuth
from extensions.auth_recovery import restore_auth
from extensions.backup import snapshot
from extensions.gateway import Gateway,Principal
from extensions.remote_dispatch import RemoteDispatch
from extensions.restore import restore_memory
from extensions.reconciliation import Reconciliation

class DisasterRecoveryTests(unittest.TestCase):
    def test_multi_agent_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            memory=root/"memory.sqlite3"
            auth_path=root/"auth.sqlite3"
            auth=AgentAuth(auth_path)
            old=auth.issue("worker","p")
            admin=auth.issue("admin","p","supervisor")
            g=Gateway(memory,Principal("admin","p","supervisor"))
            g.ledger.append("p","proof","rule","trusted","review",verified=True)
            g.knowledge.configure("p","python","crypto")
            g.knowledge.publish_reviewed("project:p","guard","regression","bounds guard","synthetic review")
            d=RemoteDispatch(memory,auth)
            d.call(admin,"task_enqueue",{"task":"a","payload":"work"})
            d.call(admin,"task_enqueue",{"task":"b","payload":"work"})
            lease=d.call(old,"task_claim",{})
            d.call(old,"checkpoint_save",{"task":"a","fence":lease["fence"],"event":"cp","state":"step one"})
            g.bootstrap()
            snapshot(memory,root/"memory-backup")
            snapshot(auth_path,root/"auth-backup")
            auth.revoke(old.split(".")[0])
            memory.unlink()
            auth_path.unlink()
            restored=root/"recovered.sqlite3"
            restored_auth=root/"recovered-auth.sqlite3"
            self.assertEqual(restore_memory(root/"memory-backup",restored)["quarantined"],2)
            restore_auth(root/"auth-backup",restored_auth)
            auth2=AgentAuth(restored_auth)
            d2=RemoteDispatch(restored,auth2)
            for token in (old,admin):
                with self.assertRaises(PermissionError):
                    d2.call(token,"task_claim",{})
            fresh=auth2.issue("replacement","p")
            outsider=auth2.issue("outsider","q")
            self.assertIsNone(d2.call(fresh,"task_claim",{}))
            recovered=Gateway(restored,Principal("operator","p","supervisor"))
            r=Reconciliation(recovered.tasks)
            r.decide("p","a","review-a",lease["fence"],"queued","operator","external state reviewed")
            r.decide("p","b","review-b",0,"done","operator","external completion reviewed")
            new=d2.call(fresh,"task_claim",{})
            self.assertGreater(new["fence"],lease["fence"])
            args={"task":"a","fence":new["fence"]}
            self.assertEqual(d2.call(fresh,"checkpoint_load",args)["state"],"step one")
            with self.assertRaises(PermissionError):
                d2.call(outsider,"checkpoint_load",args)
            self.assertEqual(json.loads(d2.call(fresh,"memory_bootstrap",{}))["claims"][0]["value"],"trusted")
            self.assertEqual(json.loads(d2.call(fresh,"knowledge_recall",{"query":"bounds"}))["items"][0]["claim"],"guard")
            self.assertTrue(d2.call(fresh,"task_complete",{**args,"result":"finished"}))
            self.assertIsNone(d2.call(fresh,"task_claim",{}))
