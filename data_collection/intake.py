"""
From an uploaded file to a paper the reviewers can read
=======================================================
    start_paper / start_version   keep the file, answer the browser at once
    _read                         background: read, check, save the version, compare, start the review
"""

import hashlib
import logging
import os
import re
import uuid
from typing import Any, Dict, List, Optional

from agents.similarity import compare
from config import Config
from data_collection.id_lookup import look_up
from data_collection.latex_reader import read_latex
from data_collection.pdf_reader import UnreadableFile, read_pdf
from data_collection.text_tools import (find_abstract, integrity_warnings, split_sections, strip_invisible)
from models.consensus import Consensus
from models.human_decisions import HumanDecision
from models.paper_versions import PaperVersion
from models.papers import Paper
from utils import jobs, ledger
from utils.clock import now

logger = logging.getLogger(__name__)
BUSY = ('processing', 'reviewing')


# ── Files ─────────────────────────────────────────────────────────
def check_file(name: str, data: bytes) -> str:
    """Return 'pdf' or 'latex', judged by the content and not only by the name."""
    extension = os.path.splitext(name or '')[1].lower()
    if not data:
        raise UnreadableFile('The file is empty.')
    if extension == '.pdf':
        if not data[:1024].lstrip().startswith(b'%PDF-'):
            raise UnreadableFile('This file is not a PDF.')
        return 'pdf'
    if extension == '.zip':
        if not data.startswith(b'PK'):
            raise UnreadableFile('This file is not a zip file.')
        return 'latex'
    if extension == '.tex':
        if b'\x00' in data[:4096]:
            raise UnreadableFile('This file is not a LaTeX text file.')
        return 'latex'
    raise UnreadableFile('Please choose a .pdf, .tex or .zip file.')


def file_path(paper_id: str, file_name: str) -> str:
    """Where a stored file lives. Names come from us, never from the author."""
    folder = os.path.abspath(Config.UPLOAD_DIR)
    path = os.path.abspath(os.path.join(folder, paper_id, file_name))
    if os.path.commonpath([folder, path]) != folder:
        raise ValueError('Invalid file name')
    return path


