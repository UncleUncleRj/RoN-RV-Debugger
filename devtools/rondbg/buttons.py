"""Buttons by name (docs/buttons.md, part A; engine facts in docs/research/buttons.md).

The 'options' job (hooks/buttons.js) asks the game for an object's buttons the way the panel does: it puts
a group of your objects in the local selection slot, calls SelectGroup::make_options and copies the Options list,
then puts the person's selection and panel back byte for byte. Each entry is an Option: the code (OptionIndex),
the type it carries, the disabled flag and its grid cell, plus what the job read for it (a queue type's checks and
cost, an ability's casters and target kind, a Market button's price).

This module names the entries (the name `order use` takes), matches a typed name to one, and words each entry in
one line. Names are made only from what the engine gave: the code's OptionIndex name and the type's game name.
"""
from orders import RES_NAMES, UNIT_FIRST, UNIT_LAST, cost_dict, cost_text, queue_why, WHY

# -- engine addresses (stock VAs; docs/research/buttons.md) ----------------------------------------------------------
OPTIONS_REF = 0x00C06204            # MiscAccess::options: a pointer to the Options (0xE8 bytes; list ArrayBase +0x10, room 100)
OPTIONS_BYTES = 0xE8
OPTION_BYTES, OPTION_ROOM = 0x14, 100
CONSOLE_REF = 0x00C06210            # MiscAccess::console; Console +0x2A0 play (the selection slot)
SELECT_LIST_REF = 0x00E8D444        # select_groups.select_list.list: SelectGroup[] (0x9F0 each), [play] the local one
SELECT_BYTES = 0x9F0
SELECT_MAKE_OPTIONS = 0x00716320    # SelectGroup::make_options (ECX = group): the panel's fill, members' vtable +0x54
SPELLTYPES_REF = 0x00C0AB10         # spelltypes: SpellType * per type (NULL for non-crafts); FLAGS +0x1C8
GET_SPELLCASTER = 0x0070CA10        # GroupData::get_spellcaster(type): a member of the craft's line, no points test
GET_VALID_SPELLCASTER = 0x0070C770  # GroupData::get_valid_spellcaster(type): also SpellTypeData::is_castable
CALC_MARKET_PRICES = 0x006DC2A0     # LeaderData::calc_market_prices(good, int *buy, int *sell): writes only its outs

QUEUE_CODES = {47, 48, 50, 162}               # TRAIN, RESEARCH, UPGRADE, GOVERN: GroupOut::issue_queue_up. Not 166
                                              # QUEUE: Options::exec sends a cancel for it (index table 0x0071BF3C,
                                              # entry 47 at 0x0071B71E: unqueue or stop spell), order cancel
SPELL = 4
BUY_CODES = {57, 58, 59}
SELL_CODES = {60, 61, 62}
CITY_GATHER = {53: 0x1A1, 54: 0x1A2, 55: 0x1A3, 56: -1}   # Options::do_city_gather's type per button
BUILD_CODES = {0, 1, 2}                       # a Citizen's build menu pages (OPTION_BUILD, _MILITARY, _WONDER)
CRAFT_FIRST, CRAFT_LAST = 0x275, 0x2AB

# buttons with an order verb of their own: `use` points there
VERB_OF = {3: 'repair', 6: 'guard', 8: 'patrol', 9: 'move', 10: 'attack', 17: 'stance', 25: 'halt',
           26: 'garrison', 31: 'eject', 51: 'rally', 0: 'build', 1: 'build', 2: 'build'}

# buttons `use` presses through an order verb (docs/research/wire-units.md, the census): the verb plans the bytes
# Options::exec (or the picked_spot that follows) would send; a verb that aims takes target or x, y as order does
PRESS = {7: 'follow', 11: 'explore-to', 12: 'flee-to', 14: 'transport', 15: 'disband', 16: 'disband',
         19: 'formation', 20: 'formation', 21: 'rotate', 22: 'rotate', 23: 'about-face', 24: 'advance',
         27: 'alarm', 28: 'alarm', 29: 'all-clear', 30: 'back-to-work', 32: 'disembark', 33: 'auto-explore',
         34: 'attack-ground', 35: 'transfer', 36: 'air-strike', 37: 'air-patrol', 43: 'scramble', 44: 'repeat',
         45: 'recall', 46: 'recall', 52: 'clear-rally', 166: 'cancel', 170: 'come-out'}
