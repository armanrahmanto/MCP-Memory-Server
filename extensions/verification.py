"""Internal verification of signed test attestations, not an MCP worker tool.
HMAC keys belong to trusted test runners and must remain outside the repository.
A signature authenticates a runner's report; it does not independently execute tests.
"""
import hashlib
import hmac
import json
import re

FIELDS=("project","claim_key","test_id","revision","suite_digest","artifact_digest","outcome")

def canonical(report):
    if not isinstance(report,dict) or set(report)!=set(FIELDS):
        raise ValueError("Invalid attestation schema")
    for k in FIELDS:
        v=report[k]
        if not isinstance(v,str) or not v.strip() or len(v.encode())>1024:
            raise ValueError("Invalid attestation field")
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}",report["revision"]):
        raise ValueError("Full revision required")
    for k in ("suite_digest","artifact_digest"):
        if not re.fullmatch(r"[0-9a-f]{64}",report[k]):
            raise ValueError("SHA256 required")
    if report["outcome"] not in ("fail","pass"):
        raise ValueError("Invalid outcome")
    return json.dumps(report,sort_keys=True,ensure_ascii=True,separators=(",",":")).encode()

class EvidenceVerifier:
    def __init__(self,key,allowed_projects):
        if not isinstance(key,bytes) or len(key)<32:
            raise ValueError("At least 32 bytes of trusted key material required")
        self._key=key
        self._projects=frozenset(allowed_projects)

    def authenticate(self,report,signature):
        raw=canonical(report)
        expected=hmac.new(self._key,raw,hashlib.sha256).hexdigest()
        if not isinstance(signature,str) or not re.fullmatch(r"[0-9a-f]{64}",signature) or not hmac.compare_digest(expected,signature):
            raise PermissionError("Invalid attestation signature")
        if report["project"] not in self._projects:
            raise PermissionError("Runner not authorized for project")
        return raw

    def verify_pair(self,before,before_signature,after,after_signature):
        a=self.authenticate(before,before_signature)
        b=self.authenticate(after,after_signature)
        for k in ("project","claim_key","test_id","suite_digest"):
            if before[k]!=after[k]:
                raise ValueError("Regression pair mismatch")
        if before["outcome"]!="fail" or after["outcome"]!="pass":
            raise ValueError("Expected failure then success")
        if before["revision"]==after["revision"] or before["artifact_digest"]==after["artifact_digest"]:
            raise ValueError("Distinct revisions and artifacts required")
        return hashlib.sha256(a+b"\n"+b).hexdigest()
