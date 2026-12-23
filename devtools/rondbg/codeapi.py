"""The Code Mode API: the tool table seen as TypeScript functions, grouped in namespaces.

A program run by run_code calls `game.start({...})`, `units.units()`, ...; each call goes to the tool of the
same name through the sandbox's `__bridge`. The declarations (the agent's reference) and the JavaScript
prelude (what the sandbox runs first) are both generated here from mcp_tools.TOOLS, so they cannot drift.
The agent gets them in pieces: index(), every function in one short line, and declaration(name), one in full.
"""
import difflib
import json
import re
import textwrap

import mcp_tools

# Tools the agent keeps as MCP tools (a picture, the user's messages, the program's own state) and one that
# the functions cover (frame is look's raw form).
VISIBLE = ('look', 'reply', 'status')
DROPPED = ('frame',)
# The two tools of Code Mode itself: neither is a function of the API.
CODE_TOOLS = mcp_tools.CODE_TOOLS

NAMESPACES = {
    'game': ('start', 'stop', 'restart', 'menu', 'ctw', 'quick_match', 'state', 'wait', 'pause', 'resume',
             'unpause', 'step', 'options', 'playcheck', 'notices', 'events', 'inbox', 'screenshot', 'mark',
             'chat', 'view'),
    'units': ('units', 'roster', 'board', 'cities', 'sites', 'tile', 'seen', 'info', 'group'),
    'order': ('plan', 'order', 'army', 'diplomacy', 'campaign', 'can'),
    'input': ('key', 'click', 'move', 'drag', 'wheel', 'type', 'modal', 'panel', 'camera', 'keys', 'input_test'),
    'debug': ('get', 'dump', 'set', 'call', 'eval', 'console', 'watch', 'trace', 'count', 'results', 'hooks',
              'unhook', 'log', 'incident', 'members', 'find_class', 'sym', 'probe'),
    'atlas': ('atlas',),
}

_MEMORY_TS = '''\
declare namespace memory {
  namespace routines {
    /** Save a program under a name (a-z, 0-9, _ and -; up to 48 characters); it can be run again in any session. */
    function save(args: {
      name: string;
      code: string;
      description?: string;
    }): Promise<{ name: string; description: string; saved: string }>;
    /** One saved routine with its code. */
    function get(args: { name: string }): Promise<{ name: string; description: string; code: string; saved: string }>;
    /** Every saved routine (name, description, saved), without code. */
    function list(): Promise<{ name: string; description: string; saved: string }[]>;
    /** Delete a saved routine; true when it existed. */
    function remove(args: { name: string }): Promise<boolean>;
    /** Run a saved routine: its code is a program body with `args`, the namespaces and its own `return`. */
    function run(args: { name: string; args?: unknown }): Promise<any>;
  }
  namespace notes {
    /** A saved note's value, or null. */
    function get(args: { key: string }): Promise<any>;
    /** Keep a value (anything JSON can hold) under a key, across sessions. */
    function set(args: { key: string; value: unknown }): Promise<null>;
  }
}
'''

_SWEEP_TS = '''\
declare namespace sweep {
  /** How a run ended, its folder, the game time it reached, the scores at its end, its incidents, collect's value. */
  interface Row {
    seed: number;
    run: string | null;
    ended: "time" | "victory" | "defeat" | "crash" | "hang" | "refused" | "loaded" | "cancelled";
    game_time_s: number | null;
    scores: Record<string, number>;
    incidents: number;
    data: any;
  }
  /** Play one battle setup ({options, players, agent}, as the window's New battle; no seed) over many map seeds,
   * one match each, in the background; returns at once. seeds, or count seeds from start (else drawn at random);
   * at most 500. Each run plays `minutes` game minutes (default 5; until_end: stops at victory or defeat;
   * load_only: stops once the match plays). collect: a program body run before each match stops, with args
   * {seed, run, ended}; its return value is the row's data. One sweep at a time; while it runs a program may call
   * only game.state, game.inbox, game.notices, atlas.atlas, memory.* and sweep.*, so its start or stop is refused
   * (sweep.cancel first); a start or stop from the viewer, the CLI or an MCP tool cancels the sweep. */
  function start(args: {
    setup: Record<string, unknown>;
    seeds?: number[];
    count?: number;
    start?: number;
    minutes?: number;
    until_end?: boolean;
    load_only?: boolean;
    collect?: string;
  }): Promise<{ id: string; lines: string[] }>;
  /** How far a sweep is: runs done of the total, the seed playing now (null when none). */
  function status(args: { id: string }): Promise<{ id: string; done: number; total: number; current: number | null; lines: string[] }>;
  /** A sweep's rows so far, one per seed. */
  function result(args: { id: string }): Promise<{ rows: Row[]; lines: string[] }>;
  /** Stop a sweep: its current match stops, the seeds not played end "cancelled". */
  function cancel(args: { id: string }): Promise<{ id: string; lines: string[] }>;
}
'''

