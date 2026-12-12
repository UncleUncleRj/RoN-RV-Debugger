// The viewer's shared state and constants. `el` (the page's elements by name) and `S` (the live state: the last
// status, the game, the streams, the counters) start empty; each page's adapter fills them once at boot, and every
// module reads and writes their properties, never the objects themselves. `$(id)` finds an element by id; `h`, the
// helper that makes a new element, is in format.js. These four short names are used hundreds of times.
export const FPS = 15;               // game frames per second of game time
export const MAX_ACTIONS = 200;
export const MAX_LOG = 300;
export const STALE_MS = 3000;
export const LAG_FRAMES = 45;        // a picture 3 s of game time behind the game is called frozen
export const ARM_MS = 4000;          // End game / Restart game wait this long for the second click
export const RETRY_MS = 2000;
export const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');

export const $ = (id) => document.getElementById(id);
export const el = {};
export const S = {};
