"""An act verb and its words -> the deferred call, with the checks a player meets (names to indices, whose turn).

Part of the campaign op (campaign.py). plan() takes the view (campaignmap.read_view) and either returns what to run
(a deferred call of hooks/campaign.js by its kind and arguments, or 'press' for a panel button) or raises with the
one line a player would meet instead: not your turn, a window over the map, an army that may not move, too little
tribute, a stance the offer needs. Territories, armies, nations and cards are named by number or by name (exact,
then the start, then a part).
"""

# the picking modes (ConquestWin's picking field, W_PICKING): what the map waits for while one is on
MODES = {0: 'playing a card', 1: 'placing new armies', 2: 'building', 3: 'buying a territory', 4: 'buying a vassal',
         5: 'peace or alliance', 6: 'declaring war', 7: 'removing an army', 8: 'negotiating', 9: 'placing a nuke',
         10: 'targeting nukes'}

ACT_VERBS = ('move', 'stay', 'end', 'fight', 'place', 'remove', 'click', 'build', 'buy', 'vassal', 'peace', 'ally',
             'war', 'negotiate', 'card', 'buy-card', 'pick', 'cancel')
VERBS = ('show', 'map', 'wait') + ACT_VERBS
# diplomacy verbs: the diplomacy window's button that turns the picking mode on, the mode, the stance they need
DIPLO = {'buy': ('territory', 3), 'vassal': ('vassal', 4), 'peace': ('peace', 5), 'ally': ('peace', 5),
         'war': ('war', 6), 'negotiate': ('negotiate', 8)}


# -- names to indices --------------------------------------------------------------------------------------------------
def _match(items, word, key):
    """The one item whose key matches word: exact, then the start, then a part; None when none does, ValueError
    when several do."""
    w = str(word).strip().lower()
    for test in (lambda s: s == w, lambda s: s.startswith(w), lambda s: w in s):
        hit = [it for it in items if test((key(it) or '').lower())]
        if len(hit) == 1:
            return hit[0]
        if len(hit) > 1:
            raise ValueError('%r matches %d: %s' % (word, len(hit), ', '.join(key(h) for h in hit[:8])))
    return None


def find_node(view, word):
    """A territory by its number or name (exact, then the start, then a part)."""
    if word is None or str(word).strip() == '':
        raise ValueError('name the territory (its name or number, as campaign map lists them)')
    w = str(word).strip()
    if w.lstrip('-').isdigit():
        i = int(w)
        if 0 <= i < len(view['nodes']):
            return view['nodes'][i]
        raise ValueError('no territory %d (the map has %d)' % (i, len(view['nodes'])))
    hit = _match(view['nodes'], w, lambda n: n['name'])
    if not hit:
        raise ValueError('no territory named %r (campaign map lists them)' % w)
    return hit


def find_army(view, word):
    """One of your armies by its number (as campaign lists them) or the territory it stands on."""
    if word is None or str(word).strip() == '':
        raise ValueError('name the army: its number or the territory it stands on (campaign lists them)')
    w = str(word).strip()
    if w.isdigit():
        hit = [a for a in view['armies'] if a['piece'] == int(w)]
        if hit:
            return hit[0]
        raise ValueError('you have no army %s (%s)' % (w, ', '.join(str(a['piece']) for a in view['armies']) or 'none'))
    node = find_node(view, w)
    hit = [a for a in view['armies'] if a['node'] == node['node']]
    if not hit:
        raise ValueError('none of your armies stands on %s' % node['name'])
    return hit[0]


def find_nation(view, word):
    """Another nation (its leader record) by name, or the nation holding a named territory."""
    if word is None or str(word).strip() == '':
        raise ValueError('name the nation')
    others = [ld for ld in view['leaders'] if ld['leader'] != view['me']]
    hit = _match(others, word, lambda ld: ld['nation'])
    if hit:
        return hit
    try:
        node = find_node(view, word)
    except ValueError:
        raise ValueError('no nation named %r in this campaign' % word) from None
    if node['over'] < 0:
        raise ValueError('%s belongs to no nation (barbarians)' % node['name'])
    if node['over'] == view['me']:
        raise ValueError('%s is yours' % node['name'])
    return view['leaders'][node['over']]


def find_card(view, word):
    """A card in your hand by its number or name."""
    if word is None or str(word).strip() == '':
        raise ValueError('name the card: its number in your hand or its name (campaign lists them)')
    w = str(word).strip()
    if w.isdigit():
        hit = [h for h in view['hand'] if h['index'] == int(w)]
        if hit:
            return hit[0]
        raise ValueError('no card %s in your hand (you hold %d)' % (w, len(view['hand'])))
    hit = _match(view['hand'], w, lambda h: h['name'])
    if not hit:
        raise ValueError('no card named %r in your hand' % w)
    return hit


def node_name(view, i):
    """Territory i's name, '-' for none."""
    return view['nodes'][i]['name'] if 0 <= i < len(view['nodes']) else '-'


