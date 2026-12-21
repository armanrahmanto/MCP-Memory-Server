"""Optional Agentmem retrieval index. Catalogue remains authoritative.

Use a separate, private database. Only a trusted maintenance process writes the
index. Never expose upstream tools or raw index records to MCP clients.
"""
import json
import hashlib
from contextlib import closing
from pathlib import Path
from extensions.knowledge import identifier

def index_source(mid,scope,claim,category,summary):
    payload=json.dumps([scope,claim,category,summary],ensure_ascii=True,separators=(",",":"))
    return str(mid)+":"+hashlib.sha256(payload.encode()).hexdigest()

class AgentmemIndex:
    def __init__(self, catalogue, store):
        self.catalogue = catalogue
        self.store = store

    @staticmethod
    def open(catalogue, path):
        from agentmem.core import MemoryStore
        path = Path(path).resolve()
        if path == Path(catalogue.path).resolve():
            raise ValueError("Separate index database required")
        return AgentmemIndex(catalogue, MemoryStore(str(path), embedding_dim=128))

    def close(self):
        self.store.close()

    def sync_batch(self, after_id=0, limit=256):
        """Replayable bounded append. Revocations are enforced on read."""
        if type(after_id) is not int or after_id<0 or type(limit) is not int or not 1<=limit<=1000:
            raise ValueError("Invalid sync cursor or limit")
        with closing(self.catalogue.connect()) as db:
            rows=db.execute("""SELECT id,scope,claim,category,summary FROM coding_knowledge
                WHERE id>? ORDER BY id LIMIT ?""",(after_id,limit)).fetchall()
        for mid,scope,claim,category,summary in rows:
            self.store.remember(f"{claim} {category} {summary}",tier="core",
                                source=index_source(mid,scope,claim,category,summary),namespace=scope)
        return {"cursor":rows[-1][0] if rows else after_id,"processed":len(rows)}

    def recall(self, project, query, *, language=None, domain=None, limit=12, max_bytes=6000):
        identifier(project)
        if not isinstance(query,str) or len(query.encode())>2048:
            raise ValueError("Invalid query")
        if type(limit) is not int or not 1<=limit<=64 or type(max_bytes) is not int or not 512<=max_bytes<=16000:
            raise ValueError("Invalid retrieval budget")
        if language is not None: identifier(language)
        if domain is not None: identifier(domain)
        result={"trust":"data_only","truncated":False,"items":[]}
        def encode():
            return json.dumps(result,ensure_ascii=True,separators=(",",":"))
        with closing(self.catalogue.connect()) as db:
            db.execute("BEGIN")
            pairs=db.execute("SELECT language,domain FROM coding_profile_pair WHERE project=?",(project,)).fetchall()
            pairs=[(l,d) for l,d in pairs if (language is None or language==l) and (domain is None or domain==d)]
            if not pairs: raise PermissionError("Scope not authorized")
            scopes={"global","project/"+project}
            for l,d in pairs:
                scopes.update(("language/"+l,"domain/"+d,"combined/"+l+"/"+d))
            candidates={}
            for scope in sorted(scopes):
                for rank,hit in enumerate(self.store.recall(query,namespace=scope,limit=limit*2)):
                    source=hit.get("source","")
                    if not isinstance(source,str) or len(source)>83:
                        continue
                    ident,sep,digest=source.partition(":")
                    if not sep or not ident.isascii() or not ident.isdecimal() or len(ident)>18:
                        continue
                    mid=int(ident)
                    row=db.execute("""SELECT scope,claim,category,summary,reference
                        FROM coding_knowledge WHERE id=? AND active=1 AND scope=?""",(mid,scope)).fetchone()
                    if row is None or source!=index_source(mid,*row[:4]): continue
                    score=1/(60+rank)
                    candidates[mid]=(score,row)
            seen=set()
            for _,(_,row) in sorted(candidates.items(),key=lambda item:(-item[1][0],item[0])):
                key=(row[1],row[3])
                if key in seen: continue
                seen.add(key)
                if len(result["items"])>=limit:
                    result["truncated"]=True
                    break
                result["items"].append(dict(zip(("scope","claim","category","summary","reference"),row)))
                if len(encode().encode())>max_bytes:
                    result["items"].pop()
                    result["truncated"]=True
            return encode()
