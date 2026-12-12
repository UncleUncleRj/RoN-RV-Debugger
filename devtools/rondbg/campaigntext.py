"""The campaign view in text: show, map, an act's reply, and the view Matrix Vision off allows."""
from campaignplan import MODES, nation_of, node_name

# can_drop_army's answers (Atlas conquest.html#moving)
DROP_CODES = {
    1: 'moves there at the end of the turn', 2: 'attack set up', 0: 'moves are switched off now',
    -1: 'An army may only move to an adjacent territory', -2: 'An army may only attack an adjacent territory',
    -3: 'Only one army may attack per turn', -4: 'Only one army may occupy a territory',
    -5: 'An army may only make one move per turn.', -6: 'Fortified territories may not be attacked.',
    -7: 'not at war with the owner: the game asks to declare war', -8: 'a tribute truce: the game offers to break it',
    -9: 'This attack is currently unavailable', -10: 'Territories hit by nuclear missiles on this turn may not be invaded.',
}

PHASE_LINES = {
    'ended': 'the campaign has ended',
    'busy': 'the turn is being played: the other nations move (campaign wait)',
    'place': 'the game asks you to place new armies: campaign place TERRITORY (one of your own, without an army)',
    'remove': 'the game asks you to remove an army: campaign remove TERRITORY',
    'turn': 'your turn',
}


def army_line(v, a):
    where = node_name(v, a['node'])
    if a['attack'] >= 0:
        doing = 'attacks %s (%s): campaign fight starts the battle' % (node_name(v, a['attack']),
                                                                      nation_of(v, v['nodes'][a['attack']]['over'])
                                                                      if 0 <= a['attack'] < len(v['nodes']) else '?')
    elif a['move'] >= 0:
        doing = 'moves to %s at the end of the turn' % node_name(v, a['move'])
    elif a['moved']:
        doing = 'may not move this turn'
    else:
        doing = 'ready'
    near = v['near'].get(a['node'])
    out = '  army %d on %s: %s' % (a['piece'], where, doing)
    if near:
        out += '; next to ' + ', '.join(neighbour_text(v, n) for n in near if 0 <= n < len(v['nodes']))
    return out


def adjacent(v, t):
    """The territories linked to t, from the links read (a link goes both ways)."""
    return set(v['near'].get(t, [])) | {n for n, ns in v['near'].items() if t in ns}


def side_of(v, tribe):
    """A nation's side: its overlord when it is a vassal."""
    ld = v['leaders'][tribe] if 0 <= tribe < len(v['leaders']) else None
    return ld['vassal_of'] if ld and ld['vassal_of'] >= 0 else tribe


