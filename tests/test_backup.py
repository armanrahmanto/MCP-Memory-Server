import sqlite3
import tempfile
import unittest
from pathlib import Path
from contextlib import closing
from extensions.backup import snapshot,validate
from extensions.evidence import EvidenceLedger

class BackupTests(unittest.TestCase):
    def test_online_snapshot_and_tampering(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            path=root/"live.sqlite3"
            ledger=EvidenceLedger(path)
            with closing(sqlite3.connect(path)) as db:
                ledger.append("p","e","k","value","review",verified=True)
                dest=root/"snapshot"
                manifest=snapshot(path,dest)
                self.assertEqual(validate(dest),manifest)
                ledger.append("p","e2","k2","new","review",verified=True)
                with closing(sqlite3.connect(dest/"database.sqlite3")) as saved:
                    self.assertEqual(saved.execute("SELECT COUNT(*) FROM evidence").fetchone()[0],1)
                with self.assertRaises(FileExistsError):
                    snapshot(path,dest)
                with (dest/"database.sqlite3").open("ab") as stream:
                    stream.write(b"tamper")
                with self.assertRaises(ValueError):
                    validate(dest)
