import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from extensions.backup import snapshot, validate
from extensions.gateway import Gateway, Principal
from extensions.integrity import audit
from extensions.memory_validity import migrate, pending_count, prepare
from extensions.review_queue import ReviewQueue
from extensions.restore import restore_memory


class MemoryValidityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.path = self.root / "original.sqlite3"
        self.g = Gateway(self.path, Principal("agent1", "synthetic", "worker"))

    def query(self, path, sql):
        with closing(sqlite3.connect(path)) as db:
            return db.execute(sql).fetchall()

    def test_restore_migrate_and_preserve_evidence(self):
        self.g.ledger.append("synthetic", "trusted", "policy", "A", "operator", verified=True)
        self.g.observe("old-note", "policy", "B")
        self.g.observe("reviewed-note", "policy", "C")
        self.g.ledger.append("synthetic", "internal", "other", "D", "internal")
        q = ReviewQueue(self.g.ledger)
        q.decide("synthetic", 3, "accepted", "operator", "synthetic reference")
        self.g.bootstrap()
        snapshot(self.path, self.root / "before")
        clone = self.root / "clone.sqlite3"
        result = prepare(self.root / "before", clone)
        self.assertEqual(result["migration"], dict(version=3, legacy_high_water=4, created=True))
        self.assertEqual(self.query(self.path, "SELECT * FROM evidence"), self.query(clone, "SELECT * FROM evidence"))
        self.assertEqual(self.query(self.path, "SELECT * FROM observation_review"), self.query(clone, "SELECT * FROM observation_review"))
        self.assertEqual(self.query(clone, "SELECT seq,verified,recorded_at,validation_state FROM evidence_validity ORDER BY seq"),
                         [(1,1,None,"legacy_unknown"),(2,0,None,"legacy_unknown"),
                          (3,0,None,"accepted"),(4,0,None,"legacy_unknown")])
        self.assertEqual(pending_count(clone), 1)
        self.assertEqual(self.query(self.path, "SELECT name FROM sqlite_master WHERE name='validity_migration'"), [])
        self.assertTrue(audit(clone)["ok"])
        validate(self.root / "before")
        with self.assertRaises(FileExistsError):
            prepare(self.root / "before", clone)

    def test_new_capture_review_replay_and_snapshot(self):
        self.g.observe("legacy", "policy", "A")
        snapshot(self.path, self.root / "before")
        clone = self.root / "clone.sqlite3"
        prepare(self.root / "before", clone)
        g = Gateway(clone, Principal("agent1", "synthetic", "worker"))
        self.assertTrue(g.observe("new", "policy", "B"))
        self.assertFalse(g.observe("new", "policy", "B"))
        self.assertEqual(migrate(clone), dict(version=3, legacy_high_water=1, created=False))
        self.assertEqual(pending_count(clone), 2)
        rows = self.query(clone, "SELECT seq,recorded_at,source_mode,source_role,run_id,validation_state FROM evidence_validity ORDER BY seq")
        self.assertEqual(rows[0], (1,None,None,None,None,"legacy_unknown"))
        self.assertIsNotNone(rows[1][1])
        self.assertEqual(rows[1][2:], (None,"worker",None,"pending"))
        q = ReviewQueue(g.ledger)
        q.decide("synthetic", 2, "accepted", "operator", "example")
        self.assertEqual(pending_count(clone), 1)
        self.assertEqual(self.query(clone, "SELECT verified,validation_state FROM evidence_validity WHERE seq=2"), [(0,"accepted")])
        g.ledger.append("synthetic", "new-trusted", "policy", "C", "operator", verified=True)
        g.bootstrap()
        self.assertEqual(self.query(clone, "SELECT verified,validation_state FROM evidence_validity WHERE seq=3"), [(1,"verified")])
        snapshot(clone, self.root / "after")
        restored = self.root / "restored.sqlite3"
        restore_memory(self.root / "after", restored)
        self.assertEqual(self.query(clone, "SELECT * FROM evidence_validity ORDER BY seq"),
                         self.query(restored, "SELECT * FROM evidence_validity ORDER BY seq"))
        self.assertTrue(audit(restored)["ok"])

    def test_invalid_database_rolls_back(self):
        bad = self.root / "bad.sqlite3"
        with closing(sqlite3.connect(bad)) as db:
            db.execute("CREATE TABLE unrelated(id INTEGER)")
        with self.assertRaises(sqlite3.Error):
            migrate(bad)
        self.assertEqual(self.query(bad, "SELECT name FROM sqlite_master"), [("unrelated",)])
