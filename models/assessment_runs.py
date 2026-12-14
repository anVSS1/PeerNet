"""One run of the AI panel on one version of a paper. Locked once it has ended."""

import uuid

from mongoengine import DateTimeField, DictField, Document, IntField, ListField, StringField

from config import Config
from utils.clock import now

TERMINAL_RUN_STATUSES = ('completed', 'partial_failure', 'failed', 'cancelled')


class AssessmentRun(Document):
    run_id = StringField(required=True, unique=True, default=lambda: str(uuid.uuid4()))
    paper_id = StringField(required=True)
    version_number = IntField(default=1, min_value=1)
    organization_id = StringField(default=Config.ORGANIZATION_ID, required=True)
    user_id = StringField()

    panel = ListField(DictField())  # exact reviewers used: persona, traits, model
    rubric_version = StringField()
    status = StringField(choices=('queued', 'running') + TERMINAL_RUN_STATUSES, default='queued', required=True)
    progress = IntField(default=0, min_value=0, max_value=100)
    current_step = StringField(default='Waiting to start')
    reviewer_states = DictField()  # {'r1': {'state': 'reading' | 'done' | 'failed', 'error': None}}
    error_message = StringField()

    started_at = DateTimeField()
    completed_at = DateTimeField()
    created_at = DateTimeField(default=now)

    meta = {
        'collection': 'assessment_runs',
        'strict': False,
        'indexes': ['paper_id', 'organization_id', 'status', ('paper_id', '-created_at')],
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._locked = (not self._created) and self.status in TERMINAL_RUN_STATUSES

    def save(self, *args, **kwargs):
        if getattr(self, '_locked', False):
            raise ValueError('A finished assessment run cannot be changed.')
        result = super().save(*args, **kwargs)
        self._locked = self.status in TERMINAL_RUN_STATUSES
        return result

    def to_dict(self):
        return {
            'run_id': self.run_id,
            'paper_id': self.paper_id,
            'version': self.version_number,
            'panel': [dict(member) for member in self.panel or []],
            'rubric_version': self.rubric_version,
            'status': self.status,
            'progress': self.progress,
            'current_step': self.current_step,
            'reviewer_states': {key: dict(value) for key, value in (self.reviewer_states or {}).items()},
            'error_message': self.error_message,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'completed_at': self.completed_at.isoformat() if self.completed_at else None,
        }
