"""
Reading LaTeX source
====================
Accepts one .tex file or a .zip of a project (for example an Overleaf export).
Nothing is compiled or run and nothing is unpacked to disk. Formulas stay in
LaTeX, which language models read well.
"""

import io
import posixpath
import re
import zipfile
from typing import Any, Dict, List, Tuple

from data_collection.pdf_reader import UnreadableFile

_MAX_FILES = 2000
_MAX_BYTES = 20 * 1024 * 1024  # of text, after unpacking


def _decode(data: bytes) -> str:
    for encoding in ('utf-8-sig', 'cp1252', 'latin-1'):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return ''


def _from_zip(data: bytes) -> Dict[str, str]:
    files, size = {}, 0
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            if len(entries) > _MAX_FILES:
                raise UnreadableFile('This zip file holds too many files.')
            for entry in entries:
                name = posixpath.normpath(entry.filename.replace('\\', '/'))
                if entry.is_dir() or name.startswith(('..', '/', '__MACOSX')) \
                        or not name.lower().endswith(('.tex', '.bbl', '.ltx')):
                    continue
                with archive.open(entry) as handle:
                    content = handle.read(_MAX_BYTES - size + 1)
                size += len(content)
                if size > _MAX_BYTES:
                    raise UnreadableFile('The LaTeX files in this zip are too large.')
                files[name] = _decode(content)
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError) as exc:
        raise UnreadableFile('This zip file could not be opened.') from exc
    return files


def _without_comments(text: str) -> str:
    text = re.sub(r'(?<!\\)%[^\n]*', '', text)
    text = re.sub(r'\\begin\{comment\}.*?\\end\{comment\}', '', text, flags=re.DOTALL)
    return re.sub(r'\\iffalse\b.*?\\fi\b', '', text, flags=re.DOTALL)


def _include(text: str, files: Dict[str, str], folder: str, depth: int = 0) -> str:
    """Replace \\input and \\include by the files they name."""
    if depth > 8:
        return text

    def replace(match):
        name = match.group(1).strip()
        for candidate in (name, name + '.tex'):
            for path in (posixpath.normpath(posixpath.join(folder, candidate)), posixpath.normpath(candidate)):
                if path in files:
                    return _include(_without_comments(files[path]), files, folder, depth + 1)
        return ''
    return re.sub(r'\\(?:input|include|subfile)\{([^}]+)\}', replace, text)


def _argument(text: str, start: int) -> Tuple[str, int]:
    """The {...} group that starts at or after `start`, with nested braces."""
    start = text.find('{', start)
    if start < 0:
        return '', -1
    depth = 0
    for i in range(start, len(text)):
        if text[i] == '{' and (i == 0 or text[i - 1] != '\\'):
            depth += 1
        elif text[i] == '}' and text[i - 1] != '\\':
            depth -= 1
            if depth == 0:
                return text[start + 1:i], i + 1
    return '', -1


def _command(text: str, name: str) -> str:
    match = re.search(rf'\\{name}\*?\s*(?:\[[^\]]*\])?\s*\{{', text)
    return _argument(text, match.end() - 1)[0] if match else ''


def _take_hidden(text: str) -> Tuple[str, str]:
    """Remove white text and return it separately."""
    hidden = []
    while True:
        match = re.search(r'\\(?:textcolor|color)\s*(?:\[[^\]]*\])?\{\s*(?:white|1,\s*1,\s*1|FFFFFF)\s*\}', text,
                          re.IGNORECASE)
        if not match:
            break
        if match.group(0).startswith('\\textcolor'):
            content, end = _argument(text, match.end())
            if end < 0:
                end = match.end()
        else:  # \color{white} lasts until the group around it closes
            end, depth = match.end(), 0
            while end < len(text):
                if text[end] == '{':
                    depth += 1
                elif text[end] == '}':
                    if depth == 0:
                        break
                    depth -= 1
                elif text.startswith('\\color', end) or text.startswith('\\end{', end):
                    break
                end += 1
            content = text[match.end():end]
        hidden.append(content)
        text = text[:match.start()] + text[end:]
    for match in re.finditer(r'\\phantom\s*\{', text):
        hidden.append(_argument(text, match.end() - 1)[0])
    return text, '\n'.join(hidden)


_ACCENTS = {"'": '\u0301', '`': '\u0300', '^': '\u0302', '"': '\u0308', '~': '\u0303', 'c': '\u0327', 'v': '\u030c'}


