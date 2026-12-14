"""
PeerNet configuration
=====================
Everything is read from environment variables (or a .env file).
See .env.example for a commented template and README.md for which models to install.
"""

import os

from dotenv import load_dotenv

load_dotenv()


def _int(name, default):
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


def _float(name, default):
    try:
        return float(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


def _bool(name, default=False):
    return os.getenv(name, str(default)).strip().lower() in ('1', 'true', 'yes', 'on')


def _set(name):
    return {item.strip().lower() for item in os.getenv(name, '').split(',') if item.strip()}


class Config:
    # ── Organization ──────────────────────────────────────────────
    ORGANIZATION_ID = os.getenv('ORGANIZATION_ID', 'default')
    ORGANIZATION_NAME = os.getenv('ORGANIZATION_NAME', '')

    # ── Database (MongoDB on your own server) ─────────────────────
    MONGODB_URI = os.getenv('MONGODB_URI', '')
    MONGODB_DB = os.getenv('MONGODB_DB', 'peernet')
    MONGODB_HOST = os.getenv('MONGODB_HOST', 'localhost')
    MONGODB_PORT = _int('MONGODB_PORT', 27017)
    MONGODB_USERNAME = os.getenv('MONGODB_USERNAME', '')
    MONGODB_PASSWORD = os.getenv('MONGODB_PASSWORD', '')
    MONGODB_AUTH_DB = os.getenv('MONGODB_AUTH_DB', 'admin')

    # ── Files kept on this server ─────────────────────────────────
    DATA_DIR = os.getenv('DATA_DIR', 'data')
    UPLOAD_DIR = os.getenv('UPLOAD_DIR', os.path.join(DATA_DIR, 'papers'))

    # ── AI models ─────────────────────────────────────────────────
    # local_only    : papers may only be sent to machines inside your network (default)
    # external_test : allows a public API, for trying the app with a FAKE paper only
    AI_PROVIDER_MODE = os.getenv('AI_PROVIDER_MODE', 'local_only').strip().lower()
    # Any OpenAI-compatible server: Ollama, vLLM, SGLang, LM Studio, llama.cpp...
    LOCAL_AI_BASE_URL = os.getenv('LOCAL_AI_BASE_URL', 'http://localhost:11434/v1').strip()
    LOCAL_AI_API_KEY = os.getenv('LOCAL_AI_API_KEY', '').strip()
    # Extra host names that belong to you, e.g. gpu.cs.my-university.edu
    AI_ALLOWED_HOSTS = _set('AI_ALLOWED_HOSTS')

    # Models people can choose from, separated by commas. Each entry is
    #   model-name            or  model-name|Label shown to people
    #   model-name@http://other-gpu-server:8000/v1|Label
    # Leave empty to offer every chat model installed on the server.
    REVIEWER_MODELS = os.getenv('REVIEWER_MODELS', '')
    # Writes the combined assessment. Empty = first reviewer model.
    CONSENSUS_MODEL = os.getenv('CONSENSUS_MODEL', '').strip()
    # Reads scanned PDF pages (must accept images). Empty = scans are refused.
    VISION_MODEL = os.getenv('VISION_MODEL', '').strip()
    # Finds related papers. Empty = only copied text is checked.
    EMBEDDING_MODEL = os.getenv('EMBEDDING_MODEL', '').strip()

    # auto: use the text inside the PDF, ask the vision model only for pages without any
    # vision: always read page images with the vision model (best for formulas and tables)
    PDF_READING_MODE = os.getenv('PDF_READING_MODE', 'auto').strip().lower()
    MAX_PDF_PAGES = _int('MAX_PDF_PAGES', 120)

    # Must match the context size configured on the model server.
    MODEL_CONTEXT_TOKENS = _int('MODEL_CONTEXT_TOKENS', 65536)
    AI_MAX_OUTPUT_TOKENS = _int('AI_MAX_OUTPUT_TOKENS', 12000)
    AI_TIMEOUT_SECONDS = _float('AI_TIMEOUT_SECONDS', 900)
    # Papers worked on at the same time, and reviewers at the same time for each of them.
    # The model server can get up to PAPERS_AT_ONCE x AI_MAX_PARALLEL review requests together.
    PAPERS_AT_ONCE = max(1, _int('PAPERS_AT_ONCE', 2))
    AI_MAX_PARALLEL = max(1, _int('AI_MAX_PARALLEL', 2))
    REVIEW_LANGUAGE = os.getenv('REVIEW_LANGUAGE', 'English').strip()

    # ── Review panel ──────────────────────────────────────────────
    MIN_REVIEWERS = max(1, _int('MIN_REVIEWERS', 2))
    MAX_REVIEWERS = max(1, _int('MAX_REVIEWERS', 7))

    # ── Similarity with other papers on this server ───────────────
    # Share of the text found word for word in another person's paper.
    COPIED_TEXT_THRESHOLD = _float('COPIED_TEXT_THRESHOLD', 0.30)
    # Closeness in meaning (embedding model). Papers on one topic are often above 0.8.
    PLAGIARISM_SIMILARITY_THRESHOLD = _float('PLAGIARISM_SIMILARITY_THRESHOLD', 0.95)

    # ── Looking up public papers by arXiv ID, DOI or PubMed ID ────
    # Only the ID leaves the server. Turn off on a server without internet.
    ONLINE_LOOKUP_ENABLED = _bool('ONLINE_LOOKUP_ENABLED', True)

    # ── Tamper-evident record ─────────────────────────────────────
    # Keep both files on a disk the database administrator cannot write to.
    LEDGER_KEY_FILE = os.getenv('LEDGER_KEY_FILE', os.path.join(DATA_DIR, 'ledger', 'signing_key.pem'))
    LEDGER_CHECKPOINT_FILE = os.getenv(
        'LEDGER_CHECKPOINT_FILE', os.path.join(DATA_DIR, 'ledger', 'checkpoints.jsonl'))

    # ── Web server ────────────────────────────────────────────────
    SECRET_KEY = os.getenv('SECRET_KEY', 'dev-secret-key-change-in-production')
    DEBUG = _bool('DEBUG')
    ALLOW_LOCAL_REGISTRATION = _bool('ALLOW_LOCAL_REGISTRATION')
    MAX_CONTENT_LENGTH = _int('MAX_CONTENT_LENGTH', 50 * 1024 * 1024)
    HOST = os.getenv('HOST', '127.0.0.1')
    PORT = _int('PORT', 5000)
    TRUST_PROXY = _bool('TRUST_PROXY')
    # The address people open, for links in emails. Never taken from a request, which can be forged.
    PUBLIC_URL = os.getenv('PUBLIC_URL', '').strip().rstrip('/')
    PASSWORD_LINK_MINUTES = max(5, _int('PASSWORD_LINK_MINUTES', 30))
    LOG_LEVEL = os.getenv('LOG_LEVEL', 'INFO')
    LOG_FILE = os.getenv('LOG_FILE', 'logs/peernet.log')

    # ── Email through your own mail server (optional) ─────────────
    SMTP_HOST = os.getenv('SMTP_HOST', '').strip()
    SMTP_PORT = _int('SMTP_PORT', 587)
    SMTP_SECURITY = os.getenv('SMTP_SECURITY', 'starttls').strip().lower()
    SMTP_USERNAME = os.getenv('SMTP_USERNAME', '').strip()
    SMTP_PASSWORD = os.getenv('SMTP_PASSWORD', '')
    MAIL_FROM = os.getenv('MAIL_FROM', '').strip()

    # ── University sign-in (OpenID Connect) ───────────────────────
    OIDC_ENABLED = _bool('OIDC_ENABLED')
    OIDC_ISSUER = os.getenv('OIDC_ISSUER', '').rstrip('/')
    OIDC_CLIENT_ID = os.getenv('OIDC_CLIENT_ID', '')
    OIDC_CLIENT_SECRET = os.getenv('OIDC_CLIENT_SECRET', '')
    OIDC_REDIRECT_URI = os.getenv('OIDC_REDIRECT_URI', '')
    OIDC_ALLOWED_EMAIL_DOMAINS = _set('OIDC_ALLOWED_EMAIL_DOMAINS')
    OIDC_ADMIN_EMAILS = _set('OIDC_ADMIN_EMAILS')
    OIDC_SUPERVISOR_EMAILS = _set('OIDC_SUPERVISOR_EMAILS')
