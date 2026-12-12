"""The raw tools on In sight (docs/wire-play.md, "The raw tools on In sight"): In sight limits what the agent learns,
not what it may do. What goes into each raw tool and what comes out of it stays within what the player could see;
writes still need allow_write / allow_sim and mark the run altered, and the multiplayer refusals apply on top.

- eval: every call is checked before anything runs (check_eval), by the classes of sightlimits_data.SCRIPT_FUNCTIONS.
- get, dump, watch, set and call's this: named paths of your own side, the clock, the interface and the settings
  (check_path, then check_target follows the path's types: no pointer past the root, no raw address).
- console: the commands of CONSOLE_INSIGHT_OK (check_console).
- trace and results: calls about your own or seen objects (and your own leader) shown, the rest counted
  (filter_calls); count and hooks give counts only.
- log: lines whose writer is not a shown source are hidden (filter_log); the hidden count does not depend on grep.

Fail closed throughout: a function, path, command, hook or line not classified is refused or hidden; an object or
tile the sight job cannot answer is not seen. A refusal is one line naming the switch, and says nothing of the game
beyond what the player could see ("not seen now" is the same for a hidden object and a missing one).
"""
import re
from collections import namedtuple

import sightlimits_data as D

HEAD = 'refused by Matrix Vision: off (only what the player could see) during a match: %s (%s)'
Call = namedtuple('Call', 'name args')

_IDENT = re.compile(r'[A-Za-z_][A-Za-z0-9_]*')
_NUMBER = re.compile(r'[-+]?(?:0[xX][0-9a-fA-F]+|\d+)')
_LITERAL_WORDS = {'true', 'false'}


def refusal(op, why):
    """The one line for an op the In sight limits refuse."""
    return HEAD % (str(op).replace('_', '-'), why)


# -- eval -------------------------------------------------------------------------------------------------------------
def _strip_strings(expr):
    """expr with every string literal's content blanked (quotes kept), so names inside strings are not calls."""
    out, i, quote = [], 0, None
    while i < len(expr):
        c = expr[i]
        if quote:
            if c == '\\':
                out.append('  ')
                i += 2
                continue
            out.append(c if c == quote else ' ')
            if c == quote:
                quote = None
        else:
            if c in '"\'':
                quote = c
            out.append(c)
        i += 1
    return ''.join(out)


def _split_args(expr, start):
    """The argument texts of the call whose '(' ends just before start, and the index after its ')'."""
    depth, i, quote, args, cur = 0, start, None, [], []
    while i < len(expr):
        c = expr[i]
        if quote:
            cur.append(c)
            if c == '\\' and i + 1 < len(expr):
                cur.append(expr[i + 1])
                i += 1
            elif c == quote:
                quote = None
        elif c in '"\'':
            quote = c
            cur.append(c)
        elif c == '(':
            depth += 1
            cur.append(c)
        elif c == ')':
            if depth == 0:
                text = ''.join(cur).strip()
                if text or args:
                    args.append(text)
                return args, i + 1
            depth -= 1
            cur.append(c)
        elif c == ',' and depth == 0:
            args.append(''.join(cur).strip())
            cur = []
        else:
            cur.append(c)
        i += 1
    raise ValueError('unbalanced parentheses in %r' % expr)


def parse_calls(expr):
    """Every call in a script expression, nested ones too: [Call(name, [argument text, ...])] in source order."""
    plain = _strip_strings(expr)
    out = []
    for m in re.finditer(r'([A-Za-z_][A-Za-z0-9_]*)\s*\(', plain):
        args, _end = _split_args(expr, m.end())
        out.append(Call(m.group(1), args))
    return out


def bare_names(expr):
    """Names in the expression that are not calls (script variables, constants): unknown to the limits."""
    plain = _strip_strings(expr)
    out = []
    for m in _IDENT.finditer(plain):
        if m.start() and (plain[m.start() - 1].isalnum() or plain[m.start() - 1] == '_'):
            continue                                    # the tail of a number such as 0x1F
        rest = plain[m.end():].lstrip()
        if rest.startswith('(') or m.group(0).lower() in _LITERAL_WORDS:
            continue
        out.append(m.group(0))
    return out


def literal(text):
    """The integer a plain number argument is, else None (a call, a variable, arithmetic: not known before it runs)."""
    if text is None:
        return None
    t = text.strip()
    if _NUMBER.fullmatch(t):
        return int(t, 0)
    return None


