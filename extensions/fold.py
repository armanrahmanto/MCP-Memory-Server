"""Bounded, replayable projection of immutable evidence in the same SQLite DB."""
from contextlib import closing
from extensions.evidence import EvidenceLedger

class MemoryFold:
    def __init__(self, ledger: EvidenceLedger):
        self.ledger = ledger
        with closing(ledger._connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS fold_claim (
                project TEXT NOT NULL, claim_key TEXT NOT NULL,
                status TEXT NOT NULL, value TEXT, last_seq INTEGER NOT NULL,
                PRIMARY KEY(project,claim_key))""")
            db.execute("""CREATE TABLE IF NOT EXISTS fold_cursor (
                singleton INTEGER PRIMARY KEY CHECK(singleton=1), seq INTEGER NOT NULL)""")
            db.execute("INSERT OR IGNORE INTO fold_cursor VALUES(1,0)")

    def advance(self, limit=256):
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError("Invalid batch limit")
        with closing(self.ledger._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            cursor = db.execute("SELECT seq FROM fold_cursor WHERE singleton=1").fetchone()[0]
            events = db.execute("SELECT seq,project,claim_key,value,verified,source FROM evidence WHERE seq>? ORDER BY seq LIMIT ?", (cursor,limit)).fetchall()
            for seq, project, key, value, verified, source in events:
                old = db.execute("SELECT status,value FROM fold_claim WHERE project=? AND claim_key=?", (project,key)).fetchone()
                status, active = old or ("unverified",None)
                # Untrusted observations cannot refresh trusted claim priority.
                if not verified and status in ("verified","conflict"):
                    cursor = seq
                    continue
                if verified and source.startswith("supersede:"):
                    status, active = "verified", value
                elif verified and status != "conflict":
                    if status == "verified" and active != value:
                        status, active = "conflict", None
                    else:
                        status, active = "verified", value
                db.execute("""INSERT INTO fold_claim VALUES(?,?,?,?,?)
                    ON CONFLICT(project,claim_key) DO UPDATE SET
                    status=excluded.status,value=excluded.value,last_seq=excluded.last_seq""",
                    (project,key,status,active,seq))
                cursor = seq
            db.execute("UPDATE fold_cursor SET seq=? WHERE singleton=1",(cursor,))
            return {"processed":len(events),"cursor":cursor}

    def get(self, project, claim_key):
        with closing(self.ledger._connect()) as db:
            row = db.execute("SELECT status,value,last_seq FROM fold_claim WHERE project=? AND claim_key=?", (project,claim_key)).fetchone()
            return dict(zip(("status","value","last_seq"),row)) if row else None

    def reset_projection(self):
        """Trusted maintenance only; evidence remains intact. Replay before serving."""
        with closing(self.ledger._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM fold_claim")
            db.execute("UPDATE fold_cursor SET seq=0 WHERE singleton=1")
