import json
import tempfile
import unittest
from pathlib import Path
from contextlib import closing
from extensions.gateway import Gateway, Principal


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.g=Gateway(Path(tmp.name)/"synthetic.sqlite3",Principal("worker","synthetic","worker"))

    def add(self,key,event=None,verified=True,project="synthetic",value="fixture"):
        self.g.ledger.append(project,event or key,key,value,"operator" if verified else "agent:worker",
                             verified=verified)

    def search(self,**kw):
        return json.loads(self.g.bootstrap(**(dict(claim_query="target")|kw)))

    def test_older_keys_empty_page_and_scope(self):
        self.add("target.old")
        for i in range(35):
            self.add("unrelated."+str(i))
        self.add("target.pending",verified=False)
        self.add("target.peer",project="peer")
        first=self.search(claim_query="TARGET")
        self.assertEqual(first["items"],[])
        self.assertEqual(first["examined"],32)
        self.assertIsNotNone(first["next_before"])
        second=self.search(claim_before=first["next_before"])
        self.assertEqual(second["items"],[dict(key="target.old",seq=1)])
        self.assertIsNone(second["next_before"])
        self.assertEqual(json.loads(self.g.bootstrap(claim_key="target.old",history_before=0))["items"][0]["seq"],1)
        self.assertEqual(json.loads(self.g.bootstrap(claim_key="target.old"))["claims"][0]["value"],"fixture")

    def test_conflicts_and_recent_first(self):
        self.add("target.old")
        self.add("target.conflict")
        self.add("target.conflict",event="second",value="another")
        self.add("target.recent")
        self.add("target.old",event="pending",verified=False)
        first=self.search(max_claims=1)
        self.assertEqual(first["items"],[dict(key="target.recent",seq=4)])
        second=self.search(claim_before=first["next_before"])
        self.assertEqual(second["items"],[dict(key="target.conflict",seq=3),dict(key="target.old",seq=1)])
        self.assertIsNone(second["next_before"])
        self.assertEqual(json.loads(self.g.bootstrap(claim_key="target.conflict"))["claims"][0]["status"],"conflict")

    def test_budget_and_omission(self):
        self.add("target.old")
        self.add("target."+"文"*1000)
        self.add("target.new")
        first=self.search(max_bytes=1024)
        self.assertEqual(first["items"],[dict(key="target.new",seq=3)])
        second=self.search(max_bytes=1024,claim_before=first["next_before"])
        self.assertTrue(second["truncated"])
        self.assertEqual(second["items"],[dict(seq=2,content_omitted=True),dict(key="target.old",seq=1)])
        self.assertIsNone(second["next_before"])
        self.assertLessEqual(len(json.dumps(second,ensure_ascii=True,separators=(",",":")).encode()),1024)
        self.assertEqual(len(self.search(claim_before=first["next_before"])["items"][0]["key"]),1007)

    def test_limits_stale_and_index(self):
        for i in range(40):
            self.add("target."+str(i))
        stale=json.loads(self.g.context.build("synthetic",claim_query="target"))
        self.assertTrue(stale["stale"])
        self.assertEqual(stale["items"],[])
        first=self.search()
        self.assertEqual(len(first["items"]),16)
        self.assertEqual(first["examined"],16)
        self.assertNotIn("mode",json.loads(self.g.bootstrap()))
        with closing(self.g.ledger._connect()) as db:
            plan=db.execute("EXPLAIN QUERY PLAN SELECT claim_key,last_seq FROM fold_claim "
                "WHERE project=? AND status=? AND last_seq<? ORDER BY last_seq DESC,claim_key LIMIT ?",
                ("synthetic","verified",100,33)).fetchall()
            self.assertIn("fold_context",str(plan))
            self.assertNotIn("TEMP B-TREE",str(plan))
        for options in (dict(claim_query=" "),dict(claim_query="x"*257),dict(claim_query=None,claim_before=1),
            dict(claim_before=True),dict(claim_before=-1),dict(claim_before=2**63),
            dict(claim_key="target"),dict(history_before=0),dict(history_query="test"),
            dict(effective_as_of="2026-01-01T00:00:00Z")):
            with self.assertRaises(ValueError):
                self.search(**options)
