// The standalone page's preferences, kept between visits in localStorage: mute, theater mode, the Players bar open
// or closed, the last battle setup started and the last CtW nation. ?muted=1|0 in the URL overrides the stored mute.
import {S} from './viewer-core/state.js';

export const MUTE_KEY = 'rondbg-muted';
export function initialMuted() {
  const qm = new URLSearchParams(location.search).get('muted');
  if (qm === '1') return true;
  if (qm === '0') return false;
  try { return localStorage.getItem(MUTE_KEY) === '1'; } catch (_) { return false; }
}
export const THEATER_KEY = 'rondbg-theater', ROSTER_KEY = 'rondbg-roster';
export const stored = (k) => { try { return localStorage.getItem(k); } catch (_) { return null; } };
export const store = (k, v) => { try { localStorage.setItem(k, v); } catch (_) { /* private mode */ } };
export const BATTLE_KEY = 'rondbg.battle';
export const NATION_KEY = 'rondbg.ctwNation';

export function saveMuted(v) {
  S.muted = !!v;
  try { localStorage.setItem(MUTE_KEY, S.muted ? '1' : '0'); } catch (_) {}
}
