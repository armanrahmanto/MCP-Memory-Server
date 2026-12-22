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
                        narrow=await rpc(tokens[0],"tools/call",{"name":"memory_bootstrap",
                            "arguments":{"claim_key":"missing","effective_as_of":"2026-01-01T00:00:00Z"}})
                        self.assertFalse(narrow["result"].get("isError"),narrow)
                        raw=narrow["result"].get("structuredContent",{}).get("result")
                        if raw is None: raw=narrow["result"]["content"][0]["text"]
                        self.assertEqual(json.loads(raw)["claims"],[])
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