# What plancustom.py gives the code of a rule and takes back from it (view_json, Answer).
RULE_TS = '''\
/** A standing rule of your own: plan({rules: [{rule: "custom", name, every, why, code}]}), or routine: a saved routine's
 * name in place of code. every: game seconds between runs (default 10, at least 5); why: what no ready-made rule does.
 * code is a program body with two variables, `view: rule.View` and `memo` (what the last run gave back, null at first);
 * it returns a rule.Answer or nothing. A run has 2 s and 64 MB. It sends nothing: it may only call game.state,
 * game.options, units.units, cities, sites, tile, seen, board, info and order.can. It is tried once when you send it.
 * Example: const free = view.army.filter(u => u.type === "Hoplites" && u.idle && !u.busy);
 *   return free.length ? {orders: [{verb: "move", ids: free.map(u => u.id), x: 44, y: 28}]} : {}; */
declare namespace rule {
  /** The match as you may see it. Tiles for x, y; null: not known, or none. */
  interface View {
    t: number;                          // game seconds
    me: number;                         // your player
    age: string; age_index: number;
    treasury: Amounts; per_min: Amounts;
    claimed: Required<Amounts>;         // of the treasury, what orders, earlier rules and the budget keep: not yours
    pop: number; pop_cap: number;
    techs: Record<string, number>;      // science, commerce, civic, military: the level
    units: Unit[]; army: Unit[]; idle_citizens: Unit[];     // all of yours; the military ones; the Citizens standing idle
    buildings: Building[];
    cities: { name: string; x: number; y: number; radius: number }[];
    goods: { type: string; x: number; y: number }[];        // rare resources in your territory
    caravan_max: number | null;
    enemies: { who: number; id: number; type: string; x: number; y: number; military: boolean }[];  // an order's target: `${who}:${id}`
    wonders: { who: number; name: string; id: number | null; percent: number }[];    // started, everybody's
  }
  type Amounts = { food?: number; timber?: number; wealth?: number; knowledge?: number; metal?: number; oil?: number };
  interface Unit {
    id: number; type: string; x: number; y: number; military: boolean; hp: number; max_hp: number;
    idle: boolean; inside: boolean;
    job: "gather" | "build" | "repair" | "move" | "attack" | "guard" | "inside" | "other" | "idle";
    at: number | null;                  // your building it is at
    target: number | string | null; builds: number | string | null;     // 12: yours, "2:45": another player's
    goal: [number, number] | null; gathers: string | null; group: string | null;
    busy: boolean;                      // an order has it: a rule's order leaves it out
  }
  interface Building {
    id: number; type: string; x: number; y: number; hp: number; max_hp: number; built: boolean;
    queued: number;                     // units and research in its queue
    room: number | null;                // for gatherers
    city: string | null;
  }
  interface Answer {
    /** At most 20, as in plan's orders, without after and within. What cannot go now (money, a full queue, more than 2
     * units queued in a building) is dropped and told in the report: return it again while you want it. */
    orders?: Record<string, unknown>[];
    wake?: string;                      // wakes you with this text, once while it stays the same but for its numbers
    memo?: unknown;                     // kept for the next run; at most 2000 characters as JSON
  }
}
'''

# Declarations that are not tools: namespace -> TypeScript (each filled in by the module that runs it).
EXTRA = {'memory': _MEMORY_TS, 'sweep': _SWEEP_TS, 'rule': RULE_TS}

