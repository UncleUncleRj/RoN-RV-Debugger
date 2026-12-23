"""Messages between the person in the viewer and the agent driving the game.

The viewer's "Talk to Agent" box and its End game / Restart game buttons post messages here. The agent
reads them three ways: every daemon reply carries the unread ones (Daemon.handle appends them), `inbox`
returns them, and `inbox --wait` blocks until one arrives, so an agent can leave it running in the
background and be woken when the person writes. The agent answers with `reply`, which the viewer shows.
A typed message (kind `say`) wants an answer. It reaches the agent with its number (`MESSAGE FROM THE USER
#12`); once read and not answered, every reply the agent gets ends with `Please respond to message #12` until
a `reply` answers it (`reply --to 12`, or a plain `reply` for every message read so far). The reminder names
the message by its number, not its whole text again, so no typed message is left unanswered unnoticed.
Both directions go into the run's actions.jsonl as `say` (the person) and `reply` (agent) actions.

App mode (the RoN-RV-Debugger window): a typed message keeps its line breaks (Shift+Enter), and each message
has a state the window shows, also after it reconnects (message_state, Inbox.states).
"""
import threading
import time

MAX_TEXT = 2000         # characters a message keeps (clean_text)
KEEP = 500              # messages the inbox keeps, the newest


def clean_text(text):       # app mode: line breaks are kept
    """A message's text: CRLF and a lone CR become LF and every line break stays; spaces and tabs inside a
    line collapse to one space; empty lines at the start and the end go; at most MAX_TEXT characters."""
    lines = str(text or '').replace('\r\n', '\n').replace('\r', '\n').split('\n')
    return '\n'.join(' '.join(line.split()) for line in lines).strip('\n')[:MAX_TEXT]


def message_state(m):       # app mode
    """What the window shows for a message: a typed one is unread, read or answered; any other kind (a button
    the person pressed) is no-answer-needed, and never waits for a reply."""
    if m['kind'] != 'say':
        return 'no-answer-needed'
    if m.get('answered') is not None:
        return 'answered'
    return 'unread' if m.get('read') is None else 'read'


class Inbox:
    """The messages of one daemon, numbered from 1 and kept up to KEEP. post() and wake() wake a waiting take();
    with a hub, take() and answer() tell the viewer (message-read, message-answered)."""

    def __init__(self, hub=None):
        self.hub = hub
        self.cond = threading.Condition()
        self.msgs = []          # {'id', 't', 'frame', 'kind', 'text', 'read', 'answered'}
        self.seq = 0

    def post(self, text, kind='say', frame=None, extra=None):
        """A message from the person. kind: say (typed), end, restart, ctw, battle, pause, resume, speed, playmode,
        sight, hold, go_on (the viewer's buttons); notice (the engine's own, e.g. Sight moved to In sight in a multiplayer match);
        chat (another player's line in the game, gametext.py; extra {'chat': {...}}: wakes the agent, asks no answer);
        severe (the engine's line about a severe problem's incident, IncidentOps._tell_severe: wakes the agent, asks no
        answer; the agent writes its guess into the incident folder); ally (RON Revived's ally request, its close, its
        army marching: AllyOps._plugin_line, allyask.py; wakes the agent, asks no reply: diplomacy help / refuse
        answers the ally)."""
        text = clean_text(text)     # app mode
        if not text:
            raise ValueError('an empty message')
        with self.cond:
            self.seq += 1
            m = {'id': self.seq, 't': round(time.time(), 3), 'frame': frame, 'kind': kind, 'text': text,
                 'read': None, 'answered': None}
            if extra:
                m.update(extra)
            self.msgs.append(m)
            del self.msgs[:-KEEP]
            self.cond.notify_all()
        return dict(m)          # the daemon records it as a `say` action, which the viewer shows

    def unread(self):
        """Copies of the messages not read yet, without marking them read."""
        with self.cond:
            return [dict(m) for m in self.msgs if m['read'] is None]

    def states(self):           # app mode
        """Every kept message's number, kind and state (message_state), oldest first."""
        with self.cond:
            return [{'n': m['id'], 'kind': m['kind'], 'state': message_state(m)} for m in self.msgs]

    def waiting(self):
        """Whether a message is unread; takes no lock, so it may be asked while another one is held."""
        return any(m['read'] is None for m in list(self.msgs))

    def take(self, wait=0.0, stop=None, abandon=None):
        """The unread messages, marked read; with wait, blocks until at least one arrives (or the time is
        up, or stop() is true). Returns [] when nothing came. abandon(): checked before each look, true when
        nobody would read the answer (the wait's shell is gone): returns [] and leaves every message unread."""
        end = time.time() + max(0.0, float(wait or 0))
        with self.cond:
            while True:
                if abandon and abandon():
                    return []
                fresh = [m for m in self.msgs if m['read'] is None]
                if fresh or time.time() >= end or (stop and stop()):
                    break
                self.cond.wait(min(1.0, max(0.01, end - time.time())))
            now = round(time.time(), 3)
            for m in fresh:
                m['read'] = now
            out = [dict(m) for m in fresh]
        for m in out:
            self._publish('message-read', {'id': m['id'], 'read': m['read']})
        return out

    def pending(self):
        """Typed messages the agent has read but not answered yet (the buttons' messages need no answer)."""
        with self.cond:
            return [dict(m) for m in self.msgs if m['kind'] == 'say' and m['read'] is not None
                    and m.get('answered') is None]

    def remind(self, skip=()):
        """pending() without the ids in skip, for reminder_lines. A message's first reminder has 'first' set (and
        carries its text); every later one only its number."""
        with self.cond:
            out = []
            for m in self.msgs:
                if m['kind'] == 'say' and m['read'] is not None and m.get('answered') is None and m['id'] not in skip:
                    out.append(dict(m, first=not m.get('reminded')))
                    m['reminded'] = True
            return out

    def answer(self, ids=None):
        """The agent replied: the typed messages it names (ids), or every one it has read, count as answered.
        -> the ids marked now."""
        now = round(time.time(), 3)
        want = None if ids is None else set(ids)
        with self.cond:
            done = [m for m in self.msgs if m['kind'] == 'say' and m['read'] is not None
                    and m.get('answered') is None and (want is None or m['id'] in want)]
            for m in done:
                m['answered'] = now
            ids = [m['id'] for m in done]
        if ids:
            self._publish('message-answered', {'ids': ids, 'answered': now})
        return ids

    def wake(self):
        """Wake a waiting take() so it checks its stop() again."""
        with self.cond:
            self.cond.notify_all()

    def _publish(self, kind, data):
        """Tell the viewer a message changed state (an event of type kind), when there is a hub."""
        if self.hub:
            self.hub.publish(dict(data, type=kind))


