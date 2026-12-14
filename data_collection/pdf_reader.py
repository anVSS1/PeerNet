"""
Reading a PDF on this server
============================
1. The text stored inside the PDF is used first: it is exact.
2. Pages without usable text (scans) are shown as images to the local vision
   model. PDF_READING_MODE=vision does this for every page, which copies
   formulas and tables better.

Text a person cannot see (white, tiny, outside the page) is kept apart, because
it is used to smuggle instructions to AI reviewers.
"""

import io
import logging
import re
import threading
from typing import Any, Callable, Dict, List, Tuple

import pdfplumber
import pypdfium2 as pdfium

from config import Config
from utils.ai_provider import ModelError, PolicyViolationError, read_page_image, vision_model

logger = logging.getLogger(__name__)
_pdfium_lock = threading.Lock()  # PDFium must not be used by two threads at once


class UnreadableFile(ValueError):
    """The file cannot be read. The message is written for the author."""


def _is_white(color) -> bool:
    if color is None:
        return False
    values = color if isinstance(color, (tuple, list)) else (color,)
    if not values or not all(isinstance(value, (int, float)) for value in values):
        return False
    if len(values) == 4:  # CMYK: no ink
        return all(value <= 0.03 for value in values)
    return all(value >= 0.97 for value in values)


def _is_hidden(char: Dict[str, Any], page) -> bool:
    outside = (char['x1'] < 0 or char['x0'] > page.width or char['bottom'] < 0 or char['top'] > page.height)
    return outside or char['size'] < 1.5 or _is_white(char.get('non_stroking_color'))


def _join(chars: List[Dict[str, Any]]) -> Tuple[str, List[Tuple[float, str]]]:
    """
    Rebuild lines from characters in the order the file stores them. That order
    follows the columns of a two-column paper; sorting by position would not.
    Returns the text and (font size, text) for each line.
    """
    lines: List[Tuple[float, str]] = []
    current, sizes, previous = [], [], None
    for char in chars:
        if not char.get('upright', True):
            continue
        if previous is not None:
            size = max(previous['size'], char['size'], 1)
            moved_down = abs(char['bottom'] - previous['bottom'])
            jumped_back = char['x0'] < previous['x0'] - size
            if moved_down > size * 0.65 or (jumped_back and moved_down > size * 0.2):
                lines.append((max(sizes), ''.join(current)))
                current, sizes = [], []
            elif (char['x0'] - previous['x1'] > size * 0.17 and char['text'] != ' '
                  and current and not current[-1].endswith(' ')):
                current.append(' ')
        current.append(char['text'])
        sizes.append(round(char['size'], 1))
        previous = char
    if current:
        lines.append((max(sizes), ''.join(current)))
    lines = [(size, re.sub(r'\s+', ' ', text).strip()) for size, text in lines]
    lines = [(size, text) for size, text in lines if text]
    return '\n'.join(text for _, text in lines), lines


def _usable(text: str) -> bool:
    compact = re.sub(r'\s', '', text)
    if len(compact) < 60:
        return False
    broken = text.count('(cid:') * 6 + text.count('�')
    readable = sum(1 for character in compact if character.isalnum())
    return broken < len(compact) * 0.1 and readable > len(compact) * 0.4


def _tidy(text: str) -> str:
    text = re.sub(r'(\w)-\n(\w)', r'\1\2', text)  # words split at the end of a line
    text = re.sub(r'\n\s*\d{1,3}\s*\n', '\n', text)  # page numbers on their own line
    return re.sub(r'\n{3,}', '\n\n', text).strip()


