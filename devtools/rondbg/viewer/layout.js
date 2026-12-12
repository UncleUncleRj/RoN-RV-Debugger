// The standalone page's layout: the picture column is as wide as the height allows and the feeds take the rest of
// the width; in theater mode the picture spans the page, capped at the window's height. Theater mode and the Players
// bar's open state are kept between visits.
import {el} from './viewer-core/state.js';
import {NARROW, PANE_AR, layoutStage, queueLayout} from './viewer-core/picture.js';
import {isFullscreen} from './viewer-core/fullscreen.js';
import {ROSTER_KEY, THEATER_KEY, store, stored} from './storage.js';

const FEED_MIN = 340;         // the feeds column never gets narrower than this
const PIC_MIN = 420;          // nor the picture, on a short window (the column scrolls instead)
function rosterNeed() {
  // the player bar's own height, without the tiles' sideways scroll bar (so it cannot feed back into the width)
  const head = el.roster.querySelector('summary');
  const tiles = el.roster.open ? el.tiles.clientHeight : 0;
  return (head ? head.offsetHeight : 0) + tiles + (el.roster.open ? 14 : 0) + 1;
}
export function layoutPage() {
  const L = el.layout;
  if (NARROW.matches || isFullscreen()) {
    L.style.removeProperty('--pic-w');
    L.style.removeProperty('--theater-h');
  } else if (theaterOn) {
    const w = L.clientWidth, hAvail = L.clientHeight;
    L.style.setProperty('--theater-h', Math.floor(Math.min(w / PANE_AR, hAvail)) + 'px');
    L.style.removeProperty('--pic-w');
  } else {
    const box = L.getBoundingClientRect();
    const byHeight = (box.height - rosterNeed()) * PANE_AR;
    let w = Math.min(box.width - FEED_MIN, byHeight);
    w = Math.max(w, Math.min(box.width - FEED_MIN, PIC_MIN));
    L.style.setProperty('--pic-w', Math.max(0, Math.floor(w)) + 'px');
    L.style.removeProperty('--theater-h');
  }
  layoutStage();
}

// theater mode: stored, or ?theater=1 in the URL (read at init)
let theaterOn = false;
export function syncTheater() {
  if (theaterOn) el.layout.dataset.theater = '1'; else delete el.layout.dataset.theater;
  el.theater.setAttribute('aria-pressed', theaterOn ? 'true' : 'false');
  const label = theaterOn ? 'Default view' : 'Theater mode';
  el.theater.setAttribute('aria-label', label);
  el.theater.title = label + ' (T)';
  layoutPage();
}
export function toggleTheater() {
  if (isFullscreen()) return;
  theaterOn = !theaterOn;
  store(THEATER_KEY, theaterOn ? '1' : '0');
  syncTheater();
  if (theaterOn) el.layout.scrollTop = 0;
}

export function initLayout() {
  new ResizeObserver(layoutStage).observe(el.screen);
  new ResizeObserver(queueLayout).observe(el.layout);
  new ResizeObserver(queueLayout).observe(el.tiles);
  NARROW.addEventListener('change', queueLayout);
  theaterOn = stored(THEATER_KEY) === '1' || new URLSearchParams(location.search).get('theater') === '1';
  el.theater.addEventListener('click', toggleTheater);
  if (stored(ROSTER_KEY) === '0') el.roster.open = false;
  el.roster.addEventListener('toggle', () => { store(ROSTER_KEY, el.roster.open ? '1' : '0'); queueLayout(); });
}