def rows_for(name, n):
    """The overloads of script function name (sightlimits_data.SCRIPT_FUNCTIONS) that take n arguments."""
    return [r for r in D.SCRIPT_FUNCTIONS.get(name, ()) if r[0] <= n <= r[1]]


def _row_needs(call, row, me):
    """One overload of one call -> (refusal reason or None, [(player, id) to be seen], [(x, y) to be explored])."""
    name, args = call
    _req, _most, cls, _ret, players, objects, tiles = row

    def arg(pos):
        return args[pos - 1] if 0 < pos <= len(args) else None

    if cls == 'reveals' or name in D.EXTRA_REVEALING:
        return '%s reveals the map' % name, [], []
    if name in D.RETURNS_OTHERS:
        return "%s can answer with another player's object, player or place" % name, [], []
    if cls == 'pure':
        return None, [], []
    if cls not in ('shared', 'own-only', 'own-relation', 'changes-game', 'interface', 'script-state'):
        return '%s is not classified for Matrix Vision off' % name, [], []
    player_args = {p: literal(arg(p)) for p in players}
    if cls in ('own-only', 'script-state'):
        if not players:
            if cls == 'own-only' and name not in D.OWN_NOARG_OK:
                return "%s does not say whose side it reads (no player argument), so it is refused" % name, [], []
            if cls == 'script-state' and name not in D.SCRIPT_STATE_OK:
                return "%s works on script groups or values that no player owns, so it is refused" % name, [], []
        for p in players:
            if player_args[p] is None:
                return 'player argument %d of %s must be a plain number with Matrix Vision off' % (p, name), [], []
            if player_args[p] != me:
                owned = [o for o, w in objects if w == p]
                if cls == 'own-only' and name in D.SEEN_OBJECT_OK and owned:
                    continue                    # another player's object: checked below as seen now
                return ("%s reads player %d's own side: with Matrix Vision off only your player (%d), or what the game shows "
                        'every player' % (name, player_args[p], me)), [], []
    elif cls in ('own-relation', 'changes-game', 'interface') and players:
        if any(player_args[p] is None for p in players):
            p = next(p for p in players if player_args[p] is None)
            return 'player argument %d of %s must be a plain number with Matrix Vision off' % (p, name), [], []
        if me not in player_args.values():
            return '%s names no player of yours: one of its players must be you (%d)' % (name, me), [], []
        for p in D.RELATION_ME.get(name, ()):
            if player_args.get(p) != me:
                return ('%s counts player %s\'s objects, which you may not see: that player must be you (%d)'
                        % (name, player_args.get(p), me)), [], []
    need_obj, need_tile = [], []
    for pos, owner in objects:
        who = literal(arg(owner))
        if who is None:
            return 'the owner of object argument %d of %s must be a plain number with Matrix Vision off' % (pos, name), [], []
        if who == me:
            continue                                    # your own: any id, it can only name your own object
        oid = literal(arg(pos))
        if oid is None:
            return ("object argument %d of %s is player %d's: with Matrix Vision off its id must be a plain number, to be checked "
                    'as seen' % (pos, name, who)), [], []
        need_obj.append((who, oid))
    if cls != 'interface':                              # the interface's places are screen and camera places
        for xp, yp in tiles:
            x, y = literal(arg(xp)), literal(arg(yp))
            if x is None or y is None:
                return 'tile arguments %d,%d of %s must be plain numbers with Matrix Vision off' % (xp, yp, name), [], []
            need_tile.append((x, y))
    return None, need_obj, need_tile


