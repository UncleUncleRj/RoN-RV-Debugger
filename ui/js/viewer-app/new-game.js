// Start new game: Who plays (Agent | You) heads a menu of four: two open a setup window, Random Quick Match and
// Start the Game (Main Menu) start at once. Who plays is one choice, remembered (prefs whoPlays), shown in the
// menu, in both setup windows and in Settings, and every start sends it.
import {prefs} from '../api.js';
import {el, S} from '../viewer-core/state.js';
import {armed, disarm, posting, setPosting} from '../viewer-core/match-buttons.js';
import {battle, openBattle, openCtw} from '../viewer-core/setup-windows.js';
import {engineJson, host} from './host.js';
import {holdWait, renderButtons, say, setWaitHold} from './toolbar.js';
import {grantFront} from './you-play.js';
import {renderBattle} from './battle-window.js';
import {renderCtw} from './ctw-window.js';

const startItems = () => [...el.newMenu.querySelectorAll('[role=menuitem]')];
const whoItems = () => [...el.newMenu.querySelectorAll('[role=menuitemradio]')];
// the arrows walk the checked Who plays choice, then the starts; Left and Right switch Who plays
const menuItems = () => [whoItems().find((b) => b.dataset.who === S.who), ...startItems()];
export function setWho(v, save = true) {
  S.who = v === 'you' ? 'you' : 'agent';
  if (save) prefs.set('whoPlays', S.who);
  el.newMenu.dataset.who = S.who;
  for (const b of whoItems()) b.setAttribute('aria-checked', b.dataset.who === S.who ? 'true' : 'false');
  for (const i of document.querySelectorAll('input[name="battleWho"], input[name="ctwWho"]')) i.checked = i.value === S.who;
  if (el.battleDlg.open && battle.cat && battle.setup) renderBattle();
  if (el.ctwDlg.open) renderCtw();
}
export const recordingDefault = () => prefs.get('recordingDefault', true) !== false;
// Settings' Start with Steam, sent by every start (Restart keeps the start's); the online start always has Steam
export const steamOn = () => prefs.get('startWithSteam', true) !== false;
// Settings' Show errors in the game: the problems' lines in the game's message log (every start sends it)
export const gameLinesOn = () => prefs.get('gameLines', true) !== false;
export function setNewMenu(open) {
  if (!open) {
    if (el.newMenu.hidden) return;
    el.newMenu.hidden = true;
    el.newBtn.setAttribute('aria-expanded', 'false');
    return;
  }
  for (const o of Object.keys(armed)) disarm(o);
  setWho(S.who, false);
  el.newMenu.hidden = false;
  el.newBtn.setAttribute('aria-expanded', 'true');
  for (const b of [...whoItems(), ...startItems()]) b.tabIndex = -1;
  const first = startItems()[0];
  first.tabIndex = 0;
  first.focus();
}

// Random Quick Match and Start the Game (Main Menu): no window, the engine starts at once
// Quick: the engine rolls the match (Hybrid, Matrix Vision on, for the agent). Main Menu: the game opens at its main menu;
// for the agent, Play stays on LMH until a battle starts. With You either opens in the game's own window,
// Recording as Settings has it.
const NOW = {
  quick: {path: 'api/quick', name: 'Random Quick Match', going: 'Starting a Random Quick Match…',
    agent: 'Starting a Random Quick Match; the agent has been told.',
    you: 'Starting a Random Quick Match in the game’s own window; the debugger records it.'},
  menu: {path: 'api/menu', name: 'The game', going: 'Starting the game at its main menu…',
    agent: 'Starting the game at its main menu; the agent has been told. Play-by-LMH until a battle starts.',
    you: 'Starting the game at its main menu, in its own window. It is yours from there.'},
};
async function startNow(kind) {
  if (posting) return;
  const spec = NOW[kind], player = S.who;
  setPosting(kind);
  holdWait(kind);
  renderButtons();
  say(spec.going, 'busy');
  let ok = false;
  try {
    // every start is recorded as Settings has it, whoever plays (the agent's games too)
    const body = {player, steam: steamOn(), recording: recordingDefault(), game_lines: gameLinesOn()};
    if (player === 'you') await grantFront();
    const d = await engineJson(spec.path, body, 15000);
    if (d.error) say(spec.name + ' not started: ' + d.error, 'err');
    else {
      ok = true;
      say(spec[player], 'busy');
      if (host.onGameStarting) host.onGameStarting(kind, player);
    }
  } catch (e) {
    say(spec.name + ' not started: the engine did not answer (' + (e && e.message || e) + ')', 'err');
  } finally {
    setPosting(null);
    if (!ok) setWaitHold(null);
    renderButtons();
  }
}

export function initNewGame() {
  el.newMenu.addEventListener('keydown', (e) => {
    const items = menuItems();
    const i = items.indexOf(document.activeElement);
    let j = null;
    if (e.key === 'ArrowDown') j = (i + 1) % items.length;
    else if (e.key === 'ArrowUp') j = (i - 1 + items.length) % items.length;
    else if (e.key === 'Home') j = 0;
    else if (e.key === 'End') j = items.length - 1;
    else if ((e.key === 'ArrowLeft' || e.key === 'ArrowRight') && i === 0) {
      setWho(e.key === 'ArrowLeft' ? 'agent' : 'you');
      j = 0;
    }
    else if (e.key === 'Escape') { e.preventDefault(); setNewMenu(false); el.newBtn.focus(); return; }
    else if (e.key === 'Tab') { setNewMenu(false); return; }
    e.stopPropagation();          // M, F, T and Space inside the menu are not the page's shortcuts
    if (j === null) return;
    e.preventDefault();
    const now = menuItems();
    for (const b of [...whoItems(), ...startItems()]) b.tabIndex = -1;
    now[j].tabIndex = 0;
    now[j].focus();
  });
  for (const b of whoItems()) {
    b.addEventListener('click', (e) => {
      e.stopPropagation();        // the menu stays open: Who plays is chosen before a start
      setWho(b.dataset.who);
      for (const x of [...whoItems(), ...startItems()]) x.tabIndex = -1;
      b.tabIndex = 0;
      b.focus();
    });
  }
  for (const b of startItems()) {
    b.addEventListener('click', () => {
      setNewMenu(false);
      if (b.dataset.new === 'battle') openBattle();
      else if (b.dataset.new === 'quick') startNow('quick');
      else if (b.dataset.new === 'menu') startNow('menu');
      else openCtw();
    });
  }
}
