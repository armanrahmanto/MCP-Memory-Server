"""Trusted learning pipeline. No worker-facing publication or runner credentials."""
from pathlib import Path
from extensions.evidence import EvidenceLedger
from extensions.fold import MemoryFold
from extensions.promotion import KnowledgePromotion

class LearningPipeline:
    def __init__(self,catalogue,verifier):
        self.catalogue=catalogue
        self.ledger=EvidenceLedger(Path(catalogue.path))
        self.fold=MemoryFold(self.ledger)
        self.promotion=KnowledgePromotion(catalogue,verifier)

    def ingest(self,before,before_signature,after,after_signature,*,summary,reviewer):
        """Private promotion only. Reviewer must validate the summary against evidence.
        The catalogue and promotion audit commit together. Ledger and fold are
        replayable subsequent steps; retry the same input after interruption.
        """
        result=self.promotion.promote(before,before_signature,after,after_signature,
                                      summary=summary,reviewer=reviewer)
        # Keep an audit pointer, not a duplicate rule in bootstrap context.
        # A promotion is historical evidence, not a permanent active claim:
        # revocation remains enforced exclusively by the catalogue.
        proof=result["proof"]
        self.ledger.append(before["project"],"promotion:"+proof,
                           "promotion:"+proof,"proof:"+proof,
                           "coding-promotion",verified=False)
        return {**result,"fold":self.fold.advance()}

    def maintain(self,limit=256):
        """Advance a bounded batch without requiring an AI session."""
        return self.fold.advance(limit)
