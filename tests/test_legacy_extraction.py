import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from extensions.gateway import Gateway, Principal
from extensions.memory_admin import dispatch
from extensions.memory_validity import migrate, pending_count
from extensions.legacy_extraction import page, apply
from extensions.review_queue import ReviewQueue
from extensions.project_versions import supersede
from extensions.integrity import audit
from extensions.backup import snapshot
from extensions.restore import restore_memory

A="2026-01-01T00:00:00Z"
B="2026-02-01T00:00:00Z"

def claim(value,**kw):
    return dict(subject="server",predicate="setting_value",object=value,polarity=True)|kw

class LegacyExtractionTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.path=self.root/"memory.sqlite3"
        self.g=Gateway(self.path,Principal("worker","project","worker"))
        self.g.knowledge.configure("project","python","sample")

    def trusted(self,event,key,value):
        self.g.ledger.append("project",event,key,value,"operator",verified=True)

    def query(self,sql):
        with closing(self.g.ledger._connect()) as db:
            return db.execute(sql).fetchall()

    def page(self,**kw):
        return page(self.path,"project",**kw)

    def item(self,row,claims):
        return dict(seq=row["seq"],revision=row["revision"],decision="extracted" if claims else "note",claims=claims)

    def apply(self,*items):
        return apply(self.path,"project",reviewer="operator",reference="synthetic source review",items=list(items))

    def test_scoped_priority_cursor_and_high_water(self):
        self.g.observe("first","other","catatan")
        self.trusted("second","policy","sekarang pakai B")
        self.g.ledger.append("peer","third","policy","peer","operator",verified=True)
        migrate(self.path)
        self.g.observe("new","policy","new")
        priority=self.page(claim_key="policy")
        self.assertEqual([i["seq"] for i in priority["items"]],[2])
        first=self.page(limit=1)
        self.assertEqual(first["next_after"],1)
        second=self.page(after=first["next_after"],limit=1)
        self.assertEqual(second["items"][0]["seq"],2)
        self.assertIsNone(second["next_after"])
        self.assertEqual(first["legacy_high_water"],3)
        plan=self.query("EXPLAIN QUERY PLAN SELECT seq FROM evidence WHERE project='project' AND seq>0 AND seq<=3 ORDER BY seq LIMIT 3")
        self.assertTrue(any("SEARCH" in r[3] and "evidence_project_seq" in r[3] for r in plan),plan)

    def test_unverified_extraction_preserves_authority_and_provenance(self):
        self.g.observe("old","policy","tidak lagi pakai A")
        migrate(self.path)
        before=self.query("SELECT * FROM evidence")
        row=self.page()["items"][0]
        item=self.item(row,[claim("A",polarity=False)])
        self.assertEqual(self.apply(item)["created"],[1])
        self.assertEqual(self.apply(item)["unchanged"],[1])
        self.assertFalse(self.g.observe("old","policy","tidak lagi pakai A"))
        self.assertFalse(self.g.observe("old","policy","tidak lagi pakai A",claims=[]))
        with self.assertRaisesRegex(ValueError,"Structured event identity collision"):
            self.g.observe("old","policy","tidak lagi pakai A",claims=item["claims"])
        self.assertEqual(self.query("SELECT * FROM evidence"),before)
        self.assertEqual(self.query("SELECT polarity,effective_from,effective_until FROM claim_version"),[(0,None,None)])
        self.assertEqual(self.query("SELECT * FROM evidence_metadata"),[])
        self.assertEqual(pending_count(self.path),1)
        self.assertEqual(self.page()["items"][0]["extraction"],"extracted")
        self.assertEqual(self.g.ledger.resolve("project","policy")["status"],"unverified")
        self.assertEqual(json.loads(self.g.bootstrap(claim_key="policy",history_before=0))["items"],[])

    def test_atomic_and_stale_review(self):
        self.g.observe("one","policy","batal")
        self.g.observe("two","policy","diganti")
        migrate(self.path)
        a,b=self.page()["items"]
        ReviewQueue(self.g.ledger).decide("project",a["seq"],"accepted","operator","fixture")
        with self.assertRaisesRegex(ValueError,"Stale"):
            self.apply(self.item(a,[]),self.item(b,[claim("B")]))
        self.assertEqual(self.query("SELECT * FROM legacy_extraction"),[])
        self.assertEqual(self.query("SELECT * FROM claim_version"),[])
        a=self.page()["items"][0]
        self.assertEqual(self.apply(self.item(a,[]))["created"],[1])
        with self.assertRaisesRegex(ValueError,"Conflicting"):
            self.apply(self.item(a,[claim("A")]))
        self.assertEqual(self.page()["items"][0]["extraction"],"note")

    def test_historical_supersession_safe_and_as_of(self):
        self.trusted("old","policy","A")
        supersede(self.path,"project","policy","new",expected_seq=1,value="B",
                  reviewer="operator",reference="synthetic correction")
        migrate(self.path)
        old,new=self.page()["items"]
        with self.assertRaisesRegex(ValueError,"dated successor"):
            self.apply(self.item(old,[claim("A",effective_from=A,effective_until=B)]))
        with self.assertRaisesRegex(ValueError,"dated successor"):
            self.apply(self.item(old,[claim("A",effective_from=A)]),
                       self.item(new,[claim("B",effective_from=B)]))
        self.assertEqual(self.query("SELECT * FROM claim_version"),[])
        self.apply(self.item(old,[claim("A",effective_from=A,effective_until=B)]),
                   self.item(new,[claim("B",effective_from=B)]))
        for when,expected in ((A,"A"),(B,"B")):
            result=json.loads(self.g.bootstrap(claim_key="policy",effective_as_of=when))
            self.assertEqual(result["claims"][0]["temporal"][0]["object"],expected)
            self.assertEqual(result["claims"][0]["temporal"][0]["validation_state"],"legacy_unknown")
        self.assertTrue(audit(self.path)["ok"])
        history=json.loads(self.g.bootstrap(claim_key="policy",history_before=0))["items"]
        self.assertEqual(history[1]["representation"]["kind"],"legacy_extraction")
        self.assertEqual(history[1]["representation"]["decision"],"extracted")
        self.assertEqual(history[1]["validation_state"],"legacy_unknown")
        self.assertIsNone(history[1]["recorded_at"])
        self.assertNotIn("value",history[1])

    def test_unknown_time_and_bilingual_note_never_guessed(self):
        self.trusted("old","policy","sekarang pakai C")
        self.g.observe("note","other","mungkin pindah ke D")
        migrate(self.path)
        old,note=self.page()["items"]
        self.apply(self.item(old,[claim("C")]),self.item(note,[]))
        result=json.loads(self.g.bootstrap(claim_key="policy",effective_as_of=B))
        self.assertEqual(result["claims"][0]["status"],"temporal_unknown")
        self.assertEqual(result["claims"][0]["temporal"],[])
        with self.assertRaises(ValueError):
            self.apply(self.item(note,[claim("D",predicate="unknown")]))

    def test_restore_and_integrity(self):
        self.g.observe("old","policy","synthetic")
        migrate(self.path)
        item=self.item(self.page()["items"][0],[claim("A")])
        result=dispatch(self.path,"legacy-extract",dict(project="project",reviewer="operator",reference="fixture",items=[item]))
        self.assertEqual(result["created"],[1])
        self.g.bootstrap()
        snapshot(self.path,self.root/"backup")
        dst=self.root/"copy.sqlite3"
        restore_memory(self.root/"backup",dst)
        self.assertEqual(page(dst,"project")["items"][0]["extraction"],"extracted")
        self.assertTrue(audit(dst)["ok"])
        with closing(self.g.ledger._connect()) as db, db:
            db.execute("DELETE FROM claim_version")
        self.assertFalse(audit(self.path)["ok"])

    def test_upgrade_v3_preserves_high_water(self):
        self.g.observe("old","policy","synthetic")
        migrate(self.path)
        with closing(self.g.ledger._connect()) as db, db:
            db.execute("DROP TABLE legacy_extraction")
            db.execute("DROP INDEX evidence_project_seq")
            db.execute("UPDATE validity_migration SET version=3")
        self.g.observe("new","policy","synthetic")
        self.assertEqual(migrate(self.path),dict(version=4,legacy_high_water=1,created=True))
        self.assertEqual(self.page()["items"][0]["seq"],1)

    def test_full_source_by_sequence(self):
        value="文😀"*1000
        self.trusted("long","policy",value)
        self.g.ledger.append("peer","other","policy","peer","operator",verified=True)
        migrate(self.path)
        self.trusted("new","policy","new")
        preview=self.page()["items"][0]
        self.assertTrue(preview["truncated"])
        full=self.page(seq=1)
        self.assertTrue(full["full_source"])
        self.assertEqual(full["items"][0]["value"],value)
        self.assertEqual(full["items"][0]["revision"],preview["revision"])
        self.assertEqual(full["examined"],1)
        for options in (dict(seq=2),dict(seq=3),dict(seq=0),dict(seq=True),
                        dict(seq=1,after=1),dict(seq=1,claim_key="policy")):
            with self.assertRaises(ValueError):
                self.page(**options)
        self.assertEqual(self.query("SELECT * FROM legacy_extraction"),[])

    def test_receipt_detects_changed_claim_and_raw_source(self):
        self.g.observe("old","policy","synthetic")
        migrate(self.path)
        item=self.item(self.page()["items"][0],[claim("A")])
        self.apply(item)
        self.g.bootstrap()
        ReviewQueue(self.g.ledger).decide("project",1,"accepted","operator","fixture")
        self.assertEqual(self.apply(item)["unchanged"],[1])
        self.assertTrue(audit(self.path)["ok"])
        with closing(self.g.ledger._connect()) as db, db:
            db.execute("UPDATE claim_version SET object=?", (json.dumps("B"),))
        self.assertFalse(audit(self.path)["ok"])
        with self.assertRaisesRegex(ValueError,"Inconsistent extraction receipt"):
            self.apply(item)
        with closing(self.g.ledger._connect()) as db, db:
            db.execute("UPDATE claim_version SET object=?", (json.dumps("A"),))
            db.execute("UPDATE evidence SET value='altered'")
        self.assertFalse(audit(self.path)["ok"])
        with self.assertRaisesRegex(ValueError,"Inconsistent extraction receipt"):
            self.apply(item)

    def test_receipt_survives_later_closed_interval(self):
        self.trusted("old","policy","A")
        migrate(self.path)
        item=self.item(self.page()["items"][0],[claim("A",effective_from=A)])
        self.apply(item)
        supersede(self.path,"project","policy","next",expected_seq=1,value="B",
                  reviewer="operator",reference="fixture",claim_update=claim("B",effective_from=B))
        self.assertTrue(audit(self.path)["ok"])
        self.assertEqual(self.apply(item)["unchanged"],[1])
