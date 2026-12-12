r"""What a unit, building, Wonder or technology is and does, from the game's own data files (the `info` tool).

So that the agent need not guess what a Wonder such as the Colosseum does, the answers come from the data the game
loads, read here from the files that win (the loaded plugins' folders, lowest in the load order first, else the game
folder, as flags.py finds setupwin.xml): Data\unitrules.xml (units, type 0x32 + i), Data\buildingrules.xml (buildings
and Wonders, type 0x19E + i), Data\techrules.xml (technologies, type 0x220 + i), Data\help.xml (the text the game's
tooltip shows) and Data\rules.xml (the constants in that text). Standard library only; nothing here touches the game.

What the data says, as the game uses it (RoN Engine Atlas, "XML files & the type index", "Costs and price
increases"; checked against prices the game charges in a match):
- COST is in tens (a Citizen's 2f is 20 food, a Woodcutter's Camp's 5f 50 food), letters f food, t timber, g wealth,
  k knowledge, m metal, o oil. A unit's SUPPORT (raw, not tens) is added for each one already owned (Citizen 20 + 17
  owned = 37); a building's SUPPORTVALUE0/1 likewise per building of that type (Woodcutter's Camp 50 + 20). Forts,
  military buildings, cities and Wonders rise on their own curves, and nations and techs discount: the price to pay now
  is the game's, which options and can show. Technology costs are in tens too (rules.xml TECH_COST_FACTOR 10), then
  the setup's Technology setting scales them (TypeData::get_cost reads GameInfo::tech_cost): Cheap x2/3, Normal x1,
  Expensive x5/4, Very Expensive x3/2, an age or a knowledge price x3/2 and x2 instead. The game charges Written
  Word's 12t/5g as 80t/33g (Cheap and Fast), 120t/50g (Normal) and 180t/75g (Very Expensive).
- TRIBE_MASK has one digit per nation, the last digit for the first nation of rules.xml's <TRIBES> (the Samurai's
  one 1 is the Japanese); GRAFT names the unit a nation's unique unit replaces; FROM and JUMP are the unit line's
  previous and next level.
- The help text's $NUMBERn are filled as BuildTypeOut::set_parse_data fills them (helpnumbers.py): a Wonder's
  $NUMBER0/$STRING0 are its wonder points (WONDER_VAL), the rest rules.xml constants. A help entry named <key>CTW is
  the Conquer the World text, <key>V the longer text of help level 3.

The "strong against" lines come from the game itself when one runs: Balance's damage table (0x00C06AFC, 493 x 493
shorts, attacker row by target column, a percent; Balance::return_modifier 0x00581CA0) already combines the built-in
counter rules with Data\balance.xml, mods included.
"""
import re
import struct
from pathlib import Path

import flags
import helpnumbers

UNITS, BUILDINGS, TECHS = 'Data\\unitrules.xml', 'Data\\buildingrules.xml', 'Data\\techrules.xml'
HELP, RULES = 'Data\\help.xml', 'Data\\rules.xml'
FILES = (UNITS, BUILDINGS, TECHS, HELP, RULES)
XML_MAX = 16 << 20
UNIT0, BUILD0, TECH0 = 0x32, 0x19E, 0x220
DAMAGE_TABLE, DAMAGE_SIDE = 0x00C06AFC, 0x1ED
RES = {'f': 'food', 't': 'timber', 'g': 'wealth', 'k': 'knowledge', 'm': 'metal', 'o': 'oil'}
RES_ORDER = 'ftgkmo'
COUNTER_NAMES = 8                            # names per counter line

_RECORD = {'unit': re.compile(r'<UNIT>(.*?)</UNIT>', re.S), 'building': re.compile(r'<BUILDING>(.*?)</BUILDING>', re.S),
           'tech': re.compile(r'<TECH>(.*?)</TECH>', re.S)}
