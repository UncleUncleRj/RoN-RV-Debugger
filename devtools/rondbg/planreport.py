"""planreport.py: the text the agent is told: the report at each sync time and the full report.

Pure: no daemon, no game, no threads, no clock; every time is the view's game time. One Reporter serves one
match: note() once for each view, then text() or full() on that view if it is wanted. What it has told it does
not tell again: an event goes out in one text(), an order or a rule when its state changes (a full report counts
for what it lists). A line of the roster that stands word for word as the last text() wrote it is only named
("as before: Washington, army"); after a full report each is written again, for a new player may have only that one.
Behaviour: docs/standing-orders.md, "The report" and "Resynchronizing".

A report is cut to its limit in whole pieces (an id, an order, a rule), and says how many it left out. The first
two lines, the remarks and the failed orders stay; failed orders that alone are too long lose the ends of their
reasons first.
"""
import json
import math
import re
from dataclasses import replace

import planpause
import planpick
import planrace
import roster
from board import gametime
from ordertables import RES_NAMES
from planclaims import OPEN
from planwords import ids_of
from playcheck import PRODUCTION, is_merchant

LIMIT = 1500                # characters of a report
FULL_LIMIT = 6000           # and of a full one
REASONS = (60, 30, 0)       # a failed order's reason is cut to these, in turn, when nothing else is left to cut
WHY_CAP = 200               # the cause of an early report is cut to this: its line is never cut to fit
SETTING = 60                # a rule's setting longer than this is not written out
SHOWN_IDS = 20              # of a group of standing units in a report; the roster and a full report give all
LINES = ('science', 'commerce', 'civic', 'military')     # the levels its state line gives, in this order
DOCKS = {0x1B0: 'Dock', 0x1B1: 'Anchorage', 0x1B2: 'Shipyard'}     # by TypeData index or shown name


class _Piece:
    """What the limit keeps or cuts whole. rank: the lowest is cut first, None is cut only when nothing else is
    left (a failed order, a remark). quiet: it only counts or names what was told before."""

    def __init__(self, text, rank, why='', tie=', ', failed=False, quiet=False):
        self.text, self.rank, self.why, self.tie = text, rank, why, tie
        self.failed, self.quiet = failed, quiet
        self.cap, self.gone = None, False

    def __str__(self):
        why = self.why if self.cap is None else _shorten(self.why, self.cap)
        return self.text + (self.tie + why if why else '')


def _shorten(why, cap):
    """why cut to at most cap characters at a word's end."""
    if len(why) <= cap:
        return why
    cut = why[:cap + 1].rpartition(' ')[0].rstrip()
    return cut + '...' if cut else ''


def quiet_words(seconds):
    """What the first line says of a report that was put off for quiet answers; '' for seconds 0."""
    return ', quiet: every %d s until something happens or you give orders' % seconds if seconds else ''


def _line(prefix, pieces, joiner=' | '):
    """A line is (prefix, joiner, groups); a group (head, joiner, pieces), its head written while a piece stays."""
    return prefix, joiner, [('', joiner, pieces)]


def _render(head, lines, limit):
    """The head and the lines, cut until they fit."""
    every = [p for _, _, groups in lines for _, _, pieces in groups for p in pieces]

    def build():
        out = list(head)
        for prefix, joiner, groups in lines:
            parts = []
            for title, sep, pieces in groups:
                kept = [str(p) for p in pieces if not p.gone]
                if kept:
                    parts.append(title + sep.join(kept))
            if parts:
                out.append(prefix + joiner.join(parts))
        left = [p for p in every if p.gone]
        if left:
            failed = sum(p.failed for p in left)
            out.append('(%d more left out%s)' % (len(left), ', %d of them failed orders' % failed if failed else ''))
        return '\n'.join(out)

    kept = [p for p in every if p.rank is None]
    spare = sorted((p for p in reversed(every) if p.rank is not None), key=lambda p: p.rank)     # later ones first
    text = build()
    for p in spare:
        if len(text) <= limit:
            return text
        p.gone = True
        text = build()
    for cap in REASONS:
        if len(text) <= limit:
            return text
        for p in kept:
            p.cap = cap
        text = build()
    for p in reversed(kept):
        if len(text) <= limit:
            break
        p.gone = True
        text = build()
    return text


def _by_type(things):
    """{type: [thing]} in the order the types first appear."""
    out = {}
    for t in things:
        out.setdefault(t['type'], []).append(t)
    return out


