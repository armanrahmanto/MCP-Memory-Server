"""Append-only evidence ledger. Trusted internal API, not an authorization boundary."""
import sqlite3
import re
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

            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS observation_count(
                scope INTEGER NOT NULL, project TEXT NOT NULL, source TEXT NOT NULL,
                n INTEGER NOT NULL, PRIMARY KEY(scope,project,source))""")
            if not db.execute("SELECT 1 FROM observation_count WHERE scope=0 AND project='' AND source=''").fetchone():
                db.execute("INSERT INTO observation_count SELECT 0,'','',COUNT(*) FROM evidence WHERE verified=0 AND source LIKE 'agent:%'")
                db.execute("INSERT INTO observation_count SELECT 1,project,'',COUNT(*) FROM evidence WHERE verified=0 AND source LIKE 'agent:%' GROUP BY project")
                db.execute("INSERT INTO observation_count SELECT 2,project,source,COUNT(*) FROM evidence WHERE verified=0 AND source LIKE 'agent:%' GROUP BY project,source")
            db.execute("""CREATE TRIGGER IF NOT EXISTS observation_count_insert AFTER INSERT ON evidence
                WHEN NEW.verified=0 AND NEW.source LIKE 'agent:%' BEGIN
                INSERT INTO observation_count VALUES(0,'','',1) ON CONFLICT(scope,project,source) DO UPDATE SET n=n+1;
                INSERT INTO observation_count VALUES(1,NEW.project,'',1) ON CONFLICT(scope,project,source) DO UPDATE SET n=n+1;
                INSERT INTO observation_count VALUES(2,NEW.project,NEW.source,1) ON CONFLICT(scope,project,source) DO UPDATE SET n=n+1;
                END""")

    def _connect(self):
        return sqlite3.connect(self.path, timeout=10)

    def append(self, project, event_id, claim_key, value, source, *, verified=False, claims=None, source_role=None):
        fields = (project,event_id,claim_key,value,source)
        if any(not isinstance(x,str) or not x.strip() or len(x)>16384 for x in fields):
            raise ValueError("Invalid evidence field")
        if type(verified) is not bool:
            raise ValueError("verified must be boolean")
        if claims is not None:
            from extensions.atomic_claims import normalize, record
            rows = normalize(claims)
        # Internal marker IDs cannot be supplied by clients. Scope valid markers
        # to the authenticated source without changing the public marker protocol.
        if event_id.startswith("instruction-marker:"):
            raise PermissionError("Reserved internal marker namespace")
        legacy_event=None
        marker=re.fullmatch(r"(instruction:[0-9a-f]{32}):(received|completed|failed)",event_id)
        if marker and claims is not None:
            raise ValueError("Instruction markers cannot carry claims")
        if not verified and source.startswith("agent:") and marker and claim_key==marker[1]:
            from extensions.knowledge import identifier
            agent=identifier(source[6:])
            legacy_event=event_id
            event_id="instruction-marker:"+agent+":"+event_id
            fields=(project,event_id,claim_key,value,source)
        from contextlib import closing
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if legacy_event is not None:
                legacy=db.execute("""SELECT value FROM evidence WHERE project=? AND event_id=?
                    AND claim_key=? AND source=? AND verified=0""",
                    (project,legacy_event,claim_key,source)).fetchone()
                if legacy is not None:
                    if legacy[0]!=value:
                        raise ValueError("Event identity collision")
                    return False
            old = db.execute("SELECT seq,claim_key,value,source,verified FROM evidence WHERE project=? AND event_id=?", fields[:2]).fetchone()
            payload = (*fields[2:],int(verified))
            if old is not None:
                if old[1:] != payload:
                    raise ValueError("Event identity collision")
                # Extraction receipts describe later representation, not the
                # original event payload. Compare only original assertions.
                seq=old[0]
                tables={row[0] for row in db.execute("""SELECT name FROM sqlite_master
                    WHERE type='table' AND name IN ('claim_version','legacy_extraction')""")}
                extracted="legacy_extraction" in tables and db.execute(
                    "SELECT 1 FROM legacy_extraction WHERE evidence_seq=?",(seq,)).fetchone()
                replay_rows=rows if claims is not None else []
                if extracted or "claim_version" not in tables:
                    if replay_rows:
                        raise ValueError("Structured event identity collision")
                else:
                    from extensions.atomic_claims import record
                    record(db,project,seq,replay_rows,retry=True)
                return False
            if not verified and source.startswith("agent:"):
                if any(len(x.encode("utf-8"))>4096 for x in fields):
                    raise ValueError("Observation field exceeds byte limit")
                for key,limit in (((2,project,source),self.AGENT_LIMIT),
                                  ((1,project,""),self.PROJECT_LIMIT),
                                  ((0,"",""),self.GLOBAL_LIMIT)):
                    row=db.execute("SELECT n FROM observation_count WHERE scope=? AND project=? AND source=?",key).fetchone()
                    if row and row[0]>=limit:
                        raise ValueError("Observation quota exhausted")
            cursor=db.execute("INSERT INTO evidence(project,event_id,claim_key,value,source,verified) VALUES(?,?,?,?,?,?)", (*fields,int(verified)))
            if source_role is not None and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='evidence_metadata'").fetchone():
                db.execute("UPDATE evidence_metadata SET source_role=? WHERE evidence_seq=?",
                           (source_role,cursor.lastrowid))
            if claims is not None:
                record(db,project,cursor.lastrowid,rows)
            return True

    def resolve(self, project, claim_key):
        from contextlib import closing
        with closing(self._connect()) as db:
            rows = db.execute("SELECT DISTINCT value FROM evidence WHERE project=? AND claim_key=? AND verified=1 AND seq>=COALESCE((SELECT MAX(seq) FROM evidence WHERE project=? AND claim_key=? AND verified=1 AND source GLOB 'supersede:*'),0) ORDER BY value LIMIT 2",(project,claim_key,project,claim_key)).fetchall()
        return {"status":"unverified" if not rows else "verified" if len(rows)==1 else "conflict",
                "value":rows[0][0] if len(rows)==1 else None}


    def instruction_status(self, project, agent, event):
        """Read agent-reported markers only; never treat them as verified results."""
        from contextlib import closing
        from extensions.knowledge import identifier
        identifier(project)
        identifier(agent)
        if not isinstance(event,str) or not re.fullmatch(r"[0-9a-f]{32}",event):
            raise ValueError("Invalid instruction ID")
        key="instruction:"+event
        legacy=tuple(key+":"+m for m in ("received","completed","failed"))
        scoped=tuple("instruction-marker:"+agent+":"+e for e in legacy)
        with closing(self._connect()) as db:
            rows=db.execute("""SELECT event_id,value,seq FROM evidence
                WHERE project=? AND source=? AND claim_key=? AND verified=0
                AND event_id IN (?,?,?,?,?,?) ORDER BY seq""",
                (project,"agent:"+agent,key,*legacy,*scoped)).fetchall()
        markers=[row[0].rsplit(":",1)[1] for row in rows]
        valid={(): "pending", ("received",): "received",
               ("received","completed"): "completed", ("received","failed"): "failed"}
        return {"status":valid.get(tuple(markers),"conflict"),
                "reports":[{"marker":m,"value":row[1],"seq":row[2]}
                           for m,row in zip(markers,rows)],"verified":False}