_CHILD = re.compile(r'<([A-Za-z_0-9]+)>(.*?)</\1>|<([A-Za-z_0-9]+)\s*/>', re.S)
_COMMENT = re.compile(r'<!--.*?-->', re.S)
_ENTRY = re.compile(r'<ENTRY\s+name\s*=\s*"([^"]*)"\s*>(.*?)</ENTRY>', re.S)
_STRING = re.compile(r'<STRING>(.*?)</STRING>', re.S)
_RULE = re.compile(r'<([A-Za-z_0-9]+)((?:\s+[A-Za-z_0-9]+\s*=\s*(?:"[^"]*"|\'[^\']*\'))+)\s*/?>')
_ATTR = re.compile(r'([A-Za-z_0-9]+)\s*=\s*(?:"([^"]*)"|\'([^\']*)\')')
_NUM = re.compile(r'-?\d+(?:\.\d+)?')
_PLACE = re.compile(r'\$(NUMBER|STRING)(\d)')


def key(name):
    """A name as lookups compare it: spaces folded, lower case."""
    return ' '.join(str(name or '').split()).lower()


def _loose(name):
    """key() without a plural s and without spaces, for 'hoplite' to find 'Hoplites'."""
    k = re.sub(r'[^a-z0-9]', '', key(name))
    return k[:-1] if k.endswith('s') and len(k) > 3 else k


def fields(body):
    """A record's children -> {TAG: text} (the first of each tag; an empty element gives '')."""
    out = {}
    for m in _CHILD.finditer(_COMMENT.sub('', body)):
        tag = m.group(1) or m.group(3)
        if tag not in out:
            out[tag.upper()] = ' '.join((m.group(2) or '').split())
    return out


def cost_parts(text, scale=1):
    """'5f/3m' -> [(50, 'food'), (30, 'metal')] at scale 10; any other letter (or none) is food, as Type::load_cost
    reads it. 'none' or '' -> []."""
    out = []
    for part in re.split(r'[/,]', str(text or '')):
        m = re.match(r'\s*(-?\d+)\s*([a-z]?)', part.strip().lower())
        if m and part.strip().lower() not in ('none', ''):
            out.append((int(m.group(1)) * scale, RES.get(m.group(2), 'food')))
    return out


def cost_words(parts):
    """[(50, 'food'), (30, 'metal')] -> '50 food 30 metal'; no parts -> 'free'."""
    return ' '.join('%d %s' % (n, r) for n, r in parts) if parts else 'free'


PRICE_RES = ('food', 'timber', 'wealth', 'knowledge', 'metal', 'oil')     # the engine's order (orders.RES_NAMES)
NO_PRICE = 'in a match info gives your price now, from the engine'
# TypeData::get_cost by GameInfo::tech_cost (game+0x2F), the setup's Technology setting (Atlas data-files "costs")
TECH_SETTING = ('the setup\'s Technology setting scales it: Cheap x2/3, Expensive x5/4 (an age or a knowledge '
                'price x3/2), Very Expensive x3/2 (x2); science and nation discounts come off')


def price_line(price):
    """(cost, stock) from the engine (infoops.py _prices) -> '  Your price now: ...; you have ...; short ...'."""
    cost, stock = price
    need = [(int(c), PRICE_RES[i]) for i, c in enumerate(cost) if c]
    line = '  Your price now (the engine: what the game charges you): %s' % cost_words(need)
    if stock and need:
        have = [(int(stock[i]), PRICE_RES[i]) for i, c in enumerate(cost) if c]
        short = [(int(c) - int(stock[i]), PRICE_RES[i]) for i, c in enumerate(cost) if c and int(c) > int(stock[i])]
        line += '; you have %s; %s' % (cost_words(have), 'short %s' % cost_words(short) if short else 'you can pay it')
    return line + '.'


def help_text(raw):
    """A help.xml STRING -> lines: bullets split, {highlight} braces and #ICONn markers dropped, spaces folded."""
    s = _COMMENT.sub('', raw)
    s = re.sub(r'<TRANSLATION\s*/>', '', s)
    parts = re.split(r'<BULLET\s*/>', s)
    out = []
    for p in parts:
        p = re.sub(r'<[^>]+>', ' ', p)
        p = re.sub(r'#ICON\d+', '', p).replace('{', '').replace('}', '')
        p = ' '.join(p.split())
        if p:
            out.append(p)
    return out


def _number_text(v):
    """A help number as the text shows it: whole floats without '.0', '?' when unknown."""
    if v is None:
        return '?'
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v)


