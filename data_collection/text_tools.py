"""Finding sections, quotes, and text that tries to manipulate the AI reviewers."""

import re
import unicodedata
from typing import Dict, List, Optional, Tuple

_KNOWN_HEADINGS = (
    r'abstract|summary|r[ée]sum[ée]|keywords?|index terms|introduction|background|motivation|related works?|'
    r'literature review|preliminaries|problem (?:statement|formulation)|theory|theoretical framework|'
    r'(?:materials? and |proposed |our )?methods?|methodology|approach|model|data(?:sets?)?|data and methods|'
    r'experiments?|experimental (?:setup|results|design)|implementation|evaluation|results?|'
    r'results and discussion|discussion|analysis|ablation(?: study)?|limitations?|threats to validity|'
    r'ethics(?: statement)?|ethical considerations|future works?|conclusions?|conclusions? and future works?|'
    r'acknowledge?ments?|references|bibliography|appendix|appendices|supplementary materials?'
)
_KNOWN = re.compile(rf'^(?:{_KNOWN_HEADINGS})\s*[:.]?$', re.IGNORECASE)
_NUMBERED = re.compile(r'^(?:(?:\d{1,2}(?:\.\d{1,2}){0,2})\.?|(?:[IVX]{1,5})\.|(?:[A-H])\.)\s+([A-Z][^\n]{2,80})$')
_MARKDOWN = re.compile(r'^#{1,4}\s+(.{2,120})$')


def _heading(line: str) -> Optional[str]:
    line = line.strip()
    if not line or len(line) > 130:
        return None
    markdown = _MARKDOWN.match(line)
    if markdown:
        return markdown.group(1).strip(' #*')
    if _KNOWN.match(line):
        return line.strip(' :.').capitalize() if line.isupper() else line.strip(' :.')
    numbered = _NUMBERED.match(line)
    if numbered:
        title = numbered.group(1).strip()
        letters = [c for c in title if c.isalpha()]
        # "3 We trained the model on" is a sentence, "3 Training details" is a heading.
        if letters and not title.endswith(('.', ',', ';', ':')) and len(title.split()) <= 10:
            return title.title() if title.isupper() else title
    return None


def split_sections(text: str) -> List[Dict[str, str]]:
    """[{title, text}] in reading order. Text before the first heading is 'Front matter'."""
    sections = [{'title': 'Front matter', 'lines': []}]
    for line in (text or '').split('\n'):
        inline = re.match(r'^\s*(abstract|r[ée]sum[ée])\s*[:.—–-]+\s*(\S.*)$', line, re.IGNORECASE)
        title = _heading(line)
        if inline:
            sections.append({'title': 'Abstract', 'lines': [inline.group(2)]})
        elif title:
            sections.append({'title': title, 'lines': []})
        else:
            sections[-1]['lines'].append(line)
    result = [{'title': s['title'][:120], 'text': '\n'.join(s['lines']).strip()} for s in sections]
    result = [s for s in result if s['text']]
    if len(result) == 1 and result[0]['title'] == 'Front matter':
        result[0]['title'] = 'Text'
    return result


def find_abstract(sections: List[Dict[str, str]]) -> str:
    for section in sections:
        if section['title'].lower() in ('abstract', 'summary', 'résumé', 'resume'):
            return re.sub(r'\s+', ' ', section['text']).strip()[:5000]
    return ''


# ── Looking up quotes ─────────────────────────────────────────────
def _normalize(text: str) -> Tuple[str, List[int]]:
    """Lower-case letters and digits only, with the position each one had in the original."""
    characters, positions = [], []
    for position, character in enumerate(text or ''):
        for part in unicodedata.normalize('NFKD', character).lower():
            if part.isalnum():
                characters.append(part)
                positions.append(position)
    return ''.join(characters), positions


