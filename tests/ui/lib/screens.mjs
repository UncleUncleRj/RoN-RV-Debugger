// What each scenario's screen must show: the regions every screen is checked for (REGIONS), the ones that must
// show or hide per scenario (SPEC), and where the regions sit (LAYOUT).
export const REGIONS = ['#picture', '#players', '#talk', '#feed', '#agent-pane', '#setup', '#engine-banner'];
export const MAIN = ['#picture', '#players', '#talk', '#feed', '#agent-pane', '#tabClaude', '#tabOutput', '#paneMax'];
// the setup screen: the panel stands on the right with Claude Code alone (no tabs to switch, no sash, no maximize)
export const SETUP_HIDDEN = ['#engine-banner', '#picture', '#talk', '#feed', '#tabOutput', '#paneSash', '#paneMax'];
export const SPEC = {
  'first-run': {visible: ['#setup', '#agent-pane'], hidden: SETUP_HIDDEN, layout: 'setup'},
  'setup-problems': {visible: ['#setup', '#agent-pane'], hidden: SETUP_HIDDEN, layout: 'setup'},
  'ready': {visible: MAIN, hidden: ['#setup', '#engine-banner', '#agentUsage', '#standing'], layout: 'main'},
  // the agent session's model and tokens in the panel's head (hidden in 'ready': no session yet)
  'playing': {visible: [...MAIN, '#agentUsage'], hidden: ['#setup', '#engine-banner', '#standing'], layout: 'main'},
  // a match with standing orders: the line above the feed
  'standing': {visible: [...MAIN, '#standing', '#planHold'], hidden: ['#setup', '#engine-banner'], layout: 'main'},
  'online': {visible: MAIN, hidden: ['#setup', '#engine-banner'], layout: 'main'},
  // the region check waits for the permission prompt's marker on the collapsed panel first
  'agent-waiting': {visible: MAIN, hidden: ['#setup', '#engine-banner'], layout: 'main',
    settle: "!!document.querySelector('#agent-pane').dataset.flag && " +
      "document.querySelector('#agentLamp').dataset.kind === 'wait'"},
  'engine-failed': {visible: [...MAIN, '#engine-banner'], hidden: ['#setup'], layout: 'main'},
  'theater': {visible: ['#picture', '#players', '#talk', '#feed', '#agentChip', '#agent-pane'],
    hidden: ['#setup', '#engine-banner', '#paneSash', '#paneMax'], layout: 'theater'},
  // no game yet: the actions overlay has nothing to show
  'first-agent': {visible: ['#picture', '#talk', '#agentChip', '#agent-pane'], hidden: ['#setup',
    '#engine-banner', '#agentBanner', '#feed']},
  // the game screen for the first time: the Guide lies over it
  'first-guide': {visible: [...MAIN, '#guide'], hidden: ['#setup', '#engine-banner'], layout: 'main',
    settle: "!document.querySelector('#guide').hidden"},
  // the person plays in the game's own window: the You card holds the picture's place, no play controls
  'you-playing': {visible: [...MAIN, '#youCard'], hidden: ['#setup', '#engine-banner', '#transport', '#placeholder'],
    layout: 'main'},
  // an automation match ended and the game quit: the after-battle report holds the picture's place
  'after-battle': {visible: [...MAIN, '#after', '#afPlot'], hidden: ['#setup', '#engine-banner', '#transport'],
    layout: 'main', settle: "!document.querySelector('#after').hidden"},
  // opened by hand: the model question over the game screen, and a newer release in the header
  'opened-by-hand': {visible: [...MAIN, '#modelDlg', '#updateBtn'], hidden: ['#setup', '#engine-banner'], layout: 'main',
    settle: "document.querySelector('#modelDlg').open"},
};

// where the regions sit: the panel under the game viewer and left of the agent's side, or right of the setup
export const LAYOUT = {
  main: `(() => { const r = (s) => document.querySelector(s).getBoundingClientRect();
    const pane = r('#agent-pane'), players = r('#players'), talk = r('#talk'), desk = r('#desk'), pic = r('#picture');
    const stage = r('#stage');
    const bad = [];
    // the players sit between the picture and the panel at every size, never in the agent's side
    if (document.querySelector('#side > #players')) bad.push('the players moved into the side');
    if (pane.top < players.bottom - 1) bad.push('the panel is not under the players');
    // the 16:9 picture fits its box, meets it on one axis and sits in its middle (the well shows around it)
    const fits = stage.width <= pic.width + 1 && stage.height <= pic.height + 1;
    const meets = pic.width - stage.width <= 4 || pic.height - stage.height <= 4;
    const centred = Math.abs((stage.left + stage.right) - (pic.left + pic.right)) <= 4 &&
      Math.abs((stage.top + stage.bottom) - (pic.top + pic.bottom)) <= 4;
    if (!fits || !meets || !centred) {
      bad.push('the picture does not sit in its box: ' + Math.round(stage.width) + ' x ' + Math.round(stage.height) +
        ' in a ' + Math.round(pic.width) + ' x ' + Math.round(pic.height) + ' box');
    }
    // the agent's side keeps its share of the window (15.5 %, at least 280 px), whatever the window's height
    const side = r('#side'), want = Math.max(280, Math.round(desk.width * 0.155));
    if (Math.abs(side.width - want) > 2) bad.push('the side is ' + Math.round(side.width) + ' px wide, not ' + want);
    if (pane.right > talk.left + 1) bad.push('the panel is not left of Talk to Agent');
    if (Math.abs(talk.top - desk.top) > 2) bad.push('Talk to Agent is not at the top of the side');
    if (pic.height < 200) bad.push('the picture is only ' + Math.round(pic.height) + ' px tall');
    if (pane.bottom > desk.bottom + 1) bad.push('the panel runs past the bottom of the window');
    return bad.join('; '); })()`,
  // theater: Talk to Agent a bar above the picture with its input on the right; the agent's actions on the
  // picture's top right corner; the picture under the bar, inside the window
  theater: `(() => { const r = (s) => document.querySelector(s).getBoundingClientRect();
    const talk = r('#talk'), row = r('.talk-row'), pic = r('#picture'), desk = r('#desk'), feed = r('#feed');
    const stage = r('#stage');
    const bad = [];
    if (talk.bottom > pic.top + 1) bad.push('Talk to Agent is not above the picture');
    if (talk.height > 60) bad.push('Talk to Agent is ' + Math.round(talk.height) + ' px tall, not a slim bar');
    if (desk.right - row.right > 40 || row.left < desk.left + desk.width * 0.4) bad.push('the input is not on the right');
    if (pic.bottom > desk.bottom + 1) bad.push('the picture runs past the bottom of the window');
    if (document.querySelector('#feed').parentElement.id !== 'stage') bad.push('the actions are not on the picture');
    else if (feed.top - stage.top > 20 || stage.right - feed.right > 20 || feed.width > stage.width * 0.4) {
      bad.push('the actions are not a compact overlay in the top right corner');
    }
    return bad.join('; '); })()`,
  setup: `(() => { const r = (s) => document.querySelector(s).getBoundingClientRect();
    const pane = r('#agent-pane'), setup = r('#setup'), desk = r('#desk');
    const bad = [];
    if (pane.left < setup.right - 1) bad.push('the panel is not right of the setup');
    if (pane.height < desk.height - 2) bad.push('the panel is not full height beside the setup');
    return bad.join('; '); })()`,
};
