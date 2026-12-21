import base64
import hashlib
import io
import unittest
from extensions.github_evidence import GitHubEvidence
from extensions.workflow_evidence import WorkflowEvidence
from test_github_evidence import Reader,BASE,SHA

class WorkflowEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.r=Reader()
        self.raw=b"synthetic archive"
        wf=b"synthetic workflow"
        a,b,c,d=[x*40 for x in "bcde"]
        run=BASE+"/actions/runs/3"
        self.r.data[run]["run_attempt"]=1
        self.r.data.update({
            BASE+"/actions/workflows/4":dict(id=4,path=".github/workflows/test.yml"),
            BASE+"/git/commits/"+SHA:dict(sha=SHA,tree=dict(sha=a)),
            BASE+"/git/trees/"+a:dict(sha=a,tree=[dict(path=".github",sha=b,mode="040000")]),
            BASE+"/git/trees/"+b:dict(sha=b,tree=[dict(path="workflows",sha=c,mode="040000")]),
            BASE+"/git/trees/"+c:dict(sha=c,tree=[dict(path="test.yml",sha=d,mode="100644")]),
            BASE+"/git/blobs/"+d:dict(sha=d,encoding="base64",content=base64.b64encode(wf).decode()),
            run+"/attempts/1":dict(id=3,run_attempt=1,head_sha=SHA,workflow_id=4,status="completed",conclusion="success"),
            run+"/attempts/1/jobs":dict(total_count=1,jobs=[dict(name="tests",run_id=3,run_attempt=1,head_sha=SHA,status="completed",conclusion="success",steps=[dict(name="unit",status="completed",conclusion="success")])]),
            BASE+"/actions/artifacts/5":dict(id=5,expired=False,name="report",workflow_run=dict(id=3,head_sha=SHA,repository_id=7),digest="sha256:"+hashlib.sha256(self.raw).hexdigest())
        })
        meta=GitHubEvidence(self.r,{"synthetic":dict(repository="example/synthetic",repository_id=7,workflow_ids=[4])})
        self.v=WorkflowEvidence(meta,{("synthetic",4):dict(path=".github/workflows/test.yml",sha256=hashlib.sha256(wf).hexdigest(),jobs={"tests":["unit"]},artifact_name="report")})
    def verify(self,raw=None):
        return self.v.verify("synthetic",SHA,2,3,1,5,io.BytesIO(self.raw if raw is None else raw))
    def test_valid_and_tampered_archive(self):
        self.assertEqual(self.verify()["artifact"],5)
        with self.assertRaises(ValueError):
            self.verify(b"tampered")
    def test_required_step_and_pagination(self):
        jobs=self.r.data[BASE+"/actions/runs/3/attempts/1/jobs"]
        jobs["jobs"][0]["steps"][0]["conclusion"]="skipped"
        with self.assertRaises(ValueError):
            self.verify()
        jobs["jobs"][0]["steps"][0]["conclusion"]="success"
        jobs["total_count"]=2
        with self.assertRaises(ValueError):
            self.verify()
    def test_rerun_and_workflow_change(self):
        self.r.data[BASE+"/actions/runs/3"]["run_attempt"]=2
        with self.assertRaises(ValueError):
            self.verify()
        self.r.data[BASE+"/actions/runs/3"]["run_attempt"]=1
        self.r.data[BASE+"/git/blobs/"+"e"*40]["content"]=base64.b64encode(b"changed").decode()
        with self.assertRaises(ValueError):
            self.verify()
