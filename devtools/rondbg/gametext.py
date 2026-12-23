"""Game text: what the game tells the player in words, and other players' chat (docs/notices-and-chat.md).

The agent (hooks/game-text.js) hooks the places every line for the player enters (Atlas hud.html
#message-entries): the message window's four adds (MessageWin::add_message, the log; add_feedback, the red scroll;
add_instructions; add_scen_message) and the centre notices (IFaceMainBase::do_notice, the form with a texture, which
the other form and the clocks call). Chat: in a match CommandPackage::process_chat (the command's recipient bits)
and Leader::receive_chat (once per recipient leader; the sender's setup row); in the setup room SetupWin::add_chat
(the lobby callback and NetDaemon both end there; a line with no NetPlayer is the room's own, such as a player
joining). Every hook reads only; each line is one message {type: 'gametext', kind, text, frame, from, to, bits}.

Notices are kept here and handed to the agent with its next reply (never waking `inbox --wait`); chat goes into the
inbox as kind 'chat' (talk.py), which wakes the agent like the person's messages but asks for no answer.
"""
import re
import threading
import time

from addrs import CONSOLE_REF, LEADER_BYTES, LEADERS_VA
from talk import game_time

# Map names of the hooked functions and the ones the hooks or the chat job call (resolved by Symbols at start-up).
SYMBOLS = {
    'add_message': '?add_message@MessageWin@@QAEXABVString@@VCoord@@1HAAVColor@@HHHPAVTextBubble@@H@Z',
    'add_feedback': '?add_feedback@MessageWin@@QAEXVString@@HAAVColor@@@Z',
    'add_instructions': '?add_instructions@MessageWin@@QAEXVString@@@Z',
    'add_scen_message': '?add_scen_message@MessageWin@@QAEXVString@@HAAVColor@@@Z',
    'do_notice': '?do_notice@IFaceMainBase@@QAEXPAUIFaceTex@@PBU?$RectTemplate@F@@ABVString@@VColor@@@Z',
    'process_chat': '?process_chat@CommandPackage@@QAEHPAUChatCommand@@@Z',
    'receive_chat': '?receive_chat@Leader@@QAEXABVString@@HHH@Z',
    'setup_add_chat': '?add_chat@SetupWin@@QAEXABVString@@0PBVNetPlayer@@@Z',
    'netplayer_name': '?get_name@NetPlayer@@QBE?AVString@@XZ',
    'issue_chat': '?issue_chat@LeaderOut@@QBEXABVString@@H@Z',
    'string_wctor': '??0String@@QAE@PB_W@Z',        # borrows the text (String +0xA = 1)
    'string_default': '??0String@@QAE@XZ',
    'string_dup': '?dup_string@String@@QBEXPAV1@HH@Z',   # an owned copy, as NetPlayer::get_name makes its result
}
# Fixed facts the hooks use (Atlas hud.html#message-entries, online.html#match-chat, players.html#local-player).
MSGWIN_TELL = 0x604             # MessageWin::tell: every add does nothing while it is 0
CHATCMD_BITS = 0x1              # ChatCommand::bits: the recipients' leader bits, -1 = everyone
GAME_PLAYER_BYTES = 0x8C        # GameInfo::player records (the setup's rows), from game + 0x44
GAME_PLAYER_WHO = 0x77          # game + row * 0x8C + 0x77: Player::who (+0x33), the row's leader index
CONSOLE_WHO = 0x298                              # Console::who, the leader index

# LeaderOut::issue_chat's mode (the chat box's): 1 everyone, 2 allies, 3 enemies (the line's first character
# '*'/'!', ';', ':' picks the same; 5 observers)
CHAT_MODES = {'all': 1, 'allies': 2, 'enemies': 3}
CHAT_MAX = 128                  # ChatBox: a line takes up to 128 characters
CHAT_COMMANDS = {'all': 'CHAT_ALL', 'allies': 'CHAT_ALLIES', 'enemies': 'CHAT_ENEMIES'}   # the hotkey rows
AUDIENCE_WORDS = {'all': 'everyone', 'allies': 'your allies', 'enemies': 'your enemies'}
CHAT_PREFIXES = '*!;:@/'        # a first character the game reads as the audience or a chat command

