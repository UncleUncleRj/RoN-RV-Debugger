r"""The Library's tech lines and the names the game shows for techs in each age, from the game's own data files.

Data\techrules.xml: the Library techs (<WHERE>Library</WHERE>) form chains, each level's <PREQ0> the level before it:
Written Word > Mathematics > ... > Artificial Intelligence is the Science line, Barter > ... Commerce, City State >
... Civic, The Art of War > ... Military, and Classical Age > ... Information Age the ages. A chain's level 1 is the
tech whose PREQ0 is not a Library tech.

Data\alternatenames.xml: <EPOCHTYPE name="Written Word"> holds 8 <STRING>s, one per age (0 Ancient .. 7 Information):
the name the game shows for that tech while the player is in that age. In the Industrial Age Written Word is
"Thermodynamics", as the game's notice says: "Science Level 1 (Thermodynamics) research complete." Types::init
requires the file's epoch-type count to equal NUM_EPOCHTYPES (28, the 4 lines' 7 levels).

The files are read from the loaded plugins' folders first (the files that win), then the game folder, as flags.py
reads setupwin.xml. Standard library only; nothing here touches the game.
"""
import re
from pathlib import Path

import flags
from leaderdata import AGES

TECHRULES, ALTNAMES = 'Data\\techrules.xml', 'Data\\alternatenames.xml'
XML_MAX = 8 << 20
# a line's level-1 tech (stock) -> its name and its counter in the leader block (leaderdata.TECH_LINES)
LINE_NAMES = {'written word': ('Science', 'science'), 'barter': ('Commerce', 'commerce'),
              'city state': ('Civic', 'civic'), 'the art of war': ('Military', 'military'),
              'classical age': ('Age', None)}

# what a player may call a line -> its counter
LINE_WORDS = {'science': 'science', 'commerce': 'commerce', 'economics': 'commerce', 'economy': 'commerce',
              'civic': 'civic', 'civics': 'civic', 'military': 'military'}
_LINE_WORD = re.compile(r'(%s)(?: (?:level )?(\d+))?$' % '|'.join(LINE_WORDS), re.I)

_TECH = re.compile(r'<TECH>(.*?)</TECH>', re.S | re.I)
_EPOCH = re.compile(r'<EPOCHTYPE\s+name\s*=\s*"([^"]*)"\s*>(.*?)</EPOCHTYPE>', re.S | re.I)
_STRING = re.compile(r'<STRING>(.*?)</STRING>', re.S | re.I)


def needs_text(names, age, counts):
    """The technologies missing, with what the player has beside them: 'Mathematics (Science 2), Classical Age; you
    have Science 1, Ancient Age'. names: [(line, level, name)], line None off the lines; age: 0 Ancient .. 7."""
    have = []
    for line, _level, _name in names:
        if line == 'Age':
            have.append('%s Age' % AGES[age] if age is not None else None)
        elif line is not None:
            level = counts.get(line.lower())
            have.append(None if level is None else '%s %d' % (line, level))
    have = [h for h in dict.fromkeys(have) if h]
    return ', '.join(name for _line, _level, name in names) + ('; you have ' + ', '.join(have) if have else '')


def _field(body, tag):
    """The stripped text of a record's first <tag>, or ''."""
    m = re.search(r'<%s>(.*?)</%s>' % (tag, tag), body, re.S | re.I)
    return m.group(1).strip() if m else ''


def key(name):
    """A name as lookups compare it: spaces folded, lower case."""
    return ' '.join(str(name).split()).lower()


def is_line(words):
    """Whether the words name one of the Library's four lines, or a level of one."""
    return bool(_LINE_WORD.match(key(words)))


