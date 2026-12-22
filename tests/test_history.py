import json
import tempfile
import unittest
from pathlib import Path
from contextlib import closing
from extensions.gateway import Gateway, Principal
from extensions.memory_validity import migrate
from extensions.project_versions import supersede
from extensions.review_queue import ReviewQueue
from extensions.project_ingest import import_reviewed
from extensions.learning import RegressionLearning
from extensions.learning_pipeline import LearningPipeline
from extensions.verification import EvidenceVerifier,canonical
import hashlib
import hmac
import secrets


class HistoryTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/"synthetic.sqlite3"
        self.g=Gateway(self.path,Principal("worker","synthetic","worker"))
        self.g.knowledge.configure("synthetic","python","example")

    def add(self,event,value,*,verified=True,claims=None,key="policy"):
        self.g.ledger.append("synthetic",event,key,value,
                             "operator" if verified else "agent:worker",
                             verified=verified,claims=claims)

    def history(self,**kw):
        return json.loads(self.g.bootstrap(**(dict(claim_key="policy",history_before=0)|kw)))

    def test_legacy_and_superseded_intervals(self):
        self.add("legacy","legacy note",key="legacy")
        migrate(self.path)
        claim=dict(subject="server",predicate="setting_value",object="A",polarity=True,
                   effective_from="2026-01-01T00:00:00Z")
        self.add("old","hidden narrative",claims=[claim])
        supersede(self.path,"synthetic","policy","next",expected_seq=2,value="new narrative",
                  reviewer="operator",reference="fixture",claim_update=dict(claim,object="B",
                  effective_from="2026-02-01T00:00:00Z"))
        first=self.history(max_claims=1)
        self.assertEqual(first["items"][0]["temporal"][0]["object"],"B")
        self.assertEqual(first["items"][0]["validation_state"],"ledger_verified")
        self.assertEqual(first["items"][0]["receipt"],dict(kind="supersession",
            previous_verified_seq=2,reviewer="operator",reference="fixture"))
        second=self.history(history_before=first["next_before"])
        old=second["items"][0]
        self.assertEqual(old["temporal"][0]["object"],"A")
        self.assertEqual(old["temporal"][0]["effective_until"],"2026-02-01T00:00:00.000000+00:00")
        self.assertNotIn("value",old)
        self.assertIsNotNone(old["recorded_at"])
        self.assertIsNone(second["next_before"])
        legacy=self.history(claim_key="legacy")["items"][0]
        self.assertEqual(legacy["value"],"legacy note")
        self.assertEqual(legacy["validation_state"],"legacy_unknown")
        self.assertIsNone(legacy["recorded_at"])
        self.assertEqual(self.history(history_query="hidden")["items"],[])
        self.assertEqual(len(self.history(history_query='"A"')["items"]),1)

    def test_empty_page_continuation_and_isolation(self):
        migrate(self.path)
        self.add("old","Target")
        for i in range(35):
            self.add("pending-"+str(i),"Target",verified=False)
        ReviewQueue(self.g.ledger).decide("synthetic",2,"accepted","operator","fixture")
        self.g.ledger.append("peer","other","policy","Target","operator",verified=True)
        first=self.history(history_query="target")
        self.assertEqual(first["items"],[])
        self.assertEqual(first["examined"],32)
        self.assertIsNotNone(first["next_before"])
        second=self.history(history_before=first["next_before"],history_query="target")
        self.assertEqual([x["seq"] for x in second["items"]],[1])
        self.assertIsNone(second["next_before"])
        with closing(self.g.ledger._connect()) as db:
            plan=db.execute("EXPLAIN QUERY PLAN SELECT seq,verified,value FROM evidence "
                "WHERE project=? AND claim_key=? AND seq<? ORDER BY seq DESC LIMIT ?",
                ("synthetic","policy",100,33)).fetchall()
            self.assertIn("evidence_claim",str(plan))

    def test_budget_and_retry(self):
        self.add("small","old")
        self.add("large","文"*3000)
        self.add("recent","recent")
        first=self.history(max_bytes=1024)
        self.assertEqual([x["seq"] for x in first["items"]],[3])
        second=self.history(max_bytes=1024,history_before=first["next_before"])
        self.assertTrue(second["items"][0]["content_omitted"])
        self.assertTrue(second["truncated"])
        self.assertEqual([x["seq"] for x in second["items"]],[2,1])
        self.assertIsNone(second["next_before"])
        self.assertLessEqual(len(json.dumps(second,ensure_ascii=True,separators=(",",":")).encode()),1024)

    def test_validation_and_default(self):
        self.add("one","current")
        self.assertNotIn("mode",json.loads(self.g.bootstrap()))
        for options in (dict(claim_key=None),dict(history_before=-1),dict(history_before=True),
                        dict(history_before=2**63),dict(history_query=" "),dict(history_query="x"*257),
                        dict(effective_as_of="2026-01-01T00:00:00Z"),
                        dict(history_before=None,history_query="x")):
            with self.assertRaises(ValueError):
                self.history(**options)

    def test_pagination_no_duplicate_when_new_evidence_arrives(self):
        for i in range(20):
            self.add(str(i),str(i))
        first=self.history()
        self.assertEqual(len(first["items"]),16)
        self.add("new","new")
        second=self.history(history_before=first["next_before"])
        self.assertEqual([x["seq"] for x in first["items"]+second["items"]],list(range(20,0,-1)))
        self.assertIsNone(second["next_before"])

    def test_review_and_regression_receipts(self):
        migrate(self.path)
        import_reviewed(self.path,dict(project="synthetic",event="reviewed",claim_key="policy",
            value="old decision",reviewer="operator",reference="why:synthetic fixture"))
        proof=RegressionLearning(self.g.ledger).promote("synthetic","policy","guard bounds",
            revision="a"*40,test_id="synthetic-test",artifact_digest="b"*64,before="fail",after="pass")
        records=self.history()["items"]
        self.assertEqual(records[0]["receipt"],dict(kind="regression_proof",proof_id=proof["proof_id"],
            revision="a"*40,test_id="synthetic-test",artifact_digest="b"*64,
            before_outcome="fail",after_outcome="pass"))
        self.assertEqual(records[1]["receipt"],dict(kind="reviewed_import",reviewer="operator",
            reference="why:synthetic fixture"))
        self.assertEqual(len(self.history(history_query="synthetic-test")["items"]),1)
        self.assertNotIn("receipt",json.loads(self.g.bootstrap())["claims"][0])
        with closing(self.g.ledger._connect()) as db, db:
            db.execute("UPDATE regression_proof SET rule='different' WHERE project='synthetic'")
        self.assertNotIn("receipt",self.history()["items"][0])

    def test_invalid_and_cross_key_supersession_reference(self):
        self.add("old","other",key="other")
        self.g.ledger.append("synthetic","supersede:fake","policy","fake",
                             "supersede:1:operator:fixture",verified=True)
        self.g.ledger.append("synthetic","review:fake","policy","fake",
                             "agent:worker",verified=False)
        self.assertEqual(len(self.history()["items"]),1)
        self.assertNotIn("receipt",self.history()["items"][0])

    def test_reviewed_promotion_is_historical_not_verified(self):
        migrate(self.path)
        key=secrets.token_bytes(32)
        pipeline=LearningPipeline(self.g.knowledge,EvidenceVerifier(key,["synthetic"]))
        before=dict(project="synthetic",claim_key="bounds",test_id="array-test",
                    revision="a"*40,suite_digest="b"*64,artifact_digest="c"*64,outcome="fail")
        after=dict(before,revision="d"*40,artifact_digest="e"*64,outcome="pass")
        sign=lambda r:hmac.new(key,canonical(r),hashlib.sha256).hexdigest()
        proof=pipeline.ingest(before,sign(before),after,sign(after),
                             summary="Guard synthetic array bounds",reviewer="operator")["proof"]
        pointer="promotion:"+proof
        record=self.history(claim_key=pointer)["items"][0]
        self.assertFalse(record["ledger_verified"])
        self.assertEqual(record["receipt"]["before"]["outcome"],"fail")
        self.assertEqual(record["receipt"]["before"]["revision"],"a"*40)
        self.assertEqual(record["receipt"]["after"]["outcome"],"pass")
        self.assertEqual(record["receipt"]["after"]["revision"],"d"*40)
        self.assertNotIn(sign(before),json.dumps(record))
        self.assertNotIn("value",record)
        self.assertEqual(self.history(claim_key=pointer,history_query="array-test")["items"],[record])
        self.g.knowledge.revoke("project/synthetic","bounds")
        self.assertEqual(self.history(claim_key=pointer)["items"],[record])
        self.assertEqual(json.loads(self.g.recall_knowledge("bounds"))["items"],[])
        peer=Gateway(self.path,Principal("worker","peer","worker"))
        self.assertEqual(json.loads(peer.bootstrap(claim_key=pointer,history_before=0))["items"],[])
        self.g.observe("promotion:fake",pointer,"proof:"+proof)
        self.assertEqual(self.history(claim_key=pointer)["items"],[record])
        with closing(self.g.ledger._connect()) as db, db:
            db.execute("UPDATE coding_promotion SET project='peer' WHERE proof=?",(proof,))
        self.assertEqual(self.history(claim_key=pointer)["items"],[])
