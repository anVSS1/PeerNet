"""What one AI reviewer wrote about one version of a paper."""

from mongoengine import (DateTimeField, DictField, Document, FloatField, IntField, ListField,
                         StringField)

from utils.clock import now


class Review(Document):
    paper_id = StringField(required=True)
    version_number = IntField(default=1)
    run_id = StringField(required=True)
    reviewer_id = StringField(required=True)  # place in the panel: r1, r2...
    reviewer_name = StringField()
    persona = DictField()
    model = StringField()

    summary = StringField()
    scores = DictField()
    recommendation = StringField()
    strengths = ListField(DictField())   # point, section, quote, quote_found
    weaknesses = ListField(DictField())  # point, why, fix, severity, section, quote, quote_found
    questions = ListField(StringField())
    uncertainty = StringField()
    confidence = FloatField(min_value=0.0, max_value=1.0)
    created_at = DateTimeField(default=now)

    meta = {'collection': 'reviews', 'strict': False, 'indexes': ['paper_id', 'run_id']}

    def to_dict(self):
        return {
            'reviewer_id': self.reviewer_id,
            'reviewer_name': self.reviewer_name,
            'persona': dict(self.persona or {}),
            'model': self.model,
            'summary': self.summary,
            'scores': dict(self.scores or {}),
            'recommendation': self.recommendation,
            'strengths': [dict(item) for item in self.strengths or []],
            'weaknesses': [dict(item) for item in self.weaknesses or []],
            'questions': list(self.questions or []),
            'uncertainty': self.uncertainty,
            'confidence': self.confidence,
        }