class Entry:
    """One record: kind ('unit', 'building', 'tech'), type index, fields."""
    def __init__(self, kind, typ, f):
        self.kind, self.type, self.f = kind, typ, f
        self.name = f.get('NAME', '')

    def __repr__(self):
        return 'Entry(%s, 0x%X, %r)' % (self.kind, self.type, self.name)

    def is_wonder(self):
        """CAT W with wonder points (the stock 17 at 0x20E..0x21E, and the scenario-only Courtyard Fountain)."""
        return self.kind == 'building' and self.f.get('CAT', '').upper() == 'W' and _int(self.f.get('WONDER_VAL')) > 0

    def disabled(self):
        """PREQ0 disable: kept out of the build menu (a scenario's building)."""
        return key(self.f.get('PREQ0')) == 'disable'


def _int(v, default=0):
    """The first number in a field's text as an int ('35rng' -> 35), else default."""
    m = _NUM.search(str(v or ''))
    try:
        return int(float(m.group(0))) if m else default
    except ValueError:
        return default


class Data:
    """The parsed files. texts: {relative path: file text}; sources: {relative path: the file read (for the
    reply's 'from' line)}."""
    def __init__(self, texts, sources=None):
        self.sources = dict(sources or {})
        self.entries = []
        for kind, rel, first in (('unit', UNITS, UNIT0), ('building', BUILDINGS, BUILD0), ('tech', TECHS, TECH0)):
            for i, m in enumerate(_RECORD[kind].finditer(texts.get(rel) or '')):
                self.entries.append(Entry(kind, first + i, fields(m.group(1))))
        self.by_type = {e.type: e for e in self.entries}
        self.help = {}                              # (SECTION, ENTRY name) -> [raw STRING]
        help_xml = texts.get(HELP) or ''
        for sec in ('UNITS', 'BUILDINGS', 'LIBRARY'):
            m = re.search(r'<%s>(.*)</%s>' % (sec, sec), help_xml, re.S)
            if m:
                for e in _ENTRY.finditer(m.group(1)):
                    self.help[(sec, e.group(1).upper())] = _STRING.findall(e.group(2))
        rules_xml = _COMMENT.sub('', texts.get(RULES) or '')
        self.rules = {}                             # rules.xml: TAG -> {attribute: value}, the first of each tag
        for m in _RULE.finditer(rules_xml):
            self.rules.setdefault(m.group(1).upper(), {a: b or c for a, b, c in _ATTR.findall(m.group(2))})
        tribes_block = re.search(r'<TRIBES>(.*?)</TRIBES>', rules_xml, re.S)
        self.tribes = [' '.join(k.split())
                       for k in re.findall(r'<KEY>(.*?)</KEY>', tribes_block.group(1), re.S)] if tribes_block else []

    # -- lookup -------------------------------------------------------------------------------------------------------
    def find(self, name, techs=None):
        """Entries for a typed name, best first: exact name, then the name a tech shows in some age (techs: a
        techlines.Techs), then the same without plural s or spaces, then names that start with it, then contain it.
        One per name (a nation's copy of a generic unit, same name, is left out)."""
        k, loose = key(name), _loose(name)
        if not k:
            return []
        bases = set(techs.bases(name)) if techs is not None else set()
        tiers = ([e for e in self.entries if key(e.name) == k],
                 [e for e in self.entries if e.kind == 'tech' and key(e.name) in bases],
                 [e for e in self.entries if _loose(e.name) == loose],
                 [e for e in self.entries if key(e.name).startswith(k)],
                 [e for e in self.entries if k in key(e.name)])
        for tier in tiers:
            if tier:
                return self._one_per_name(tier)
        return []

    def _one_per_name(self, entries):
        """The entries with one per (kind, name), in order; of a unit name with a nation's copy, the generic one."""
        out, seen = [], {}
        for e in entries:
            n = (e.kind, key(e.name))
            if n in seen:
                prev = out[seen[n]]
                if e.kind == 'unit' and self._generic(e) and not self._generic(prev):
                    out[seen[n]] = e
                continue
            seen[n] = len(out)
            out.append(e)
        return out

    @staticmethod
    def _generic(e):
        """True for a generic record: GRAFT none (a nation's unique unit names in GRAFT the unit it replaces)."""
        return key(e.f.get('GRAFT', 'none')) in ('none', '')

    def wonders(self):
        """The Wonders a player can build (not the disabled ones)."""
        return [e for e in self.entries if e.is_wonder() and not e.disabled()]

    # -- rules.xml and the help's numbers ---------------------------------------------------------------------------
    def rule(self, spec):
        """A helpnumbers value -> a number, a text ('20/50/100' for every level) or None when the key is missing."""
        if spec.endswith('*2'):
            v = self.rule(spec[:-2])
            return v * 2 if isinstance(v, (int, float)) else None
        m = re.match(r'([A-Za-z_0-9]+)(?:\[(\d+)\]|@level)?$', spec)
        if not m:
            return None
        attrs = self.rules.get(m.group(1).upper())
        if attrs is None:
            return None
        if spec.endswith('@level'):
            vals = [attrs[k] for k in sorted((k for k in attrs if re.match(r'entry\d+$', k, re.I)),
                                             key=lambda k: int(k[5:]))]
            nums = [_NUM.search(v) for v in vals]
            return '/'.join(n.group(0) for n in nums if n) if nums else None
        attr = 'entry%s' % m.group(2) if m.group(2) is not None else 'value'
        val = next((v for k, v in attrs.items() if k.lower() == attr), None)
        n = _NUM.search(val or '')
        if not n:
            return None
        f = float(n.group(0))
        return int(f) if f.is_integer() else f

    def help_numbers(self, e):
        """({n: value}, {n: text}) for e's $NUMBERn and $STRINGn."""
        numbers, strings = {}, {}
        rows = helpnumbers.SPECIAL.get(e.type, ())
        if e.is_wonder():
            pts = _int(e.f.get('WONDER_VAL'))
            numbers[0], strings[0] = pts, str(pts)
            rows = helpnumbers.WONDERS.get(e.type, ())
        for slot, spec in rows:
            if spec.startswith('='):
                numbers[slot] = numbers.get(int(spec[1:]))
            elif spec.startswith('STRING'):
                m = re.match(r'STRING(\d)=seconds\((\d)\)', spec)
                if m:
                    strings[int(m.group(1))] = ('seconds', int(m.group(2)))
            else:
                numbers[slot] = self.rule(spec)
        for n, v in list(strings.items()):
            if isinstance(v, tuple):
                frames = numbers.get(v[1])
                strings[n] = _seconds(frames) if isinstance(frames, int) else None
        return numbers, strings

    def help_lines(self, e, techs=None):
        """The tooltip text the game shows for e (with numbers), and the Conquer the World and longer texts when
        help.xml has them: [(label or None, [lines])]."""
        if e.kind == 'tech':
            return self._tech_help(e, techs)
        sec = 'UNITS' if e.kind == 'unit' else 'BUILDINGS'
        graph = (e.f.get('GRAPH') or '').upper()
        numbers, strings = self.help_numbers(e) if e.kind == 'building' else ({}, {})
        out = []
        for suffix, label in (('', None), ('V', 'more'), ('CTW', 'in Conquer the World')):
            raws = self.help.get((sec, graph + suffix))
            if raws:
                lines = _filled([ln for raw in raws[:1] for ln in help_text(raw)], numbers, strings)
                if any(spec.endswith('@level') for _slot, spec in helpnumbers.SPECIAL.get(e.type, ())):
                    lines.append('(a/b/c: one number for each level of the line; yours is the level you have)')
                out.append((label, lines))
        return out

    def _tech_help(self, e, techs=None):
        """An age: help.xml's LIBRARY AGE<n>; a Library line's tech: its line's text (LIBRARY TECHCATS)."""
        out = []
        raws = self.help.get(('LIBRARY', 'AGE%d' % (e.type - TECH0 + 1)))
        if raws and key(e.name).endswith(' age'):
            out.append((None, _filled([ln for raw in raws[:1] for ln in help_text(raw)], {}, {})))
        at = techs.line_of(e.name) if techs is not None else None
        if at and at[0] != 'Age':
            for suffix, label in (('', None), ('V', 'more')):
                raws = self.help.get(('LIBRARY', at[0].upper() + suffix))
                if raws:
                    out.append(('%s line%s' % (at[0], ', ' + label if label else ''),
                                _filled([ln for raw in raws[:1] for ln in help_text(raw)], {}, {})))
        return out

    # -- the reply ----------------------------------------------------------------------------------------------------
    def describe(self, e, damage=None, techs=None, age=None, price=None):
        """The lines `info` gives for one entry. damage: a Damage over the running game's table, or None. price:
        (cost, stock) from the engine in a match (infoops.py _prices): then the first cost line is your price now and
        the data's cost follows as the base it grows from."""
        f = e.f
        out = []
        needs = [p for p in (f.get('PREQ0'), f.get('PREQ1'), f.get('PREQ2')) if p and key(p) not in ('none', '')]
        if e.kind == 'unit':
            where = f.get('WHERE') or '?'
            out.append('%s: unit, %s%s; trained at %s%s.' % (
                e.name, f.get('CAT') or '?', ', %s' % f['DOMAIN'] if f.get('DOMAIN') not in (None, '', 'Land') else '',
                where, '; needs %s' % ', '.join(needs) if needs else ''))
            support = cost_parts(re.sub(r'(?i)support', '', f.get('SUPPORT', '')))
            if price:
                out.append(price_line(price))
            out.append('  %s %s%s%s.' % (
                'Base cost in the data' if price else 'Cost', cost_words(cost_parts(f.get('COST'), 10)),
                ', +%s for each one you have' % ' +'.join('%d %s' % p for p in support) if support else '',
                '' if price else ' (%s)' % NO_PRICE))
            rng = f.get('RANGE', '0-0rng').replace('rng', '')
            out.append('  Hits %s, attack %s, armor %s, range %s, speed %s, line of sight %s, population %s.' % (
                f.get('HITS', '?'), f.get('ATTACK', '?'), f.get('ARMOR', '?'),
                'melee' if rng in ('0-0', '0') else rng + ' tiles', f.get('MOVES', '?'), f.get('LOS', '?'),
                f.get('POP', '?')))
            line = self.unit_line(e)
            if len(line) > 1:
                out.append('  Line: %s.' % ' > '.join('[%s]' % n if key(n) == key(e.name) else n for n in line))
        elif e.kind == 'building':
            wonder = e.is_wonder()
            out.append('%s: %s%s%s.' % (
                e.name, 'Wonder (%d wonder point%s)' % (_int(f.get('WONDER_VAL')),
                                                       '' if _int(f.get('WONDER_VAL')) == 1 else 's')
                if wonder else 'building',
                '; needs %s' % ', '.join(needs) if needs else '',
                '; at most one per city' if 'j' in f.get('BUILD_FLAGS', '') else ''))
            ramp = [(_int(f.get('SUPPORTVALUE%d' % i)), f.get('SUPPORT%d' % i)) for i in (0, 1)]
            ramp = [(v, r) for v, r in ramp if v and r and key(r) != 'none']
            if price:
                out.append(price_line(price))
            out.append('  %s %s%s%s.' % (
                'Base cost in the data' if price else 'Cost', cost_words(cost_parts(f.get('COST'), 10)),
                ', +%s for each one you have' % ' +'.join('%d %s' % p for p in ramp) if ramp and not wonder else
                ', more for each Wonder you have' if wonder else '', '' if price else ' (%s)' % NO_PRICE))
            stats = ['hits %s' % f.get('HITS', '?')]
            if _int(f.get('ATTACK')):
                stats.append('attack %s, range %s' % (f['ATTACK'], f.get('RANGE', '?').replace('rng', '')))
            if _int(f.get('GARRISON_MAX')):
                stats.append('garrison %s' % f['GARRISON_MAX'])
            stats.append('line of sight %s' % f.get('LOS', '?'))
            out.append('  %s.' % ', '.join(stats).capitalize())
        else:
            shown = techs.label(e.name, age) if techs is not None else e.name
            out.append('%s: technology at the %s%s.' % (shown, f.get('WHERE') or '?',
                                                         '; needs %s' % ', '.join(needs) if needs else ''))
            if price:
                out.append(price_line(price))
            out.append('  %s %s (the data\'s %s in tens; %s%s).' % (
                'Base cost at Normal technology costs' if price else 'Cost at Normal technology costs',
                cost_words(cost_parts(f.get('COST'), 10)), f.get('COST') or '?', TECH_SETTING,
                '' if price else '; %s' % NO_PRICE))
        nations = self.nations(e)
        if nations:
            graft = f.get('GRAFT')
            out.append('  %s%s.' % (nations, ' (replaces %s)' % graft if graft and key(graft) != 'none' else ''))
        for label, lines in self.help_lines(e, techs):
            head = '  The game says%s:' % (' (%s)' % label if label else '')
            out.append(head)
            out += ['    - %s' % ln for ln in lines]
        if e.kind == 'unit':
            if damage is not None:
                out += damage.lines(e, self)
            else:
                out.append(
                    '  (what it is strong or weak against: start a game; the counters come from the game itself)')
        return out

    def unit_line(self, e):
        """The unit's line as names: FROM back to the first level, JUMP on to the last."""
        names = {key(x.name): x for x in self._one_per_name([x for x in self.entries if x.kind == 'unit'])}
        names.update({key(e.name): e})
        back, cur, seen = [], e, {key(e.name)}
        while True:
            prev = names.get(key(cur.f.get('FROM', '')))
            if prev is None or key(prev.name) in seen:
                break
            back.append(prev.name)
            seen.add(key(prev.name))
            cur = prev
        fwd, cur = [], e
        while True:
            nxt = names.get(key(cur.f.get('JUMP', '')))
            if nxt is None or key(nxt.name) in seen:
                break
            fwd.append(nxt.name)
            seen.add(key(nxt.name))
            cur = nxt
        return list(reversed(back)) + [e.name] + fwd

    def nations(self, e):
        """'Only for Japanese', or 'Every nation but Greeks, Koreans (they have their own)' when TRIBE_MASK leaves
        some out (its last digit is the first nation of rules.xml's <TRIBES>); '' for every nation."""
        mask = re.sub(r'[^01]', '', e.f.get('TRIBE_MASK', ''))
        if not mask or '0' not in mask:
            return ''
        n = len(mask)
        name = lambda i: (self.tribes[n - 1 - i] if n - 1 - i < len(self.tribes)  # noqa: E731
                          else 'nation %d' % (n - 1 - i)).capitalize()
        yes = sorted(name(i) for i, c in enumerate(mask) if c == '1')
        no = sorted(name(i) for i, c in enumerate(mask) if c == '0')
        if not yes:
            return 'No nation has it'
        if len(yes) <= len(no):
            return 'Only for %s' % ', '.join(yes)
        return 'Every nation but %s (they have their own)' % ', '.join(no)

    def wonder_lines(self):
        """`info wonders`: every Wonder, its age, points, cost and the game's text, one block each."""
        out = []
        for e in self.wonders():
            needs = [p for p in (e.f.get('PREQ0'), e.f.get('PREQ1')) if p and key(p) not in ('none', '')]
            texts = self.help_lines(e)
            body = [ln for ln in (texts[0][1] if texts else []) if not ln.lower().startswith('wonder of the world')]
            pts = _int(e.f.get('WONDER_VAL'))
            out.append('%s (%s, %d point%s, %s): %s' % (e.name, ', '.join(needs) or 'any age', pts,
                                                       '' if pts == 1 else 's',
                                                       cost_words(cost_parts(e.f.get('COST'), 10)), ' '.join(body)))
        return out


