"""The raw tools on In sight (sightlimits.py, docs/wire-play.md "The raw tools on In sight"): what goes into eval, get,
watch, set, call, console, trace, results and log and what comes out stays within what the player could see; anything
not classified is refused or hidden; on Engine every tool works as before."""
import json
import struct
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
from daemon import Daemon  # noqa: E402
from paths import Ctx  # noqa: E402
import sightlimits as SL  # noqa: E402
import sightlimits_data as D  # noqa: E402
import test_sight  # noqa: E402
from test_sight import P, S  # noqa: E402

TSV = Path(__file__).resolve().parents[3] / 'docs' / 'research' / 'script-functions-sight.tsv'
LEADERS = S.addr('leaders')
OBJ_TAKE_DAMAGE = S.addr('Object::take_damage')


class World:
    """check_eval's world: seen {(player from 1, id)}, explored {(x, y)}; asked records what was asked."""
    def __init__(self, seen=(), explored=()):
        self.seen, self.expl, self.asked = set(seen), set(explored), []

    def sees(self, who, oid):
        self.asked.append(('obj', who, oid))
        return who == 1 or (who, oid) in self.seen

    def explored(self, x, y):
        self.asked.append(('tile', x, y))
        return (x, y) in self.expl


class Mem:
    """Readable everywhere: zeros, with words put at addresses."""
    def __init__(self):
        self.words = {}

    def read(self, addr, n):
        return b''.join(bytes([self.words.get(addr + i, 0)]) for i in range(n))


class FakeHookRpc(test_sight.FakeRpc):
    def __init__(self):
        super().__init__()
        self.hooks, self.unhooked = [], []

    def hook(self, hid, va, spec):
        self.hooks.append((hid, va, spec))

    def unhook(self, hid):
        self.unhooked.append(hid)
        return 1

    def status(self):
        return dict(super().status(), frames=0)

    def hookcounts(self):
        return {'c1': {'calls': 7, 'done': False}}

    def watch(self, *a):
        self.hooks.append(('watch',) + a)


class RawGame(test_sight.FakeGame):
    """The sight test's game, with the console job, hooks, events and a typed ctx (zeros) for paths."""
    def __init__(self, events=(), **kw):
        super().__init__(**kw)
        self.rpc = FakeHookRpc()
        self.altered = []
        self.events = list(events)
        self.memory = Mem()

    def job(self, kind, args, deadline_ms):
        if kind == 'sees':
            return super().job(kind, args, deadline_ms)
        self.jobs.append((kind, args))
        if kind == 'console':
            return {'ret': 1, 'lines': ['%s -> 7' % args['line']], 'frame': 900}
        return {'ret': 5, 'lines': ['ok'], 'frame': 900}

    def ctx(self):
        return Ctx(S, P, self.memory.read, 0x400000, 0x1000000)

    def events_since(self, start, kinds=None):
        """Every event, as if it came after the hook was placed (the next index stays 0)."""
        return [e for e in self.events if kinds is None or e.get('type') in kinds], 0

    def wait_event(self, pred, timeout):
        return next((e for e in self.events if pred(e)), None)


def daemon(game, sight_mode='insight'):
    d = test_sight.daemon(game, sight_mode)
    p = mock.patch.object(Daemon, '_seat', staticmethod(lambda g: (0, 0)))
    p.start()
    d._patches.append(p)
    return d


class Case(unittest.TestCase):
    def daemon(self, game, sight_mode='insight'):
        d = daemon(game, sight_mode)
        self.addCleanup(lambda: [p.stop() for p in d._patches])
        return d

    def call(self, d, op, args=None):
        return d.handle({'op': op, 'args': dict(args or {})})

    def ok(self, d, op, args=None):
        rep = self.call(d, op, args)
        self.assertTrue(rep['ok'], rep.get('error'))
        return rep['data']

    def refused(self, d, op, args=None, word=None):
        rep = self.call(d, op, args)
        self.assertFalse(rep['ok'], rep.get('data'))
        self.assertTrue(rep['error'].startswith('refused by Sees Through Shroud: off'), rep['error'])
        self.assertNotIn('\n', rep['error'])
        if word:
            self.assertIn(word, rep['error'])
        return rep['error']


