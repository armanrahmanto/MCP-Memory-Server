"""Offline, operator-reviewed project context import. Never expose to MCP agents."""
import argparse
import json
import os
import stat
from contextlib import closing
from pathlib import Path
from extensions.evidence import EvidenceLedger
from extensions.fold import MemoryFold
from extensions.knowledge import CodingKnowledge, identifier

FIELDS={"project","event","claim_key","value","reviewer","reference"}

def import_reviewed(path, record):
    """The operator must independently review the source and sanitize the value.
    A reference is provenance, not automatic evidence verification.
    """
    if not isinstance(record,dict) or set(record)!=FIELDS:
        raise ValueError("Invalid reviewed record schema")
    for k in ("project","event","reviewer"):
        identifier(record[k])
    for k,limit in (("claim_key",256),("value",2048),("reference",512)):
        v=record[k]
        if not isinstance(v,str) or not v.strip() or len(v.encode())>limit:
            raise ValueError("Invalid reviewed record field")
    catalog=CodingKnowledge(path)
    with closing(catalog.connect()) as db:
        if not db.execute("SELECT 1 FROM coding_profile_pair WHERE project=?",
                          (record["project"],)).fetchone():
            raise PermissionError("Unconfigured project")
    ledger=EvidenceLedger(path)
    created=ledger.append(record["project"],"review:"+record["event"],
                          record["claim_key"],record["value"],
                          "review:"+record["reviewer"]+":"+record["reference"],
                          verified=True)
    # Projection is replayable. Retrying the same event is safe.
    return {"created":created,"fold":MemoryFold(ledger).advance()}

def main():
    os.umask(0o077)
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--state",type=Path,default=Path("/var/lib/mcp-memory"))
    p.add_argument("--manifest",type=Path,required=True)
    p.add_argument("--confirm-reviewed",action="store_true",required=True)
    a=p.parse_args()
    if os.geteuid()==0:
        p.error("Run as the service user, not root")
    try:
        state=a.state.resolve(strict=True)
        st=state.stat()
        if not state.is_dir() or st.st_uid!=os.geteuid() or st.st_mode & 0o077:
            raise PermissionError("Private service-owned state directory required")
        fd=os.open(a.manifest,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,"rb") as f:
            st=os.fstat(f.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.geteuid() or st.st_mode & 0o077:
                raise PermissionError("Private service-owned manifest required")
            raw=f.read(32769)
        if len(raw)>32768:
            raise ValueError("Manifest too large")
        result=import_reviewed(state/"memory.sqlite3",json.loads(raw))
    except (OSError,ValueError,PermissionError) as exc:
        # Do not echo manifest values or private paths.
        p.error("Reviewed import rejected: "+type(exc).__name__)
    print(json.dumps(result,separators=(",",":")))

if __name__=="__main__":
    main()
