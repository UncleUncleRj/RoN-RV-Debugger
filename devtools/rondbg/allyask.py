"""RON Revived's ally requests, for the agent (docs/ally-requests.md).

RON Revived (the mod's allyreq.c) lets a computer ally ask the human player for help: resources, to join an
attack, or to defend a city. It shows each request in a panel of its own (a button it draws at the top of the screen,
not a game window: `modal` does not see it) with Accept and Decline, and writes every step to its log,
<game>\\plugins\\RON Revived\\ron_camera.log. The session's Recorder (youplay.py, recorderinput.py) tails that log
once a second and hands each line to Book.feed. Pure: no game reads; the daemon posts what feed returns to the
agent's inbox.

The mod's answers, which `diplomacy help P` / `refuse P` send the same way (diplomacyops.py):
- attack and defence: a taunt said to the allies, which every machine reads (hk_ally_chat): 78 "On my way." accepts
  an attack, 80 "Gotcha covered." a defence, 2 "No." declines either;
- resources: Accept is a tribute of the amount asked (LeaderOut::issue_tribute); Decline sends nothing.
After an accepted attack the ally's army waits at its gathering point (the centre of a 4-tile cell) until
NEAR_UNITS fighting units of yours are within NEAR_TILES tiles of it, or [gameplay] ally_attack_wait seconds, then
marches. An unanswered request closes after [gameplay] ally_request_answer seconds of game time.

The mod numbers players from 0 by leader (the colour slot); the debugger's "player N" is that number + 1.
"""
import functools
import re
import threading
from pathlib import Path

ANSWER_S = 60           # [gameplay] ally_request_answer, the mod's default
WAIT_S = 90             # [gameplay] ally_attack_wait, the mod's default
NEAR_UNITS = 8          # allyreq.c NEAR_UNITS: your fighting units at the gathering point that count as arrived
NEAR_TILES = 18         # allyreq.c NEAR_TILES
CELL_TILES = 4          # allyreq.c CELL: 768 world units, a 4-tile cell; the point is its centre
TAUNT_NO, TAUNT_COMING, TAUNT_HOLD = 2, 78, 80
RES = ('food', 'timber', 'wealth', 'knowledge', 'metal', 'oil')     # allyreq.c res_name, the game's order
FPS = 15                # simulation frames per game second
GRACE_S = 10            # a request or a waiting army this long past its time without a log line is dropped

_P = r'player (\d+)'
LINES = (
    # allyreq.c consider(): what the ally saves for (a TypeIndex) and how much of the resource it has of the cost
    ('resources', re.compile(r'ally request: %s asks %s for (\d+) of resource (\d+)'
                             r'(?: \(wants type 0x([0-9A-Fa-f]+), has (-?\d+) of (\d+)\))?' % (_P, _P))),
    ('attack', re.compile(r'ally request: %s asks %s to join an attack \(army of (\d+) at cell (\d+),(\d+)\)'
                          % (_P, _P))),
    ('defence', re.compile(r'ally request: %s asks %s to defend a city \((\d+) enemy units near\)' % (_P, _P))),
    ('answer', re.compile(r"ally request: %s (accepts|declines) %s's (attack|defence) request" % (_P, _P))),
    # allyreq_panel_click: an attack's or a defence's answer on the panel, the taunt it says (the line above follows
    # once the chat command has run on every machine)
    ('taunted', re.compile(r"ally request: %s answers %s's (attack|defence) request with taunt (\d+)" % (_P, _P))),
    ('sent', re.compile(r'ally request: accepted, %s sends (\d+) of resource (\d+) to %s' % (_P, _P))),
    ('declined', re.compile(r'ally request: declined, %s\s*$' % _P)),
    ('expired', re.compile(r"ally request: %s's request ran out unanswered" % _P)),
    ('goes', re.compile(r"ally request: %s's army goes \((.*)\)" % _P)),
    ('attacks', re.compile(r"ally request: %s's army attacks %s" % (_P, _P))),
)


