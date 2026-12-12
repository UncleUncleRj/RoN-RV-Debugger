"""order use: press a button `options` named, as the player command Options::exec would send for it
(docs/buttons.md, part A; layouts in docs/research/buttons.md)."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _test_state  # noqa: F401,E402
import buttons  # noqa: E402
import orders  # noqa: E402
from daemon import Daemon  # noqa: E402
from _order_fixtures import ME, FakeGame, daemon, obj, world  # noqa: E402


def E(code, t=-1, disabled=0, **kw):
    return dict({'code': code, 'type': t, 'disabled': disabled, 'gx': 0, 'gy': 0}, **kw)


def OK(**kw):
    return dict({'avail': 4, 'researching': False, 'pay': True, 'can_queue': True, 'queue_fail': 0,
                 'cost': [60, 40, 0, 0, 0, 0]}, **kw)


NAMES = {0x40: 'Hoplite', 0x42: 'Phalanx', 0x231: 'Writing', 0x281: 'Forced March', 0x282: 'Decoy'}
OPT = {4: 'OPTION_SPELL', 9: 'OPTION_MOVE_TO', 47: 'OPTION_TRAIN', 48: 'OPTION_RESEARCH', 50: 'OPTION_UPGRADE',
       193: 'OPTION_ASSIMILATE'}


def named(*entries):
    return buttons.name_entries(list(entries), OPT, NAMES.get)


class PlanUseTest(unittest.TestCase):
    def plan(self, e, ids='2000', **args):
        return orders.plan_use(named(e)[0], ME, dict(args, ids=ids), world())

    def test_upgrade_is_a_queue_up_of_the_buttons_type(self):
        j = self.plan(E(50, 0x42, check=OK()))[0]
        self.assertEqual((j['verb'], j['fn'], j['code'], j['args'], j['kind'], j['ids']),
                         ('train', 0x00941BE0, 0x18, [0x42, 1], 'building', [2000]))
        self.assertEqual([c['check'] for c in j['checks']], ['pay', 'can_queue'])

    def test_the_sent_line_names_the_button(self):
        j = self.plan(E(48, 0x42, check=OK(avail=2)))[0]
        line = orders.sent_line(j, {'sent': [2000], 'frame': 9}, 'Phalanx')
        self.assertTrue(line.startswith('upgrade to Phalanx sent at frame 9'), line)

    def test_research_and_train_count(self):
        j = self.plan(E(48, 0x231, check=OK()))[0]
        self.assertEqual((j['verb'], j['args']), ('research', [0x231, 1]))
        j = self.plan(E(47, 0x40, check=OK()), count=5)[0]
        self.assertEqual((j['verb'], j['args']), ('train', [0x40, 5]))

    def test_ability_at_once(self):
        j = self.plan(E(4, 0x281, craft=True, caster=1, valid=1, target=0), ids='1 2')[0]
        self.assertEqual((j['verb'], j['fn'], j['code'], j['len'], j['kind'], j['group'], j['ids']),
                         ('spell', 0x00941B80, 0x17, 0x15, 'unit', True, [1, 2]))
        self.assertEqual(j['args'], [0x281, -1, -1, 0, 0])
        # the click's own check first (Options::target_spell): GroupOut::validate_spell on the group, 0 = valid
        self.assertEqual(j['validate'], 0x007095E0)
        self.assertEqual(orders.job_args(j, ME - 1)['validate_va'], 0x007095E0)
        self.assertIn('validate_spell', orders.refusal('spell_invalid', 'Forced March', None, {}))

    def test_ability_at_a_tile_or_a_unit(self):
        e = E(4, 0x282, craft=True, caster=1, valid=1, target=8 | 2)
        with self.assertRaisesRegex(ValueError, 'aims at a unit or a tile'):
            self.plan(e, ids='1')
        j = self.plan(e, ids='1', x=12, y=20)[0]
        self.assertEqual(j['args'], [0x282, -1, -1] + list(orders.world_xy(12, 20)))
        w = world(seen={(2, 5)})
        j = orders.plan_use(named(e)[0], ME, {'ids': '1', 'target': '2:5'}, w)[0]
        self.assertEqual(j['args'], [0x282, 5, 1] + list(orders.world_xy(30, 30)))

    def test_ability_refused_when_no_caster_can(self):
        with self.assertRaisesRegex(ValueError, 'cannot be cast now'):
            self.plan(E(4, 0x281, craft=True, caster=1, valid=-1, target=0), ids='1')

    def test_an_instant_ability_is_not_called_nothing(self):
        # seen live: Forced March acts at once and leaves no cast order, yet it spent the craft points
        reads = [{'id': 11, 'orders': 0, 'first': None, 'was': {'orders': 0, 'ptr': None, 'first': None}}]
        line = orders.outcome_line('spell', reads)
        self.assertNotIn('nothing', line)
        self.assertIn('notices', line)

    def test_market(self):
        j = self.plan(E(60, 1, price=87))[0]
        self.assertEqual((j['verb'], j['fn'], j['code'], j['len'], j['kind'], j['group'], j['args']),
                         ('sell', 0x00942A80, 0x2F, 0x0D, 'leader', False, [1, 0]))
        j = self.plan(E(57, 0, price=120))[0]
        self.assertEqual((j['fn'], j['code'], j['args']), (0x00942A30, 0x2E, [0, 0]))
        with self.assertRaisesRegex(ValueError, 'fewer than 100 timber'):
            self.plan(E(60, 1, disabled=1, price=87))

    def test_city_gather(self):
        j = self.plan(E(56))[0]
        self.assertEqual((j['verb'], j['fn'], j['code'], j['len'], j['kind'], j['args']),
                         ('city_gather', 0x009419D0, 0x12, 9, 'building', [-1]))
        self.assertEqual(self.plan(E(53))[0]['args'], [0x1A1])

    def test_endless(self):
        j = orders.plan_endless(ME, {'ids': '2000'}, world(), True)[0]
        self.assertEqual((j['verb'], j['fn'], j['code'], j['len'], j['kind'], j['args']),
                         ('endless', 0x00941F80, 0x21, 9, 'building', [0x40, 0]))

    def test_buttons_with_a_verb_or_no_wire_path(self):
        with self.assertRaisesRegex(ValueError, 'use order move'):
            self.plan(E(9), ids='1')
        with self.assertRaisesRegex(ValueError, 'not by wire yet'):
            self.plan(E(193))

    def test_a_queue_button_that_cannot_be_queued_is_refused_before_sending(self):
        with self.assertRaisesRegex(ValueError, 'too few resources'):
            self.plan(E(50, 0x42, check=OK(pay=False, can_queue=False, queue_fail=5)))

    def test_new_specs_are_not_plain_verbs(self):
        for v in ('spell', 'buy', 'sell', 'city_gather', 'endless', 'use'):
            self.assertNotIn(v, orders.SPECS)
        with self.assertRaisesRegex(ValueError, 'order verb is one of'):
            orders.plan('sell', ME, {'ids': '2000'}, world())


def options_reply(groups, queued):
    """The options job's answer per building id or unit tuple: id -> (entries, endless)."""
    def reply(args):
        out = []
        for grp in args['groups']:
            key = grp['ids'][0] if grp['buildings'] else tuple(grp['ids'])
            entries, endless = groups.get(key, ([], None))
            rec = {'ids': grp['ids'], 'dropped': [], 'entries': entries, 'queue_max': 5, 'queued': queued[0]}
            if endless is not None:
                rec['endless'] = endless
            out.append(rec)
        return {'groups': out, 'restored': True}
    return reply


