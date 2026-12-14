"""
Papers API
==========
POST   /api/papers                         add a paper (file, text or public ID)
GET    /api/papers/<id>/status             progress, for the page that is waiting
POST   /api/papers/<id>/versions           upload a corrected version
POST   /api/papers/<id>/runs               start the AI panel
POST   /api/papers/<id>/runs/<run>/stop    stop it
POST   /api/papers/<id>/submit             hand the paper to a supervisor
POST   /api/papers/<id>/withdraw           take it back
POST   /api/papers/<id>/decision           the supervisor's decision
POST   /api/papers/<id>/similarity         administrator: clear or reject a held paper
GET    /api/papers/<id>/files/<version>    the original file
GET    /api/papers/<id>/report             PDF report
GET    /api/papers/<id>/record             signed record, for checking outside PeerNet
"""

import json
import os

from flask import Blueprint, jsonify, request, send_file

from config import Config
from data_collection.id_lookup import recognize
from data_collection.intake import BUSY, check_file, file_path, start_paper, start_version
from data_collection.pdf_reader import UnreadableFile
from models.assessment_runs import AssessmentRun
from models.consensus import Consensus
from models.human_decisions import HumanDecision
from models.ledger_blocks import LedgerBlock
from models.paper_versions import PaperVersion
from models.papers import DECIDED, Paper
from utils import ledger, mailer
from utils.access_control import (find_paper, is_assigned_supervisor, is_organization_admin, is_owner,
                                  supervisors_for)
from utils.assessment_jobs import build_panel, cancel_review, start_review
from utils.auth_middleware import get_current_user, require_auth
from utils.clock import now
from utils.logger import get_logger
from utils.pdf_generator import build_report

papers_bp = Blueprint('papers', __name__)
logger = get_logger(__name__)


def _error(message, status=400):
    return jsonify({'error': message}), status


def _body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def _form_panel(user):
    """The chosen reviewers from an upload form. An empty choice means: read only, review later."""
    raw = request.form.get('panel') or ''
    if not raw:
        return []
    try:
        choice = json.loads(raw)
    except ValueError as exc:
        raise ValueError('Choose the reviewers for this paper.') from exc
    return build_panel(user, choice) if choice else []


def _form_job():
    """What was uploaded, checked. Raises UnreadableFile (a ValueError) with a message for the author."""
    form = request.form
    job = {'title': form.get('title', ''), 'revision_notes': form.get('revision_notes', ''),
           'authors': [name.strip()[:100] for name in form.get('authors', '').split(',') if name.strip()][:30]}
    upload = request.files.get('file')
    if upload and upload.filename:
        data = upload.read()
        name = os.path.basename(upload.filename.replace('\\', '/'))[:200]
        return {**job, 'kind': 'file', 'source': check_file(name, data), 'name': name, 'data': data}
    if form.get('identifier', '').strip():
        if not Config.ONLINE_LOOKUP_ENABLED:
            raise UnreadableFile('Looking up papers online is turned off on this server.')
        found = recognize(form['identifier'])
        if not found:
            raise UnreadableFile('This is not an arXiv ID, a DOI or a PubMed ID. '
                                 'For ResearchGate, use the DOI shown on the paper page.')
        return {**job, 'kind': 'id', 'source': found[0], 'identifier': found[1]}
    text, abstract = form.get('text', '').strip(), form.get('abstract', '').strip()
    if text or abstract:
        if not job['title'].strip():
            raise UnreadableFile('Please give the paper a title.')
        if len(text) + len(abstract) < 100:
            raise UnreadableFile('This text is too short to review. Please give at least the abstract.')
        return {**job, 'kind': 'text', 'source': 'text', 'text': text or abstract, 'abstract': abstract[:5000]}
    raise UnreadableFile('Choose a file, paste the text or give a paper ID.')


def _supervisor(user, supervisor_id):
    if not supervisor_id:
        return None
    for person in supervisors_for(user):
        if str(person.id) == str(supervisor_id):
            return person
    raise ValueError('Choose a supervisor from the list.')


@papers_bp.route('', methods=['POST'])
@require_auth
def create_paper():
    user = get_current_user()
    try:
        job = _form_job()
        panel = _form_panel(user)
        supervisor = _supervisor(user, request.form.get('supervisor_id'))
    except ValueError as exc:
        return _error(str(exc))
    paper = start_paper(user, job, panel, str(supervisor.id) if supervisor else None)
    return jsonify({'paper': paper.reload().to_dict()}), 201


@papers_bp.route('/<paper_id>/status')
@require_auth
def paper_status(paper_id):
    paper = find_paper(get_current_user(), paper_id)
    if not paper:
        return _error('Paper not found', 404)
    run = AssessmentRun.objects(paper_id=paper_id).order_by('-created_at').first()
    return jsonify({'status': paper.status, 'message': paper.status_message, 'version': paper.current_version,
                    'run': run.to_dict() if run else None})


