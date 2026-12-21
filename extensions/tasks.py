"""Trusted internal task coordination. Gateway must authenticate worker identity."""
import sqlite3
import time
from contextlib import closing
from pathlib import Path

class TaskQueue:
    MAX_ATTEMPTS = 5

    def __init__(self,path):
        self.path=str(Path(path))
        with closing(self._connect()) as db, db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("""CREATE TABLE IF NOT EXISTS task_agent(
                project TEXT NOT NULL, agent TEXT NOT NULL, heartbeat REAL NOT NULL,
                PRIMARY KEY(project,agent))""")
            db.execute("""CREATE TABLE IF NOT EXISTS task_queue(
                project TEXT NOT NULL, task TEXT NOT NULL, payload TEXT NOT NULL,
                priority INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'queued',
                owner TEXT, lease_until REAL, fence INTEGER NOT NULL DEFAULT 0,
                result TEXT, PRIMARY KEY(project,task))""")
            db.execute("CREATE INDEX IF NOT EXISTS task_claim ON task_queue(project,status,priority DESC,task)")

    def _connect(self):
        return sqlite3.connect(self.path,timeout=10)

    @staticmethod
    def _validate(*values):
        if any(not isinstance(v,str) or not v.strip() or len(v)>16384 for v in values):
            raise ValueError("Invalid task field")

    @staticmethod
    def _lease(seconds):
        if type(seconds) is not int or not 1<=seconds<=3600:
            raise ValueError("Invalid lease")

    def register(self,project,agent):
        self._validate(project,agent)
        with closing(self._connect()) as db, db:
            db.execute("INSERT INTO task_agent VALUES(?,?,?) ON CONFLICT(project,agent) DO UPDATE SET heartbeat=excluded.heartbeat",(project,agent,time.time()))

    def enqueue(self,project,task,payload,priority=0):
        self._validate(project,task,payload)
        if type(priority) is not int or not -1000<=priority<=1000:
            raise ValueError("Invalid priority")
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            old=db.execute("SELECT payload,priority FROM task_queue WHERE project=? AND task=?",(project,task)).fetchone()
            if old is not None:
                if old!=(payload,priority):
                    raise ValueError("Task identity collision")
                return False
            db.execute("INSERT INTO task_queue(project,task,payload,priority) VALUES(?,?,?,?)",(project,task,payload,priority))
            return True

    def claim(self,project,agent,seconds=300):
        self._validate(project,agent)
        self._lease(seconds)
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            now=time.time()
            if not db.execute("SELECT 1 FROM task_agent WHERE project=? AND agent=?",(project,agent)).fetchone():
                raise PermissionError("Unregistered agent")
            # Existing M12 projects remain compatible until explicitly controlled.
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='project_control'").fetchone():
                policy=db.execute("SELECT state FROM project_control WHERE project=?",(project,)).fetchone()
                if policy is not None and policy[0]!="running":
                    return None
            db.execute("UPDATE task_agent SET heartbeat=? WHERE project=? AND agent=?",(now,project,agent))
            db.execute("""UPDATE task_queue SET status='blocked',lease_until=NULL
                WHERE project=? AND status='leased' AND lease_until<=? AND fence>=?""",
                (project,now,self.MAX_ATTEMPTS))
            row=db.execute("""SELECT task,payload,fence FROM task_queue
                WHERE project=? AND (status='queued' OR (status='leased' AND lease_until<=?))
                ORDER BY priority DESC,task LIMIT 1""",(project,now)).fetchone()
            if row is None:
                return None
            task,payload,fence=row
            db.execute("UPDATE task_queue SET status='leased',owner=?,lease_until=?,fence=? WHERE project=? AND task=?",(agent,now+seconds,fence+1,project,task))
            return {"task":task,"payload":payload,"fence":fence+1,"lease_until":now+seconds}

    def heartbeat(self,project,agent,task,fence,seconds=300):
        self._validate(project,agent,task)
        self._lease(seconds)
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            now=time.time()
            updated=db.execute("""UPDATE task_queue SET lease_until=?
                WHERE project=? AND task=? AND owner=? AND fence=? AND status='leased' AND lease_until>?""",
                (now+seconds,project,task,agent,fence,now)).rowcount
            if updated:
                db.execute("UPDATE task_agent SET heartbeat=? WHERE project=? AND agent=?",(now,project,agent))
            return bool(updated)

    def complete(self,project,agent,task,fence,result):
        self._validate(project,agent,task,result)
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            return bool(db.execute("""UPDATE task_queue SET status='done',result=?,lease_until=NULL
                WHERE project=? AND task=? AND owner=? AND fence=? AND status='leased' AND lease_until>?""",
                (result,project,task,agent,fence,time.time())).rowcount)