def _drop_running_headers(pages: List[str]) -> List[str]:
    """Remove a first or last line that repeats on most pages."""
    if len(pages) < 4:
        return pages
    counts: Dict[str, int] = {}
    split = [page.split('\n') for page in pages]
    for lines in split:
        for line in {lines[0], lines[-1]}:
            key = re.sub(r'\d+', '#', line)
            counts[key] = counts.get(key, 0) + 1
    repeated = {key for key, count in counts.items() if count >= max(3, len(pages) // 2) and key}
    result = []
    for lines in split:
        if lines and re.sub(r'\d+', '#', lines[0]) in repeated:
            lines = lines[1:]
        if lines and re.sub(r'\d+', '#', lines[-1]) in repeated:
            lines = lines[:-1]
        result.append('\n'.join(lines))
    return result


def _guess_title(lines: List[Tuple[float, str]]) -> str:
    """The largest text on the first page, when it looks like a title."""
    candidates = [(size, text) for size, text in lines[:40] if len(text) > 5 and not text.lower().startswith('arxiv:')]
    if not candidates:
        return ''
    largest = max(size for size, _ in candidates)
    title = ''
    for size, text in candidates:
        if size >= largest - 0.6:
            title = f'{title} {text}'.strip()
        elif title:
            break
    return title[:300] if len(title) > 8 else ''


def page_image(data: bytes, index: int, scale: float = 2.0) -> bytes:
    """One page as PNG."""
    with _pdfium_lock:
        document = pdfium.PdfDocument(data)
        try:
            image = document[index].render(scale=scale).to_pil().convert('RGB')
        finally:
            document.close()
    buffer = io.BytesIO()
    image.save(buffer, format='PNG')
    return buffer.getvalue()


def read_pdf(data: bytes, on_progress: Callable[[str], None] = lambda step: None) -> Dict[str, Any]:
    """Return {'text', 'title', 'hidden', 'notes', 'pages'}. Raises UnreadableFile."""
    pages, hidden, first_lines = [], [], []
    try:
        with pdfplumber.open(io.BytesIO(data)) as document:
            total = len(document.pages)
            if total == 0:
                raise UnreadableFile('This PDF has no pages.')
            if total > Config.MAX_PDF_PAGES:
                raise UnreadableFile(f'This PDF has {total} pages. The limit is {Config.MAX_PDF_PAGES}.')
            for page in document.pages:
                visible_chars = [char for char in page.chars if not _is_hidden(char, page)]
                text, lines = _join(visible_chars)
                hidden.append(_join([char for char in page.chars if _is_hidden(char, page)])[0])
                first_lines = first_lines or lines
                pages.append(text)
                page.close()
    except UnreadableFile:
        raise
    except Exception as exc:
        logger.info('PDF could not be opened: %s', exc)
        raise UnreadableFile('This PDF could not be opened. It may be damaged or protected by a password.') from exc

    needs_vision = [i for i, text in enumerate(pages) if Config.PDF_READING_MODE == 'vision' or not _usable(text)]
    notes, unread = [], []
    spec = vision_model()
    if needs_vision and spec is not None:
        failure, read = None, 0
        for count, index in enumerate(needs_vision, 1):
            on_progress(f'Reading page images: {count} of {len(needs_vision)}')
            try:
                pages[index] = read_page_image(spec, page_image(data, index)) or pages[index]
                read += 1
            except (ModelError, PolicyViolationError) as exc:
                failure = exc
                unread = [i for i in needs_vision[count - 1:] if not _usable(pages[i])]
                break
        if read:
            notes.append(f'{read} of {total} pages were read from their image by {spec.label}. '
                         'Check important numbers against the original.')
        if failure is not None:
            notes.append(f'Some pages could not be read from their image. {failure}')
    elif needs_vision:
        unread = [i for i in needs_vision if not _usable(pages[i]) and page_has_content(data, i)]

    if not any(_usable(text) for text in pages):
        if spec is None:
            raise UnreadableFile('This PDF is a scan: it holds pictures of pages, not text. No page-reading model is '
                                 'set up on this server, so please upload the original PDF or the LaTeX source.')
        raise UnreadableFile('No text could be read from this PDF. ' + (notes[-1] if notes else ''))
    if unread:
        numbers = ', '.join(str(i + 1) for i in unread[:12])
        notes.append(f'No text was found on page{"s" if len(unread) > 1 else ""} {numbers}. '
                     'The reviewers did not see anything that is only in a picture there.')

    pages = _drop_running_headers(pages)
    return {'text': _tidy('\n'.join(pages)), 'title': _guess_title(first_lines), 'pages': total,
            'hidden': '\n'.join(filter(None, hidden)), 'notes': notes}


def page_has_content(data: bytes, index: int) -> bool:
    """False for a blank page, so that blank pages are not reported as unread."""
    from PIL import Image, ImageChops
    image = Image.open(io.BytesIO(page_image(data, index, scale=0.5))).convert('L')
    return ImageChops.invert(image).getbbox() is not None
