import asyncio
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from extensions.knowledge import CodingKnowledge

ROOT=Path(__file__).resolve().parents[1]

class TransportTests(unittest.TestCase):
    def test_stdio_roundtrip(self):
        async def run():
            with tempfile.TemporaryDirectory() as tmp:
                env=dict(os.environ,MEMORY_DB=str(Path(tmp)/"memory.sqlite3"),
                         MEMORY_AGENT="synthetic-admin",MEMORY_PROJECT="synthetic",MEMORY_ROLE="supervisor")
                catalogue=CodingKnowledge(env["MEMORY_DB"])
                catalogue.configure_pairs("synthetic",[("python","crypto"),("rust","crypto")])
                catalogue.publish_reviewed("language/python","guard","regression","synthetic guard","synthetic evidence")
                async with stdio_client(StdioServerParameters(command=sys.executable,args=[str(ROOT/"memory_server.py")],env=env,cwd=str(ROOT))) as (read,write):
                    async with ClientSession(read,write) as client:
                        await client.initialize()
                        tools={t.name:t for t in (await client.list_tools()).tools}
                        self.assertEqual(len(tools),10)
                        for tool in tools.values():
                            self.assertFalse({"agent","role","verified"} & set(tool.inputSchema.get("properties",{})))
                        mismatch=await client.call_tool("memory_bootstrap",{"project":"other"})
                        self.assertTrue(mismatch.isError)
                        result=await client.call_tool("knowledge_recall",{"query":"guard","language":"python"})
                        self.assertFalse(result.isError)
                        raw=result.structuredContent or result.content[0].text
                        if isinstance(raw,dict): raw=raw["result"]
                        self.assertEqual(json.loads(raw)["items"][0]["claim"],"guard")
                        result=await client.call_tool("memory_bootstrap",{"claim_key":"missing","history_before":0})
                        self.assertFalse(result.isError)
                        raw=result.structuredContent or result.content[0].text
                        if isinstance(raw,dict): raw=raw["result"]
                        self.assertEqual(json.loads(raw)["mode"],"history")
                        result=await client.call_tool("memory_bootstrap",{"claim_query":"missing","claim_before":0})
                        self.assertFalse(result.isError)
                        raw=result.structuredContent or result.content[0].text
                        if isinstance(raw,dict): raw=raw["result"]
                        self.assertEqual(json.loads(raw)["mode"],"claim_discovery")
                        denied=await client.call_tool("knowledge_recall",{"query":"guard","language":"mq4"})
                        self.assertTrue(denied.isError)
                        result=await client.call_tool("task_enqueue",{"task":"test","payload":"synthetic"})
                        self.assertFalse(result.isError)
                        result=await client.call_tool("task_claim",{})
                        self.assertFalse(result.isError)
                        claim=result.structuredContent or json.loads(result.content[0].text)
                        claim=claim.get("result",claim)
                        fence=claim["fence"]
                        result=await client.call_tool("checkpoint_save",{"task":"test","fence":fence,"event":"1","state":"step"})
                        self.assertFalse(result.isError)
                        result=await client.call_tool("task_complete",{"task":"test","fence":fence,"result":"done"})
                        self.assertFalse(result.isError)
                env["MEMORY_ROLE"]="worker"
                env["MEMORY_AGENT"]="synthetic-worker"
                async with stdio_client(StdioServerParameters(command=sys.executable,args=[str(ROOT/"memory_server.py")],env=env,cwd=str(ROOT))) as (read,write):
                    async with ClientSession(read,write) as client:
                        await client.initialize()
                        names={t.name for t in (await client.list_tools()).tools}
                        self.assertEqual(len(names),8)
                        self.assertNotIn("task_enqueue",names)
                        self.assertNotIn("task_watchdog",names)
        asyncio.run(run())
