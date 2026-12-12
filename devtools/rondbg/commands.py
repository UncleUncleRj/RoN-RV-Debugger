"""Name each command the person's interface sends, one timeline line per command (docs/you-play.md, "The timeline").

hooks/you-play.js sends every package command of the console seat as {kind: 'cmd', play, len, hex,
group?}: the bytes CommandPackage::process (0x0094A700) consumed, its first byte the code (command_names.py, from
the jump table). Code 0x00 is a group, `[00][count][who]` + count shorts (count 0: the same group as the last one
sent, "repeat"); the hook resolves its ids to type indexes at once (`group`: who, ids, types). A group only sets
the sender's current group, as CommandPackage::process_group sets the package's (+0x0C); every other command acts on
that group.

Decoded layouts (offset: field; dwords unless marked), each read from its CommandPackage::process_* case (the
argument reads and the length it returns) and from CommandManager::issue_* (docs/research/orders.md "Per verb";
spell and disband read for this file: issue_spell 0x00941B80 stores id +1, who +5, type +9, x +0xD, y +0x11;
issue_disband 0x00941AD0 stores `all` +1, length 5; process_spell / process_disband read the same):
  07 move       1:x 5:y 9:a 13:b 17:ord(byte) 18:q(byte) 19:form 20:form_mod 21:e        len 0x16
  04 attack     1:ox 5:whom 9:exclude 13:q                                               len 0x11
  05 siege      1:ox 5:whom 9:q                                                          len 0x0D
  06 swarm      1:ox 5:whom 9:q 13:ord (ord 13 REPAIR: the interface's repair)            len 0x11
  0A patrol     1:x 5:y 9:q(byte)                                                        len 0x0A
  1F guard      1:ox 5:whom 9:q                                                          len 0x0D
  0C halt       -                                                                        len 1
  02 stance     1:stance (-1 next, -2 previous)                                           len 5
  13 gather     1:ox (an object of the group's own player) 5:q                           len 9
  14 garrison   1:ox 5:whom 9:q                                                          len 0x0D
  19 build      1:x1 5:y1 9:x2 13:y2 17:type 21:q                                        len 0x19
  18 queue up   1:type 5:num (train a unit or research a tech: one TypeIndex numbering)  len 9
  17 spell      1:id 5:who 9:type 13:x 17:y (id < 0: a tile target)                      len 0x15
  15 disband    1:all                                                                    len 5
  16 rally      1:x 5:y 9:action 13:add_to_end                                           len 0x11
  1A eject      1:back_to_work 5:who 9:eject_o 13:eject_who                              len 0x11
  30 unqueue    1:who 5:o 9:slot 13:uid(word) (no group)                                 len 0x0F
Coordinates are world units, 192 per tile. `whom`/`who` are leader indexes (player - 1). QueuePos: 0 first,
1 last (queued), 2 new (replace). Any other code, or bytes too short for the layout, prints its code, handler
name, group size and bytes.
"""
import struct

from command_names import NAMES, VERBS

PER_TILE = 192
UNIT_FIRST, UNIT_LAST = 0x32, 0x19D          # TypeIndex ranges (Atlas objects.html#types)
TECH_FIRST = 0x21F
ATTACK_TO, REPAIR = 2, 13                    # OrderIndex
QUEUE_SUFFIX = {0: ' (first)', 1: ' (queued)'}
# the interface sends these by itself every 8 frames (seen live; player speed's bytes flip between two
# patterns even while nothing changes), so they are not commands the person gave: no line. A speed change has its
# own timeline line (the You hooks' 'speed').
SILENT = {0x48, 0x4F}                        # process_camera, process_player_speed

