// The page's keys: M mutes, F full screen (Esc leaves the fallback), T theater mode, Space pauses or plays, - and +
// change the game speed. Not while a window is open over the page or the focus is in a text field.
import {el, S} from './state.js';
import {page, toggleTheater} from './page.js';
import {audioBlocked, toggleMute, tryResumeAudio} from './sound.js';
import {fsFallback, setFsFallback, syncFullscreenUI, toggleFullscreen} from './fullscreen.js';
import {control} from './transport.js';

export function initShortcuts() {
  window.addEventListener('keydown', (e) => {
    if (!S.muted && audioBlocked() && e.key !== 'm' && e.key !== 'M') tryResumeAudio();
    if (document.querySelector('dialog[open]')) return;          // the windows over the page keep their keys
    if (!page.shortcutsAllowed()) return;
    if (e.key === 'Escape' && fsFallback) { e.preventDefault(); setFsFallback(false); syncFullscreenUI(); return; }
    if (e.ctrlKey || e.altKey || e.metaKey || e.isComposing) return;
    const tag = e.target && e.target.tagName;
    // in the app the agent terminal's own input is a textarea too, so typing to Claude Code never reaches these shortcuts
    if (tag === 'TEXTAREA' || tag === 'INPUT' || tag === 'SELECT' || (e.target && e.target.isContentEditable)) return;
    if (e.key === 'm' || e.key === 'M') { e.preventDefault(); toggleMute(); }
    else if (e.key === 'f' || e.key === 'F') { e.preventDefault(); toggleFullscreen(); }
    else if (e.key === 't' || e.key === 'T') { e.preventDefault(); toggleTheater(); }
    else if (e.key === ' ' && tag !== 'BUTTON' && tag !== 'SUMMARY') {
      e.preventDefault();
      if (!el.play.disabled) control('toggle');
    } else if (e.key === '-' || e.key === '_') { e.preventDefault(); if (!el.slower.disabled) control('slower'); }
    else if (e.key === '=' || e.key === '+') { e.preventDefault(); if (!el.faster.disabled) control('faster'); }
  });
}