def parse(line):
    """One ron_camera.log line -> {'what', ...} with players numbered as the debugger does (from 1), or None."""
    for what, rx in LINES:
        m = rx.search(line or '')
        if not m:
            continue
        fields = m.groups()
        if what == 'resources':
            out = {'what': what, 'from': int(fields[0]) + 1, 'to': int(fields[1]) + 1, 'amount': int(fields[2]),
                   'res': _res(fields[3])}
            if fields[4] is not None:
                out.update(wants=int(fields[4], 16), has=int(fields[5]), cost=int(fields[6]))
            return out
        if what == 'attack':
            return {'what': what, 'from': int(fields[0]) + 1, 'to': int(fields[1]) + 1, 'army': int(fields[2]),
                    'tile': muster_tile(int(fields[3]), int(fields[4]))}
        if what == 'defence':
            return {'what': what, 'from': int(fields[0]) + 1, 'to': int(fields[1]) + 1, 'enemies': int(fields[2])}
        if what == 'answer':
            return {'what': what, 'by': int(fields[0]) + 1, 'yes': fields[1] == 'accepts', 'from': int(fields[2]) + 1,
                    'kind': fields[3]}
        if what == 'taunted':
            return {'what': what, 'by': int(fields[0]) + 1, 'from': int(fields[1]) + 1, 'kind': fields[2],
                    'taunt': int(fields[3])}
        if what == 'sent':
            return {'what': what, 'by': int(fields[0]) + 1, 'amount': int(fields[1]), 'res': _res(fields[2]),
                    'from': int(fields[3]) + 1}
        if what in ('declined', 'expired'):
            return {'what': what, 'from': int(fields[0]) + 1}
        if what == 'goes':
            return {'what': what, 'from': int(fields[0]) + 1, 'why': fields[1]}
        return {'what': what, 'from': int(fields[0]) + 1, 'target': int(fields[1]) + 1}
    return None


def _res(index):
    """A resource number of the mod's log as its name (RES), or 'resource N' outside the list."""
    index = int(index)
    return RES[index] if 0 <= index < len(RES) else 'resource %d' % index


