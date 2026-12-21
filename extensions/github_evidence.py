"""Trusted GitHub metadata verification, separate from regression attestations."""
import re
import json
from urllib.request import Request,build_opener,HTTPRedirectHandler
from urllib.error import HTTPError
from urllib.parse import quote
from extensions.knowledge import identifier

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        raise ValueError("GitHub API redirect refused")

class GitHubReader:
    """Read-only HTTPS client. Credentials belong to the trusted controller."""
    def __init__(self,token=None):
        self.token=token
        self.opener=build_opener(NoRedirect())

    def get(self,path):
        if not path.startswith("/repos/") or ".." in path or any(c in path for c in ("?","#","\\","%")):
            raise ValueError("Invalid GitHub API path")
        headers={"Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2022-11-28","User-Agent":"memory-evidence"}
        if self.token:
            headers["Authorization"]="Bearer "+self.token
        with self.opener.open(Request("https://api.github.com"+path,headers=headers),timeout=15) as response:
            data=response.read(2*1024*1024+1)
        if len(data)>2*1024*1024:
            raise ValueError("GitHub response too large")
        return json.loads(data)

class GitHubEvidence:
    def __init__(self,reader,profiles):
        """Profiles are trusted configuration, never supplied by an agent."""
        self.reader=reader
        self.profiles={}
        for project,p in profiles.items():
            identifier(project)
            repo=p["repository"]
            if not isinstance(repo,str) or not re.fullmatch(r"[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+",repo) or ".." in repo:
                raise ValueError("Invalid repository")
            rid=p["repository_id"]
            if type(rid) is not int or rid<1:
                raise ValueError("Invalid repository id")
            workflows=tuple(p["workflow_ids"])
            if not workflows or any(type(x) is not int or x<1 for x in workflows):
                raise ValueError("Invalid workflow allowlist")
            self.profiles[project]=(repo,rid,frozenset(workflows))

    def verify(self,project,revision,pr_number,run_id):
        if project not in self.profiles:
            raise PermissionError("Project not authorized")
        if not isinstance(revision,str) or not re.fullmatch(r"[0-9a-f]{40}",revision):
            raise ValueError("Full GitHub commit SHA required")
        if any(type(x) is not int or x<1 for x in (pr_number,run_id)):
            raise ValueError("Invalid evidence id")
        repo,rid,workflows=self.profiles[project]
        base="/repos/"+repo
        meta=self.reader.get(base)
        if meta.get("id")!=rid or meta.get("full_name","").lower()!=repo.lower():
            raise PermissionError("Repository identity mismatch")
        commit=self.reader.get(base+"/commits/"+revision)
        if commit.get("sha")!=revision:
            raise ValueError("Commit mismatch")
        pr=self.reader.get(base+"/pulls/"+str(pr_number))
        if (pr.get("number")!=pr_number or pr.get("merged") is not True
            or pr.get("merge_commit_sha")!=revision
            or (pr.get("base") or {}).get("repo",{}).get("id")!=rid
            or (pr.get("base") or {}).get("ref")!=meta.get("default_branch")):
            raise ValueError("Merged PR does not match authorized revision")
        run=self.reader.get(base+"/actions/runs/"+str(run_id))
        if (run.get("id")!=run_id or run.get("head_sha")!=revision
            or (run.get("repository") or {}).get("id")!=rid
            or (run.get("head_repository") or {}).get("id")!=rid
            or run.get("workflow_id") not in workflows
            or run.get("event")!="push" or run.get("head_branch")!=meta.get("default_branch")
            or run.get("status")!="completed" or run.get("conclusion")!="success"):
            raise ValueError("CI evidence does not satisfy policy")
        return {"project":project,"repository_id":rid,"repository":repo,
                "revision":revision,"pr":pr_number,"run":run_id,
                "workflow_id":run["workflow_id"],"trust":"metadata_only"}
