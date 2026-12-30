"""Transport-independent authenticated dispatch. Not a public network listener."""
import inspect
from collections import OrderedDict
from threading import Lock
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
GUARDIAN_TOOLS={"memory_bootstrap":"bootstrap","knowledge_recall":"recall_knowledge",
    "validation_batch":"validation_batch","propose_resolution":"propose_resolution",
    "apply_resolution":"apply_resolution","memory_audit":"memory_audit"}
SUPERVISOR_TOOLS={"task_enqueue":"enqueue","task_watchdog":"watchdog"}

class RemoteDispatch:
    def __init__(self,path,auth):
        self.path=path
        self.auth=auth
        self._cache=OrderedDict()
        self._lock=Lock()

    def _gateway(self,principal):
        # Cache only immutable server-bound identities, never credentials or results.
        with self._lock:
            gateway=self._cache.get(principal)
            if gateway is None:
                gateway=Gateway(self.path,principal)
                self._cache[principal]=gateway
                if len(self._cache)>64:
                    self._cache.popitem(last=False)
            self._cache.move_to_end(principal)
            return gateway

    def list_tools(self,token):
        principal,info=self.auth.scope_info(token)
        if principal.role=="guardian":
            return sorted(GUARDIAN_TOOLS)
        return sorted(TOOLS.keys() | (SUPERVISOR_TOOLS.keys() if principal.role=="supervisor" else set())
                      | ({"scope_info"} if info["project_required"] else set()))

    def call(self,token,tool,arguments):
        if not isinstance(tool,str) or not isinstance(arguments,dict):
            raise ValueError("Invalid request")
        if tool=="scope_info":
            _,info=self.auth.scope_info(token)
            if arguments or not info["project_required"]:
                raise PermissionError("Tool not authorized")
            return info
        arguments=dict(arguments)
        principal=self.auth.authorize(token,arguments.pop("project",None))
        method=(GUARDIAN_TOOLS if principal.role=="guardian" else TOOLS).get(tool)
        if method is None and principal.role=="supervisor":
            method=SUPERVISOR_TOOLS.get(tool)
        if method is None:
            raise PermissionError("Tool not authorized")
        gateway=self._gateway(principal)
        handler=getattr(gateway,method)
        bound=inspect.signature(handler).bind(**arguments)
        return handler(*bound.args,**bound.kwargs)
