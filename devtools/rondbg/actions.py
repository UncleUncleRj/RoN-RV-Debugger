"""The action log (actions.jsonl in the run folder) and the event hub the viewer's feeds read."""
import json
import queue
import threading
import time


class Hub:
    """Fan-out of events (action, log, status, popup) to viewer clients. Each subscriber has a bounded
    queue; a slow one loses its oldest events instead of holding up the game or the daemon."""
    def __init__(self, keep=200):
        self.lock = threading.Lock()
        self.subs = []
        self.recent = []
        self.keep = keep

    def subscribe(self):
        """A new subscriber -> (its queue, the recent events). app mode: the caller sends the recent events
        itself, then what it adds after them (the talk state), then the queue. Every event published from
        now on goes into the queue, none of them before the recent ones."""
        q = queue.Queue(maxsize=500)
        with self.lock:
            self.subs.append(q)
            backlog = list(self.recent)
        return q, backlog

    def unsubscribe(self, q):
        """Stop sending events to the subscriber's queue q."""
        with self.lock:
            if q in self.subs:
                self.subs.remove(q)

    def publish(self, ev):
        """Send an event to every subscriber; an action, popup, log or message-read is kept among the recent ones."""
        with self.lock:
            if ev.get('type') in ('action', 'popup', 'log', 'message-read'):
                self.recent.append(ev)
                del self.recent[:-self.keep]
            subs = list(self.subs)
        for q in subs:
            try:
                q.put_nowait(ev)
            except queue.Full:
                try:
                    q.get_nowait()
                    q.put_nowait(ev)
                except (queue.Empty, queue.Full):
                    pass

    def clients(self):
        """How many subscribers there are now."""
        with self.lock:
            return len(self.subs)


class ActionLog:
    """The actions of a run: one JSON line each (KEYS) in its actions.jsonl; record() keeps the last one and sends
    it to the hub, except a quiet one."""
    KEYS = ('t', 'frame', 'source', 'op', 'args', 'result', 'ms')

    def __init__(self, hub=None):
        self.hub = hub
        self.path = None
        self.last = None
        self.lock = threading.Lock()

    def bind(self, run_dir):
        """Write into run_dir's actions.jsonl from now on; None writes no file."""
        self.path = (run_dir / 'actions.jsonl') if run_dir else None

    def record(self, source, op, args, result, ms, frame=None, quiet=False):
        """quiet: only into actions.jsonl (the game's notices): not the last action, not to the viewer."""
        rec = {'t': round(time.time(), 3), 'frame': frame, 'source': source, 'op': op,
               'args': {k: v for k, v in (args or {}).items() if not k.startswith('_')}, 'result': result,
               'ms': int(ms)}
        with self.lock:
            if not quiet:
                self.last = rec
            if self.path:
                try:
                    with open(self.path, 'a', encoding='utf-8', newline='\r\n') as f:
                        f.write(json.dumps(rec, default=str) + '\n')
                except OSError:
                    pass
        if self.hub and not quiet:
            self.hub.publish(dict(rec, type='action'))
        return rec
