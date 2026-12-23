"""The viewer's page in a browser: RoN-RV-Debugger's own interface, served from the repository's ui/ folder.

Standalone rondbg (no RVDBG_APP) shows the same page as the app's window, so there is one interface to keep up.
index.html goes out in the mode "standalone": the page then hides what only the app can do (ui/css/standalone.css)
and asks the engine for the few host routes it still needs (hostroutes.py). In app mode the host serves ui/ itself
and nothing here reads a file: the engine sits in the payload, where UI_DIR points above it.
"""
import re
from pathlib import Path

import appmode

UI_DIR = Path(__file__).resolve().parents[2] / 'ui'
MODE = 'standalone'
INDEX = ('/', '/index.html')
TYPES = {'.html': 'text/html; charset=utf-8', '.css': 'text/css; charset=utf-8',
         '.js': 'text/javascript; charset=utf-8', '.svg': 'image/svg+xml', '.png': 'image/png',
         '.ttf': 'font/ttf', '.woff2': 'font/woff2', '.txt': 'text/plain; charset=utf-8'}
PART = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]*')            # one folder or file name of ui/: no dot in front
META = re.compile(r'(<meta name="rvdbg-mode" content=")[^"]*(")')


def find(path):
    """The file of ui/ at a request's path, or None: plain names only, a known type, and inside UI_DIR itself."""
    if path in INDEX:
        path = '/index.html'
    parts = path.lstrip('/').split('/')
    if not all(PART.fullmatch(p) for p in parts):
        return None
    file = UI_DIR.joinpath(*parts)
    if file.suffix not in TYPES or not file.is_file() or UI_DIR.resolve() not in file.resolve().parents:
        return None
    return file


def read(file):
    """(content type, bytes) of a file find() gave; index.html with the page's mode set."""
    body = file.read_bytes()
    if file == UI_DIR / 'index.html':
        body = META.sub(r'\g<1>%s\g<2>' % MODE, body.decode('utf-8'), count=1).encode('utf-8')
    return TYPES[file.suffix], body


def version():
    """Changes when a file of the page changes, so an open tab reloads itself (ui/js/viewer-app/status.js). None in
    app mode: the host serves the page there."""
    if appmode.APP:
        return None
    newest = total = count = 0
    for file in UI_DIR.rglob('*'):
        try:
            st = file.stat()
        except OSError:
            continue
        if file.suffix in TYPES:
            newest, total, count = max(newest, st.st_mtime_ns), total + st.st_size, count + 1
    return '%d.%d.%d' % (newest, total, count)
