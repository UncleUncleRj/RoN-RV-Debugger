"""The agent's knowledge files, read by section: ronplay.md, strategy.md, ronkeys.md, revived.md, rules/play.md.

A section is a `## heading` line up to the next one. The op api_reference serves sections and searches, and the op
plan the handshake's sections and the person's lessons; the only write is a lesson's own line at the end of its
section (add_lesson). The folder is the caller's: the MCP server runs in the agent's folder, the daemon does not.
"""
import os
import re
import threading
from pathlib import Path

from routines import _write_atomic

FILES = ('ronplay.md', 'strategy.md', 'ronkeys.md', 'revived.md', 'rules/play.md')
MAIN = FILES[0]             # the file that marks the folder and holds the lessons
LESSONS = "the person's lessons"
LESSON_MAX = 300            # characters of one lesson's line

_write_lock = threading.Lock()


def folder(cwd=None):
    """The folder that holds ronplay.md: env RVDBG_GUIDES, else cwd (default: the process's own), else the repo's
    agent/ beside devtools/; None when none of them does. Never the engine's own folder, which the daemon runs in:
    the ronplay.md there is not the agent's."""
    engine = Path(__file__).resolve().parent
    for place in (os.environ.get('RVDBG_GUIDES'), cwd or os.getcwd(), engine.parents[1] / 'agent'):
        if place and (Path(place) / MAIN).is_file() and Path(place).resolve() != engine:
            return str(place)
    return None


def _short(heading):
    """A heading's words up to its first ' ('."""
    return heading.split(' (')[0].strip()


def _parse(where):
    """(file, heading, lines) of every section in the files' order; the lines above a file's first heading come
    under the heading ''. A file that is missing or cannot be read is left out."""
    out = []
    for name in FILES if where else ():
        try:
            text = (Path(where) / name).read_bytes().decode('utf-8-sig', 'replace')
        except OSError:
            continue
        out.append((name, '', []))
        for line in text.replace('\r\n', '\n').split('\n'):
            if line.startswith('## '):
                out.append((name, line[3:].strip(), []))
            else:
                out[-1][2].append(line)
    return out


def _matches(where, name):
    """The sections `name` may mean, best first: headings that start with it, then those that contain it. 'file >
    heading' looks in one file only; a file's own name (strategy.md) means the lines above its first heading."""
    file, _, rest = str(name).rpartition('>')
    file, want = file.strip().lower().removesuffix('.md'), rest.strip().lower()
    if not want:
        return []
    found = [s for s in _parse(where) if not file or s[0].removesuffix('.md') in (file, 'rules/' + file)]
    heads = [s for s in found if not s[1] and want in (s[0], s[0].rpartition('/')[2])]
    named = [s for s in found if s[1]]
    first = [s for s in named if s[1].lower().startswith(want)]
    return heads + first + [s for s in named if want in s[1].lower() and s not in first]


def places(folder, name):
    """Where the sections `name` may mean are, as 'file > heading', best first: section() gives the first one."""
    return [' > '.join(filter(None, (f, _short(h)))) for f, h, _ in _matches(folder, name)]


def _cut(text, cap):
    if len(text) <= cap:
        return text
    end = text.rfind('\n', 0, cap + 1)
    kept = text[:end if end > 0 else cap]
    return '%s\n(cut: %d more characters; find narrows it)' % (kept, len(text) - len(kept))


def section(folder, name, cap=6000):
    """The text of the section `name` means (places), without its heading line, or None. Cut to cap characters at a
    line end, with a last line that says so; cap=None: whole."""
    found = _matches(folder, name)
    if not found:
        return None
    text = '\n'.join(found[0][2]).strip()
    return text if cap is None else _cut(text, cap)


def sections(folder):
    """File name -> its headings, each up to its first ' ('."""
    out = {}
    for name, heading, _ in _parse(folder):
        heads = out.setdefault(name, [])
        if heading:
            heads.append(_short(heading))
    return out


def lessons(folder):
    """The person's lessons as ronplay.md holds them, whole; '' when there are none."""
    return section(folder, '%s > %s' % (MAIN, LESSONS), cap=None) or ''


def _with_lesson(text, line):
    """ronplay.md's text with `line` as the last one of the lessons' section, which is made at the end when missing."""
    cr = '\r' if '\r\n' in text else ''
    rows = text.split('\n')                     # each keeps its own '\r'
    heads = [i for i, row in enumerate(rows) if row.startswith('## ')]
    start = next((i for i in heads if rows[i][3:].strip().lower().startswith(LESSONS)), None)
    if start is None:
        gap = '' if not text or text.endswith('\n') else cr + '\n'
        return '%s%s%s\n## %s%s\n%s%s\n' % (text, gap, cr, LESSONS, cr, line, cr)
    end = next((i for i in heads if i > start), len(rows))
    last = max(i for i in range(start, end) if rows[i].strip())
    if last == len(rows) - 1:                   # the file ends without a line end
        rows[last] += cr
        rows.append('')
    rows.insert(last + 1, line + cr)
    return '\n'.join(rows)


def add_lesson(folder, text):
    """Add '- <text>' as the last line of the person's lessons in ronplay.md and return that line: one line,
    whitespace collapsed, at most LESSON_MAX characters. A line the file already has is not written twice.
    ValueError: no file, nothing to write, or the file cannot be read or written."""
    path = Path(folder) / MAIN if folder else None
    if path is None or not path.is_file():
        raise ValueError('no ronplay.md found')
    words = ' '.join(str(text).split()).removeprefix('- ')
    if not words:
        raise ValueError('the lesson is empty')
    line = ('- ' + words)[:LESSON_MAX].rstrip()
    with _write_lock:
        try:
            old = path.read_bytes().decode('utf-8')
            if line not in (row.rstrip('\r') for row in old.split('\n')):
                _write_atomic(path, _with_lesson(old, line))
        except UnicodeDecodeError:
            raise ValueError('ronplay.md is not UTF-8 text') from None
        except OSError as e:
            raise ValueError('ronplay.md cannot be written: %s' % (e.strerror or e)) from None
    return line


def find(folder, words, cap=2000):
    """The lines, headings included, that match the regular expression `words` (plain words when it does not
    compile), case ignored, as 'file > heading: line'. Cut to cap characters in whole lines, then '(N more)'."""
    words = str(words).strip()
    if not words:
        return []
    try:
        rx = re.compile(words, re.I)
    except re.error:
        rx = re.compile(re.escape(words), re.I)
    hits = []
    for name, heading, lines in _parse(folder):
        head = ' > '.join(filter(None, (name, _short(heading))))
        rows = ['## ' + heading] if heading else []
        hits += ['%s: %s' % (head, row.strip()) for row in rows + lines if row.strip() and rx.search(row)]
    out, left = [], cap
    for hit in hits:
        if len(hit) + 1 > left:
            break
        out.append(hit)
        left -= len(hit) + 1
    if hits and not out:                        # one line longer than the cap
        out = [hits[0][:cap - 3] + '...']
    if len(out) < len(hits):
        out.append('(%d more)' % (len(hits) - len(out)))
    return out
