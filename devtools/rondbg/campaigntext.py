"""The campaign view in text: show, map, an act's reply, and the view Matrix Vision off allows.

Part of the campaign op (campaign.py). view_lines() is `campaign show` (and `wait`), map_lines() is `campaign map`,
result_lines() the reply after an act, all from the view (campaignmap.read_view). filtered_view() drops what the
player may not know with Matrix Vision off before the lines are made.
"""
from campaignplan import MODES, nation_of, node_name

# can_drop_army's answers (Atlas conquest.html#moving)
DROP_CODES = {
    1: 'moves there at the end of the turn', 2: 'attack set up', 0: 'moves are switched off now',
    -1: 'An army may only move to an adjacent territory', -2: 'An army may only attack an adjacent territory',
    -3: 'Only one army may attack per turn', -4: 'Only one army may occupy a territory',
    -5: 'An army may only make one move per turn.', -6: 'Fortified territories may not be attacked.',
    -7: 'not at war with the owner: the game asks to declare war', -8: 'a tribute truce: the game offers to break it',
    -9: 'This attack is currently unavailable',
    -10: 'Territories hit by nuclear missiles on this turn may not be invaded.',
}

# the first line of show, by phase (a window has its own)
PHASE_LINES = {
    'ended': 'the campaign has ended',
    'busy': 'the turn is being played: the other nations move (campaign wait)',
    'place': 'the game asks you to place new armies: campaign place TERRITORY (one of your own, without an army)',
    'remove': 'the game asks you to remove an army: campaign remove TERRITORY',
    'turn': 'your turn',
}


def army_line(view, army):
    """'  army 2 on Sonora: ready; next to ...': where one of your armies stands, what it does this turn, and the
    territories next to it (neighbour_text)."""
    where = node_name(view, army['node'])
    if army['attack'] >= 0:
        doing = 'attacks %s (%s): campaign fight starts the battle' % (
            node_name(view, army['attack']),
            nation_of(view, view['nodes'][army['attack']]['over']) if 0 <= army['attack'] < len(view['nodes']) else '?')
    elif army['move'] >= 0:
        doing = 'moves to %s at the end of the turn' % node_name(view, army['move'])
    elif army['moved']:
        doing = 'may not move this turn'
    else:
        doing = 'ready'
    near = view['near'].get(army['node'])
    out = '  army %d on %s: %s' % (army['piece'], where, doing)
    if near:
        out += '; next to ' + ', '.join(neighbour_text(view, n) for n in near if 0 <= n < len(view['nodes']))
    return out


def adjacent(view, t):
    """The territories linked to t, from the links read (a link goes both ways)."""
    return set(view['near'].get(t, [])) | {n for n, ns in view['near'].items() if t in ns}


def side_of(view, tribe):
    """A nation's side: its overlord when it is a vassal."""
    ld = view['leaders'][tribe] if 0 <= tribe < len(view['leaders']) else None
    return ld['vassal_of'] if ld and ld['vassal_of'] >= 0 else tribe


def support(view, t):
    """-> (your armies next to t, its side's armies on or next to t): the armies that would join a battle for t
    (ConquestNode::num_supporting_armies counts a side's armies in the territories linked to the battlefield). Only
    the armies in the view count, so with Matrix Vision off only those the map shows."""
    adj = adjacent(view, t)
    side = view['nodes'][t]['over']
    mine = sum(1 for a in view['armies'] if a['node'] in adj)
    theirs = sum(1 for a in view['others'] if side >= 0 and side_of(view, a['tribe']) == side
                 and (a['node'] == t or a['node'] in adj))
    return mine, theirs


