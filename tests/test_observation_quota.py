import tempfile
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from extensions.evidence import EvidenceLedger

class ObservationQuotaTests(unittest.TestCase):
    def test_concurrent_quota_and_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger=EvidenceLedger(Path(tmp)/"memory.sqlite3")
            ledger.AGENT_LIMIT=4
            ledger.PROJECT_LIMIT=6
            ledger.GLOBAL_LIMIT=7
            def write(i):
                try:
                    return ledger.append("p",str(i),"claim","value","agent:a")
                except ValueError:
                    return False
            with ThreadPoolExecutor(max_workers=8) as pool:
                results=list(pool.map(write,range(20)))
            self.assertEqual(sum(results),4)
            self.assertFalse(write(results.index(True)))
            for i in range(2):
                self.assertTrue(ledger.append("p",f"b{i}","claim","value","agent:b"))
            with self.assertRaises(ValueError):
                ledger.append("p","b2","claim","value","agent:b")
            self.assertTrue(ledger.append("q","q1","claim","value","agent:a"))
            with self.assertRaises(ValueError):
                ledger.append("r","r1","claim","value","agent:a")
            self.assertTrue(ledger.append("p","verified","claim","trusted","review",verified=True))
            self.assertEqual(ledger.resolve("p","claim")["value"],"trusted")

    def test_unicode_byte_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger=EvidenceLedger(Path(tmp)/"memory.sqlite3")
            with self.assertRaises(ValueError):
                ledger.append("p","event","claim","é"*2049,"agent:a")
