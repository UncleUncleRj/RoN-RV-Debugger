"""campaign: Play-by-Wire on the Conquer the World map (campaign.py, hooks/campaign.js): planning a verb into the click
it stands for, the refusals a player would meet first, the map in text, and the op's round trip with fakes."""
import struct
import sys
import types
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import campaign  # noqa: E402
import daemon  # noqa: E402
from campaign import filtered_view, find_army, find_card, find_nation, find_node, plan, view_lines  # noqa: E402

ME = 0


def make_view(**kw):
    """A small campaign: you (0, Americans) hold Texas (army 0) and Ohio (army 1, gained this turn); Mexico (1) holds
    Sonora and Chihuahua, at war with you; the French (2) hold Quebec, at peace; Cuba is unowned."""
    nodes = [
        {'node': 0, 'name': 'Texas', 'owner': 0, 'over': 0, 'level': 2, 'wonder': -1, 'capital': True,
         'target': False, 'army': 0},
        {'node': 1, 'name': 'Ohio', 'owner': 0, 'over': 0, 'level': 1, 'wonder': -1, 'capital': False,
         'target': False, 'army': 0},
        {'node': 2, 'name': 'Sonora', 'owner': 1, 'over': 1, 'level': 1, 'wonder': -1, 'capital': False,
         'target': False, 'army': None},
        {'node': 3, 'name': 'Chihuahua', 'owner': 1, 'over': 1, 'level': 3, 'wonder': -1, 'capital': True,
         'target': False, 'army': 1},
        {'node': 4, 'name': 'Quebec', 'owner': 2, 'over': 2, 'level': 1, 'wonder': -1, 'capital': True,
         'target': False, 'army': None},
        {'node': 5, 'name': 'Cuba', 'owner': -1, 'over': -1, 'level': 1, 'wonder': -1, 'capital': False,
         'target': False, 'army': None},
    ]
    leaders = [
        {'leader': 0, 'tribe': 20, 'nation': 'Americans', 'tribute': 300, 'vassal_of': -1, 'valid': True,
         'stance': None},
        {'leader': 1, 'tribe': 0, 'nation': 'Aztecs', 'tribute': 150, 'vassal_of': -1, 'valid': True,
         'stance': 'war'},
        {'leader': 2, 'tribe': 10, 'nation': 'French', 'tribute': 90, 'vassal_of': -1, 'valid': True,
         'stance': 'peace'},
    ]
    v = {'cg': 0x5000, 'win': 0x9000, 'me': ME, 'round': 2, 'age': 'Classical', 'window': None, 'picking': -1,
         'selected_card': -1, 'arrow': (-1, -1), 'drag': -1, 'teleport': False, 'ret': -1, 'post': 0,
         'game_end': False, 'attacking_piece': -1, 'no_negotiation': False, 'leaders': leaders, 'nodes': nodes,
         'armies': [{'tribe': 0, 'piece': 0, 'node': 0, 'moved': False, 'move': -1, 'attack': -1, 'visible': True,
                     'dragging': False},
                    {'tribe': 0, 'piece': 1, 'node': 1, 'moved': True, 'move': -1, 'attack': -1, 'visible': True,
                     'dragging': False}],
         'others': [{'tribe': 1, 'piece': 0, 'node': 3, 'moved': False, 'move': -1, 'attack': -1, 'visible': True,
                     'dragging': False},
                    {'tribe': 1, 'piece': 1, 'node': 2, 'moved': False, 'move': -1, 'attack': -1, 'visible': False,
                     'dragging': False}],
         'near': {0: [1, 2, 5], 1: [0, 4]}, 'links': [(0, 2)],
         'hand': [{'index': 0, 'type': 1, 'name': 'Build Wonder', 'strategic': True, 'tactical': False,
                   'selected': False},
                  {'index': 1, 'type': 9, 'name': 'Field Medicine', 'strategic': False, 'tactical': True,
                   'selected': False}],
         'prices': {'build_base': 50, 'build_step': 25, 'card': 60}, 'choices': None}
    v.update(kw)
    v['phase'] = campaign.phase(v)
    return v