def _plain(text: str) -> str:
    """LaTeX to readable text. Formulas, citations and references stay recognizable."""
    import unicodedata
    text = re.sub(r"\\(['`^\"~]|[cv](?=\{))\s*\{?\\?([A-Za-z])\}?",
                  lambda m: unicodedata.normalize('NFC', m.group(2) + _ACCENTS[m.group(1)]), text)
    text = re.sub(r'\\(?:label|vspace|hspace|includegraphics|bibliographystyle|bibliography|pagestyle|thispagestyle|'
                  r'setlength|setcounter|usepackage|newcommand|renewcommand|def)\*?\s*(?:\[[^\]]*\])?\s*'
                  r'(?:\{[^{}]*\})+', '', text)
    text = re.sub(r'\\(?:cite|citep|citet|citealp|parencite|textcite|autocite)\*?(?:\[[^\]]*\])*\{([^}]*)\}', r'[\1]', text)
    text = re.sub(r'\\(?:ref|eqref|autoref|cref|Cref)\{([^}]*)\}', r'(\1)', text)
    text = re.sub(r'\\caption(?:\[[^\]]*\])?\{', r'\nCaption: {', text)
    text = re.sub(r'\\item\s*(?:\[([^\]]*)\])?', lambda m: f"\n- {m.group(1) + ': ' if m.group(1) else ''}", text)
    text = re.sub(r'\\footnote\{', ' (note: {', text)
    text = re.sub(r'\\(?:begin|end)\{(?!equation|align|gather|multline|tabular|cases|matrix|pmatrix|bmatrix)[^}]*\}'
                  r'(?:\[[^\]]*\])?', '\n', text)
    for _ in range(3):
        text = re.sub(r'\\(?:textbf|textit|emph|texttt|textsc|textrm|textsf|underline|mbox|text|url|uppercase)'
                      r'\{([^{}]*)\}', r'\1', text)
    text = re.sub(r'\\href\{[^{}]*\}\{([^{}]*)\}', r'\1', text)
    text = re.sub(r'\\(?:noindent|centering|maketitle|newpage|clearpage|bigskip|medskip|smallskip|small|large|Large|'
                  r'footnotesize|scriptsize|tiny|normalsize|tableofcontents|par|hfill|linebreak)\b\s*', ' ', text)
    text = text.replace('~', ' ').replace('``', '"').replace("''", '"')
    text = re.sub(r'\\([%&#_$])', r'\1', text)
    text = re.sub(r'(?<![\\A-Za-z_^}])\{([^{}$\\]*)\}', r'\1', text)
    text = re.sub(r'[ \t]+', ' ', text)
    return re.sub(r'\n\s*\n+', '\n\n', text).strip()


def read_latex(data: bytes, file_name: str) -> Dict[str, Any]:
    """Return {'text', 'outline', 'title', 'authors', 'abstract', 'hidden', 'notes'}."""
    if file_name.lower().endswith('.zip'):
        files = _from_zip(data)
    else:
        files = {'main.tex': _decode(data)}
    sources = {name: text for name, text in files.items() if not name.endswith('.bbl')}
    if not sources:
        raise UnreadableFile('No .tex file was found in this zip.')
    mains = [name for name, text in sources.items()
             if re.search(r'\\documentclass|\\documentstyle', _without_comments(text))]
    if mains:
        main = max(mains, key=lambda name: (r'\begin{document}' in sources[name], -name.count('/'), len(sources[name])))
    elif len(sources) == 1:
        main = next(iter(sources))
    else:
        raise UnreadableFile('The main .tex file (the one with \\documentclass) was not found.')

    text = _include(_without_comments(sources[main]), files, posixpath.dirname(main))
    text, hidden = _take_hidden(text)
    title = _plain(_command(text, 'title')).replace('\\\\', ' ')
    authors = [re.sub(r'\s+', ' ', re.sub(r'\\[A-Za-z]+\s*(?:\{[^{}]*\})?|[{}$^\d*]', '', name)).strip(' ,')
               for name in re.split(r'\\and\b|\\\\|,', _plain(_command(text, 'author')))]
    authors = [name for name in authors if 3 < len(name) < 60 and '@' not in name and len(name.split()) <= 5][:30]

    start, end = text.find(r'\begin{document}'), text.find(r'\end{document}')
    body = text[start + len(r'\begin{document}') if start >= 0 else 0:end if end > 0 else len(text)]
    abstract_match = re.search(r'\\begin\{abstract\}(.*?)\\end\{abstract\}', text, re.DOTALL)
    abstract = _plain(abstract_match.group(1)) if abstract_match else _plain(_command(text, 'abstract'))
    body = re.sub(r'\\begin\{abstract\}.*?\\end\{abstract\}', '', body, flags=re.DOTALL)
    for name in ('title', 'author', 'abstract'):
        content = _command(body, name)
        if content:
            body = body.replace(content, '', 1)
    body = re.sub(r'\\(?:title|author|abstract|date|affiliation|institute)\*?(?:\[[^\]]*\])?\{[^{}]*\}', '', body)

    outline: List[Dict[str, str]] = []
    if abstract:
        outline.append({'title': 'Abstract', 'text': abstract})
    matches = list(re.finditer(r'\\(?:chapter|section|subsection)\*?\s*(?:\[[^\]]*\])?\s*\{', body))
    intro = _plain(body[:matches[0].start()] if matches else body)
    if len(intro) > 30:
        outline.append({'title': 'Text' if not matches else 'Opening', 'text': intro})
    for i, match in enumerate(matches):
        heading, after = _argument(body, match.end() - 1)
        stop = matches[i + 1].start() if i + 1 < len(matches) else len(body)
        content = _plain(body[after:stop]) if after > 0 else ''
        if content:
            outline.append({'title': _plain(heading)[:120] or 'Section', 'text': content})

    references = [content for name, content in files.items() if name.endswith('.bbl')]
    if references and not any(s['title'].lower() in ('references', 'bibliography') for s in outline):
        outline.append({'title': 'References', 'text': _plain(re.sub(r'\\bibitem[^\n]*', '\n-', references[0]))[:40000]})
    if sum(len(section['text']) for section in outline) < 100:
        raise UnreadableFile('Almost no text was found in this LaTeX source.')
    return {
        'text': '\n\n'.join(f"{section['title']}\n{section['text']}" for section in outline),
        'outline': outline, 'title': re.sub(r'\s+', ' ', title).strip()[:300], 'authors': authors,
        'abstract': abstract[:5000], 'hidden': hidden,
        'notes': ['Read from the LaTeX source. Figures are pictures, so only their captions were read.'],
    }
