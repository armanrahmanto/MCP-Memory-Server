"""Trusted offline project-context supersession using immutable ledger events."""
from contextlib import closing
from extensions.evidence import EvidenceLedger
from extensions.fold import MemoryFold
from extensions.knowledge import CodingKnowledge,identifier

def supersede(path,project,claim,event,*,expected_seq,value,reviewer,reference,claim_update=None):
    """Independently review replacement and all conflicting evidence first.
    The sequence fences the latest verified evidence, not the folded cache.
    """
    for item in (project,event,reviewer):
        identifier(item)
    for item,limit in ((claim,256),(value,2048),(reference,512)):
        if not isinstance(item,str) or not item.strip() or len(item.encode())>limit:
            raise ValueError("Invalid reviewed revision field")
    if type(expected_seq) is not int or expected_seq<1:
        raise ValueError("Expected verified sequence required")
    if claim_update is not None:
        from extensions.atomic_claims import normalize, record, close_and_replace
        rows=normalize([claim_update])
        if len(rows)!=1:
            raise ValueError("Known predicate required")
    catalog=CodingKnowledge(path)
    ledger=EvidenceLedger(path)
    event_id="supersede:"+event
    source=f"supersede:{expected_seq}:{reviewer}:{reference}"
    payload=(claim,value,source,1)
    with closing(ledger._connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        old=db.execute("SELECT claim_key,value,source,verified FROM evidence WHERE project=? AND event_id=?",
                       (project,event_id)).fetchone()
        if old is not None:
            if old!=payload:
                raise ValueError("Revision event collision")
            if claim_update is not None:
                seq=db.execute("SELECT seq FROM evidence WHERE project=? AND event_id=?",(project,event_id)).fetchone()[0]
                record(db,project,seq,rows,retry=True)
            created=False
        else:
            if not db.execute("SELECT 1 FROM coding_profile_pair WHERE project=?",(project,)).fetchone():
                raise PermissionError("Unconfigured project")
            latest=db.execute("SELECT MAX(seq) FROM evidence WHERE project=? AND claim_key=? AND verified=1",
                              (project,claim)).fetchone()[0]
            if latest!=expected_seq:
                raise ValueError("Stale or missing verified claim")
            if claim_update is None and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='claim_version'").fetchone():
                if db.execute("SELECT 1 FROM claim_version WHERE evidence_seq=?",(expected_seq,)).fetchone():
                    raise ValueError("Structured replacement required")
            cursor=db.execute("INSERT INTO evidence(project,event_id,claim_key,value,source,verified) VALUES(?,?,?,?,?,?)",
                       (project,event_id,*payload))
            if claim_update is not None:
                close_and_replace(db,project,expected_seq,cursor.lastrowid,rows)
            created=True
    return {"created":created,"fold":MemoryFold(ledger).advance()}