class FindTest(unittest.TestCase):
    def test_node_by_number_name_prefix_part(self):
        v = make_view()
        self.assertEqual(find_node(v, '3')['name'], 'Chihuahua')
        self.assertEqual(find_node(v, 'texas')['node'], 0)
        self.assertEqual(find_node(v, 'Que')['node'], 4)
        self.assertEqual(find_node(v, 'huah')['node'], 3)
        with self.assertRaises(ValueError):
            find_node(v, '9')
        with self.assertRaises(ValueError):
            find_node(v, 'Atlantis')

    def test_ambiguous_names_listed(self):
        v = make_view()
        v['nodes'].append(dict(v['nodes'][0], node=6, name='Texarkana'))
        with self.assertRaises(ValueError) as cm:
            find_node(v, 'Tex')
        self.assertIn('Texarkana', str(cm.exception))
        self.assertEqual(find_node(v, 'Texas')['node'], 0)          # an exact name wins

    def test_army_by_number_or_territory(self):
        v = make_view()
        self.assertEqual(find_army(v, '1')['node'], 1)
        self.assertEqual(find_army(v, 'Texas')['piece'], 0)
        with self.assertRaises(ValueError):
            find_army(v, '7')
        with self.assertRaises(ValueError):
            find_army(v, 'Sonora')                                   # not yours

    def test_nation_by_name_or_territory(self):
        v = make_view()
        self.assertEqual(find_nation(v, 'french')['leader'], 2)
        self.assertEqual(find_nation(v, 'Sonora')['leader'], 1)     # the nation holding it
        with self.assertRaises(ValueError):
            find_nation(v, 'Cuba')                                   # barbarians
        with self.assertRaises(ValueError):
            find_nation(v, 'Texas')                                  # yours

    def test_card(self):
        v = make_view()
        self.assertEqual(find_card(v, 'wonder')['index'], 0)
        self.assertEqual(find_card(v, '1')['type'], 9)
        with self.assertRaises(ValueError):
            find_card(v, '5')


