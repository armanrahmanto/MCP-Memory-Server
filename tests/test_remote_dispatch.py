import json
import tempfile
import unittest
from pathlib import Path
from extensions.auth import AgentAuth
from extensions.remote_dispatch import RemoteDispatch
from extensions.knowledge import CodingKnowledge

class RemoteDispatchTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        self.auth=AgentAuth(root/"auth.sqlite3")
        self.path=root/"memory.sqlite3"
        self.remote=RemoteDispatch(self.path,self.auth)
        self.worker=self.auth.issue("worker","origin")
        self.admin=self.auth.issue("admin","origin","supervisor")
        self.other=self.auth.issue("other","peer")
        k=CodingKnowledge(self.path)
        k.configure("origin","mq4","forex")
        k.configure("peer","mq4","forex")
        k.publish_reviewed("project/origin","bounds","regression","synthetic bounds check","fixture")

    def test_scoped_retrieval_and_tool_allowlist(self):
        def recall(token):
            return json.loads(self.remote.call(token,"knowledge_recall",{"query":"bounds"}))["items"]
        self.assertEqual(len(recall(self.worker)),1)
        self.assertEqual(recall(self.other),[])
        self.assertEqual(len(self.remote.list_tools(self.worker)),8)
        self.assertEqual(len(self.remote.list_tools(self.admin)),10)
        with self.assertRaises(PermissionError):
            self.remote.call(self.worker,"task_enqueue",{"task":"one","payload":"fixture"})
        with self.assertRaises(PermissionError):
            self.remote.call(self.admin,"_supervisor",{})
        for key in ("project","agent","role","verified"):
            with self.assertRaises(TypeError):
                self.remote.call(self.worker,"knowledge_recall",{"query":"bounds",key:"peer"})

    def test_task_isolation_and_revocation(self):
        self.remote.call(self.admin,"task_enqueue",{"task":"one","payload":"fixture"})
        self.assertIsNone(self.remote.call(self.other,"task_claim",{}))
        claim=self.remote.call(self.worker,"task_claim",{})
        self.assertEqual(claim["task"],"one")
        self.auth.revoke(self.worker.split(".")[0])
        with self.assertRaises(PermissionError):
            self.remote.call(self.worker,"task_complete",{"task":"one","fence":claim["fence"],"result":"done"})
        with self.assertRaises(PermissionError):
            self.remote.list_tools(self.worker)
        with self.assertRaises(PermissionError):
            self.remote.call("invalid","memory_bootstrap",{})
