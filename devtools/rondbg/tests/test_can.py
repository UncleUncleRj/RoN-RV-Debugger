"""Two reads for Wire play: your own buildings in `units` (ids, tiles, queue), and `can` (what each of your buildings
can queue now, with cost and the reason when not), from the same engine checks the order job makes
(docs/wire-play.md, "Information" -> "Reads, pulled"; docs/research/orders.md)."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
from common import MAP, PDB  # noqa: E402
from daemon import Daemon  # noqa: E402
from pdbtypes import PdbTypes  # noqa: E402
import mcp_tools  # noqa: E402
import orders  # noqa: E402
from rondbg import build_parser, to_request  # noqa: E402
from rules import FILTER_BUILT, mode_rule  # noqa: E402
from symbols import Symbols  # noqa: E402
import units  # noqa: E402

S = Symbols.load(MAP)
P = PdbTypes.load(PDB)
ME = 1
NAMES = {0x32: 'Citizen', 0x40: 'Hoplite', 0x41: 'Slinger', 0x220: 'Classical Age', 0x230: 'Bronze Working',
         0x231: 'Writing', 0x232: 'Pottery'}


def b(oid, name, x, y, queued=0):
    return {'id': oid, 'type': name, 'military': False, 'x': x, 'y': y, 'hp': 100, 'max_hp': 100, 'queued': queued}


OWN_B = [b(2000, 'Small City', 10, 10, queued=2), b(2001, 'Barracks', 14, 12), b(2002, 'Library', 12, 15)]
OWN_U = [{'id': 1, 'type': 'Hoplite', 'military': True, 'x': 11, 'y': 11, 'hp': 50, 'max_hp': 50}]
ENEMY_B = [b(2000, 'Small City', 70, 70)]
COST = [50, 0, 0, 0, 0, 0]


def item(t, avail=4, pay=True, cq=True, qf=0, researching=False, cost=COST, researched=False):
    return {'type': t, 'avail': avail, 'pay': pay, 'can_queue': cq, 'queue_fail': qf, 'researching': researching,
            'researched': researched, 'cost': list(cost)}


JOB = {'buildings': [
    {'id': 2000, 'queued': 2, 'queue_max': 5, 'items': [
        item(0x32), item(0x220, pay=False, cq=False, qf=5, cost=[400, 400, 0, 0, 0, 0])]},
    {'id': 2001, 'queued': 0, 'queue_max': 5, 'items': [
        item(0x40), item(0x41, avail=2, cq=False, qf=1), item(0x40, cq=False, qf=2)]},
    {'id': 2002, 'queued': 0, 'queue_max': 5, 'items': [
        item(0x230, researching=True, cq=False, qf=1), item(0x231),
        item(0x232, researched=True, cq=False, qf=1)]}]}


class FakeRpc:
    def status(self):
        return {'mp': False, 'playing': True, 'frame': 900, 'paused': False}


class FakeGame:
    def __init__(self):
        self.rpc = FakeRpc()
        self.jobs = []
        self.altered = []
        self.info = {}
        self.pid = 3
        self.run = None
        self.owned = True
        self.sym = S

    def alive(self):
        return True

    def needs_stop(self):
        return True

    def job(self, kind, args, deadline_ms):
        self.jobs.append((kind, args))
        if kind == 'options':          # can reads the queue buttons of options (job 'options', one building each)
            groups = []
            for grp in args['groups']:
                rec = next((x for x in JOB['buildings'] if x['id'] in grp['ids']), None)
                if rec is None:
                    groups.append({'ids': grp['ids'], 'dropped': [[grp['ids'][0], 'gone']], 'entries': []})
                    continue
                groups.append({'ids': [rec['id']], 'dropped': [], 'queued': rec['queued'],
                               'queue_max': rec['queue_max'],
                               'entries': [{'code': 47 if kind_of(it['type']) == 'unit' else 48, 'type': it['type'],
                                            'disabled': 0, 'gx': 0, 'gy': 0,
                                            'check': {k: v for k, v in it.items() if k != 'type'}}
                                           for it in rec['items']]})
            return {'groups': groups, 'restored': True}
        return {'objects': [], 'tiles': []}


def kind_of(i):
    return 'unit' if orders.UNIT_FIRST <= i <= orders.UNIT_LAST else 'tech'


def daemon(game, sight='insight', play='wire'):
    d = Daemon(sym=S, types=P)
    d.game = game
    d.play_mode, d.sight = play, sight
    blds = {ME: OWN_B, 2: ENEMY_B}

    def type_index(self, g, name, kind):
        for i, n in NAMES.items():
            if n.lower() == str(name).lower() and kind_of(i) == kind:
                return i
        raise ValueError('no %s type named %r' % (kind, name))
    patches = [mock.patch.object(Daemon, '_me', lambda self, g: ME),
               mock.patch.object(Daemon, '_units_of', lambda self, g, who: [dict(u) for u in OWN_U] if who == ME
                                 else []),
               mock.patch.object(Daemon, '_buildings_of', lambda self, g, who: [dict(x) for x in blds.get(who, [])]),
               mock.patch.object(Daemon, '_own_buildings', lambda self, g, me: [dict(x) for x in OWN_B]),
               mock.patch.object(Daemon, 'type_name', lambda self, g, i, shown=True: NAMES.get(i)),
               mock.patch.object(Daemon, 'order_type_index', type_index),
               mock.patch.object(Daemon, '_type_count', lambda self, g: 0x300),
               mock.patch.object(Daemon, 'players', lambda self, g, shared=False: [])]
    for p in patches:
        p.start()
    d._patches = patches
    return d


class Case(unittest.TestCase):
    def make(self, *a, **kw):
        d = daemon(*a, **kw)
        self.addCleanup(lambda: [p.stop() for p in d._patches])
        return d


class UnitsBuildingsTest(Case):
    def test_units_lists_own_buildings(self):
        for sight in ('insight', 'engine'):
            d = self.make(FakeGame(), sight=sight)
            rep = d.handle({'op': 'units'})
            self.assertTrue(rep['ok'], rep.get('error'))
            text = '\n'.join(rep['data']['lines'])
            self.assertIn('3 buildings', text)
            self.assertIn('#2000 at (10, 10), queue 2', text)
            self.assertIn('#2001 at (14, 12)', text)
            self.assertIn('Library: #2002 at (12, 15)', text)
            self.assertEqual([x['id'] for x in rep['data']['buildings']], [2000, 2001, 2002])

    def test_building_lines_queue_only_when_known(self):
        lines = units.building_lines([dict(ENEMY_B[0])] + [{k: v for k, v in OWN_B[1].items() if k != 'queued'}])
        self.assertNotIn('queue', '\n'.join(lines))

    def test_player_buildings_reads_queue_for_own_only(self):
        # units.player_buildings(queue=True) adds BuildData::queued (+0x82); without it no queue key
        mem = {}
        objs, arr, p = 0x10000, 0x20000, 0x30000
        mem[0x00C0618C] = objs.to_bytes(4, 'little')
        mem[objs + 0x184] = (2001).to_bytes(4, 'little')          # buildings 2000 .. [objects + 0x184 + 4 who] - 1
        mem[objs + 0x14] = arr.to_bytes(4, 'little')
        mem[arr + 4 * 2000] = p.to_bytes(4, 'little')
        rec = bytearray(0x28)
        rec[8], rec[9] = 1, 0
        rec[0x18:0x1C] = (0x40000).to_bytes(4, 'little')
        rec[0x10:0x14] = (10 * 192 ^ 0x63637).to_bytes(4, 'little')
        rec[0x14:0x18] = (12 * 192 ^ 0x63637).to_bytes(4, 'little')
        rec[0x20:0x24] = (100).to_bytes(4, 'little')
        mem[p] = bytes(rec)
        mem[p + 0x82] = bytes([3])
        mem[p + 0x72] = (1).to_bytes(2, 'little')                 # BuildData::city
        mem[0x40004] = (0x19F).to_bytes(4, 'little')

        class G:
            base = 0x400000

            def read(self, addr, n):
                return mem[addr][:n]
        got = units.player_buildings(G(), 0, lambda t: 'Small City', queue=True)
        self.assertEqual((got[0]['id'], got[0]['queued'], got[0]['city']), (2000, 3, 1))
        self.assertNotIn('queued', units.player_buildings(G(), 0, lambda t: 'Small City')[0])


class CanTest(Case):
    def test_can_lists_available_and_why_not(self):
        g = FakeGame()
        d = self.make(g)
        rep = d.handle({'op': 'can', 'args': {'ids': '2000 2001 2002'}})
        self.assertTrue(rep['ok'], rep.get('error'))
        kind, args = g.jobs[-1]
        self.assertEqual(kind, 'options')                          # the panel's own list (docs/buttons.md)
        self.assertEqual((args['who'], args['mode'], [x['ids'] for x in args['groups']]),
                         (0, 0, [[2000], [2001], [2002]]))
        text = '\n'.join(rep['data']['lines'])
        self.assertIn('Citizen: yes, 50f', text)
        self.assertIn('Classical Age: no, too few resources (400f 400t)', text)
        self.assertIn('Hoplite: yes', text)
        self.assertIn('Slinger: no, not available to you yet', text)
        self.assertIn('no, the building\'s queue is full', text)
        self.assertIn('Bronze Working: no, being researched', text)
        self.assertIn('Pottery: no, already researched', text)
        self.assertIn('Writing: yes', text)
        self.assertIn('queue 2/5', text)
        cz = rep['data']['buildings'][0]['items'][0]
        self.assertEqual((cz['name'], cz['kind'], cz['ok'], cz['why'], cz['cost']),
                         ('Citizen', 'unit', True, None, {'food': 50}))

    def test_can_names_are_what_order_accepts(self):
        d = self.make(FakeGame())
        rep = d.handle({'op': 'can', 'args': {'ids': '2000'}})
        for it in rep['data']['buildings'][0]['items']:
            self.assertEqual(d.order_type_index(d.game, it['name'], it['kind']), it['type'])

    def test_can_refuses_foreign_and_missing_alike(self):
        g = FakeGame()
        d = self.make(g)
        msgs = []
        for ids in ('2:2000', '2009'):
            rep = d.handle({'op': 'can', 'args': {'ids': ids}})
            self.assertFalse(rep['ok'])
            msgs.append(rep['error'].replace(ids if ':' in ids else '1:' + ids, 'T'))
        self.assertEqual(msgs[0], msgs[1])
        self.assertEqual(msgs[0], orders.HIDDEN % 'T')
        self.assertEqual([k for k, _a in g.jobs if k in ('can', 'options')], [])
        rep = d.handle({'op': 'can', 'args': {'ids': '1'}})                 # a unit, not a building
        self.assertFalse(rep['ok'])

    def test_mode_row(self):
        self.assertEqual(tuple(mode_rule('can', {}, p, s) for p, s in (('wire', 'insight'), ('wire', 'engine'),
                                                                       ('lmh', 'insight'), ('lmh', 'engine'))),
                         ('filtered', 'run', 'refused', 'run'))
        self.assertIn('can', FILTER_BUILT)                     # own side only: it runs on In sight
        d = self.make(FakeGame(), play='lmh', sight='insight')
        rep = d.handle({'op': 'can', 'args': {'ids': '2000'}})
        self.assertFalse(rep['ok'])
        self.assertIn('refused by Matrix Vision', rep['error'])

    def test_mcp_and_cli(self):
        t = mcp_tools.BY_NAME['can']
        self.assertEqual((t['op'], t['inputSchema']['required']), ('can', ['ids']))
        self.assertIn('buildings', mcp_tools.BY_NAME['units']['description'])
        for words in (['2000', '2001'], ['2000,2001']):
            op, args, _t = to_request(build_parser().parse_args(['can', '--ids'] + words))
            self.assertEqual((op, args), ('can', {'ids': '2000 2001'}))


if __name__ == '__main__':
    unittest.main()
