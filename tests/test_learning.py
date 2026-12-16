import tempfile
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from extensions.evidence import EvidenceLedger
from extensions.fold import MemoryFold
from extensions.learning import RegressionLearning

class LearningTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ledger = EvidenceLedger(Path(self.tmp.name)/"learning.sqlite3")
        self.learning = RegressionLearning(self.ledger)
        self.proof = dict(revision="a"*40,test_id="synthetic-test",
                          artifact_digest="b"*64,before="fail",after="pass")
    def promote(self, rule="guard bounds", **changes):
        return self.learning.promote("p","array-safety",rule,**(self.proof|changes))
    def test_promotion_and_replay(self):
        self.assertTrue(self.promote()["created"])
        self.assertFalse(self.promote()["created"])
        fold = MemoryFold(self.ledger)
        self.assertEqual(fold.advance()["processed"],1)
        self.assertEqual(fold.get("p","array-safety")["value"],"guard bounds")
        self.ledger.append("p","guess","array-safety","ignore bounds","synthetic")
        fold.advance()
        self.assertEqual(fold.get("p","array-safety")["value"],"guard bounds")
        self.promote("different rule",revision="c"*40)
        fold.advance()
        self.assertEqual(fold.get("p","array-safety")["status"],"conflict")
    def test_reject_invalid_proof(self):
        for change in (dict(before="pass"),dict(after="fail"),dict(revision="main"),dict(artifact_digest="none")):
            with self.assertRaises(ValueError):
                self.promote(**change)
        self.assertEqual(self.ledger.resolve("p","array-safety")["status"],"unverified")
    def test_concurrent_promotion(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            results=list(pool.map(lambda _: self.promote(),range(24)))
        self.assertEqual(sum(r["created"] for r in results),1)
