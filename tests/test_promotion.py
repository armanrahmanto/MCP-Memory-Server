import hashlib
import hmac
import json
import secrets
import tempfile
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from extensions.knowledge import CodingKnowledge
from extensions.verification import EvidenceVerifier,canonical
from extensions.promotion import KnowledgePromotion

class PromotionTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.k=CodingKnowledge(Path(tmp.name)/"catalogue.sqlite3")
        self.k.configure("origin","mq4","forex")
        self.k.configure("peer","mq4","forex")
        self.k.configure("other","python","office")
        self.key=secrets.token_bytes(32)
        self.p=KnowledgePromotion(self.k,EvidenceVerifier(self.key,["origin"]))
        self.before=dict(project="origin",claim_key="bounds",test_id="array-test",
                         revision="a"*40,suite_digest="b"*64,artifact_digest="c"*64,outcome="fail")
        self.after=dict(self.before,revision="d"*40,artifact_digest="e"*64,outcome="pass")

    def sign(self,report):
        return hmac.new(self.key,canonical(report),hashlib.sha256).hexdigest()

    def promote(self,**kwargs):
        return self.p.promote(self.before,self.sign(self.before),self.after,self.sign(self.after),
                              summary="Check synthetic array bounds",reviewer="reviewer",**kwargs)

    def claims(self,project):
        return json.loads(self.k.recall(project,"bounds"))["items"]

    def test_private_default_and_replay(self):
        self.assertTrue(self.promote()["created"])
        self.assertFalse(self.promote()["created"])
        self.assertEqual(len(self.claims("origin")),1)
        self.assertEqual(self.claims("peer"),[])
        self.assertEqual(self.claims("other"),[])

    def test_reviewed_shared_scope(self):
        with self.assertRaises(PermissionError):
            self.promote(kind="language",language="mq4")
        with self.assertRaises(PermissionError):
            self.promote(kind="language",language="python",shared_review=True)
        self.assertEqual(self.claims("origin"),[])
        self.promote(kind="language",language="mq4",shared_review=True)
        self.assertEqual(len(self.claims("peer")),1)
        self.assertEqual(self.claims("other"),[])

    def test_revocation(self):
        self.promote()
        self.k.revoke("project/origin","bounds")
        self.assertEqual(self.claims("origin"),[])
        with self.assertRaises(ValueError):
            self.promote()

    def test_concurrent_replay(self):
        with ThreadPoolExecutor(max_workers=6) as pool:
            results=list(pool.map(lambda _: self.promote(),range(18)))
        self.assertEqual(sum(x["created"] for x in results),1)
        self.assertEqual(len(self.claims("origin")),1)

    def test_invalid_signature_no_publication(self):
        with self.assertRaises(PermissionError):
            self.p.promote(self.before,"0"*64,self.after,self.sign(self.after),
                           summary="synthetic bounds",reviewer="reviewer")
        self.assertEqual(self.claims("origin"),[])
