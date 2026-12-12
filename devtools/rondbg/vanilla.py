"""The stock game's own messages: warnings and script lines every unmodded Rise of Nations gives, which the debug
session leaves out of its problems (docs/debug-sessions.md "Known vanilla messages").

The Recorder (youplay.py, recorderinput.py) asks known() for each warning (Error::report level 1) and each line of
the script compiler and runtime. A known message is no problem: it goes to debug.txt only (marked "known vanilla"),
not to the timeline, the problem count, the window's debug card or the game's message log, and the summary counts
them in one line. ERROR and FATAL reports (level 2 and 3) are never left out.

Every entry names its evidence: each was seen in debug sessions with RON Revived not loaded as well as loaded, with
the stock data files Steam installs in the game folder, and the cause is in the stock exe or the stock data. Add an
entry only with such evidence; a message a mod or plugin causes is a real problem, even when it looks like one of
these.

The compiler's progress lines (CHATTER) are not messages at all: "Compiling <file>...", "N Script(s) Compiled
Successfully", "[Skipping, Already Compiled]". They stay in debug.txt; the file being compiled is kept so that a
real compile problem's line can name it.
"""
import re

# (kind, message pattern, where pattern or None, evidence). kind: 'warning' (Error::report level 1; the message
# without the "WARNING: " the timeline adds, where = the reporting function) or 'script' (a script line).
KNOWN = (
    ('warning', r"Wrong number of selection circles", r"CircleRender::init",
     "CircleRender::init (0x008C48A0) wants 10 selection circles and the stock data has another count; in every "
     "session since 2026-12-08, RON Revived loaded or not"),
    ('warning', r"options\.xml entries don't equal NUM_OPTIONS!", r"OptionInfo::init",
     "OptionInfo::init (0x0072C530) wants 331 (0x14B) entries; the stock Data\\options.xml has 330 OPTIONs (RON "
     "Revived's copy too)"),
    ('warning', r"File art\\armsuplytruck_attackwalk\.bha not found!", r"Filemap::open_read",
     "the stock Data\\anim_graphics.xml names it (ArmedSupplytruck AttackWalk); the game ships no such file"),
    ('warning', r"File terrain art\\tilesets\\common\\common_mountains\\tropical_mountain_plain(_mtrl)?\.tga "
                r"not found!", r"Filemap::open_read",
     "the stock Data\\tilesets.xml names tropical_mountain_plain.tga; the game ships no such file"),
    ('script', r"Script expects a return value, default return added", None,
     "a compiler warning the compiler fixes itself; the stock AI scripts (ai\\scripts\\economic.bhs, defensive.bhs), "
     "the CtW scripts and scenario\\scriptlibrary\\general_powers.bhs all give it"),
    ('script', r'Script "new_world_rules" forward declared, but not implemented', None,
     "the stock scenario\\scriptlibrary\\ctw_lib.bhs declares new_world_rules(int who) (line 8) and defines "
     "new_world_rules() (line 1034); every Conquer the World battle compiles it"),
    ('script', r'Run Time Error: Can\'t find script "links"', None,
     "ConquestGame::find_available_links (0x00794D80) runs a script named \"links\" if a campaign has one; no "
     "stock file does, so every Conquer the World campaign prints it"),
)

CHATTER = re.compile(r'^(?:=+\s*Compiling\s+(?P<file>.+?)\.\.\.|\d+ Script\(s\) Compiled Successfully'
                     r'|\[Skipping, Already Compiled\])$')

# KNOWN with its patterns compiled: each must match the whole message (or function name)
_KNOWN = tuple((kind, re.compile(msg + r'$'), re.compile(where + r'$') if where else None, why)
               for kind, msg, where, why in KNOWN)


def known(kind, message, where=None):
    """The evidence (a string) when this message is the stock game's own, else None. message: one line, as the
    Recorder words it (no level prefix, no [where]); where: the reporting function's name, if known."""
    text = str(message or '').strip()
    for k, msg, wh, why in _KNOWN:
        if k != kind or not msg.match(text):
            continue
        if wh is not None and where and not wh.match(str(where)):
            continue
        return why
    return None


def chatter(line):
    """-> (True, file or None) for a compiler progress line (file: the one "Compiling <file>..." names), else
    (False, None). A blank line counts as chatter."""
    text = str(line or '').strip()
    if not text:
        return True, None
    m = CHATTER.match(text)
    if not m:
        return False, None
    return True, m.group('file')
