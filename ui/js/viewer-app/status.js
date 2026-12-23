// What the window shows about the engine and the game: the placeholder over the picture (nothing under the You
// card), the status line and its facts, the link state, and each status event, which drives the streams, the
// players, the You card, the mark keys and the after-battle report.
import {el, S, FPS, LAG_FRAMES, STALE_MS} from '../viewer-core/state.js';
import {clip, gameTime, isNum, num} from '../viewer-core/format.js';
import {fact, isStale, setExe, setState} from '../viewer-core/status-line.js';
import {setCaptureSize, startStream, stopStream} from '../viewer-core/picture.js';
import {audioBlocked, renderSoundBtn, stopAudioStream, syncAudioStream} from '../viewer-core/sound.js';
import {placePointer} from '../viewer-core/overlay.js';
import {renderRoster} from '../viewer-core/players.js';
import {renderTransport, speedNames} from '../viewer-core/transport.js';
import {renderStanding} from '../viewer-core/standing-orders.js';
import {battle} from '../viewer-core/setup-windows.js';
import {host} from './host.js';
import {renderKind, renderMods} from './game-kind.js';
import {renderDebug} from './debug-status.js';
import {renderRevived} from './revived-switch.js';
import {renderButtons, shotBusy} from './toolbar.js';
import {renderPlayMode} from './switches.js';
import {renderYou, syncMarkKey} from './you-play.js';
import {afterOnStatus} from './after-battle.js';
import {battleCatalog} from './battle-window.js';

// firstStatus resolves with the first status, or once the engine is known not to run (setEngine)
export let gotFirstStatus;
export const firstStatus = new Promise((ok) => { gotFirstStatus = ok; });

export function renderPicState() {
  let title = '', sub = '';
  const g = S.game;
  if (S.youShown) {
    // the You card holds the picture's place: no placeholder, no picture under it
    el.placeholder.hidden = true;
    el.stage.classList.add('blank');
    el.stage.classList.remove('stale');
    return;
  }
  if (S.engine === 'starting') {
    title = 'Starting the engine';
    sub = 'It loads the game’s symbols first. This takes a few seconds.';
  } else if (S.engine === 'failed') {
    title = 'The engine stopped';
    sub = (S.engineError ? S.engineError + '. ' : '') + 'Restart it with the button above.';
  } else if (S.engine !== 'running') {
    title = 'The engine is not running';
    sub = 'It starts once the setup is done.';
  } else if (!S.connected && !S.status) {
    title = 'Connecting to the engine';
    sub = 'Retrying every 2 s.';
  } else if (S.status && !g) {
    title = 'No game running';
    sub = 'Start one with Start new game, or ask the agent to start one.';
  } else if (!S.hasFrame) {
    title = 'Waiting for the first frame';
    const c = S.status && S.status.capture;
    if (g && g.captureDll && /^failed/.test(g.captureDll)) sub = 'The capture DLL ' + g.captureDll + '.';
    else if (c && c.error) sub = 'Capture error: ' + c.error;
    else if (g && g.mode === 'headless-nodraw') sub = 'This run doesn’t draw, so there is no picture to show.';
    else if (c && !c.ready) sub = 'Capture is starting. The game draws its first frame once it is past loading.';
    else if (!S.streamOn) sub = 'The picture stream stopped. Reconnecting in 2 s.';
    else sub = 'The game draws its first frame once it is past loading.';
  }
  el.placeholder.hidden = !title;
  el.phTitle.textContent = title;
  el.phSub.textContent = sub;
  el.stage.classList.toggle('blank', !!title);
  el.stage.classList.toggle('stale', !title && isStale());
}

