"""Offline credential recovery; never activate historical credentials."""
import os
import shutil
import sqlite3
import tempfile
from pathlib import Path
from contextlib import closing
from extensions.backup import validate,digest,check

def restore_auth(snapshot_dir,destination):
    manifest=validate(snapshot_dir)
    destination=Path(destination).absolute()
    for suffix in ("","-wal","-shm","-journal"):
        if os.path.lexists(str(destination)+suffix):
            raise FileExistsError(str(destination)+suffix)
    fd,name=tempfile.mkstemp(prefix=".auth-recovery-",dir=destination.parent)
    os.close(fd)
    stage=Path(name)
    try:
        shutil.copyfile(Path(snapshot_dir)/"database.sqlite3",stage)
        if digest(stage)!=manifest["sha256"]:
            raise ValueError("Snapshot changed during copy")
        with closing(sqlite3.connect(stage)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            revoked=db.execute("UPDATE agent_credentials SET revoked=1 WHERE revoked=0").rowcount
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='guardian_credentials'").fetchone():
                revoked+=db.execute("UPDATE guardian_credentials SET revoked=1 WHERE revoked=0").rowcount
        check(stage)
        with stage.open("rb") as stream:
            os.fsync(stream.fileno())
        os.link(stage,destination)
        fd=os.open(destination.parent,os.O_RDONLY|os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        return {"revoked":revoked,"requires_reissue":True}
    finally:
        stage.unlink(missing_ok=True)