@papers_bp.route('/<paper_id>/versions', methods=['POST'])
@require_auth
def add_version(paper_id):
    user = get_current_user()
    paper = find_paper(user, paper_id)
    if not paper:
        return _error('Paper not found', 404)
    if not is_owner(user, paper):
        return _error('Only the author can upload a new version.', 403)
    if paper.status in BUSY:
        return _error('Please wait until the current work on this paper is finished.', 409)
    if paper.status == 'deleting':
        return _error('An administrator is deleting this paper.', 409)
    if paper.status == 'held':
        return _error('An administrator has to look at this paper first.', 409)
    if paper.status == 'submitted':
        return _error('This paper is with your supervisor. Take it back before uploading a new version.', 409)
    try:
        job = _form_job()
        panel = _form_panel(user)
    except ValueError as exc:
        return _error(str(exc))
    if not PaperVersion.objects(paper_id=paper_id).first():
        return _error('This paper was never read. Please add it again as a new paper.', 409)
    try:
        start_version(paper, user, job, panel)
    except ValueError as exc:
        return _error(str(exc), 409)
    return jsonify({'ok': True}), 202


@papers_bp.route('/<paper_id>/runs', methods=['POST'])
@require_auth
def start_run(paper_id):
    user = get_current_user()
    paper = find_paper(user, paper_id)
    if not paper:
        return _error('Paper not found', 404)
    if not is_owner(user, paper):
        return _error('Only the author can start a review.', 403)
    try:
        run = start_review(paper, str(user.id), build_panel(user, _body().get('panel')))
    except ValueError as exc:
        return _error(str(exc), 409 if 'right now' in str(exc) else 400)
    return jsonify({'run': run.reload().to_dict()}), 202


@papers_bp.route('/<paper_id>/runs/<run_id>/stop', methods=['POST'])
@require_auth
def stop_run(paper_id, run_id):
    user = get_current_user()
    paper = find_paper(user, paper_id)
    run = AssessmentRun.objects(paper_id=paper_id, run_id=run_id).first() if paper else None
    if not run:
        return _error('Review not found', 404)
    if not is_owner(user, paper):
        return _error('Only the author can stop a review.', 403)
    if not cancel_review(run):
        return _error('This review has already ended.', 409)
    return jsonify({'ok': True})


# ── Supervisor ────────────────────────────────────────────────────
@papers_bp.route('/<paper_id>/submit', methods=['POST'])
@require_auth
def submit(paper_id):
    user = get_current_user()
    paper = find_paper(user, paper_id)
    if not paper:
        return _error('Paper not found', 404)
    if not is_owner(user, paper):
        return _error('Only the author can hand in a paper.', 403)
    try:
        supervisor = _supervisor(user, _body().get('supervisor_id') or paper.supervisor_id)
    except ValueError as exc:
        return _error(str(exc))
    if supervisor is None:
        return _error('Choose a supervisor from the list.')
    if not Consensus.objects(paper_id=paper_id, version_number=paper.current_version).first():
        return _error('Run the AI review on this version first.', 409)
    if not Paper.objects(paper_id=paper_id, status='reviewed').update(
            set__status='submitted', set__supervisor_id=str(supervisor.id), set__submitted_at=now(),
            set__updated_at=now()):
        return _error('This paper cannot be handed in right now.', 409)
    ledger.append('submitted_to_supervisor', paper_id, user.id,
                  {'version': paper.current_version, 'supervisor': supervisor.name,
                   'supervisor_id': str(supervisor.id)}, organization_id=paper.organization_id)
    mailer.paper_waiting(supervisor, paper_id)
    return jsonify({'status': 'submitted'})


@papers_bp.route('/<paper_id>/withdraw', methods=['POST'])
@require_auth
def withdraw(paper_id):
    user = get_current_user()
    paper = find_paper(user, paper_id)
    if not paper:
        return _error('Paper not found', 404)
    if not is_owner(user, paper):
        return _error('Only the author can take a paper back.', 403)
    changes = {'set__status': 'reviewed', 'set__updated_at': now()}
    if not HumanDecision.objects(paper_id=paper_id, supervisor_id=paper.supervisor_id).first():
        changes['unset__submitted_at'] = True  # a supervisor who already decided keeps access to the history
    if not Paper.objects(paper_id=paper_id, status='submitted').update(**changes):
        return _error('This paper is not waiting for a decision.', 409)
    ledger.append('withdrawn', paper_id, user.id, {'version': paper.current_version},
                  organization_id=paper.organization_id)
    return jsonify({'status': 'reviewed'})