NOTICE_KINDS = ('feedback', 'log', 'instructions', 'scenario', 'notice', 'setup')

# The debugger's own lines in the message log (docs/debug-sessions.md "Errors on screen"; hooks/errors-on-screen.js):
# MessageWin::add_simple_message(String const &, int duration, int ping) on the message window object itself, as
# LeaderOut::display_chat adds a chat line. It calls add_message(text, x -1, y -1, ping, RED, -1, ..., duration,
# no bubble): no minimap event (x < 0), the entry's colour the window's current one (light grey after every add),
# shown for duration: below -1 that is (1 - duration) / 2 times the profile's message length (PlayerPrefs::
# message_length) x 45 graphic ticks, so -3 is twice the default, as a chat line (display_chat passes -3). Nothing in
# it reaches the network or the sync checksums (CheckSums::check_message_win is empty and never called).
LINE_SYMBOLS = {
    'fn': '?add_simple_message@MessageWin@@QAEXABVString@@HH@Z',
    'msgwin': '?message_win@@3VMessageWin@@A',          # the object (MiscAccess::message_win refers to it)
    'string_wctor': SYMBOLS['string_wctor'],
    'string_default': SYMBOLS['string_default'],
    'string_dup': SYMBOLS['string_dup'],                # an owned copy: add_message's String::operator= shares an
                                                        # owned text by its count, but keeps a borrowed one's pointer
    'string_dtor': '??1String@@QAE@XZ',
}
LINE_DURATION = -3
LINE_PING = 0
LINE_PREFIX = '[Debugger]'      # gamelines.LINE_PREFIX: our lines, never handed to the agent as notices
# The log's and the centre's lines that a report of the standing orders tells itself (planreport.py: built, trained,
# researched; an attack wakes it with who attacks and where). The texts are the game's own, whole; a building's bonus is
# taken only for the buildings that give one, since ruins, plunder and caravans write the same form ("EXPLORATION: +50
# Food") and no report has those.
_NAME = r"(?:The )?[A-Z][\w'-]*(?: (?:[A-Z][\w'-]*|of|the|and|en))*"
REPORT_KINDS = ('log', 'notice')
REPORT_TELLS = {name: re.compile(pattern) for name, pattern in {
    'trained': _NAME + r' created\.',                                   # Scholar created.
    'built': _NAME + r' completed\.',                                   # University completed. (a Wonder's ends in !)
    'bonus': r"(?:Farm|Woodcutter's Camp|Mine|Oil Well|University|Market|Temple|Dock|Anchorage|Shipyard)"
             r': \+\d+ (?:Food|Timber|Wealth|Knowledge|Metal|Oil)',      # University: +25 Knowledge
    'researched': _NAME + r'(?: Level \d+ \(' + _NAME + r'\))? research complete\.',
                                                                        # Science Level 1 (Written Word) research ...
    'attacked': r'Our city of [^!]+ is under attack by [^!]+!',
}.items()}
WINDOW_S = 30.0                 # Notices: the same line within this many seconds is counted, not kept again


def clean(text):
    """The text on one line: runs of whitespace, line breaks included, become one space."""
    return ' '.join(str(text or '').split())


class Notices:
    """The game's lines for the player, deduplicated: the same kind and text within window_s of its first showing
    is one entry with a count. drain() hands out what came since the last drain (an entry that grows after it was
    handed out comes again with its new count); recent() reads without handing out."""

    def __init__(self, window_s=WINDOW_S, keep=200):
        self.window_s = float(window_s)
        self.keep = keep
        self.lock = threading.Lock()
        self.items = []         # {'kind', 'text', 'frame', 'count', 'first', 'last', 'new'}

    def add(self, kind, text, frame=None, now=None):
        """Keep a line (or count it again within window_s) -> the entry, or None for an empty line or our own."""
        text = clean(text)
        if not text or is_ours(text):
            return None
        now = time.time() if now is None else now
        with self.lock:
            for it in reversed(self.items):
                if now - it['first'] > self.window_s:
                    break
                if it['kind'] == kind and it['text'] == text:
                    it['count'] += 1
                    it['last'] = now
                    it['frame'] = frame if frame is not None else it['frame']
                    it['new'] = True
                    return dict(it)
            it = {'kind': kind, 'text': text, 'frame': frame, 'count': 1, 'first': now, 'last': now, 'new': True}
            self.items.append(it)
            del self.items[:-self.keep]
            return dict(it)

    def drain(self):
        """The entries new or grown since the last drain, now handed out."""
        with self.lock:
            out = [dict(it) for it in self.items if it['new']]
            for it in self.items:
                it['new'] = False
        return out

    def recent(self, n=20):
        """The last n entries, without handing them out."""
        with self.lock:
            return [dict(it) for it in self.items[-max(0, int(n)):]] if n else []

    def clear(self):
        """Forget every entry."""
        with self.lock:
            self.items = []


