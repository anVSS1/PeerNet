"""Running the AI panel on a paper."""

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List

from agents.consensus_agent import ConsensusAgent, statistics_only
from agents.fairness import check_panel
from agents.personas import EXPERTISE, PRESETS_BY_ID, TRAITS
from agents.reviewer_agent import RUBRIC_VERSION, ReviewerAgent
from config import Config
from models.assessment_runs import TERMINAL_RUN_STATUSES, AssessmentRun
from models.consensus import Consensus
from models.paper_versions import PaperVersion
from models.papers import Paper
from models.reviews import Review
from utils import jobs, ledger
from utils.ai_provider import ModelError, PolicyViolationError, consensus_model, reviewer_model
from utils.clock import now

logger = logging.getLogger(__name__)


def build_panel(user, choice: Any) -> List[Dict[str, Any]]:
    """Turn [{'id': 'preset:methods', 'model': '...'}] into full reviewer descriptions. Raises ValueError."""
    from models.custom_reviewers import CustomReviewer

    if not isinstance(choice, list) or not all(isinstance(item, dict) for item in choice):
        raise ValueError('Choose the reviewers for this paper.')
    if not Config.MIN_REVIEWERS <= len(choice) <= Config.MAX_REVIEWERS:
        raise ValueError(f'Choose between {Config.MIN_REVIEWERS} and {Config.MAX_REVIEWERS} reviewers.')
    panel, used = [], {}
    for number, item in enumerate(choice, 1):
        identifier = str(item.get('id') or '')
        persona = PRESETS_BY_ID.get(identifier)
        if persona is None:
            try:
                custom = CustomReviewer.objects(id=identifier, user=user).first()
            except Exception:
                custom = None
            if custom is None:
                raise ValueError('One of the chosen reviewers no longer exists.')
            persona = {'id': identifier, 'name': custom.name, 'expertise': custom.expertise,
                       'traits': {trait: getattr(custom, trait) for trait in TRAITS},
                       'instructions': custom.instructions or ''}
        try:
            model = reviewer_model(item.get('model') or None)
        except ModelError as exc:
            raise ValueError(str(exc)) from exc
        used[persona['name']] = used.get(persona['name'], 0) + 1
        repeat = used[persona['name']]
        panel.append({
            'key': f'r{number}',
            'persona_id': persona['id'],
            'name': persona['name'] + (f' ({repeat})' if repeat > 1 else ''),
            'expertise': persona['expertise'],
            'expertise_label': EXPERTISE[persona['expertise']][0],
            'traits': dict(persona['traits']),
            'instructions': persona.get('instructions', ''),
            'model': model.name,
            'model_label': model.label,
        })
    return panel


def start_review(paper: Paper, user_id: str, panel: List[Dict[str, Any]]) -> AssessmentRun:
    """Queue a run. Only one run per paper at a time, also with two clicks at once."""
    changed = Paper.objects(paper_id=paper.paper_id, status__in=['ready', 'reviewed']).update(
        set__status='reviewing', set__status_message=None, set__updated_at=now())
    if not changed:
        raise ValueError('This paper cannot be reviewed right now.')
    run = AssessmentRun(
        paper_id=paper.paper_id, version_number=paper.current_version, organization_id=paper.organization_id,
        user_id=str(user_id), panel=panel, rubric_version=RUBRIC_VERSION,
        reviewer_states={member['key']: {'state': 'waiting'} for member in panel}).save()
    ledger.append('review_started', paper.paper_id, user_id,
                  {'run_id': run.run_id, 'version': run.version_number, 'rubric': RUBRIC_VERSION,
                   'panel': [f"{member['name']} / {member['model']}" for member in panel]},
                  organization_id=paper.organization_id)
    jobs.start('reviewing', _run, run.run_id)
    return run


def cancel_review(run: AssessmentRun) -> bool:
    """Stop a run. A model that is already answering finishes in the background and is ignored."""
    stopped = AssessmentRun.objects(run_id=run.run_id, status__in=['queued', 'running']).update(
        set__status='cancelled', set__current_step='Stopped', set__completed_at=now())
    if stopped:
        _release_paper(run)
        ledger.append('review_stopped', run.paper_id, run.user_id, {'run_id': run.run_id},
                      organization_id=run.organization_id)
    return bool(stopped)


def _release_paper(run: AssessmentRun) -> None:
    done = Consensus.objects(paper_id=run.paper_id, version_number=run.version_number).first()
    Paper.objects(paper_id=run.paper_id, status='reviewing').update(
        set__status='reviewed' if done else 'ready', set__updated_at=now())


