"""A paper and where it is in its life."""

from mongoengine import (DateTimeField, DictField, Document, FloatField, IntField, ListField,
                         ReferenceField, StringField)

from config import Config
from utils.clock import now

# processing         the file is being read
# error              the file could not be read
# held               too similar to someone else's paper; an administrator must look
# ready              can be reviewed by the AI panel
# reviewing          the AI panel is working
# reviewed           the AI assessment is done
# submitted          waiting for the supervisor
# accepted / changes_requested / rejected    the supervisor's decision
# deleting           an administrator is removing it; only seen if that was interrupted
PAPER_STATUSES = ('processing', 'error', 'held', 'ready', 'reviewing', 'reviewed',
                  'submitted', 'accepted', 'changes_requested', 'rejected', 'deleting')
DECIDED = ('accepted', 'changes_requested', 'rejected')


class Paper(Document):
    paper_id = StringField(required=True, unique=True)
    organization_id = StringField(default=Config.ORGANIZATION_ID, required=True)
    user_id = ReferenceField('User', required=True)

    current_version = IntField(default=1, min_value=1)
    title = StringField(required=True)
    authors = ListField(StringField())
    year = StringField()
    abstract = StringField()
    doi = StringField()
    keywords = ListField(StringField())
    full_text = StringField()
    outline = ListField(DictField())  # [{'title': 'Methods', 'text': '...'}] in reading order
    source = StringField(choices=['pdf', 'latex', 'text', 'arxiv', 'doi', 'pubmed'])
    source_id = StringField()

    status = StringField(choices=PAPER_STATUSES, default='processing')
    status_message = StringField()
    pending_panel = ListField(DictField())  # reviewers to start once the file has been read

    # What the checks found while reading the file
    reading_notes = ListField(StringField())
    integrity_warnings = ListField(DictField())  # hidden text, instructions aimed at the AI

    # Similarity with other papers on this server
    similarity_status = StringField(
        choices=['not_checked', 'clear', 'held', 'cleared', 'rejected'], default='not_checked')
    similarity_note = StringField()
    copied_share = FloatField(default=0.0)
    similar_papers = ListField(DictField())
    embedding = ListField(FloatField())

    supervisor_id = StringField()
    submitted_at = DateTimeField()

    created_at = DateTimeField(default=now)
    updated_at = DateTimeField(default=now)

    meta = {
        'collection': 'papers',
        'strict': False,
        'indexes': ['organization_id', 'user_id', 'supervisor_id', 'status'],
    }

    def save(self, *args, **kwargs):
        self.updated_at = now()
        return super().save(*args, **kwargs)

    @property
    def owner_id(self):
        return str(getattr(self.user_id, 'id', self.user_id))

    def to_dict(self):
        """Public fields. Titles of similar papers stay out: they belong to other people."""
        return {
            'paper_id': self.paper_id,
            'version': self.current_version,
            'title': self.title,
            'authors': list(self.authors or []),
            'year': self.year,
            'abstract': self.abstract,
            'doi': self.doi,
            'keywords': list(self.keywords or []),
            'source': self.source,
            'source_id': self.source_id,
            'status': self.status,
            'status_message': self.status_message,
            'reading_notes': list(self.reading_notes or []),
            'integrity_warnings': [dict(w) for w in self.integrity_warnings or []],
            'similarity_status': self.similarity_status,
            'similarity_note': self.similarity_note,
            'copied_share': self.copied_share,
            'supervisor_id': self.supervisor_id,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None,
        }
