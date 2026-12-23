"""planpercent: how far your unfinished buildings are, for the plan's View.

Part of planview.py. What a site needs is asked of the game by a call on its thread, so it is asked at most every
ASK_S game seconds a site, and only for the sites nobody builds and those an order of the list is about to stop. What
is done of it is a plain read, made anew each time: an enemy's hits lower it.
"""
import sitereads

ASK_S = 5.0             # game seconds


class Percents:
    def __init__(self):
        self._needs = {}        # (match key, id, type) -> (game time asked, the construction needed or None: unread)

    def forget(self):
        self._needs = {}

    def give(self, g, me, key, t, buildings, units, wonders, named=()):
        """Sets 'percent' on each building: a number for a site it is known of, else None. wonders: a View's, which
        has the percent of yours. named: ids asked for though somebody builds them. No failed read comes out."""
        known = {w['id']: w['percent'] for w in wonders if w['who'] == me}
        built = {u['builds'][1] for u in units if u.get('builds') and u['builds'][0] == me}
        here = {(key, b['id'], b['type_index']) for b in buildings if b['built'] is False}
        self._needs = {k: v for k, v in self._needs.items() if k in here}
        asking = True                               # one that fails may have cost its whole time: no more in this read
        for b in buildings:
            b['percent'] = known.get(b['id']) if b['built'] is False else None
            if b['built'] is not False or b['percent'] is not None or b['id'] in built and b['id'] not in named:
                continue
            site = key, b['id'], b['type_index']
            at, needs = self._needs.get(site, (None, None))
            if at is None or not 0 <= t - at < ASK_S:
                if not asking:
                    continue
                needs = self._ask(g, me, b['id'])
                asking = needs is not None
                self._needs[site] = t, needs
            b['percent'] = needs and self._read(g, me, b['id'], needs)

    @staticmethod
    def _ask(g, me, oid):
        try:
            return sitereads.needed(g, me, oid)
        except Exception:                           # the View stands without it
            return None

    @staticmethod
    def _read(g, me, oid, needs):
        try:
            return sitereads.percent(g, me, oid, needs)
        except Exception:
            return None
