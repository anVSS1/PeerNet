"""Puts the reviewers' remarks next to the passage they are about."""

import re
from typing import Any, Dict, List

from data_collection.text_tools import QuoteFinder


def _paragraphs(text: str) -> List[str]:
    """Join the short lines of a PDF back into paragraphs."""
    result, current = [], ''
    for line in (text or '').split('\n'):
        line = line.strip()
        if not line or line.startswith(('- ', '|', 'Caption:')):
            if current:
                result.append(current)
            current = ''
            if line:
                result.append(line)
            continue
        current = f'{current} {line}'.strip()
        if len(line) < 55 and line.endswith(('.', ':', '?', '!')):
            result.append(current)
            current = ''
    if current:
        result.append(current)
    return result


def annotate(outline: List[Dict[str, str]], reviews: List[Any]) -> Dict[str, Any]:
    """
    {'sections': [{'title', 'paragraphs': [{'pieces': [{'text', 'notes'}], 'notes': [...]}]}], 'unplaced': [...]}
    Every remark gets a number. Remarks whose quote is not in the text are listed separately.
    """
    remarks = []
    for review in reviews:
        for kind, items in (('problem', review.weaknesses), ('strength', review.strengths)):
            for item in items:
                remarks.append({**dict(item), 'kind': kind, 'reviewer': review.reviewer_name, 'placed': False})

    sections = []
    for section in outline:
        if re.search(r'references|bibliogra', section.get('title', ''), re.IGNORECASE):
            continue
        paragraphs = []
        for text in _paragraphs(section.get('text', '')):
            finder, spans = QuoteFinder(text), []
            for remark in remarks:
                if remark['placed'] or not remark.get('quote'):
                    continue
                found = finder.find(remark['quote'])
                if found:
                    remark['placed'] = True
                    spans.append((*found, remark))
            paragraphs.append({'text': text, 'spans': spans})
        sections.append({'title': section.get('title'), 'paragraphs': paragraphs})

    number = 0
    for section in sections:
        for paragraph in section['paragraphs']:
            spans = sorted(paragraph.pop('spans'), key=lambda span: span[:2])
            for _, _, remark in spans:
                number += 1
                remark['number'] = number
            text, edges = paragraph.pop('text'), set()
            for start, end, _ in spans:
                edges.update((start, end))
            points = [0, *sorted(edges), len(text)]
            pieces = []
            for left, right in zip(points, points[1:]):
                if left < right:
                    covering = [remark for start, end, remark in spans if start <= left and right <= end]
                    pieces.append({
                        'text': text[left:right],
                        'kind': 'problem' if any(r['kind'] == 'problem' for r in covering) else
                                'strength' if covering else '',
                        'numbers': [remark['number'] for start, end, remark in spans if end == right]})
            paragraph['pieces'] = pieces
            paragraph['notes'] = [remark for _, _, remark in spans]
    unplaced = [remark for remark in remarks if not remark['placed']]
    return {'sections': sections, 'unplaced': unplaced, 'count': number}


def follow_up(old_reviews: List[Any], new_text: str) -> List[Dict[str, Any]]:
    """
    For each problem found in the previous version: is the quoted passage still there word for word?
    A changed passage does not prove the problem is solved, only that the author worked on it.
    """
    finder, result = QuoteFinder(new_text), []
    for review in old_reviews:
        for item in review.weaknesses:
            if item.get('quote') and item.get('quote_found'):
                result.append({'point': item['point'], 'section': item.get('section'), 'quote': item['quote'],
                               'severity': item.get('severity'), 'reviewer': review.reviewer_name,
                               'changed': finder.find(item['quote']) is None})
    return sorted(result, key=lambda item: (item['changed'], item['severity'] != 'major'))
