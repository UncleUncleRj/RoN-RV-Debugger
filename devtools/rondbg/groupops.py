"""GroupOps: named groups of your units for one match (`group`, @NAME in ids) and the match key.

A group is a name for a list of your unit ids, kept by the daemon (not the game's Ctrl+number groups); @NAME in any
ids argument stands for its living units. `_match_key` tells one match from the next, including a new battle in the
same game process, so groups, their last orders, the board (boardops) and the play check (playcheckops) never
carry over.
"""
import threading


class GroupOps:
    # -- group names: @NAME wherever ids are taken (docs/buttons.md, part D; the forces: docs/board.md, 1b) ---------
    _MATCH_LOCK = threading.Lock()
    _GROUPS_LOCK = threading.Lock()         # one thread at a time starts a new match's groups

    def _match_key(self, g):
        """(pid, run, epoch): one match. The epoch rises when the engine has set up another one in the same game
        process and run (the script's count of Game::init calls: a loaded save, whose frame may be higher, and the
        battles of Conquer the World) or when the frame goes back, so groups, the board and the plan never carry
        over. Both are read inside the lock: threads (the board's scanner, replies) then record them in the order
        they read them, and an older read that lands late is never taken for the frame going back."""
        base = (getattr(g, 'pid', None), str(getattr(g, 'run', None)))
        with self._MATCH_LOCK:
            try:
                status = g.rpc.status()
                now = int(status.get('frame') or 0), int(status.get('matches') or 0)
            except Exception:
                now = None
            if getattr(self, '_match_base', None) != base:
                self._match_base, self._match_epoch, self._match_seen = base, 0, None
            elif now and self._match_seen and (now[0] < self._match_seen[0] or now[1] > self._match_seen[1]):
                self._match_epoch += 1
            if now:
                self._match_seen = now
            return base + (self._match_epoch,)

    def _group_store(self, g):
        """{group name: unit ids} for this match; a new match starts with none."""
        with self._GROUPS_LOCK:             # the key is read inside: an older match never resets a newer one
            key = self._match_key(g)
            if getattr(self, '_groups_key', None) != key:
                self._groups, self._group_orders, self._groups_key = {}, {}, key
            return self._groups

    def _group_orders_of(self, g):
        """{group name: its last order {'verb', 'x', 'y', 'target', 'frame'}} for this match."""
        self._group_store(g)
        return self._group_orders

    @staticmethod
    def _group_name(name):
        """A group name as stored: without a leading @, lower case; raises unless letters, digits, - and _."""
        key = str(name).strip().lstrip('@').lower()
        if not key or not key.replace('-', '').replace('_', '').isalnum():
            raise ValueError('group: a name is letters, digits, - and _ (not %r)' % str(name))
        return key

    @staticmethod
    def _one_group(ids):
        """The group name when ids is one @NAME word, else None."""
        words = ids if isinstance(ids, (list, tuple)) else str(ids or '').replace(',', ' ').split()
        if len(words) == 1 and str(words[0]).startswith('@'):
            return str(words[0])[1:].lower()
        return None

    def _expand_ids(self, g, ids):
        """ids with @NAME words -> the group's living units in their place (a string, as the ops take ids). A group
        with no living unit is refused, so an order never goes out empty."""
        if ids is None:
            return None
        words = ids if isinstance(ids, (list, tuple)) else str(ids).replace(',', ' ').split()
        if not any(str(w).startswith('@') for w in words):
            return ids
        store = self._group_store(g)
        alive = {u['id'] for u in self._units_of(g, self._me(g))}
        out = []
        for w in words:
            w = str(w)
            if w.startswith('@'):
                name = w[1:].lower()
                if name not in store:
                    raise ValueError('no group named %s (group lists them; group --ids ... makes one)' % name)
                live = [i for i in store[name] if i in alive]
                if not live:
                    raise ValueError('group %s has no living units (group lists your groups)' % name)
                out += [str(i) for i in live]
            else:
                out.append(w)
        return ' '.join(dict.fromkeys(out))

    @staticmethod
    def _order_text(o):
        """A group's last order as text: 'move to (x,y) on target'."""
        where = ' to (%s,%s)' % (o['x'], o['y']) if o.get('x') is not None and o.get('y') is not None else ''
        return '%s%s%s' % (o['verb'], where, ' on %s' % o['target'] if o.get('target') else '')

    def _group_list(self, store, gorders, own):
        """group alone: each group with its living members by type, centre and last order; the dead leave."""
        lines = []
        for n in sorted(store):
            gids = store[n]
            live = [own[i] for i in gids if i in own]
            if not live:
                store.pop(n)
                gorders.pop(n, None)
                lines.append('%s: all its units are lost (the group is removed)' % n)
                continue
            store[n] = [u['id'] for u in live]
            by = {}
            for u in live:
                by[u.get('type') or '?'] = by.get(u.get('type') or '?', 0) + 1
            types = ', '.join('%d %s' % (c, t) for t, c in sorted(by.items(), key=lambda kv: (-kv[1], kv[0])))
            cx = sum(u['x'] for u in live) / len(live)
            cy = sum(u['y'] for u in live) / len(live)
            o = gorders.get(n)
            lost = len(gids) - len(live)
            lines.append('%s: %d (%s) around (%d,%d)%s%s; ids %s' % (
                n, len(live), types, round(cx), round(cy), ', last order ' + self._order_text(o) if o else '',
                '; %d lost since the last list' % lost if lost else '',
                ' '.join(str(u['id']) for u in live[:24]) + (' ...' if len(live) > 24 else '')))
        if not lines:
            lines.append('no groups (group --ids ... makes one named for its make-up; group NAME --ids ... names it)')
        return {'groups': {n: list(v) for n, v in store.items()}, 'lines': lines}

    def op_group(self, name=None, ids=None, drop=False, add=False, rename=None):
        """Your forces as named groups, one per task (docs/board.md, 1b). group --ids ... saves a new group named for
        its make-up by the game's own rule for control groups (infantry-1, cavalry-2, mixed-army-1, mixed-navy-1 ...);
        group NAME --ids ... saves or replaces NAME; --add adds to it (merging: the units leave their old groups, and
        a group left empty is removed); --rename NEW renames it for its task (attack-blue, defend-city); --drop
        removes it; group alone lists them: living members by type, centre, last order. A unit is in one group at a
        time; the dead leave. @NAME works wherever ids are taken (order, army, options, camera, board). This match
        only; not the game's Ctrl+number groups."""
        import board
        import orders
        g = self._game()
        me = self._me(g)
        store = self._group_store(g)
        gorders = self._group_orders
        own = {u['id']: u for u in self._units_of(g, me)}
        if name is None and ids is None:
            if drop or add or rename is not None:
                raise ValueError('group: --drop, --add and --rename need a group name')
            return self._group_list(store, gorders, own)
        key = self._group_name(name) if name is not None else None
        if rename is not None:
            if key not in store:
                raise ValueError('no group named %s (group lists them)' % key)
            new = self._group_name(rename)
            if new != key and new in store:
                raise ValueError('a group named %s exists already: pick another name, or merge with group %s --add '
                                 '--ids @%s' % (new, new, key))
            store[new] = store.pop(key)
            if key in gorders:
                gorders[new] = gorders.pop(key)
            return {'groups': {n: list(v) for n, v in store.items()},
                    'lines': ['group %s is now %s; use @%s for ids' % (key, new, new)]}
        if drop:
            if key is None:
                raise ValueError('group: --drop needs a group name')
            store.pop(key, None)
            gorders.pop(key, None)
            return {'groups': {n: list(v) for n, v in store.items()}, 'lines': ['group %s dropped' % key]}
        rs = orders.refs(self._expand_ids(g, ids), me)
        if not rs:
            raise ValueError('group: give its unit ids (--ids)')
        keep = list(dict.fromkeys(oid for who, oid in rs if who == me and oid in own))
        left = [('%d:%d' % (who, oid)) if who != me else str(oid) for who, oid in rs if who != me or oid not in own]
        if not keep:
            raise ValueError('group %s: none of these is a unit of yours' % (key or ''))
        if key is None:
            key = board.next_name(board.makeup_word([self._type_cat(g, own[i].get('ptype')) for i in keep]),
                                  set(store))
        base = [i for i in store.get(key, []) if i in own] if add else []
        members = base + [i for i in keep if i not in base]
        taken, emptied = [], []
        moving = set(members)
        for n in list(store):
            if n == key:
                continue
            after = [i for i in store[n] if i not in moving]
            if len(after) == len(store[n]):
                continue
            if after:
                taken.append('@%s (%d)' % (n, len(store[n]) - len(after)))
                store[n] = after
            else:
                store.pop(n)
                gorders.pop(n, None)
                emptied.append('@' + n)
        store[key] = members
        lines = ['group %s: %d units (%s); use @%s for ids' % (key, len(members), ' '.join(str(i) for i in members[:24]),
                                                               key)]
        if emptied:
            lines.append('  %s merged into %s (no units left there: removed)' % (', '.join(emptied), key))
        if taken:
            lines.append('  taken from %s (a unit is in one group at a time)' % ', '.join(taken))
        if left:
            lines.append('  left out (not a unit of yours, or not there): ' + ' '.join(left))
        return {'groups': {n: list(v) for n, v in store.items()}, 'lines': lines}
