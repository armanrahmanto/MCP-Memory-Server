"""Run locally as the isolated service user; never expose as MCP tools."""
import argparse
import os
import sys
import time
from contextlib import closing
from pathlib import Path
from extensions.auth import AgentAuth
from extensions.knowledge import CodingKnowledge,identifier

def main():
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state",type=Path,default=Path("/var/lib/mcp-memory"))
    sub=parser.add_subparsers(dest="command",required=True)
    configure=sub.add_parser("configure")
    configure.add_argument("project")
    configure.add_argument("pairs",nargs="+",help="language:domain")
    issue=sub.add_parser("issue")
    issue.add_argument("agent")
    issue.add_argument("project")
    issue.add_argument("--role",choices=["worker","supervisor"],default="worker")
    issue.add_argument("--ttl",type=int,default=86400)
    revoke=sub.add_parser("revoke")
    revoke.add_argument("credential_id")
    for command in ("grant-project","revoke-project"):
        scoped=sub.add_parser(command)
        scoped.add_argument("credential_id")
        scoped.add_argument("project")
    sub.add_parser("list-projects")
    args=parser.parse_args()
    if os.geteuid()==0:
        parser.error("Run as the service user, not root")
    state=args.state.resolve(strict=True)
    if not state.is_dir() or state.stat().st_uid!=os.geteuid() or state.stat().st_mode & 0o077:
        parser.error("Private service-owned state directory required")
    if args.command=="configure":
        pairs=[tuple(p.split(":")) for p in args.pairs]
        if any(len(p)!=2 for p in pairs):
            parser.error("Use language:domain pairs")
        CodingKnowledge(state/"memory.sqlite3").configure_pairs(args.project,pairs)
        print("Project configured")
    elif args.command=="issue":
        if not sys.stdout.isatty():
            parser.error("Interactive private terminal required for credential issuance")
        identifier(args.project)
        catalog=CodingKnowledge(state/"memory.sqlite3")
        with closing(catalog.connect()) as db:
            if not db.execute("SELECT 1 FROM coding_profile_pair WHERE project=?",(args.project,)).fetchone():
                parser.error("Configure project first")
        print(AgentAuth(state/"auth.sqlite3").issue(args.agent,args.project,args.role,args.ttl))
    elif args.command=="grant-project":
        identifier(args.project)
        catalog=CodingKnowledge(state/"memory.sqlite3")
        with closing(catalog.connect()) as db:
            if not db.execute("SELECT 1 FROM coding_profile_pair WHERE project=?",(args.project,)).fetchone():
                parser.error("Configure project first")
        print("Granted" if AgentAuth(state/"auth.sqlite3").grant_project(args.credential_id,args.project) else "Already granted")
    elif args.command=="revoke-project":
        print("Revoked" if AgentAuth(state/"auth.sqlite3").revoke_project(args.credential_id,args.project) else "Not granted")
    elif args.command=="list-projects":
        auth=AgentAuth(state/"auth.sqlite3")
        with closing(auth.connect()) as db:
            for cid,agent,home,role in db.execute("""SELECT credential_id,agent,project,role
                    FROM agent_credentials WHERE revoked=0 AND expires>? ORDER BY project,agent""",(int(time.time()),)):
                grants=[p[0] for p in db.execute("SELECT project FROM credential_project_grant WHERE credential_id=? ORDER BY project",(cid,))]
                print(cid,agent,role,"explicit" if grants else "legacy",",".join(grants or [home]),sep=" | ")
    else:
        print("Revoked" if AgentAuth(state/"auth.sqlite3").revoke(args.credential_id) else "Not active")

if __name__=="__main__":
    main()