def check_eval(calls, me, world=None):
    """None when every call keeps to In sight, else the refusal line. calls: the expression (text) or parse_calls'
    list; me: your player (from 1); world: sees(who, id) and explored(x, y) (optional prefetch(objects, tiles)),
    asked only after every static check passed. Players from 1, as the script functions count them."""
    me = int(me)
    if isinstance(calls, str):
        expr = calls
        if ';' in expr or '\n' in expr or '\r' in expr:
            return refusal('eval', 'one expression only with Matrix Vision off (no ";" or line breaks)')
        names = bare_names(expr)
        if names:
            return refusal('eval', 'only calls and plain values with Matrix Vision off; %s is not a call' % names[0])
        try:
            calls = parse_calls(expr)
        except ValueError as e:
            return refusal('eval', str(e))
    if not calls:
        return refusal('eval', 'no call to check')
    objects, tiles = [], []
    for call in calls:
        rows = rows_for(call.name, len(call.args))
        if not rows:
            return refusal('eval', '%s with %d argument(s) is not classified for Matrix Vision off'
                           % (call.name, len(call.args)))
        for row in rows:                                # every overload that fits must keep to In sight
            why, call_objects, call_tiles = _row_needs(call, row, me)
            if why:
                return refusal('eval', why)
            objects += call_objects
            tiles += call_tiles
    objects = list(dict.fromkeys(objects))
    tiles = list(dict.fromkeys(tiles))
    if not objects and not tiles:
        return None
    if world is None:
        return refusal('eval', 'the sight cannot be read here, so no other player\'s object or tile is checked')
    if hasattr(world, 'prefetch'):
        world.prefetch(objects, tiles)
    for who, oid in objects:
        if not world.sees(who, oid):
            return refusal('eval', "object %d of player %d is not in your player's sight now" % (oid, who))
    for x, y in tiles:
        if not world.explored(x, y):
            return refusal('eval', 'tile (%d, %d) is not explored by your player' % (x, y))
    return None


class SightWorld:
    """The live game's answers for check_eval and filter_calls: one sight job for everything asked (sight.check_all);
    anything it cannot answer is not seen."""
    def __init__(self, g, me):
        self.g, self.me = g, int(me)
        self.seen, self.expl = {}, {}

    def prefetch(self, objects=(), tiles=()):
        """Ask the game about these objects and tiles in one sight job and keep the answers."""
        import sight
        bounds = None
        if tiles:
            try:
                import tiles as tl
                w = tl.world_info(tl.Reader(self.g.read, self.g.base))
                bounds = (w['tiles_x'], w['tiles_y'])
            except Exception:
                bounds = None                           # no map: no tile is explored
        seen, explored, _now, _err = sight.check_all(self.g, self.me, objects, tiles, bounds)
        self.seen.update(seen)
        self.expl.update(explored)

    def sees(self, who, oid):
        """Does your player see object (who, id) now? Your own always; others asked once, then kept."""
        k = (int(who), int(oid))
        if k[0] == self.me:
            return True
        if k not in self.seen:
            self.prefetch([k], [])
        return bool(self.seen.get(k))

    def explored(self, x, y):
        """Is tile (x, y) explored by your player? Asked once, then kept."""
        k = (int(x), int(y))
        if k not in self.expl:
            self.prefetch([], [k])
        return bool(self.expl.get(k))


# -- named paths ------------------------------------------------------------------------------------------------------
def check_path(path, me, slot=None, op='get', record_ok=False):
    """None when a state path names your own side, the clock, the interface or the settings, else the refusal line.
    me: your player (from 1; your leader is me - 1); slot: your row in the setup's game.info.player[] (None: no row
    is yours). Static: the root and the names and indices of the steps (check_target also follows the types).
    record_ok: your whole leader record may be named (call's this, for a method of CALL_METHODS)."""
    from paths import PathError, parse
    try:
        root, steps = parse(path)
    except PathError as e:
        return refusal(op, str(e))
    if re.match(r'(va|@)', root) and re.fullmatch(r'(va|@)[:]?\s*0x[0-9a-fA-F]+(?::.+)?', root):
        return refusal(op, 'raw addresses are refused: name a path of your own side')
    rule = D.OWN_ROOTS.get(root)
    if rule is None:
        return refusal(op, '%s is not your own side, the clock, the interface or the settings' % root)
    if rule == 'any':
        return None
    if rule == 'leaders':
        if len(steps) < 2 or steps[0] != ('m', 'list') or steps[1][0] != 'i':
            return refusal(op, 'leaders: name your own record, leaders.list[%d]' % (int(me) - 1))
        if steps[1][1] != int(me) - 1:
            return refusal(op, "leaders.list[%d] is another player's record; yours is leaders.list[%d]"
                           % (steps[1][1], int(me) - 1))
        if len(steps) == 2 and record_ok:
            return None
        if len(steps) < 3 or steps[2][0] != 'm':
            return refusal(op, 'leaders.list[%d]: name a member of your own side (.score, .num_units ...); the whole '
                               "record also holds the computer's planning about the other players" % (int(me) - 1))
        if steps[2][1] not in D.LEADER_MEMBERS:
            return refusal(op, "leaders.list[%d].%s is not classified as your own side (the record also holds the "
                               "computer's planning about the other players)" % (int(me) - 1, steps[2][1]))
        return None
    if rule == 'game':
        if not steps or steps[0][0] != 'm' or steps[0][1] not in D.GAME_MEMBERS:
            return refusal(op, 'game: name a member of the clock or the settings (game.frame, game.info.map_size ...)')
        if steps[0][1] != 'info':
            return None
        if len(steps) < 2 or steps[1][0] != 'm' or steps[1][1] not in D.GAMEINFO_MEMBERS:
            return refusal(op, 'game.info: name a setting (game.info.map_size ...); not the seed or the checksums')
        if steps[1][1] != 'player':
            return None
        if len(steps) < 3 or steps[2][0] != 'i':
            return refusal(op, 'game.info.player: name one row, game.info.player[i]')
        if slot is not None and steps[2][1] == int(slot):
            return None
        if len(steps) >= 4 and steps[3][0] == 'm' and steps[3][1] in D.PLAYER_SHARED:
            return None
        return refusal(op, "game.info.player[%d] is another seat's: only %s" % (
            steps[2][1], ', '.join(sorted(D.PLAYER_SHARED))))
    return refusal(op, '%s is not classified for Matrix Vision off' % root)


