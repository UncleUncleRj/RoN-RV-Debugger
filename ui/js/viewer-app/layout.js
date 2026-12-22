// The window's layout. The picture's box takes the game column's height once the players have their room
// (layoutPage sets --pic-h), and the 16:9 picture sits in it with the well around it where the box is not 16:9; the
// panel under the column and the agent's side keep their own shares (agent.js). In theater
// mode the picture spans the window, capped at the height left under Talk to Agent's bar (--theater-h). Theater
// mode and the Players bar's open state are kept in the prefs.
import {prefs} from '../api.js';
import {el, S} from '../viewer-core/state.js';
import {NARROW, PANE_AR, layoutStage, queueLayout} from '../viewer-core/picture.js';
import {isFullscreen} from '../viewer-core/fullscreen.js';
import {host} from './host.js';

const PIC_MIN = 220;          // the picture keeps at least this height when the width allows
// the well: the picture's colours, sampled small, light the bars beside it (css/picture.css blurs them); its canvas
// context is taken at init
let ambientCtx = null;
export function rosterNeed() {
  // the player bar's own height (its tiles scroll sideways, so this cannot feed back into the width)
  const head = el.roster.querySelector('summary');
  return (head ? head.offsetHeight : 0) + (el.roster.open ? el.tiles.offsetHeight : 0) + 1;
}
export function layoutPage() {
  const L = el.layout;
  if (NARROW.matches || isFullscreen()) {
    el.game.style.removeProperty('--pic-h');
    L.style.removeProperty('--theater-h');
  } else if (theaterOn) {
    const room = L.clientHeight - el.talk.offsetHeight;     // Talk to Agent's bar sits above the picture
    L.style.setProperty('--theater-h', Math.floor(Math.max(0, Math.min(L.clientWidth / PANE_AR, room))) + 'px');
    el.game.style.removeProperty('--pic-h');
  } else if (el.game.clientWidth > 0) {      // (hidden under the maximized panel: keep the last height)
    const w = el.game.clientWidth, hAvail = el.game.clientHeight;
    // (a wide window has the players in the side, agent.js: the picture takes the column's whole height)
    const roster = el.roster.parentElement === el.game ? rosterNeed() : 0;
    const picH = Math.max(hAvail - roster, Math.min(w / PANE_AR, PIC_MIN));
    el.game.style.setProperty('--pic-h', Math.max(0, Math.floor(picH)) + 'px');
    L.style.removeProperty('--theater-h');
  }
  layoutStage();
  if (host.onLayout) host.onLayout();
}

// theater mode, from the prefs at init
export let theaterOn = false;
export function syncTheater() {
  if (theaterOn) el.layout.dataset.theater = '1'; else delete el.layout.dataset.theater;
  el.theater.setAttribute('aria-pressed', theaterOn ? 'true' : 'false');
  const label = theaterOn ? 'Default view' : 'Theater mode';
  el.theater.setAttribute('aria-label', label);
  el.theater.title = label + ' (T)';
  placeFeed();
  layoutPage();
}
export function setTheater(on) {
  if (isFullscreen() && on) return;
  theaterOn = !!on;
  prefs.set('theater', theaterOn);
  syncTheater();
  if (theaterOn) el.layout.scrollTop = 0;
}
export function toggleTheater() {
  if (isFullscreen()) return;
  setTheater(!theaterOn);
}

// The agent's actions on the picture, in theater mode and full screen
// The feed itself moves onto the game picture's top-right corner (so its message states keep updating), and back to
// the side when both end. Resting, it shows the two newest entries and fades the older ones; hovered or focused
// it lies on glass and scrolls through the whole list (css/theater.css). A one-column window keeps theater's page as
// it is, so there it moves only for full screen.
export function placeFeed() {
  const over = isFullscreen() || (theaterOn && !NARROW.matches);
  if (over === (el.feed.parentElement === el.stage)) return;
  if (over) {
    el.stage.append(el.feed);
    el.feed.dataset.overlay = '1';
    el.acts.tabIndex = 0;
    el.acts.setAttribute('aria-label', 'Agent actions, newest first');
  } else {
    el.talk.after(el.feed);
    delete el.feed.dataset.overlay;
    el.acts.removeAttribute('tabindex');
    el.acts.removeAttribute('aria-label');
  }
  el.acts.scrollTop = 0;
}
// back to the newest entries once the pointer and the keyboard leave it
const feedRest = () => { if (el.feed.dataset.overlay && !el.feed.matches(':focus-within')) el.acts.scrollTop = 0; };

export function initLayout() {
  ambientCtx = el.ambient.getContext('2d', {alpha: false});
  setInterval(() => {
    const on = S.bars && S.hasFrame && !document.hidden && !el.stage.classList.contains('blank');
    if (on) {
      try { ambientCtx.drawImage(el.pic, 0, 0, el.ambient.width, el.ambient.height); } catch { return; }
    }
    if (on) el.screen.dataset.ambient = '1'; else delete el.screen.dataset.ambient;
  }, 500);
  new ResizeObserver(layoutStage).observe(el.screen);
  new ResizeObserver(queueLayout).observe(el.layout);
  new ResizeObserver(queueLayout).observe(el.game);
  new ResizeObserver(queueLayout).observe(el.tiles);
  new ResizeObserver(queueLayout).observe(el.talk);
  NARROW.addEventListener('change', () => { placeFeed(); queueLayout(); });
  theaterOn = !!prefs.get('theater', false);
  el.theater.addEventListener('click', toggleTheater);
  el.feed.addEventListener('pointerleave', feedRest);
  el.feed.addEventListener('focusout', () => requestAnimationFrame(() => {
    if (!el.feed.matches(':hover')) feedRest();
  }));
  if (prefs.get('players', true) === false) el.roster.open = false;
  el.roster.addEventListener('toggle', () => { prefs.set('players', el.roster.open); queueLayout(); });
}
