"""The Recorder's input: one part of youplay.py's Recorder (not the Daemon's recorderops.py).

RecorderInput takes in what the game and the daemon send (on_event: the You hooks' messages, the debug output,
message boxes, the game's exit, the daemon's own event and note lines), follows the matches and the multiplayer
debug mode, tails the plugin logs once a second, and writes each match's after-battle report (aftermatch.py)
AFTER_DELAY_S after its end.
"""
import json
import re

import aftermatch
import vanilla
from gamelines import line_text
from recorderincidents import flushed_size
from recordertimeline import TRIGGER_KINDS, one_line

PLUGIN_READ_CAP = 1 << 20           # bytes read from one plugin log per tick

LEVELS = {1: 'WARNING', 2: 'ERROR', 3: 'FATAL'}         # Error::report's level, as the timeline names it
PLUGIN_TRIGGER = re.compile(r'(?i)\b(error|warning|fail(ed)?)\b')
# the script compiler and runtime: the classes whose functions write the scripts' debug output (rise_z.map; the
# compiler's Compiler::comp_error writes "ERROR"/"Warning" lines, the lexer yyFlexLexer/Lexer, the runtime
# ScriptGameInterface*; every class named Script* counts too)
SCRIPT_CLASSES = {'Compiler', 'yyFlexLexer', 'Lexer', 'LexerFileEntry', 'OpCode', 'VarType', 'TriggerType',
                  'StructType', 'ConstType', 'LocalScriptType'}
SCRIPT_ERROR = re.compile(r'(?i)script error|compile error|\berror\b')

AFTER_DELAY_S = 1.5                 # the after-battle report waits this long after a match ends: the game's last
                                    # notices ("... defeated.") come on another thread and may trail the end


