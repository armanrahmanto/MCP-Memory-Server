"""Explicitly stepped controller; no scheduler, live credentials or automatic retries."""
import sqlite3
import time
import uuid
from pathlib import Path
from extensions.project_control import ProjectControl
from extensions.tasks import TaskQueue
from contextlib import closing
from extensions.knowledge import identifier

class InstructionController:
    def __init__(self,path,ledger,mailer,*,project,agent,max_cycles=2,timeout=600,clock=time.time):
        identifier(project)
        identifier(agent)
        if type(max_cycles) is not int or not 1<=max_cycles<=100:
            raise ValueError("Invalid cycle limit")
        if type(timeout) is not int or not 30<=timeout<=86400:
            raise ValueError("Invalid timeout")
        self.path=str(path)
        if Path(path).resolve()!=Path(ledger.path).resolve():
            raise ValueError("Controller must share the authoritative memory database")
        self.control=ProjectControl(TaskQueue(path))
        self.ledger,self.mailer,self.clock=ledger,mailer,clock
        self.project,self.agent=project,agent
        self.max_cycles,self.timeout=max_cycles,timeout
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if ("trigger_control" in tables and db.execute("SELECT 1 FROM trigger_control WHERE enabled=1").fetchone()
                or "trigger_event" in tables and db.execute("SELECT 1 FROM trigger_event WHERE state='reserved'").fetchone()
                or "trigger_execution" in tables and db.execute("SELECT 1 FROM trigger_execution WHERE state IN ('waiting','running')").fetchone()):
                raise PermissionError("Queue wake-up mode is active or unresolved")
            db.execute("""CREATE TABLE IF NOT EXISTS controller_state(
                singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                project TEXT NOT NULL, agent TEXT NOT NULL,
                max_cycles INTEGER NOT NULL, timeout INTEGER NOT NULL,
                enabled INTEGER NOT NULL, cycles INTEGER NOT NULL,
                event TEXT, deadline REAL, state TEXT NOT NULL)""")
            db.execute("INSERT OR IGNORE INTO controller_state VALUES(1,?,?,?,?,0,0,NULL,NULL,'idle')",
                       (project,agent,max_cycles,timeout))
            if db.execute("SELECT project,agent,max_cycles,timeout FROM controller_state").fetchone()!=(project,agent,max_cycles,timeout):
                raise ValueError("Controller configuration mismatch")
            db.execute("INSERT OR IGNORE INTO project_control VALUES(?,'stopped')",(project,))

    def _connect(self):
        return sqlite3.connect(self.path,timeout=10)

    def status(self):
        with closing(self._connect()) as db:
            db.row_factory=sqlite3.Row
            return dict(db.execute("SELECT * FROM controller_state").fetchone())

    def _running(self,db):
        return db.execute("SELECT state FROM project_control WHERE project=?",(self.project,)).fetchone()==("running",)

    def enable(self):
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if not self._running(db):
                raise PermissionError("Project not running")
            if not db.execute("""UPDATE controller_state SET enabled=1
                WHERE state IN ('idle','verified','reconciled') AND cycles<max_cycles""").rowcount:
                raise ValueError("Unresolved or exhausted controller")

    def stop(self):
        with closing(self._connect()) as db, db:
            db.execute("UPDATE controller_state SET enabled=0")

    def reconcile(self,*,confirmed_inactive,observed_cycles):
        """Trusted local operator: reconcile external execution and consumed budget."""
        if confirmed_inactive is not True:
            raise PermissionError("Independent inactivity verification required")
        if type(observed_cycles) is not int or not 0<=observed_cycles<=self.max_cycles:
            raise ValueError("Invalid reconciled cycle count")
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("SELECT enabled,cycles,state FROM controller_state").fetchone()
            if row[0] or row[2] not in ("dispatching","waiting","uncertain","timeout","failed",
                                      "conflict","verification_failed","recovery_required"):
                raise ValueError("Stop unresolved controller before reconciliation")
            if observed_cycles<row[1]:
                raise ValueError("Reconciliation cannot reduce consumed budget")
            db.execute("""UPDATE controller_state SET cycles=?,state='reconciled',
                enabled=0 WHERE singleton=1""",(observed_cycles,))

    def send_next(self,instruction):
        if not isinstance(instruction,str) or not instruction.strip() or len(instruction.encode())>12000:
            raise ValueError("Invalid instruction")
        event=uuid.uuid4().hex
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if not self._running(db):
                raise PermissionError("Project not running")
            if not db.execute("""UPDATE controller_state SET event=?,deadline=?,state='dispatching',cycles=cycles+1
                WHERE enabled=1 AND cycles<max_cycles AND state IN ('idle','verified','reconciled')""",
                (event,self.clock()+self.timeout)).rowcount:
                raise PermissionError("Dispatch not permitted")
        # Durable reservation precedes external side effect. Crash/uncertainty blocks further sends.
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            enabled,state=db.execute("SELECT enabled,state FROM controller_state").fetchone()
            if not enabled or state!='dispatching' or not self._running(db):
                db.execute("UPDATE controller_state SET enabled=0,state='uncertain' WHERE event=? AND state='dispatching'",(event,))
                return {"event":event,"state":"uncertain"}
            try:
                result=self.mailer.send_instruction(self.project,event,instruction)
                if result.get("status")!="accepted_by_gmail":
                    raise ValueError("Unknown delivery status")
            except Exception:
                db.execute("UPDATE controller_state SET enabled=0,state='uncertain' WHERE event=?",(event,))
                return {"event":event,"state":"uncertain"}
            db.execute("UPDATE controller_state SET state='waiting' WHERE event=?",(event,))
        return {"event":event,"state":"waiting"}

    def poll(self,verify):
        snapshot=self.status()
        if not snapshot["enabled"] or snapshot["state"]!="waiting":
            return snapshot
        event=snapshot["event"]
        report=self.ledger.instruction_status(self.project,self.agent,event)
        marker=report["status"]
        if self.clock()>=snapshot["deadline"]:
            state="timeout"
        elif marker in ("failed","conflict"):
            state=marker
        elif marker=="completed":
            try:
                state="verified" if verify(event,report) is True else "verification_failed"
            except Exception:
                state="verification_failed"
        else:
            return self.status()
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""UPDATE controller_state SET state=?,enabled=CASE
                WHEN ?='verified' AND cycles<max_cycles THEN enabled ELSE 0 END
                WHERE event=? AND state='waiting' AND enabled=1""",(state,state,event))
        return self.status()
