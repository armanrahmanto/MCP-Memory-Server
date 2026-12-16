"""Trusted maintenance API. Keep snapshots outside public repositories."""
import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

def digest(path):
    with open(path,"rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()

def check(path):
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro",uri=True)) as db:
        if db.execute("PRAGMA integrity_check").fetchall()!=[("ok",)]:
            raise ValueError("Database integrity check failed")

def snapshot(source,destination):
    source=Path(source).resolve(strict=True)
    destination=Path(destination).absolute()
    if destination.exists():
        raise FileExistsError(destination)
    staging=Path(tempfile.mkdtemp(prefix=".snapshot-",dir=destination.parent))
    try:
        target=staging/"database.sqlite3"
        with closing(sqlite3.connect(source.as_uri()+"?mode=ro",uri=True,timeout=10)) as src, closing(sqlite3.connect(target)) as dst:
            src.backup(dst,pages=128,sleep=0.05)
            dst.execute("PRAGMA journal_mode=DELETE")
        os.chmod(target,0o600)
        check(target)
        manifest={"version":1,"sha256":digest(target),"bytes":target.stat().st_size}
        (staging/"manifest.json").write_text(json.dumps(manifest),encoding="utf-8")
        os.chmod(staging/"manifest.json",0o600)
        for item in (target,staging/"manifest.json"):
            with item.open("rb") as stream:
                os.fsync(stream.fileno())
        fd=os.open(staging,os.O_RDONLY|os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        os.rename(staging,destination)
        fd=os.open(destination.parent,os.O_RDONLY|os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        return manifest
    finally:
        if staging.exists():
            shutil.rmtree(staging)

def validate(snapshot_dir):
    root=Path(snapshot_dir)
    target=root/"database.sqlite3"
    manifest=json.loads((root/"manifest.json").read_text(encoding="utf-8"))
    if manifest.get("version")!=1 or manifest.get("bytes")!=target.stat().st_size or manifest.get("sha256")!=digest(target):
        raise ValueError("Snapshot checksum mismatch")
    check(target)
    return manifest
