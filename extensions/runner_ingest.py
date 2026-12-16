"""Trusted runner ingestion boundary.

Only a trusted controller may supply reviewed summaries and artifact streams.
Never execute submitted code in the signer/verifier process.
"""
import hashlib
import hmac
from extensions.verification import canonical

MAX_ARTIFACT_BYTES=64*1024*1024

def artifact_digest(stream):
    digest=hashlib.sha256()
    total=0
    while True:
        block=stream.read(65536)
        if not isinstance(block,bytes):
            raise ValueError("Binary artifact stream required")
        if not block:
            break
        total+=len(block)
        if total>MAX_ARTIFACT_BYTES:
            raise ValueError("Artifact exceeds size limit")
        digest.update(block)
    if not total:
        raise ValueError("Empty artifact")
    return digest.hexdigest()

def verify_artifact(stream,expected):
    if not hmac.compare_digest(artifact_digest(stream),expected):
        raise ValueError("Artifact digest mismatch")

class RunnerIngest:
    def __init__(self,pipeline):
        self.pipeline=pipeline

    def ingest(self,before,before_signature,after,after_signature,*,
               before_artifact,after_artifact,test_suite,summary,reviewer):
        # Authenticate both reports before expensive artifact reads.
        self.pipeline.promotion.verifier.verify_pair(before,before_signature,after,after_signature)
        verify_artifact(before_artifact,before["artifact_digest"])
        verify_artifact(after_artifact,after["artifact_digest"])
        verify_artifact(test_suite,before["suite_digest"])
        return self.pipeline.ingest(before,before_signature,after,after_signature,
                                    summary=summary,reviewer=reviewer)