def _is_one(b, table):
    return b.get('type_index') in table or b.get('type') in table.values()


def _content(book, name):
    """Whether the rule is on and has all it was told to get."""
    said = book.said.get(name) if name in book.rules_on else None
    return said is not None and not said.word and not said.stuck


def _state_line(view):
    res = []
    for r in RES_NAMES:
        have, rate = view.treasury.get(r, 0), view.per_min.get(r)
        if r in ('food', 'timber') or have or rate:
            res.append('%s %d%s' % (r, math.floor(have), '' if rate is None else ' (%+d)' % round(rate)))
    cities = len(view.cities)
    levels = ', '.join('%s %d' % (line.capitalize(), view.techs[line]) for line in LINES if line in view.techs)
    return '%s %s Age | %s%s | pop %d/%d, %d idle | %d %s | army %d' % (
        gametime(view.t), view.age, levels and levels + ' | ', ' '.join(res), view.pop, view.pop_cap,
        sum(bool(u.get('idle')) and roster.is_citizen(u) and not roster.ready(u) for u in view.units), cities,
        'city' if cities == 1 else 'cities', sum(bool(u.get('military')) for u in view.units))


def _claims(book, rank):
    return [_Piece('%s for %s' % (', '.join('%d %s' % (math.ceil(cost[r]), r) for r in RES_NAMES if cost.get(r)), who),
                   rank) for who, cost in book.claims]


def _goal_line(book):
    """What the engine collects for orders that lack only resources, and how."""
    return _line('goal: ', [_Piece(text, 5) for text in book.goals.pieces()])


def _order_key(o):
    """What makes an order news: its state, and why it stands there; a waiting order's amounts apart, though not
    which object it names (#2001)."""
    if o.state == 'waiting':
        return o.state, re.sub(r'(?<![#\d])\d+', '#', o.why)
    return o.state, o.why if o.state == 'under way' else ''


def _order_piece(o, rank):
    failed = o.state == 'failed'
    return _Piece('%d %s: %s' % (o.number, o.state, o.text), None if failed else rank,
                  '' if o.state == 'done' and o.why not in planpick.ALREADY else o.why, failed=failed)


def _rule_key(said):
    return (said.word, said.stuck) if said else ('', '')


def _setting(key, value):
    text = value if isinstance(value, str) else json.dumps(value)
    return '%s %s' % (key, text if len(text) <= SETTING else '...')


def _roster_lines(view, ids, work, rest, most=None):
    """The roster's lines (roster.parts). work: the rank of what tells of units at work, rest: of the others; the
    first are cut first."""
    return [('', ' | ', [(head, ' | ', [_Piece(text, rest if idle or not head else work, quiet=not idle)
                                        for text, idle in pieces])])
            for head, pieces in roster.parts(view, ids, most)]


def _roster_name(line):
    """What `as before` calls a roster line: its city, or Citizens, idle Citizens (and so on), army, others."""
    head = line[2][0][0].removesuffix(': ')
    return re.sub(r'^(army|others|idle \w+) \d+$', r'\1', head) or 'Citizens'


def _building_ids(buildings, rank):
    """One group for each type: 'Farm #2011 #2012 (unfinished)'."""
    return [(name + ' ', ' ', [_Piece('#%d%s' % (b['id'], ' (unfinished)' if b.get('built') is False else ''), rank)
                               for b in them])
            for name, them in _by_type(buildings).items()]


