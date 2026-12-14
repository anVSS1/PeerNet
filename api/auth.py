"""Signing in with a local account or the university's own sign-in (OpenID Connect)."""

import hashlib
import re

from flask import Blueprint, current_app, flash, jsonify, redirect, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from models.users import User
from utils import ledger
from utils.access_control import is_organization_admin
from utils.logger import get_logger
from utils.security import AttemptLimiter

auth_bp = Blueprint('auth', __name__)
logger = get_logger(__name__)

# Failures per account and per address. A whole campus can share one address,
# so the limit per address is much higher.
_per_account = AttemptLimiter(8)
_per_address = AttemptLimiter(150)
_registrations = AttemptLimiter(30)
# Checked when the account does not exist, so both cases take the same time.
_NO_ACCOUNT = generate_password_hash('no such account')


def _password_problem(password: str):
    if len(password) < 10:
        return 'The password needs at least 10 characters.'
    if not re.search(r'[A-Za-z]', password) or not re.search(r'[^A-Za-z]', password):
        return 'Use letters and at least one number or symbol in the password.'
    return None


def _sign_in(user) -> None:
    session.clear()  # a session from before signing in must not survive
    session['user_id'] = str(user.id)


@auth_bp.route('/register', methods=['POST'])
def register():
    if not current_app.config.get('ALLOW_LOCAL_REGISTRATION'):
        return jsonify({'error': 'New accounts are created by your administrator.'}), 403
    if _registrations.blocked(request.remote_addr):
        return jsonify({'error': 'Too many new accounts from this address. Please try again later.'}), 429
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'error': 'Invalid request.'}), 400
    values = {key: str(data.get(key) or '').strip() for key in ('full_name', 'username', 'email')}
    password = data.get('password') if isinstance(data.get('password'), str) else ''
    if not 2 <= len(values['full_name']) <= 100:
        return jsonify({'error': 'Please give your full name.'}), 400
    if not re.fullmatch(r'[A-Za-z0-9_.-]{3,30}', values['username']):
        return jsonify({'error': 'The username needs 3 to 30 letters, numbers, dots, dashes or underscores.'}), 400
    values['email'] = values['email'].lower()
    if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', values['email']):
        return jsonify({'error': 'Please give a valid email address.'}), 400
    problem = _password_problem(password)
    if problem:
        return jsonify({'error': problem}), 400
    if User.objects(username=values['username']).first() or User.objects(email=values['email']).first():
        return jsonify({'error': 'This username or email address is already in use.'}), 409
    _registrations.add(request.remote_addr)
    user = User(organization_id=current_app.config['ORGANIZATION_ID'], **values)
    user.set_password(password)
    user.save()
    _sign_in(user)
    return jsonify({'ok': True}), 201


@auth_bp.route('/login', methods=['POST'])
def login():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'error': 'Invalid request.'}), 400
    name = str(data.get('username') or '').strip()
    password = data.get('password') if isinstance(data.get('password'), str) else ''
    account, address = f'{request.remote_addr}|{name.lower()}', request.remote_addr
    if _per_account.blocked(account) or _per_address.blocked(address):
        return jsonify({'error': 'Too many attempts. Please wait 15 minutes and try again.'}), 429
    user = User.objects(username=name).first() or User.objects(email=name.lower()).first() if name else None
    if user and user.password_hash:
        correct = user.check_password(password)
    else:
        check_password_hash(_NO_ACCOUNT, password)
        correct = False
    if not correct or not user.is_active:
        _per_account.add(account)
        _per_address.add(address)
        return jsonify({'error': 'Wrong username or password.'}), 401
    _per_account.clear(account)
    _sign_in(user)
    return jsonify({'ok': True})


@auth_bp.route('/logout', methods=['POST'])
def logout():
    session.clear()
    return jsonify({'ok': True})


# ── University sign-in ────────────────────────────────────────────
def _get_oidc_client():
    if not current_app.config.get('OIDC_ENABLED'):
        return None
    oauth = current_app.extensions.get('oauth')
    return oauth.create_client('institution') if oauth else None


@auth_bp.route('/sso/login')
def sso_login():
    client = _get_oidc_client()
    if client is None:
        return jsonify({'error': 'University sign-in is not set up.'}), 503
    callback = current_app.config.get('OIDC_REDIRECT_URI') or url_for('auth.sso_callback', _external=True)
    return client.authorize_redirect(callback)


def _refuse(message):
    flash(message, 'error')
    return redirect(url_for('dashboard.login_page'))


@auth_bp.route('/sso/callback')
def sso_callback():
    client = _get_oidc_client()
    if client is None:
        return jsonify({'error': 'University sign-in is not set up.'}), 503
    config = current_app.config
    try:
        token = client.authorize_access_token()
        claims = token.get('userinfo') or client.userinfo()
    except Exception:
        logger.exception('University sign-in failed')
        return _refuse('University sign-in did not work. Please try again.')

    email = (claims.get('email') or '').strip().lower()
    issuer = (claims.get('iss') or config['OIDC_ISSUER']).rstrip('/')
    subject = claims.get('sub')
    if not email or not subject or claims.get('email_verified') is not True:
        return _refuse('Your university account has no confirmed email address.')
    if email.rpartition('@')[2] not in config['OIDC_ALLOWED_EMAIL_DOMAINS']:
        return _refuse('This email address does not belong to this organization.')

    user = User.objects(oidc_issuer=issuer, oidc_subject=subject).first() or User.objects(email=email).first()
    roles = {}
    if user is None:
        username = 'sso_' + hashlib.sha256(f'{issuer}|{subject}'.encode('utf-8')).hexdigest()[:24]
        user = User(username=username, email=email, organization_id=config['ORGANIZATION_ID'])
        if email in config['OIDC_SUPERVISOR_EMAILS']:
            roles['is_supervisor'] = True
    if user.organization_id != config['ORGANIZATION_ID'] or not user.is_active:
        return _refuse('This account cannot be used here. Please ask your administrator.')
    if not user.oidc_subject and user.role != 'org_admin':
        # First university sign-in for this address: whoever set a local password before
        # did not prove they own it. Administrators keep theirs for emergencies.
        user.password_hash = None
    user.oidc_issuer, user.oidc_subject = issuer, subject
    user.full_name = (claims.get('name') or user.full_name or '')[:100] or None
    if email in config['OIDC_ADMIN_EMAILS'] and not is_organization_admin(user):
        roles['role'] = 'org_admin'
    user.save()
    if roles:
        ledger.change_person(user, None, **roles)
    _sign_in(user)
    return redirect(url_for('dashboard.home'))
