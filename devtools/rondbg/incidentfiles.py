"""An incident's folder as the agent uses it (the op incident, incidentops.py): its text files read in pieces, and the
agent's guess written beside them. The folder itself, its number and its incident.txt are incident.py's.
"""
import re

from guides import _cut
from routines import _write_atomic

GUESS = 'guess.md'
FILES = ('incident.txt', 'dump.txt', 'match-log.txt', GUESS)    # never game.dmp or a picture
READ, READ_MAX = 4000, 12000        # characters of a file in one answer: by default, and at most
GUESS_MAX = 4000


def pick(book, n=None):
    """The incident with number n of the session's Book, the newest without n; RuntimeError when there is none."""
    found = list(book.incidents) if book else []
    if not found:
        raise RuntimeError('no severe problem was saved in this run')
    if n is None:
        return found[-1]
    for inc in found:
        if inc.n == n:
            return inc
    raise RuntimeError('no severe problem #%s in this run: it has 1 to %d' % (n, found[-1].n))


def _matching(text, find):
    """The lines of text that match `find`, a regular expression (plain words when it does not compile)."""
    try:
        rx = re.compile(find, re.I)
    except re.error:
        rx = re.compile(re.escape(find), re.I)
    return '\n'.join(line for line in text.split('\n') if rx.search(line))


def read(inc, file=None, find=None, cap=None):
    """One of FILES as lines, under a line that names the incident, its folder and the files that are there. find: only
    the lines that match; cap: at most this many characters (READ, up to READ_MAX), cut at a line end."""
    file = file or FILES[0]
    if file not in FILES:
        raise ValueError('file must be one of %s' % ', '.join(FILES))
    there = [name for name in FILES if (inc.path / name).is_file()]
    head = 'severe problem #%d (%s): %s; files: %s' % (inc.n, inc.kind, inc.path, ', '.join(there) or 'none')
    if file not in there:
        return [head, 'no %s: %s' % (file, inc.files.get(file, 'not written'))]
    try:
        text = (inc.path / file).read_text(encoding='utf-8-sig', errors='replace').strip('\n')
    except OSError as e:
        raise RuntimeError('%s cannot be read: %s' % (file, e.strerror or e)) from None
    if find and find.strip():
        text = _matching(text, find.strip()) or 'no line of %s matches %r' % (file, find.strip())
    return [head] + _cut(text, max(1, min(int(READ if cap is None else cap), READ_MAX))).split('\n')


def write_guess(inc, text):
    """Write the agent's guess as the incident's guess.md, in place of an earlier one, and incident.txt's guess line
    with it. -> the file's path."""
    if not text.strip():
        raise ValueError('the guess is empty')
    if len(text) > GUESS_MAX:
        raise ValueError('the guess has %d characters; at most %d' % (len(text), GUESS_MAX))
    path = inc.path / GUESS
    rows = text.replace('\r\n', '\n').strip('\n').split('\n')
    with inc.book.lock:
        try:
            _write_atomic(path, '\r\n'.join(rows) + '\r\n')
            inc.write_incident_txt()
        except OSError as e:
            raise RuntimeError('the guess was not written: %s' % (e.strerror or e)) from None
    return path
