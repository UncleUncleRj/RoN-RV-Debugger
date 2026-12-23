"""plancamera.py: the camera shows the action while the agent sleeps (docs/standing-orders.md, "The camera").

While a plan runs the agent moves no camera, so the person watching would look at an empty spot. Every EVERY_S wall
seconds Camera looks for something to show (pick): a fight, else the army on the move, else what was made last. It
moves only the view, only in single player, and the person always wins: it keeps still for QUIET_S after anybody
else moved the view (Daemon._camera_touched), and while the game is paused, a window is open over it, the person
plays, or the Play switch is LMH.

The person's scrolling shows in the game's camera position alone. After its own move Camera waits for the position to
come to rest; any change after that is somebody else's, and so is a position still changing SETTLE_S after the move.

A short scroll by the person while the camera's own pan is still under way goes unnoticed: the position's units are
not tiles, so it cannot be held against where the pan goes.

pick takes only what the View holds, so with Matrix Vision off it shows nothing the player cannot see.
"""
from cameraops import FOLLOW_MIN_TILES, SCOUT_TYPES
from daemonutil import _log
from planwatch import HIT_S
from units import FIRST_BUILDING_ID

EVERY_S = 8.0           # wall seconds between looks
QUIET_S = 20.0          # still this long after somebody else moved the view
SETTLE_S = 5.0          # its own move has ended by now
NEAR = 12               # tiles: what is this close is one fight, or one army
ENEMY_NEAR = 6          # tiles: an enemy soldier this close to yours is a fight
JITTER = 1              # the camera's position, in its own units: no more than this is no move


def _far(a, b, gap):
    """Whether points a and b are more than gap apart on either axis, in their own units."""
    return abs(a[0] - b[0]) > gap or abs(a[1] - b[1]) > gap


def _groups(spots):
    """The spots in groups that stand close, as (centre, how many), the biggest first."""
    groups = []
    for spot in spots:
        group = next((g for g in groups if not _far(g[0], spot, NEAR)), None)
        if group is None:
            groups.append([spot])
        else:
            group.append(spot)
    found = [((int(sum(x for x, _ in g) / len(g)), int(sum(y for _, y in g) / len(g))), len(g)) for g in groups]
    return sorted(found, key=lambda g: -g[1])


def _key(o):
    """What tells a unit or building from the one that had its id before: a unit's born, a building's tile (an
    upgrade changes its type)."""
    return o['id'], (o['x'], o['y']) if o['id'] >= FIRST_BUILDING_ID else o.get('born')


def note(view, last):
    """Records in last['made'] when each building and unit came that was not in the view before."""
    there = {_key(o) for o in view.buildings + view.units}
    made = last.setdefault('made', {})
    for key in there - last.get('known', there):
        made[key] = view.t
    last['known'] = there


def pick(view, last, worn=None):
    """The tile (x, y) worth showing, or None. last: what the looks before left behind ({} for the first), updated
    here. worn: id -> game time of an attrition hit (planwatch.Watch.worn). A fight: something of yours lost health
    since the last look, attrition apart, or enemy soldiers stand at it; of two, the one shown before stays while it
    lasts. Else the soldiers that moved; else what came last, building or unit. A scout is never shown."""
    units = [u for u in view.units if u['type'] not in SCOUT_TYPES]
    soldiers = [u for u in units if u['military']]
    foes = [(e['x'], e['y']) for e in view.enemies if e['military'] and e['type'] not in SCOUT_TYPES]
    mine = units + view.buildings
    health, places = last.get('hp', {}), last.get('places', {})
    since = max(HIT_S, view.t - last.get('t', view.t))              # a hit this recent explains lost health
    note(view, last)
    made = last.pop('made')
    last['t'] = view.t
    last['hp'] = {_key(o): o['hp'] for o in mine if o.get('hp') is not None}
    last['places'] = {_key(u): (u['x'], u['y']) for u in soldiers}

    def hurt(o):
        hit = (worn or {}).get(o['id'])
        return o.get('hp') is not None and o['hp'] < health.get(_key(o), o['hp']) and \
            (hit is None or view.t - hit > since)

    engaged = {o['id'] for o in soldiers + view.buildings
               if any(not _far((o['x'], o['y']), f, ENEMY_NEAR) for f in foes)}
    fights = [(o['x'], o['y']) for o in mine if o['id'] in engaged or hurt(o)]
    before = last.pop('fight', None)
    if fights:
        groups = _groups(fights)
        last['fight'] = next((c for c, _ in groups if before and not _far(c, before, NEAR)), groups[0][0])
        return last['fight']
    moved = [(u['x'], u['y']) for u in soldiers
             if _key(u) in places and _far((u['x'], u['y']), places[_key(u)], FOLLOW_MIN_TILES - 1)]
    if moved:
        return _groups(moved)[0][0]
    new = [o for o in view.buildings + units if _key(o) in made]
    if new:
        o = max(new, key=lambda o: made[_key(o)])
        return int(o['x']), int(o['y'])
    return None


class Camera:
    """One match's camera while its plan runs; the runner calls step() about once a second."""

    def __init__(self, daemon):
        self.d = daemon
        self._last = {}                 # pick's
        self._looked = None             # when
        self._shown = None              # the tile it moved to, None once somebody else moved the view
        self._sent = None               # (when, the position before) of its move under way
        self._prev = self._rest = None  # the camera's position a step ago, and where it came to rest
        self._told = None               # the last failure logged

    def step(self, view, status, worn=None):
        """One look; nothing that goes wrong in it reaches the runner. worn: pick's."""
        try:
            self._step(view, status, worn)
        except Exception as e:
            why = '%s: %s' % (type(e).__name__, e)
            if why != self._told:
                _log('plan: the camera could not be moved: %s' % why)
                self._told = why

    def _step(self, view, status, worn):
        d = self.d
        note(view, self._last)                          # every step: it tells which of two came last
        if status.get('mp') or d.you_playing():         # not this camera's game to move
            self._sent = self._rest = None
            return
        now = d._camera_clock()
        spot = d._camera_spot(d.game)
        self._watch(spot, now, status.get('paused'))
        if status.get('paused') or status.get('modal') or d.play_mode == 'lmh':
            return
        if self._looked is not None and now - self._looked < EVERY_S:
            return
        self._looked = now
        place = pick(view, self._last, worn)
        touch = getattr(d, '_camera_touch', None)
        if place is None or touch and now - touch[0] < QUIET_S:
            return
        if self._shown and not _far(place, self._shown, FOLLOW_MIN_TILES - 1):
            return
        d.op_eval('move_camera(%d, %d)' % place)
        self._shown, self._sent, self._rest = place, (now, spot), None

    def _watch(self, spot, now, paused):
        """Notices a view moved by somebody else (the person's scrolling, a press that jumps somewhere)."""
        moved = False
        if self._sent:
            when, origin = self._sent
            if paused:                                  # a pan waits with the game
                self._sent = now, origin
            elif spot == self._prev and (spot != origin or now - when >= SETTLE_S):
                self._sent, self._rest = None, spot
            elif spot != self._prev and now - when >= SETTLE_S:
                moved, self._sent = True, None
        elif self._rest is not None:
            moved = _far(spot, self._rest, JITTER)
        if moved:
            self.d._camera_touched('person')
            self._shown = None
        if not self._sent:
            self._rest = spot
        self._prev = spot
