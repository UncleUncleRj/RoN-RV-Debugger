"""The engine tests' own folders (app mode).

The engine fixes its folders when it is imported (appmode.py), so each test module imports this first,
before any engine module. The whole test run then keeps its state in a new temporary folder
(RVDBG_STATE, removed at exit) and the person's screenshots in a temporary Pictures folder: never the
program's own folders, never rondbg's. The calling shell's RVDBG_ variables are dropped first, so a
shell that runs the program (or its Claude Code session) changes nothing here.
"""
import atexit
import os
import shutil
import tempfile
from pathlib import Path

for _name in [k for k in os.environ if k.upper().startswith('RVDBG_')]:
    del os.environ[_name]

ROOT = Path(tempfile.mkdtemp(prefix='rvdbg-tests-'))
os.environ['RVDBG_STATE'] = str(ROOT / 'state')
os.environ['RVDBG_USER_SHOTS'] = str(ROOT / 'Pictures')
atexit.register(shutil.rmtree, str(ROOT), True)
