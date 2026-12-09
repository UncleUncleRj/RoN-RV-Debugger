"""The engine slot: one rvdbg engine at a time, held by the named mutex Local\\rvdbg-daemon (appmode.MUTEX).

The app's engine and standalone rondbg (Claude Code's, state in %LOCALAPPDATA%\\rondbg\\state) run the same
code and share the slot. In app mode the app takes the slot back from a standalone rondbg: an idle one is
asked to shut down at once; one that runs a game only when the person pressed Restart engine
(RVDBG_TAKE_OVER=1), because its shutdown ends that game and puts the settings back. Whatever still stands in
the way becomes one sentence that the engine prints as "error: <sentence>" before it exits with BUSY_EXIT;
the host shows that sentence in its engine banner.

Standard library only and no Windows calls of its own (the mutex comes in as a function), so its tests run
anywhere.
"""
import json
import socket
import time

BUSY_EXIT = 3               # the engine's exit code when the slot stays taken
STATUS_TIMEOUT_S = 5
SHUTDOWN_TIMEOUT_S = 60     # its reply comes after the game it ran is stopped
FREE_WAIT_S = 30            # then the slot must be free within this (its exit is 0.3 s after the reply)
POLL_S = 0.25

UNKNOWN = ('another rvdbg engine holds the engine slot and names no port; end the python.exe that runs '
           'daemon.py in Task Manager, then press Restart engine')
GAME = ('a standalone rvdbg engine (pid %s, started outside RoN-RV-Debugger) is running a game; press Restart engine '
        'to stop that game and start this engine')
NO_ANSWER = ('a standalone rvdbg engine (pid %s) holds the engine slot but does not answer; end that python.exe in '
             'Task Manager, then press Restart engine')
STILL = ('a standalone rvdbg engine (pid %s) was asked to shut down but still holds the engine slot after %d s; '
         'press Restart engine to try again')


def read_port_file(path):
    """A port file's object (port, pid, token...), or None when it is missing or unreadable."""
    try:
        info = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return info if isinstance(info, dict) and 'port' in info else None


def ask(info, op, timeout):
    """One request to the daemon a port file names; its reply, or None when it cannot be reached or answers
    nothing readable. '_source' 'host': this is the app, not the agent."""
    req = {'id': 1, 'op': op, 'args': {'_source': 'host'}}
    if info.get('token'):
        req['token'] = info['token']
    try:
        with socket.create_connection(('127.0.0.1', int(info['port'])), timeout=timeout) as s:
            s.settimeout(timeout)
            s.sendall((json.dumps(req) + '\n').encode('utf-8'))
            buf = b''
            while not buf.endswith(b'\n'):
                chunk = s.recv(1 << 16)
                if not chunk:
                    break
                buf += chunk
        rep = json.loads(buf.decode('utf-8'))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return rep if isinstance(rep, dict) else None


def runs_game(status_reply):
    """True when a status reply names a game (the host's own test: data.game is an object)."""
    data = status_reply.get('data') if status_reply.get('ok') else None
    return isinstance(data, dict) and isinstance(data.get('game'), dict)


def take(try_lock, holder_file, take_over, log, sleep=time.sleep, clock=time.monotonic):
    """The slot for this engine: (handle, None) once it is ours, else (None, the sentence that says why not).

    try_lock() returns the mutex handle or None while another engine holds it. holder_file is standalone
    rondbg's port file. take_over: the person pressed Restart engine, so a game the other engine runs is
    stopped too. log(line) records each step for the host's log."""
    h = try_lock()
    if h:
        return h, None
    info = read_port_file(holder_file)
    if info is None:
        return None, UNKNOWN
    pid = info.get('pid', '?')
    status = ask(info, 'status', STATUS_TIMEOUT_S)
    if status is None:
        return None, NO_ANSWER % pid
    if runs_game(status) and not take_over:
        return None, GAME % pid
    log('a standalone rvdbg engine (pid %s) holds the engine slot%s; asking it to shut down' % (
        pid, ' and runs a game (Restart engine takes over)' if runs_game(status) else ''))
    if ask(info, 'shutdown', SHUTDOWN_TIMEOUT_S) is None:
        return None, NO_ANSWER % pid
    end = clock() + FREE_WAIT_S
    while True:
        h = try_lock()
        if h:
            log('a standalone rvdbg engine (pid %s) shut down; the engine slot is ours' % pid)
            return h, None
        if clock() >= end:
            return None, STILL % (pid, FREE_WAIT_S)
        sleep(POLL_S)