class DataTest(unittest.TestCase):
    def test_every_research_row_is_classified(self):
        rows = [ln.split('\t') for ln in TSV.read_text(encoding='utf-8').splitlines()[1:] if ln.strip()]
        self.assertEqual(len(rows), 873)
        self.assertEqual(sum(len(v) for v in D.SCRIPT_FUNCTIONS.values()), 873)
        classes = {r[2] for v in D.SCRIPT_FUNCTIONS.values() for r in v}
        self.assertEqual(classes, {'pure', 'shared', 'own-only', 'own-relation', 'reveals', 'changes-game', 'interface',
                                   'script-state'})

    def test_hand_tables_name_real_functions(self):
        named = D.SEEN_OBJECT_OK | D.OWN_NOARG_OK | D.RETURNS_OTHERS | set(D.RELATION_ME) | D.SCRIPT_STATE_OK | \
            D.EXTRA_REVEALING
        self.assertEqual(sorted(n for n in named if n not in D.SCRIPT_FUNCTIONS), [])

    def test_generated_block_current(self):
        import contextlib
        import io
        import make_sightlimits_data
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(make_sightlimits_data.main(['--check']), 0)
        self.assertIn('873 script functions', out.getvalue())

    def test_brief_tables(self):
        self.assertIn('score', D.SHARED_FUNCTIONS)
        self.assertIn('set_explored', D.REVEALING_FUNCTIONS)
        self.assertEqual(D.PLAYER_ARG['num_units'], ((1,),))
        self.assertEqual(D.OBJECT_ARG['object_health'], (((2, 1),),))
        self.assertEqual(D.TILE_ARG['map_is_land'], (((1, 2),),))
        self.assertIn('reveal', D.REVEALING_CONSOLE)
        self.assertIn('Log', D.AI_LOG_SOURCES)
        self.assertIn('leaders', D.OWN_ROOTS)


