"""InterfaceOps: the game's interface in text: the command panel, the live key map and the interface state.

`panel` reads the command buttons from the game's own list, with their click points on the fixed grid; `keys` and
`hotkey_for` read the live key map from game memory; `_ui` is the interface state an input can
change (mode, local selection, placement, camera), and `ui_changes` turns two of them into sentences.
"""
import struct

import vinput

KEY_MAP_REF, KEYMAP_STRINGS, KEYMAP_ROWS, KEYMAP_ENTRY = 0x00C06228, 0x00C899D8, 461, 0x50
GRID_X0, GRID_DX, GRID_UP, GRID_DY = 32, 63, 145, 40     # command-button centres: x0 + dx*col, height - up + dy*row

# Engine Atlas facts for reading the interface (hud.html#commands, hotkeys.html#tables, nations.html#names-icons)
MODES = {0: 'normal play', 1: 'build menu', 2: 'stances', 3: 'government', 4: 'script editor', 19: 'diplomacy',
         20: 'diplomacy (negotiating)'}
CONDITIONS = {-1: '', -2: 'a building selected', -3: 'units selected', -4: 'a building selected',
              -5: 'aircraft selected', -6: 'land or sea units selected'}
MOUSE_NAMES = {1: 'Wheel Up', 2: 'Wheel Down', 3: 'Middle'}


def key_text(key, mouse=0):
    """A key-map key as the hotkey screen would say it: Ctrl+Shift+F, Wheel Up, '-' for none."""
    vkc = key & 0xFFFF
    mods = [m for bit, m in ((0x20000, 'Ctrl'), (0x40000, 'Alt'), (0x10000, 'Shift')) if key & bit]
    if vkc:
        names = {v: k for k, v in reversed(list(vinput.NAMES.items())) if len(k) > 1 and not k.startswith('oem')}
        if 0x30 <= vkc <= 0x5A:
            base = chr(vkc)
        elif vkc in names:
            base = names[vkc].capitalize() if not names[vkc].startswith('f') else names[vkc].upper()
        else:
            base = {0xBB: '=', 0xBC: ',', 0xBD: '-', 0xBE: '.', 0xBF: '/', 0xBA: ';', 0xDE: "'", 0xDB: '[',
                    0xDD: ']', 0xDC: '\\', 0xC0: '`'}.get(vkc, '0x%02X' % vkc)
    elif mouse:
        base = MOUSE_NAMES.get(mouse, 'Mouse %d' % mouse if mouse < 4 else 'Extra %d' % (mouse - 3))
    else:
        return '-'
    return '+'.join(mods + [base])


