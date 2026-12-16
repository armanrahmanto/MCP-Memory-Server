"""Trusted promotion of regression evidence; no external verification is implied."""
import hashlib
import json
import re
from contextlib import closing
from extensions.evidence import EvidenceLedger

class RegressionLearning:
    def __init__(self, ledger: EvidenceLedger):
        self.ledger = ledger
        with closing(ledger._connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS regression_proof (
                project TEXT NOT NULL, proof_id TEXT NOT NULL,
                claim_key TEXT NOT NULL, rule TEXT NOT NULL,
                revision TEXT NOT NULL, test_id TEXT NOT NULL,
                artifact_digest TEXT NOT NULL,
                PRIMARY KEY(project,proof_id))""")

    def promote(self, project, claim_key, rule, *, revision, test_id, artifact_digest, before, after):
        """Internal verifier only: callers must independently authenticate test evidence."""
        fields = (project,claim_key,rule,revision,test_id,artifact_digest)
        if any(not isinstance(x,str) or not x.strip() or len(x)>4096 for x in fields):
            raise ValueError("Invalid proof field")
        if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}",revision):
            raise ValueError("Full revision required")
        if not re.fullmatch(r"[0-9a-f]{64}",artifact_digest):
            raise ValueError("SHA256 evidence digest required")
        if before!="fail" or after!="pass":
            raise ValueError("Regression must demonstrate failure then success")
        canonical = json.dumps(fields,ensure_ascii=True,separators=(",",":"))
        proof_id = hashlib.sha256(canonical.encode()).hexdigest()
        event_id = "regression:"+proof_id
        source = "regression:"+artifact_digest
        with closing(self.ledger._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT claim_key,value,source,verified FROM evidence WHERE project=? AND event_id=?",(project,event_id)).fetchone()
            expected = (claim_key,rule,source,1)
            proof = db.execute("SELECT claim_key,rule,revision,test_id,artifact_digest FROM regression_proof WHERE project=? AND proof_id=?",(project,proof_id)).fetchone()
            if old is not None or proof is not None:
                if old!=expected or proof!=fields[1:]:
                    raise ValueError("Proof identity collision or inconsistent ledger")
                return {"proof_id":proof_id,"created":False}
            db.execute("INSERT INTO regression_proof VALUES(?,?,?,?,?,?,?)",(project,proof_id,*fields[1:]))
            db.execute("INSERT INTO evidence(project,event_id,claim_key,value,source,verified) VALUES(?,?,?,?,?,1)",(project,event_id,claim_key,rule,source))
            return {"proof_id":proof_id,"created":True}
