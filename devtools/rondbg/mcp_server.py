"""The rvdbg MCP server (rondbg's): stdio, newline-delimited JSON-RPC 2.0, standard library only.

  python -P -E engine/mcp_server.py

Exposes the tools in mcp_tools.py; each call goes to the engine's daemon (started on first use) through
rondbg.request, so the CLI and the MCP client drive the same game. Calls are answered in turn, except `plan`,
which sleeps until a report (planclient.py) on a thread of its own, so that the other calls go on meanwhile; a
call the client cancels stops sleeping and is not counted as delivered. stdout carries only JSON-RPC; logs go
to stderr. App mode: RoN-RV-Debugger runs the engine, so this never starts one; without it every tool
answers rondbg.NOT_RUNNING.
"""
import json
import os
import queue
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import appmode  # noqa: E402  app mode
import codedeps  # noqa: E402
import guides  # noqa: E402
import mcp_tools  # noqa: E402
import planclient  # noqa: E402
import rondbg  # noqa: E402
from common import VERSION  # noqa: E402  app mode
from toolargs import check_args, clean as _clean  # noqa: E402,F401  _clean: the name the tests use

DEFAULT_PROTOCOL = '2025-06-18'
SERVER_INFO = {'name': 'rvdbg', 'version': VERSION}     # app mode
INSTRUCTIONS = ('RoN-RV-Debugger\'s engine: drives Rise of Nations for play and debugging. The game runs '   # app mode
                'headless: its own window is hidden, so you see it only through look, while the user watches '
                'it in the RoN-RV-Debugger window. Start with start (autostart=true for a match), then look. '
                'In a match, plan is your turn: a handshake once, then it sleeps until each report. '
                'Coordinates are the game\'s client pixels as in the picture. Input is refused in multiplayer; '
                'set and call need allow_write=true. stop ends the game. Lines starting "MESSAGE FROM THE USER" '
                '(or "THE USER ENDED/RESTARTED") are what the user did in the RoN-RV-Debugger window: act on '
                'them, answer with reply.')
CODE_INSTRUCTIONS = ('RoN-RV-Debugger\'s engine: drives Rise of Nations for play and debugging. The game runs '
                     'headless: its own window is hidden, so you see it only through look, while the user watches '
                     'it in the RoN-RV-Debugger window. Six tools: api_reference, run_code, plan, look, reply, status. '
                     'In a match, plan is your turn: a handshake once, then it sleeps until each report. '
                     'A TypeScript program sent with run_code calls the API\'s functions (start the game with '
                     'game.start, play with order.*, read with units.*). A player\'s handshake gives their list; '
                     'api_reference gives the list too, one function in full (name), or a section of the play guides '
                     '(guide, find). Coordinates are the game\'s client pixels as in the picture. '
                     'Input is refused in multiplayer. Lines starting '
                     '"MESSAGE FROM THE USER" (or "THE USER ENDED/RESTARTED") are what the user did in the '
                     'RoN-RV-Debugger window: act on them, answer with reply.')
PLAYER_INSTRUCTIONS = ('The tools of the game engine; in a match plan is your turn. '
                       'Lines starting "MESSAGE FROM THE USER" are the person\'s: act on them and answer.')
INSTRUCTIONS_OF = {'classic': INSTRUCTIONS, 'code': CODE_INSTRUCTIONS, 'player': PLAYER_INSTRUCTIONS}
FRAME_WIDTH = 1280
EOF_WAIT_S = 1.0        # how long a sleeping plan call gets to answer once stdin has closed
PLAN = planclient.PlanClient()      # which report the agent has: one for this client

PARSE_ERROR, INVALID_REQUEST, METHOD_NOT_FOUND, INVALID_PARAMS, INTERNAL_ERROR = -32700, -32600, -32601, -32602, -32603

_daemon_checked = False
_daemon_lock = threading.Lock()     # a sleeping plan call and another one may both be the first


def _toolset():
    """'classic' (every tool) when RVDBG_TOOLS=classic or Code Mode's dependencies are missing; 'player' (Code Mode's
    tools with shorter texts) when RVDBG_TOOLS=player; else 'code'."""
    wanted = os.environ.get('RVDBG_TOOLS')
    if wanted == 'classic':
        return 'classic'
    try:
        ok, why = codedeps.status()
    except Exception as e:          # a broken V8 library raises more than ImportError
        ok, why = False, '%s: %s' % (type(e).__name__, e)
    if not ok:
        log('Code Mode is off, the classic tools are listed: ' + why)
        return 'classic'
    return 'player' if wanted == 'player' else 'code'


def log(*a):
    """One line to stderr (stdout carries only JSON-RPC)."""
    print('rvdbg-mcp:', *a, file=sys.stderr, flush=True)    # app mode


TOOLSET = _toolset()


class Call:
    """One request while it is being answered."""

    def __init__(self):
        self.cancelled = threading.Event()      # the client gave it up
        self.written = None                     # what to do once its answer has gone to the client


# -- daemon calls ----------------------------------------------------------------------------------
def _ensure_daemon():
    """Start the daemon on the first call if none runs (standalone only; checked once per server)."""
    global _daemon_checked
    if appmode.APP:     # app mode: the program starts the engine, never a client
        return
    with _daemon_lock:
        if not _daemon_checked:
            s = rondbg.ensure_daemon()
            try:
                s.close()
            except Exception:
                pass
            _daemon_checked = True


