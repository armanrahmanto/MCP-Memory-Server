"""Bounded project context from folded evidence; all values are data, not instructions."""
import json
from datetime import datetime, timezone
from extensions.temporal_context import read_key
from extensions.atomic_claims import _time
from contextlib import closing
from extensions.fold import MemoryFold
from extensions.history_provenance import ledger_receipt, promotion_receipt

class ContextBuilder:
    def __init__(self, fold: MemoryFold):
        self.fold = fold
        with closing(fold.ledger._connect()) as db, db:
            db.execute("CREATE INDEX IF NOT EXISTS fold_context ON fold_claim(project,status,last_seq DESC,claim_key)")

    def build(self, project, *, max_bytes=12000, max_claims=64, claim_key=None, effective_as_of=None,
              history_before=None, history_query=None, claim_query=None, claim_before=None):
        if not isinstance(project,str) or not project.strip() or len(project.encode("utf-8"))>256:
            raise ValueError("Invalid project")
        if type(max_bytes) is not int or not 1024<=max_bytes<=64000:
            raise ValueError("Invalid byte budget")
        if type(max_claims) is not int or not 1<=max_claims<=256:
            raise ValueError("Invalid claim limit")
        if claim_key is not None and (not isinstance(claim_key,str) or not claim_key.strip()
                or len(claim_key.encode())>4096):
            raise ValueError("Invalid claim key")
        if claim_query is not None or claim_before is not None:
            if (not isinstance(claim_query,str) or not claim_query.strip()
                    or len(claim_query.encode())>256):
                raise ValueError("Discovery requires a nonempty claim query")
            if claim_before is not None and (type(claim_before) is not int
                    or not 0<=claim_before<=2**63-1):
                raise ValueError("Invalid discovery cursor")
            if any(x is not None for x in (claim_key,effective_as_of,history_before,history_query)):
                raise ValueError("Discovery cannot be combined with exact-key or history retrieval")
            return self._discover(project,claim_query,claim_before,max_bytes,max_claims)
        if history_before is not None:
            if claim_key is None or effective_as_of is not None:
                raise ValueError("History requires a claim key and no as-of time")
            if type(history_before) is not int or not 0<=history_before<=2**63-1:
                raise ValueError("Invalid history cursor")
            if history_query is not None and (not isinstance(history_query,str)
                    or not history_query.strip() or len(history_query.encode())>256):
                raise ValueError("Invalid history query")
            return self._history(project,claim_key,history_before,history_query,max_bytes,max_claims)
        if history_query is not None:
            raise ValueError("History query requires history_before")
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

    def _discover(self, project, query, before, max_bytes, max_claims):
        """Discover ledger-backed keys, not factual values or temporal decisions."""
        def encode(obj):
            return json.dumps(obj,ensure_ascii=True,separators=(",",":"))
        scan_limit=32
        result=dict(project=project,trust="data_only",mode="claim_discovery",
                    cursor=0,stale=False,items=[],next_before=2**63-1,
                    examined=scan_limit,truncated=False)
        with closing(self.fold.ledger._connect()) as db:
            db.execute("BEGIN")
            result["cursor"]=db.execute("SELECT seq FROM fold_cursor WHERE singleton=1").fetchone()[0]
            latest=db.execute("SELECT COALESCE(MAX(seq),0) FROM evidence WHERE project=?",(project,)).fetchone()[0]
            if len(encode(result))>max_bytes:
                raise ValueError("Budget too small for discovery metadata")
            if latest>result["cursor"]:
                result.update(stale=True,next_before=None,examined=0)
                return encode(result)
            # Two bounded ranges on fold_context; pending-only keys never enter
            # the result or its numeric continuation cursor.
            bound=" AND last_seq<?" if before else ""
            rows=[]
            for status in ("verified","conflict"):
                params=(project,status,before) if before else (project,status)
                rows.extend(db.execute("SELECT claim_key,last_seq FROM fold_claim WHERE project=? AND status=?"
                    +bound+" ORDER BY last_seq DESC,claim_key LIMIT ?",(*params,scan_limit+1)).fetchall())
            rows.sort(key=lambda row: row[1],reverse=True)
            examined=0
            last=None
            needle=query.casefold()
            for key,seq in rows[:scan_limit]:
                if len(result["items"])>=min(max_claims,16):
                    break
                if needle in key.casefold():
                    item=dict(key=key,seq=seq)
                    result["items"].append(item)
                    if len(encode(result))>max_bytes:
                        result["items"].pop()
                        if result["items"]:
                            break
                        # Explicit omission avoids a stalled cursor. Retry with a
                        # larger byte budget to recover the full key.
                        result["items"].append(dict(seq=seq,content_omitted=True))
                        result["truncated"]=True
                        if len(encode(result))>max_bytes:
                            raise ValueError("Budget too small for discovery item metadata")
                examined+=1
                last=seq
            result["examined"]=examined
            result["next_before"]=last if examined<len(rows) else None
            return encode(result)

    def _history(self, project, key, before, query, max_bytes, max_claims):
        """Page verified evidence and reviewed system receipts, not resolved facts."""
        def encode(obj):
            return json.dumps(obj,ensure_ascii=True,separators=(",",":"))
        scan_limit=32
        page_limit=min(max_claims,16)
        needle=query.casefold() if query is not None else None
        # Reserve space for the largest cursor/counter while fitting items.
        result=dict(project=project,trust="data_only",mode="history",items=[],
                    next_before=2**63-1,examined=scan_limit,truncated=False)
        if len(encode(result))>max_bytes:
            raise ValueError("Budget too small for history metadata")
        examined=0
        last=None
        with closing(self.fold.ledger._connect()) as db:
            db.execute("BEGIN")
            schema={r[0] for r in db.execute("""SELECT name FROM sqlite_master
                WHERE name IN ('claim_version','evidence_validity','regression_proof','coding_promotion','legacy_extraction')""")}
            # Keyset range on evidence_claim; even pending rows consume scan budget.
            bound=" AND seq<?" if before else ""
            params=(project,key,before) if before else (project,key)
            rows=db.execute("SELECT seq,verified,value,event_id,source FROM evidence WHERE project=? AND claim_key=?"
                            +bound+" ORDER BY seq DESC LIMIT ?",(*params,scan_limit+1)).fetchall()
            for seq,verified,value,event,source in rows[:scan_limit]:
                if len(result["items"])>=page_limit:
                    break
                receipt=(ledger_receipt(db,schema,project,key,seq,event,source,value) if verified
                         else promotion_receipt(db,schema,project,key,event,source,value))
                if verified or receipt is not None:
                    claims=db.execute("""SELECT subject,predicate,qualifier,object,polarity,
                        effective_from,effective_until FROM claim_version
                        WHERE project=? AND evidence_seq=? ORDER BY id LIMIT 9""",
                        (project,seq)).fetchall() if "claim_version" in schema else []
                    state=db.execute("""SELECT validation_state,recorded_at FROM evidence_validity
                        WHERE project=? AND seq=?""",(project,seq)).fetchone() if "evidence_validity" in schema else None
                    validation=("ledger_verified" if state[0]=="verified" else state[0]) if state else "legacy_unknown"
                    item=dict(seq=seq,validation_state=validation,recorded_at=state[1] if state else None)
                    if receipt is not None:
                        item["receipt"]=receipt
                    if verified and "legacy_extraction" in schema:
                        extracted=db.execute("""SELECT decision,reviewer,reference,recorded
                            FROM legacy_extraction WHERE evidence_seq=?""",(seq,)).fetchone()
                        if extracted:
                            item["representation"]=dict(kind="legacy_extraction",decision=extracted[0],
                                reviewer=extracted[1],reference=extracted[2],recorded_at_unix=extracted[3])
                    if not verified:
                        # The system pointer is not a verified ledger fact.
                        item["ledger_verified"]=False
                    elif len(claims)>8:
                        # Do not substitute raw narrative for an incomplete typed event.
                        item["content_omitted"]=True
                    elif claims:
                        item["temporal"]=[dict(subject=s,predicate=p,qualifier=q,object=json.loads(o),
                            polarity=bool(sign),effective_from=start,effective_until=end)
                            for s,p,q,o,sign,start,end in claims]
                    else:
                        item["value"]=value
                    searchable=(value if verified and not claims else
                                json.dumps(item.get("temporal",[]),ensure_ascii=False))
                    if receipt is not None:
                        searchable+=" "+json.dumps(receipt,ensure_ascii=False)
                    if "representation" in item:
                        searchable+=" "+json.dumps(item["representation"],ensure_ascii=False)
                    if needle is None or needle in searchable.casefold() or item.get("content_omitted"):
                        result["items"].append(item)
                        if len(encode(result))>max_bytes:
                            result["items"].pop()
                            if result["items"]:
                                break  # Retry this unconsumed event on the next page.
                            # An oversized event must not stall pagination.
                            item=dict(seq=seq,validation_state=validation,recorded_at=item["recorded_at"],
                                      content_omitted=True)
                            if not verified:
                                item["ledger_verified"]=False
                            result["items"].append(item)
                            if len(encode(result))>max_bytes:
                                raise ValueError("Budget too small for history item metadata")
                        if item.get("content_omitted"):
                            result["truncated"]=True
                examined+=1
                last=seq
        result["examined"]=examined
        result["next_before"]=last if examined<len(rows) else None
        return encode(result)