class PlanTest(unittest.TestCase):
    def refused(self, verb, what=None, to=None, view=None, part=''):
        with self.assertRaises((RuntimeError, ValueError)) as cm:
            plan(verb, what, to, view or make_view())
        self.assertIn(part, str(cm.exception))
        self.assertNotIn('\n', str(cm.exception))
        return str(cm.exception)

    def test_move_is_the_drop(self):
        p = plan('move', '0', 'Sonora', make_view())
        self.assertEqual((p['kind'], p['args']), ('ctw_move', {'piece': 0, 'node': 2}))
        self.assertIn('Texas', p['label'])

    def test_move_refusals(self):
        self.refused('move', '1', 'Texas', part='may not move this turn')          # gained this turn
        self.refused('move', '0', None, part='name where it goes')
        self.refused('move', '0', 'Sonora', make_view(ret=0), part='the other nations move')
        self.refused('move', '0', 'Sonora', make_view(picking=2), part='campaign cancel')
        win = {'class': 'BasePop', 'addr': 1, 'hint': 'a question'}
        self.refused('move', '0', 'Sonora', make_view(window=win), part='BasePop')
        self.refused('move', '0', 'Sonora', make_view(drag=1, teleport=True), part='Teleport card waits for army 1')

    def test_teleport_drop_is_a_move(self):
        v = make_view(drag=1, teleport=True)
        v['armies'][1]['dragging'] = True                    # play_strategic_card picked it up
        self.assertEqual(plan('move', '1', 'Quebec', v)['args'], {'piece': 1, 'node': 4})

    def test_stay_drops_on_its_own_territory(self):
        v = make_view()
        v['armies'][0]['attack'] = 2
        self.assertEqual(plan('stay', 'Texas', None, v)['args'], {'piece': 0, 'node': 0})
        self.refused('stay', '0', part='no move or attack')

    def test_end_and_fight_press_start(self):
        self.assertEqual(plan('end', None, None, make_view())['button'], 'start_button')
        self.refused('end', view=make_view(arrow=(2, 0)), part='campaign fight')
        self.assertEqual(plan('fight', None, None, make_view(arrow=(2, 0)))['kind'], 'press')
        self.refused('fight', part='no attack is chosen')

    def test_buy_card_price(self):
        self.assertEqual(plan('buy-card', None, None, make_view())['button'], 'random_card')
        v = make_view()
        v['leaders'][0]['tribute'] = 10
        self.refused('buy-card', view=v, part='costs 60 tribute; you have 10')

    def test_place_and_remove_only_when_asked(self):
        p = plan('place', 'Ohio', None, make_view(picking=1))
        self.assertEqual(p['args'], {'mode': 1, 'node': 1})
        self.refused('place', 'Ohio', part='not asking')
        self.assertEqual(plan('remove', None, 'Texas', make_view(picking=7))['args'], {'mode': 7, 'node': 0})

    def test_build(self):
        p = plan('build', 'Texas', None, make_view())
        self.assertEqual(p['args'], {'enter': 'build', 'mode': 2, 'node': 0})
        self.refused('build', 'Sonora', part='You may only upgrade your own territories.')
        v = make_view()
        v['leaders'][0]['tribute'] = 40
        self.refused('build', 'Texas', view=v, part='You need 100 Tribute')        # 50 + 25 x level 2

    def test_diplomacy(self):
        self.assertEqual(plan('peace', 'Aztecs', None, make_view())['args'], {'enter': 'peace', 'mode': 5, 'nation': 1})
        self.assertEqual(plan('ally', 'French', None, make_view())['args'], {'enter': 'peace', 'mode': 5, 'nation': 2})
        self.assertEqual(plan('war', 'Quebec', None, make_view())['args'], {'enter': 'war', 'mode': 6, 'nation': 2})
        self.assertEqual(plan('vassal', 'French', None, make_view())['args']['mode'], 4)
        self.assertEqual(plan('negotiate', 'French', None, make_view())['args']['enter'], 'negotiate')
        self.assertEqual(plan('buy', 'Cuba', None, make_view())['args'], {'enter': 'territory', 'mode': 3, 'node': 5})
        self.refused('peace', 'French', part='not at war')
        self.refused('ally', 'Aztecs', part='needs peace')
        self.refused('war', 'Aztecs', part='already at war')
        self.refused('buy', 'Texas', part='already yours')
        self.refused('negotiate', 'French', view=make_view(no_negotiation=True), part='no negotiation')

    def test_card(self):
        p = plan('card', 'Build Wonder', 'Texas', make_view())
        self.assertEqual((p['kind'], p['args']), ('ctw_card', {'card': 0, 'node': 0}))
        self.refused('card', '1', 'Texas', part='not a strategic card')

    def test_pick(self):
        self.refused('pick', '0', part='no choice to make')
        win = {'class': 'ConquestWonderWin', 'addr': 1, 'hint': ''}
        v = make_view(window=win, choices=[(0, 'Colossus'), (1, 'Pyramids')])
        self.assertEqual(plan('pick', 'pyr', None, v)['args'], {'choice': 1})
        self.assertEqual(plan('pick', '0', None, v)['label'], 'choose Colossus')
        self.refused('pick', '4', view=v, part='0..1')
        # seen live: the window can open with no wonder available (the game greys its OK)
        self.refused('pick', '0', view=make_view(window=win, choices=None), part='no wonder to choose')
        cards = {'class': 'ConquestCardWin', 'addr': 1, 'hint': ''}
        v = make_view(window=cards, choices=[(1, 'Field Medicine (available)')])
        p = plan('pick', '1', None, v)
        self.assertEqual((p['args'], p['pause']), ({'choice': 1}, True))      # a hand index, not a list position

    def test_click_and_cancel(self):
        self.refused('click', 'Texas', part='no picking mode')
        self.assertEqual(plan('click', 'Cuba', None, make_view(picking=9))['args'], {'mode': 9, 'node': 5})
        self.assertEqual(plan('cancel', None, None, make_view(picking=2))['kind'], 'ctw_cancel')

    def test_unknown_verb(self):
        self.refused('fly', part='unknown campaign verb')


