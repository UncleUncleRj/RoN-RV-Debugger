"""The Code Mode API: the tool table seen as TypeScript functions, grouped in namespaces.

A program run by run_code calls `game.start({...})`, `units.units()`, ...; each call goes to the tool of the
same name through the sandbox's `__bridge`. The declarations (the agent's reference) and the JavaScript
prelude (what the sandbox runs first) are both generated here from mcp_tools.TOOLS, so they cannot drift.
"""
import json
import re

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
              'unhook', 'log', 'members', 'find_class', 'sym', 'probe'),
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

# Namespaces that are not tools: name -> TypeScript declaration (each filled in by the module that runs it).
EXTRA = {'memory': _MEMORY_TS, 'sweep': _SWEEP_TS}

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
    return ' '.join(line.split()).replace('*/', '* /')


def _declare(tool):
    schema = tool['inputSchema']
    props = schema.get('properties', {})
    required = set(schema.get('required', []))
    head = '  /** %s */\n' % _first_sentence(tool['description'])
    if not props:
        return head + '  function %s(args?: {}): Promise<any>;\n' % tool['name']
    lines = ['    %s%s: %s;' % (k, '' if k in required else '?', _ts_type(v)) for k, v in props.items()]
    opt = '' if required else '?'
    return head + '  function %s(args%s: {\n%s\n  }): Promise<any>;\n' % (tool['name'], opt, '\n'.join(lines))


def declarations():
    """TypeScript `declare namespace` blocks, one per namespace, one function per tool."""
    out = []
    for ns, names in NAMESPACES.items():
        body = ''.join(_declare(mcp_tools.BY_NAME[n]) for n in names)
        out.append('declare namespace %s {\n%s}\n' % (ns, body))
    return '\n'.join(out)


def reference():
    """What api_reference returns: the preamble, the generated declarations, then the extra namespaces."""
    return '\n'.join([PREAMBLE, declarations()] + list(EXTRA.values()))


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
