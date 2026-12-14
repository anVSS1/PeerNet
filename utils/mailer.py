"""
Email through the organization's own mail server. Optional.

Messages never hold a title, a name or any text of a paper: only that something
is waiting, and a link to this site. No outside email service is used.
"""

import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from typing import Optional
from urllib.parse import urlsplit

from config import Config
from utils import jobs

SECURITY = ('starttls', 'ssl', 'none')


def is_set_up() -> bool:
    return bool(Config.SMTP_HOST)


def settings_problem() -> Optional[str]:
    """What is wrong with the mail settings, checked when the app starts."""
    if not is_set_up():
        return None
    if not Config.MAIL_FROM or not Config.PUBLIC_URL:
        return 'Email also needs MAIL_FROM and PUBLIC_URL.'
    if not Config.PUBLIC_URL.startswith(('https://', 'http://')):
        return 'PUBLIC_URL must start with https:// (or http:// for a try-out).'
    if Config.SMTP_SECURITY not in SECURITY:
        return 'SMTP_SECURITY must be starttls, ssl or none.'
    if Config.SMTP_SECURITY == 'none' and Config.SMTP_USERNAME:
        return 'SMTP_SECURITY=none would send the mail password unprotected. Use starttls or ssl.'
    return None


def deliver(to: str, subject: str, text: str) -> None:
    """Send one message now. Raises when the mail server refuses it."""
    message = EmailMessage()
    message['From'], message['To'], message['Subject'] = Config.MAIL_FROM, to, subject
    message['Date'] = formatdate()
    message['Message-ID'] = make_msgid(domain=urlsplit(Config.PUBLIC_URL).hostname)
    message['Auto-Submitted'] = 'auto-generated'
    place = f' at {Config.ORGANIZATION_NAME}' if Config.ORGANIZATION_NAME else ''
    message.set_content(f'{text}\n\nThis message was sent automatically by PeerNet{place}.\n')

    secure = ssl.create_default_context()
    if Config.SMTP_SECURITY == 'ssl':
        server = smtplib.SMTP_SSL(Config.SMTP_HOST, Config.SMTP_PORT, timeout=20, context=secure)
    else:
        server = smtplib.SMTP(Config.SMTP_HOST, Config.SMTP_PORT, timeout=20)
    with server:
        if Config.SMTP_SECURITY == 'starttls':
            server.starttls(context=secure)
        if Config.SMTP_USERNAME:
            server.login(Config.SMTP_USERNAME, Config.SMTP_PASSWORD)
        server.send_message(message)


def send(person, subject: str, text: str) -> None:
    """Send in the background. A mail server that is down never stops the work in PeerNet."""
    if is_set_up() and person is not None and person.is_active:
        jobs.start('mail', deliver, person.email, subject, text)


def paper_waiting(supervisor, paper_id: str) -> None:
    send(supervisor, 'A paper is waiting for you',
         f'A paper is waiting for your decision.\n\nOpen it: {Config.PUBLIC_URL}/paper/{paper_id}')


def decision_made(author, paper_id: str) -> None:
    send(author, 'Your supervisor answered',
         f'There is a decision on your paper.\n\nRead it: {Config.PUBLIC_URL}/paper/{paper_id}')
