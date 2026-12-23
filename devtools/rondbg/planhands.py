"""planhands: the Citizens the goals of the plan's list (plangoals.py) put to work: who fills the free places, the
gathering building that goes up when there are none, and the way back when no goal needs them any more.

Pure, as the rule `work` (planwork.py), whose parts it uses. Behaviour: docs/standing-orders.md, "Collecting for an
order: the goal".
"""
import math
from dataclasses import dataclass

import planpickunits
import planwork
import roster
from ordertables import RES_NAMES
from plan import Want
from planmeans import gatherers
from planrule import free, short_of, worked_on
from planrules import RULES
from planwork import GATHERERS, KIND_OF

SLOW_S = 60.0           # game seconds: what the income brings within this is worth no new building
SETTLE_S = 20.0         # and the income has this long to show the Citizens just sent
ANY = dict.fromkeys(RES_NAMES, math.inf)       # money that is no question yet
PRESSED = 2             # Citizens taken from what a rule saves for, for what nobody gathers, and left there at least
BACK_S = 30.0           # one that finds no free place to go back to stays where it is after this long


def slow(missing, per_min):
    """Whether the income takes over SLOW_S for the amount, or does not bring it; False while it is not known."""
    if per_min is None:
        return False
    return per_min <= 0 or missing / per_min * 60 > SLOW_S


@dataclass
class Moved:
    born: object                # the engine's own number of the unit
    was: str                    # the resource it gathered
    now: str                    # and the one it was moved to
    stranded: float = None      # since when there is no place for it to go back to


