"""Bounded project context from folded evidence; all values are data, not instructions."""
import json
from contextlib import closing
from extensions.fold import MemoryFold

class ContextBuilder:
    def __init__(self, fold: MemoryFold):
        self.fold = fold
        with closing(fold.ledger._connect()) as db, db:
            db.execute("CREATE INDEX IF NOT EXISTS fold_context ON fold_claim(project,status,last_seq DESC,claim_key)")

    def build(self, project, *, max_bytes=12000, max_claims=64):
        if not isinstance(project,str) or not project.strip() or len(project.encode("utf-8"))>256:
            raise ValueError("Invalid project")
        if type(max_bytes) is not int or not 1024<=max_bytes<=64000:
            raise ValueError("Invalid byte budget")
        if type(max_claims) is not int or not 1<=max_claims<=256:
            raise ValueError("Invalid claim limit")
        def encode(obj):
            return json.dumps(obj,ensure_ascii=True,separators=(",",":"))
        with closing(self.fold.ledger._connect()) as db:
            db.execute("BEGIN")
            cursor = db.execute("SELECT seq FROM fold_cursor WHERE singleton=1").fetchone()[0]
            project_latest = db.execute("SELECT COALESCE(MAX(seq),0) FROM evidence WHERE project=?",(project,)).fetchone()[0]
            result = {"project":project,"trust":"data_only","cursor":cursor,
                      "stale":project_latest>cursor,"truncated":False,"claims":[]}
            # Changing truncated from false to true can only shrink JSON.
            if len(encode(result).encode())>max_bytes:
                raise ValueError("Budget too small for metadata")
            if result["stale"]:
                return encode(result)
            for status in ("conflict","verified"):
                rows = db.execute("""SELECT claim_key,value,last_seq FROM fold_claim
                    WHERE project=? AND status=? ORDER BY last_seq DESC,claim_key LIMIT ?""",
                    (project,status,max_claims+1))
                for key,value,seq in rows:
                    if len(result["claims"])>=max_claims:
                        result["truncated"]=True
                        break
                    result["claims"].append({"key":key,"status":status,"value":value,"seq":seq})
                    if len(encode(result).encode())>max_bytes:
                        result["claims"].pop()
                        result["truncated"]=True
            return encode(result)
