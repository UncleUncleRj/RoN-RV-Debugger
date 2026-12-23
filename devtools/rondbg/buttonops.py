"""ButtonOps: the buttons your objects offer, as the panel would show them: `options` and `can`.

The 'options' job (hooks/buttons.js) has the game build the command panel for your objects as if you had selected
them, then puts your own selection and panel back. `options` lists every button with its cost and whether it can be
pressed (by the name `order use` takes); `can` lists what a building can queue now.
"""
import buttons
import plansites


class ButtonOps:
    # -- what your buildings can queue now (the 'options' job, hooks/buttons.js) --------------------------------------
    def _queue_name(self, g, t, kind):
        """t's name as order --type takes it back to the same index: the shown name, else the internal one, else
        the index."""
        for shown in (True, False):
            n = self.type_name(g, t, shown=shown)
            if not n:
                continue
            try:
                if self.order_type_index(g, n, kind) == t:
                    return n
            except ValueError:
                pass
        return '0x%X' % t

    def _option_groups(self, g, me, ids):
        """ids -> the job's groups: each building alone, all units as one group (as the panel takes a selection).
        Your own objects only: any other id gets orders.HIDDEN's words. Units and buildings together are refused."""
        import orders
        rs = orders.refs(ids, me)
        if not rs:
            raise ValueError('name your units or buildings by id (units lists them)')
        for who, oid in rs:
            if who != me:
                raise ValueError(orders.HIDDEN % ('%d:%d' % (who, oid)))
        blds = [oid for _w, oid in rs if oid >= orders.FIRST_BUILDING_ID]
        unts = [oid for _w, oid in rs if oid < orders.FIRST_BUILDING_ID]
        if blds and unts:
            raise ValueError('name units or buildings, not both (a building\'s buttons are its own)')
        if blds:
            return [{'ids': [b], 'buildings': True} for b in blds]
        return [{'ids': unts[:orders.GROUP_MAX], 'buildings': False}]

    def _options_job(self, g, me, groups, mode=0, mode_data=0):
        """The 'options' job for these groups: each group's buttons with their checks. mode, mode_data: the panel
        page as Options::mode and its data (buttons.page_mode)."""
        import orders
        args = {'who': me - 1, 'groups': groups, 'mode': mode, 'mode_data': mode_data,
                'console_ref': buttons.CONSOLE_REF, 'sel_ref': buttons.SELECT_LIST_REF, 'sel_bytes': buttons.SELECT_BYTES,
                'options_ref': buttons.OPTIONS_REF, 'make_fn': buttons.SELECT_MAKE_OPTIONS,
                'objects_va': orders.LEADER_OBJECTS_VA, 'unit_mark_va': orders.UNIT_MARK_VA,
                'building_first': orders.FIRST_BUILDING_ID, 'captain_fns': list(orders.CAPTAIN_FNS),
                'leaders_va': orders.LEADERS_VA, 'leader_bytes': orders.LEADER_BYTES, 'types_ref': orders.TYPES_REF,
                'queue_fail_va': orders.QUEUE_FAIL, 'pay_fns': list(orders.PAY_FNS), 'self_fns': list(orders.SELF_FNS),
                'active_fns': list(orders.ACTIVE_FNS),
                'cost_fns': list(orders.COST_FNS), 'tech_first': orders.BUILD_LAST + 1,
                'options_bytes': buttons.OPTIONS_BYTES, 'option_bytes': buttons.OPTION_BYTES,
                'option_room': buttons.OPTION_ROOM, 'buy_last': max(buttons.BUY_CODES),
                'queue_codes': sorted(buttons.QUEUE_CODES), 'spell_code': buttons.SPELL,
                'market_codes': sorted(buttons.BUY_CODES | buttons.SELL_CODES),
                'craft_first': buttons.CRAFT_FIRST, 'craft_last': buttons.CRAFT_LAST, 'spelltypes_ref': buttons.SPELLTYPES_REF,
                'fn': {k: orders.FN[k] for k in ('researching', 'has_tech', 'type_avail', 'can_queue')} | {
                    'spellcaster': buttons.GET_SPELLCASTER, 'valid_spellcaster': buttons.GET_VALID_SPELLCASTER,
                    'market_prices': buttons.CALC_MARKET_PRICES}}
        return g.job('options', args, 15000)

    def _button_name(self, g, t):
        """A type's name as order train / research / build --type takes it back (units, buildings, techs)."""
        import orders
        if orders.UNIT_FIRST <= t <= orders.UNIT_LAST:
            kind = 'unit'
        elif orders.BUILD_FIRST <= t <= orders.BUILD_LAST:
            kind = 'building'
        else:
            kind = 'tech'
        n = self._queue_name(g, t, kind)
        return None if n.startswith('0x') else n

    def _named_buttons(self, g, entries):
        """The job's button entries with the names `order use` takes (buttons.name_entries)."""
        return buttons.name_entries(entries, self.option_names(), lambda t: self._button_name(g, t))

    def op_options(self, ids, page=None):
        """The buttons the game shows for your objects, as if you had selected them, without touching your
        selection or panel: one building at a time (several ids: each on its own), or units as one group. Each
        button by the name `order use` takes, with yes and its cost, or why not. page: main (default), or a
        Citizen's build menu: build, military, wonders."""
        import orders
        g = self._game()
        if not g.rpc.status().get('playing'):
            raise RuntimeError('no match is playing')
        me = self._me(g)
        mode, mode_data = buttons.page_mode(page)
        groups = self._option_groups(g, me, self._expand_ids(g, ids))
        res = self._options_job(g, me, groups, mode, mode_data)
        own = {b['id']: b for b in self._own_buildings(g, me)} if groups[0]['buildings'] else {}
        lines, data = [], []
        if res.get('restored') is False:
            lines.append('WARNING: your selection or panel may not be as it was (the restore did not match); '
                         'select again if it looks wrong')
        for grp in res.get('groups') or []:
            named = self._named_buttons(g, grp.get('entries') or [])
            for oid, why in grp.get('dropped') or []:
                lines.append('#%d: %s' % (oid, orders.HIDDEN % oid if why in ('gone', 'no such unit') else why))
            if not grp.get('ids') or not [i for i in grp['ids'] if i not in dict(grp.get('dropped') or [])]:
                continue
            if grp['ids'][0] >= orders.FIRST_BUILDING_ID:
                b = own.get(grp['ids'][0], {})
                head = '%s #%d' % (b.get('type', 'building'), grp['ids'][0])
                if b:
                    head += ' at (%d, %d)' % (b.get('x', 0), b.get('y', 0))
                if grp.get('queue_max'):
                    head += ', queue %s/%s' % (grp.get('queued', b.get('queued', '?')), grp['queue_max'])
            else:
                head = '%d unit(s) %s' % (len(grp['ids']), ' '.join(str(i) for i in grp['ids'][:12]))
            lines.append('%s: %d button(s)%s' % (head, len(named), '' if named else ' (none)'))
            idtext = ' '.join(str(i) for i in grp['ids'][:12])
            for e in named:
                lines.append('  ' + buttons.line(e).replace(' ID ', ' %s ' % idtext))
            if grp.get('endless') is not None:
                lines.append('  ' + buttons.endless_line(grp['endless']).replace('ID', str(grp['ids'][0])))
            if named:
                lines.append('  press one with: order use %s "<name>"' % ' '.join(str(i) for i in grp['ids'][:12]))
            data.append({'ids': grp['ids'], 'endless': grp.get('endless'), 'queue_max': grp.get('queue_max'),
                         'buttons': [{k: e.get(k) for k in ('name', 'label', 'code', 'type', 'disabled', 'gx', 'gy')}
                                     | {'ok': buttons.availability(e)[0], 'why': buttons.availability(e)[1]}
                                     for e in named]})
        return {'objects': data, 'lines': lines}

    def _queue_items(self, g, entries):
        """The queue buttons among a building's job entries: {type, name, kind, button, ok, why, cost}."""
        import orders
        items = []
        for e in self._named_buttons(g, entries):
            if e['code'] not in buttons.QUEUE_CODES or not e.get('check'):
                continue
            t = e['type']
            kind = 'unit' if orders.UNIT_FIRST <= t <= orders.UNIT_LAST else 'tech'
            why = orders.queue_why(e['check'])
            items.append({'type': t, 'name': self._queue_name(g, t, kind), 'kind': kind, 'button': e['name'],
                          'ok': why is None, 'why': why, 'cost': orders.cost_dict(e['check'].get('cost'))})
        return items

    def _menu_name(self, g, me, name):
        """What your Citizens' build menu calls the building `name` now, when it has moved on with its line (a Fort is
        a Fortress in later ages: plansites.in_menu); None when it has not, or when the menu cannot be read. The menu
        is asked for the buildings of such a line alone."""
        citizens = self._citizen_ids(g, me) if len(plansites.line(str(name or '').strip().title())) > 1 else []
        names = []
        for page in (0, 1) if citizens else ():
            groups = self._options_job(g, me, [{'ids': citizens[:1], 'buildings': False}], 1, page).get('groups') or [{}]
            names += [self._button_name(g, e['type']) or self.type_name(g, e['type'])
                      for e in groups[0].get('entries') or () if (e.get('type') or -1) >= 0]
        return plansites.in_menu(name, [n for n in names if n]) if names else None

    def op_can(self, ids):
        """What each of your buildings (ids as units lists them) can queue now: its train, research and upgrade
        buttons as `options` reads them, each with its cost and yes, or why not. Names as order train / research
        --type takes them. Your own buildings only: any other id gets the same words as one that is not there."""
        import orders
        g = self._game()
        me = self._me(g)
        rs = orders.refs(ids, me)
        if not rs:
            raise ValueError('can: name your buildings by id (units lists them)')
        own = {b['id']: b for b in self._own_buildings(g, me)}
        for who, oid in rs:
            if who != me or oid not in own:
                raise ValueError(orders.HIDDEN % ('%d:%d' % (who, oid)))
        res = self._options_job(g, me, [{'ids': [oid], 'buildings': True} for _w, oid in rs])
        lines, data = [], []
        for grp in res.get('groups') or []:
            oid = grp['ids'][0]
            b = own.get(oid, {})
            if grp.get('dropped'):
                lines.append('building #%d: not there' % oid)
                continue
            items = self._queue_items(g, grp.get('entries') or [])
            items.sort(key=lambda i: (not i['ok'], i['kind'] != 'unit', i['name']))
            data.append({'id': oid, 'type': b.get('type'), 'queued': grp.get('queued', b.get('queued')),
                         'queue_max': grp.get('queue_max'), 'items': items})
            lines.append('building #%d %s at (%d, %d), queue %s/%s: %d of %d can be queued now' % (
                oid, b.get('type', '?'), b.get('x', 0), b.get('y', 0), grp.get('queued', b.get('queued')),
                grp.get('queue_max'), len([i for i in items if i['ok']]), len(items)))
            for i in items:
                cost = orders.cost_text(i['cost'])
                lines.append('  %s: %s' % (i['name'], 'yes, %s' % cost if i['ok'] else
                                           'no, %s%s' % (i['why'], ' (%s)' % cost if i['why'] == orders.WHY['pay']
                                                         else '')))
            if not items:
                lines.append('  nothing (this building queues nothing)')
        return {'buildings': data, 'lines': lines}