# code -> (struct format after the code byte, field names)
LAYOUTS = {
    0x07: ('<iiiibbbbb', 'x y a b ord q form form_mod e'),
    0x04: ('<iiii', 'ox whom exclude q'),
    0x05: ('<iii', 'ox whom q'),
    0x06: ('<iiii', 'ox whom q ord'),
    0x0A: ('<iib', 'x y q'),
    0x1F: ('<iii', 'ox whom q'),
    0x0C: ('<', ''),
    0x02: ('<i', 'stance'),
    0x13: ('<ii', 'ox q'),
    0x14: ('<iii', 'ox whom q'),
    0x19: ('<iiiiii', 'x1 y1 x2 y2 t q'),
    0x18: ('<ii', 't num'),
    0x17: ('<iiiii', 'id who t x y'),
    0x15: ('<i', 'all'),
    0x16: ('<iiii', 'x y action add_to_end'),
    0x1A: ('<iiii', 'back_to_work who eject_o eject_who'),
    0x30: ('<iiih', 'who o slot uid'),
}


def tile(x, y):
    """A world point as 'tile x,y' (192 world units a tile; a negative coordinate stays as it is)."""
    tx = x // PER_TILE if x >= 0 else x
    ty = y // PER_TILE if y >= 0 else y
    return 'tile %d,%d' % (tx, ty)


def obj(ox, whom):
    """An object by its id and its owner's leader index, as 'object N of player P'."""
    return 'object %d of player %d' % (ox, whom + 1)


def queued(q):
    """The QueuePos as words after a line: ' (first)', ' (queued)', or nothing for a new order."""
    return QUEUE_SUFFIX.get(q, '')


def hex_bytes(raw):
    """Bytes as spaced hex pairs."""
    return ' '.join('%02x' % b for b in raw)


class Group:
    """A sender's current group: object ids and, when the hook resolved them, their type indexes."""
    def __init__(self, ids, types):
        self.ids, self.types = list(ids), list(types)

    def text(self, type_name):
        """The group in words: one unit by name and id, several counted by type, else a count."""
        n = len(self.ids)
        if self.types and len(self.types) == n:
            if n == 1:
                return '%s #%d' % (type_name(self.types[0]), self.ids[0])
            counts = {}
            for t in self.types:
                counts[t] = counts.get(t, 0) + 1
            return ', '.join('%d %s' % (c, type_name(t)) for t, c in counts.items())
        return '%d unit%s' % (n, '' if n == 1 else 's')


