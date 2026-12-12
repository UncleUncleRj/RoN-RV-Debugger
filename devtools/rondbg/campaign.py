"""Play-by-Wire on the Conquer the World map: the campaign op (`campaign VERB ...`), a mixin of Daemon.

The strategic map is single-player state changed in place (no CommandPackage). Every act here is the click the person
would make: hooks/campaign.js runs the click's own gates at the moment of the call, replays the UI state the click
writes, and calls the function the click calls, as a deferred call (hooks/deferred-calls.js), so a window the act opens
(a Yes/No question, the wonder or card choice, the negotiation window) pumps and is answered by the next deferred call
(`modal --press`, or `campaign pick`). The panel's buttons (Next Turn / Start, the card purchase) are pressed by the
engine as `modal --press` presses them. docs/research/wire-ctw.md has the engine facts; addresses below are stock VAs.
"""
import struct
import time

from campaignmap import CG_REF, WINDOW_HINTS, _i, _u, read_view
from campaignplan import VERBS, plan
from campaigntext import filtered_view, map_lines, result_lines, view_lines

# Names other modules and the tests read as campaign.<name>; they live in the files named.
from campaignmap import (CONSTANTS_REF, GOODTYPES, G_CARD_TYPES, G_COUNTRIES, G_LEADERS, G_LEADER_N, G_NODES, G_NODE_N,
                         G_WIN, L_BYTES, L_TRIBE, L_VASSAL, MODAL_COUNT, MODAL_STACK, TYPES, WINDOW_MODAL, map_up,
                         phase)
from campaignplan import find_army, find_card, find_nation, find_node
from campaigntext import rewards
from common import IMAGE_BASE

# the functions the clicks call (hooks/campaign.js), by the map's names
FUNCS = {
    'drop_piece': '?drop_piece@ConquestPieces@@QAEHHHHH@Z',                        # 0x007AD6C0
    'can_drop_army': '?can_drop_army@ConquestNode@@QAEHHHH@Z',                     # 0x007A6540
    'play_strategic_card': '?play_strategic_card@ConquestGame@@QAEXHHH@Z',         # 0x0078F3C0
    'set_card_targets': '?set_card_targets@ConquestGame@@QAEHHHPAV?$SimpleArray@H@@@Z',   # 0x00791310
    'add_army': '?add_army@ConquestPieces@@QAEXHH@Z',                              # 0x007AE6A0
    'remove_army': '?remove_army@ConquestPieces@@QAEXH@Z',                         # 0x007AE8E0
    'find_links': '?find_available_links@ConquestGame@@QAEHHH@Z',                  # 0x00794D80
    'need_new_armies': '?need_new_armies@ConquestLeader@@QAEHXZ',                  # 0x007A01E0
    'has_army': '?has_army@ConquestNode@@QAEHXZ',                                  # 0x007A6410
    'can_buy_infra': '?can_buy_infra@ConquestLeader@@QAEHH@Z',                     # 0x007A1770
    'get_build_cost': '?get_build_cost@ConquestLeader@@QAEHH@Z',                   # 0x007A1B30
    'buy_build': '?buy_build@ConquestLeader@@QAEHH@Z',                             # 0x007A0260
    'propose_buy_territory': '?propose_buy_territory@ConquestLeader@@QAEHHH@Z',    # 0x007A0800
    'propose_buy_vassal': '?propose_buy_vassal@ConquestLeader@@QAEHH@Z',           # 0x007A03C0
    'propose_peace': '?propose_peace@ConquestLeader@@QAEHH@Z',                     # 0x007A0C20
    'declare_war': '?declare_war@ConquestLeader@@QAEHHH@Z',                        # 0x007A1110
    'negotiate_exec': '?exec@ConquestNegotiateWin@@QAEHHPAVScriptConquestDiploOffer@@@Z',   # 0x00751F00
    'can_buy_nuke': '?can_buy_nuke@ConquestLeader@@QAEHH@Z',                       # 0x007A1550
    'buy_nuke': '?buy_nuke@ConquestLeader@@QAEHH@Z',                               # 0x007A15E0
    'iface_clicked': '?on_button_clicked@ConquestIFace@@UAEXABVString@@@Z',        # 0x00762830
    'diplo_clicked': '?on_button_clicked@ConquestDiploWin@@UAEXABVString@@@Z',     # 0x00748B30
    'pick_clicked': '?on_button_clicked@ConquestPickCardWin@@UAEXABVString@@@Z',   # 0x00758270
    'wonder_clicked': '?on_button_clicked@ConquestWonderWin@@UAEXABVString@@@Z',   # 0x0075B1D0
    'card_spot': '?on_spot_left_click@ConquestCardWin@@UAEHHHPAU?$RectTemplate@F@@@Z',           # 0x00746E70
    'card_spot_double': '?on_spot_left_double_click@ConquestCardWin@@UAEHHHPAU?$RectTemplate@F@@@Z',   # 0x00746DA0
    'right_click': '?on_right_click@ConquestWin@@UAEXHH@Z',                        # 0x00779B20
}

