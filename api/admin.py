"""Administrator actions: people, models and the record."""

from functools import wraps

from flask import Blueprint, jsonify, request

from models.users import User
from utils import ledger
from utils.access_control import is_organization_admin, organization_id_for_user
from utils.ai_provider import clear_model_cache, describe_models
from utils.auth_middleware import get_current_user

admin_bp = Blueprint('admin', __name__)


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


@admin_bp.route('/people/<user_id>', methods=['POST'])
@admin_only
def update_person(user_id):
    admin = get_current_user()
    try:
        person = User.objects(id=user_id, organization_id=organization_id_for_user(admin)).first()
    except Exception:
        person = None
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


@admin_bp.route('/models/check', methods=['POST'])
@admin_only
def check_models():
    clear_model_cache()
    return jsonify(describe_models())


@admin_bp.route('/record/check', methods=['POST'])
@admin_only
def check_record():
    return jsonify(ledger.verify_all(organization_id_for_user(get_current_user())))
