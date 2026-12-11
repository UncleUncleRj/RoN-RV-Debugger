"""allyask.py: RON Revived's ally requests read from its log (the lines are run 2026-12-10-001's, where the Turks,
the mod's player 0 = the debugger's player 1, asked the agent, the mod's player 2 = player 3)."""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import allyask  # noqa: E402
from talk import message_lines  # noqa: E402

T = '2026-12-10 00:07:02  '
ATTACK = T + 'ally request: player 0 asks player 2 to join an attack (army of 7 at cell 6,72)'
ANSWER = T + "ally request: player 2 answers player 0's attack request with taunt 78"
ACCEPTS = T + "ally request: player 2 accepts player 0's attack request (taunt 78, computer request -1)"
GOES = T + "ally request: player 0's army goes (waited long enough)"
FOOD = T + 'ally request: player 0 asks player 2 for 150 of resource 0 (wants type 0x220, has 257 of 404)'
SENT = T + 'ally request: accepted, player 2 sends 150 of resource 0 to player 0 (has 474; ally has 290)'
DEFEND = T + 'ally request: player 1 asks player 2 to defend a city (14 enemy units near)'
EXPIRED = T + "ally request: player 1's request ran out unanswered"
ATTACKS = T + "ally request: player 0's army attacks player 3"
STATUS = T + 'ally status: player 0 (minute 5): a request is open; armies that marched 1, asked to join 1'


