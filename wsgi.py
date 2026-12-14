"""
Entry point for gunicorn. Run exactly one worker process: reviews run inside it.
For commands use `flask --app app ...`, not this file, because loading it marks
unfinished reviews as interrupted.
"""

from app import create_app
from utils.jobs import recover_after_restart

app = create_app()
recover_after_restart()
