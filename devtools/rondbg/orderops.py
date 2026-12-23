"""OrderOps: orders as the game's own player commands: `order` (with its reads before and after) and `army`.

`order` plans the commands in orders.py (refused in one line, before anything is sent, when a player could not give
them), sends each as the 'order' job (hooks/orders.js), lets the turn run (online two turns), then reads back what
the engine did: the units' order lists, a building's queue count, or a named state read. `army` is its short form
for sending your units to a tile (move, attack-to, patrol); another seat's units and explore go through the game's
script functions instead.
"""
import struct
import time

import buttons
import planpause
import planpickunits
from cameraops import FOLLOW_S
from leaderdata import (LEADERS_VA, LEADER_BYTES, LEAD_POP, LEAD_POP_CAP, POP_LIMITS_DATA, POP_LIMIT_BYTES,
                        POP_LIMIT_INDEX, POP_LIMIT_VALUE, cap_line)
from orderturns import in_turn
from takeops import TakeOps


class OrderOps(TakeOps):
    @in_turn
    def op_army(self, order, x, y, ids=None, who=None, type=None, idle=False, take=None):
        """Your units to tile (x, y): move, attack-to or patrol as the game's own player commands (a short form of
        order: Play-by-Wire, solo and online, the run not altered; solo the camera then follows them). ids: these unit ids
        (default every military unit of yours; who = your own seat is the same). who (another seat's units) and
        explore have no player command: they
        go through the game's script functions (unit_*_order), only on Play-by-Wire (on In sight your own units
        only) and in single player, and mark the run altered. take: instead of ids, which of your units, by
        description (planpickunits)."""
        import units
        o = str(order).lower()
        if o not in units.ORDERS:
            raise ValueError('order is one of %s' % ', '.join(units.ORDERS))
        if take is not None:
            take = planpickunits.read_take(o, True, take, ids, type, idle)
        if who is not None:
            try:
                seat = int(who)
            except (ValueError, TypeError):
                raise ValueError('who is a player number, not %r' % (who,))
            try:
                mine = self._me(self._game())
            except Exception:
                mine = None         # your player unknown: the script path decides (and refuses on In sight)
            if seat == mine:
                who = None          # your own seat: the player commands (the run not altered), as without who
        if take is not None:
            if who is not None:
                raise ValueError('take picks among your own units, not those of who=%s' % who)
            g = self._game()
            ids, words = self._take_units(g, self._me(g), {'army': True, 'order': o, 'x': x, 'y': y}, take)
            out = self.op_army(o, x, y, ids=ids)
            return dict(out, took=ids, lines=[words] + out['lines'])
        if who is None and o != 'explore':
            verb = {'move': 'move', 'attack-to': 'attack', 'patrol': 'patrol'}[o]
            if not ids or type or idle:
                import orders
                g = self._game()
                me = self._me(g)
                pool = self._units_of(g, me)
                if ids:
                    rs = orders.refs(self._expand_ids(g, ids), me)
                    foreign = ['%d:%d' % r for r in rs if r[0] != me]
                    if foreign:
                        raise ValueError('not your unit: %s (army orders only your own units)' % ', '.join(foreign))
                    want = {oid for _w, oid in rs}
                    pool = [u for u in pool if u['id'] in want]
                elif not type:
                    pool = [u for u in pool if u['military']]
                if type:
                    key = str(type).strip().lower()
                    pool = [u for u in pool if key in str(u.get('type', '')).lower()]
                if idle:
                    flags = self._idle_flags(g, me, [u['id'] for u in pool])
                    pool = [u for u in pool if flags.get(u['id'])]
                ids = [u['id'] for u in pool]
                if not ids:
                    if type or idle:
                        raise RuntimeError('no units of yours match%s%s' % (' type %r' % type if type else '',
                                                                           ' and idle' if idle else ''))
                    raise RuntimeError('player %d has no military units to order' % me)
            return self.op_order(verb, ids=ids, x=x, y=y)
        return self._army_script(o, x, y, ids, who)

    def _army_script(self, order, x, y, ids=None, who=None):
        """army through the script functions (unit_move_order & co.): another seat's units, or explore."""
        import units
        fn = units.ORDERS[order]
        g = self._game()
        if g.rpc.status().get('mp'):
            raise RuntimeError('refused: this is a multiplayer game (script orders run on this machine only)')
        me = self._me(g) if who is None else int(who)
        if self._limited():
            # In sight: script orders for your own units only (they act, so the tiles need not be explored)
            import sightlimits
            mine = self._limit_me(g, 'army')
            if me != mine:
                raise RuntimeError(sightlimits.refusal('army', "ordering another seat's units is refused; your "
                                                       'player is %d' % mine))
        if ids:
            pick = [int(str(i).lstrip('#'))
                    for i in (ids if isinstance(ids, (list, tuple)) else str(ids).replace(',', ' ').split())]
        else:
            pick = [u['id'] for u in self._units_of(g, me) if u['military']]
        if not pick:
            raise RuntimeError('player %d has no military units to order' % me)
        done, failed = [], []
        self._tl.orders_checked = True          # each call is fn(your player, a unit id, x, y): yours by its player
        try:
            for uid in pick:
                try:
                    self.op_eval('%s(%d, %d, %d, %d)' % (fn, me, uid, int(x), int(y)), allow_sim=True)
                    done.append(uid)
                except Exception as e:
                    failed.append('%d (%s)' % (uid, e))
        finally:
            self._tl.orders_checked = False
        if not done:
            raise RuntimeError('%s: no unit was ordered: %s' % (order, ', '.join(failed[:5])))
        if who is None:
            self._plan_ordered(set(done), self._frame_now())
        lines = ['%s to tile (%d, %d) by script: %d unit(s) ordered (the run is marked altered)%s' % (
            order, int(x), int(y), len(done), '; failed: ' + ', '.join(failed[:5]) if failed else '')]
        if order != 'explore' and self._orders_follow():
            # what was just sent is where the action is: the camera follows these units (camera --follow off); not
            # a scout sent exploring, which the person does not want followed around the map
            self._set_follow(me, pick)
            lines.append('the camera follows them (every %g s; "camera --follow off" stops it)' % FOLLOW_S)
        return {'ordered': len(done), 'sent': done, 'failed': failed, 'lines': lines}

    # -- orders: the game's own player commands (orders.py, hooks/orders.js) --------------------------------------
    def _order_world(self, g, me, insight):
        """orders.GameWorld over this daemon: the running game as orders.plan asks it."""
        import orders
        return orders.GameWorld(self, g, me, insight)

    def _order_reads(self, g, me, jobs, before=None):
        """What the engine did with the orders, by pure reads (no game function): for units the order list
        (UnitData +0xC8 OrderList: +0xD8 length, +0xDC head_node; the node's +0x8 UnitOrder *, its class by its
        vtable); for buildings the queue count (BuildData::queued, +0x82). before: {id: queued} read before."""
        import units
        from common import to_live, to_va
        leader = me - 1
        try:
            objs = struct.unpack('<I', g.read(to_live(units.OBJECTS_REF, g.base), 4))[0]
            arr = struct.unpack('<I', g.read(objs + 0x14 + 0x1C * leader, 4))[0]
        except Exception:
            return []
        out = []
        for job in jobs:
            ids = job.get('sent') or ([job['object']] if job.get('object') is not None else job['ids'])
            for oid in ids:
                try:
                    p = struct.unpack('<I', g.read(arr + 4 * oid, 4))[0]
                    if job['kind'] == 'building':
                        q = g.read(p + 0x82, 1)[0] if p else None
                        out.append({'id': oid, 'queued_before': (before or {}).get(oid), 'queued': q})
                        continue
                    n, head = struct.unpack('<iI', g.read(p + 0xD8, 8))
                    first = order = None
                    if n > 0 and head:
                        order = struct.unpack('<I', g.read(head + 8, 4))[0]
                        vt = struct.unpack('<I', g.read(order, 4))[0] if order else 0
                        first = self.sym.vtable_class(to_va(vt, g.base)) if vt else None
                    rec = {'id': oid, 'orders': max(n, 0), 'first': first, 'ptr': order}
                    if before is not None and job['kind'] == 'unit':
                        rec['was'] = before.get(oid)        # the same read before the command (took_order)
                    out.append(rec)
                except Exception:
                    continue
        return out

    @in_turn
    def op_order(self, verb, ids=None, x=None, y=None, target=None, type=None, count=1, stance=None, slot=None,
                 queue=False, siege=False, button=None, on=False, off=False, city=None, angle=None, name=None,
                 unfinished=False, take=None):
        """One order as the game's own player command (CommandManager::issue_*, the same bytes a click sends), on the
        game thread, without the selection, the camera or the interface mode (solo, a move, attack or patrol of
        military units then starts the camera follow: _follow_order). ids: your units or buildings (as units
        prints them; PLAYER:ID for another's, which is refused). target: an id of yours or PLAYER:ID. x, y: a tile.
        type: a unit, building or tech name. take: instead of ids, which units, by description (planpickunits); the
        reply's took names them. Refused in one line, before anything is sent, when a player could not
        give it. unfinished: a disband that cancels only a construction site. Online it waits for the turn the command
        lands in. The run is not marked altered."""
        import orders
        if take is not None:
            take = planpickunits.read_take(str(verb or '').strip().lower(), False, take, ids)
        g = self._game()
        st = g.rpc.status()
        if not st.get('playing'):
            raise RuntimeError('no match is playing')
        me = self._me(g)
        group = self._one_group(ids)                 # an order to one @NAME: the group's last order
        ids = self._expand_ids(g, ids)
        insight = getattr(self, 'sight', 'insight') != 'engine'      # fail closed: unknown counts as In sight
        world = self._order_world(g, me, insight)
        args = {'ids': ids, 'x': x, 'y': y, 'target': target, 'type': type, 'count': count, 'stance': stance,
                'slot': slot, 'queue': queue, 'siege': siege, 'on': on, 'off': off, 'angle': angle,
                'unfinished': unfinished}
        pre, stock0 = [], None
        if str(verb or '').strip().lower() == 'build' and type is not None:
            now = self._menu_name(g, me, type)
            if now:
                pre.append('%s is %s here' % (type, now))
                type = args['type'] = now
        if str(verb or '').strip().lower() in ('signal', 'rename'):          # diplomacy.ORDER_VERBS: leader commands
            return self._leader_order(g, st, me, str(verb).strip().lower(), args, world, name)
        if str(verb or '').strip().lower() == 'build' and target is None and x is None and y is None and \
                (city is not None or self._founds(g, type)):
            spot = self.op_sites(type, city=city, max=1)
            if not spot['sites']:
                raise ValueError('build %s: %s' % (type, '; '.join(spot['lines'])))
            args['x'], args['y'] = spot['sites'][0]['tile']
            pre.append('site (%d, %d) from sites (%s)' % (args['x'], args['y'], spot['lines'][0]))
        took = None
        if take is not None:
            asked = {'verb': str(verb).strip().lower(), 'x': args['x'], 'y': args['y'], 'target': target,
                     'count': count if count != 1 else None}
            took, words = self._take_units(g, me, asked, take)
            ids = args['ids'] = took
            pre.insert(0, words)
        if str(verb or '').strip().lower() == 'use':
            jobs, pre = self._plan_use(g, me, args, world, button, on, off)
            if not jobs:
                return {'sent': [], 'commands': 0, 'verb': 'use', 'lines': pre}
            stock0 = self._stock(g, me) if jobs[0]['verb'] in ('buy', 'sell') else None
        else:
            jobs = orders.plan(verb, me, args, world)
        # the ground before the move: an order whose straight way crosses an enemy defence's reach is sent with a
        # WARNING line (docs/board.md, 4), never refused
        warn = self._board_warning(g, me, jobs[0]['verb'], ids, args['x'], args['y'], target) if jobs else None
        t0 = time.time()
        before = {}
        # jobs with a 'read' are judged by that field (orders.state_outcome); 'noread' ones (the second command of a
        # pair, a building's recall) by nothing; the rest by their order lists or queue counts
        plain = [j for j in jobs if not j.get('read') and not j.get('noread')]
        if plain and plain[0]['kind'] == 'building' and plain[0]['verb'] in ('train', 'research', 'unqueue'):
            before = {r['id']: r['queued'] for r in self._order_reads(g, me, plain)}
        elif plain and plain[0]['kind'] == 'unit' and plain[0]['verb'] not in orders.NOT_READ_BACK:
            # each unit's order list before (its length, first order and that order's class): after the turn, a unit
            # still on the same first order did not take the new one, so a Citizen that keeps gathering after the
            # game dropped its build is not counted as having taken the order
            before = {r['id']: {'orders': r.get('orders'), 'ptr': r.get('ptr'), 'first': r.get('first')}
                      for r in self._order_reads(g, me, plain)}
        state0 = self._state_reads(world, jobs)
        tname = world.type_name(jobs[0]['type']) if jobs[0]['type'] is not None else None
        if jobs[0]['verb'] == 'research' and jobs[0]['type'] is not None:
            tname = self.tech_label(g, jobs[0]['type'], me - 1) or tname     # as the player sees it now
        lines, results = list(pre), []
        for job in jobs:
            lines += list(job.get('notes') or [])
        for job in jobs:
            end = time.time() + orders.RETRY_S
            while True:
                res = g.job(orders.JOB, orders.job_args(job, me - 1, st.get('mp')), orders.JOB_MS)
                if res.get('refused') != 'package_full' or time.time() >= end:
                    break
                time.sleep(0.03)                # the package empties at the turn: the next pass solo
            job['sent'] = res.get('sent') or []
            if not res.get('accepted'):
                full = [c['target'] for c in job['checks'] if c['check'] == 'full']
                obj = full[0] if full else job['object']
                if obj is None and job.get('target'):
                    obj = 'building %d' % job['target'][1]
                why = orders.refusal(res.get('refused') or 'not_accepted', tname, obj, res,
                                     self._refusal_needs(g, res.get('refused'), job['type'], me - 1))
                if res.get('refused') == 'researched':
                    why += self.tech_next(g, job['type'], me - 1)
                if job.get('independent'):          # order use on several buildings: each on its own
                    lines.append('#%s: %s' % (' '.join(str(i) for i in job['ids'] or [job['object']]), why))
                    continue
                if not results:
                    raise RuntimeError(why)
                lines.append('%s (the rest was sent: %d of %d commands)' % (why, len(results), len(jobs)))
                break
            results.append((job, res))
            lines.append(orders.sent_line(job, res, tname))
        if not results:
            raise RuntimeError('; '.join(lines[len(pre):]) or 'nothing was sent')
        g.info['played'] = True        # run.json: this run received player commands (not "altered")
        frame = results[0][1].get('frame')
        first = jobs[0]
        build = (first['type'], tname, *first['tile']) if first['verb'] == 'build' and first['tile'] and \
            first['type'] is not None else None
        self._plan_ordered({i for j, r in results for i in [*(j['ids'] or ()), *(r.get('sent') or ())]}, frame,
                           planpause.joins({'verb': verb, 'target': target}, me), build)
        wait = None
        if st.get('mp'):
            wait = self._order_wait(g, results[-1][1].get('frame') or st.get('frame') or 0)
        else:
            self._settle(g)            # solo: the package runs in this pass's CommandManager::process_turn
        sent_plain = [j for j, _r in results if not j.get('read') and not j.get('noread')]
        outs = []
        if sent_plain:
            outs.append(orders.outcome_line(sent_plain[0]['verb'], self._order_reads(g, me, sent_plain, before)))
        outs += self._state_outcomes(world, [j for j, _r in results], state0)
        if not outs:
            outs.append('the engine: sent (%s is not read back)' % jobs[0]['verb'])
        outcome = '; '.join(outs).replace('; the engine: ', '; ')
        if ': nothing' in outcome:
            # the package's verdict, so a live failure tells "sent and dropped by the game" from "never sent"
            outcome += ' [package: %s]' % ', '.join('%s, grew %s bytes' % (
                'accepted' if r.get('accepted') else r.get('refused'), r.get('grew')) for _j, r in results)
        if jobs[0]['verb'] in ('buy', 'sell'):
            outcome = 'the engine: ' + orders.stock_change(stock0, self._stock(g, me))
        elif jobs[0]['verb'] == 'endless':
            now = self._endless_states(g, me, [i for j, _r in results for i in j['ids']])
            outcome = 'the engine: endless queue now %s' % ', '.join(
                '#%d %s' % (i, 'on' if v else 'off' if v is not None else '?') for i, v in now.items())
        if group:
            self._group_orders_of(g)[group] = {'verb': jobs[0]['verb'], 'x': args['x'], 'y': args['y'],
                                               'target': target, 'frame': frame}
        follow = None if ': nothing' in outcome else self._follow_order(g, st, me, jobs[0]['verb'], ids)
        lines.append(outcome + ('; ' + follow if follow else ''))
        if warn:
            lines.append(warn)
        if self._board_live(st):
            self._board_kick()            # scan the ground the units now move on
        if jobs[0]['verb'] == 'train':
            cap = self._population_cap_line(g, me)
            if cap:
                lines.append(cap)
        if st.get('paused'):
            lines.append('  (the game is paused: the command ran; the units act after resume)')
        if wait:
            lines.append('  order wait: the match did not move in %.1f s (waiting on another player?)' % (
                wait['ms'] / 1000.0) if wait['stalled'] else
                '  order wait: ran %d of %d frames (two turns) in %d ms' % (wait['ran'], wait['frames'], wait['ms']))
        sent = [i for _j, r in results for i in (r.get('sent') or [])]
        # grew: bytes each command added to the package (group 3 + 2n, or 3 for a repeat, + the command): the live
        # check of the layout (docs/research/orders.md, Live probes)
        result = {'sent': sent, 'frame': frame, 'commands': len(results), 'verb': jobs[0]['verb'],
                  'grew': [r.get('grew') for _j, r in results]}
        if wait:
            result['order_wait'] = wait
        if took is not None:
            result['took'] = took
        self._record('order', dict(args, verb=verb), dict(result, lines=lines[:3]), t0, frame)
        return dict(result, lines=lines)

    def _refusal_needs(self, g, code, index, who):
        """What research would lift the refusal, '' when none would or it cannot be told."""
        if code == 'avail' and index is not None:
            return self.tech_needs(g, index, who)[0]
        return self.city_needs(g, who) if code == 'city_limit' else ''

    @staticmethod
    def _state_reads(world, jobs):
        """{(read, id): value} for the jobs with a 'read' (orders.STATE_READS), by GameWorld.state (pure reads)."""
        out = {}
        for job in jobs:
            name = job.get('read')
            if name:
                for oid in job['ids'] or [job['object']]:
                    out[(name, oid)] = world.state(name, oid)
        return out

    @staticmethod
    def _state_outcomes(world, jobs, before):
        """One line per read kind, from the reads before and after (orders.state_outcome)."""
        groups = {}
        for job in jobs:
            name = job.get('read')
            if name:
                g = groups.setdefault(name, {'want': job.get('want'), 'rows': []})
                for oid in job['ids'] or [job['object']]:
                    g['rows'].append({'id': oid, 'before': before.get((name, oid)), 'after': world.state(name, oid)})
        import orders
        return [orders.state_outcome(name, g['rows'], g['want']) for name, g in groups.items()]

    def _plan_use(self, g, me, args, world, button, on, off):
        """order use: the buttons `options` reads now for these ids, the one the name matches, and the jobs that press
        it (orders.plan_use). -> (jobs, lines said before sending). Several buildings: one job each (a refusal for one
        does not stop the others); a Market trade once for the player; the endless queue only where it differs."""
        import orders
        text = buttons.norm(button or '')
        if not text:
            raise ValueError('order use: name the button, as options prints it (order use IDS "<name>")')
        if on and off:
            raise ValueError('order use: --on or --off, not both')
        groups = self._option_groups(g, me, args.get('ids'))
        res = self._options_job(g, me, groups)
        jobs, pre = [], []
        if text in ('endless', 'endless queue', 'infinite', 'infinite queue'):
            if not (on or off):
                raise ValueError('order use endless: say --on or --off (the command toggles, so the state is asked '
                                 'first)')
            want = bool(on)
            for grp in res.get('groups') or []:
                bid = grp['ids'][0]
                if not groups[0]['buildings'] or grp.get('endless') is None:
                    pre.append('#%d: no endless queue (it queues nothing)' % bid)
                elif grp['endless'] == want:
                    pre.append('#%d: endless queue already %s' % (bid, 'on' if want else 'off'))
                elif want and not grp.get('queued'):
                    # BuildData::can_infinite: a training building with a unit in its queue (docs/research/buttons.md)
                    pre.append('#%d: the endless queue needs a unit in its queue: train one first, then turn it on'
                               % bid)
                else:
                    extra = buttons.endless_extra_line(bid, grp.get('queued'), want)
                    if extra:
                        pre.append(extra)
                    for j in orders.plan_endless(me, dict(args, ids=str(bid)), world, want):
                        jobs.append(dict(j, independent=True))
            if not jobs and len(groups) == 1 and 'needs a unit' in pre[-1]:
                raise ValueError(pre[-1])
            return jobs, pre
        market_done = False
        found = []
        for grp in res.get('groups') or []:
            named = self._named_buttons(g, grp.get('entries') or [])
            e, cands = buttons.match(text, named)
            if e is None:
                shut = self.trade_needs(g, me - 1) if text.split()[0] in ('buy', 'sell') else ''
                if shut:
                    raise ValueError('order use: %s' % shut)
                ids = ' '.join(str(i) for i in grp['ids'][:12])
                if len(groups) == 1:
                    raise ValueError('order use: no button %r on %s; %s: %s' % (
                        button, ids, 'did you mean' if cands else 'its buttons', '; '.join(cands[:12]) or 'none'))
                pre.append('#%s: no button %r (%s)' % (ids, button, '; '.join(cands[:6]) or 'no buttons'))
                continue
            found.append(e)
            if e['code'] in buttons.BUY_CODES | buttons.SELL_CODES:
                if market_done:
                    continue
                market_done = True
            gargs = dict(args, ids=' '.join(str(i) for i in grp['ids']))
            try:
                for j in orders.plan_use(e, me, gargs, world):
                    jobs.append(dict(j, independent=len(groups) > 1))
            except ValueError as ex:
                if len(groups) == 1:
                    raise
                pre.append('#%s: %s' % (grp['ids'][0], ex))
        if not jobs and not found:
            raise ValueError('order use: no button %r on any of them' % button)
        if not jobs:
            raise ValueError('; '.join(pre))
        return jobs, pre

    def _stock(self, g, me):
        """Your treasury: the leader's +0x6EB8 words xor 0x8221 (as can_pay_cost reads them), or None."""
        from orders import LEADERS_VA, LEADER_BYTES, STOCK_OFF, STOCK_KEY
        try:
            live = lambda v: v - 0x400000 + g.base          # noqa: E731
            ptr = struct.unpack('<I', g.read(live(LEADERS_VA + (me - 1) * LEADER_BYTES) + STOCK_OFF, 4))[0]
            return [struct.unpack('<i', g.read(ptr + 4 * r, 4))[0] ^ STOCK_KEY for r in range(6)]
        except Exception:
            return None

    def _endless_states(self, g, me, ids):
        """{building id: True/False/None}: WallData::build_masks (+0x60) & INFINITE, read from the object table."""
        import units
        from common import to_live
        out = {}
        try:
            objs = struct.unpack('<I', g.read(to_live(units.OBJECTS_REF, g.base), 4))[0]
            arr = struct.unpack('<I', g.read(objs + 0x14 + 0x1C * (me - 1), 4))[0]
        except Exception:
            return {i: None for i in ids}
        for i in ids:
            try:
                p = struct.unpack('<I', g.read(arr + 4 * i, 4))[0]
                out[i] = bool(struct.unpack('<H', g.read(p + 0x60, 2))[0] & 0x40) if p else None
            except Exception:
                out[i] = None
        return out

    def _population_cap_line(self, g, me):
        """After a train order: at the population cap the queue takes the order and trains nothing (Atlas players.html
        #pop-warnings), so say it. The game's limit: pop_limits (an Array at 0x00E80030 - 0x10, 0x58-byte entries,
        +0x3C the number) at GameInfo::pop_limit (game+0x31), as Build::do_queue reads it."""
        try:
            live = lambda v: v - 0x400000 + g.base          # noqa: E731
            raw = g.read(live(LEADERS_VA + (me - 1) * LEADER_BYTES) + LEAD_POP_CAP, LEAD_POP + 4 - LEAD_POP_CAP)
            cap = struct.unpack_from('<i', raw, 0)[0]
            pop = struct.unpack_from('<i', raw, LEAD_POP - LEAD_POP_CAP)[0]
        except Exception:
            return None
        game_max = None
        try:
            idx = g.read(live(g.sym.addr('?game@@3VGame@@A')) + POP_LIMIT_INDEX, 1)[0]
            arr = struct.unpack('<I', g.read(live(POP_LIMITS_DATA), 4))[0]
            game_max = struct.unpack('<i', g.read(arr + idx * POP_LIMIT_BYTES + POP_LIMIT_VALUE, 4))[0]
        except Exception:
            pass
        return cap_line(pop, cap, game_max)
