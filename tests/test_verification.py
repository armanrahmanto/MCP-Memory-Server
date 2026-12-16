import hashlib
import hmac
import secrets
import unittest
from extensions.verification import EvidenceVerifier,canonical

class VerificationTests(unittest.TestCase):
    def setUp(self):
        self.key=secrets.token_bytes(32)
        self.v=EvidenceVerifier(self.key,["synthetic"])
        self.before=dict(project="synthetic",claim_key="bounds",test_id="array-test",revision="a"*40,
                         suite_digest="b"*64,artifact_digest="c"*64,outcome="fail")
        self.after=dict(self.before,revision="d"*40,artifact_digest="e"*64,outcome="pass")

    def sign(self,report):
        return hmac.new(self.key,canonical(report),hashlib.sha256).hexdigest()

    def verify(self):
        return self.v.verify_pair(self.before,self.sign(self.before),self.after,self.sign(self.after))

    def test_valid_pair_and_replay(self):
        self.assertEqual(len(self.verify()),64)
        self.assertEqual(self.verify(),self.verify())

    def test_tampering(self):
        signature=self.sign(self.after)
        self.after["claim_key"]="changed"
        with self.assertRaises(PermissionError):
            self.v.authenticate(self.after,signature)

    def test_unauthorized_project(self):
        self.before["project"]="other"
        with self.assertRaises(PermissionError):
            self.verify()

    def test_mismatched_suite(self):
        self.after["suite_digest"]="f"*64
        with self.assertRaises(ValueError):
            self.verify()

    def test_same_revision_and_wrong_outcome(self):
        self.after["revision"]=self.before["revision"]
        with self.assertRaises(ValueError):
            self.verify()
        self.after["revision"]="d"*40
        self.after["outcome"]="fail"
        with self.assertRaises(ValueError):
            self.verify()

    def test_same_artifact(self):
        self.after["artifact_digest"]=self.before["artifact_digest"]
        with self.assertRaises(ValueError):
            self.verify()
