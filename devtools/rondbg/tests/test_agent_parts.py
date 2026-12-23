"""The Frida script's parts in hooks/: game.py joins them in AGENT_PARTS order into one script."""
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import game  # noqa: E402

# The rpc.exports keys the Python side calls, in the order rpc-exports.js declares them.
EXPORTS = ['early', 'install', 'ctwskip', 'base', 'readabs', 'job', 'hook', 'hooktimes', 'unhook', 'hookcounts', 'status',
           'modpaths', 'modlist', 'threads', 'watch', 'unwatch', 'selftestinput', 'setactivation', 'teams',
           'eventsOn', 'eventsDrain', 'gametextOn', 'dbgline']


def marker(name):
    return '// file: hooks/' + name + '.js'


class AgentPartsTest(unittest.TestCase):
    def test_folder_holds_exactly_the_listed_parts(self):
        self.assertEqual(len(game.AGENT_PARTS), len(set(game.AGENT_PARTS)), game.AGENT_PARTS)
        self.assertEqual({p.stem for p in game.AGENT_DIR.glob('*.js')}, set(game.AGENT_PARTS))

    def test_status_tells_a_new_match_and_a_save(self):
        """What tells a loaded save from the match before it, and a save being written from the end of a match."""
        import common
        self.assertEqual(common.AGENT_SYMBOLS['game_init'], '?init@Game@@QAEHHHH@Z')
        self.assertEqual(common.AGENT_SYMBOLS['do_save'], '?do_save@SaveGame@@UAEHPAVCloudFile@@@Z')
        src = game.AGENT_SRC
        self.assertIn('Interceptor.attach(va(v.game_init), { onEnter() { st.matches++; saveEnds(); } })', src)
        self.assertIn('Interceptor.attach(va(v.do_save), { onEnter() { saveBegins(); }, onLeave() { saveEnds(); } })', src)
        self.assertIn('matches: st.matches, saving: saving(),', src)

    @unittest.skipUnless(shutil.which('node'), 'node is not installed')
    def test_a_save_that_never_returns_does_not_count_for_ever(self):
        """An exception can unwind do_save past its onLeave; the end of the match must still show."""
        script = (game.AGENT_DIR / 'state.js').read_text(encoding='utf-8') + '''
let now = 1000000;
Date.now = () => now;
const out = [saving()];
saveEnds(); out.push(saving());                        // a leave without its enter
saveBegins(); out.push(saving());
now += 5000; out.push(saving());
saveEnds(); out.push(saving());
saveBegins(); now += 31000; out.push(saving());        // never left
saveBegins(); out.push(saving());                      // the next one counts by itself
saveEnds(); out.push(saving());
console.log(JSON.stringify(out));
'''
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'save.js'
            path.write_text(script, encoding='utf-8')
            out = subprocess.run(['node', str(path)], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.stdout.strip(), '[false,false,true,true,false,false,true,false]', out.stderr)

    def test_each_part_is_plain_script_text(self):
        for name in game.AGENT_PARTS:
            with self.subTest(part=name):
                raw = (game.AGENT_DIR / (name + '.js')).read_bytes()
                self.assertFalse(raw.startswith(b'\xef\xbb\xbf'), 'BOM')
                self.assertTrue(raw.endswith(b'\n'), 'no final newline')
                text = raw.decode('utf-8')
                self.assertIsNone(re.search(r'^\s*(import|export)\b', text, re.M), 'import/export line')

    def test_join_puts_each_part_after_its_marker_in_order(self):
        self.assertEqual(game.AGENT_SRC, game.agent_source())
        marks = [line for line in game.AGENT_SRC.split('\n') if line.startswith('// file: hooks/')]
        self.assertEqual(marks, [marker(n) for n in game.AGENT_PARTS])

    def test_use_strict_is_the_first_statement(self):
        lines = game.AGENT_SRC.split('\n')
        k = 0
        while k < len(lines) and (not lines[k].strip() or lines[k].lstrip().startswith('//')):
            k += 1
        self.assertTrue('\n'.join(lines[k:]).startswith("'use strict';"), lines[k:k + 1])

    def test_rpc_exports_keys(self):
        text = (game.AGENT_DIR / 'rpc-exports.js').read_text(encoding='utf-8')
        self.assertEqual(re.findall(r'^  (\w+)\(', text, re.M), EXPORTS)

    @unittest.skipUnless(shutil.which('node'), 'node is not installed')
    def test_joined_script_parses(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / 'joined.js'
            script.write_text(game.AGENT_SRC, encoding='utf-8')
            out = subprocess.run(['node', '--check', str(script)], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)

    def test_marker_stays_on_its_own_line_after_a_part_without_final_newline(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name in game.AGENT_PARTS:
                shutil.copyfile(game.AGENT_DIR / (name + '.js'), folder / (name + '.js'))
            first = folder / (game.AGENT_PARTS[0] + '.js')
            first.write_bytes(first.read_bytes().rstrip(b'\r\n'))
            src = game.agent_source(folder)
        lines = src.split('\n')
        for name in game.AGENT_PARTS:
            self.assertIn(marker(name), lines)
        self.assertEqual(src, game.AGENT_SRC)


if __name__ == '__main__':
    unittest.main()