def muster_tile(cx, cy):
    """The gathering point of an attack request, a 4-tile cell's centre (allyreq.c: cx * CELL + CELL / 2), in tiles."""
    return (cx * CELL_TILES + CELL_TILES // 2, cy * CELL_TILES + CELL_TILES // 2)


def settings(game_dir):
    """(answer_s, wait_s) from RON Revived's ron_camera.ini [gameplay]; the mod's defaults when unset or unreadable."""
    from gamefind import _ini
    ini = _ini(Path(game_dir) / 'plugins' / 'RON Revived' / 'ron_camera.ini') or {}

    def num(key, default):
        try:
            v = int(str(ini.get(('gameplay', key), '')).split(';')[0].strip())
            return v if v > 0 else default
        except ValueError:
            return default
    return num('ally_request_answer', ANSWER_S), num('ally_attack_wait', WAIT_S)


def log_path(game_dir):
    """RON Revived's log, where the mod writes each request and each answer given on its panel."""
    return Path(game_dir) / 'plugins' / 'RON Revived' / 'ron_camera.log'


def log_size(path):
    """The log's size in bytes now, or None when it cannot be read."""
    try:
        return Path(path).stat().st_size
    except OSError:
        return None


def answered_in_log(path, offset, a, me, kind, yes):
    """Whether the log gained, past offset, the mod's line for an answer to player a's request given on its panel
    (allyreq_panel_click writes it as it answers): a resource request's 'accepted, P sends' or 'declined, P', an
    attack's or a defence's 'P answers ... with taunt' is read by the chat hook as 'accepts' or 'declines'. me: your
    player number (from 1), None: any."""
    if offset is None:
        return False
    try:
        with open(path, 'rb') as fh:
            fh.seek(offset)
            data = fh.read(64 * 1024)
    except OSError:
        return False
    for raw in data.split(b'\n'):
        ev = parse(raw.decode('utf-8', 'replace'))
        if ev is None or ev['from'] != a:
            continue
        if kind == 'resources':
            if yes and ev['what'] == 'sent' and (me is None or ev['by'] == me):
                return True
            if not yes and ev['what'] == 'declined':
                return True
        elif ev['what'] == 'taunted' and ev['kind'] == kind and (ev['taunt'] != TAUNT_NO) == yes \
                and (me is None or ev['by'] == me):
            return True
    return False


def _who(p, names):
    """'player 3' or, when names (player -> name) has it, 'player 3 (Suleiman)'."""
    n = (names or {}).get(p)
    return 'player %d (%s)' % (p, n) if n else 'player %d' % p


def _secs(frames):
    """Simulation frames as whole game seconds, never below 0."""
    return max(0, int(frames) // FPS)


def _locked(fn):
    """A Book method under the book's lock: the Recorder's tick feeds it while the agent's ops answer and read."""
    @functools.wraps(fn)
    def run(self, *a, **k):
        with self.lock:
            return fn(self, *a, **k)
    return run


class Book:
    """The requests of one game: open ones (asked, not answered or closed yet) and accepted attacks whose army
    still waits. Keyed by the asking player (the mod keeps one request per computer player)."""

    def __init__(self, answer_s=ANSWER_S, wait_s=WAIT_S):
        self.answer_s, self.wait_s = int(answer_s), int(wait_s)
        self.open = {}          # asking player -> {'kind', 'to', 'frame', 'seq', ... the parse fields}
        self.waiting = {}       # asking player -> {'tile', 'until'}: an accepted attack, until its army goes
        # asking player -> {'seq', 'frame'}: answered by order, not on the panel, so the mod still shows it until it
        # runs out (its "ran out unanswered" line ends it here)
        self.ghosts = {}
        self.seq = 0            # the order the requests came in: the mod shows the oldest open one (allyreq_tick)
        self.last_frame = None
        self.lock = threading.RLock()

    @_locked
    def feed(self, line, frame=None, me=None):
        """One log line -> the event it makes ({'what', ..., 'text'} for the agent, 'text' None when it needs no
        message) or None. me: your player number (None: unknown, every request counts as yours: the mod asks only
        human players, and single player has one)."""
        ev = parse(line)
        if ev is None:
            return None
        if isinstance(frame, int) and self.last_frame is not None and frame + FPS < self.last_frame:
            self.open.clear()                   # a new match in the same game process (the mod forgets them too)
            self.waiting.clear()
            self.ghosts.clear()
        if isinstance(frame, int):
            self.last_frame = frame
        what, a = ev['what'], ev['from']
        mine = lambda p: me is None or p == me      # noqa: E731
        ev['text'] = None
        if what in ('resources', 'attack', 'defence'):
            if not mine(ev['to']):
                return ev
            self.seq += 1
            request = dict(ev, kind=what, frame=frame if isinstance(frame, int) else None, seq=self.seq)
            self.open[a] = request
            self.ghosts.pop(a, None)
            ev['ask'] = request         # the daemon writes its message with the players' names (ask_text)
            return ev
        request = self.open.get(a)
        if what == 'answer':
            if request is not None and mine(ev['by']) and request['kind'] == ev['kind']:
                self.answered(a, ev['yes'], frame)      # answered on the panel (or by a typed taunt)
            return ev
        if what in ('sent', 'declined'):
            if request is not None and request['kind'] == 'resources':
                self.open.pop(a, None)
            return ev
        if what == 'expired':
            self.ghosts.pop(a, None)
            if request is not None:
                self.open.pop(a, None)
                ev['text'] = ('ALLY REQUEST CLOSED: player %d\'s %s request ran out unanswered' %
                              (a, _KIND_WORD.get(request['kind'], request['kind'])))
            return ev
        if what == 'goes':
            army = self.waiting.pop(a, None)
            if army is not None:
                ev['text'] = ('ALLY ARMY MARCHES: player %d\'s army leaves its gathering point at tile (%d, %d) (%s)'
                              % ((a,) + tuple(army['tile'] or (0, 0)) + (ev['why'],)))
            return ev
        if what == 'attacks':
            ev['text'] = 'ALLY ATTACK: player %d\'s army attacks player %d' % (a, ev['target'])
            return ev
        return ev

    @_locked
    def answered(self, a, yes, frame=None, on_panel=True):
        """The agent answered player a's request (diplomacy help / refuse): no longer open; a joint attack it
        accepted waits for its army. The log's answer line follows and finds nothing more to change. on_panel False:
        answered by order, so the mod keeps showing it until it runs out (a ghost, for on_panel())."""
        request = self.open.pop(a, None)
        if request is not None and yes and request['kind'] == 'attack':
            until = frame + self.wait_s * FPS if isinstance(frame, int) else None
            self.waiting[a] = {'tile': request.get('tile'), 'until': until}
        if request is not None and not on_panel:
            self.ghosts[a] = {'seq': request.get('seq', 0), 'frame': request.get('frame')}
        return request

    @_locked
    def request(self, a):
        """Player a's open request, or None."""
        return self.open.get(a)

    @_locked
    def on_panel(self, frame=None):
        """The asking player whose request the mod's panel shows: the oldest open one to you, a request answered by
        order included until it runs out (allyreq_tick picks the lowest t0 of those not answered on the panel), or
        None."""
        if isinstance(frame, int):
            for a in [a for a, request in self.ghosts.items()
                      if isinstance(request.get('frame'), int) and request['frame'] + self.answer_s * FPS < frame]:
                del self.ghosts[a]
        candidates = [(request.get('seq', 0), a) for a, request in list(self.open.items()) + list(self.ghosts.items())]
        return min(candidates)[1] if candidates else None

    @_locked
    def first_taunt(self, a):
        """The player whose request a taunt answer would reach instead of a's: the mod gives a taunt to the oldest
        open request of its kind (attack or defence; hk_ally_chat), so a later one cannot be answered first. None
        when a's is the oldest (or a resource request, which no taunt answers)."""
        request = self.open.get(a)
        if request is None or request['kind'] == 'resources' or not isinstance(request.get('frame'), int):
            return None
        older = [(other['frame'], b) for b, other in self.open.items()
                 if b != a and other['kind'] == request['kind'] and isinstance(other.get('frame'), int)
                 and other['frame'] < request['frame']]
        return min(older)[1] if older else None

    @_locked
    def lines(self, frame=None, names=None, panel=None):
        """The open requests and the waiting allied armies, one line each, for state and modal. Those past their
        time by more than GRACE_S are dropped: a close line the log never gained (a log line lost, a game loaded)
        must not keep them on show. panel: the panel on screen ({'player', 'accept', 'decline'}: the request it
        shows and its buttons' click points), named on that request's line."""
        if isinstance(frame, int):
            late = frame - GRACE_S * FPS
            for a in [a for a, request in self.open.items()
                      if isinstance(request.get('frame'), int) and request['frame'] + self.answer_s * FPS < late]:
                del self.open[a]
            for a in [a for a, army in self.waiting.items()
                      if isinstance(army.get('until'), int) and army['until'] < late]:
                del self.waiting[a]
        out = []
        for a in sorted(self.open):
            request = self.open[a]
            left = ''
            if isinstance(frame, int) and isinstance(request.get('frame'), int):
                left = ', about %d s left' % _secs(request['frame'] + self.answer_s * FPS - frame)
            screen = ''
            if panel and panel.get('player') == a and panel.get('accept'):
                screen = '; on screen now: Accept at (%d, %d), Decline at (%d, %d)' % (
                    tuple(panel['accept']) + tuple(panel['decline']))
            out.append('ally request open (RON Revived panel): %s %s%s -> diplomacy help %d --why ... | refuse %d '
                       '--why ...%s' % (_who(a, names), _ask_words(request), left, a, a, screen))
        for a in sorted(self.waiting):
            army = self.waiting[a]
            left = ''
            if isinstance(frame, int) and isinstance(army.get('until'), int):
                left = ', it marches in about %d s anyway' % _secs(army['until'] - frame)
            if army.get('tile'):
                out.append('ally army waits for yours at tile (%d, %d): %d fighting units of yours within %d tiles '
                           'set it off%s' % (army['tile'] + (NEAR_UNITS, NEAR_TILES, left)))
        return out

    def ask_text(self, request, names=None, facts=None):
        """The message that wakes the agent for a new request: what it asks, the facts to weigh it by, and how to
        answer. facts (from the game, when the daemon could read them): 'want' the name of what the ally saves for,
        'stock' and 'per_min' your amount and income of the resource asked, 'army' your fighting units, 'ally' and
        'you' each {'score', 'military'}."""
        facts = facts or {}
        a = request['from']
        out = ['ALLY REQUEST from %s: %s.' % (_who(a, names), _ask_words(request, you=True))]
        if request['kind'] == 'resources':
            if request.get('cost'):
                want, has = facts.get('want'), max(0, request.get('has') or 0)
                if want:
                    out.append('It saves for %s and has %d of the %d %s it costs.' % (
                        _article(want), has, request['cost'], request['res']))
                else:
                    out.append('It has %d of the %d %s its next purchase costs.' % (
                        has, request['cost'], request['res']))
            if isinstance(facts.get('stock'), int):
                inc = facts.get('per_min')
                out.append('You have %d %s%s: %d after giving.' % (
                    facts['stock'], request['res'], ' (%+d/min)' % inc if isinstance(inc, int) else '',
                    facts['stock'] - request['amount']))
        elif isinstance(facts.get('army'), int):
            out.append('You have %d fighting units; %s.' % (facts['army'], 'its army has %d' % request['army']
                                                             if request['kind'] == 'attack' else
                                                             '%d enemy units are near its city' % request['enemies']))
        ally, you = facts.get('ally') or {}, facts.get('you') or {}
        if isinstance(ally.get('score'), int) and isinstance(you.get('score'), int):
            out.append('Its score %d with %s military; yours %d with %s.' % (
                ally['score'], _num(ally.get('military')), you['score'], _num(you.get('military'))))
        out.append('Weigh it, then answer within %d s with your reason: diplomacy help %d --why "...", or '
                   'diplomacy refuse %d --why "..." (the engine presses Accept or Decline on the mod\'s panel in '
                   'the middle of the screen; your reason shows in the window\'s action feed).' % (
                       self.answer_s, a, a))
        if request['kind'] == 'resources':
            out.append('help: the mod sends the %d %s itself.' % (request['amount'], request['res']))
        elif request['kind'] == 'attack':
            x, y = request['tile']
            out.append('If you help, march there: army move %d %d (or attack-to). Its army waits until %d fighting '
                       'units of yours are within %d tiles of (%d, %d), or %d s after your answer, then attacks.' % (
                           x, y, NEAR_UNITS, NEAR_TILES, x, y, self.wait_s))
        else:
            out.append('If you help, send your army to that city: seen %d lists its cities and the enemy units near '
                       'them.' % a)
        return ' '.join(out)


_KIND_WORD = {'resources': 'resource', 'attack': 'joint attack', 'defence': 'defence'}


def _article(name):
    """'a Farm' or 'an Archer': the name with its indefinite article."""
    return ('an %s' if name[:1].lower() in 'aeiou' else 'a %s') % name


def _num(v):
    """A number as text, '?' when it is unknown."""
    return '%d' % v if isinstance(v, int) else '?'


def _ask_words(request, you=False):
    """What the request asks: for the message (you: 'it asks you ...') or a state line ('asks you ...')."""
    head = 'it asks you' if you else 'asks you'
    if request['kind'] == 'resources':
        return '%s for %d %s' % (head, request['amount'], request['res'])
    if request['kind'] == 'attack':
        x, y = request['tile']
        if you:
            return '%s to join an attack: its army of %d gathers at tile (%d, %d)' % (head, request['army'], x, y)
        return '%s to join an attack from tile (%d, %d)' % (head, x, y)
    if you:
        return '%s to defend one of its cities: %d enemy units are near it' % (head, request['enemies'])
    return '%s to defend a city (%d enemy units near)' % (head, request['enemies'])
