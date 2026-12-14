"""
PeerNet
=======
Private paper review for one organization: a panel of locally hosted AI
reviewers advises, a supervisor decides, and a signed record keeps both honest.
"""

import secrets
import sys

import click
from flask import Flask, jsonify, request
from mongoengine import connect

from api.admin import admin_bp
from api.auth import auth_bp
from api.papers import papers_bp
from api.reviewers import reviewers_bp
from config import Config
from dashboard.routes import dashboard_bp, register_template_helpers
from utils.csrf import init_csrf
from utils.logger import get_logger, setup_logging

INSECURE_KEYS = (None, '', 'dev-secret-key-change-in-production', 'replace_with_output_of_python_secrets_token_hex_32')


def connect_database(app):
    if app.config['MONGODB_URI']:
        connect(db=app.config['MONGODB_DB'], host=app.config['MONGODB_URI'])
    else:
        connect(db=app.config['MONGODB_DB'], host=app.config['MONGODB_HOST'], port=app.config['MONGODB_PORT'],
                username=app.config['MONGODB_USERNAME'] or None, password=app.config['MONGODB_PASSWORD'] or None,
                authentication_source=app.config['MONGODB_AUTH_DB'])


def create_app(config_class=Config):
    app = Flask(__name__, template_folder='dashboard/templates', static_folder='static')
    app.config.from_object(config_class)
    setup_logging(app.config['LOG_LEVEL'], app.config['LOG_FILE'])
    logger = get_logger(__name__)

    if app.config['SECRET_KEY'] in INSECURE_KEYS:
        if not app.config['DEBUG']:
            raise RuntimeError('Set SECRET_KEY in .env. Create one with: '
                               'python -c "import secrets; print(secrets.token_hex(32))"')
        app.config['SECRET_KEY'] = secrets.token_hex(32)
    if app.config['AI_PROVIDER_MODE'] not in ('local_only', 'external_test'):
        raise RuntimeError('AI_PROVIDER_MODE must be local_only or external_test.')
    if app.config['AI_PROVIDER_MODE'] == 'external_test':
        logger.warning('TEST MODE: papers may be sent to AI services outside this organization.')

    app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax',
                      SESSION_COOKIE_SECURE=not app.config['DEBUG'])

    from utils.mailer import settings_problem
    if settings_problem():
        raise RuntimeError(settings_problem())

    if app.config['TRUST_PROXY']:
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

    if app.config['OIDC_ENABLED']:
        needed = ('OIDC_ISSUER', 'OIDC_CLIENT_ID', 'OIDC_CLIENT_SECRET', 'OIDC_ALLOWED_EMAIL_DOMAINS')
        missing = [name for name in needed if not app.config[name]]
        if missing:
            raise RuntimeError('University sign-in also needs: ' + ', '.join(missing))
        from authlib.integrations.flask_client import OAuth
        oauth = OAuth(app)
        oauth.register(
            name='institution',
            server_metadata_url=f"{app.config['OIDC_ISSUER']}/.well-known/openid-configuration",
            client_id=app.config['OIDC_CLIENT_ID'], client_secret=app.config['OIDC_CLIENT_SECRET'],
            client_kwargs={'scope': 'openid email profile'})
        app.extensions['oauth'] = oauth

    init_csrf(app)
    register_template_helpers(app)
    connect_database(app)

    app.register_blueprint(papers_bp, url_prefix='/api/papers')
    app.register_blueprint(reviewers_bp, url_prefix='/api/reviewers')
    app.register_blueprint(auth_bp, url_prefix='/api/auth')
    app.register_blueprint(admin_bp, url_prefix='/api/admin')
    app.register_blueprint(dashboard_bp)

    register_commands(app)
    register_responses(app, logger)
    return app


