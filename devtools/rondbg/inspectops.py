"""Reading the game (paths, class layouts, symbols, the console, the debug log) and the opt-in writes (set, call)."""
import re
import struct

from paths import evaluate, format_value
from rules import console_allowed


class InspectOps:
    """Daemon mixin: reading the game (paths, class layouts, symbols, the console, the debug log) and the opt-in
    writes (set, call)."""
    # -- reading --------------------------------------------------------------------------------
    def op_get(self, path, max=20):
        """The value at a path (paths.py), formatted; on In sight only what _limit_target lets through."""
        g = self._game()
        ctx = g.ctx()
        v = self._limit_target(g, path, 'get') if self._limited() else evaluate(ctx, path)
        return {'lines': format_value(ctx, v, max_lines=max)}

    op_dump = op_get

    def op_members(self, cls, max=60):
        """A class's layout from rise.pdb: size, bases and its members with their offsets."""
        t = self.types()
        lay = t.cls(cls)
        lines = ['%s: size 0x%X, %d members%s' % (lay.name, lay.size, len(lay.members),
                                                    ', bases ' + ', '.join('%s@+0x%X' % (b, o) for o, b in lay.bases)
                                                    if lay.bases else '')]
        flat = t.flat_members(cls)
        for off, name, mt, owner in flat[:max]:
            lines.append('  +0x%-5X %-30s %s%s' % (off, name, mt.name, '  (%s)' % owner if owner else ''))
        if len(flat) > max:
            lines.append('  (+%d more; --max to raise)' % (len(flat) - max))
        return {'lines': lines}

    def op_find_class(self, rx, max=40):
        """The rise.pdb classes whose names match the regular expression rx, with their sizes."""
        hits, n = self.types().find(rx, max)
        return {'lines': ['%d classes match' % n] + ['  %-50s size 0x%X' % h for h in hits]}

    def op_sym(self, name, max=20):
        """A symbol's address and signature (or data type); for a name that is not one, the symbols that match it."""
        try:
            va = self.sym.addr(name)
            lines = ['%s = 0x%X' % (self.sym.name_at(va), va)]
            sig = self.sym.signature(name)
            if sig:
                lines.append('  ' + sig.text)
            else:
                dt = self.sym.data_type_text(name)
                if dt:
                    lines.append('  type: ' + dt)
            return {'va': va, 'lines': lines}
        except KeyError:
            hits, n = self.sym.search(name, max)
            if not n:
                raise
            return {'lines': ['%d symbols match' % n] + ['  0x%08X %s %s' % (va, 'f' if f else ' ', sh)
                                                         for va, f, _mg, sh in hits]}

    # -- console --------------------------------------------------------------------------------
    def op_console(self, line, allow_sim=False, timeout=10):
        """Run a line in the game's console and return what it printed (rules.console_allowed decides which lines;
        allow_sim lets one that changes the match through and marks the run altered)."""
        g = self._game()
        st = g.rpc.status()
        if self._limited():
            import sightlimits
            refused = sightlimits.check_console(line)
            if refused:
                raise RuntimeError(refused)
        ok, why = console_allowed(line, st['mp'], allow_sim)
        if not ok:
            raise RuntimeError(why)
        if allow_sim and line.split()[0].lower() not in ('?',):
            g.altered.append('console: ' + line)
        r = g.job('console', {'line': line}, int(timeout * 1000))
        lines = r['lines'] or ['(no console output; parse_cmd returned %s)' % r['ret']]
        return {'ret': r['ret'], 'frame': r['frame'], 'lines': lines}

    # -- logs -----------------------------------------------------------------------------------
    def op_log(self, grep=None, tail=20, console=False):
        """The game's debug-output lines (or with console its console's), with the Frida script's errors and a detach:
        grep filters them, the last tail are shown."""
        if not self.game:
            raise RuntimeError('no game this session')
        if console and self._limited():
            import sightlimits
            raise RuntimeError(sightlimits.refusal('log', "the console's lines name no writer, so they cannot be held "
                                                          'to what the player could see; console answers its own '
                                                          'commands'))
        kinds = ('console',) if console else ('log', 'agent-error', 'detached')
        getattr(self.game, 'drain', lambda t: True)(1.0)     # the game's messages still queued (Game._on_message)
        evs, _ = self.game.events_since(0, kinds)
        evs = [e for e in evs if e['type'] != 'log' or (e.get('text') or '').strip()]   # bare newlines
        hidden = 0
        if self._limited() and not console:
            # In sight: only lines from the writers classified as showing nothing of the other players; the count
            # is taken before grep, so a pattern cannot probe the hidden lines
            import sightlimits
            evs, hidden = sightlimits.filter_log(evs, sightlimits.class_of_function(self.sym))
        if grep:
            r = re.compile(grep, re.I)
            evs = [e for e in evs if r.search(e.get('text', '') or '')]
        sel = evs[-int(tail):] if tail else evs
        lines = ['%d %s lines%s' % (len(evs), 'console' if console else 'debug-output',
                                    ', last %d:' % len(sel) if len(sel) < len(evs) else ':')]
        if hidden:
            lines.append('  (%d line(s) hidden because Matrix Vision is off: it hides the game log, the command manager, script '
                         'output and any writer not classified)' % hidden)
        for e in sel:
            if e['type'] == 'detached':
                lines.append('  [detached: %s %s]' % (e.get('reason'), e.get('crash') or ''))
            elif e['type'] == 'agent-error':
                lines.append('  [agent error] ' + e.get('text', ''))
            else:
                text = ' '.join((e.get('text') or '').split())          # one line per entry
                lines.append('  f%s %s' % (e.get('frame', '?'), text[:200] + (' [...]' if len(text) > 200 else '')))
        return {'lines': lines}

    # -- writes (opt-in) ------------------------------------------------------------------------
    def op_set(self, path, value, allow_write=False):
        """Write a number or pointer at a path (only with allow_write; never in multiplayer); the run is marked
        altered."""
        if not allow_write:
            raise RuntimeError('set changes game memory; pass --allow-write (the run is then marked altered)')
        g = self._game()
        if g.rpc.status().get('mp'):
            raise RuntimeError('refused: this is a multiplayer game (a memory write on one machine desyncs the others)')
        ctx = g.ctx()
        v = self._limit_target(g, path, 'set') if self._limited() else evaluate(ctx, path)
        t = v.t
        if t.kind == 'float':
            raw = struct.pack('<f' if t.size == 4 else '<d', float(value))
        elif t.kind in ('int', 'uint', 'char', 'bool', 'enum', 'wchar', 'ptr'):
            n = int(value, 0) if isinstance(value, str) else int(value)
            raw = (n & ((1 << (8 * t.size)) - 1)).to_bytes(t.size, 'little')
        else:
            raise ValueError('set handles numbers and pointers; %s is %s' % (path, t.name))
        old = format_value(ctx, v)[0]
        g.job('write', {'addr': v.addr, 'hex': raw.hex()}, 10000)
        g.altered.append('set %s = %s' % (path, value))
        return {'lines': ['before: ' + old, 'after:  ' + format_value(ctx, v)[0]]}

    def _limit_call(self, g, fn, va, sig, given):
        """In sight: call only a method of your own side's record, named by its path (this), with plain number
        arguments and no pointer coming back: -> the values with this as its address. Raises the refusal line."""
        import sightlimits
        t = self.types()
        name = self.sym.name_at(va).split('(')[0]
        if name not in sightlimits.D.CALL_METHODS:
            raise RuntimeError(sightlimits.refusal('call', '%s is not classified for Matrix Vision off (only %s): a method may '
                                                           "read the computer's planning or the other players"
                                                   % (name, ', '.join(sorted(sightlimits.D.CALL_METHODS)))))
        if sig.conv != 'thiscall' or sig.static:
            raise RuntimeError(sightlimits.refusal('call', '%s has no this to attribute; with Matrix Vision off call a method '
                                                           'of your own record, this named by its path' % fn))
        this = str(given[0]).strip() if given else ''
        if not this or re.fullmatch(r'[-+]?(0[xX][0-9a-fA-F]+|\d+)', this):
            raise RuntimeError(sightlimits.refusal('call', 'this must be a named path of your own side (such as '
                                                           'leaders.list[N]), not a number'))
        v = self._limit_target(g, this, 'call', record_ok=True)
        cls = name.rsplit('::', 1)[0]
        if v.t.kind != 'class' or not sightlimits.derives(t, v.t.cls, cls):
            raise RuntimeError(sightlimits.refusal('call', '%s is not a %s' % (this, cls)))
        for p in sig.params:
            if t.from_text(p).kind in ('ptr', 'ref'):
                raise RuntimeError(sightlimits.refusal('call', '%s takes a pointer (%s), which cannot be attributed'
                                                       % (fn, p)))
        if t.from_text(sig.ret).kind in ('ptr', 'ref'):
            raise RuntimeError(sightlimits.refusal('call', '%s returns a pointer, which cannot be attributed' % fn))
        return ['0x%X' % v.addr] + list(given[1:])

    def op_call(self, fn, values=None, allow_write=False):
        """Call a game function from the map with values (only with allow_write; never in multiplayer); the run is
        marked altered."""
        if not allow_write:
            raise RuntimeError('call runs game code; pass --allow-write (the run is then marked altered)')
        g = self._game()
        if g.rpc.status().get('mp'):
            raise RuntimeError('refused: this is a multiplayer game (game code run on one machine desyncs the others)')
        va, sig = self._resolve_fn(fn)
        if not sig:
            raise ValueError('no signature for %s; call needs a C++ function from the map' % fn)
        t = self.types()
        types, vals = [], []
        given = list(values or [])
        if self._limited():
            given = self._limit_call(g, fn, va, sig, given)
        if sig.conv in ('thiscall',) and not sig.static:
            types.append('pointer')
            vals.append(given.pop(0) if given else '0')
        for p in sig.params:
            ti = t.from_text(p)
            if not given:
                raise ValueError('%s needs %d argument(s): %s' % (fn, len(sig.params), ', '.join(sig.params)))
            gv = given.pop(0)
            if ti.kind == 'float':
                types.append('float' if ti.size == 4 else 'double')
                vals.append(float(gv))
            elif ti.kind in ('ptr', 'ref'):
                types.append('pointer')
                vals.append(gv)
            else:
                types.append('int' if ti.size <= 4 else 'int64')
                vals.append(int(gv, 0))
        rt = t.from_text(sig.ret)
        ret = 'void' if rt.kind == 'void' else 'float' if rt.kind == 'float' and rt.size == 4 else \
            'double' if rt.kind == 'float' else 'pointer' if rt.kind in ('ptr', 'ref') else 'int'
        conv = {'thiscall': 'thiscall', 'stdcall': 'stdcall', 'fastcall': 'fastcall'}.get(sig.conv, 'mscdecl')
        r = g.job('call', {'va': va, 'types': types, 'values': vals, 'ret': ret, 'conv': conv}, 10000)
        g.altered.append('call %s(%s)' % (fn, ', '.join(map(str, vals))))
        return {'ret': r['ret'], 'lines': ['%s -> %s' % (sig.text, r['ret'])]}
