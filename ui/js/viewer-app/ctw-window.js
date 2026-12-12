// New Conquer the World campaign, the window's parts: Who plays, Recording (for a campaign the person plays), and
// starting the campaign.
import {prefs} from '../api.js';
import {el, S} from '../viewer-core/state.js';
import {setText} from '../viewer-core/format.js';
import {post} from '../viewer-core/requests.js';
import {closeDialog, ctwNation, dlgMsg} from '../viewer-core/setup-windows.js';
import {host} from './host.js';
import {gameLinesOn, recordingDefault, setWho, steamOn} from './new-game.js';
import {grantFront} from './you-play.js';
import {say} from './toolbar.js';

let ctwBusy = false;
let ctwRecording = true;
export function renderCtw() {
  const you = S.who === 'you';
  el.ctwDlg.dataset.who = S.who;
  for (const i of el.ctwDlg.querySelectorAll('input[name="ctwWho"]')) i.checked = i.value === S.who;
  for (const i of el.ctwDlg.querySelectorAll('input[name="ctwRec"]')) i.checked = (i.value === 'on') === ctwRecording;
  setText(el.ctwSub, you ? 'The game opens at its Conquer the World campaign screen, in its own window, and it ' +
    'is yours from there.' : 'The Entire World, from the first turn. The agent plays the nation you pick.');
  el.ctwNationRow.hidden = you;
  el.ctwYou.hidden = !you;
  setText(el.ctwStart, you ? 'Open the campaign screen' : 'Start campaign');
}
// openCtw's first step: Recording as Settings has it, and the window drawn for Who plays
export function beforeOpenCtw() {
  ctwRecording = recordingDefault();
  renderCtw();
}

export function initCtwWindow() {
  for (const i of el.ctwDlg.querySelectorAll('input[name="ctwWho"]')) {
    i.addEventListener('change', () => { if (i.checked) setWho(i.value); });
  }
  for (const i of el.ctwDlg.querySelectorAll('input[name="ctwRec"]')) {
    i.addEventListener('change', () => { ctwRecording = i.value === 'on'; });
  }
  el.ctwForm.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (ctwBusy) return;
    ctwBusy = true; el.ctwStart.disabled = true;
    dlgMsg(el.ctwMsg, 'Starting…');
    const player = S.who, you = player === 'you';
    try {
      // the agent's campaign: Recording as Settings has it (the window's switch is the person's)
      const body = {nation: ctwNation, player, steam: steamOn(), recording: you ? ctwRecording : recordingDefault(),
                    game_lines: gameLinesOn()};
      if (you) await grantFront();
      const r = await post('api/ctw', {headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(body)}, 15000);
      let d = null;
      try { d = await r.json(); } catch (_) { d = {error: 'the engine answered ' + r.status}; }
      if (d.error) { dlgMsg(el.ctwMsg, 'Not started: ' + d.error, 'err'); return; }
      if (!you) prefs.set('ctwNation', ctwNation);
      closeDialog(el.ctwDlg);
      say(you ? 'Opening the game at the Conquer the World campaign screen, in its own window. Pick your ' +
        'campaign there; the debugger records from the start.'
        : 'Starting a new Conquer the World campaign as ' + (ctwNation === 'Random' ? 'a random nation'
        : 'the ' + ctwNation) + '. It takes about 12 s; the agent has been told.', 'busy');
      if (host.onGameStarting) host.onGameStarting('ctw', player);
    } catch (err) {
      dlgMsg(el.ctwMsg, 'Not started: the engine did not answer (' + (err && err.message || err) + ')', 'err');
    } finally {
      ctwBusy = false; el.ctwStart.disabled = false;
    }
  });
}