def register_responses(app, logger):
    @app.get('/health/live')
    def liveness():
        return jsonify({'status': 'ok'})

    @app.get('/health/ready')
    def readiness():
        try:
            from mongoengine.connection import get_db
            get_db().command('ping')
            return jsonify({'status': 'ready'})
        except Exception:
            logger.exception('The database does not answer')
            return jsonify({'status': 'not_ready'}), 503

    @app.errorhandler(413)
    def too_large(_error):
        limit = app.config['MAX_CONTENT_LENGTH'] // (1024 * 1024)
        return jsonify({'error': f'This file is too large. The limit is {limit} MB.'}), 413

    @app.errorhandler(500)
    def server_error(_error):
        if request.path.startswith('/api/'):
            return jsonify({'error': 'Something went wrong on the server. Please try again.'}), 500
        return 'Something went wrong on the server. Please go back and try again.', 500

    @app.after_request
    def security_headers(response):
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Referrer-Policy'] = 'same-origin'
        response.headers['Permissions-Policy'] = 'geolocation=(), camera=(), microphone=()'
        # Everything the pages need is served from here, so nothing else is allowed to load.
        response.headers['Content-Security-Policy'] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; object-src 'none'; "
            "base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
        if response.mimetype == 'text/html':
            response.headers['Cache-Control'] = 'no-store'
        return response


def register_commands(app):
    @app.cli.command('create-admin')
    def create_admin():
        """Create an administrator, or make an existing person one."""
        from models.users import User
        from utils import ledger
        email = click.prompt('Email').strip().lower()
        user = User.objects(email=email).first()
        if user is None:
            user = User(email=email, username=click.prompt('Username').strip(), full_name=click.prompt('Full name').strip(),
                        organization_id=app.config['ORGANIZATION_ID'])
        elif user.organization_id != app.config['ORGANIZATION_ID']:
            raise click.ClickException('That account belongs to a different organization.')
        password = click.prompt('Password', hide_input=True, confirmation_prompt=True)
        if len(password) < 12:
            raise click.ClickException('An administrator password needs at least 12 characters.')
        user.set_password(password)
        ledger.change_person(user, None, role='org_admin', is_active=True)
        click.echo(f'{user.name} is now an administrator.')

    @app.cli.command('check-record')
    @click.option('--checkpoints', type=click.Path(exists=True), help='A copy of the checkpoint file kept elsewhere.')
    def check_record(checkpoints):
        """Check the whole signed record. Exits with an error when something was changed."""
        from utils import ledger
        result = ledger.verify_all(checkpoint_file=checkpoints)
        for error in result['errors']:
            click.echo(f"Entry {error['seq'] or '-'} (paper {error['paper_id'] or '-'}): {error['problem']}")
        click.echo(f"{result['entries']} entries checked against {result['checkpoints']} checkpoints: "
                   + ('nothing was changed.' if result['valid'] else f"{len(result['errors'])} problems found."))
        sys.exit(0 if result['valid'] else 1)

    @app.cli.command('check-mail')
    @click.argument('address')
    def check_mail(address):
        """Send a test message to ADDRESS through your mail server."""
        from utils import mailer
        if not mailer.is_set_up():
            raise click.ClickException('Email is not set up. Fill in SMTP_HOST, MAIL_FROM and PUBLIC_URL.')
        try:
            mailer.deliver(address, 'Test message', 'Email from PeerNet works.')
        except OSError as exc:  # also covers every error of the mail server
            raise click.ClickException(f'The mail server did not accept the message: {exc}')
        click.echo('Sent.')

    @app.cli.command('check-models')
    def check_models():
        """Show which AI models are set up and whether the model server has them."""
        from utils.ai_provider import describe_models
        status = describe_models()
        rows = [('reviewer', model) for model in status['reviewers']]
        rows += [(role, status[role]) for role in ('consensus', 'vision', 'embedding')]
        for role, model in rows:
            state = 'not set' if not model else 'ready' if model['ready'] else model['problem']
            click.echo(f"{role:10} {model['name'] if model else '-':32} {state}")


if __name__ == '__main__':
    application = create_app()
    from utils.jobs import recover_after_restart
    recover_after_restart()
    print(f"PeerNet is running on http://{application.config['HOST']}:{application.config['PORT']}")
    application.run(host=application.config['HOST'], port=application.config['PORT'],
                    debug=False, threaded=True)