class _Progress:
    """Writes the state of the run for the page that is watching it."""

    def __init__(self, run: AssessmentRun):
        self.run_id = run.run_id
        self.total = len(run.panel) + 1
        self.finished = 0
        self.lock = threading.Lock()

    def reviewer(self, key: str, state: str, **details) -> None:
        with self.lock:
            if state in ('done', 'failed'):
                self.finished += 1
            AssessmentRun.objects(run_id=self.run_id, status='running').update(**{
                f'set__reviewer_states__{key}': {'state': state, **details},
                'set__progress': int(95 * self.finished / self.total) + 2,
            })

    def step(self, text: str) -> None:
        AssessmentRun.objects(run_id=self.run_id, status='running').update(set__current_step=text)

    def cancelled(self) -> bool:
        run = AssessmentRun.objects(run_id=self.run_id).only('status').first()
        return run is None or run.status in TERMINAL_RUN_STATUSES


def _fail(run: AssessmentRun, message: str, states: dict = None) -> None:
    changed = AssessmentRun.objects(run_id=run.run_id, status__in=['queued', 'running']).update(
        set__status='failed', set__error_message=message, set__current_step='Failed', set__completed_at=now())
    if changed:
        _release_paper(run)
        ledger.append('review_failed', run.paper_id, None, {'run_id': run.run_id, 'reason': message},
                      organization_id=run.organization_id)


def _run(run_id: str) -> None:
    run = AssessmentRun.objects(run_id=run_id).first()
    if not AssessmentRun.objects(run_id=run_id, status='queued').update(
            set__status='running', set__started_at=now(), set__progress=2,
            set__current_step='The reviewers are reading the paper'):
        return  # stopped before it began
    try:
        _review(run)
    except Exception:
        logger.exception('Run %s failed', run_id)
        _fail(run, 'Something went wrong during the review. Please start it again.')


def _review(run: AssessmentRun) -> None:
    progress = _Progress(run)
    version = PaperVersion.objects(paper_id=run.paper_id, version_number=run.version_number).first()
    paper = {'title': version.title, 'abstract': version.abstract, 'full_text': version.full_text,
             'outline': [dict(section) for section in version.outline]}
    errors: Dict[str, str] = {}

    def read(member: Dict[str, Any]):
        key = member['key']
        if progress.cancelled():
            return None
        progress.reviewer(key, 'reading', step='Reading the paper')
        try:
            agent = ReviewerAgent(dict(member), reviewer_model(member['model']))
            review = agent.review(paper, lambda step: progress.reviewer(key, 'reading', step=step), progress.cancelled)
        except (ModelError, PolicyViolationError) as exc:
            errors[key] = str(exc)
        except Exception:
            logger.exception('Reviewer %s failed', key)
            errors[key] = 'This reviewer stopped because of an unexpected problem.'
        else:
            progress.reviewer(key, 'done')
            return {**review, 'key': key, 'name': member['name']}
        progress.reviewer(key, 'failed', error=errors[key])
        return None

    with ThreadPoolExecutor(max_workers=Config.AI_MAX_PARALLEL) as pool:
        reviews = [review for review in pool.map(read, [dict(member) for member in run.panel]) if review]
    if progress.cancelled():
        return
    if not reviews:
        return _fail(run, 'No reviewer could finish. ' + next(iter(errors.values()), ''))

    progress.step('Combining the reviews')
    model = None
    try:
        model = consensus_model()
        result = ConsensusAgent(model).combine(paper, reviews)
    except (ModelError, PolicyViolationError) as exc:
        logger.warning('Consensus for run %s failed: %s', run.run_id, exc)
        result, model = statistics_only(reviews), None
    if progress.cancelled():
        return

    members = {member['key']: dict(member) for member in run.panel}
    for review in reviews:
        member = members[review['key']]
        record = Review(
            paper_id=run.paper_id, version_number=run.version_number, run_id=run.run_id,
            reviewer_id=review['key'], reviewer_name=member['name'], model=member['model'],
            persona={name: member[name] for name in ('expertise', 'expertise_label', 'traits', 'instructions')},
            **{name: review[name] for name in ('summary', 'scores', 'recommendation', 'strengths', 'weaknesses',
                                               'questions', 'uncertainty', 'confidence')}).save()
        ledger.append('ai_review', run.paper_id, None, {'run_id': run.run_id, 'reviewer': member['name']},
                      'review', record, run.organization_id)
    consensus = Consensus(
        paper_id=run.paper_id, version_number=run.version_number, run_id=run.run_id, rubric_version=run.rubric_version,
        model=model.name if model else None, checks=check_panel(reviews, list(version.authors or [])),
        failed_reviewers=[members[key]['name'] for key in errors], **result).save()
    ledger.append('ai_assessment', run.paper_id, None,
                  {'run_id': run.run_id, 'overall': consensus.scores['overall'],
                   'recommendation': consensus.recommendation}, 'consensus', consensus, run.organization_id)

    incomplete = bool(errors) or result['written_by'] == 'statistics'
    AssessmentRun.objects(run_id=run.run_id, status='running').update(
        set__status='partial_failure' if incomplete else 'completed', set__progress=100, set__current_step='Finished',
        set__error_message='; '.join(f"{members[key]['name']}: {message}" for key, message in errors.items()) or None,
        set__completed_at=now())
    _release_paper(run)