class Techs:
    """lines: [[base names, level 1 first]]; alt: {base key: [8 shown names]}."""
    def __init__(self, lines=(), alt=None):
        self.lines = [list(chain) for chain in lines]
        self.alt = dict(alt or {})
        self._at = {}                               # name key -> (its chain, its place in the chain from 0)
        for chain in self.lines:
            for i, n in enumerate(chain):
                self._at[key(n)] = (chain, i)
        self._base = {}                             # shown name key -> {base keys whose name it is in some age}
        for base, names in self.alt.items():
            for n in names:
                self._base.setdefault(key(n), set()).add(base)

    def line_of(self, name):
        """-> (line name, its counter in the leader block or None, level from 1, the chain) or None."""
        at = self._at.get(key(name))
        if not at:
            return None
        chain, i = at
        label, counter = LINE_NAMES.get(key(chain[0]), (chain[0], None))
        return label, counter, i + 1, chain

    def shown(self, name, age):
        """The name the game shows for tech `name` in age `age` (0 Ancient .. 7 Information); else the name."""
        names = self.alt.get(key(name))
        if names and age is not None and 0 <= age < len(names) and names[age].strip():
            return names[age].strip()
        return name

    def level_name(self, words, counts, skip=()):
        """The base name of the level that a line's name means ('Commerce', 'Commerce 2', 'economics'): the level
        said, else the first one the player has not and whose name is not in `skip`. '' when there is no such level
        (left); None for words that name no line. counts: line -> levels researched."""
        said = _LINE_WORD.match(key(words))
        if not said:
            return None
        counter = LINE_WORDS[said.group(1)]
        chain = next((c for c in self.lines if LINE_NAMES.get(key(c[0]), ('', None))[1] == counter), [])
        if said.group(2):
            level = int(said.group(2))
            return chain[level - 1] if 1 <= level <= len(chain) else ''
        passed = {key(n) for n in skip}
        return next((n for n in chain[counts.get(counter) or 0:] if key(n) not in passed), '')

    def bases(self, shown_name):
        """The base names whose name in some age is shown_name ({} when none)."""
        return self._base.get(key(shown_name), set())

    def label(self, name, age):
        """'Thermodynamics (Science 1, Written Word)', 'The Art of War (Military 1)'; a tech outside the lines: its
        shown name, with the base name when they differ."""
        shown = self.shown(name, age)
        at = self.line_of(name)
        parts = []
        if at and at[0] != 'Age':
            parts.append('%s %d' % (at[0], at[2]))
        if key(shown) != key(name):
            parts.append(name)
        return '%s (%s)' % (shown, ', '.join(parts)) if parts else shown

    def next_text(self, name, age, have=None):
        """The refusal's tail for a tech already researched (label() named its line and level): the line's next
        level as the game shows it now. have: the line's researched-level count (the leader block's counter) when
        read, else the level after `name` is taken. '' when `name` is not on a line."""
        at = self.line_of(name)
        if not at:
            return ''
        label, _counter, level, chain = at
        nxt = have if isinstance(have, int) and level <= have <= len(chain) else level
        if label == 'Age':
            return ' (all ages reached)' if nxt >= len(chain) else ' (next: %s)' % chain[nxt]
        if nxt >= len(chain):
            return ' (you have %s %d: the line is complete)' % (label, nxt)
        return ' (you have %s %d; next: %s)' % (label, nxt, self.label(chain[nxt], age))


def parse(techrules_text, altnames_text):
    """The two files' text -> Techs."""
    library = {}                                    # name key -> (name, its PREQ0's key)
    for m in _TECH.finditer(techrules_text or ''):
        body = m.group(1)
        if _field(body, 'WHERE').lower() == 'library' and _field(body, 'NAME'):
            library[key(_field(body, 'NAME'))] = (_field(body, 'NAME'), key(_field(body, 'PREQ0')))
    children = {}                                   # name key -> [keys of the Library techs that need it]
    for k, (_n, p) in library.items():
        if p in library:
            children.setdefault(p, []).append(k)
    lines = []
    for k, (n, p) in library.items():
        if p in library:
            continue
        chain, cur, seen = [n], k, {k}
        while len(children.get(cur, ())) == 1 and children[cur][0] not in seen:   # a fork or a loop ends the line
            cur = children[cur][0]
            seen.add(cur)
            chain.append(library[cur][0])
        lines.append(chain)
    alt = {}
    for m in _EPOCH.finditer(altnames_text or ''):
        names = [' '.join(s.split()) for s in _STRING.findall(m.group(2))]
        if names:
            alt.setdefault(key(m.group(1)), names)
    return Techs(lines, alt)


def _read(rel, roots):
    """(the file found for rel, its text); '' when it is missing, unreadable or over XML_MAX."""
    p = flags._find(rel, roots)
    if not p:
        return None, ''
    try:
        if p.stat().st_size > XML_MAX:
            return p, ''
        return p, p.read_text(encoding='utf-8-sig', errors='replace')
    except OSError:
        return p, ''


_cache = {}


def cached(game_dir, plugin_stems=()):
    """parse() of the files the game reads (the plugins' folders first), kept while they are unchanged."""
    roots = flags.plugin_folders(game_dir, plugin_stems) + [Path(game_dir)]
    stamp = []
    for rel in (TECHRULES, ALTNAMES):
        p = flags._find(rel, roots)
        try:
            stamp.append((str(p), p.stat().st_mtime_ns) if p else None)
        except OSError:
            stamp.append(None)
    k = (str(game_dir), tuple(plugin_stems), tuple(stamp))
    if k not in _cache:
        _cache.clear()
        _cache[k] = parse(_read(TECHRULES, roots)[1], _read(ALTNAMES, roots)[1])
    return _cache[k]
