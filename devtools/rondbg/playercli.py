"""The command `play`: arguments in, players run to their end, the last line out.

The main agent runs it once a match as a background command and reads what it printed when it ends, so standard output
carries only that: the player's report, or why there is no player.
"""
import os
import sys
import threading

import playerfiles
import playerrun
import playerslot
import winproc

BRIEF_WAIT_S = 5.0      # a caller's pipe that stays open and empty must not hold the match up


def _say(line):
    print(line, flush=True)


def piped_brief(stream=None, wait_s=BRIEF_WAIT_S):
    """The brief on stdin when that is no terminal: what came until its end, or within wait_s; '' without one."""
    stream = sys.stdin if stream is None else stream
    try:
        if stream is None or stream.isatty():
            return ''
        fd = stream.fileno()
    except (OSError, ValueError):
        return ''
    parts = []

    def read():
        try:
            while part := os.read(fd, 1 << 16):     # not the stream's own read: its lock would hang the exit
                parts.append(part)
        except OSError:
            pass
    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    reader.join(wait_s)
    return b''.join(parts).decode('utf-8-sig', 'replace').strip()


def stop(slot):
    """play --stop."""
    done = slot.stop()
    if done is None:
        _say('the player could not be stopped')
        return 1
    _say('player stopped' if done else 'no player runs')
    return 0


def _started(request):
    """Tells the engine a new player's session. An engine that does not answer now stops no player: the watch ends it
    when the engine stays away."""
    def tell(session):
        try:
            request('player_event', {'kind': 'started', 'session': session, '_source': 'hook'}, 10)
        except (SystemExit, OSError, ValueError):
            pass
    return tell


def _overdue(request):
    """Asks the engine whether a player ignores its handover. An engine that does not answer says no."""
    def ask(session):
        try:
            rep = request('player_event', {'kind': 'overdue', 'session': session, '_source': 'hook'}, 10)
        except (SystemExit, OSError, ValueError):
            return False
        return bool(rep.get('ok') and (rep.get('data') or {}).get('overdue'))
    return ask


def _play(ns, slot, request, engine_pid):
    """Prepare the players and run them -> the exit code."""
    try:
        launch = playerfiles.prepare(playerfiles.pack_folder(ns.folder), ns.model)
    except playerfiles.NoPlayer as e:
        _say(playerrun.NO_PLAYER % e)
        return 2
    brief = (ns.brief or '').strip() or piped_brief() or playerrun.DEFAULT_BRIEF
    # every shell above, not the nearest alone: that one is rvdbg.cmd's own cmd.exe, which outlives the caller's
    parents = winproc.watch(winproc.ancestors(os.getpid()))
    watch = playerrun.Watch(parents, lambda: winproc.alive(engine_pid()))
    run = playerrun.Runner(launch, slot, watch, _started(request), playerfiles.player_dir(),
                           overdue=_overdue(request))
    try:
        return playerrun.play(run, brief, _say)
    except playerrun.Stopped as e:
        if e.line:
            _say(e.line)
        return e.code
    finally:
        winproc.close(parents)


def main(ns, request, engine_pid):
    """Run `play` with its parsed arguments. request(op, args, timeout) sends an op to the engine, engine_pid() is
    the engine's process id or None. -> the exit code."""
    slot = playerslot.Slot(playerfiles.player_dir() / 'run.json')
    if ns.stop:
        return stop(slot)
    if not ns.model:
        raise SystemExit('error: play needs --model')
    busy = slot.claim()
    if busy is not None:
        _say('A PLAYER ALREADY RUNS (pid %d): hands off, or play --stop first.' % busy)
        return 1
    try:
        return _play(ns, slot, request, engine_pid)
    finally:
        slot.release()