WAIT_MAX_S = 120


# -- the map in text ---------------------------------------------------------------------------------------------------
def find_control(g, root, name, limit=3000):
    """The visible window named name under root (depth first, as windows.controls walks), as a windows-style record
    with addr, class, name and disabled; None when absent or hidden."""
    import windows
    ctx = g.ctx()
    seen = [0]

    def walk(p, depth):
        if seen[0] >= limit or depth > 10:
            return None
        seen[0] += 1
        try:
            head = g.read(p, 0x150)
        except Exception:
            return None
        flags = _u(head, windows.W_FLAGS)
        if not flags & windows.VISIBLE:
            return None
        if depth and windows._text(ctx, p + windows.W_NAME) == name:
            return {'addr': p, 'class': windows._class(ctx, p), 'name': name,
                    'disabled': bool(flags & windows.DISABLED)}
        n = _i(head, windows.W_CHILDREN + 4)
        data = _u(head, windows.W_CHILDREN + 0x10)
        if data and 0 < n <= 400:
            for c in struct.unpack('<%dI' % n, g.read(data, 4 * n)):
                if c:
                    hit = walk(c, depth + 1)
                    if hit:
                        return hit
        return None
    return walk(root, 0)


# -- the op ------------------------------------------------------------------------------------------------------------
class CampaignOps:
    """Daemon mixin: op_campaign."""

    def _ctw_fns(self, g):
        cache = getattr(self, '_ctw_fn_cache', None)
        if cache and cache[0] is g.sym:
            return cache[1]
        fns = {k: g.sym.addr(v) for k, v in FUNCS.items()}
        self._ctw_fn_cache = (g.sym, fns)
        return fns

    def _ctw_view(self, g, neighbors='armies'):
        v = read_view(g, neighbors)
        if v is None:
            raise RuntimeError('no campaign map is up (ctw starts a campaign; after a battle the map comes back by '
                               'itself)')
        return v

    def _ctw_run(self, g, kind, args, label, wait_s=3.0):
        """Queue one deferred call (hooks/deferred-calls.js) and wait until it ran: -> (state, modal class now).
        A call that opened a window stays 'running' inside it: returned at once, the window named."""
        import ctw
        from rules import input_allowed
        st = g.rpc.status()
        ok, why = input_allowed(st.get('mp'), False)
        if not ok:
            raise RuntimeError(why)
        win0 = ctw.modal_window(g)[1]
        d = g.job('defer', dict(args, kind=kind), 5000)
        end, s = time.time() + wait_s, {'state': 'queued'}
        while time.time() < end:
            s = g.job('defer_state', {'id': d['id']}, 5000)
            if s['state'] == 'error':
                raise RuntimeError('%s: %s' % (label, s['error']))
            if s['state'] == 'done':
                break
            if s['state'] == 'running':
                name, addr = ctw.modal_window(g)
                if addr and addr != win0:
                    break
            time.sleep(0.05)
        if s['state'] == 'queued':
            g.job('defer_state', {'id': d['id'], 'cancel': True}, 5000)
            raise RuntimeError('%s: the call did not run in %d s (the game did not run its timer: is it loading or '
                               'stuck?); nothing was done' % (label, wait_s))
        g.info['played'] = True
        return s, ctw.modal_window(g)[0]

    def op_campaign(self, verb='show', what=None, to=None, max=40, timeout=30):
        """The Conquer the World map by the engine (Play-by-Wire): read it, and act as the clicks do (campaign.py)."""
        g = self._game()
        verb = (verb or 'show').lower().replace('_', '-')
        filtered = getattr(self._tl, 'mode', 'run') == 'filtered'
        if verb not in VERBS:
            raise ValueError('unknown campaign verb %r: %s' % (verb, ', '.join(VERBS)))
        if verb in ('show', 'map', 'wait'):
            if verb == 'wait':
                end = time.time() + min(float(timeout or 30), WAIT_MAX_S)
                v = self._ctw_view(g)
                while v['phase'] == 'busy' and time.time() < end:
                    time.sleep(0.5)
                    v = read_view(g)
                    if v is None:
                        return {'phase': None, 'lines': ['the campaign map is gone (a battle started, or the campaign '
                                                         'ended): state and look tell what is up']}
            else:
                v = self._ctw_view(g, 'all' if verb == 'map' else 'armies')
            shown = filtered_view(v) if filtered else v
            lines = map_lines(shown, filtered, int(max or 200)) if verb == 'map' else view_lines(shown, filtered)
            if verb == 'wait' and v['phase'] == 'busy':
                lines.insert(0, 'still the other nations\' turn after %d s' % min(float(timeout or 30), WAIT_MAX_S))
            return {'phase': v['phase'], 'window': (v['window'] or {}).get('class'), 'picking': v['picking'],
                    'lines': lines}
        t0 = time.time()
        v = self._ctw_view(g)
        p = plan(verb, what, to, v)
        if p['kind'] == 'press':
            rec = find_control(g, v['win'], p['button'])
            if not rec:
                raise RuntimeError('%s: the panel shows no %s button now' % (p['label'], p['button']))
            if rec['disabled']:
                raise RuntimeError('%s: the %s button is disabled (dimmed)' % (p['label'], p['button']))
            s, now = self._ctw_run(g, 'press', {'btn': rec['addr'], 'root': v['win']}, p['label'])
            res, ok = {}, True
            lines = ['%s: pressed by the engine (no mouse)' % p['label']]
        else:
            if p.get('pause'):
                time.sleep(0.4)             # ConquestCardWin ignores a click within 350 ms of a double click
            args = dict(p['args'], fn=self._ctw_fns(g), cg=g.sym.addr(CG_REF))
            s, now = self._ctw_run(g, p['kind'], args, p['label'])
            res = s.get('result') or {}
            after = None
            try:
                after = read_view(g)
            except Exception:
                after = None
            lines, ok = result_lines(verb, p['label'], dict(res, piece=p['args'].get('piece')), after)
        waits = s['state'] == 'running'
        if waits:
            lines[0] = '%s: the engine made the click (no mouse)' % p['label']
            hint = WINDOW_HINTS.get(now, 'modal reads it, modal --press answers it')
            lines.append('the game asks: %s is up (%s); the act finishes when it is answered' % (now, hint))
        elif now and now != 'ConquestWin':
            lines.append('window up now: %s (%s)' % (now, WINDOW_HINTS.get(now, 'modal reads it, modal --press '
                                                                             'answers it')))
        result = {'verb': verb, 'label': p['label'], 'waiting': waits, 'modal': now, 'frame': s.get('frame'),
                  'result': res}
        if not ok:
            raise RuntimeError('; '.join(lines))
        self._record('campaign', {'verb': verb, 'what': what, 'to': to}, dict(result, lines=lines[:3]), t0,
                     s.get('frame'))
        return dict(result, lines=lines)
