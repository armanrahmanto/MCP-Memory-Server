"""Bounded temporal read of one existing ledger claim key.

No ranking, provenance upgrades, or optional index fallback.
"""
import json
from extensions.atomic_claims import PREDICATES, _time

MAX_EVENTS = 64


def read_key(db, project, key, effective_as_of, *, include_interval=False):
    """Return None for unstructured keys; fail closed on ambiguity.

    Optional bounds describe the selected source assertion, not a merged
    interval of truth across all evidence. The end is exclusive.
    """
    as_of = _time(effective_as_of)
    if as_of is None:
        raise ValueError("Effective time required")
    events = db.execute("""SELECT e.seq,e.verified,r.decision
        FROM evidence e LEFT JOIN observation_review r ON r.seq=e.seq
        WHERE e.project=? AND e.claim_key=? ORDER BY e.seq DESC LIMIT ?""",
        (project,key,MAX_EVENTS+1)).fetchall()
    result={"key":key,"status":"temporal_unknown","value":None,
            "seq":next((seq for seq,verified,_ in events if verified),None),"temporal":[],"pending":False}
    if len(events)>MAX_EVENTS:
        result["status"]="temporal_incomplete"
        return result
    by_seq={}
    if events:
        placeholders=",".join("?" for _ in events)
        rows=db.execute(f"""SELECT evidence_seq,subject,predicate,qualifier,object,polarity,
            effective_from,effective_until FROM claim_version WHERE project=?
            AND evidence_seq IN ({placeholders}) ORDER BY evidence_seq,id LIMIT ?""",
            (project,*(e[0] for e in events),MAX_EVENTS*8+1)).fetchall()
        if len(rows)>MAX_EVENTS*8:
            result["status"]="temporal_incomplete"
            return result
        for seq,*row in rows:
            by_seq.setdefault(seq,[]).append(row)
    groups={}
    structured=False
    unknown=False
    for seq,verified,review in events:
        rows=by_seq.get(seq,[])
        if len(rows)>8:
            result["status"]="temporal_incomplete"
            return result
        structured |= bool(rows)
        if not rows:
            unknown |= bool(verified)
            continue
        if not verified and review=="rejected":
            continue
        for subject,predicate,qualifier,obj,polarity,start,end in rows:
            if (end is not None and as_of>=end) or (start is not None and as_of<start):
                continue
            if not verified:
                result["pending"]=True
                continue
            if start is None or predicate not in PREDICATES:
                unknown=True
                continue
            group=groups.setdefault((subject,predicate,qualifier),{})
            # Identical assertions retain the highest evidence sequence.
            group.setdefault((obj,polarity),(seq,start,end))
    if not structured:
        return None
    if unknown:
        return result
    if len(groups)>16:
        result["status"]="temporal_incomplete"
        return result
    for (subject,predicate,qualifier), values in groups.items():
        # Canonical identities can span distinct legacy keys. Check indexed
        # neighbors before claiming truth; never import another key's raw text.
        neighbors=db.execute("""SELECT c.object,c.polarity,c.effective_from,c.effective_until,
            e.claim_key,e.verified,r.decision FROM claim_version c
            JOIN evidence e ON e.seq=c.evidence_seq AND e.project=c.project
            LEFT JOIN observation_review r ON r.seq=c.evidence_seq
            WHERE c.project=? AND c.subject=? AND c.predicate=? AND c.qualifier=?
            ORDER BY c.id LIMIT ?""",(project,subject,predicate,qualifier,MAX_EVENTS+1)).fetchall()
        if len(neighbors)>MAX_EVENTS:
            result["status"]="temporal_incomplete"
            result["temporal"]=[]
            return result
        all_values=set(values)
        for obj,sign,start,end,legacy_key,verified,review in neighbors:
            if legacy_key==key or (end is not None and as_of>=end) or (start is not None and as_of<start):
                continue
            if not verified:
                result["pending"] |= review!="rejected"
                continue
            if start is None:
                result["status"]="temporal_unknown"
                result["temporal"]=[]
                return result
            all_values.add((obj,sign))
        positive={obj for obj,sign in all_values if sign}
        negative={obj for obj,sign in all_values if not sign}
        if positive & negative or (PREDICATES[predicate]=="functional" and len(positive)>1):
            result["status"]="conflict"
            result["temporal"]=[]
            return result
        for (obj,polarity),(seq,start,end) in values.items():
            item=dict(subject=subject,predicate=predicate,qualifier=qualifier,
                      object=json.loads(obj),polarity=bool(polarity),seq=seq)
            if include_interval:
                item.update(effective_from=start,effective_until=end)
            result["temporal"].append(item)
    result["status"]="verified" if result["temporal"] else "no_current_claim"
    return result
