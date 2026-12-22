import json
import tempfile
import unittest
from pathlib import Path
from extensions.evidence import EvidenceLedger
from extensions.fold import MemoryFold
from extensions.context import ContextBuilder

class ContextTests(unittest.TestCase):
    def test_budget_isolation_and_staleness(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = EvidenceLedger(Path(tmp)/"context.sqlite3")
            fold = MemoryFold(ledger)
            builder = ContextBuilder(fold)
            ledger.append("a","1","rule","good","synthetic",verified=True)
            self.assertTrue(json.loads(builder.build("a"))["stale"])
            self.assertEqual(json.loads(builder.build("a"))["claims"],[])
            ledger.append("b","1","rule","other","synthetic",verified=True)
            ledger.append("a","2","guess","unverified","synthetic")
            ledger.append("a","3","large","文"*1000,"synthetic",verified=True)
            fold.advance()
            raw = builder.build("a",max_bytes=1024)
            data = json.loads(raw)
            self.assertLessEqual(len(raw.encode()),1024)
            self.assertTrue(data["truncated"])
            self.assertFalse(data["stale"])
            self.assertEqual([x["value"] for x in data["claims"]],["good"])
            ledger.append("b","2","new","different","synthetic",verified=True)
            self.assertFalse(json.loads(builder.build("a"))["stale"])
            ledger.append("a","4","rule","conflict","synthetic",verified=True)
            fold.advance()
            data = json.loads(builder.build("a",max_claims=1))
            self.assertEqual(data["claims"][0]["status"],"conflict")
            self.assertIsNone(data["claims"][0]["value"])
            self.assertTrue(data["truncated"])

    def test_exact_ascii_json_budget_and_unicode(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger=EvidenceLedger(Path(tmp)/"context.sqlite3")
            fold=MemoryFold(ledger)
            builder=ContextBuilder(fold)
            ledger.append("a","1","first","文"*180,"synthetic",verified=True)
            ledger.append("a","2","second","quote \" and slash \\ "*20,"synthetic",verified=True)
            fold.advance()
            full=builder.build("a")
            budget=len(full.encode())
            self.assertGreater(budget,1024)
            self.assertEqual(builder.build("a",max_bytes=budget),full)
            shorter=builder.build("a",max_bytes=budget-1)
            self.assertLessEqual(len(shorter.encode()),budget-1)
            self.assertTrue(json.loads(shorter)["truncated"])
            self.assertEqual(len(json.loads(shorter)["claims"]),1)
