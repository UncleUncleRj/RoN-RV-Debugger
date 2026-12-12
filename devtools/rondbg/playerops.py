"""PlayerOps: the players: which seat is yours, the roster from setup rows and leader records, and `state`.

`_seat` is the one read of the local player (its setup slot and its leader), and `_me` numbers it from 1 as the
script functions do. `players` reads every leader in play from the leader records and the setup's rows (the
offsets and the arithmetic are in leaderdata.py); `state` shows them, held to In sight when the request is
filtered.
"""
import struct

import sight
from interfaceops import MODES
from leaderdata import (AGES, AGE_KEY, CAT_CIVIL, CONSTANTS_REF, GAMEC_REF, GAME_PLAYERS, GAME_SPEED_OFF,
                        GAME_STYLE, GAME_TEAM_GAME, GATHER_HANDICAP, GATHER_RATE_OFF, INCOME_KEY, INCOME_OFF,
                        LEADERS_VA, LEADER_BLOCK, LEADER_BYTES, LEAD_CITIES, LEAD_COUNTS, LEAD_DIPLOS,
                        LEAD_FLAGS, LEAD_POP, LEAD_POP_CAP, LEAD_SCORE, LEAD_TEAM_COLOR, LEAD_TRIBE,
                        MIL_FIRST, MIL_TYPES, NO_TEAM, PLAYER_BYTES, PLAYER_FLAGS, PLAYER_NAME, PLAYER_TEAM,
                        PLAYER_WHO, RATE_KEY, RES, STYLE_TEAM_DIPLOMACY, TEAMS, TEAM_COLORS_VA,
                        TEAM_COLOR_BYTES, TEAM_COLOR_IFACE, TECH_KEY, TECH_LINES, TECH_OFF, TREASURY_KEY,
                        TURBO_RESOURCES, UNITTYPES_REF, income_per_minute, score_text, setup_row,
                        shared_view, team_scores, treasury_line)


