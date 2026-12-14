"""
Similarity with other papers on this server
===========================================
Two separate signals. Copied text is counted word for word and needs no AI.
Closeness in meaning uses the optional embedding model and, because papers on
one topic are naturally close, only a near-duplicate is held.
Neither one proves plagiarism: a held paper is always looked at by a person.
"""

import logging
import re
from typing import Any, Dict, List, Optional, Set

import numpy as np

from config import Config
from models.papers import Paper
from utils.ai_provider import ModelError, PolicyViolationError, embed, embedding_model

logger = logging.getLogger(__name__)
WORDS_IN_A_ROW = 8


def word_runs(text: str) -> Set[int]:
    words = re.findall(r'\w+', (text or '').lower())
    return {hash(tuple(words[i:i + WORDS_IN_A_ROW])) for i in range(len(words) - WORDS_IN_A_ROW + 1)}


def body_text(paper: Paper) -> str:
    """The paper without its reference list, which papers legitimately share."""
    kept = [section.get('text', '') for section in paper.outline or []
            if not re.search(r'references|bibliogra', section.get('title', ''), re.IGNORECASE)]
    return '\n'.join(kept) or paper.full_text or ''


def _unit(vector) -> np.ndarray:
    vector = np.asarray(vector, dtype=float)
    return vector / max(float(np.linalg.norm(vector)), 1e-9)


def embed_text(text: str) -> Optional[List[float]]:
    """One vector for a whole paper: the average of its parts. None when no model is set up."""
    spec = embedding_model()
    if spec is None:
        return None
    parts = [text[i:i + 6000] for i in range(0, min(len(text), 120000), 6000)]
    vectors = []
    for i in range(0, len(parts), 8):
        vectors += embed(spec, parts[i:i + 8])
    return _unit(np.mean([_unit(vector) for vector in vectors], axis=0)).tolist()


def compare(paper: Paper) -> Dict[str, Any]:
    """Compare with every other person's paper here. Returns the fields to store on the paper."""
    body = body_text(paper)
    own_runs = word_runs(body)
    vector, limitation = None, ''
    try:
        vector = embed_text(f'{paper.title}\n{paper.abstract or ""}\n{body}')
        if vector is None:
            limitation = ' No embedding model is set up, so only copied text was checked.'
    except (ModelError, PolicyViolationError) as exc:
        logger.warning('Embedding failed: %s', exc)
        limitation = ' The embedding model did not answer, so only copied text was checked.'

    matches, total = [], 0
    others = Paper.objects(organization_id=paper.organization_id, paper_id__ne=paper.paper_id,
                           status__nin=['processing', 'error'])
    for other in others:
        if other.owner_id == paper.owner_id:
            continue  # an author's own earlier draft is not a problem
        total += 1
        copied = len(own_runs & word_runs(body_text(other))) / len(own_runs) if own_runs else 0.0
        closeness = 0.0
        if vector and len(other.embedding or []) == len(vector):
            closeness = float(np.dot(vector, other.embedding))
        if copied >= 0.02 or closeness >= 0.8:
            matches.append({'paper_id': other.paper_id, 'title': other.title,
                            'copied': round(copied, 3), 'closeness': round(closeness, 3)})
    matches.sort(key=lambda match: (match['copied'], match['closeness']), reverse=True)

    copied = matches[0]['copied'] if matches else 0.0
    closest = max((match['closeness'] for match in matches), default=0.0)
    status = 'clear'
    if copied >= Config.COPIED_TEXT_THRESHOLD:
        status, note = 'held', f"{copied:.0%} of the text also appears in another person's paper on this server."
    elif closest >= Config.PLAGIARISM_SIMILARITY_THRESHOLD:
        status, note = 'held', "The paper is almost identical in meaning to another person's paper on this server."
    elif total == 0:
        note = 'There are no papers by other people on this server to compare with yet.'
    else:
        note = f'Compared with {total} paper{"s" if total != 1 else ""} by other people on this server.'
    return {'similarity_status': status, 'similarity_note': note + limitation, 'copied_share': copied,
            'similar_papers': matches[:10], 'embedding': vector or []}