class EvalCheckTest(unittest.TestCase):
    def check(self, expr, world=None):
        return SL.check_eval(expr, 1, world or World(seen={(2, 5)}, explored={(3, 4)}))

    def test_eval_other_player_shared_ok(self):
        # what the game shows every player: age, score, name, nation, defeated (get_age takes no player in this
        # build: the shared age reads are age and get_current_age)
        for expr in ('get_current_age(2)', 'age(2)', 'score(3)', 'get_leader_name(2)', 'find_nation(2)',
                     'is_defeated(2)', 'num_players()', 'age(get_console_player())'):
            self.assertIsNone(self.check(expr), expr)

    def test_eval_other_player_private_refused(self):
        for expr in ('num_good_collected(2, "food")', 'get_base_rate(2, "food")', 'num_military_units(2)',
                     'find_idle_citizen(2)', 'population(3)'):
            why = self.check(expr)
            self.assertIsNotNone(why, expr)
            self.assertTrue(why.startswith('refused by Sees Through Shroud: off'), why)
            self.assertIn("own side", why)
        self.assertIsNone(self.check('num_good_collected(1, "food")'))
        self.assertIn('plain number', self.check('population(1 + 1)'))

    def test_eval_unseen_object_refused(self):
        self.assertIsNone(self.check('object_health(2, 5)'))           # seen now: its health bar shows
        self.assertIsNone(self.check('object_position_x(2, 5)'))
        why = self.check('object_health(2, 6)')
        self.assertIn('not in your player', why)
        # a missing object and a hidden one get the same answer
        self.assertEqual(why.replace('6', '#'), self.check('object_health(2, 9999)').replace('9999', '#'))
        self.assertIn('own side', self.check('is_idle(2, 5)'))         # orders are not on the screen
        self.assertIsNone(self.check('is_idle(1, 77)'))                 # your own: any id
        self.assertIsNone(self.check('unit_attack_order(1, 3, 2, 5)'))  # an order on a seen enemy
        self.assertIn('not in your player', self.check('unit_attack_order(1, 3, 2, 6)'))
        self.assertIn('plain number', self.check('object_health(2, find_unit(2, "x"))'))

    def test_eval_tiles_explored(self):
        self.assertIsNone(self.check('map_is_land(3, 4)'))
        self.assertIn('not explored', self.check('map_is_land(9, 9)'))
        self.assertIsNone(self.check('move_camera(9, 9)'))             # a camera place, not a read
        self.assertIn('plain numbers', self.check('territory_owner(3, get_camera_x())'))

    def test_eval_revealing_refused(self):
        for expr in ('set_explored(1)', 'set_explored(1, 3, 4, 5)', 'show_all_map_enable(1)',
                     'add_visibility(1, 2)', 'set_type_line_of_sight("Scout", 99)'):
            self.assertIn('reveals the map', self.check(expr), expr)

    def test_eval_unclassified_refused(self):
        self.assertIn('not classified', self.check('frobnicate(1)'))
        self.assertIn('not classified', self.check('num_units(1, 2, 3)'))      # no such overload
        self.assertIn('not a call', self.check('my_var'))
        self.assertIn('not a call', self.check('population(1) + secret'))
        self.assertIn('one expression', self.check('age(1); set_explored(1)'))
        self.assertIn('no player argument', self.check('get_city_level("Rome")'))
        self.assertIn('another player', self.check('find_target_id(1, 3)'))   # answers with someone else's id
        # every overload that fits must keep to In sight: num_in_group(int who) refuses a string as its player
        self.assertIn('plain number', self.check('num_in_group("raiders")'))

    def test_eval_relations(self):
        self.assertIsNone(self.check('have_war(1, 2)'))
        self.assertIn('no player of yours', self.check('have_war(2, 3)'))
        self.assertIn('no player of yours', self.check('declare_war(2, 3)'))
        self.assertIsNone(self.check('declare_war(1, 3)'))
        self.assertIn('must be you', self.check('any_object_near_build(2, 1, 1, 2000, 5)'))
        self.assertIsNone(self.check('any_object_near_build(1, 1, 1, 2000, 5)'))

    def test_eval_nested_and_strings(self):
        self.assertIsNone(self.check('object_type(1, find_idle_citizen(1))'))
        self.assertIsNone(self.check('num_type(1, "Hoplite (heavy), x")'))
        self.assertIsNone(self.check('0x10 + length("set_explored(2)")'))
        self.assertEqual([c.name for c in SL.parse_calls('a(b(1), "c(2)", d())')], ['a', 'b', 'd'])
        self.assertEqual(SL.parse_calls('a(b(1), "c(2)", d())')[0].args, ['b(1)', '"c(2)"', 'd()'])

    def test_static_checks_before_the_sight(self):
        w = World(seen={(2, 5)})
        SL.check_eval('object_health(2, 5) + frobnicate()', 1, w)
        self.assertEqual(w.asked, [])                                   # refused before anything was asked
        self.assertIn('cannot be read', SL.check_eval('object_health(2, 5)', 1, None))


