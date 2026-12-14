"""One signed entry in the record. Written and checked by utils/ledger.py only."""

from mongoengine import DateTimeField, DictField, Document, IntField, StringField


class LedgerBlock(Document):
    organization_id = StringField(required=True)
    seq = IntField(required=True, min_value=1, unique_with='organization_id')
    paper_id = StringField()
    event = StringField(required=True)
    actor_id = StringField()
    data = DictField()
    record_type = StringField()
    record_id = StringField()
    record_hash = StringField()
    timestamp = DateTimeField(required=True)
    previous_hash = StringField(required=True)
    hash = StringField(required=True)
    signature = StringField(required=True)
    key_id = StringField(required=True)

    meta = {'collection': 'ledger', 'strict': False, 'indexes': ['organization_id', 'paper_id']}

    def to_dict(self):
        return {
            'seq': self.seq, 'paper_id': self.paper_id, 'event': self.event, 'actor_id': self.actor_id,
            'data': dict(self.data or {}), 'record_type': self.record_type, 'record_id': self.record_id,
            'record_hash': self.record_hash, 'timestamp': self.timestamp.isoformat(),
            'previous_hash': self.previous_hash, 'hash': self.hash, 'signature': self.signature,
            'key_id': self.key_id,
        }