class RecorderInput:
    """The Recorder's input: the game's messages, matches, plugin logs, the after-battle report."""

    def on_event(self, ev: dict):
        """The game's messages (gamemessages.py Game._tell_you, through the daemon's feed): `you` (the You hooks),
        `log` (debug output), `popup`, `detached`; also `event` and `note` ({'text', 'frame'?}) for lines the daemon
        makes (the person's events, notices)."""
        if not self._live():
            return
        typ = ev.get('type')
        try:
            if typ == 'you':
                self._you(ev)
            elif typ == 'log':
                self._log(ev)
            elif typ == 'popup':
                self._popup(ev)
            elif typ == 'detached':
                self._detached(ev)
            elif typ in ('event', 'note'):
                self._frame_seen(ev.get('frame'))
                self._write(typ, one_line(ev.get('text')), ev.get('frame'))
                if typ == 'event':
                    with self.lock:
                        self.after.event(ev.get('text'), ev.get('frame'))
        except Exception as e:                    # a bad message never stops the recording
            self._write('note', 'recorder could not read a %s message: %s' % (typ, one_line(e, 120)))

    def note(self, text: str):
        """A `note` line on the timeline."""
        if self._live():
            self._write('note', one_line(text))

    def after_players(self, rows, frame):
        """A read of every player (the Players strip's, PlayerOps.players rows) for the after-battle report."""
        if self._live() and self.match:
            with self.lock:
                self.after.players(rows, frame)

    def after_notice(self, kind, text, frame):
        """One of the game's notices (gametext; the daemon's Frida thread: no game call) for the report."""
        if self._live() and (self.match or self._after_pending):
            with self.lock:
                self.after.notice(kind, text, frame)

    def _you(self, ev):
        """A message of the You hooks (hooks/you-play.js), by its kind: a command, an error report, a message box,
        focus, a draw gap, pause, speed, a game window, a multiplayer wait, the match, the multiplayer mode, the
        recording."""
        kind = ev.get('kind')
        f = ev.get('frame')
        self._frame_seen(f)
        if kind == 'cmd':
            line = self.decoder.feed(ev, self.type_name)
            if line:
                if self.mp:                 # every player's commands, each named by its play
                    line = 'play %s%s: %s' % (ev.get('play'), ' (this machine)' if ev.get('own') else '', line)
                self._write('cmd', line, f)
        elif kind == 'error':
            level = int(ev.get('level') or 0)
            msg = one_line(ev.get('text'))
            where = self._function_at(ev.get('caller'))
            text = '%s: %s%s' % (LEVELS.get(level, 'level %d' % level), msg, ' [%s]' % where if where else '')
            if level >= 2:
                report = None
                if ev.get('stack') or ev.get('regs'):    # hooks/you-play.js: the stack and registers at the report
                    report = {'thread_id': ev.get('threadId'), 'level': level, 'text': msg,
                              'frames': list(ev.get('stack') or []), 'regs': dict(ev.get('regs') or {})}
                self._severe('fatal' if level >= 3 else 'error', text, f, inc_text=msg, where=where, report=report)
            elif vanilla.known('warning', msg, where):
                self._known(text, f)        # the stock game's own (vanilla.py): debug.txt only
            else:
                self._write('warning', text, f)
                self._offer('warning', msg)
        elif kind == 'msgbox':
            self._write('msgbox', '"%s": %s' % (one_line(ev.get('caption'), 80), one_line(ev.get('text'))), f)
        elif kind == 'active':
            on = bool(ev.get('on'))
            if on != self.active:
                self.active = on
                self._advance_t = self.clock()
                self._write('focus', 'game window active again' if on else
                            'game window not active (the game draws nothing until it is)', f)
        elif kind == 'draw-gap':
            if self.active and not self.paused and self.match:
                self._write('hitch', 'no frame drawn for %d ms' % int(ev.get('ms') or 0), f)
        elif kind == 'pause':
            on = bool(ev.get('on'))
            if on != self.paused:
                self.paused = on
                self._advance_t = self.clock()
                self._write('pause', 'paused' if on else 'resumed', f)
        elif kind == 'speed':
            self._write('speed', 'game speed %s' % ev.get('value'), f)
        elif kind == 'window':
            on = bool(ev.get('on'))
            if on != self.window:
                self.window = on
                self._advance_t = self.clock()
                self._write('window', 'a game window is open (the match may wait)' if on else 'the game window closed',
                            f)
        elif kind == 'waiting':
            on = bool(ev.get('on'))
            if on != self.waiting:
                self.waiting = on
                self._advance_t = self.clock()
                self._write('note', 'waiting for another player (the game holds the turn)' if on else
                            'no longer waiting for another player', f)
        elif kind == 'match':
            self._match(bool(ev.get('on')), f)
        elif kind == 'mp':
            self._mp_mode(bool(ev.get('on', True)), f)
        elif kind == 'record':
            self._write('note', 'the game records this match' +
                        (' (forced in memory: the profile option Record games is off)' if ev.get('forced') else ''),
                        f)
        else:
            self._write('note', 'you hook %s: %s' % (kind, one_line(json.dumps(ev, default=str), 200)), f)

    def _popup(self, ev):
        """A message box (hooks/headless.js boxHooks, every start): during a match it was not shown (answered, its text
        offered to the message log); at the menus a visible game showed it (shown), a headless one answered it."""
        f = ev.get('frame')
        self._frame_seen(f)
        cap, text = one_line(ev.get('caption'), 80), one_line(ev.get('text'))
        how = 'shown' if ev.get('shown') else 'not shown: answered %s' % ev.get('answer')
        self._write('msgbox', '"%s": %s (%s)' % (cap, text, how), f)
        if not ev.get('shown'):
            self._offer('box', '%s: %s' % (cap, text) if cap else text)

    def _offer(self, kind, message):
        """Offer a problem's line to the game's message log (post_line: the daemon throttles it and hands it to the
        game). Only while a match plays (the menus have no message log); on the worker thread, never under the lock
        of Frida's message thread or this Recorder's."""
        if self.post_line is None or not self.match:
            return
        text = line_text(kind, message)
        self._job('game line', lambda: self.post_line(text))

    def _match(self, on, f):
        """A match started (a new entry in matches, its after-battle collector reset) or ended."""
        with self.lock:
            if on == self.match:
                return
            self.match = on
            if on:
                self.waiting = False
                self._drawn = False
                self._flush_fold()          # match-log.txt starts at the match's start line
                self._match_off = (flushed_size(self._tl), flushed_size(self._debug))
                self.matches.append({'start': f, 'end': None, 'how': None})
                self._status_frame = f or 0
                self._advance_t = self.clock()
                self._froze = False
                if self._after_pending:
                    self._after_report()        # the last match's report, before its collector starts over
                self.after.reset(f)
                self._write('match', 'match started (%d)' % len(self.matches), f)
            else:
                self._close_match(f, 'ended in the game (victory, defeat or quit to the menu)')

    def _close_match(self, f, how):
        """End the current match: its end frame and how, the multiplayer mode off, its after-battle report due."""
        if self.matches and self.matches[-1]['end'] is None:
            self.matches[-1]['end'] = f if f is not None else self.frame
            self.matches[-1]['how'] = how
        self.match = False
        self.waiting = False
        self._write('match', 'match ended: %s' % how, f)
        self._mp_mode(False, f)
        # its after-battle report once the game's last words are in (tick), or at the run's end (finish)
        self._after_pending = {'end': self.matches[-1]['end'] if self.matches else f, 'how': how,
                               'match': len(self.matches), 'due': self.clock() + AFTER_DELAY_S}

    def _mp_mode(self, on, f=None):
        """The multiplayer debug mode on or off, with its timeline line each way (once)."""
        with self.lock:
            if on == self.mp:
                return
            self.mp = on
            self._write('note', 'multiplayer debug mode %s' % ('on' if on else 'off'), f)

    def _log(self, ev):
        """A debug output line: always into debug.txt; a script class's line also on the timeline (a script error is
        a trigger), except the compiler's progress lines and the stock game's own (vanilla.py)."""
        f = ev.get('frame')
        text = str(ev.get('text') or '').rstrip()
        with self.lock:
            if self._debug:
                self._debug.write('%6s  %s  %s\n' % ('-' if f is None else f, ev.get('src') or '-', text))
                self._debug.flush()
        if ev.get('src') in ('H', 'P', 'C', 'L'):           # our own lines: debug.txt only
            return
        cls = self._class_at(ev.get('caller'))
        if cls is None or not (cls in SCRIPT_CLASSES or cls.startswith('Script')):
            return
        msg = one_line(text)
        if not msg:
            return
        progress, cfile = vanilla.chatter(msg)
        if progress:                        # "Compiling <file>...", "... Compiled Successfully": no message at all
            with self.lock:
                self._compiling = cfile
            return
        if vanilla.known('script', msg):     # the stock game's own (vanilla.py): already in debug.txt
            with self.lock:
                self.known_n += 1
            return
        error = SCRIPT_ERROR.search(msg)   # on the message itself, not the file name added below
        line = '%s [compiling %s]' % (msg, self._compiling) if self._compiling else msg
        if error:
            self._trigger('script', 'script', line, f)
            self._offer('script', msg)
        else:
            self._write('script', line, f)

    def _known(self, text, frame):
        """A stock-game message (vanilla.py): counted for the summary and kept in debug.txt, no timeline line."""
        with self.lock:
            self.known_n += 1
            if self._debug:
                self._debug.write('%6s  K  known vanilla: %s\n' % ('-' if frame is None else frame, text))
                self._debug.flush()

    def _detached(self, ev):
        """The game process ended: a crash incident (or a count on the crash filter's), our own close, or a plain
        exit; the match closes."""
        crash, reason = ev.get('crash'), ev.get('reason') or '?'
        with self.lock:
            filt = self._crash_inc
            if filt is not None:
                # the crash filter's incident is this crash: counted (seen 2 times), no second folder
                self._severe('crash', filt.text, None, where=filt.where, ring_only=True)
                if self.match:
                    self._close_match(None, 'crash')
            elif ev.get('stopping') and not crash:
                # we closed the game (End, Restart, a new start; game.py's stop): finish() closes the match in the
                # person's words ("End pressed"), whichever of the two messages comes first
                self._closing = True
            elif crash or (reason == 'process-terminated' and self.match):
                text = ('the game crashed: %s' % one_line(crash, 300)) if crash else \
                    'the game process ended while a match played (%s)' % reason
                inc = self._severe('crash', text, None, ring_only=True)
                if inc is not None:             # RON Revived's crash files written now join this incident
                    self._crash_inc, self._crash_t = inc, self.clock()
                if self.match:
                    self._close_match(None, 'crash' if crash else 'game closed')
            else:
                if self.match:
                    self._close_match(None, 'game closed')
                self._write('note', 'the game process ended (%s)' % reason)

    def _after_report(self):
        """The ended match's after-battle report (aftermatch.py): aftermatch.json and aftermatch.txt in the run folder
        (aftermatch-N for a later match of the run), a timeline line, and the receiver told (the window's end screen).
        Never stops the recording."""
        with self.lock:
            pend, self._after_pending = self._after_pending, None
            if not pend:
                return None
            try:
                problems = {'total': sum(self.counts[k] for k in TRIGGER_KINDS), 'severe': self.counts['severe']}
                rep = self.after.report(end_frame=pend['end'], how=pend['how'], rules=self.rules, setup=self.setup,
                                        run=self.run, match=pend['match'], problems=problems,
                                        automation=self.automation, player=self.player)
                stem = 'aftermatch' if pend['match'] <= 1 else 'aftermatch-%d' % pend['match']
                (self.run / (stem + '.json')).write_text(json.dumps(rep, indent=1, default=str), encoding='utf-8')
                (self.run / (stem + '.txt')).write_bytes(aftermatch.text(rep).encode('utf-8'))
                rep['file'] = stem + '.txt'
                self.reports.append(rep)
                self._write('note', 'after-battle report: %s (%s: %s)' % (
                    rep['file'], rep['result'], one_line(rep['reason'], 160)))
            except Exception as e:
                self._write('note', 'after-battle report not written: %s' % one_line(e, 160))
                return None
        if self.on_after:
            try:
                self.on_after(rep)
            except Exception:
                pass
        return rep

    # -- plugin logs ----------------------------------------------------------------------------------------------
    def _tail_plugins(self, trigger):
        """What each plugin log gained since the last read, appended to the run's plugins\\; each whole line goes to
        plugin_line, and an error or warning line is a trigger (trigger=False: a plain line) offered to the message
        log."""
        for name, t in self._tails.items():
            try:
                size = t['path'].stat().st_size
            except OSError:
                continue
            if size < t['off']:                       # the log was started anew
                t['off'], t['partial'] = 0, b''
            if size == t['off']:
                continue
            try:
                with open(t['path'], 'rb') as fh:
                    fh.seek(t['off'])
                    data = fh.read(min(size - t['off'], PLUGIN_READ_CAP))
            except OSError:
                continue
            t['off'] += len(data)
            out = self.run / 'plugins'
            out.mkdir(exist_ok=True)
            with open(out / name, 'ab') as fh:
                fh.write(data)
            buf = t['partial'] + data
            parts = buf.split(b'\n')
            t['partial'] = parts.pop()
            for raw in parts:
                line = raw.decode('utf-8', 'replace').strip()
                if line and self.plugin_line is not None:
                    try:
                        self.plugin_line(name, line, self.frame)
                    except Exception:           # the reader's trouble never stops the tail
                        pass
                if line and PLUGIN_TRIGGER.search(line):
                    text = '%s: %s' % (name, one_line(line))
                    with self.lock:
                        if trigger:
                            self._trigger('plugin', 'plugin', text, None)
                        else:
                            self._write('plugin', text)
                        self._offer('plugin', text)
