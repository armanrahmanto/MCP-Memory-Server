import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from extensions.knowledge import CodingKnowledge
from extensions.agentmem_index import AgentmemIndex
from extensions.knowledge_versions import KnowledgeVersions

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"workspace"))

@unittest.skipUnless(importlib.util.find_spec("agentmem"),"Pinned upstream not fetched")
class AgentmemIndexTests(unittest.TestCase):
    def test_sync_replay_scope_revocation(self):
        with tempfile.TemporaryDirectory() as tmp:
            k=CodingKnowledge(Path(tmp)/"catalogue.sqlite3")
            k.configure("ea","mq4","forex")
            for scope,key in (("global","global"),("language/mq4","language"),("project/ea","private"),("project/other","outsider"),("language/python","python")):
                k.publish_reviewed(scope,key,"regression","synthetic bounds guard","fixture")
            index=AgentmemIndex.open(k,Path(tmp)/"index.sqlite3")
            try:
                first=index.sync_batch(limit=2)
                self.assertEqual(first["processed"],2)
                self.assertEqual(index.sync_batch(limit=2),first)
                self.assertEqual(index.sync_batch(first["cursor"])["processed"],3)
                def keys():
                    raw=index.recall("ea","bounds guard",language="mq4")
                    self.assertLessEqual(len(raw.encode()),6000)
                    return {x["claim"] for x in json.loads(raw)["items"]}
                self.assertEqual(keys(),{"global","language","private"})
                k.revoke("project/ea","private")
                self.assertEqual(keys(),{"global","language"})
                with self.assertRaises(PermissionError):
                    index.recall("ea","guard",language="python")
                with self.assertRaises(PermissionError):
                    index.recall("other","guard")
            finally:
                index.close()

    def test_supersede_real_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            k=CodingKnowledge(Path(tmp)/"catalogue.sqlite3")
            k.configure("synthetic","python","example")
            k.publish_reviewed("project/synthetic","guard","architecture","obsoleteword","one")
            index=AgentmemIndex.open(k,Path(tmp)/"index.sqlite3")
            try:
                index.sync_batch()
                self.assertEqual(len(json.loads(index.recall("synthetic","obsoleteword"))["items"]),1)
                KnowledgeVersions(k).supersede("synthetic","guard","next",
                    expected_reference="one",category="architecture",summary="currentword",
                    reference="two",reviewer="operator")
                self.assertEqual(json.loads(index.recall("synthetic","obsoleteword"))["items"],[])
                index.sync_batch(after_id=0)
                self.assertEqual(json.loads(index.recall("synthetic","currentword"))["items"][0]["reference"],"two")
                k.revoke("project/synthetic","guard")
                self.assertEqual(json.loads(index.recall("synthetic","currentword"))["items"],[])
            finally:
                index.close()
