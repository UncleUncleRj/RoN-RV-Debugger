"""techlines: the Library lines from techrules.xml and the names by age from alternatenames.xml."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import

import events  # noqa: E402
import techlines  # noqa: E402


def tech(name, preq, where='Library', age=0):
    return ('  <TECH>\n    <NAME>%s</NAME>\n    <AGE>%d</AGE>\n    <PREQ0>%s</PREQ0>\n    <PREQ1>None</PREQ1>\n'
            '    <WHERE>%s</WHERE>\n  </TECH>\n' % (name, age, preq, where))


MILITARY = ['The Art of War', 'Mercenaries', 'Standing Army']
TECHRULES = ('<ROOT>\n' + tech('Classical Age', 'none') + tech('Medieval Age', 'Classical Age')
             + tech('Written Word', 'None') + tech('Mathematics', 'Written Word')
             + ''.join(tech(n, p) for n, p in zip(MILITARY, ['None'] + MILITARY))
             + tech('Tactics', 'None', where='Fort') + '</ROOT>\n')


def epoch(base, names):
    return '    <EPOCHTYPE name="%s">\n%s    </EPOCHTYPE>\n' % (base, ''.join(
        '      <STRING>%s</STRING>\n' % n for n in names))


ALTNAMES = ('<ROOT>\n  <ALTERNATENAMES>\n'
            + epoch('Written Word', ['Written Word', 'Education', 'Deductive Reasoning', 'Biology', 'Anatomy',
                                     'Thermodynamics', 'Statistics', 'Nuclear Physics'])
            + epoch('The Art of War', ['The Art of War'] * 5 + ['General Staff'] * 3)
            + epoch('Mercenaries', ['Mercenaries'] * 5 + ['Military Academies'] * 3)
            + '  </ALTERNATENAMES>\n</ROOT>\n')


class TechlinesTest(unittest.TestCase):
    def setUp(self):
        self.t = techlines.parse(TECHRULES, ALTNAMES)

    def test_lines(self):
        self.assertIn(['Written Word', 'Mathematics'], self.t.lines)
        self.assertIn(MILITARY, self.t.lines)
        self.assertIn(['Classical Age', 'Medieval Age'], self.t.lines)
        self.assertFalse(any('Tactics' in c for c in self.t.lines))           # not a Library tech
        self.assertEqual(self.t.line_of('the art of war')[:3], ('Military', 'military', 1))
        self.assertEqual(self.t.line_of('Mathematics')[:3], ('Science', 'science', 2))
        self.assertIsNone(self.t.line_of('Tactics'))

    def test_names_by_age(self):
        self.assertEqual(self.t.shown('Written Word', 5), 'Thermodynamics')     # Industrial
        self.assertEqual(self.t.shown('Written Word', None), 'Written Word')
        self.assertEqual(self.t.shown('Mathematics', 5), 'Mathematics')         # no entry: the name itself
        self.assertEqual(self.t.label('Written Word', 5), 'Thermodynamics (Science 1, Written Word)')
        self.assertEqual(self.t.label('The Art of War', 0), 'The Art of War (Military 1)')
        self.assertEqual(self.t.label('Medieval Age', 5), 'Medieval Age')
        self.assertEqual(self.t.bases('thermodynamics'), {'written word'})

    def test_next_level(self):
        # an Industrial start comes with The Art of War; the next level is Mercenaries
        self.assertEqual(self.t.next_text('The Art of War', 5, 1),
                         ' (you have Military 1; next: Military Academies (Military 2, Mercenaries))')
        self.assertEqual(self.t.next_text('The Art of War', 0, 2),
                         ' (you have Military 2; next: Standing Army (Military 3))')
        self.assertEqual(self.t.next_text('The Art of War', 0, None),
                         ' (you have Military 1; next: Mercenaries (Military 2))')
        self.assertEqual(self.t.next_text('Mercenaries', 0, 3), ' (you have Military 3: the line is complete)')
        self.assertEqual(self.t.next_text('Classical Age', 0), ' (next: Medieval Age)')
        self.assertEqual(self.t.next_text('Tactics', 0), '')

    def test_the_level_a_line_word_means(self):
        name, none = self.t.level_name, {'science': 0}
        self.assertEqual([name(w, none) for w in ('Science', 'science 1', 'Science level 2', 'science 9')],
                         ['Written Word', 'Written Word', 'Mathematics', ''])
        self.assertEqual(name('Science', {'science': 1}), 'Mathematics')
        self.assertEqual(name('Science', none, ('Written Word',)), 'Mathematics')
        self.assertIsNone(name('Written Word', none))
        self.assertTrue(techlines.is_line('Economics 2'))

    def test_what_is_missing_beside_what_there_is(self):
        text = techlines.needs_text
        self.assertEqual(text([('Commerce', 2, 'Coinage (Commerce 2)')], 0, {'commerce': 0}),
                         'Coinage (Commerce 2); you have Commerce 0')
        self.assertEqual(text([('Science', 2, 'Mathematics (Science 2)'), ('Age', 1, 'Classical Age')], 0, {'science': 1}),
                         'Mathematics (Science 2), Classical Age; you have Science 1, Ancient Age')
        self.assertEqual(text([(None, None, 'Religion')], None, {}), 'Religion')

    def test_cached_reads_the_plugin_folder_first(self):
        with tempfile.TemporaryDirectory() as d:
            game = Path(d)
            (game / 'Data').mkdir()
            (game / 'Data' / 'techrules.xml').write_text(TECHRULES, encoding='utf-8')
            (game / 'Data' / 'alternatenames.xml').write_text(ALTNAMES, encoding='utf-8')
            t = techlines.cached(game)
            self.assertEqual(t.shown('Written Word', 6), 'Statistics')
            (game / 'plugins' / 'mymod' / 'Data').mkdir(parents=True)
            (game / 'plugins' / 'mymod.ini').write_text('[plugin]\nfolder=mymod\n', encoding='utf-8')
            (game / 'plugins' / 'mymod' / 'Data' / 'alternatenames.xml').write_text(
                ALTNAMES.replace('Statistics', 'Probability'), encoding='utf-8')
            self.assertEqual(techlines.cached(game, ['mymod']).shown('Written Word', 6), 'Probability')

    def test_play_ops(self):
        # TypeOps: the refusal's tail from the leader's line counter, and research by a name shown in some age
        from types import SimpleNamespace
        from typeops import TypeOps
        names = {0x230: 'Written Word', 0x231: 'Mathematics', 0x240: 'The Art of War', 0x241: 'Mercenaries'}
        fake = SimpleNamespace(_techs=lambda g: self.t, _tech_base=lambda g, t: names.get(t),
                               _leader_techs=lambda g, who: (5, {'military': 1, 'science': 2}),
                               _seat=lambda g: (0, 0))
        self.assertEqual(TypeOps.tech_next(fake, None, 0x240, 0),
                         ' (you have Military 1; next: Military Academies (Military 2, Mercenaries))')
        self.assertEqual(TypeOps.tech_label(fake, None, 0x230, 0), 'Thermodynamics (Science 1, Written Word)')
        self.assertEqual(TypeOps._tech_by_shown(fake, None, 'Thermodynamics', 0x230, 0x241), 0x230)
        self.assertEqual(TypeOps._tech_by_shown(fake, None, 'General Staff', 0x230, 0x241), 0x240)
        self.assertIsNone(TypeOps._tech_by_shown(fake, None, 'Nothing Like It', 0x230, 0x241))

    def test_event_lines_use_the_label(self):
        class World:
            def type_name(self, i):
                return {0x230: 'Written Word'}.get(i)

            def tech_label(self, i, player):
                return 'Thermodynamics (Science 1, Written Word)' if (i, player) == (0x230, 1) else None
        raw = [events.entry('tech', 300, 0, type=0x230, b=1, seen=1, me=1),
               events.entry('tech', 310, 1, type=0x230, b=1, seen=1)]
        lines = events.format(raw, 1, 'engine', World())
        self.assertTrue(any('research done' in x and 'Thermodynamics (Science 1, Written Word)' in x
                            for x in lines), lines)
        self.assertTrue(any('player 2:' in x and x.rstrip().endswith('Written Word') for x in lines), lines)


if __name__ == '__main__':
    unittest.main()
