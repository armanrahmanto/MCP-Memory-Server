"""Trusted offline recovery. Never replace an active database."""
import os
import shutil
import sqlite3
import tempfile
from pathlib import Path
from contextlib import closing
from extensions.backup import validate,digest
from extensions.integrity import audit

def restore_memory(snapshot_dir,destination):
    manifest=validate(snapshot_dir)
    destination=Path(destination).absolute()
    for suffix in ("","-wal","-shm","-journal"):
        if os.path.lexists(str(destination)+suffix):
            raise FileExistsError(str(destination)+suffix)
    fd,name=tempfile.mkstemp(prefix=".restore-",dir=destination.parent)
    os.close(fd)
    stage=Path(name)
    try:
        shutil.copyfile(Path(snapshot_dir)/"database.sqlite3",stage)
        if digest(stage)!=manifest["sha256"]:
            raise ValueError("Snapshot changed during copy")
        if not audit(stage)["ok"]:
            raise ValueError("Memory integrity audit failed")
        with closing(sqlite3.connect(stage)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            # All unfinished tasks need external reconciliation after rollback.
            quarantined=db.execute("""UPDATE task_queue SET status='blocked',owner=NULL,lease_until=NULL
                WHERE status IN ('queued','leased')""").rowcount
            db.execute("DELETE FROM task_agent")
            tables={row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "project_control" in tables:
                db.execute("UPDATE project_control SET state='stopped'")
            if "controller_state" in tables:
                # Snapshot rollback may hide later external sends. Never resume automatically.
                db.execute("UPDATE controller_state SET enabled=0,state='recovery_required'")
            if "trigger_control" in tables:
                db.execute("UPDATE trigger_control SET enabled=0")
                if "trigger_execution" in tables:
                    db.execute("""INSERT OR IGNORE INTO trigger_execution(event,state,updated)
                        SELECT event,'waiting',created FROM trigger_event WHERE state='reserved'""")
                db.execute("UPDATE trigger_event SET state='cancelled' WHERE state='reserved'")
        if not audit(stage)["ok"]:
            raise ValueError("Restored memory integrity audit failed")
        with stage.open("rb") as stream:
            os.fsync(stream.fileno())
        os.link(stage,destination)
        fd=os.open(destination.parent,os.O_RDONLY|os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        return {"quarantined":quarantined,"requires_reconciliation":True}
    finally:
        stage.unlink(missing_ok=True)
