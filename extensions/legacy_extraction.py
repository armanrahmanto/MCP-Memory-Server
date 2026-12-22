"""Trusted offline, bounded extraction of pre-migration evidence.

This is representation review, not observation review or verification.
"""
import hashlib
import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from extensions.atomic_claims import normalize, record
from extensions.knowledge import identifier

MAX_PAGE = 4
MAX_HISTORY = 64


def install(db):
    db.execute("""CREATE TABLE legacy_extraction(
        evidence_seq INTEGER PRIMARY KEY REFERENCES evidence(seq),
        revision TEXT NOT NULL, decision TEXT NOT NULL CHECK(decision IN ('extracted','note')),
        reviewer TEXT NOT NULL, reference TEXT NOT NULL,
        claim_digest TEXT NOT NULL, recorded INTEGER NOT NULL)""")
    db.execute("CREATE INDEX evidence_project_seq ON evidence(project,seq)")


def _connect(path,mode):
    return sqlite3.connect(Path(path).resolve(strict=True).as_uri()+"?mode="+mode,
                           uri=True,timeout=10)


def _high_water(db):
    saved=db.execute("SELECT version,legacy_high_water FROM validity_migration").fetchone()
    if saved is None or saved[0]!=4:
        raise ValueError("Offline validity migration v4 required")
    return saved[1]


def _digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=True,separators=(",",":")).encode()).hexdigest()


def _source(db,project,seq,high):
    return db.execute("""SELECT e.seq,e.event_id,e.claim_key,e.value,e.source,e.verified,r.decision
        FROM evidence e LEFT JOIN observation_review r ON r.seq=e.seq
        WHERE e.project=? AND e.seq=? AND e.seq<=?""",(project,seq,high)).fetchone()


def _page_item(row,decision,*,full=False):
    seq,event,key,value,source,verified,review=row
    item=dict(seq=seq,event=event,claim_key=key,value=value,source=source,
              verified=bool(verified),review=review,
              extraction=decision or ("rejected" if review=="rejected" else "unextracted"),
              revision=_digest(row))
    if not full and len(json.dumps(item,ensure_ascii=True).encode())>2800:
        item.update(event=event[:64],claim_key=key[:64],value=value[:128],
                    source=source[:64],truncated=True)
        if len(json.dumps(item,ensure_ascii=True).encode())>2800:
            item.update(event=event[:32],claim_key=key[:32],value=value[:64],source=source[:32])
    return item


def receipt_consistent(db,project,source,revision,decision,claim_digest):
    """Check immutable raw representation, allowing later review and interval closure."""
    # Reconstruct only the review states permitted at extraction time.
    if not any(_digest((*source[:6],state))==revision for state in (None,"accepted")):
        return False
    rows=db.execute("""SELECT subject,predicate,qualifier,object,polarity,effective_from,
        CASE WHEN superseded_by IS NULL THEN effective_until ELSE NULL END
        FROM claim_version WHERE project=? AND evidence_seq=? ORDER BY id LIMIT 9""",
        (project,source[0])).fetchall()
    return len(rows)<=8 and (decision=="extracted")==bool(rows) and _digest(rows)==claim_digest


def page(path,project,*,after=0,limit=2,claim_key=None,seq=None):
    """Page original legacy rows; receipt state is separate from review state.

    The caller persists next_after. Every page examines at most limit+1 rows;
    already extracted, note and rejected rows are reported, not rescanned away.
    """
    identifier(project)
    if type(after) is not int or not 0<=after<=2**63-1 or type(limit) is not int or not 1<=limit<=MAX_PAGE:
        raise ValueError("Invalid legacy pagination")
    if claim_key is not None and (not isinstance(claim_key,str) or not claim_key.strip()
                                   or len(claim_key.encode())>4096):
        raise ValueError("Invalid claim key")
    if seq is not None and (type(seq) is not int or not 1<=seq<=2**63-1
                            or after!=0 or limit!=2 or claim_key is not None):
        raise ValueError("Exact source requires a sequence and no page selectors")
    with closing(_connect(path,"ro")) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        high=_high_water(db)
        if seq is not None:
            row=_source(db,project,seq,high)
            if row is None:
                raise ValueError("Unknown legacy evidence")
            saved=db.execute("SELECT decision FROM legacy_extraction WHERE evidence_seq=?",(seq,)).fetchone()
            return dict(project=project,legacy_high_water=high,claim_key=row[2],
                        items=[_page_item(row,saved[0] if saved else None,full=True)],
                        next_after=None,examined=1,trust="data_only",full_source=True)
        scope=" AND e.claim_key=?" if claim_key is not None else ""
        params=(project,after,high)+((claim_key,) if claim_key is not None else ())+(limit+1,)
        rows=db.execute("""SELECT e.seq,e.event_id,e.claim_key,e.value,e.source,e.verified,r.decision,
            x.decision FROM evidence e LEFT JOIN observation_review r ON r.seq=e.seq
            LEFT JOIN legacy_extraction x ON x.evidence_seq=e.seq
            WHERE e.project=? AND e.seq>? AND e.seq<=?"""+scope+
            " ORDER BY e.seq LIMIT ?",params).fetchall()
        items=[_page_item(row[:-1],row[-1]) for row in rows[:limit]]
        return dict(project=project,legacy_high_water=high,claim_key=claim_key,items=items,
                    next_after=rows[limit-1][0] if len(rows)>limit else None,
                    examined=min(len(rows),limit),trust="data_only")


