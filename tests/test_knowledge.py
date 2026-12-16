import json
import tempfile
import unittest
from pathlib import Path
from extensions.knowledge import CodingKnowledge

class KnowledgeTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.k=CodingKnowledge(Path(tmp.name)/"knowledge.sqlite3")
        for p,l,d in (("ea","mq4","forex"),("ea2","mq4","forex"),("bot","python","crypto"),("office","rust","administration")):
            self.k.configure(p,l,d)
    def add(self,scope,claim,summary):
        return self.k.publish_reviewed(scope,claim,"regression",summary,"synthetic-evidence")
    def test_inheritance(self):
        for scope,claim in (("global","global-rule"),("language/mq4","mq4-rule"),("domain/forex","forex-rule"),("combined/mq4/forex","combined-rule"),("project/ea","private-rule"),("language/python","python-rule"),("project/bot","bot-rule")):
            self.add(scope,claim,"synthetic guard")
        def claims(project):
            return {x["claim"] for x in json.loads(self.k.recall(project,"guard"))["items"]}
        self.assertEqual(claims("ea"),{"global-rule","mq4-rule","forex-rule","combined-rule","private-rule"})
        self.assertEqual(claims("ea2"),{"global-rule","mq4-rule","forex-rule","combined-rule"})
        self.assertEqual(claims("bot"),{"global-rule","python-rule","bot-rule"})
        self.assertEqual(claims("office"),{"global-rule"})
        with self.assertRaises(PermissionError):
            self.k.recall("unknown","guard")
    def test_replay_conflict_revoke_budget(self):
        self.assertTrue(self.add("global","guard","synthetic guard"))
        self.assertFalse(self.add("global","guard","synthetic guard"))
        with self.assertRaises(ValueError):
            self.add("global","guard","different")
        self.add("language/mq4","guard","synthetic guard")
        self.assertEqual(len(json.loads(self.k.recall("ea","guard"))["items"]),1)
        self.add("project/ea","long","guard "+ "x"*1500)
        raw=self.k.recall("ea","guard",max_bytes=512)
        self.assertLessEqual(len(raw.encode()),512)
        self.assertTrue(json.loads(raw)["truncated"])
        self.assertTrue(self.k.revoke("global","guard"))
        self.assertTrue(self.k.revoke("language/mq4","guard"))
        self.assertEqual(json.loads(self.k.recall("ea2","guard"))["items"],[])
    def test_query_is_data(self):
        self.add("global","safe","synthetic guard")
        self.assertEqual(json.loads(self.k.recall("ea",'"guard" OR *'))["items"][0]["claim"],"safe")
        with self.assertRaises(ValueError):
            self.k.configure("bad/project","mq4","forex")
