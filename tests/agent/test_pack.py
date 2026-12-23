"""Checks of the agent's workspace template in agent/.

Run from the repository root: python -P -E tests\\agent\\test_pack.py
"""
import ast
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AGENT = ROOT / 'agent'
TEMPLATES = AGENT / 'templates'
ENGINE_TOOLS = ROOT / 'devtools' / 'rondbg' / 'mcp_tools.py'

PLACEHOLDERS = ('PYTHON', 'ENGINE', 'STATE', 'WORKSPACE', 'VERSION', 'TOOLS', 'MODEL')
# Sample values as on a real PC: a space, letters outside ASCII, and backslash pairs that look like
# escapes (\U, \r, \b) when a renderer forgets to escape them.
SAMPLE = {
    'PYTHON': 'C:\\Users\\Zoë Ä\\AppData\\Local\\RoN-RV-Debugger\\runtime\\b1\\python\\python.exe',
    'ENGINE': 'C:\\Users\\Zoë Ä\\AppData\\Local\\RoN-RV-Debugger\\runtime\\b1\\engine',
    'STATE': 'C:\\Users\\Zoë Ä\\AppData\\Local\\RoN-RV-Debugger\\state',
    'WORKSPACE': 'C:\\Users\\Zoë Ä\\My Documents\\RoN-RV-Debugger',
    'VERSION': '0.1.0',
    'TOOLS': 'classic',
    'MODEL': 'sonnet',
}
SKILLS = ('rvdbg-play', 'rvdbg-online', 'rvdbg-debug', 'rvdbg-report')
AGENTS = {'ron-player': 'inherit', 'ron-eyes': 'haiku'}  # the player runs on the program's model
RULES = ('rules/play.md', 'rules/report.md', 'rules/review.md', 'rules/incident.md')   # read on demand, named in CLAUDE.md's "Read when" table
OWNED = ('CLAUDE.md', 'ronkeys.md', 'strategy.md', 'revived.md', '.claude/settings.json', 'rvdbg.cmd', '.mcp.json') + RULES \
    + tuple('.claude/skills/%s/SKILL.md' % s for s in SKILLS) \
    + tuple('.claude/agents/%s.md' % a for a in AGENTS)
SEEDED = ('reports/README.md',)
MERGED = ('ronplay.md',)    # the template plus the lines written there (NotesMerge.cs, tools/pull_lessons.py)
RENDERED = {'rvdbg.cmd': 'templates/rvdbg.cmd.tmpl', '.mcp.json': 'templates/mcp.json.tmpl'}
SESSION_TEMPLATES = ('session-settings.json.tmpl', 'kickstart.txt', 'resume.txt')
# The You play runs (engine: state_path('runs')) under the host's default home, read-only; home-relative, so no
# placeholder: a --home elsewhere is not covered and prompts.
RUNS_RULE = 'Read(~/AppData/Local/RoN-RV-Debugger/state/runs/**)'
# ... except the agent's guess in an incident folder (docs/debug-sessions.md "The agent's guess"): that one file only
GUESS_RULE = 'Write(~/AppData/Local/RoN-RV-Debugger/state/runs/*/incidents/*/guess.md)'
ALLOW = ('mcp__rvdbg__*', 'Bash(./rvdbg.cmd *)', 'PowerShell(./rvdbg.cmd *)', 'PowerShell(.\\rvdbg.cmd *)',
         'Read(./**)', RUNS_RULE, 'Glob', 'Grep', 'Edit(./ronplay.md)', 'Edit(./reports/**)', 'Write(./reports/**)')
RESUME = ('The program restarted this session: check `status`, re-arm `inbox --wait 3600` in the background, '
          'then carry on. Start ron-player with model {{MODEL}}, always naming it.')
# Text that belongs to the developer's own workspace, never to a pack someone else gets.
FORBIDDEN = (
    ('the developer\'s user folder', re.compile(r'C:\\Users\\minus', re.I)),
    ('a devtools/ path', re.compile(r'devtools[/\\]', re.I)),
    ('a rondbg folder', re.compile(r'[/\\]rondbg[/\\]', re.I)),
    ('git worktrees', re.compile(r'worktree', re.I)),
    ('the decomp folder', re.compile(r'\bdecomp\b', re.I)),
    ('the developer workspace\'s AGENTS.md', re.compile(r'AGENTS\.md')),
    ('the Brave browser', re.compile(r'\bBrave\b')),
    ('push notifications', re.compile(r'PushNotification', re.I)),
    ('the rea tool', re.compile(r'\brea\b')),
    ('Atlas page editing', re.compile(r'Atlas page', re.I)),
    ('another agent harness', re.compile(r'Antigravity|Gemini', re.I)),
    ('the owner\'s name', re.compile(r'Rj Simas|\bSimas\b|UncleUncleRj', re.I)),
    ('a co-author\'s name', re.compile(r'Cristian|Anastasescu', re.I)),
)
FAKE_ENGINE = '''import json, os, sys
print(json.dumps({"argv": sys.argv[1:], "app": os.environ.get("RVDBG_APP"),
                  "state": os.environ.get("RVDBG_STATE"), "stdin": sys.stdin.read()}))
sys.exit(3)
'''


def read(path):
    return path.read_text(encoding='utf-8')


def manifest():
    return json.loads(read(AGENT / 'manifest.json'))


def pack_files():
    return sorted(p for p in AGENT.rglob('*') if p.is_file())


def rel(path):
    return path.relative_to(AGENT).as_posix()


def render(text, values, json_escape):
    """Fill the placeholders as the host does: JSON-escaped for a .json file, as they are otherwise."""
    def value(m):
        v = values[m.group(1)]
        return json.dumps(v, ensure_ascii=False)[1:-1] if json_escape else v
    return re.sub(r'\{\{(\w+)\}\}', value, text)


def frontmatter(text):
    m = re.match(r'---\n(.*?)\n---\n', text, re.S)
    fields = {}
    for line in (m.group(1).splitlines() if m else ()):
        key, sep, value = line.partition(':')
        if sep:
            fields[key.strip()] = value.strip()
    return fields


def section(path, heading):
    """The text under a file's '## <heading>', up to the next '## ' heading."""
    parts = read(path).split('\n## %s\n' % heading, 1)
    if len(parts) < 2:
        raise AssertionError('%s has no "## %s"' % (path.name, heading))
    return parts[1].split('\n## ', 1)[0]


def claude_md_section(heading):
    """The text under CLAUDE.md's '## <heading>', up to the next '## ' heading."""
    return section(AGENT / 'CLAUDE.md', heading)


def table_tools():
    """The backticked names in the last column of the table under rules/play.md's '## Functions'."""
    rows = [line for line in section(AGENT / 'rules' / 'play.md', 'Functions').splitlines()
            if line.startswith('|')][2:]
    return [name for row in rows for name in re.findall(r'`([^`]+)`', row.strip().strip('|').split('|')[-1])]


def referenced_tools():
    """Tool names the pack relies on: every mcp__rvdbg__X in any file, and the table of functions."""
    refs = set(table_tools())
    for path in pack_files():
        refs |= set(re.findall(r'mcp__rvdbg__(\w+)', read(path)))
    return refs


def load_tool_names(path):
    """The 'name' of every tool entry (a dict literal with 'name' and 'op' keys) in the module-level TOOLS
    of an mcp_tools.py, read without importing it (an import could run the engine's app-mode setup)."""
    values = []
    for node in ast.parse(read(path)).body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'TOOLS' for t in node.targets):
            values.append(node.value)
        elif (isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == 'TOOLS'
              and node.value is not None):
            values.append(node.value)
    names = set()
    for node in (n for value in values for n in ast.walk(value)):
        if isinstance(node, ast.Dict):
            fields = {k.value: v for k, v in zip(node.keys, node.values)
                      if isinstance(k, ast.Constant) and isinstance(k.value, str)}
            name = fields.get('name')
            if 'op' in fields and isinstance(name, ast.Constant) and isinstance(name.value, str):
                names.add(name.value)
    return names


class PackTest(unittest.TestCase):

    def test_manifest_files_exist(self):
        m = manifest()
        self.assertEqual(m['version'], '0.5.0')
        self.assertEqual(m['rendered'], RENDERED)
        self.assertEqual(len(m['owned']), len(set(m['owned'])), 'an owned path is listed twice')
        self.assertEqual(sorted(set(m['owned']) - set(OWNED)), [], 'owned paths OWNED does not name')
        self.assertEqual(sorted(set(OWNED) - set(m['owned'])), [], 'OWNED paths missing from the manifest')
        self.assertEqual(sorted(m['seeded']), sorted(SEEDED))
        self.assertEqual(sorted(m['merged']), sorted(MERGED))
        for path in m['owned'] + m['seeded'] + m['merged']:
            self.assertTrue((AGENT / m['rendered'].get(path, path)).is_file(), path)
        for name in SESSION_TEMPLATES:
            self.assertTrue((TEMPLATES / name).is_file(), name)

    def test_manifest_lists_every_file(self):
        m = manifest()
        listed = set(m['owned']) | set(m['seeded']) | set(m['merged'])
        sources = set(m['rendered'].values()) | {'templates/' + n for n in SESSION_TEMPLATES}
        for path in map(rel, pack_files()):
            if path == 'manifest.json':
                continue
            self.assertIn(path, sources if path.startswith('templates/') else listed,
                          'a file the workspace writer would never write')

    def test_claude_md_under_8k(self):
        # It loads on every turn; what is needed only at times goes into a rules/ file it names.
        self.assertLess(len((AGENT / 'CLAUDE.md').read_bytes()), 8_000)

    def test_the_player_guide_under_7300(self):
        # Every turn of a match re-reads it; its front matter (the tool list) is settings, not text the agent reads.
        # It has no file tool, whose descriptions every turn would re-read too: what it reads and writes goes through
        # the engine (`plan`, `api_reference`, `debug.incident`).
        text = read(AGENT / '.claude' / 'agents' / 'ron-player.md')
        guide = text.split('---\n', 2)[2]
        self.assertLess(len(guide), 7_300)
        tools = frontmatter(text)['tools'].split(', ')
        self.assertEqual([t for t in tools if not t.startswith('mcp__rvdbg__')], [])

    def test_claude_md_covers_the_outline(self):
        text = read(AGENT / 'CLAUDE.md')
        parts = ('take precedence over any personal instructions',   # over the person's own CLAUDE.md
                 '**Play**', '**Reproduce**', '**Debug**', '**Report**',  # the person's four jobs
                 'inbox --wait 3600',            # the background wait that wakes the agent
                 'engine is not running',        # ... and when not to re-arm it (it would end at once)
                 'One agent at a time',          # every reply takes the person's unread messages
                 'untrusted')                    # online chat from other players
        self.assertEqual([p for p in parts if p not in text], [])

    def test_claude_md_rules_name_their_source(self):
        """The core rules in CLAUDE.md and the game rules in rules/play.md each name their source."""
        core = [line for line in claude_md_section('Rules').splitlines() if re.match(r'\d+\. ', line)]
        game = [line for line in section(AGENT / 'rules' / 'play.md', 'Rules').splitlines()
                if re.match(r'\d+\. ', line)]
        self.assertGreaterEqual(len(core), 5)
        self.assertGreaterEqual(len(game), 5)
        for line in core + game:
            m = re.search(r'\(rules? from ([^)]+)\)$', line)
            self.assertTrue(m, 'a rule without its source: ' + line)
            self.assertNotRegex(m.group(1), r'[/\\]', 'a source given as a path: ' + line)

    def test_bug_report_skeleton_has_15_lines(self):
        block = re.search(r'```\n(.*?)\n```', section(AGENT / 'rules' / 'report.md', 'Bug report skeleton'), re.S)
        self.assertTrue(block, 'no fenced skeleton under "## Bug report skeleton" in rules/report.md')
        self.assertEqual(len(block.group(1).splitlines()), 15)

    def test_claude_md_names_each_rules_file(self):
        """Each rules file is read on demand, so CLAUDE.md's "Read when" table must say when."""
        table = claude_md_section('Read when')
        self.assertEqual([r for r in RULES if '| `%s` |' % r not in table], [])
        self.assertEqual(sorted(rel(p) for p in (AGENT / 'rules').glob('*.md')), sorted(RULES))

    def test_no_workspace_specific_text(self):
        self.assertGreater(len(pack_files()), 10, 'the pack is missing')
        hits = ['%s:%d: %s' % (rel(path), n, what)
                for path in pack_files()
                for n, line in enumerate(read(path).splitlines(), 1)
                for what, rx in FORBIDDEN if rx.search(line)]
        self.assertEqual(hits, [])

    def test_the_function_table(self):
        # It is read with the game rules, not on every turn: CLAUDE.md only says where it is.
        names = table_tools()
        self.assertGreaterEqual(len(names), 30, 'the table under ## Functions lists too few')
        self.assertEqual([n for n in names if not re.fullmatch(r'[a-z_]+', n)], [])
        self.assertIn('`rules/play.md`, "Functions"', claude_md_section('Tools'))

    @unittest.skipUnless(ENGINE_TOOLS.is_file(), 'devtools/rondbg/mcp_tools.py is not in this checkout')
    def test_tool_names_exist(self):
        names = load_tool_names(ENGINE_TOOLS)
        self.assertTrue(names, 'no tool entries found in the TOOLS list of devtools/rondbg/mcp_tools.py')
        self.assertEqual(sorted(referenced_tools() - names), [])

    def test_templates_have_placeholders(self):
        cmd = read(TEMPLATES / 'rvdbg.cmd.tmpl')
        for name in ('{{PYTHON}}', '{{ENGINE}}', '{{STATE}}'):
            self.assertIn(name, cmd)
        self.assertIn('"{{PYTHON}}" -P -E "{{ENGINE}}\\rondbg.py" %*', cmd)
        # Every placeholder sits inside double quotes in a .cmd file.
        for line in cmd.splitlines():
            for m in re.finditer(r'\{\{\w+\}\}', line):
                self.assertEqual(line[:m.start()].count('"') % 2, 1, 'placeholder outside quotes: ' + line)
        # cmd.exe reads each line in the console's code page: ASCII up to the switch to UTF-8, which comes
        # before the first path.
        cmd.encode('ascii')
        self.assertLess(cmd.index('chcp 65001'), cmd.index('{{'))
        for path in TEMPLATES.iterdir():
            unknown = set(re.findall(r'\{\{(\w+)\}\}', read(path))) - set(PLACEHOLDERS)
            self.assertEqual(unknown, set(), path.name)
        data = json.loads(render(read(TEMPLATES / 'mcp.json.tmpl'), SAMPLE, json_escape=True))
        server = data['mcpServers']['rvdbg']
        self.assertEqual(server['command'], SAMPLE['PYTHON'])
        self.assertEqual(server['args'], ['-P', '-E', SAMPLE['ENGINE'] + '\\mcp_server.py'])
        self.assertEqual(server['env']['RVDBG_APP'], '1')
        self.assertEqual(server['env']['RVDBG_STATE'], SAMPLE['STATE'])
        self.assertEqual(server['env']['RVDBG_TOOLS'], SAMPLE['TOOLS'])

    @unittest.skipUnless(os.name == 'nt', 'rvdbg.cmd runs only on Windows')
    def test_cmd_template_runs_with_unicode_paths(self):
        """The rendered rvdbg.cmd finds python and the engine in a folder with a space and letters outside
        the console's code page, sets app mode, passes the arguments and stdin through (the Notification
        hook pipes its JSON in) and returns the engine's exit code."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / 'Zoë 漢 dir'
            engine = base / 'engine'
            engine.mkdir(parents=True)
            (engine / 'rondbg.py').write_text(FAKE_ENGINE, encoding='utf-8')
            values = dict(SAMPLE, PYTHON=sys.executable, ENGINE=str(engine), STATE=str(base / 'state'),
                          WORKSPACE=str(base))
            cmd = base / 'rvdbg.cmd'
            text = render(read(TEMPLATES / 'rvdbg.cmd.tmpl'), values, json_escape=False)
            cmd.write_bytes(text.replace('\n', '\r\n').encode('utf-8'))
            r = subprocess.run(['cmd.exe', '/d', '/c', str(cmd), 'agent-event', '--stdin'],
                               input=b'{"message": "hi"}', capture_output=True, timeout=60,
                               creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        out = json.loads(r.stdout.decode('ascii').strip().splitlines()[-1])
        self.assertEqual(out, {'argv': ['agent-event', '--stdin'], 'app': '1', 'state': str(base / 'state'),
                               'stdin': '{"message": "hi"}'})

    def test_session_settings_shape(self):
        data = json.loads(render(read(TEMPLATES / 'session-settings.json.tmpl'), SAMPLE, json_escape=True))
        for rule in ALLOW:
            self.assertIn(rule, data['permissions']['allow'])
        self.assertEqual(data['permissions']['disableAutoMode'], 'disable')
        # SessionStart names the session's transcript (the window's model and tokens, agentuse.py) and
        # Notification says when the agent waits for the person; both run the same command
        self.assertEqual(sorted(data['hooks']), ['Notification', 'SessionStart'])
        for event in ('SessionStart', 'Notification'):
            entries = data['hooks'][event]
            self.assertEqual(len(entries), 1)
            self.assertEqual(len(entries[0]['hooks']), 1)
            hook = entries[0]['hooks'][0]
            self.assertEqual(hook['type'], 'command')
            # Exec form (args set): no shell, so the hook runs the same with Git Bash or PowerShell. It
            # starts python directly; RVDBG_APP, RVDBG_STATE and RVDBG_VERSION come from Claude Code's
            # environment, which the program sets when it starts the session.
            self.assertNotIn('shell', hook)
            self.assertEqual(hook['command'], SAMPLE['PYTHON'])
            self.assertEqual(hook['args'], ['-P', '-E', SAMPLE['ENGINE'] + '\\rondbg.py', 'agent-event', '--stdin'])

    def test_runs_folder_read_only(self):
        """The agent reads a run without a prompt, and nothing may change it but its guess.md in an incident folder."""
        for data in (json.loads(read(AGENT / '.claude' / 'settings.json')),
                     json.loads(render(read(TEMPLATES / 'session-settings.json.tmpl'), SAMPLE, json_escape=True))):
            allow = data['permissions']['allow']
            self.assertIn(RUNS_RULE, allow)
            self.assertIn(GUESS_RULE, allow)
            self.assertEqual([r for r in allow if 'runs' in r and not r.startswith('Read(') and r != GUESS_RULE], [])
        # The rule's path is the host's default home + state + the engine's runs folder.
        src = ROOT / 'src' / 'RoNRVDebugger'
        self.assertIn('Path.Combine(local, "RoN-RV-Debugger")', read(src / 'App' / 'Options.cs'))
        self.assertIn('Path.Combine(Home, "state")', read(src / 'Server' / 'HostContext.cs'))
        self.assertIn("state_path('runs')", read(ROOT / 'devtools' / 'rondbg' / 'common.py'))

    def test_workspace_settings_shape(self):
        data = json.loads(read(AGENT / '.claude' / 'settings.json'))
        for rule in ALLOW:
            self.assertIn(rule, data['permissions']['allow'])
        self.assertEqual(data['permissions']['disableAutoMode'], 'disable')
        self.assertEqual(data['enabledMcpjsonServers'], ['rvdbg'])

    def test_kickstart_mentions_steps(self):
        text = read(TEMPLATES / 'kickstart.txt')
        for step in ('CLAUDE.md', 'status', 'inbox --wait 3600', 'reply'):
            self.assertIn(step, text)

    def test_resume_is_the_given_text(self):
        self.assertEqual((TEMPLATES / 'resume.txt').read_bytes().decode('utf-8'), RESUME)

    def test_first_prompts_fit_one_argument(self):
        """The host passes the prompt as one command-line argument, through cmd.exe /d /s /c for an npm
        shim: one line, with nothing that cmd.exe or the argument quoting would act on."""
        for name in ('kickstart.txt', 'resume.txt'):
            text = (TEMPLATES / name).read_bytes().decode('utf-8')
            self.assertEqual(re.findall(r'[\r\n"%!^&|<>]', text), [], name)

    def test_skills_and_agents_have_frontmatter(self):
        files = {name: AGENT / '.claude' / 'skills' / name / 'SKILL.md' for name in SKILLS}
        files.update({name: AGENT / '.claude' / 'agents' / (name + '.md') for name in AGENTS})
        for name, path in files.items():
            fields = frontmatter(read(path))
            self.assertEqual(fields.get('name'), name)
            self.assertTrue(fields.get('description'), name)
            for key, value in fields.items():
                # a plain YAML value breaks on ': ' and ' #'
                self.assertNotRegex(value, r': | #', '%s %s' % (name, key))
            if name in AGENTS:
                self.assertEqual(fields.get('model'), AGENTS[name])
        self.assertEqual(frontmatter(read(files['ron-eyes']))['tools'], 'mcp__rvdbg__look, Read')

    def test_report_skill_names_file_and_recipient(self):
        text = read(AGENT / '.claude' / 'skills' / 'rvdbg-report' / 'SKILL.md')
        self.assertIn('reports\\YYYY-MM-DD-<slug>.md', text)
        self.assertIn('send this file to whoever gave you RoN-RV-Debugger', text)

    def test_placeholders_only_in_templates(self):
        """Owned, seeded and merged files are copied as they are: a placeholder there would reach the person unfilled."""
        hits = [rel(p) for p in pack_files() if not rel(p).startswith('templates/') and '{{' in read(p)]
        self.assertEqual(hits, [])

    def test_named_pack_files_exist(self):
        """Every .md file a pack file names in backticks is in the pack (names with <...> are patterns)."""
        missing = ['%s -> %s' % (rel(path), name)
                   for path in pack_files()
                   for name in re.findall(r'`([\w./\\-]+\.md)`', read(path))
                   if not (AGENT / name.replace('\\', '/')).is_file()]
        self.assertEqual(missing, [])

    def test_ronkeys_rows_match_header(self):
        text = read(AGENT / 'ronkeys.md')
        stated = int(re.search(r'(\d+) rows with a key', text).group(1))
        self.assertEqual(sum(1 for line in text.splitlines() if line.startswith('- ')), stated)


if __name__ == '__main__':
    unittest.main()
