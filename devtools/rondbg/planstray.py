"""planstray: keeping a paused building paused. The game itself sends an idle Citizen, and one who has just finished a
building, to an unfinished site in range (Unit::think_peasant, Unit::build_done), so a pause would not last. An order
of the list or a direct one for the site ends the pause, so whoever builds a paused site was sent by nobody.

Part of the plan book (plan.py). Pure: it reads a plan.View. Behaviour: docs/standing-orders.md, "Pausing and
cancelling a building".
"""
from dataclasses import replace

import planwork
import roster
from plan import Want
from planpause import Kept
from planrules import RULES
from planwords import verb_of

AGAIN_S = 3.0           # game seconds a site's Citizens have to obey before anything is sent for it again


class Strays:
    def __init__(self):
        self._at = {}           # paused site -> game time something was last sent for it
        self._told = {}         # unit -> game time it last got an order, from anyone
        self._refused = {}      # a building that did not take a Citizen -> until when it is passed over

    def ordered(self, ids, t):
        """These units were given an order: the next views may still show them at what they did before."""
        self._told.update((i, t) for i in ids)

    def paused(self, site, t):
        """The pause was taken: its own halt was the first."""
        self._at[site] = t

    def heard(self, send, kind, t):
        """The answer to a send of away()."""
        if kind not in ('ok', 'held') and verb_of(send.want.args) == 'gather':
            self._refused[send.want.args['target']] = t + planwork.BLOCKED_S

    def away(self, view, paused, busy, settings):
        """(what sends the units at paused sites away, [(Kept, Want)]; the view with them as they will be). Each gets a
        free place to gather at, for the game would send an idle one back; without one he is halted. busy: the units
        that get an order in this tick; settings: those of the rule `work` when it is on."""
        self._told = {i: at for i, at in self._told.items() if 0 <= view.t - at < AGAIN_S}
        self._at = {site: at for site, at in self._at.items() if site in paused}
        there = {}
        for u in view.units:
            if u.get('builds') and u['builds'][0] == view.me and u['builds'][1] in paused:
                there.setdefault(u['builds'][1], []).append(u)
        if not there:
            return [], view
        jobs, sends, after = planwork._Jobs(view, self._refused), [], {}
        share = {**RULES['work'].settings, **settings}['share']
        for site, units in there.items():
            after.update((u['id'], {'builds': None}) for u in units)
            free = [u for u in units if u['id'] not in busy and u['id'] not in self._told]
            if not free or 0 <= view.t - self._at.get(site, -AGAIN_S) < AGAIN_S:
                continue
            self._at[site] = view.t
            places = {}
            for u in free:
                place = _place(view, jobs, share, u)
                places.setdefault(place and place['id'], []).append(u['id'])
                if place:
                    after[u['id']] = {'builds': None, 'job': 'gather', 'at': place['id']}
            text = 'off the paused #%d' % site
            sends += [(Kept(site), Want({'verb': 'halt', 'ids': ids} if place is None else
                                        {'verb': 'gather', 'ids': ids, 'target': place}, {}, text))
                      for place, ids in places.items()]
        return sends, _as_sent(view, after)


def _place(view, jobs, share, u):
    """The free place at a farm, camp or mine that the unit gets, as the rule `work` would choose it; None."""
    if not roster.is_citizen(u):
        return None
    home = roster.city_map(view).near(u)
    place = next(filter(None, (jobs.place(kind, (u['x'], u['y']), home) for kind in jobs.wanted(share))), None)
    if place:
        jobs.take(place)
    return place


def _as_sent(view, after):
    return replace(view, units=[dict(u, **after.get(u['id'], {})) for u in view.units])
