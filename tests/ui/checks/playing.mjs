// The behaviour checks of scenario playing (?scenario=playing of the fake backend), run once at 1600 px.
// Each check is [name, async (p, out) => ...]: p is the page (lib/edge.mjs Page), out the folder for pictures.
import {join} from 'node:path';
import {setTimeout as sleep} from 'node:timers/promises';
import {expect, said, visible} from '../lib/probes.mjs';

export default [
    ['the facts count battle frames: drawn and shown of one kind, all frames in the tooltip', async (p) => {
      await p.waitFor("document.querySelector('#facts').textContent.includes('Battle frames')", 'the frame fact');
      const [text, title] = await p.eval(`(() => { const f = [...document.querySelectorAll('#facts .fact')]
        .find((e) => e.querySelector('dt').textContent === 'Battle frames');
        return [f.querySelector('dd').textContent, f.title]; })()`);
      expect(text === '11,310 drawn, 11,280 shown', 'the pair (got "' + text + '")');
      expect(title === 'All frames, menus included: 11,290 shown, 11,290 flips', 'the tooltip (got "' + title + '")');
    }],
    ['the debug status: counts, the last severe problem, its folders, Severe mark in the agent\'s game', async (p, out) => {
      await p.waitFor("!document.querySelector('#dbg').hidden", 'the debug status shows');
      const sum = async () => (await p.text('#dbgBtn')).replace(/\s+/g, ' ').trim();
      expect(await sum() === 'Debug session: 12 problems 1 severe', 'the counts (got "' + await sum() + '")');
      expect((await p.eval("document.querySelector('#dbg').dataset.mode")) === 'single', 'single player mode');
      expect(await p.visibility('#dbgMode') === 'hidden', 'no mode chip in single player (the kind of game says it)');
      expect(!!(await p.eval("document.querySelector('#dbgSevereBox').dataset.new")), 'a severe problem not looked at stands out');
      const oneRow = await p.eval(`(() => { const a = document.querySelector('#state').getBoundingClientRect(),
        b = document.querySelector('#dbg').getBoundingClientRect(); return Math.abs(a.top - b.top) < 2; })()`);
      expect(oneRow, 'the debug status keeps the status row to one line at 1600 px');
      await p.click('#dbgBtn');
      await p.waitFor("!document.querySelector('#dbgPop').hidden", 'the debug card opens');
      expect(!(await p.eval("document.querySelector('#dbgSevereBox').dataset.new")), 'looked at: no longer new');
      expect((await p.text('#dbgLastText')) === '11:02 error: Pathing: no route for unit 412', 'the last severe problem');
      // the problems the count counts: the latest five lines, newest last, the rest named by count
      expect(await p.visibility('#dbgRecent') === 'visible', 'the problem lines listed');
      expect(await p.eval("document.querySelectorAll('#dbgList li').length") === 5, 'five lines');
      const lastLine = (await p.text('#dbgList li:last-child .dbg-line')).replace(/\s+/g, ' ').trim();
      expect((await p.text('#dbgList li:last-child .dbg-at')) === '11:30' &&
        lastLine === 'Game warning Safe to Ignore: PROBABLY a warning', 'newest last (got "' + lastLine + '")');
      expect((await p.text('#dbgList li:nth-child(2) .dbg-rep')) === '×3', 'a repeat counted on its line');
      expect((await p.text('#dbgMore')) === '5 earlier problems are in timeline.txt in the session folder.',
        'the rest by count (got "' + await p.text('#dbgMore') + '")');
      expect(await p.visibility('#dbgNone') === 'hidden', 'a severe problem: no "none severe" line');
      await sleep(250);   // past the card's opening fade
      await p.shot(join(out, 'playing-1600-debug-problems.png'));
      expect(await p.visibility('#dbgMark') === 'visible', 'Severe mark in the agent\'s game');
      await sleep(250);   // past the card's opening fade
      await p.shot(join(out, 'playing-1600-debug.png'));
      await p.click('#dbgLastOpen');
      await p.waitCall((c) => c.path === '/host/open' && c.body && c.body.what === 'incident' &&
        /\\incidents\\01-11\.02-error$/.test(c.body.path), 'POST /host/open the incident folder');
      await p.click('#dbgOpen');
      await p.waitCall((c) => c.path === '/host/open' && c.body && c.body.what === 'run' &&
        /\\2026-12-08-\d{3}$/.test(c.body.path), 'POST /host/open the session folder');
      await p.click('#dbgMark');
      await p.waitCall((c) => c.path === '/api/mark' && c.body && c.body.severe === true, 'POST /api/mark severe');
      await p.waitFor("document.querySelector('#dbgSevere').textContent === '2'", 'the severe mark counted');
      await p.waitFor("document.querySelector('#dbgLastText').textContent.includes('severe mark')", 'the mark is last');
      expect((await p.text('#shotmsg')).includes('saved in incidents'), 'the status line names its folder');
      expect(!(await p.eval("!!document.querySelector('.toast')")) && await p.visibility('#agentBanner') === 'hidden',
        'no toast');
      await p.key('Escape');
      await p.waitFor("document.querySelector('#dbgPop').hidden", 'Escape closes the card');
      await p.size(900, 900);
      await sleep(300);
      await p.click('#dbgBtn');
      await p.waitFor("!document.querySelector('#dbgPop').hidden", 'the card at 900 px');
      await sleep(250);   // past the card's opening fade
      await p.shot(join(out, 'playing-900-debug.png'));
      const fits = await p.eval(`(() => { const r = document.querySelector('#dbgPop').getBoundingClientRect();
        return r.left >= 0 && r.right <= innerWidth + 1; })()`);
      expect(fits, 'the debug card fits a 900 px window');
      await p.key('Escape');
      await p.size(1600, 900);
      await p.eval("document.querySelector('#shotmsg').textContent = ''");   // the later layout checks measure a bar without it
      await sleep(300);
    }],
    ['the play check shows in the feed with the agent\'s answer', async (p) => {
      const checks = await p.eval(`[...document.querySelectorAll('#acts .act.check')].map((li) => li.textContent)`);
      expect(checks.length === 2, 'two play checks in the feed: ' + checks.length);
      const broken = checks.find((x) => x.includes('Sulphur with no Merchant')) || '';
      expect(broken.includes('Play check') && broken.includes('3 idle Citizens'), 'the broken rules listed');
      expect(broken.includes('Answered'), 'the answered check says Answered: ' + broken);
      expect(checks.some((x) => x.includes('Nothing new broken (1 misplaced building named before)')),
        'the check that holds says so');
      const reply = await p.eval(`[...document.querySelectorAll('#acts .act.said.from-agent')]
        .map((li) => li.textContent).find((x) => x.includes('on the play check at 2:00')) || ''`);
      expect(reply.includes('a Merchant to the Sulphur'), 'the agent\'s answer names the check');
    }],
    ['message states come from talk-state', async (p) => {
      await p.waitFor(`(${said(1)}) === 'Answered'`, '#1 Answered');
      await p.waitFor(`(${said(2)}) === 'Read, no answer yet'`, '#2 Read, no answer yet');
      expect((await p.eval(said(3))) !== 'Read, no answer yet', 'a button message never reads "Read, no answer yet"');
    }],
    ['the players strip shows four players, every seat the same width', async (p) => {
      expect(await p.eval("document.querySelectorAll('#tiles .tile:not([data-empty])').length") === 4, 'four tiles');
      expect(await p.eval("!!document.querySelector('#tiles .tile[data-you]')"), 'the agent seat is marked');
      const widths = await p.eval("[...document.querySelectorAll('#tiles .tile')].map((t) => " +
        "Math.round(t.getBoundingClientRect().width))");
      expect(widths.length === 8 && widths.every((x) => Math.abs(x - widths[1]) <= 1),
        'all eight seats one width (got ' + widths.join(', ') + ')');
      expect((await p.text('#tiles .tile[data-empty] .tile-name')) === 'No player', 'an empty seat says No player');
    }],
    ['each player sits in their lobby slot with their team, colour and flag', async (p) => {
      // the fake match: players 8, 2, 5 and 7 (their colours) in lobby slots 1 to 4
      const seats = await p.eval("[...document.querySelectorAll('#tiles .tile')].map((t) => t.dataset.empty ? '-' : " +
        "t.querySelector('.tile-name').textContent)");
      expect(seats.join('|') === 'Agent Smith|Napoleon|Cleopatra|Genghis Khan|-|-|-|-',
        'the seats follow the lobby slots, not the colours (got ' + seats.join('|') + ')');
      const teams = await p.eval("[...document.querySelectorAll('#tiles .tile:not([data-empty]) .tile-team')]" +
        ".map((t) => t.textContent)");
      expect(teams.join('|') === 'Team 1|Team 2|Team 1|No team', 'each card says its team (got ' + teams.join('|') + ')');
      const banner = await p.eval("getComputedStyle(document.querySelector('#tiles .tile .tile-banner')).color");
      expect(banner === 'rgb(255, 105, 0)', 'the first seat\'s banner has its player\'s colour (got ' + banner + ')');
      expect(await p.eval("document.querySelectorAll('#tiles .tile[data-empty] .tile-banner:not([style*=\"none\"])').length") === 0,
        'an empty seat has no banner');
      await p.waitFor("document.querySelectorAll('#tiles .tile-flag:not([hidden])').length === 3", 'three flags shown');
      const flags = await p.eval("[...document.querySelectorAll('#tiles .tile')].slice(0, 4)" +
        ".map((t) => t.querySelector('.tile-flag').hidden ? '-' : t.querySelector('.tile-flag').title)");
      expect(flags.join('|') === 'Americans flag|French flag|-|Mongols flag',
        'a flag by nation index, one by name, none where the mod has none (got ' + flags.join('|') + ')');
      expect((await p.eval("document.querySelector('#tiles .tile .tile-seat').title")).includes("game's player 8"),
        'the seat number names the game\'s own player number');
    }],
    ['the desk fills windows of every shape: the picture sits in its box, no empty band, the players under it',
      async (p, out) => {
      const fill = `(() => { const r = (s) => document.querySelector(s).getBoundingClientRect();
        const pic = r('#picture'), stage = r('#stage'), pane = r('#agent-pane'), players = r('#players'), desk = r('#desk');
        // off: how far the 16:9 picture is from sitting in its box (inside it, meeting it on one axis, centred)
        const off = Math.max(stage.width - pic.width, stage.height - pic.height,
          Math.min(pic.width - stage.width, pic.height - stage.height),
          Math.abs(stage.left + stage.right - pic.left - pic.right) / 2, Math.abs(stage.top + stage.bottom - pic.top - pic.bottom) / 2);
        return {off: Math.round(off),
          inSide: !!document.querySelector('#side > #players'), picH: Math.round(pic.height),
          above: Math.round(pane.top - desk.top), gap: Math.round(pane.top - Math.max(pic.bottom, players.bottom)),
          paneBottom: Math.round(desk.bottom - pane.bottom)}; })()`;
      const at = async (w, h) => {
        await p.size(w, h);
        await sleep(700);
        return p.eval(fill);
      };
      try {
        let f = await at(2560, 1080);           // wide: the players stay under the picture, bars at its sides
        await p.shot(join(out, 'playing-2560-wide.png'));
        expect(!f.inSide && f.off <= 4 && Math.abs(f.gap) <= 2, 'a wide window keeps the players under the picture, ' +
          'the panel under them (' + JSON.stringify(f) + ')');
        f = await at(2560, 1368);               // a maximized 1440p window
        expect(!f.inSide && f.off <= 4 && Math.abs(f.gap) <= 2, 'a maximized 2560 x 1440 window keeps the players ' +
          'under the picture (' + JSON.stringify(f) + ')');
        f = await at(3840, 2088);               // a maximized 4K window
        expect(!f.inSide && f.off <= 4 && Math.abs(f.gap) <= 2, 'a maximized 3840 x 2160 window keeps the players ' +
          'under the picture (' + JSON.stringify(f) + ')');
        f = await at(1600, 1200);               // tall: the players under the picture, bars above and below it
        await p.shot(join(out, 'playing-1600x1200-tall.png'));
        expect(!f.inSide && f.off <= 4 && f.paneBottom <= 1 && Math.abs(f.gap) <= 2, 'a tall window keeps the players ' +
          'under the picture, its box down to them (' + JSON.stringify(f) + ')');
        await p.click('#paneToggle');           // the open panel keeps its height; the picture's box takes the rest
        f = await at(1600, 1200);
        expect(f.off <= 4 && Math.abs(f.gap) <= 2, 'the open panel meets the players or the picture (' +
          JSON.stringify(f) + ')');
        await p.click('#paneToggle');
        f = await at(1600, 900);
        expect(!f.inSide && f.off <= 4, 'back at 1600 x 900: the standard layout (' + JSON.stringify(f) + ')');
      } finally {
        await p.size(1600, 900);
      }
    }],
    ['the toolbar names the kind of game and the plugins', async (p, out) => {
      expect((await p.text('#kindWhere')) === 'Single player', 'single player');
      expect((await p.text('#kindWhat')).startsWith('Quick Battle: Diplomacy'), 'the match and its setup');
      expect((await p.text('#modName')) === 'Modded Game', 'two plugins read Modded Game');
      expect((await p.text('#modCount')) === '2 plugins', 'the count');
      await p.click('#modBtn');
      await p.waitFor("!document.querySelector('#modPop').hidden", 'the plugin list');
      expect(await p.eval("document.querySelectorAll('#modPopList li').length") === 2, 'two plugins listed');
      expect((await p.text('#modPopList')).includes('Bigger Maps'), 'the second plugin named');
      await sleep(300);
      await p.shot(join(out, 'playing-1600-plugins.png'));
      await p.key('Escape');
      await p.waitFor("document.querySelector('#modPop').hidden", 'Esc closes the list');
    }],
    ['Shift+Enter keeps a new line, Enter sends', async (p) => {
      await p.eval("(() => { const t = document.querySelector('#talkText'); t.focus(); t.value = 'hold the line';" +
        " t.dispatchEvent(new Event('input')); return true; })()");
      await p.key('Enter', 8);
      expect((await p.eval("document.querySelector('#talkText').value")).includes('\n'), 'Shift+Enter added a line');
      await p.type('ok');
      await p.key('Enter');
      const c = await p.waitCall((x) => x.path === '/api/say', 'POST /api/say');
      expect(c.body.text === 'hold the line\nok', 'the text keeps its new line (got ' + JSON.stringify(c.body.text) + ')');
      await p.waitFor(`(${said(5)}).length > 0`, 'the new message #5 in the feed');
      await p.waitFor(`(${said(5)}) === 'Answered'`, '#5 answered', 8000);
    }],
    ['M mutes and keeps it in the prefs', async (p) => {
      await p.blur();
      await p.key('m');
      await p.waitFor("document.querySelector('#mute').dataset.audio === 'muted'", 'muted');
      await p.waitCall((c) => c.path === '/host/prefs' && c.body && c.body.muted === true, 'PUT /host/prefs muted');
    }],
    ['Space pauses the match', async (p) => {
      await p.blur();
      await p.key(' ');
      await p.waitCall((c) => c.path === '/api/control' && c.body && c.body.action === 'toggle', 'POST /api/control');
      await p.waitFor("document.querySelector('#play').dataset.state === 'paused'", 'the play button paused');
    }],
    ['RoN: Revived switch with a game: the popup; Cancel, Apply & Wait, Apply & Restart', async (p, out) => {
      await p.waitFor(visible('#revived'), 'the switch shown');
      await p.click('#rvSwitch');
      await p.waitFor("document.querySelector('#rvDlg').open", 'the popup open');
      expect((await p.text('#rvTitle')) === 'Disable RoN: Revived', 'its title');
      expect((await p.text('#rvSub')) === 'The game must be restarted for changes to be applied.', 'its sentence');
      expect(await p.visibility('#rvByeRow') !== 'visible', 'no goodbye in a single-player game');
      const order = await p.eval("[...document.querySelectorAll('#rvDlg .dlg-foot button')]" +
        ".map((b) => b.textContent.trim()).join('|')");
      expect(order === 'Apply & Restart|Apply & Wait|Cancel', 'the buttons in order (got ' + order + ')');
      // a held Enter on the switch repeats into the popup: the first focus must be the harmless button
      expect(await p.eval("document.activeElement && document.activeElement.id === 'rvCancel'"),
        'Cancel focused first, not Apply & Restart');
      await p.shot(join(out, 'playing-1600-revived-popup.png'));
      await p.click('#rvCancel');
      await p.waitFor("!document.querySelector('#rvDlg').open", 'Cancel closes it');
      expect(!(await p.calls()).some((c) => c.path === '/api/revived'), 'Cancel posts nothing');
      expect(await p.eval("document.querySelector('#revived').dataset.on") === '1', 'the switch stays On');
      // open, Cancel and open again in one task: the first popup's close event comes after the second has opened,
      // and must not clear its choice (it did, so Apply & Wait sent nothing)
      await p.eval("(() => { const g = (id) => document.getElementById(id); g('rvSwitch').click(); g('rvCancel').click(); " +
        "g('rvSwitch').click(); return true; })()");
      await p.waitFor("document.querySelector('#rvDlg').open", 'the popup again');
      await sleep(100);
      expect(await p.eval("document.querySelector('#rvDlg').open"), 'the late close event leaves the new popup open');
      await p.click('#rvWait');
      const c = await p.waitCall((x) => x.path === '/api/revived', 'POST /api/revived (Apply & Wait)');
      expect(c.body.on === false && c.body.action === 'write', 'Apply & Wait writes (got ' + JSON.stringify(c.body) + ')');
      await p.waitFor("!document.querySelector('#rvDlg').open", 'the popup closes');
      await p.waitFor("document.querySelector('#revived').dataset.pending === '1'", 'the next-start ring shown');
      expect(await p.visibility('#revived .rv-name') === 'visible', 'the name shows beside the Modded Game pill');
      expect((await p.eval("document.querySelector('#revived .rv-name').innerText")) === 'Revived',
        'joined, the name is the short "Revived": the pill beside it names the game');
      expect((await p.eval("document.querySelector('#revived').title")).includes('keeps that until it restarts'),
        'the tooltip says the change waits for the next start');
      expect((await p.text('#shotmsg')).includes('keeps going'), 'the message says the game keeps going');
      await p.shot(join(out, 'playing-1600-revived-pending.png'));
      await p.click('#rvSwitch');
      await p.waitFor("document.querySelector('#rvDlg').open", 'the popup to enable');
      expect((await p.text('#rvTitle')) === 'Enable RoN: Revived', 'the Enable title');
      await p.click('#rvRestart');
      const r = await p.waitCall((x) => x.path === '/api/revived' && x.body && x.body.action === 'restart',
        'POST /api/revived (Apply & Restart)');
      expect(r.body.on === true && !('goodbye' in r.body), 'on, restart, no goodbye offline (got ' +
        JSON.stringify(r.body) + ')');
      await p.waitFor("document.querySelector('#revived').dataset.on === '1'", 'On again');
      await p.waitFor("!document.querySelector('#revived').dataset.pending", 'nothing pending after the restart');
    }],
    ['End game takes a second click', async (p, out) => {
      await p.click('#end');
      expect((await p.text('#end')).includes('Click again'), 'the first click arms End game');
      expect(!(await p.calls()).some((c) => c.path === '/api/end'), 'no request on the first click');
      await p.click('#end');
      await p.waitCall((c) => c.path === '/api/end', 'POST /api/end');
      await p.waitFor("!document.querySelector('#waitover').hidden", 'Please wait over the picture');
      expect((await p.text('#waitWhat')) === 'Ending the game…', 'it says the game is ending');
      await sleep(250);
      await p.shot(join(out, 'playing-1600-wait.png'));
      await p.waitFor("document.querySelector('#waitover').hidden", 'the overlay gone once the game ended', 8000);
    }],
    ['after Restart engine a new #1 starts unread', async (p) => {
      // the new engine numbers its messages from 1 again; the old #1 was answered
      expect((await p.eval(said(1))) === 'Answered', 'the old #1 is answered before the restart');
      await p.eval("fetch('/host/engine/restart', {method: 'POST', headers: {'Content-Type': 'application/json'}, " +
        "body: '{}'}).then((r) => r.status)");
      await p.waitFor("document.querySelector('#phTitle').textContent.includes('No game running')", 'the new engine',
        8000);
      await p.eval("(() => { const t = document.querySelector('#talkText'); t.focus(); t.value = 'scout the east';" +
        " t.dispatchEvent(new Event('input')); return true; })()");
      await p.waitFor("!document.querySelector('#talkSend').disabled", 'Send enabled');
      await p.key('Enter');
      await p.waitCall((x) => x.path === '/api/say' && x.body && x.body.text === 'scout the east', 'POST /api/say');
      const newest = "document.querySelector('#acts [data-msg=\"1\"] .said-text')";
      await p.waitFor(`(${newest} || {}).textContent === 'scout the east'`, 'the new #1 in the feed');
      const first = await p.eval(said(1));
      expect(first === 'Not read yet', 'the new #1 reads "Not read yet" at first (got "' + first + '")');
      expect(await p.eval("document.querySelectorAll('#acts [data-msg=\"1\"]').length") === 1,
        'only the new line answers to #1');
      await p.waitFor(`(${said(1)}) === 'Answered'`, 'the new #1 answered', 8000);
    }],
    ['the splitter sets the side\'s width as a share of the window: drag, arrow keys, double click', async (p, out) => {
      const sideW = () => p.eval("Math.round(document.querySelector('#side').getBoundingClientRect().width)");
      const deskW = await p.eval("Math.round(document.querySelector('#desk').getBoundingClientRect().width)");
      const start = await sideW();
      expect(Math.abs(start - Math.max(280, Math.round(deskW * 0.155))) <= 2, 'the default share (got ' + start + ' px)');
      // drag the splitter 200 px to the left: the side widens by as much
      const at = await p.eval(`(() => { const b = document.querySelector('#splitter').getBoundingClientRect();
        return {x: Math.round(b.left + b.width / 2), y: Math.round(b.top + 300)}; })()`);
      const mouse = (type, x, buttons) => p.send('Input.dispatchMouseEvent',
        {type, x, y: at.y, button: 'left', buttons, clickCount: type === 'mouseMoved' ? 0 : 1});
      await mouse('mousePressed', at.x, 1);
      for (let i = 1; i <= 4; i++) await mouse('mouseMoved', at.x - 50 * i, 1);
      await mouse('mouseReleased', at.x - 200, 0);
      await p.waitFor(`Math.abs(Math.round(document.querySelector('#side').getBoundingClientRect().width) - ${start + 200}) <= 3`,
        'the side widened by the drag');
      const share = (start + 200) / deskW;
      await p.waitCall((c) => c.path === '/host/prefs' && c.body && Math.abs(c.body.sideShare - share) < 0.004,
        'PUT /host/prefs sideShare');
      await p.shot(join(out, 'playing-side-dragged.png'));
      // the share holds in a smaller window
      await p.size(1200, 800);
      await p.waitFor(`Math.abs(document.querySelector('#side').getBoundingClientRect().width -
        document.querySelector('#desk').getBoundingClientRect().width * ${share}) <= 3`, 'the share kept at 1200 px');
      await p.size(1600, 900);
      await sleep(300);
      // the keys: Right narrows by 24 px, End to the least, Enter back to the default share
      await p.eval("document.querySelector('#splitter').focus()");
      const before = await sideW();
      await p.send('Input.dispatchKeyEvent', {type: 'rawKeyDown', key: 'ArrowRight', code: 'ArrowRight', windowsVirtualKeyCode: 39});
      await p.send('Input.dispatchKeyEvent', {type: 'keyUp', key: 'ArrowRight', code: 'ArrowRight', windowsVirtualKeyCode: 39});
      await p.waitFor(`Math.abs(Math.round(document.querySelector('#side').getBoundingClientRect().width) - ${before - 24}) <= 2`,
        'ArrowRight narrows the side');
      await p.send('Input.dispatchKeyEvent', {type: 'rawKeyDown', key: 'End', code: 'End', windowsVirtualKeyCode: 35});
      await p.send('Input.dispatchKeyEvent', {type: 'keyUp', key: 'End', code: 'End', windowsVirtualKeyCode: 35});
      await p.waitFor("Math.round(document.querySelector('#side').getBoundingClientRect().width) === 280", 'End: the least width');
      expect(await p.eval("document.querySelector('#splitter').getAttribute('aria-valuenow')") === '280', 'aria-valuenow');
      // a double click gives the default share back
      const c = await p.eval(`(() => { const b = document.querySelector('#splitter').getBoundingClientRect();
        return Math.round(b.left + b.width / 2); })()`);
      await p.send('Input.dispatchMouseEvent', {type: 'mousePressed', x: c, y: at.y, button: 'left', buttons: 1, clickCount: 2});
      await p.send('Input.dispatchMouseEvent', {type: 'mouseReleased', x: c, y: at.y, button: 'left', buttons: 0, clickCount: 2});
      await p.waitFor(`Math.abs(Math.round(document.querySelector('#side').getBoundingClientRect().width) - ${start}) <= 2`,
        'a double click resets the share');
      await p.waitCall((c) => c.path === '/host/prefs' && c.body && c.body.sideShare === 0, 'PUT /host/prefs sideShare 0');
    }],
];
