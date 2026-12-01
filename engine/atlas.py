"""The Engine Atlas as data: section search over its pages, and the script-function table.

Sources, in order: the local RoN-Engine-Atlas checkout (deploy/re/*.html) when there is one above this
folder (developers: it is ahead of the site until a push); otherwise the public Atlas at
riseofnations-dev.neocities.org, fetched and cached for a day (testers have no checkout); otherwise, offline,
the index the tester package carries (vendor/atlas-index.json, made by package.py). RONDBG_ATLAS=online
or =bundled picks one. Each section is one h2/h3 with its text and the evidence badges in it.
"""
import html
import json
import os
import re
import time
import urllib.request
from collections import namedtuple
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from common import HERE, LOCAL_DIR, TMP, VERSION

Hit = namedtuple('Hit', 'page anchor heading text evidence score')
ScriptFn = namedtuple('ScriptFn', 'name ret params addr page')

_HEAD = re.compile(r'<h([23])\s+id="([^"]+)"[^>]*>(.*?)</h\1>', re.S | re.I)
_TAG = re.compile(r'<[^>]+>')
_BADGE = re.compile(r'<span\b[^>]*\bclass="ev ev-([a-z]+)"', re.I)   # built pages put an id first
_ROW = re.compile(r'<tr><td><code>([A-Za-z0-9_]+)</code>( \*)?</td><td><code>([^<]+)</code></td><td>(.*?)</td>'
                  r'<td><code>(0x[0-9A-Fa-f]+)</code></td></tr>')
BUNDLED = HERE / 'vendor' / 'atlas-index.json'
SITE = 'https://riseofnations-dev.neocities.org/'          # the Atlas's homepage (its package.json)
PUBLIC = SITE + 're/'
ONLINE_CACHE = LOCAL_DIR / 'atlas-online.json'
ONLINE_MAX_AGE = 24 * 3600


def _get(url, timeout=30):
    req = urllib.request.Request(url, headers={'User-Agent': 'rondbg/' + VERSION})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode('utf-8', 'replace')


def fetch_online(get=_get):
    """Every re/ page of the public Atlas -> an index like build_index's, stamped with the fetch time."""
    sitemap = get(SITE + 'sitemap.xml')
    names = sorted({u.rsplit('/', 1)[1] for u in re.findall(r'<loc>([^<]+/re/[^<]+\.html)</loc>', sitemap)})
    if not names:
        raise RuntimeError('the Atlas sitemap lists no pages')
    with ThreadPoolExecutor(6) as ex:
        srcs = list(ex.map(lambda n: get(PUBLIC + n), names))
    sections, fns = [], {}
    for name, src in zip(names, srcs):
        sections += parse_page(name, src)
        if name == 'script-functions.html':
            fns = parse_functions(src)
    return {'version': 1, 'fetched': time.time(), 'site': SITE, 'sections': sections, 'functions': fns}


def load_online(cache=ONLINE_CACHE, max_age=ONLINE_MAX_AGE, get=_get):
    """The online index: the cached copy while it is fresh, else fetched again; a stale cache if the site
    cannot be reached; None when there is neither."""
    old = None
    try:
        old = json.loads(Path(cache).read_text(encoding='utf-8'))
        if time.time() - old.get('fetched', 0) < max_age:
            return old
    except (OSError, ValueError):
        old = None
    try:
        data = fetch_online(get)
    except Exception:
        return old
    try:
        Path(cache).parent.mkdir(parents=True, exist_ok=True)
        Path(cache).write_text(json.dumps(data), encoding='utf-8')
    except OSError:
        pass
    return data


def atlas_pages_dir():
    for p in [HERE] + list(HERE.parents):
        d = p / 'RoN-Engine-Atlas' / 'deploy' / 're'
        if d.is_dir():
            return d
    return None


def _text(fragment):
    t = _TAG.sub(' ', fragment)
    return re.sub(r'\s+', ' ', html.unescape(t)).strip()


def parse_page(name, src):
    """Sections of one page: [{page, anchor, heading, text, evidence}]."""
    body = src.split('<main', 1)[-1]
    heads = list(_HEAD.finditer(body))
    out = []
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(body)
        chunk = body[m.end():end]
        out.append({'page': name, 'anchor': m.group(2), 'heading': _text(m.group(3)), 'text': _text(chunk),
                    'evidence': sorted(set(b.lower() for b in _BADGE.findall(chunk)))})
    return out


def parse_functions(src, page='script-functions.html'):
    fns = {}
    for m in _ROW.finditer(src):
        params = [p.strip() for p in _text(m.group(4)).split(',')]
        params = [] if params in ([''], ['–'], ['-']) else params
        fns[m.group(1)] = {'name': m.group(1), 'ret': m.group(3), 'params': params, 'addr': m.group(5), 'page': page}
    return fns


