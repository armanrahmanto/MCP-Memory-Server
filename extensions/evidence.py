"""Append-only evidence ledger. Trusted internal API, not an authorization boundary."""
import sqlite3
from pathlib import Path

class EvidenceLedger:
    AGENT_LIMIT=10000
    PROJECT_LIMIT=50000
    GLOBAL_LIMIT=250000
    def __init__(self, path):
        self.path = str(Path(path))
        from contextlib import closing
        with closing(self._connect()) as db, db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("""CREATE TABLE IF NOT EXISTS evidence (
                seq INTEGER PRIMARY KEY, project TEXT NOT NULL,
                event_id TEXT NOT NULL, claim_key TEXT NOT NULL,
                value TEXT NOT NULL, source TEXT NOT NULL,
                verified INTEGER NOT NULL CHECK(verified IN (0,1)),
                UNIQUE(project,event_id))""")
            db.execute("CREATE INDEX IF NOT EXISTS evidence_claim ON evidence(project,claim_key,seq)")

            db.execute("CREATE INDEX IF NOT EXISTS evidence_observation ON evidence(project,source) WHERE verified=0 AND source LIKE 'agent:%'")

    def _connect(self):
        return sqlite3.connect(self.path, timeout=10)

    def append(self, project, event_id, claim_key, value, source, *, verified=False):
        fields = (project,event_id,claim_key,value,source)
        if any(not isinstance(x,str) or not x.strip() or len(x)>16384 for x in fields):
            raise ValueError("Invalid evidence field")
        if type(verified) is not bool:
            raise ValueError("verified must be boolean")
        from contextlib import closing
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT claim_key,value,source,verified FROM evidence WHERE project=? AND event_id=?", fields[:2]).fetchone()
            payload = (*fields[2:],int(verified))
            if old is not None:
                if old != payload:
                    raise ValueError("Event identity collision")
                return False
            if not verified and source.startswith("agent:"):
                if any(len(x.encode("utf-8"))>4096 for x in fields):
                    raise ValueError("Observation field exceeds byte limit")
                for condition, args, limit in (("project=? AND source=?", (project,source), self.AGENT_LIMIT),
                                               ("project=?", (project,), self.PROJECT_LIMIT),
                                               ("1=1", (), self.GLOBAL_LIMIT)):
                    count=db.execute("SELECT COUNT(*) FROM (SELECT 1 FROM evidence WHERE verified=0 AND source LIKE 'agent:%' AND "+condition+" LIMIT ?)",(*args,limit)).fetchone()[0]
                    if count>=limit:
                        raise ValueError("Observation quota exhausted")
            db.execute("INSERT INTO evidence(project,event_id,claim_key,value,source,verified) VALUES(?,?,?,?,?,?)", (*fields,int(verified)))
            return True

    def resolve(self, project, claim_key):
        from contextlib import closing
        with closing(self._connect()) as db:
            rows = db.execute("SELECT DISTINCT value FROM evidence WHERE project=? AND claim_key=? AND verified=1 ORDER BY value LIMIT 2",(project,claim_key)).fetchall()
        return {"status":"unverified" if not rows else "verified" if len(rows)==1 else "conflict",
                "value":rows[0][0] if len(rows)==1 else None}
