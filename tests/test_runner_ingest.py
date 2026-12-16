import hashlib
import hmac
import io
import secrets
import unittest
from unittest.mock import Mock,patch
from extensions.verification import EvidenceVerifier,canonical
from extensions.runner_ingest import RunnerIngest,artifact_digest

class RunnerIngestTests(unittest.TestCase):
    def setUp(self):
        self.key=secrets.token_bytes(32)
        self.pipeline=Mock()
        self.pipeline.promotion.verifier=EvidenceVerifier(self.key,["synthetic"])
        self.runner=RunnerIngest(self.pipeline)
        self.old=b"synthetic failure"
        self.new=b"synthetic success"
        self.suite=b"synthetic regression test"
        sha=lambda data:hashlib.sha256(data).hexdigest()
        self.before=dict(project="synthetic",claim_key="bounds",test_id="array",
                         revision="a"*40,suite_digest=sha(self.suite),
                         artifact_digest=sha(self.old),outcome="fail")
        self.after=dict(self.before,revision="b"*40,artifact_digest=sha(self.new),outcome="pass")

    def sign(self,report):
        return hmac.new(self.key,canonical(report),hashlib.sha256).hexdigest()

    def ingest(self,old=None,new=None,suite=None):
        return self.runner.ingest(self.before,self.sign(self.before),self.after,self.sign(self.after),
            before_artifact=io.BytesIO(self.old if old is None else old),
            after_artifact=io.BytesIO(self.new if new is None else new),
            test_suite=io.BytesIO(self.suite if suite is None else suite),
            summary="Check synthetic bounds",reviewer="reviewer")

    def test_valid_artifacts(self):
        self.ingest()
        self.pipeline.ingest.assert_called_once()

    def test_tampered_artifacts(self):
        for kwargs in ({"old":b"tampered"},{"new":b"tampered"},{"suite":b"tampered"}):
            with self.assertRaises(ValueError):
                self.ingest(**kwargs)
        self.pipeline.ingest.assert_not_called()

    def test_artifact_limits(self):
        with self.assertRaises(ValueError):
            artifact_digest(io.BytesIO())
        with self.assertRaises(ValueError):
            artifact_digest(io.StringIO("text"))
        with patch("extensions.runner_ingest.MAX_ARTIFACT_BYTES",4):
            with self.assertRaises(ValueError):
                artifact_digest(io.BytesIO(b"12345"))