def game_time(frame):
    """A simulation frame as game time 'm:ss' (15 frames a second), or None for no frame."""
    if not isinstance(frame, int) or frame < 0:
        return None
    s = frame // 15
    return '%d:%02d' % (s // 60, s % 60)


def reminder_lines(msgs):
    """One line naming the read but unanswered messages by number, until the agent replies. A message's first
    reminder (Inbox.remind sets 'first') adds a line with its text: a reader stopped while it waited may have taken
    the message and printed it to nobody, and without the text the agent would answer it blind."""
    ids = ['#%d' % m['id'] for m in msgs]
    if not ids:
        return []
    if len(ids) == 1:
        out = ['Please respond to message %s (reply --to %s)' % (ids[0], ids[0][1:])]
    else:
        out = ['Please respond to messages %s (reply --to N for each, or one reply for all)' % ', '.join(ids)]
    out += ['Message #%d said: %s' % (m['id'], ' / '.join(m['text'].split('\n'))) for m in msgs if m.get('first')]
    return out


def message_lines(msgs):
    """The lines an agent sees for unread messages (appended to any reply)."""
    out = []
    for m in msgs:
        if m['kind'] == 'chat':
            from gametext import chat_text
            out.append(chat_text(m))
            continue
        if m['kind'] in ('severe', 'ally'):     # the line as the engine wrote it: SEVERE PROBLEM #n / ALLY ...
            out.append(m['text'])
            continue
        when = game_time(m.get('frame'))
        head = {'say': 'MESSAGE FROM THE USER', 'end': 'THE USER ENDED THE GAME',
                'restart': 'THE USER RESTARTED THE MATCH',
                'ctw': 'THE USER STARTED A NEW CTW GAME', 'battle': 'THE USER STARTED A NEW BATTLE',
                'quick': 'THE USER STARTED A RANDOM QUICK MATCH',
                'menu': 'THE USER STARTED THE GAME AT ITS MAIN MENU',
                'you': "THE USER'S OWN GAME (YOU PLAY)",
                'pause': 'THE USER PAUSED THE MATCH', 'resume': 'THE USER RESUMED THE MATCH',
                'speed': 'THE USER CHANGED THE GAME SPEED',
                'hold': 'THE USER PRESSED HOLD', 'go_on': 'THE USER PRESSED GO ON', 'notice': 'NOTE FROM THE ENGINE'}.get(
                    m['kind'], 'FROM THE USER')
        num = ' #%d' % m['id'] if m['kind'] == 'say' and m.get('id') is not None else ''
        out.append('%s%s (viewer%s): %s' % (head, num, ', game time ' + when if when else '', m['text']))
    return out