def rewards(node, depot=True):
    """What a territory holds, in the territory box's order: ['rare resource Oil', 'bonus card Elephants',
    'wonder Colossus', 'tribute 50', 'supply depot', '2 nuclear missiles']. A rare resource or wonder of a later age
    says so (the box leaves it out until then)."""
    later = ' (a later age)'
    out = []
    if node.get('rare', -1) >= 0:
        out.append('rare resource %s%s' % (node.get('rare_name') or 'type %d' % node['rare'],
                                           '' if node.get('rare_avail', True) else later))
    if node.get('card'):
        out.append('bonus card ' + node['card'])
    if node.get('wonder', -1) >= 0 and (node.get('wonder_name') or 'wonder_avail' in node):
        out.append('wonder %s%s' % (node.get('wonder_name') or 'type %d' % node['wonder'],
                                    '' if node.get('wonder_avail', True) else later))
    if node.get('tribute', 0) > 0:
        out.append('tribute %d' % node['tribute'])
    if depot and node.get('depot'):
        out.append('supply depot')
    if node.get('nukes', 0) > 0:
        out.append('%d nuclear missile%s' % (node['nukes'], '' if node['nukes'] == 1 else 's'))
    return out


def neighbour_text(view, n):
    """'Sonora (Aztecs, strength 1; gains: tribute 50, supply depot; 2 of your armies next to it, 1 of theirs on or
    next to it)': what capturing it gains (the territory box's lines) and the armies that would join the battle."""
    node = view['nodes'][n]
    if node['over'] == view['me']:
        return '%s (yours%s)' % (node_name(view, n), ', supply depot' if node.get('depot') else '')
    parts = []
    gains = rewards(node)
    if gains:
        parts.append('gains: ' + ', '.join(gains))
    if node.get('eliminates'):
        parts.append('capturing it eliminates the %s' % nation_of(view, node['owner']))
    mine, theirs = support(view, n)
    fight = (['%d of your armies next to it' % mine] if mine else []) + \
        (['%d of theirs on or next to it' % theirs] if theirs else [])
    if fight:
        parts.append(', '.join(fight))
    return '%s (%s, strength %d%s%s)' % (node_name(view, n), nation_of(view, node['over']), node['level'],
                                        ', capital' if node['capital'] else '', ''.join('; ' + p for p in parts))


def view_lines(view, filtered=False, everything=False):
    """`campaign show`: the round, age and phase, the picking mode, a choice to make, your tribute and the prices, your
    armies, cards and territories, then the other nations that hold territory (one at peace with a single territory
    only with everything)."""
    if not view:
        return ['no campaign map is up (ctw starts a campaign)']
    me = view['leaders'][view['me']] if 0 <= view['me'] < len(view['leaders']) else {}
    lines = ['Conquer the World, round %s, %s Age: %s' % (
        view['round'], view['age'], ('a window is up: %s (%s)' % (view['window']['class'], view['window']['hint'])
                                     if view['phase'] == 'window' else PHASE_LINES[view['phase']]))]
    if view['picking'] >= 0 and view['phase'] not in ('place', 'remove'):
        lines.append('picking mode: %s (campaign click TERRITORY, or campaign cancel)' % MODES.get(view['picking'],
                                                                                              view['picking']))
    if view['teleport']:
        lines.append('a Teleport card waits for its army %d: campaign move %d TERRITORY' % (view['drag'], view['drag']))
    if view['choices']:
        lines.append('choices: ' + '; '.join('%d %s' % c for c in view['choices']) + ' (campaign pick N)')
    p = view['prices'] or {}
    lines.append('you: %s, tribute %s; a bonus card costs %s; building costs %s + %s a level' % (
        me.get('nation'), me.get('tribute'), p.get('card', '?'), p.get('build_base', '?'), p.get('build_step', '?')))
    lines.append('your armies (%d):' % len(view['armies']) if view['armies'] else 'your armies: none')
    lines += [army_line(view, a) for a in view['armies']]
    if view['hand']:
        lines.append('your cards: ' + '; '.join('%d %s%s%s' % (
            h['index'], h['name'], ' (strategic: campaign card %d TERRITORY)' % h['index'] if h['strategic'] else
            ' (battle)' if h['tactical'] else '', ' [chosen for the battle]' if h['selected'] else '')
            for h in view['hand']))
    own = [n for n in view['nodes'] if n['over'] == view['me']]
    lines.append('your territories (%d): %s' % (len(own), ', '.join('%s L%d%s%s%s' % (
        n['name'], n['level'], ' capital' if n['capital'] else '', ' wonder' if n['wonder'] >= 0 else '',
        ' supply depot' if n.get('depot') else '') for n in own)))
    for ld in view['leaders']:
        if ld['leader'] == view['me'] or not any(n['over'] == ld['leader'] for n in view['nodes']):
            continue
        held = [n for n in view['nodes'] if n['over'] == ld['leader']]
        if not everything and ld['stance'] == 'peace' and len(held) <= 1:
            continue
        armies = [a for a in view['others'] if a['tribe'] == ld['leader'] and (a['visible'] or not filtered)]
        lines.append('  %s (%s): %d territor%s%s, %d arm%s%s' % (
            ld['nation'], ld['stance'], len(held), 'y' if len(held) == 1 else 'ies',
            '' if filtered or ld['tribute'] is None else ', tribute %d' % ld['tribute'], len(armies),
            'y' if len(armies) == 1 else 'ies', ', vassal of %s' % nation_of(view, ld['vassal_of'])
            if ld['vassal_of'] >= 0 else ''))
    return lines