def fill(line, numbers, strings):
    """line with each $NUMBERn / $STRINGn replaced by its value ('?' when unknown)."""
    def one(m):
        n = int(m.group(2))
        v = numbers.get(n) if m.group(1) == 'NUMBER' else strings.get(n)
        return _number_text(v)
    return _PLACE.sub(one, line)


def _filled(lines, numbers, strings):
    """fill() each line; a note after them when a number was not known ('?')."""
    missing = any(_PLACE.search(ln) and _number_text(
        (numbers if m.group(1) == 'NUMBER' else strings).get(int(m.group(2)))) == '?'
        for ln in lines for m in _PLACE.finditer(ln))
    out = [fill(ln, numbers, strings) for ln in lines]
    if missing:
        out.append('(? : a number the game fills in from your level during play)')
    return out


def _seconds(frames):
    """The Terra Cotta Army's $STRING3: frames as seconds, 15 a second (7 left over reads as a half)."""
    q, r = divmod(int(frames), 15)
    if r == 0:
        return str(q)
    if r == 7:
        return '%s1/2' % ('%d ' % q if q else '')
    return '%d %d/15' % (q, r)


class Damage:
    """The running game's damage table: get(attacker, target) -> percent."""
    def __init__(self, raw, side=DAMAGE_SIDE):
        self.side = side
        self.v = struct.unpack('<%dh' % (side * side), raw[:side * side * 2])

    def get(self, a, t):
        """The percent attacker type a deals to target type t; 100 for a type outside the table."""
        if not (0 <= a < self.side and 0 <= t < self.side):
            return 100
        return self.v[a * self.side + t]

    def lines(self, e, data):
        """'Deals more damage to', 'less to', 'takes more from': units by name (generic ones), buildings folded."""
        units = [x for x in data.entries if x.kind == 'unit' and data._generic(x)]
        units = data._one_per_name(units)
        builds = [x for x in data.entries if x.kind == 'building']
        out = []
        for label, pick, cmp in (('Deals more damage to', lambda x: self.get(e.type, x.type), lambda v: v > 100),
                                 ('Deals less damage to', lambda x: self.get(e.type, x.type), lambda v: v < 100),
                                 ('Takes more damage from', lambda x: self.get(x.type, e.type), lambda v: v > 100)):
            text = _groups([(x.name, pick(x)) for x in units if x.type != e.type and cmp(pick(x))],
                           [(x.name, pick(x)) for x in builds if cmp(pick(x))], label != 'Deals less damage to')
            if text:
                out.append('  %s: %s.' % (label, text))
        if not out:
            out.append('  No damage bonus or malus against anything (the game\'s damage table).')
        out.append('  (damage multipliers from the running game: x1.5 = half again as much)')
        return out


