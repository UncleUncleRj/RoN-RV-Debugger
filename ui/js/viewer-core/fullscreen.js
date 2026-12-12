// Full screen on the picture pane: the browser's Fullscreen API, or, where it is refused, the pane filling the page
// (the fallback, left with F or Esc). The controls on the picture dim while the pointer rests.
import {el} from './state.js';
import {page, layoutPage} from './page.js';

const FS_IDLE_MS = 2400;
export let fsFallback = false;
export function setFsFallback(on) { fsFallback = on; }
let fsIdleTimer = 0;

function nativeFsElement() {
  return document.fullscreenElement || document.webkitFullscreenElement || null;
}
export function isFullscreen() {
  return nativeFsElement() === el.screen || fsFallback;
}
// the controls on the picture (play, speed, theater, full screen) dim when the pointer rests or leaves it
const onControls = () => el.transport.matches(':hover, :focus-within') || el.corner.matches(':hover, :focus-within');
function clearFsIdle() {
  clearTimeout(fsIdleTimer);
  fsIdleTimer = 0;
  delete el.screen.dataset.idle;
}
function armFsIdle() {
  clearFsIdle();
  fsIdleTimer = setTimeout(() => { if (!onControls()) el.screen.dataset.idle = '1'; }, FS_IDLE_MS);
}
export function syncFullscreenUI() {
  const full = isFullscreen();
  if (full) el.screen.dataset.fullscreen = '1';
  else delete el.screen.dataset.fullscreen;
  if (fsFallback) document.body.dataset.fsFallback = '1';
  else delete document.body.dataset.fsFallback;
  el.fs.setAttribute('aria-pressed', full ? 'true' : 'false');
  const label = full ? 'Exit full screen' : 'Full screen';
  const tip = full ? 'Exit full screen (F or Esc)' : 'Full screen (F)';
  if (el.fs.getAttribute('aria-label') !== label) el.fs.setAttribute('aria-label', label);
  if (el.fs.title !== tip) el.fs.title = tip;
  el.theater.hidden = full;
  page.placeFeed();
  armFsIdle();
  layoutPage();
}
let fsPending = false;
export async function toggleFullscreen() {
  if (fsPending) return;
  if (isFullscreen()) {
    const hadFallback = fsFallback;
    fsFallback = false;
    if (nativeFsElement()) {
      const exit = document.exitFullscreen || document.webkitExitFullscreen;
      if (exit) {
        fsPending = true;
        try { await exit.call(document); } catch (_) {} finally { fsPending = false; }
      }
    }
    if (hadFallback || !nativeFsElement()) syncFullscreenUI();
    return;
  }
  const req = el.screen.requestFullscreen || el.screen.webkitRequestFullscreen;
  const canNative = req && document.fullscreenEnabled !== false &&
    (!navigator.userActivation || navigator.userActivation.isActive) && !page.demo.forceFsFallback();
  if (canNative) {
    fsPending = true;
    try {
      await req.call(el.screen, {navigationUI: 'hide'});
      syncFullscreenUI();
      return;
    } catch (_) {
      /* fall back to filling the page when the Fullscreen API is blocked */
    } finally {
      fsPending = false;
    }
  }
  fsFallback = true;
  syncFullscreenUI();
}

export function initFullscreen() {
  fsFallback = page.demo.fullscreen();
  el.fs.addEventListener('click', () => { toggleFullscreen(); });
  document.addEventListener('fullscreenchange', () => {
    if (!nativeFsElement() && fsFallback) fsFallback = false;
    syncFullscreenUI();
  });
  document.addEventListener('webkitfullscreenchange', syncFullscreenUI);
  el.screen.addEventListener('pointermove', armFsIdle);
  el.screen.addEventListener('pointerleave', () => { if (!onControls()) { clearFsIdle(); el.screen.dataset.idle = '1'; } });
  for (const box of [el.transport, el.corner]) {
    box.addEventListener('pointerenter', clearFsIdle);
    box.addEventListener('focusin', clearFsIdle);
    box.addEventListener('focusout', armFsIdle);
  }
}