class LinesTest(unittest.TestCase):
    def test_turn_and_armies(self):
        text = '\n'.join(view_lines(make_view()))
        self.assertIn('round 2, Classical Age: your turn', text)
        self.assertIn('army 0 on Texas: ready; next to Ohio (yours), Sonora (Aztecs, strength 1; 1 of your armies '
                      'next to it, 1 of theirs on or next to it), Cuba (barbarians, strength 1; 1 of your armies next '
                      'to it)', text)
        self.assertIn('army 1 on Ohio: may not move this turn', text)
        self.assertIn('0 Build Wonder (strategic: campaign card 0 TERRITORY)', text)
        self.assertIn('Aztecs (war): 2 territories, tribute 150, 2 armies', text)

    def test_enemy_neighbours_show_depots_and_who_would_join(self):
        v = make_view()
        v['nodes'][2]['depot'] = True
        text = '\n'.join(view_lines(v))
        self.assertIn('next to Ohio (yours), Sonora (Aztecs, strength 1; gains: supply depot; 1 of your armies next '
                      'to it, 1 of theirs on or next to it), Cuba (barbarians, strength 1; 1 of your armies next to '
                      'it)', text)

    def test_enemy_neighbours_show_everything_their_capture_gains(self):
        v = make_view()
        v['nodes'][2].update(rare=7, rare_name='Oil', rare_avail=True, card='Elephants', wonder=40,
                             wonder_name='Colossus', wonder_avail=True, tribute=50, depot=True, nukes=2)
        text = '\n'.join(view_lines(v))
        self.assertIn('Sonora (Aztecs, strength 1; gains: rare resource Oil, bonus card Elephants, wonder Colossus, '
                      'tribute 50, supply depot, 2 nuclear missiles; 1 of your armies next to it, 1 of theirs on or '
                      'next to it)', text)

    def test_a_capital_whose_capture_eliminates_its_nation_says_so(self):
        v = make_view()
        v['nodes'][4].update(eliminates=True, nukes=1)
        self.assertIn('Quebec (French, strength 1, capital; gains: 1 nuclear missile; capturing it eliminates the '
                      'French; 1 of your armies next to it)', '\n'.join(view_lines(v)))

    def test_rewards_of_a_later_age_are_marked(self):
        v = make_view()
        v['nodes'][2].update(rare=7, rare_name='Oil', rare_avail=False, wonder=40, wonder_name='Colossus',
                             wonder_avail=False)
        self.assertIn('Sonora (Aztecs, strength 1; gains: rare resource Oil (a later age), wonder Colossus (a later '
                      'age); 1 of your', '\n'.join(view_lines(v)))

    def test_matrix_vision_off_hides_what_the_territory_box_hides(self):
        v = make_view(hide_depots=True)
        v['nodes'][2].update(rare=7, rare_name='Oil', rare_avail=False, wonder=40, wonder_name='Colossus',
                             wonder_avail=False, card='Elephants', depot=True)
        text = '\n'.join(view_lines(filtered_view(v), filtered=True))
        self.assertIn('Sonora (Aztecs, strength 1; gains: bonus card Elephants; 1 of your armies next to it)', text)
        self.assertIn('Sonora (Aztecs, strength 1; gains: rare resource Oil (a later age), bonus card Elephants, '
                      'wonder Colossus (a later age), supply depot; 1 of your', '\n'.join(view_lines(v)))

    def test_the_map_lists_what_each_territory_holds(self):
        v = make_view()
        v['nodes'][2].update(rare=7, rare_name='Oil', rare_avail=True, tribute=50, depot=True)
        v['nodes'][4]['eliminates'] = True
        text = '\n'.join(campaign.map_lines(v))
        self.assertIn('2 Sonora: Aztecs, L1 supply depot army; holds: rare resource Oil, tribute 50', text)
        self.assertIn('4 Quebec: French, L1 capital; capturing it eliminates the French', text)

    def test_who_would_join_counts_only_seen_armies_with_matrix_vision_off(self):
        text = '\n'.join(view_lines(filtered_view(make_view()), filtered=True))
        self.assertIn('Sonora (Aztecs, strength 1; 1 of your armies next to it)', text)  # their army is not shown

    def test_your_depots_are_marked(self):
        v = make_view()
        v['nodes'][1]['depot'] = True
        self.assertIn('Ohio L1 supply depot', '\n'.join(view_lines(v)))
        self.assertIn('1 Ohio: yours, L1 supply depot', '\n'.join(campaign.map_lines(v)))

    def test_phases(self):
        self.assertIn('the other nations move', view_lines(make_view(ret=0))[0])
        self.assertIn('place new armies', view_lines(make_view(picking=1))[0])
        win = {'class': 'ConquestNewsWin', 'addr': 1, 'hint': 'the news: modal --press close'}
        self.assertIn('a window is up: ConquestNewsWin (the news: modal --press close)', view_lines(make_view(window=win))[0])
        self.assertEqual(campaign.phase(make_view(game_end=True)), 'ended')

    def test_attack_line(self):
        v = make_view()
        v['armies'][0]['attack'] = 2
        self.assertIn('attacks Sonora (Aztecs): campaign fight starts the battle', '\n'.join(view_lines(v)))

    def test_matrix_vision_off_hides_tribute_and_unseen_armies(self):
        v = filtered_view(make_view())
        text = '\n'.join(view_lines(v, filtered=True))
        self.assertIn('Aztecs (war): 2 territories, 1 army', text)
        self.assertNotIn('tribute 150', text)
        self.assertIn('you: Americans, tribute 300', text)              # your own stays

    def test_result_line_names_the_refusal(self):
        lines, ok = campaign.result_lines('move', 'army 0 (Texas) to Quebec', {'error': 'Only one army may attack '
                                                                               'per turn'}, None)
        self.assertFalse(ok)
        self.assertIn('the game refused: Only one army may attack per turn', lines[0])
        v = make_view()
        lines, ok = campaign.result_lines('move', 'x', {'piece': 0, 'code': -1}, v)
        self.assertFalse(ok)
        self.assertIn('adjacent territory', lines[-1])