# What each function gives, in the few words of its index line; its path and arguments come from the tool table, and
# a tool without an entry gets the start of its description.
SHORT = {
    'start': 'start the game; autostart: straight into a match',
    'stop': 'stop the game, restore its settings',
    'restart': 'the same match from the beginning',
    'menu': 'start the game at its main menu (ends a running game)',
    'ctw': 'new Conquer the World campaign (ends a running game)',
    'quick_match': 'start a random match (ends a running game)',
    'state': 'time, paused or not; each player: age, treasury, income, techs',
    'wait': 'let game seconds pass (at most 120), or wait for frame, playing, menu',
    'pause': 'pause the match',
    'resume': 'let it run again',
    'unpause': 'wait until it plays, then unpause',
    'step': 'run a paused match some frames (15 = 1 s)',
    'options': "your objects' buttons (upgrade, train, Market ...): cost or why not",
    'playcheck': 'your match against the play rules',
    'notices': "the game's latest messages",
    'events': 'what happened (attacks, losses ...), told once',
    'inbox': "the person's messages",
    'screenshot': 'keep the picture as a file',
    'mark': 'mark this moment in the record',
    'chat': "say a line in the game's chat",
    'view': 'where the person watches',
    'units': 'units by type: tiles, ids, hurt; yours: buildings too',
    'roster': 'what your units do, by city and job; idle ones with free work',
    'board': 'text map: defences, cities, armies, your groups, distances',
    'cities': 'your cities: buildings, what each lacks and where it fits',
    'sites': 'free spots for a building, best first',
    'tile': 'one tile: land, owner, objects; build: can it stand here',
    'seen': "the other players' units and buildings",
    'info': 'a unit, building, Wonder or tech: cost, stats, effects, counters',
    'group': 'save, change, drop, list groups; then @NAME works as ids',
    'plan': 'the plan tool in a program; sleeps within timeout_ms',
    'order': 'one order by verb: move, attack, build, train, use ...',
    'army': 'army to a tile; order: move, attack-to, patrol, explore',
    'diplomacy': 'verb: show, war, propose, accept, reject, help, refuse ...',
    'campaign': 'Conquer the World map; verb: show, map, move, fight, end ...',
    'can': 'what buildings can train and research now: cost or why not',
    'key': "press a key, or a command row's key (input.keys)",
    'click': 'click at a pixel',
    'move': 'move the mouse',
    'drag': 'press, move, release (box-select)',
    'wheel': 'turn the wheel, in notches',
    'type': 'type into the focused box',
    'modal': 'the open window as text; press: click a control',
    'panel': 'the command panel as text: selection, buttons',
    'camera': "move the person's view: tile, unit, follow: army, off, ids",
    'keys': 'the hotkey rows',
    'input_test': 'check the virtual input',
    'get': 'read game memory by a path of names',
    'dump': 'same as get',
    'set': 'write a number; allow_write: true',
    'call': 'call a game function; allow_write: true',
    'eval': 'a script expression',
    'console': 'a developer-console line',
    'watch': 'the code that writes a location',
    'trace': 'log calls of a function',
    'count': 'count calls of functions',
    'results': "calls start's trace recorded",
    'hooks': 'active hooks',
    'unhook': 'remove a hook, or all',
    'log': "the game's debug output",
    'incident': "a severe problem's files; guess: write yours",
    'members': 'a class layout',
    'find_class': 'classes by regex',
    'sym': 'a symbol by name or regex',
    'probe': 'registers and memory at an instruction',
    'atlas': 'search the engine documentation',
}

# The index lines of what is not a tool (EXTRA), then the rules a program must know (PREAMBLE has them all).
_INDEX_EXTRA = '''\
memory.routines.save({name, code, description?}), get({name}), list(), remove({name}), run({name, args?}): programs \
kept across sessions; list them first. memory.notes.get({key}), set({key, value}): kept values
sweep.start({setup, seeds?, count?, start?, minutes?, until_end?, load_only?, collect?}), status({id}), result({id}), \
cancel({id}): one battle setup on many map seeds, in the background
rule.View, rule.Answer: types for the code of your own plan rule; read name "rule" first

'''
_INDEX_RULES = '''\
- Every function takes one object and resolves to data, its text in .lines: (await game.state()).lines. A refusal throws ApiError.
- ids is one string: "31 32" or "@GROUP". x, y are tiles; in input.* pixels (camera: tiles).
- Return small flat values (functions become null); console.log too. Calls run one at a time; the game runs on.
- Strict mode, no eval or Function constructor; wait with sleep(ms), not setTimeout. look and reply are tools, not functions.
'''

_NAMESPACE_OF = {t: ns for ns, names in NAMESPACES.items() for t in names}
_TS_TYPES = {'string': 'string', 'integer': 'number', 'number': 'number', 'boolean': 'boolean',
             'object': 'Record<string, unknown>'}