def build_index(pages_dir):
    pages_dir = Path(pages_dir)
    sections, fns, stamp = [], {}, []
    for f in sorted(pages_dir.glob('*.html')):
        src = f.read_text(encoding='utf-8', errors='replace')
        sections += parse_page(f.name, src)
        if f.name == 'script-functions.html':
            fns = parse_functions(src)
        st = f.stat()
        stamp.append([f.name, st.st_size, st.st_mtime_ns])
    return {'version': 1, 'stamp': stamp, 'sections': sections, 'functions': fns}


class AtlasIndex:
    def __init__(self, data, source):
        self.sections = data['sections']
        self.functions = data['functions']
        self.source = source

    @classmethod
    def load(cls, pages_dir=None, cache=TMP / 'atlas-index.json', get=_get):
        want = os.environ.get('RONDBG_ATLAS', '').lower()
        pages_dir = Path(pages_dir) if pages_dir else (None if want in ('online', 'bundled') else atlas_pages_dir())
        if pages_dir and pages_dir.is_dir():
            stamp = [[f.name, f.stat().st_size, f.stat().st_mtime_ns] for f in sorted(pages_dir.glob('*.html'))]
            try:
                data = json.loads(Path(cache).read_text(encoding='utf-8'))
                if data.get('stamp') == stamp:
                    return cls(data, str(pages_dir))
            except (OSError, ValueError):
                pass
            data = build_index(pages_dir)
            try:
                Path(cache).parent.mkdir(parents=True, exist_ok=True)
                Path(cache).write_text(json.dumps(data), encoding='utf-8')
            except OSError:
                pass
            return cls(data, str(pages_dir))
        if want != 'bundled':
            data = load_online(get=get)
            if data:
                when = time.strftime('%Y-%m-%d %H:%M', time.localtime(data.get('fetched', 0)))
                return cls(data, 'online Atlas %s (fetched %s)' % (SITE, when))
        if BUNDLED.exists():
            return cls(json.loads(BUNDLED.read_text(encoding='utf-8')), 'bundled index (the online Atlas was not reachable)')
        raise RuntimeError('no Engine Atlas: no local checkout, %s not reachable, and no bundled index' % SITE)

    def search(self, query, max=5):
        q = query.strip()
        if not q:
            return []
        ql = q.lower()
        terms = [t for t in re.findall(r'[\w:+.]+', ql) if len(t) > 1]
        hits = []
        for s in self.sections:
            text = s['text'].lower()
            head = s['heading'].lower()
            score = 0.0
            if ql in text:
                score += 20 + 2 * text.count(ql)
            if ql in head:
                score += 30
            for t in terms:
                n = text.count(t)
                if n:
                    score += 2 + min(n, 10)
                if t in head:
                    score += 8
                if t in s['page']:
                    score += 3
            if score and all(t in text or t in head for t in terms):
                score *= 1.5
            if score:
                hits.append(Hit(s['page'], s['anchor'], s['heading'], s['text'], s['evidence'], score))
        hits.sort(key=lambda h: -h.score)
        return hits[:max]

    def script_function(self, name):
        f = self.functions.get(name)
        return ScriptFn(**f) if f else None

    def near_functions(self, name, n=5):
        import difflib
        return difflib.get_close_matches(name, list(self.functions), n=n)


def excerpt(text, query, width=420):
    i = text.lower().find(query.lower())
    if i < 0:
        for t in re.findall(r'[\w:]+', query.lower()):
            i = text.lower().find(t)
            if i >= 0:
                break
    if i < 0:
        i = 0
    start = max(0, i - width // 3)
    s = text[start:start + width]
    return ('...' if start else '') + s + ('...' if start + width < len(text) else '')


_CALL = re.compile(r'([A-Za-z_][A-Za-z0-9_]*)\s*\(')


def eval_calls(expr):
    """[(name, argument count)] for each call in a script expression (commas at depth 0, strings skipped)."""
    out = []
    for m in _CALL.finditer(expr):
        depth, n, i, in_str, any_arg = 0, 0, m.end(), None, False
        while i < len(expr):
            c = expr[i]
            if in_str:
                if c == '\\':
                    i += 1
                elif c == in_str:
                    in_str = None
            elif c in '"\'':
                in_str = c
                any_arg = True
            elif c == '(':
                depth += 1
                any_arg = True
            elif c == ')':
                if depth == 0:
                    break
                depth -= 1
            elif c == ',' and depth == 0:
                n += 1
            elif not c.isspace():
                any_arg = True
            i += 1
        out.append((m.group(1), n + 1 if any_arg else 0))
    return out
