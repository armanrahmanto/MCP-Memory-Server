"""Synthetic Linux CI benchmark; no production data."""
import json
import resource
import sqlite3
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from extensions.evidence import EvidenceLedger
from extensions.fold import MemoryFold

def main():
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/"memory.sqlite3"
        ledger=EvidenceLedger(path)
        with closing(sqlite3.connect(path)) as db, db:
            db.executemany("INSERT INTO evidence(project,event_id,claim_key,value,source,verified) VALUES(?,?,?,?,?,0)",
                ((f"p{i%16}",f"seed-{i}",f"claim-{i}","synthetic","agent:seed") for i in range(100000)))
        def write(i):
            start=time.perf_counter()
            assert ledger.append(f"p{i%16}",f"write-{i}",f"claim-{i}","synthetic","agent:worker")
            return (time.perf_counter()-start)*1000
        start=time.perf_counter()
        cpu=time.process_time()
        with ThreadPoolExecutor(max_workers=16) as pool:
            latency=sorted(pool.map(write,range(1600)))
        elapsed=time.perf_counter()-start
        cpu_used=time.process_time()-cpu
        with closing(sqlite3.connect(path)) as db:
            assert db.execute("PRAGMA integrity_check").fetchone()[0]=="ok"
            assert db.execute("SELECT COUNT(*) FROM evidence").fetchone()[0]==101600
            expected=db.execute("SELECT project,source,COUNT(*) FROM evidence WHERE verified=0 AND source LIKE 'agent:%' GROUP BY project,source").fetchall()
            assert db.execute("SELECT project,source,n FROM observation_count WHERE scope=2 ORDER BY project,source").fetchall()==expected
            assert db.execute("SELECT n FROM observation_count WHERE scope=0").fetchone()[0]==101600
            assert db.execute("SELECT project,n FROM observation_count WHERE scope=1 ORDER BY project").fetchall()==db.execute("SELECT project,COUNT(*) FROM evidence GROUP BY project ORDER BY project").fetchall()
        fold=MemoryFold(ledger)
        start=time.perf_counter()
        total=0
        while True:
            batch=fold.advance(1000)
            total+=batch["processed"]
            if not batch["processed"]: break
        assert total==101600
        print(json.dumps({"seed_evidence":100000,"writes":1600,"workers":16,
            "write_seconds":elapsed,"cpu_seconds":cpu_used,"writes_per_second":1600/elapsed,
            "p50_ms":latency[799],"p95_ms":latency[1519],"p99_ms":latency[1583],
            "fold_seconds":time.perf_counter()-start,"fold_events":total,
            "peak_rss_mib":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,
            "integrity":"ok","quota_reconciliation":"ok"},indent=2))
if __name__=="__main__":
    main()
