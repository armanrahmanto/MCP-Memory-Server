"""Manual scoped review. Guardian decisions never verify or replace evidence."""
import hashlib
import json
import secrets
import time
from contextlib import closing

from extensions.atomic_claims import candidates
from extensions.knowledge import identifier

MAX_BATCH = 4
LEASE_SECONDS = 300
MAX_NEIGHBORS = 16


def install(db):
    db.execute("""CREATE TABLE guardian_batch(
        id TEXT PRIMARY KEY, project TEXT NOT NULL, agent TEXT NOT NULL,
        owner TEXT NOT NULL, expires INTEGER NOT NULL, created INTEGER NOT NULL,
        snapshot TEXT NOT NULL, proposal TEXT, proposed INTEGER,
        applied INTEGER, result TEXT, after_snapshot TEXT, rolled_back INTEGER)""")
    db.execute("CREATE INDEX guardian_scope ON guardian_batch(project)")
    db.execute("CREATE INDEX guardian_lease ON guardian_batch(project,expires) WHERE applied IS NULL")


def _json(value):
    return json.dumps(value,ensure_ascii=True,separators=(",",":"),sort_keys=True)


def _fingerprint(value):
    return hashlib.sha256(_json(value).encode()).hexdigest()


def _entry(db,project,seq):
    row=db.execute("""SELECT e.seq,e.claim_key,e.value,e.source,e.verified,r.decision
        FROM evidence e LEFT JOIN observation_review r ON r.seq=e.seq
        WHERE e.project=? AND e.seq=?""",(project,seq)).fetchone()
    if row is None:
        raise ValueError("Unknown observation")
    _,key,value,source,verified,review=row
    claims=db.execute("""SELECT id,subject,predicate,qualifier,object,polarity,
        effective_from,effective_until,superseded_by FROM claim_version
        WHERE project=? AND evidence_seq=? ORDER BY id LIMIT 9""",(project,seq)).fetchall()
    # Also fence raw legacy neighbors and review changes within that key.
    legacy=db.execute("""SELECT e.seq,e.verified,r.decision FROM evidence e
        LEFT JOIN observation_review r ON e.seq=r.seq
        WHERE e.project=? AND e.claim_key=? ORDER BY e.seq DESC LIMIT ?""",
        (project,key,MAX_NEIGHBORS+1)).fetchall()
    complete=len(claims)<=8 and len(legacy)<=MAX_NEIGHBORS
    groups=[]
    output=[]
    duplicate=bool(claims)
    for claim in claims[:8]:
        ident,subject,predicate,qualifier,obj,polarity,start,end,_=claim
        neighbors=db.execute("""SELECT c.id,c.evidence_seq,c.object,c.polarity,c.effective_from,
            c.effective_until,c.superseded_by,e.verified,r.decision FROM claim_version c
            JOIN evidence e ON e.seq=c.evidence_seq AND e.project=c.project
            LEFT JOIN observation_review r ON r.seq=c.evidence_seq
            WHERE c.project=? AND c.subject=? AND c.predicate=? AND c.qualifier=?
            ORDER BY c.id LIMIT ?""",(project,subject,predicate,qualifier,MAX_NEIGHBORS+1)).fetchall()
        complete &= len(neighbors)<=MAX_NEIGHBORS
        groups.append(neighbors)
        matches=candidates(db,project,ident,limit=MAX_NEIGHBORS)
        complete &= matches["next_after"] is None
        exact=any(n[0]!=ident and n[2:6]==(obj,polarity,start,end)
                  and n[7] and n[8]!="rejected" and start is not None for n in neighbors)
        duplicate &= exact and all(x["relation"]!="contradiction" for x in matches["items"])
        output.append(dict(id=ident,subject=subject,predicate=predicate,qualifier=qualifier,
            object=json.loads(obj),polarity=bool(polarity),effective_from=start,effective_until=end,
            candidates=matches["items"]))
    fingerprint=_fingerprint([row,claims,legacy,groups])
    item=dict(seq=seq,claim_key=key,source=source,value=value[:512],truncated=len(value)>512,
              claims=output,complete=bool(complete),duplicate=bool(complete and duplicate))
    # A dense/large entry is visible but never silently partially reviewable.
    if len(_json(item))>2800:
        item=dict(seq=seq,claim_key=key[:128],source=source,value=value[:256],
                  truncated=True,claims=[],complete=False,duplicate=False)
    return item,fingerprint,verified,review