def map_lines(view, filtered=False, max_=200):
    """`campaign map`: every territory (up to max_) with its owner, level, army, holdings and neighbours."""
    lines = ['%d territories (number name: owner, level, army, next to)' % len(view['nodes'])]
    seen_armies = {a['node'] for a in view['armies']} | {a['node'] for a in view['others']
                                                         if a['visible'] or not filtered}
    for n in view['nodes'][:max_]:
        owner = 'yours' if n['over'] == view['me'] else nation_of(view, n['over'])
        lines.append('  %d %s: %s, L%d%s%s%s%s%s%s%s' % (
            n['node'], n['name'], owner, n['level'], ' capital' if n['capital'] else '',
            ' wonder' if n['wonder'] >= 0 else '', ' supply depot' if n.get('depot') else '',
            ' army' if n['node'] in seen_armies else '',
            '; holds: ' + ', '.join(rewards(n, depot=False)) if rewards(n, depot=False) else '',
            '; capturing it eliminates the %s' % nation_of(view, n['owner']) if n.get('eliminates') else '',
            '; next to ' + ', '.join(str(k) for k in view['near'].get(n['node'], []))
            if view['near'].get(n['node']) else ''))
    if len(view['nodes']) > max_:
        lines.append('  ... %d more (--max)' % (len(view['nodes']) - max_))
    return lines


def filtered_view(view):
    """The view as the player may know it with Matrix Vision off: the other nations' tribute and the armies the
    map does not show (ConquestPiece::visible clear) are dropped, and so is what the territory box leaves out (supply
    depots while the campaign hides them, a rare resource or wonder of a later age); ownership, levels, stances and
    the rest of the box stay (the map shows them)."""
    if not view:
        return view
    out = dict(view)
    hide = view.get('hide_depots')
    out['nodes'] = [dict(n, depot=bool(n.get('depot')) and not hide,
                         rare=n.get('rare', -1) if n.get('rare_avail', True) else -1,
                         wonder=n['wonder'] if n.get('wonder_avail', True) else -1) for n in view['nodes']]
    out['leaders'] = [ld if ld['leader'] == view['me'] else dict(ld, tribute=None) for ld in view['leaders']]
    out['others'] = [a for a in view['others'] if a['visible']]
    return out


def result_lines(verb, label, res, view_after):
    """The reply after an act: what was done, then what the game did (its own line when it refused)."""
    res = res or {}
    if res.get('error'):
        return ['%s: the game refused: %s' % (label, res['error'])], False
    lines = ['%s: done by the engine (no mouse)' % label]
    if verb in ('move', 'stay') and view_after:
        a = next((x for x in view_after['armies'] if x['piece'] == res.get('piece')), None)
        code = res.get('code')
        if a:
            lines.append(army_line(view_after, a).strip())
        if code is not None and code not in (1, 2) and verb == 'move' and a and a['move'] < 0 and a['attack'] < 0:
            lines.append('the game\'s answer: %s' % DROP_CODES.get(code, 'code %s' % code))
            return lines, False
    if res.get('wonder') is not None:
        lines.append('wonder type %d chosen' % res['wonder'])
    if res.get('window') == 'ConquestCardWin':
        lines.append('card %s %s' % (res.get('choice'), 'chosen for the battle' if res.get('chosen') else
                                     'back in the available list' if res.get('moved') else
                                     'did not move (the game refused it, or a window answered: modal)'))
    return lines, True
