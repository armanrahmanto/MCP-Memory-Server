import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from extensions.auth import AgentAuth
from extensions.knowledge import CodingKnowledge
from extensions.remote_dispatch import RemoteDispatch


class MultiProjectTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        self.path=root/"memory.sqlite3"
        self.auth=AgentAuth(root/"auth.sqlite3")
        self.remote=RemoteDispatch(self.path,self.auth)
        self.token=self.auth.issue("agent","alpha","supervisor")
        self.cid=self.token.split(".")[0]
        for project in ("alpha","beta","gamma"):
            k=CodingKnowledge(self.path)
            k.configure(project,"python","synthetic")
            k.publish_reviewed("project/"+project,"guard","regression",project+" guard","fixture")

    def call(self,tool,project=None,**args):
        if project is not None:
            args["project"]=project
        return self.remote.call(self.token,tool,args)

    def test_legacy_and_explicit_mode(self):
        self.assertEqual(len(self.remote.list_tools(self.token)),10)
        self.assertEqual(json.loads(self.call("memory_bootstrap"))["project"],"alpha")
        self.assertEqual(json.loads(self.call("memory_bootstrap","alpha"))["project"],"alpha")
        with self.assertRaises(PermissionError):
            self.call("memory_bootstrap","beta")
        self.assertTrue(self.auth.grant_project(self.cid,"beta"))
        self.assertFalse(self.auth.grant_project(self.cid,"beta"))
        self.assertEqual(self.call("scope_info"),{"projects":["alpha","beta"],"project_required":True})
        for project in (None,"gamma",""):
            with self.assertRaises(PermissionError):
                self.call("memory_observe",project,event_id="denied",claim_key="guard",value="fixture")
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM evidence").fetchone()[0],0)
        self.assertTrue(self.auth.revoke_project(self.cid,"beta"))
        with self.assertRaises(PermissionError):
            self.call("memory_bootstrap","beta")
        with self.assertRaises(PermissionError):
            self.call("memory_bootstrap")
        self.assertEqual(self.call("scope_info")["projects"],["alpha"])
        with closing(self.auth.connect()) as db:
            self.assertEqual(db.execute("SELECT project,action FROM credential_project_audit ORDER BY id").fetchall(),
                             [("beta","grant"),("beta","revoke")])

    def test_parallel_scoped_reads_and_writes(self):
        self.auth.grant_project(self.cid,"beta")
        def read_write(n):
            project=("alpha","beta")[n%2]
            result=json.loads(self.call("knowledge_recall",project,query="guard"))
            self.assertEqual([item["scope"] for item in result["items"]],["project/"+project])
            return self.call("memory_observe",project,event_id=str(n//2),claim_key="same",value=project)
        with ThreadPoolExecutor(max_workers=4) as executor:
            self.assertTrue(all(executor.map(read_write,range(20))))
        with closing(sqlite3.connect(self.path)) as db:
            rows=db.execute("SELECT project,value,count(*) FROM evidence GROUP BY project,value ORDER BY project").fetchall()
        self.assertEqual(rows,[("alpha","alpha",10),("beta","beta",10)])

    def test_same_task_and_fence(self):
        self.auth.grant_project(self.cid,"beta")
        claims={}
        for project in ("alpha","beta"):
            self.call("task_enqueue",project,task="same",payload="fixture")
            claims[project]=self.call("task_claim",project)
            self.call("checkpoint_save",project,task="same",fence=claims[project]["fence"],event="1",state=project)
        self.assertEqual(claims["alpha"]["fence"],claims["beta"]["fence"])
        self.assertEqual(self.call("checkpoint_load","alpha",task="same",fence=claims["alpha"]["fence"])["state"],"alpha")
        self.assertEqual(self.call("checkpoint_load","beta",task="same",fence=claims["beta"]["fence"])["state"],"beta")
        self.auth.revoke_project(self.cid,"beta")
        with self.assertRaises(PermissionError):
            self.call("task_complete","beta",task="same",fence=claims["beta"]["fence"],result="done")
        self.assertTrue(self.call("task_complete","alpha",task="same",fence=claims["alpha"]["fence"],result="done"))

    def test_guardian_fixed_and_credential_revocation(self):
        guardian=self.auth.issue("guardian","alpha","guardian")
        with self.assertRaises(PermissionError):
            self.auth.grant_project(guardian.split(".")[0],"beta")
        self.auth.grant_project(self.cid,"beta")
        self.call("memory_bootstrap","beta")
        self.auth.revoke(self.cid)
        for project in ("alpha","beta"):
            with self.assertRaises(PermissionError):
                self.call("memory_bootstrap",project)
