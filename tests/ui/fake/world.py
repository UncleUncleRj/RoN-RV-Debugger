"""One page's world: the canned host and engine state of a scenario, the events it pushes to the page, and
the worlds by cookie (WORLDS)."""
import json
import secrets
import threading
import time

from fake.machine import (CLAUDE, GAME_DIR, GOODBYE, RUNS, USER, WORKSPACE, banner, game_check_ok,
                          game_check_problems, trust_question)
from fake.game_data import FPS, after_report, full_player

STOP = threading.Event()


def iso(t):
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(t))


# ---- a world: one page's canned host + engine ----------------------------------------------------------
class World:
    def __init__(self, scenario, mode):
        self.scenario = scenario
        self.mode = mode
        self.lock = threading.RLock()
        self.t0 = time.time()
        self.calls = []
        self.host_subs = []
        self.engine_subs = []
        self.term_subs = []
        self.scroll = ''
        self.line = ''
        self.next_id = 1
        self.messages = {}           # id -> {'kind', 'read', 'answered'}
        self.backlog = []            # (event, data) replayed to a new /events connection
        self.prefs = {}
        self.settings = {'schema': 1, 'gameDir': GAME_DIR, 'workspaceDir': WORKSPACE, 'claudePath': None,
                         'setupDone': True, 'startAgentWithGame': True, 'agentModel': 'haiku',
                         'useOwnClaudeSetup': False, 'autoPlay': True}
        self.engine = {'state': 'running', 'error': None}
        self.claude = dict(CLAUDE)
        self.agent = self._agent_state('none')
        self.setup = {'game': game_check_ok(), 'warm': {'state': 'done', 'step': None}, 'claude': dict(CLAUDE),
                      'workspace': {'dir': WORKSPACE, 'state': 'ok'}, 'done': True}
        self.game = None
        self.players = None
        self.online = False
        self.play_mode = 'hybrid'    # the Play switch: 'wire', 'hybrid' or 'lmh'
        self.sight = 'engine'        # Matrix Vision: 'engine' (on) or 'insight' (off)
        self.player = 'agent'        # who plays the running game: 'agent' or 'you' (You play)
        self.recording = True
        self.menu_start = False      # a Start the Game (Main Menu) start: Play locked on LMH until a battle
        self.you = None              # the You card (Recorder.card()) while a You run lives, and after its end
        self.marked_key = None       # the mark key the host holds registered (/host/markkey), or None
        self.marked_severe = None    # ... and the severe mark key beside it
        self.debug = None            # the debug status (op_debug_status) of the session, kept after its game ends
        self.stream_opens = 0        # GET /stream.mjpg count (a You game must not open the picture stream)
        self.busy = None
        self.last_start = False
        # the RoN: Revived switch (revived.state; POST /__fake/revived changes it for the checks); revived_loaded:
        # what the running game loaded after an Apply & Restart (None: from mods)
        self.revived = {'installed': True, 'available': True, 'reason': None, 'on': True, 'version': '2026.12.08'}
        self.revived_loaded = None
        self.frame0 = 0
        self.agent_event = None      # (delay, kind, message) sent after /events connects
        self.trusted = True          # False: Claude Code's first question is whether to trust the workspace
        self.trust_pending = False   # the trust question is on the screen
        self.after = None            # the last after-battle report (GET /api/aftermatch; aftermatch.py's shape)
        self.agent_usage = None      # the agent session's model and tokens (agentuse.Meter.summary())
        self.ask_model = False       # opened by hand: the model question (POST /host/model-asked clears it)
        self.update = None           # a newer release: {'version', 'url'}
        self.plan = None             # the standing orders as viewer.py's status gives them
        getattr(self, '_scene_' + scenario.replace('-', '_'))()
        self.prefs.setdefault('guideSeen', True)    # the Guide shows by itself only where a scenario asks

    # the scenarios
    def _scene_ready(self):
        pass

    def _scene_first_run(self):
        self.settings.update(gameDir=None, workspaceDir=None, setupDone=False)
        self.engine = {'state': 'stopped', 'error': None}
        self.setup = {'game': None, 'warm': {'state': 'idle', 'step': None}, 'claude': dict(CLAUDE),
                      'workspace': {'dir': WORKSPACE, 'state': 'missing'}, 'done': False}

    def _scene_setup_problems(self):
        self.settings.update(gameDir=None, workspaceDir=None, setupDone=False)
        self.engine = {'state': 'stopped', 'error': None}
        self.claude = None
        self.agent = self._agent_state('none')
        self.setup = {'game': game_check_problems(), 'warm': {'state': 'idle', 'step': None}, 'claude': None,
                      'workspace': {'dir': WORKSPACE, 'state': 'missing'}, 'done': False}

    def _scene_playing(self):
        # colours out of seat order, as a Random Quick Match rolls them: the strip follows the lobby slots
        self._start_game(players=[
            full_player(2, 'Napoleon', 'French', age='Medieval', age_index=2, score=1710, mult=1.4,
                        techs=(3, 2, 2, 3), slot=2, team=2),
            full_player(5, 'Cleopatra', 'Egyptians', score=980, mult=0.8, techs=(1, 1, 2, 0), slot=3, team=1),
            full_player(7, 'Genghis Khan', 'Mongols', age='Ancient', age_index=0, score=210, mult=0.2,
                        defeated=True, techs=(1, 0, 0, 0), slot=4),
            full_player(8, 'Agent Smith', 'Americans', you=True, slot=1, team=1)])
        self.agent_usage = {'session': 'f00d', 'model': 'claude-opus-5-5', 'model_name': 'Opus 5.5',
                            'input': 4210, 'cache_write': 182400, 'cache_read': 2961000, 'output': 38750,
                            'total': 3186360, 'replies': 214, 'updated': time.time(),
                            'helpers': {'total': 96400, 'replies': 9, 'models': ['Haiku 4.5']}}
        self._agent_running()
        self._backlog_playing()
        # the problem lines behind the count (Recorder.recent_problems): the latest five, oldest first
        self.debug.update(problems=12, severe=1, recent=[
            {'at': '04:51', 'kind': 'plugin', 'text': 'RON Revived.log: warning: map_unit_cap clamped to 400', 'n': 1},
            {'at': '07:12', 'kind': 'warning', 'text': 'WARNING: Safe to Ignore: unit 233 has no target [UnitAI::think]',
             'n': 3},
            {'at': '09:40', 'kind': 'script', 'text': 'Script error: line 41: unknown variable rally_x', 'n': 1},
            {'at': '11:02', 'kind': 'severe', 'text': 'ERROR: Pathing: no route for unit 412 -> incidents\\01-11.02-error',
             'n': 1},
            {'at': '11:30', 'kind': 'warning', 'text': 'WARNING: Safe to Ignore: PROBABLY a warning', 'n': 1}],
            last={
            'kind': 'error', 'text': 'Pathing: no route for unit 412', 'at': '11:02',
            'folder': self.debug['folder'] + '\\incidents\\01-11.02-error'})

    def _scene_standing(self):
        self._scene_playing()
        self.plan = {'rules': 8, 'orders': 3, 'held': False, 'by_person': False, 'barred': ''}
        t = self.backlog[-1][1].get('t') or time.time()
        frame = self.frame_now()

        def sent(dt, args, result=None, op='order'):
            self.backlog.append(('action', {'t': round(t + dt, 3), 'frame': frame, 'source': 'plan', 'op': op,
                                            'args': args, 'result': result or {}, 'ms': 3}))
        for i in range(30):                     # an order the game refuses every second, with others between
            sent(i, {'verb': 'build', 'type': 'Market', 'x': 10, 'y': 12, 'plan': 'order 2'},
                 {'error': 'refused: not enough timber (%d of 100)' % (40 + i)})
            if i % 8 == 0:
                sent(i, {'verb': 'train', 'type': 'Citizens', 'ids': [2000], 'count': 1, 'plan': 'rule citizens'})
        for x in (14, 18):
            sent(31, {'verb': 'build', 'type': 'Farm', 'x': x, 'y': 9, 'plan': 'rule farms'})
        for i, button in enumerate(('sell timber', 'upgrade to Phalanx', 'sell timber')):
            sent(31.2 + i / 10, {'verb': 'use', 'ids': [2003], 'button': button, 'plan': 'rule trade'})
        sent(31.6, {'name': 'army', 'ids': [41, 42], 'add': True, 'plan': 'rule army'}, op='group')
        sent(32, {'why': 'the order list is empty'}, op='plan_wake')

    def _scene_online(self):
        me = full_player(1, 'Agent Smith', 'British', you=True, age='Medieval', age_index=2, score=1530)
        other = {'player': 2, 'name': 'Ironsides_77', 'nation': 'Germans', 'human': True, 'you': False,
                 'age': 'Medieval', 'age_index': 2, 'score': 1810, 'defeated': False, 'shared': True}
        self._start_game(players=[me, other], mp=True)
        self.online = True
        self.play_mode = 'hybrid'    # online starts: Hybrid with Matrix Vision off
        self.sight = 'insight'
        self.last_start = False
        self._agent_running()
        self._backlog_playing(online=True)

    def _scene_agent_waiting(self):
        self._scene_playing()
        self.prefs = {'agentCollapsed': True, 'panelTab': 'output'}
        self.scroll += ('\r\n\x1b[1mBash command\x1b[0m\r\n  rvdbg.cmd inbox --wait 3600\r\n'
                        'Do you want to proceed?\r\n\x1b[38;2;111;179;165m> 1. Yes\x1b[0m\r\n  2. No\r\n')
        self.agent_event = (1.0, 'permission_prompt', 'Claude needs your permission to use Bash')

    def _scene_theater(self):
        self._scene_playing()
        self.prefs = {'theater': True}
        self.agent_event = (1.0, 'permission_prompt', 'Claude needs your permission to use Bash')

    def _scene_first_agent(self):
        # the first agent start: in theater mode, with a workspace Claude Code has not been told to trust
        self.prefs = {'theater': True}
        self.trusted = False

    def _scene_first_guide(self):
        # the game screen for the first time after setup: the Guide shows by itself
        self._scene_playing()
        self.prefs = {'guideSeen': False}

    def _scene_opened_by_hand(self):
        # the program opened by hand, with a newer release on GitHub: the model question, then Update available
        self.ask_model = True
        self.update = {'version': '1.0.1', 'url': 'https://github.com/UncleUncleRj/RoN-RV-Debugger/releases/tag/v1.0.1'}

    def _scene_you_playing(self):
        # the person plays a battle in the game's own window; the debugger records it
        self._start_game(players=[
            full_player(1, 'Wellington', 'British', you=True),
            full_player(2, 'Napoleon', 'French', age='Medieval', age_index=2, score=1710, mult=1.4)])
        self.game['mode'] = 'visible'
        self.player = 'you'
        self.you = {'recording': True, 'lines': 214, 'warnings': 3, 'shots': 2,
                    'last': {'kind': 'error', 'text': 'Pathing: no route for unit 412 (level 2)', 'frame': 2455},
                    'ended': None, 'run': RUNS + '\\2026-12-07-004'}
        self._agent_running()

    def _scene_after_battle(self):
        # a Random Quick Match under -automation ended (the agent out at a Musical Chairs check) and the game quit
        self.after = after_report()
        self._agent_running()

    def _scene_engine_failed(self):
        self.engine = {'state': 'failed', 'error': 'engine exited (code 3)'}
        self._agent_running()

    # helpers
    def _agent_state(self, state, kind=None, code=None):
        running = state in ('starting', 'running')
        return {'state': state, 'pid': 4321 if running else None,
                'startedAt': iso(getattr(self, 'session_t', self.t0)) if state != 'none' else None,
                'exitCode': code, 'kind': kind if state != 'none' else None, 'mode': 'isolated',
                'claude': {'path': self.claude['path'], 'version': self.claude['version']} if self.claude else None}

    def _agent_running(self):
        self.agent = self._agent_state('running', kind='agent')
        self.scroll = banner()

    def _start_game(self, players, mp=False, ctw=False):
        self.game = {'frame': 754 * FPS, 'playing': True, 'mp': mp, 'paused': False, 'speed': 2,
                     'mode': 'headless', 'drawn': 11310, 'shownScenes': 11280, 'presented': 11290, 'flips': 11290, 'headlessError': None,
                     'modal': False, 'captureDll': 'loaded', 'input': {'x': 640, 'y': 360, 'busy': False},
                     'pid': 5150, 'run': '%03d' % (61 + self.next_id), 'exe_variant': 'stock+4gb',
                     'activeCleared': 0, 'ctw': ctw}
        self.frame0 = self.game['frame']
        self.t_game = time.time()
        self.players = players
        self.last_start = True
        self.debug = {'mode': 'multiplayer' if mp else 'single', 'problems': 0, 'recent': [], 'severe': 0, 'last': None,
                      'folder': RUNS + '\\2026-12-08-%03d' % (10 + self.next_id)}

    def _start_you(self, recording, playing=True):
        self.player = 'you'
        self.recording = recording
        self.menu_start = False
        self.game['mode'] = 'visible'
        self.game['playing'] = playing
        self.you = {'recording': recording, 'lines': 1, 'warnings': 0, 'shots': 0, 'last': None, 'ended': None,
                    'run': RUNS + '\\2026-12-07-%03d' % (4 + self.next_id)}
        self.debug['folder'] = self.you['run']

    def play_locked(self):
        return self.menu_start and self.player == 'agent' and not (self.game and self.game['playing'])

    def _backlog_playing(self, online=False):
        t = self.t0 - 120
        f = 700 * FPS

        def act(op, args, result=None, source='mcp', ms=40, dt=4.0):
            nonlocal t, f
            t += dt
            f += int(dt * FPS)
            self.backlog.append(('action', {'t': round(t, 3), 'frame': f, 'source': source, 'op': op, 'args': args,
                                            'result': result or {}, 'ms': ms}))

        def log(src, text):
            nonlocal t, f
            t += 1.0
            f += FPS
            self.backlog.append(('log', {'src': src, 'text': text, 'frame': f, 't': round(t, 3)}))

        log('L', 'RON Revived.dll loaded from plugins')
        log('H', 'headless: drawing at 60/s, window cloaked')
        act('start', {'autostart': True}, {'run': self.game['run']}, source='cli', ms=11200)
        act('look', {}, {'path': USER + '\\AppData\\Local\\RoN-RV-Debugger\\state\\look.jpg'}, ms=180)
        log('A', 'Script: tribe Americans loaded (3 strings)')
        self._say('build a church', t + 2, f + 30)
        t += 6
        self.backlog.append(('message-read', {'id': 1, 'read': round(t, 3)}))
        act('reply', {'text': 'On it: a church in the capital, then more citizens on wood.', 'to': [1]}, ms=3)
        self.backlog.append(('message-answered', {'ids': [1], 'answered': round(t, 3)}))
        self.messages[1]['read'] = self.messages[1]['answered'] = t
        act('click', {'x': 512, 'y': 300}, {'changes': ['selection: Citizen -> Temple']}, ms=310)
        # the engine's play check (docs/play-check.md): one that names broken rules, answered; one that holds
        act('play_check', {'at': '2:00', 'items': [{'rule': 'C3', 'text': 'Sulphur with no Merchant'},
                                                   {'rule': 'C4', 'text': '3 idle Citizens'}], 'old': 0},
            source='engine', ms=0)
        act('reply', {'text': 'Play check: a Merchant to the Sulphur, the idle Citizens to the new camp.',
                      'check': '2:00'}, ms=3)
        act('play_check', {'at': '4:00', 'items': [], 'old': 1}, source='engine', ms=0)
        act('key', {'key': 'h'}, {}, ms=120)
        act('drag', {'x1': 300, 'y1': 420, 'x2': 520, 'y2': 560, 'button': 'right'}, {}, ms=420)
        act('wheel', {'x': 640, 'y': 360, 'delta': -240}, {'changes': ['THE CAMERA MOVED']}, ms=90)
        if not online:
            act('click', {'x': 1180, 'y': 650, 'button': 'right'}, {'no_change': True}, ms=260)
        self.backlog.append(('popup', {'caption': 'Rise of Nations', 'text': 'Your capital is under attack!',
                                       'answer': 'OK', 'frame': f, 't': round(t + 1, 3)}))
        t += 2
        log('W', 'D3D: device reset after a resolution change')
        self._say('and research the next age', t + 2, f + 40)
        t += 4
        self.backlog.append(('message-read', {'id': 2, 'read': round(t, 3)}))
        self.messages[2]['read'] = t
        if not online:
            self._say('Pressed Pause: the user paused the match. Leave it paused until they resume it; resume it '
                      'yourself only after a long time with no word from them.', t + 2, f + 60, kind='pause')
            t += 3
            self._say('Pressed Play: the user resumed the match. Play on.', t + 2, f + 61, kind='resume')
        act('type', {'text': 'gg'}, {'error': 'Input is refused while a window holds the input'}, ms=5)
        act('look', {}, {'stale': True, 'warning': 'OLD PICTURE: made before the last click'}, ms=150)

    def _say(self, text, t, frame, kind='say', live=False):
        mid = self.next_id
        self.next_id += 1
        self.messages[mid] = {'kind': kind, 'read': None, 'answered': None}
        ev = ('action', {'t': round(t, 3), 'frame': frame, 'source': 'viewer', 'op': 'say',
                         'args': {'id': mid, 'text': text, 'kind': kind}, 'result': {}, 'ms': 1})
        if live:
            self.push_engine(*ev)
        else:
            self.backlog.append(ev)
        return mid

    def talk_state(self):
        out = []
        for n, m in sorted(self.messages.items()):
            if m['kind'] != 'say':
                st = 'no-answer-needed'
            elif m['answered']:
                st = 'answered'
            elif m['read']:
                st = 'read'
            else:
                st = 'unread'
            out.append({'n': n, 'kind': m['kind'], 'state': st})
        return out

    # the toolbar's kind of game and which game (gamekind.py, mods.py)
    def kind(self, g):
        if not g:
            return None
        if self.online:
            return {'where': 'online', 'where_label': 'Online multiplayer', 'type': 3, 'kind': 'Online game',
                    'detail': 'Teams of 2, Standard rules, Random Land Map, Small (2/3-player)', 'options': {}}
        if g.get('ctw'):
            return {'where': 'single', 'where_label': 'Single player', 'type': 9, 'kind': 'Conquer the World',
                    'detail': None, 'options': {}}
        return {'where': 'single', 'where_label': 'Single player', 'type': 1, 'kind': 'Quick Battle',
                'detail': 'Diplomacy, Standard rules, Random Land Map, Small (2/3-player)', 'options': {}}

    def mods(self, g):
        if not g:
            return None
        revived = {'file': 'RON Revived.dll', 'name': 'RON Revived', 'version': '2026.12.01',
                   'author': 'The RON Revived team', 'description': 'A smoother camera and interface.'}
        loader = {'file': 'shfolder.dll', 'version': '1.1.1'}
        if self.online:
            return {'kind': 'revived', 'label': 'RoN: Revived', 'loader': loader, 'plugins': [revived]}
        if g.get('ctw'):
            return {'kind': 'vanilla', 'label': 'Vanilla Rise of Nations', 'loader': None, 'plugins': []}
        return {'kind': 'modded', 'label': 'Modded Game', 'loader': loader,
                'plugins': [revived, {'file': 'Bigger Maps.dll', 'name': 'Bigger Maps', 'version': '0.3',
                                      'author': None, 'description': None}]}

    def revived_status(self, g):
        r = dict(self.revived)
        loaded = None
        if g:
            loaded = self.revived_loaded if self.revived_loaded is not None else any(
                p['name'] == 'RON Revived' for p in (self.mods(g) or {}).get('plugins') or ())
        r.update(loaded=loaded, pending=bool(loaded is not None and r.get('on') is not None and r['on'] != loaded),
                 multiplayer=bool(self.online or (g and g.get('mp'))), goodbye=GOODBYE)
        return r

    # the engine's status snapshot (viewer.py snapshot())
    def frame_now(self):
        g = self.game
        if not g:
            return None
        if g['paused'] or not g['playing']:
            return g['frame']
        return self.frame0 + int((time.time() - self.t_game) * FPS)

    def snapshot(self):
        with self.lock:
            g = None
            if self.game:
                g = dict(self.game)
                g['frame'] = self.frame_now()
            return {'game': g,
                    'capture': {'ready': True, 'width': 1280, 'height': 720, 'encode_ms': 4, 'error': None,
                                'lag': 2, 'seq': 9000, 'game_frame': (g['frame'] - 2) if g else None, 'wanted': True}
                    if g else None,
                    'audio': {'state': 'hooked', 'sample_rate': 48000, 'error': None, 'callbacks': 1234,
                              'active_cbs': 345} if g else None,
                    'players': self.players if g and g['playing'] else None,
                    'kind': self.kind(g), 'mods': self.mods(g), 'revived': self.revived_status(g),
                    'streams': 1 if g else 0, 'audio_streams': 1 if g else 0, 'url': '', 't': round(time.time(), 3),
                    'busy': self.busy, 'can_restart': bool(self.last_start) and not self.online,
                    'online': self.online, 'play_mode': self.play_mode, 'sight': self.sight,
                    'player': self.player, 'recording': self.recording, 'play_locked': self.play_locked(),
                    'you': dict(self.you) if self.you else None,
                    'debug': json.loads(json.dumps(self.debug)) if self.debug else None,
                    'agent_usage': self.agent_usage, 'plan': dict(self.plan) if self.plan else None,
                    'unread': sum(1 for m in self.messages.values() if not m['read'])}

    # event fan-out
    def push_engine(self, event, data):
        with self.lock:
            if event in ('action', 'log', 'popup', 'message-read', 'message-answered'):
                self.backlog.append((event, data))
                del self.backlog[:-200]
            for q in list(self.engine_subs):
                q.put((event, data))

    def push_host(self, evt):
        with self.lock:
            for q in list(self.host_subs):
                q.put(evt)

    def later(self, delay, fn, *args):
        tm = threading.Timer(delay, self._run_later, (fn, args))
        tm.daemon = True
        tm.start()

    def _run_later(self, fn, args):
        if not STOP.is_set():
            with self.lock:
                fn(*args)

    # the terminal session (a fake Claude Code)
    def term_send(self, msg):
        data = json.dumps(msg)
        for ws in list(self.term_subs):
            ws.send_text(data)

    def term_write(self, text):
        self.scroll = (self.scroll + text)[-262144:]
        self.term_send({'type': 'output', 'data': text})

    def term_input(self, data):
        if self.agent['state'] != 'running' or self.agent['kind'] != 'agent':
            return
        if self.trust_pending:
            # the trust question: 1 trusts the folder, 2 or Enter (the marker starts on No) ends Claude Code
            for ch in data:
                if ch == '1':
                    self.trust_pending = False
                    self.trusted = True
                    self.term_write('\x1b[2J\x1b[H' + banner())
                    return
                if ch in '2\r':
                    self.trust_pending = False
                    self.term_write('\x1b[2J\x1b[H')
                    self.end_session(1)
                    return
            return
        for ch in data:
            if ch in '\r\n':
                said, self.line = self.line, ''
                self.term_write('\r\n\x1b[38;2;111;179;165m\u25cf\x1b[0m (fake backend) You said: %s\r\n> ' % said)
            elif ch in '\x7f\b':
                if self.line:
                    self.line = self.line[:-1]
                    self.term_write('\b \b')
            elif ch >= ' ':
                self.line += ch
                self.term_write(ch)

    def set_agent(self, state, kind=None, code=None):
        self.agent = self._agent_state(state, kind=kind, code=code)
        self.push_host(dict(self.agent, type='agent'))

    def start_session(self, kind, resume=False):
        self.session_t = time.time()
        self.set_agent('starting', kind=kind)
        self.scroll = ''
        self.term_send({'type': 'hello', 'state': self.agent})

        def run():
            self.set_agent('running', kind=kind)
            if kind == 'agent' and not self.trusted:
                self.trust_pending = True
                self.term_write(trust_question())
            elif kind == 'agent':
                self.term_write(banner(resume))
            else:
                self.term_write('Installing Claude Code (fake backend)...\r\n')
                self.later(0.8, self.term_write, 'Downloading the latest Claude Code build... done\r\n')
                self.later(1.6, self.term_write, '\x1b[32mClaude Code installed.\x1b[0m\r\n')
                self.later(2.0, self.end_session, 0)
        self.later(0.5, run)

    def end_session(self, code):
        if self.agent['kind'] == 'installer' and code == 0:
            self.claude = dict(CLAUDE)
            self.setup['claude'] = dict(CLAUDE)
            self.push_host({'type': 'setup', 'claude': dict(CLAUDE)})
        self.term_send({'type': 'exit', 'code': code})
        self.set_agent('exited', kind=self.agent['kind'], code=code)

    def set_engine(self, state, error=None):
        self.engine = {'state': state, 'error': error}
        self.push_host({'type': 'engine', 'state': state, 'error': error})


WORLDS = {}
WORLDS_LOCK = threading.Lock()


def new_world(scenario, mode):
    sid = secrets.token_hex(8)
    with WORLDS_LOCK:
        WORLDS[sid] = World(scenario, mode)
        if len(WORLDS) > 64:
            for k in list(WORLDS)[:-64]:
                del WORLDS[k]
    return sid