class PlayerOps:
    @staticmethod
    def _seat(g):
        """(slot, leader) of the local player. slot: MiscAccess::console.play (Console +0x2A0), an index into the
        setup's GameInfo::player[] (and the selection lists, Atlas hud.html); leader: that slot's Player::who
        (+0x33), the colour slot that indexes the leader records, the object table and the "player N" numbering.
        They differ whenever the colours are not in seat order (a Random Quick Match, New battle's colour
        choice). Every read of the local player goes through here. Raises RuntimeError when unreadable."""
        from paths import evaluate, read_number
        ctx = g.ctx()
        slot = read_number(ctx, 'MiscAccess::console.play')
        if not 0 <= slot < 8:
            raise RuntimeError('the local player cannot be read (console.play %d)' % slot)
        who = g.read(evaluate(ctx, GAME_PLAYERS).addr + slot * PLAYER_BYTES + PLAYER_WHO, 1)[0]
        if who > 7:
            raise RuntimeError('the local player cannot be read (setup slot %d names leader %d)' % (slot, who))
        return slot, who

    def _me(self, g):
        """Your player number as state and the script functions count them (from 1): your leader (_seat) + 1
        (ScenarioFuncSet orders index their tables with who - 1)."""
        return self._seat(g)[1] + 1

    def op_state(self):
        """The match in game terms: time, pause, and each player's age, treasury and income, read from the
        leader records the Atlas documents (players.html#leaders, #encoded)."""
        g = self._game()
        st = g.rpc.status()
        frame = st.get('frame', 0)
        secs = max(frame, 0) // 15
        players = self.players(g) if st.get('playing') else []
        filtered = self._filtered()
        if filtered:
            players = sight.filter_players(players, self._me(g)) if players else []
        state = {'frame': frame, 'game_time': '%d:%02d' % (secs // 60, secs % 60), 'playing': bool(st.get('playing')),
                 'paused': st.get('paused'), 'mp': st.get('mp'), 'modal': st.get('modal'), 'players': players}
        where = ('PAUSED' if st.get('paused') else 'playing') if st.get('playing') else 'menu / not in a match'
        window = '  a modal window is open' if st.get('modal') else ''
        if not st.get('playing') and self._on_ctw_map():
            # the map is the game's own modal window (ConquestWin), not a pop-up: only a window over it is one
            import campaign
            try:
                v = campaign.read_view(g)
            except Exception:
                v = None
            where = 'on the Conquer the World map, no battle'
            window = ('  a window over the map is open: %s (%s)' % (v['window']['class'], v['window']['hint'])
                      if v and v['phase'] == 'window' else '')
        lines = ['frame %d (game time %s)  %s%s' % (frame, state['game_time'], where, window)]
        if st.get('playing'):
            ui = self._ui(g)
            state['interface'] = {k: ui.get(k) for k in ('mode', 'selected', 'camera')}
            if 'error' not in ui:
                lines.append('interface: %s, %d selected, camera at %s ("panel" lists the command buttons)' % (
                    MODES.get(ui['mode'], 'mode %s' % ui['mode']), ui['selected'], ui['camera']))
            lines += self.ally_lines(frame)         # RON Revived's ally requests still open, armies waiting
        for p in players:
            who = ', '.join(x for x in (p['name'], p['nation'], 'human' if p['human'] else 'computer',
                                        'you' if p['you'] else '', 'DEFEATED' if p['defeated'] else '') if x)
            lines.append('player %d  %s' % (p['player'], who))
            lines.append('   %s Age, %s' % (p['age'], score_text(p)))
            if p.get('shared'):
                continue                # In sight: another player's own records are not shown
            mark = '' if p['you'] else sight.ENGINE     # what In sight would hide
            lines.append(mark + '   %d %s, %s military unit%s; techs %s' % (
                p['cities'], 'city' if p['cities'] == 1 else 'cities',
                '?' if p['military'] is None else p['military'], '' if p['military'] == 1 else 's',
                ' '.join('%s %d' % (k, v) for k, v in p['techs'].items())))
            if p.get('pop_cap'):
                # the population against its cap (LeaderData::check_population): at the cap a queue takes orders
                # but trains nothing, which reads like "too few resources" without this line
                lines.append(mark + '   population %d of %d%s' % (p['pop'], p['pop_cap'], (
                    ': AT THE CAP, nothing more trains until it rises (Military research at the Library, '
                    "up to the game's Population limit)"
                    if p['pop'] >= p['pop_cap'] else '')))
            lines.append(mark + '   ' + treasury_line(p))
        try:
            import ctw
            camp = ctw.summary(g)
        except Exception:
            camp = None
        if camp:
            shared = ctw.shared_summary(camp)
            state['ctw'] = shared if filtered else camp
            lines += (ctw.summary_lines(shared) if filtered
                      else sight.mark(ctw.summary_lines(camp), ctw.summary_lines(shared)))
        return {'state': state, 'lines': lines}

    # -- the players, as the viewer's roster and state show them ------------------------------------
    def players(self, g, shared=False, calls=True):
        """Every player in the match: lobby slot, team, colour, name, nation (and its tribe index, for the flag), human,
        agent or computer, age, score, treasury and income, cities,
        military units and the four Library lines, read from the leader records (Atlas players.html#leaders,
        #encoded) and the setup's player slots (#names). Per-run facts (the military unit types, nation
        names, player names) are read once and kept. shared: only what the game shows every player
        (shared_view), for a multiplayer game. calls False: memory reads only, no game call (the income per minute
        only when its terms were already read; the multiplayer debug mode's match.txt)."""
        rows = self._players(g, calls)
        return shared_view(rows) if shared else rows

    def _income_terms(self, g, ask=True):
        """(GATHER_RATE, {leader: gather handicap}, turbo, speed) for this match, asked once per run (the 'income'
        job calls LeaderData::get_gather_handicap and Game::is_turbo_resources), or None when they cannot be read.
        ask False: only the terms already read (no game call), else None."""
        key = (g.pid, str(g.run))
        cache = getattr(self, '_income_cache', None)
        if cache and cache[0] == key:
            return cache[1]
        if not ask:
            return None
        terms = None
        try:
            live = lambda v: v - 0x400000 + g.base          # noqa: E731
            consts = struct.unpack('<I', g.read(live(CONSTANTS_REF), 4))[0]
            game = struct.unpack('<I', g.read(live(GAMEC_REF), 4))[0]
            rate = struct.unpack('<i', g.read(consts + GATHER_RATE_OFF, 4))[0]
            speed = g.read(game + GAME_SPEED_OFF, 1)[0]
            res = g.job('income', {'leaders_va': LEADERS_VA, 'leader_bytes': LEADER_BYTES, 'gamec_ref': GAMEC_REF,
                                   'fn': {'handicap': GATHER_HANDICAP, 'turbo': TURBO_RESOURCES}}, 5000)
            terms = (rate, {int(k): v for k, v in (res.get('handicap') or {}).items()}, bool(res.get('turbo')), speed)
        except Exception:
            terms = None
        if terms and terms[1]:
            self._income_cache = (key, terms)       # a failed or empty read is asked again next time
        return terms

    def _per_minute(self, g, who, words, calls=True):
        """{resource: income per minute} of leader who from its six income words; None without the match's terms."""
        terms = self._income_terms(g, ask=calls)
        if not terms or who not in terms[1]:
            return None
        rate, hcap, turbo, speed = terms
        return {RES[r]: income_per_minute(words[r], rate, hcap[who], turbo, speed, r) for r in range(6)}

    def _players(self, g, calls=True):
        """The rows players() returns, one per leader in play. The run's military unit types and nation names are
        read once and kept in _roster with the player names."""
        u32 = lambda b, o: struct.unpack_from('<I', b, o)[0]   # noqa: E731
        s32 = lambda x: x - (1 << 32) if x & 0x80000000 else x  # noqa: E731
        live = lambda v: v - 0x400000 + g.base          # noqa: E731
        cache = getattr(self, '_roster', None)
        if not cache or cache['key'] != (g.pid, str(g.run)):
            cache = self._roster = {'key': (g.pid, str(g.run)), 'military': None, 'nations': None, 'names': {}}
        if cache['military'] is None:
            cache['military'] = self._military_types(g)
        if cache['nations'] is None:
            cache['nations'] = self._nation_names()
        mil = cache['military']
        ctx = g.ctx()
        try:
            from paths import evaluate
            slots = g.read(evaluate(ctx, GAME_PLAYERS).addr, 8 * PLAYER_BYTES)
        except Exception:
            slots = None
        try:
            colours = g.read(live(TEAM_COLORS_VA), 8 * TEAM_COLOR_BYTES)
        except Exception:
            colours = None
        try:
            me = self._seat(g)[1]       # your leader: no row is 'you' when it cannot be read
            cache['me'] = me            # kept for readers that make no game call (the ally requests, allyops.py)
        except Exception:
            me = None
        out = []
        scores = {}                     # who: (flags, score, diplos) of every leader in play, for the team scores
        for who in range(8):
            lead = live(LEADERS_VA + who * LEADER_BYTES)
            try:
                head = g.read(lead, LEAD_CITIES + 4)
                flags = u32(head, LEAD_FLAGS)
                if not flags & 1:
                    continue
                scores[who] = (flags, s32(u32(head, LEAD_SCORE)),
                               struct.unpack_from('<8i', head, LEAD_DIPLOS))
                blk = u32(g.read(lead + LEADER_BLOCK, 4), 0)
                raw = g.read(blk, 0xF8) if blk else None
            except MemoryError:
                continue
            if not raw:
                continue
            age = u32(raw, 0xDC) ^ AGE_KEY
            if age > 7:
                continue
            treasury = {RES[r]: s32(u32(raw, 4 * r) ^ TREASURY_KEY) for r in range(6)}
            rate = {RES[r]: round(s32(u32(raw, 0x64 + 4 * r) ^ RATE_KEY) / 16) for r in range(6)}
            per_min = self._per_minute(g, who, [s32(u32(raw, INCOME_OFF + 4 * r) ^ INCOME_KEY) for r in range(6)],
                                       calls)
            techs = {TECH_LINES[i]: s32(u32(raw, TECH_OFF + 4 * i) ^ TECH_KEY) for i in range(4)}
            military = None
            if mil:
                try:
                    counts = struct.unpack('<%dH' % MIL_TYPES, g.read(lead + LEAD_COUNTS, 2 * MIL_TYPES))
                    military = sum(c for c, m in zip(counts, mil) if m)
                except MemoryError:
                    military = None
            tribe = u32(head, LEAD_TRIBE)
            try:
                pops = g.read(lead + LEAD_POP_CAP, LEAD_POP + 4 - LEAD_POP_CAP)
                pop, pop_cap = s32(u32(pops, LEAD_POP - LEAD_POP_CAP)), s32(u32(pops, 0))
            except MemoryError:
                pop = pop_cap = None
            nations = cache['nations'] or []
            row = setup_row(slots, who)
            team = None
            if row is not None:
                t = slots[row * PLAYER_BYTES + PLAYER_TEAM]
                team = t + 1 if t < TEAMS else 0
            colour = None
            if colours:
                try:
                    index = g.read(lead + LEAD_TEAM_COLOR, 1)[0]
                except MemoryError:
                    index = who
                if index >= len(colours) // TEAM_COLOR_BYTES:
                    index = who
                c = index * TEAM_COLOR_BYTES + TEAM_COLOR_IFACE
                colour = '#%02x%02x%02x' % tuple(colours[c:c + 3])
            # leader record 0 is the game's (and the scripts') player 1: population(1) = its population. slot: the
            # player's row in the lobby from 1, which the Players strip follows; team 1-4, 0 no team, None unread
            out.append({'player': who + 1, 'leader': who, 'slot': row + 1 if row is not None else None,
                        'team': team, 'colour': colour, 'tribe': tribe if 0 <= tribe < 0x100 else None,
                        'name': self._player_name(g, ctx, slots, who, cache),
                        'nation': nations[tribe] if 0 <= tribe < len(nations) else None,
                        'human': bool(flags & 4), 'you': me == who, 'defeated': bool(flags & 0x40),
                        'age': AGES[age], 'age_index': age, 'score': scores[who][1],
                        'treasury': treasury, 'rate': rate, 'per_min': per_min,
                        'cities': s32(u32(head, LEAD_CITIES)), 'military': military, 'techs': techs,
                        'pop': pop, 'pop_cap': pop_cap})
        team = self._team_scores(g, slots, scores)
        for r in out:
            r['team_score'] = team.get(r['leader'])
        return out

    def _team_scores(self, g, slots, scores):
        """{leader: team score} in a team game (the score list and the Score victory count it), {} otherwise or when
        the game cannot be read."""
        try:
            game = struct.unpack('<I', g.read(g.base - 0x400000 + GAMEC_REF, 4))[0]
            if not game or not g.read(game + GAME_TEAM_GAME, 1)[0] & 0x80:
                return {}
            no_team = ()
            if g.read(game + GAME_STYLE, 1)[0] == STYLE_TEAM_DIPLOMACY and slots:
                no_team = set()
                for who in scores:
                    row = setup_row(slots, who)
                    if row is not None:
                        rec = slots[row * PLAYER_BYTES:(row + 1) * PLAYER_BYTES]
                        if rec[PLAYER_FLAGS] & 1 and rec[PLAYER_TEAM] == NO_TEAM:
                            no_team.add(who)
            return team_scores(scores, True, no_team)
        except Exception:
            return {}

    def _military_types(self, g):
        """For each of the 0x160 unit types num_military_units walks: True when it counts as military."""
        live = lambda v: v - 0x400000 + g.base          # noqa: E731
        try:
            table = struct.unpack('<I', g.read(live(UNITTYPES_REF), 4))[0]
            lst = struct.unpack('<I', g.read(table + 0x10, 4))[0]
            ptrs = struct.unpack('<%dI' % MIL_TYPES, g.read(lst + 4 * MIL_FIRST, 4 * MIL_TYPES))
            mask = []
            for p in ptrs:
                mask.append(bool(p) and struct.unpack('<i', g.read(p + 0x14, 4))[0] != CAT_CIVIL)
            return mask
        except Exception:
            return None                 # the types are not loaded yet: tried again on the next read

    @staticmethod
    def _nation_names():
        """Nation names by tribe index: the PLAYER#_TRIBE list the game writes into autostart.ini."""
        try:
            from common import USER_DIR
            from settings import get_ini
            v = get_ini((USER_DIR / 'autostart.ini').read_bytes(), 'OPTIONS', 'PLAYER#_TRIBE')
            return [x.strip() for x in v.split(',')] if v else []
        except Exception:
            return []

    @staticmethod
    def _player_name(g, ctx, slots, who, cache):
        """The name of leader who: the setup slot whose who byte names it (as LeaderData::get_name finds it)."""
        if who in cache['names']:
            return cache['names'][who]
        n = setup_row(slots, who)
        if n is None:
            return None
        from paths import string_text
        from paths import evaluate
        try:
            name = string_text(ctx, evaluate(ctx, GAME_PLAYERS).addr + n * PLAYER_BYTES + PLAYER_NAME, 60) or None
        except Exception:
            return None
        if name:
            cache['names'][who] = name
        return name
