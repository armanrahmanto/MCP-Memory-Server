import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from contextlib import closing

from extensions.auth import AgentAuth
from extensions.remote_dispatch import RemoteDispatch
from extensions.evidence import EvidenceLedger
from extensions.guardian_review import rollback
from extensions.memory_validity import migrate
from extensions.review_queue import ReviewQueue


class GuardianTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        self.path=root/"memory.sqlite3"
        self.ledger=EvidenceLedger(self.path)
        migrate(self.path)
        self.auth=AgentAuth(root/"auth.sqlite3")
        self.remote=RemoteDispatch(self.path,self.auth)
        self.worker=self.auth.issue("worker","project")
        self.dot_worker=self.auth.issue("dot","project")
        self.dot=self.auth.issue("dot","project","guardian")
        self.other=self.auth.issue("other","project","guardian")
        self.peer=self.auth.issue("dot","peer","guardian")

    def call(self,tool,token=None,**args):
        return self.remote.call(token or self.dot,tool,args)

    def observe(self,event,key="key",claims=None,token=None):
        return self.call("memory_observe",token or self.worker,event_id=event,claim_key=key,
                         value="synthetic note",claims=claims)

    def proposal(self,batch,decision="accept",token=None):
        return self.call("propose_resolution",token,batch_id=batch["batch_id"],
                         items=[dict(seq=i["seq"],revision=i["revision"],resolution=decision,
                                     reference="synthetic review") for i in batch["items"]])["proposal_id"]

    def test_upgrade_v2_and_require_migration(self):
        with closing(self.ledger._connect()) as db, db:
            db.execute("DROP TABLE legacy_extraction")
            db.execute("DROP INDEX evidence_project_seq")
            db.execute("DROP TABLE guardian_batch")
            db.execute("UPDATE validity_migration SET version=2")
        with self.assertRaisesRegex(PermissionError,"migration"):
            self.call("validation_batch")
        self.assertEqual(migrate(self.path)["version"],4)
        self.assertEqual(self.call("validation_batch")["items"],[])

    def test_permissions_scope_and_self_review(self):
        self.observe("own",token=self.dot_worker)
        self.observe("other")
        self.assertNotIn("memory_observe",self.remote.list_tools(self.dot))
        for tool in ("memory_observe","task_claim","task_enqueue","checkpoint_save"):
            with self.assertRaises(PermissionError):
                self.call(tool)
        with self.assertRaises(PermissionError):
            self.call("validation_batch",self.worker)
        self.assertEqual(self.call("validation_batch",self.peer)["items"],[])
        batch=self.call("validation_batch")
        self.assertEqual([i["source"] for i in batch["items"]],["agent:worker"])
        with self.assertRaises(PermissionError):
            self.proposal(batch,token=self.other)
        with self.assertRaises(PermissionError):
            self.proposal(batch,token=self.peer)
        pid=self.proposal(batch)
        self.auth.revoke(self.dot.split(".")[0])
        with self.assertRaises(PermissionError):
            self.call("apply_resolution",proposal_id=pid)

    def test_review_idempotent_and_rollback(self):
        self.observe("one")
        batch=self.call("validation_batch")
        pid=self.proposal(batch)
        self.assertEqual(self.proposal(batch),pid)
        receipt=self.call("apply_resolution",proposal_id=pid)
        self.assertEqual(receipt["accepted"],[1])
        self.assertEqual(self.call("apply_resolution",proposal_id=pid),receipt)
        self.assertEqual(self.ledger.resolve("project","key")["status"],"unverified")
        self.assertEqual(ReviewQueue(self.ledger).pending("project")["items"],[])
        self.assertTrue(rollback(self.ledger,"project",pid))
        self.assertFalse(rollback(self.ledger,"project",pid))
        self.assertEqual(len(ReviewQueue(self.ledger).pending("project")["items"]),1)
        self.assertIsNotNone(self.call("memory_audit")["items"][0]["rolled_back"])
        with self.assertRaises(ValueError):
            self.call("apply_resolution",proposal_id=pid)

    def test_stale_new_cross_key_candidate(self):
        claim=dict(subject="server",predicate="setting_value",object=10,polarity=True,
                   effective_from="2026-01-01T00:00:00Z")
        self.observe("one",claims=[claim])
        batch=self.call("validation_batch")
        pid=self.proposal(batch,"supersedes")
        self.observe("two","different",claims=[dict(claim,object=20)])
        with self.assertRaisesRegex(ValueError,"Stale"):
            self.call("apply_resolution",proposal_id=pid)
        self.assertEqual(len(ReviewQueue(self.ledger).pending("project")["items"]),2)

    def test_duplicate_only_if_verified_and_no_conflicting_candidate(self):
        claim=dict(subject="server",predicate="setting_value",object=10,polarity=True,
                   effective_from="2026-01-01T00:00:00Z")
        self.ledger.append("project","trusted","key","trusted","operator",verified=True,claims=[claim])
        self.observe("one",claims=[claim])
        batch=self.call("validation_batch")
        self.assertTrue(batch["items"][0]["duplicate"])
        pid=self.proposal(batch,"duplicate")
        self.assertEqual(self.call("apply_resolution",proposal_id=pid)["accepted"],[2])
        self.observe("two",claims=[dict(claim,object=20)])
        batch=self.call("validation_batch")
        pid=self.proposal(batch,"supersedes")
        result=self.call("apply_resolution",proposal_id=pid)
        self.assertEqual(result["deferred"],[3])
        self.assertEqual(self.ledger.resolve("project","key")["value"],"trusted")
        with self.assertRaisesRegex(ValueError,"Dependent evidence"):
            rollback(self.ledger,"project",self.call("memory_audit")["items"][0]["id"])

    def test_concurrent_lease_and_expiry(self):
        self.observe("one")
        def lease(token):
            try:
                return self.call("validation_batch",token)
            except ValueError:
                return None
        with ThreadPoolExecutor(max_workers=2) as executor:
            results=list(executor.map(lease,[self.dot,self.other]))
        self.assertEqual(sum(x is not None for x in results),1)
        batch=next(x for x in results if x)
        owner=self.dot if results[0] else self.other
        pid=self.proposal(batch,token=owner)
        with patch("extensions.guardian_review.time.time",return_value=batch["expires"]):
            with self.assertRaisesRegex(ValueError,"expired"):
                self.call("apply_resolution",owner,proposal_id=pid)
            new=self.call("validation_batch",self.other if owner==self.dot else self.dot)
            self.assertNotEqual(new["batch_id"],batch["batch_id"])

    def test_overflow_and_schema_guard(self):
        for i in range(18):
            self.observe(str(i))
        batch=self.call("validation_batch",limit=1)
        self.assertFalse(batch["items"][0]["complete"])
        self.assertEqual(batch["next_cursor"],1)
        pid=self.proposal(batch)
        self.assertEqual(self.call("apply_resolution",proposal_id=pid)["deferred"],[1])
        with closing(self.ledger._connect()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM observation_review").fetchone()[0],0)
            self.assertEqual(db.execute("SELECT source_role FROM evidence_metadata LIMIT 1").fetchone()[0],"worker")
