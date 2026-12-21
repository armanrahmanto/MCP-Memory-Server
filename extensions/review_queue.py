"""Offline review queue for unverified observations; never exposed to agents."""
from contextlib import closing
from extensions.knowledge import identifier

def install_review_schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS observation_review(
        seq INTEGER PRIMARY KEY REFERENCES evidence(seq),
        decision TEXT NOT NULL CHECK(decision IN ('accepted','rejected')),
        reviewer TEXT NOT NULL, reference TEXT NOT NULL)""")
    db.execute("""CREATE INDEX IF NOT EXISTS evidence_review_pending
        ON evidence(project,seq) WHERE verified=0 AND source LIKE 'agent:%'""")

class ReviewQueue:
    def __init__(self,ledger):
        self.ledger=ledger
        with closing(ledger._connect()) as db, db:
            install_review_schema(db)

    def pending(self,project,*,after=0,limit=50):
        identifier(project)
        if type(after) is not int or after<0 or type(limit) is not int or not 1<=limit<=100:
            raise ValueError("Invalid review pagination")
        with closing(self.ledger._connect()) as db:
            rows=db.execute("""SELECT e.seq,e.event_id,e.claim_key,e.value,e.source
                FROM evidence e LEFT JOIN observation_review r ON e.seq=r.seq
                WHERE e.project=? AND e.seq>? AND e.verified=0
                  AND e.source LIKE 'agent:%' AND r.seq IS NULL
                ORDER BY e.seq LIMIT ?""",(project,after,limit+1)).fetchall()
        return {"items":[dict(zip(("seq","event","claim_key","value","source"),r))
                         for r in rows[:limit]],
                "next_after":rows[limit-1][0] if len(rows)>limit else None,
                "trust":"data_only"}

    def decide(self,project,seq,decision,reviewer,reference):
        """Acceptance means reviewed, not verified or promoted."""
        identifier(project)
        identifier(reviewer)
        if type(seq) is not int or seq<1 or decision not in ("accepted","rejected"):
            raise ValueError("Invalid review decision")
        if not isinstance(reference,str) or not reference.strip() or len(reference.encode())>512:
            raise ValueError("Invalid review reference")
        payload=(decision,reviewer,reference)
        with closing(self.ledger._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("""SELECT 1 FROM evidence WHERE seq=? AND project=?
                AND verified=0 AND source LIKE 'agent:%'""",(seq,project)).fetchone():
                raise ValueError("Unknown observation")
            old=db.execute("SELECT decision,reviewer,reference FROM observation_review WHERE seq=?",(seq,)).fetchone()
            if old is not None:
                if old!=payload:
                    raise ValueError("Conflicting review decision")
                return False
            db.execute("INSERT INTO observation_review VALUES(?,?,?,?)",(seq,*payload))
            return True