class Hands:
    def __init__(self):
        self.moved = {}         # Citizen -> Moved
        self.memo = {}          # as the rule `work` keeps one
        self._aimed = set()     # View.placed of the sends not answered yet
        self._filled = {}       # resource -> game time Citizens were last sent to it

    def leave(self, ids):
        """Something else gave these Citizens an order: they are not taken back."""
        for i in ids:
            self.moved.pop(i, None)

    def rest(self):
        for m in self.moved.values():
            m.stranded = None

    def heard(self, mean, want, kind):
        """The answer to a send of work() or back()."""
        self.memo.setdefault('replies', []).append((want, kind))
        if (kind == 'ok') == (mean == 'back'):          # they are back, or never went
            self.leave(want.args['ids'])

    def listen(self, view):
        """Work the answers in; asks nothing."""
        self._aimed = set()
        if self.memo.get('replies') or self.memo.get('sites') or 'refused' not in self.memo:
            planwork._work_replies(view, self.memo)
            self.memo.pop('replies', None)

    def placed(self):
        """View.placed of what went up here."""
        return planwork.sent_for(self.memo) | self._aimed

    # -- to work --------------------------------------------------------------------------------------------------
    def work(self, turn):
        """Fills the free places of each missing resource, the first of the list first; none free: one more goes up."""
        for r in [r for r in turn.needs if r in KIND_OF]:
            jobs, held = self._jobs(turn.view), self._held(turn.view)
            sent, place = {}, None
            while True:
                place = jobs.place(KIND_OF[r], _centre(turn.view), None)
                hand = place and self._hand(turn, held, (place['x'], place['y']), r)
                if not hand:
                    break
                jobs.take(place)
                held.add(hand)
                sent.setdefault(place['id'], []).append(hand)
            self._gather(turn, 'work', jobs, sent)
            if sent:
                self._filled[r] = turn.view.t
            elif not place:
                self._another(turn, jobs, held, r)

    def _jobs(self, view):
        return planwork._Jobs(view, self.memo['refused'])

    def _held(self, view):
        """Citizens not to be had now, the builders among them."""
        resting = self.memo['resting']
        return {u['id'] for u in view.units if u.get('taken') or view.t < resting.get(u['id'], 0)} | set(view.builders)

    def _hand(self, turn, held, near, r):
        """The Citizen to send for resource r: the nearest idle one, else the nearest of those who can be spared, whose
        old work is kept in mind; None when there is none."""
        view = turn.view
        spared, was = self._free_hands(turn, held, r)
        ids = near and spared and planpickunits.pick(view, near, 1, {}, {u['id'] for u in view.units} - spared, set(),
                                                     kind='citizen')[0]
        if not ids:
            return None
        if was:
            born = next(u.get('born') for u in view.units if u['id'] == ids[0])
            self.moved[ids[0]] = Moved(born, was, r)
        return ids[0]

    def _free_hands(self, turn, held, r):
        """(ids, None) of the idle Citizens, else _spared's, else _pressed's."""
        idle = {u['id'] for u in turn.view.units if u['idle'] and roster.is_citizen(u)} - held
        if idle:
            return idle, None
        spared, was = self._spared(turn, held)
        return (spared, was) if spared else self._pressed(turn, held, r)

    def _pressed(self, turn, held, r):
        """(ids, resource) of the gatherers of what a rule saves for, the resource there is most of: a few, and only for
        what nobody gathers and nothing brings, or the goal would not begin."""
        if r not in turn.dry or sum(m.now == r for m in self.moved.values()) >= PRESSED:
            return set(), None
        there = {q: {u['id'] for u in gatherers(turn.view, q)} - set(self.moved)
                 for q in KIND_OF if q in turn.saved and q not in turn.needs and q not in turn.lacked}
        most = max((q for q in there if len(there[q]) > PRESSED and there[q] - held),
                   key=lambda q: turn.view.treasury.get(q, 0), default=None)
        return (there[most] - held, most) if most else (set(), None)

    def _spared(self, turn, held):
        """(ids, resource) of the gatherers of the resource there is most of that no order is short of and no rule saves
        for; none once half of them have gone."""
        view = turn.view
        there = {q: [u['id'] for u in gatherers(view, q) if u['id'] not in self.moved]
                 for q in KIND_OF if q not in turn.needs and q not in turn.scarce}
        most = max((q for q in there if there[q]), key=lambda q: view.treasury.get(q, 0), default=None)
        away = sum(m.was == most for m in self.moved.values())
        if most is None or away >= (len(there[most]) + away) // 2:
            return set(), None
        return set(there[most]) - held, most

    def _another(self, turn, jobs, held, r):
        """One more gathering building for r, as the rule `work` puts one up; a site nobody builds goes first. What it
        costs is kept back from the rules until it is there."""
        view, kind = turn.view, KIND_OF[r]
        name, on = GATHERERS[kind][1], worked_on(view)
        if any(n == name for n, _city in view.placed) or \
                any(b['built'] is False and b['id'] in on for b in jobs.buildings if b['type_index'] == kind):
            return
        site = planwork._unattended(view, jobs, (kind,))
        if site:
            hand = self._hand(turn, held, (site['x'], site['y']), r)
            if hand:
                turn.send('work', [Want({'verb': 'build', 'ids': [hand], 'target': site['id']}, {},
                                        'a Citizen to #%d' % site['id'])])
            return
        rate = view.per_min.get(r)
        soon = rate is not None and not slow(turn.needs[r], rate)
        if soon or view.t - self._filled.get(r, -math.inf) < SETTLE_S:
            return
        cfg = {**RULES['work'].settings, **turn.settings('work'), 'share': {r: 1}}
        found, _why, _poor = planwork._next_gatherer(view, turn.ask, cfg, self.memo, jobs, ANY, None)
        if not found or not self._free_hands(turn, held, r)[0]:
            return
        name, city, tile, cost = found
        if short_of(self._funds(turn, jobs, r), cost):
            return turn.keep('a %s, to collect %s' % (name, r), cost)
        hand = self._hand(turn, held, tile, r)
        if hand:
            self.memo.setdefault('aimed', {})[tile] = city, view.t
            self._aimed.add((name, city))
            turn.send('work', [Want({'verb': 'build', 'ids': [hand], 'type': name, 'x': tile[0], 'y': tile[1]},
                                    cost, name)])

    @staticmethod
    def _funds(turn, jobs, r):
        """What a building for r may cost: what no order before the first that lacks r has spoken for, and what growth
        may spend. When nothing brings r, also what is kept back for the very orders that lack it: they could never go
        out else."""
        funds = free(turn.view)
        nothing = turn.view.per_min.get(r, 1) <= 0 and not jobs.workers[r]
        for more in (turn.view.saving, turn.claims(r, own=nothing)):
            for q, n in more.items():
                funds[q] += n
        return funds

    # -- and back -------------------------------------------------------------------------------------------------
    def back(self, turn):
        """Those moved for a resource no goal seeks any more go to a free place of what they gathered."""
        view = turn.view
        units, jobs, sent = {u['id']: u for u in view.units}, self._jobs(view), {}
        for i, m in list(self.moved.items()):
            u = units.get(i)
            if u is None or u.get('born') != m.born or u.get('taken') or \
                    u['job'] == 'gather' and u.get('gathers') not in (m.now, m.was):
                del self.moved[i]                       # dead, or something else has it
            elif m.now in turn.wanted:
                m.stranded = None
            elif u['job'] in planpickunits.WORKING or view.t < self.memo['resting'].get(i, 0):
                continue                                # the building it is at is finished first
            else:
                self._send_back(view, jobs, u, m, sent)
        self._gather(turn, 'back', jobs, sent)

    def _send_back(self, view, jobs, u, m, sent):
        place = jobs.place(KIND_OF[m.was], (u['x'], u['y']), u.get('city'))
        if place:
            jobs.take(place)
            sent.setdefault(place['id'], []).append(u['id'])
            return
        m.stranded = view.t if m.stranded is None else m.stranded
        if view.t - m.stranded >= BACK_S:
            del self.moved[u['id']]

    @staticmethod
    def _gather(turn, mean, jobs, sent):
        types = {b['id']: b['type'] for b in jobs.buildings}
        turn.send(mean, [Want({'verb': 'gather', 'ids': ids, 'target': place}, {},
                              'gather at %s #%d' % (types[place], place)) for place, ids in sent.items()])


def _centre(view):
    return next(((c['tx'], c['ty']) for c in view.cities), (0, 0))
