"""gamedata (the `info` tool): units, buildings, Wonders and techs from the data files, the help text with its
numbers (helpnumbers.py), nations by TRIBE_MASK, the damage table's counters; and vanilla.py's stock messages."""
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import

import gamedata  # noqa: E402
import techlines  # noqa: E402
import vanilla  # noqa: E402


def unit(name, graph, cost, support='0f support', frm='none', jump='none', graft='none', mask='1111', preq='none',
         cat='Foot', hits=100, attack=10, armor=1, rng='0-0rng'):
    return ('<UNIT><NAME>%s</NAME><GRAPH>%s</GRAPH><WHERE>Barracks</WHERE><ATTACK>%d</ATTACK><HITS>%d</HITS>'
            '<MOVES>25</MOVES><SUPPORT>%s</SUPPORT><COST>%s</COST><PREQ0>%s</PREQ0><PREQ1>none</PREQ1>'
            '<FROM>%s</FROM><JUMP>%s</JUMP><GRAFT>%s</GRAFT><RANGE>%s</RANGE><LOS>7</LOS><ARMOR>%d</ARMOR>'
            '<DOMAIN>Land</DOMAIN><CAT>%s</CAT><POP>1</POP><TRIBE_MASK>%s</TRIBE_MASK><UPGRADE/></UNIT>\n'
            % (name, graph, attack, hits, support, cost, preq, frm, jump, graft, rng, armor, cat, mask))


def building(name, graph, cost, wonder=0, preq='none', sv=0, sres='none', flags='a'):
    return ('<BUILDING><NAME>%s</NAME><GRAPH>%s</GRAPH><BUILD_FLAGS>%s</BUILD_FLAGS><PREQ0>%s</PREQ0>'
            '<PREQ1>none</PREQ1><COST>%s</COST><SUPPORT0>%s</SUPPORT0><SUPPORTVALUE0>%d</SUPPORTVALUE0>'
            '<SUPPORT1>none</SUPPORT1><SUPPORTVALUE1>0</SUPPORTVALUE1><HITS>3000</HITS><ATTACK>0</ATTACK>'
            '<CAT>%s</CAT><WONDER_VAL>%d</WONDER_VAL><LOS>16</LOS><TRIBE_MASK>1111</TRIBE_MASK></BUILDING>\n'
            % (name, graph, flags, preq, cost, sres, sv, 'W' if wonder else 'E', wonder))


def blank(n):
    return ''.join(building('Filler %d' % i, 'FILLER%d' % i, '1t') for i in range(n))


# buildings: type 0x19E + i. 0x1A7 is the Granary, 0x212 the Colosseum, 0x211 the Terra Cotta Army.
BUILDS = (building('Small City', 'VILLAGE', '20t') + blank(0x1A7 - 0x19F)
          + building('Granary', 'GRANARY', '6t/4g', preq='Classical Age', sv=40, sres='timber', flags='j')
          + blank(0x211 - 0x1A8)
          + building('Terra Cotta Army', 'TERRACOTTAARMY', '30f/30g', wonder=2, preq='Medieval Age')
          + building('Colosseum', 'COLOSSEUM', '30m/30t', wonder=2, preq='Medieval Age'))
UNITS = (unit('Citizen', 'CITIZENS', '2f', '1f support', mask='1101', cat='Civilian')
         + unit('Citizen', 'CITIZENSX', '2f', '1f support', mask='0010', graft='Citizen', cat='Civilian')
         + unit('Hoplites', 'HOPLITE', '4f/2t', '1f/1t support', jump='Phalanx')
         + unit('Phalanx', 'PHALANX', '5f/3m', '1f/1m support', frm='Hoplites', jump='Pikemen', mask='1011',
                preq='Classical Age', hits=145, attack=15, armor=4)
         + unit('Pikemen', 'PIKEMEN', '6f/3m', frm='Phalanx')
         + unit('Hypaspist', 'HYPASPIST', '5f/3m', graft='Phalanx', mask='0100')
         + unit('Archers', 'ARCHER', '4f/2t', rng='1-9rng', attack=8, armor=0))
TECHS = ('<TECH><NAME>Classical Age</NAME><AGE>0</AGE><COST>25f</COST><PREQ0>none</PREQ0><PREQ1>none</PREQ1>'
         '<WHERE>Library</WHERE></TECH>\n'
         '<TECH><NAME>Written Word</NAME><AGE>0</AGE><COST>12t/5g</COST><PREQ0>None</PREQ0><PREQ1>None</PREQ1>'
         '<WHERE>Library</WHERE></TECH>\n')
