import hashlib
import hmac
import json
import secrets
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from extensions.knowledge import CodingKnowledge
from extensions.verification import EvidenceVerifier,canonical
from extensions.learning_pipeline import LearningPipeline

class PipelineTests(unittest.TestCase):
    def test_recover_after_catalogue_commit(self):
        with tempfile.TemporaryDirectory() as tmp:
            k=CodingKnowledge(Path(tmp)/"memory.sqlite3")
            k.configure("origin","mq4","forex")
            k.configure("peer","mq4","forex")
            key=secrets.token_bytes(32)
            p=LearningPipeline(k,EvidenceVerifier(key,["origin"]))
            before=dict(project="origin",claim_key="bounds",test_id="array-test",
                        revision="a"*40,suite_digest="b"*64,artifact_digest="c"*64,outcome="fail")
            after=dict(before,revision="d"*40,artifact_digest="e"*64,outcome="pass")
            sign=lambda r:hmac.new(key,canonical(r),hashlib.sha256).hexdigest()
            def ingest():
                return p.ingest(before,sign(before),after,sign(after),
                                summary="Check synthetic array bounds",reviewer="reviewer")
            with patch.object(p.ledger,"append",side_effect=RuntimeError("synthetic interruption")):
                with self.assertRaises(RuntimeError):
                    ingest()
            result=ingest()
            self.assertFalse(result["created"])
            self.assertEqual(result["fold"]["processed"],1)
            self.assertEqual(ingest()["fold"]["processed"],0)
            self.assertEqual(len(json.loads(k.recall("origin","bounds"))["items"]),1)
            self.assertEqual(json.loads(k.recall("peer","bounds"))["items"],[])
            self.assertEqual(p.fold.get("origin","promotion:"+result["proof"])["status"],"unverified")
            k.revoke("project/origin","bounds")
            self.assertEqual(json.loads(k.recall("origin","bounds"))["items"],[])
            with self.assertRaises(ValueError):
                ingest()
