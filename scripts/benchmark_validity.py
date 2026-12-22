"""Isolated synthetic MV benchmark, also runnable against the MV0 source.
Run with PYTHONPATH pointing to the exact checkout, --mode baseline/raw/typed.
No network, real memory, or production credentials.
"""
import argparse
import asyncio
import json
import math
import resource
import tempfile
import time
from contextlib import closing
from pathlib import Path

from extensions.gateway import Gateway, Principal


def measure(fn,count):
    times=[]
    cpu=time.process_time()
    for i in range(count):
        started=time.perf_counter_ns()
        result=fn(i)
        times.append((time.perf_counter_ns()-started)/1e6)
    cpu=time.process_time()-cpu
    times.sort()
    return dict(p50_ms=times[math.ceil(count*.5)-1],p95_ms=times[math.ceil(count*.95)-1],
                cpu_ms=1000*cpu/count),result


def rss():
    with open("/proc/self/status") as f:
        return int(next(x for x in f if x.startswith("VmRSS:")).split()[1])/1024


def assertion(subject,value):
    return dict(subject=subject,predicate="setting_value",object=value,polarity=True,
                effective_from="2026-01-01T00:00:00Z")


def run(n,mode,repeats,skip_schema=False):
    with tempfile.TemporaryDirectory() as directory:
        path=Path(directory)/"synthetic.sqlite3"
        g=Gateway(path,Principal("worker","bench","worker"))
        idle=rss()
        if mode!="baseline":
            from extensions.memory_validity import migrate
            migrate(path)
        # Identical verified raw history in all modes. Bulk seed excluded from
        # measured calls, but same triggers/indexes and real fold replay apply.
        with closing(g.ledger._connect()) as db, db:
            db.executemany("""INSERT INTO evidence(project,event_id,claim_key,value,source,verified)
                VALUES('bench',?,?,?,'fixture',1)""",
                ((f"event-{i}",f"key-{i}",f"synthetic current setting {i}") for i in range(n)))
            if mode=="typed":
                db.execute("""INSERT INTO claim_version(evidence_seq,project,subject,predicate,qualifier,
                    object,polarity,effective_from) SELECT seq,project,claim_key,'setting_value','',
                    CAST(seq AS TEXT),1,'2026-01-01T00:00:00.000000+00:00' FROM evidence""")
        while g.fold.advance(1000)["processed"]:
            pass
        for _ in range(3):
            g.bootstrap()
        def write(i):
            kw={"claims":[assertion("new-"+str(i),i)]} if mode=="typed" else {}
            return g.observe(f"new-{i}",f"new-{i}",f"synthetic pending {i}",**kw)
        ingest,_=measure(write,repeats)
        while g.fold.advance(1000)["processed"]:
            pass
        recall,response=measure(lambda _:g.bootstrap(),repeats)
        context=json.loads(response)
        assert not context["stale"] and len(response.encode())<=12000
        tools=None
        schema=None
        if not skip_schema:
            from memory_server import build_server
            tools=asyncio.run(build_server(g).list_tools())
            schema=json.dumps([t.model_dump(mode="json",exclude_none=True) for t in tools],
                              separators=(",",":"),ensure_ascii=True)
        out=dict(n=n,mode=mode,repeats=repeats,ingest=ingest,recall=recall,
                 response_bytes=len(response.encode()),claims_returned=len(context["claims"]),
                 response_truncated=context["truncated"],tool_count=len(tools) if tools is not None else None,
                 tool_schema_bytes=len(schema.encode()) if schema is not None else None,idle_rss_mib=idle,
                 peak_rss_mib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024)
        with closing(g.ledger._connect()) as db:
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        out["db_bytes"]=path.stat().st_size
        if mode=="typed":
            narrow,narrow_response=measure(lambda _:g.bootstrap(claim_key=f"key-{n-1}"),repeats)
            out["narrow_recall"]=narrow
            out["narrow_bytes"]=len(narrow_response.encode())
            from extensions.atomic_claims import candidates
            for i in range(4):
                g.observe(f"fixed-{i}","fixed", "fixture",claims=[assertion("fixed",i)])
            for i in range(80):
                g.observe(f"hot-{i}","hot","fixture",claims=[assertion("hot",i)])
            with closing(g.ledger._connect()) as db:
                fixed,hot=[db.execute("SELECT MIN(id) FROM claim_version WHERE project='bench' AND subject=?",(s,)).fetchone()[0] for s in ("fixed","hot")]
                out["candidate_plan"]=[r[3] for r in db.execute("""EXPLAIN QUERY PLAN SELECT id FROM claim_version
                    WHERE project='bench' AND subject='fixed' AND predicate='setting_value' AND qualifier='' AND id>0
                    ORDER BY id LIMIT 17""")]
                out["candidate"],found=measure(lambda _:candidates(db,"bench",fixed,limit=16),repeats)
                out["fixed_examined"]=found["examined"]
                hot_page=candidates(db,"bench",hot,limit=16)
                out["hot_examined"]=hot_page["examined"]
                out["hot_continuation"]=hot_page["next_after"] is not None
                assert out["fixed_examined"]==4 and out["hot_examined"]==16 and out["hot_continuation"]
            g.fold.advance(1000)
            hot_result=json.loads(g.bootstrap(claim_key="hot"))
            out["hot_retrieval"]=hot_result["claims"][0]["status"]
            assert out["hot_retrieval"]=="temporal_incomplete"
            from extensions.auth import AgentAuth
            from extensions.remote_dispatch import RemoteDispatch
            auth=AgentAuth(Path(directory)/"auth.sqlite3")
            token=auth.issue("guardian","bench","guardian")
            remote=RemoteDispatch(path,auth)
            def review(i):
                # Each pass looks at an independent observation; no global scan.
                batch=remote.call(token,"validation_batch",{"limit":1,"cursor":n+i})
                entry=batch["items"][0]
                pid=remote.call(token,"propose_resolution",{"batch_id":batch["batch_id"],
                    "items":[dict(seq=entry["seq"],revision=entry["revision"],resolution="contested",reference="fixture")]})["proposal_id"]
                receipt=remote.call(token,"apply_resolution",{"proposal_id":pid})
                assert receipt["deferred"]==[entry["seq"]]
                return len(json.dumps(batch,separators=(",",":")).encode())
            out["guardian_cycle"],out["guardian_batch_bytes"]=measure(review,min(10,repeats))
            out["guardian_calls_per_cycle"]=3
            out["guardian_tool_count"]=len(remote.list_tools(token))
            out["peak_rss_mib"]=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024
        return out


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--mode",choices=("baseline","raw","typed"),required=True)
    p.add_argument("--rows",type=int,choices=(1000,10000,100000),required=True)
    p.add_argument("--repeats",type=int,default=30)
    p.add_argument('--skip-tool-schema',action='store_true',help='SQLite-only benchmark without MCP SDK')
    a=p.parse_args()
    if not 10<=a.repeats<=100:
        p.error("repeats must be 10..100")
    print(json.dumps(run(a.rows,a.mode,a.repeats,a.skip_tool_schema),sort_keys=True))
