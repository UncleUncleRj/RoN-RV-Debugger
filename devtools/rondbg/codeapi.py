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
    'units': ('units', 'board', 'cities', 'sites', 'tile', 'seen', 'info', 'group'),
    'order': ('order', 'army', 'diplomacy', 'campaign', 'can'),
    'input': ('key', 'click', 'move', 'drag', 'wheel', 'type', 'modal', 'panel', 'camera', 'keys', 'input_test'),
    'debug': ('get', 'dump', 'set', 'call', 'eval', 'console', 'watch', 'trace', 'count', 'results', 'hooks',
              'unhook', 'log', 'members', 'find_class', 'sym'),
    'atlas': ('atlas',),
}

# Namespaces that are not tools: name -> TypeScript declaration (each filled in by the module that runs it).
EXTRA = {}

_NAMESPACE_OF = {t: ns for ns, names in NAMESPACES.items() for t in names}
_TS_TYPES = {'string': 'string', 'integer': 'number', 'number': 'number', 'boolean': 'boolean',
             'object': 'Record<string, unknown>'}

PREAMBLE = '''\
// Code Mode. run_code takes a TypeScript program (an async function body); its `return` value is the result.
// Return small flat values (counts, ids, short strings), not whole dumps.
// Calls run one at a time, in order. A refused call throws ApiError; `data.lines` of a result holds the
// tool's text. look and reply are MCP tools, not functions here. The game keeps running unless you pause it.
// Read the list of saved routines before writing a new one.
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
    m = re.search(r'[.!?](\s|$)', text)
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
    return '\n'.join(parts) + '\n'
