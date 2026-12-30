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
        with self.assertRaises(PermissionError):
            self.remote.call(self.worker,"knowledge_recall",{"query":"bounds","project":"peer"})
        for key in ("agent","role","verified"):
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

    def test_temporal_query_isolation(self):
        from extensions.evidence import EvidenceLedger
        from extensions.memory_validity import migrate
        ledger=EvidenceLedger(self.path)
        migrate(self.path)
        ledger.append("origin","fact","policy","private narrative","operator",verified=True,
                      claims=[dict(subject="server",predicate="merge_policy",object="reviewed",
                                   polarity=True,effective_from="2026-01-01T00:00:00Z")])
        args={"claim_key":"policy","effective_as_of":"2026-02-01T00:00:00Z"}
        result=json.loads(self.remote.call(self.worker,"memory_bootstrap",args))
        self.assertEqual(result["claims"][0]["temporal"][0]["object"],"reviewed")
        self.assertEqual(json.loads(self.remote.call(self.other,"memory_bootstrap",args))["claims"],[])
        with self.assertRaises(PermissionError):
            self.remote.call(self.other,"memory_bootstrap",dict(args,project="origin"))
        history=dict(claim_key="policy",history_before=0,history_query="reviewed")
        found=json.loads(self.remote.call(self.worker,"memory_bootstrap",history))
        self.assertEqual(found["items"][0]["temporal"][0]["object"],"reviewed")
        self.assertEqual(json.loads(self.remote.call(self.other,"memory_bootstrap",history))["items"],[])
        with self.assertRaises(PermissionError):
            self.remote.call(self.other,"memory_bootstrap",dict(history,project="origin"))
        discovery=dict(claim_query="POL",claim_before=0)
        self.assertEqual([x["key"] for x in json.loads(self.remote.call(
            self.worker,"memory_bootstrap",discovery))["items"]],["policy"])
        self.assertEqual(json.loads(self.remote.call(
            self.other,"memory_bootstrap",discovery))["items"],[])
