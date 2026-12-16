"""Separate fixture creation, runtime RSS and tokenizer measurements."""
import json
import resource
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from contextlib import closing

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from extensions.knowledge import CodingKnowledge
from extensions.gateway import Gateway, Principal

def fixture(path):
    k=CodingKnowledge(path)
    k.configure_pairs("synthetic",[("mq4","forex"),("python","crypto")])
    scopes=("global","language/mq4","domain/forex","combined/mq4/forex","project/synthetic","project/other","language/rust","domain/administration","combined/python/forex","language/python")
    with closing(k.connect()) as db, db:
        db.executemany("INSERT INTO coding_knowledge(scope,claim,category,summary,reference) VALUES(?,?,?,?,?)",
            ((scopes[(i//1000)%10],f"rule{i:06d}","regression",
              f"topic{i%1000:04d} synthetic guard checks bounds before indexing", "synthetic") for i in range(100000)))
    g=Gateway(path,Principal("fixture","synthetic","supervisor"))
    for i in range(160):
        value=(f"Rule {i}: validate bounds, verify input, handle errors and preserve state. " * 5)
        g.ledger.append("synthetic",str(i),f"rule{i}",value,"fixture",verified=True)
    g.fold.advance()

def runtime(path, output):
    from mcp.server.fastmcp import FastMCP
    from memory_server import build_server
    g=Gateway(path,Principal("worker","synthetic","worker"))
    server=build_server(g)
    assert isinstance(server,FastMCP)
    allowed={"global","language/mq4","domain/forex","combined/mq4/forex","project/synthetic"}
    timings=[]
    for i in range(100):
        start=time.perf_counter()
        raw=g.recall_knowledge(f"topic{i:04d}",language="mq4",domain="forex")
        timings.append((time.perf_counter()-start)*1000)
        items=json.loads(raw)["items"]
        assert items and all(x["scope"] in allowed for x in items)
    broad=[]
    for _ in range(20):
        start=time.perf_counter()
        raw=g.recall_knowledge("synthetic guard",language="mq4",domain="forex")
        broad.append((time.perf_counter()-start)*1000)
        assert all(x["scope"] in allowed for x in json.loads(raw)["items"])
    contexts={}
    for name,budget in (("normal",4500),("complex",12000)):
        raw=g.bootstrap(max_bytes=budget,max_claims=256)
        data=json.loads(raw)
        assert data["truncated"] and not data["stale"]
        assert 0.85*budget<=len(raw.encode())<=budget
        contexts[name]=raw
    Path(output).write_text(json.dumps(contexts),encoding="utf-8")
    print(json.dumps({"runtime_peak_rss_mib":round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,2),
        "narrow_p95_ms":round(sorted(timings)[94],3),"broad_p95_ms":round(sorted(broad)[18],3),
        "context_bytes":{k:len(v.encode()) for k,v in contexts.items()},
        "tokenizer_loaded":False},indent=2),flush=True)

def main():
    if len(sys.argv)>1:
        runtime(sys.argv[1],sys.argv[2])
        return
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/"fixture.sqlite3"
        output=Path(tmp)/"contexts.json"
        fixture(path)
        subprocess.run([sys.executable,__file__,str(path),str(output)],check=True)
        import tiktoken
        enc=tiktoken.get_encoding("o200k_base")
        contexts=json.loads(output.read_text())
        counts={k:len(enc.encode(v)) for k,v in contexts.items()}
        print(json.dumps({"saturated_bootstrap_tokens":counts,"tokenizer":"o200k_base"},indent=2))
        assert counts["normal"]<=1500 and counts["complex"]<=4000

if __name__=="__main__":
    main()
