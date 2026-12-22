"""Structured evidence, not an authority or a semantic validator."""
import json
import re
from datetime import datetime, timezone

PREDICATES = {
    "setting_value": "functional", "merge_policy": "functional",
    "deployed_revision": "functional", "test_outcome": "functional",
    "feature_enabled": "functional", "has_feature": "set",
}
FIELDS = ("subject", "predicate", "qualifier", "object", "polarity", "effective_from", "effective_until")


def install(db):
    db.execute("""CREATE TABLE claim_version(
        id INTEGER PRIMARY KEY, evidence_seq INTEGER NOT NULL REFERENCES evidence(seq),
        project TEXT NOT NULL, subject TEXT NOT NULL, predicate TEXT NOT NULL,
        qualifier TEXT NOT NULL, object TEXT NOT NULL,
        polarity INTEGER NOT NULL CHECK(polarity IN (0,1)),
        effective_from TEXT, effective_until TEXT,
        superseded_by INTEGER REFERENCES claim_version(id),
        CHECK(effective_until IS NULL OR effective_from IS NULL OR effective_from<effective_until))""")
    db.execute("""CREATE INDEX claim_candidates ON claim_version(
        project,subject,predicate,qualifier,id)""")
    db.execute("CREATE INDEX claim_evidence ON claim_version(evidence_seq,id)")


def _key(value, *, empty=False):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_.:/-]{0,128}", value):
        raise ValueError("Invalid claim identifier")
    if not value and not empty:
        raise ValueError("Empty claim identifier")
    return value


def _time(value):
    if value is None:
        return None
    if not isinstance(value, str) or len(value)>40:
        raise ValueError("Invalid effective time")
    t = datetime.fromisoformat(value)
    if t.tzinfo is None:
        raise ValueError("Effective time must include timezone")
    return t.astimezone(timezone.utc).isoformat(timespec="microseconds")


def normalize(claims):
    if not isinstance(claims, list) or len(claims)>8:
        raise ValueError("Expected at most eight structured claims")
    result = []
    for c in claims:
        if not isinstance(c, dict) or set(c)-set(FIELDS):
            raise ValueError("Invalid claim fields")
        predicate = _key(c.get("predicate"))
        if predicate not in PREDICATES:
            continue  # Raw evidence retains unsupported notes.
        obj = c.get("object")
        if type(obj) not in (str, int, bool) or (isinstance(obj,str) and not obj.strip()):
            raise ValueError("Invalid typed object")
        try:
            obj = json.dumps(obj,ensure_ascii=False,separators=(",",":"))
        except ValueError as exc:
            raise ValueError("Invalid typed object") from exc
        if len(obj.encode())>512 or type(c.get("polarity")) is not bool:
            raise ValueError("Invalid object or polarity")
        start, end = _time(c.get("effective_from")), _time(c.get("effective_until"))
        if start is not None and end is not None and start>=end:
            raise ValueError("Invalid effective interval")
        row = (_key(c.get("subject")), predicate, _key(c.get("qualifier",""),empty=True),
               obj, int(c["polarity"]), start, end)
        if row not in result:
            result.append(row)
    return result


def record(db, project, seq, rows, *, retry=False):
    if retry:
        # The original assertion interval is retained separately when closed.
        old = db.execute("""SELECT subject,predicate,qualifier,object,polarity,effective_from,
            CASE WHEN superseded_by IS NULL THEN effective_until ELSE NULL END
            FROM claim_version WHERE evidence_seq=? ORDER BY id""",(seq,)).fetchall()
        if old!=rows:
            raise ValueError("Structured event identity collision")
        return
    db.executemany("""INSERT INTO claim_version(evidence_seq,project,subject,predicate,
        qualifier,object,polarity,effective_from,effective_until) VALUES(?,?,?,?,?,?,?,?,?)""",
        [(seq,project,*row) for row in rows])


def candidates(db, project, claim_id, *, after=0, limit=32):
    """Trusted caller; bounded keyset page, not a truth decision.

    Page size bounds examined same-key rows, including unrelated intervals.
    A nonempty continuation means the result is incomplete.
    """
    if any(type(x) is not int for x in (claim_id,after,limit)) or claim_id<1 or after<0 or not 1<=limit<=100:
        raise ValueError("Invalid candidate page")
    claim = db.execute("""SELECT subject,predicate,qualifier,object,polarity,
        effective_from,effective_until FROM claim_version WHERE project=? AND id=?""",
        (project,claim_id)).fetchone()
    if claim is None:
        raise ValueError("Unknown claim")
    subject,predicate,qualifier,obj,polarity,start,end = claim
    rows = db.execute("""SELECT c.id,c.object,c.polarity,c.effective_from,c.effective_until,
        c.evidence_seq,e.verified,r.decision FROM claim_version c
        JOIN evidence e ON e.seq=c.evidence_seq AND e.project=c.project
        LEFT JOIN observation_review r ON r.seq=c.evidence_seq
        WHERE c.project=? AND c.subject=? AND c.predicate=? AND c.qualifier=?
        AND c.id>? ORDER BY c.id LIMIT ?""",(project,subject,predicate,qualifier,after,limit+1)).fetchall()
    items=[]
    for ident,other,sign,begin,until,seq,verified,review in rows[:limit]:
        if ident==claim_id or (end is not None and begin is not None and begin>=end) or (until is not None and start is not None and start>=until):
            continue
        if obj==other:
            relation="duplicate" if polarity==sign else "contradiction"
        elif polarity==sign==1 and PREDICATES[predicate]=="functional":
            relation="contradiction"
        else:
            continue
        # Unknown start is potential overlap, never proof of contradiction.
        items.append({"id":ident,"relation":relation,"time_known":start is not None and begin is not None,
                      "evidence_seq":seq,"verified":bool(verified),"review":review})
    return {"items":items,"next_after":rows[limit-1][0] if len(rows)>limit else None,"examined":min(len(rows),limit)}


def close_and_replace(db, project, previous_seq, new_seq, rows):
    """Only for trusted, fenced supersede; no automatic closure."""
    previous = db.execute("""SELECT id,subject,predicate,qualifier,effective_from,
        effective_until,superseded_by FROM claim_version
        WHERE project=? AND evidence_seq=?""",(project,previous_seq)).fetchall()
    if len(previous)!=1 or len(rows)!=1:
        raise ValueError("Structured supersession requires one old and one new claim")
    ident,subject,predicate,qualifier,start,end,successor = previous[0]
    new = rows[0]
    if (new[:3]!=(subject,predicate,qualifier) or start is None or new[5] is None
            or new[5]<=start or end is not None or successor is not None):
        raise ValueError("Invalid structured supersession boundary")
    if db.execute("""SELECT 1 FROM claim_version c JOIN evidence e ON e.seq=c.evidence_seq
        WHERE c.project=? AND c.subject=? AND c.predicate=? AND c.qualifier=?
        AND c.id!=? AND e.verified=1 AND c.evidence_seq!=?
        AND (c.effective_until IS NULL OR c.effective_until>?)
        AND (? IS NULL OR c.effective_from IS NULL OR c.effective_from<?)
        LIMIT 1""",(project,subject,predicate,qualifier,ident,new_seq,new[5],new[6],new[6])).fetchone():
        raise ValueError("Multiple verified versions require independent reconciliation")
    record(db,project,new_seq,rows)
    target=db.execute("SELECT id FROM claim_version WHERE evidence_seq=?",(new_seq,)).fetchone()[0]
    db.execute("UPDATE claim_version SET effective_until=?,superseded_by=? WHERE id=?",
               (new[5],target,ident))