def check_target(ctx, path, me, slot=None, op='get', record_ok=False):
    """check_path, then the path walked by its types (paths.evaluate's steps): a pointer may be followed only at the
    root itself (MiscAccess::console, Window::modal); past it, and any [i] on a pointer, lead to memory that cannot
    be attributed, so they are refused. -> (refusal line or None, the Value or None)."""
    why = check_path(path, me, slot, op, record_ok)
    if why:
        return why, None
    from paths import PathError, deref, parse, root_value
    root, steps = parse(path)
    try:
        v = root_value(ctx, root)
        for n, (kind, arg) in enumerate(steps):
            if v.t.kind in ('ptr', 'ref'):
                if kind == 'i' or n > 0:
                    return refusal(op, '%s follows a pointer out of the named record, which cannot be attributed'
                                   % path), None
                v = deref(ctx, v)
            if kind == 'm':
                if v.t.kind != 'class':
                    raise PathError('%s is %s, not a class' % (v.path, v.t.name))
                try:
                    m = ctx.types.member(v.t.cls, arg)
                except KeyError:
                    if v.dyn and v.dyn != v.t.cls and ctx.types.has(v.dyn):
                        m = ctx.types.member(v.dyn, arg)
                    else:
                        raise PathError('%s has no member %s' % (v.t.cls, arg))
                v = type(v)(v.addr + m.offset, m.t, v.path + '.' + arg, None)
            else:
                if v.t.kind != 'array':
                    raise PathError('%s is %s; [] needs an array' % (v.path, v.t.name))
                if not 0 <= arg < v.t.count:
                    raise PathError('index %d out of range for %s (%d elements)' % (arg, v.path, v.t.count))
                element = v.t.target
                v = type(v)(v.addr + arg * element.size, element, '%s[%d]' % (v.path, arg), None)
    except (PathError, KeyError) as e:
        return refusal(op, str(e.args[0] if e.args else e)), None
    return None, v


def derives(types, cls, base):
    """Is class cls base or derived from it (rise.pdb base classes, followed)?"""
    seen, todo = set(), [cls]
    while todo:
        c = todo.pop()
        if c == base:
            return True
        if c in seen:
            continue
        seen.add(c)
        try:
            todo += [b for _o, b in types.cls(c).bases]
        except Exception:
            pass
    return False


# -- console ----------------------------------------------------------------------------------------------------------
def check_console(line):
    """None when a console line runs on In sight (allow_sim still applies where needed), else the refusal line."""
    words = str(line).strip().split()
    if not words:
        return None                                     # console_allowed answers the empty line
    cmd = words[0].lower()
    if cmd in D.CONSOLE_INSIGHT_OK:
        return None
    if cmd in D.CONSOLE_SELECT_ONLY:
        if len(words) >= 2 and words[1].lower() == 'select':
            return None
        return refusal('console', '"%s" with an id reaches any object, seen or not: with Matrix Vision off only "%s select"'
                       % (cmd, cmd))
    if cmd in D.REVEALING_CONSOLE:
        return refusal('console', '"%s" %s' % (cmd, D.REVEALING_CONSOLE[cmd]))
    return refusal('console', '"%s" is not classified for Matrix Vision off' % cmd)


