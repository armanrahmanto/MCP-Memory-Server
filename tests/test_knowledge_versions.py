import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from extensions.knowledge import CodingKnowledge
from extensions.knowledge_versions import KnowledgeVersions

class KnowledgeVersionTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.k=CodingKnowledge(Path(tmp.name)/"memory.sqlite3")
        self.k.configure("synthetic","python","example")
        self.k.configure("other","python","example")
        self.k.publish_reviewed("project/synthetic","design","architecture","obsolete token","ref-one")
        self.v=KnowledgeVersions(self.k)

    def replace(self,event="revision",**kwargs):
        args=dict(expected_reference="ref-one",category="architecture",summary="current design",reference="ref-two",reviewer="operator")
        args.update(kwargs)
        return self.v.supersede("synthetic","design",event,**args)

    def test_recall_history_and_replay(self):
        self.assertTrue(self.replace())
        self.assertFalse(self.replace())
        self.assertEqual(json.loads(self.k.recall("synthetic","obsolete"))["items"],[])
        self.assertEqual(json.loads(self.k.recall("synthetic","current"))["items"][0]["reference"],"ref-two")
        self.assertEqual(json.loads(self.k.recall("other","current"))["items"],[])
        self.assertEqual(self.v.history("synthetic","design")[0]["old_summary"],"obsolete token")
        self.assertEqual(self.v.history("other","design"),[])
        with self.assertRaises(ValueError):
            self.replace(summary="different")
        with self.assertRaises(ValueError):
            self.replace(event="stale",reference="ref-three")

    def test_concurrent_and_revoke(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            results=list(pool.map(lambda _:self.replace(),range(8)))
        self.assertEqual(sum(results),1)
        self.assertTrue(self.k.revoke("project/synthetic","design"))
        with self.assertRaises(ValueError):
            self.replace(event="new",expected_reference="ref-two",reference="ref-three")
        self.assertEqual(json.loads(self.k.recall("synthetic","current"))["items"],[])

    def test_no_reference_reuse(self):
        self.replace()
        with self.assertRaises(ValueError):
            self.replace(event="again",expected_reference="ref-two",reference="ref-one")