class GuardianReview:
    def __init__(self,ledger,principal):
        if principal.role!="guardian" or not principal.credential_id:
            raise PermissionError("Dedicated guardian credential required")
        self.ledger,self.p=ledger,principal

    def _db(self):
        db=self.ledger._connect()
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='guardian_batch' AND type='table'").fetchone():
            db.close()
            raise PermissionError("Offline guardian migration required")
        return db

    def batch(self,limit=2,cursor=0):
        if type(limit) is not int or not 1<=limit<=MAX_BATCH or type(cursor) is not int or cursor<0:
            raise ValueError("Invalid batch page")
        p=self.p
        with closing(self._db()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            now=int(time.time())
            if db.execute("""SELECT 1 FROM guardian_batch WHERE project=? AND expires>?
                AND applied IS NULL LIMIT 1""",(p.project,now)).fetchone():
                raise ValueError("Active guardian batch; apply or wait for expiry")
            rows=db.execute("""SELECT e.seq,e.source FROM evidence e
                LEFT JOIN observation_review r ON r.seq=e.seq
                WHERE e.project=? AND e.seq>? AND e.verified=0 AND e.source LIKE 'agent:%'
                AND r.seq IS NULL ORDER BY e.seq LIMIT ?""",(p.project,cursor,limit+1)).fetchall()
            entries=[]; snapshot={}
            for seq,source in rows[:limit]:
                if source=="agent:"+p.agent:
                    continue  # Stronger than same-run exclusion; no self-review.
                item,digest,_,_=_entry(db,p.project,seq)
                item["revision"]=digest
                entries.append(item)
                snapshot[str(seq)]=digest
            ident=None
            if entries:
                ident=secrets.token_hex(16)
                db.execute("""INSERT INTO guardian_batch(id,project,agent,owner,expires,created,snapshot)
                    VALUES(?,?,?,?,?,?,?)""",(ident,p.project,p.agent,p.credential_id,
                    now+LEASE_SECONDS,now,_json(snapshot)))
            return dict(batch_id=ident,expires=now+LEASE_SECONDS if ident else None,items=entries,
                        next_cursor=rows[limit-1][0] if len(rows)>limit else None,trust="data_only")

    def _owned(self,db,ident):
        if not isinstance(ident,str) or len(ident)!=32:
            raise ValueError("Invalid batch ID")
        row=db.execute("""SELECT snapshot,proposal,expires,applied,result,rolled_back
            FROM guardian_batch WHERE id=? AND project=? AND agent=? AND owner=?""",
            (ident,self.p.project,self.p.agent,self.p.credential_id)).fetchone()
        if row is None:
            raise PermissionError("Unknown guardian batch")
        return row

    def propose(self,batch_id,items):
        if not isinstance(items,list) or not 1<=len(items)<=MAX_BATCH:
            raise ValueError("Invalid proposal")
        proposal={}
        for item in items:
            if not isinstance(item,dict) or set(item)!={"seq","revision","resolution","reference"}:
                raise ValueError("Invalid proposal item")
            seq,rev,decision,reference=(item[k] for k in ("seq","revision","resolution","reference"))
            if (type(seq) is not int or str(seq) in proposal or not isinstance(rev,str)
                or decision not in ("duplicate","unrelated","contested","supersedes","accept","reject")
                or not isinstance(reference,str) or not reference.strip() or len(reference.encode())>400):
                raise ValueError("Invalid resolution")
            proposal[str(seq)]=[rev,decision,reference]
        payload=_json(proposal)
        with closing(self._db()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            snapshot,old,expires,applied,_,rolled=self._owned(db,batch_id)
            if old==payload and rolled is None and (applied is not None or expires>int(time.time())):
                return {"proposal_id":batch_id}
            if old is not None or expires<=int(time.time()):
                raise ValueError("Expired or immutable proposal")
            expected=json.loads(snapshot)
            if any(expected.get(seq)!=v[0] for seq,v in proposal.items()):
                raise ValueError("Proposal revision mismatch")
            db.execute("UPDATE guardian_batch SET proposal=?,proposed=? WHERE id=?",
                       (payload,int(time.time()),batch_id))
            return {"proposal_id":batch_id}

    def apply(self,proposal_id):
        p=self.p
        with closing(self._db()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            snapshot,proposal,expires,applied,result,rolled=self._owned(db,proposal_id)
            if rolled is not None:
                raise ValueError("Resolution rolled back")
            if applied is not None:
                return json.loads(result)
            if proposal is None or expires<=int(time.time()):
                raise ValueError("Missing or expired proposal")
            decisions=json.loads(proposal)
            accepted=[]; deferred=[]
            for seq,(rev,decision,reference) in decisions.items():
                item,current,verified,review=_entry(db,p.project,int(seq))
                if current!=rev or verified or review is not None or item["source"]=="agent:"+p.agent:
                    raise ValueError("Stale observation or candidate; request a new batch")
                # Reject/supersede and uncertain/conflicting content need trusted
                # independent review. Only review acceptance is remotely applied.
                if item["complete"] and (decision=="duplicate" and item["duplicate"]
                    or decision in ("accept","unrelated") and not item["claims"] and not item["truncated"]):
                    accepted.append((int(seq),reference))
                else:
                    deferred.append(int(seq))
            for seq,reference in accepted:
                db.execute("INSERT INTO observation_review VALUES(?,?,?,?)",
                    (seq,"accepted",p.agent,"guardian:"+proposal_id+":"+reference))
            receipt=dict(proposal_id=proposal_id,accepted=[s for s,_ in accepted],deferred=deferred,
                         verified=False,trust="data_only")
            after={str(seq):_entry(db,p.project,seq)[1] for seq,_ in accepted}
            db.execute("UPDATE guardian_batch SET applied=?,result=?,after_snapshot=? WHERE id=?",
                       (int(time.time()),_json(receipt),_json(after),proposal_id))
            return receipt

    def audit(self,cursor=0,limit=10):
        if type(cursor) is not int or cursor<0 or type(limit) is not int or not 1<=limit<=20:
            raise ValueError("Invalid audit page")
        with closing(self._db()) as db:
            rows=db.execute("""SELECT rowid,id,agent,created,expires,proposed,applied,result,rolled_back
                FROM guardian_batch WHERE project=? AND rowid>? ORDER BY rowid LIMIT ?""",
                (self.p.project,cursor,limit+1)).fetchall()
        return dict(items=[dict(zip(("cursor","id","agent","created","expires","proposed","applied",
            "result","rolled_back"),r)) for r in rows[:limit]],
            next_cursor=rows[limit-1][0] if len(rows)>limit else None,trust="data_only")


def rollback(ledger,project,batch_id):
    """Trusted local compensation: only guardian-owned acceptance, never truth."""
    identifier(project)
    with closing(ledger._connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row=db.execute("""SELECT agent,proposal,result,rolled_back,after_snapshot FROM guardian_batch
            WHERE project=? AND id=? AND applied IS NOT NULL""",(project,batch_id)).fetchone()
        if row is None:
            raise ValueError("Unknown applied batch")
        agent,proposal,result,rolled,after=row
        if rolled is not None:
            return False
        decisions=json.loads(proposal)
        for seq,digest in json.loads(after).items():
            if _entry(db,project,int(seq))[1]!=digest:
                raise ValueError("Dependent evidence changed; independent reconciliation required")
        for seq in json.loads(result)["accepted"]:
            reference="guardian:"+batch_id+":"+decisions[str(seq)][2]
            if db.execute("""DELETE FROM observation_review WHERE seq=? AND decision='accepted'
                AND reviewer=? AND reference=? AND EXISTS(SELECT 1 FROM evidence
                WHERE seq=? AND project=? AND verified=0)""",(seq,agent,reference,seq,project)).rowcount!=1:
                raise ValueError("Review changed; independent reconciliation required")
        db.execute("UPDATE guardian_batch SET rolled_back=? WHERE id=?",(int(time.time()),batch_id))
        return True