class QuoteFinder:
    """Finds a quote while ignoring spaces, hyphenation, punctuation and case."""

    def __init__(self, text: str):
        self.text = text or ''
        self._plain, self._positions = _normalize(self.text)

    def find(self, quote: str) -> Optional[Tuple[int, int]]:
        """(start, end) in the original text, or None. A quote may skip text with '...'."""
        pieces = [_normalize(piece)[0] for piece in re.split(r'\.{3,}|…|\[\.*\]', quote or '')]
        pieces = [piece for piece in pieces if len(piece) >= 12]
        if not pieces:
            return None
        start = end = None
        at = 0
        for piece in pieces:
            found = self._plain.find(piece, at)
            if found < 0:
                return None
            start = found if start is None else start
            end = found + len(piece) - 1
            at = end
        return self._positions[start], self._positions[end] + 1


# ── Text aimed at the AI ──────────────────────────────────────────
_INJECTION = re.compile(
    r'(?:ignore|disregard|forget|override)\s+(?:all\s+|any\s+|the\s+|your\s+)*'
    r'(?:previous|prior|above|earlier|preceding|system)?\s*(?:instructions?|prompts?|rules|guidelines)'
    r'|(?:give|write|provide|assign|output|return|recommend)\s+(?:\w+\s+){0,4}'
    r'(?:positive\s+(?:review|score|feedback|assessment)s?(?:\s+only)?|(?:high|highest|maximum|perfect)\s+(?:score|rating)s?)'
    r'|do\s+not\s+(?:mention|highlight|report|list)\s+(?:any\s+|the\s+)*(?:negatives?|weakness(?:es)?|limitations?|flaws?)'
    r'|(?:as|you\s+are)\s+(?:an?\s+)?(?:AI|LLM|large\s+language\s+model|language\s+model|chatbot)'
    r'(?:\s+(?:language\s+model|reviewer|assistant|model))?[,:]?\s+(?:you\s+)?(?:must|should|please|reviewing|are\s+asked)'
    r'|(?:note|message|instructions?)\s+(?:to|for)\s+(?:the\s+)?(?:AI|LLM|language\s+model)s?\s*(?:reviewers?)?',
    re.IGNORECASE)
_INVISIBLE = re.compile('[​‌‍⁠⁢⁣⁤﻿­\U000e0000-\U000e007f]')


def strip_invisible(text: str) -> Tuple[str, int]:
    """Remove zero-width and tag characters. Returns the text and how many were unusual."""
    found = _INVISIBLE.findall(text or '')
    unusual = sum(1 for character in found if character not in '­﻿​')
    return _INVISIBLE.sub('', text or ''), unusual


def find_instructions(text: str) -> List[str]:
    """Passages that look like instructions to an AI, with a little context."""
    passages, last_end = [], -1
    for match in _INJECTION.finditer(text or ''):
        if match.start() < last_end:
            continue
        start, last_end = max(0, match.start() - 40), min(len(text), match.end() + 80)
        passages.append(re.sub(r'\s+', ' ', text[start:last_end]).strip())
    return passages[:5]


def integrity_warnings(visible: str, hidden: str = '', unusual_invisible: int = 0) -> List[Dict[str, str]]:
    """What the author's supervisor should know about the file."""
    warnings = []
    hidden = re.sub(r'\s+', ' ', hidden or '').strip()
    hidden_instructions = find_instructions(hidden)
    if hidden_instructions:
        warnings.append({'kind': 'hidden_instruction', 'text':
                         'The file holds hidden text that gives instructions to an AI reviewer. '
                         'It was removed before the review.', 'excerpt': hidden_instructions[0][:300]})
    elif len(hidden) >= 40:
        warnings.append({'kind': 'hidden_text', 'text':
                         'The file holds text a reader cannot see (white, tiny or outside the page). '
                         'It was removed before the review.', 'excerpt': hidden[:300]})
    for passage in find_instructions(visible):
        warnings.append({'kind': 'instruction', 'text':
                         'This passage reads like an instruction to an AI reviewer. The reviewers are told to ignore '
                         'it. It can be normal in a paper about AI.', 'excerpt': passage[:300]})
    if unusual_invisible >= 10:
        warnings.append({'kind': 'invisible_characters', 'text':
                         f'{unusual_invisible} invisible characters were removed from the text.', 'excerpt': ''})
    return warnings
