'''
PeerNet User Model
====================
User authentication and profile data.

Key Fields:
- username: Unique login name
- email: Unique email address
- password_hash: Werkzeug hashed password
- preferences: User settings dict
- is_active: Account enabled flag

Methods:
- set_password(): Hash and store password
- check_password(): Verify password hash
'''

from mongoengine import Document, StringField, EmailField, DateTimeField, BooleanField, DictField, IntField
from utils.clock import now
from werkzeug.security import generate_password_hash, check_password_hash
from config import Config

class User(Document):
    username = StringField(required=True, unique=True, max_length=50)
    full_name = StringField(max_length=100)
    email = EmailField(required=True, unique=True)
    password_hash = StringField()
    session_version = IntField(default=0)  # a new password ends every earlier session
    reset_hash = StringField()  # fingerprint of the newest password link
    reset_expires = DateTimeField()
    oidc_issuer = StringField()
    oidc_subject = StringField()
    organization_id = StringField(default=Config.ORGANIZATION_ID, required=True)
    role = StringField(choices=('member', 'org_admin'), default='member', required=True)
    # A supervisor appears in the list authors choose from. Independent of the role.
    is_supervisor = BooleanField(default=False)
    created_at = DateTimeField(default=now)
    is_active = BooleanField(default=True)
    preferences = DictField(default=dict)
    
    meta = {
        'collection': 'users',
        'strict': False,
        'indexes': [
            {'fields': ['oidc_issuer', 'oidc_subject'], 'unique': True, 'sparse': True},
            'organization_id',
        ],
    }
    
    @property
    def name(self):
        return self.full_name or self.username

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)
        self.end_sessions()

    def end_sessions(self):
        self.session_version = (self.session_version or 0) + 1
    
    def check_password(self, password):
        return bool(self.password_hash and check_password_hash(self.password_hash, password))
    
    def to_dict(self):
        return {
            'id': str(self.id),
            'username': self.username,
            'name': self.name,
            'email': self.email,
            'organization_id': self.organization_id,
            'role': self.role,
            'is_supervisor': bool(self.is_supervisor),
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'is_active': self.is_active,
            'preferences': self.preferences
        }
