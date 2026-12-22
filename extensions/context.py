"""Bounded project context from folded evidence; all values are data, not instructions."""
import json
from datetime import datetime, timezone
from extensions.temporal_context import read_key
from extensions.atomic_claims import _time
from contextlib import closing
from extensions.fold import MemoryFold

class ContextBuilder:
    def __init__(self, fold: MemoryFold):
        self.fold = fold
        with closing(fold.ledger._connect()) as db, db:
            db.execute("CREATE INDEX IF NOT EXISTS fold_context ON fold_claim(project,status,last_seq DESC,claim_key)")

    def build(self, project, *, max_bytes=12000, max_claims=64, claim_key=None, effective_as_of=None):
        if not isinstance(project,str) or not project.strip() or len(project.encode("utf-8"))>256:
            raise ValueError("Invalid project")
        if type(max_bytes) is not int or not 1024<=max_bytes<=64000:
            raise ValueError("Invalid byte budget")
        if type(max_claims) is not int or not 1<=max_claims<=256:
            raise ValueError("Invalid claim limit")
        if claim_key is not None and (not isinstance(claim_key,str) or not claim_key.strip()
                or len(claim_key.encode())>4096):
            raise ValueError("Invalid claim key")
        if effective_as_of is not None and claim_key is None:
            raise ValueError("As-of retrieval requires a specific claim key")
        as_of=_time(effective_as_of) if effective_as_of is not None else datetime.now(timezone.utc).isoformat(timespec="microseconds")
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
            temporal=db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='claim_version'").fetchone()
            validity=db.execute("SELECT 1 FROM sqlite_master WHERE type='view' AND name='evidence_validity'").fetchone()
            def annotate(item):
                # A verified ledger flag is not independent semantic validation.
                # Temporal entries have their own source sequence (not the latest key).
                for claim in item.get("temporal",[]) or ([item] if item["status"]=="verified" else []):
                    state=db.execute("SELECT validation_state FROM evidence_validity WHERE project=? AND seq=?",
                                     (project,claim["seq"])).fetchone() if validity else None
                    claim["validation_state"]=("ledger_verified" if state[0]=="verified" else state[0]) if state else "legacy_unknown"
                return item
            if claim_key is not None:
                item=read_key(db,project,claim_key,as_of,
                              include_interval=effective_as_of is not None) if temporal else None
                if item is None:
                    row=db.execute("SELECT status,value,last_seq FROM fold_claim WHERE project=? AND claim_key=?",(project,claim_key)).fetchone()
                    if row is not None and effective_as_of is None and row[0] in ("verified","conflict"):
                        item=dict(key=claim_key,status=row[0],value=row[1],seq=row[2])
                    elif row is not None and effective_as_of is not None:
                        item=dict(key=claim_key,status="temporal_unknown",value=None,seq=row[2])
                result["effective_as_of"]=as_of
                if item is not None:
                    result["claims"].append(annotate(item))
                    if len(encode(result).encode())>max_bytes:
                        result["claims"].clear()
                        result["truncated"]=True
                if len(encode(result).encode())>max_bytes:
                    raise ValueError("Budget too small for metadata")
                return encode(result)
            # Preserve the legacy fast path when this project has no structured evidence.
            temporal=temporal and db.execute("SELECT 1 FROM claim_version WHERE project=? LIMIT 1",(project,)).fetchone()
            # JSON is ASCII with these encoder options. Account for each item
            # once instead of reserializing the growing response for every key.
            size=len(encode(result))
            for status in ("conflict","verified"):
                rows = db.execute("""SELECT claim_key,value,last_seq FROM fold_claim
                    WHERE project=? AND status=? ORDER BY last_seq DESC,claim_key LIMIT ?""",
                    (project,status,max_claims+1))
                for key,value,seq in rows:
                    if len(result["claims"])>=max_claims:
                        if not result["truncated"]:
                            result["truncated"]=True
                            size-=1
                        break
                    item=read_key(db,project,key,as_of) if temporal else None
                    if item is None:
                        item={"key":key,"status":status,"value":value,"seq":seq}
                    annotate(item)
                    added=len(encode(item))+bool(result["claims"])
                    if size+added>max_bytes:
                        if not result["truncated"]:
                            result["truncated"]=True
                            size-=1
                    else:
                        result["claims"].append(item)
                        size+=added
            return encode(result)
