import json
import tempfile
import unittest
from pathlib import Path

from extensions.gateway import Gateway, Principal
from extensions.memory_validity import migrate
from extensions.project_versions import supersede
from extensions.review_queue import ReviewQueue

A="2026-01-01T00:00:00Z"
B="2026-02-01T00:00:00Z"
C="2026-03-01T00:00:00Z"


def assertion(value, start=A, end=None, polarity=True):
    return dict(subject="server",predicate="setting_value",qualifier="dev",
                object=value,polarity=polarity,effective_from=start,effective_until=end)


class TemporalContextTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"synthetic.sqlite3"
        self.g=Gateway(self.path,Principal("agent","synthetic","worker"))
        self.g.knowledge.configure("synthetic","python","example")
        migrate(self.path)

    def verified(self,event,value,claims=None,key="setting"):
        self.g.ledger.append("synthetic",event,key,value,"operator",verified=True,claims=claims)

    def query(self,when=B,key="setting"):
        return json.loads(self.g.bootstrap(claim_key=key,effective_as_of=when))["claims"][0]

    def test_as_of_supersession_and_default(self):
        self.verified("old","old raw narrative",[assertion("A")])
        supersede(self.path,"synthetic","setting","next",expected_seq=1,value="new raw narrative",
                  reviewer="operator",reference="synthetic proof",claim_update=assertion("B",B))
        old=self.query(A)["temporal"][0]
        new=self.query(B)["temporal"][0]
        self.assertEqual(old["object"],"A")
        self.assertEqual(new["object"],"B")
        self.assertEqual((old["seq"],old["effective_from"],old["effective_until"]),
                         (1,"2026-01-01T00:00:00.000000+00:00","2026-02-01T00:00:00.000000+00:00"))
        self.assertEqual((new["seq"],new["effective_from"],new["effective_until"]),
                         (2,"2026-02-01T00:00:00.000000+00:00",None))
        self.assertEqual(self.query(A)["temporal"][0]["validation_state"],"ledger_verified")
        self.assertEqual(self.query(B)["temporal"][0]["validation_state"],"ledger_verified")
        current=json.loads(self.g.bootstrap())["claims"][0]
        self.assertEqual(current["temporal"][0]["object"],"B")
        narrow=json.loads(self.g.bootstrap(claim_key="setting"))["claims"][0]
        for item in (current,narrow):
            self.assertNotIn("effective_from",item["temporal"][0])
            self.assertNotIn("effective_until",item["temporal"][0])
        self.assertIsNone(current["value"])
        self.assertNotIn("raw narrative",json.dumps(current))

    def test_duplicate_intervals_follow_selected_evidence(self):
        self.verified("one","A",[assertion("A",A,C)])
        self.verified("two","A",[assertion("A",B,C)])
        early=self.query(A)["temporal"][0]
        late=self.query(B)["temporal"][0]
        self.assertEqual((early["seq"],early["effective_from"]),
                         (1,"2026-01-01T00:00:00.000000+00:00"))
        self.assertEqual((late["seq"],late["effective_from"],late["effective_until"]),
                         (2,"2026-02-01T00:00:00.000000+00:00","2026-03-01T00:00:00.000000+00:00"))
        self.assertEqual(self.query(C)["temporal"],[])

    def test_pending_and_rejected_no_truth_escalation(self):
        self.verified("one","A",[assertion("A")])
        self.g.observe("pending","setting","B",claims=[assertion("B")])
        item=self.query()
        self.assertEqual(item["temporal"][0]["object"],"A")
        self.assertEqual(item["seq"],1)
        self.assertTrue(item["pending"])
        ReviewQueue(self.g.ledger).decide("synthetic",2,"rejected","operator","synthetic reference")
        self.assertFalse(self.query()["pending"])

    def test_conflict_and_expiry(self):
        self.verified("one","A",[assertion("A",A,B)])
        self.verified("two","B",[assertion("B",A,B)])
        self.assertEqual(self.query(A)["status"],"conflict")
        self.assertEqual(self.query(A)["temporal"],[])
        self.assertEqual(self.query(B)["status"],"no_current_claim")
        self.assertEqual(json.loads(self.g.bootstrap())["claims"][0]["status"],"no_current_claim")

    def test_legacy_unknown_and_scope(self):
        self.verified("legacy","legacy raw text")
        raw=json.loads(self.g.bootstrap())["claims"][0]
        self.assertEqual(raw["value"],"legacy raw text")
        self.assertEqual(raw["validation_state"],"ledger_verified")
        self.assertEqual(self.query()["status"],"temporal_unknown")
        self.verified("new","A",[assertion("A",None)])
        self.assertEqual(self.query()["status"],"temporal_unknown")
        self.assertIsNone(json.loads(self.g.bootstrap())["claims"][0]["value"])
        other=Gateway(self.path,Principal("agent","other","worker"))
        self.assertEqual(json.loads(other.bootstrap(claim_key="setting",effective_as_of=B))["claims"],[])

    def test_hot_key_and_budget(self):
        for i in range(65):
            self.verified("event-"+str(i),"A",[assertion("A")])
        self.assertEqual(self.query()["status"],"temporal_incomplete")
        self.verified("large","narrative",[dict(assertion("x"*450),subject="large"),dict(assertion("y"*450),subject="large")],key="large")
        data=json.loads(self.g.bootstrap(claim_key="large",effective_as_of=B,max_bytes=1024))
        # Functional conflict is compact; different groups can exceed the byte budget.
        self.assertEqual(data["claims"][0]["status"],"conflict")
        self.verified("large-2","narrative",[dict(assertion("x"*450),subject="first"),dict(assertion("y"*450),subject="second")],key="large2")
        encoded=self.g.bootstrap(claim_key="large2",effective_as_of=B,max_bytes=1024)
        self.assertLessEqual(len(encoded.encode()),1024)
        self.assertTrue(json.loads(encoded)["truncated"])

    def test_future_and_unknown_start(self):
        self.verified("old","A",[assertion("A",A,B)])
        self.verified("future","B",[assertion("B",C)])
        self.assertEqual(self.query(B)["status"],"no_current_claim")
        self.assertEqual(self.query(C)["temporal"][0]["object"],"B")
        with self.assertRaises(ValueError):
            self.g.bootstrap(effective_as_of=B)

    def test_cross_key_canonical_conflict(self):
        self.verified("one","A",[assertion("A")],key="setting")
        self.verified("two","B",[assertion("B")],key="different-legacy-key")
        self.assertEqual(self.query()["status"],"conflict")
        self.assertEqual(self.query(key="different-legacy-key")["status"],"conflict")
        self.assertTrue(all(c["status"]=="conflict" for c in json.loads(self.g.bootstrap())["claims"]))
