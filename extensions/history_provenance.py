"""Read existing trusted decision/test receipts; never certify or promote evidence."""
import hashlib
import json
import re
from extensions.verification import canonical

IDENT=r"[a-z0-9][a-z0-9_-]{0,63}"
DIGEST=r"[0-9a-f]{64}"


def ledger_receipt(db,schema,project,key,seq,event,source,value):
    # Reserved event/source pairs are emitted by trusted offline writers.
    if re.fullmatch("review:"+IDENT,event):
        match=re.fullmatch("review:("+IDENT+r"):(.+)",source,flags=re.DOTALL)
        if match and len(match[2].encode())<=512 and match[2].strip():
            return dict(kind="reviewed_import",reviewer=match[1],reference=match[2])
    if re.fullmatch("supersede:"+IDENT,event):
        match=re.fullmatch(r"supersede:([0-9]{1,19}):("+IDENT+r"):(.+)",source,flags=re.DOTALL)
        if match and len(match[3].encode())<=512 and match[3].strip():
            prior=int(match[1])
            if 0<prior<seq and db.execute("""SELECT 1 FROM evidence WHERE seq=?
                AND project=? AND claim_key=? AND verified=1""",(prior,project,key)).fetchone():
                return dict(kind="supersession",previous_verified_seq=prior,
                            reviewer=match[2],reference=match[3])
    if "regression_proof" in schema and re.fullmatch("regression:"+DIGEST,event):
        proof=event.split(":",1)[1]
        row=db.execute("""SELECT claim_key,rule,revision,test_id,artifact_digest
            FROM regression_proof WHERE project=? AND proof_id=?""",(project,proof)).fetchone()
        if row and row[:2]==(key,value) and source=="regression:"+row[4]:
            digest=hashlib.sha256(json.dumps((project,*row),ensure_ascii=True,
                                              separators=(",",":")).encode()).hexdigest()
            if digest==proof:
                return dict(kind="regression_proof",proof_id=proof,revision=row[2],
                            test_id=row[3],artifact_digest=row[4],
                            before_outcome="fail",after_outcome="pass")
    return None


def promotion_receipt(db,schema,project,key,event,source,value):
    # Only a matching project-scope promotion receipt may be exposed.
    if ("coding_promotion" not in schema or source!="coding-promotion"
            or key!=event or not re.fullmatch("promotion:"+DIGEST,event)):
        return None
    proof=event.split(":",1)[1]
    if value!="proof:"+proof:
        return None
    rows=db.execute("""SELECT claim,reviewer,before_report,after_report,summary,category
        FROM coding_promotion WHERE proof=? AND scope=? AND project=? LIMIT 2""",
        (proof,"project/"+project,project)).fetchall()
    if len(rows)!=1:
        return None
    claim,reviewer,before_raw,after_raw,summary,category=rows[0]
    try:
        before,after=json.loads(before_raw),json.loads(after_raw)
        digest=hashlib.sha256(canonical(before)+b"\n"+canonical(after)).hexdigest()
        if (digest!=proof or before["project"]!=project or before["claim_key"]!=claim
                or any(before[k]!=after[k] for k in ("project","claim_key","test_id","suite_digest"))
                or before["outcome"]!="fail" or after["outcome"]!="pass"
                or before["revision"]==after["revision"] or before["artifact_digest"]==after["artifact_digest"]):
            return None
    except (ValueError,TypeError,KeyError):
        return None
    # Historical review, not a new signature check or an active catalogue rule.
    return dict(kind="reviewed_promotion",proof_id=proof,claim_key=claim,reviewer=reviewer,
                summary=summary,category=category,test_id=before["test_id"],
                suite_digest=before["suite_digest"],
                before={k:before[k] for k in ("revision","artifact_digest","outcome")},
                after={k:after[k] for k in ("revision","artifact_digest","outcome")})