def _request(op, args, timeout, silence=False):
    """rondbg.request, with its SystemExit (no daemon, no reply in time) turned into an error reply. silence:
    no reply in time is raised as planclient.NoReply instead."""
    try:
        _ensure_daemon()
        return rondbg.request(op, dict(args, _source='mcp'), timeout)
    except SystemExit as e:
        if silence and isinstance(e, planclient.NoReply):
            raise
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


def _with_guides(args):
    """A request's arguments with the folder of the agent's knowledge files, which this server runs in and the daemon
    does not. No tool's schema has `guides`, so check_args refuses it from the agent."""
    return dict(args, guides=guides.folder())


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
def call_tool(name, args, request=None):
    """One tools/call -> its result: content items and isError. screenshot adds the frame as a picture; look
    with a zoom, width or quality sends the picture file the daemon's look op wrote; the other tools on the frame
    op (look, frame) send the frame with a caption. request: the Call of it; a plan call that was cancelled has no
    result (None)."""
    request = request or Call()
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

    if tool['op'] == 'plan':
        answer = PLAN.call(lambda a, t: _request('plan', _with_guides(a), t, silence=True), args,
                           stopped=request.cancelled.is_set)
        if answer is None:
            return None
        rep, ticket = answer
        request.written = lambda: PLAN.delivered(ticket)
    elif tool['op'] == 'run_code':          # its program's order.plan calls need `got` and move it
        since = PLAN.newest
        rep = _request('run_code', args if PLAN.got is None else dict(args, got=PLAN.got), timeout)
        data = rep.get('data') or {}
        if 'plan_got' in data:
            request.written = lambda: PLAN.adopt(since, data['plan_got'])
    else:
        rep = _request(tool['op'], _with_guides(args) if tool['op'] == 'api_reference' else args, timeout)
    return {'content': [_text(rep)], 'isError': not rep.get('ok')}


# -- JSON-RPC --------------------------------------------------------------------------------------
def _result(rid, result):
    return {'jsonrpc': '2.0', 'id': rid, 'result': result}


def _error(rid, code, message):
    return {'jsonrpc': '2.0', 'id': rid, 'error': {'code': code, 'message': message}}


def handle(msg, request=None):
    """One JSON-RPC message -> its reply, or None for a notification and for a cancelled plan call. request: the
    Call of it."""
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
                             'instructions': INSTRUCTIONS_OF[TOOLSET]})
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
            result = call_tool(name, args, request)
            return None if result is None else _result(rid, result)
        except Exception as e:               # never let one call end the server
            log('tools/call %s failed: %s: %s' % (name, type(e).__name__, e))
            return _result(rid, {'content': [{'type': 'text', 'text': 'error: %s: %s' % (type(e).__name__, e)}],
                                 'isError': True})
    return _error(rid, METHOD_NOT_FOUND, 'method not found: ' + method)


def _read(stdin, todo, calls, lock):
    """The reader's thread: each line queued for main() as (message, its Call) or (None, the parse error's reply),
    None at the end. A cancellation is noted at once, while main() is still busy with the call it names."""
    try:
        for line in stdin:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except ValueError as e:
                todo.put((None, _error(None, PARSE_ERROR, 'parse error: %s' % e)))
                continue
            rid, request = msg.get('id') if isinstance(msg, dict) else None, Call()
            if isinstance(msg, dict) and msg.get('method') == 'notifications/cancelled':
                params = msg.get('params')
                rid = params.get('requestId') if isinstance(params, dict) else None
                with lock:
                    if isinstance(rid, (str, int)) and rid in calls:
                        calls[rid].cancelled.set()
                continue
            if isinstance(rid, (str, int)):
                with lock:
                    calls[rid] = request
            todo.put((msg, request))
    finally:
        todo.put(None)


def _sleeps(msg):
    """Whether this message is a call that may take long and holds nothing up: plan."""
    params = msg.get('params') if isinstance(msg, dict) else None
    return isinstance(params, dict) and msg.get('method') == 'tools/call' and params.get('name') == 'plan'


def main(stdin=None, stdout=None):
    """Serve JSON-RPC, one message per line, until stdin closes -> exit code 0."""
    if stdin is None and stdout is None:
        rondbg.utf8_stdio(newline='\n')     # app mode: UTF-8 both ways, and a stray byte ends nothing
    if stdin is None:
        stdin = sys.stdin
    if stdout is None:
        stdout = sys.stdout
    log('ready (pid %d)' % os.getpid())
    todo, calls, lock, sleepers = queue.Queue(), {}, threading.Lock(), []

    def write(rep, request=None):
        with lock:
            if rep is None:
                return
            stdout.write(json.dumps(rep, ensure_ascii=False) + '\n')
            stdout.flush()
            if request is not None and request.written and not request.cancelled.is_set():
                request.written()

    def answer(msg, request):
        try:
            rep = handle(msg, request)
        except Exception as e:           # pragma: no cover - handle() catches tool failures itself
            log('internal error: %s: %s' % (type(e).__name__, e))
            rep = _error(msg.get('id') if isinstance(msg, dict) else None, INTERNAL_ERROR, str(e))
        write(rep, request)

    threading.Thread(target=_read, args=(stdin, todo, calls, lock), name='mcp-stdin', daemon=True).start()
    for msg, request in iter(todo.get, None):
        if msg is None:
            write(request)               # the parse error's reply
        elif _sleeps(msg):
            sleepers.append(threading.Thread(target=answer, args=(msg, request), name='mcp-plan', daemon=True))
            sleepers[-1].start()
        else:
            answer(msg, request)
    for thread in sleepers:
        thread.join(EOF_WAIT_S)
    log('stdin closed; exiting')
    return 0


if __name__ == '__main__':
    sys.exit(main())
