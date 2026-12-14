"""
Fetching a public paper by its ID
=================================
Understands arXiv IDs, DOIs and PubMed IDs, or links to them. Only the ID is
sent out, and only to the three fixed services below. ResearchGate does not
allow automatic downloads; use the DOI shown on the ResearchGate page.
"""

import logging
import re
import xml.etree.ElementTree as ET
from typing import Any, Dict, Optional, Tuple
from urllib.parse import quote

import httpx

from config import Config
from data_collection.pdf_reader import UnreadableFile

logger = logging.getLogger(__name__)
_ATOM = {'a': 'http://www.w3.org/2005/Atom'}


def recognize(text: str) -> Optional[Tuple[str, str]]:
    """('arxiv' | 'doi' | 'pubmed', clean ID), or None."""
    text = (text or '').strip()
    arxiv = re.search(r'(?:arxiv\.org/(?:abs|pdf)/|arxiv:\s*|10\.48550/arxiv\.|^)'
                      r'(\d{4}\.\d{4,5}(?:v\d+)?|[a-z-]+(?:\.[A-Z]{2})?/\d{7}(?:v\d+)?)(?:\.pdf)?/?$', text, re.IGNORECASE)
    if arxiv:
        return 'arxiv', arxiv.group(1)
    doi = re.search(r'(10\.\d{4,9}/[^\s?#"<>]+)', text)
    if doi:
        return 'doi', doi.group(1).rstrip('.,;)')
    pubmed = re.search(r'(?:pubmed\.ncbi\.nlm\.nih\.gov/|pmid:?\s*|^)(\d{6,9})/?$', text, re.IGNORECASE)
    if pubmed:
        return 'pubmed', pubmed.group(1)
    return None


def _get(url: str, **params) -> httpx.Response:
    try:
        with httpx.Client(timeout=40, follow_redirects=True, headers={'User-Agent': 'paper-lookup/1.0'}) as client:
            response = client.get(url, params=params or None)
            response.raise_for_status()
            return response
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            raise UnreadableFile('No paper was found with this ID.') from exc
        raise UnreadableFile('The paper service refused the request. Please try again later.') from exc
    except httpx.HTTPError as exc:
        raise UnreadableFile('The paper service could not be reached from this server. '
                             'Please upload the PDF instead.') from exc


def _squeeze(text: Optional[str]) -> str:
    return re.sub(r'\s+', ' ', text or '').strip()


def _arxiv(identifier: str) -> Dict[str, Any]:
    root = ET.fromstring(_get('https://export.arxiv.org/api/query', id_list=identifier, max_results=1).content)
    entry = root.find('a:entry', _ATOM)
    if entry is None or entry.find('a:author', _ATOM) is None:
        raise UnreadableFile('No paper was found on arXiv with this ID.')
    pdf = _get(f'https://arxiv.org/pdf/{identifier}').content
    return {
        'title': _squeeze(entry.findtext('a:title', '', _ATOM)),
        'abstract': _squeeze(entry.findtext('a:summary', '', _ATOM)),
        'authors': [_squeeze(author.findtext('a:name', '', _ATOM)) for author in entry.findall('a:author', _ATOM)],
        'year': (entry.findtext('a:published', '', _ATOM) or '')[:4],
        'pdf': pdf if pdf.startswith(b'%PDF-') else None,
    }


def _doi(identifier: str) -> Dict[str, Any]:
    data = _get(f'https://api.openalex.org/works/doi:{quote(identifier, safe="/")}').json()
    words = [(position, word) for word, positions in (data.get('abstract_inverted_index') or {}).items()
             for position in positions]
    locations = [data.get('best_oa_location') or {}] + (data.get('locations') or [])
    for location in locations:  # a free copy on arXiv gives the full text
        found = recognize((location or {}).get('pdf_url') or (location or {}).get('landing_page_url') or '')
        if found and found[0] == 'arxiv':
            return {**_arxiv(found[1]), 'doi': identifier}
    return {
        'title': _squeeze(data.get('title')),
        'abstract': ' '.join(word for _, word in sorted(words)),
        'authors': [_squeeze((a.get('author') or {}).get('display_name')) for a in data.get('authorships') or []],
        'year': str(data.get('publication_year') or ''), 'doi': identifier, 'pdf': None,
    }


def _pubmed(identifier: str) -> Dict[str, Any]:
    root = ET.fromstring(_get('https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi',
                              db='pubmed', id=identifier, retmode='xml').content)
    article = root.find('.//PubmedArticle')
    if article is None:
        raise UnreadableFile('No paper was found on PubMed with this ID.')

    def text_of(element):
        return _squeeze(''.join(element.itertext())) if element is not None else ''
    return {
        'title': text_of(article.find('.//ArticleTitle')),
        'abstract': '\n'.join(text_of(part) for part in article.findall('.//Abstract/AbstractText')),
        'authors': [_squeeze(f"{a.findtext('ForeName', '')} {a.findtext('LastName', '')}")
                    for a in article.findall('.//AuthorList/Author') if a.findtext('LastName')],
        'year': article.findtext('.//PubDate/Year', ''),
        'doi': next((i.text for i in article.findall('.//ArticleIdList/ArticleId') if i.get('IdType') == 'doi'), ''),
        'pdf': None,
    }


def look_up(source: str, identifier: str) -> Dict[str, Any]:
    if not Config.ONLINE_LOOKUP_ENABLED:
        raise UnreadableFile('Looking up papers online is turned off on this server. Please upload the file.')
    try:
        paper = {'arxiv': _arxiv, 'doi': _doi, 'pubmed': _pubmed}[source](identifier)
    except (ET.ParseError, ValueError) as exc:
        if isinstance(exc, UnreadableFile):
            raise
        raise UnreadableFile('The paper service sent an answer PeerNet could not read.') from exc
    if not paper['title']:
        raise UnreadableFile('No paper was found with this ID.')
    if not paper['pdf'] and not paper['abstract']:
        raise UnreadableFile('Only the title of this paper is freely available. Please upload the PDF.')
    return paper
