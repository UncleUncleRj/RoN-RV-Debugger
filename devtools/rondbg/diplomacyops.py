"""DiplomacyOps: battle diplomacy without the mouse, RON Revived's ally requests, and the leader commands.

`diplomacy` reads the Diplomacy panel's state from memory (diplomacy.py) and sends each deal as the game's own
player commands (the 'diplo' job, hooks/diplomacy.js). `diplomacy help P` / `refuse P` answer RON Revived's ally
requests on the mod's own panel, or by order when the panel cannot take a click. `order signal` and `order rename`
are leader commands sent the same way (_leader_order).
"""
import struct
import time


class DiplomacyOps:
    # -- battle diplomacy and the leader commands (diplomacy.py; docs/research/wire-diplomacy.md) --------------------
    def _diplo_snapshot(self, g):
        """diplomacy.snapshot from the running game (pure reads)."""
        import diplomacy

        class Mem:
            def va(self, v, n):
                return g.read(v - 0x400000 + g.base, n)

            def at(self, a, n):
                return g.read(a, n)
        slot, who = self._seat(g)
        return diplomacy.snapshot(Mem(), who, slot)

    def _diplo_send(self, g, st, me, p, allied=False):
        """The 'diplo' job for a plan, retried while the package is full -> the job's result; raises the one-line
        refusal. me: your player (from 1)."""
        import diplomacy
        import gametext
        strings = None
        if any(c['kind'] == 'rename' for c in p['calls']):
            strings = {k: g.sym.addr(gametext.SYMBOLS[k]) for k in diplomacy.STRING_SYMBOLS}
        end = time.time() + 3.0
        while True:
            res = g.job(diplomacy.JOB, diplomacy.job_args(p, me - 1, st.get('mp'), strings, allied),
                        diplomacy.JOB_MS) or {}
            if res.get('refused') != 'package_full' or time.time() >= end:
                break
            time.sleep(0.03)                    # the package empties at the turn: the next pass solo
        if not res.get('ok'):
            raise RuntimeError(diplomacy.refusal(res.get('refused') or 'not_sent', res))
        g.info['played'] = True                 # run.json: player commands, not "altered"
        return res

    def _diplo_wait(self, g, st, res):
        """Let the command run: online the turn it lands in, solo this pass's process_turn. -> the wait or None."""
        if st.get('mp'):
            return self._order_wait(g, res.get('frame') or st.get('frame') or 0)
        self._settle(g)
        return None

    def op_diplomacy(self, verb=None, player=None, peace=False, alliance=False, give=None, ask=None, attack=None,
                     why=None):
        """Battle diplomacy without the mouse. No verb (or show): what your Diplomacy panel shows: each player's stance
        with you, the deals on the table (who proposes what), with Matrix Vision on also the other players'
        stances. Verbs, each the game's own player command (the bytes the panel sends; never its pop-up): war P,
        cancel-alliance P, propose P [peace | alliance] [give 'food=100 ...'] [ask 'wealth=50 ...'] [attack 'Q ...'] (its
        terms, then Propose; gifts alone run at once), accept P, reject P, withdraw P. Refused in one line when the
        player could not do it. The reply says what was sent and, after the turn ran, what the engine did. help P /
        refuse P answer a RON Revived ally request on the mod's panel and need why, the reason (_ally_answer)."""
        import diplomacy
        g = self._game()
        st = g.rpc.status()
        if not st.get('playing'):
            raise RuntimeError('no match is playing')
        insight = getattr(self, 'sight', 'insight') != 'engine'      # fail closed: unknown counts as In sight
        snap = self._diplo_snapshot(g)
        v = str(verb or 'show').strip().lower()
        if v == 'show':
            try:
                names = {r['player']: r for r in self.players(g, shared=True, calls=False) or []}
            except Exception:
                names = {}
            from sight import ENGINE
            return {'lines': diplomacy.describe(snap, names, insight, ENGINE) + self.ally_lines(snap.get('frame'))}
        if v in ('help', 'refuse'):
            return self._ally_answer(v, player, st, why)
        args = {'player': player, 'peace': peace, 'alliance': alliance, 'give': give, 'ask': ask, 'attack': attack}
        p = diplomacy.plan(v, snap, args, insight)
        me = snap['me'] + 1
        t0 = time.time()
        stock0 = snap.get('stock')
        res = self._diplo_send(g, st, me, p, p.get('allied'))
        lines = [diplomacy.sent_line(p, res)]
        wait = self._diplo_wait(g, st, res)
        after = self._diplo_snapshot(g)
        lines.append(diplomacy.outcome(p['verb'], snap, after, p['whom']))
        if p['verb'] in ('propose', 'accept'):
            import orders
            moved = orders.stock_change(stock0, after.get('stock'))
            if not moved.startswith('nothing'):
                lines.append('  your treasury: ' + moved)
        if st.get('paused'):
            lines.append('  (the game is paused: the command waits for the next turn)')
        if wait and wait.get('stalled'):
            lines.append('  order wait: the match did not move in %.1f s (waiting on another player?)' % (
                wait['ms'] / 1000.0))
        result = {'verb': p['verb'], 'player': p['whom'] + 1, 'frame': res.get('frame'),
                  'commands': [c['name'] for c in p['calls']]}
        self._record('diplomacy', {k: v2 for k, v2 in dict(args, verb=v).items() if v2 not in (None, False, '')},
                     dict(result, lines=lines[:3]), t0, res.get('frame'))
        return dict(result, lines=lines)

    def _ally_answer(self, verb, player, st, why=None):
        """diplomacy help P / refuse P: answer RON Revived's ally request from player P (allyask.py) on the mod's own
        panel: a virtual click on its Accept or Decline (allypanel.py), so the mod answers as for a person (the
        tribute or the taunt, its thanks, the panel closed, the request marked answered). P's request must be the
        one the panel shows, the oldest open one. Without the panel (an older RON Revived, a visible run, a
        multiplayer game outside online mode) the answer goes by order, as the panel's would: a joint attack or a
        defence the taunt said to the allies (78 accepts an attack, 80 a defence, 2 declines), resources the amount
        as a gift (help) or nothing (refuse); the mod then keeps showing the request until it runs out. why: the
        reason, required: the agent weighs every request."""
        import allyask
        book = getattr(self, 'ally_asks', None)
        try:
            a = int(str(player).strip().lstrip('#'))
        except ValueError:
            raise ValueError('%s: name the ally that asked: a player number, as the ALLY REQUEST message gives it'
                             % verb)
        q = book.request(a) if book is not None else None
        if q is None:
            raise ValueError("refused: player %d has no RON Revived ally request open for you (they come as ALLY "
                             "REQUEST messages; state lists the open ones)" % a)
        why = ' '.join(str(why or '').split())
        if not why:
            raise ValueError('%s %d: give your reason (--why "..."; MCP why): weigh the request first, what it costs '
                             'you now (your stock, income and next step) against what a stronger ally is worth to '
                             'your team' % (verb, a))
        yes = verb == 'help'
        t0 = time.time()
        g = self._game()
        lines = self._ally_on_panel(g, st, book, a, q, yes)
        if lines is not None:
            frame = self._frame_now()
            book.answered(a, yes, frame)
            if st.get('paused'):
                lines.append('  (the game is paused: the answer goes out with the next turn)')
            self._record('diplomacy', {'verb': verb, 'player': a, 'kind': q['kind'], 'why': why},
                         {'lines': lines[:3]}, t0, frame)
            return {'verb': verb, 'player': a, 'kind': q['kind'], 'on_panel': True, 'lines': lines}
        first = book.first_taunt(a)
        if first is not None:
            raise ValueError("refused: the answer is a taunt, and RON Revived gives a taunt to the oldest open %s "
                             "request: player %d's; answer it first (diplomacy help %d or refuse %d)"
                             % (q['kind'], first, first, first))
        if q['kind'] == 'resources':
            if yes:
                r = self.op_diplomacy('propose', player=a, give='%s=%d' % (q['res'], q['amount']))
                lines = ['help: player %d asked for %d %s; sent as a gift:' % (a, q['amount'], q['res'])] + \
                    r.get('lines', [])
            else:
                lines = ["refuse: nothing is sent (the panel's Decline sends nothing either); player %d's panel "
                         'closes when the request runs out' % a]
        else:
            taunt = allyask.TAUNT_NO if not yes else (
                allyask.TAUNT_COMING if q['kind'] == 'attack' else allyask.TAUNT_HOLD)
            r = self.op_chat(str(taunt), to='allies')
            lines = ['%s: taunt %d said to the allies (%s player %d\'s %s request)' % (
                verb, taunt, 'accepts' if yes else 'declines', a, q['kind'])] + r.get('lines', [])
            if yes and q['kind'] == 'attack':
                x, y = q['tile']
                lines.append('now march: army move %d %d (or attack-to; --ids or @GROUP for part of the army). Its '
                             'army attacks once %d fighting units of yours are within %d tiles of (%d, %d), or after '
                             '%d s' % (x, y, allyask.NEAR_UNITS, allyask.NEAR_TILES, x, y, book.wait_s))
            elif yes:
                lines.append('now send your army to its city under attack: seen %d lists its cities and the enemy '
                             'units near them' % a)
        frame = self._frame_now()
        book.answered(a, yes, frame, on_panel=False)
        lines.append("  RON Revived's panel was not answered (%s): it stays on screen until the request runs out"
                     % (self._ally_panel_why or 'no panel'))
        if st.get('paused'):
            lines.append('  (the game is paused: the answer goes out with the next turn)')
        self._record('diplomacy', {'verb': verb, 'player': a, 'kind': q['kind'], 'why': why}, {'lines': lines[:3]},
                     t0, frame)
        return {'verb': verb, 'player': a, 'kind': q['kind'], 'on_panel': False, 'lines': lines}

    _ally_panel_why = None

    def _ally_on_panel(self, g, st, book, a, q, yes):
        """Answer player a's request on RON Revived's panel -> the reply's lines, or None when the panel cannot take
        it (self._ally_panel_why says why; the caller answers by order). Raises when another request is on the panel
        first, or when the press was made but the mod did not take it (nothing else is sent then: a second answer
        could give twice)."""
        import allyask
        import allypanel
        from common import GAME
        from rules import input_allowed
        self._ally_panel_why = None
        ok, _why = input_allowed(st.get('mp'), getattr(self, 'online', False))
        if not ok:
            self._ally_panel_why = 'a multiplayer game outside online mode takes no clicks'
            return None
        if st.get('mode') == 'visible':
            self._ally_panel_why = 'a visible run takes no virtual clicks'
            return None
        watch = getattr(self, '_ally_watch', None)
        if watch is None:
            watch = self._ally_watch = allypanel.Watch(clock=time.time)
        panel = watch.now(g)
        if panel is None:
            self._ally_panel_why = 'the panel was not found in the game'
            return None
        shows = book.on_panel(self._frame_now())
        if shows is not None and shows != a:
            if book.request(shows) is None:     # answered by order earlier: the mod shows it until it runs out
                self._ally_panel_why = "it still shows player %d's request, answered by order" % shows
                return None
            raise ValueError("refused: RON Revived's panel shows the oldest open request first: player %d's; answer "
                             "it first (diplomacy help %d or refuse %d, with --why)" % (shows, shows, shows))
        end = time.time() + 2.0                 # it shows on the next drawn frame after the request
        while not panel['shown'] and time.time() < end:
            time.sleep(0.1)
            panel = watch.now(g) or panel
        if not panel['shown']:
            self._ally_panel_why = 'the panel is not on screen'
            return None
        log = allyask.log_path(GAME)
        off = allyask.log_size(log)
        seat = self._seat(g)[1] + 1
        button = 'accept' if yes else 'decline'
        res = allypanel.press(g, watch, button,
                              confirm=lambda: allyask.answered_in_log(log, off, a, seat, q['kind'], yes))
        x, y = res['point']
        if not res['closed']:
            raise RuntimeError("pressed %s on RON Revived's panel at (%d, %d), but the mod did not take it (no answer "
                               "line in its log): nothing else was sent; look at the panel and try again"
                               % (button.title(), x, y))
        lines = ["%s: pressed %s on RON Revived's ally request panel at (%d, %d); the mod took it" % (
            'help' if yes else 'refuse', button.title(), x, y)]
        if q['kind'] == 'resources':
            lines.append('  the mod sends player %d the %d %s itself (the game\'s tribute) and the ally thanks you'
                         % (a, q['amount'], q['res']) if yes else
                         '  nothing is sent; the ally says it will manage')
        else:
            taunt = allyask.TAUNT_NO if not yes else (
                allyask.TAUNT_COMING if q['kind'] == 'attack' else allyask.TAUNT_HOLD)
            lines.append('  the mod says taunt %d to the allies (%s player %d\'s %s request)' % (
                taunt, 'accepts' if yes else 'declines', a, q['kind']))
            if yes and q['kind'] == 'attack':
                x, y = q['tile']
                lines.append('now march: army move %d %d (or attack-to; --ids or @GROUP for part of the army). Its '
                             'army attacks once %d fighting units of yours are within %d tiles of (%d, %d), or after '
                             '%d s' % (x, y, allyask.NEAR_UNITS, allyask.NEAR_TILES, x, y, book.wait_s))
            elif yes:
                lines.append('now send your army to its city under attack: seen %d lists its cities and the enemy '
                             'units near them' % a)
        return lines

    def _leader_order(self, g, st, me, verb, args, world, name=None):
        """order signal / order rename: the leader commands that act on the map or a building (diplomacy.py)."""
        import diplomacy
        from paths import string_text
        t0 = time.time()
        if verb == 'signal':
            p = diplomacy.plan_signal(args.get('x'), args.get('y'), world.map_tiles())
            res = self._diplo_send(g, st, me, p)
            lines = ['signal at tile (%d, %d) sent at frame %s: command 0x%02X (players whose chat setting lets it '
                     'through see it on the map)' % (p['tile'] + (res.get('frame'), diplomacy.PING[1]))]
            self._diplo_wait(g, st, res)
            lines.append('the engine: sent (a signal leaves nothing in the game state to read back)')
        else:
            import orders
            refs = orders.refs(args.get('ids'), me)
            if len(refs) != 1:
                raise ValueError('rename: name one of your buildings (ids), the city it stands in takes the name')
            who, oid = refs[0]
            o = world.object(me, oid) if who == me else None
            if o is None or o.get('kind') != 'building':
                raise ValueError('rename: %s is not a building of yours (process_rename_city names the city of the '
                                 'building it is given, so only your own)' % ('%d:%d' % refs[0] if who != me else oid))
            text = diplomacy.check_name(name)
            city = self._building_city(g, me, oid)
            if city is None:
                raise ValueError('rename: building %d stands in no city' % oid)
            ctx = g.ctx()
            old = string_text(ctx, city + diplomacy.CITY_NAME, 60) or '?'
            p = diplomacy.plan_rename(me - 1, oid, text)
            res = self._diplo_send(g, st, me, p)
            lines = ['rename %r -> %r sent at frame %s: command 0x%02X, building %d' % (
                old, text, res.get('frame'), diplomacy.RENAME[1], oid)]
            self._diplo_wait(g, st, res)
            now = string_text(ctx, city + diplomacy.CITY_NAME, 60)
            lines.append('the engine: the city is named %r now' % now if now == text else
                         'the engine: nothing: the city is still named %r' % now)
        if st.get('paused'):
            lines.append('  (the game is paused: the command waits for the next turn)')
        self._record('order', dict({k: v for k, v in args.items() if v not in (None, False, '')}, verb=verb,
                                   **({'name': name} if name else {})), {'lines': lines[:3]}, t0, res.get('frame'))
        return {'sent': [], 'frame': res.get('frame'), 'commands': 1, 'verb': verb, 'lines': lines}

    def _building_city(self, g, me, oid):
        """Your building's city (process_rename_city: the object's +0x72 city index into cities + 0x10 + 0x1C * who)
        -> the CityData address, or None. Only a building (object +8 & 0x20), as process_rename_city requires. The game
        reads +0x72 on what the building's vtable +0xAC returns; read here on the object itself, as +0x3C returns it
        for buildings (SELF_FNS): Live for +0xAC."""
        import diplomacy
        import units
        from common import to_live
        try:
            objs = struct.unpack('<I', g.read(to_live(units.OBJECTS_REF, g.base), 4))[0]
            arr = struct.unpack('<I', g.read(objs + 0x14 + 0x1C * (me - 1), 4))[0]
            p = struct.unpack('<I', g.read(arr + 4 * oid, 4))[0]
            if not p or not g.read(p + 8, 1)[0] & diplomacy.OBJ_BUILDING:
                return None
            idx = struct.unpack('<h', g.read(p + diplomacy.B_CITY, 2))[0]
            if idx < 0:
                return None
            lst = struct.unpack('<I', g.read(to_live(diplomacy.CITIES_VA + 0x10 + 0x1C * (me - 1), g.base), 4))[0]
            c = struct.unpack('<I', g.read(lst + 4 * idx, 4))[0] if lst else 0
            return c or None
        except Exception:
            return None
