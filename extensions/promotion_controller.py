"""Trusted offline controller; never exposed as a worker MCP tool."""
import hmac
from extensions.runner_ingest import RunnerIngest

class PromotionController:
    def __init__(self,workflow_evidence,pipeline):
        self.workflow=workflow_evidence
        self.pipeline=pipeline

    def promote(self,before,before_signature,after,after_signature,*,
                before_artifact,after_archive,test_suite,pr,run,attempt,artifact_id,
                summary,reviewer,reviewed=False):
        if reviewed is not True:
            raise PermissionError("Independent semantic review required")
        verifier=self.pipeline.promotion.verifier
        verifier.verify_pair(before,before_signature,after,after_signature)
        # Use the exact same immutable byte stream for both checks.
        # A caller-controlled seekable stream could change between reads.
        from extensions.runner_ingest import MAX_ARTIFACT_BYTES
        import io
        raw=after_archive.read(MAX_ARTIFACT_BYTES+1)
        if not isinstance(raw,bytes) or not raw or len(raw)>MAX_ARTIFACT_BYTES:
            raise ValueError("Invalid archive")
        verified=self.workflow.verify(after["project"],after["revision"],
            pr,run,attempt,artifact_id,io.BytesIO(raw))
        if (verified.get("trust")!="workflow_metadata_and_archive"
            or verified.get("project")!=after["project"]
            or verified.get("revision")!=after["revision"]
            or verified.get("pr")!=pr or verified.get("run")!=run
            or verified.get("attempt")!=attempt or verified.get("artifact")!=artifact_id
            or not hmac.compare_digest(verified.get("artifact_sha256",""),after["artifact_digest"])):
            raise ValueError("Signed report does not bind verified archive")
        return RunnerIngest(self.pipeline).ingest(before,before_signature,after,after_signature,
            before_artifact=before_artifact,after_artifact=io.BytesIO(raw),
            test_suite=test_suite,summary=summary,reviewer=reviewer)
