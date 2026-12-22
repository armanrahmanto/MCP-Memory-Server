"""Internal gateway facade. Identity must be bound by an authenticated transport."""
from dataclasses import dataclass
from pathlib import Path
import logging
import json
from extensions.evidence import EvidenceLedger
from extensions.fold import MemoryFold
from extensions.context import ContextBuilder
from extensions.tasks import TaskQueue
from extensions.checkpoints import Checkpoints
from extensions.knowledge import CodingKnowledge

@dataclass(frozen=True)
class Principal:
    agent: str
    project: str
    role: str
    credential_id: str | None = None

class Gateway:
    def __init__(self, path, principal: Principal, *, alternate_index=None):
        if principal.role not in ("worker","supervisor","guardian"):
            raise PermissionError("Unknown role")
        TaskQueue._validate(principal.agent,principal.project)
        self._identity = principal
        self.ledger = EvidenceLedger(Path(path))
        self.fold = MemoryFold(self.ledger)
        self.context = ContextBuilder(self.fold)
        self.tasks = TaskQueue(path)
        self.checkpoints = Checkpoints(self.tasks)
        if principal.role!="guardian":
            self.tasks.register(principal.project,principal.agent)
        self.knowledge = CodingKnowledge(path)
        self._alternate_index = alternate_index

    def _supervisor(self):
        if self._identity.role != "supervisor":
            raise PermissionError("Supervisor required")

    def _worker(self):
        if self._identity.role=="guardian":
            raise PermissionError("Guardian cannot capture facts or operate tasks")

    def _guardian(self):
        from extensions.guardian_review import GuardianReview
        return GuardianReview(self.ledger,self._identity)

    def validation_batch(self,limit=2,cursor=0):
        return self._guardian().batch(limit,cursor)

    def propose_resolution(self,batch_id,items):
        return self._guardian().propose(batch_id,items)

    def apply_resolution(self,proposal_id):
        return self._guardian().apply(proposal_id)

    def memory_audit(self,cursor=0,limit=10):
        return self._guardian().audit(cursor,limit)

    def observe(self,event_id,claim_key,value,*,claims=None):
        self._worker()
        if isinstance(event_id,str) and event_id.startswith(("review:","supersede:")):
            raise PermissionError("Reserved review event namespace")
        p=self._identity
        return self.ledger.append(p.project,event_id,claim_key,value,"agent:"+p.agent,claims=claims,source_role=p.role)

    def bootstrap(self,max_bytes=12000,max_claims=64,*,claim_key=None,effective_as_of=None,
                  history_before=None,history_query=None,claim_query=None,claim_before=None):
        if history_before is None and history_query is None:
            self.fold.advance()
        return self.context.build(self._identity.project,max_bytes=max_bytes,max_claims=max_claims,
            claim_key=claim_key,effective_as_of=effective_as_of,history_before=history_before,history_query=history_query,
            claim_query=claim_query,claim_before=claim_before)

    def recall_knowledge(self,query,max_bytes=6000,limit=12,language=None,domain=None):
        # Always validate scope and limits through the authoritative engine first.
        options=dict(max_bytes=max_bytes,limit=limit,language=language,domain=domain)
        primary=self.knowledge.recall(self._identity.project,query,**options)
        if self._alternate_index is None or json.loads(primary)["items"]:
            return primary
        # Optional secondary search only on an empty primary result.
        try:
            alternate=self._alternate_index.recall(self._identity.project,query,**options)
            if not isinstance(alternate,str) or len(alternate.encode())>max_bytes:
                return primary
            return alternate
        except PermissionError:
            raise
        except Exception:
            logging.getLogger(__name__).warning("Optional retrieval index unavailable")
            return primary

    def enqueue(self,task,payload,priority=0):
        self._supervisor()
        return self.tasks.enqueue(self._identity.project,task,payload,priority)

    def claim(self,seconds=300):
        self._worker()
        p=self._identity
        return self.tasks.claim(p.project,p.agent,seconds)

    def heartbeat(self,task,fence,seconds=300):
        self._worker()
        p=self._identity
        return self.tasks.heartbeat(p.project,p.agent,task,fence,seconds)

    def save_checkpoint(self,task,fence,event,state):
        self._worker()
        p=self._identity
        return self.checkpoints.save(p.project,p.agent,task,fence,event,state)

    def load_checkpoint(self,task,fence):
        self._worker()
        p=self._identity
        return self.checkpoints.load(p.project,p.agent,task,fence)

    def complete(self,task,fence,result):
        self._worker()
        p=self._identity
        return self.tasks.complete(p.project,p.agent,task,fence,result)

    def watchdog(self):
        self._supervisor()
        return self.checkpoints.watchdog(self._identity.project)
