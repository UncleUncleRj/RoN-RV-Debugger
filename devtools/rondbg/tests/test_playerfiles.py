"""playerfiles.py: the files, the command line and the environment of a stand-alone player."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _test_state  # noqa: F401
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import playerfiles  # noqa: E402

SHEET = ('---\nname: ron-player\nmodel: inherit\neffort: medium\n'
         'tools: Read, Write, mcp__rvdbg__status, mcp__rvdbg__plan\n---\n\nPlay the match: to its end.\n---\nLast.\n')
SESSION = '0f8fad5b-d9cb-469f-a165-70867728950e'


class PackTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='playerfiles ')).resolve()     # a blank in the path, as in a user's
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.pack, self.out = self.tmp / 'pack', self.tmp / 'state' / 'player'
        self.write('.claude/agents/ron-player.md', SHEET.replace('\n', '\r\n'))
        self.claude = self.tmp / 'claude.exe'
        self.claude.write_bytes(b'')
        self.env = {'RVDBG_CLAUDE': str(self.claude), 'PATH': '', 'CLAUDECODE': '1', 'RVDBG_APP': '1',
                    'RVDBG_STATE': 'S', 'RVDBG_TOOLS': ''}

    def write(self, name, text):
        path = self.pack / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((text if isinstance(text, str) else json.dumps(text)).encode('utf-8'))

    def prepare(self, model='haiku', **env):
        return playerfiles.prepare(self.pack, model, dict(self.env, **env), self.out)

    def out_json(self, name):
        return json.loads((self.out / name).read_text(encoding='utf-8'))


class FilesTest(PackTest):
    def test_the_sheet_goes_in_without_its_frontmatter(self):
        self.prepare()
        self.assertEqual((self.out / 'sheet.md').read_text(encoding='utf-8'),
                         'Play the match: to its end.\n---\nLast.\n')

    def test_the_real_sheet_has_what_a_run_needs(self):
        front, body = playerfiles.read_sheet(Path(playerfiles.appmode.HERE).parents[1] / 'agent')
        self.assertIn('mcp__rvdbg__plan', front['tools'])
        self.assertTrue(front['effort'])
        self.assertNotIn('mcp__rvdbg__status,', body[:500])

    def test_the_settings_allow_the_engine_and_the_packs_own_files(self):
        self.write('.claude/settings.json', {'permissions': {'allow': [
            'mcp__rvdbg__*', 'Bash(./rvdbg.cmd *)', 'Read(./**)', 'Edit(./ronplay.md)', 'Write(./reports/**)', 5]}})
        self.prepare()
        self.assertEqual(self.out_json('settings.json'),
                         {'permissions': {'allow': ['mcp__rvdbg__*', 'Read(./**)', 'Write(./reports/**)']}})

    def test_the_settings_without_the_packs(self):
        self.prepare()
        self.assertEqual(self.out_json('settings.json'), {'permissions': {'allow': ['mcp__rvdbg__*', 'Read(./**)']}})

    def test_the_packs_server_is_used_when_it_has_one(self):
        entry = {'command': '.\\python.exe', 'args': ['mcp.py'], 'env': {'RVDBG_APP': '1', 'RVDBG_TOOLS': 'code'}}
        self.write('.mcp.json', {'mcpServers': {'rvdbg': entry, 'other': {'command': 'y'}}})
        command = self.prepare().command(SESSION)
        self.assertIn(str(self.out / 'mcp.json'), command)
        self.assertNotIn(str(self.pack / '.mcp.json'), command)
        self.assertEqual(self.out_json('mcp.json'), {'mcpServers': {
            'rvdbg': dict(entry, env={'RVDBG_APP': '1', 'RVDBG_TOOLS': 'player'})}})

    def test_the_players_listing_unless_another_was_chosen(self):
        def listed(entry, **env):
            self.write('.mcp.json', {'mcpServers': {'rvdbg': dict(command='x', **entry)}} if entry is not None else {})
            self.prepare(**env)
            return self.out_json('mcp.json')['mcpServers']['rvdbg'].get('env', {}).get('RVDBG_TOOLS')
        for entry in (None, {}, {'env': {}}, {'env': {'RVDBG_TOOLS': ''}}, {'env': {'RVDBG_TOOLS': 'code'}}):
            self.assertEqual(listed(entry), 'player', entry)
            self.assertEqual(listed(entry, RVDBG_TOOLS='code'), 'player', entry)
        self.assertEqual(listed({'env': {'RVDBG_TOOLS': 'classic'}}), 'classic')
        self.assertEqual(listed(None, RVDBG_TOOLS='classic'), 'classic')
        self.assertIsNone(listed({}, RVDBG_TOOLS='classic'))        # the server has it from the environment

    def test_an_mcp_config_is_written_otherwise(self):
        for own in ({'mcpServers': {'rondbg': {}}}, {'mcpServers': {'rvdbg': None}}, 'not json', None):
            if own is not None:
                self.write('.mcp.json', own)
            else:
                (self.pack / '.mcp.json').unlink()
            self.assertIn(str(self.out / 'mcp.json'), self.prepare().command(SESSION))
            server = self.out_json('mcp.json')['mcpServers']['rvdbg']
            self.assertEqual((server['command'], server['args'][:2]), (sys.executable, ['-P', '-E']))
            self.assertTrue(Path(server['args'][2]).samefile(playerfiles.appmode.HERE / 'mcp_server.py'))
            self.assertEqual(server['env'], {'RVDBG_APP': '1', 'RVDBG_STATE': 'S',     # only those that are set
                                             'RVDBG_TOOLS': 'player'})

    def test_the_folder(self):
        folder = playerfiles.pack_folder
        self.assertEqual(folder(str(self.pack)), self.pack)
        self.assertEqual(folder(cwd=str(self.pack)), self.pack)
        with mock.patch.object(playerfiles.guides, 'folder', lambda cwd=None: str(self.pack)):
            self.assertEqual(folder(cwd=str(self.tmp)), self.pack)
        for guides in (None, str(self.tmp)):
            with mock.patch.object(playerfiles.guides, 'folder', lambda cwd=None, g=guides: g), \
                    self.assertRaisesRegex(playerfiles.NoPlayer, 'no player sheet'):
                folder(cwd=str(self.tmp))
        with self.assertRaisesRegex(playerfiles.NoPlayer, 'no player sheet'):
            folder(str(self.tmp))                           # a folder given by hand is not replaced by another


class CommandTest(PackTest):
    def test_the_command_line(self):
        self.assertEqual(self.prepare().command(SESSION), [
            str(self.claude), '-p', '--model', 'haiku', '--effort', 'medium',
            '--system-prompt-file', str(self.out / 'sheet.md'), '--tools', 'Read,Write',
            '--settings', str(self.out / 'settings.json'), '--mcp-config', str(self.out / 'mcp.json'),
            '--strict-mcp-config', '--setting-sources', 'local', '--session-id', SESSION, '--output-format', 'json'])

    def test_the_environment(self):
        env = self.prepare().env
        self.assertEqual((env['CLAUDE_CODE_DISABLE_AUTO_MEMORY'], env['ENABLE_CLAUDEAI_MCP_SERVERS'],
                          env['CLAUDECODE'], env['RVDBG_STATE']), ('1', 'false', '', 'S'))

    def test_no_claude_code(self):
        with self.assertRaisesRegex(playerfiles.NoPlayer, 'no Claude Code at .*gone.exe'):
            self.prepare(RVDBG_CLAUDE=str(self.tmp / 'gone.exe'))
        with mock.patch.object(playerfiles.shutil, 'which', lambda name, path=None: None), \
                self.assertRaisesRegex(playerfiles.NoPlayer, 'was not found'):
            self.prepare(RVDBG_CLAUDE='')

    def test_what_cmd_cannot_pass_is_refused(self):
        batch = self.tmp / 'claude.cmd'
        batch.write_bytes(b'')
        for model in ('ha%PATH%iku', 'ha"iku', 'hai\nku', 'haiku\\'):
            self.prepare(model)                             # an exe gets any argument
            with self.assertRaisesRegex(playerfiles.NoPlayer, 'cannot pass'):
                self.prepare(model, RVDBG_CLAUDE=str(batch))

    def test_a_sheet_without_built_in_tools(self):
        """--tools gets an empty argument (none at all), which reaches Claude Code in both forms of the command."""
        shim = self.echo_shim()
        for tools in ('tools: mcp__rvdbg__status, mcp__rvdbg__plan', 'effort: medium'):
            self.write('.claude/agents/ron-player.md', '---\nname: ron-player\n%s\n---\nPlay.\n' % tools)
            command = self.prepare().command(SESSION)
            self.assertEqual(command[command.index('--tools') + 1], '')
            self.assertIn(' --tools "" --settings ', subprocess.list2cmdline(command))
            command = self.prepare(RVDBG_CLAUDE=str(shim), ComSpec=os.environ['ComSpec']).command(SESSION)
            args = json.loads(subprocess.run(command, input=b'', capture_output=True, timeout=30,
                                             creationflags=subprocess.CREATE_NO_WINDOW).stdout)[0]
            self.assertEqual(args[args.index('--tools') + 1:][:2], ['', '--settings'])

    def echo_shim(self):
        """A claude.cmd that prints its arguments and its stdin as JSON."""
        shim, echo = self.tmp / 'claude.cmd', self.tmp / 'echo.py'
        echo.write_text('import json, sys\nprint(json.dumps([sys.argv[1:], sys.stdin.read()]))\n', encoding='utf-8')
        shim.write_bytes(('@echo off\r\n"%s" "%s" %%*\r\n' % (sys.executable, echo)).encode('utf-8'))
        return shim

    def test_a_cmd_shim_gets_every_argument_whole(self):
        shim = self.echo_shim()
        command = self.prepare('a & b ^c', RVDBG_CLAUDE=str(shim), ComSpec=os.environ['ComSpec']).command(SESSION)
        self.assertTrue(command.startswith('"%s" /d /s /c "' % os.environ['ComSpec']))
        got = subprocess.run(command, input=b'the brief', capture_output=True, cwd=str(self.pack), timeout=30,
                             creationflags=subprocess.CREATE_NO_WINDOW)
        args, brief = json.loads(got.stdout)
        self.assertEqual(args, ['-p', '--model', 'a & b ^c'] + self.prepare().command(SESSION)[4:])
        self.assertEqual(brief, 'the brief')


if __name__ == '__main__':
    unittest.main()
