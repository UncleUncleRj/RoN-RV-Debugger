"""CameraOps: where the view looks: `camera`, and the follow thread that keeps units in view after a move order.

The camera moves only the view, through the script functions move_camera / jump_camera / center_camera_on, for the
person watching the viewer. In single player an order that sends military units somewhere starts the follow: a
thread that moves the camera to their centre every FOLLOW_S seconds until they are gone or the follow is stopped.
Orders the plan's runner sends start none: plancamera.py shows the action while a plan runs, and keeps still while
anybody else moves the view (_camera_touched).
"""
import time

from paths import read_number

FOLLOW_S = 5.0          # the camera follow: how often it moves to the units it follows
FOLLOW_MIN_TILES = 3    # ... when their centre has moved at least this far
# orders that send units somewhere start the follow on their military units, as script army orders do: without it
# the camera stands still through a whole battle. Never on the scout line (the person does not want a scout
# followed around the map), whose names are Data\unitrules.xml's <NAME>s
FOLLOW_VERBS = ('move', 'attack', 'patrol', 'advance')
SCOUT_TYPES = ('Scout', 'Explorer', 'Commando', 'Special Forces')


class CameraOps:
    _camera_clock = staticmethod(time.monotonic)
    _camera_touch = None                # (when, by whom) somebody else last moved the view

    # -- the camera: where the person watching the viewer looks -----------------------------------------
    def _camera_touched(self, by):
        """Somebody moved the view, or is about to work on what it shows: 'agent', 'follow' or 'person'."""
        self._camera_touch = self._camera_clock(), by

    def _camera_spot(self, g):
        """The game's camera position, rounded, in the game's own units (not tiles)."""
        ctx = g.ctx()
        return (round(read_number(ctx, 'MiscAccess::camera.loc_x')),
                round(read_number(ctx, 'MiscAccess::camera.loc_y')))

    def _orders_follow(self):
        """Whether the order being sent starts the follow: not after camera --follow off, and not an order of the
        plan's runner (source 'plan'), which would hold the view on one army while the agent sleeps."""
        return getattr(self, '_follow_auto', True) and getattr(self, 'source', None) != 'plan'

    def _follow_order(self, g, st, me, verb, ids):
        """After an order that sends units somewhere (FOLLOW_VERBS): the camera follows the military units among
        them (not the scout line), for the person watching. Not online (camera is refused there), nor when
        _orders_follow says no. -> the line to add, or None."""
        if verb not in FOLLOW_VERBS or st.get('mp') or not self._orders_follow():
            return None
        try:
            words = ids if isinstance(ids, (list, tuple)) else str(ids or '').replace(',', ' ').split()
            want = set()
            for w in words:
                who, _, oid = str(w).rpartition(':')            # PLAYER:ID: yours only
                if not who or int(who) == me:
                    want.add(int(oid))
            pick = [u['id'] for u in self._units_of(g, me)
                    if u['id'] in want and u['military'] and u.get('type') not in SCOUT_TYPES]
        except Exception:
            return None
        if not pick:
            return None
        self._set_follow(me, pick)
        return 'the camera follows them (every %g s; "camera --follow off" stops it)' % FOLLOW_S

    def op_camera(self, x=None, y=None, unit=None, who=None, follow=None, jump=False):
        """Move the view (not the game): to tile (x, y), onto unit id `unit`, or follow units every few
        seconds (follow: "army" = your military units, "off", or unit ids). For the person watching the viewer;
        the agent needs no picture for it. Through the script functions move_camera / jump_camera /
        center_camera_on, which change only the view. Orders that send military units somewhere (order move /
        attack / patrol / advance, army move / attack-to / patrol, army --who) start or restart the follow in single
        player; army explore and the scout line do not (_follow_order)."""
        g = self._game()
        me = self._me(g) if who is None else int(who)
        lines = []
        if follow is not None:
            f = str(follow).strip().lower()
            if f in ('off', 'none', 'stop'):
                self._follow = None
                self._follow_auto = False
                lines.append('camera follow off (orders no longer start it; "camera --follow army" again)')
            else:
                self._follow_auto = True
                if f in ('army', 'military', 'on'):
                    ids = [u['id'] for u in self._units_of(g, me) if u['military']]
                else:
                    ids = [int(i) for i in str(self._expand_ids(g, f)).replace(',', ' ').split()]
                if not ids:
                    raise RuntimeError('nothing to follow: player %d has no such units' % me)
                self._set_follow(me, ids)
                lines.append('the camera follows %d unit(s) every %g s' % (len(ids), FOLLOW_S))
        if (unit is not None or x is not None) and follow is None and getattr(self, '_follow', None):
            # looking somewhere on purpose: the follow pauses until the next order that sends military units
            self._follow = None
            lines.append('camera follow paused (the next order that sends military units, or --follow army, starts it again)')
        if unit is not None or x is not None:
            self._camera_touched('agent')
        if unit is not None:
            self.op_eval('center_camera_on(%d, %d)' % (me, int(unit)))
            lines.append('camera on unit %d of player %d' % (int(unit), me))
        elif x is not None and y is not None:
            self.op_eval('%s(%d, %d)' % ('jump_camera' if jump else 'move_camera', int(x), int(y)))
            lines.append('camera %s to tile (%d, %d)' % ('jumped' if jump else 'moving', int(x), int(y)))
        if not lines:
            raise ValueError('camera wants x and y, --unit, or --follow army|off|ids')
        return {'lines': lines}

    def _set_follow(self, who, ids):
        """Follow these units of player who (from 1) from now on; starts the follow thread when none runs."""
        import threading
        self._follow = {'who': who, 'ids': list(ids), 'last': None}
        self._camera_touched('follow')
        t = getattr(self, '_follow_thread', None)
        if not t or not t.is_alive():
            self._follow_thread = threading.Thread(target=self._follow_loop, name='camera-follow', daemon=True)
            self._follow_thread.start()

    def _follow_loop(self):
        """The follow thread: every FOLLOW_S seconds during a match, move the camera to the followed units' centre
        when it has moved FOLLOW_MIN_TILES or more; stop following when none of them is left."""
        while not getattr(self, 'exiting', False):
            time.sleep(FOLLOW_S)
            f = getattr(self, '_follow', None)
            g = self.game
            if not f or not g or not g.alive() or not g.rpc:
                continue
            try:
                if not g.rpc.status().get('playing'):
                    continue
                us = [u for u in self._units_of(g, f['who']) if u['id'] in set(f['ids'])]
                if not us:
                    self._follow = None             # all gone (dead, or a new match): stop following
                    continue
                cx = sum(u['x'] for u in us) / len(us)
                cy = sum(u['y'] for u in us) / len(us)
                last = f['last']
                if last and abs(cx - last[0]) < FOLLOW_MIN_TILES and abs(cy - last[1]) < FOLLOW_MIN_TILES:
                    continue
                self._camera_touched('follow')
                self.op_eval('move_camera(%d, %d)' % (int(cx), int(cy)))
                f['last'] = (cx, cy)
            except Exception:
                continue
