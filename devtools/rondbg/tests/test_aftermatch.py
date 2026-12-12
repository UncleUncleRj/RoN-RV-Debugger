"""The after-battle report (aftermatch.py; docs/aftermatch.md): the collector, the verdict and its wording, the text
file, the Recorder writing it at a match's end, and the event the window's end screen takes."""
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import aftermatch  # noqa: E402
import commands  # noqa: E402
import youplay  # noqa: E402
from _recorder_fixtures import Clock, FakeShots  # noqa: E402

CHAIRS = {'victories': 'Musical Chairs', 'chairs': '2  Minutes', 'eliminations': 'Sudden Death',
          'gamespeeds': 'Normal'}


def row(n, name, score, you=False, team=1, defeated=False, nation='Indians'):
    return {'player': n, 'name': name, 'nation': nation, 'team': team, 'colour': '#ff0000', 'age': 'Ancient',
            'cities': 1, 'military': 3, 'pop': 9, 'human': False, 'you': you, 'team_score': None, 'score': score,
            'defeated': defeated}


def run_004(col):
    """Run 2026-12-10-004 in small: three players, Musical Chairs every 2 minutes, ours lowest; the game said
    "Agent Smith defeated." at 2:00 and quit before the Players strip read the defeated flag."""
    col.reset(0)
    for f in range(0, 1800, 45):
        col.players([row(1, 'Agent Smith', 20 + f // 60, you=True), row(2, 'Napoleon', 30 + f // 40, team=2),
                     row(3, 'Bismarck', 25 + f // 50, team=3)], f)
    col.notice('notice', 'Agent Smith defeated.', 1800)


class CollectorTest(unittest.TestCase):
    def test_musical_chairs_defeat_from_the_games_words(self):
        col = aftermatch.Collector(me='The agent')
        run_004(col)
        rep = col.report(end_frame=1800, how='the game closed', rules=CHAIRS, player='agent', automation=True)
        self.assertEqual(rep['result'], 'defeat')
        self.assertTrue(rep['reason'].startswith('Eliminated by Musical Chairs at the 2:00 chair: every 2 minutes '
                                                 'the player with the lowest score is out.'), rep['reason'])
        self.assertIn("Agent Smith's score was 49, the next lowest 60.", rep['reason'])
        self.assertEqual(rep['chairs'], 2)
        self.assertEqual(rep['length'], '2:00')
        me = next(r for r in rep['players'] if r['you'])
        self.assertEqual(me['out'], 1800)
        self.assertEqual(me['scores'][-1], [1800, me['score']])      # the line runs to the end
        self.assertIn({'key': 'chairs', 'label': 'Musical chairs', 'value': '2 Minutes'}, rep['rules'])
        self.assertIn({'frame': 1800, 'kind': 'game', 'text': 'Agent Smith defeated.'}, rep['moments'])
        self.assertTrue(rep['automation'])

    def test_the_person_reads_you(self):
        col = aftermatch.Collector()
        run_004(col)
        rep = col.report(end_frame=1800, how='the game closed', rules=CHAIRS, player='you')
        self.assertIn('Your score was 49', rep['reason'])

    def test_victory_when_every_rival_is_out(self):
        col = aftermatch.Collector(me='The agent')
        col.reset(0)
        col.players([row(1, 'Agent Smith', 300, you=True), row(2, 'Napoleon', 120, team=2)], 900)
        col.players([row(1, 'Agent Smith', 420, you=True), row(2, 'Napoleon', 80, team=2, defeated=True)], 9000)
        rep = col.report(end_frame=9015, how='the game closed', rules={'victories': 'Conquest'}, player='agent')
        self.assertEqual(rep['result'], 'victory')
        self.assertEqual(rep['reason'], 'Every rival is out; the last, Napoleon, at 10:00.')
        self.assertIn({'frame': 9000, 'kind': 'out', 'text': 'Napoleon (Indians) is out of the match'},
                      rep['moments'])

    def test_end_pressed_names_the_leader(self):
        col = aftermatch.Collector(me='The agent')
        col.reset(0)
        col.players([row(1, 'Agent Smith', 300, you=True), row(2, 'Napoleon', 500, team=2)], 4500)
        rep = col.report(end_frame=4500, how='End pressed in the window', rules={}, player='agent')
        self.assertEqual(rep['result'], 'ended')
        self.assertEqual(rep['reason'], 'Ended at 5:00 before the match was decided. Napoleon led with 500.')
        col.players([row(1, 'Agent Smith', 600, you=True), row(2, 'Napoleon', 500, team=2)], 4600)
        rep = col.report(end_frame=4600, how='End pressed in the window', rules={}, player='agent')
        self.assertTrue(rep['reason'].endswith('Agent Smith led with 600.'), rep['reason'])

    def test_city_lost_then_out_under_an_elimination_rule(self):
        col = aftermatch.Collector(me='The agent')
        col.reset(0)
        col.players([row(1, 'Agent Smith', 100, you=True), row(3, 'Bismarck', 200, team=2, nation='Germans')], 0)
        col.event('city lost  to player 3', 3000)
        col.players([row(1, 'Agent Smith', 90, you=True, defeated=True),
                     row(3, 'Bismarck', 260, team=2, nation='Germans')], 3300)
        rep = col.report(end_frame=3300, how='the game closed', rules={'eliminations': 'Capital'}, player='agent')
        self.assertEqual(rep['result'], 'defeat')
        self.assertEqual(rep['reason'], 'Defeated at 3:40 after losing a city (elimination: Capital).')
        texts = [m['text'] for m in rep['moments']]
        self.assertIn('Agent Smith lost a city to Bismarck (Germans)', texts)
        self.assertIn('Agent Smith is out of the match', texts)
        self.assertEqual(rep['counts']['cities_lost'], 1)

    def test_events_make_moments_and_counts(self):
        col = aftermatch.Collector(wonder=lambda name: name == 'Colossus', me='You')
        col.reset(0)
        col.players([row(1, 'Rj', 50, you=True), row(2, 'Napoleon', 60, team=2, nation='French')], 0)
        for text, f in (('unit trained  your Citizen x3 #11, #12, #13', 100), ('age reached  Classical Age', 2000),
                        ('age reached  player 2: Classical Age', 2100), ('under attack  your Barracks #40', 2500),
                        ('under attack  your Farm #41', 2600), ('building finished  your Colossus #50', 2700),
                        ('building lost  your Archery Range #60', 2800), ('spotted  player 2\'s Scout #70', 50),
                        ('unit killed  player 2\'s Hoplite #80', 2900)):
            col.event(text, f)
        rep = col.report(end_frame=3000, how='End pressed', rules={}, player='you')
        texts = [m['text'] for m in rep['moments']]
        self.assertEqual(texts[:6], ['First sight of Napoleon (French)', 'You reached the Classical Age',
                                     'Napoleon (French) reached the Classical Age', 'First attack on you',
                                     'You finished the Colossus', 'You lost an Archery Range'])
        self.assertEqual(rep['counts']['trained'], 3)
        self.assertEqual(rep['counts']['attacks'], 2)
        self.assertEqual(rep['counts']['killed'], 1)
        self.assertEqual(rep['counts']['buildings_lost'], 1)

    def test_samples_one_every_ten_seconds_and_the_newest(self):
        col = aftermatch.Collector()
        col.reset(0)
        for f in range(0, 451, 45):          # 0 .. 450: kept at the first read 10 s after the last kept one
            col.players([row(1, 'A', f, you=True)], f)
        col.players([row(1, 'A', 999, you=True)], 470)   # the newest read rides at the end
        self.assertEqual([p[0] for p in col.samples[1]], [0, 180, 360, 470])
        col.players([row(1, 'A', 1000, you=True)], 500)  # and stands in until the next is due
        self.assertEqual([p[0] for p in col.samples[1]], [0, 180, 360, 500])
        col.players([row(1, 'A', 1001, you=True)], 540)  # 10 s after 360: kept
        col.players([row(1, 'A', 1002, you=True)], 585)
        self.assertEqual([p[0] for p in col.samples[1]], [0, 180, 360, 540, 585])
        self.assertEqual(col.peak[1], 1002)

    def test_text_file(self):
        col = aftermatch.Collector(me='The agent')
        run_004(col)
        rep = col.report(end_frame=1800, how='the game closed', rules=CHAIRS, player='agent', run='C:\\runs\\x',
                         problems={'total': 2, 'severe': 1})
        t = aftermatch.text(rep)
        self.assertNotIn('\n', t.replace('\r\n', ''))
        self.assertIn('Defeat: Eliminated by Musical Chairs', t)
        self.assertIn('Agent Smith (agent), Indians, team 1', t)
        self.assertIn("The agent's side: 0 units trained", t)
        self.assertIn('Problems in this run: 2 (1 severe)', t)


class RulesShownTest(unittest.TestCase):
    GOALS = {'chairs': '10 Minutes', 'timelimits': '3 Hours', 'scores': '15000', 'wonderwins': '12 Wonder Points',
             'popwins': '30% of World Territory', 'econwins': '+700 Average Income', 'eliminations': 'Sudden Death'}

    def keys(self, victory):
        return [r['key'] for r in aftermatch.rules_shown(dict(self.GOALS, victories=victory))]

    def test_a_conquest_match_shows_no_goals(self):
        self.assertEqual(self.keys('Conquest'), ['victories', 'eliminations'])       # the Random Quick Match's

    def test_each_victory_keeps_the_goals_it_checks(self):
        self.assertEqual(self.keys('Musical Chairs'), ['victories', 'eliminations', 'chairs'])
        self.assertEqual(self.keys('Territory'), ['victories', 'eliminations', 'popwins'])
        self.assertEqual(self.keys('Standard'), ['victories', 'eliminations', 'wonderwins', 'popwins'])
        self.assertEqual(len(self.keys('Victoire')), 8)           # a name it does not know: every goal stays


class RecorderReportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='aftermatch-'))
        self.run = self.tmp / 'runs' / '2026-12-10-004'
        self.run.mkdir(parents=True)
        self.clock = Clock()
        self.got = []
        self.rec = youplay.Recorder(
            self.run, clock=self.clock, shots=FakeShots(), say=lambda s: None, decoder=commands.Decoder(),
            type_name=lambda t: 'type %d' % t, plugin_logs={}, crash_dir=None, status_line=lambda: None,
            background=False, player='agent', rules=dict(CHAIRS), automation=True, on_after=self.got.append,
            free_bytes=lambda p: 100 * 2 ** 30)
        self.rec.start('Random Quick Match: 3 players')

    def tearDown(self):
        if self.rec.ended is None:
            self.rec.finish('test over')
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_the_game_quits_at_the_end_the_report_is_written(self):
        rec = self.rec
        rec.on_event({'type': 'you', 'kind': 'match', 'frame': 0, 'on': True, 't': self.clock.t})
        for f in range(0, 1800, 45):
            rec.after_players([row(1, 'Agent Smith', 20 + f // 60, you=True), row(2, 'Napoleon', 30 + f // 40, team=2),
                               row(3, 'Bismarck', 25 + f // 50, team=3)], f)
        rec.on_event({'type': 'event', 'text': 'age reached  Classical Age', 'frame': 900})
        rec.after_notice('notice', 'Agent Smith defeated.', 1800)
        rec.finish('the game closed')           # -automation: the game quits, no match end ever comes
        self.assertEqual(len(self.got), 1)
        rep = self.got[0]
        self.assertEqual((rep['result'], rep['file'], rep['player']), ('defeat', 'aftermatch.txt', 'agent'))
        self.assertTrue(rep['reason'].startswith('Eliminated by Musical Chairs at the 2:00 chair'), rep['reason'])
        on_disk = json.loads((self.run / 'aftermatch.json').read_text(encoding='utf-8'))
        self.assertEqual(on_disk['result'], 'defeat')
        self.assertIn(b'\r\n', (self.run / 'aftermatch.txt').read_bytes())
        tl = (self.run / 'timeline.txt').read_text(encoding='utf-8')
        self.assertIn('after-battle report: aftermatch.txt (defeat: Eliminated by Musical Chairs', tl)
        self.assertIn('Agent Smith reached the Classical Age', [m['text'] for m in rep['moments']])

    def test_a_later_match_gets_its_own_file(self):
        rec = self.rec
        rec.on_event({'type': 'you', 'kind': 'match', 'frame': 0, 'on': True, 't': self.clock.t})
        rec.after_players([row(1, 'Agent Smith', 10, you=True), row(2, 'Napoleon', 20, team=2)], 300)
        rec.on_event({'type': 'you', 'kind': 'match', 'frame': 600, 'on': False, 't': self.clock.t})
        rec.on_event({'type': 'you', 'kind': 'match', 'frame': 0, 'on': True, 't': self.clock.t})    # at once
        self.assertTrue((self.run / 'aftermatch.json').exists())          # the first one's, before starting over
        rec.after_players([row(1, 'Agent Smith', 40, you=True), row(2, 'Napoleon', 20, team=2)], 300)
        rec.on_event({'type': 'you', 'kind': 'match', 'frame': 450, 'on': False, 't': self.clock.t})
        self.clock.t += youplay.AFTER_DELAY_S + 0.1
        rec.tick()                                                        # its last words had their time
        self.assertTrue((self.run / 'aftermatch-2.json').exists())
        self.assertEqual([r['match'] for r in self.got], [1, 2])


class EventTest(unittest.TestCase):
    def test_the_viewer_sends_the_report_whole(self):
        import viewer

        class Sink:
            def __init__(self):
                self.wfile = io.BytesIO()
        s = Sink()
        viewer._Handler._event(s, {'type': 'aftermatch', 't': 1.0, 'result': 'defeat', 'players': []})
        raw = s.wfile.getvalue().decode('utf-8')
        self.assertTrue(raw.startswith('event: aftermatch\n'), raw)
        data = json.loads(raw.split('data: ', 1)[1].split('\n', 1)[0])
        self.assertEqual(data, {'t': 1.0, 'result': 'defeat', 'players': []})


if __name__ == '__main__':
    unittest.main()