# -- hooks: trace, results --------------------------------------------------------------------------------------------
def hook_kind(name, types=None):
    """'object', 'leader' or None for a hooked function's map name (Class::method): what its this is about."""
    if not name or '::' not in name:
        return None
    cls = name.split('(')[0].rsplit('::', 1)[0]
    if cls in D.LEADER_CLASSES:
        return 'leader'
    if cls in D.OBJECT_CLASSES:
        return 'object'
    if types is not None and derives(types, cls, D.OBJECT_BASE):
        return 'object'
    return None


def call_owner(e, kind, leaders_base=None):
    """The (player from 1, id) a hooked call is about, ('leader', player from 1), or None (not attributable).
    kind 'object': the owner and id the hook read from this at the call (event 'own': [who, o]); kind 'leader':
    this inside leaders.list[i]."""
    if kind == 'object':
        own = e.get('own')
        if isinstance(own, (list, tuple)) and len(own) == 2:
            try:
                return int(own[0]) + 1, int(own[1])
            except (TypeError, ValueError):
                return None
        return None
    if kind == 'leader' and leaders_base is not None:
        try:
            off = int(str(e.get('ecx')), 16) - int(leaders_base)
        except (TypeError, ValueError):
            return None
        if 0 <= off < 8 * D.LEADER_BYTES:
            return ('leader', off // D.LEADER_BYTES + 1)
    return None


def filter_calls(events, me, kind, world=None, leaders_base=None):
    """Hooked calls -> (the ones about your own or seen objects or your own leader, the number hidden). A call that
    cannot be attributed is hidden; another player's object is asked of world (one prefetch), unknown is not seen."""
    me = int(me)
    owners = [call_owner(e, kind, leaders_base) for e in events]
    ask = list(dict.fromkeys(o for o in owners if o and o[0] != 'leader' and o[0] != me))
    if ask and world is not None and hasattr(world, 'prefetch'):
        world.prefetch(ask, [])
    kept = []
    for e, o in zip(events, owners):
        if o is None:
            continue
        if o[0] == 'leader':
            if o[1] == me:
                kept.append(e)
        elif o[0] == me or (world is not None and world.sees(*o)):
            kept.append(e)
    return kept, len(events) - len(kept)


def filter_trace(lines, me, world=None, kind='object', leaders_base=None):
    """filter_calls for trace: lines are the hook events."""
    return filter_calls(lines, me, kind, world, leaders_base)


def hidden_line(n):
    """The line that counts the calls filter_calls hid."""
    return '(%d call(s) hidden because Matrix Vision is off: it shows calls about your own or seen objects only)' % n


# -- log --------------------------------------------------------------------------------------------------------------
def log_source(e, class_of):
    """The source of a debug-output event: our own letter (H, P, C, L), the writing function's class, or None."""
    src = e.get('src')
    if src in D.OWN_LOG_SOURCES:
        return src
    caller = e.get('caller')
    if caller is None:
        return None
    try:
        return class_of(int(caller, 16) if isinstance(caller, str) else int(caller))
    except Exception:
        return None


def filter_log(events, class_of):
    """Debug-output events -> (the ones In sight shows, the number hidden). Shown: our own lines, agent errors and
    detaches, and lines written by LOG_SHOWN_SOURCES; everything else (the game log, the command manager, scripts,
    any writer not classified, a line with no known writer) is hidden."""
    kept = []
    for e in events:
        if e.get('type') in ('agent-error', 'detached'):
            kept.append(e)
            continue
        s = log_source(e, class_of)
        if s in D.OWN_LOG_SOURCES or s in D.LOG_SHOWN_SOURCES:
            kept.append(e)
    return kept, len(events) - len(kept)


def class_of_function(sym):
    """caller VA -> the class of the function containing it (rise_z.map), or None."""
    def f(va):
        hit = sym.func_at(va) if sym is not None else None
        if not hit:
            return None
        name = hit[1].split('(')[0]
        return name.rsplit('::', 1)[0] if '::' in name else name
    return f
