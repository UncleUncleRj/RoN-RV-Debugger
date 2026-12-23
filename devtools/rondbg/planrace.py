"""planrace.py: a wonder you build while others build it too: how far each is, when each would finish, what more
Citizens would change, and when a rival becomes the faster one.

Pure: it reads plan.Views (wonders, the units' builds, nations) and keeps the readings a pace needs; game time only.
"""
from board import gametime

APART_S = 5.0           # a pace needs two readings at least this far apart
WINDOW_S = 30.0         # and is taken over about this long
STILL_S = 15.0          # a percent that has not risen for this long stands still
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

    def note(self, view, paused=()):
        """Take this view's readings. A paused view gives none. paused: the ids of your sites that stand still because
        you paused them, which is no news."""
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
            for who in rivals if mine['id'] not in paused else ():
                key, race = (mine['id'], who), (mine['id'], (who, mine['type_index']))
                if self._ahead(*race):
                    self._behind.discard(key)
                elif self._ahead(*reversed(race)) and key not in self._behind:
                    self._behind.add(key)
                    own = self._finish(mine['id'])
                    self._news.append('the %s now finish %s before you (about %s, %s)' % (
                        self._nation(view, who), mine['name'], _at(self._finish(race[1])),
                        'yours stands still at %d%%' % mine['percent'] if own is None else 'you about %s' % _at(own)))

    def _ahead(self, one, other):
        """Whether `one` clearly finishes first. The percents are whole numbers, so both may be one off: it counts only
        when `one` with a percent more to go is still before `other` with a percent more built. Of two that are as
        good as even, or without a pace to judge by, neither is ahead."""
        if self._finish(one) is None or self._finish(other) is None and not self._still(other):
            return False
        return self._finish(one, left=1) < self._finish(other, built=1)

    def _still(self, key):
        readings = self._readings[key]
        return readings[-1][0] - readings[0][0] >= STILL_S

    def overtaken(self):
        """The wakes' texts: each rival that has become faster than you, told once until you were ahead again."""
        news, self._news = self._news, []
        return news

    def line(self, view, paused=()):
        """One line for each wonder site of yours that a rival builds too; '' without one. paused: as in note()."""
        lines = []
        for mine, rivals in self._races(view):
            count = self._count(view, mine['id'])
            stands = mine['id'] in paused
            text = 'wonder race: %s #%d, you %d%%%s' % (
                mine['name'], mine['id'], mine['percent'],
                ', paused' if stands else ' with %d Citizen%s' % (count, '' if count == 1 else 's'))
            own = None if view.paused or stands else self._finish(mine['id'])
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

    def _finish(self, key, left=0, built=0):
        """The game time it would be done at, with that many percent more left to build or built since the first
        reading; None without a pace."""
        readings = self._readings.get(key)
        if not readings:
            return None
        (t0, p0), (t, percent) = readings[0], readings[-1]
        if t - t0 < APART_S or percent + built <= p0:
            return None
        return t + (100 - percent + left) * (t - t0) / (percent - p0 + built)
