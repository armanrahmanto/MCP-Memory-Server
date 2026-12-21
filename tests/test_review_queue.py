import json
import tempfile
import unittest
from pathlib import Path
from extensions.gateway import Gateway,Principal
from extensions.review_queue import ReviewQueue

class ReviewQueueTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path=Path(tmp.name)/"memory.sqlite3"
        self.g=Gateway(path,Principal("worker","synthetic","worker"))
        self.other=Gateway(path,Principal("worker","other","worker"))
        self.q=ReviewQueue(self.g.ledger)

    def test_scope_pagination_and_decision(self):
        self.g.observe("e1","claim","first")
        self.other.observe("e1","claim","private other")
        self.g.observe("e2","claim","second")
        page=self.q.pending("synthetic",limit=1)
        seq=page["items"][0]["seq"]
        self.assertEqual(page["next_after"],seq)
        tail=self.q.pending("synthetic",after=seq)
        self.assertEqual([r["value"] for r in tail["items"]],["second"])
        with self.assertRaises(ValueError):
            self.q.decide("other",seq,"accepted","operator","reviewed example")
        self.assertTrue(self.q.decide("synthetic",seq,"accepted","operator","reviewed example"))
        self.assertFalse(self.q.decide("synthetic",seq,"accepted","operator","reviewed example"))
        with self.assertRaises(ValueError):
            self.q.decide("synthetic",seq,"rejected","operator","reviewed example")
        self.assertEqual(len(self.q.pending("synthetic")["items"]),1)
        self.assertEqual(json.loads(self.g.bootstrap())["claims"],[])

    def test_invalid_inputs_and_verified_exclusion(self):
        self.g.ledger.append("synthetic","trusted","claim","trusted","review",verified=True)
        self.assertEqual(self.q.pending("synthetic")["items"],[])
        with self.assertRaises(ValueError):
            self.q.decide("synthetic",1,"accepted","operator","example")
        for limit in (0,101,True):
            with self.assertRaises(ValueError):
                self.q.pending("synthetic",limit=limit)