class Reporter:
    def __init__(self):
        self._since = None          # game time the last report ended at
        self._events = []           # (heading, name, id) not yet told
        self._orders = {}           # number -> the key it was last told with
        self._rules = {}            # name -> the same
        self._wants = {}            # rule -> the wants of its last answer
        self._going = set()         # numbers of the orders under way
        self._sent_off = set()      # units given work since the view noted last was read
        self._helped = set()        # and the ids of the sites Citizens were sent to
        self._remarks = []          # lines about the reading itself and about what was undone, not yet told
        self._roster = {}           # name -> the roster line as the reports since the last full one left it
        self.race = planrace.Race()     # its overtaken() is a wake

    def note(self, view, book):
        """Gather what is new in this view. Orders and rules need no gathering: the book keeps every order and each
        rule's last word, which text() holds against what it has told."""
        if self._since is None:
            self._since = view.t
        self.race.note(view, book.paused_sites)
        self._note_sent(book, view.me)
        for line in book.take_notes():
            self.remark(line)
        me = view.me - 1
        for e in view.events:
            if e.get('who') != me:
                continue
            kind = e.get('kind')
            head = {'finished': 'built', 'trained': 'trained', 'died': 'lost', 'swapped': 'lost'}.get(kind)
            if kind == 'tech' and e.get('b') == 1:
                head = 'researched'
            if head:
                self._events.append((head, e.get('name') or '?', e.get('id')))

    def _note_sent(self, book, me):
        """Whom the rules and the list gave work on this view, which shows them as they were before. A rule that did
        not run keeps its last answer, the same list of wants."""
        fresh = [said.wants for name, said in book.said.items() if said.wants is not self._wants.get(name)]
        started = [o for o in book.orders if o.state == 'under way' and o.number not in self._going]
        self._sent_off = {i for wants in fresh for want in wants for i in ids_of(want.args) or ()}.union(
            book.goals.sent, *(o.named for o in started))
        self._helped = {planpause.joins(args, me) for args in [
            *(want.args for wants in fresh for want in wants), *(o.args for o in started)]} - {None} | book.goals.helped
        self._wants = {name: said.wants for name, said in book.said.items()}
        self._going = {o.number for o in book.orders if o.state == 'under way'}

    def _as_sent(self, view):
        """The view with the Citizens and Merchants just given work on their way: they are not idle ones to find work
        for."""
        return replace(view, units=[
            dict(u, idle=False, job='move') if u['id'] in self._sent_off and u.get('idle') and
            (roster.is_citizen(u) or is_merchant(u)) else u for u in view.units])

    def remark(self, line):
        """A line for the next report, text() or full(): events were lost, or the game was read incompletely."""
        if line not in self._remarks:
            self._remarks.append(line)

    def _remark_lines(self):
        lines = [_line('', [_Piece(line, None)]) for line in self._remarks]
        self._remarks = []
        return lines

    def _race_lines(self, view, book):
        return [_line('', [_Piece(line, None)]) for line in self.race.line(view, book.paused_sites).splitlines()]

    def _unfinished_line(self, view, book):
        """The sites nobody builds, in every report until they go on or are gone."""
        return _line('unfinished: ', [_Piece(text, 2, quiet=True) for text in planpause.unfinished(
            view, book.paused_sites, self._helped)])

    def _roster_changes(self, view):
        """The roster's lines, those the agent has already read named in one. Also {name: (the line, the pieces that
        tell it)}: what the limit cuts of them was not told (_roster_told)."""
        lines, same, told = [], [], {}
        before = _Piece('', None, quiet=True)
        for line in _roster_lines(view, False, -1, 0, SHOWN_IDS):
            name, (head, sep, pieces) = _roster_name(line), line[2][0]
            whole = head + sep.join(map(str, pieces))
            if self._roster.get(name) == whole:
                same.append(name)
                pieces = [before]
            else:
                lines.append(line)
            told[name] = whole, pieces
        before.text = ', '.join(same)
        return lines + ([_line('as before: ', [before])] if same else []), told

    def _roster_told(self, told):
        self._roster = {name: whole for name, (whole, pieces) in told.items() if not any(p.gone for p in pieces)}

    def text(self, number, view, book, why='', quiet=0):
        """The report from where the last one ended to this view. why: the cause of an early one; quiet: the game seconds
        since the last one when it was put off (plansync.Desk.quiet)."""
        since = view.t if self._since is None else self._since
        view = self._as_sent(view)
        if len(why) > WHY_CAP:
            why = _shorten(why, WHY_CAP) or why[:WHY_CAP] + '...'      # one word longer than the cap
        head = ['REPORT %d, %s to %s%s' % (number, gametime(since), gametime(view.t),
                                           ', early: %s' % why if why else quiet_words(quiet)),
                _state_line(view)]
        roster_lines, told = self._roster_changes(view)
        lines = self._remark_lines() + self._race_lines(view, book) + [
                                        _line('kept back: ', _claims(book, 5)), _goal_line(book),
                                        self._order_changes(book),
                                        self._rule_changes(book), self._event_line(), self._unfinished_line(view, book),
                                        *roster_lines, self._unqueued_line(view, book)]
        news = any(not p.quiet for _, _, groups in lines for _, _, pieces in groups for p in pieces)
        self._since, self._events = view.t, []
        out = _render(head, lines, LIMIT)
        self._roster_told(told)
        return out if news else out + '\nnothing new'

    def _order_changes(self, book):
        news = [o for o in book.orders if self._orders.get(o.number) != _order_key(o)]
        pieces = [_order_piece(o, 4) for o in news]
        still = sum(o.state in OPEN and o not in news for o in book.orders)
        if still:
            pieces.append(_Piece('%d more open' % still if news else '%d open' % still, 6, quiet=True))
        self._orders = {o.number: _order_key(o) for o in book.orders}
        return _line('orders: ', pieces)

    def _rule_changes(self, book):
        pieces, stuck_still, silent, told = [], [], 0, {}
        for name in book.rules_on:
            if name == 'budget':        # holds money back; it never runs
                continue
            said = book.said.get(name)
            told[name] = word, stuck = _rule_key(said)
            before = self._rules.get(name, ('', ''))
            if stuck and stuck != before[1]:
                pieces.append(_Piece('%s stuck: %s' % (name, stuck), 5))
            elif stuck:
                stuck_still.append(name)
            elif word and told[name] != before:
                pieces.append(_Piece('%s %s' % (name, word), 3))
            else:
                silent += 1
        if stuck_still:
            pieces.append(_Piece('still stuck: %s' % ', '.join(stuck_still), 5, quiet=True))
        if silent:
            pieces.append(_Piece(('%d more running' if pieces else '%d running') % silent, 6, quiet=True))
        self._rules = told
        return _line('rules: ', pieces)

    def _event_line(self):
        groups = []
        for head, rank in (('built', 1), ('trained', 1), ('researched', 1), ('lost', 2)):
            events = [e for e in self._events if e[0] == head]
            if head == 'trained':
                counts = {}
                for _, name, _ in events:
                    counts[name] = counts.get(name, 0) + 1
                texts = ['%d %s' % (n, roster.plural(name, n)) for name, n in counts.items()]
            elif head == 'researched':
                texts = [name for _, name, _ in events]
            else:
                texts = ['%s #%d' % (name, i) for _, name, i in events]
            groups.append((head + ': ', ', ', [_Piece(t, rank) for t in texts]))
        return '', ' | ', groups

    @staticmethod
    def _unqueued_line(view, book):
        """The buildings for the army or the sea with an empty queue; with the `army` rule at its number those for
        the land stand empty as they should."""
        tables = [DOCKS] if _content(book, 'army') else [PRODUCTION, DOCKS]
        return _line('nothing queued: ', [_Piece('%s #%d' % (b['type'], b['id']), 0) for b in view.buildings
                                          if any(_is_one(b, table) for table in tables) and
                                          b.get('built') is not False and b.get('queued') == 0], ', ')

    def full(self, number, view, book, changed):
        """Everything as it stands, after a handshake or a resync. changed: what the resync's check found. The events
        stay for the next report."""
        view = self._as_sent(view)
        head = ['FULL REPORT %d, %s' % (number, gametime(view.t)), _state_line(view)]
        found = []
        for line in changed:
            what, _, why = line.partition(' failed: ')
            found.append(_Piece(what + ' failed', None, why, ': ', failed=True) if why else _Piece(line, 6))
        named = {int(n) for line in changed for n in re.findall(r'^order (\d+) ', line)}
        orders = [o for o in book.orders if o.number not in named and
                  (o.state in OPEN or self._orders.get(o.number) != _order_key(o))]
        rules = []
        for name, settings in book.rules_on.items():
            said = book.said.get(name)
            word, stuck = _rule_key(said)
            text = name
            if settings:
                text += ' (%s)' % ', '.join(_setting(k, v) for k, v in settings.items())
            rules.append(_Piece(text, 3, 'stuck: %s' % stuck if stuck else word, ': '))
        self._orders = {o.number: _order_key(o) for o in book.orders}
        self._rules = {name: _rule_key(book.said.get(name)) for name in book.rules_on}
        self._roster = {}
        lines = self._remark_lines() + self._race_lines(view, book) + [
                 _line('changed: ', found),
                 _line('kept back: ', _claims(book, 5)), _goal_line(book),
                 _line('rules: ', rules or [_Piece('none', 6)]),
                 _line('orders: ', [_order_piece(o, 4) for o in orders] or [_Piece('none', 6)]),
                 _line('cities: ', [_Piece('%s (%s, %s)' % (c['name'], c['tx'], c['ty']), 2) for c in view.cities]),
                 ('buildings: ', '; ', _building_ids(view.buildings, 1)),
                 self._unfinished_line(view, book),
                 *_roster_lines(view, True, 0, 0)]
        return _render(head, lines, FULL_LIMIT)
