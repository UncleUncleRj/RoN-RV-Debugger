import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import battle  # noqa: E402
import ctw  # noqa: E402
import nationlist  # noqa: E402
from settings import Backup  # noqa: E402

STOCK = ','.join(ctw.TRIBES)
MOD = STOCK + ',Romanians'


def ini(tribes):
    return ('[CONTROL]\r\nUSEAUTOSTART=0\r\nUSESECTION=DEFAULT\r\n[DEFAULT]\r\nSEED=0\r\n[OPTIONS]\r\n'
            'PLAYER#_TRIBE=%s,Random,\r\n' % tribes).encode('ascii')


class NationListTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Path(self.tmp.name) / 'nations.json'

    def tearDown(self):
        self.tmp.cleanup()

    def test_names_in_drops_random_and_blanks(self):
        self.assertEqual(nationlist.names_in(ini(MOD))[-1], 'Romanians')
        self.assertEqual(len(nationlist.names_in(ini(MOD))), 25)
        self.assertEqual(nationlist.names_in(b'[OPTIONS]\r\n'), [])

    def test_each_folder_keeps_its_own_list(self):
        nationlist.record(r'C:\Game\Live', ini(MOD), self.store)
        nationlist.record(r'C:\Mirror', ini(STOCK), self.store)
        self.assertIn('Romanians', nationlist.lookup(r'c:\game\live', self.store))
        self.assertNotIn('Romanians', nationlist.lookup(r'C:\Mirror', self.store))
        self.assertIsNone(nationlist.lookup(r'C:\Other', self.store))

    def test_a_list_of_one_is_not_kept(self):
        self.assertIsNone(nationlist.record(r'C:\Game', ini('Aztecs'), self.store))
        self.assertIsNone(nationlist.lookup(r'C:\Game', self.store))

    def test_catalog_offers_the_folders_list(self):
        with mock.patch.object(nationlist, 'STORE', self.store), mock.patch('common.GAME', Path(r'C:\Game')):
            nationlist.record(r'C:\Game', ini(MOD))
            with mock.patch('common.USER_DIR', Path(self.tmp.name)):      # no autostart.ini there
                self.assertIn('Romanians', battle.catalog()['nations'])
            # bytes given: their list, not the store's (the tests' and callers' own data)
            self.assertNotIn('Romanians', battle.catalog(ini(STOCK))['nations'])
            self.assertEqual(ctw.nation_names(), list(ctw.TRIBES))        # CtW keeps the game's 24


def rules(files):
    tribes = ''.join('    <TRIBE>\r\n      <FILE>%s  </FILE>\r\n      <KEY>k</KEY>\r\n    </TRIBE>\r\n' % f for f in files)
    return '<RULES>\r\n  <TRIBES>\r\n    <!--<TRIBE><FILE>OLD.XML</FILE></TRIBE>-->\r\n%s  </TRIBES>\r\n</RULES>\r\n' % tribes


class FromFilesTest(unittest.TestCase):
    """The nation list read from a game folder's rules.xml and tribe files, as the plugin loader serves them."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.game = Path(self.tmp.name) / 'game'
        self.put('Data/rules.xml', rules(['AZTECS.XML', 'MAYA.XML']))
        self.put('tribes/aztecs.xml', '<TRIBE name="Aztecs">\r\n</TRIBE>\r\n')
        self.put('tribes/maya.xml', '<TRIBE name="Maya">\r\n</TRIBE>\r\n')

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, rel, text):
        p = self.game / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding='utf-8')

    def add_mod(self, on=True):
        self.put('plugins/Mod/Data/rules.xml', rules(['AZTECS.XML', 'MAYA.XML', 'ROMANIA.XML']))
        self.put('plugins/Mod/tribes/romania.xml', '<!-- a nation -->\r\n<TRIBE name="Romania">\r\n</TRIBE>\r\n')
        self.put('plugins/Mod.ini', '[Plugin]\r\nName=Mod\r\nFolder=Mod\r\n')
        self.put('plugins/load-order.txt', '# Load order\r\n%sMod\r\n' % ('' if on else '-'))

    def test_the_install_alone(self):
        self.assertEqual(nationlist.from_files(self.game), ['Aztecs', 'Maya'])

    def test_a_plugins_files_win_with_the_loader(self):
        self.add_mod()
        self.put(nationlist.LOADER, '')
        self.assertEqual(nationlist.from_files(self.game), ['Aztecs', 'Maya', 'Romania'])
        self.assertEqual(nationlist.from_files(self.game, []), ['Aztecs', 'Maya'])

    def test_no_plugin_files_without_the_loader_or_when_off(self):
        self.add_mod()
        self.assertEqual(nationlist.from_files(self.game), ['Aztecs', 'Maya'])      # no shfolder.dll
        self.put(nationlist.LOADER, '')
        self.add_mod(on=False)
        self.assertEqual(nationlist.from_files(self.game), ['Aztecs', 'Maya'])

    def test_a_missing_tribe_file_gives_no_list(self):
        (self.game / 'tribes/maya.xml').unlink()
        self.assertIsNone(nationlist.from_files(self.game))
        self.assertIsNone(nationlist.from_files(Path(self.tmp.name) / 'nowhere'))

    def test_files_come_before_the_kept_list(self):
        store = Path(self.tmp.name) / 'nations.json'
        with mock.patch.object(nationlist, 'STORE', store):
            nationlist.record(self.game, ini(MOD))
            self.assertEqual(nationlist.nations(self.game), ['Aztecs', 'Maya'])
            (self.game / 'Data/rules.xml').unlink()
            self.assertIn('Romanians', nationlist.nations(self.game))


class BackupOursTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.folder, self.marker, self.store = base / 'user', base / 'restore.json', base / 'backup'
        self.folder.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def test_ours_is_what_write_put_there_else_the_original(self):
        (self.folder / 'autostart.ini').write_bytes(ini(STOCK))
        b = Backup(self.folder, self.marker, self.store)
        b.save(['autostart.ini'], run='r1')
        self.assertEqual(b.ours('autostart.ini'), ini(STOCK))
        b.write('autostart.ini', b'ours')
        self.assertEqual(b.ours('autostart.ini'), b'ours')
        self.assertIsNone(b.ours('rise2.ini'))
        b.restore()


if __name__ == '__main__':
    unittest.main()
