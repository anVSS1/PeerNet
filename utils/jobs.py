"""Long work runs here, outside web requests, in this one process."""

import logging
from concurrent.futures import ThreadPoolExecutor

from config import Config

logger = logging.getLogger(__name__)

RUN_INLINE = False  # tests set this to run jobs immediately
# Work beyond these numbers waits in line.
_pools = {
    'reading': ThreadPoolExecutor(max_workers=Config.PAPERS_AT_ONCE, thread_name_prefix='reading'),
    'reviewing': ThreadPoolExecutor(max_workers=Config.PAPERS_AT_ONCE, thread_name_prefix='reviewing'),
    'mail': ThreadPoolExecutor(max_workers=1, thread_name_prefix='mail'),
}


def _guard(function, args):
    try:
        function(*args)
    except Exception:
        logger.exception('Background job %s failed', function.__name__)


def start(kind: str, function, *args) -> None:
    if RUN_INLINE:
        _guard(function, args)
    else:
        _pools[kind].submit(_guard, function, args)


def recover_after_restart() -> None:
    """Work that was running when the server stopped is marked as stopped, not left hanging."""
    from models.assessment_runs import AssessmentRun
    from models.consensus import Consensus
    from models.papers import Paper
    from models.paper_versions import PaperVersion
    from utils.clock import now

    AssessmentRun.objects(status__in=['queued', 'running']).update(
        set__status='failed', set__error_message='The server was restarted during the review. Please start it again.',
        set__completed_at=now())
    for paper in Paper.objects(status='reviewing'):
        done = Consensus.objects(paper_id=paper.paper_id, version_number=paper.current_version).first()
        paper.status = 'reviewed' if done else 'ready'
        paper.save()
    for paper in Paper.objects(status='processing'):
        message = 'The server was restarted while reading this file. Please upload it again.'
        if PaperVersion.objects(paper_id=paper.paper_id).first():
            from data_collection.intake import status_from_record
            paper.status = status_from_record(paper)
        else:
            paper.status = 'error'
        paper.status_message = message
        paper.save()
