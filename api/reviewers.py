"""Reviewer personas: presets, custom ones, and the author's saved panel."""

import math

from flask import Blueprint, jsonify, request

from agents.personas import EXPERTISE, PRESETS, TRAITS, persona_instructions
from models.custom_reviewers import CustomReviewer
from utils.ai_provider import describe_models
from utils.auth_middleware import get_current_user, require_auth

reviewers_bp = Blueprint('reviewers', __name__)


def _trait(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
            or not 0 <= value <= 1:
        raise ValueError('Each slider must be a number between 0 and 1.')
    return float(value)


def read_persona(data):
    """Check a persona sent by the browser. Raises ValueError."""
    if not isinstance(data, dict):
        raise ValueError('Invalid request.')
    name = ' '.join(str(data.get('name') or '').split())
    if not 2 <= len(name) <= 60:
        raise ValueError('Give the reviewer a name of 2 to 60 characters.')
    if data.get('expertise') not in EXPERTISE:
        raise ValueError('Choose a main area.')
    instructions = data.get('instructions') or ''
    if not isinstance(instructions, str) or len(instructions) > 600:
        raise ValueError('The extra instructions can have at most 600 characters.')
    return {'name': name, 'expertise': data['expertise'], 'instructions': instructions.strip(),
            'traits': {trait: _trait(data.get(trait, 0.5)) for trait in TRAITS}}


def _find(reviewer_id):
    try:
        return CustomReviewer.objects(id=reviewer_id, user=get_current_user()).first()
    except Exception:
        return None


@reviewers_bp.errorhandler(ValueError)
def _invalid(error):
    return jsonify({'error': str(error)}), 400


@reviewers_bp.route('', methods=['GET'])
@require_auth
def list_reviewers():
    custom = CustomReviewer.objects(user=get_current_user()).order_by('name')
    return jsonify({'presets': PRESETS, 'custom': [reviewer.to_dict() for reviewer in custom]})


@reviewers_bp.route('', methods=['POST'])
@require_auth
def create_reviewer():
    persona = read_persona(request.get_json(silent=True))
    user = get_current_user()
    if CustomReviewer.objects(user=user).count() >= 30:
        raise ValueError('You can keep up to 30 reviewers. Delete one first.')
    reviewer = CustomReviewer(user=user, name=persona['name'], expertise=persona['expertise'],
                              instructions=persona['instructions'], **persona['traits']).save()
    return jsonify({'reviewer': reviewer.to_dict()}), 201


@reviewers_bp.route('/<reviewer_id>', methods=['PUT'])
@require_auth
def update_reviewer(reviewer_id):
    persona = read_persona(request.get_json(silent=True))
    reviewer = _find(reviewer_id)
    if not reviewer:
        return jsonify({'error': 'Reviewer not found'}), 404
    for field in ('name', 'expertise', 'instructions'):
        setattr(reviewer, field, persona[field])
    for trait, value in persona['traits'].items():
        setattr(reviewer, trait, value)
    reviewer.save()
    return jsonify({'reviewer': reviewer.to_dict()})


@reviewers_bp.route('/<reviewer_id>', methods=['DELETE'])
@require_auth
def delete_reviewer(reviewer_id):
    reviewer = _find(reviewer_id)
    if not reviewer:
        return jsonify({'error': 'Reviewer not found'}), 404
    reviewer.delete()
    return jsonify({'ok': True})


@reviewers_bp.route('/preview', methods=['POST'])
@require_auth
def preview():
    """The exact persona text the model will receive."""
    return jsonify({'instructions': persona_instructions(read_persona(request.get_json(silent=True)))})


@reviewers_bp.route('/models', methods=['GET'])
@require_auth
def models():
    """Models people can choose, and whether the server has them ready. No server addresses."""
    status = describe_models()
    return jsonify({'models': [{key: model[key] for key in ('name', 'label', 'ready', 'problem')}
                               for model in status['reviewers']], 'any_ready': status['any_ready']})


@reviewers_bp.route('/panel', methods=['POST'])
@require_auth
def save_panel():
    """Remember the chosen panel for next time."""
    from utils.assessment_jobs import build_panel
    user = get_current_user()
    choice = (request.get_json(silent=True) or {}).get('panel')
    panel = build_panel(user, choice)
    user.preferences = {**(user.preferences or {}),
                        'panel': [{'id': member['persona_id'], 'model': member['model']} for member in panel]}
    user.save()
    return jsonify({'ok': True})
