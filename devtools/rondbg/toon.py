"""TOON (Token-Oriented Object Notation) encoder: the subset Code Mode needs, comma-delimited, two-space indent.

Objects are `key: value` lines; arrays of primitives are `key[N]: a,b`; arrays of objects with the same
primitive-valued keys are tables `key[N]{k1,k2}:` with one row per object; other arrays are `- item` lists.
Floats print as plain decimals (no exponent) and NaN or infinity as null, as the spec's canonical numbers do.
"""
import math
import re
from decimal import Decimal
from json import dumps

_IDENT = re.compile(r'^[A-Za-z_][A-Za-z0-9_.]*$')
_NUMBERLIKE = re.compile(r'^-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?$|^0\d+$')
_SPECIAL = set(',:"\\[]{}\n\r\t')
_INDENT = '  '


def _number(value) -> str:
    if isinstance(value, float):
        if not math.isfinite(value):
            return 'null'
        if value == int(value) and abs(value) < 1e21:
            return str(int(value))
        text = format(Decimal(repr(value)), 'f')
        return text
    return str(value)


def _string(text: str) -> str:
    needs = (text == '' or text != text.strip() or any(c in _SPECIAL for c in text)
             or text.startswith('-') or text in ('true', 'false', 'null') or _NUMBERLIKE.match(text))
    return dumps(text, ensure_ascii=False) if needs else text


def _primitive(value) -> str:
    if value is None:
        return 'null'
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(value, (int, float)):
        return _number(value)
    return _string(value if isinstance(value, str) else str(value))


def _is_primitive(value) -> bool:
    return not isinstance(value, (dict, list, tuple))


def _key(key) -> str:
    text = key if isinstance(key, str) else str(key)
    return text if _IDENT.match(text) else dumps(text, ensure_ascii=False)


def _table_fields(items):
    """The shared key list when every item is an object of primitives with the same keys, else None."""
    if not items or not all(isinstance(i, dict) and i for i in items):
        return None
    keys = list(items[0].keys())
    for item in items:
        if list(item.keys()) != keys or not all(_is_primitive(v) for v in item.values()):
            return None
    return keys


def _array(label: str, items, depth: int) -> list[str]:
    pad = _INDENT * depth
    count = len(items)
    if all(_is_primitive(i) for i in items):
        values = ','.join(_primitive(i) for i in items)
        return ['%s%s[%d]:%s' % (pad, label, count, ' ' + values if count else '')]
    fields = _table_fields(items)
    if fields is not None:
        head = '%s%s[%d]{%s}:' % (pad, label, count, ','.join(_key(k) for k in fields))
        rows = [_INDENT * (depth + 1) + ','.join(_primitive(i[k]) for k in fields) for i in items]
        return [head] + rows
    lines = ['%s%s[%d]:' % (pad, label, count)]
    for item in items:
        lines.extend(_list_item(item, depth + 1))
    return lines


def _list_item(item, depth: int) -> list[str]:
    pad = _INDENT * depth
    if _is_primitive(item):
        return [pad + '- ' + _primitive(item)]
    if isinstance(item, dict):
        if not item:
            return [pad + '-']
        inner = _object(item, depth + 1)
        return [pad + '- ' + inner[0][len(pad) + len(_INDENT):]] + inner[1:]
    inner = _array('', list(item), depth)
    return [pad + '- ' + inner[0][len(pad):]] + inner[1:]


def _object(obj: dict, depth: int) -> list[str]:
    pad = _INDENT * depth
    lines = []
    for key, value in obj.items():
        label = _key(key)
        if isinstance(value, dict):
            lines.append('%s%s:' % (pad, label))
            lines.extend(_object(value, depth + 1))
        elif isinstance(value, (list, tuple)):
            lines.extend(_array(label, list(value), depth))
        else:
            lines.append('%s%s: %s' % (pad, label, _primitive(value)))
    return lines


def encode(value) -> str:
    """The TOON text of a JSON-like value."""
    if isinstance(value, dict):
        return '\n'.join(_object(value, 0))
    if isinstance(value, (list, tuple)):
        return '\n'.join(_array('', list(value), 0))
    return _primitive(value)
