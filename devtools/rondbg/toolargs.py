"""Argument checks for a tool call against its inputSchema: shared by the MCP server and Code Mode."""
import json


_TYPES = {
    'string': lambda v: isinstance(v, str),
    'integer': lambda v: isinstance(v, int) and not isinstance(v, bool)
    or isinstance(v, float) and v.is_integer(),
    'number': lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    'boolean': lambda v: isinstance(v, bool),
    'array': lambda v: isinstance(v, list),
    'object': lambda v: isinstance(v, dict),
}


def _check_value(name, v, spec):
    """None, or why v does not fit its property's schema (type, enum, array items)."""
    t = spec.get('type')
    if t and not _TYPES[t](v):
        return '%s must be %s %s' % (name, 'an' if t[0] in 'aeiou' else 'a', t)
    if 'enum' in spec and v not in spec['enum']:
        return '%s must be one of %s' % (name, ', '.join(json.dumps(x) for x in spec['enum']))
    if t == 'array' and 'items' in spec:
        for i, x in enumerate(v):
            err = _check_value('%s[%d]' % (name, i), x, spec['items'])
            if err:
                return err
    return None


def check_args(tool, args):
    """None, or the reason the arguments do not fit the tool's schema (returned to the agent as isError)."""
    schema = tool['inputSchema']
    props = schema.get('properties', {})
    for k in schema.get('required', []):
        if k not in args:
            return 'missing required argument: ' + k
    for k, v in args.items():
        if k not in props:
            return 'unknown argument: %s (allowed: %s)' % (k, ', '.join(props) or 'none')
        err = _check_value(k, v, props[k])
        if err:
            return err
    one_of = tool.get('one_of')
    if one_of and not any(args.get(k) not in (None, '') for k in one_of):
        return 'give one of: ' + ', '.join(one_of)
    return None


def clean(tool, args):
    """Integer-valued floats (1.0) to ints for integer properties."""
    props = tool['inputSchema'].get('properties', {})
    out = {}
    for k, v in args.items():
        if props.get(k, {}).get('type') == 'integer' and isinstance(v, float):
            v = int(v)
        out[k] = v
    return out