class UseGame(FakeGame):
    def __init__(self, groups, refuse_ids=()):
        super().__init__()
        self.queued = [1]
        self.reply = options_reply(groups, self.queued)
        self.refuse_ids = set(refuse_ids)

    @property
    def reply_queued(self):
        return self.queued[0]

    @reply_queued.setter
    def reply_queued(self, n):
        self.queued[0] = n

    def job(self, kind, args, deadline_ms):
        if kind == 'options':
            self.jobs.append((kind, args))
            return self.reply(args)
        if kind == 'order' and set(args['ids']) & self.refuse_ids:
            self.jobs.append((kind, args))
            return {'ok': False, 'frame': 901, 'accepted': False, 'refused': 'can_queue', 'sent': [], 'dropped': []}
        return super().job(kind, args, deadline_ms)


class OpUseTest(unittest.TestCase):
    def make(self, g):
        d = daemon(g)
        self.addCleanup(lambda: [p.stop() for p in d._patches])
        for p in (mock.patch.object(Daemon, 'option_names', lambda self: OPT),
                  mock.patch.object(Daemon, '_button_name', lambda self, g, t: NAMES.get(t)),
                  mock.patch.object(Daemon, '_own_buildings', lambda self, g, me: [
                      dict(o, queued=0) for o in world().objects.values() if o['who'] == ME and
                      o['kind'] == 'building'])):
            p.start()
            self.addCleanup(p.stop)
        return d

    def orders_sent(self, g):
        return [a for k, a in g.jobs if k == 'order']

    def test_upgrade_at_two_barracks_one_refused(self):
        up = E(50, 0x42, check=OK())
        g = UseGame({2000: ([up], None), 2002: ([up], None)}, refuse_ids={2002})
        d = self.make(g)
        rep = d.handle({'op': 'order', 'args': {'verb': 'use', 'ids': '2000 2002', 'button': 'upgrade phalanx'}})
        self.assertTrue(rep['ok'], rep.get('error'))
        sent = self.orders_sent(g)
        self.assertEqual([a['ids'] for a in sent], [[2000], [2002]])
        self.assertEqual(sent[0]['args'], [0x42, 1])
        text = '\n'.join(rep['data']['lines'])
        self.assertIn('#2002', text)
        self.assertIn('none of these buildings can queue', text)

    def test_endless_on_when_on_sends_nothing(self):
        g = UseGame({2000: ([], True)})
        d = self.make(g)
        rep = d.handle({'op': 'order', 'args': {'verb': 'use', 'ids': '2000', 'button': 'endless', 'on': True}})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertEqual(self.orders_sent(g), [])
        self.assertIn('already on', '\n'.join(rep['data']['lines']))

    def test_endless_off_sends_the_toggle(self):
        g = UseGame({2000: ([], True)})
        d = self.make(g)
        rep = d.handle({'op': 'order', 'args': {'verb': 'use', 'ids': '2000', 'button': 'endless', 'off': True}})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertEqual(self.orders_sent(g)[0]['args'], [0x40, 0])

    def test_endless_on_names_the_units_bought_before(self):
        # the person's lesson (2026-12-10): bought units stay queued behind an endless queue and train after it stops
        g = UseGame({2000: ([], False)})
        g.reply_queued = 4
        d = self.make(g)
        rep = d.handle({'op': 'order', 'args': {'verb': 'use', 'ids': '2000', 'button': 'endless', 'on': True}})
        self.assertTrue(rep['ok'], rep.get('error'))
        text = '\n'.join(rep['data']['lines'])
        self.assertIn('#2000: 3 more units wait behind the one in production', text)
        self.assertIn('order unqueue --ids 2000 --slot 1, once for each', text)
        self.assertEqual(self.orders_sent(g)[0]['args'], [0x40, 0])

    def test_endless_off_names_the_units_still_queued(self):
        g = UseGame({2000: ([], True)})
        g.reply_queued = 2
        d = self.make(g)
        rep = d.handle({'op': 'order', 'args': {'verb': 'use', 'ids': '2000', 'button': 'endless', 'off': True}})
        text = '\n'.join(rep['data']['lines'])
        self.assertIn('#2000: 1 more unit waits behind the one in production; turning the endless queue off still '
                      'trains them', text)

    def test_endless_on_with_one_queued_says_nothing_more(self):
        g = UseGame({2000: ([], False)})
        d = self.make(g)
        rep = d.handle({'op': 'order', 'args': {'verb': 'use', 'ids': '2000', 'button': 'endless', 'on': True}})
        self.assertNotIn('more unit', '\n'.join(rep['data']['lines']))

    def test_endless_on_needs_a_unit_in_the_queue(self):
        g = UseGame({2000: ([], False)})
        g.reply_queued = 0
        d = self.make(g)
        rep = d.handle({'op': 'order', 'args': {'verb': 'use', 'ids': '2000', 'button': 'endless', 'on': True}})
        self.assertFalse(rep['ok'])
        self.assertIn('needs a unit in its queue', rep['error'])
        self.assertEqual(self.orders_sent(g), [])

    def test_endless_needs_on_or_off(self):
        d = self.make(UseGame({2000: ([], False)}))
        rep = d.handle({'op': 'order', 'args': {'verb': 'use', 'ids': '2000', 'button': 'endless'}})
        self.assertFalse(rep['ok'])
        self.assertIn('--on or --off', rep['error'])

    def test_ambiguous_and_unknown_names(self):
        g = UseGame({2000: ([E(47, 0x40, check=OK()), E(50, 0x42, check=OK())], None)})
        d = self.make(g)
        rep = d.handle({'op': 'order', 'args': {'verb': 'use', 'ids': '2000', 'button': 'up hop'}})
        self.assertFalse(rep['ok'])
        self.assertIn('no button', rep['error'])
        self.assertIn('upgrade to Phalanx', rep['error'])
        rep = d.handle({'op': 'order', 'args': {'verb': 'use', 'ids': '2000', 'button': ''}})
        self.assertFalse(rep['ok'])
        self.assertIn('name the button', rep['error'])
        self.assertEqual(self.orders_sent(g), [])

    def test_market_sends_once_for_the_leader(self):
        g = UseGame({2000: ([E(60, 1, price=87)], None), 2002: ([E(60, 1, price=87)], None)})
        d = self.make(g)
        rep = d.handle({'op': 'order', 'args': {'verb': 'use', 'ids': '2000 2002', 'button': 'sell timber'}})
        self.assertTrue(rep['ok'], rep.get('error'))
        sent = self.orders_sent(g)
        self.assertEqual(len(sent), 1)
        self.assertEqual((sent[0]['kind'], sent[0]['group'], sent[0]['args']), ('leader', False, [1, 0]))

    def test_ability_for_units(self):
        g = UseGame({(1, 2): ([E(4, 0x281, craft=True, caster=1, valid=1, target=0)], None)})
        d = self.make(g)
        rep = d.handle({'op': 'order', 'args': {'verb': 'use', 'ids': '1 2', 'button': 'ability forced march'}})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertEqual(self.orders_sent(g)[0]['args'], [0x281, -1, -1, 0, 0])



class WiringTest(unittest.TestCase):
    def test_mcp_order_takes_use(self):
        import mcp_tools
        t = mcp_tools.BY_NAME['order']
        props = t['inputSchema']['properties']
        self.assertIn('use', props['verb']['enum'])
        for k in ('button', 'on', 'off'):
            self.assertIn(k, props)
        self.assertIn('order use', t['description'])

    def test_cli_order_use(self):
        from rondbg import build_parser, to_request
        ns = build_parser().parse_args(['order', 'use', '--ids', '2000', '2002', '--button', 'upgrade phalanx'])
        self.assertEqual(to_request(ns)[:2], ('order', {'verb': 'use', 'ids': '2000 2002',
                                                        'button': 'upgrade phalanx'}))
        ns = build_parser().parse_args(['order', 'use', '--ids', '2000', '--button', 'endless', '--on'])
        self.assertEqual(to_request(ns)[1]['on'], True)

if __name__ == '__main__':
    unittest.main()
