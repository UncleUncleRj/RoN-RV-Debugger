"""The `memory.*` API calls of Code Mode (routines and notes), as handlers for CodeOps.EXTRA_CALLS.

These calls are not tools, so check_args does not see them: each handler checks its own arguments and raises
ValueError (api_call turns it into the program's ApiError). `memory.routines.compile` is what the sandbox's
`memory.routines.run` fetches: the routine as JavaScript that sandbox.transpile made, loops guarded.
"""
import routines
import sandbox


def _args(args, path, required=(), optional=()):
    """The argument object, checked for its keys: ValueError naming the call otherwise."""
    if args is None:
        args = {}
    if not isinstance(args, dict):
        raise ValueError('%s takes one object of arguments' % path)
    for k in required:
        if k not in args:
            raise ValueError('%s needs %s' % (path, k))
    extra = sorted(set(args) - set(required) - set(optional))
    if extra:
        raise ValueError('%s has no argument %s' % (path, extra[0]))
    return args


def _text(a, key, path):
    if not isinstance(a[key], str):
        raise ValueError('%s: %s must be text' % (path, key))
    return a[key]


def save(ops, args):
    a = _args(args, 'memory.routines.save', ('name', 'code'), ('description',))
    return ops.memory.save(routines.check_name(a['name']), _text(a, 'code', 'memory.routines.save'),
                           a.get('description', ''))


def get(ops, args):
    a = _args(args, 'memory.routines.get', ('name',))
    return ops.memory.get(routines.check_name(a['name']))


def listing(ops, args):
    _args(args, 'memory.routines.list')
    return ops.memory.list()


def remove(ops, args):
    a = _args(args, 'memory.routines.remove', ('name',))
    return ops.memory.remove(routines.check_name(a['name']))


def compile_routine(ops, args):
    a = _args(args, 'memory.routines.compile', ('name',))
    r = ops.memory.get(routines.check_name(a['name']))
    js, diags = sandbox.transpile(r['code'])
    if diags:
        raise ValueError('routine %s: %s' % (r['name'], '; '.join(diags)))
    return js


def note_get(ops, args):
    a = _args(args, 'memory.notes.get', ('key',))
    return ops.memory.note_get(a['key'])


def note_set(ops, args):
    a = _args(args, 'memory.notes.set', ('key', 'value'))
    ops.memory.note_set(a['key'], a['value'])
    return None


CALLS = {
    'memory.routines.save': save,
    'memory.routines.get': get,
    'memory.routines.list': listing,
    'memory.routines.remove': remove,
    'memory.routines.compile': compile_routine,
    'memory.notes.get': note_get,
    'memory.notes.set': note_set,
}
