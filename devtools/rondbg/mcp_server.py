"""The rvdbg MCP server (rondbg's): stdio, newline-delimited JSON-RPC 2.0, standard library only.

  python -P -E engine/mcp_server.py

Exposes the tools in mcp_tools.py; each call goes to the engine's daemon (started on first use) through
rondbg.request, so the CLI and the MCP client drive the same game. stdout carries only JSON-RPC; logs go
to stderr. App mode: RoN-RV-Debugger runs the engine, so this never starts one; without it every tool
answers rondbg.NOT_RUNNING.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import appmode  # noqa: E402  app mode
import codedeps  # noqa: E402
import mcp_tools  # noqa: E402
import rondbg  # noqa: E402
from common import VERSION  # noqa: E402  app mode
from toolargs import check_args, clean as _clean  # noqa: E402,F401  _clean: the name the tests use

DEFAULT_PROTOCOL = '2025-06-18'
SERVER_INFO = {'name': 'rvdbg', 'version': VERSION}     # app mode
INSTRUCTIONS = ('RoN-RV-Debugger\'s engine: drives Rise of Nations for play and debugging. The game runs '   # app mode
                'headless: its own window is hidden, so you see it only through look, while the user watches '
                'it in the RoN-RV-Debugger window. Start with start (autostart=true for a match), then look. '
                'Coordinates are the game\'s client pixels as in the picture. Input is refused in multiplayer; '
                'set and call need allow_write=true. stop ends the game. Lines starting "MESSAGE FROM THE USER" '
                '(or "THE USER ENDED/RESTARTED") are what the user did in the RoN-RV-Debugger window: act on '
                'them, answer with reply.')
CODE_INSTRUCTIONS = ('RoN-RV-Debugger\'s engine: drives Rise of Nations for play and debugging. The game runs '
                     'headless: its own window is hidden, so you see it only through look, while the user watches '
                     'it in the RoN-RV-Debugger window. Five tools: api_reference, run_code, look, reply, status. '
                     'Read api_reference first: it lists the functions a TypeScript program sent with run_code '
                     'calls (start the game with game.start, play with order.*, read with units.*). Coordinates are '
                     'the game\'s client pixels as in the picture. Input is refused in multiplayer. Lines starting '
                     '"MESSAGE FROM THE USER" (or "THE USER ENDED/RESTARTED") are what the user did in the '
                     'RoN-RV-Debugger window: act on them, answer with reply.')
FRAME_WIDTH = 1280

PARSE_ERROR, INVALID_REQUEST, METHOD_NOT_FOUND, INVALID_PARAMS, INTERNAL_ERROR = -32700, -32600, -32601, -32602, -32603

_daemon_checked = False


def _toolset():
    """'classic' (every tool) when RVDBG_TOOLS=classic or Code Mode's dependencies are missing, else 'code'."""
    if os.environ.get('RVDBG_TOOLS') == 'classic':
        return 'classic'
    try:
        ok, why = codedeps.status()
    except Exception as e:          # a broken V8 library raises more than ImportError
        ok, why = False, '%s: %s' % (type(e).__name__, e)
    if not ok:
        log('Code Mode is off, the classic tools are listed: ' + why)
        return 'classic'
    return 'code'


def log(*a):
    """One line to stderr (stdout carries only JSON-RPC)."""
    print('rvdbg-mcp:', *a, file=sys.stderr, flush=True)    # app mode


TOOLSET = _toolset()


# -- daemon calls ----------------------------------------------------------------------------------
def _ensure_daemon():
    """Start the daemon on the first call if none runs (standalone only; checked once per server)."""
    global _daemon_checked
    if appmode.APP:     # app mode: the program starts the engine, never a client
        return
    if not _daemon_checked:
        s = rondbg.ensure_daemon()
        try:
            s.close()
        except Exception:
            pass
        _daemon_checked = True


def _request(op, args, timeout):
    """rondbg.request, with its SystemExit (no daemon, no reply in time) turned into an error reply."""
    try:
        _ensure_daemon()
        return rondbg.request(op, dict(args, _source='mcp'), timeout)
    except SystemExit as e:
        return {'ok': False, 'error': str(e.code if e.code is not None else 'the daemon is not reachable')
                .removeprefix('error: ')}
    except Exception as e:
        return {'ok': False, 'error': '%s: %s' % (type(e).__name__, e)}


def _lines(rep):
    """The reply's text lines (or its error), then the person's messages."""
    msgs = list(rep.get('messages') or [])          # what the person wrote in the viewer meanwhile
    if not rep.get('ok'):
        err = str(rep.get('error', '?'))
        out = [err if err == rondbg.NOT_RUNNING else 'error: ' + err]     # app mode: that sentence as it is
        if rep.get('trace'):
            out += rep['trace'].rstrip().splitlines()[-3:]
        return out + msgs
    return ((rep.get('data') or {}).get('lines') or ['ok']) + msgs


def _text(rep):
    """The reply as one MCP text item."""
    return {'type': 'text', 'text': '\n'.join(str(x) for x in _lines(rep))}


def _image(rep):
    """A frame reply's JPEG as an MCP image item, or None when it has none."""
    data = (rep.get('data') or {}) if rep.get('ok') else {}
    b64 = data.get('jpeg_b64')
    return {'type': 'image', 'mimeType': 'image/jpeg', 'data': b64} if b64 else None


def _caption(rep):
    """The text beside a frame: its warning, its game frame and size, then the person's messages."""
    data = rep.get('data') or {}
    text = 'game frame %s, %sx%s' % (data.get('game_frame', '?'), data.get('width', '?'), data.get('height', '?'))
    if data.get('warning'):
        text = data['warning'] + '\n' + text
    return '\n'.join([text] + list(rep.get('messages') or []))


def _listed_names(toolset):
    """The names tools/list shows for a toolset."""
    return {t['name'] for t in mcp_tools.listing(toolset)}


def _tool(name):
    """The tool of this name in the toolset the server lists, or None."""
    tool = mcp_tools.BY_NAME.get(name)
    if tool is None or name not in _listed_names(TOOLSET):
        return None
    return tool


# -- tools/call ------------------------------------------------------------------------------------
def call_tool(name, args):
    """One tools/call -> its result: content items and isError. screenshot adds the frame as a picture; look
    with a zoom, width or quality sends the picture file the daemon's look op wrote; the other tools on the frame
    op (look, frame) send the frame with a caption."""
    tool = _tool(name)
    if tool is None:
        raise KeyError(name)
    err = check_args(tool, args)
    if err:
        return {'content': [{'type': 'text', 'text': 'error: ' + err}], 'isError': True}
    args = _clean(tool, args)
    timeout = mcp_tools.timeout_for(tool, args)

    if tool['op'] == 'screenshot':
        rep = _request('screenshot', args, timeout)
        content = [_text(rep)]
        if rep.get('ok'):
            frame_rep = _request('frame', {'max_width': FRAME_WIDTH}, 30)
            img = _image(frame_rep)
            if img:
                content.append(img)
            else:
                content[0]['text'] += '\n(no image: %s)' % ' '.join(_lines(frame_rep)).removeprefix('error: ')
        return {'content': content, 'isError': not rep.get('ok')}

    if tool['name'] == 'look' and (args.get('zoom') or args.get('width') or args.get('quality')):
        rep = _request('look', {k: args[k] for k in ('zoom', 'width', 'quality') if args.get(k)}, timeout)
        if not rep.get('ok'):
            return {'content': [_text(rep)], 'isError': True}
        import base64
        try:
            with open(rep['data']['path'], 'rb') as f:
                image_b64 = base64.b64encode(f.read()).decode('ascii')
        except OSError as e:
            return {'content': [{'type': 'text', 'text': 'error: %s' % e}], 'isError': True}
        mime = 'image/jpeg' if rep['data'].get('jpeg') else 'image/png'
        return {'content': [_text(rep), {'type': 'image', 'mimeType': mime, 'data': image_b64}], 'isError': False}

    if tool['op'] == 'frame':
        frame_args = dict({'max_width': FRAME_WIDTH}, **args)
        frame_args['look'] = True            # the feed shows "Agent is looking at the game"
        rep = _request('frame', frame_args, timeout)
        img = _image(rep)
        if not img:
            text = _text(rep) if not rep.get('ok') else {'type': 'text', 'text': 'error: the frame had no image'}
            return {'content': [text], 'isError': True}
        return {'content': [{'type': 'text', 'text': _caption(rep)}, img], 'isError': False}

    rep = _request(tool['op'], args, timeout)
    return {'content': [_text(rep)], 'isError': not rep.get('ok')}


