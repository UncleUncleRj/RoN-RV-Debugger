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
        self.assertEqual(allyask.parse(FOOD), {'what': 'resources', 'from': 1, 'to': 3, 'amount': 150, 'res': 'food'})
        self.assertEqual(allyask.parse(DEFEND), {'what': 'defence', 'from': 2, 'to': 3, 'enemies': 14})
        self.assertEqual(allyask.parse(ACCEPTS), {'what': 'answer', 'by': 3, 'yes': True, 'from': 1,
                                                  'kind': 'attack'})
        self.assertEqual(allyask.parse(SENT)['from'], 1)
        self.assertEqual(allyask.parse(GOES), {'what': 'goes', 'from': 1, 'why': 'waited long enough'})
        self.assertEqual(allyask.parse(ATTACKS), {'what': 'attacks', 'from': 1, 'target': 4})
        self.assertIsNone(allyask.parse(ANSWER))        # the panel's own line: the accepts line follows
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
        self.assertIn('diplomacy help 1, or refuse 1', text)
        self.assertIn('army move 26 290', text)
        self.assertIn('8 fighting units of yours are within 18 tiles', text)
        self.assertEqual(b.lines(6000 + 15 * 20), ['ally request open (RON Revived panel): player 1 asks you to join '
                                                   'an attack from tile (26, 290), about 40 s left -> diplomacy help 1 '
                                                   '| refuse 1'])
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
        self.assertIn('help gives the 150 food', b.ask_text(q))
        b.feed(SENT, frame=200)
        self.assertEqual(b.lines(200), [])

    def test_defence_and_its_expiry(self):
        b = allyask.Book(answer_s=45)
        q = b.feed(DEFEND, frame=100, me=3)['ask']
        text = b.ask_text(q)
        self.assertIn('defend one of its cities: 14 enemy units are near it', text)
        self.assertIn('Answer within 45 s', text)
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

    def test_message_lines_print_it_as_is(self):
        m = {'id': 4, 'kind': 'ally', 'text': 'ALLY REQUEST from player 1: it asks you for 150 food.', 'frame': 9}
        self.assertEqual(message_lines([m]), ['ALLY REQUEST from player 1: it asks you for 150 food.'])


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