def is_ours(text):
    """A line the debugger put in the message log itself (dbgline): not a game notice."""
    return clean(text).startswith(LINE_PREFIX)


def line_config(sym):
    """rpc dbgline's configuration: the addresses by map name, the tell flag, duration and ping."""
    cfg = {k: sym.addr(v) for k, v in LINE_SYMBOLS.items()}
    cfg.update({'tell': MSGWIN_TELL, 'duration': LINE_DURATION, 'ping': LINE_PING})
    return cfg


def notice_lines(entries):
    """The agent's lines for notice entries: GAME NOTICE, game time, the text and its count."""
    out = []
    for e in entries:
        when = game_time(e.get('frame'))
        line = 'GAME NOTICE%s: %s' % (' (game time %s)' % when if when else '', e['text'])
        if e.get('count', 1) > 1:
            line += ' (x%d in %d s)' % (e['count'], max(1, round(e['last'] - e['first'])))
        out.append(line)
    return out


def report_tells(entry):
    """Whether a report of the standing orders tells this notice entry in its own lines (REPORT_TELLS)."""
    return entry.get('kind') in REPORT_KINDS and any(p.fullmatch(entry['text']) for p in REPORT_TELLS.values())


def audience(bits, me, sender=None):
    """Who a match line went to, as the agent should read it. bits: the command's recipient leaders (-1 everyone)."""
    if bits is None:
        return 'to you'
    bits &= 0xFFFFFFFF
    if bits == 0xFFFFFFFF:
        return 'to everyone'
    others = [i for i in range(8) if bits >> i & 1 and i != sender]
    if others == [me] or not others:
        return 'to you'
    return 'to %d players' % len(others)


def chat_text(m):
    """The agent's line for an inbox chat message (talk.message_lines)."""
    chat = m.get('chat') or {}
    name = chat.get('name') or ('player %d' % (chat['from'] + 1) if isinstance(chat.get('from'), int) else 'a player')
    if chat.get('room') == 'setup':
        where = 'setup room'
    else:
        where = audience(chat.get('bits'), chat.get('me'), chat.get('from'))
        when = game_time(m.get('frame'))
        if when:
            where += ', game time ' + when
    return 'CHAT FROM %s (%s): %s' % (name, where, m['text'])


def chat_check(text, to):
    """-> (text, to) for the chat op, or ValueError."""
    text = clean(text)
    if not text:
        raise ValueError('chat needs text')
    if len(text) > CHAT_MAX:
        raise ValueError('chat: at most %d characters per line (the chat box\'s limit); this one has %d'
                         % (CHAT_MAX, len(text)))
    to = str(to or 'all').strip().lower()
    if to not in CHAT_MODES:
        raise ValueError('chat --to takes all, allies or enemies, not %r' % to)
    return text, to


def agent_config(sym):
    """The configuration of hooks/game-text.js: every address by its map name, plus the fixed offsets."""
    return {'fns': {k: sym.addr(v) for k, v in SYMBOLS.items()}, 'game': sym.addr('?game@@3VGame@@A'),
            'tell': MSGWIN_TELL, 'bits': CHATCMD_BITS,
            'player_bytes': GAME_PLAYER_BYTES, 'player_who': GAME_PLAYER_WHO, 'leaders_va': LEADERS_VA,
            'leader_bytes': LEADER_BYTES, 'console': CONSOLE_REF, 'console_who': CONSOLE_WHO}