HELP = '''<ROOT>
  <LIBRARY>
    <TECHCATS>
      <ENTRY name="SCIENCE"><STRING><BULLET/>#ICON24 {Science} research cuts costs by $NUMBER0%.</STRING></ENTRY>
    </TECHCATS>
    <AGES>
      <ENTRY name="AGE1"><STRING><BULLET/>Advancing to the {Classical Age} brings Metal.</STRING></ENTRY>
    </AGES>
  </LIBRARY>
  <BUILDINGS>
    <ENTRY name="COLOSSEUM"><STRING>
      <BULLET/>Wonder of the World: $STRING0 wonder point(s).
      <BULLET/>Increases your National Borders by $NUMBER1.
      <BULLET/>Attrition to enemy units in your territory increased by $NUMBER2%.
      <BULLET/>Forts and Towers are $NUMBER5% cheaper.
    </STRING></ENTRY>
    <ENTRY name="TERRACOTTAARMY"><STRING><BULLET/>Wonder of the World: $STRING0 wonder point(s).
      <BULLET/>Creates a free foot unit every $NUMBER2 seconds (plus $STRING3 second(s) per infantry unit).</STRING></ENTRY>
    <ENTRY name="TERRACOTTAARMYCTW"><STRING><BULLET/>Gives you an extra army in every Conquest battle.</STRING></ENTRY>
    <ENTRY name="GRANARY"><STRING><BULLET/>Increases the #ICON1 {Food} output of Farms by $NUMBER0%.</STRING></ENTRY>
  </BUILDINGS>
  <UNITS>
    <ENTRY name="PHALANX"><STRING><BULLET/>{Heavy Infantry}, Classical Age #ICON28 - powerful, slow units.
      <!--Phalanx--></STRING></ENTRY>
  </UNITS>
</ROOT>'''
RULES = '''<ROOT><TRIBES>
  <TRIBE><FILE>A.XML</FILE><KEY>aztecs </KEY></TRIBE><TRIBE><FILE>G.XML</FILE><KEY>greeks</KEY></TRIBE>
  <TRIBE><FILE>K.XML</FILE><KEY>koreans</KEY></TRIBE><TRIBE><FILE>J.XML</FILE><KEY>japanese</KEY></TRIBE>
</TRIBES>
    <COLOSSEUM_TERRITORY_BONUS value="3"/>
    <COLOSSEUM_ATTRITION value="50% increase to attrition caused"/>
    <COLOSSEUM_FORT_COST value="20% cheaper"/>
    <TERRA_COTTA_FREE value="30 seconds"/>
    <TERRA_COTTA_DELAY value='7 fifteenths of a second (but 7 == "half a second")'/>
    <GRANARY_BONUS entry0="20%" entry1="50%" entry2="100%"/>
</ROOT>'''
TEXTS = {gamedata.UNITS: UNITS, gamedata.BUILDINGS: BUILDS, gamedata.TECHS: TECHS, gamedata.HELP: HELP,
         gamedata.RULES: RULES}


