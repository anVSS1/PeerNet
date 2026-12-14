"""Administrator actions: people, papers, models and the record."""

from functools import wraps

from flask import Blueprint, jsonify, request

from config import Config
from models.users import User
from utils import ledger, passwords
from utils.access_control import find_paper, is_organization_admin, organization_id_for_user
from utils.ai_provider import clear_model_cache, describe_models
from utils.auth_middleware import get_current_user
from utils.deletion import delete_paper
from utils.logger import get_logger

admin_bp = Blueprint('admin', __name__)
logger = get_logger(__name__)


def admin_only(function):
    @wraps(function)
    def wrapper(*args, **kwargs):
        user = get_current_user()
        if not user:
            return jsonify({'error': 'Please sign in.'}), 401
        if not is_organization_admin(user):
            return jsonify({'error': 'Only an administrator can do this.'}), 403
        return function(*args, **kwargs)
    return wrapper


def _person(admin, user_id):
    try:
        return User.objects(id=user_id, organization_id=organization_id_for_user(admin)).first()
    except Exception:  # not a valid ID
        return None


@admin_bp.route('/people/<user_id>', methods=['POST'])
@admin_only
def update_person(user_id):
    admin = get_current_user()
    person = _person(admin, user_id)
    if not person:
        return jsonify({'error': 'Person not found'}), 404
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'error': 'Invalid request'}), 400
    changes = {}
    for field in ('is_supervisor', 'is_active'):
        if isinstance(data.get(field), bool):
            changes[field] = data[field]
    if isinstance(data.get('is_admin'), bool):
        changes['role'] = 'org_admin' if data['is_admin'] else 'member'
    if person.id == admin.id and (changes.get('is_active') is False or changes.get('role') == 'member'):
        return jsonify({'error': 'You cannot remove your own administrator access.'}), 409
    if not changes:
        return jsonify({'error': 'Nothing to change'}), 400
    ledger.change_person(person, admin.id, **changes)
    return jsonify({'person': {key: person.to_dict()[key] for key in
                               ('id', 'name', 'role', 'is_supervisor', 'is_active')}})


@admin_bp.route('/people/<user_id>/password-link', methods=['POST'])
@admin_only
def password_link(user_id):
    """For somebody who forgot their password when email is not set up. Who made the link is recorded."""
    admin = get_current_user()
    person = _person(admin, user_id)
    if not person:
        return jsonify({'error': 'Person not found'}), 404
    if person.role == 'org_admin':
        return jsonify({'error': 'An administrator gets a new password on the server, with create-admin.'}), 409
    if not passwords.can_reset(person):
        return jsonify({'error': 'This person has no password here, or cannot sign in.'}), 409
    link = passwords.create_link(person, Config.PUBLIC_URL or request.url_root)
    ledger.append('password_link_created', None, admin.id, {'person': str(person.id)},
                  organization_id=person.organization_id)
    return jsonify({'link': link, 'minutes': Config.PASSWORD_LINK_MINUTES, 'name': person.name})


@admin_bp.route('/papers/<paper_id>/delete', methods=['POST'])
@admin_only
def remove_paper(paper_id):
    admin = get_current_user()
    paper = find_paper(admin, paper_id)
    if not paper:
        return jsonify({'error': 'Paper not found'}), 404
    data = request.get_json(silent=True)
    reason = data.get('reason') if isinstance(data, dict) else None
    reason = reason.strip()[:500] if isinstance(reason, str) else ''
    if len(reason) < 10:
        return jsonify({'error': 'Please give a reason of at least 10 characters.'}), 400
    try:
        if not delete_paper(paper, admin, reason):
            return jsonify({'error': 'This paper is being read or reviewed. Please wait until that is done.'}), 409
    except OSError:
        logger.exception('A file of paper %s could not be removed', paper_id)
        return jsonify({'error': 'A file of this paper is in use. Please try again in a moment.'}), 500
    return jsonify({'ok': True})


@admin_bp.route('/models/check', methods=['POST'])
@admin_only
def check_models():
    clear_model_cache()
    return jsonify(describe_models())


@admin_bp.route('/record/check', methods=['POST'])
@admin_only
def check_record():
    return jsonify(ledger.verify_all(organization_id_for_user(get_current_user())))
