"""An exact copy of each version of a paper. Never changed after it is saved."""

from mongoengine import DateTimeField, DictField, Document, IntField, ListField, StringField

from config import Config
from utils.clock import now


class PaperVersion(Document):
    paper_id = StringField(required=True)
    organization_id = StringField(default=Config.ORGANIZATION_ID, required=True)
    version_number = IntField(required=True, min_value=1, unique_with='paper_id')

    title = StringField(required=True)
    authors = ListField(StringField())
    abstract = StringField()
    full_text = StringField()
    outline = ListField(DictField())
    integrity_warnings = ListField(DictField())

    file_name = StringField()      # name on this server's disk
    original_name = StringField()  # name the author gave it
    file_sha256 = StringField()

    revision_notes = StringField()
    created_by = StringField()
    created_at = DateTimeField(default=now)

    meta = {'collection': 'paper_versions', 'strict': False, 'indexes': ['paper_id', 'organization_id']}

    def save(self, *args, **kwargs):
        if not self._created:
            raise ValueError('A saved paper version cannot be changed.')
        return super().save(*args, **kwargs)

    def to_dict(self):
        return {
            'version': self.version_number,
            'title': self.title,
            'original_name': self.original_name,
            'file_sha256': self.file_sha256,
            'revision_notes': self.revision_notes,
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }
