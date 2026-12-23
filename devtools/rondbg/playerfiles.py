"""What a stand-alone player needs to run (the command `play`): the player's sheet, its settings, its MCP servers, the
command line and the environment.

The player is a Claude Code run of its own (claude -p). Its rules are the agent pack's ron-player sheet, given as the
system prompt, so the run carries none of the main session's context: no CLAUDE.md, no auto-memory, no connectors. The
files it reads are written to <state>/player before the first run.
"""
import json
import os
import shutil
import sys
from pathlib import Path

import appmode
import guides
from routines import _write_atomic

SHEET = Path('.claude') / 'agents' / 'ron-player.md'
SERVER = 'rvdbg'                    # the MCP server's name in the sheet's tool names
PASSED_ON = ('RVDBG_APP', 'RVDBG_STATE', 'RVDBG_VERSION', 'RVDBG_TOOLS', 'RVDBG_GUIDES', 'RON_DIR')
TOOLS = 'RVDBG_TOOLS'               # which tools the MCP server lists
DEFAULT_TOOLS = (None, '', 'code')  # these choose nothing: 'code' is what the program writes by default
_UNSAFE = '%"\r\n'                  # cmd.exe expands or ends an argument at these even inside quotes


class NoPlayer(Exception):
    """No stand-alone player can run here; the text says why."""


def player_dir():
    """<state>/player: the files of the stand-alone players."""
    return Path(appmode.STATE).resolve() / 'player'


def pack_folder(given=None, cwd=None):
    """The agent pack's folder: the given one, else the working folder when it holds the sheet, else the guides'
    folder; NoPlayer when that one holds no sheet."""
    here = Path(cwd or os.getcwd())
    place = given or (here if (here / SHEET).is_file() else guides.folder(cwd))
    if not place or not (Path(place) / SHEET).is_file():
        raise NoPlayer('no player sheet (%s) in %s' % (SHEET.as_posix(), place or here))
    return Path(place).resolve()


def read_sheet(folder):
    """(the frontmatter's keys, the text below it) of the player's sheet."""
    try:
        text = (folder / SHEET).read_text(encoding='utf-8-sig')
    except (OSError, UnicodeDecodeError) as e:
        raise NoPlayer('the player sheet cannot be read: %s' % e) from None
    lines = text.split('\n')
    if lines[0].strip() != '---' or '---' not in lines[1:]:
        return {}, text
    end = lines.index('---', 1)
    pairs = (line.partition(':') for line in lines[1:end])
    return {k.strip(): v.strip() for k, colon, v in pairs if colon}, '\n'.join(lines[end + 1:]).lstrip('\n')


def _read_json(path):
    """The file's JSON object; {} when it is missing or holds none."""
    try:
        d = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def settings_of(folder):
    """The run's settings: the engine's tools, and what the pack's own settings let the agent read and write."""
    source = folder / '.claude' / 'settings.json'
    allow = ['Read(./**)']
    if source.is_file():
        permissions = _read_json(source).get('permissions')
        entries = permissions.get('allow') if isinstance(permissions, dict) else None
        allow = [e for e in entries or [] if isinstance(e, str) and e.startswith(('Read(', 'Write('))]
    return {'permissions': {'allow': ['mcp__%s__*' % SERVER] + allow}}


def _server_of(folder, env):
    """The engine's server entry: the pack's own when its .mcp.json has one, else one that starts this engine's
    mcp_server.py with the environment's own engine settings."""
    servers = _read_json(folder / '.mcp.json').get('mcpServers')
    own = servers.get(SERVER) if isinstance(servers, dict) else None
    if isinstance(own, dict):
        return own          # as it is: its relative paths start at the pack folder, where the run works too
    return {'type': 'stdio', 'command': sys.executable, 'args': ['-P', '-E', str(appmode.HERE / 'mcp_server.py')],
            'env': {k: env[k] for k in PASSED_ON if env.get(k)}}


def mcp_config(folder, out, env):
    """Write the run's MCP config to `out` and return its path: the engine's server alone, with the player's short tool
    listing. Only another choice than the default listing (classic), in the entry or the environment, stays."""
    server = _server_of(folder, env)
    own_env = server.get('env') if isinstance(server.get('env'), dict) else {}
    chosen = (own_env.get(TOOLS), env.get(TOOLS))
    if all(value in DEFAULT_TOOLS for value in chosen):
        server = dict(server, env=dict(own_env, **{TOOLS: 'player'}))
    path = out / 'mcp.json'
    _write_atomic(path, json.dumps({'mcpServers': {SERVER: server}}, indent=1))
    return path


def command_line(argv, env):
    """argv as subprocess.Popen takes it. A .cmd or .bat file (npm's claude) runs through cmd.exe, every argument
    quoted; NoPlayer when one holds a character that quotes do not protect there."""
    if not argv[0].lower().endswith(('.cmd', '.bat')):
        return argv
    for arg in argv:
        if any(c in arg for c in _UNSAFE) or arg.endswith('\\'):
            raise NoPlayer('cmd.exe cannot pass this argument safely: %s' % ' '.join(arg.split()))
    comspec = env.get('ComSpec') or env.get('COMSPEC') or 'cmd.exe'
    return '"%s" /d /s /c "%s"' % (comspec, ' '.join('"%s"' % arg for arg in argv))


class Launch:
    """One player's run, ready to start: folder (its working folder), env, and command(session)."""

    def __init__(self, folder, env, head, tail):
        self.folder, self.env, self._head, self._tail = folder, env, head, tail

    def command(self, session):
        """The command line of the run with this session id."""
        return command_line(self._head + ['--session-id', session] + self._tail, self.env)


def _child_env(env):
    """The player's environment: auto-memory and connectors off (they cost tokens on every reply), and CLAUDECODE
    empty, since Claude Code refuses to start inside another session."""
    return dict(env, CLAUDE_CODE_DISABLE_AUTO_MEMORY='1', ENABLE_CLAUDEAI_MCP_SERVERS='false', CLAUDECODE='')


def prepare(folder, model, env=None, out=None):
    """Write the run's files to `out` (<state>/player) and return its Launch; NoPlayer when it cannot run."""
    env = dict(os.environ if env is None else env)
    out = Path(out) if out else player_dir()
    wanted = env.get('RVDBG_CLAUDE')
    claude = shutil.which(wanted or 'claude', path=env.get('PATH'))
    if not claude:
        raise NoPlayer('no Claude Code at %s' % wanted if wanted else 'Claude Code was not found')
    front, body = read_sheet(folder)
    builtin = [t.strip() for t in front.get('tools', '').split(',')
               if t.strip() and not t.strip().startswith('mcp__')]
    try:
        _write_atomic(out / 'sheet.md', body)
        _write_atomic(out / 'settings.json', json.dumps(settings_of(folder), indent=1))
        mcp = mcp_config(folder, out, env)
    except OSError as e:
        raise NoPlayer('its files cannot be written: %s' % e) from None
    head = [claude, '-p', '--model', model]
    if front.get('effort'):
        head += ['--effort', front['effort']]
    head += ['--system-prompt-file', str(out / 'sheet.md'), '--tools', ','.join(builtin),
             '--settings', str(out / 'settings.json'), '--mcp-config', str(mcp), '--strict-mcp-config',
             '--setting-sources', 'local']
    launch = Launch(folder, _child_env(env), head, ['--output-format', 'json'])
    launch.command('')              # an argument that cannot be passed is told here, before any run
    return launch