class PathCheckTest(unittest.TestCase):
    def test_paths(self):
        ok = ('leaders.list[0].who', 'leaders.list[0].num_units[3]', 'leaders.list[0].score', 'game.frame',
              'game.info.map_size', 'game.info.player[3]',
              'game.info.player[2].name', 'turn_control.turn_length', 'MiscAccess::console.play', 'Window::modal')
        for p in ok:
            self.assertIsNone(SL.check_path(p, 1, slot=3), p)
        bad = ('leaders.list[1].who', 'leaders.list', 'leaders', 'leaders.list[0]', 'leaders.list[0][1]',
               'leaders.list[0].other_team_terr', 'leaders.list[0].invaders', 'leaders.list[0].incoming',
               'leaders.list[0].attacked_by', 'leaders.list[0].reg_wars', 'leaders.list[0].strong',
               'leaders.list[0].diplos', 'leaders.list[0].data_encrypted', 'game', 'game.info', 'game.info.seed',
               'game.info.player[2]', 'game.info.player[2].synced_clicks', 'game.on_team', 'game.balance',
               'GameAccess::obj_base', 'MiscAccess::command_manager', 'MiscAccess::stat_win', 'world')
        for p in bad:
            self.assertTrue(str(SL.check_path(p, 1, slot=3)).startswith('refused by Sees Through Shroud'), p)
        self.assertIn('computer', SL.check_path('leaders.list[0].other_team_terr', 1))
        self.assertIsNone(SL.check_path('leaders.list[0]', 1, record_ok=True))        # call's this only
        self.assertIsNotNone(SL.check_path('leaders.list[1]', 1, record_ok=True))
        self.assertEqual(sorted(m for m in D.LEADER_MEMBERS if not any(n == m for _o, n, _t, _w in
                                                                         P.flat_members('LeaderData'))), [])

    def test_target_follows_no_pointer(self):
        g = RawGame()
        self.assertIsNone(SL.check_target(g.ctx(), 'leaders.list[0].who', 1)[0])
        self.assertIn("another player's record", SL.check_target(g.ctx(), 'leaders.list[0].who', 2)[0])
        # MiscAccess::console is a reference: the root itself may be followed, a pointer member past it may not
        for i, b in enumerate(struct.pack('<I', 0x500000)):
            g.memory.words[S.addr('MiscAccess::console') + i] = b
        self.assertIsNone(SL.check_target(g.ctx(), 'MiscAccess::console.play', 1)[0])
        ptr = next(n for _o, n, t, _w in P.flat_members('Console') if t.kind == 'ptr' and t.target.kind == 'class')
        why = SL.check_target(g.ctx(), 'MiscAccess::console.%s.x' % ptr, 1)[0]
        self.assertIn('follows a pointer', why)
        self.assertIn('follows a pointer', SL.check_target(g.ctx(), 'Window::modal[1]', 1)[0])


