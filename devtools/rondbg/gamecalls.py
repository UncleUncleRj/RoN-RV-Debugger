"""Calls into the running game: one part of game.py's Game.

GameCalls reads memory, runs jobs on the game thread, posts messages to the Frida script, reads the game's status
and its loaded DLLs, and watches the link to the game (rpclink.py): while the script is loaded, a thread checks
that the game still answers, and a link found dead writes a thread dump and tells the daemon (on_link).
"""
import sys
import threading
import time
from pathlib import Path

import frida

import rpclink
import winproc
from common import TMP
from paths import Ctx

MODS_EVERY_S = 10     # how often the loaded DLLs are listed again (the plugin loader loads them at start)


class GameCalls:
    """Game's calls into the running game and its link watch."""

    @property
    def types(self):
        """rise.pdb's class layouts (types_fn: Daemon.types, which waits while they load)."""
        return self._types_fn()

    # -- does the game answer? (rpclink.py) ---------------------------------------------------------------------
    def link_dead(self):
        """True when the link watch found that the game no longer answers."""
        return bool(self.link and self.link.dead())

    def link_state(self):
        """None while the game answers the engine, else {'dead': True, 'silent_s': seconds without a reply}."""
        return self.link.state() if self.link else None

    def _link_watch(self, link, calls):
        """The link watch's thread: a check every rpclink.CHECK_S, and a probe call when one is due, until the
        link changes or the game is finalized."""
        while self.link is link and not self._finalized:
            time.sleep(rpclink.CHECK_S)
            if self.link is not link:
                return
            link.check()
            if link.probe_due():
                threading.Thread(target=self._link_probe, args=(calls,), name='game link probe', daemon=True).start()

    @staticmethod
    def _link_probe(calls):
        """A probe call on a thread of its own (a game that stopped answering never returns it)."""
        try:
            calls.probe()
        except Exception:
            pass

    def _link_dead(self, rep):
        """The link was found dead: every thread's stack in hang-<time>.txt (the run folder), a line for the host's
        log, an event, and the daemon told (the action feed, the window)."""
        lines = rpclink.dump_lines(rep)
        path = None
        try:
            path = Path(self.run or TMP) / ('hang-%s.txt' % time.strftime('%H%M%S'))
            path.write_text('\n'.join(lines) + '\n', encoding='utf-8', newline='\r\n')
        except OSError:
            path = None
        rep = dict(rep, dump=str(path) if path else None)
        self.info['link_dead'] = {'at': time.strftime('%Y-%m-%d %H:%M:%S'), 'silent_s': rep['silent_s'],
                                  'dump': rep['dump']}
        print('hang: %s; thread dump: %s' % (rpclink.dead_text(rep['silent_s']), rep['dump'] or 'not written'),
              file=sys.stderr, flush=True)
        self._write_event({'type': 'link-dead', 'silent_s': rep['silent_s'], 'late': rep['late'],
                           'dump': rep['dump'], 't': round(time.time(), 3)})
        cb = self.on_link
        if cb:
            cb(rep)

    def _link_alive(self):
        """The game answers again after the link was found dead: a line, an event, and the daemon told."""
        print('hang over: the game answers the engine again', file=sys.stderr, flush=True)
        self._write_event({'type': 'link-alive', 't': round(time.time(), 3)})
        cb = self.on_link
        if cb:
            cb(None)

    @staticmethod
    def _bounded(fn, timeout_s):
        """fn() on a thread of its own, waited for at most timeout_s: (True, its result) or (False, None). A call to a
        game that stopped answering never returns, and the stop path must go on without it."""
        box = {}

        def run():
            try:
                box['r'] = fn()
            except Exception as e:
                box['e'] = e
        t = threading.Thread(target=run, name='bounded call', daemon=True)
        t.start()
        t.join(timeout_s)
        if t.is_alive():
            return False, None
        if 'e' in box:
            raise box['e']
        return True, box.get('r')

    # -- calls into the game ------------------------------------------------------------------------------------
    def post(self, msg):
        """A message to the agent script (its recv); False when there is no script or the post failed."""
        sc = self.script
        if sc is None:
            return False
        try:
            sc.post(msg)
            return True
        except Exception:
            return False

    def require_game(self):
        """Raise unless a game is loaded and running."""
        if not self.rpc or not self.alive():
            raise RuntimeError('no game: run "start" or "attach" first')

    def read(self, addr, n):
        """n bytes at addr in the game's memory; MemoryError when they cannot be read."""
        self.require_game()
        try:
            return bytes.fromhex(self.rpc.readabs(addr, n))
        except frida.core.RPCException as e:
            raise MemoryError(str(e))

    def ctx(self):
        """A paths.Ctx over this game, for reading named values."""
        self.require_game()
        return Ctx(self.sym, self.types, self.read, self.base, self.size)

    def job(self, kind, args, deadline_ms):
        """Run a job of the Frida script on the game thread (hooks/jobs.js) and return its answer."""
        self.require_game()
        try:
            return self.rpc.job(kind, args, deadline_ms)
        except frida.core.RPCException as e:
            raise RuntimeError(str(e))

    def status(self):
        """The script's status with the pid, the run, the exe variant and the game window's state; None without a
        game."""
        if not self.rpc or not self.alive():
            return None
        s = self.rpc.status()
        self._steam_seen(s)
        s.update({'pid': self.pid, 'run': self.run.name if self.run else None, 'owned': self.owned,
                  'exe_variant': getattr(self, 'exe_variant', None)})
        w = winproc.main_window(self.pid)
        if w:
            r = winproc.window_rect(w[0])
            ex = winproc.ex_style(w[0])
            s['window'] = {'title': w[1], 'minimised': w[4], 'foreground': winproc.foreground_is(self.pid),
                           'rect': r, 'onscreen': bool(r and winproc.is_onscreen(r, winproc.virtual_screen())),
                           'toolwindow': bool(ex & winproc.WS_EX_TOOLWINDOW),
                           'cloaked': winproc.is_cloaked(w[0]), 'hit': winproc.hit_at_centre(w[0])}
        else:
            s['window'] = None
        return s

    def _steam_seen(self, s):
        """run.json steam_signed_in: what SteamAPI_Init returned (status steamInit), once it is known."""
        got = (s or {}).get('steamInit')
        if got is None or not self.info.get('steam') or self.info.get('steam_signed_in') is not None:
            return
        self.info['steam_signed_in'] = bool(got)
        self._save_info()

    def mod_paths(self):
        """The full paths of the DLLs loaded in the game process (mods.py), asked again at most every 10 s."""
        now = time.time()
        c = getattr(self, '_mods_cache', None)
        if c and now - c[0] < MODS_EVERY_S:
            return c[1]
        paths = list(self.rpc.modpaths()) if self.rpc and self.alive() else []
        self._mods_cache = (now, paths)
        return paths

    def summary(self):
        """status() with the run, the start attempts, Steam and loud: what start and attach return."""
        s = self.status() or {}
        s.update({k: self.info.get(k) for k in ('run', 'attempts', 'steam', 'loud') if k in self.info})
        return s
