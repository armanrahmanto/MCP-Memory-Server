"""Synthetic benchmark, Linux hosted runner. No private data or production access."""
import json
import resource
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from extensions.knowledge import CodingKnowledge
from extensions.gateway import Gateway, Principal
from contextlib import closing
import tiktoken

def main():
    enc=tiktoken.get_encoding("o200k_base")
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/"benchmark.sqlite3"
        k=CodingKnowledge(path)
        k.configure_pairs("synthetic",[("mq4","forex"),("mq5","forex"),("python","crypto")])
        scopes=["global","language/mq4","domain/forex","combined/mq4/forex","project/synthetic",
                "language/rust","domain/administration","combined/mq4/crypto","project/other","language/mq5"]
        allowed=set(scopes[:5])
        # Bulk fixture loading only: no claim of production publication throughput.
        start=time.perf_counter()
        with closing(k.connect()) as db, db:
            db.executemany("""INSERT INTO coding_knowledge(scope,claim,category,summary,reference)
                VALUES(?,?,?,?,?)""",
                ((scope,f"rule{i:05d}","regression",
                  f"topic{i%1000:04d} synthetic guard validates bounds before access scenario {i}",
                  "synthetic-evidence") for i in range(100000)
                 for scope in [scopes[(i//1000)%10]]))
        load_seconds=time.perf_counter()-start
        latencies=[]
        counts=[]
        token_counts=[]
        full_counts=[]
        relevant=total=0
        for j in range(100):
            topic=f"topic{j*9:04d}"
            start=time.perf_counter()
            raw=k.recall("synthetic",topic,language="mq4",domain="forex")
            latencies.append((time.perf_counter()-start)*1000)
            items=json.loads(raw)["items"]
            assert items and len(items)<=12 and len(raw.encode())<=6000
            assert all(x["scope"] in allowed for x in items), "Scope leakage"
            relevant+=sum(topic in x["summary"] for x in items)
            total+=len(items)
            counts.append(len(raw.encode()))
            token_counts.append(len(enc.encode(raw)))
            with closing(k.connect()) as db:
                rows=db.execute("""SELECT scope,claim,category,summary,reference FROM coding_knowledge
                    WHERE scope IN (?,?,?,?,?) AND summary LIKE ?""",(*sorted(allowed),"%"+topic+"%")).fetchall()
            full=json.dumps([dict(zip(("scope","claim","category","summary","reference"),r)) for r in rows],separators=(",",":"))
            full_counts.append(len(enc.encode(full)))
        g=Gateway(path,Principal("synthetic-worker","synthetic","worker"))
        for i in range(30):
            g.ledger.append("synthetic",f"e{i}",f"rule{i}","synthetic verified project rule with bounds checks","fixture",verified=True)
        normal=g.bootstrap(max_bytes=4500)
        complex_context=g.bootstrap(max_bytes=12000)
        # Broad query tests ranking cost on large matching candidate sets.
        broad=[]
        for _ in range(10):
            start=time.perf_counter()
            raw=k.recall("synthetic","synthetic guard",language="mq4",domain="forex")
            broad.append((time.perf_counter()-start)*1000)
            assert all(x["scope"] in allowed for x in json.loads(raw)["items"])
        p95=lambda xs:round(sorted(xs)[(95*len(xs)+99)//100-1],3)
        metrics={"records":100000,"fixture_load_seconds":round(load_seconds,3),
                 "queries":100,"precision":relevant/total,"scope_leakage":0,
                 "narrow_p95_ms":p95(latencies),"broad_p95_ms":p95(broad),
                 "max_retrieval_bytes":max(counts),"max_retrieval_tokens":max(token_counts),
                 "mean_retrieval_tokens":round(sum(token_counts)/len(token_counts),2),
                 "mean_unbounded_matching_tokens":round(sum(full_counts)/len(full_counts),2),
                 "normal_bootstrap_tokens":len(enc.encode(normal)),
                 "complex_bootstrap_tokens":len(enc.encode(complex_context)),
                 "peak_rss_mib":round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,2),
                 "tokenizer":"o200k_base","mcp_wire_overhead_included":False}
        print(json.dumps(metrics,indent=2),flush=True)
        assert metrics["precision"]>=0.95
        assert metrics["normal_bootstrap_tokens"]<=1500
        assert metrics["complex_bootstrap_tokens"]<=4000
        # Performance goals reported separately from correctness; hosted timing varies.
        print("Performance targets:",json.dumps({"narrow_p95_under_100ms":metrics["narrow_p95_ms"]<=100,
            "broad_p95_under_100ms":metrics["broad_p95_ms"]<=100,"rss_under_100mib":metrics["peak_rss_mib"]<=100}))

if __name__=="__main__":
    main()
