import json
import tempfile
import unittest
from pathlib import Path
from extensions.knowledge import CodingKnowledge
from extensions.knowledge_versions import KnowledgeVersions
from extensions.agentmem_index import AgentmemIndex

class FakeStore:
    def __init__(self):
        self.rows=[]
    def remember(self,text,*,tier,source,namespace):
        self.rows.append(dict(text=text,source=source,namespace=namespace))
    def recall(self,query,*,namespace,limit):
        return [r for r in self.rows if r["namespace"]==namespace and query in r["text"]][:limit]

class IndexVersionTests(unittest.TestCase):
    def test_stale_index_is_fail_closed_and_resync(self):
        with tempfile.TemporaryDirectory() as tmp:
            k=CodingKnowledge(Path(tmp)/"memory.sqlite3")
            k.configure("synthetic","python","example")
            k.publish_reviewed("project/synthetic","guard","architecture","obsolete token","one")
            store=FakeStore()
            idx=AgentmemIndex(k,store)
            idx.sync_batch()
            self.assertEqual(len(json.loads(idx.recall("synthetic","obsolete"))["items"]),1)
            KnowledgeVersions(k).supersede("synthetic","guard","next",expected_reference="one",category="architecture",summary="current token",reference="two",reviewer="operator")
            self.assertEqual(json.loads(idx.recall("synthetic","obsolete"))["items"],[])
            idx.sync_batch(after_id=0)
            self.assertEqual(json.loads(idx.recall("synthetic","current"))["items"][0]["reference"],"two")
            k.revoke("project/synthetic","guard")
            self.assertEqual(json.loads(idx.recall("synthetic","current"))["items"],[])
