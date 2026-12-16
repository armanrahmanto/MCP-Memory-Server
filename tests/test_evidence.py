import tempfile
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from extensions.evidence import EvidenceLedger

class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name)/"test.sqlite3"
        self.ledger = EvidenceLedger(self.path)
    def tearDown(self):
        self.tmp.cleanup()
    def add(self, event="e1", value="rule", verified=True, project="p"):
        return self.ledger.append(project,event,"key",value,"synthetic",verified=verified)
    def test_replay(self):
        self.assertTrue(self.add())
        self.assertFalse(self.add())
        with self.assertRaises(ValueError):
            self.add(value="different")
        self.assertEqual(EvidenceLedger(self.path).resolve("p","key")["value"],"rule")
    def test_conflict_and_isolation(self):
        self.add()
        self.add("e2","guess",False)
        self.assertEqual(self.ledger.resolve("p","key")["value"],"rule")
        self.add("e3","different")
        self.assertEqual(self.ledger.resolve("p","key")["status"],"conflict")
        self.assertEqual(self.ledger.resolve("other","key")["status"],"unverified")
        self.assertTrue(self.add(project="other"))
    def test_concurrent_replay(self):
        with ThreadPoolExecutor(max_workers=10) as pool:
            self.assertEqual(sum(pool.map(lambda _: self.add(),range(30))),1)
