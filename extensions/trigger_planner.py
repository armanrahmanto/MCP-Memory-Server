"""Offline wake-up planner. No outbound network or Dot execution capability."""
import time
import uuid
from contextlib import closing
from extensions.knowledge import identifier

class TriggerPlanner:
    def __init__(self,queue,*,min_interval=120,hour_limit=2,day_limit=48,ack_timeout=600):
        for v,lo,hi in ((min_interval,120,86400),(hour_limit,1,30),(day_limit,1,720),(ack_timeout,120,3600)):
            if type(v) is not int or not lo<=v<=hi:
                raise ValueError("Invalid trigger policy")
        self.queue=queue
        self.min_interval=min_interval
        self.hour_limit=hour_limit
        self.day_limit=day_limit
        self.ack_timeout=ack_timeout
        with closing(queue._connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS trigger_control(
                singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                enabled INTEGER NOT NULL CHECK(enabled IN (0,1)))""")
            db.execute("INSERT OR IGNORE INTO trigger_control VALUES(1,0)")
            db.execute("""CREATE TABLE IF NOT EXISTS trigger_event(
                event TEXT PRIMARY KEY, project TEXT NOT NULL,
                created REAL NOT NULL, deadline REAL NOT NULL,
                state TEXT NOT NULL CHECK(state IN ('reserved','acknowledged','failed','expired','cancelled')))""")
            db.execute("CREATE INDEX IF NOT EXISTS trigger_created ON trigger_event(created)")
            db.execute("""CREATE TABLE IF NOT EXISTS trigger_execution(
                event TEXT PRIMARY KEY REFERENCES trigger_event(event),
                execution_id TEXT UNIQUE, state TEXT NOT NULL
                CHECK(state IN ('waiting','running','completed','reconciled')),
                updated REAL NOT NULL)""")
            # Old acknowledgements are ambiguous until independently reconciled.
            db.execute("""INSERT OR IGNORE INTO trigger_execution(event,state,updated)
                SELECT event,'waiting',created FROM trigger_event WHERE state='acknowledged'""")

    def enable(self,enabled):
        if type(enabled) is not bool:
            raise ValueError("Boolean required")
        with closing(self.queue._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if enabled and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='controller_state'").fetchone():
                if db.execute("SELECT 1 FROM controller_state").fetchone():
                    raise PermissionError("Direct instruction mode configured")
            db.execute("UPDATE trigger_control SET enabled=? WHERE singleton=1",(int(enabled),))
            if not enabled:
                db.execute("""INSERT OR IGNORE INTO trigger_execution(event,state,updated)
                    SELECT event,'waiting',? FROM trigger_event WHERE state='reserved'""",(time.time(),))
                db.execute("UPDATE trigger_event SET state='cancelled' WHERE state='reserved'")

    def reserve(self,project):
        identifier(project)
        with closing(self.queue._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            now=time.time()
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='controller_state'").fetchone():
                if db.execute("SELECT 1 FROM controller_state").fetchone():
                    return {"status":"disabled"}
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='project_control'").fetchone():
                policy=db.execute("SELECT state FROM project_control WHERE project=?",(project,)).fetchone()
                if policy is not None and policy[0]!="running":
                    return {"status":"disabled"}
            if not db.execute("SELECT enabled FROM trigger_control WHERE singleton=1").fetchone()[0]:
                return {"status":"disabled"}
            db.execute("""INSERT OR IGNORE INTO trigger_execution(event,state,updated)
                SELECT event,'waiting',? FROM trigger_event WHERE state='reserved' AND deadline<=?""",(now,now))
            db.execute("UPDATE trigger_event SET state='expired' WHERE state='reserved' AND deadline<=?",(now,))
            if db.execute("SELECT 1 FROM trigger_execution WHERE state IN ('waiting','running') LIMIT 1").fetchone():
                return {"status":"execution_unresolved"}
            if db.execute("SELECT 1 FROM trigger_event WHERE state='reserved' LIMIT 1").fetchone():
                return {"status":"awaiting_ack"}
            if db.execute("SELECT 1 FROM task_queue WHERE project=? AND status='leased' AND lease_until>? LIMIT 1",(project,now)).fetchone():
                return {"status":"busy"}
            if not db.execute("""SELECT 1 FROM task_queue WHERE project=? AND
                (status='queued' OR (status='leased' AND lease_until<=? AND fence<?)) LIMIT 1""",
                (project,now,self.queue.MAX_ATTEMPTS)).fetchone():
                return {"status":"idle"}
            last=db.execute("SELECT MAX(created) FROM trigger_event").fetchone()[0]
            if last is not None and now-last<self.min_interval:
                return {"status":"cooldown"}
            for seconds,limit in ((3600,self.hour_limit),(86400,self.day_limit)):
                n=db.execute("SELECT COUNT(*) FROM trigger_event WHERE created>?",(now-seconds,)).fetchone()[0]
                if n>=limit:
                    return {"status":"rate_limited"}
            event=uuid.uuid4().hex
            deadline=now+self.ack_timeout
            db.execute("INSERT INTO trigger_event VALUES(?,?,?,?,'reserved')",(event,project,now,deadline))
            return {"status":"reserved","event":event,"project":project,"deadline":deadline}

    def finish(self,project,event,*,acknowledged):
        """Trusted adapter only. Acknowledgement is not proof of execution."""
        identifier(project)
        if not isinstance(event,str) or len(event)!=32 or any(c not in "0123456789abcdef" for c in event):
            raise ValueError("Invalid reservation")
        if type(acknowledged) is not bool:
            raise ValueError("Boolean required")
        with closing(self.queue._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("SELECT state,deadline FROM trigger_event WHERE project=? AND event=?",(project,event)).fetchone()
            if row is None:
                raise ValueError("Unknown reservation")
            target="acknowledged" if acknowledged else "failed"
            if row[0]==target:
                return False
            if row[0]!="reserved" or row[1]<=time.time():
                raise ValueError("Reservation inactive")
            db.execute("UPDATE trigger_event SET state=? WHERE event=?",(target,event))
            if acknowledged:
                db.execute("INSERT INTO trigger_execution(event,state,updated) VALUES(?,'waiting',?)",(event,time.time()))
            return True

    def execution(self,project,event,execution_id,state):
        """Trusted adapter reports externally verified execution identity/status."""
        identifier(project)
        if not isinstance(execution_id,str) or not execution_id.strip() or len(execution_id.encode())>256:
            raise ValueError("Invalid execution identity")
        if state not in ("running","completed"):
            raise ValueError("Invalid execution status")
        with closing(self.queue._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("""SELECT x.execution_id,x.state FROM trigger_execution x
                JOIN trigger_event e ON e.event=x.event WHERE e.project=? AND e.event=?""",(project,event)).fetchone()
            if row is None:
                raise ValueError("Unknown acknowledged execution")
            if row==(execution_id,state):
                return False
            if row[1] not in ("waiting","running") or row[0] not in (None,execution_id):
                raise ValueError("Execution identity or lifecycle conflict")
            if state=="completed" and row[1]!="running":
                raise ValueError("Start must be verified first")
            if db.execute("SELECT 1 FROM trigger_execution WHERE execution_id=? AND event!=?",(execution_id,event)).fetchone():
                raise ValueError("Execution identity reused")
            db.execute("UPDATE trigger_execution SET execution_id=?,state=?,updated=? WHERE event=?",
                       (execution_id,state,time.time(),event))
            return True

    def reconcile(self,project,event,*,confirmed_inactive):
        """Trusted operator confirms no pending or running external execution."""
        identifier(project)
        if confirmed_inactive is not True:
            raise PermissionError("Independent reconciliation required")
        with closing(self.queue._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            return bool(db.execute("""UPDATE trigger_execution SET state='reconciled',updated=?
                WHERE event=? AND state IN ('waiting','running') AND EXISTS
                (SELECT 1 FROM trigger_event WHERE event=? AND project=?)""",
                (time.time(),event,event,project)).rowcount)