class GameDataTest(unittest.TestCase):
    def setUp(self):
        self.d = gamedata.Data(TEXTS)

    def test_types_follow_file_order(self):
        self.assertEqual(self.d.find('Colosseum')[0].type, 0x212)
        self.assertEqual(self.d.find('Granary')[0].type, 0x1A7)
        self.assertEqual(self.d.find('Citizen')[0].type, gamedata.UNIT0)
        self.assertEqual(self.d.find('Written Word')[0].type, gamedata.TECH0 + 1)

    def test_colosseum_effects_with_their_numbers(self):
        text = '\n'.join(self.d.describe(self.d.find('colosseum')[0]))
        self.assertIn('Colosseum: Wonder (2 wonder points); needs Medieval Age.', text)
        self.assertIn('Cost 300 metal 300 timber, more for each Wonder you have', text)
        self.assertIn('- Wonder of the World: 2 wonder point(s).', text)
        self.assertIn('- Increases your National Borders by 3.', text)
        self.assertIn('increased by 50%.', text)
        self.assertIn('- Forts and Towers are 20% cheaper.', text)
        self.assertNotIn('$', text)

    def test_terra_cotta_seconds_and_ctw_text(self):
        text = '\n'.join(self.d.describe(self.d.find('Terra Cotta Army')[0]))
        self.assertIn('every 30 seconds (plus 1/2 second(s) per infantry unit)', text)   # single-quoted rule value
        self.assertIn('The game says (in Conquer the World):', text)

    def test_level_numbers_and_ramp(self):
        text = '\n'.join(self.d.describe(self.d.find('Granary')[0]))
        self.assertIn('by 20/50/100%.', text)
        self.assertIn('(a/b/c: one number for each level', text)
        self.assertIn('Cost 60 timber 40 wealth, +40 timber for each one you have', text)
        self.assertIn('at most one per city', text)

    def test_unit_stats_line_and_nations(self):
        text = '\n'.join(self.d.describe(self.d.find('phalanx')[0]))
        self.assertIn('Phalanx: unit, Foot; trained at Barracks; needs Classical Age.', text)
        self.assertIn('Cost 50 food 30 metal, +1 food +1 metal for each one you have', text)
        self.assertIn('Hits 145, attack 15, armor 4, range melee, speed 25, line of sight 7, population 1.', text)
        self.assertIn('Line: Hoplites > [Phalanx] > Pikemen.', text)
        self.assertIn('Every nation but Koreans (they have their own).', text)     # mask 1011: last digit = aztecs
        self.assertIn('- Heavy Infantry, Classical Age - powerful, slow units.', text)
        self.assertIn('start a game', text)                                         # no damage table without a game

    def test_your_price_now_comes_first_in_a_match(self):
        # user, 2026-12-10: "make sure it knows what the real costs of something is from the engine"
        phalanx = self.d.find('phalanx')[0]
        no_game = '\n'.join(self.d.describe(phalanx))
        self.assertIn('Cost 50 food 30 metal, +1 food +1 metal for each one you have (in a match info gives your '
                      'price now, from the engine).', no_game)
        lines = self.d.describe(phalanx, price=([57, 0, 0, 0, 37, 0], [120, 900, 40, 0, 20, 0]))
        self.assertEqual(lines[1], '  Your price now (the engine: what the game charges you): 57 food 37 metal; '
                                   'you have 120 food 20 metal; short 17 metal.')
        self.assertEqual(lines[2], '  Base cost in the data 50 food 30 metal, +1 food +1 metal for each one you have.')
        ok = self.d.describe(phalanx, price=([57, 0, 0, 0, 37, 0], [120, 900, 40, 0, 90, 0]))
        self.assertTrue(ok[1].endswith('you have 120 food 90 metal; you can pay it.'))
        free = self.d.describe(phalanx, price=([0] * 6, None))
        self.assertEqual(free[1], '  Your price now (the engine: what the game charges you): free.')
        techs = techlines.parse('<ROOT>' + TECHS + '</ROOT>', '<ROOT></ROOT>')
        ww = '\n'.join(self.d.describe(self.d.find('Written Word', techs)[0], techs=techs,
                                       price=([0, 180, 75, 0, 0, 0], [10, 300, 75, 0, 0, 0])))
        self.assertIn('Your price now (the engine: what the game charges you): 180 timber 75 wealth; you have 300 '
                      'timber 75 wealth; you can pay it.', ww)
        self.assertIn("Base cost at Normal technology costs 120 timber 50 wealth (the data's 12t/5g in tens; the "
                      "setup's Technology setting scales it: Cheap x2/3, Expensive x5/4", ww)
        self.assertNotIn(gamedata.NO_PRICE, ww)

    def test_unique_unit_names_its_nation(self):
        text = '\n'.join(self.d.describe(self.d.find('Hypaspist')[0]))
        self.assertIn('Only for Koreans (replaces Phalanx).', text)

    def test_generic_unit_wins_over_its_nation_copy(self):
        found = self.d.find('Citizen')
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].f['GRAPH'], 'CITIZENS')

    def test_loose_names(self):
        self.assertEqual(self.d.find('hoplite')[0].name, 'Hoplites')
        self.assertEqual(self.d.find('pike')[0].name, 'Pikemen')
        self.assertEqual(self.d.find('nothing like it'), [])

    def test_tech_by_its_age_name_and_line_text(self):
        techs = techlines.parse('<ROOT>' + TECHS + '</ROOT>', '<ROOT><EPOCHTYPE name="Written Word">' + ''.join(
            '<STRING>%s</STRING>' % n for n in ['Written Word'] * 5 + ['Thermodynamics'] * 3) + '</EPOCHTYPE></ROOT>')
        e = self.d.find('Thermodynamics', techs)[0]
        self.assertEqual(e.name, 'Written Word')
        text = '\n'.join(self.d.describe(e, techs=techs, age=5))
        self.assertIn('Thermodynamics (Science 1, Written Word): technology at the Library.', text)
        self.assertIn("Cost at Normal technology costs 120 timber 50 wealth (the data's 12t/5g in tens;", text)
        self.assertIn('Very Expensive x3/2 (x2)', text)
        self.assertIn(gamedata.NO_PRICE, text)
        self.assertIn('Science research cuts costs by ?%.', text)
        self.assertIn('(? : a number the game fills in', text)
        age = '\n'.join(self.d.describe(self.d.find('Classical Age', techs)[0], techs=techs))
        self.assertIn('Advancing to the Classical Age brings Metal.', age)

    def test_wonders_list(self):
        lines = self.d.wonder_lines()
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[1].startswith('Colosseum (Medieval Age, 2 points, 300 metal 300 timber): '
                                            'Increases your National Borders by 3.'), lines[1])

    def test_damage_counters(self):
        side = 0x30 + 0x220
        table = [100] * (side * side)
        phal = self.d.find('Phalanx')[0].type
        archers = self.d.find('Archers')[0].type
        hop = self.d.find('Hoplites')[0].type
        table[phal * side + archers] = 150                 # Phalanx deals x1.5 to Archers
        table[phal * side + 0x212] = 25                    # and x0.25 to the Colosseum
        table[archers * side + phal] = 200                 # Archers deal x2 to Phalanx
        table[hop * side + phal] = 125
        dmg = gamedata.Damage(struct.pack('<%dh' % len(table), *table), side=side)
        text = '\n'.join(self.d.describe(self.d.find('Phalanx')[0], damage=dmg))
        self.assertIn('Deals more damage to: x1.5 Archers.', text)
        self.assertIn('Deals less damage to: x0.25 Colosseum.', text)
        self.assertIn('Takes more damage from: x2 Archers; x1.25 Hoplites.', text)
        self.assertNotIn('Hypaspist', text)                 # nation copies left out of the counters

    def test_files_that_win(self):
        tmp = Path(tempfile.mkdtemp(prefix='gamedata-'))
        (tmp / 'Data').mkdir()
        for rel, text in TEXTS.items():
            (tmp / rel).write_text(text, encoding='utf-8')
        plug = tmp / 'plugins' / 'Mod' / 'Data'
        plug.mkdir(parents=True)
        (tmp / 'plugins' / 'Mod.ini').write_text('[Plugin]\nFolder=Mod\n', encoding='utf-8')
        (plug / 'rules.xml').write_text(RULES.replace('value="3"', 'value="5"'), encoding='utf-8')
        stock = gamedata.cached(tmp, [])
        self.assertIn('Borders by 3.', '\n'.join(stock.describe(stock.find('Colosseum')[0])))
        modded = gamedata.cached(tmp, ['Mod'])
        self.assertIn('Borders by 5.', '\n'.join(modded.describe(modded.find('Colosseum')[0])))
        self.assertEqual(gamedata.source_line(modded), "(from the data files of Mod, else the game's)")


