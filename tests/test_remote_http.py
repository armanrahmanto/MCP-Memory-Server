import asyncio
import json
import tempfile
import unittest
from pathlib import Path
import httpx
from extensions.auth import AgentAuth
from extensions.knowledge import CodingKnowledge
from remote_server import create_app

class RemoteHTTPTests(unittest.TestCase):
    def test_http_sessions(self):
        async def run():
            with tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp)
                auth=AgentAuth(root/"auth.sqlite3")
                k=CodingKnowledge(root/"memory.sqlite3")
                tokens=[]
                for project in ("origin","peer"):
                    k.configure(project,"mq4","forex")
                    k.publish_reviewed("project/"+project,project,"regression","synthetic bounds guard","fixture")
                    tokens.append(auth.issue("worker",project))
                from extensions.evidence import EvidenceLedger
                from extensions.memory_validity import migrate
                EvidenceLedger(root/"memory.sqlite3")
                migrate(root/"memory.sqlite3")
                guardian=auth.issue("guardian","origin","guardian")
                multi=auth.issue("multi-worker","origin")
                auth.grant_project(multi.split(".")[0],"peer")
                app=create_app(root/"memory.sqlite3",root/"auth.sqlite3")
                # Enter the underlying SDK application's lifespan explicitly.
                async with app.app.router.lifespan_context(app.app):
                    transport=httpx.ASGITransport(app=app)
                    async with httpx.AsyncClient(transport=transport,base_url="http://127.0.0.1:8769") as http:
                        async def rpc(token,method,params=None,request_id=1):
                            body={"jsonrpc":"2.0","id":request_id,"method":method}
                            if params is not None: body["params"]=params
                            response=await http.post("/mcp",json=body,headers={
                                "Authorization":"Bearer "+token,
                                "Accept":"application/json, text/event-stream",
                                "MCP-Protocol-Version":"2025-03-26"})
                            self.assertEqual(response.status_code,200,response.text)
                            return response.json()
                        for token in tokens:
                            init=await rpc(token,"initialize",{"protocolVersion":"2025-03-26",
                                "capabilities":{},"clientInfo":{"name":"synthetic","version":"1"}})
                            self.assertIn("result",init)
                        async def recall(i):
                            n=i%2
                            res=await rpc(tokens[n],"tools/call",{"name":"knowledge_recall",
                                "arguments":{"query":"bounds"}},request_id=i+2)
                            self.assertIn("result",res)
                            result=res["result"]
                            self.assertFalse(result.get("isError"),result)
                            raw=result.get("structuredContent",{}).get("result")
                            if raw is None: raw=result["content"][0]["text"]
                            self.assertEqual([x["claim"] for x in json.loads(raw)["items"]],
                                             ["origin" if n==0 else "peer"])
                        await asyncio.gather(*(recall(i) for i in range(20)))
                        listed=await rpc(multi,"tools/list")
                        self.assertIn("scope_info",{x["name"] for x in listed["result"]["tools"]})
                        info=await rpc(multi,"tools/call",{"name":"scope_info","arguments":{}})
                        raw=info["result"].get("structuredContent") or json.loads(info["result"]["content"][0]["text"])
                        self.assertEqual(raw["projects"],["origin","peer"])
                        async def multi_recall(i):
                            project=("origin","peer")[i%2]
                            res=await rpc(multi,"tools/call",{"name":"knowledge_recall",
                                "arguments":{"query":"bounds","project":project}},request_id=i+50)
                            self.assertFalse(res["result"].get("isError"),res)
                            raw=res["result"].get("structuredContent",{}).get("result") or res["result"]["content"][0]["text"]
                            self.assertEqual([x["claim"] for x in json.loads(raw)["items"]],[project])
                        await asyncio.gather(*(multi_recall(i) for i in range(20)))
                        for args in ({},{"project":"ungranted"}):
                            denied=await rpc(multi,"tools/call",{"name":"memory_bootstrap","arguments":args})
                            self.assertTrue("error" in denied or denied["result"].get("isError"))
                        auth.revoke_project(multi.split(".")[0],"peer")
                        denied=await rpc(multi,"tools/call",{"name":"memory_bootstrap","arguments":{"project":"peer"}})
                        self.assertTrue("error" in denied or denied["result"].get("isError"))
                        narrow=await rpc(tokens[0],"tools/call",{"name":"memory_bootstrap",
                            "arguments":{"claim_key":"missing","effective_as_of":"2026-01-01T00:00:00Z"}})
                        self.assertFalse(narrow["result"].get("isError"),narrow)
                        raw=narrow["result"].get("structuredContent",{}).get("result")
                        if raw is None: raw=narrow["result"]["content"][0]["text"]
                        self.assertEqual(json.loads(raw)["claims"],[])
                        history=await rpc(tokens[0],"tools/call",{"name":"memory_bootstrap",
                            "arguments":{"claim_key":"missing","history_before":0,"history_query":"test"}})
                        self.assertFalse(history["result"].get("isError"),history)
                        raw=history["result"].get("structuredContent",{}).get("result")
                        if raw is None: raw=history["result"]["content"][0]["text"]
                        self.assertEqual(json.loads(raw)["mode"],"history")
                        self.assertEqual(json.loads(raw)["items"],[])
                        discovery=await rpc(tokens[0],"tools/call",{"name":"memory_bootstrap",
                            "arguments":{"claim_query":"missing","claim_before":0}})
                        self.assertFalse(discovery["result"].get("isError"),discovery)
                        raw=discovery["result"].get("structuredContent",{}).get("result")
                        if raw is None: raw=discovery["result"]["content"][0]["text"]
                        self.assertEqual(json.loads(raw)["mode"],"claim_discovery")
                        for token,count in ((tokens[0],8),(guardian,6),(tokens[1],8)):
                            listed=await rpc(token,"tools/list")
                            names={x["name"] for x in listed["result"]["tools"]}
                            self.assertEqual(len(names),count)
                            self.assertEqual("validation_batch" in names,token==guardian)
                        captured=await rpc(tokens[0],"tools/call",{"name":"memory_observe",
                            "arguments":{"event_id":"synthetic","claim_key":"policy","value":"note"}})
                        self.assertFalse(captured["result"].get("isError"),captured)
                        leased=await rpc(guardian,"tools/call",{"name":"validation_batch","arguments":{}})
                        self.assertFalse(leased["result"].get("isError"),leased)
                        raw=leased["result"].get("structuredContent") or json.loads(leased["result"]["content"][0]["text"])
                        self.assertEqual(len(raw["items"]),1)
                        item=raw["items"][0]
                        proposed=await rpc(guardian,"tools/call",{"name":"propose_resolution","arguments":{
                            "batch_id":raw["batch_id"],"items":[{"seq":item["seq"],"revision":item["revision"],
                                "resolution":"accept","reference":"synthetic review"}]}})
                        self.assertFalse(proposed["result"].get("isError"),proposed)
                        applied=await rpc(guardian,"tools/call",{"name":"apply_resolution","arguments":{"proposal_id":raw["batch_id"]}})
                        self.assertFalse(applied["result"].get("isError"),applied)
                        for token,name,args in ((guardian,"memory_observe",{"event_id":"no","claim_key":"no","value":"no"}),
                            (tokens[0],"apply_resolution",{"proposal_id":raw["batch_id"]})):
                            blocked=await rpc(token,"tools/call",{"name":name,"arguments":args})
                            self.assertTrue("error" in blocked or blocked["result"].get("isError"))
                        denied=await rpc(tokens[0],"tools/call",{"name":"task_enqueue",
                            "arguments":{"task":"forbidden","payload":"fixture"}})
                        self.assertTrue("error" in denied or denied["result"].get("isError"))
                        auth.revoke(tokens[0].split(".")[0])
                        r=await http.post("/mcp",json={},headers={"Authorization":"Bearer "+tokens[0]})
                        self.assertEqual(r.status_code,401)
                        r=await http.post("/mcp",content=b"x"*131073,headers={"Authorization":"Bearer "+tokens[1]})
                        self.assertEqual(r.status_code,413)
                        r=await http.post("/mcp",json={})
                        self.assertEqual(r.status_code,401)
        asyncio.run(run())
