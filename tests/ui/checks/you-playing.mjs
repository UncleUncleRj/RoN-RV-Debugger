// The behaviour checks of scenario you-playing (?scenario=you-playing of the fake backend), run once at 1600 px.
// Each check is [name, async (p, out) => ...]: p is the page (lib/edge.mjs Page), out the folder for pictures.
import {join} from 'node:path';
import {setTimeout as sleep} from 'node:timers/promises';
import {expect} from '../lib/probes.mjs';

export default [
    ['you card shows: the counts, the last trigger, no picture stream, the agent switches at rest', async (p, out) => {
      expect((await p.text('#youTitle')) === 'You are playing in the game window', 'the card title');
      expect((await p.text('#youRecText')) === 'Recording', 'Recording on');
      expect((await p.text('#youLines')) === '214' && (await p.text('#youWarnings')) === '3' &&
        (await p.text('#youShots')) === '2', 'the three counts');
      expect((await p.text('#youLastText')).includes('Pathing: no route'), 'the last trigger');
      expect((await p.text('#youKeyName')) === 'Ctrl+Shift+F9', 'the mark key named');
      expect((await p.text('#youRun')).includes('2026-12-07-004'), 'the run folder');
      const r = await p.eval("fetch('/__fake/calls').then((r) => r.json())");
      expect(r.streams === 0, 'no picture stream opened (' + r.streams + ')');
      expect(!(await p.eval("document.querySelector('#pic').getAttribute('src')")), 'no picture source');
      expect(await p.eval("[...document.querySelectorAll('#playmode .seg-btn')].every((x) => x.disabled) && " +
        "document.querySelector('#smSwitch').disabled"), 'Play and Matrix Vision rest');
      expect((await p.eval("document.querySelector('#sightmode').title")).includes('playing this game yourself'),
        'the switches say why');
      expect((await p.text('#tiles .tile[data-you] .tile-who')).includes('You'), 'your seat says You');
      expect((await p.text('#state')) === 'You are playing', 'the status line');
    }],
    ['markkey on while you game runs', async (p) => {
      const c = await p.waitCall((x) => x.path === '/host/markkey' && x.body && x.body.on === true, 'POST /host/markkey on');
      expect(c.body.key === 'Ctrl+Shift+F9' && c.body.severeKey === 'Ctrl+Shift+F10' && c.body.sound === true,
        'the default chords with their sound (got ' + JSON.stringify(c.body) + ')');
      expect((await p.text('#youSevereKeyName')) === 'Ctrl+Shift+F10', 'the card names the severe mark key');
      // a stored mark key on Ctrl+Shift+F10 (the severe key's default) keeps it; the severe key's default moves to
      // Ctrl+Shift+F11
      const got = await p.eval("import('/js/settings.js').then((m) => [m.severeKeyFor('Ctrl+Shift+F10', ''), " +
        "m.severeKeyFor('Ctrl+Shift+F9', ''), m.severeKeyFor('Ctrl+Shift+F10', 'Ctrl+Alt+F7')].join('|'))");
      expect(got === 'Ctrl+Shift+F11|Ctrl+Shift+F10|Ctrl+Alt+F7', 'the severe default beside an old mark key (got ' +
        got + ')');
    }],
    ['Severe mark on the You card, not in the debug status', async (p) => {
      await p.click('#dbgBtn');
      await p.waitFor("!document.querySelector('#dbgPop').hidden", 'the debug card');
      expect(await p.visibility('#dbgMark') === 'hidden', 'the debug card has no Severe mark in your game');
      await p.key('Escape');
      await p.click('#youSevere');
      await p.waitCall((c) => c.path === '/api/mark' && c.body && c.body.severe === true, 'POST /api/mark severe');
      await p.waitFor("document.querySelector('#dbgSevere').textContent === '1'", 'the severe mark counted');
      await p.waitFor("document.querySelector('#youLastText').textContent.includes('severe mark')", 'the card\'s last');
      expect((await p.text('#shotmsg')).startsWith('Severe mark saved in incidents'), 'the status line');
    }],
    ['Mark now and Bring game to front', async (p, out) => {
      await p.click('#youMark');
      await p.waitCall((c) => c.path === '/api/mark', 'POST /api/mark');
      await p.waitFor("document.querySelector('#youShots').textContent === '3'", 'the shot counted');
      await p.waitFor("document.querySelector('#youLastText').textContent.includes('marked by you')", 'the mark is last');
      expect((await p.text('#shotmsg')).startsWith('Marked'), 'the message says marked');
      const before = (await p.calls()).length;
      await p.click('#youFront');
      await p.waitCall((c) => c.path === '/api/front', 'POST /api/front');
      const calls = (await p.calls()).slice(before);
      const fg = calls.findIndex((c) => c.path === '/host/foreground'), fr = calls.findIndex((c) => c.path === '/api/front');
      expect(fg >= 0 && fg < fr, 'foreground rights before the front request');
      await p.shot(join(out, 'you-playing-1600-card.png'));
      await p.size(1280, 720);
      await sleep(500);
      await p.shot(join(out, 'you-playing-1280x720-card.png'));
      const fits = await p.eval(`(() => { const c = document.querySelector('#youCard .yc-inner').getBoundingClientRect(),
        pic = document.querySelector('#picture').getBoundingClientRect();
        return c.width <= pic.width + 1 && c.left >= pic.left - 1; })()`);
      expect(fits, 'the card fits the picture at 1280 x 720');
      await p.size(1600, 900);
      await sleep(300);
    }],
    ['a new mark key in Settings takes the old one off and registers the new one', async (p, out) => {
      await p.click('#settingsBtn');
      await p.waitFor("document.querySelector('#settingsDlg').open", 'the settings window');
      await p.eval("document.querySelector('#setMarkKey').focus(), true");
      expect((await p.eval("document.querySelector('#setMarkKey').value")).startsWith('Press'), 'the box listens');
      await p.chord('F12', 0);
      expect((await p.text('#setMarkHint')).includes('Steam'), 'F12 alone is refused');
      await p.chord('F8', 2 | 8);
      expect((await p.eval("document.querySelector('#setMarkKey').value")) === 'Ctrl+Shift+F8', 'the chord captured (got ' +
        await p.eval("document.querySelector('#setMarkKey').value") + ')');
      await p.shot(join(out, 'you-playing-1600-settings.png'));
      const before = (await p.calls()).length;
      await p.click('#settingsSave');
      await p.waitFor("!document.querySelector('#settingsDlg').open", 'the settings window closed');
      await p.waitCall((c) => c.path === '/host/markkey' && c.body && c.body.on === true && c.body.key === 'Ctrl+Shift+F8',
        'the new key registered');
      const calls = (await p.calls()).slice(before).filter((c) => c.path === '/host/markkey');
      expect(calls[0].body.on === false, 'the old key goes off first');
      await p.waitCall((c) => c.method === 'PUT' && c.path === '/host/prefs' && c.body && c.body.markKey === 'Ctrl+Shift+F8',
        'PUT /host/prefs markKey');
      await p.waitFor("document.querySelector('#youKeyName').textContent === 'Ctrl+Shift+F8'", 'the card names the new key');
    }],
    ['the severe mark key in Settings: not the mark key, stored and registered', async (p) => {
      await p.click('#settingsBtn');
      await p.waitFor("document.querySelector('#settingsDlg').open", 'the settings window');
      expect((await p.eval("document.querySelector('#setSevereKey').value")) === 'Ctrl+Shift+F10', 'the default severe key');
      expect((await p.eval("document.querySelector('#setSevereKey').closest('fieldset').querySelector('legend').textContent"))
        === 'Debug sessions', 'in the Debug sessions group');
      expect((await p.eval("['setSteam', 'setGameLines', 'setMarkKey'].every((id) => " +
        "document.getElementById(id).closest('fieldset') === document.querySelector('#setSevereKey').closest('fieldset'))")),
        'with Start with Steam, Show errors in the game and the mark key');
      await p.eval("document.querySelector('#setSevereKey').focus(), true");
      await p.chord('F8', 2 | 8);                         // the mark key now
      expect((await p.text('#setSevereHint')).includes('mark key already'), 'the mark key is refused');
      await p.chord('F11', 2 | 8);
      expect((await p.eval("document.querySelector('#setSevereKey').value")) === 'Ctrl+Shift+F11', 'the chord captured');
      await p.click('#settingsSave');
      await p.waitFor("!document.querySelector('#settingsDlg').open", 'the settings window closed');
      await p.waitCall((c) => c.method === 'PUT' && c.path === '/host/prefs' && c.body && c.body.severeKey === 'Ctrl+Shift+F11',
        'PUT /host/prefs severeKey');
      await p.waitCall((c) => c.path === '/host/markkey' && c.body && c.body.on === true && c.body.severeKey === 'Ctrl+Shift+F11'
        && c.body.key === 'Ctrl+Shift+F8', 'both keys registered');
      await p.waitFor("document.querySelector('#youSevereKeyName').textContent === 'Ctrl+Shift+F11'", 'the card names it');
    }],
    ['you card hides after End: the end, Review fills the Talk box, the run folder, the mark key off', async (p, out) => {
      await p.click('#youEnd');
      expect((await p.text('#youEnd')).includes('Click again'), 'the first click arms End game');
      await p.click('#youEnd');
      await p.waitCall((c) => c.path === '/api/end', 'POST /api/end');
      await p.waitFor("document.querySelector('#youCard').dataset.state === 'ended'", 'the card shows the end', 8000);
      expect((await p.text('#youSub')).includes('End pressed'), 'how it ended');
      expect((await p.text('#youRecText')) === 'Recorded', 'Recorded');
      expect(await p.visibility('#youEndActs') === 'visible' && await p.visibility('#youPlayActs') === 'hidden',
        'the end buttons');
      await p.waitCall((c) => c.path === '/host/markkey' && c.body && c.body.on === false, 'POST /host/markkey off');
      await p.shot(join(out, 'you-playing-1600-ended.png'));
      const before = (await p.calls()).length;
      await p.click('#youReview');
      expect((await p.eval("document.querySelector('#talkText').value")) === 'Review my last match', 'the Talk box filled');
      expect(await p.eval("document.activeElement && document.activeElement.id === 'talkText'"), 'the Talk box focused');
      await sleep(400);
      expect(!(await p.calls()).slice(before).some((c) => c.path === '/api/say'), 'not sent');
      await p.click('#youOpen');
      const op = await p.waitCall((c) => c.path === '/host/open' && c.body && c.body.what === 'run', 'POST /host/open run');
      expect(op.body.path.endsWith('2026-12-07-004'), 'the run folder path');
      await p.click('#youClose');
      await p.waitFor("document.querySelector('#youCard').hidden", 'the card hides');
      await p.waitFor("document.querySelector('#phTitle').textContent.includes('No game running')", 'the viewer back');
    }],
];
