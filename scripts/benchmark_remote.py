"""Measure in-process MCP HTTP workload; no production data or network."""
import asyncio
import json
import resource
import tempfile
import time
from pathlib import Path
import httpx
from extensions.auth import AgentAuth
from extensions.knowledge import CodingKnowledge
from remote_server import create_app

async def main():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        auth=AgentAuth(root/"auth.sqlite3")
        k=CodingKnowledge(root/"memory.sqlite3")
        tokens=[]
        for i in range(16):
            project=f"project-{i}"
            k.configure(project,"python","crypto")
            k.publish_reviewed("project/"+project,project,"regression","synthetic bounds guard","fixture")
            tokens.append(auth.issue("worker",project))
        app=create_app(root/"memory.sqlite3",root/"auth.sqlite3")
        async with app.app.router.lifespan_context(app.app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                         base_url="http://127.0.0.1:8769") as http:
                async def request(i):
                    n=i%16
                    start=time.perf_counter()
                    r=await http.post("/mcp",headers={"Authorization":"Bearer "+tokens[n],
                        "Accept":"application/json, text/event-stream",
                        "MCP-Protocol-Version":"2025-03-26"},json={"jsonrpc":"2.0","id":i+1,
                        "method":"tools/call","params":{"name":"knowledge_recall",
                        "arguments":{"query":"bounds"}}})
                    elapsed=(time.perf_counter()-start)*1000
                    r.raise_for_status()
                    result=r.json()["result"]
                    assert not result.get("isError"),result
                    raw=result.get("structuredContent",{}).get("result")
                    if raw is None: raw=result["content"][0]["text"]
                    assert [x["claim"] for x in json.loads(raw)["items"]]==[f"project-{n}"]
                    return elapsed
                start=time.perf_counter()
                cpu=time.process_time()
                latencies=[]
                for offset in range(0,320,32):
                    latencies.extend(await asyncio.gather(*(request(i) for i in range(offset,offset+32))))
                elapsed=time.perf_counter()-start
                latencies.sort()
                print(json.dumps({"agents":16,"requests":320,"concurrency":32,
                    "wall_seconds":elapsed,"cpu_seconds":time.process_time()-cpu,
                    "requests_per_second":320/elapsed,"p50_ms":latencies[159],
                    "p95_ms":latencies[303],"p99_ms":latencies[316],
                    "peak_rss_mib":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,
                    "isolation_checks_passed":320},indent=2))
if __name__=="__main__":
    asyncio.run(main())
