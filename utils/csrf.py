"""
PeerNet CSRF Protection
=========================
Lightweight per-session synchronizer token CSRF protection with zero external
dependencies. Exposes `csrf_token()` to Jinja templates and validates
`X-CSRFToken` / `X-CSRF-Token` headers or `csrf_token` form fields on
state-changing requests.
"""

import hmac
import secrets
from flask import abort, current_app, jsonify, request, session

SAFE_METHODS = ('GET', 'HEAD', 'OPTIONS', 'TRACE')


def generate_csrf_token() -> str:
    """Return the current session's CSRF token, creating one if absent."""
    token = session.get('_csrf_token')
    if not token or not isinstance(token, str):
        token = secrets.token_urlsafe(32)
        session['_csrf_token'] = token
    return token


def _is_valid_csrf(submitted: str, expected: str) -> bool:
    if not submitted or not expected:
        return False
    if not isinstance(submitted, str) or not isinstance(expected, str):
        return False
    return hmac.compare_digest(submitted, expected)


def init_csrf(app) -> None:
    """Register template helper and before_request CSRF validation on a Flask app."""
    app.jinja_env.globals['csrf_token'] = generate_csrf_token

    @app.before_request
    def _verify_csrf():
        if not current_app.config.get('WTF_CSRF_ENABLED', True):
            return None
        if request.method in SAFE_METHODS:
            return None

        expected = session.get('_csrf_token', '')
        submitted = (
            request.headers.get('X-CSRFToken')
            or request.headers.get('X-CSRF-Token')
            or request.form.get('csrf_token', '')
        )

        if not _is_valid_csrf(submitted, expected):
            if request.path.startswith('/api/') or request.is_json:
                return jsonify({'error': 'CSRF token missing or invalid'}), 403
            abort(403)
        return None
