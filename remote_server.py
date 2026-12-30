"""Experimental loopback-only MCP HTTP service behind a trusted TLS proxy."""
import os
import asyncio
from pathlib import Path
from contextvars import ContextVar
from starlette.responses import JSONResponse
from extensions.auth import AgentAuth
from extensions.rate_limit import Admission
from extensions.remote_dispatch import RemoteDispatch
from memory_server import build_server

credential = ContextVar("credential")
MAX_BODY = 131072

class RequestGateway:
    """Explicit forwarding; never accept caller-selected identity."""
    def __init__(self, dispatch):
        self.dispatch=dispatch

    @property
    def _identity(self):
        return self.dispatch.auth.authenticate(credential.get())

    def list_tools(self):
        return self.dispatch.list_tools(credential.get())

    def bootstrap(self,max_bytes=12000,max_claims=64,*,claim_key=None,effective_as_of=None,
                  history_before=None,history_query=None,claim_query=None,claim_before=None,project=None):
        return self.call("memory_bootstrap",locals())
    def observe(self,event_id,claim_key,value,claims=None,project=None):
        return self.call("memory_observe",locals())
    def recall_knowledge(self,query,max_bytes=6000,limit=12,language=None,domain=None,project=None):
        return self.call("knowledge_recall",locals())
    def claim(self,seconds=300,project=None):
        return self.call("task_claim",locals())
    def heartbeat(self,task,fence,seconds=300,project=None):
        return self.call("task_heartbeat",locals())
    def save_checkpoint(self,task,fence,event,state,project=None):
        return self.call("checkpoint_save",locals())
    def load_checkpoint(self,task,fence,project=None):
        return self.call("checkpoint_load",locals())
    def complete(self,task,fence,result,project=None):
        return self.call("task_complete",locals())
    def enqueue(self,task,payload,priority=0,project=None):
        return self.call("task_enqueue",locals())
    def watchdog(self,project=None):
        return self.call("task_watchdog",locals())
    def validation_batch(self,limit=2,cursor=0,project=None):
        return self.call("validation_batch",locals())
    def propose_resolution(self,batch_id,items,project=None):
        return self.call("propose_resolution",locals())
    def apply_resolution(self,proposal_id,project=None):
        return self.call("apply_resolution",locals())
    def memory_audit(self,cursor=0,limit=10,project=None):
        return self.call("memory_audit",locals())
    def scope_info(self):
        return self.call("scope_info",locals())
    def call(self,name,args):
        return self.dispatch.call(credential.get(),name,{k:v for k,v in args.items() if k!="self"})

class AuthMiddleware:
    def __init__(self,app,auth):
        self.app=app
        self.auth=auth
        self.admission=Admission()

    async def __call__(self,scope,receive,send):
        if scope["type"]!="http":
            return await self.app(scope,receive,send)
        if not self.admission.enter():
            return await JSONResponse({"error":"Busy"},status_code=503)(scope,receive,send)
        try:
            await self.handle(scope,receive,send)
        finally:
            self.admission.leave()

    async def handle(self,scope,receive,send):
        headers=scope.get("headers",[])
        async def reject(status):
            response=JSONResponse({"error":"Request rejected"},status_code=status)
            await response(scope,receive,send)
        if scope["path"]!="/mcp" or scope["method"]!="POST":
            return await reject(405)
        values=[v for k,v in headers if k==b"authorization"]
        if len(values)!=1 or not values[0].startswith(b"Bearer "):
            return await reject(401)
        try:
            token=values[0][7:].decode("ascii")
            principal=self.auth.authenticate(token)
        except (PermissionError,UnicodeError):
            return await reject(401)
        if not self.admission.allow(principal):
            return await JSONResponse({"error":"Rate limit"},status_code=429,headers={"Retry-After":"1"})(scope,receive,send)
        chunks=[]
        size=0
        deadline=asyncio.get_running_loop().time()+10
        while True:
            try:
                remaining=deadline-asyncio.get_running_loop().time()
                if remaining<=0:
                    return await reject(408)
                event=await asyncio.wait_for(receive(),timeout=min(5,remaining))
            except TimeoutError:
                return await reject(408)
            if event["type"]!="http.request":
                return
            body=event.get("body",b"")
            size+=len(body)
            if size>MAX_BODY or len(chunks)>=1024:
                return await reject(413)
            chunks.append(body)
            if not event.get("more_body",False):
                break
        payload=b"".join(chunks)
        delivered=False
        async def replay():
            nonlocal delivered
            if delivered:
                return await receive()
            delivered=True
            return {"type":"http.request","body":payload,"more_body":False}
        ctx=credential.set(token)
        try:
            await self.app(scope,replay,send)
        finally:
            credential.reset(ctx)

def create_app(memory_path,auth_path):
    auth=AgentAuth(auth_path)
    gateway=RequestGateway(RemoteDispatch(memory_path,auth))
    server=build_server(gateway,remote=True)
    return AuthMiddleware(server.streamable_http_app(),auth)

def main():
    import uvicorn
    os.umask(0o077)
    root=Path(__file__).resolve().parent
    paths=[Path(os.environ[k]) for k in ("MEMORY_DB","MEMORY_AUTH_DB")]
    if any(not p.is_absolute() or p.resolve().is_relative_to(root) for p in paths):
        raise ValueError("Runtime paths must be absolute and outside repository")
    if paths[0].resolve()==paths[1].resolve():
        raise ValueError("Separate credential database required")
    uvicorn.run(create_app(*paths),host="127.0.0.1",port=8769,access_log=False,proxy_headers=False)

if __name__=="__main__":
    main()
