import copy
import unittest
from extensions.github_evidence import GitHubEvidence

SHA="a"*40
BASE="/repos/example/synthetic"
class Reader:
    def __init__(self):
        self.data={BASE:dict(id=7,full_name="example/synthetic",default_branch="main"),
            BASE+"/commits/"+SHA:dict(sha=SHA),
            BASE+"/pulls/2":dict(number=2,merged=True,merge_commit_sha=SHA,base=dict(repo=dict(id=7),ref="main")),
            BASE+"/actions/runs/3":dict(id=3,head_sha=SHA,repository=dict(id=7),head_repository=dict(id=7),workflow_id=4,event="push",head_branch="main",status="completed",conclusion="success")}
    def get(self,path):
        return copy.deepcopy(self.data[path])

class GitHubEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.reader=Reader()
        self.v=GitHubEvidence(self.reader,{"synthetic":dict(repository="example/synthetic",repository_id=7,workflow_ids=[4])})
    def verify(self):
        return self.v.verify("synthetic",SHA,2,3)
    def test_valid(self):
        self.assertEqual(self.verify()["trust"],"metadata_only")
    def test_wrong_project_and_revision(self):
        with self.assertRaises(PermissionError):
            self.v.verify("other",SHA,2,3)
        with self.assertRaises(ValueError):
            self.v.verify("synthetic","main",2,3)
    def test_reject_wrong_ci(self):
        run=self.reader.data[BASE+"/actions/runs/3"]
        for field,value in (("head_sha","b"*40),("workflow_id",5),("event","pull_request"),("head_branch","other"),("status","in_progress"),("conclusion","failure"),("head_repository",dict(id=8))):
            old=run[field]
            run[field]=value
            with self.assertRaises(ValueError):
                self.verify()
            run[field]=old
    def test_reject_wrong_pr_or_repo(self):
        pr=self.reader.data[BASE+"/pulls/2"]
        pr["merged"]=False
        with self.assertRaises(ValueError):
            self.verify()
        pr["merged"]=True
        self.reader.data[BASE]["id"]=8
        with self.assertRaises(PermissionError):
            self.verify()
