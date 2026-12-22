r"""Where Code Mode's two dependencies live: mini-racer (V8 for Python) and the TypeScript compiler.

A payload build puts mini-racer into the embedded Python's site-packages and the compiler at
vendor\typescript.js; a developer's checkout gets both from tools\codemode_deps.py into the git-ignored vendor
folder. Everything that needs either asks here, so a missing one is one line that names the fix.
"""
import importlib
import sys
from pathlib import Path

VENDOR = Path(__file__).resolve().parent / 'vendor'

_FIX = 'run tools\\codemode_deps.py'


def _import_mini_racer():
    return importlib.import_module('py_mini_racer')


def _missing(what):
    return 'Code Mode needs %s: %s' % (what, _FIX)


def mini_racer():
    r"""The py_mini_racer module: from site-packages first, else from vendor\site."""
    try:
        return _import_mini_racer()
    except ImportError:
        pass
    site = str(VENDOR / 'site')
    if site not in sys.path:
        sys.path.append(site)
    try:
        return _import_mini_racer()
    except ImportError:
        raise RuntimeError(_missing('mini-racer')) from None


def typescript_js():
    """The path of the TypeScript compiler's single-file build."""
    path = VENDOR / 'typescript.js'
    if not path.is_file():
        raise RuntimeError(_missing('the TypeScript compiler'))
    return path


def status():
    """(True, '') when both are usable, else (False, one line naming what is missing and the fix)."""
    for find in (mini_racer, typescript_js):
        try:
            find()
        except RuntimeError as e:
            return False, str(e)
    return True, ''
