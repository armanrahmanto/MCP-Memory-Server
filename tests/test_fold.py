import tempfile
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from extensions.evidence import EvidenceLedger
from extensions.fold import MemoryFold

class FoldTests(unittest.TestCase):
    def test_replay_conflict_and_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = EvidenceLedger(Path(tmp)/"fold.sqlite3")
            fold = MemoryFold(ledger)
            for i,(p,v,verified) in enumerate([("a","A",True),("a","guess",False),("b","B",True),("a","C",True)]):
                ledger.append(p,str(i),"key",v,"synthetic",verified=verified)
            self.assertEqual(fold.advance(2)["processed"],2)
            self.assertEqual(fold.get("a","key")["value"],"A")
            self.assertEqual(fold.advance(2)["processed"],2)
            self.assertEqual(fold.get("a","key")["status"],"conflict")
            self.assertEqual(fold.get("b","key")["value"],"B")
            expected = fold.get("a","key")
            self.assertEqual(fold.advance()["processed"],0)
            fold.reset_projection()
            self.assertIsNone(fold.get("a","key"))
            self.assertEqual(fold.advance()["processed"],4)
            self.assertEqual(fold.get("a","key"),expected)
    def test_concurrent_fold(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = EvidenceLedger(Path(tmp)/"fold.sqlite3")
            fold = MemoryFold(ledger)
            for i in range(100):
                ledger.append("a",str(i),str(i),"value","synthetic",verified=True)
            with ThreadPoolExecutor(max_workers=8) as pool:
                results = list(pool.map(lambda _:fold.advance(10),range(16)))
            self.assertEqual(sum(r["processed"] for r in results),100)
            self.assertEqual(fold.get("a","99")["status"],"verified")
            self.assertEqual(fold.advance()["processed"],0)
