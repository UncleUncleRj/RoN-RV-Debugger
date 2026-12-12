"""installed.txt (docs/debug-sessions.md, the incident folder): the game's mod-status.txt, the Workshop items on
disk, the plugins with their load order, the text's sections, and hooks/mod-list.js's reader run under node against
a fake ModManager laid out by rise.pdb."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
from game import AGENT_SRC  # noqa: E402

import installed  # noqa: E402

FIX = Path(__file__).resolve().parent / 'fixtures' / 'installed'
REVIVED_INI = '[Plugin]\nName=RON Revived\nVersion=2026.12.01\nAuthor=Someone\nFolder=RON Revived\n'
LOG = ('22:57:58.647 [loader] RoN Plugin Loader 1.1.1\n22:57:58.647 [loader] game stock 6674863f\n'
       '22:57:58.670 [loader] loading RON Revived\n22:57:58.803 [loader] plugin RON Revived 2026.12.01 loaded\n'
       '22:57:58.810 [loader] plugin Broken failed: no RonPluginMain\n22:57:58.811 [loader] 1 of 3 plugins loaded\n')


def parts(**kw):
    base = dict(plugins=[{'file': 'RON Revived.dll', 'name': 'RON Revived', 'version': '2026.12.01',
                          'author': 'Someone', 'order': 1, 'loaded': True, 'why': None}],
                game_mods=[{'name': 'My Local Mod', 'local': True, 'workshopId': '0', 'enabled': True, 'priority': 1,
                            'path': 'My Local Mod'},
                           {'name': 'Bigger Maps, Better', 'local': False, 'workshopId': '123', 'enabled': False,
                            'priority': 2, 'path': r'C:\Steam\steamapps\workshop\content\287450\123'}],
                mod_status=installed.read_mod_status(FIX / 'game' / 'mods' / 'mod-status.txt'),
                workshop=installed.workshop_items(FIX / 'steam'),
                exe={'variant': 'stock+4gb', 'sha256': 'ab' * 32, 'folder': r'C:\Games\Rise of Nations'},
                versions={'debugger': '0.5.0', 'loader': '1.1.1', 'revived': '2026.12.01'},
                steam={'on': True, 'signed_in': True})
    base.update(kw)
    return base


class ModStatus(unittest.TestCase):
    def test_mod_status_utf16(self):
        mods = installed.read_mod_status(FIX / 'game' / 'mods' / 'mod-status.txt')
        self.assertEqual(len(mods), 2)                       # the header line is not a mod
        local, ws = mods
        self.assertEqual((local['id'], local['name'], local['priority']), (0, 'My Local Mod', 1))
        self.assertIs(local['enabled'], True)
        self.assertIs(local['local'], True)
        self.assertEqual(local['workshop_id'], 0)
        self.assertEqual(ws['name'], 'Bigger Maps, Better')  # a comma and spaces inside the quotes
        self.assertIs(ws['enabled'], False)
        self.assertIs(ws['local'], False)
        self.assertEqual(ws['workshop_id'], 123)
        self.assertEqual(ws['author'], 76561198000000002)
        self.assertEqual((ws['stamp_high'], ws['stamp_low']), (31012345, 2882400000))

    def test_missing_file_is_no_mods(self):
        self.assertEqual(installed.read_mod_status(FIX / 'nothing-here.txt'), [])

    def test_workshop_items(self):
        items = installed.workshop_items(FIX / 'steam')
        self.assertEqual([i['id'] for i in items], ['123', '456'])
        self.assertEqual(items[0]['folder'], str(FIX / 'steam' / 'steamapps' / 'workshop' / 'content' / '287450'
                                                 / '123'))
        self.assertEqual(items[0]['description'], 'Bigger maps for every style')
        self.assertIsNone(items[0]['title'])                 # the game's _publishinfo.txt holds no title
        self.assertIsNone(items[1]['title'])
        self.assertEqual(installed.workshop_items(FIX / 'no-steam'), [])


class Plugins(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.game = Path(self.tmp.name) / 'Rise of Nations'
        p = self.game / 'plugins'
        p.mkdir(parents=True)
        for stem in ('RON Revived', 'Broken', 'Spare', 'NoIni'):
            (p / (stem + '.dll')).write_bytes(b'MZ')
        (p / 'RON Revived.ini').write_text(REVIVED_INI, encoding='utf-8')
        (p / 'Broken.ini').write_text('[Plugin]\nName=Broken\n', encoding='utf-8')
        (p / 'Spare.ini').write_text('[Plugin]\nName=Spare\nVersion=0.1\n', encoding='utf-8')
        (p / 'load-order.txt').write_text('# Load order: top loads first\nRON Revived\nBroken\n-Spare\n',
                                          encoding='utf-8')

    def tearDown(self):
        self.tmp.cleanup()

    def test_plugins_loaded_or_not_and_why(self):
        paths = [str(self.game / 'riseofnations.exe'), str(self.game / 'plugins' / 'RON Revived.dll')]
        got = {p['file']: p for p in installed.plugins(self.game, paths, LOG)}
        self.assertEqual(list(got), ['RON Revived.dll', 'Broken.dll', 'Spare.dll', 'NoIni.dll'])   # load order
        self.assertEqual((got['RON Revived.dll']['order'], got['RON Revived.dll']['loaded']), (1, True))
        self.assertEqual(got['RON Revived.dll']['version'], '2026.12.01')
        self.assertEqual((got['Broken.dll']['loaded'], got['Broken.dll']['why']), (False, 'no RonPluginMain'))
        self.assertEqual((got['Spare.dll']['order'], got['Spare.dll']['why']), (3, 'turned off in load-order.txt'))
        self.assertEqual((got['NoIni.dll']['order'], got['NoIni.dll']['why']), (None, 'no NoIni.ini: not a plugin'))

    def test_plugins_without_a_game(self):
        got = installed.plugins(self.game, None, None)
        self.assertEqual({p['loaded'] for p in got}, {None})          # not known with no game running

    def test_versions(self):
        v = installed.versions(self.game, '0.5.0', LOG)
        self.assertEqual(v, {'debugger': '0.5.0', 'loader': '1.1.1', 'revived': '2026.12.01'})
        self.assertEqual(installed.versions(self.game / 'none', '0.5.0', '')['loader'], None)


class Text(unittest.TestCase):
    def test_text_sections(self):
        t = installed.text(**parts())
        heads = [ln for ln in t.splitlines() if ln and not ln.startswith(' ')]
        self.assertEqual(heads, ['Plugins', 'Game mods (loaded)', 'Mods known to the game (mod-status.txt)',
                                 'Workshop items on disk', 'Game', 'Versions', 'Steam'])
        self.assertIn('RON Revived (RON Revived.dll) 2026.12.01 by Someone: loaded', t)
        self.assertIn('1. My Local Mod: local (mods\\My Local Mod), enabled, priority 1', t)
        self.assertIn('2. Bigger Maps, Better: Workshop 123, disabled, priority 2', t)
        self.assertIn('123: Bigger Maps, Better', t)       # the Workshop item named by mod-status.txt
        self.assertIn('456: (not in mod-status.txt)', t)
        self.assertIn('stock+4gb', t)
        self.assertIn('plugin loader 1.1.1', t)
        self.assertIn('on, signed in', t)
        self.assertNotIn('No mods were loaded', t)

    def test_no_steam_says_no_mods(self):
        for steam in ({'on': False, 'signed_in': None}, {'on': True, 'signed_in': False}):
            t = installed.text(**parts(game_mods=[], steam=steam))
            self.assertIn('No mods were loaded: the game lists mods only with Steam signed in.', t)
        t = installed.text(**parts(game_mods=None, steam={'on': False, 'signed_in': None}))
        self.assertIn('No mods were loaded: the game lists mods only with Steam signed in.', t)
        self.assertIn('off', t.split('\nSteam\n')[1])

    def test_modlist_not_read(self):
        t = installed.text(**parts(game_mods=None))
        self.assertIn('  not read (the game was not running)', t)
        t = installed.text(**parts(game_mods=None, mods_why='the read failed: access violation'))
        self.assertIn('  not read (the read failed: access violation)', t)


class FakeRpc:
    def __init__(self):
        self.asked = []

    def modlist(self, manager, layout):
        self.asked.append((manager, layout))
        return [{'name': 'My Local Mod', 'local': True, 'workshopId': '0', 'enabled': True, 'priority': 1,
                 'path': 'My Local Mod'}]

    def status(self):
        return {'steamInit': True}


class FakeGame:
    def __init__(self):
        self.rpc = FakeRpc()
        self.info = {'steam': True, 'exe_variant': 'stock+4gb', 'exe_sha256': 'cd' * 32}

    def alive(self):
        return True

    def mod_paths(self):
        return []


class DaemonText(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from common import MAP, PDB
        from daemon import Daemon
        from pdbtypes import PdbTypes
        from symbols import Symbols
        cls.d = Daemon(sym=Symbols.load(MAP), types=PdbTypes.load(PDB))

    def tearDown(self):
        self.d.game = None

    def test_no_game_reads_no_mod_list(self):
        self.d.game = None
        t = self.d.installed_text()
        self.assertIn('Game mods (loaded)\n  not read (the game was not running)', t)
        self.assertNotIn('No mods were loaded', t)          # no game: Steam is not known, not off
        self.assertIn('Versions\n  debugger ', t)

    def test_running_game_mod_list(self):
        g = self.d.game = FakeGame()
        t = self.d.installed_text()
        self.assertIn('1. My Local Mod: local (mods\\My Local Mod), enabled, priority 1', t)
        self.assertIn('stock+4gb, sha256 ' + 'cd' * 32, t)
        self.assertIn('on, signed in', t)
        manager, layout = g.rpc.asked[0]
        self.assertEqual(manager, 0x00ED6760)                 # TheModManager
        self.assertEqual(layout['title'], 0x114)

    def test_read_failure_says_why(self):
        g = self.d.game = FakeGame()

        def boom(*a):
            raise RuntimeError('access violation')
        g.rpc.modlist = boom
        self.assertIn('not read (the read failed: RuntimeError: access violation)', self.d.installed_text())


@unittest.skipUnless(shutil.which('node'), 'node is not installed')
class AgentModList(unittest.TestCase):
    def test_modlist_reads_the_list(self):
        from common import PDB
        from pdbtypes import PdbTypes
        L = installed.modlist_layout(PdbTypes.load(PDB))
        # the offsets the game's own code uses (ModManager::readModStatus, calcFilePath; Atlas mods.html#state)
        self.assertEqual((L['title'], L['priority'], L['enabled'], L['storage']), (0x114, 0x144, 0x150, 0x140))
        self.assertEqual(L['localPoint'], 7)                # StoragePoint::MYMODS
        src = AGENT_SRC
        begin, end = src.index(BLOCK_BEGIN), src.index(BLOCK_END)
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / 'modlist_harness.js'
            script.write_text(HARNESS.replace('/*BLOCK*/', src[begin:end]).replace('/*L*/', json.dumps(L)),
                              encoding='utf-8')
            out = subprocess.run(['node', str(script)], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(json.loads(out.stdout), [
            {'name': 'My Local Mod', 'local': True, 'workshopId': '0', 'enabled': True, 'priority': 1,
             'path': 'My Local Mod'},
            {'name': 'Big', 'local': False, 'workshopId': '123', 'enabled': False, 'priority': 2,
             'path': 'C:\\ws\\123'}])


BLOCK_BEGIN = '// ---- Mod list'
BLOCK_END = '// ---- end of Mod list'

# memory as one byte array: addresses are offsets into it; a pointer is a 4-byte offset (0 = null)
HARNESS = r'''
const mem = new Uint8Array(0x4000);
const dv = new DataView(mem.buffer);
function P(a) {
  return {
    a: a,
    add(n) { return P(a + n); }, isNull() { return a === 0; }, equals(o) { return o.a === a; },
    readPointer() { return P(dv.getUint32(a, true)); }, readU32() { return dv.getUint32(a, true); },
    readS32() { return dv.getInt32(a, true); }, readU8() { return mem[a]; },
    readU64() { return dv.getBigUint64(a, true); },
    readUtf16String(n) { let s = ''; for (let i = 0; i < n; i++) s += String.fromCharCode(dv.getUint16(a + 2 * i, true)); return s; },
  };
}
/*BLOCK*/
const L = /*L*/;
let free = 0x100;
function alloc(n) { const a = free; free += (n + 15) & ~15; return a; }
function sky(at, text) {
  const d = alloc(2 * text.length + 2);
  for (let i = 0; i < text.length; i++) dv.setUint16(d + 2 * i, text.charCodeAt(i), true);
  dv.setUint32(at + L.strData, d, true); dv.setUint32(at + L.strLen, text.length, true);
}
function pkg(title, dir, ws, storage, prio, enabled) {
  const m = alloc(0x168);
  sky(m + L.title, title); sky(m + L.dir, dir);
  dv.setBigUint64(m + L.workshop, BigInt(ws), true);
  dv.setInt32(m + L.storage, storage, true); dv.setInt32(m + L.priority, prio, true); mem[m + L.enabled] = enabled;
  return m;
}
const mgr = 0x10;                                   // ModManager: m_mods (std::list) first
const head = alloc(12);                             // the list's sentinel node
const a = pkg('My Local Mod', 'My Local Mod', 0, 7, 1, 1), b = pkg('Big', 'C:\\ws\\123', 123, 0, 2, 0);
const n1 = alloc(12), n2 = alloc(12);
dv.setUint32(mgr + L.mods + L.head, head, true); dv.setUint32(mgr + L.mods + L.size, 2, true);
dv.setUint32(head + L.next, n1, true); dv.setUint32(n1 + L.next, n2, true); dv.setUint32(n2 + L.next, head, true);
dv.setUint32(n1 + L.val, a, true); dv.setUint32(n2 + L.val, b, true);
process.stdout.write(JSON.stringify(readModList(P(mgr), L)));
'''


if __name__ == '__main__':
    unittest.main()