PREAMBLE = '''\
// Code Mode. run_code takes a TypeScript program (an async function body); its `return` value is the result.
// Return small flat values (counts, ids, short strings), not whole dumps.
// Calls run one at a time, in order. A refused call throws ApiError. A call returns the tool's data; its text
// lines are in `.lines` (e.g. `(await game.state()).lines`). look and reply are MCP tools, not functions here. The game keeps running unless you pause it.
// plan is an MCP tool too, and the better way to take your turn: it sleeps until the report. order.plan in a program
// counts against timeout_ms and returns in time without a report when that is nearly up. What order.plan answered
// and the program neither returns nor logs is added to run_code's reply.
// Read the list of saved routines before writing a new one.
// Programs run in strict mode (declare every variable). `eval` and the Function constructors are not
// available. Wait with sleep(ms), not setTimeout(fn, 0), which fails in this V8 host. A function in the
// return value becomes null (in an object its key is dropped), so return plain data. console.log lines
// come back with the result.

declare function sleep(ms: number): Promise<void>;
'''

_MEMORY_JS = '''\
const memory = {
  routines: {
    save: (a) => __call("memory.routines.save", a),
    get: (a) => __call("memory.routines.get", a),
    list: (a) => __call("memory.routines.list", a),
    remove: (a) => __call("memory.routines.remove", a),
    run: async (a) => {
      if (a === null || typeof a !== "object" || typeof a.name !== "string") throw new ApiError("memory.routines.run needs a name");
      return __runRoutine(await __call("memory.routines.compile", {name: a.name}), a.args ?? {});
    },
  },
  notes: {
    get: (a) => __call("memory.notes.get", a),
    set: (a) => __call("memory.notes.set", a),
  },
};
'''

_SWEEP_JS = '''\
const sweep = {
  start: (a) => __call("sweep.start", a),
  status: (a) => __call("sweep.status", a),
  result: (a) => __call("sweep.result", a),
  cancel: (a) => __call("sweep.cancel", a),
};
'''


def function_of(tool_name):
    """The program-side path of a tool: 'start' -> 'game.start'."""
    return '%s.%s' % (_NAMESPACE_OF[tool_name], tool_name)


def tool_of(path):
    """The tool a path such as 'game.start' calls, or None when no function has that path."""
    ns, _, name = path.partition('.')
    return name if name in NAMESPACES.get(ns, ()) else None


def _ts_type(spec):
    if 'enum' in spec:
        return ' | '.join(json.dumps(v) for v in spec['enum'])
    t = spec.get('type')
    if t == 'array':
        item = spec.get('items', {'type': 'string'})
        return ('(%s)[]' if 'enum' in item else '%s[]') % _ts_type(item)
    return _TS_TYPES.get(t, 'unknown')


def _first_sentence(text):
    # "e.g." and "i.e." do not end a sentence.
    m = re.search(r'(?<!\be\.g)(?<!\bi\.e)[.!?](\s|$)', text)
    line = text[:m.start() + 1] if m else text
    return _comment(line)


def _comment(text):
    """text as one line that is safe inside a TypeScript comment."""
    return ' '.join(text.split()).replace('*/', '* /')


def _declare(tool, full=False):
    """One tool's declaration. full: with its whole description and what each argument means; a tool the agent also
    has as an MCP tool (plan) keeps the first sentence, for its own listing says the rest."""
    schema = tool['inputSchema']
    props = schema.get('properties', {})
    required = set(schema.get('required', []))
    whole = full and tool['name'] not in mcp_tools.CODE_VISIBLE
    head = '  /** %s */\n' % (_comment if whole else _first_sentence)(tool['description'])
    if not props:
        return head + '  function %s(args?: {}): Promise<any>;\n' % tool['name']
    lines = ['    %s%s: %s;' % (k, '' if k in required else '?', _ts_type(v)) for k, v in props.items()]
    if full:
        lines = [line + ('  // ' + _comment(v['description']) if v.get('description') else '')
                 for line, v in zip(lines, props.values())]
    opt = '' if required else '?'
    return head + '  function %s(args%s: {\n%s\n  }): Promise<any>;\n' % (tool['name'], opt, '\n'.join(lines))


def _block(ns, names, full=False):
    """The `declare namespace` block of these functions."""
    return 'declare namespace %s {\n%s}\n' % (ns, ''.join(_declare(mcp_tools.BY_NAME[n], full) for n in names))


