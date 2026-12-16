"""Fenced checkpoint history and bounded watchdog; trusted internal API."""
import time
from contextlib import closing
from extensions.tasks import TaskQueue

class Checkpoints:
    def __init__(self, queue: TaskQueue):
        self.queue = queue
        with closing(queue._connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS task_checkpoint(
                project TEXT NOT NULL, task TEXT NOT NULL, seq INTEGER NOT NULL,
                fence INTEGER NOT NULL, agent TEXT NOT NULL, event TEXT NOT NULL,
                state TEXT NOT NULL, created REAL NOT NULL,
                PRIMARY KEY(project,task,seq), UNIQUE(project,task,event))""")

    def save(self, project, agent, task, fence, event, state):
        self.queue._validate(project,agent,task,event,state)
        if type(fence) is not int or fence<1:
            raise ValueError("Invalid fence")
        with closing(self.queue._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            now=time.time()
            active=db.execute("""SELECT 1 FROM task_queue WHERE project=? AND task=?
                AND owner=? AND fence=? AND status='leased' AND lease_until>?""",
                (project,task,agent,fence,now)).fetchone()
            if not active:
                raise PermissionError("Inactive lease")
            old=db.execute("SELECT seq,fence,agent,state FROM task_checkpoint WHERE project=? AND task=? AND event=?",
                           (project,task,event)).fetchone()
            if old:
                if old[1:]!=(fence,agent,state):
                    raise ValueError("Checkpoint event collision")
                return old[0]
            seq=db.execute("SELECT COALESCE(MAX(seq),0)+1 FROM task_checkpoint WHERE project=? AND task=?",
                           (project,task)).fetchone()[0]
            db.execute("INSERT INTO task_checkpoint VALUES(?,?,?,?,?,?,?,?)",
                       (project,task,seq,fence,agent,event,state,now))
            return seq

    def load(self, project, agent, task, fence):
        self.queue._validate(project,agent,task)
        if type(fence) is not int or fence<1:
            raise ValueError("Invalid fence")
        with closing(self.queue._connect()) as db:
            db.execute("BEGIN")
            active=db.execute("""SELECT 1 FROM task_queue WHERE project=? AND task=?
                AND owner=? AND fence=? AND status='leased' AND lease_until>?""",
                (project,task,agent,fence,time.time())).fetchone()
            if not active:
                raise PermissionError("Inactive lease")
            row=db.execute("""SELECT seq,fence,agent,state FROM task_checkpoint
                WHERE project=? AND task=? ORDER BY seq DESC LIMIT 1""",(project,task)).fetchone()
            return dict(zip(("seq","fence","agent","state"),row)) if row else None

    def watchdog(self, project, *, max_attempts=5, limit=100):
        """Report expired leases and quarantine exhausted tasks; no external wake-up."""
        self.queue._validate(project)
        if type(max_attempts) is not int or not 1<=max_attempts<=100:
            raise ValueError("Invalid attempt limit")
        if type(limit) is not int or not 1<=limit<=1000:
            raise ValueError("Invalid batch limit")
        with closing(self.queue._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            rows=db.execute("""SELECT task,fence FROM task_queue WHERE project=?
                AND status='leased' AND lease_until<=? ORDER BY (fence>=?) DESC,lease_until,task LIMIT ?""",
                (project,time.time(),max_attempts,limit)).fetchall()
            quarantined=[]
            recoverable=[]
            for task,fence in rows:
                if fence>=max_attempts:
                    db.execute("UPDATE task_queue SET status='blocked',lease_until=NULL WHERE project=? AND task=?",(project,task))
                    quarantined.append(task)
                else:
                    recoverable.append(task)
            return {"recoverable":recoverable,"blocked":quarantined}
