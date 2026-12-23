"""The engine's POST routes (/api/*), as viewer.py answers them, from the canned world."""
import time

from fake.machine import USER
from fake.game_data import FPS, full_player

PLAY_LOCK_REASON = 'Play-by-LMH until a battle starts (a Main Menu start)'

PLAY_NAMES = {'wire': 'Play-by-Wire', 'hybrid': 'Hybrid', 'lmh': 'Play-by-LMH'}   # rules.PLAY_MODES


def engine_post(world, path, body):
    """The engine's POST routes (viewer.py), answered from the canned world; world is the page's world, body
    the request's parsed JSON object."""
    if path == '/api/say':
        text = str(body.get('text') or '').replace('\r\n', '\n').strip()[:2000]
        if not text:
            return 200, {'error': 'nothing to say'}
        mid = world._say(text, time.time(), world.frame_now(), live=True)

        def read():
            world.messages[mid]['read'] = time.time()
            world.push_engine('message-read', {'id': mid, 'read': round(time.time(), 3)})

        def answer():
            world.messages[mid]['answered'] = time.time()
            world.push_engine('action', {'t': round(time.time(), 3), 'frame': world.frame_now(), 'source': 'mcp',
                                     'op': 'reply', 'args': {'text': 'Got it.', 'to': [mid]}, 'result': {}, 'ms': 2})
            world.push_engine('message-answered', {'ids': [mid], 'answered': round(time.time(), 3)})
        world.later(1.2, read)
        world.later(2.6, answer)
        return 200, {'id': mid, 'lines': ['MESSAGE FROM THE USER #%d (viewer): %s' % (mid, text)]}
    if path == '/api/plan':
        hold = body.get('hold')
        if not isinstance(hold, bool):
            return 400, {'error': 'the request must be JSON {"hold": true | false}'}
        if not world.plan:
            return 200, {'error': 'there are no standing orders'}
        world.plan.update(held=hold, by_person=hold)
        world._say('Pressed Hold: the user stopped the standing orders.' if hold else
                   'Pressed Go on: the user released the standing orders.', time.time(), world.frame_now(),
                   kind='hold' if hold else 'go_on', live=True)
        return 200, {'plan': dict(world.plan)}
    if path == '/api/control':
        g = world.game
        action = body.get('action')
        if not g or not g['playing']:
            return 200, {'error': 'no match is playing'}
        if g['mp'] or world.online:
            return 200, {'error': 'refused in multiplayer: every player\'s game must keep the same pace'}
        if action == 'toggle':
            action = 'resume' if g['paused'] else 'pause'
        if action in ('pause', 'resume'):
            g['frame'] = world.frame_now()
            world.frame0, world.t_game = g['frame'], time.time()
            g['paused'] = action == 'pause'
            world._say('Pressed Pause: the user paused the match.' if action == 'pause' else
                   'Pressed Play: the user resumed the match. Play on.', time.time(), g['frame'], kind=action,
                   live=True)
        elif action in ('slower', 'faster'):
            g['speed'] = max(0, min(3, g['speed'] + (1 if action == 'faster' else -1)))
            world._say('Pressed %s: the user set the game speed. Keep the speed they set.' % action.title(),
                   time.time(), g['frame'], kind='speed', live=True)
        else:
            return 200, {'error': 'unknown play control %r' % action}
        return 200, {'done': action, 'paused': g['paused'], 'speed': g['speed']}
    if path == '/api/playmode':
        mode = body.get('mode')
        if mode not in PLAY_NAMES:
            return 200, {'error': 'play mode must be one of wire, hybrid, lmh'}
        if world.player == 'you':
            return 200, {'error': 'the person is playing: the agent switches do not apply'}
        if world.play_locked() and mode != 'lmh':
            return 200, {'error': PLAY_LOCK_REASON}
        if mode != world.play_mode:
            world.play_mode = mode
            world._say('Switched to %s.' % PLAY_NAMES[mode], time.time(),
                   world.frame_now(), kind='playmode', live=True)
        return 200, {'play_mode': mode, 'name': PLAY_NAMES[mode]}
    if path == '/api/knowledge':
        sight = body.get('sight')
        if sight not in ('insight', 'engine'):
            return 200, {'error': 'sight must be one of insight, engine'}
        if sight != world.sight:
            world.sight = sight
            world._say('Turned Matrix Vision %s.' % ('off' if sight == 'insight' else 'on'), time.time(),
                   world.frame_now(), kind='sight', live=True)
        return 200, {'sight': sight, 'name': 'Matrix Vision ' + ('off' if sight == 'insight' else 'on')}
    if path == '/api/revived':
        on, action, bye = body.get('on'), body.get('action'), body.get('goodbye', '')
        if not isinstance(on, bool) or action not in ('write', 'restart') or not isinstance(bye, (str, type(None))):
            return 400, {'error': 'the request must be JSON {"on": true | false, "action": "write" | "restart"}'}
        if not world.revived['available']:
            return 200, {'error': world.revived['reason'] or 'RON Revived is not installed as a plugin'}
        if action == 'restart' and not world.game:
            return 200, {'error': 'no game is running: Apply writes the setting for the next start'}
        if world.busy:
            return 200, {'error': 'still busy with %s' % world.busy}
        changed = world.revived['on'] != on
        world.revived['on'] = on
        word = 'on' if on else 'off'
        if action == 'restart':
            world.revived_loaded = on
            world._say('Pressed Apply & Restart: RoN: Revived is turned %s and the game restarts.' % word, time.time(),
                   world.frame_now(), kind='revived', live=True)
            return 200, {'plugin': 'RON Revived', 'on': on, 'changed': changed, 'action': action, 'started': 'revived'}
        world._say('The person turned RoN: Revived %s for the next start (plugins\\load-order.txt).' % word,
                   time.time(), world.frame_now() if world.game else 0, kind='revived', live=True)
        return 200, {'plugin': 'RON Revived', 'on': on, 'changed': changed, 'action': action}
    if path == '/api/screenshot':
        if not world.game:
            return 200, {'error': 'no game is running'}
        return 200, {'path': USER + '\\Pictures\\RoN-RV-Debugger\\viewer-0001.png', 'width': 1280, 'height': 720,
                     'game_frame': world.frame_now()}
    if path == '/api/mark' and body.get('severe') is True:
        # the severe mark (the You card, the debug status in the agent's games): an incident of its own
        if not world.game or not world.debug:
            return 200, {'error': 'no game is being recorded'}
        d = world.debug
        d['severe'] += 1
        d['problems'] += 1
        at = '%02d:%02d' % divmod((world.frame_now() or 0) // FPS, 60)
        name = '%02d-%s-mark' % (d['severe'], at.replace(':', '.'))
        who = 'you (button)' if world.player == 'you' else 'the person (button)'
        d['last'] = {'kind': 'mark', 'text': 'severe mark: marked by ' + who, 'at': at,
                     'folder': d['folder'] + '\\incidents\\' + name}
        d['recent'] = (d.get('recent') or [])[-4:] + [
            {'at': at, 'kind': 'severe', 'text': 'severe mark: marked by %s -> incidents\\%s' % (who, name), 'n': 1}]
        if world.you and not world.you['ended']:
            world.you['shots'] += 1
            world.you['lines'] += 2
            world.you['last'] = {'kind': 'severe', 'text': 'severe mark: marked by you (button)',
                                 'frame': world.frame_now()}
        return 200, {'mark': 'button', 'severe': True,
                     'lines': ['severe mark (Severe mark)', 'saved in incidents\\' + name]}
    if path == '/api/mark':
        if not world.you or world.you['ended']:
            return 200, {'error': 'no game of yours is running'}
        world.you['shots'] += 1
        world.you['lines'] += 2
        world.you['last'] = {'kind': 'mark', 'text': 'marked by you', 'frame': world.frame_now()}
        return 200, {'ok': True, 'shot': 'shots\\%d-mark.png' % (world.frame_now() or 0)}
    if path == '/api/front':
        if not world.game or world.player != 'you':
            return 200, {'error': 'no game window of yours to bring to the front'}
        return 200, {'ok': True}
    which = path.rsplit('/', 1)[1]
    if which in ('battle', 'quick', 'ctw', 'menu'):
        player = body.get('player', 'agent')
        if player not in ('agent', 'you'):
            return 400, {'error': "player must be 'agent' or 'you'"}
        recording = body.get('recording', True)
        if not isinstance(recording, bool):
            return 400, {'error': 'recording must be true or false'}
        if not isinstance(body.get('steam', True), bool):
            return 400, {'error': 'steam must be true or false'}
    if which in ('end', 'restart', 'ctw', 'battle', 'quick', 'menu'):
        if world.busy:
            return 200, {'error': 'still busy with %s' % world.busy}
        if which != 'end' and world.online:
            return 200, {'error': 'refused in online mode'}
        if which == 'end' and not world.game:
            return 200, {'error': 'no game is running'}
        if which == 'restart' and not world.last_start:
            return 200, {'error': 'nothing to restart: this engine has not started a game yet'}
        if which == 'battle' and not isinstance(body.get('setup'), dict):
            return 200, {'error': 'the request must carry a setup'}
        # the switches each start sets (engine: battle.overrides' agent, default Hybrid, Matrix Vision on)
        agent = {'play': 'hybrid', 'sight': 'engine'}
        if which == 'battle':
            agent.update(body['setup'].get('agent') or {})
            if agent['play'] not in PLAY_NAMES or agent['sight'] not in ('insight', 'engine'):
                return 200, {'error': 'Agent: play must be wire, hybrid or lmh, sight insight or engine'}
        world.busy = which
        texts = {'end': 'Pressed End game: the game is stopped and closed. Do not start another unless asked.',
                 'restart': 'Pressed Restart game: the same match is starting again from the beginning.',
                 'ctw': 'Pressed Start a New CtW Game: a new Conquer the World campaign as the %s is starting.'
                        % (body.get('nation') or 'Americans'),
                 'battle': 'Pressed Start a New Battle: a new match is starting.',
                 'quick': 'Pressed Random Quick Match: a new random match is starting, roll 4242.',
                 'menu': 'Pressed Start the Game (Main Menu): the game is starting at the main menu; '
                         'Play-by-LMH until a battle starts.'}
        if which in ('battle', 'quick', 'ctw', 'menu') and player == 'you':
            world._say('The person started a game and is playing it themselves (You play). Hands off.', time.time(),
                   world.frame_now(), kind='you', live=True)
        else:
            world._say(texts[which], time.time(), world.frame_now(), kind=which, live=True)

        def done():
            world.busy = None
            if which == 'end':
                world.game = None
                world.players = None
                if world.you and not world.you['ended']:
                    world.you['ended'] = 'End pressed'
                    world.you['lines'] += 1
                world.menu_start = False
            else:
                players = world.players or [full_player(1, 'Agent Smith', 'Americans', you=True),
                                        full_player(2, 'Montezuma', 'Aztecs', score=900)]
                world._start_game(players=players, ctw=which == 'ctw')
                world.game['frame'] = 0
                world.frame0 = 0
                if which == 'restart':
                    if world.player == 'you':
                        world._start_you(world.recording)
                    return
                if player == 'you':
                    # a You start: the game's own window, no agent switches; CtW and Main Menu open at a menu
                    world._start_you(recording, playing=which in ('battle', 'quick'))
                    return
                world.player, world.you = 'agent', None
                world.play_mode, world.sight = agent['play'], agent['sight']
                world.menu_start = which == 'menu'
                if which == 'menu':
                    world.game['playing'] = False
                    world.play_mode = 'lmh'
        world.later(1.5, done)
        return 200, {'started': True}
    return 404, {'error': 'not found'}