class ParseTest(unittest.TestCase):
    def test_lines(self):
        self.assertEqual(allyask.parse(ATTACK), {'what': 'attack', 'from': 1, 'to': 3, 'army': 7, 'tile': (26, 290)})
        self.assertEqual(allyask.parse(FOOD), {'what': 'resources', 'from': 1, 'to': 3, 'amount': 150, 'res': 'food',
                                               'wants': 0x220, 'has': 257, 'cost': 404})
        self.assertNotIn('cost', allyask.parse(FOOD.split(' (wants')[0]))      # an older mod's line
        self.assertEqual(allyask.parse(DEFEND), {'what': 'defence', 'from': 2, 'to': 3, 'enemies': 14})
        self.assertEqual(allyask.parse(ACCEPTS), {'what': 'answer', 'by': 3, 'yes': True, 'from': 1,
                                                  'kind': 'attack'})
        self.assertEqual(allyask.parse(SENT)['from'], 1)
        self.assertEqual(allyask.parse(GOES), {'what': 'goes', 'from': 1, 'why': 'waited long enough'})
        self.assertEqual(allyask.parse(ATTACKS), {'what': 'attacks', 'from': 1, 'target': 4})
        # the panel's own line for an attack or a defence (the accepts line follows): what press waits for
        self.assertEqual(allyask.parse(ANSWER), {'what': 'taunted', 'by': 3, 'from': 1, 'kind': 'attack', 'taunt': 78})
        self.assertIsNone(allyask.parse(STATUS))
        self.assertIsNone(allyask.parse('camera ready'))

    def test_muster_tile_is_the_cell_centre(self):
        # allyreq.c: x = cx * CELL + CELL / 2 world units, CELL 768 = 4 tiles of 192
        self.assertEqual(allyask.muster_tile(6, 72), ((6 * 768 + 384) // 192, (72 * 768 + 384) // 192))


class BookTest(unittest.TestCase):
    def test_attack_ask_answer_wait_march(self):
        b = allyask.Book()
        ev = b.feed(ATTACK, frame=6000, me=3)
        q = ev['ask']
        text = b.ask_text(q, {1: 'Suleiman the Magnificent'})
        self.assertTrue(text.startswith('ALLY REQUEST from player 1 (Suleiman the Magnificent): it asks you to join '
                                        'an attack: its army of 7 gathers at tile (26, 290).'), text)
        self.assertIn('diplomacy help 1 --why "...", or diplomacy refuse 1 --why "..."', text)
        self.assertIn("presses Accept or Decline on the mod's panel", text)
        self.assertIn('army move 26 290', text)
        self.assertIn('8 fighting units of yours are within 18 tiles', text)
        self.assertEqual(b.lines(6000 + 15 * 20), ['ally request open (RON Revived panel): player 1 asks you to join '
                                                   'an attack from tile (26, 290), about 40 s left -> diplomacy help 1 '
                                                   '--why ... | refuse 1 --why ...'])
        panel = {'player': 1, 'accept': (796, 323), 'decline': (940, 323)}
        self.assertTrue(b.lines(6300, panel=panel)[0].endswith('; on screen now: Accept at (796, 323), Decline at '
                                                               '(940, 323)'))
        self.assertNotIn('on screen', b.lines(6300, panel=dict(panel, player=2))[0])
        b.feed(ACCEPTS, frame=6300, me=3)
        self.assertIsNone(b.request(1))
        lines = b.lines(6300)
        self.assertEqual(len(lines), 1)
        self.assertIn('ally army waits for yours at tile (26, 290)', lines[0])
        self.assertIn('marches in about 90 s anyway', lines[0])
        ev = b.feed(GOES, frame=7000, me=3)
        self.assertIn('ALLY ARMY MARCHES: player 1', ev['text'])
        self.assertEqual(b.lines(7000), [])
        self.assertIn("ALLY ATTACK: player 1's army attacks player 4", b.feed(ATTACKS, frame=7100)['text'])

    def test_resources_closed_by_the_gift_line(self):
        b = allyask.Book()
        q = b.feed(FOOD, frame=100)['ask']
        self.assertIn('it asks you for 150 food', b.ask_text(q))
        self.assertIn('It has 257 of the 404 food its next purchase costs.', b.ask_text(q))
        self.assertIn('help: the mod sends the 150 food itself.', b.ask_text(q))
        b.feed(SENT, frame=200)
        self.assertEqual(b.lines(200), [])

    def test_defence_and_its_expiry(self):
        b = allyask.Book(answer_s=45)
        q = b.feed(DEFEND, frame=100, me=3)['ask']
        text = b.ask_text(q)
        self.assertIn('defend one of its cities: 14 enemy units are near it', text)
        self.assertIn('answer within 45 s with your reason', text)
        self.assertIn('seen 2', text)
        ev = b.feed(EXPIRED, frame=800)
        self.assertEqual(ev['text'], "ALLY REQUEST CLOSED: player 2's defence request ran out unanswered")
        self.assertIsNone(b.request(2))

    def test_requests_to_another_player_are_not_yours(self):
        b = allyask.Book()
        ev = b.feed(ATTACK, frame=100, me=2)
        self.assertNotIn('ask', ev)
        self.assertEqual(b.lines(100), [])
        self.assertIn('ask', allyask.Book().feed(ATTACK, frame=100, me=None))    # unknown seat: counted as yours

    def test_answered_by_the_agent(self):
        b = allyask.Book(wait_s=60)
        b.feed(ATTACK, frame=100)
        b.answered(1, True, frame=150)
        self.assertIsNone(b.request(1))
        self.assertIn('marches in about 60 s anyway', b.lines(150)[0])
        b.feed(ACCEPTS, frame=165)              # the log's line after it changes nothing more
        self.assertEqual(len(b.lines(165)), 1)
        b.feed(FOOD, frame=200)
        b.answered(1, False)
        self.assertEqual(len(b.lines(200)), 1)

    def test_a_taunt_answers_the_oldest_request_of_its_kind(self):
        b = allyask.Book()
        b.feed(ATTACK, frame=100)
        b.feed(T + 'ally request: player 3 asks player 2 to join an attack (army of 9 at cell 1,1)', frame=200)
        b.feed(FOOD.replace('player 0 asks', 'player 4 asks'), frame=210)
        self.assertEqual(b.first_taunt(4), 1)
        self.assertIsNone(b.first_taunt(1))
        self.assertIsNone(b.first_taunt(5))     # resources: no taunt

    def test_stale_entries_and_a_new_match(self):
        b = allyask.Book(answer_s=60)
        b.feed(ATTACK, frame=1000)
        self.assertEqual(len(b.lines(1000 + 15 * 69)), 1)
        self.assertEqual(b.lines(1000 + 15 * 71), [])       # 60 s + 10 s grace
        b.feed(ATTACK, frame=5000)
        b.feed(FOOD, frame=10)                              # frames went back: a new match
        self.assertEqual([q['kind'] for q in b.open.values()], ['resources'])

    def test_the_facts_to_weigh_it_by(self):
        b = allyask.Book()
        q = b.feed(FOOD, frame=100)['ask']
        text = b.ask_text(q, {1: 'Suleiman'}, {'want': 'Granary', 'stock': 600, 'per_min': 45, 'army': 12,
                                                'ally': {'score': 900, 'military': 7},
                                                'you': {'score': 1300, 'military': 12}})
        self.assertIn('It saves for a Granary and has 257 of the 404 food it costs.', text)
        self.assertIn('You have 600 food (+45/min): 450 after giving.', text)
        self.assertIn('Its score 900 with 7 military; yours 1300 with 12.', text)
        self.assertIn('It saves for an Archer', b.ask_text(q, None, {'want': 'Archer'}))
        d = b.feed(DEFEND, frame=120)['ask']
        self.assertIn('You have 12 fighting units; 14 enemy units are near its city.',
                      b.ask_text(d, None, {'army': 12}))

    def test_which_request_the_panel_shows(self):
        b = allyask.Book(answer_s=60)
        self.assertIsNone(b.on_panel())
        b.feed(ATTACK, frame=100)
        b.feed(DEFEND, frame=200)
        self.assertEqual(b.on_panel(), 1)                   # the oldest open one
        b.answered(1, False, frame=300)                     # on the panel: gone from it
        self.assertEqual(b.on_panel(), 2)
        b.feed(ATTACK, frame=400)
        b.answered(1, True, frame=450, on_panel=False)      # by order: the mod still shows it until it runs out
        self.assertEqual(b.on_panel(450), 2)                # 2 came first
        b.answered(2, True, frame=460)
        self.assertEqual(b.on_panel(460), 1)                # the ghost
        self.assertIsNone(b.on_panel(400 + 61 * 15))        # its time is up
        b.feed(ATTACK, frame=2000)
        b.answered(1, True, frame=2010, on_panel=False)
        b.feed(EXPIRED.replace("player 1's", "player 0's"), frame=2100)
        self.assertIsNone(b.on_panel(2100))                 # its ran-out line ends it

    def test_message_lines_print_it_as_is(self):
        m = {'id': 4, 'kind': 'ally', 'text': 'ALLY REQUEST from player 1: it asks you for 150 food.', 'frame': 9}
        self.assertEqual(message_lines([m]), ['ALLY REQUEST from player 1: it asks you for 150 food.'])


class LogTest(unittest.TestCase):
    """answered_in_log: the mod's own line for an answer given on its panel, past the offset read before the click."""
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='allyask-'))
        self.log = self.tmp / 'ron_camera.log'
        self.log.write_bytes((FOOD + '\r\n').encode('utf-8'))
        self.off = allyask.log_size(self.log)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def add(self, *lines):
        with open(self.log, 'ab') as fh:
            fh.write(''.join(x + '\r\n' for x in lines).encode('utf-8'))

    def test_paths(self):
        self.assertEqual(allyask.log_path(self.tmp), self.tmp / 'plugins' / 'RON Revived' / 'ron_camera.log')
        self.assertIsNone(allyask.log_size(self.tmp / 'none.log'))
        self.assertFalse(allyask.answered_in_log(self.log, None, 1, 3, 'resources', True))

    def test_resources(self):
        self.assertFalse(allyask.answered_in_log(self.log, self.off, 1, 3, 'resources', True))
        self.add(SENT)
        self.assertTrue(allyask.answered_in_log(self.log, self.off, 1, 3, 'resources', True))
        self.assertFalse(allyask.answered_in_log(self.log, self.off, 1, 4, 'resources', True))    # another giver
        self.assertFalse(allyask.answered_in_log(self.log, self.off, 1, 3, 'resources', False))
        self.add(T + 'ally request: declined, player 0')
        self.assertTrue(allyask.answered_in_log(self.log, self.off, 1, 3, 'resources', False))
        self.assertFalse(allyask.answered_in_log(self.log, allyask.log_size(self.log), 1, 3, 'resources', False))

    def test_attack_and_defence_by_taunt(self):
        self.add(ANSWER)                                        # taunt 78: coming
        self.assertTrue(allyask.answered_in_log(self.log, self.off, 1, 3, 'attack', True))
        self.assertFalse(allyask.answered_in_log(self.log, self.off, 1, 3, 'attack', False))
        self.assertFalse(allyask.answered_in_log(self.log, self.off, 1, 3, 'defence', True))
        self.add(T + "ally request: player 2 answers player 1's defence request with taunt %d" % allyask.TAUNT_NO)
        self.assertTrue(allyask.answered_in_log(self.log, self.off, 2, 3, 'defence', False))


class SettingsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='allyask-'))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_defaults_and_the_ini(self):
        self.assertEqual(allyask.settings(self.tmp), (allyask.ANSWER_S, allyask.WAIT_S))
        d = self.tmp / 'plugins' / 'RON Revived'
        d.mkdir(parents=True)
        (d / 'ron_camera.ini').write_text('[gameplay]\r\nally_request_answer=45 ; seconds\r\nally_attack_wait=x\r\n',
                                          encoding='utf-8')
        self.assertEqual(allyask.settings(self.tmp), (45, allyask.WAIT_S))


if __name__ == '__main__':
    unittest.main()
