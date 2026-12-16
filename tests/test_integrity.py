import sqlite3
import tempfile
import unittest
from pathlib import Path
from contextlib import closing
from extensions.evidence import EvidenceLedger
from extensions.fold import MemoryFold
from extensions.integrity import audit

class IntegrityTests(unittest.TestCase):
    def test_detect_corruption_and_pending_fold(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"memory.sqlite3"
            ledger=EvidenceLedger(path)
            fold=MemoryFold(ledger)
            ledger.append("p","1","k","trusted","review",verified=True)
            ledger.append("p","2","k","untrusted","agent:a")
            ledger.append("p","3","other","value","agent:a")
            fold.advance()
            self.assertTrue(audit(path)["ok"])
            ledger.append("p","4","k","different","review",verified=True)
            self.assertEqual(audit(path)["pending_fold"],1)
            fold.advance()
            self.assertTrue(audit(path)["ok"])
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("UPDATE fold_claim SET value='tampered' WHERE claim_key='k'")
                db.execute("UPDATE observation_count SET n=n+1 WHERE scope=0")
            result=audit(path)
            self.assertFalse(result["ok"])
            self.assertTrue(result["integrity"])
            self.assertFalse(result["quota_consistent"])
            self.assertGreater(result["projection_mismatch"],0)
            fold.reset_projection()
            fold.advance()
            self.assertEqual(audit(path)["projection_mismatch"],0)
            self.assertFalse(audit(path)["ok"])
