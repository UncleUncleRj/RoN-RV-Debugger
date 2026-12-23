"""unitwatch: what the engine remembers of each own unit from one reading to the next: since when it has been doing
what it does, and which unit it is.

The game gives a dead unit's id to a later one, so `born` is a number of the engine's own for each unit it has seen.
An id is a new unit when it was gone from a reading, when an event says it died after it was first seen, or when its
type became one that no upgrade leads to. One Watch serves one match; its callers run on different threads.
"""
import itertools
import threading

UPGRADES_MOST = 8           # steps of a type's line followed back
_numbers = itertools.count(1)


class Watch:
    def __init__(self):
        self._lock = threading.Lock()
        self._units = {}            # id -> [born, type_index, frame first seen, what it does, since]
        self._frame = -1
        self._dead = {}             # id -> frame of the last death told

    def stamp(self, units, t, frame, upgraded_from, died=()):
        """Give each unit its `since` (game seconds) and `born`. upgraded_from(type_index) -> the type before it in
        its line, None for none. died: (id, frame) of the deaths told since the last reading. A reading older than
        one already stamped adds what is new in it and changes nothing. A death after this reading's frame counts
        from the reading that reaches it."""
        with self._lock:
            old = frame < self._frame
            self._dead.update(died)
            kept = {}
            for u in units:
                i = u['id']
                walks = u['job'] in ('move', 'attack', 'guard') and u['target'] is None    # a target may be chased
                does = (u['job'], u['at'], u['target'], u['goal'] if walks else None)
                was = self._units.get(i)
                if was and not old and (was[2] < self._dead.get(i, -1) <= frame or
                                        not self._same(was[1], u['type_index'], upgraded_from)):
                    was = None
                if was is None:
                    now = [next(_numbers), u['type_index'], frame, does, t]
                elif old:
                    now = was
                else:
                    now = [was[0], u['type_index'], was[2], does, was[4] if was[3] == does else t]
                kept[i] = now
                u['born'], u['since'] = now[0], now[4]
            if old:
                for i, record in kept.items():
                    self._units.setdefault(i, record)
            else:
                self._units, self._frame = kept, frame

    @staticmethod
    def _same(before, after, upgraded_from):
        """Whether a unit of type `before` can now be of type `after`."""
        for _ in range(UPGRADES_MOST):
            if after == before:
                return True
            after = upgraded_from(after)
            if after is None:
                return False
        return False
