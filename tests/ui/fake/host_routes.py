import json

from fake.machine import (MARK_KEY, PICKED_GAME, PICKED_WORKSPACE, RUNS, SEVERE_KEY, WORKSPACE,
                          c5_none, c5_ok, c5_problems)


def host_write(w, method, path, b):
    """The host's PUT and POST routes (C7, C8)."""
    if path == '/host/prefs' and method == 'PUT':
        if not isinstance(b, dict):
            return 400, {'error': 'prefs must be a JSON object'}
        if len(json.dumps(b)) > 65536:
            return 413, {'error': 'prefs over 64 KB'}
        w.prefs = b
        return 200, dict(w.prefs)
    if path == '/host/settings' and method == 'PUT':
        if not isinstance(b, dict):
            return 400, {'error': 'settings must be a JSON object'}
        for k in ('gameDir', 'workspaceDir', 'claudePath', 'startAgentWithGame', 'agentModel', 'useOwnClaudeSetup',
                  'autoPlay'):
            if k in b:
                w.settings[k] = b[k]
        return 200, dict(w.settings)
    if method != 'POST':
        return 405, {'error': 'method not allowed'}
    b = b if isinstance(b, dict) else {}
    if path == '/host/open':
        if b.get('what') == 'run':
            if not isinstance(b.get('path'), str) or not b['path'].startswith(RUNS):
                return 400, {'error': 'path must be a run folder'}
            return 204, None
        if b.get('what') == 'incident':
            if not isinstance(b.get('path'), str) or not b['path'].startswith(RUNS) or '\\incidents\\' not in b['path']:
                return 400, {'error': 'path must be an incident folder'}
            return 204, None
        if b.get('what') not in ('workspace', 'reports', 'logs', 'shots', 'notices'):
            return 400, {'error': 'what must be workspace, reports, logs, shots or notices'}
        return 204, None
    if path == '/host/foreground':
        return 200, {'ok': True}
    if path == '/host/markkey':
        key = b.get('key') or MARK_KEY
        severe = b.get('severeKey') or SEVERE_KEY
        if not isinstance(b.get('on'), bool) or not isinstance(key, str) or not isinstance(severe, str):
            return 400, {'error': 'on must be true or false, key a chord such as Ctrl+Shift+F9'}
        if key == severe:
            return 400, {'ok': False, 'error': 'The severe mark key %s is the mark key too; pick another.' % key}
        if b['on'] and key == 'Ctrl+Alt+F1':
            return 200, {'ok': False, 'key': key, 'error': 'another program holds Ctrl+Alt+F1', 'severeKey': severe}
        w.marked_key = key if b['on'] else None
        w.marked_severe = severe if b['on'] else None
        return 200, {'ok': True, 'key': key, 'severeKey': severe}
    if path == '/host/pick-folder':
        if w.mode != 'window':
            return 409, {'error': 'no window'}
        if 'title' in b and not isinstance(b['title'], str):
            return 400, {'error': 'title must be a string or null.'}
        title = (b.get('title') or '').lower()
        return 200, {'path': PICKED_WORKSPACE if 'workspace' in title else PICKED_GAME}
    if path == '/host/engine/restart':
        # as the host does: the old engine stops (its game closes), then a new engine process starts, whose
        # message numbers begin at 1 again and whose event history is empty
        was_running = w.engine['state'] == 'running'
        w.game = None
        w.players = None
        w.busy = None
        w.messages = {}
        w.next_id = 1
        w.backlog = []
        w.agent_event = None
        if was_running:
            w.set_engine('stopped')
        w.set_engine('starting')
        w.later(1.2, w.set_engine, 'running')
        return 202, {'ok': True}
    if path == '/host/agent/start':
        if not w.claude:
            return 404, {'error': 'Claude Code not found', 'install': True}
        if w.agent['state'] in ('starting', 'running'):
            return 409, {'error': 'a terminal session is running'}
        w.start_session('agent', resume=bool(b.get('resume')))
        return 200, dict(w.agent)
    if path == '/host/agent/stop':
        if w.agent['state'] in ('starting', 'running'):
            w.term_write('\r\n')
            w.end_session(0)
        return 200, dict(w.agent)
    if path == '/host/setup/game':
        d = b.get('dir')
        if d and 'rise of nations' not in d.lower():
            c5 = c5_none(d)
        elif w.scenario == 'setup-problems' and not d:
            c5 = c5_problems()
        else:
            c5 = c5_ok()
            if d:
                c5.update(game_dir=d, found_by='argument')
        w.setup['game'] = c5
        return 200, c5
    if path == '/host/setup/warm':
        if not (w.setup['game'] or {}).get('ok'):
            return 409, {'error': 'check the game first'}
        steps = [(0.2, {'state': 'running', 'step': 'symbols'}), (0.9, {'state': 'running', 'step': 'types'}),
                 (1.6, {'state': 'done', 'step': None})]
        for delay, warm in steps:
            def put(warm=warm):
                w.setup['warm'] = warm
                w.push_host({'type': 'setup', 'warm': warm})
            w.later(delay, put)
        return 202, {'ok': True}
    if path == '/host/setup/claude':
        if b.get('action') == 'install':
            if w.agent['state'] in ('starting', 'running'):
                return 409, {'error': 'a terminal session is running'}
            w.start_session('installer')
            return 202, {'ok': True}
        return 200, (dict(w.claude) if w.claude else None)
    if path == '/host/setup/workspace':
        ws = {'dir': b.get('dir') or WORKSPACE, 'state': 'ok'}
        w.setup['workspace'] = ws
        return 200, ws
    if path == '/host/setup/finish':
        if not (w.setup['game'] or {}).get('ok') or w.setup['workspace']['state'] != 'ok':
            return 409, {'error': 'the game check and the workspace must pass first'}
        w.setup['done'] = True
        w.settings.update(setupDone=True, gameDir=w.setup['game']['game_dir'], workspaceDir=w.setup['workspace']['dir'])
        w.set_engine('starting')
        w.later(1.0, w.set_engine, 'running')
        return 200, {'ok': True}
    return 404, {'error': 'not found'}
