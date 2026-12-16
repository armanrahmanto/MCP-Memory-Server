import tempfile
import unittest
from pathlib import Path
from contextlib import closing
from extensions.tasks import TaskQueue
from extensions.reconciliation import Reconciliation

class ReconciliationTests(unittest.TestCase):
    def test_reviewed_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            q=TaskQueue(Path(tmp)/"memory.sqlite3")
            q.register("p","worker")
            q.enqueue("p","a","work")
            q.enqueue("p","b","work")
            q.enqueue("q","a","other project")
            old=q.claim("p","worker")
            with closing(q._connect()) as db, db:
                db.execute("UPDATE task_queue SET status='blocked',owner=NULL,lease_until=NULL WHERE project='p'")
            r=Reconciliation(q)
            self.assertTrue(r.decide("p","a","e1",old["fence"],"queued","operator","reviewed external state"))
            self.assertFalse(r.decide("p","a","e1",old["fence"],"queued","operator","reviewed external state"))
            with self.assertRaises(ValueError):
                r.decide("p","a","e1",old["fence"],"done","operator","different")
            self.assertTrue(r.decide("p","b","e2",0,"done","operator","external completion reviewed"))
            with self.assertRaises(ValueError):
                r.decide("q","a","e3",0,"done","operator","not quarantined")
            new=q.claim("p","worker")
            self.assertGreater(new["fence"],old["fence"])
            self.assertFalse(q.complete("p","worker","a",old["fence"],"stale"))
            self.assertTrue(q.complete("p","worker","a",new["fence"],"done"))
            self.assertIsNone(q.claim("p","worker"))
