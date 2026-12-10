"""RON Revived's ally requests, for the agent (docs/ally-requests.md).

RON Revived (Revived-Mod src/allyreq.c) lets a computer ally ask the human player for help: resources, to join an
attack, or to defend a city. It shows each request in a panel of its own (a button it draws at the top of the screen,
not a game window: `modal` does not see it) with Accept and Decline, and writes every step to its log,
<game>\\plugins\\RON Revived\\ron_camera.log. The session's Recorder (youplay.py) tails that log once a second and
hands each line to Book.feed. Pure: no game reads; the daemon posts what feed returns to the agent's inbox.

The mod's answers, which `diplomacy help P` / `refuse P` send the same way (play.py):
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
    ('resources', re.compile(r'ally request: %s asks %s for (\d+) of resource (\d+)' % (_P, _P))),
    ('attack', re.compile(r'ally request: %s asks %s to join an attack \(army of (\d+) at cell (\d+),(\d+)\)'
                          % (_P, _P))),
    ('defence', re.compile(r'ally request: %s asks %s to defend a city \((\d+) enemy units near\)' % (_P, _P))),
    ('answer', re.compile(r"ally request: %s (accepts|declines) %s's (attack|defence) request" % (_P, _P))),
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
        g = m.groups()
        if what == 'resources':
            return {'what': what, 'from': int(g[0]) + 1, 'to': int(g[1]) + 1, 'amount': int(g[2]),
                    'res': _res(g[3])}
        if what == 'attack':
            return {'what': what, 'from': int(g[0]) + 1, 'to': int(g[1]) + 1, 'army': int(g[2]),
                    'tile': muster_tile(int(g[3]), int(g[4]))}
        if what == 'defence':
            return {'what': what, 'from': int(g[0]) + 1, 'to': int(g[1]) + 1, 'enemies': int(g[2])}
        if what == 'answer':
            return {'what': what, 'by': int(g[0]) + 1, 'yes': g[1] == 'accepts', 'from': int(g[2]) + 1,
                    'kind': g[3]}
        if what == 'sent':
            return {'what': what, 'by': int(g[0]) + 1, 'amount': int(g[1]), 'res': _res(g[2]),
                    'from': int(g[3]) + 1}
        if what in ('declined', 'expired'):
            return {'what': what, 'from': int(g[0]) + 1}
        if what == 'goes':
            return {'what': what, 'from': int(g[0]) + 1, 'why': g[1]}
        return {'what': what, 'from': int(g[0]) + 1, 'target': int(g[1]) + 1}
    return None


def _res(r):
    r = int(r)
    return RES[r] if 0 <= r < len(RES) else 'resource %d' % r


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


def _who(p, names):
    n = (names or {}).get(p)
    return 'player %d (%s)' % (p, n) if n else 'player %d' % p


def _secs(frames):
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
        self.open = {}          # asking player -> {'kind', 'to', 'frame', ... the parse fields}
        self.waiting = {}       # asking player -> {'tile', 'until'}: an accepted attack, until its army goes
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
        if isinstance(frame, int):
            self.last_frame = frame
        what, a = ev['what'], ev['from']
        mine = lambda p: me is None or p == me      # noqa: E731
        ev['text'] = None
        if what in ('resources', 'attack', 'defence'):
            if not mine(ev['to']):
                return ev
            q = dict(ev, kind=what, frame=frame if isinstance(frame, int) else None)
            self.open[a] = q
            ev['ask'] = q               # the daemon writes its message with the players' names (ask_text)
            return ev
        q = self.open.get(a)
        if what == 'answer':
            if q is not None and mine(ev['by']) and q['kind'] == ev['kind']:
                self.answered(a, ev['yes'], frame)      # answered on the panel (or by a typed taunt)
            return ev
        if what in ('sent', 'declined'):
            if q is not None and q['kind'] == 'resources':
                self.open.pop(a, None)
            return ev
        if what == 'expired':
            if q is not None:
                self.open.pop(a, None)
                ev['text'] = ('ALLY REQUEST CLOSED: player %d\'s %s request ran out unanswered' %
                              (a, _KIND_WORD.get(q['kind'], q['kind'])))
            return ev
        if what == 'goes':
            w = self.waiting.pop(a, None)
            if w is not None:
                ev['text'] = ('ALLY ARMY MARCHES: player %d\'s army leaves its gathering point at tile (%d, %d) (%s)'
                              % ((a,) + tuple(w['tile'] or (0, 0)) + (ev['why'],)))
            return ev
        if what == 'attacks':
            ev['text'] = 'ALLY ATTACK: player %d\'s army attacks player %d' % (a, ev['target'])
            return ev
        return ev

    @_locked
    def answered(self, a, yes, frame=None):
        """The agent answered player a's request (diplomacy help / refuse): no longer open; a joint attack it
        accepted waits for its army. The log's answer line follows and finds nothing more to change."""
        q = self.open.pop(a, None)
        if q is not None and yes and q['kind'] == 'attack':
            until = frame + self.wait_s * FPS if isinstance(frame, int) else None
            self.waiting[a] = {'tile': q.get('tile'), 'until': until}
        return q

    @_locked
    def request(self, a):
        return self.open.get(a)

    @_locked
    def first_taunt(self, a):
        """The player whose request a taunt answer would reach instead of a's: the mod gives a taunt to the oldest
        open request of its kind (attack or defence; hk_ally_chat), so a later one cannot be answered first. None
        when a's is the oldest (or a resource request, which no taunt answers)."""
        q = self.open.get(a)
        if q is None or q['kind'] == 'resources' or not isinstance(q.get('frame'), int):
            return None
        older = [(o['frame'], b) for b, o in self.open.items()
                 if b != a and o['kind'] == q['kind'] and isinstance(o.get('frame'), int) and o['frame'] < q['frame']]
        return min(older)[1] if older else None

    @_locked
    def lines(self, frame=None, names=None):
        """The open requests and the waiting allied armies, one line each, for state and modal. Those past their
        time by more than GRACE_S are dropped: a close line the log never gained (a log line lost, a game loaded)
        must not keep them on show."""
        if isinstance(frame, int):
            late = frame - GRACE_S * FPS
            for a in [a for a, q in self.open.items()
                      if isinstance(q.get('frame'), int) and q['frame'] + self.answer_s * FPS < late]:
                del self.open[a]
            for a in [a for a, w in self.waiting.items() if isinstance(w.get('until'), int) and w['until'] < late]:
                del self.waiting[a]
        out = []
        for a in sorted(self.open):
            q = self.open[a]
            left = ''
            if isinstance(frame, int) and isinstance(q.get('frame'), int):
                left = ', about %d s left' % _secs(q['frame'] + self.answer_s * FPS - frame)
            out.append('ally request open (RON Revived panel): %s %s%s -> diplomacy help %d | refuse %d' % (
                _who(a, names), _ask_words(q), left, a, a))
        for a in sorted(self.waiting):
            w = self.waiting[a]
            left = ''
            if isinstance(frame, int) and isinstance(w.get('until'), int):
                left = ', it marches in about %d s anyway' % _secs(w['until'] - frame)
            if w.get('tile'):
                out.append('ally army waits for yours at tile (%d, %d): %d fighting units of yours within %d tiles '
                           'set it off%s' % (w['tile'] + (NEAR_UNITS, NEAR_TILES, left)))
        return out

    def ask_text(self, q, names=None):
        """The message that wakes the agent for a new request."""
        a = q['from']
        head = 'ALLY REQUEST from %s: %s.' % (_who(a, names), _ask_words(q, you=True))
        answer = (' Answer within %d s: diplomacy help %d, or refuse %d (the panel\'s Accept and Decline at the top '
                  'of the screen do the same).' % (self.answer_s, a, a))
        if q['kind'] == 'resources':
            then = ' help gives the %d %s.' % (q['amount'], q['res'])
        elif q['kind'] == 'attack':
            x, y = q['tile']
            then = (' If you help, march there: army move %d %d (or attack-to). Its army waits until %d fighting '
                    'units of yours are within %d tiles of (%d, %d), or %d s after your answer, then attacks.' % (
                        x, y, NEAR_UNITS, NEAR_TILES, x, y, self.wait_s))
        else:
            then = (' If you help, send your army to that city: seen %d lists its cities and the enemy units near '
                    'them.' % a)
        return head + answer + then


_KIND_WORD = {'resources': 'resource', 'attack': 'joint attack', 'defence': 'defence'}


def _ask_words(q, you=False):
    """What the request asks: for the message (you: 'it asks you ...') or a state line ('asks you ...')."""
    head = 'it asks you' if you else 'asks you'
    if q['kind'] == 'resources':
        return '%s for %d %s' % (head, q['amount'], q['res'])
    if q['kind'] == 'attack':
        x, y = q['tile']
        if you:
            return '%s to join an attack: its army of %d gathers at tile (%d, %d)' % (head, q['army'], x, y)
        return '%s to join an attack from tile (%d, %d)' % (head, x, y)
    if you:
        return '%s to defend one of its cities: %d enemy units are near it' % (head, q['enemies'])
    return '%s to defend a city (%d enemy units near)' % (head, q['enemies'])
