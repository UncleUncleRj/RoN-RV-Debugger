"""planwakes.py: when what happened wakes the agent (docs/standing-orders.md, "Waking the agent").

Pure: the caller gives the game time. What wakes is found by planwatch.py; this holds it until it is time to tell.
An attack that goes on at a place the agent was told of is quiet: it waits for a report that goes out anyway, unless a
minute has passed or the attackers have grown a lot.
"""
from dataclasses import dataclass

ATTACK_S = 10.0         # attacks are told at most this often; after a quiet spell the first one goes out at once
ATTACK_AGAIN_S = 60.0   # the same place wakes again only this long after it was last told
GROWN_TIMES, GROWN_BY = 2, 3    # or when its attackers are this many times those told, and this many more
FORGET_S = 180.0        # a place not attacked for this long is forgotten
GATHER_S = 10.0         # the less urgent ones wait this long for company
APART_S = 15.0          # and are told at least this far apart


@dataclass
class Wake:
    kind: str           # 'now', 'attack' or 'soon'
    text: str
    key: object = None  # a newer one with the same key takes its place
    told: bool = False  # the report says it by itself, in its own lines
    size: int = 0       # an attack's attackers that are seen


@dataclass
class _Place:
    """A place told as under attack."""
    told: float         # game time it was last told
    size: int           # the most attackers told: how many of them hit in one view goes up and down
    hit: float          # game time of its last attack


class Wakes:
    def __init__(self):
        self._held = []                 # Wakes not told yet, the oldest first
        self._attack = None             # game time attacks were last told
        self._places = {}               # an attack's key -> _Place
        self._soon = None               # and the less urgent ones
        self._since = None              # game time the oldest less urgent one held came

    def add(self, kind, text, t, key=None, told=False, size=0):
        wake = Wake(kind, text, text if key is None else key, told, size)
        if kind == 'attack':
            self._places = {k: p for k, p in self._places.items() if t - p.hit <= FORGET_S}
            if wake.key in self._places:
                self._places[wake.key].hit = t
            if any(w.key == wake.key and w.size >= size and self._grown(w) for w in self._held if w.kind == kind):
                return                  # the held one says how many they are
        self._held = [w for w in self._held if (w.kind, w.key) != (kind, wake.key)] + [wake]
        if kind == 'soon' and self._since is None:
            self._since = t

    def ready(self, t):
        """The cause of an early report when it is time for one: everything held, the urgent first; else None."""
        kinds = {w.kind for w in self._held}
        if not ('now' in kinds or
                (self._attack is None or t - self._attack >= ATTACK_S) and any(
                    self._loud(w, t) for w in self._held if w.kind == 'attack') or
                'soon' in kinds and t - self._since >= GATHER_S and (self._soon is None or t - self._soon >= APART_S)):
            return None
        return '; '.join(w.text for w in self._take(t))

    def flush(self, t):
        """What is held, for a report that goes out anyway; without what that says by itself."""
        return [w.text for w in self._take(t) if not w.told]

    def _grown(self, wake):
        """Whether the attackers are many more than the agent was told of at this place."""
        place = self._places.get(wake.key)
        return place is not None and wake.size >= max(place.size * GROWN_TIMES, place.size + GROWN_BY)

    def _loud(self, wake, t):
        """Whether an attack is worth a report of its own."""
        place = self._places.get(wake.key)
        return place is None or t - place.told >= ATTACK_AGAIN_S or self._grown(wake)

    def _take(self, t):
        held, self._held = sorted(self._held, key=lambda w: ('now', 'attack', 'soon').index(w.kind)), []
        kinds = {w.kind for w in held}
        if 'attack' in kinds:
            self._attack = t
        for w in held:
            if w.kind == 'attack':
                place = self._places.setdefault(w.key, _Place(t, w.size, t))
                place.told, place.size = t, max(place.size, w.size)
        if 'soon' in kinds:
            self._soon, self._since = t, None
        return held
