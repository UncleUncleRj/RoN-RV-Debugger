// The demo page's fakes (demo.html loads this classic script first): the picture, fetch, the events stream and
// the sound, set by the URL options listed in demo.html, so the standalone page runs at /demo without a game.
(function () {
  'use strict';
  const q = new URLSearchParams(location.search);
  if (q.get('theme') === 'dark' || q.get('theme') === 'light') document.documentElement.dataset.theme = q.get('theme');
  const state = q.get('state') || 'live';
  const still = q.get('still') === '1';
  const online = q.get('online') === '1';
  const PLAY_NAMES = {wire: 'Play-by-Wire', hybrid: 'Hybrid', lmh: 'Play-by-LMH'};
  let playMode = PLAY_NAMES[q.get('mode')] ? q.get('mode') : 'hybrid';
  let paused = q.get('paused') === '1';
  let speed = Math.max(0, Math.min(3, parseInt(q.get('speed') || '2', 10) || 0));
  const NATIONS = ['Aztecs', 'Maya', 'Inca', 'Bantu', 'Nubians', 'Greeks', 'Romans', 'Egyptians', 'Turks', 'Spanish',
    'French', 'British', 'Germans', 'Russians', 'Chinese', 'Japanese', 'Koreans', 'Mongols', 'Iroquois', 'Lakota',
    'Americans', 'Indians', 'Dutch', 'Persians'];
  const L = (s) => s.split(',');
  const BATTLE = {
    lists: {
      gamestyles: L('Diplomacy,Survival of the Fittest,Assassin!,Barbarians at the Gates!,Teams of 2,Teams of 3,Teams of 4,Team Diplomacy,Cooperative Diplomacy,Cooperative Survival,Cooperative Teams,Custom Diplomacy,Custom Teams'),
      mapstyles: L('#ICON84Random,#ICON85Random Land Map,#ICON86Random Sea Map,#ICON87Secret Random,#ICON90Old World,#ICON91Great Sahara,#ICON92Amazon Rainforest,#ICON93Himalayas,#ICON96Mediterranean,#ICON98Great Lakes,#ICON100New World'),
      mapsizes: L('Tiny,Arena,Small (2/3-player),Standard (4-player),Large (5/6-player),Huge (7/8-player),Big Huge'),
      gamerules: L('Standard,Custom,No Rush,Sudden Death,Deathmatch,Nomad,Peaceful Tech Race,Assassin!,Barbarians at the Gates!,Fast Game,Info Age Deathmatch'),
      difficulties: L('Easiest,Easy,Moderate,Tough,Tougher,Toughest'),
      gamespeeds: L('Very Slow,Slow,Normal,Fast'),
      startingresources: L('Low,Standard,x2,x3,x5,x10,x20,Deathmatch,Infinite'),
      startingtowns: L('Nomad,City Center Only,Small Town,Large Town'),
      startingtechs: L('Ancient Age,Classical Age,Medieval Age,Gunpowder Age,Enlightenment Age,Industrial Age,Modern Age,Information Age'),
      endingtechs: L('Classical Age,Medieval Age,Gunpowder Age,Enlightenment Age,Industrial Age,Modern Age,Information Age'),
      rushrules: L('Standard,Peace until Classical Age,Peace until Medieval Age,Non Violent,Peace for first 10 minutes'),
      poplimits: L('50,75,100,125,150,200,300,400,500'),
      techcosts: L('Cheap,Normal,Expensive'), revealmaps: L('No Ally LOS,Normal,Explored,All Visible'),
      cannontimes: L('None,1 Cannon Time,2 Cannon Times'), eliminations: L('Conquest,Capital,Sudden Death'),
      victories: L('Standard,Sudden Death,Conquest,Score,Time Limit,Wonder,Territory'),
      wonderwins: L('4 Wonder Points,8 Wonder Points,No Wonder Victory'), scores: L('5000,10000,20000'),
      popwins: L('70% of World Territory,80% of World Territory,No Territory Victory'),
      timelimits: L('30 Minutes,60 Minutes,2 Hours'), chairs: L('5  Minutes,10 Minutes'),
      econwins: L('+300 Average Income,+500 Average Income'),
      defenderresources: L('Same Resources,Double Resources'), defendertechs: L('Same Age,+1 Age,+2 Age'),
      'PLAYER#_HANDICAP': ['Standard'].concat([1, 2, 3, 4, 5].map((n) => 'Skill +' + n)),
    },
    defaults: {gamestyles: 'Survival of the Fittest', mapstyles: '#ICON98Great Lakes', mapsizes: 'Small (2/3-player)',
      gamerules: q.get('rules') === 'custom' ? 'Custom' : 'Standard', difficulties: 'Moderate', gamespeeds: 'Normal',
      startingresources: 'Standard', startingtowns: 'Small Town', startingtechs: 'Ancient Age',
      endingtechs: 'Information Age', rushrules: 'Standard', poplimits: '200', techcosts: 'Normal', revealmaps: 'Normal',
      cannontimes: 'None', eliminations: 'Capital', victories: 'Standard', wonderwins: '8 Wonder Points',
      scores: '5000', popwins: '70% of World Territory', timelimits: '30 Minutes', chairs: '10 Minutes',
      econwins: '+300 Average Income', defenderresources: 'Double Resources', defendertechs: '+1 Age'},
    players: [{tribe: 'Random', who: 0, handicap: 'Standard', name: 'Agent Smith'},
      {tribe: 'Spanish', who: 1, handicap: 'Standard', name: null}, {tribe: 'Random', who: 2, handicap: 'Standard', name: null}],
    nations: ['Random'].concat(NATIONS.slice().sort()),
    rules: [['gamestyles', 'Teams & allies', 'game'], ['mapstyles', 'Map', 'game'], ['mapsizes', 'Map size', 'game'],
      ['gamerules', 'Game rules', 'game'], ['difficulties', 'Difficulty', 'game'], ['gamespeeds', 'Game speed', 'game'],
      ['startingresources', 'Starting resources', 'rules'], ['startingtowns', 'Starting town', 'rules'],
      ['startingtechs', 'Starting age', 'rules'], ['endingtechs', 'Ending age', 'rules'], ['rushrules', 'Peace rules', 'rules'],
      ['poplimits', 'Population limit', 'rules'], ['techcosts', 'Technology costs', 'rules'], ['revealmaps', 'Map reveal', 'rules'],
      ['cannontimes', 'Cannon times', 'rules'], ['eliminations', 'Elimination', 'victory'], ['victories', 'Victory', 'victory'],
      ['wonderwins', 'Wonder victory', 'victory'], ['scores', 'Score victory', 'victory'], ['popwins', 'Territory victory', 'victory'],
      ['timelimits', 'Time limit', 'victory'], ['chairs', 'Musical chairs', 'victory'], ['econwins', 'Economic victory', 'victory'],
      ['defenderresources', "Defender's resources", 'uneven'], ['defendertechs', "Defender's age", 'uneven']]
      .map(([key, label, group]) => ({key, label, group})),
    standard_fixed: ['startingresources', 'defenderresources', 'techcosts', 'revealmaps', 'poplimits', 'rushrules',
      'startingtechs', 'defendertechs', 'endingtechs', 'eliminations', 'victories', 'wonderwins', 'scores', 'popwins',
      'timelimits', 'chairs', 'econwins'],
    colours: 8, max_players: 8, agent_name: 'Agent Smith',
  };
  const W = 1280, H = 720;

  // a deterministic placeholder "map" for the picture
  let seed = 7;
  const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  function paint() {
    const c = document.createElement('canvas'); c.width = W; c.height = H;
    const g = c.getContext('2d');
    const grd = g.createLinearGradient(0, 0, W, H);
    grd.addColorStop(0, '#5f7f3e'); grd.addColorStop(0.55, '#7b8a49'); grd.addColorStop(1, '#a08f5c');
    g.fillStyle = grd; g.fillRect(0, 0, W, H);
    for (let i = 0; i < 260; i++) {           // forest
      const x = rnd() * W * 0.45, y = rnd() * H * 0.55 + 40;
      g.fillStyle = rnd() > 0.5 ? '#2f4f26' : '#3c5e2c';
      g.beginPath(); g.arc(x, y, 6 + rnd() * 10, 0, 7); g.fill();
    }
    g.strokeStyle = '#4f7fa6'; g.lineWidth = 26; g.lineCap = 'round';   // river
    g.beginPath(); g.moveTo(W * 0.62, -10);
    g.bezierCurveTo(W * 0.5, H * 0.3, W * 0.8, H * 0.5, W * 0.66, H + 10); g.stroke();
    g.fillStyle = '#c9b98a';                  // a city
    for (let i = 0; i < 9; i++) g.fillRect(820 + (i % 3) * 34 + rnd() * 6, 210 + Math.floor(i / 3) * 34, 26, 24);
    g.fillStyle = '#7d3b2c'; g.fillRect(858, 248, 30, 28);
    for (let i = 0; i < 18; i++) {            // units
      g.fillStyle = i < 12 ? '#2e5cd6' : '#c8312a';
      g.beginPath(); g.arc(380 + rnd() * 320, 330 + rnd() * 160, 5, 0, 7); g.fill();
    }
    g.fillStyle = 'rgba(15,20,24,0.88)'; g.fillRect(0, H - 120, W, 120);      // HUD
    g.fillStyle = '#20282e'; g.fillRect(W - 230, H - 112, 220, 104);
    g.fillStyle = '#d8c690'; g.font = '600 20px Segoe UI, sans-serif';
    g.fillText('Food 1,240   Timber 860   Metal 410   Wealth 300', 24, H - 80);
    g.fillStyle = '#9aa7ad'; g.font = '16px Segoe UI, sans-serif';
    g.fillText('Demo picture: the live game appears here', 24, H - 44);
    return c.toDataURL('image/jpeg', 0.8);
  }
  const picture = state === 'nogame' || state === 'waiting' ? null : paint();
  window.RONDBG_TOKEN = 'demo';
  window.RONDBG_STREAM_SRC = () => picture || 'data:,missing';
  window.RONDBG_DEMO_AUDIO = true;
  window.RONDBG_DEMO_BLOCKED = q.get('audio') === 'blocked';
  window.RONDBG_DEMO_FS = q.get('fs') === '1';

  window.fetch = async (url, opt) => {
    await new Promise((r) => setTimeout(r, 400));
    const json = (o) => new Response(JSON.stringify(o), {status: 200, headers: {'Content-Type': 'application/json'}});
    if (/api\/ctw-nations/.test(url)) return json({nations: ['Random'].concat(NATIONS.slice().sort())});
    if (/api\/battle-options/.test(url)) return json(BATTLE);
    if (/api\/control/.test(url)) {
      const a = JSON.parse(opt.body).action;
      if (online) return json({error: 'refused in online mode: pause and speed belong to the game\'s own lobby rules'});
      if (a === 'toggle') paused = !paused;
      else if (a === 'slower') speed = Math.max(0, speed - 1);
      else if (a === 'faster') speed = Math.min(3, speed + 1);
      return json({done: a, paused, speed});
    }
    if (/api\/battle$/.test(url)) return json({started: 'battle'});
    if (/api\/playmode/.test(url)) {
      playMode = JSON.parse(opt.body).mode;
      return new Response(JSON.stringify({play_mode: playMode, name: PLAY_NAMES[playMode]}),
        {status: 200, headers: {'Content-Type': 'application/json'}});
    }
    if (/api\/(say|end|restart|ctw)/.test(url)) {
      const m = /api\/(say|end|restart|ctw)/.exec(url)[1];
      const b = m === 'say' ? {id: 9, lines: ['message 9 kept for the agent']} : {started: m};
      return new Response(JSON.stringify(state === 'nogame' && m === 'end' ? {error: 'no game is running'} : b),
        {status: 200, headers: {'Content-Type': 'application/json'}});
    }
    const body = state === 'nogame' ? {error: 'no game running'}
      : {path: 'C:\\Users\\tester\\rondbg\\runs\\2026-11-29-003\\shots\\frame-11310.png', width: W, height: H, game_frame: 11310};
    return new Response(JSON.stringify(body), {status: 200, headers: {'Content-Type': 'application/json'}});
  };

  const now = () => Date.now() / 1000;
  let frame = 11000;
  function status() {
    if (state === 'nogame') return {game: null, capture: null, streams: 0, url: 'http://127.0.0.1:8765/'};
    return {
      game: {
        pid: 4120, run: '2026-11-29-003', exe_variant: state === 'small' ? 'stock' : 'stock+4gb',
        frame, playing: true, paused, speed, mp: online, mode: 'headless', activation: 'pointer',
        drawn: frame - 380, shownScenes: frame - 381, flips: frame - 372, presented: frame - 380, activeCleared: 2,
        captureDll: state === 'waiting' ? 'waiting' : 'loaded',
        input: {x: 640, y: 360, posted: 412, busy: false}, popups: [], headlessError: null,
        window: {w: W, h: H}, modal: false,
      },
      capture: state === 'waiting' ? {ready: false, wanted: true, seq: 0, width: W, height: H, error: null}
        : {ready: true, wanted: true, seq: frame - 380, width: W, height: H, copied: 9100, encoded: 9100,
           encode_ms: 6, copy_us: 410, error: null},
      audio: state === 'waiting' ? {ready: false, state: 'waiting', wanted: 0, sample_rate: 0, callbacks: 0, active_cbs: 0, peak: 0}
        : {ready: true, state: 'hooked', wanted: 1, mute_host: true, sample_rate: 48000, channels: 2,
           callbacks: 9420, active_cbs: 8150, peak: 0.34, ds_buffers: 6, error: null},
      players: players(), streams: 1, audio_streams: 1, url: 'http://127.0.0.1:8765/',
      can_restart: !online, busy: null, online, play_mode: playMode,
    };
  }
  // ?players=N (default 3): the roster under the picture; player 3 is shown defeated when there are 3 or more
  const nPlayers = Math.max(0, Math.min(8, parseInt(q.get('players') || '3', 10) || 0));
  const DEMO = [['Player 1', 'Dutch', true, 3, [2, 3, 4, 2], 4, 31], ['King Philip II', 'Spanish', false, 3, [3, 1, 2, 3], 3, 24],
    ['Queen Seondeok of a Very Long Name', 'Koreans', false, 1, [0, 1, 0, 1], 0, 0], ['Montezuma', 'Aztecs', false, 2, [4, 0, 1, 1], 2, 40],
    ['Hiawatha', 'Iroquois', false, 2, [1, 1, 2, 2], 2, 9], ['Mansa Musa', 'Nubians', false, 4, [2, 2, 5, 3], 5, 18],
    ['Peter the Great', 'Russians', false, 3, [5, 2, 2, 2], 3, 52], ['Saladin', 'Turks', false, 3, [3, 3, 3, 3], 4, 27]];
  function players() {
    const out = [];
    for (let i = 0; i < nPlayers; i++) {
      const [name, nation, human, age, techs, cities, military] = DEMO[i];
      const grow = Math.floor((frame - 11000) / 15);
      out.push({player: i + 1, leader: i, name, nation, human, you: i === 0, defeated: i === 2,
        age: ['Ancient', 'Classical', 'Medieval', 'Gunpowder', 'Enlightenment'][age], age_index: age,
        treasury: {food: 1240 + grow * 3, timber: 860 + grow, wealth: 300 + grow * 2, knowledge: 120, metal: 410 - i * 30, oil: 0},
        rate: {food: 96, timber: 64, wealth: 38, knowledge: 22, metal: i === 2 ? 0 : 40, oil: 0},
        cities, military, techs: {military: techs[0], civic: techs[1], commerce: techs[2], science: techs[3]},
        score: 600 + i * 410 + grow});
      // multiplayer: the others only as the game shows them to every player (leaderdata.shared_view)
      if (online && i > 0) {
        const p = out[out.length - 1];
        out[out.length - 1] = {player: p.player, leader: p.leader, name: p.name, nation: p.nation, human: p.human,
          you: false, defeated: p.defeated, age: p.age, age_index: p.age_index, score: p.score, shared: true};
      }
    }
    return out;
  }

  const script = [
    ['move', {x: 420, y: 300}, {}],
    ['click', {x: 520, y: 380, button: 'left', double: false}, {}],
    ['drag', {x1: 400, y1: 330, x2: 720, y2: 470, button: 'left'}, {}],
    ['click', {x: 860, y: 260, button: 'right', double: false}, {}],
    ['wheel', {x: 640, y: 360, delta: 240}, {}],
    ['key', {key: 's', ctrl: true, shift: false, alt: false}, {}],
    ['type', {text: 'hello from the agent'}, {}],
    ['click', {x: 1180, y: 660, button: 'left', double: true}, {modal: true}],
    ['console', {command: 'go'}, {}],
    ['key', {key: 'pause', command: 'pause'}, {paused: true}],
    ['screenshot', {}, {path: 'C:\\Users\\tester\\rondbg\\runs\\2026-11-29-003\\shots\\frame-11160.png'}],
    ['click', {x: 300, y: 900, button: 'left'}, {error: 'point 300, 900 lies outside the 1280 x 720 client area'}],
    ['move', {x: 760, y: 410}, {}],
    ['click', {x: 760, y: 410, button: 'left', double: false}, {}],
  ];
  const logs = [
    ['H', 'd3dgl.dll at 0x6a2c0000, activation pointer'],
    ['H', 'headless window 1 cloaked'],
    ['C', 'capture DLL loaded'],
    ['A', 'BHS: compiled scenario\\scriptlibrary\\aitools.bhs (0 errors)'],
    ['W', 'Loading map "Highlands" 6 players'],
    ['A', 'AI player 3 changed state to EXPAND'],
    ['L', 'load C:\\Windows\\SysWOW64\\dsound.dll'],
    ['A', 'Unit cap reached for player 2 (200)'],
  ];

  class FakeEventSource {
    constructor(url) {
      this.url = url; this.l = {}; this.readyState = 0;
      setTimeout(() => { this.readyState = 1; if (this.onopen) this.onopen(); this.run(); }, 30);
    }
    addEventListener(n, f) { (this.l[n] = this.l[n] || []).push(f); }
    close() { this.readyState = 2; clearInterval(this.a); clearInterval(this.b); }
    emit(n, d) { (this.l[n] || []).forEach((f) => f({data: JSON.stringify(d)})); }
    run() {
      this.emit('status', status());
      if (state === 'nogame') { this.b = setInterval(() => this.emit('status', status()), 1000); return; }
      const t0 = now() - 120;
      let i = 0;
      const act = (t, k, f) => {
        const [op, args, result] = script[k % script.length];
        this.emit('action', {t, frame: f, source: k % 3 ? 'mcp' : 'cli', op, args,
          result: Object.assign({frame}, result), ms: 8 + (k * 7) % 40});
      };
      for (; i < 26; i++) {                  // the replay a new viewer gets
        act(t0 + i * 3, i, frame - 20 * (40 - i));
        if (i % 2) this.emit('log', {src: logs[i % logs.length][0], text: logs[i % logs.length][1], frame: frame - 25 * (40 - i), t: t0 + i * 3});
        if (i === 9) this.emit('popup', {caption: 'Rise of Nations', text: 'The connection to the Steam servers was lost. Continue offline?',
          answer: 'OK (automation)', frame: frame - 400, t: t0 + i * 3});
      }
      const tc = t0 + 80;                    // a short conversation, a click that changed things, an old picture
      this.emit('action', {t: tc, frame: frame - 90, source: 'viewer', op: 'say',
        args: {id: 1, kind: 'say', text: 'Build a church near the city'}, result: {}, ms: 0});
      this.emit('message-read', {id: 1, read: tc + 2});
      this.emit('action', {t: tc + 3, frame: frame - 80, source: 'mcp', op: 'reply',
        args: {text: 'A church needs the Classical Age; researching it first, then placing the church.'}, result: {}, ms: 0});
      this.emit('action', {t: tc + 4, frame: frame - 70, source: 'mcp', op: 'click',
        args: {x: 95, y: 975, button: 'left'}, result: {changes: ["placing: Woodcutter's Camp - click the map"]}, ms: 30});
      this.emit('action', {t: tc + 5, frame: frame - 60, source: 'mcp', op: 'key',
        args: {key: '.', command: 'OPTION_CYCLE_PEASANT'}, result: {changes: ['selection: 0 -> 1 object(s)',
          'THE CAMERA MOVED by (-1600, 2400)']}, ms: 30});
      this.emit('action', {t: tc + 6, frame: frame - 50, source: 'mcp', op: 'look', args: {},
        result: {frame: frame - 300, stale: true, warning: 'OLD PICTURE: no new picture in 3 s, so this one is from frame ' +
          (frame - 300) + '; the game drew nothing meanwhile.'}, ms: 3010});
      this.emit('action', {t: tc + 7, frame: frame - 40, source: 'viewer', op: 'say',
        args: {id: 2, kind: 'say', text: 'Press Esc'}, result: {}, ms: 0});
      let k = 0;
      this.b = setInterval(() => { if (!paused) frame += 15; this.emit('status', status()); }, 1000);
      if (still) return;
      this.a = setInterval(() => {
        act(now(), k++, frame);
        if (k % 3 === 0) this.emit('log', {src: 'A', text: 'Game tick ' + frame + ': 4 commands', frame, t: now()});
      }, 700);
    }
  }
  window.EventSource = FakeEventSource;
})();