@papers_bp.route('/<paper_id>/decision', methods=['POST'])
@require_auth
def decide(paper_id):
    user = get_current_user()
    paper = find_paper(user, paper_id)
    if not paper:
        return _error('Paper not found', 404)
    if not is_assigned_supervisor(user, paper) or is_owner(user, paper):
        return _error('Only the supervisor chosen by the author can decide.', 403)
    data = _body()
    decision = data.get('decision')
    feedback = data.get('feedback').strip() if isinstance(data.get('feedback'), str) else ''
    if decision not in DECIDED:
        return _error('Choose accept, ask for changes or reject.')
    if len(feedback) < 10:
        return _error('Please explain your decision to the author (at least 10 characters).')
    # A supervisor may correct a decision until the author uploads a new version.
    if not Paper.objects(paper_id=paper_id, current_version=paper.current_version,
                         status__in=['submitted', *DECIDED]).update(set__status=decision, set__updated_at=now()):
        return _error('This paper is not waiting for a decision.', 409)
    record = HumanDecision(
        paper_id=paper_id, version_number=paper.current_version, organization_id=paper.organization_id,
        supervisor_id=str(user.id), supervisor_name=user.name, decision=decision, feedback=feedback[:10000]).save()
    ledger.append('decision', paper_id, user.id, {'version': paper.current_version, 'decision': decision},
                  'human_decision', record, paper.organization_id)
    mailer.decision_made(paper.user_id, paper_id)
    return jsonify({'decision': record.to_dict()}), 201


@papers_bp.route('/<paper_id>/similarity', methods=['POST'])
@require_auth
def decide_similarity(paper_id):
    user = get_current_user()
    if not is_organization_admin(user):
        return _error('Only an administrator can do this.', 403)
    paper = find_paper(user, paper_id)
    if not paper:
        return _error('Paper not found', 404)
    if is_owner(user, paper):
        return _error('Another administrator has to look at your own paper.', 403)
    data = _body()
    action = data.get('action')
    reason = data.get('reason').strip() if isinstance(data.get('reason'), str) else ''
    if action not in ('clear', 'reject') or len(reason) < 10:
        return _error('Choose clear or reject, and give a reason of at least 10 characters.')
    panel = [dict(member) for member in paper.pending_panel or []]
    if not Paper.objects(paper_id=paper_id, status='held').update(
            set__similarity_status='cleared' if action == 'clear' else 'rejected',
            set__status='ready' if action == 'clear' else 'error',
            set__status_message=None if action == 'clear' else f'Stopped by an administrator: {reason}',
            set__pending_panel=[], set__updated_at=now()):
        return _error('This paper is not on hold.', 409)
    ledger.append('similarity_decision', paper_id, user.id, {'action': action, 'reason': reason},
                  organization_id=paper.organization_id)
    if action == 'clear' and panel:
        start_review(paper, paper.owner_id, panel)
    return jsonify({'status': Paper.objects(paper_id=paper_id).first().status})


# ── Downloads ─────────────────────────────────────────────────────
@papers_bp.route('/<paper_id>/files/<int:version>')
@require_auth
def download_file(paper_id, version):
    paper = find_paper(get_current_user(), paper_id)
    record = PaperVersion.objects(paper_id=paper_id, version_number=version).first() if paper else None
    if not record or not record.file_name:
        return _error('File not found', 404)
    path = file_path(paper_id, record.file_name)
    if not os.path.isfile(path):
        return _error('The file is missing on the server.', 404)
    extension = os.path.splitext(record.file_name)[1]
    response = send_file(path, as_attachment=extension != '.pdf',
                         mimetype='application/pdf' if extension == '.pdf' else 'application/octet-stream',
                         download_name=f'paper-v{version}{extension}')
    response.headers['Cache-Control'] = 'private, no-store'
    return response


@papers_bp.route('/<paper_id>/report')
@require_auth
def download_report(paper_id):
    paper = find_paper(get_current_user(), paper_id)
    if not paper:
        return _error('Paper not found', 404)
    if not Consensus.objects(paper_id=paper_id).first():
        return _error('There is no review to download yet.', 409)
    return send_file(build_report(paper), as_attachment=True, mimetype='application/pdf',
                     download_name=f'peernet-report-v{paper.current_version}.pdf')


@papers_bp.route('/<paper_id>/record')
@require_auth
def download_record(paper_id):
    paper = find_paper(get_current_user(), paper_id)
    if not paper:
        return _error('Paper not found', 404)
    blocks = LedgerBlock.objects(organization_id=paper.organization_id, paper_id=paper_id).order_by('seq')
    return jsonify({'check': ledger.verify_paper(paper), 'public_key': ledger.public_key_pem(),
                    'entries': [block.to_dict() for block in blocks]})
