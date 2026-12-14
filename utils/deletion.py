"""
Deleting a paper for good, with everything that belongs to it.

The signed entry is written first. If the server stops halfway, the paper stays
visible as "being deleted" and an administrator can finish the job.
"""

import os
import shutil

from data_collection.intake import BUSY, file_path
from models.assessment_runs import AssessmentRun
from models.consensus import Consensus
from models.human_decisions import HumanDecision
from models.ledger_blocks import LedgerBlock
from models.paper_versions import PaperVersion
from models.papers import Paper
from models.reviews import Review
from utils import ledger
from utils.clock import now


def delete_paper(paper, admin, reason: str) -> bool:
    """False when the paper is being read or reviewed right now. Raises OSError when a file is locked."""
    paper_id = paper.paper_id
    if not Paper.objects(paper_id=paper_id, status__nin=BUSY).update(
            set__status='deleting', set__updated_at=now()):
        return False
    if not LedgerBlock.objects(paper_id=paper_id, event='paper_deleted').first():
        ledger.append('paper_deleted', paper_id, admin.id,
                      {'reason': reason, 'author': paper.owner_id, 'versions': paper.current_version},
                      organization_id=paper.organization_id)

    folder = file_path(paper_id, '')
    if os.path.isdir(folder):
        shutil.rmtree(folder)
    for model in (Review, Consensus, HumanDecision, AssessmentRun, PaperVersion):
        model.objects(paper_id=paper_id).delete()
    for other in Paper.objects(similar_papers__paper_id=paper_id):  # its title is kept there too
        Paper.objects(paper_id=other.paper_id).update(
            set__similar_papers=[match for match in other.similar_papers if match.get('paper_id') != paper_id])
    Paper.objects(paper_id=paper_id).delete()
    return True
