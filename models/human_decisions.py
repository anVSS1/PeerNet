"""The supervisor's decision. This is the only decision that counts."""

import uuid

from mongoengine import DateTimeField, Document, IntField, StringField

from config import Config
from utils.clock import now


class HumanDecision(Document):
    decision_id = StringField(required=True, unique=True, default=lambda: str(uuid.uuid4()))
    paper_id = StringField(required=True)
    version_number = IntField(required=True, min_value=1)
    organization_id = StringField(default=Config.ORGANIZATION_ID, required=True)
    supervisor_id = StringField(required=True)
    supervisor_name = StringField()
    decision = StringField(choices=['accepted', 'changes_requested', 'rejected'], required=True)
    feedback = StringField(required=True)
    created_at = DateTimeField(default=now)

    meta = {'collection': 'human_decisions', 'strict': False, 'indexes': ['paper_id', 'organization_id']}

    def save(self, *args, **kwargs):
        if not self._created:
            raise ValueError('A recorded decision cannot be changed. Record a new one instead.')
        return super().save(*args, **kwargs)

    def to_dict(self):
        return {
            'decision_id': self.decision_id,
            'version': self.version_number,
            'decision': self.decision,
            'feedback': self.feedback,
            'supervisor_name': self.supervisor_name,
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }
