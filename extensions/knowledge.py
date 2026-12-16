"""Trusted coding knowledge catalogue; promotion requires external evidence review."""
import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path

CATEGORIES=frozenset("regression anti-pattern proven-code architecture api optimization standard domain-rule compiler preference test".split())

def identifier(value):
    if not isinstance(value,str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}",value):
        raise ValueError("Invalid scope identifier")
    return value

class CodingKnowledge:
    def __init__(self,path):
        self.path=str(Path(path))
        with closing(self.connect()) as db, db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("""CREATE TABLE IF NOT EXISTS coding_profile(
                project TEXT PRIMARY KEY, language TEXT NOT NULL, domain TEXT NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS coding_profile_pair(
                project TEXT NOT NULL, language TEXT NOT NULL, domain TEXT NOT NULL,
                PRIMARY KEY(project,language,domain))""")
            db.execute("INSERT OR IGNORE INTO coding_profile_pair SELECT project,language,domain FROM coding_profile")
            db.execute("""CREATE TABLE IF NOT EXISTS coding_knowledge(
                id INTEGER PRIMARY KEY, scope TEXT NOT NULL, claim TEXT NOT NULL,
                category TEXT NOT NULL, summary TEXT NOT NULL, reference TEXT NOT NULL,
                active INTEGER NOT NULL DEFAULT 1, UNIQUE(scope,claim))""")
            db.execute("""CREATE VIRTUAL TABLE IF NOT EXISTS coding_fts USING fts5(
                claim,summary,category,content='coding_knowledge',content_rowid='id')""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS coding_insert AFTER INSERT ON coding_knowledge BEGIN
                INSERT INTO coding_fts(rowid,claim,summary,category) VALUES(new.id,new.claim,new.summary,new.category); END""")

    def connect(self):
        return sqlite3.connect(self.path,timeout=10)

    def configure(self,project,language,domain):
        self.configure_pairs(project,[(language,domain)])

    def configure_pairs(self,project,pairs):
        """Trusted configuration; explicit pairs prevent unintended scope combinations."""
        identifier(project)
        if not isinstance(pairs,(list,tuple)) or not 1<=len(pairs)<=16:
            raise ValueError("Invalid profile pairs")
        pairs=sorted(set((identifier(l),identifier(d)) for l,d in pairs))
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM coding_profile_pair WHERE project=?",(project,))
            db.execute("DELETE FROM coding_profile WHERE project=?",(project,))
            db.executemany("INSERT INTO coding_profile_pair VALUES(?,?,?)",[(project,l,d) for l,d in pairs])

    @staticmethod
    def scope(kind,language=None,domain=None,project=None):
        if kind=="global": return "global"
        if kind=="language": return "language/"+identifier(language)
        if kind=="domain": return "domain/"+identifier(domain)
        if kind=="combined": return "combined/"+identifier(language)+"/"+identifier(domain)
        if kind=="project": return "project/"+identifier(project)
        raise ValueError("Invalid scope")

    def publish_reviewed(self,scope,claim,category,summary,reference):
        """Trusted reviewer only. Reference must identify independently reviewed evidence.
        Does not authenticate evidence or sanitize private data automatically."""
        if not isinstance(scope,str) or not re.fullmatch(r"global|(?:language|domain|project)/[a-z0-9][a-z0-9_-]{0,63}|combined/[a-z0-9][a-z0-9_-]{0,63}/[a-z0-9][a-z0-9_-]{0,63}",scope):
            raise ValueError("Invalid scope")
        if category not in CATEGORIES: raise ValueError("Invalid category")
        for value,limit in ((claim,256),(summary,2048),(reference,512)):
            if not isinstance(value,str) or not value.strip() or len(value.encode())>limit:
                raise ValueError("Invalid knowledge field")
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            old=db.execute("SELECT category,summary,reference,active FROM coding_knowledge WHERE scope=? AND claim=?",(scope,claim)).fetchone()
            if old:
                if old!=(category,summary,reference,1): raise ValueError("Claim conflict or revoked")
                return False
            db.execute("INSERT INTO coding_knowledge(scope,claim,category,summary,reference) VALUES(?,?,?,?,?)",(scope,claim,category,summary,reference))
            return True

    def revoke(self,scope,claim):
        with closing(self.connect()) as db, db:
            return bool(db.execute("UPDATE coding_knowledge SET active=0 WHERE scope=? AND claim=? AND active=1",(scope,claim)).rowcount)

    def recall(self,project,query,*,max_bytes=6000,limit=12,language=None,domain=None):
        identifier(project)
        if type(limit) is not int or not 1<=limit<=64 or type(max_bytes) is not int or not 512<=max_bytes<=16000:
            raise ValueError("Invalid retrieval budget")
        if not isinstance(query,str) or len(query.encode())>2048: raise ValueError("Invalid query")
        terms=re.findall(r"[^\W_]+",query.lower(),flags=re.UNICODE)[:16]
        result={"trust":"data_only","truncated":False,"items":[]}
        encode=lambda:json.dumps(result,ensure_ascii=True,separators=(",",":"))
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            pairs=db.execute("SELECT language,domain FROM coding_profile_pair WHERE project=?",(project,)).fetchall()
            if not pairs: raise PermissionError("Unconfigured project")
            if language is not None: identifier(language)
            if domain is not None: identifier(domain)
            pairs=[(l,d) for l,d in pairs if (language is None or language==l) and (domain is None or domain==d)]
            if not pairs: raise PermissionError("Scope not authorized")
            if not terms: return encode()
            scopes={"global",self.scope("project",project=project)}
            for l,d in pairs:
                scopes.update((self.scope("language",language=l),self.scope("domain",domain=d),self.scope("combined",language=l,domain=d)))
            scopes=sorted(scopes)
            placeholders=",".join("?" for _ in scopes)
            match=" OR ".join('"'+t+'"' for t in terms)
            rows=db.execute(f"""SELECT k.scope,k.claim,k.category,k.summary,k.reference
                FROM coding_fts JOIN coding_knowledge k ON k.id=coding_fts.rowid
                WHERE coding_fts MATCH ? AND k.active=1 AND k.scope IN ({placeholders})
                ORDER BY bm25(coding_fts),k.id LIMIT ?""",(match,*scopes,limit*8+1))
            seen=set()
            for row in rows:
                # Dedup identical content only; distinct conflicting summaries stay visible.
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