def support(v, t):
    """-> (your armies next to t, its side's armies on or next to t): the armies that would join a battle for t
    (ConquestNode::num_supporting_armies counts a side's armies in the territories linked to the battlefield). Only
    the armies in the view count, so with Matrix Vision off only those the map shows."""
    adj = adjacent(v, t)
    side = v['nodes'][t]['over']
    mine = sum(1 for a in v['armies'] if a['node'] in adj)
    theirs = sum(1 for a in v['others'] if side >= 0 and side_of(v, a['tribe']) == side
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


def neighbour_text(v, n):
    """'Sonora (Aztecs, strength 1; gains: tribute 50, supply depot; 2 of your armies next to it, 1 of theirs on or
    next to it)': what capturing it gains (the territory box's lines) and the armies that would join the battle."""
    node = v['nodes'][n]
    if node['over'] == v['me']:
        return '%s (yours%s)' % (node_name(v, n), ', supply depot' if node.get('depot') else '')
    parts = []
    gains = rewards(node)
    if gains:
        parts.append('gains: ' + ', '.join(gains))
    if node.get('eliminates'):
        parts.append('capturing it eliminates the %s' % nation_of(v, node['owner']))
    mine, theirs = support(v, n)
    fight = (['%d of your armies next to it' % mine] if mine else []) + \
        (['%d of theirs on or next to it' % theirs] if theirs else [])
    if fight:
        parts.append(', '.join(fight))
    return '%s (%s, strength %d%s%s)' % (node_name(v, n), nation_of(v, node['over']), node['level'],
                                        ', capital' if node['capital'] else '', ''.join('; ' + p for p in parts))


def view_lines(v, filtered=False, everything=False):
    if not v:
        return ['no campaign map is up (ctw starts a campaign)']
    me = v['leaders'][v['me']] if 0 <= v['me'] < len(v['leaders']) else {}
    lines = ['Conquer the World, round %s, %s Age: %s' % (
        v['round'], v['age'], ('a window is up: %s (%s)' % (v['window']['class'], v['window']['hint'])
                               if v['phase'] == 'window' else PHASE_LINES[v['phase']]))]
    if v['picking'] >= 0 and v['phase'] not in ('place', 'remove'):
        lines.append('picking mode: %s (campaign click TERRITORY, or campaign cancel)' % MODES.get(v['picking'],
                                                                                              v['picking']))
    if v['teleport']:
        lines.append('a Teleport card waits for its army %d: campaign move %d TERRITORY' % (v['drag'], v['drag']))
    if v['choices']:
        lines.append('choices: ' + '; '.join('%d %s' % c for c in v['choices']) + ' (campaign pick N)')
    p = v['prices'] or {}
    lines.append('you: %s, tribute %s; a bonus card costs %s; building costs %s + %s a level' % (
        me.get('nation'), me.get('tribute'), p.get('card', '?'), p.get('build_base', '?'), p.get('build_step', '?')))
    lines.append('your armies (%d):' % len(v['armies']) if v['armies'] else 'your armies: none')
    lines += [army_line(v, a) for a in v['armies']]
    if v['hand']:
        lines.append('your cards: ' + '; '.join('%d %s%s%s' % (
            h['index'], h['name'], ' (strategic: campaign card %d TERRITORY)' % h['index'] if h['strategic'] else
            ' (battle)' if h['tactical'] else '', ' [chosen for the battle]' if h['selected'] else '')
            for h in v['hand']))
    own = [n for n in v['nodes'] if n['over'] == v['me']]
    lines.append('your territories (%d): %s' % (len(own), ', '.join('%s L%d%s%s%s' % (
        n['name'], n['level'], ' capital' if n['capital'] else '', ' wonder' if n['wonder'] >= 0 else '',
        ' supply depot' if n.get('depot') else '') for n in own)))
    for ld in v['leaders']:
        if ld['leader'] == v['me'] or not any(n['over'] == ld['leader'] for n in v['nodes']):
            continue
        held = [n for n in v['nodes'] if n['over'] == ld['leader']]
        if not everything and ld['stance'] == 'peace' and len(held) <= 1:
            continue
        armies = [a for a in v['others'] if a['tribe'] == ld['leader'] and (a['visible'] or not filtered)]
        lines.append('  %s (%s): %d territor%s%s, %d arm%s%s' % (
            ld['nation'], ld['stance'], len(held), 'y' if len(held) == 1 else 'ies',
            '' if filtered or ld['tribute'] is None else ', tribute %d' % ld['tribute'], len(armies),
            'y' if len(armies) == 1 else 'ies', ', vassal of %s' % nation_of(v, ld['vassal_of'])
            if ld['vassal_of'] >= 0 else ''))
    return lines


def map_lines(v, filtered=False, max_=200):
    lines = ['%d territories (number name: owner, level, army, next to)' % len(v['nodes'])]
    seen_armies = {a['node'] for a in v['armies']} | {a['node'] for a in v['others'] if a['visible'] or not filtered}
    for n in v['nodes'][:max_]:
        owner = 'yours' if n['over'] == v['me'] else nation_of(v, n['over'])
        lines.append('  %d %s: %s, L%d%s%s%s%s%s%s%s' % (
            n['node'], n['name'], owner, n['level'], ' capital' if n['capital'] else '',
            ' wonder' if n['wonder'] >= 0 else '', ' supply depot' if n.get('depot') else '',
            ' army' if n['node'] in seen_armies else '',
            '; holds: ' + ', '.join(rewards(n, depot=False)) if rewards(n, depot=False) else '',
            '; capturing it eliminates the %s' % nation_of(v, n['owner']) if n.get('eliminates') else '',
            '; next to ' + ', '.join(str(k) for k in v['near'].get(n['node'], [])) if v['near'].get(n['node']) else ''))
    if len(v['nodes']) > max_:
        lines.append('  ... %d more (--max)' % (len(v['nodes']) - max_))
    return lines


def filtered_view(v):
    """The view as the player may know it with Matrix Vision off: the other nations' tribute and the armies the
    map does not show (ConquestPiece::visible clear) are dropped, and so is what the territory box leaves out (supply
    depots while the campaign hides them, a rare resource or wonder of a later age); ownership, levels, stances and
    the rest of the box stay (the map shows them)."""
    if not v:
        return v
    out = dict(v)
    hide = v.get('hide_depots')
    out['nodes'] = [dict(n, depot=bool(n.get('depot')) and not hide,
                         rare=n.get('rare', -1) if n.get('rare_avail', True) else -1,
                         wonder=n['wonder'] if n.get('wonder_avail', True) else -1) for n in v['nodes']]
    out['leaders'] = [ld if ld['leader'] == v['me'] else dict(ld, tribute=None) for ld in v['leaders']]
    out['others'] = [a for a in v['others'] if a['visible']]
    return out


def result_lines(verb, label, res, v_after):
    """The reply after an act: what was done, then what the game did (its own line when it refused)."""
    res = res or {}
    if res.get('error'):
        return ['%s: the game refused: %s' % (label, res['error'])], False
    lines = ['%s: done by the engine (no mouse)' % label]
    if verb in ('move', 'stay') and v_after:
        a = next((x for x in v_after['armies'] if x['piece'] == res.get('piece')), None)
        code = res.get('code')
        if a:
            lines.append(army_line(v_after, a).strip())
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
