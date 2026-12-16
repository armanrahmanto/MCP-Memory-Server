"""Reproducible stdlib-only upstream benchmark; no production data."""
import json
import resource
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "workspace"))
from agentmem.core import MemoryStore

def main():
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "synthetic.db"
        start = time.perf_counter()
        store = MemoryStore(str(db), embedding_dim=128)
        cold_ms = (time.perf_counter() - start) * 1000
        try:
            start = time.perf_counter()
            for offset in range(0, 10000, 500):
                rows = [{"content": f"recordcode{i:05d} synthetic regression check",
                         "tier": "learned", "namespace": f"project{i % 10}"}
                        for i in range(offset, offset + 500)]
                result = store.remember_batch(rows)
                assert result["imported"] == len(rows), result
            insert_seconds = time.perf_counter() - start
            durations = []
            hits = 0
            for j in range(100):
                i = (j * 97) % 10000
                query = f"recordcode{i:05d}"
                start = time.perf_counter()
                found = store.recall(query, limit=5, namespace=f"project{i % 10}")
                durations.append((time.perf_counter() - start) * 1000)
                hits += int(any(query in row["content"] for row in found))
                assert not store.recall(query, namespace=f"project{(i + 1) % 10}")
            assert hits == 100, hits
            # Verify identical text can exist independently in two namespaces.
            x = store.remember("synthetic cross namespace marker", namespace="alpha")
            y = store.remember("synthetic cross namespace marker", namespace="beta")
            assert x["id"] != y["id"]
            # Confirm archival remains reversible and permanent rules survive compaction.
            rule = store.remember("synthetic permanent rule", tier="core", namespace="alpha")
            old = store.remember("synthetic historical event", tier="episodic", namespace="alpha")
            store.db.execute("UPDATE memories SET created_at=0 WHERE id IN (?,?)", (rule["id"], old["id"]))
            store.db.commit()
            store.compact(namespace="alpha", tier="episodic", max_age_days=90)
            assert store.db.execute("SELECT archived FROM memories WHERE id=?", (rule["id"],)).fetchone()[0] == 0
            assert store.db.execute("SELECT archived FROM memories WHERE id=?", (old["id"],)).fetchone()[0] == 1
            assert store.unarchive(old["id"])["unarchived"]
            metrics = {"records": 10000, "mode": "FTS5 only", "cold_ms": round(cold_ms, 3),
                       "insert_seconds": round(insert_seconds, 3), "recall_at_5": hits / 100,
                       "p95_ms": round(sorted(durations)[94], 3),
                       "process_peak_rss_mib_linux": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 2)}
            print(json.dumps(metrics, indent=2))
        finally:
            store.close()

if __name__ == "__main__":
    main()
