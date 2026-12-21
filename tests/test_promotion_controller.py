import hashlib
import hmac
import io
import json
import secrets
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from extensions.knowledge import CodingKnowledge
from extensions.learning_pipeline import LearningPipeline
from extensions.verification import EvidenceVerifier,canonical
from extensions.promotion_controller import PromotionController

class PromotionControllerTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.catalog=CodingKnowledge(Path(tmp.name)/"memory.sqlite3")
        self.catalog.configure("synthetic","python","example")
        self.key=secrets.token_bytes(32)
        self.pipeline=LearningPipeline(self.catalog,EvidenceVerifier(self.key,["synthetic"]))
        self.workflow=Mock()
        self.controller=PromotionController(self.workflow,self.pipeline)
        self.old=b"synthetic failure"
        self.new=b"synthetic archive"
        self.suite=b"synthetic suite"
        sha=lambda b:hashlib.sha256(b).hexdigest()
        self.before=dict(project="synthetic",claim_key="bounds",test_id="unit",
            revision="a"*40,suite_digest=sha(self.suite),artifact_digest=sha(self.old),outcome="fail")
        self.after=dict(self.before,revision="b"*40,artifact_digest=sha(self.new),outcome="pass")
        self.workflow.verify.return_value=dict(trust="workflow_metadata_and_archive",
            project="synthetic",revision=self.after["revision"],pr=2,run=3,
            attempt=1,artifact=5,artifact_sha256=sha(self.new))
    def sign(self,r):
        return hmac.new(self.key,canonical(r),hashlib.sha256).hexdigest()
    def promote(self,**overrides):
        args=dict(before_artifact=io.BytesIO(self.old),after_archive=io.BytesIO(self.new),
            test_suite=io.BytesIO(self.suite),pr=2,run=3,attempt=1,artifact_id=5,
            summary="Reviewed synthetic bounds",reviewer="operator",reviewed=True)
        args.update(overrides)
        return self.controller.promote(self.before,self.sign(self.before),self.after,self.sign(self.after),**args)
    def recall(self):
        return json.loads(self.catalog.recall("synthetic","bounds"))["items"]
    def test_valid_and_replay(self):
        self.assertTrue(self.promote()["created"])
        self.assertFalse(self.promote()["created"])
        self.assertEqual(len(self.recall()),1)
    def test_no_publication_on_failure(self):
        with self.assertRaises(PermissionError):
            self.promote(reviewed=False)
        self.workflow.verify.assert_not_called()
        for key,value in (("artifact_sha256","0"*64),("revision","c"*40),("artifact",6),("trust","metadata_only")):
            prior=self.workflow.verify.return_value[key]
            self.workflow.verify.return_value[key]=value
            with self.assertRaises(ValueError):
                self.promote()
            self.workflow.verify.return_value[key]=prior
        for key in ("before_artifact","after_archive","test_suite"):
            with self.assertRaises(ValueError):
                self.promote(**{key:io.BytesIO(b"tampered")})
        self.assertEqual(self.recall(),[])
    def test_github_failure(self):
        self.workflow.verify.side_effect=ValueError("CI rejected")
        with self.assertRaises(ValueError):
            self.promote()
        self.assertEqual(self.recall(),[])