class OpsTest(Case):
    def test_eval_through_handle(self):
        d = self.daemon(RawGame(visible={(1, 5): (True, None)}))
        self.ok(d, 'eval', {'expr': 'get_current_age(2)'})
        self.refused(d, 'eval', {'expr': 'num_military_units(2)'}, 'own side')
        self.refused(d, 'eval', {'expr': 'object_health(2, 6)'}, 'not in your player')
        self.ok(d, 'eval', {'expr': 'object_health(2, 5)', 'allow_sim': True})
        self.refused(d, 'eval', {'expr': 'show_all_map_enable(1)', 'allow_sim': True}, 'reveals the map')

    def test_get_own_ok_other_refused(self):
        d = self.daemon(RawGame())
        self.ok(d, 'get', {'path': 'leaders.list[0].who'})
        self.ok(d, 'dump', {'path': 'game.frame'})
        self.refused(d, 'get', {'path': 'leaders.list[0]'}, 'name a member')                 # the whole record
        self.refused(d, 'dump', {'path': 'leaders.list[0].other_team_terr'}, 'not classified')
        self.refused(d, 'watch', {'path': 'leaders.list[0].attacked_by'}, 'not classified')
        self.refused(d, 'get', {'path': 'leaders.list[1].who'}, "another player's record")
        self.refused(d, 'get', {'path': 'game.info.seed'})
        self.refused(d, 'watch', {'path': 'leaders.list[1].who'}, "another player's record")
        g = d.game
        self.refused(d, 'set', {'path': 'leaders.list[1].who', 'value': 3, 'allow_write': True})
        self.ok(d, 'set', {'path': 'leaders.list[0].who', 'value': 0, 'allow_write': True})
        self.assertEqual([k for k, _a in g.jobs], ['write'])
        self.assertTrue(g.altered)
        rep = self.call(d, 'set', {'path': 'leaders.list[0].who', 'value': 0})      # writes still need allow_write
        self.assertIn('allow-write', rep['error'])

    def test_get_raw_address_refused(self):
        d = self.daemon(RawGame())
        for p in ('va:0xE37EC0', '@0x12345678', 'va:0xE37EC0:Game'):
            self.refused(d, 'get', {'path': p}, 'raw addresses')
        self.refused(d, 'watch', {'path': 'va:0xE38410'}, 'raw addresses')

    def test_call_own_record_only(self):
        d = self.daemon(RawGame())
        self.ok(d, 'call', {'fn': 'Leader::can_pay', 'values': ['leaders.list[0]', '5'], 'allow_write': True})
        call = [a for k, a in d.game.jobs if k == 'call'][0]
        self.assertEqual(int(str(call['values'][0]), 16), LEADERS)
        self.refused(d, 'call', {'fn': 'Leader::can_pay', 'values': ['leaders.list[1]', '5'], 'allow_write': True},
                     "another player's record")
        self.refused(d, 'call', {'fn': 'Leader::can_pay', 'values': ['0xE3A390', '5'], 'allow_write': True},
                     'named path')
        self.refused(d, 'call', {'fn': 'Leader::can_pay', 'values': ['game.frame', '5'], 'allow_write': True},
                     'not a Leader')
        self.refused(d, 'call', {'fn': 'Leader::make_this', 'values': ['leaders.list[0]', '5'], 'allow_write': True},
                     'not classified')
        self.refused(d, 'call', {'fn': 'Leader::can_pay', 'values': ['leaders.list[0].who', '5'],
                                 'allow_write': True}, 'not a Leader')

    def test_console_reveal_refused_go_ok(self):
        d = self.daemon(RawGame())
        self.ok(d, 'console', {'line': 'go'})
        self.refused(d, 'console', {'line': 'reveal', 'allow_sim': True}, 'reveals the map')
        self.refused(d, 'console', {'line': 'be 2', 'allow_sim': True}, 'another player')
        self.refused(d, 'console', {'line': 'eval set_explored(1)', 'allow_sim': True}, 'eval tool')
        self.refused(d, 'console', {'line': 'frobnicate', 'allow_sim': True}, 'not classified')
        self.ok(d, 'console', {'line': 'tech on', 'allow_sim': True})
        # object commands: an id reaches any object, seen or not; only the selection form runs
        for line in ('die 6,2', 'die 1,1', 'die 6', 'damage 6,2 -50', 'die'):
            self.refused(d, 'console', {'line': line, 'allow_sim': True}, 'select')
        self.ok(d, 'console', {'line': 'die select', 'allow_sim': True})
        self.ok(d, 'console', {'line': 'damage select -50', 'allow_sim': True})
        for line in ('insert 3 4', 'move 6,2 10 10', 'nuke 30 30', 'craft 6,2', 'safe'):
            self.refused(d, 'console', {'line': line, 'allow_sim': True})
        rep = self.call(d, 'console', {'line': 'tech on'})
        self.assertIn('allow-sim', rep['error'])                         # changes still need allow_sim

    def trace_game(self):
        evs = [{'type': 'hook', 'id': 'h1', 'i': i + 1, 'frame': 10, 'ecx': '0x%X' % (0x600000 + i),
                'args': ['0x1'] * 9, 'caller': 0x401000, 'own': own} for i, own in enumerate([[0, 1], [0, 2], [1, 6], [0, 3], [2, 8]])]
        evs.append({'type': 'hook-done', 'id': 'h1', 'why': 'limit', 'calls': 5})
        return RawGame(events=evs, visible={(1, 5): (True, None)})

    def test_trace_hides_others(self):
        d = self.daemon(self.trace_game())
        data = self.ok(d, 'trace', {'fn': 'Object::take_damage', 'seconds': 0})
        self.assertTrue(d.game.rpc.hooks[0][2]['owner'])                  # the hook reads this's owner and id
        self.assertEqual(len(data['events']), 3)
        self.assertTrue(all(e['own'][0] == 0 for e in data['events']))
        text = '\n'.join(data['lines'])
        self.assertIn('2 call(s) hidden', text)
        self.assertNotIn('this=', text)                                  # no raw addresses on In sight
        self.assertNotIn('0x6000', json.dumps(data))                     # nor in the reply's data
        self.assertTrue(all('ecx' not in e for e in data['events']))

    def test_trace_data_masks_pointers(self):
        from rules import trace_spec
        d = self.daemon(RawGame())
        sig = S.signature('ConsoleWin::parse_cmd')                       # (String const &, int, int) -> int
        _spec, params = trace_spec(sig, P)
        evs = [{'type': 'hook', 'id': 'h1', 'i': 1, 'frame': 1, 'ecx': '0x5000', 'tid': 7, 'caller': 0x401000,
                'args': ['0x12345678', '0x3', '0x0'], 'ret': '0x1', 'own': [0, 4]}]
        out = d._insight_events(evs, sig, params)[0]
        self.assertEqual(out['args'], ['(pointer)', '0x3', '0x0'])
        self.assertEqual(out['ret'], '0x1')                              # an int return stays
        self.assertNotIn('ecx', out)
        self.assertNotIn('tid', out)
        self.assertIn('(pointer)', d._fmt_call(evs[0], sig, params, insight=True))
        self.assertNotIn('0x12345678', d._fmt_call(evs[0], sig, params, insight=True))
        self.assertIn('(pointer)', d._fmt_call(dict(evs[0], ret='0x777'), None, [], insight=True))

    def test_trace_unattributable_counts_only(self):
        evs = [{'type': 'hook', 'id': 'h1', 'i': 1, 'frame': 1, 'args': [], 'caller': 0x401000},
               {'type': 'hook-done', 'id': 'h1', 'why': 'limit', 'calls': 1}]
        d = self.daemon(RawGame(events=evs))
        data = self.ok(d, 'trace', {'fn': 'Game::loop', 'seconds': 0})
        self.assertEqual(data['events'], [])
        self.assertIn('1 call(s) hidden', '\n'.join(data['lines']))

    def test_results_filtered(self):
        d = self.daemon(self.trace_game())
        d.traced = {'h1': ('Object::take_damage', OBJ_TAKE_DAMAGE, S.signature('Object::take_damage'), [])}
        data = self.ok(d, 'results', {})
        self.assertIn('2 call(s) hidden', '\n'.join(data['lines']))
        self.assertEqual(len([ln for ln in data['lines'] if ln.startswith('  #')]), 3)

    def log_game(self):
        log_say = S.func_at(0x00A3AB20)[0]                               # Log::say, the game log's writer
        rows, _n = S.search('LobbyManager::get_host_platform_id_from_dto', 1)
        lobby = rows[0][0]
        evs = [{'type': 'log', 'src': 'W', 'frame': 1, 'text': 'process_attack 2 enemy plan', 'caller': log_say + 0x20},
               {'type': 'log', 'src': 'W', 'frame': 2, 'text': 'lobby joined', 'caller': lobby + 4},
               {'type': 'log', 'src': 'H', 'frame': 3, 'text': 'headless window ok'},
               {'type': 'log', 'src': 'W', 'frame': 4, 'text': 'no writer known'},
               {'type': 'agent-error', 'frame': 5, 'text': 'boom'}]
        return RawGame(events=evs)

    def test_log_ai_lines_hidden(self):
        d = self.daemon(self.log_game())
        text = '\n'.join(self.ok(d, 'log', {'tail': 0})['lines'])
        self.assertNotIn('enemy plan', text)
        self.assertNotIn('no writer known', text)
        for want in ('lobby joined', 'headless window ok', 'boom', '2 line(s) hidden'):
            self.assertIn(want, text)
        # grep cannot probe the hidden lines: the hidden count does not change with it
        text = '\n'.join(self.ok(d, 'log', {'grep': 'enemy', 'tail': 0})['lines'])
        self.assertIn('2 line(s) hidden', text)
        self.assertNotIn('enemy plan', text)

    def test_log_console_refused(self):
        d = self.daemon(self.log_game())
        self.refused(d, 'log', {'console': True}, 'name no writer')

    def test_trace_leader_calls(self):
        base = LEADERS                                                   # the fake game's base is the stock one
        evs = [{'type': 'hook', 'id': 'h1', 'i': i + 1, 'frame': 1, 'ecx': '0x%X' % (base + w * D.LEADER_BYTES + 4),
                'args': [], 'caller': 0x401000} for i, w in enumerate((0, 1, 0, 7))]
        evs.append({'type': 'hook-done', 'id': 'h1', 'why': 'limit', 'calls': 4})
        self.assertEqual(SL.hook_kind('Leader::gain_tech', P), 'leader')
        d = self.daemon(RawGame(events=evs))
        data = self.ok(d, 'trace', {'fn': 'Leader::can_pay', 'seconds': 0})
        self.assertEqual(len(data['events']), 2)                        # leaders.list[0] is yours
        self.assertIn('2 call(s) hidden', '\n'.join(data['lines']))

    def test_army_who_other_refused_on_insight(self):
        d = self.daemon(RawGame())
        self.refused(d, 'army', {'order': 'move', 'x': 5, 'y': 5, 'who': 2}, 'another seat')
        data = self.ok(d, 'army', {'order': 'explore', 'x': 60, 'y': 60, 'ids': [1]})   # unexplored: still yours
        self.assertEqual(data['ordered'], 1)
        sent = []                                   # who = your own seat: the player commands, as without who
        d.op_order = lambda verb, ids=None, x=None, y=None: sent.append((verb, ids)) or {'lines': ['sent']}
        self.ok(d, 'army', {'order': 'move', 'x': 9, 'y': 9, 'ids': [1], 'who': 1})
        self.assertEqual(sent, [('move', [1])])

    def test_count_and_hooks_run(self):
        d = self.daemon(RawGame())
        with mock.patch('time.sleep'):
            self.ok(d, 'count', {'fns': ['Game::loop'], 'seconds': 0})
        self.ok(d, 'hooks', {})
        self.ok(d, 'unhook', {})

    def test_limits_off_on_engine(self):
        g = self.trace_game()
        d = self.daemon(g, sight_mode='engine')
        self.ok(d, 'eval', {'expr': 'num_military_units(2)'})
        self.ok(d, 'eval', {'expr': 'my_var + object_health(2, 6)', 'allow_sim': True})
        self.ok(d, 'get', {'path': 'leaders.list[1].who'})
        self.ok(d, 'get', {'path': 'leaders.list[0]'})
        self.ok(d, 'get', {'path': 'leaders.list[0].other_team_terr'})
        self.ok(d, 'console', {'line': 'die 6,2', 'allow_sim': True})
        self.ok(d, 'call', {'fn': 'Leader::make_this', 'values': ['0xE3A390', '5'], 'allow_write': True})
        self.ok(d, 'get', {'path': 'va:0xE38410'})
        self.ok(d, 'set', {'path': 'leaders.list[1].who', 'value': 2, 'allow_write': True})
        self.ok(d, 'console', {'line': 'reveal', 'allow_sim': True})
        self.ok(d, 'call', {'fn': 'Leader::can_pay', 'values': ['0xE3A390', '5'], 'allow_write': True})
        data = self.ok(d, 'trace', {'fn': 'Object::take_damage', 'seconds': 0})
        self.assertEqual(len(data['events']), 5)
        self.assertNotIn('hidden', '\n'.join(data['lines']))
        self.assertIn('this=', '\n'.join(data['lines']))
        d2 = self.daemon(self.log_game(), sight_mode='engine')
        text = '\n'.join(self.ok(d2, 'log', {'tail': 0})['lines'])
        self.assertIn('enemy plan', text)
        self.assertNotIn('hidden', text)
        d3 = self.daemon(RawGame(), sight_mode='engine')
        with mock.patch.object(Daemon, '_units_of', lambda self, g, who: [{'id': 9, 'military': True}]):
            self.assertEqual(self.ok(d3, 'army', {'order': 'move', 'x': 5, 'y': 5, 'who': 2})['ordered'], 1)


if __name__ == '__main__':
    unittest.main()
