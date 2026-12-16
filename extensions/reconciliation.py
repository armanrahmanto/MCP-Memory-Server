"""Trusted offline operator API; references require independent external review."""
from contextlib import closing
import time
from extensions.tasks import TaskQueue

class Reconciliation:
    def __init__(self,queue: TaskQueue):
        self.queue=queue
        with closing(queue._connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS task_reconciliation(
                project TEXT NOT NULL, event TEXT NOT NULL, task TEXT NOT NULL,
                fence INTEGER NOT NULL, decision TEXT NOT NULL, reviewer TEXT NOT NULL,
                reference TEXT NOT NULL, created REAL NOT NULL, PRIMARY KEY(project,event))""")

    def decide(self,project,task,event,fence,decision,reviewer,reference):
        self.queue._validate(project,task,event,reviewer,reference)
        if type(fence) is not int or fence<0 or decision not in ("done","queued","blocked"):
            raise ValueError("Invalid reconciliation decision")
        payload=(task,fence,decision,reviewer,reference)
        with closing(self.queue._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            old=db.execute("SELECT task,fence,decision,reviewer,reference FROM task_reconciliation WHERE project=? AND event=?",(project,event)).fetchone()
            if old is not None:
                if old!=payload:
                    raise ValueError("Reconciliation event collision")
                return False
            row=db.execute("SELECT status,fence FROM task_queue WHERE project=? AND task=?",(project,task)).fetchone()
            if row!=("blocked",fence):
                raise ValueError("Task state changed or not quarantined")
            if decision=="queued" and fence>=self.queue.MAX_ATTEMPTS:
                raise ValueError("Retry budget exhausted")
            db.execute("UPDATE task_queue SET status=?,owner=NULL,lease_until=NULL,result=? WHERE project=? AND task=?",
                       (decision,reference if decision=="done" else None,project,task))
            db.execute("INSERT INTO task_reconciliation VALUES(?,?,?,?,?,?,?,?)",
                       (project,event,*payload,time.time()))
            return True
