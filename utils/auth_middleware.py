"""Who is signed in."""

from functools import wraps

from flask import g, has_request_context, jsonify, redirect, request, session, url_for

from models.users import User


def get_current_user():
    user_id = session.get('user_id')
    if not user_id:
        return None
    if has_request_context() and getattr(g, 'current_user_id', None) == user_id:
        return g.current_user
    try:
        user = User.objects(id=user_id).first()
    except Exception:
        return None
    if not user or not user.is_active or session.get('version') != user.session_version:
        user = None
    g.current_user_id, g.current_user = user_id, user
    return user


def login_required(function):
    """For pages: send people to the sign-in page and back afterwards."""
    @wraps(function)
    def wrapper(*args, **kwargs):
        if not get_current_user():
            session.clear()
            return redirect(url_for('dashboard.login_page', next=request.full_path.rstrip('?')))
        return function(*args, **kwargs)
    return wrapper


def require_auth(function):
    """For the API: answer with an error."""
    @wraps(function)
    def wrapper(*args, **kwargs):
        if not get_current_user():
            return jsonify({'error': 'Please sign in.'}), 401
        return function(*args, **kwargs)
    return wrapper
