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
        return {"integrity":integrity,"quota_consistent":actual==expected,
                "fold_cursor_valid":valid_cursor,"invalid_projection_refs":invalid,
                "pending_fold":latest-cursor[0] if valid_cursor else None,
                "ok":integrity and actual==expected and valid_cursor and invalid==0}