PRESS_NEEDS = {'follow': 'target (a unit)', 'explore-to': 'x, y', 'flee-to': 'target (your building)',
               'disembark': 'x, y', 'attack-ground': 'x, y', 'transfer': 'target (your Airbase or carrier)',
               'air-strike': 'target (an enemy)', 'air-patrol': 'x, y', 'trade': 'target (a city or Market)'}
FORM_BACK, ROTATE_LEFT, ROTATE_RIGHT = 20, 21, 22

LABELS = {0: 'build', 1: 'build', 2: 'build', 47: 'train', 48: 'research', 50: 'upgrade', 162: 'govern',
          57: 'buy', 58: 'buy 500', 59: 'buy all', 60: 'sell', 61: 'sell 500', 62: 'sell all',
          53: 'send idle Citizens to farms', 54: 'send idle Citizens to woodcutters',
          55: 'send idle Citizens to mines', 56: 'send idle Citizens to work',
          7: 'follow', 11: 'explore to', 12: 'flee to', 14: 'transport', 15: 'disband', 16: 'disband all',
          19: 'formation', 20: 'previous formation', 21: 'rotate left', 22: 'rotate right', 23: 'about face',
          24: 'advance', 27: 'alarm', 28: 'alarm', 29: 'all clear', 30: 'back to work', 32: 'disembark',
          33: 'auto explore', 34: 'attack ground', 35: 'transfer', 36: 'air strike', 37: 'air patrol',
          43: 'scramble', 44: 'repeat', 45: 'return', 46: 'recall', 52: 'clear rally', 166: 'cancel queue',
          170: 'come out'}

# craft FLAGS (+0x1C8) target letters: b 2 units, c 4 buildings, d 8 the ground (Atlas abilities.html#craft-fields)
TARGET_UNIT, TARGET_BUILDING, TARGET_GROUND = 2, 4, 8


def label(code, names, entry=None):
    """The button's label: our words for the codes `use` presses, else the OptionIndex name without OPTION_."""
    if code == SPELL and entry is not None:
        if entry.get('craft', True):
            return 'ability'
        return 'build aircraft' if entry.get('domain') == 2 else 'morph into'
    if code in LABELS:
        return LABELS[code]
    name = names.get(code)
    if not name:
        return 'option %d' % code
    return name.removeprefix('OPTION_').lower().replace('_', ' ')


def _type_word(entry, type_name):
    """The word after a button's label: the resource, formation or type it carries; '' when none is shown."""
    code, t = entry['code'], entry.get('type', -1)
    if code in BUY_CODES | SELL_CODES:
        return RES_NAMES[t] if 0 <= t < len(RES_NAMES) else 'resource %d' % t
    if code == 19:                                  # Options::do_formation(form): the button's type is the FormIndex
        from orders import FORMS
        return FORMS[t] if t is not None and 0 <= t < len(FORMS) else ''
    if t is None or t < 0 or code in CITY_GATHER or code in PRESS:
        return ''
    return type_name(t) or 'type %d' % t


MENU_OPENERS = {0: ('build menu', 'build'), 1: ('military build menu', 'military'),
                2: ('wonder build menu', 'wonders')}      # a Citizen's main-panel buttons that open a build page
NAVIGATION = {'next', 'back', 'cancel'}                     # a build page's paging buttons: left out


