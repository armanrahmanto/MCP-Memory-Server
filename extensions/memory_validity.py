"""MV1: trusted offline migration of a disposable restored memory database.

No gateway registration, automatic migration, semantic validation or promotion.
"""
import sqlite3
from contextlib import closing
from pathlib import Path

from extensions.review_queue import install_review_schema
from extensions.restore import restore_memory
from extensions.atomic_claims import install as install_claims

from extensions.guardian_review import install as install_guardian

from extensions.legacy_extraction import install as install_legacy

SCHEMA_VERSION = 4


def migrate(path):
    """Install additive metadata atomically; retain raw evidence and reviews."""
    uri = Path(path).resolve(strict=True).as_uri() + "?mode=rw"
    with closing(sqlite3.connect(uri, uri=True, timeout=10)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS validity_migration(
            singleton INTEGER PRIMARY KEY CHECK(singleton=1),
            version INTEGER NOT NULL, legacy_high_water INTEGER NOT NULL)""")
        saved = db.execute("SELECT version,legacy_high_water FROM validity_migration").fetchone()
        if saved is not None:
            if saved[0] == 1:
                install_claims(db)
            if saved[0] in (1,2):
                install_guardian(db)
            if saved[0] in (1,2,3):
                install_legacy(db)
                db.execute("UPDATE validity_migration SET version=?",(SCHEMA_VERSION,))
                return dict(version=SCHEMA_VERSION, legacy_high_water=saved[1], created=True)
            if saved[0] != SCHEMA_VERSION:
                raise ValueError("Unsupported memory validity schema")
            return dict(version=saved[0], legacy_high_water=saved[1], created=False)

        high_water = db.execute("SELECT COALESCE(MAX(seq),0) FROM evidence").fetchone()[0]
        install_review_schema(db)
        db.execute("""CREATE TABLE evidence_metadata(
            evidence_seq INTEGER PRIMARY KEY REFERENCES evidence(seq),
            recorded_at TEXT NOT NULL, source_mode TEXT,
            source_role TEXT, run_id TEXT, source_kind TEXT, evidence_ref TEXT)""")
        # Covers every existing evidence write path, including trusted offline
        # imports and supersession; no historical timestamp or identity invented.
        db.execute("""CREATE TRIGGER validity_capture AFTER INSERT ON evidence
            BEGIN
                INSERT INTO evidence_metadata(evidence_seq,recorded_at)
                VALUES(NEW.seq,strftime('%Y-%m-%dT%H:%M:%fZ','now'));
            END""")
        # The existing review decision remains the single review authority.
        # verified is independent from review state; accepted != verified.
        db.execute("""CREATE VIEW evidence_validity AS
            SELECT e.seq,e.project,e.verified,m.recorded_at,m.source_mode,
                m.source_role,m.run_id,m.source_kind,m.evidence_ref,
                CASE WHEN r.decision IS NOT NULL THEN r.decision
                     WHEN e.seq<=v.legacy_high_water THEN 'legacy_unknown'
                     WHEN e.verified=0 THEN 'pending'
                     ELSE 'verified' END AS validation_state
            FROM evidence e CROSS JOIN validity_migration v
            LEFT JOIN evidence_metadata m ON m.evidence_seq=e.seq
            LEFT JOIN observation_review r ON r.seq=e.seq""")
        install_claims(db)
        install_guardian(db)
        install_legacy(db)
        db.execute("INSERT INTO validity_migration VALUES(1,?,?)",
                   (SCHEMA_VERSION, high_water))
        return dict(version=SCHEMA_VERSION, legacy_high_water=high_water, created=True)


def prepare(snapshot_dir, destination):
    """Restore to a new path first; never migrate or overwrite the source."""
    restored = restore_memory(snapshot_dir, destination)
    return dict(restored=restored, migration=migrate(destination))


def pending_count(path):
    """Offline aggregate only; exact ReviewQueue eligibility, not total unverified."""
    uri = Path(path).resolve(strict=True).as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=10)) as db:
        db.execute("PRAGMA query_only=ON")
        return db.execute("""SELECT COUNT(*) FROM evidence e
            LEFT JOIN observation_review r ON r.seq=e.seq
            WHERE e.verified=0 AND e.source LIKE 'agent:%' AND r.seq IS NULL""").fetchone()[0]
