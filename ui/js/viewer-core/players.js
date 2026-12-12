// The players under the picture: one tile per lobby slot, 8 in all. Each page builds and fills its own tiles
// (buildTile, fillTile); this module places the players in their slots.
import {el} from './state.js';
import {isNum, num, setText} from './format.js';
import {page, buildTile, fillTile} from './page.js';

export const SLOTS = 8;
export const RES = [['food', 'Food'], ['timber', 'Timber'], ['wealth', 'Wealth'], ['knowledge', 'Knowledge'],
  ['metal', 'Metal'], ['oil', 'Oil']];
export const LINES = [['military', 'Military'], ['civic', 'Civic'], ['commerce', 'Commerce'], ['science', 'Science']];
export const MAX_TECH = 7;
export const tiles = [];

// each player in their lobby slot (the setup row); one whose slot is unread takes their player number's seat or the
// first free one
export function renderRoster(players, g) {
  const bySlot = new Array(SLOTS).fill(null);
  const rest = [];
  for (const p of players || []) {
    if (!p) continue;
    if (isNum(p.slot) && p.slot >= 1 && p.slot <= SLOTS && !bySlot[p.slot - 1]) bySlot[p.slot - 1] = p;
    else rest.push(p);
  }
  for (const p of rest) {
    const own = isNum(p.player) && p.player >= 1 && p.player <= SLOTS && !bySlot[p.player - 1] ? p.player - 1 : -1;
    const i = own >= 0 ? own : bySlot.indexOf(null);
    if (i >= 0) bySlot[i] = p;
  }
  page.onRoster(bySlot, players);
  for (let i = 0; i < SLOTS; i++) fillTile(tiles[i], bySlot[i]);
  const n = (players || []).length;
  const shared = (players || []).some((p) => p && p.shared);
  setText(el.rosterCount, !g ? 'no game' : !g.playing ? 'not in a match'
    : (n === 1 ? '1 player' : num(n) + ' players') + (shared ? ', what every player sees' : ''));
}

export function initPlayers() {
  for (let i = 0; i < SLOTS; i++) tiles.push(buildTile(i));
}