def _groups(units, buildings, high_first):
    """[(name, percent)] -> 'x2 Archers, Slingers; x1.5 ...' (unit names capped), buildings folded when many."""
    units_by_percent = {}
    for n, v in units:
        units_by_percent.setdefault(v, []).append(n)
    parts = []
    for v in sorted(units_by_percent, reverse=high_first):
        names = units_by_percent[v]
        shown = ', '.join(names[:COUNTER_NAMES]) + (' and %d more' % (len(names) - COUNTER_NAMES)
                                                    if len(names) > COUNTER_NAMES else '')
        parts.append('x%s %s' % (_mult(v), shown))
    buildings_by_percent = {}
    for n, v in buildings:
        buildings_by_percent.setdefault(v, []).append(n)
    for v in sorted(buildings_by_percent, reverse=high_first):
        names = buildings_by_percent[v]
        parts.append('x%s %s' % (_mult(v), 'buildings (%d kinds)' % len(names) if len(names) > 6 else ', '.join(names)))
    return '; '.join(parts)


def _mult(pct):
    """A percent as a multiplier: 150 -> '1.5', 200 -> '2', 25 -> '0.25'."""
    s = '%.2f' % (pct / 100.0)
    return s.rstrip('0').rstrip('.')


# -- files ----------------------------------------------------------------------------------------------------------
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
    """Data of the files the game reads (the plugins' folders first), kept while they are unchanged."""
    roots = flags.plugin_folders(game_dir, plugin_stems) + [Path(game_dir)]
    stamp = []
    for rel in FILES:
        p = flags._find(rel, roots)
        try:
            stamp.append((str(p), p.stat().st_mtime_ns) if p else None)
        except OSError:
            stamp.append(None)
    k = (str(game_dir), tuple(plugin_stems), tuple(stamp))
    if k not in _cache:
        _cache.clear()
        texts, sources = {}, {}
        for rel in FILES:
            p, text = _read(rel, roots)
            texts[rel], sources[rel] = text, p
        _cache[k] = Data(texts, sources)
    return _cache[k]


def source_line(data):
    """'(from the data files of RON Revived, else the game's)' or "(from the game's data files)"."""
    plugs = sorted({p.parent.parent.name for p in data.sources.values()
                    if p and 'plugins' in (x.lower() for x in p.parts)})
    return '(from %s)' % ("the data files of %s, else the game's" % ', '.join(plugs) if plugs
                          else "the game's data files")
