"""match.txt: the match and its players (docs/debug-sessions.md, the incident folder), written into every incident
from Daemon.match_text.

- The type of game: gamekind.describe (as the toolbar shows it).
- Every setup option: GameInfo::data, one byte per option in autostart.ini's key order (Atlas devtools.html
  #autostart), each byte an index into the list the game writes into autostart.ini's [OPTIONS] in its own language
  (gamekind.option_lists). Players is counted from 0; the ending age is stored plus one.
- Each player: the Players strip's rows (PlayerOps.players; shared_view in multiplayer, so nothing hidden is read) with
  the setup's team (GameInfo::player[].team, rise.pdb Player::team: 0-3 teams 1-4, 8 none). The colour is the
  leader index (Player::who, the colour slot that also numbers the players). Who controls a seat: the local seat
  (the row marked 'you', console.play's Player::who) is the agent in an agent game and the person in a You game;
  another seat with the human flag (leader flags bit 2) is another human; the rest are computers at the setup's
  difficulty (LeaderData::get_diff answers the setup's difficulty byte unless a per-player one is set).
"""
import battle

# autostart.ini key -> the label match.txt gives it (battle.py's labels, plus two of its own)
LABELS = dict({k: label for k, label, _g in battle.RULES}, numberofplayers='Players', maxobservers='Observers')
COUNTED_FROM_0 = frozenset(('numberofplayers',))    # options whose byte is a count from 0, not a list index
NO_TEAM = 8                                 # rise.pdb TeamIndex NO_TEAM
FAILED = 'match details not read: '         # match.txt's whole text when the game cannot be read, before why


def setup_options(opts, keys, lists, stored_plus=None):
    """The setup's option bytes -> {label: name in the game's language}, in key order. opts: GameInfo::data;
    keys: autostart.ini's keys in byte order; lists: {key: [names]} (gamekind.option_lists); stored_plus: {key: what
    the stored byte adds to the list index} (the ending age is stored plus one)."""
    out = {}
    plus = stored_plus or {}
    for i, key in enumerate(keys):
        if i >= len(opts):
            break
        label = LABELS.get(key, key)
        value = opts[i]
        if key in COUNTED_FROM_0:
            out[label] = str(value + 1)
            continue
        names = lists.get(key) or []
        at = value - plus.get(key, 0)
        out[label] = names[at] if 0 <= at < len(names) and names[at] else 'not known (%d)' % value
    return out


def controller(row, player='agent', difficulty=None):
    """Who controls a Players strip row: 'the agent' / 'the person' (the local seat), 'another human', or
    'computer (<difficulty>)'."""
    if row.get('you'):
        return 'the person' if player == 'you' else 'the agent'
    if row.get('human'):
        return 'another human'
    return 'computer (%s)' % difficulty if difficulty else 'computer'


def player_rows(rows, teams, player='agent', difficulty=None):
    """Players strip rows -> match.txt's rows {'player', 'name', 'nation', 'colour', 'team', 'controller',
    'alive', 'score'} by player number. teams: {leader: Player::team byte}."""
    out = []
    for r in sorted(rows or (), key=lambda r: r.get('player') or 0):
        team = (teams or {}).get(r.get('leader'))
        out.append({'player': r.get('player'), 'name': r.get('name'), 'nation': r.get('nation'),
                    'colour': (r['leader'] + 1) if isinstance(r.get('leader'), int) else None,
                    'team': None if team is None else ('none' if team == NO_TEAM else team + 1 if 0 <= team < 4
                                                       else team),
                    'controller': controller(r, player, difficulty), 'alive': not r.get('defeated'),
                    'score': r.get('score')})
    return out


def text(kind, options, players, *, online):
    """match.txt's text (CRLF is the writer's). kind: gamekind.describe's answer; options: {label: name};
    players: player_rows; online: an online game (the other humans are named so)."""
    import gamekind
    L = ['Match', '  ' + gamekind.text(kind)]
    if online:
        L.append('  online: other players are shown as every player sees them')
    L.append('Setup')
    if not options:
        L.append('  not read')
    for k, v in (options or {}).items():
        L.append('  %s: %s' % (k, v))
    L.append('Players')
    if not players:
        L.append('  none read')
    for p in players or ():
        team = p.get('team')
        who = p.get('controller') or '?'
        if online and who == 'another human':
            who += ' (online)'
        L.append('  player %s %s: %s, %s, %s, %s, %s, score %s' % (
            p.get('player'), p.get('name') or '?', p.get('nation') or '?',
            'colour %s' % p['colour'] if p.get('colour') else 'colour ?',
            'team not known' if team is None else 'no team' if team == 'none' else 'team %s' % team,
            who, 'still in' if p.get('alive') else 'defeated', p.get('score')))
    return '\n'.join(L) + '\n'


def failure(reason):
    """The whole of match.txt when the game cannot be read."""
    return FAILED + str(reason) + '\n'