export function renderStatus() {
  const st = S.status, g = S.game;
  const c = st && st.capture;
  if (!g) {
    el.clock.textContent = '--:--';
    el.frameno.textContent = S.engine !== 'running' ? 'no engine' : st ? 'no game' : 'waiting for the engine';
    if (S.engine === 'failed') setState('Engine stopped', 'down');
    else if (S.engine === 'starting') setState('Starting the engine', 'idle');
    else if (S.engine !== 'running') setState('No engine', 'idle');
    else setState(st ? 'No game' : 'Connecting', 'idle');
    setExe(null);
  } else {
    el.clock.textContent = gameTime(g.frame);
    el.frameno.textContent = isNum(g.frame) ? 'frame ' + num(g.frame) : 'frame –';
    const you = st && st.player === 'you';
    if (g.paused) setState(you ? 'You paused' : 'Paused', 'paused');
    else if (g.playing) setState((you ? 'You are playing' : 'Playing') + (g.mp ? ', multiplayer' : ''), 'playing');
    else if (st && st.play_locked) setState('In the menus: Play-by-LMH until a battle starts', 'menu');
    else setState(you ? 'You are in the menus' : 'In the menus', 'menu');
    setExe(g.exe_variant);
  }
  renderKind(g ? st.kind : null);
  renderMods(g ? st.mods : null);
  renderRevived();
  renderDebug(st && st.debug);
  const f = [];
  let frozen = '';
  if (g) {
    const mode = g.mode === 'headless' ? 'Headless' : g.mode === 'headless-nodraw' ? 'Headless, no drawing'
      : g.mode === 'visible' ? 'Visible window' : (g.mode || '–');
    f.push(fact('Mode', mode + (g.activation ? ', activation by ' + g.activation : ''),
      g.headlessError ? 'err' : null, g.headlessError ? 'Headless error: ' + g.headlessError : null));
    if (g.headlessError) f.push(fact('Headless error', clip(g.headlessError, 80), 'err'));
    if (g.modal) f.push(fact('Window', 'A modal window is open', 'warn'));
    if (g.playing && !g.mp && !(st && st.online) && isNum(g.speed)) {
      f.push(fact('Speed', speedNames[g.speed] || 'Speed ' + g.speed));
    }
  }
  if (c) {
    f.push(fact('Picture', isNum(c.width) ? c.width + ' × ' + c.height : '–'));
    let cap, kind = null;
    if (c.error) { cap = clip(c.error, 60); kind = 'err'; }
    else if (c.ready) cap = 'live' + (isNum(c.encode_ms) ? ', ' + c.encode_ms + ' ms encode' : '');
    else if (c.wanted) cap = 'starting';
    else cap = 'idle';
    f.push(fact('Capture', cap, kind, c.error ? c.error : (isNum(c.seq) ? 'frame ' + num(c.seq) + ' captured' : null)));
    if (isNum(c.lag) && c.lag > LAG_FRAMES && S.streamOn && S.hasFrame && !c.error) {
      frozen = 'Picture frozen, ' + Math.round(c.lag / FPS) + ' s behind the game';
      f.push(fact('Picture', 'frozen, ' + Math.round(c.lag / FPS) + ' s behind the game', 'warn',
        'The newest picture is from frame ' + num(c.game_frame) + '; the game is at frame ' + num(g && g.frame)));
    }
  } else if (g) {
    const failed = g.captureDll && /^failed/.test(g.captureDll);
    f.push(fact('Capture', failed ? 'DLL ' + clip(g.captureDll, 60) : (g.captureDll || 'off'), failed ? 'err' : null));
  }
  if (g) {
    const a = st && st.audio;
    if (a && a.error) {
      f.push(fact('Sound', clip(a.error, 60), 'err', a.error));
    } else if (a && a.state === 'hooked') {
      const khz = a.sample_rate ? (a.sample_rate / 1000).toFixed(a.sample_rate % 1000 ? 1 : 0) + ' kHz' : 'ready';
      const sText = S.muted ? khz + ', muted' : audioBlocked() ? khz + ', click to hear'
        : S.audioOn ? khz + ', live' : khz;
      f.push(fact('Sound', sText, audioBlocked() ? 'warn' : null,
        num(a.callbacks) + ' callbacks, ' + num(a.active_cbs) + ' with sound'));
    } else if (g.mode === 'headless-nodraw' || (a && a.state === 'off')) {
      f.push(fact('Sound', 'off'));
    }
    if (g.drawn > 0) {     // left out before the first battle: the menus draw no scene
      f.push(fact('Battle frames', num(g.drawn) + ' drawn, ' + num(g.shownScenes) + ' shown', null,
        'All frames, menus included: ' + num(g.presented) + ' shown, ' + num(g.flips) + ' flips'));
    }
    const cleared = g.activeCleared || 0;
    f.push(fact('Activation cleared', cleared === 1 ? 'once' : num(cleared) + ' times', cleared > 0 ? 'warn' : null,
      'How often the game cleared its activation flag and the engine set it again'));
  }
  if (st && isNum(st.streams)) f.push(fact('Viewers', num(st.streams)));
  el.facts.replaceChildren(...f);
  el.frozen.hidden = !frozen;
  if (frozen) el.frozen.textContent = frozen;
  el.shot.disabled = !g || shotBusy;
  renderSoundBtn();
  renderButtons();
  renderTransport();
  renderPlayMode();
  renderStanding();
  renderLink();
}
export function renderLink() {
  let text, kind;
  if (S.engine !== 'running') { text = S.engine === 'starting' ? 'Engine starting' : 'Engine not running'; kind = 'connecting'; }
  else if (!S.lastStatus) { text = S.connected ? 'Connected' : 'Connecting'; kind = 'connecting'; }
  else {
    const age = (Date.now() - S.lastStatus) / 1000;
    const link = S.status && S.status.link;
    if (age > STALE_MS / 1000) { text = 'Disconnected, last update ' + Math.round(age) + ' s ago'; kind = 'down'; }
    // the game runs but stopped answering the engine (rpclink.py): End game ends it at once
    else if (link && link.dead) { text = 'Game not answering for ' + Math.round(link.silent_s || 0) + ' s: press End game'; kind = 'down'; }
    else { text = 'Live'; kind = 'live'; }
  }
  if (el.link.textContent !== text) el.link.textContent = text;
  el.link.dataset.kind = kind;
}

