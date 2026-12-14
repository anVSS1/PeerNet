'''
PeerNet Custom Reviewer Model
===============================
User-defined AI reviewer personalities.

Personality Traits (0.0 to 1.0):
- strictness: How harsh vs lenient
- detail_focus: Attention to small details
- innovation_bias: Preference for novel ideas
- writing_standards: Grammar/clarity emphasis
- methodology_rigor: Statistical/methods focus
- optimism: Overall positive vs negative tone

Expertise Areas: methodology, novelty, clarity, theory, application
'''

from mongoengine import Document, StringField, ReferenceField, FloatField, DateTimeField, DictField
from models.users import User
from utils.clock import now

class CustomReviewer(Document):
    user = ReferenceField(User, required=True)
    name = StringField(required=True, max_length=100)
    
    # Personality traits (0.0 to 1.0)
    strictness = FloatField(min_value=0.0, max_value=1.0, default=0.5)
    detail_focus = FloatField(min_value=0.0, max_value=1.0, default=0.5)
    innovation_bias = FloatField(min_value=0.0, max_value=1.0, default=0.5)
    writing_standards = FloatField(min_value=0.0, max_value=1.0, default=0.5)
    methodology_rigor = FloatField(min_value=0.0, max_value=1.0, default=0.5)
    optimism = FloatField(min_value=0.0, max_value=1.0, default=0.5)
    
    # Expertise areas
    expertise = StringField(choices=['methodology', 'novelty', 'clarity', 'theory', 'application', 'ethics'], default='methodology')
    
    created_at = DateTimeField(default=now)
    updated_at = DateTimeField(default=now)
    
    # Free text: what this reviewer should also pay attention to
    instructions = StringField(max_length=600, default='')

    meta = {'collection': 'custom_reviewers', 'strict': False}
    
    def save(self, *args, **kwargs):
        self.updated_at = now()
        return super().save(*args, **kwargs)
    
    def to_dict(self):
        return {
            'id': str(self.id),
            'name': self.name,
            'strictness': self.strictness,
            'detail_focus': self.detail_focus,
            'innovation_bias': self.innovation_bias,
            'writing_standards': self.writing_standards,
            'methodology_rigor': self.methodology_rigor,
            'optimism': self.optimism,
            'expertise': self.expertise,
            'instructions': self.instructions or '',
            'created_at': self.created_at.isoformat() if self.created_at else None
        }