class VanillaTest(unittest.TestCase):
    def test_known_and_chatter(self):
        self.assertTrue(vanilla.known('warning', "options.xml entries don't equal NUM_OPTIONS!", 'OptionInfo::init'))
        self.assertTrue(vanilla.known('warning', 'Wrong number of selection circles', None))      # where unknown
        self.assertIsNone(vanilla.known('warning', 'Wrong number of selection circles', 'Mod::init'))
        self.assertIsNone(vanilla.known('script', 'Wrong number of selection circles'))           # other kind
        self.assertIsNone(vanilla.known('script', 'Script expects a return value, default return added and more'))
        self.assertEqual(vanilla.chatter('================= Compiling ai\\scripts\\economic.bhs...'),
                         (True, 'ai\\scripts\\economic.bhs'))
        self.assertEqual(vanilla.chatter('9 Script(s) Compiled Successfully'), (True, None))
        self.assertEqual(vanilla.chatter('ERROR: Line 3'), (False, None))

class PricesTest(unittest.TestCase):
    """InfoOps._prices: one costs job for the types asked, for your leader, only while a match plays."""
    def test_one_job_and_its_answer(self):
        import types
        from infoops import InfoOps
        import orders
        jobs = []

        class G:
            rpc = types.SimpleNamespace(status=lambda: {'playing': True})

            @staticmethod
            def job(kind, args, ms):
                jobs.append((kind, args))
                return {'costs': {'94': [57, 0, 0, 0, 37, 0], '95': None}, 'stock': [1, 2, 3, 4, 5, 6]}
        me = types.SimpleNamespace(_seat=lambda g: (1, 3))
        got = InfoOps._prices(me, G, [94, 95])
        self.assertEqual(got, {94: ([57, 0, 0, 0, 37, 0], [1, 2, 3, 4, 5, 6])})
        kind, args = jobs[0]
        self.assertEqual((kind, args['types'], args['who']), ('costs', [94, 95], 3))
        self.assertEqual((args['types_ref'], args['cost_fns'], args['stock_off'], args['stock_key']),
                         (orders.TYPES_REF, list(orders.COST_FNS), orders.STOCK_OFF, orders.STOCK_KEY))
        G.rpc = types.SimpleNamespace(status=lambda: {'playing': False})
        self.assertEqual(InfoOps._prices(me, G, [94]), {})          # the menus: the data's cost alone
        self.assertEqual(len(jobs), 1)


if __name__ == '__main__':
    unittest.main()