let pageVersion = null;       // the page's files as the first status named them (a browser tab: apppage.version)
export function onStatus(st) {
  // the page's files changed under an open browser tab: load them, instead of running the old script
  if (st && st.page) {
    if (!pageVersion) pageVersion = st.page;
    else if (st.page !== pageVersion) { location.reload(); return; }
  }
  S.status = st;
  S.lastStatus = Date.now();
  if (host.onAgentUsage) host.onAgentUsage(st ? st.agent_usage : null);    // the agent pane's model and tokens
  const g = st && st.game ? st.game : null;
  const key = g ? (g.pid || '') + '/' + (g.run || '') : null;
  S.game = g;
  if (st && st.capture) setCaptureSize(st.capture.width, st.capture.height);
  if (g && g.input && isNum(g.input.x) && !S.pointer) placePointer(g.input.x, g.input.y);
  else if (g && g.input && isNum(g.input.x) && !g.input.busy &&
           (Math.abs(g.input.x - S.pointer.x) > 1 || Math.abs(g.input.y - S.pointer.y) > 1)) placePointer(g.input.x, g.input.y);
  // a game the person plays draws in its own window, with its own sound: no picture or sound stream here
  // (each would cost them frame rate for a picture nobody watches)
  const youPlay = !!g && st.player === 'you';
  if (!g || youPlay) {
    el.pointer.hidden = true; S.pointer = null;
    if (S.streamOn || S.hasFrame || S.retryTimer) stopStream();
    if (S.audioOn || S.audioRetry) stopAudioStream();
  } else if (key !== S.runKey) {
    if (!document.hidden) startStream();          // a new game: fresh stream, no stale picture
    syncAudioStream(true);
  } else if (!document.hidden) {
    if (!S.streamOn && !S.retryTimer) startStream();
    else if (S.streamOn && S.hasFrame && st.streams === 0 && Date.now() - S.streamSince > STALE_MS) startStream();
    if (!S.muted && !S.audioOn && !S.audioRetry) syncAudioStream();
  }
  S.runKey = key;
  afterOnStatus(g);
  renderYou();
  syncMarkKey();
  renderStatus();
  renderPicState();
  renderRoster(g && g.playing && Array.isArray(st.players) ? st.players : null, g);
  if (!battle.cat && !battle.loading) {
    battleCatalog().catch(() => { /* the speed names stay English until it loads */ });
  }
  gotFirstStatus();
}
