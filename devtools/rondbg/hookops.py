"""Function hooks: trace, count, probes, the hook list, unhook and start-up trace results."""
import re
import time as _time

import hooktimes
import probereads

from common import IMAGE_BASE
from rules import decode_arg, trace_spec


class HookOps:
    """Daemon mixin: function hooks (trace, count, probes, the hook list, unhook, start-up trace results)."""
    # -- hooks ----------------------------------------------------------------------------------
    def op_results(self, id=None):
        """Calls recorded by hooks placed with start --trace (or any hook id)."""
        g = self.game
        if not g:
            raise RuntimeError('no game this session')
        probes = getattr(self, 'probes', {})
        ids = [id] if id else list(getattr(self, 'traced', {})) + list(probes)
        if not ids:
            return {'lines': ['no start-up traces; use start --trace FN']}
        getattr(g, 'drain', lambda t: True)(1.0)     # the game's messages still queued (Game._on_message)
        evs, _ = g.events_since(0, ('hook',))
        lines = []
        limited = self._limited()
        for hid in ids:
            if hid in probes:
                lines += self._probe_lines(hid, [e for e in evs if e.get('id') == hid])
                continue
            fn, va, sig, params = getattr(self, 'traced', {}).get(hid, (hid, 0, None, []))
            mine = [e for e in evs if e.get('id') == hid]
            hidden = 0
            if limited:
                mine, hidden = self._limit_calls(g, mine, va)
            lines.append('%s (%s): %d call(s) recorded' % (fn, hid, len(mine) + hidden))
            lines += ['  ' + self._fmt_call(e, sig, params, limited) for e in mine]
            if hidden:
                import sightlimits
                lines.append('  ' + sightlimits.hidden_line(hidden))
        return {'lines': lines}

    def _resolve_fn(self, fn):
        """A function's address and signature from the map (KeyError for an unknown name)."""
        va = self.sym.addr(fn)
        return va, self.sym.signature(fn)

    def _inside_fn(self, va, spec, ret=False, time=False):
        """A hook not on the first byte of a function the map names takes Frida's probe form (spec['probe']): the
        {onEnter, onLeave} form would overwrite whatever the code keeps at [esp] there (rpc hook). It has no
        caller, no return value and no end of the call, so --ret and --time are refused."""
        if self.sym.is_func_start(va):
            return spec
        if ret:
            raise ValueError('--ret needs the first byte of a function; 0x%X is %s' % (va, self.sym.name_at(va)))
        if time:
            raise ValueError('--time needs the first byte of a function; 0x%X is %s (probe reads registers there)'
                             % (va, self.sym.name_at(va)))
        spec['probe'] = True
        return spec

    def _hook_kind(self, va):
        """What a hooked function's calls are about (sightlimits.hook_kind): 'object', 'leader' or None."""
        import sightlimits
        try:
            types = self.types()
        except Exception:
            types = None
        return sightlimits.hook_kind(self.sym.name_at(va), types)

    def _limit_calls(self, g, evs, va):
        """In sight: the hooked calls about your own or seen objects (or your own leader), and how many are hidden.
        A call that cannot be attributed is hidden."""
        import sightlimits
        try:
            me = self._me(g)
        except Exception:
            return [], len(evs)                 # your player unknown: nothing is attributed
        base = None
        try:
            base = self.sym.addr('leaders') - IMAGE_BASE + g.base
        except Exception:
            pass
        return sightlimits.filter_calls(evs, me, self._hook_kind(va), sightlimits.SightWorld(g, me), base)

    def op_trace(self, fn, n=20, seconds=10, args=True, ret=False, time=False, slow=5):
        """Hook fn for up to n calls or seconds and return each call as a line (arguments, return value, caller).
        time: every call's duration too; the hook then stays on for all of seconds (the first n calls shown, each with
        its time) and the reply adds the times of all the calls and the slowest `slow` with their arguments."""
        g = self._game()
        va, sig = self._resolve_fn(fn)
        spec, params = trace_spec(sig, self.types())
        if not args:
            spec['nargs'], params, spec['strs'] = 0, [], {}
        spec.update({'n': int(n), 'ms': int(seconds * 1000), 'ret': bool(ret)})
        if time:
            spec.update({'time': True, 'slow': self._slow_n(slow)})
        self._inside_fn(va, spec, ret, time)
        if self._hook_kind(va) == 'object' and spec.get('conv') == 'thiscall':
            spec['owner'] = True                # the hook reads this's owner and id at the call (+0x09, +0x0A)
        self.hook_seq += 1
        hid = 'h%d' % self.hook_seq
        _evs, start_idx = g.events_since(0)
        g.rpc.hook(hid, va, spec)
        done = g.wait_event(lambda e: e.get('type') == 'hook-done' and e.get('id') == hid, seconds + 5)
        times = hooktimes.summarize(g.rpc.hooktimes(hid)) if time else None
        evs, _ = g.events_since(start_idx, ('hook',))
        evs = [e for e in evs if e.get('id') == hid]
        limited = self._limit_now()             # a switch to In sight while it waited limits the reply
        hidden = 0
        if limited:
            evs, hidden = self._limit_calls(g, evs, va)
        lines = ['%s @0x%X: %d calls seen, %d shown (%s)' % (
            self.sym.name_at(va), va, done['calls'] if done else -1, len(evs), done['why'] if done else 'no end event')]
        for e in evs:
            lines.append(self._fmt_call(e, sig, params, limited))
        if hidden:
            import sightlimits
            lines.append(sightlimits.hidden_line(hidden))
        out = {'id': hid, 'calls': done['calls'] if done else None, 'events': evs, 'lines': lines}
        if time:
            if limited:                         # In sight: the times and frames, no arguments, this or caller
                times = self._insight_times(times)
                lines += hooktimes.lines(times)
            else:
                lines += hooktimes.lines(times, lambda e: self._fmt_call(e, sig, params))
            out['times'] = times
        if limited:
            out['events'] = self._insight_events(evs, sig, params)
        return out

    @staticmethod
    def _slow_n(slow):
        """How many slowest calls a timed hook keeps (1 to 50)."""
        k = int(slow)
        if not 1 <= k <= 50:
            raise ValueError('slow takes 1 to 50 (got %d)' % k)
        return k

    @staticmethod
    def _insight_times(times):
        """A timing summary as In sight returns it: each slowest call only its time, number and frame."""
        if not times:
            return times
        return dict(times, slowest=[{k: e[k] for k in ('us', 'i', 'frame') if k in e} for e in times['slowest']])

    def _ret_is_pointer(self, sig):
        """Does the hooked function return a pointer (or is its return type unknown)? In sight masks it then."""
        try:
            return sig is None or self.types().from_text(sig.ret).kind in ('ptr', 'ref')
        except Exception:
            return True

    def _insight_events(self, evs, sig, params):
        """Hook events as In sight returns them in the reply's data: no this, edx or thread, pointer arguments and a
        pointer return masked, as in the lines."""
        ptr_slots = {slot for _text, t, slot in params if t.kind in ('ptr', 'ref')}
        ret_ptr = self._ret_is_pointer(sig)
        out = []
        for e in evs:
            c = {k: v for k, v in e.items() if k not in ('ecx', 'edx', 'tid')}
            if 'args' in c:
                c['args'] = ['(pointer)' if i in ptr_slots else w for i, w in enumerate(c['args'])]
            if 'ret' in c and ret_ptr:
                c['ret'] = '(pointer)'
            out.append(c)
        return out

    def _fmt_call(self, e, sig, params, insight=False):
        """One hooked call as a line. insight: no raw addresses (this, pointer arguments): In sight names no memory
        of its own."""
        caller = e.get('caller')
        cs = self.sym.name_at(caller) if isinstance(caller, int) else str(caller)
        parts = []
        if insight and isinstance(e.get('own'), (list, tuple)) and len(e['own']) == 2:
            parts.append('object %d of player %d' % (e['own'][1], e['own'][0] + 1))
        elif 'ecx' in e and not insight:
            parts.append('this=%s' % e['ecx'])
        strs = e.get('strs') or {}
        for text, t, slot in params:
            words = e['args'][slot:slot + 2]
            if not words:
                break
            if insight and t.kind in ('ptr', 'ref') and str(slot) not in strs:
                parts.append('(pointer)')
                continue
            v = decode_arg(t, words)
            s = strs.get(str(slot))
            parts.append(v + (' "%s"' % s if s is not None else ''))
        out = '#%d f%d (%s)' % (e['i'], e.get('frame', -1), ', '.join(parts))
        if 'ret' in e:
            out += ' -> %s' % ('(pointer)' if insight and self._ret_is_pointer(sig) else e['ret'])
        out += '  from ' + cs
        if 'us' in e and 'i' in e and 'type' in e:      # a trace record of a timed hook (a slowest entry has its own)
            out += '  ' + hooktimes.us_text(float(e['us']))
        return out

    def op_count(self, fns, seconds=5, time=False, slow=5):
        """Count the calls of each function in fns for seconds, with the frames that passed; the hooks come off.
        time: also each call's duration (calls, total, mean, median, max and the slowest `slow` calls with their
        frame and caller); without it the hooks only count, as cheap as ever."""
        g = self._game()
        ids = {}
        times = {}
        done = False
        k = self._slow_n(slow) if time else 0
        try:
            f0 = g.rpc.status()['frames']
            for fn in fns:
                va, _sig = self._resolve_fn(fn)
                self.hook_seq += 1
                hid = 'c%d' % self.hook_seq
                ids[hid] = (fn, va)             # before the hook: one that fails half set comes off too
                spec = {'count': True, 'ms': int(seconds * 1000)}
                if time:
                    spec.update({'time': True, 'slow': k})
                g.rpc.hook(hid, va, self._inside_fn(va, spec, time=True) if time else self._inside_fn(va, spec))
            _time.sleep(seconds + 0.3)
            counts = g.rpc.hookcounts()
            if time:
                times = {hid: hooktimes.summarize(g.rpc.hooktimes(hid)) for hid in ids}
            frames = g.rpc.status()['frames'] - f0
            done = True
        finally:
            self._unhook_own(g, ids, done)
        limited = self._limit_now()             # a switch while it counted that refuses count refuses the reply
        lines = ['%d sim frames in %.1f s' % (frames, seconds)]
        out = {}
        tout = {}
        for hid, (fn, va) in ids.items():
            c = counts.get(hid, {}).get('calls', 0)
            out[fn] = c
            lines.append('  %-40s %8d calls%s' % (self.sym.name_at(va), c,
                                                  ('  %.2f per frame' % (c / frames)) if frames else ''))
            if time:
                t = times.get(hid)
                if limited:
                    t = self._insight_times(t)
                tout[fn] = t
                lines += ['  ' + ln for ln in hooktimes.lines(t, None if limited else self._slow_where)]
        res = {'counts': out, 'frames': frames, 'lines': lines}
        if time:
            res['times'] = tout
        return res

    def _slow_where(self, e):
        """A slowest call of a timed count: its frame and caller."""
        caller = e.get('caller')
        cs = self.sym.name_at(caller) if isinstance(caller, int) else str(caller)
        return '#%d f%d  from %s' % (e.get('i', 0), e.get('frame', -1), cs)

    # -- probes ---------------------------------------------------------------------------------
    def _resolve_at(self, at):
        """An instruction's VA from an address (number or '0x...'), a symbol name, or 'name+0xOFF'."""
        if isinstance(at, int):
            return at
        text = str(at).strip()
        m = re.fullmatch(r'(.+?)\s*\+\s*(0x[0-9a-fA-F]+|\d+)', text)
        if m and not re.fullmatch(r'0x[0-9a-fA-F]+', text):
            return self.sym.addr(m.group(1)) + int(m.group(2), 0)
        return self.sym.addr(text)

    def op_probe(self, at, reads=('ecx',), n=50, seconds=10, wait=True):
        """A probe at any instruction (inside a function too): each hit records the reads (registers, memory at
        [reg+off], see probereads.py) with its frame, up to n hits or seconds. wait: block and return the hits;
        else return its id at once (results(id) shows the hits, hooks lists it, unhook removes it)."""
        g = self._game()
        va = self._resolve_at(at)
        specs = probereads.parse_all(reads)
        self.hook_seq += 1
        hid = 'p%d' % self.hook_seq
        if not hasattr(self, 'probes'):
            self.probes = {}
        self.probes[hid] = (va, specs)
        _evs, start_idx = g.events_since(0)
        g.rpc.hook(hid, va, {'probe': True, 'nargs': 0, 'reads': specs, 'n': int(n),
                             'ms': int(seconds * 1000) if seconds else 0})
        head = 'probe %s at %s @0x%X: %s' % (hid, self.sym.name_at(va), va,
                                             ', '.join(probereads.label(s) for s in specs))
        if not wait:
            return {'id': hid, 'lines': [head, '  placed; results(id="%s") shows its hits, unhook removes it' % hid]}
        done = g.wait_event(lambda e: e.get('type') == 'hook-done' and e.get('id') == hid, seconds + 5)
        self._limit_now()                       # a switch while it waited that refuses probe refuses the reply
        evs, _ = g.events_since(start_idx, ('hook',))
        evs = [e for e in evs if e.get('id') == hid]
        lines = [head, '  %d hits, %d recorded (%s)' % (done['calls'] if done else -1, len(evs),
                                                       done['why'] if done else 'no end event')]
        lines += ['  ' + probereads.hit_text(e, specs) for e in evs]
        return {'id': hid, 'calls': done['calls'] if done else None, 'reads': [probereads.label(s) for s in specs],
                'hits': [{'i': e.get('i'), 'frame': e.get('frame'), 'tid': e.get('tid'), 'values': e.get('reads')}
                         for e in evs],
                'lines': lines}

    def _probe_lines(self, hid, evs):
        """results' lines for a probe placed with wait=false."""
        va, specs = self.probes[hid]
        return (['%s (%s): %d hit(s) recorded' % (self.sym.name_at(va), hid, len(evs))]
                + ['  ' + probereads.hit_text(e, specs) for e in evs])

    @staticmethod
    def _unhook_own(g, ids, raise_errors):
        """Remove the hooks count set, only its own: trace, watch and others keep theirs. An unhook error is
        raised only when nothing else went wrong (raise_errors), so it never hides the error that ended count."""
        err = None
        for hid in ids:
            try:
                g.rpc.unhook(hid)
            except Exception as e:
                err = err or e
        if err is not None and raise_errors:
            raise err

    def op_hooks(self):
        """The game's hooks and their call counts; the lines list the ones still active."""
        g = self._game()
        c = g.rpc.hookcounts()
        live = {k: v for k, v in c.items() if not v['done']}
        return {'hooks': c, 'lines': ['%d active hooks' % len(live)] + ['  %s: %d calls' % (k, v['calls'])
                                                                      for k, v in live.items()]}

    def op_unhook(self, id='all'):
        """Remove one hook by id, or all of them."""
        n = self._game().rpc.unhook(id)
        return {'lines': ['removed %d hook(s)' % n]}
