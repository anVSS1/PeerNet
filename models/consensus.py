"""The combined assessment of the AI panel. Advice only: a person decides."""

from mongoengine import (DateTimeField, DictField, Document, FloatField, IntField, ListField,
                         StringField)

from utils.clock import now


class Consensus(Document):
    paper_id = StringField(required=True)
    version_number = IntField(default=1)
    run_id = StringField(required=True, unique=True)
    rubric_version = StringField()
    model = StringField()

    recommendation = StringField(required=True)
    scores = DictField()
    score_reason = StringField()
    assessment = StringField()
    strengths = ListField(StringField())
    limits = ListField(StringField())
    fixes = ListField(DictField())          # priority, section, problem, fix, raised_by
    disagreements = ListField(DictField())  # topic, positions, resolution
    checks = ListField(DictField())         # what the automatic fairness checks noticed
    confidence = FloatField(min_value=0.0, max_value=1.0)
    written_by = StringField(choices=['model', 'statistics'], default='model')
    failed_reviewers = ListField(StringField())
    created_at = DateTimeField(default=now)

    meta = {'collection': 'consensus', 'strict': False, 'indexes': ['paper_id']}

    def to_dict(self):
        return {
            'run_id': self.run_id,
            'version': self.version_number,
            'model': self.model,
            'recommendation': self.recommendation,
            'scores': dict(self.scores or {}),
            'score_reason': self.score_reason,
            'assessment': self.assessment,
            'strengths': list(self.strengths or []),
            'limits': list(self.limits or []),
            'fixes': [dict(item) for item in self.fixes or []],
            'disagreements': [dict(item) for item in self.disagreements or []],
            'checks': [dict(item) for item in self.checks or []],
            'confidence': self.confidence,
            'written_by': self.written_by,
            'failed_reviewers': list(self.failed_reviewers or []),
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }
