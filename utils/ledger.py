"""
Tamper-evident record
=====================
Every important event is added to one chain per organization. Each entry holds a
fingerprint (SHA-256) of the thing it describes, the fingerprint of the entry
before it, and a signature made with a key that is NOT in the database.

What this catches: somebody edits, inserts or deletes a review, a score, a paper
version, a decision or a ledger entry directly in the database. Removing the
newest entries is caught with the checkpoint file, which also lives outside it.

What it cannot do: stop the edit from happening, or help if the attacker also
controls the signing key and every copy of the checkpoint file. Keep a copy of
the checkpoints on another machine.
"""

import hashlib
import json
import os
import threading
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from mongoengine.errors import NotUniqueError

from config import Config
from utils.clock import now

GENESIS = '0' * 64
_lock = threading.RLock()
_key_cache: Dict[str, Ed25519PrivateKey] = {}


class LedgerKeyError(RuntimeError):
    """The signing key is missing although signed entries exist."""


# ── Fingerprints ──────────────────────────────────────────────────
def _plain(value: Any) -> Any:
    """Same output before and after a round trip through MongoDB."""
    if value is None or isinstance(value, (str, bool)):
        return value
    if isinstance(value, (int, float)):
        return format(round(float(value), 6), '.6f')
    if hasattr(value, 'isoformat'):
        return value.replace(microsecond=value.microsecond // 1000 * 1000).isoformat()
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return str(value)


def fingerprint(value: Any) -> str:
    text = json.dumps(_plain(value), sort_keys=True, ensure_ascii=False, separators=(',', ':'))
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


# Every field here is protected. Anything left out could be edited unnoticed.
PROTECTED_FIELDS = {
    'paper_version': ('paper_id', 'version_number', 'title', 'authors', 'abstract', 'full_text', 'outline',
                      'integrity_warnings', 'file_name', 'original_name', 'file_sha256', 'revision_notes',
                      'created_by'),
    'review': ('paper_id', 'version_number', 'run_id', 'reviewer_id', 'reviewer_name', 'persona', 'model',
               'summary', 'scores', 'recommendation', 'strengths', 'weaknesses', 'questions', 'uncertainty',
               'confidence'),
    'consensus': ('paper_id', 'version_number', 'run_id', 'rubric_version', 'model', 'recommendation', 'scores',
                  'score_reason', 'assessment', 'strengths', 'limits', 'fixes', 'disagreements', 'checks',
                  'confidence', 'written_by', 'failed_reviewers'),
    'human_decision': ('decision_id', 'paper_id', 'version_number', 'supervisor_id', 'supervisor_name',
                       'decision', 'feedback'),
}

RECORD_NAMES = {
    'paper_version': 'paper version',
    'review': 'AI review',
    'consensus': 'combined assessment',
    'human_decision': "supervisor's decision",
}


def _model_for(record_type: str):
    from models.consensus import Consensus
    from models.human_decisions import HumanDecision
    from models.paper_versions import PaperVersion
    from models.reviews import Review
    return {'paper_version': PaperVersion, 'review': Review,
            'consensus': Consensus, 'human_decision': HumanDecision}[record_type]


def record_fingerprint(record_type: str, record: Any) -> str:
    return fingerprint({name: getattr(record, name, None) for name in PROTECTED_FIELDS[record_type]})


# ── Signing key ───────────────────────────────────────────────────
def _signing_key() -> Ed25519PrivateKey:
    path = os.path.abspath(Config.LEDGER_KEY_FILE)
    with _lock:
        if path in _key_cache:
            return _key_cache[path]
        if os.path.exists(path):
            key = serialization.load_pem_private_key(Path(path).read_bytes(), password=None)
            if not isinstance(key, Ed25519PrivateKey):
                raise LedgerKeyError('The ledger key file does not hold an Ed25519 key.')
        else:
            from models.ledger_blocks import LedgerBlock
            if LedgerBlock.objects(organization_id=Config.ORGANIZATION_ID).first():
                raise LedgerKeyError(
                    f'Signed entries exist but the signing key {path} is missing. Restore it from your backup.')
            key = Ed25519PrivateKey.generate()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, 'wb') as handle:
                handle.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                               serialization.NoEncryption()))
        _key_cache[path] = key
        return key


def public_key_pem() -> str:
    return _signing_key().public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode('ascii')


def _key_id() -> str:
    return hashlib.sha256(public_key_pem().encode('ascii')).hexdigest()[:16]


# ── Writing ───────────────────────────────────────────────────────
def _block_hash(block) -> str:
    return fingerprint({name: getattr(block, name) for name in (
        'organization_id', 'seq', 'paper_id', 'event', 'actor_id', 'data', 'record_type', 'record_id',
        'record_hash', 'timestamp', 'previous_hash', 'key_id')})


def append(event: str, paper_id: Optional[str] = None, actor_id: Optional[str] = None,
           data: Optional[dict] = None, record_type: Optional[str] = None, record: Any = None,
           organization_id: Optional[str] = None):
    """Add one signed entry to the chain."""
    from models.ledger_blocks import LedgerBlock

    organization_id = organization_id or Config.ORGANIZATION_ID
    key = _signing_key()
    with _lock:
        for attempt in range(5):
            last = LedgerBlock.objects(organization_id=organization_id).order_by('-seq').first()
            block = LedgerBlock(
                organization_id=organization_id,
                seq=last.seq + 1 if last else 1,
                paper_id=paper_id,
                event=event,
                actor_id=str(actor_id) if actor_id else None,
                data=data or {},
                record_type=record_type,
                record_id=str(record.id) if record is not None else None,
                record_hash=record_fingerprint(record_type, record) if record is not None else None,
                timestamp=now(),
                previous_hash=last.hash if last else GENESIS,
                key_id=_key_id(),
            )
            block.hash = _block_hash(block)
            block.signature = key.sign(bytes.fromhex(block.hash)).hex()
            try:
                block.save(force_insert=True)
                break
            except NotUniqueError:
                if attempt == 4:  # another process kept writing first
                    raise
        _write_checkpoint(block)
    return block


def _write_checkpoint(block) -> None:
    path = os.path.abspath(Config.LEDGER_CHECKPOINT_FILE)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    line = json.dumps({'organization_id': block.organization_id, 'seq': block.seq, 'hash': block.hash,
                       'signature': block.signature, 'time': block.timestamp.isoformat()})
    with open(path, 'a', encoding='utf-8') as handle:
        handle.write(line + '\n')


def read_checkpoints(organization_id: str, path: Optional[str] = None) -> Dict[int, str]:
    """{entry number: hash} from the checkpoint file. Lines with a bad signature are ignored."""
    path = os.path.abspath(path or Config.LEDGER_CHECKPOINT_FILE)
    result: Dict[int, str] = {}
    if not os.path.exists(path):
        return result
    public_key = _signing_key().public_key()
    with open(path, encoding='utf-8') as handle:
        for line in handle:
            try:
                item = json.loads(line)
                if item['organization_id'] != organization_id:
                    continue
                public_key.verify(bytes.fromhex(item['signature']), bytes.fromhex(item['hash']))
                result[int(item['seq'])] = item['hash']
            except (ValueError, KeyError, TypeError, InvalidSignature):
                continue
    return result


# ── Roles ─────────────────────────────────────────────────────────
ROLE_FIELDS = {'role': 'member', 'is_supervisor': False}  # with the value everybody starts with


def change_person(person, actor_id: Optional[str], **changes) -> None:
    """The only way to give or take a role. `actor_id` is None for the server's command line."""
    for field, value in changes.items():
        setattr(person, field, value)
    person.save()
    append('person_changed', None, actor_id, {'person': str(person.id), **changes},
           organization_id=person.organization_id)


def has_signed_admin_role(person) -> bool:
    """
    Writing "org_admin" into the database is not enough to become an administrator:
    the newest signed entry about this person's role has to say the same.
    """
    from models.ledger_blocks import LedgerBlock
    if person.role != 'org_admin':
        return False
    block = LedgerBlock.objects(organization_id=person.organization_id, event='person_changed',
                                data__person=str(person.id), data__role__exists=True).order_by('-seq').first()
    if block is None or block.data.get('role') != 'org_admin':
        return False
    try:
        return not _check_block(block, _signing_key().public_key(), {})
    except LedgerKeyError:
        return False


# ── Checking ──────────────────────────────────────────────────────
def _is_signed(block, public_key) -> bool:
    try:
        public_key.verify(bytes.fromhex(block.signature or ''), bytes.fromhex(block.hash or ''))
    except (InvalidSignature, ValueError):
        return False
    return True


def _deleted_papers(organization_id: str, public_key) -> Set[str]:
    """Papers an administrator deleted in PeerNet. Only a genuine signed entry counts."""
    from models.ledger_blocks import LedgerBlock
    return {block.paper_id for block in LedgerBlock.objects(organization_id=organization_id, event='paper_deleted')
            if block.hash == _block_hash(block) and _is_signed(block, public_key)}


def _check_block(block, public_key, checkpoints: Dict[int, str], deleted: Iterable[str] = ()) -> List[str]:
    problems = []
    if block.hash != _block_hash(block):
        problems.append('this entry was changed after it was written')
    if not _is_signed(block, public_key):
        problems.append("this entry does not carry PeerNet's signature")
    if block.seq in checkpoints and checkpoints[block.seq] != block.hash:
        problems.append('this entry differs from the checkpoint file')
    if block.record_type:
        record = _model_for(block.record_type).objects(id=block.record_id).first()
        name = RECORD_NAMES[block.record_type]
        if record is None and block.paper_id in deleted:
            pass  # removed together with its paper, and that was recorded
        elif record is None:
            problems.append(f'the {name} it describes was deleted')
        elif record_fingerprint(block.record_type, record) != block.record_hash:
            problems.append(f'the {name} was changed after it was recorded')
    return problems


def _check_paper_state(paper, blocks) -> List[str]:
    """Things that exist in the database without (or against) a ledger entry."""
    from models.papers import DECIDED
    if any(block.event == 'paper_deleted' for block in blocks):
        return ['this paper was recorded as deleted but is still here']
    problems = []
    recorded = {(block.record_type, block.record_id) for block in blocks if block.record_type}
    for record_type, name in RECORD_NAMES.items():
        for record in _model_for(record_type).objects(paper_id=paper.paper_id):
            if (record_type, str(record.id)) not in recorded:
                problems.append(f'a {name} was added without being recorded')

    version = _model_for('paper_version').objects(
        paper_id=paper.paper_id, version_number=paper.current_version).first()
    if version and any(_plain(getattr(version, name)) != _plain(getattr(paper, name))
                       for name in ('title', 'authors', 'abstract', 'full_text', 'outline')):
        problems.append('the paper differs from its recorded version')

    last = None
    for block in blocks:
        if block.event in ('decision', 'version_added', 'submitted_to_supervisor', 'withdrawn'):
            last = block
    decided = last.data.get('decision') if last is not None and last.event == 'decision' else None
    if (paper.status in DECIDED or decided) and paper.status != decided:
        problems.append("the paper's status does not match the recorded decision")
    return problems


def verify_paper(paper) -> Dict[str, Any]:
    """Check every entry about one paper and every record those entries describe."""
    from models.ledger_blocks import LedgerBlock
    blocks = list(LedgerBlock.objects(organization_id=paper.organization_id, paper_id=paper.paper_id).order_by('seq'))
    public_key = _signing_key().public_key()
    checkpoints = read_checkpoints(paper.organization_id)
    errors = [{'seq': block.seq, 'problem': problem}
              for block in blocks for problem in _check_block(block, public_key, checkpoints)]
    errors += [{'seq': None, 'problem': problem} for problem in _check_paper_state(paper, blocks)]
    if not blocks and paper.status not in ('processing', 'error'):
        errors.append({'seq': None, 'problem': 'all entries about this paper are missing'})
    head = LedgerBlock.objects(organization_id=paper.organization_id).order_by('-seq').first()
    if checkpoints and (head is None or head.seq < max(checkpoints)):
        errors.append({'seq': None, 'problem': 'the newest entries of the record were deleted'})
    return {'valid': not errors, 'entries': len(blocks), 'errors': errors}


def verify_all(organization_id: Optional[str] = None, checkpoint_file: Optional[str] = None) -> Dict[str, Any]:
    """Check the whole chain of the organization."""
    from models.ledger_blocks import LedgerBlock
    from models.papers import Paper
    from models.users import User
    organization_id = organization_id or Config.ORGANIZATION_ID
    public_key = _signing_key().public_key()
    checkpoints = read_checkpoints(organization_id, checkpoint_file)
    deleted = _deleted_papers(organization_id, public_key)
    errors: List[dict] = []
    previous_hash, expected, by_paper = GENESIS, 1, {}
    signed_roles: Dict[str, dict] = {}
    for block in LedgerBlock.objects(organization_id=organization_id).order_by('seq'):
        if block.seq != expected:
            errors.append({'seq': expected, 'problem': 'one or more entries were deleted here', 'paper_id': None})
        elif block.previous_hash != previous_hash:
            errors.append({'seq': block.seq, 'problem': 'the link to the entry before it is broken',
                           'paper_id': block.paper_id})
        errors += [{'seq': block.seq, 'problem': problem, 'paper_id': block.paper_id}
                   for problem in _check_block(block, public_key, checkpoints, deleted)]
        by_paper.setdefault(block.paper_id, []).append(block)
        if block.event == 'person_changed':
            signed_roles.setdefault(block.data.get('person'), {}).update(block.data)
        previous_hash, expected = block.hash, block.seq + 1
    if checkpoints and max(checkpoints) >= expected:
        errors.append({'seq': expected, 'problem': 'the newest entries were deleted', 'paper_id': None})
    for paper in Paper.objects(organization_id=organization_id):
        if paper.status in ('processing', 'error') and paper.paper_id not in by_paper:
            continue
        errors += [{'seq': None, 'problem': problem, 'paper_id': paper.paper_id}
                   for problem in _check_paper_state(paper, by_paper.get(paper.paper_id, []))]
    for person in User.objects(organization_id=organization_id):
        signed = signed_roles.get(str(person.id), {})
        if any((getattr(person, field) or default) != signed.get(field, default)
               for field, default in ROLE_FIELDS.items()):
            errors.append({'seq': None, 'problem': f'the role of {person.name} was changed without being recorded',
                           'paper_id': None})
    return {'valid': not errors, 'entries': expected - 1, 'checkpoints': len(checkpoints), 'errors': errors}
