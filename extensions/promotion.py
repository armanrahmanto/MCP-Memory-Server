"""Trusted internal promotion API; never expose directly to workers."""
import hashlib
import json
from contextlib import closing
from extensions.knowledge import identifier, CATEGORIES
from extensions.verification import canonical

class KnowledgePromotion:
    def __init__(self,catalogue,verifier):
        self.catalogue=catalogue
        self.verifier=verifier
        with closing(catalogue.connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS coding_promotion(
                proof TEXT NOT NULL, scope TEXT NOT NULL, claim TEXT NOT NULL,
                project TEXT NOT NULL, reviewer TEXT NOT NULL,
                before_report TEXT NOT NULL, after_report TEXT NOT NULL,
                before_signature TEXT NOT NULL, after_signature TEXT NOT NULL,
                summary TEXT NOT NULL, category TEXT NOT NULL,
                PRIMARY KEY(proof,scope,claim))""")

    def promote(self,before,before_signature,after,after_signature,*,summary,
                reviewer,category="regression",kind="project",language=None,
                domain=None,shared_review=False):
        """Caller must independently review relevance and sanitize shared summaries.
        Signed test evidence does not itself establish the truth of a general rule.
        """
        proof=self.verifier.verify_pair(before,before_signature,after,after_signature)
        project=identifier(before["project"])
        reviewer=identifier(reviewer)
        claim=before["claim_key"]
        if category not in CATEGORIES or len(claim.encode())>256:
            raise ValueError("Invalid claim or category")
        if not isinstance(summary,str) or not summary.strip() or len(summary.encode())>2048:
            raise ValueError("Invalid summary")
        if kind!="project" and shared_review is not True:
            raise PermissionError("Explicit shared knowledge review required")
        scope=self.catalogue.scope(kind,language=language,domain=domain,project=project)
        reference="proof:"+proof
        payload=(proof,scope,claim,project,reviewer,canonical(before).decode(),
                 canonical(after).decode(),before_signature,after_signature,summary,category)
        with closing(self.catalogue.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            pairs=db.execute("SELECT language,domain FROM coding_profile_pair WHERE project=?",(project,)).fetchall()
            if not pairs:
                raise PermissionError("Unconfigured project")
            allowed={"global","project/"+project}
            for l,d in pairs:
                allowed.update(("language/"+l,"domain/"+d,"combined/"+l+"/"+d))
            if scope not in allowed:
                raise PermissionError("Promotion scope not authorized")
            old=db.execute("SELECT category,summary,reference,active FROM coding_knowledge WHERE scope=? AND claim=?",(scope,claim)).fetchone()
            audit=db.execute("SELECT * FROM coding_promotion WHERE proof=? AND scope=? AND claim=?",(proof,scope,claim)).fetchone()
            if old is not None or audit is not None:
                if old!=(category,summary,reference,1) or audit!=payload:
                    raise ValueError("Conflicting promotion or revoked claim")
                return {"proof":proof,"scope":scope,"created":False}
            db.execute("INSERT INTO coding_knowledge(scope,claim,category,summary,reference) VALUES(?,?,?,?,?)",(scope,claim,category,summary,reference))
            db.execute("INSERT INTO coding_promotion VALUES(?,?,?,?,?,?,?,?,?,?,?)",payload)
            return {"proof":proof,"scope":scope,"created":True}
