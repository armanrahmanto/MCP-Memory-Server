"""Transport-independent authenticated dispatch. Not a public network listener."""
import inspect
from extensions.gateway import Gateway

TOOLS={
    "memory_bootstrap":"bootstrap",
    "memory_observe":"observe",
    "knowledge_recall":"recall_knowledge",
    "task_claim":"claim",
    "task_heartbeat":"heartbeat",
    "checkpoint_save":"save_checkpoint",
    "checkpoint_load":"load_checkpoint",
    "task_complete":"complete",
}
SUPERVISOR_TOOLS={"task_enqueue":"enqueue","task_watchdog":"watchdog"}

class RemoteDispatch:
    def __init__(self,path,auth):
        self.path=path
        self.auth=auth

    def list_tools(self,token):
        principal=self.auth.authenticate(token)
        return sorted(TOOLS.keys() | (SUPERVISOR_TOOLS.keys() if principal.role=="supervisor" else set()))

    def call(self,token,tool,arguments):
        principal=self.auth.authenticate(token)
        if not isinstance(tool,str) or not isinstance(arguments,dict):
            raise ValueError("Invalid request")
        method=TOOLS.get(tool)
        if method is None and principal.role=="supervisor":
            method=SUPERVISOR_TOOLS.get(tool)
        if method is None:
            raise PermissionError("Tool not authorized")
        gateway=Gateway(self.path,principal)
        handler=getattr(gateway,method)
        bound=inspect.signature(handler).bind(**arguments)
        return handler(*bound.args,**bound.kwargs)
