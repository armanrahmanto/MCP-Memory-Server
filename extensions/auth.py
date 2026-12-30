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
    MAX_PROJECTS=32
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
            db.execute("""CREATE TABLE IF NOT EXISTS credential_project_grant(
                credential_id TEXT NOT NULL REFERENCES agent_credentials(credential_id),
                project TEXT NOT NULL, PRIMARY KEY(credential_id,project))""")
            db.execute("""CREATE TABLE IF NOT EXISTS credential_project_audit(
                id INTEGER PRIMARY KEY, credential_id TEXT NOT NULL,
                project TEXT NOT NULL, action TEXT NOT NULL CHECK(action IN ('grant','revoke')),
                recorded_at INTEGER NOT NULL)""")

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

    def _lookup(self,token,include_projects=False):
        denied=PermissionError("Invalid or expired credential")
        if not isinstance(token,str) or len(token)>128 or not token.isascii():
            raise denied
        cid,sep,secret=token.partition(".")
        if not sep or len(cid)!=32 or len(secret)!=43:
            raise denied
        digest=hashlib.sha256(secret.encode("ascii")).hexdigest()
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            row=db.execute("""SELECT digest,agent,project,role,expires,revoked
                FROM agent_credentials WHERE credential_id=?""",(cid,)).fetchone()
            if row is None:
                row=db.execute("""SELECT digest,agent,project,role,expires,revoked
                    FROM guardian_credentials WHERE credential_id=?""",(cid,)).fetchone()
            expected=row[0] if row else "0"*64
            valid=hmac.compare_digest(digest,expected)
            if not row or not valid or row[5] or row[4]<=int(time.time()):
                raise denied
            projects=[]
            if include_projects and row[3]!="guardian":
                projects=[p[0] for p in db.execute("""SELECT project FROM credential_project_grant
                    WHERE credential_id=? ORDER BY project LIMIT ?""",(cid,self.MAX_PROJECTS+1))]
                if projects and (row[2] not in projects or len(projects)>self.MAX_PROJECTS):
                    raise PermissionError("Invalid project grants")
            return Principal(row[1],row[2],row[3],cid if row[3]=="guardian" else None),projects

    def authenticate(self,token):
        # Home identity only; admission cannot multiply by selected project.
        return self._lookup(token)[0]

    def scope_info(self,token):
        principal,projects=self._lookup(token,True)
        return principal,{"projects":projects or [principal.project],"project_required":bool(projects)}

    def authorize(self,token,project=None):
        principal,info=self.scope_info(token)
        if project is None:
            if info["project_required"]:
                raise PermissionError("Explicit project required")
            return principal
        if not isinstance(project,str) or project not in info["projects"]:
            raise PermissionError("Project not authorized")
        return Principal(principal.agent,project,principal.role,principal.credential_id)

    def grant_project(self,credential_id,project):
        """Trusted administration only; caller verifies project profile."""
        identifier(project)
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("""SELECT project FROM agent_credentials WHERE credential_id=?
                AND revoked=0 AND expires>?""",(credential_id,int(time.time()))).fetchone()
            if row is None or project==row[0]:
                raise PermissionError("Active worker/supervisor and additional project required")
            projects={p[0] for p in db.execute("SELECT project FROM credential_project_grant WHERE credential_id=?",(credential_id,))}
            if projects and row[0] not in projects:
                raise PermissionError("Invalid project grants")
            if len(projects|{row[0],project})>self.MAX_PROJECTS:
                raise ValueError("Project grant limit reached")
            db.executemany("INSERT OR IGNORE INTO credential_project_grant VALUES(?,?)",
                           [(credential_id,row[0]),(credential_id,project)])
            if project not in projects:
                db.execute("INSERT INTO credential_project_audit(credential_id,project,action,recorded_at) VALUES(?,?,?,?)",
                           (credential_id,project,"grant",int(time.time())))
            return project not in projects

    def revoke_project(self,credential_id,project):
        identifier(project)
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("SELECT project FROM agent_credentials WHERE credential_id=?",(credential_id,)).fetchone()
            if row is None or project==row[0]:
                raise PermissionError("Cannot revoke home project; revoke credential instead")
            # Retain home marker so explicit mode cannot silently become legacy.
            removed=bool(db.execute("DELETE FROM credential_project_grant WHERE credential_id=? AND project=?",
                                    (credential_id,project)).rowcount)
            if removed:
                db.execute("INSERT INTO credential_project_audit(credential_id,project,action,recorded_at) VALUES(?,?,?,?)",
                           (credential_id,project,"revoke",int(time.time())))
            return removed

    def revoke(self,credential_id):
        if not isinstance(credential_id,str) or len(credential_id)!=32:
            raise ValueError("Invalid credential identifier")
        with closing(self.connect()) as db, db:
            return bool(sum(db.execute(f"UPDATE {table} SET revoked=1 WHERE credential_id=? AND revoked=0",
                                   (credential_id,)).rowcount for table in ("agent_credentials","guardian_credentials")))
