"""Severe problems: the session's incident book, the small dump, caught crashes, the agent's message and its guess."""
import os
import threading
import time

import winproc
from daemonutil import _log

# an incident's small dump (docs/debug-sessions.md "The memory dump"): the game's threads() answer and the status
# line, each at most DUMP_RPC_S (else the threads are read from outside); a crash's faulting thread is released after
# CRASH_REPLY_S whatever happened
DUMP_RPC_S = 2.0
CRASH_REPLY_S = 10.0
DUMP_FRAMES = 48
TIMELINE_TAIL = 20
SEVERE_TEXT = 300            # the problem's text in the agent's SEVERE PROBLEM line, at most (the folder must fit)


class IncidentOps:
    """Daemon mixin: severe problems (the session's incident book, the small dump, caught crashes, the agent's
    message)."""
    def _session_book(self, run):
        """The session's incident.Book for run folder run (under _you_lock): the one a crash before the Recorder
        opened, or a new one; the Recorder is made with it, so its summary lists every incident of the session."""
        import incident
        from pathlib import Path
        run = Path(run)
        if self._book is None or self._book.run != run:
            import shutil
            self._book = incident.Book(run, clock=time.time, free_bytes=lambda p: shutil.disk_usage(p).free,
                                       player=self.player)
        return self._book

    def op_incident(self, n=None, file=None, find=None, max=None, guess=None):
        """A severe problem's text files (incidentfiles.read), or with guess the agent's guess written into its folder.
        n: its number in this run (the newest without it). Files only: nothing of the game is read or changed."""
        import incidentfiles
        inc = incidentfiles.pick(getattr(self.recorder, 'book', None) or self._book, n)
        if guess is not None:
            return {'n': inc.n, 'lines': ['guess written: %s' % incidentfiles.write_guess(inc, guess)]}
        return {'n': inc.n, 'lines': incidentfiles.read(inc, file, find, max)}

    def _on_severe(self, inc, crash=None):
        """The Recorder's on_severe: a severe problem's incident folder has its shot and text files; add the dump,
        then tell the agent. Runs on the Recorder's worker thread, never on Frida's message thread (an RPC there
        waits forever: _you_feed_loop). A crash the filter caught has its dump made by _on_crash_filter (with the
        exception record): wait for it (dump_pending), then tell."""
        pending = getattr(inc, 'dump_pending', None)
        if pending is not None:
            pending.wait(CRASH_REPLY_S + 5)
        else:
            self._dump(inc, crash)
        self._tell_severe(inc)

    # -- the small dump (docs/debug-sessions.md "The memory dump") ----------------------------------------------------
    def _dump(self, inc, crash=None):
        """The incident's small dump: game.dmp (dumpwriter: the threads, their stacks and what they point at, the
        modules, the objects dump.txt names) and dump.txt (dumptext: the agent's view). crash: {thread_id,
        exception_ptrs} of a crash the filter caught (the faulting thread waits). The game's threads() answer is
        waited for DUMP_RPC_S; without it the threads are read from outside (eip only). The same in the multiplayer
        debug mode: the dump is small, the game held well under a second. incident.txt says what was made. An incident
        opened past the session's limit (inc.capped) gets no dump and no game call: incident.txt already says so."""
        if getattr(inc, 'capped', None):
            return
        try:
            txt, dmp = self._dump_files(inc, crash)
        except Exception as e:
            _log('dump: %s: %s' % (type(e).__name__, e))
            txt = dmp = 'not made: %s: %s' % (type(e).__name__, str(e)[:160])
        with inc.book.lock:
            inc.files['dump.txt'], inc.files['game.dmp'] = txt, dmp
            try:
                inc.write_incident_txt()
            except OSError as e:
                _log('dump: %s\\incident.txt not written: %s' % (inc.folder, e))

    def _dump_files(self, inc, crash):
        """_dump's work: game.dmp and dump.txt in the incident folder. -> (dump.txt's result, game.dmp's result)."""
        import dumptext
        import dumpwriter
        g = self.game
        pid = getattr(g, 'pid', None)
        if not pid or not winproc.alive(pid):
            return ('not made (the game had ended)',) * 2
        why = inc.book.may_dump(inc)
        note = None
        try:
            got = self._within(lambda: g.rpc.threads(DUMP_FRAMES), DUMP_RPC_S)
            threads, modules = list(got.get('threads') or []), list(got.get('modules') or [])
        except Exception as e:
            how = 'did not answer in %g s' % DUMP_RPC_S if isinstance(e, TimeoutError) else \
                'could not list its threads (%s: %s)' % (type(e).__name__, str(e)[:120])
            note = ('the game %s: the threads were read from outside (Wow64GetThreadContext); each thread\'s frames '
                    'are its eip only' % how)
            try:
                threads, modules = dumpwriter.native_threads(pid), dumpwriter.native_modules(pid)
            except OSError as e2:
                threads, modules = [], []
                note += '; that failed too (%s)' % e2
        namer = dumptext.Namer(self.sym, self._companion_maps(), modules)
        status = None
        try:
            status = self._within(self._you_status_line, DUMP_RPC_S)
        except Exception:
            pass
        exception = None
        report = dict(inc.report_stack) if getattr(inc, 'report_stack', None) else None
        with dumpwriter.Reader(pid) as read:
            if crash:
                exception = self._crash_exception(crash, read, threads, namer)
            objects, regions = dumptext.find_objects(threads, read, namer)
            if report:          # the objects the reporting thread's registers pointed at, kept in game.dmp too
                rep_lines, rep_regions = dumptext.find_objects(
                    [{'id': report.get('thread_id'), 'regs': report.get('regs') or {}}], read, namer)
                report['objects'] = rep_lines
                regions += [r for r in rep_regions if r not in regions]
        if why:
            dmp = 'skipped (%s)' % why
        else:
            notes = []
            try:
                n = dumpwriter.write(pid, inc.path / 'game.dmp', extra=regions, notes=notes,
                                     crash={'thread_id': crash['thread_id'], 'exception_ptrs': crash['exception_ptrs']}
                                     if crash and crash.get('exception_ptrs') else None)
                inc.book.add_dump_bytes(n)
                dmp = 'written, small minidump, %.1f MB%s' % (n / 2 ** 20, ''.join('; ' + x for x in notes))
            except OSError as e:
                dmp = 'not made: %s' % e
        state = ([status] if status else ['status: not read (no match playing, or the game did not answer)'])
        state += ['', 'The timeline\'s last %d lines:' % TIMELINE_TAIL] + \
            ['  ' + ln for ln in self._timeline_tail(inc.book.run)]
        text = dumptext.compose(exception=exception, threads=threads, modules=modules, namer=namer,
                                state_lines=state, objects=objects, note=note, report=report)
        part = inc.path / 'dump.txt.part'
        part.write_bytes(text.encode('utf-8'))
        os.replace(part, inc.path / 'dump.txt')
        return ('written%s' % (' (threads read from outside, eip only)' if note else ''), dmp)

    @staticmethod
    def _crash_exception(crash, read, threads, namer):
        """The crash's exception for dump.txt, read from the game's EXCEPTION_POINTERS; the faulting thread's entry in
        threads gets the fault's registers and stack (it now waits inside the filter)."""
        import dumptext
        import dumpwriter
        tid = crash.get('thread_id')
        try:
            e = dumpwriter.exception32(read, int(crash['exception_ptrs']))
        except (OSError, KeyError, TypeError, ValueError):
            return {'thread_id': tid, 'code': crash.get('code'), 'address': crash.get('address')}
        regs = e['regs']
        entry = {'id': tid, 'pc': regs['eip'], 'sp': regs['esp'], 'regs': regs,
                 'frames': dumptext.scan_frames(read, regs['esp'], regs['eip'], namer, DUMP_FRAMES)}
        for i, t in enumerate(threads):
            if t.get('id') == tid:
                entry['main'] = t.get('main', False)
                threads[i] = entry
                break
        else:
            threads.insert(0, entry)
        return {'thread_id': tid, 'code': e['code'], 'address': e['address'], 'params': e['params'],
                'record': e['record'], 'context': e['context']}

    @staticmethod
    def _within(fn, seconds):
        """fn() on a thread of its own, waited for seconds (TimeoutError after; the thread is left to finish)."""
        box = {}

        def run():
            try:
                box['v'] = fn()
            except Exception as e:
                box['e'] = e
        t = threading.Thread(target=run, name='dump-read', daemon=True)
        t.start()
        t.join(seconds)
        if t.is_alive():
            raise TimeoutError('no answer in %g s' % seconds)
        if 'e' in box:
            raise box['e']
        return box.get('v')

    def _companion_maps(self):
        """The companion DLLs' maps (<game>\\sbl\\), loaded once."""
        with self._companions_lock:
            if self._companions is None:
                from common import GAME
                from symbols import companion_maps
                try:
                    self._companions = companion_maps(GAME / 'sbl')
                except Exception as e:
                    _log('dump: companion maps not loaded: %s' % e)
                    self._companions = {}
            return self._companions

    @staticmethod
    def _timeline_tail(run, n=TIMELINE_TAIL):
        """The last n lines of the run's timeline.txt (read from its last 64 KB)."""
        try:
            with open(os.path.join(str(run), 'timeline.txt'), 'rb') as f:
                f.seek(0, 2)
                f.seek(max(0, f.tell() - 64 * 1024))
                lines = f.read().decode('utf-8', 'replace').splitlines()
        except OSError:
            return ['(no timeline)']
        return lines[-n:] or ['(no lines)']

    # -- a crash caught before the game dies (hooks/probes.js crashCatch) -------------------------------------------
    def _on_crash_filter(self, ev, g=None):
        """Game.on_crash, on Frida's message thread: the faulting thread waits in UnhandledExceptionFilter. On a thread
        of its own (an RPC on the message thread waits forever: _you_feed_loop): the Recorder's crash incident, the
        dump with the exception record, then crash-dumped. A timer posts crash-dumped after CRASH_REPLY_S whatever
        happened (incident.txt then says the dump did not finish); only one reply is sent."""
        g = g or self.game
        lock = threading.Lock()
        box = {'by': None, 'inc': None}

        def claim(by):
            with lock:
                if box['by'] is not None:
                    return False
                box['by'] = by
                return True

        def post():
            import game as game_mod
            if not g.post(game_mod.crash_reply(ev.get('id'))):
                _log('crash: crash-dumped not posted (no script)')

        def late():
            if not claim('timer'):
                return
            try:
                with lock:
                    inc = box['inc']
                _log('crash: the game released after %g s; the dump had not finished' % CRASH_REPLY_S)
                if inc is not None:
                    self._crash_unfinished(inc)
            finally:
                post()
        timer = threading.Timer(CRASH_REPLY_S, late)
        timer.daemon = True
        timer.start()

        def work():
            inc = None
            try:
                inc = self._crash_incident(ev, g)
                with lock:
                    box['inc'] = inc
                if inc is not None:
                    self._dump(inc, {'thread_id': ev.get('threadId'), 'exception_ptrs': ev.get('ptrs'),
                                     'code': ev.get('code'), 'address': ev.get('address')})
            except Exception as e:
                _log('crash: %s: %s' % (type(e).__name__, e))
            finally:
                timer.cancel()
                if claim('dump'):
                    post()
                if inc is not None:
                    with lock:
                        late_ = box['by'] == 'timer'
                    if late_:
                        self._crash_unfinished(inc, finished=True)
                    pending = getattr(inc, 'dump_pending', None)
                    if pending is not None:
                        pending.set()
                    elif getattr(inc, 'early', False):     # no Recorder to hand it on: the agent is told here
                        self._tell_severe(inc)
        threading.Thread(target=work, name='crash-dump', daemon=True).start()

    def _crash_incident(self, ev, g):
        """The Recorder's crash incident for the filter's exception: text and key from the code and module. Before
        the Recorder exists (loading, a plugin's start-up) the incident opens in the session's Book in the run folder
        (_session_book; the Recorder takes it over and names it, adopt_early): early, with no shot or logs; its dump
        is made all the same."""
        import dumptext
        import dumpwriter
        if g is not self.game or (self.recorder is None and not getattr(g, 'run', None)):
            return None
        code, addr = ev.get('code'), ev.get('address')
        module = None
        if addr is not None:
            try:
                namer = dumptext.Namer(self.sym, {}, dumpwriter.native_modules(g.pid))
                m = namer.module_at(int(addr))
                module = m['name'] if m else None
            except (OSError, TypeError, ValueError):
                pass
        text = 'the game crashed: exception %s in %s' % (
            dumptext.code_text(int(code)) if code is not None else 'not known', module or 'no module')
        with self._you_lock:
            rec = self.recorder
            if rec is None:
                inc = self._session_book(g.run).open('crash', text, frame=None, game_time=None, where=module)
                if inc is not None:
                    inc.early = True
                    if not inc.capped:
                        for f in ('shot.png', 'before\\', 'match.txt', 'installed.txt', 'match-log.txt'):
                            inc.files[f] = "not made (the crash came before the session's recording started)"
                        inc.write_incident_txt()
                return inc
        return rec.crash_filter(text, module)

    @staticmethod
    def _crash_unfinished(inc, finished=False):
        """incident.txt after the 10 s release: what the dump had not finished; once it has, what it then made."""
        say = 'dump not finished (%g s)' % CRASH_REPLY_S
        with inc.book.lock:
            for f in ('dump.txt', 'game.dmp'):
                cur = inc.files.get(f)
                if not finished and cur == 'not made yet':
                    inc.files[f] = say
                elif finished and not str(cur).startswith(say):
                    inc.files[f] = '%s; later: %s' % (say, cur)
            try:
                inc.write_incident_txt()
            except OSError:
                pass

    def _tell_severe(self, inc):
        """The agent's message about a severe problem (docs/debug-sessions.md "The agent's guess"), after the
        incident's files and dump: one inbox line of kind severe, which wakes inbox --wait and asks no answer. Past
        the session's incident cap (20) the agent is not messaged; incident.txt says so. Under it the agent is told
        even when the dump-size or disk limit left the folder with incident.txt only."""
        try:
            limit = inc.n > inc.book.max_incidents
        except Exception:
            limit = False
        if limit:
            with inc.book.lock:
                inc.guess_note = 'limit'
                try:
                    inc.write_incident_txt()
                except OSError as e:
                    _log('severe: %s\\incident.txt not written: %s' % (inc.folder, e))
            return
        what = ' '.join(str(inc.text or '').split())
        if len(what) > SEVERE_TEXT:
            what = what[:SEVERE_TEXT - 3] + '...'
        text = ('SEVERE PROBLEM #%d: %s: %s at %s; folder %s; read it with debug.incident({n: %d}), write your guess '
                'with debug.incident({n: %d, guess: "..."}) (or as guess.md there)' % (
                    inc.n, inc.kind, what, inc.game_time or '--:--', inc.path, inc.n, inc.n))
        try:
            self.inbox.post(text, kind='severe', frame=inc.frame)
        except Exception as e:
            _log('severe: the agent was not told about %s: %s: %s' % (inc.folder, type(e).__name__, e))