def _guard_verified(db,project,seq,key,rows):
    """Do not resurrect a raw historical fact behind a supersession boundary."""
    history=db.execute("""SELECT seq,source,verified FROM evidence
        WHERE project=? AND claim_key=? ORDER BY seq DESC LIMIT ?""",
        (project,key,MAX_HISTORY+1)).fetchall()
    if len(history)>MAX_HISTORY:
        raise ValueError("Dense history needs independent reconciliation")
    later=[s for s,source,verified in history if verified and s>seq and source.startswith("supersede:")]
    if not later:
        return
    # The earliest subsequent supersession is the relevant boundary. Only
    # already extracted, explicitly dated successor identities can anchor it.
    successor=min(later)
    successors=db.execute("""SELECT subject,predicate,qualifier,effective_from FROM claim_version
        WHERE project=? AND evidence_seq=? ORDER BY id LIMIT 9""",(project,successor)).fetchall()
    for row in rows:
        ends=[s[3] for s in successors if s[:3]==row[:3] and s[3] is not None]
        if len(ends)!=1 or row[5] is None or row[6] is None or row[6]>ends[0]:
            raise ValueError("Review dated successor before extracting superseded history")


def apply(path,project,*,reviewer,reference,items):
    """Convert explicitly reviewed source representations in one transaction.

    No verified flag, source, raw payload, review decision or time is synthesized.
    An unresolved entry is simply omitted and remains unextracted.
    """
    identifier(project)
    identifier(reviewer)
    if not isinstance(reference,str) or not reference.strip() or len(reference.encode())>512:
        raise ValueError("Independent review reference required")
    if not isinstance(items,list) or not 1<=len(items)<=MAX_PAGE:
        raise ValueError("Invalid extraction batch")
    prepared={}
    for item in items:
        if not isinstance(item,dict) or set(item)!={"seq","revision","decision","claims"}:
            raise ValueError("Invalid extraction item")
        seq,revision,decision,claims=(item[k] for k in ("seq","revision","decision","claims"))
        if (type(seq) is not int or seq<1 or seq in prepared or not isinstance(revision,str)
                or len(revision)!=64 or decision not in ("extracted","note")):
            raise ValueError("Invalid extraction decision")
        rows=normalize(claims)
        if len(rows)!=len(claims) or (decision=="extracted")!=bool(rows):
            raise ValueError("Use only known, distinct claims; notes have no claims")
        prepared[seq]=(revision,decision,rows,_digest(rows))
    created=[]; unchanged=[]
    with closing(_connect(path,"rw")) as db, db:
        db.execute("BEGIN IMMEDIATE")
        high=_high_water(db)
        # Process newest first so successors can be extracted in the same
        # bounded transaction regardless of manifest ordering.
        for seq,(revision,decision,rows,digest) in sorted(prepared.items(),reverse=True):
            row=_source(db,project,seq,high)
            if row is None:
                raise ValueError("Unknown legacy evidence")
            old=db.execute("""SELECT revision,decision,reviewer,reference,claim_digest
                FROM legacy_extraction WHERE evidence_seq=?""",(seq,)).fetchone()
            payload=(revision,decision,reviewer,reference,digest)
            if old is not None:
                if old!=payload:
                    raise ValueError("Conflicting extraction receipt")
                if not receipt_consistent(db,project,row,revision,decision,digest):
                    raise ValueError("Inconsistent extraction receipt")
                unchanged.append(seq)
                continue
            if _digest(row)!=revision or row[6]=="rejected":
                raise ValueError("Stale or rejected source")
            if db.execute("SELECT 1 FROM claim_version WHERE evidence_seq=? LIMIT 1",(seq,)).fetchone():
                raise ValueError("Evidence already has structured claims")
            if rows and row[5]:
                _guard_verified(db,project,seq,row[2],rows)
            if rows:
                record(db,project,seq,rows)
            db.execute("INSERT INTO legacy_extraction VALUES(?,?,?,?,?,?,?)",
                       (seq,*payload,int(time.time())))
            created.append(seq)
    return dict(created=sorted(created),unchanged=sorted(unchanged),trust="data_only")