class FakeMemory:
    """A game whose memory is a few written values; everything else reads as zero."""
    def __init__(self):
        self.mem, self.syms, self.texts = {}, {}, {}

    def put(self, addr, fmt, *vals):
        for k, byte in enumerate(struct.pack(fmt, *vals)):
            self.mem[addr + k] = byte

    def read(self, addr, n):
        return bytes(self.mem.get(a, 0) for a in range(addr, addr + n))

    def ctx(self):
        return types.SimpleNamespace(base=campaign.IMAGE_BASE)

    @property
    def sym(self):
        return types.SimpleNamespace(addr=lambda name: self.syms[name])


class ReadViewTest(unittest.TestCase):
    def test_a_territory_reads_what_the_territory_box_shows(self):
        g = FakeMemory()
        cg, win, leaders, nodes, cards, types_l, goods_l = 0x100000, 0x200000, 0x300000, 0x310000, 0x320000, \
            0x330000, 0x340000
        for k, name in enumerate((campaign.CG_REF, campaign.CONSTANTS_REF, campaign.WINDOW_MODAL, campaign.TYPES,
                                  campaign.GOODTYPES)):
            g.syms[name] = 0x10000 + 0x100 * k
        g.put(g.syms[campaign.CG_REF], '<I', cg)
        g.put(g.syms[campaign.TYPES] + 0x14, '<I', types_l)
        g.put(g.syms[campaign.GOODTYPES] + 0x10, '<I', goods_l)
        g.put(cg + campaign.G_WIN, '<I', win)
        g.put(cg + campaign.G_COUNTRIES, '<I', 1)
        g.put(cg + campaign.G_LEADER_N, '<i', 2)
        g.put(cg + campaign.G_LEADERS, '<I', leaders)
        g.put(cg + campaign.G_NODE_N, '<i', 1)
        g.put(cg + campaign.G_NODES, '<I', nodes)
        g.put(cg + campaign.G_CARD_TYPES, '<I', cards)
        g.put(cg + 0x2C, '<i', 3)
        g.put(cg + 0x11C, '<i', 1)
        g.put(leaders + campaign.L_BYTES + campaign.L_TRIBE, '<i', 0)
        g.put(leaders + campaign.L_BYTES + campaign.L_VASSAL, '<i', -1)
        g.put(leaders + campaign.L_BYTES + 0x33C, '<i', 1)        # leader 1's base_armies above 0: the box says
                                                                  # conquering its capital eliminates it
        g.put(leaders + campaign.L_VASSAL, '<i', -1)
        g.put(nodes + 0x0, '<i', 1)
        g.put(nodes + 0x4, '<i', 2)
        g.put(nodes + 0x30, '<i', 2 | 4)
        g.put(nodes + 0x20, '<i', 5)
        g.put(nodes + 0x14, '<i', 7)
        g.put(nodes + 0x2C, '<i', 40)
        g.put(nodes + 0x38, '<i', 1)
        g.put(nodes + 0x5C, '<i', 4)
        g.put(nodes + 0x64, '<i', 5)
        g.put(nodes + 0xA8, '<i', 0)
        g.put(types_l + 4 * 5, '<I', 0x350000)                    # Oil: no age tech
        g.put(0x350000 + 0x30, '<i', -1)
        g.put(types_l + 4 * 7, '<I', 0x360000)                    # Colossus: the age tech of age 5, past age 3
        g.put(0x360000 + 0x30, '<i', 0x220 + 5)
        g.put(goods_l + 4 * 5, '<I', 0x370000)
        g.texts = {nodes + 0x68: 'Sonora', 0x370000 + 0x74: 'Oil',
                   0x360000 + 0x74: 'Colossus',
                   cards + 4 * 0x58 + 0x14: 'Production'}

        def text(ctx, addr, limit=200):
            if addr not in g.texts:
                raise ValueError('no string at 0x%X' % addr)
            return g.texts[addr]
        with mock.patch('paths.string_text', text), mock.patch('paths.read_number', return_value=3), \
                mock.patch('ctw.nation_names', return_value=['Aztecs', 'Americans']):
            v = campaign.read_view(g)
        n = v['nodes'][0]
        self.assertEqual((n['rare_name'], n['rare_avail'], n['wonder_name'], n['wonder_avail']),
                         ('Oil', True, 'Colossus', False))
        self.assertEqual((n['card'], n['tribute'], n['nukes'], n['depot'], n['eliminates']),
                         ('Production (Oil)', 40, 1, True, True))
        self.assertTrue(v['hide_depots'])
        self.assertEqual(campaign.rewards(filtered_view(v)['nodes'][0]),
                         ['rare resource Oil', 'bonus card Production (Oil)', 'tribute 40', '1 nuclear missile'])


