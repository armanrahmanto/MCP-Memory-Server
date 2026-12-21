"""Trusted workflow/job/artifact checks; does not publish knowledge."""
import base64
import hashlib
import hmac
import re
from extensions.runner_ingest import artifact_digest

class WorkflowEvidence:
    def __init__(self,metadata,policies):
        self.metadata=metadata
        self.policies=policies

    def verify(self,project,revision,pr,run,attempt,artifact_id,stream):
        if any(type(x) is not int or x<1 for x in (attempt,artifact_id)):
            raise ValueError("Invalid attempt or artifact")
        result=self.metadata.verify(project,revision,pr,run)
        policy=self.policies[(project,result["workflow_id"])]
        base="/repos/"+result["repository"]
        reader=self.metadata.reader
        path=policy["path"]
        if not re.fullmatch(r"\.github/workflows/[A-Za-z0-9_-]+\.ya?ml",path):
            raise ValueError("Invalid workflow path")
        workflow=reader.get(base+"/actions/workflows/"+str(result["workflow_id"]))
        if workflow.get("id")!=result["workflow_id"] or workflow.get("path")!=path:
            raise ValueError("Workflow identity mismatch")
        # The pinned commit tree identifies the exact workflow blob.
        commit=reader.get(base+"/git/commits/"+revision)
        if commit.get("sha")!=revision:
            raise ValueError("Commit identity mismatch")
        tree_sha=commit["tree"]["sha"]
        for part in path.split("/"):
            if not re.fullmatch(r"[0-9a-f]{40}",tree_sha):
                raise ValueError("Invalid tree or blob SHA")
            tree=reader.get(base+"/git/trees/"+tree_sha)
            if tree.get("sha")!=tree_sha or tree.get("truncated"):
                raise ValueError("Incomplete tree")
            entries=[x for x in tree["tree"] if x["path"]==part]
            if len(entries)!=1:
                raise ValueError("Workflow path missing")
            entry=entries[0]
            if entry.get("mode")!=("100644" if part==path.split("/")[-1] else "040000"):
                raise ValueError("Unexpected workflow tree mode")
            tree_sha=entry["sha"]
        if not re.fullmatch(r"[0-9a-f]{40}",tree_sha):
            raise ValueError("Invalid blob SHA")
        blob=reader.get(base+"/git/blobs/"+tree_sha)
        if blob.get("sha")!=tree_sha or blob.get("encoding")!="base64":
            raise ValueError("Workflow blob mismatch")
        raw=base64.b64decode("".join(blob["content"].split()),validate=True)
        if not hmac.compare_digest(hashlib.sha256(raw).hexdigest(),policy["sha256"]):
            raise ValueError("Unapproved workflow contents")
        run_path=base+"/actions/runs/"+str(run)
        attempt_path=run_path+"/attempts/"+str(attempt)
        info=reader.get(attempt_path)
        if (info.get("id")!=run or info.get("run_attempt")!=attempt
            or info.get("head_sha")!=revision or info.get("workflow_id")!=result["workflow_id"]
            or info.get("status")!="completed" or info.get("conclusion")!="success"):
            raise ValueError("Attempt mismatch")
        jobs=reader.get(attempt_path+"/jobs")
        rows=jobs["jobs"]
        if jobs.get("total_count")!=len(rows):
            raise ValueError("Incomplete job list")
        required=policy["jobs"]
        if not required:
            raise ValueError("Required job policy missing")
        for name,steps in required.items():
            matches=[j for j in rows if j.get("name")==name]
            if len(matches)!=1 or not steps:
                raise ValueError("Required job missing or ambiguous")
            job=matches[0]
            if (job.get("run_id")!=run or job.get("run_attempt")!=attempt
                or job.get("head_sha")!=revision or job.get("status")!="completed"
                or job.get("conclusion")!="success"):
                raise ValueError("Required job failed")
            for step in steps:
                matches=[s for s in job.get("steps",[]) if s.get("name")==step]
                if len(matches)!=1 or matches[0].get("status")!="completed" or matches[0].get("conclusion")!="success":
                    raise ValueError("Required test step failed")
        artifact=reader.get(base+"/actions/artifacts/"+str(artifact_id))
        origin=artifact.get("workflow_run") or {}
        if (artifact.get("id")!=artifact_id or artifact.get("expired") is not False
            or artifact.get("name")!=policy["artifact_name"] or origin.get("id")!=run
            or origin.get("head_sha")!=revision or origin.get("repository_id")!=result["repository_id"]):
            raise ValueError("Artifact origin mismatch")
        # GitHub artifact metadata does not attest to the producing attempt.
        # Accept only first-attempt runs; reruns need an independent signed binding.
        latest=reader.get(run_path)
        if attempt!=1 or latest.get("run_attempt")!=1 or latest.get("id")!=run or latest.get("head_sha")!=revision:
            raise ValueError("Artifact attempt not independently bound")
        digest=artifact_digest(stream)
        if not hmac.compare_digest(artifact.get("digest") or "","sha256:"+digest):
            raise ValueError("Artifact digest mismatch")
        return {**result,"attempt":attempt,"artifact":artifact_id,
                "artifact_sha256":digest,"trust":"workflow_metadata_and_archive"}
