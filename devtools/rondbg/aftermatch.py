"""The after-battle report (docs/aftermatch.md): how a match went, for the end screen the window shows after every
automation match, where the game closes at once and shows no end screen of its own.

The Recorder keeps one Collector per session. It takes the Players strip's rows (score, age, cities, army, defeated;
the daemon reads them every 3 s while a match plays, recorderops.AFTER_READ_S) as score samples, the timeline's `event`
lines, and the game's notices (its own words, "Agent Smith defeated."). When a match ends, report() turns them into one
dict: the result for the player the engine plays, the reason in plain words, every player's final figures and score
over time, the key moments, and the counts of what happened. text() is the same as aftermatch.txt in the run folder.
No game calls here: everything comes from reads the engine makes anyway.
"""
import re

FPS = 15                            # game frames a second (Atlas game-loop)
SAMPLE_FRAMES = 150                 # a score sample every 10 s of game time per player, and always the last one
KEEP_SAMPLES = 1500                 # per player: 4 hours 10 minutes at one sample every 10 s
KEEP_MOMENTS = 60                   # key moments kept (the ones that tell the story always win a place)
NOTICE_KEEP = 40
CHAIR_SLACK_S = 6                   # a defeat this close to a chair time counts as that chair's

# the event labels events.py writes (events.label), longest first so 'city captured' wins over 'captured'
EVENT_KINDS = sorted(('under attack', 'attacked', 'unit trained', 'building finished', 'age reached', 'research done',
                      'tech granted', 'unit lost', 'building lost', 'unit killed', 'building destroyed', 'captured',
                      'converted', 'city captured', 'city lost', 'citizen idle', 'spotted', 'own fire', 'at the cap',
                      'resources low'), key=len, reverse=True)
_COUNT = re.compile(r"\bx(\d+)\b")
_PLAYER = re.compile(r"\bplayer (\d+)")
_END_WORDS = re.compile(r"defeated|victor|\bwins?\b|\bwon\b|eliminat|resign|surrender|game over", re.I)
_MINUTES = re.compile(r"(\d+)\s*Minutes?", re.I)
_HOURS = re.compile(r"(\d+)\s*Hours?", re.I)

# the setup's options as the window says them (battle.py's labels, the ones a result depends on first)
RULE_LABELS = (('gamestyles', 'Game'), ('mapstyles', 'Map'), ('mapsizes', 'Map size'), ('gamerules', 'Rules'),
               ('victories', 'Victory'), ('eliminations', 'Elimination'), ('chairs', 'Musical chairs'),
               ('timelimits', 'Time limit'), ('scores', 'Score victory'), ('wonderwins', 'Wonder victory'),
               ('popwins', 'Territory victory'), ('econwins', 'Economic victory'), ('difficulties', 'Difficulty'),
               ('gamespeeds', 'Speed'), ('startingtechs', 'Starting age'), ('endingtechs', 'Ending age'),
               ('rushrules', 'Rush rules'), ('poplimits', 'Population limit'))
# the goals each victory checks (GameDaemon::process_victory, Leader::gain_tech; Atlas victory.html): a goal the
# match's victory never checks is left out of the report's rules (a Conquest match has none); an unknown victory
# name keeps them all
GOALS = ('chairs', 'timelimits', 'scores', 'wonderwins', 'popwins', 'econwins')
GOALS_OF = {'standard': ('wonderwins', 'popwins'), 'sudden death': ('wonderwins', 'popwins'), 'conquest': (),
            'score': ('scores',), 'time limit': ('timelimits',), 'musical chairs': ('chairs',),
            'wonder': ('wonderwins',), 'territory': ('popwins',), 'economic': ('econwins',), 'tech race': ()}


def rules_shown(rules):
    """The setup's rules for the report, as RULE_LABELS orders them, without the goals its victory never checks."""
    used = GOALS_OF.get(option_text(rules.get('victories')).strip().lower())
    return [{'key': k, 'label': label, 'value': option_text(rules[k])} for k, label in RULE_LABELS
            if rules.get(k) and (used is None or k not in GOALS or k in used)]


