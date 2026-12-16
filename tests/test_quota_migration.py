import sqlite3
import tempfile
import unittest
from pathlib import Path
from contextlib import closing
from extensions.evidence import EvidenceLedger

class QuotaMigrationTests(unittest.TestCase):
    def test_backfill_and_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"memory.sqlite3"
            ledger=EvidenceLedger(path)
            ledger.append("p","a","k","v","agent:a")
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("DROP TRIGGER observation_count_insert")
                db.execute("DROP TABLE observation_count")
                db.execute("INSERT INTO evidence(project,event_id,claim_key,value,source,verified) VALUES('p','b','k','v','agent:a',0)")
            ledger=EvidenceLedger(path)
            ledger.AGENT_LIMIT=2
            with self.assertRaises(ValueError):
                ledger.append("p","c","k","v","agent:a")
            with closing(sqlite3.connect(path)) as db:
                db.execute("INSERT INTO evidence(project,event_id,claim_key,value,source,verified) VALUES('p','c','k','v','agent:a',0)")
                db.rollback()
                self.assertEqual(db.execute("SELECT n FROM observation_count WHERE scope=0").fetchone()[0],2)
            self.assertFalse(ledger.append("p","a","k","v","agent:a"))