class Decoder:
    """Feed it every 'cmd' message in order; it keeps each sender's current group."""

    def __init__(self):
        self.groups = {}             # play -> Group (None: a repeat before any group was seen)

    def feed(self, ev, type_name):
        """One 'cmd' message -> its timeline line, or None (a group, a silent command, no bytes)."""
        raw = _bytes(ev)
        play = ev.get('play')
        if not raw:
            return None
        code = raw[0]
        if code == 0x00:
            self._group(play, raw, ev.get('group'))
            return None
        if code in SILENT:
            return None
        group = self.groups.get(play)
        try:
            line = self._decode(code, raw, group, type_name)
        except (struct.error, KeyError, ValueError, TypeError):
            line = None
        if line is None:
            line = self._undecoded(code, raw, group)
        return line

    # -- groups --------------------------------------------------------------------------------------------------
    def _group(self, play, raw, info):
        count = raw[1] if len(raw) > 1 else 0
        if count == 0:
            self.groups.setdefault(play, None)       # repeat: the last group sent stays current
            return
        if info and info.get('ids'):
            self.groups[play] = Group(info.get('ids') or [], info.get('types') or [])
            return
        ids = [struct.unpack_from('<h', raw, 3 + 2 * i)[0] for i in range(count) if 3 + 2 * i + 2 <= len(raw)]
        self.groups[play] = Group(ids, [])

    # -- commands ------------------------------------------------------------------------------------------------
    def _decode(self, code, raw, group, type_name):
        layout = LAYOUTS.get(code)
        if not layout:
            return None
        fmt, names = layout
        need = 1 + struct.calcsize(fmt)
        if len(raw) < need:
            return None
        f = dict(zip(names.split(), struct.unpack_from(fmt, raw, 1)))
        g = group.text(type_name) if group else '(no group seen)'
        if code == 0x07:
            verb = {1: 'move', ATTACK_TO: 'attack-move'}.get(f['ord'], 'move')
            extra = '' if f['ord'] in (1, ATTACK_TO) else ' (order %d)' % f['ord']
            return '%s %s to %s%s%s' % (verb, g, tile(f['x'], f['y']), queued(f['q']), extra)
        if code == 0x04:
            return 'attack %s %s%s' % (g, obj(f['ox'], f['whom']), queued(f['q']))
        if code == 0x05:
            return 'siege-attack %s %s%s' % (g, obj(f['ox'], f['whom']), queued(f['q']))
        if code == 0x06:
            if f['ord'] == REPAIR:
                return 'repair %s %s%s' % (g, obj(f['ox'], f['whom']), queued(f['q']))
            return 'swarm %s around %s (order %d)%s' % (g, obj(f['ox'], f['whom']), f['ord'], queued(f['q']))
        if code == 0x0A:
            return 'patrol %s to %s%s' % (g, tile(f['x'], f['y']), queued(f['q']))
        if code == 0x1F:
            return 'guard %s %s%s' % (g, obj(f['ox'], f['whom']), queued(f['q']))
        if code == 0x0C:
            return 'stop %s' % g
        if code == 0x02:
            s = {-1: 'next', -2: 'previous'}.get(f['stance'], 'index %d' % f['stance'])
            return 'stance %s %s' % (g, s)
        if code == 0x13:
            return 'gather %s at object %d%s' % (g, f['ox'], queued(f['q']))
        if code == 0x14:
            return 'garrison %s into %s%s' % (g, obj(f['ox'], f['whom']), queued(f['q']))
        if code == 0x19:
            where = tile(f['x1'], f['y1'])
            if (f['x1'], f['y1']) != (f['x2'], f['y2']):
                where = 'from %s to %s' % (where, tile(f['x2'], f['y2']))
            else:
                where = 'at ' + where
            return 'build %s %s %s%s' % (g, type_name(f['t']), where, queued(f['q']))
        if code == 0x18:
            t, num = f['t'], f['num']
            if UNIT_FIRST <= t <= UNIT_LAST:
                return 'train %d %s at %s' % (num, type_name(t), g)
            if t >= TECH_FIRST:
                return 'research %s' % type_name(t)
            return 'queue %d %s at %s' % (num, type_name(t), g)
        if code == 0x17:
            if f['id'] >= 0:
                target = ' on ' + obj(f['id'], f['who'])
            elif f['x'] >= 0 and f['y'] >= 0:
                target = ' at ' + tile(f['x'], f['y'])
            else:
                target = ''
            return 'use %s %s%s' % (type_name(f['t']), g, target)
        if code == 0x15:
            return 'delete %s%s' % (g, ' (all)' if f['all'] else '')
        if code == 0x16:
            return 'rally %s to %s%s' % (g, tile(f['x'], f['y']), ' (added to the end)' if f['add_to_end'] else '')
        if code == 0x1A:
            return 'eject %s%s' % (g, ' (back to work)' if f['back_to_work'] else '')
        if code == 0x30:
            return 'unqueue slot %d at %s' % (f['slot'], obj(f['o'], f['who']))
        return None

    def _undecoded(self, code, raw, group):
        """The line for a command with no layout here: code, handler name, group size, bytes."""
        name = NAMES.get(code, '(no handler)')
        size = 'group of %d' % len(group.ids) if group else 'no group seen'
        return 'command 0x%02X %s (%s) bytes %s' % (code, name, size, hex_bytes(raw))


def _bytes(ev):
    """A 'cmd' message's bytes from its hex text; b'' when it is not hex."""
    text = (ev.get('hex') or '').replace(' ', '')
    try:
        return bytes.fromhex(text)
    except ValueError:
        return b''


__all__ = ['Decoder', 'NAMES', 'VERBS']
