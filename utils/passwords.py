"""
Changing and resetting passwords of local accounts.

A reset link is made, stored and checked on this server. Only a fingerprint of
it is kept, it works once, and a newer link replaces an older one.
"""

import hashlib
import re
import secrets
from datetime import timedelta
from typing import Optional

from config import Config
from models.users import User
from utils import ledger, mailer
from utils.clock import now


def password_problem(password: str) -> Optional[str]:
    if len(password) < 10:
        return 'The password needs at least 10 characters.'
    if not re.search(r'[A-Za-z]', password) or not re.search(r'[^A-Za-z]', password):
        return 'Use letters and at least one number or symbol in the password.'
    return None


def can_reset(user) -> bool:
    """People who only use the university's sign-in have no password here, and must not get one."""
    return bool(user and user.is_active and user.password_hash)


def _fingerprint(token: str) -> str:
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


def create_link(user, site: str) -> str:
    token = secrets.token_urlsafe(32)
    User.objects(id=user.id).update(
        set__reset_hash=_fingerprint(token),
        set__reset_expires=now() + timedelta(minutes=Config.PASSWORD_LINK_MINUTES))
    # After the #, so browsers never send it in an address and no web server writes it to a log.
    return f'{site.rstrip("/")}/reset-password#{token}'


def email_link(email: str) -> None:
    """Background job. Says nothing when there is no such account."""
    user = User.objects(email=email, organization_id=Config.ORGANIZATION_ID).first()
    if can_reset(user):
        mailer.deliver(user.email, 'Choose a new password',
                       'Somebody asked for a new PeerNet password for this address.\n\n'
                       f'Choose one here: {create_link(user, Config.PUBLIC_URL)}\n\n'
                       f'The link works once, for {Config.PASSWORD_LINK_MINUTES} minutes. '
                       'If this was not you, you can ignore this message: your password stays the same.')


def use_link(token: str, password: str):
    """Set the new password and return the person, or None when the link is wrong, used or too old."""
    user = User.objects(reset_hash=_fingerprint(token), reset_expires__gt=now()).first() if token else None
    if not can_reset(user):
        return None
    if not User.objects(id=user.id, reset_hash=user.reset_hash).update(
            unset__reset_hash=True, unset__reset_expires=True):
        return None  # used by somebody else a moment ago
    user.reload()
    change(user, password, 'link')
    return user


def change(user, password: str, how: str) -> None:
    """Save a new password. Every device that was signed in has to sign in again."""
    user.set_password(password)
    user.reset_hash = user.reset_expires = None
    user.save()
    ledger.append('password_changed', None, user.id, {'person': str(user.id), 'how': how},
                  organization_id=user.organization_id)
    mailer.send(user, 'Your password was changed',
                'The password of your PeerNet account was changed.\n\n'
                'If this was not you, tell your administrator now.')
