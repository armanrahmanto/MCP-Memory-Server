"""Compare historical memory quality and bounded retrieval on disposable DBs.
Run with --source pointing at a repository checkout. No production access.
"""
import argparse
import inspect
import json
import math
import resource
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path

A="2026-01-01T00:00:00Z"
B="2026-02-01T00:00:00Z"
C="2026-03-01T00:00:00Z"

def measure(fn, repeats):
    times=[]
    cpu=time.process_time()
    for i in range(repeats):
        start=time.perf_counter_ns()
        value=fn(i)
        times.append((time.perf_counter_ns()-start)/1e6)
    cpu=(time.process_time()-cpu)*1000/repeats
    times.sort()
    out=dict(p50_ms=round(times[math.ceil(repeats*.5)-1],3),
             p95_ms=round(times[math.ceil(repeats*.95)-1],3),cpu_ms=round(cpu,3))
    if isinstance(value,str):
        out["bytes"]=len(value.encode())
    return out

def run(rows,repeats):
    from extensions.gateway import Gateway, Principal
    from extensions.memory_validity import migrate
    from extensions.project_versions import supersede
    from extensions.review_queue import ReviewQueue
    from extensions.integrity import audit

    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/"synthetic.sqlite3"
        g=Gateway(path,Principal("worker","bench","worker"))
        g.knowledge.configure("bench","python","example")
        def add(event,key,value,claims=None,verified=True,project="bench"):
            g.ledger.append(project,event,key,value,"operator" if verified else "agent:worker",
                            claims=claims,verified=verified)
        def claim(subject,value,start=A,end=None):
            return dict(subject=subject,predicate="setting_value",object=value,polarity=True,
                        effective_from=start,effective_until=end)
        def bootstrap(**kw):
            raw=g.bootstrap(**kw)
            assert len(raw.encode())<=kw.get("max_bytes",12000)
            return json.loads(raw)
        def exact(key,when=None):
            return bootstrap(claim_key=key,effective_as_of=when)["claims"][0]
        add("legacy","buried.deployment","historical deployment note")
        migrate(path)
        add("old","policy","old narrative",[claim("server","A")])
        supersede(path,"bench","policy","next",expected_seq=2,value="new narrative",
                  reviewer="operator",reference="fixture correction",claim_update=claim("server","B",B))
        add("expiry","expiry","expired",[claim("expiry","X",A,B)])
        add("conflict1","conflict","one",[claim("shared","X")])
        add("conflict2","alias","two",[claim("shared","Y")])
        add("history","incident","old incident")
        seq=7
        for i in range(40):
            add("pending-"+str(i),"incident","UNTRUSTED",verified=False)
        ReviewQueue(g.ledger).decide("bench",8,"accepted","operator","fixture")
        ReviewQueue(g.ledger).decide("bench",9,"rejected","operator","fixture")
        add("pending-policy","policy","UNTRUSTED",[claim("server","poison",B)],False)
        add("peer","buried.deployment","PEER_ONLY",project="peer")
        add("pending-key","buried.pending","UNTRUSTED",verified=False)
        # Same mixed raw/typed distractors and ledger triggers in both revisions.
        with closing(g.ledger._connect()) as db, db:
            db.executemany("INSERT INTO evidence(project,event_id,claim_key,value,source,verified) "
                "VALUES('bench',?,?,?,'fixture',1)",
                ((f"noise-{i}",f"noise.{i}",f"unrelated setting {i}") for i in range(rows)))
            db.execute("""INSERT INTO claim_version(evidence_seq,project,subject,predicate,qualifier,
                object,polarity,effective_from)
                SELECT seq,project,claim_key,'setting_value','',CAST(seq AS TEXT),1,
                '2026-01-01T00:00:00.000000+00:00' FROM evidence
                WHERE project='bench' AND event_id GLOB 'noise-*' AND seq%10=0""")
        add("recent","recent.deployment","current deployment note")
        while g.fold.advance(1000)["processed"]:
            pass
        old=exact("policy",A)["temporal"][0]
        current=exact("policy",B)
        broad=bootstrap()
        legacy=exact("buried.deployment")
        peer=Gateway(path,Principal("worker","isolated","worker"))
        quality=dict(
            past_value=old["object"]=="A",
            current_value=current["temporal"][0]["object"]=="B",
            expiry=exact("expiry",B)["status"]=="no_current_claim",
            cross_key_conflict=exact("conflict",A)["status"]=="conflict",
            pending_no_truth_escalation=current["pending"] and current["temporal"][0]["object"]=="B",
            legacy_as_of_unknown=exact("buried.deployment",A)["status"]=="temporal_unknown",
            unknown_project_empty=json.loads(peer.bootstrap(claim_key="policy"))["claims"]==[],
            broad_no_raw_poison="UNTRUSTED" not in json.dumps(broad) and "PEER_ONLY" not in json.dumps(broad),
            source_interval=old.get("effective_until")=="2026-02-01T00:00:00.000000+00:00",
            source_validation_label=old.get("validation_state")=="ledger_verified",
            legacy_validation_label=legacy.get("validation_state")=="legacy_unknown",
        )
        g.observe("replay","replay","fixture",claims=[claim("replay","X")])
        for name,args in (("replay_omitted",{}),("replay_empty",dict(claims=[]))):
            try:
                g.observe("replay","replay","fixture",**args)
            except ValueError:
                quality[name]=True
            else:
                quality[name]=False
        g.fold.advance()
        metrics=dict(broad=measure(lambda _:g.bootstrap(),repeats),
                     narrow=measure(lambda _:g.bootstrap(claim_key="policy"),repeats),
                     as_of=measure(lambda _:g.bootstrap(claim_key="policy",effective_as_of=A),repeats))
        result=dict(rows=rows,repeats=repeats,quality=quality,metrics=metrics,
                    broad_contains_buried=any(x["key"]=="buried.deployment" for x in broad["claims"]))
        supported=inspect.signature(g.bootstrap).parameters
        if "history_before" in supported:
            def walk_history(key):
                before=0
                items=[]
                calls=0
                total=0
                while before is not None:
                    raw=g.bootstrap(claim_key=key,history_before=before,max_bytes=2048)
                    page=json.loads(raw)
                    assert len(raw.encode())<=2048 and page["examined"]<=32
                    calls+=1
                    total+=len(raw.encode())
                    items.extend(page["items"])
                    nxt=page["next_before"]
                    assert nxt is None or before==0 or nxt<before
                    before=nxt
                return items,calls,total
            incident,calls,total=walk_history("incident")
            policy,_,_=walk_history("policy")
            quality["history_pending_isolation"]=[x["seq"] for x in incident]==[seq]
            quality["history_decision_receipt"]=policy[0].get("receipt",{}).get("previous_verified_seq")==2
            quality["history_old_interval"]=policy[1]["temporal"][0]["effective_until"]=="2026-02-01T00:00:00.000000+00:00"
            quality["history_legacy_unknown"]=bootstrap(claim_key="buried.deployment",history_before=0)["items"][0]["recorded_at"] is None
            result["history_walk"]=dict(calls=calls,bytes=total)
            metrics["history_page"]=measure(lambda _:g.bootstrap(claim_key="policy",history_before=0),repeats)
        else:
            for k in ("history_pending_isolation","history_decision_receipt","history_old_interval","history_legacy_unknown"):
                quality[k]=None
        if "claim_query" in supported:
            before=0
            found=[]
            calls=0
            total=0
            start=time.perf_counter()
            while before is not None:
                raw=g.bootstrap(claim_query="deployment",claim_before=before,max_bytes=1024)
                page=json.loads(raw)
                assert len(raw.encode())<=1024 and page["examined"]<=32 and not page["stale"]
                calls+=1
                total+=len(raw.encode())
                found.extend(x["key"] for x in page["items"])
                nxt=page["next_before"]
                assert nxt is None or before==0 or nxt<before
                before=nxt
                assert calls<=math.ceil((rows+100)/32)
            quality["discovery_complete_scoped"]=found==["recent.deployment","buried.deployment"]
            result["discovery_walk"]=dict(calls=calls,bytes=total,wall_ms=round((time.perf_counter()-start)*1000,3),found=len(found))
            metrics["discovery_page"]=measure(lambda _:g.bootstrap(claim_query="deployment",max_bytes=1024),repeats)
        else:
            quality["discovery_complete_scoped"]=None
        metrics["typed_observe"]=measure(lambda i:g.observe("write-"+str(i),"write-"+str(i),"fixture",
            claims=[claim("write-"+str(i),i)]),repeats)
        while g.fold.advance(1000)["processed"]:
            pass
        quality["audit"]=audit(path)["ok"]
        with closing(g.ledger._connect()) as db:
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        result["db_bytes"]=path.stat().st_size
        result["peak_rss_mib"]=round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,2)
        return result

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--source",type=Path,required=True)
    p.add_argument("--rows",type=int,choices=(1000,10000),default=10000)
    p.add_argument("--repeats",type=int,default=50)
    a=p.parse_args()
    if not 10<=a.repeats<=100:
        p.error("repeats must be 10..100")
    sys.path.insert(0,str(a.source.resolve()))
    print(json.dumps(run(a.rows,a.repeats),sort_keys=True))