def nation_of(view, i):
    """Leader i's nation, 'barbarians' for none."""
    return view['leaders'][i]['nation'] if 0 <= i < len(view['leaders']) else 'barbarians'


# -- planning: the checks a player would meet, before the round trip ---------------------------------------------------
def _need_turn(view, what):
    """Raise with the reason when what (the act) cannot be done now: the campaign ended, a window is up, the other
    nations move, the game asks for an army, or a picking mode is on."""
    p = view['phase']
    if p == 'ended':
        raise RuntimeError('the campaign has ended')
    if p == 'window':
        raise RuntimeError('%s waits: a window is up over the map (%s): %s' % (what, view['window']['class'],
                                                                              view['window']['hint']))
    if p == 'busy':
        raise RuntimeError('%s waits: the turn is being played (the other nations move): campaign wait' % what)
    if p in ('place', 'remove'):
        raise RuntimeError('%s waits: the game asks you to %s an army first (campaign %s TERRITORY)' % (what, p, p))
    if view['picking'] >= 0:
        raise RuntimeError('%s waits: %s is on (campaign cancel leaves it)' % (what, MODES.get(view['picking'],
                                                                                              'a picking mode')))


def plan(verb, what, to, view):
    """-> {'kind': deferred kind or 'press', 'args': ..., 'label': ...} for an act verb; raises with the one line a
    player would meet instead. what / to: the words after the verb (army, card, choice / territory, nation)."""
    verb = (verb or '').lower()
    if verb not in ACT_VERBS:
        raise ValueError('unknown campaign verb %r: %s' % (verb, ', '.join(VERBS)))
    if verb == 'move':
        _need_turn(view, 'the move')
        if to is None:
            raise ValueError('campaign move ARMY TERRITORY: name where it goes')
        army = find_army(view, what)
        if view['drag'] >= 0 and view['drag'] != army['piece']:
            raise RuntimeError('a Teleport card waits for army %d: move that army' % view['drag']
                               if view['teleport'] else
                               'army %d is picked up: campaign cancel puts it back' % view['drag'])
        if army['moved'] and not army['dragging']:
            raise RuntimeError('army %d may not move this turn: armies gained during the current turn, or that '
                               'performed an overrun, may not move or support' % army['piece'])
        dest = find_node(view, to)
        return {'kind': 'ctw_move', 'args': {'piece': army['piece'], 'node': dest['node']},
                'label': 'army %d (%s) to %s' % (army['piece'], node_name(view, army['node']), dest['name'])}
    if verb == 'stay':
        _need_turn(view, 'the change')
        army = find_army(view, what)
        if army['move'] < 0 and army['attack'] < 0:
            raise RuntimeError('army %d has no move or attack to take back' % army['piece'])
        return {'kind': 'ctw_move', 'args': {'piece': army['piece'], 'node': army['node']},
                'label': 'army %d stays on %s' % (army['piece'], node_name(view, army['node']))}
    if verb in ('end', 'fight'):
        _need_turn(view, 'the turn' if verb == 'end' else 'the battle')
        attack = view['arrow'][0] >= 0 and view['arrow'][1] >= 0
        if verb == 'end' and attack:
            raise RuntimeError('an attack is chosen, so Next Turn would start the battle: campaign fight starts it, '
                               'campaign stay ARMY takes it back')
        if verb == 'fight' and not attack:
            raise RuntimeError('no attack is chosen: campaign move ARMY ENEMY_TERRITORY sets one up')
        return {'kind': 'press', 'button': 'start_button',
                'label': 'Next Turn (end the turn)' if verb == 'end' else 'Start (the battle)'}
    if verb == 'buy-card':
        _need_turn(view, 'the purchase')
        price = (view['prices'] or {}).get('card')
        me = view['leaders'][view['me']] if 0 <= view['me'] < len(view['leaders']) else {}
        if price is not None and me.get('tribute', 0) < price:
            raise RuntimeError('a card costs %d tribute; you have %d' % (price, me.get('tribute', 0)))
        return {'kind': 'press', 'button': 'random_card', 'label': 'buy a bonus card (%s tribute)' % price}
    if verb in ('place', 'remove'):
        mode = 1 if verb == 'place' else 7
        if view['phase'] == 'window':
            _need_turn(view, 'the %s' % verb)
        if view['picking'] != mode:
            raise RuntimeError('the game is not asking to %s an army now' % verb)
        node = find_node(view, to if to is not None else what)
        return {'kind': 'ctw_click', 'args': {'mode': mode, 'node': node['node']},
                'label': '%s an army on %s' % (verb, node['name'])}
    if verb == 'click':
        if view['phase'] == 'window':
            _need_turn(view, 'the click')
        if view['picking'] < 0:
            raise RuntimeError('no picking mode is on: nothing asks for a territory')
        node = find_node(view, to if to is not None else what)
        return {'kind': 'ctw_click', 'args': {'mode': view['picking'], 'node': node['node']},
                'label': 'territory %s (%s)' % (node['name'], MODES.get(view['picking'], 'mode %d' % view['picking']))}
    if verb == 'build':
        if not (view['picking'] == 2 and view['phase'] == 'turn'):
            _need_turn(view, 'the build')
        node = find_node(view, to if to is not None else what)
        if node['over'] != view['me']:
            raise RuntimeError('You may only upgrade your own territories.')
        p = view['prices'] or {}
        if 'build_base' in p:
            cost = p['build_base'] + p['build_step'] * node['level']
            have = view['leaders'][view['me']]['tribute']
            if have < cost:
                raise RuntimeError("You do not have enough Tribute to upgrade this territory's strength.  You need "
                                   '%d Tribute (you have %d).' % (cost, have))
        return {'kind': 'ctw_click', 'args': {'enter': 'build', 'mode': 2, 'node': node['node']},
                'label': 'build in %s (level %d)' % (node['name'], node['level'])}
    if verb in DIPLO:
        _need_turn(view, 'the offer')
        button, mode = DIPLO[verb]
        if verb == 'buy':
            node = find_node(view, to if to is not None else what)
            if node['over'] == view['me']:
                raise RuntimeError('%s is already yours' % node['name'])
            return {'kind': 'ctw_click', 'args': {'enter': button, 'mode': mode, 'node': node['node']},
                    'label': 'offer to buy %s from the %s' % (node['name'], nation_of(view, node['over']))}
        if verb == 'negotiate' and view['no_negotiation']:
            raise RuntimeError("this campaign has no negotiation (the diplomacy window's Negotiate button is disabled)")
        ld = find_nation(view, to if to is not None else what)
        stance = ld.get('stance')
        if verb == 'peace' and stance != 'war':
            raise RuntimeError('you are not at war with the %s (%s): ally offers an alliance' % (ld['nation'], stance))
        if verb == 'ally' and stance != 'peace':
            raise RuntimeError('an alliance needs peace with the %s first (now %s)' % (ld['nation'], stance))
        if verb == 'war' and stance == 'war':
            raise RuntimeError('you are already at war with the %s' % ld['nation'])
        return {'kind': 'ctw_click', 'args': {'enter': button, 'mode': mode, 'nation': ld['leader']},
                'label': '%s: the %s' % ({'vassal': 'offer to make a vassal of', 'peace': 'offer peace to',
                                          'ally': 'offer an alliance to', 'war': 'declare war on',
                                          'negotiate': 'negotiate with'}[verb], ld['nation'])}
    if verb == 'card':
        if not (view['picking'] == 0 and view['phase'] == 'turn'):
            _need_turn(view, 'the card')
        card = find_card(view, what)
        if card['strategic'] is False:
            raise RuntimeError('%s is not a strategic card: it is played in a battle (the cards window before '
                               'one: campaign pick)' % card['name'])
        node = find_node(view, to)
        return {'kind': 'ctw_card', 'args': {'card': card['index'], 'node': node['node']},
                'label': 'play %s on %s' % (card['name'], node['name'])}
    if verb == 'pick':
        win = view['window']
        if not win or win['class'] not in ('ConquestPickCardWin', 'ConquestWonderWin', 'ConquestCardWin'):
            raise RuntimeError('no choice to make: campaign pick answers the card purchase, the wonder and the '
                               'battle cards windows%s' % (' (up now: %s)' % win['class'] if win else ''))
        choices = view['choices'] or []
        if win['class'] == 'ConquestWonderWin' and not choices:
            # ConquestWonderWin::init fills the list (ConquestGame::find_available_wonders); empty, the game greys OK
            raise ValueError('no wonder to choose: the game found none available here (its OK is greyed out); '
                             'modal --press cancel closes the window and plays no card')
        w = str(what if what is not None else '').strip()
        if w.isdigit():
            n = int(w)
            if win['class'] == 'ConquestWonderWin' and not 0 <= n < len(choices):
                raise ValueError('choose a wonder 0..%d' % (len(choices) - 1))
            hit = next((c for c in choices if c[0] == n), None) if win['class'] == 'ConquestCardWin' else (
                choices[n] if 0 <= n < len(choices) else None)
            if hit is None:
                raise ValueError('no choice %d: %s' % (n, '; '.join('%d %s' % c for c in choices)))
        else:
            hit = _match(choices, w, lambda c: c[1]) if w else None
            if not hit:
                raise ValueError('choose one of: %s' % '; '.join('%d %s' % c for c in choices))
        return {'kind': 'ctw_pick', 'args': {'choice': hit[0]}, 'label': 'choose %s' % hit[1],
                'pause': win['class'] == 'ConquestCardWin'}
    # cancel
    if view['phase'] == 'window':
        _need_turn(view, 'the cancel')
    return {'kind': 'ctw_cancel', 'args': {}, 'label': 'cancel (the right click)'}
