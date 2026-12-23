"""PlayCheckOps: the play check's reads, the playcheck tool and the PLAY CHECK block on the agent's replies
(docs/play-check.md). The rules and their checks are playcheck.py.

The reads are your own side only (buildings with their city, units, cities, idle Citizens) plus the rare resources
in your territory: their block's owner is you (WData +0x0F), they are rare (not a base resource such as an oil
patch, not Fish or Whales) and not on water, and with Matrix Vision off only those on explored ground (one sight
job). So the check holds in every combination that lets the agent read; Play-by-LMH with Matrix Vision off gets
the reminders alone.

While a plan runs (planrun.py) the agent sleeps, so its runner makes the check: a broken one wakes the agent and is
part of the report. What a rule at work deals with is left out.
"""
import threading

import playcheck
import roster
import sight
from rules import mode_rule

CARAVAN_LIMIT_VA = 0x006DCA50      # LeaderData::get_caravan_limit(int) (thiscall on the LeaderData)


class PlayCheckOps:
    """The Daemon's play check: op_playcheck, and the PLAY CHECK block and its reminder on the agent's replies."""

    _PLAYCHECK_LOCK = threading.Lock()      # one reply at a time makes a block

    def _play_check_tracker(self, key):
        """The Tracker for one match (GroupOps._match_key): a new match starts again at 1:00."""
        current = getattr(self, '_playcheck', None)       # (match key, Tracker)
        if current is None or current[0] != key:
            current = self._playcheck = (key, playcheck.Tracker())
        return current[1]

    def _play_check_goods(self, g, me, w, filtered, why=None):
        """The rare resources in your territory that Merchants can work, as your player may know them. why: a list
        that gets the sight job's error (then none are returned); with it, unreadable goods raise too."""
        import tiles
        from paths import string_text
        from typeops import TYPE_NAME, TYPE_SHOWN
        reader = tiles.Reader(g.read, g.base)
        ctx = g.ctx()
        names = {}

        def type_name(ptype):
            """A goods type's shown name (else its name), read once per type; '?' when it cannot be read."""
            if ptype not in names:
                try:
                    names[ptype] = string_text(ctx, ptype + TYPE_SHOWN) or string_text(ctx, ptype + TYPE_NAME) or '?'
                except Exception:
                    names[ptype] = '?'
            return names[ptype]
        out = []
        for gd in tiles.goods_list(reader, type_name, strict=why is not None):
            if not playcheck.merchant_good(gd.get('type_index')):
                continue
            tx, ty = int(gd['x']), int(gd['y'])
            if not (0 <= tx < w['tiles_x'] and 0 <= ty < w['tiles_y']):
                continue
            if tiles.block_record(reader, w, tx >> 2, ty >> 2)['who'] != me - 1:     # not your territory
                continue
            if tiles.tile_mask(reader, w, tx, ty) & 0x30 == 0x20:                   # on water
                continue
            out.append(gd)
        if filtered and out:
            _seen, explored, _now, err = sight.check_all(g, me, [], [(int(gd['x']), int(gd['y'])) for gd in out],
                                                         bounds=(w['tiles_x'], w['tiles_y']))
            out = [gd for gd in out if explored.get((int(gd['x']), int(gd['y'])))] if not err else []
            if err and why is not None:
                why.append(err)
        return out

    def _play_check_world(self, g, me, filtered):
        """Everything playcheck.checks needs, read now."""
        w, cities = self._site_world(g, me)
        own = [c for c in cities if c['who'] == me - 1]
        units = self._units_of(g, me)
        citizens = [u['id'] for u in units if u.get('type_index') in playcheck.CITIZEN]
        # a builder with nothing to build is not idle (roster.ready)
        builders = {i for name, ids in list(self._group_store(g).items()) if name.startswith(roster.BUILDERS) for i in list(ids)}
        citizens = [i for i in citizens if i not in builders]
        flags = self._idle_flags(g, me, citizens) if citizens else {}
        return {'me': me, 'buildings': self._own_buildings(g, me), 'units': units, 'cities': own,
                'goods': self._play_check_goods(g, me, w, filtered), 'idle': [i for i in citizens if flags.get(i)],
                'bounds': (w['tiles_x'], w['tiles_y']), 'play': getattr(self, 'play_mode', 'hybrid'),
                'caravan_max': self._caravan_max(g, me)}

    def _caravan_max(self, g, me):
        """The HUD's Caravan maximum: LeaderData::get_caravan_limit(leader, 1), capped at the pairs of your cities
        (Atlas trade-and-transport.html "How many caravans"); a pure read on the game thread. None when it fails."""
        from common import to_live
        from orders import LEADERS_VA, LEADER_BYTES
        try:
            leader = to_live(LEADERS_VA + (me - 1) * LEADER_BYTES, g.base)
            reply = g.job('call', {'va': CARAVAN_LIMIT_VA, 'types': ['pointer', 'int'], 'values': [hex(leader), 1],
                                   'ret': 'int', 'conv': 'thiscall'}, 10000)
            limit = int(reply['ret'])
        except Exception:
            return None
        return limit if 0 <= limit <= 99 else None

    def op_playcheck(self):
        """The play check now, in full: each checked rule, holding or broken (with the building, unit or rare
        resource and the fix), then the rules the engine cannot check. The same check comes by itself every 2 game
        minutes as a PLAY CHECK block on your replies."""
        g = self._game()
        status = g.rpc.status()
        if not status.get('playing'):
            raise RuntimeError('no match is playing')
        me = self._me(g)
        filtered = self._filtered()
        world = self._play_check_world(g, me, filtered)
        found = playcheck.checks(world)
        t = int(status.get('frame') or 0) / 15.0
        caravans = (len([u for u in world.get('units') or [] if u.get('type_index') in playcheck.CARAVAN]),
                    world.get('caravan_max'))
        return {'findings': [{k: f[k] for k in ('rule', 'text')} for f in found], 'time': t,
                'caravans': list(caravans), 'lines': playcheck.report_lines(t, found, filtered, caravans)}

    def _play_check_lines(self):
        """The PLAY CHECK block for this reply; none while a plan's runner makes it."""
        runner = self._plan_live()
        if runner is not None and not runner.failing and not self._plan_barred():
            return []
        return self._play_check_block()

    def _play_check_wake(self):
        """For the plan's runner: the broken rules of a check that is due, in one line that wakes the agent and goes
        into its report; None when none is due or nothing new is broken."""
        if not self._play_check_block():
            return None
        feed = self._playcheck[1].feed
        if not feed['items']:
            return None
        return 'PLAY CHECK at %s: %s (game.playcheck() has the fixes; answer it with the reply tool, check=true)' % (
            feed['at'], '; '.join('%s %s' % (i['rule'], i['text']) for i in feed['items']))

    def _play_check_handled(self):
        """The plan's rules at work, whose business the check leaves to them: none that is stuck, and none while the
        orders are held or the runner fails."""
        runner = self._plan_live()
        if runner is None or runner.failing or runner.holding():
            return set()
        book = runner.book          # read without the runner's lock: it may be held through a slow game
        return {name for name in list(book.rules_on) if not getattr(book.said.get(name), 'stuck', '')}

    def _play_check_block(self):
        """The PLAY CHECK block when one is due (at 1:00, then every playcheck.CHECK_S game seconds of a match the
        agent plays); [] otherwise or on any failure (the next try waits for the next check time)."""
        g = getattr(self, 'game', None)
        try:
            if not g or not g.rpc or not g.alive():
                return []
            status = g.rpc.status()
            if not status.get('playing') or self.you_playing():
                return []
            t = int(status.get('frame') or 0) / 15.0
            if not self._PLAYCHECK_LOCK.acquire(blocking=False):
                return []                   # another reply is making the block
        except Exception:
            return []
        try:
            tracker = self._play_check_tracker(self._match_key(g))
            if not tracker.due(t):
                return []
            rule = mode_rule('playcheck', {}, getattr(self, 'play_mode', 'hybrid'), getattr(self, 'sight', 'insight'))
            if rule == 'refused':
                return self._play_check_feed(tracker, tracker.block(
                    t, [], reminders_only=True,
                    why='this Play and Matrix Vision combination does not let the agent read the game',
                    rules=self._play_check_handled()), status)
            try:
                me = self._me(g)
                found = playcheck.checks(self._play_check_world(g, me, rule != 'run'))
            except Exception:
                tracker.skip(t)
                return []
            return self._play_check_feed(tracker, tracker.block(t, found, rules=self._play_check_handled()), status)
        except Exception:
            return []
        finally:
            self._PLAYCHECK_LOCK.release()

    def _play_check_feed(self, tracker, lines, status):
        """The block also goes to the viewer's feed, from the engine (viewer-app/messages.js addCheck), so the person
        sees each check; the agent's answer (reply --check) follows it there."""
        try:
            self.actions.record('engine', 'play_check', tracker.feed, {}, 0, status.get('frame'))
        except Exception:
            pass
        return lines

    def _play_check_remind(self, op):
        """'Please answer the play check at M:SS' on each reply until the agent answers a block that named broken
        rules (not on the reply that answers it, nor once the match is over)."""
        current = getattr(self, '_playcheck', None)
        if op == 'reply' or current is None or not current[1].ask:
            return []
        g = getattr(self, 'game', None)
        try:
            if not g or not g.rpc or not g.alive() or not g.rpc.status().get('playing') \
                    or self._match_key(g) != current[0]:
                return []
        except Exception:
            return []
        line = current[1].remind_line()
        return [line] if line else []

    def _play_check_answer(self):
        """reply --check: the block it answers (M:SS); ValueError when no check came in this match."""
        g = getattr(self, 'game', None)
        current = getattr(self, '_playcheck', None)
        try:
            same = bool(g and g.rpc and g.alive() and current is not None and self._match_key(g) == current[0])
        except Exception:
            same = False
        label = current[1].answer() if same else None
        if not label:
            raise ValueError('no play check has come in this match yet: --check answers the PLAY CHECK block')
        return label