def _store(paper_id: str, version: int, extension: str, data: bytes) -> str:
    name = f'v{version}-{uuid.uuid4().hex[:8]}{extension}'
    path = file_path(paper_id, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as handle:
        handle.write(data)
    return name


# ── Starting ──────────────────────────────────────────────────────
def start_paper(user, job: Dict[str, Any], panel: List[dict], supervisor_id: Optional[str]) -> Paper:
    """`job`: {'kind': 'file'|'text'|'id', 'data', 'name', 'source', 'identifier', 'title', 'abstract', 'text'}"""
    given = (job.get('title') or '').strip()[:300]
    paper = Paper(paper_id=str(uuid.uuid4()), organization_id=user.organization_id, user_id=user,
                  title=given or job.get('name') or job.get('identifier') or 'New paper', source=job['source'],
                  source_id=job.get('identifier'), status='processing', status_message='Waiting to be read',
                  pending_panel=panel, supervisor_id=supervisor_id).save()
    jobs.start('reading', _read, paper.paper_id, job, str(user.id), None)
    return paper


def start_version(paper: Paper, user, job: Dict[str, Any], panel: List[dict]) -> None:
    previous = paper.status
    if not Paper.objects(paper_id=paper.paper_id, status=previous).update(
            set__status='processing', set__status_message='Waiting to be read', set__pending_panel=panel,
            set__updated_at=now()):
        raise ValueError('This paper was changed a moment ago. Please reload the page and try again.')
    jobs.start('reading', _read, paper.paper_id, job, str(user.id), previous)


def status_from_record(paper: Paper) -> str:
    """The status a paper should have, worked out from its saved results."""
    decision = HumanDecision.objects(paper_id=paper.paper_id, version_number=paper.current_version) \
        .order_by('-created_at').first()
    if decision:
        return decision.decision
    if paper.similarity_status == 'held':
        return 'held'
    done = Consensus.objects(paper_id=paper.paper_id, version_number=paper.current_version).first()
    return 'reviewed' if done else 'ready'


# ── Reading ───────────────────────────────────────────────────────
def _from_text(text: str) -> Dict[str, Any]:
    outline = split_sections(text)
    abstract = find_abstract(outline)
    if len(abstract) > 3500:
        # No heading was found after the abstract, so the rest of the paper is stuck to it.
        for section in outline:
            if section['title'].lower() in ('abstract', 'summary', 'résumé', 'resume'):
                section['title'] = 'Abstract and text'
        abstract = ''
    return {'text': text, 'outline': outline, 'abstract': abstract}


def _extract(job: Dict[str, Any], say) -> Dict[str, Any]:
    """Read whatever was given. Returns text, outline, title, authors, abstract, hidden, notes and the file."""
    if job['kind'] == 'text':
        result = _from_text(job['text'])
        result['abstract'] = job.get('abstract') or result['abstract']
        result['notes'] = []
        if len(job['text'].strip()) < 100:
            result['notes'] = ['Only the abstract was given, so the reviewers judged the abstract alone.']
        return result

    if job['kind'] == 'id':
        say('Fetching the paper')
        found = look_up(job['source'], job['identifier'])
        data = found.pop('pdf')
        if data is None:
            return {**found, **{k: v for k, v in _from_text(found['abstract']).items() if k != 'abstract'},
                    'notes': ['The full text is not freely available, so the reviewers judged the abstract alone. '
                              'Upload the PDF for a full review.']}
        say('Reading the PDF')
        read = read_pdf(data, say)
        return {**read, **_from_text(read['text']), **found, 'data': data, 'extension': '.pdf'}

    data, name = job['data'], job['name']
    if job['source'] == 'pdf':
        say('Reading the PDF')
        read = read_pdf(data, say)
        return {**read, **_from_text(read['text']), 'data': data, 'extension': '.pdf'}
    say('Reading the LaTeX source')
    return {**read_latex(data, name), 'data': data, 'extension': os.path.splitext(name)[1].lower()}


def _clean(result: Dict[str, Any]) -> int:
    """Remove invisible characters everywhere. Returns how many unusual ones were found."""
    def clean(text):
        # Broken fonts can produce characters a database cannot store.
        return strip_invisible(text or '')[0].replace('\x00', '').encode('utf-8', 'ignore').decode('utf-8')

    unusual = strip_invisible(result.get('text') or '')[1]
    for key in ('text', 'title', 'abstract', 'hidden'):
        result[key] = clean(result.get(key))
    result['outline'] = [{'title': clean(s['title']), 'text': clean(s['text'])} for s in result['outline']]
    return unusual


def _read(paper_id: str, job: Dict[str, Any], user_id: str, previous_status: Optional[str]) -> None:
    """Background job. `previous_status` is set when this is a new version of an existing paper."""
    def say(step: str) -> None:
        Paper.objects(paper_id=paper_id).update(set__status_message=step)

    paper = Paper.objects(paper_id=paper_id).first()
    number = (paper.current_version + 1) if previous_status else 1
    try:
        result = _extract(job, say)
    except UnreadableFile as exc:
        return _give_up(paper, previous_status, str(exc))
    except Exception:
        logger.exception('Reading paper %s failed', paper_id)
        return _give_up(paper, previous_status, 'Something went wrong while reading this file. '
                                                'Please try again or use another format.')

    unusual = _clean(result)
    title = (job.get('title') or '').strip() or result['title'] or (paper.title if previous_status else '') \
        or os.path.splitext(job.get('name') or 'Untitled paper')[0]
    authors = [strip_invisible(name)[0] for name in job.get('authors') or result.get('authors')
               or (paper.authors if previous_status else [])]
    data, file_name = result.get('data'), None
    if data:
        file_name = _store(paper_id, number, result['extension'], data)

    version = PaperVersion(
        paper_id=paper_id, organization_id=paper.organization_id, version_number=number,
        title=re.sub(r'\s+', ' ', title)[:300], authors=authors, abstract=result['abstract'],
        full_text=result['text'], outline=result['outline'],
        integrity_warnings=integrity_warnings(result['text'], result.get('hidden') or '', unusual),
        file_name=file_name, original_name=job.get('name'),
        file_sha256=hashlib.sha256(data).hexdigest() if data else None,
        revision_notes=(job.get('revision_notes') or '').strip()[:4000], created_by=user_id)
    version.save()

    paper.reload()
    for field in ('title', 'authors', 'abstract', 'full_text', 'outline', 'integrity_warnings'):
        setattr(paper, field, getattr(version, field))
    paper.current_version = number
    paper.reading_notes = result.get('notes') or []
    paper.year = result.get('year') or paper.year
    paper.doi = result.get('doi') or paper.doi
    ledger.append('version_added', paper_id, user_id, {'version': number, 'file_sha256': version.file_sha256},
                  'paper_version', version, paper.organization_id)

    say('Comparing with other papers on this server')
    for field, value in compare(paper).items():
        setattr(paper, field, value)
    paper.status = 'held' if paper.similarity_status == 'held' else 'ready'
    paper.status_message = None
    panel = list(paper.pending_panel or [])
    if paper.status == 'held':
        ledger.append('held_for_similarity', paper_id, None, {'version': number, 'copied_share': paper.copied_share},
                      organization_id=paper.organization_id)
        paper.save()  # the panel waits until an administrator clears the paper
        return
    paper.pending_panel = []
    paper.save()
    if panel:
        from utils.assessment_jobs import start_review
        start_review(paper, user_id, panel)


def _give_up(paper: Paper, previous_status: Optional[str], message: str) -> None:
    paper.reload()
    paper.status = previous_status or 'error'
    paper.status_message = f'The new version could not be read. {message}' if previous_status else message
    paper.pending_panel = []
    paper.save()