class MapUpTest(unittest.TestCase):
    """map_up: the map is up while it, or a window over it, holds the input (Window::modal, Window::modal_stack)."""

    def game(self, modal, stack=(), countries=40):
        cg, win = 0x5000, 0x9000
        names = {campaign.CG_REF: 0x00C0617C, campaign.WINDOW_MODAL: 0x00E334D8, campaign.MODAL_STACK: 0x00E3339C,
                 campaign.MODAL_COUNT: 0x00E33504}
        mem = {0x00C0617C: cg, cg + campaign.G_WIN: win, cg + campaign.G_COUNTRIES: countries, 0x00E334D8: modal,
               0x00E33504: len(stack)}
        for i, w in enumerate(stack):
            mem[0x00E3339C + 4 * i] = w

        def read(addr, n):
            return b''.join(struct.pack('<I', mem.get(addr + 4 * k, 0)) for k in range(n // 4))
        return types.SimpleNamespace(sym=types.SimpleNamespace(addr=lambda n: names[n]), read=read,
                                     ctx=lambda: types.SimpleNamespace(base=0x400000)), win

    def test_map_on_top_or_under_a_window(self):
        g, win = self.game(modal=0x9000)
        self.assertTrue(campaign.map_up(g))
        g, win = self.game(modal=0x7777, stack=(0x1234, 0x9000))     # a question over the map
        self.assertTrue(campaign.map_up(g))
        g, win = self.game(modal=0x7777, stack=(0x1234,))            # the menus
        self.assertFalse(campaign.map_up(g))
        g, win = self.game(modal=0x9000, countries=0)                 # a campaign being set up
        self.assertFalse(campaign.map_up(g))


class Clock:
    def __init__(self):
        self.t = 1000.0

    def time(self):
        return self.t

    def sleep(self, s):
        self.t += s


class FakeGame:
    """The deferred call answers in states, in turn (the last repeats); modal_window reads 'modal'."""
    def __init__(self, states=('done',), result=None, on_running=None):
        self.states = list(states)
        self.result = result or {}
        self.on_running = on_running
        self.modal = ('ConquestWin', 0x9000)
        self.jobs = []
        self.info = {}
        self.rpc = types.SimpleNamespace(status=lambda: {'mp': False, 'playing': 0, 'frame': 3})
        self.sym = types.SimpleNamespace(addr=lambda n: 0x00C0617C if n == campaign.CG_REF else 0x700000)

    def job(self, kind, args, ms):
        self.jobs.append((kind, dict(args)))
        if kind == 'defer':
            return {'id': 4}
        if args.get('cancel'):
            return {'id': 4, 'state': 'error', 'error': 'cancelled before it ran'}
        s = self.states.pop(0) if len(self.states) > 1 else self.states[0]
        if s == 'running' and self.on_running:
            self.modal = self.on_running
        return {'id': 4, 'state': s, 'error': 'a window is up over the map' if s == 'error' else None,
                'result': self.result if s == 'done' else None, 'frame': 11}


class OpTest(unittest.TestCase):
    def daemon(self, g):
        d = daemon.Daemon.__new__(daemon.Daemon)
        d.game = g
        d._tl = types.SimpleNamespace(mode='run', by_hand=None)
        d.recorded = []
        d._game = lambda: g
        d._record = lambda op, args, result, t0, frame=None: d.recorded.append((op, args, result))
        return d

    def run_op(self, g, view, **kw):
        d = self.daemon(g)
        clock = Clock()
        with mock.patch.object(campaign, 'read_view', return_value=view), \
                mock.patch.object(campaign, 'find_control', return_value={'addr': 0x9100, 'disabled': False,
                                                                           'class': 'Button', 'name': 'start_button'}), \
                mock.patch('ctw.modal_window', side_effect=lambda gg: gg.modal), \
                mock.patch.object(campaign.time, 'time', clock.time), \
                mock.patch.object(campaign.time, 'sleep', clock.sleep):
            return d, d.op_campaign(**kw)

    def test_end_presses_next_turn_and_waits_in_the_question(self):
        g = FakeGame(states=('queued', 'running'), on_running=('BasePop', 0x7000))
        d, out = self.run_op(g, make_view(), verb='end')
        self.assertEqual(g.jobs[0], ('defer', {'kind': 'press', 'btn': 0x9100, 'root': 0x9000}))
        self.assertTrue(out['waiting'])
        self.assertIn('the engine made the click', out['lines'][0])
        self.assertIn('BasePop is up (a question: modal reads it, modal --press Yes', out['lines'][1])
        self.assertEqual(d.recorded[0][0], 'campaign')
        self.assertTrue(g.info['played'])

    def test_move_sends_the_functions_and_reports_the_army(self):
        after = make_view()
        after['armies'][0]['attack'] = 2
        g = FakeGame(result={'piece': 0, 'code': 2, 'error': None})
        with mock.patch.object(daemon.Daemon, '_ctw_fns', return_value={'drop_piece': 0x7AD6C0}):
            d, out = self.run_op(g, after, verb='move', what='0', to='Sonora')
        kind, args = g.jobs[0]
        self.assertEqual((kind, args['kind'], args['piece'], args['node'], args['cg']),
                         ('defer', 'ctw_move', 0, 2, 0x00C0617C))
        self.assertEqual(args['fn'], {'drop_piece': 0x7AD6C0})
        self.assertIn('attacks Sonora', '\n'.join(out['lines']))

    def test_game_refusal_is_an_error_line(self):
        g = FakeGame(result={'error': 'Only one army may attack per turn'})
        with mock.patch.object(daemon.Daemon, '_ctw_fns', return_value={}):
            with self.assertRaises(RuntimeError) as cm:
                self.run_op(g, make_view(), verb='move', what='0', to='Sonora')
        self.assertIn('the game refused: Only one army may attack per turn', str(cm.exception))

    def test_js_refusal_and_a_call_that_never_ran(self):
        g = FakeGame(states=('error',))
        with mock.patch.object(daemon.Daemon, '_ctw_fns', return_value={}):
            with self.assertRaises(RuntimeError) as cm:
                self.run_op(g, make_view(), verb='cancel')
        self.assertIn('a window is up over the map', str(cm.exception))
        g = FakeGame(states=('queued',))
        with mock.patch.object(daemon.Daemon, '_ctw_fns', return_value={}):
            with self.assertRaises(RuntimeError) as cm:
                self.run_op(g, make_view(), verb='cancel')
        self.assertIn('nothing was done', str(cm.exception))
        self.assertEqual(g.jobs[-1], ('defer_state', {'id': 4, 'cancel': True}))

    def test_show_without_a_call(self):
        g = FakeGame()
        d, out = self.run_op(g, make_view(), verb='show')
        self.assertEqual(g.jobs, [])
        self.assertEqual(out['phase'], 'turn')

    def test_show_with_matrix_vision_off_is_filtered(self):
        g = FakeGame()
        d = self.daemon(g)
        d._tl.mode = 'filtered'
        with mock.patch.object(campaign, 'read_view', return_value=make_view()):
            out = d.op_campaign(verb='show')
        text = '\n'.join(out['lines'])
        self.assertNotIn('tribute 150', text)
        self.assertIn('Aztecs (war): 2 territories, 1 army', text)

    def test_no_map(self):
        g = FakeGame()
        d = self.daemon(g)
        with mock.patch.object(campaign, 'read_view', return_value=None):
            with self.assertRaises(RuntimeError) as cm:
                d.op_campaign(verb='move', what='0', to='1')
        self.assertIn('no campaign map is up', str(cm.exception))

    def test_functions_resolve_by_map_name(self):
        seen = []
        g = types.SimpleNamespace(sym=types.SimpleNamespace(addr=lambda n: seen.append(n) or 0x401000))
        d = self.daemon(g)
        fns = d._ctw_fns(g)
        self.assertEqual(set(fns), set(campaign.FUNCS))
        self.assertEqual(sorted(seen), sorted(campaign.FUNCS.values()))


class CliTest(unittest.TestCase):
    def test_map_max_keeps_the_line_cap(self):
        # campaign's own --max goes to map_max: under the global --max's name it would shadow that one, and a plain
        # `campaign` would print nothing
        from rondbg import build_parser, to_request
        ns = build_parser().parse_args(['campaign'])
        self.assertEqual(ns.max, 20)
        self.assertEqual(to_request(ns)[:2], ('campaign', {'verb': 'show'}))
        ns = build_parser().parse_args(['--max', '60', 'campaign', 'map', '--max', '5'])
        self.assertEqual((ns.max, to_request(ns)[1]), (60, {'verb': 'map', 'max': 5}))


if __name__ == '__main__':
    unittest.main()