class InterfaceOps:
    # -- the command panel without a picture -----------------------------------------------------------
    def option_names(self):
        """{option code: OPTION_ name} from the type database's OptionIndex enum, read once; {} when unreadable."""
        cache = getattr(self, '_option_names', None)
        if cache is None:
            try:
                cache = self.types().enum_values('OptionIndex')
            except Exception:
                cache = {}
            self._option_names = cache
        return cache

    def op_panel(self):
        """What the command panel holds now: the interface mode, the selection, and each button (its command,
        the unit, building or technology it is for, and whether it is dimmed), read from the game's own list
        (MiscAccess::options, Atlas hud.html#commands)."""
        from paths import evaluate, read_number
        g = self._game()
        ctx = g.ctx()
        ui = self._ui(g)
        n = read_number(ctx, 'MiscAccess::options.num')        # the buttons in use (length is the capacity)
        lst = read_number(ctx, 'MiscAccess::options.list')
        names = self.option_names()
        buttons = []
        if lst and 0 < n <= 0x64:
            raw = g.read(lst, n * 0x14)
            for i in range(n):
                code, obj, count, dis = struct.unpack_from('<iiii', raw, i * 0x14)
                gx, gy = raw[i * 0x14 + 0x10], raw[i * 0x14 + 0x11]
                b = {'code': code, 'command': names.get(code, 'option %d' % code), 'object': obj, 'count': count,
                     'disabled': bool(dis), 'col': gx, 'row': gy}
                if obj > 0:
                    b['object_name'] = self.type_name(g, obj)
                buttons.append(b)
        sel = ui.get('selected')
        lines = ['interface: %s; %s selected; %d command button(s)' % (
            MODES.get(ui.get('mode'), ui.get('mode')), sel if sel is not None else '?', len(buttons))]
        if ui.get('ids'):
            kinds = {}
            for oid in ui['ids'][:40]:
                nm = self.object_type_name(g, oid, ui.get('who', 0))
                kinds[nm] = kinds.get(nm, 0) + 1
            lines.append('  selection: ' + ', '.join('%d %s' % (c, k) for k, c in kinds.items()))
        if ui.get('placing'):
            lines.append('  placing: %s (click the map where it goes; right click or Esc cancels)'
                         % (self.type_name(g, ui['placing']) or 'type %d' % ui['placing']))
        height = self._picture_height(g)
        for b in buttons:       # the grid's cells are fixed pixels from the bottom left (checked at 1920x1080)
            b['x'], b['y'] = GRID_X0 + GRID_DX * b['col'], height - GRID_UP + GRID_DY * b['row']
        for b in sorted(buttons, key=lambda b: (b['row'], b['col'])):
            lines.append('  click %4d %4d  %-26s %s%s' % (
                b['x'], b['y'], b['command'].removeprefix('OPTION_').lower(), b.get('object_name') or '',
                '  (dimmed)' if b['disabled'] else ''))
        return {'ui': ui, 'buttons': buttons, 'lines': lines}

    def _picture_height(self, g):
        """The game picture's height in pixels: the capture's, else the window size, else 1080."""
        try:
            h = self.capture_status()['height']
            if h:
                return h
        except Exception:
            pass
        return getattr(g, 'size_wh', (1920, 1080))[1]

    def _keymap_row(self, g, command):
        """The key-map row of a command name (OPTION_ may be left out); raises with the nearest names when none."""
        table = self._keymap(g)
        name = command.upper()
        if not name.startswith('OPTION_'):
            name = 'OPTION_' + name
        row = table.get(name) or table.get(command.upper())
        if row is None:
            near = self._near_keymap_rows(table, command)
            self._tl.quiet = True               # a name lookup, not input: not shown as a failed action
            raise ValueError('no key-map row %s%s; "keys WORD" lists the rows without pressing anything' % (
                name, ' (did you mean %s?)' % ', '.join(near) if near else ''))
        return row

    @staticmethod
    def _near_keymap_rows(table, word):
        """Up to 6 row names that contain the word (in the name or the shown name), else the closest spellings."""
        import difflib
        w = word.upper().removeprefix('OPTION_')
        hits = [n for n, r in table.items() if w in n or w in r['display'].upper()]
        return (hits or difflib.get_close_matches('OPTION_' + w, list(table), n=5))[:6]

    def hotkey_for(self, command):
        """(key name, modifiers, row) of a game command from the live key map (Atlas hotkeys.html#tables)."""
        g = self._game()
        row = self._keymap_row(g, command)
        vkc = row['key'] & 0xFFFF
        if not vkc:
            self._tl.quiet = True
            raise ValueError('%s has no key%s' % (row['name'], ' (it is on mouse button %d)' % row['mouse']
                                                  if row['mouse'] else ''))
        key = row['key']
        return '0x%02X' % vkc, {'shift': bool(key & 0x10000), 'ctrl': bool(key & 0x20000),
                                'alt': bool(key & 0x40000)}, row

    def _keymap(self, g):
        """{row name: row} from the live key map: key and mouse button (a dependent row's parent key added),
        mode, option, selection condition, the name the hotkey screen shows."""
        cache = getattr(self, '_keymap_cache', None)
        if cache and cache[0] == g.pid:
            return cache[1]
        from paths import string_text
        live = lambda v: v - 0x400000 + g.base          # noqa: E731
        u32 = lambda b, o: struct.unpack_from('<I', b, o)[0]   # noqa: E731
        s32 = lambda b, o: struct.unpack_from('<i', b, o)[0]   # noqa: E731
        kmap = u32(g.read(live(KEY_MAP_REF), 4), 0)
        names = live(KEYMAP_STRINGS)            # String[461] in place (MSVC mangles a static array as a pointer)
        ssize = self.types().cls('String').size
        rows = g.read(kmap + 4, KEYMAP_ROWS * KEYMAP_ENTRY)
        ctx = g.ctx()
        table = {}
        entries = []
        for i in range(KEYMAP_ROWS):
            e = KEYMAP_ENTRY * i
            entries.append({'key': u32(rows, e), 'mouse': u32(rows, e + 4), 'mode': s32(rows, e + 8),
                            'option': s32(rows, e + 0xC), 'param': s32(rows, e + 0x10),
                            'needs': s32(rows, e + 0x14), 'dep': s32(rows, e + 0x40), 'display_at': kmap + 4 + e + 0x18})
        for i, r in enumerate(entries):
            if 0 <= r['dep'] < KEYMAP_ROWS:             # a dependent row: the parent's key plus its own modifiers
                p = entries[r['dep']]
                r['key'], r['mouse'] = (p['key'] & 0xFFFF) | (r['key'] & 0x70000), p['mouse']
            try:
                nm = string_text(ctx, names + i * ssize)
            except Exception:
                nm = ''
            try:
                r['display'] = string_text(ctx, r.pop('display_at'))
            except Exception:
                r['display'] = ''
            if nm:
                r['name'] = nm.upper()
                table[r['name']] = r
        # cache only a filled map: read before the game builds it, every key is 0, and a cached empty map
        # would make every row "has no key" for the rest of the run (it shows after viewer restarts)
        if any(r['key'] or r['mouse'] for r in table.values()):
            self._keymap_cache = (g.pid, table)
        return table

    def op_keys(self, word=None, mode=None, max=40):
        """The game's hotkey rows (name, key, the menu it works in, what must be selected), without pressing
        anything. word: part of a row name or of the name the hotkey screen shows (farm, idle, wonder)."""
        g = self._game()
        table = self._keymap(g)
        want = {'normal': 0, 'build': 1, 'script': 4}.get(mode, mode)
        rows = [r for r in table.values()
                if (not word or word.upper() in r['name'] or word.upper() in r['display'].upper())
                and (want is None or r['mode'] == int(want))]
        lines = ['%d hotkey rows%s%s' % (len(rows), ' match %r' % word if word else '',
                                         ' in mode %s' % mode if mode is not None else '')]
        for r in rows[:int(max)]:
            lines.append('  %-30s %-12s %-12s %s%s' % (
                r['name'], key_text(r['key'], r['mouse']), MODES.get(r['mode'], 'mode %d' % r['mode']),
                r['display'], self._needs_text(g, r['needs'])))
        if len(rows) > int(max):
            lines.append('  (+%d more; narrow the word or raise --max)' % (len(rows) - int(max)))
        if rows and any(r['mode'] == 1 for r in rows[:int(max)]):
            lines.append('build-menu rows work only while the build menu is open (select a Citizen, then '
                         'OPTION_BUILD, key B, or its button); pressed in normal play the same key means something else')
        return {'rows': [dict(r) for r in rows[:int(max)]], 'lines': lines}

    def _needs_text(self, g, needs):
        """A key-map row's selection condition as '  [needs ...]' ('' when it needs nothing)."""
        if needs in CONDITIONS:
            return ('  [needs %s]' % CONDITIONS[needs]) if CONDITIONS[needs] else ''
        if needs >= 0:
            return '  [needs a %s selected]' % (self.type_name(g, needs) or 'type 0x%X' % needs)
        return '  [condition %d]' % needs

    # -- what the interface shows -------------------------------------------------------------------
    def _ui(self, g):
        """The interface state input can change: its mode, the local selection, the camera."""
        from paths import evaluate, read_number
        ctx = g.ctx()
        out = {}
        try:
            out['mode'] = read_number(ctx, 'MiscAccess::options.mode')
            play = self._seat(g)[0]               # the selection lists go by setup slot
            sel = 'select_groups.select_list.list[%d]' % play
            n = read_number(ctx, sel + '.num')
            out['selected'] = n
            out['who'] = read_number(ctx, sel + '.who')
            ids = []
            if 0 < n <= 128:
                ids = list(struct.unpack('<%dh' % n, g.read(evaluate(ctx, sel + '.list').addr, 2 * n)))
            out['ids'] = ids
            spot = read_number(ctx, 'MiscAccess::options.selecting_spot')
            out['placing'] = read_number(ctx, 'MiscAccess::options.opt.object') if spot else None
            out['camera'] = (round(read_number(ctx, 'MiscAccess::camera.loc_x')),
                             round(read_number(ctx, 'MiscAccess::camera.loc_y')))
        except Exception as e:
            out['error'] = str(e)
        return out

    @staticmethod
    def ui_changes(op, args, before, after):
        """Sentences on what an input changed in the interface, and whether it seems to have done nothing."""
        if 'error' in before or 'error' in after or not before or not after:
            return [], None
        said = []
        if before.get('mode') != after.get('mode'):
            said.append('interface: %s -> %s' % (MODES.get(before['mode'], before['mode']),
                                                 MODES.get(after['mode'], after['mode'])))
        if before.get('placing') != after.get('placing'):
            said.append('placing: %s' % ('%s - click the map where it goes (right click or Esc cancels)'
                                         % after.get('placing_name', 'type %s' % after['placing'])
                                         if after.get('placing') else 'no longer placing a building'))
        if before.get('selected') != after.get('selected') or before.get('ids') != after.get('ids'):
            said.append('selection: %d -> %d object(s)' % (before['selected'], after['selected']))
        cb, ca = before.get('camera'), after.get('camera')
        moved = cb and ca and (abs(cb[0] - ca[0]) > 1 or abs(cb[1] - ca[1]) > 1)
        if moved:
            said.append('THE CAMERA MOVED by (%d, %d): positions taken from an earlier picture are off now; '
                        'look again before clicking' % (ca[0] - cb[0], ca[1] - cb[1]))
        nothing = None
        if not said and op in ('click', 'drag') and (args or {}).get('button', 'left') == 'left':
            if after.get('placing'):
                # placement goes on after a valid spot while Shift is held, and after an invalid one always
                nothing = ('still placing %s: with Shift held a valid spot gets a foundation and placement goes on; '
                           'an invalid one says why in the tooltip (look to tell which)' % (
                               after.get('placing_name') or 'a building'))
            else:
                nothing = ('no change seen: the selection, the interface mode and the camera are as before (the '
                           'click may have hit nothing; a button that opens nothing new also looks like this)')
        return said, nothing
