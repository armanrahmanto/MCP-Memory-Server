import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from extensions.atomic_claims import candidates
from extensions.gateway import Gateway, Principal
from extensions.memory_validity import migrate
from extensions.integrity import audit
from extensions.project_versions import supersede

A="2026-01-01T00:00:00Z"
B="2026-02-01T00:00:00Z"
C="2026-03-01T00:00:00Z"


def claim(obj, **kw):
    return dict(subject="server",predicate="setting_value",qualifier="dev",
                object=obj,polarity=True,effective_from=A) | kw


class AtomicClaimsTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"synthetic.sqlite3"
        self.g=Gateway(self.path,Principal("agent","synthetic","worker"))
        migrate(self.path)

    def query(self, sql):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute(sql).fetchall()

    def add(self,event,c):
        return self.g.observe(event,"setting","raw "+event,claims=[c])

    def lookup(self, id=1, **kw):
        with closing(sqlite3.connect(self.path)) as db:
            return candidates(db,"synthetic",id,**kw)

    def test_candidates_scope_time_and_polarity(self):
        self.add("one",claim("A",effective_until=B))
        self.add("two",claim("A"))
        self.add("three",claim("B"))
        self.add("four",claim("A",polarity=False))
        self.add("five",claim("B",effective_from=B))
        self.add("six",claim("B",qualifier="prod"))
        self.add("seven",claim("B",polarity=False))
        self.add("eight",claim("B",effective_from=None))
        other=Gateway(self.path,Principal("agent","other","worker"))
        other.observe("one","setting","other",claims=[claim("B")])
        found=self.lookup()
        self.assertEqual([(x["id"],x["relation"],x["time_known"]) for x in found["items"]],
            [(2,"duplicate",True),(3,"contradiction",True),(4,"contradiction",True),(8,"contradiction",False)])
        self.assertIsNone(found["next_after"])
        plan=self.query("EXPLAIN QUERY PLAN SELECT id FROM claim_version WHERE project='synthetic' AND subject='server' AND predicate='setting_value' AND qualifier='dev' AND id>0 ORDER BY id LIMIT 33")
        self.assertTrue(any("SEARCH" in row[3] and "claim_candidates" in row[3] for row in plan))

    def test_capture_retry_rollback_and_note(self):
        self.assertTrue(self.add("one",claim(10)))
        self.assertFalse(self.add("one",claim(10)))
        with self.assertRaisesRegex(ValueError,"Structured event identity collision"):
            self.g.observe("one","setting","raw one")
        with self.assertRaisesRegex(ValueError,"Structured event identity collision"):
            self.g.observe("one","setting","raw one",claims=[])
        with self.assertRaises(ValueError):
            self.add("one",claim(11))
        with self.assertRaises(ValueError):
            self.add("invalid",claim(10,effective_until=A))
        self.add("note",claim("raw",predicate="unknown"))
        self.assertFalse(self.g.observe("note","setting","raw note"))
        self.assertEqual(self.query("SELECT event_id,verified FROM evidence ORDER BY seq"),[("one",0),("note",0)])
        self.assertEqual(self.query("SELECT object FROM claim_version"),[("10",)])
        self.assertEqual(self.g.ledger.resolve("synthetic","setting")["status"],"unverified")

    def test_bounded_pages_and_set_members(self):
        self.add("one",claim("A",predicate="has_feature"))
        self.add("two",claim("B",predicate="has_feature"))
        self.add("three",claim("A",predicate="has_feature",polarity=False))
        p=self.lookup(limit=2)
        self.assertEqual(p["items"],[])
        self.assertEqual(p["examined"],2)
        self.assertEqual(p["next_after"],2)
        self.assertEqual(self.lookup(after=2,limit=2)["items"],[{"id":3,"relation":"contradiction","time_known":True,"evidence_seq":3,"verified":False,"review":None}])

    def test_trusted_supersede_preserves_history(self):
        self.g.knowledge.configure("synthetic","python","example")
        self.g.ledger.append("synthetic","trusted","setting","A","operator",verified=True,claims=[claim("A")])
        self.add("pending",claim("B"))
        self.assertEqual(self.g.ledger.resolve("synthetic","setting")["value"],"A")
        args=dict(expected_seq=1,value="B",reviewer="operator",reference="synthetic reference")
        with self.assertRaises(ValueError):
            supersede(self.path,"synthetic","setting","next",**args)
        with self.assertRaises(ValueError):
            supersede(self.path,"synthetic","setting","next",claim_update=claim("B",effective_from=A),**args)
        self.assertEqual(self.query("SELECT COUNT(*) FROM evidence"),[(2,)])
        args["claim_update"]=claim("B",effective_from=B)
        self.assertTrue(supersede(self.path,"synthetic","setting","next",**args)["created"])
        self.assertFalse(supersede(self.path,"synthetic","setting","next",**args)["created"])
        self.assertEqual(self.g.ledger.resolve("synthetic","setting")["value"],"B")
        self.assertEqual(self.query("SELECT effective_until,superseded_by FROM claim_version WHERE id=1"),
                         [("2026-02-01T00:00:00.000000+00:00",3)])
        self.assertEqual(self.query("SELECT verified FROM evidence ORDER BY seq"),[(1,),(0,),(1,)])

    def test_integrity_detects_bad_link(self):
        self.add("one",claim("A"))
        self.g.bootstrap()
        self.assertTrue(audit(self.path)["ok"])
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE claim_version SET superseded_by=999 WHERE id=1")
        self.assertFalse(audit(self.path)["ok"])

    def test_upgrade_v1_preserves_high_water(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DROP TABLE legacy_extraction")
            db.execute("DROP INDEX evidence_project_seq")
            db.execute("DROP TABLE guardian_batch")
            db.execute("DROP TABLE claim_version")
            db.execute("UPDATE validity_migration SET version=1,legacy_high_water=9")
        self.assertEqual(migrate(self.path),dict(version=4,legacy_high_water=9,created=True))
        self.assertEqual(migrate(self.path),dict(version=4,legacy_high_water=9,created=False))