def name_entries(entries, names, type_name):
    """Each entry with 'label' and 'name' (label + the type's word); clashing names get ' 2', ' 3', ...
    A build page's paging buttons are left out."""
    out, seen = [], {}
    for e in entries:
        e = dict(e)
        e['label'] = label(e['code'], names, e)
        if e['label'] in NAVIGATION:
            continue
        if is_upgrade(e):
            e['label'] = 'upgrade to'       # a line upgrade: RESEARCH with the next unit as its type (seen live)
        if e['code'] in MENU_OPENERS and e.get('type', -1) < 0:
            e['label'] = MENU_OPENERS[e['code']][0]
            e['page'] = MENU_OPENERS[e['code']][1]
        word = _type_word(e, type_name)
        base = ('%s %s' % (e['label'], word)) if word else e['label']
        n = seen.get(base, 0) + 1
        seen[base] = n
        e['name'] = base if n == 1 else '%s %d' % (base, n)
        out.append(e)
    return out


def norm(text):
    """Text lower case with its whitespace runs as single spaces, for matching names."""
    return ' '.join(str(text).lower().split())


def _words_match(typed, name):
    """Every typed word is a prefix of the name's words, in order."""
    words = name.split()
    i = 0
    for w in typed.split():
        while i < len(words) and not words[i].startswith(w):
            i += 1
        if i == len(words):
            return False
        i += 1
    return True


def match(text, named):
    """-> (entry, []) for the one button the text names, else (None, candidate names). Exact first, then a unique
    prefix, then unique word prefixes (`upg pha`)."""
    want = norm(text)
    if not want:
        return None, [e['name'] for e in named]
    for e in named:
        if norm(e['name']) == want:
            return e, []
    for test in (lambda n: n.startswith(want), lambda n: _words_match(want, n)):
        hits = [e for e in named if test(norm(e['name']))]
        if len(hits) == 1:
            return hits[0], []
        if hits:
            return None, [e['name'] for e in hits]
    words = set(want.split())
    close = [e['name'] for e in named if words & set(norm(e['name']).split())]
    return None, close or [e['name'] for e in named]


AVAIL_TO_RESEARCH = 2                 # AvailIndex: an upgrade not researched yet (rise.pdb)


def is_upgrade(e):
    """A line upgrade: OPTION_UPGRADE, or OPTION_RESEARCH carrying a unit type (seen live at a Barracks)."""
    return e['code'] == 50 or (e['code'] == 48 and UNIT_FIRST <= e.get('type', -1) <= UNIT_LAST)


def availability(e):
    """-> (ok, why): ok None when the button has no Wire press (the line says which verb or 'not by wire yet')."""
    code = e['code']
    if code in QUEUE_CODES and e.get('check'):
        c = e['check']
        if is_upgrade(e) and c.get('avail') == AVAIL_TO_RESEARCH:
            c = dict(c, avail=4)            # the panel enables an upgrade at AVAIL_TO_RESEARCH (can_make == 2)
        why = queue_why(c)
        if why is None and e.get('disabled'):
            why = 'dimmed in the panel'
        return why is None, why
    if code in BUY_CODES | SELL_CODES:
        if not e.get('disabled'):
            return True, None
        res = RES_NAMES[e['type']] if 0 <= e.get('type', -1) < len(RES_NAMES) else 'resource'
        if code in SELL_CODES:
            return False, 'fewer than 100 %s' % res
        return False, 'too little wealth (100 %s costs %s wealth)' % (res, e.get('price', '?'))
    if code == SPELL and e.get('craft', True):
        if e.get('caster', -1) < 0:
            return False, 'none of these units casts it'
        if e.get('valid', -1) < 0:
            return False, 'cannot be cast now (craft points or conditions)'
        return True, None
    if code in CITY_GATHER:
        return (False, WHY['other']) if e.get('disabled') else (True, None)
    if e.get('disabled'):
        return False, 'dimmed in the panel'
    return None, None


def target_words(flags):
    """A craft's target kinds (FLAGS bits) in words: 'cast at once' or 'aims at a unit or a tile'."""
    if not flags:
        return 'cast at once'
    kinds = [w for bit, w in ((TARGET_UNIT, 'a unit'), (TARGET_BUILDING, 'a building'), (TARGET_GROUND, 'a tile'))
             if flags & bit]
    return 'aims at ' + ' or '.join(kinds)


