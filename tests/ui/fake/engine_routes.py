import time

from fake.machine import USER
from fake.game_data import FPS, full_player

PLAY_LOCK_REASON = 'Play-by-LMH until a battle starts (a Main Menu start)'

PLAY_NAMES = {'wire': 'Play-by-Wire', 'hybrid': 'Hybrid', 'lmh': 'Play-by-LMH'}   # rules.PLAY_MODES


def engine_post(w, path, b):
    """The engine's POST routes (viewer.py), answered from the canned world."""
    if path == '/api/say':
        text = str(b.get('text') or '').replace('\r\n', '\n').strip()[:2000]
        if not text:
            return 200, {'error': 'nothing to say'}
        mid = w._say(text, time.time(), w.frame_now(), live=True)

        def read():
            w.messages[mid]['read'] = time.time()
            w.push_engine('message-read', {'id': mid, 'read': round(time.time(), 3)})

        def answer():
            w.messages[mid]['answered'] = time.time()
            w.push_engine('action', {'t': round(time.time(), 3), 'frame': w.frame_now(), 'source': 'mcp',
                                     'op': 'reply', 'args': {'text': 'Got it.', 'to': [mid]}, 'result': {}, 'ms': 2})
            w.push_engine('message-answered', {'ids': [mid], 'answered': round(time.time(), 3)})
        w.later(1.2, read)
        w.later(2.6, answer)
        return 200, {'id': mid, 'lines': ['MESSAGE FROM THE USER #%d (viewer): %s' % (mid, text)]}
    if path == '/api/control':
        g = w.game
        action = b.get('action')
        if not g or not g['playing']:
            return 200, {'error': 'no match is playing'}
        if g['mp'] or w.online:
            return 200, {'error': 'refused in multiplayer: every player\'s game must keep the same pace'}
        if action == 'toggle':
            action = 'resume' if g['paused'] else 'pause'
        if action in ('pause', 'resume'):
            g['frame'] = w.frame_now()
            w.frame0, w.t_game = g['frame'], time.time()
            g['paused'] = action == 'pause'
            w._say('Pressed Pause: the user paused the match.' if action == 'pause' else
                   'Pressed Play: the user resumed the match. Play on.', time.time(), g['frame'], kind=action,
                   live=True)
        elif action in ('slower', 'faster'):
            g['speed'] = max(0, min(3, g['speed'] + (1 if action == 'faster' else -1)))
            w._say('Pressed %s: the user set the game speed. Keep the speed they set.' % action.title(),
                   time.time(), g['frame'], kind='speed', live=True)
        else:
            return 200, {'error': 'unknown play control %r' % action}
        return 200, {'done': action, 'paused': g['paused'], 'speed': g['speed']}
    if path == '/api/playmode':
        mode = b.get('mode')
        if mode not in PLAY_NAMES:
            return 200, {'error': 'play mode must be one of wire, hybrid, lmh'}
        if w.player == 'you':
            return 200, {'error': 'the person is playing: the agent switches do not apply'}
        if w.play_locked() and mode != 'lmh':
            return 200, {'error': PLAY_LOCK_REASON}
        if mode != w.play_mode:
            w.play_mode = mode
            w._say('Switched to %s.' % PLAY_NAMES[mode], time.time(),
                   w.frame_now(), kind='playmode', live=True)
        return 200, {'play_mode': mode, 'name': PLAY_NAMES[mode]}
    if path == '/api/knowledge':
        sight = b.get('sight')
        if sight not in ('insight', 'engine'):
            return 200, {'error': 'sight must be one of insight, engine'}
        if sight != w.sight:
            w.sight = sight
            w._say('Turned Matrix Vision %s.' % ('off' if sight == 'insight' else 'on'), time.time(),
                   w.frame_now(), kind='sight', live=True)
        return 200, {'sight': sight, 'name': 'Matrix Vision ' + ('off' if sight == 'insight' else 'on')}
    if path == '/api/revived':
        on, action, bye = b.get('on'), b.get('action'), b.get('goodbye', '')
        if not isinstance(on, bool) or action not in ('write', 'restart') or not isinstance(bye, (str, type(None))):
            return 400, {'error': 'the request must be JSON {"on": true | false, "action": "write" | "restart"}'}
        if not w.revived['available']:
            return 200, {'error': w.revived['reason'] or 'RON Revived is not installed as a plugin'}
        if action == 'restart' and not w.game:
            return 200, {'error': 'no game is running: Apply writes the setting for the next start'}
        if w.busy:
            return 200, {'error': 'still busy with %s' % w.busy}
        changed = w.revived['on'] != on
        w.revived['on'] = on
        word = 'on' if on else 'off'
        if action == 'restart':
            w.revived_loaded = on
            w._say('Pressed Apply & Restart: RoN: Revived is turned %s and the game restarts.' % word, time.time(),
                   w.frame_now(), kind='revived', live=True)
            return 200, {'plugin': 'RON Revived', 'on': on, 'changed': changed, 'action': action, 'started': 'revived'}
        w._say('The person turned RoN: Revived %s for the next start (plugins\\load-order.txt).' % word, time.time(),
               w.frame_now() if w.game else 0, kind='revived', live=True)
        return 200, {'plugin': 'RON Revived', 'on': on, 'changed': changed, 'action': action}
    if path == '/api/screenshot':
        if not w.game:
            return 200, {'error': 'no game is running'}
        return 200, {'path': USER + '\\Pictures\\RoN-RV-Debugger\\viewer-0001.png', 'width': 1280, 'height': 720,
                     'game_frame': w.frame_now()}
    if path == '/api/mark' and b.get('severe') is True:
        # the severe mark (the You card, the debug status in the agent's games): an incident of its own
        if not w.game or not w.debug:
            return 200, {'error': 'no game is being recorded'}
        d = w.debug
        d['severe'] += 1
        d['problems'] += 1
        at = '%02d:%02d' % divmod((w.frame_now() or 0) // FPS, 60)
        name = '%02d-%s-mark' % (d['severe'], at.replace(':', '.'))
        who = 'you (button)' if w.player == 'you' else 'the person (button)'
        d['last'] = {'kind': 'mark', 'text': 'severe mark: marked by ' + who, 'at': at,
                     'folder': d['folder'] + '\\incidents\\' + name}
        d['recent'] = (d.get('recent') or [])[-4:] + [
            {'at': at, 'kind': 'severe', 'text': 'severe mark: marked by %s -> incidents\\%s' % (who, name), 'n': 1}]
        if w.you and not w.you['ended']:
            w.you['shots'] += 1
            w.you['lines'] += 2
            w.you['last'] = {'kind': 'severe', 'text': 'severe mark: marked by you (button)', 'frame': w.frame_now()}
        return 200, {'mark': 'button', 'severe': True,
                     'lines': ['severe mark (Severe mark)', 'saved in incidents\\' + name]}
    if path == '/api/mark':
        if not w.you or w.you['ended']:
            return 200, {'error': 'no game of yours is running'}
        w.you['shots'] += 1
        w.you['lines'] += 2
        w.you['last'] = {'kind': 'mark', 'text': 'marked by you', 'frame': w.frame_now()}
        return 200, {'ok': True, 'shot': 'shots\\%d-mark.png' % (w.frame_now() or 0)}
    if path == '/api/front':
        if not w.game or w.player != 'you':
            return 200, {'error': 'no game window of yours to bring to the front'}
        return 200, {'ok': True}
    which = path.rsplit('/', 1)[1]
    if which in ('battle', 'quick', 'ctw', 'menu'):
        player = b.get('player', 'agent')
        if player not in ('agent', 'you'):
            return 400, {'error': "player must be 'agent' or 'you'"}
        recording = b.get('recording', True)
        if not isinstance(recording, bool):
            return 400, {'error': 'recording must be true or false'}
        if not isinstance(b.get('steam', True), bool):
            return 400, {'error': 'steam must be true or false'}
    if which in ('end', 'restart', 'ctw', 'battle', 'quick', 'menu'):
        if w.busy:
            return 200, {'error': 'still busy with %s' % w.busy}
        if which != 'end' and w.online:
            return 200, {'error': 'refused in online mode'}
        if which == 'end' and not w.game:
            return 200, {'error': 'no game is running'}
        if which == 'restart' and not w.last_start:
            return 200, {'error': 'nothing to restart: this engine has not started a game yet'}
        if which == 'battle' and not isinstance(b.get('setup'), dict):
            return 200, {'error': 'the request must carry a setup'}
        # the switches each start sets (engine: battle.overrides' agent, default Hybrid, Matrix Vision on)
        agent = {'play': 'hybrid', 'sight': 'engine'}
        if which == 'battle':
            agent.update(b['setup'].get('agent') or {})
            if agent['play'] not in PLAY_NAMES or agent['sight'] not in ('insight', 'engine'):
                return 200, {'error': 'Agent: play must be wire, hybrid or lmh, sight insight or engine'}
        w.busy = which
        texts = {'end': 'Pressed End game: the game is stopped and closed. Do not start another unless asked.',
                 'restart': 'Pressed Restart game: the same match is starting again from the beginning.',
                 'ctw': 'Pressed Start a New CtW Game: a new Conquer the World campaign as the %s is starting.'
                        % (b.get('nation') or 'Americans'),
                 'battle': 'Pressed Start a New Battle: a new match is starting.',
                 'quick': 'Pressed Random Quick Match: a new random match is starting, roll 4242.',
                 'menu': 'Pressed Start the Game (Main Menu): the game is starting at the main menu; '
                         'Play-by-LMH until a battle starts.'}
        if which in ('battle', 'quick', 'ctw', 'menu') and player == 'you':
            w._say('The person started a game and is playing it themselves (You play). Hands off.', time.time(),
                   w.frame_now(), kind='you', live=True)
        else:
            w._say(texts[which], time.time(), w.frame_now(), kind=which, live=True)

        def done():
            w.busy = None
            if which == 'end':
                w.game = None
                w.players = None
                if w.you and not w.you['ended']:
                    w.you['ended'] = 'End pressed'
                    w.you['lines'] += 1
                w.menu_start = False
            else:
                players = w.players or [full_player(1, 'Agent Smith', 'Americans', you=True),
                                        full_player(2, 'Montezuma', 'Aztecs', score=900)]
                w._start_game(players=players, ctw=which == 'ctw')
                w.game['frame'] = 0
                w.frame0 = 0
                if which == 'restart':
                    if w.player == 'you':
                        w._start_you(w.recording)
                    return
                if player == 'you':
                    # a You start: the game's own window, no agent switches; CtW and Main Menu open at a menu
                    w._start_you(recording, playing=which in ('battle', 'quick'))
                    return
                w.player, w.you = 'agent', None
                w.play_mode, w.sight = agent['play'], agent['sight']
                w.menu_start = which == 'menu'
                if which == 'menu':
                    w.game['playing'] = False
                    w.play_mode = 'lmh'
        w.later(1.5, done)
        return 200, {'started': True}
    return 404, {'error': 'not found'}