# -- JSON-RPC --------------------------------------------------------------------------------------
def _result(rid, result):
    return {'jsonrpc': '2.0', 'id': rid, 'result': result}


def _error(rid, code, message):
    return {'jsonrpc': '2.0', 'id': rid, 'error': {'code': code, 'message': message}}


def handle(msg):
    """One JSON-RPC message -> its reply, or None for a notification."""
    if not isinstance(msg, dict) or not isinstance(msg.get('method'), str):
        if isinstance(msg, dict) and 'method' not in msg and ('result' in msg or 'error' in msg):
            return None                      # a reply to a request we never send; ignore
        return _error(msg.get('id') if isinstance(msg, dict) else None, INVALID_REQUEST, 'invalid request')
    method = msg['method']
    if 'id' not in msg:
        return None                          # notifications/initialized, cancelled, ...: no reply
    rid = msg['id']
    params = msg.get('params')
    if params is None:
        params = {}
    if not isinstance(params, dict):
        return _error(rid, INVALID_PARAMS, 'params must be an object')

    if method == 'initialize':
        ver = params.get('protocolVersion')
        return _result(rid, {'protocolVersion': ver if isinstance(ver, str) else DEFAULT_PROTOCOL,
                             'capabilities': {'tools': {}}, 'serverInfo': dict(SERVER_INFO),
                             'instructions': CODE_INSTRUCTIONS if TOOLSET == 'code' else INSTRUCTIONS})
    if method == 'ping':
        return _result(rid, {})
    if method == 'tools/list':
        return _result(rid, {'tools': mcp_tools.listing(TOOLSET)})
    if method == 'tools/call':
        name = params.get('name')
        args = params.get('arguments')
        if args is None:
            args = {}
        if not isinstance(name, str) or not isinstance(args, dict):
            return _error(rid, INVALID_PARAMS, 'tools/call needs a name and an arguments object')
        if _tool(name) is None:
            return _error(rid, INVALID_PARAMS, 'unknown tool: ' + name)
        try:
            return _result(rid, call_tool(name, args))
        except Exception as e:               # never let one call end the server
            log('tools/call %s failed: %s: %s' % (name, type(e).__name__, e))
            return _result(rid, {'content': [{'type': 'text', 'text': 'error: %s: %s' % (type(e).__name__, e)}],
                                 'isError': True})
    return _error(rid, METHOD_NOT_FOUND, 'method not found: ' + method)


def main(stdin=None, stdout=None):
    """Serve JSON-RPC, one message per line, until stdin closes -> exit code 0."""
    if stdin is None and stdout is None:
        rondbg.utf8_stdio(newline='\n')     # app mode: UTF-8 both ways, and a stray byte ends nothing
    if stdin is None:
        stdin = sys.stdin
    if stdout is None:
        stdout = sys.stdout
    log('ready (pid %d)' % os.getpid())
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError as e:
            rep = _error(None, PARSE_ERROR, 'parse error: %s' % e)
        else:
            try:
                rep = handle(msg)
            except Exception as e:           # pragma: no cover - handle() catches tool failures itself
                log('internal error: %s: %s' % (type(e).__name__, e))
                rep = _error(msg.get('id') if isinstance(msg, dict) else None, INTERNAL_ERROR, str(e))
        if rep is not None:
            stdout.write(json.dumps(rep, ensure_ascii=False) + '\n')
            stdout.flush()
    log('stdin closed; exiting')
    return 0


if __name__ == '__main__':
    sys.exit(main())