def declarations():
    """TypeScript `declare namespace` blocks, one per namespace, one function per tool."""
    return '\n'.join(_block(ns, names) for ns, names in NAMESPACES.items())


def reference():
    """The whole API: the preamble, the generated declarations, then the extra ones."""
    return '\n'.join([PREAMBLE, declarations()] + list(EXTRA.values()))


def _index_line(tool_name):
    """'units.roster({city?, job?}): what it gives'."""
    tool = mcp_tools.BY_NAME[tool_name]
    schema = tool['inputSchema']
    required = schema.get('required', [])
    names = ', '.join(k + ('' if k in required else '?') for k in schema.get('properties', {}))
    gives = SHORT.get(tool_name) or textwrap.shorten(_first_sentence(tool['description']), 70, placeholder=' ...')
    return '%s(%s): %s\n' % (function_of(tool_name), '{%s}' % names if names else '', gives)


# What a player of a match does not call: games are started and stopped for it, the record is the person's.
_NOT_PLAY = ('start', 'stop', 'menu', 'ctw', 'quick_match', 'screenshot', 'mark', 'view', 'step', 'input_test')
# What it seldom calls, so its line is read on request and not carried through every turn: `plan` is its tool and
# tells what these reads give; the mouse and keys are for the steps no order can do.
_SELDOM = ('plan', 'wait', 'unpause', 'playcheck', 'notices', 'events',
           'key', 'click', 'move', 'drag', 'wheel', 'type', 'panel', 'keys')
_PLAY_SPACES = ('game', 'units', 'order', 'input')
_PLAY_REST = ('More: the mouse and keys (api_reference({name: "input"})), game.wait, events, notices, playcheck, '
              'debug.*, atlas, memory.*, your own rule: api_reference().\n')


def index(play=False):
    """Every function in one short line (its path, its arguments, `?` when optional, what it gives), a block per
    namespace, then the rules a program must know. play: only what the player of a match calls often, and a line
    that says where the rest is."""
    if not play:
        blocks = [''.join(map(_index_line, names)) for names in NAMESPACES.values()]
        return '\n'.join(blocks + [_INDEX_EXTRA + _INDEX_RULES]).rstrip()
    blocks = [''.join(_index_line(n) for n in NAMESPACES[ns] if n not in _NOT_PLAY + _SELDOM)
              for ns in _PLAY_SPACES]
    return '\n'.join(blocks + [_PLAY_REST + _INDEX_RULES]).rstrip()


def declaration(name):
    """The TypeScript of one function ('units.roster', or 'roster') with what each argument means, of a whole namespace
    ('units', 'memory', 'sweep', 'rule'), or of everything ('all'); None when there is no such name."""
    name = str(name).strip().removesuffix('()')
    if name == 'all':
        return reference()
    ns = name.partition('.')[0]
    if ns in EXTRA:                 # memory.*, sweep.* and rule.* share their types: always the whole block
        return EXTRA[ns]
    if name in NAMESPACES:
        return _block(name, NAMESPACES[name])
    tool_name = tool_of(name) or (name if name in _NAMESPACE_OF else None)
    return _block(_NAMESPACE_OF[tool_name], [tool_name], full=True) if tool_name else None


def nearest(name):
    """The paths of the functions a wrong name may have meant, the likeliest first; at most 5."""
    word = str(name).strip().removesuffix('()').lower().rpartition('.')[2]
    close = difflib.get_close_matches(word, _NAMESPACE_OF, n=5, cutoff=0.5)
    close += [t for t in _NAMESPACE_OF if word and word in t and t not in close]
    return [function_of(t) for t in close[:5]]


def prelude_js():
    """JavaScript the sandbox runs before a program: ApiError, __call and one object per namespace."""
    parts = ['class ApiError extends Error { constructor(m) { super(m); this.name = "ApiError"; } }',
             'const __call = async (p, a) => { const r = JSON.parse(await __bridge(p, JSON.stringify(a ?? {}))); '
             "if ('e' in r) throw new ApiError(r.e); return r.v; };"]
    for ns, names in NAMESPACES.items():
        fns = ', '.join('%s: (a) => __call(%s, a)' % (n, json.dumps('%s.%s' % (ns, n))) for n in names)
        parts.append('const %s = { %s };' % (ns, fns))
    parts += [_MEMORY_JS, _SWEEP_JS]
    return '\n'.join(parts) + '\n'
