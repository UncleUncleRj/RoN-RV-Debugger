"""planrace.py: a wonder you build while others build it too: how far each is, when each would finish, what more
Citizens would change, and when a rival becomes the faster one.

Pure: it reads plan.Views (wonders, the units' builds, nations) and keeps the readings a pace needs; game time only.
"""
from board import gametime

APART_S = 5.0           # a pace needs two readings at least this far apart
WINDOW_S = 30.0         # and is taken over about this long
MORE = (3, 7)           # the estimates: with this many Citizens more
ROUND_S = 5             # a finish time is given to this


def work(builders):
    """How fast this many builders build against one: each further one adds less (Wall::do_construct)."""
    return sum(1.0 / k for k in range(1, builders + 1))


def _at(finish):
    return gametime(ROUND_S * round(finish / ROUND_S))


class Race:
    def __init__(self):
        self._readings = {}         # site of yours, or (rival, wonder type) -> [(game time, percent)]
        self._builders = {}         # site of yours -> the Citizens its readings were made with
        self._behind = set()        # (site of yours, rival) told as the faster one
        self._news = []

    def note(self, view):
        """Take this view's readings. A paused view gives none."""
        if view.paused:
            return
        for mine, rivals in self._races(view):
            site, count = mine['id'], self._count(view, mine['id'])
            if self._builders.get(site) != count:       # the pace of another number of Citizens
                self._builders[site] = count
                self._readings.pop(site, None)
            self._read(site, view.t, mine['percent'])
            for who, percent in rivals.items():
                self._read((who, mine['type_index']), view.t, percent)
        for mine, rivals in self._races(view):
            own = self._finish(mine['id'])
            for who, percent in rivals.items():
                theirs = self._finish((who, mine['type_index']))
                if own is None or theirs is None:
                    continue
                key = mine['id'], who
                if theirs >= own:
                    self._behind.discard(key)
                elif key not in self._behind:
                    self._behind.add(key)
                    self._news.append('the %s now finish %s before you (about %s, you about %s)' % (
                        self._nation(view, who), mine['name'], _at(theirs), _at(own)))

    def overtaken(self):
        """The wakes' texts: each rival that has become faster than you, told once until you were ahead again."""
        news, self._news = self._news, []
        return news

    def line(self, view):
        """One line for each wonder site of yours that a rival builds too; '' without one."""
        lines = []
        for mine, rivals in self._races(view):
            count = self._count(view, mine['id'])
            text = 'wonder race: %s #%d, you %d%% with %d Citizen%s' % (
                mine['name'], mine['id'], mine['percent'], count, '' if count == 1 else 's')
            own = None if view.paused else self._finish(mine['id'])
            if own is not None:
                text += ' (done about %s%s)' % (_at(own), ''.join(
                    '; with %d %s' % (count + more, _at(view.t + (own - view.t) * work(count) / work(count + more)))
                    for more in MORE if count))
            for who, percent in rivals.items():
                theirs = None if view.paused else self._finish((who, mine['type_index']))
                text += ' | %s %d%%%s' % (self._nation(view, who), percent,
                                          '' if theirs is None else ' (about %s)' % _at(theirs))
            lines.append(text)
        return '\n'.join(lines)

    @staticmethod
    def _races(view):
        """[(your wonder site, {rival: the percent of their furthest site of it})] for those that have a rival."""
        out = []
        for mine in view.wonders:
            if mine['who'] != view.me:
                continue
            rivals = {}
            for w in view.wonders:
                if w['who'] != view.me and w['type_index'] == mine['type_index']:
                    rivals[w['who']] = max(w['percent'], rivals.get(w['who'], 0))
            if rivals:
                out.append((mine, rivals))
        return out

    @staticmethod
    def _count(view, site):
        return sum(u.get('builds') == (view.me, site) for u in view.units)

    @staticmethod
    def _nation(view, who):
        return view.nations.get(who) or 'player %d' % who

    def _read(self, key, t, percent):
        readings = self._readings.setdefault(key, [])
        if readings and (t < readings[-1][0] or percent < readings[-1][1]):
            readings.clear()                    # another match or another site
        if not readings or t > readings[-1][0]:
            readings.append((t, percent))
        while len(readings) > 2 and readings[1][0] <= t - WINDOW_S:
            del readings[0]

    def _finish(self, key):
        """The game time it would be done at; None without a pace."""
        readings = self._readings.get(key)
        if not readings:
            return None
        (t0, p0), (t, percent) = readings[0], readings[-1]
        if t - t0 < APART_S or percent <= p0:
            return None
        return t + (100 - percent) * (t - t0) / (percent - p0)
