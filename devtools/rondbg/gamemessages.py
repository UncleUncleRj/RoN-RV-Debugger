"""The Frida script's messages: one part of game.py's Game.

GameMessages takes each message and the detach on Frida's thread and only queues them; one worker thread (`game
messages`) handles them in order: the game's text to the daemon (on_gametext), a crash to the crash handler
(on_crash), the You hooks' messages to the session's Recorder (on_you), every other message into the event ring
(events, events_since, wait_event) and the viewer's hub, the debug output, message boxes and the detach also to the
Recorder; all but the game's text are written to the run's events.jsonl. drain() waits until the messages queued so
far are handled.
"""
import json
import queue
import sys
import threading
import time

PLAY_LINE = 'play: pressed PLAY (RON Revived)'      # the log line of a press of RON Revived's PLAY


def crash_reply(id_):
    """The reply that releases a crash-filter's waiting thread: its own message type per id (hooks/probes.js crashCatch
    waits on recv('crash-dumped-' + id)), so two threads crashing at once never take each other's reply."""
    return {'type': 'crash-dumped-%s' % id_, 'id': id_}


class GameMessages:
    """Game's handling of the Frida script's messages and events."""

    def _init_messages(self):
        """Frida's message thread only queues (_on_message); one worker handles the messages in order."""
        self._msgq = queue.SimpleQueue()
        self._msg_cond = threading.Condition()
        self._msg_in = 0                 # messages queued
        self._msg_done = 0               # messages handled
        self._msg_worker = None

    def _on_message(self, msg, data):
        """Frida's message thread: the message is queued, never handled here. That thread also delivers every RPC
        reply, so a handler that waited here (for a lock another thread holds across a call to the game) would hang
        every call to the game while the game runs on: for example a notice's handler waiting for the Recorder's
        lock while its tick holds it across the status line's calls."""
        self._queue_message(('message', msg, data))

    def _queue_message(self, item):
        """Queue a message or a detach for the worker, starting the worker if none runs."""
        with self._msg_cond:
            self._msg_in += 1
            if self._msg_worker is None:
                self._msg_worker = threading.Thread(target=self._message_loop, name='game messages', daemon=True)
                self._msg_worker.start()
            self._msgq.put(item)

    def _message_loop(self):
        """The `game messages` worker: handles the queue in order until finalize's None comes with nothing after it."""
        while True:
            item = self._msgq.get()
            if item is None:                       # finalize's: the worker ends unless more came after it
                with self._msg_cond:
                    if self._msgq.empty():
                        self._msg_worker = None
                        return
                continue
            try:
                if item[0] == 'detached':
                    self._handle_detached(item[1], *item[2])
                else:
                    self._handle_message(item[1], item[2])
            except Exception as e:                 # one message's failure never stops the rest
                print('game messages: %s: %s' % (type(e).__name__, e), file=sys.stderr, flush=True)
            finally:
                with self._msg_cond:
                    self._msg_done += 1
                    self._msg_cond.notify_all()

    def drain(self, timeout=2.0):
        """Wait until every message queued so far is handled (a reader of events the game has just sent); False
        when the time ran out first. Never from the worker itself."""
        end = time.time() + timeout
        with self._msg_cond:
            target = self._msg_in
            while self._msg_done < target:
                left = end - time.time()
                if left <= 0:
                    return False
                self._msg_cond.wait(left)
        return True

    def _handle_message(self, msg, _data):
        """One message of the Frida script (a send, or a script error), routed by its type."""
        if msg.get('type') == 'send':
            ev = msg['payload']
        else:
            ev = {'type': 'agent-error', 'text': msg.get('description', ''), 'stack': msg.get('stack', '')[:2000]}
        ev['t'] = round(time.time(), 3)
        if ev.get('type') == 'gametext':
            # the game's text for the player and other players' chat (gametext.py): the daemon keeps and records them
            cb = getattr(self, 'on_gametext', None)
            if cb:
                try:
                    cb(ev)
                except Exception:
                    pass
            return
        if ev.get('type') == 'crash-filter':
            # hooks/probes.js crashCatch: the faulting thread waits in UnhandledExceptionFilter for crash-dumped. This
            # is the message worker, which every later message waits for: on_crash hands the dump to a thread of its own
            # and returns. Nobody to dump it: the game goes on at once.
            self._write_event(ev)
            cb = getattr(self, 'on_crash', None)
            try:
                if cb is None:
                    raise LookupError('no crash handler')
                cb(ev)
            except Exception:
                self.post(crash_reply(ev.get('id')))
            return
        if ev.get('type') == 'you':
            # You play (hooks/you-play.js): the Recorder's (on_you), and events.jsonl; never the agent's ring
            self._tell_you(ev)
            self._write_event(ev)
            return
        hub = getattr(self, 'hub', None)
        if ev.get('type') == 'play':
            # the agent pressed RON Revived's PLAY: a line of the game's log, and an entry in the action feed
            ev = {'type': 'log', 'src': 'H', 'frame': ev.get('frame'), 'text': PLAY_LINE, 'play': True, 't': ev['t']}
            if hub:
                hub.publish({'type': 'action', 't': ev['t'], 'frame': ev['frame'], 'source': 'engine', 'op': 'play',
                             'args': {}, 'result': {'lines': [PLAY_LINE]}, 'ms': 0})
        if hub and ev.get('type') in ('log', 'popup', 'console', 'agent-error', 'detached'):
            hub.publish(ev)
        with self.cond:
            self.events.append(ev)
            self.cond.notify_all()
        self._write_event(ev)
        if ev.get('type') in ('log', 'popup'):
            self._tell_you(ev)

    def _tell_you(self, ev):
        """on_you (the daemon's, for the session's Recorder: every start, whoever plays) gets every 'you' message and
        the 'log', 'popup' and 'detached' events; a failing callback never stops the message flow."""
        cb = getattr(self, 'on_you', None)
        if cb:
            try:
                cb(ev)
            except Exception:
                pass

    def _write_event(self, ev):
        """Append ev to the run's events.jsonl."""
        if self._events_file:
            try:
                with open(self._events_file, 'a', encoding='utf-8', newline='\r\n') as f:
                    f.write(json.dumps(ev, default=str) + '\n')
            except OSError:
                pass

    def _on_detached(self, pid, *args):
        """Frida's thread: queued behind the messages before it, like them (_on_message)."""
        self._queue_message(('detached', pid, args))

    def _handle_detached(self, pid, *args):
        # Frida's Python binding (17.x) can pass a Session object where the reason text is expected:
        # take the reason text wherever it is, and the crash report as text. A detach event that
        # cannot be written would kill the daemon, and the daemon's exit takes the game down.
        reason = next((a for a in args if isinstance(a, str)), str(args[0]) if args else '?')
        crash = next((a for a in args if a is not None and 'crash' in type(a).__name__.lower()), None)
        ev = {'type': 'detached', 'pid': pid, 'reason': reason, 'crash': str(crash) if crash else None,
              't': time.time()}
        if pid == self.pid and self._stopping:
            ev['stopping'] = str(self._stopping)      # we closed it (End, Restart, a new start): not a crash
        with self.cond:
            self.events.append(ev)
            self.cond.notify_all()
        self._write_event(ev)
        if pid == self.pid:
            self._tell_you(ev)
        if pid == self.pid and not self._starting and reason in ('process-terminated', 'process-replaced'):
            threading.Thread(target=self.finalize, args=('game exited: ' + reason,), daemon=True).start()

    def events_since(self, idx, types=None):
        """The ring's events from index idx on (of the given types), and the ring's length."""
        with self.cond:
            evs = list(self.events)
        return [e for e in evs[idx:] if types is None or e.get('type') in types], len(evs)

    def wait_event(self, pred, timeout):
        """The newest event pred accepts, waited for at most timeout seconds; None when none came."""
        end = time.time() + timeout
        with self.cond:
            while True:
                for e in reversed(self.events):
                    if pred(e):
                        return e
                left = end - time.time()
                if left <= 0:
                    return None
                self.cond.wait(min(left, 0.5))
