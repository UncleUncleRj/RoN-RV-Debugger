"""planbrief.py: what one player of a match leaves for the next, for the op `plan` (planops.py): a lesson of the
person's goes into the agent's guide, and a handshake with `intro` gets the notes of the player before it, the lessons,
the guide sections of its match and the functions of Code Mode, so a fresh player starts without reading them itself."""
import guides
from daemonutil import _log

NOTES_MAX = 800         # characters of the notes kept
OPENING_S = 300.0       # game seconds in which the guide's opening still helps
API_HEAD = 'API for run_code (api_reference({name: "units.roster"}) gives one in full):'


def _folder(given):
    """The folder of the agent's guides: the one the caller names, else the engine's own search."""
    return given or guides.folder()


def keep_lesson(folder, text):
    """Adds a lesson to the guide: the line of the answer, which says why when it could not be kept."""
    try:
        return 'lesson kept: %s' % guides.add_lesson(_folder(folder), text)
    except Exception as e:                      # a file that cannot be written does not stop the call's orders
        return 'lesson not kept: %s' % (str(e) or type(e).__name__)


def _block(head, read):
    """[the block], or [] when there is nothing to read or it cannot be read: a handshake does not fail for it."""
    try:
        text = read()
    except Exception as e:
        _log('plan: no "%s" in the handshake: %s: %s' % (head, type(e).__name__, e))
        return []
    return ['%s\n%s' % (head, text.strip('\n'))] if text else []


def blocks(folder, notes, nation, t):
    """The texts of a handshake's `intro`, each under a first line of its own. notes: of the player before, '' for
    none; nation: its name, None when unknown; t: the match's game seconds."""
    def section(name):
        return guides.section(_folder(folder), name)

    def lessons():
        return guides.lessons(_folder(folder))

    def index():
        import codeapi                          # not above: its tool table holds plan's own text
        return codeapi.index(play=True)
    out = _block('NOTES from the player before you:', lambda: notes)
    out += _block("LESSONS (the person's rules, above yours):", lessons)
    if nation:
        out += _block('GUIDE nation %s:' % nation, lambda: section('nation %s' % nation))
    if t < OPENING_S:
        out += _block('GUIDE opening:', lambda: section('opening'))
    return out + _block(API_HEAD, index)