def clock(frame):
    """Game time m:ss (h:mm:ss past an hour) for a frame; '--:--' unknown."""
    if not isinstance(frame, int) or frame < 0:
        return '--:--'
    s = frame // FPS
    h, m = divmod(s // 60, 60)
    return '%d:%02d:%02d' % (h, m, s % 60) if h else '%d:%02d' % (m, s % 60)


def option_text(value):
    """An option as the game's setup shows it, without its icon tag (#ICON93Himalayas) and doubled spaces."""
    s = re.sub(r'#ICON\d+', '', str(value or ''))
    return re.sub(r'\s+', ' ', s).strip()


def minutes(value):
    """The minutes in an option such as '2  Minutes' or '2 Hours'; None when it names none."""
    s = option_text(value)
    m = _MINUTES.search(s)
    if m:
        return int(m.group(1))
    m = _HOURS.search(s)
    return int(m.group(1)) * 60 if m else None


def event_kind(text):
    """(kind, count) of a timeline event line: its label, and the xN of a grouped line (1 otherwise)."""
    low = str(text or '').strip().lower()
    for k in EVENT_KINDS:
        if low.startswith(k):
            m = _COUNT.search(low)
            return k, int(m.group(1)) if m else 1
    return None, 0


class Collector:
    """One session's record of a match for the report (module docstring); reset() starts it over for the next match."""

    def __init__(self, wonder=None, me='You'):
        self.wonder = wonder                # name -> True for a Wonder's name (gamedata), or None
        self.me_word = me                   # our seat in the lines: 'You' (the person plays) or 'The agent'
        self.reset(None)

    def reset(self, frame):
        """Forget the last match: a new one starts at frame."""
        self.start = frame if isinstance(frame, int) else 0
        self.samples = {}                   # player number -> [[frame, score], ...]
        self._tail = {}                     # player number -> True while the last sample is a stand-in
        self.last = {}                      # player number -> the latest row (players() fields)
        self.peak = {}                      # player number -> highest score seen
        self.out_at = {}                    # player number -> first frame seen defeated
        self.counts = {}                    # (kind, mine) -> count
        self.moments = []                   # {'frame', 'kind', 'text'}
        self.notices = []                   # (frame, text)
        self.first = {}                     # first-time marks: 'attack', ('spotted', player)
        self.frame = self.start

    # -- input ----------------------------------------------------------------------------------------------------
    def players(self, rows, frame):
        """One read of every player (PlayerOps.players rows) at frame."""
        if not isinstance(frame, int) or not rows:
            return
        self.frame = max(self.frame, frame)
        for r in rows:
            p = r.get('player')
            if not isinstance(p, int):
                continue
            self.last[p] = dict(r)
            score = r.get('score')
            if isinstance(score, int):
                self.peak[p] = max(self.peak.get(p, score), score)
                points = self.samples.setdefault(p, [])
                if points and self._tail.get(p):
                    points.pop()                    # the last read stood in until a newer one came
                if points and frame <= points[-1][0]:
                    self._tail[p] = False
                else:
                    # one kept point every SAMPLE_FRAMES; the newest read rides at the end until the next is due
                    self._tail[p] = bool(points) and frame - points[-1][0] < SAMPLE_FRAMES
                    points.append([frame, score])
                if len(points) > KEEP_SAMPLES:
                    del points[1:len(points) - KEEP_SAMPLES + 1]
            if r.get('defeated') and p not in self.out_at:
                self.out_at[p] = frame
                who = self._who(p)
                self._moment(frame, 'out', '%s %s out of the match' % (who, 'are' if who == 'You' else 'is'))

    def event(self, text, frame):
        """One timeline event line (the person's events, as `events` prints them)."""
        kind, n = event_kind(text)
        if kind is None:
            return
        text = str(text).strip()
        mine = bool(re.search(r'\byour\b', text)) or not _PLAYER.search(text)
        if kind in ('unit killed', 'building destroyed', 'spotted', 'attacked', 'captured', 'converted'):
            mine = 'now yours' in text if kind in ('captured', 'converted') else False
        elif kind == 'city lost':                   # events.py: "city lost  to player N" is always ours
            mine = True
        elif kind == 'city captured':               # ours "from player N"; "player A took a city of player B"
            mine = 'from player' in text
        key = (kind, mine)
        self.counts[key] = self.counts.get(key, 0) + n
        if isinstance(frame, int):
            self.frame = max(self.frame, frame)
        if kind == 'age reached':
            m = _PLAYER.search(text)
            age = text.split(':', 1)[1].strip() if ':' in text else text[len(kind):].strip()
            who = self._who(int(m.group(1))) if m else self._me()
            self._moment(frame, 'age', '%s reached the %s Age' % (who, age.replace(' Age', '')))
        elif kind == 'city captured':
            m = re.search(r'from player (\d+)', text)
            if m and not text.lower().startswith('city captured player'):
                self._moment(frame, 'city', '%s took a city from %s' % (self._me(), self._who(int(m.group(1)))))
            else:
                ps = _PLAYER.findall(text)
                if len(ps) >= 2:
                    self._moment(frame, 'city', '%s took a city from %s' % (self._who(int(ps[0])), self._who(int(ps[1]))))
        elif kind == 'city lost':
            m = re.search(r'to player (\d+)', text)
            self._moment(frame, 'city', '%s lost a city to %s' % (self._me(), self._who(int(m.group(1))) if m else
                                                                  'an enemy'), own_loss=True)
        elif kind == 'building finished' and mine and self._is_wonder(text):
            self._moment(frame, 'wonder', '%s finished the %s' % (self._me(), self._thing(text, kind)))
        elif kind == 'building lost' and mine:
            thing = self._thing(text, kind, own=True)
            self._moment(frame, 'loss', '%s lost %s %s' % (self._me(), 'an' if thing[:1] in 'AEIOU' else 'a', thing))
        elif kind == 'under attack' and 'attack' not in self.first:
            self.first['attack'] = frame
            self._moment(frame, 'attack', 'First attack on %s' % ('you' if self.me_word == 'You' else self._me()))
        elif kind == 'spotted':
            m = _PLAYER.search(text)
            if m and ('spotted', m.group(1)) not in self.first:
                self.first[('spotted', m.group(1))] = frame
                self._moment(frame, 'contact', 'First sight of %s' % self._who(int(m.group(1))))

    def notice(self, kind, text, frame):
        """One of the game's notices (gametext): the end's own words are kept as moments too."""
        text = re.sub(r'\s+', ' ', str(text or '')).strip()
        if not text:
            return
        self.notices.append((frame if isinstance(frame, int) else None, text))
        del self.notices[:-NOTICE_KEEP]
        if _END_WORDS.search(text) and not any(m['text'] == text for m in self.moments[-6:]):
            self._moment(frame, 'game', text)

    # -- helpers --------------------------------------------------------------------------------------------------
    def _me(self):
        """Our seat as a sentence's subject: 'You' when the person plays, else the seat's name (the agent's)."""
        if self.me_word == 'You':
            return 'You'
        r = next((r for r in self.last.values() if r.get('you')), None)
        return str(r['name']) if r and r.get('name') else self.me_word

    def _who(self, p):
        """Player p as the lines name them: our seat as _me(), another as 'Name (Nation)'."""
        r = self.last.get(p) or {}
        if r.get('you'):
            return self._me()
        name = r.get('name') or 'player %d' % p
        return '%s (%s)' % (name, r['nation']) if r.get('nation') else name

    @staticmethod
    def _thing(text, kind, own=False):
        """The building or unit an event line names, after its label and without 'your' or what follows the name."""
        s = text[len(kind):].strip()
        s = re.sub(r'^your\s+', '', s) if own or s.startswith('your ') else s
        return re.split(r'\s+(?:#\d|x\d|tile\b|\()', s)[0].strip() or 'building'

    def _is_wonder(self, text):
        """Whether a 'building finished' line names a Wonder (False when it cannot be told)."""
        if not self.wonder:
            return False
        try:
            return bool(self.wonder(self._thing(text, 'building finished', own=True)))
        except Exception:
            return False

    def _moment(self, frame, kind, text, own_loss=False):
        """Add a key moment (at the latest frame seen when frame is not known), within KEEP_MOMENTS."""
        m = {'frame': frame if isinstance(frame, int) else self.frame, 'kind': kind, 'text': text}
        if own_loss:
            m['own_loss'] = True
        self.moments.append(m)
        if len(self.moments) > KEEP_MOMENTS:
            # drop the oldest first-sight line first: the ages, cities, wonders and defeats tell the story
            for i, m in enumerate(self.moments):
                if m['kind'] == 'contact':
                    del self.moments[i]
                    break
            else:
                del self.moments[0]

    # -- the report -----------------------------------------------------------------------------------------------
    def report(self, *, end_frame=None, how=None, rules=None, setup=None, run=None, match=1, problems=None,
               automation=False, player='agent'):
        """The report as one dict (the module docstring; aftermatch.txt is text(report)). how: how the match ended in
        the engine's words; player: 'agent' or 'you', who played our seat."""
        rules = dict(rules or {})
        end = end_frame if isinstance(end_frame, int) else self.frame
        rows = []
        me = None
        for p in sorted(self.last):
            r = self.last[p]
            row = {k: r.get(k) for k in ('player', 'name', 'nation', 'team', 'colour', 'age', 'cities', 'military',
                                         'pop', 'human', 'you', 'team_score')}
            row['score'] = r.get('score')
            row['peak'] = self.peak.get(p)
            row['out'] = self.out_at.get(p)
            row['scores'] = list(self.samples.get(p) or [])
            if row['scores'] and isinstance(row['score'], int) and row['scores'][-1][0] < end:
                row['scores'].append([end, row['score']])
            rows.append(row)
            if r.get('you'):
                me = row
        result, reason = verdict(rows, me, self, end, how, rules)
        moments = sorted(self.moments, key=lambda m: m['frame'])
        # the end in our words only when the game's own (a defeat, a victory) is not already there
        if how and not any(m['kind'] == 'end' or (m['kind'] in ('game', 'out') and m['frame'] >= end - 2 * FPS)
                           for m in moments):
            moments.append({'frame': end, 'kind': 'end', 'text': 'The match ended: %s' % how})
        mine = lambda k: self.counts.get((k, True), 0)          # noqa: E731
        theirs = lambda k: self.counts.get((k, False), 0)       # noqa: E731
        counts = {'trained': mine('unit trained'), 'built': mine('building finished'),
                  'researched': mine('research done'), 'units_lost': mine('unit lost'),
                  'buildings_lost': mine('building lost'), 'killed': theirs('unit killed'),
                  'destroyed': theirs('building destroyed'), 'cities_taken': mine('city captured'),
                  'cities_lost': mine('city lost'), 'attacks': mine('under attack'),
                  'captured': mine('captured') + mine('converted')}
        return {'run': str(run) if run else None, 'match': match, 'player': player, 'automation': bool(automation),
                'start': self.start, 'end': end, 'length': clock(max(0, end - self.start)), 'how': how,
                'result': result, 'reason': reason, 'setup': setup,
                'rules': rules_shown(rules),
                'chairs': minutes(rules.get('chairs')) if 'musical' in option_text(rules.get('victories')).lower()
                else None,
                'players': rows, 'moments': moments[-KEEP_MOMENTS:], 'counts': counts,
                'notices': [{'frame': f, 'text': t} for f, t in self.notices[-8:]],
                'problems': problems or {}}


def verdict(rows, me, col, end, how, rules):
    """(result, reason): result 'victory', 'defeat', 'ended' (the person or the engine stopped it), 'crash' or
    'over'; reason one plain sentence on how it was won or lost, from the rules and what the samples saw."""
    how_l = str(how or '').lower()
    victory = option_text(rules.get('victories'))
    you = 'you' if col.me_word == 'You' else col._me()      # our seat mid-sentence
    names = {r['player']: r for r in rows}
    if me is None:
        if 'crash' in how_l or 'died' in how_l:
            return 'crash', 'The game stopped: %s.' % how
        return 'over', 'The match ended: %s.' % (how or 'the game closed')
    my_out = me.get('out')
    out_note = next(((f, t) for f, t in reversed(col.notices) if me.get('name') and me['name'] in t
                     and re.search(r'defeated|eliminat|resign|surrender', t, re.I)), None)
    said_out = out_note[1] if out_note else None
    said_won = next((t for f, t in reversed(col.notices) if me.get('name') and me['name'] in t
                     and re.search(r'victor|\bwins?\b|\bwon\b', t, re.I)), None)
    if my_out is None and out_note:
        # the game said it before the strip's next read saw the defeated flag (the game quits at once)
        my_out = out_note[0] if isinstance(out_note[0], int) else end
        me['out'] = my_out
    if my_out is not None:
        return 'defeat', _why_out(me, my_out, rows, col, rules, victory, said_out, you)
    foes = [r for r in rows if not r.get('you') and not _ally(me, r)]
    if said_won or (foes and all(r.get('out') is not None for r in foes)):
        return 'victory', _why_won(me, rows, foes, rules, victory, said_won, you)
    if 'crash' in how_l or 'died' in how_l or 'access violation' in how_l:
        return 'crash', 'The game crashed at %s, before the match was decided.' % clock(end)
    if 'end pressed' in how_l or 'stop' in how_l or 'end game' in how_l:
        lead = _leader(rows)
        tail = ' %s led with %s.' % (_cap(_name(lead, you)), _num(lead.get('score'))) if lead else ''
        return 'ended', 'Ended at %s before the match was decided.%s' % (clock(end), tail)
    lim = minutes(rules.get('timelimits')) if 'time' in victory.lower() else None
    if lim and abs(end / FPS - lim * 60) <= CHAIR_SLACK_S * 2:
        lead = _leader(rows)
        return ('victory' if lead is me else 'defeat'), \
            'The %d-minute time limit ran out; the highest score wins: %s with %s.' % (
                lim, _name(lead, you), _num(lead.get('score')))
    return 'over', 'The match ended at %s (%s).' % (clock(end), how or 'the game closed')


def _ally(a, b):
    """Whether rows a and b are on one team."""
    return bool(a.get('team')) and a.get('team') == b.get('team')


def _name(r, you='you'):
    """A row's name in a sentence: `you` for our seat, 'nobody' for none."""
    if not r:
        return 'nobody'
    return you if r.get('you') else (r.get('name') or 'player %s' % r.get('player'))


def _cap(s):
    """s with its first letter upper case."""
    return s[:1].upper() + s[1:]


def _num(n):
    """A score with thousands commas; '?' when not known."""
    return '{:,}'.format(n) if isinstance(n, int) else '?'


def _leader(rows):
    """The row with the highest known score, or None."""
    live = [r for r in rows if isinstance(r.get('score'), int)]
    return max(live, key=lambda r: r['score']) if live else None


def _score_at(row, frame):
    """The player's score in the last sample at or before frame (None without one)."""
    best = None
    for f, s in row.get('scores') or []:
        if f <= frame:
            best = s
        else:
            break
    return best


def _why_out(me, at, rows, col, rules, victory, said, you='you'):
    """Why our seat was out at frame `at`: a Musical Chairs round (with the scores just before it), a lost city in
    the 90 s before, or the game's own words."""
    chairs = minutes(rules.get('chairs')) if 'musical' in victory.lower() else None
    if chairs:
        period = chairs * 60
        secs = at / FPS
        chair = round(secs / period)                # the chair round nearest the defeat
        if chair >= 1 and abs(secs - chair * period) <= CHAIR_SLACK_S:
            before = at - 2 * FPS
            live = [r for r in rows if r.get('out') is None or r['out'] >= at]
            scored = [(r, _score_at(r, before)) for r in live]
            scored = [(r, s) for r, s in scored if isinstance(s, int)]
            low = min(scored, key=lambda x: x[1]) if scored else None
            tail = ''
            if low and low[0] is me:
                others = sorted((s for r, s in scored if r is not me), reverse=True)
                whose = 'Your' if you == 'you' else '%s\'s' % you
                tail = ' %s score was %s%s.' % (whose, _num(low[1]), ', the next lowest %s' % _num(others[-1])
                                                if others else '')
            return ('Eliminated by Musical Chairs at the %s chair: every %d minute%s the player with the lowest '
                    'score is out.%s' % (clock(int(chair * period * FPS)), chairs, '' if chairs == 1 else 's', tail))
    lost = [m for m in col.moments if m['kind'] == 'city' and m.get('own_loss')
            and m['frame'] <= at and at - m['frame'] <= 90 * FPS]
    elim = option_text(rules.get('eliminations'))
    if lost:
        rule = (' (elimination: %s)' % elim) if elim else ''
        return 'Defeated at %s after losing a city%s.' % (clock(at), rule)
    if said:
        return 'Defeated at %s; the game says: "%s"' % (clock(at), said)
    return 'Defeated at %s.' % clock(at)


def _why_won(me, rows, foes, rules, victory, said, you='you'):
    """How our seat won: every rival out, the game's own words, or the victory's name."""
    if foes and all(r.get('out') is not None for r in foes):
        last = max(foes, key=lambda r: r['out'])
        return 'Every rival is out; the last, %s, at %s.' % (_name(last, you), clock(last['out']))
    if said:
        return 'The game says: "%s"' % said
    return 'Won (%s).' % (victory or 'the game\'s victory rules')


def text(rep):
    """The report as aftermatch.txt (the run folder), plain lines."""
    word = {'victory': 'Victory', 'defeat': 'Defeat', 'ended': 'Ended', 'crash': 'Crash', 'over': 'Match over'}
    out = ['After-battle report, match %s of run %s' % (rep.get('match'), rep.get('run') or '?'), '',
           '%s: %s' % (word.get(rep.get('result'), 'Match over'), rep.get('reason') or ''),
           'Game time %s, from %s to %s.' % (rep.get('length'), clock(rep.get('start')), clock(rep.get('end')))]
    if rep.get('setup'):
        out.append('Setup: %s' % rep['setup'])
    if rep.get('rules'):
        out.append('Rules: ' + '; '.join('%s %s' % (r['label'], r['value']) for r in rep['rules']))
    out += ['', 'Players (final score, peak, age, cities, army, out):']
    for r in rep.get('players') or []:
        out.append('  %s%s, %s, team %s: score %s (peak %s), %s, %s cities, %s military, %s' % (
            r.get('name') or 'player %s' % r.get('player'),
            (' (you)' if rep.get('player') == 'you' else ' (agent)') if r.get('you') else '',
            r.get('nation') or '?', r.get('team') if r.get('team') else '-', _num(r.get('score')), _num(r.get('peak')),
            r.get('age') or '?', r.get('cities') if r.get('cities') is not None else '?',
            r.get('military') if r.get('military') is not None else '?',
            'out at %s' % clock(r['out']) if r.get('out') is not None else 'in play at the end'))
    c = rep.get('counts') or {}
    out += ['', '%s: %s units trained, %s buildings finished, %s researched; lost %s units and %s buildings; '
            'killed %s units, destroyed %s buildings; %s cities taken, %s lost; attacked %s times.' % (
                'Your side' if rep.get('player') == 'you' else 'The agent\'s side', c.get('trained', 0), c.get('built', 0), c.get('researched', 0), c.get('units_lost', 0),
                c.get('buildings_lost', 0), c.get('killed', 0), c.get('destroyed', 0), c.get('cities_taken', 0),
                c.get('cities_lost', 0), c.get('attacks', 0))]
    if rep.get('moments'):
        out += ['', 'What happened:']
        out += ['  %7s  %s' % (clock(m.get('frame')), m.get('text')) for m in rep['moments']]
    p = rep.get('problems') or {}
    if p:
        out += ['', 'Problems in this run: %s (%s severe); see summary.txt and timeline.txt.' % (
            p.get('total', 0), p.get('severe', 0))]
    return '\r\n'.join(out) + '\r\n'
