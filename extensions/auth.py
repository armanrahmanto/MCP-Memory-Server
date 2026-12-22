"""Internal credential registry for a future authenticated transport.

Only trusted administrators provision or revoke credentials. Raw credentials
are returned once, never persisted. Transport must authenticate every request.
"""
import hashlib
import hmac
import secrets
import sqlite3
import time
from contextlib import closing
from extensions.gateway import Principal
from extensions.knowledge import identifier

class AgentAuth:
    def __init__(self,path):
        self.path=str(path)
        with closing(self.connect()) as db, db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("""CREATE TABLE IF NOT EXISTS agent_credentials(
                credential_id TEXT PRIMARY KEY, digest TEXT NOT NULL,
                agent TEXT NOT NULL, project TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('worker','supervisor')),
                expires INTEGER NOT NULL, revoked INTEGER NOT NULL DEFAULT 0
                CHECK(revoked IN (0,1)))""")
            db.execute("""CREATE TABLE IF NOT EXISTS guardian_credentials(
                credential_id TEXT PRIMARY KEY, digest TEXT NOT NULL,
                agent TEXT NOT NULL, project TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role='guardian'), expires INTEGER NOT NULL,
                revoked INTEGER NOT NULL DEFAULT 0 CHECK(revoked IN (0,1)))""")

    def connect(self):
        return sqlite3.connect(self.path,timeout=10)

    def issue(self,agent,project,role="worker",ttl=86400):
        identifier(agent)
        identifier(project)
        if role not in ("worker","supervisor","guardian"):
            raise ValueError("Invalid role")
        if type(ttl) is not int or not 60<=ttl<=2592000:
            raise ValueError("Invalid credential lifetime")
        cid=secrets.token_hex(16)
        secret=secrets.token_urlsafe(32)
        digest=hashlib.sha256(secret.encode("ascii")).hexdigest()
        with closing(self.connect()) as db, db:
            table="guardian_credentials" if role=="guardian" else "agent_credentials"
            db.execute(f"INSERT INTO {table} VALUES(?,?,?,?,?,?,0)",
                       (cid,digest,agent,project,role,int(time.time())+ttl))
        return cid+"."+secret

    def authenticate(self,token):
        denied=PermissionError("Invalid or expired credential")
        if not isinstance(token,str) or len(token)>128 or not token.isascii():
            raise denied
        cid,sep,secret=token.partition(".")
        if not sep or len(cid)!=32 or len(secret)!=43:
            raise denied
        digest=hashlib.sha256(secret.encode("ascii")).hexdigest()
        with closing(self.connect()) as db:
            row=db.execute("""SELECT digest,agent,project,role,expires,revoked
                FROM agent_credentials WHERE credential_id=?""",(cid,)).fetchone()
            if row is None:
                row=db.execute("""SELECT digest,agent,project,role,expires,revoked
                    FROM guardian_credentials WHERE credential_id=?""",(cid,)).fetchone()
        expected=row[0] if row else "0"*64
        valid=hmac.compare_digest(digest,expected)
        if not row or not valid or row[5] or row[4]<=int(time.time()):
            raise denied
        return Principal(row[1],row[2],row[3],cid if row[3]=="guardian" else None)

    def revoke(self,credential_id):
        if not isinstance(credential_id,str) or len(credential_id)!=32:
            raise ValueError("Invalid credential identifier")
        with closing(self.connect()) as db, db:
            return bool(sum(db.execute(f"UPDATE {table} SET revoked=1 WHERE credential_id=? AND revoked=0",
                                   (credential_id,)).rowcount for table in ("agent_credentials","guardian_credentials")))
