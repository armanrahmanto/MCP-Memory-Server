"""Trusted offline/read-only audit; never repair or delete evidence."""
import sqlite3
from pathlib import Path
from contextlib import closing

def audit(path):
    uri=Path(path).resolve().as_uri()+"?mode=ro"
    with closing(sqlite3.connect(uri,uri=True,timeout=10)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        integrity=db.execute("PRAGMA integrity_check").fetchall()==[("ok",)]
        expected=db.execute("""SELECT 0,'','',COUNT(*) FROM evidence WHERE verified=0 AND source LIKE 'agent:%'
            UNION ALL SELECT 1,project,'',COUNT(*) FROM evidence WHERE verified=0 AND source LIKE 'agent:%' GROUP BY project
            UNION ALL SELECT 2,project,source,COUNT(*) FROM evidence WHERE verified=0 AND source LIKE 'agent:%' GROUP BY project,source
            ORDER BY 1,2,3""").fetchall()
        actual=db.execute("SELECT scope,project,source,n FROM observation_count ORDER BY scope,project,source").fetchall()
        cursor=db.execute("SELECT seq FROM fold_cursor WHERE singleton=1").fetchone()
        latest=db.execute("SELECT COALESCE(MAX(seq),0) FROM evidence").fetchone()[0]
        valid_cursor=cursor is not None and 0<=cursor[0]<=latest
        invalid=db.execute("""SELECT COUNT(*) FROM fold_claim f LEFT JOIN evidence e ON e.seq=f.last_seq
            WHERE e.seq IS NULL OR e.project!=f.project OR e.claim_key!=f.claim_key OR f.last_seq>?""",
            (cursor[0] if cursor else -1,)).fetchone()[0]
        # Independently derive the expected projection from the evidence prefix.
        mismatch=db.execute("""WITH boundaries AS (
            SELECT project,claim_key,MAX(seq) AS boundary FROM evidence
            WHERE seq<=? AND verified=1 AND source GLOB 'supersede:*'
            GROUP BY project,claim_key
        ), effective AS (
            SELECT e.* FROM evidence e LEFT JOIN boundaries b
                ON e.project=b.project AND e.claim_key=b.claim_key
            WHERE e.seq<=? AND e.seq>=COALESCE(b.boundary,0)
        ), expected AS (
            SELECT project,claim_key,
                CASE COUNT(DISTINCT CASE WHEN verified=1 THEN value END)
                    WHEN 0 THEN 'unverified' WHEN 1 THEN 'verified' ELSE 'conflict' END AS status,
                CASE WHEN COUNT(DISTINCT CASE WHEN verified=1 THEN value END)=1
                    THEN MAX(CASE WHEN verified=1 THEN value END) END AS value,
                COALESCE(MAX(CASE WHEN verified=1 THEN seq END),MAX(seq)) AS last_seq
            FROM effective GROUP BY project,claim_key
        ), missing AS (
            SELECT * FROM expected EXCEPT SELECT project,claim_key,status,value,last_seq FROM fold_claim
        ), extra AS (
            SELECT project,claim_key,status,value,last_seq FROM fold_claim EXCEPT SELECT * FROM expected
        ) SELECT (SELECT COUNT(*) FROM missing)+(SELECT COUNT(*) FROM extra)""",
            (cursor[0] if cursor else -1,)*2).fetchone()[0]
        claim_errors=0
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='claim_version'").fetchone():
            claim_errors=db.execute("""SELECT COUNT(*) FROM claim_version c
                LEFT JOIN evidence e ON e.seq=c.evidence_seq
                LEFT JOIN claim_version n ON n.id=c.superseded_by
                WHERE e.seq IS NULL OR e.project!=c.project OR
                (c.superseded_by IS NOT NULL AND
                    (n.id IS NULL OR n.id<=c.id OR n.project!=c.project OR
                    n.subject!=c.subject OR n.predicate!=c.predicate OR n.qualifier!=c.qualifier OR
                    c.effective_until IS NULL OR n.effective_from IS NULL OR
                    c.effective_until!=n.effective_from))""").fetchone()[0]
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='legacy_extraction'").fetchone():
            claim_errors+=db.execute("""SELECT COUNT(*) FROM legacy_extraction x
                LEFT JOIN evidence e ON e.seq=x.evidence_seq
                CROSS JOIN validity_migration v
                WHERE e.seq IS NULL OR e.seq>v.legacy_high_water OR
                (x.decision='extracted')!=EXISTS(SELECT 1 FROM claim_version c
                    WHERE c.evidence_seq=x.evidence_seq AND c.project=e.project)""").fetchone()[0]
            from extensions.legacy_extraction import receipt_consistent
            for row in db.execute("""SELECT e.seq,e.event_id,e.claim_key,e.value,e.source,e.verified,
                e.project,x.revision,x.decision,x.claim_digest FROM legacy_extraction x
                JOIN evidence e ON e.seq=x.evidence_seq"""):
                if not receipt_consistent(db,row[6],row[:6],*row[7:]):
                    claim_errors+=1
        return {"claim_errors":claim_errors,"projection_mismatch":mismatch,"integrity":integrity,"quota_consistent":actual==expected,
                "fold_cursor_valid":valid_cursor,"invalid_projection_refs":invalid,
                "pending_fold":latest-cursor[0] if valid_cursor else None,
                "ok":integrity and actual==expected and valid_cursor and invalid==0 and mismatch==0 and claim_errors==0}
