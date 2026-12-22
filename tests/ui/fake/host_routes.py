"""The host's PUT and POST routes (/host/*), from the canned world."""
import json

from fake.machine import (MARK_KEY, PICKED_GAME, PICKED_WORKSPACE, RUNS, SEVERE_KEY, WORKSPACE,
                          game_check_missing, game_check_ok, game_check_problems)


def host_write(world, method, path, body):
    """The host's PUT and POST routes (/host/*), answered from the canned world; world is the page's world,
    body the request's parsed JSON."""
    if path == '/host/prefs' and method == 'PUT':
        if not isinstance(body, dict):
            return 400, {'error': 'prefs must be a JSON object'}
        if len(json.dumps(body)) > 65536:
            return 413, {'error': 'prefs over 64 KB'}
        world.prefs = body
        return 200, dict(world.prefs)
    if path == '/host/settings' and method == 'PUT':
        if not isinstance(body, dict):
            return 400, {'error': 'settings must be a JSON object'}
        for k in ('gameDir', 'workspaceDir', 'claudePath', 'startAgentWithGame', 'agentModel', 'useOwnClaudeSetup',
                  'autoPlay'):
            if k in body:
                world.settings[k] = body[k]
        return 200, dict(world.settings)
    if method != 'POST':
        return 405, {'error': 'method not allowed'}
    body = body if isinstance(body, dict) else {}
    if path == '/host/open':
        if body.get('what') == 'run':
            if not isinstance(body.get('path'), str) or not body['path'].startswith(RUNS):
                return 400, {'error': 'path must be a run folder'}
            return 204, None
        if body.get('what') == 'incident':
            if (not isinstance(body.get('path'), str) or not body['path'].startswith(RUNS)
                    or '\\incidents\\' not in body['path']):
                return 400, {'error': 'path must be an incident folder'}
            return 204, None
        if body.get('what') == 'update':
            return (204, None) if world.update else (404, {'error': 'No newer version was found.'})
        if body.get('what') not in ('workspace', 'reports', 'logs', 'shots', 'notices'):
            return 400, {'error': 'what must be workspace, reports, logs, shots or notices'}
        return 204, None
    if path == '/host/update/apply':
        if not (world.update and world.update.get('state')):
            return 404, {'error': 'There is no update to install.'}
        return 200, {'ok': True}
    if path == '/host/model-asked':
        world.ask_model = False
        return 200, {'ok': True}
    if path == '/host/foreground':
        return 200, {'ok': True}
    if path == '/host/markkey':
        key = body.get('key') or MARK_KEY
        severe = body.get('severeKey') or SEVERE_KEY
        if not isinstance(body.get('on'), bool) or not isinstance(key, str) or not isinstance(severe, str):
            return 400, {'error': 'on must be true or false, key a chord such as Ctrl+Shift+F9'}
        if key == severe:
            return 400, {'ok': False, 'error': 'The severe mark key %s is the mark key too; pick another.' % key}
        if body['on'] and key == 'Ctrl+Alt+F1':
            return 200, {'ok': False, 'key': key, 'error': 'another program holds Ctrl+Alt+F1', 'severeKey': severe}
        world.marked_key = key if body['on'] else None
        world.marked_severe = severe if body['on'] else None
        return 200, {'ok': True, 'key': key, 'severeKey': severe}
    if path == '/host/pick-folder':
        if world.mode != 'window':
            return 409, {'error': 'no window'}
        if 'title' in body and not isinstance(body['title'], str):
            return 400, {'error': 'title must be a string or null.'}
        title = (body.get('title') or '').lower()
        return 200, {'path': PICKED_WORKSPACE if 'workspace' in title else PICKED_GAME}
    if path == '/host/engine/restart':
        # as the host does: the old engine stops (its game closes), then a new engine process starts, whose
        # message numbers begin at 1 again and whose event history is empty
        was_running = world.engine['state'] == 'running'
        world.game = None
        world.players = None
        world.busy = None
        world.messages = {}
        world.next_id = 1
        world.backlog = []
        world.agent_event = None
        if was_running:
            world.set_engine('stopped')
        world.set_engine('starting')
        world.later(1.2, world.set_engine, 'running')
        return 202, {'ok': True}
    if path == '/host/agent/start':
        if not world.claude:
            return 404, {'error': 'Claude Code not found', 'install': True}
        if world.agent['state'] in ('starting', 'running'):
            return 409, {'error': 'a terminal session is running'}
        world.start_session('agent', resume=bool(body.get('resume')))
        return 200, dict(world.agent)
    if path == '/host/agent/stop':
        if world.agent['state'] in ('starting', 'running'):
            world.term_write('\r\n')
            world.end_session(0)
        return 200, dict(world.agent)
    if path == '/host/setup/game':
        d = body.get('dir')
        if d and 'rise of nations' not in d.lower():
            check = game_check_missing(d)
        elif world.scenario == 'setup-problems' and not d:
            check = game_check_problems()
        else:
            check = game_check_ok()
            if d:
                check.update(game_dir=d, found_by='argument')
        world.setup['game'] = check
        return 200, check
    if path == '/host/setup/warm':
        if not (world.setup['game'] or {}).get('ok'):
            return 409, {'error': 'check the game first'}
        steps = [(0.2, {'state': 'running', 'step': 'symbols'}), (0.9, {'state': 'running', 'step': 'types'}),
                 (1.6, {'state': 'done', 'step': None})]
        for delay, warm in steps:
            def put(warm=warm):
                world.setup['warm'] = warm
                world.push_host({'type': 'setup', 'warm': warm})
            world.later(delay, put)
        return 202, {'ok': True}
    if path == '/host/setup/claude':
        if body.get('action') == 'install':
            if world.agent['state'] in ('starting', 'running'):
                return 409, {'error': 'a terminal session is running'}
            world.start_session('installer')
            return 202, {'ok': True}
        return 200, (dict(world.claude) if world.claude else None)
    if path == '/host/setup/workspace':
        ws = {'dir': body.get('dir') or WORKSPACE, 'state': 'ok'}
        world.setup['workspace'] = ws
        return 200, ws
    if path == '/host/setup/finish':
        if not (world.setup['game'] or {}).get('ok') or world.setup['workspace']['state'] != 'ok':
            return 409, {'error': 'the game check and the workspace must pass first'}
        if world.setup.get('game_running') and body.get('end_game') is not True:
            return 409, {'error': 'A game is running. End it and use the new game folder?', 'game_running': True}
        world.setup['done'] = True
        world.settings.update(setupDone=True, gameDir=world.setup['game']['game_dir'],
                              workspaceDir=world.setup['workspace']['dir'])
        world.set_engine('starting')
        world.later(1.0, world.set_engine, 'running')
        return 200, {'ok': True}
    return 404, {'error': 'not found'}
