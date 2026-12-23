"""planwakes.py: when what happened wakes the agent (docs/standing-orders.md, "Waking the agent").

Pure: the caller gives the game time. What wakes is found by planwatch.py; this holds it until it is time to tell.
"""
from dataclasses import dataclass

ATTACK_S = 10.0         # attacks are told at most this often; after a quiet spell the first one goes out at once
GATHER_S = 10.0         # the less urgent ones wait this long for company
APART_S = 15.0          # and are told at least this far apart


@dataclass
class Wake:
    kind: str           # 'now', 'attack' or 'soon'
    text: str
    key: object = None  # a newer one with the same key takes its place
    told: bool = False  # the report says it by itself, in its own lines


class Wakes:
    def __init__(self):
        self._held = []                 # Wakes not told yet, the oldest first
        self._attack = None             # game time attacks were last told
        self._soon = None               # and the less urgent ones
        self._since = None              # game time the oldest less urgent one held came

    def add(self, kind, text, t, key=None, told=False):
        wake = Wake(kind, text, text if key is None else key, told)
        self._held = [w for w in self._held if (w.kind, w.key) != (kind, wake.key)] + [wake]
        if kind == 'soon' and self._since is None:
            self._since = t

    def ready(self, t):
        """The cause of an early report when it is time for one: everything held, the urgent first; else None."""
        kinds = {w.kind for w in self._held}
        if not ('now' in kinds or
                'attack' in kinds and (self._attack is None or t - self._attack >= ATTACK_S) or
                'soon' in kinds and t - self._since >= GATHER_S and (self._soon is None or t - self._soon >= APART_S)):
            return None
        return '; '.join(w.text for w in self._take(t))

    def flush(self, t):
        """What is held, for a report that goes out anyway; without what that says by itself."""
        return [w.text for w in self._take(t) if not w.told]

    def _take(self, t):
        held, self._held = sorted(self._held, key=lambda w: ('now', 'attack', 'soon').index(w.kind)), []
        kinds = {w.kind for w in held}
        if 'attack' in kinds:
            self._attack = t
        if 'soon' in kinds:
            self._soon, self._since = t, None
        return held
