"""Local service-user administration of reviewed memory. Never expose remotely."""
import argparse
import json
import os
import stat
from pathlib import Path
from extensions.project_ingest import import_reviewed
from extensions.project_versions import supersede
from extensions.knowledge import CodingKnowledge
from extensions.knowledge_versions import KnowledgeVersions
from extensions.review_queue import ReviewQueue
from extensions.evidence import EvidenceLedger

def read_manifest(path):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        st=os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.geteuid() or st.st_mode & 0o077:
            raise PermissionError("Private service-owned manifest required")
        raw=f.read(32769)
    if len(raw)>32768:
        raise ValueError("Manifest too large")
    data=json.loads(raw)
    if not isinstance(data,dict):
        raise ValueError("Object required")
    return data

def dispatch(path,action,record):
    if action=="import":
        return import_reviewed(path,record)
    if action=="project-supersede":
        return supersede(path,**record)
    if action=="knowledge-supersede":
        return KnowledgeVersions(CodingKnowledge(path)).supersede(**record)
    if action=="legacy-extract":
        from extensions.legacy_extraction import apply
        return apply(path,**record)
    if action=="guardian-rollback":
        from extensions.guardian_review import rollback
        return rollback(EvidenceLedger(path),**record)
    if action=="review":
        return ReviewQueue(EvidenceLedger(path)).decide(**record)
    raise ValueError("Unknown action")

def main():
    os.umask(0o077)
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--state",type=Path)
    sub=p.add_subparsers(dest="action",required=True)
    for action in ("import","project-supersede","knowledge-supersede","review","guardian-rollback","legacy-extract"):
        s=sub.add_parser(action)
        s.add_argument("--manifest",type=Path,required=True)
        s.add_argument("--confirm-reviewed",action="store_true",required=True)
    s=sub.add_parser("pending")
    s.add_argument("project")
    s.add_argument("--after",type=int,default=0)
    s.add_argument("--limit",type=int,default=50)
    legacy=sub.add_parser("legacy-page")
    legacy.add_argument("project")
    legacy.add_argument("--after",type=int,default=0)
    legacy.add_argument("--limit",type=int,default=2)
    legacy.add_argument("--claim-key")
    legacy.add_argument("--seq",type=int,help="Inspect one complete legacy source; no page selectors")
    a=p.parse_args()
    if a.action in ("legacy-page","legacy-extract") and a.state is None:
        p.error("Use an explicit disposable state directory for legacy extraction")
    if os.geteuid()==0:
        p.error("Run as the service user, not root")
    try:
        state=(a.state or Path("/var/lib/mcp-memory")).resolve(strict=True)
        st=state.stat()
        if not state.is_dir() or st.st_uid!=os.geteuid() or st.st_mode & 0o077:
            raise PermissionError("Private service-owned state directory required")
        path=state/"memory.sqlite3"
        st=path.lstat()
        if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.geteuid() or st.st_mode & 0o077:
            raise PermissionError("Private service-owned database required")
        if a.action=="pending":
            result=ReviewQueue(EvidenceLedger(path)).pending(a.project,after=a.after,limit=a.limit)
        elif a.action=="legacy-page":
            from extensions.legacy_extraction import page
            result=page(path,a.project,after=a.after,limit=a.limit,claim_key=a.claim_key,seq=a.seq)
        else:
            result=dispatch(path,a.action,read_manifest(a.manifest))
    except (OSError,ValueError,TypeError,PermissionError) as exc:
        p.error("Memory operation rejected: "+type(exc).__name__)
    print(json.dumps(result,ensure_ascii=True,separators=(",",":")))

if __name__=="__main__":
    main()