def wire_press(e):
    """True when `order use` can press this button (docs/buttons.md, `order use`)."""
    code = e['code']
    if code == SPELL:
        return e.get('craft', True)
    return code in QUEUE_CODES or code in BUY_CODES or code in SELL_CODES or code in CITY_GATHER or code in PRESS


def line(e):
    """One line for a named entry."""
    name, code = e['name'], e['code']
    if code in VERB_OF and code not in BUILD_CODES:
        return '%s: use order %s' % (name, VERB_OF[code])
    if code in PRESS:
        if e.get('disabled'):
            return '%s: no, dimmed in the panel' % name
        need = PRESS_NEEDS.get(PRESS[code])
        return '%s: yes%s' % (name, ' (give %s; or order %s)' % (need, PRESS[code]) if need else '')
    ok, why = availability(e)
    tail = ''
    if code == SPELL and e.get('craft', True):
        target = target_words(e.get('target', 0))
        if ok:
            return '%s: yes, %s' % (name, target)
        return '%s: no, %s; %s' % (name, why, target)
    if not wire_press(e) and code not in BUILD_CODES:
        tail = 'not by wire yet'
        if ok is False:
            return '%s: no, %s; %s' % (name, why, tail)
        return '%s: %s' % (name, tail)
    if code in QUEUE_CODES and e.get('check'):
        cost = cost_text(cost_dict(e['check'].get('cost')))
        if ok:
            return '%s: yes, %s' % (name, cost)
        return '%s: no, %s%s' % (name, why, ' (%s)' % cost if why == WHY['pay'] else '')
    if code in SELL_CODES and ok:
        res = RES_NAMES[e['type']] if 0 <= e.get('type', -1) < len(RES_NAMES) else 'resource'
        return '%s: yes, 100 %s for %s wealth' % (name, res, e.get('price', '?'))
    if code in BUY_CODES and ok:
        res = RES_NAMES[e['type']] if 0 <= e.get('type', -1) < len(RES_NAMES) else 'resource'
        return '%s: yes, 100 %s for %s wealth' % (name, res, e.get('price', '?'))
    if e.get('page'):
        return '%s: see options ID --page %s' % (name, e['page'])
    if code in BUILD_CODES:
        return '%s: %s' % (name, 'no, not available to you now' if e.get('disabled') else
                           'yes (order build --type "%s")' % name.split(' ', 1)[-1])
    if ok is False:
        return '%s: no, %s' % (name, why)
    return '%s: yes' % name


def endless_line(on):
    """The endless queue's state line and the order that switches it."""
    if on:
        return 'endless queue: on (order use ID endless --off stops it)'
    return 'endless queue: off (order use ID endless --on starts it)'


def endless_extra_line(bid, queued, on):
    """The units bought into a queue before its endless queue turns on, or still there when it turns off: they stay
    and are trained after the endless queue stops (or can no longer be paid), so a stop to growth comes that many
    units late. queued counts the one in production too (BuildData +0x82).
    None when nothing waits behind it."""
    extra = (queued or 0) - 1
    if extra <= 0:
        return None
    many = '%d more units wait' % extra if extra > 1 else '1 more unit waits'
    cancel = ('cancel them for a refund: order unqueue --ids %d --slot 1, once for each' % bid if extra > 1
              else 'cancel it for a refund: order unqueue --ids %d --slot 1' % bid)
    if on:
        return ('#%d: %s behind the one in production; bought units stay queued while the endless queue runs and are '
                'trained after it stops or can no longer be paid, so turning it off later still trains them. To grow '
                'only by the endless queue, %s.' % (bid, many, cancel))
    return ('#%d: %s behind the one in production; turning the endless queue off still trains them. To stop now, %s.'
            % (bid, many, cancel))


PAGES = {None: (0, 0), '': (0, 0), 'main': (0, 0), 'build': (1, 0), 'military': (1, 1), 'wonders': (1, 2),
         'wonder': (1, 2)}


def page_mode(page):
    """`options --page` -> (Options::mode, mode_data): main panel, or a Citizen's build menu page."""
    key = None if page is None else str(page).strip().lower()
    if key not in PAGES:
        raise ValueError('options: --page is main, build, military or wonders')
    return PAGES[key]

