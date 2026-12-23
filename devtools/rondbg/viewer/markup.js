// The standalone page's markup: the toolbar, the picture with its controls, the Players bar, Talk to Agent, the
// two feeds and the New battle and New CtW windows. index.html and demo.html give only #app, which this replaces.
import {FPS} from './viewer-core/state.js';

export function insertMarkup() {
  document.getElementById('app').outerHTML = `
<header class="bar">
  <div class="clock" title="Game time (frame / ${FPS})">
    <span class="clock-time" id="clock">--:--</span>
    <span class="clock-frame" id="frameno">no game</span>
  </div>
  <div class="who">
    <span class="state" id="state" data-kind="idle">Connecting</span>
    <span class="exe" id="exe" data-kind="unknown">exe unknown</span>
    <span class="exe" id="online" data-kind="online" hidden
      title="Online multiplayer: Steam is on and the agent joins games through the game's own lobby">Online</span>
    <div class="playmode" id="playmode" role="group" aria-labelledby="pmName" data-mode="hybrid">
      <span class="pm-name" id="pmName">Play</span>
      <span class="pm-seg">
        <button type="button" class="pm-label" data-mode="wire" aria-pressed="false"
          title="Play-by-Wire: in a match and on the Conquer the World map the agent acts only through the engine: orders, button presses, the camera and pause. The mouse and keys are refused">Wire</button>
        <button type="button" class="pm-label" data-mode="hybrid" aria-pressed="true"
          title="Hybrid: the agent acts by orders first, and uses the mouse and keys only when no order can do it. Each such step is logged by hand, with its reason">Hybrid</button>
        <button type="button" class="pm-label" data-mode="lmh" aria-pressed="false"
          title="Play-by-LMH (Look, Mouse, Hotkeys): in a match the agent acts only by the mouse and the keys, as a person does. The menus and the lobby take any command">LMH</button>
      </span>
    </div>
  </div>
  <dl class="facts" id="facts"></dl>
  <div class="tools">
    <span class="link" id="link" data-kind="connecting">Connecting</span>
    <button type="button" class="btn btn-sound" id="mute" data-audio="standby"
      title="Mute game sound (M)">
      <svg class="snd-ico" viewBox="0 0 16 16" aria-hidden="true">
        <path class="snd-cone" d="M2.4 6.1h2.5L8.7 3v10L4.9 9.9H2.4z"/>
        <path class="snd-wave" d="M11 5.4a3.9 3.9 0 0 1 0 5.2M13 3.6a6.6 6.6 0 0 1 0 8.8"/>
        <path class="snd-slash" d="M2.2 2.2l11.6 11.6"/>
      </svg>
      <span class="snd-meter" id="sndMeter" aria-hidden="true"><i></i><i></i><i></i></span>
      <span id="muteLabel">Mute</span>
    </button>
    <button type="button" class="btn" id="shot" disabled>Save screenshot</button>
    <span class="tool-sep" aria-hidden="true"></span>
    <button type="button" class="btn btn-quiet" id="restart" disabled
      title="Start this same match again from the beginning: same settings, nations and map">Restart game</button>
    <span class="newgame" id="newGame">
      <button type="button" class="btn btn-new" id="newBtn" disabled aria-haspopup="menu" aria-expanded="false"
        aria-controls="newMenu" title="Close any running game and start another: a battle or a Conquer the World campaign">
        <span id="newLabel">Start new game</span>
        <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="m6 9 6 6 6-6"/></svg>
      </button>
      <div class="newgame-menu" id="newMenu" role="menu" aria-label="Start new game" hidden>
        <button type="button" role="menuitem" class="ng-item" data-new="battle" tabindex="-1">
          <span class="ng-title">New battle…</span>
          <span class="ng-sub">A match on a map, set up as in the game's setup screen</span>
        </button>
        <button type="button" role="menuitem" class="ng-item" data-new="ctw" tabindex="-1">
          <span class="ng-title">New Conquer the World campaign…</span>
          <span class="ng-sub">The Entire World, as the nation you pick</span>
        </button>
      </div>
    </span>
    <button type="button" class="btn btn-danger" id="end" disabled
      title="Stop the game and close it">End game</button>
  </div>
  <output class="shotmsg" id="shotmsg" aria-live="polite"></output>
</header>
<main class="layout" id="layout">
  <section class="screen" id="screen" aria-label="Game picture">
    <div class="stage" id="stage">
      <img id="pic" alt="Live picture of the game" decoding="async" draggable="false">
      <svg class="trails" id="trails" preserveAspectRatio="none" aria-hidden="true"></svg>
      <div class="fx" id="fx" aria-hidden="true"></div>
      <div class="pointer" id="pointer" hidden aria-hidden="true"><span class="pointer-tag">agent</span></div>
      <div class="caption" id="caption" aria-live="polite"></div>
    </div>
    <div class="placeholder" id="placeholder">
      <p class="ph-title" id="phTitle">Connecting to rondbg</p>
      <p class="ph-sub" id="phSub"></p>
    </div>
    <div class="transport" id="transport" role="group" aria-label="Play controls" hidden>
      <button type="button" class="tp-btn tp-step" id="slower" aria-label="Slower" title="Game speed slower (−)" disabled>
        <svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10.5 5 5.5 10l5 5M15.5 5l-5 5 5 5"/></svg>
      </button>
      <button type="button" class="tp-btn tp-play" id="play" aria-label="Pause" title="Pause (Space)" disabled data-state="running">
        <svg viewBox="0 0 20 20" aria-hidden="true">
          <path class="ico-pause" d="M7 5v10M13 5v10"/>
          <path class="ico-play" d="M7 4.6v10.8L15.6 10z"/>
        </svg>
      </button>
      <button type="button" class="tp-btn tp-step" id="faster" aria-label="Faster" title="Game speed faster (=)" disabled>
        <svg viewBox="0 0 20 20" aria-hidden="true"><path d="M9.5 5l5 5-5 5M4.5 5l5 5-5 5"/></svg>
      </button>
      <span class="tp-gauge" id="gauge">
        <span class="tp-notches" aria-hidden="true"><i></i><i></i><i></i><i></i></span>
        <span class="tp-name" id="speedName" aria-live="polite">–</span>
      </span>
    </div>
    <div class="corner" id="corner">
      <button type="button" class="pic-btn" id="theater" aria-label="Theater mode" aria-pressed="false"
        title="Theater mode (T)">
        <svg class="pic-ico" viewBox="0 0 16 16" aria-hidden="true">
          <rect class="th-wide" x="1.5" y="4" width="13" height="8" rx="1"/>
          <path class="th-narrow" d="M1.5 4.5h8.5v7H1.5zM12 4.5h2.5M12 8h2.5M12 11.5h2.5"/>
        </svg>
      </button>
      <button type="button" class="pic-btn fs-btn" id="fs" aria-label="Full screen" aria-pressed="false"
        title="Full screen (F)">
        <svg class="pic-ico" viewBox="0 0 16 16" aria-hidden="true">
          <path class="fs-expand" d="M2.5 6V2.5H6M10 2.5h3.5V6M13.5 10v3.5H10M6 13.5H2.5V10"/>
          <path class="fs-exit" d="M2 5.2h3.2V2M10.8 2v3.2H14M14 10.8h-3.2V14M5.2 14v-3.2H2"/>
        </svg>
      </button>
    </div>
  </section>
  <details class="roster" id="roster" open>
    <summary class="roster-head"><span class="roster-title">Players</span>
      <span class="count" id="rosterCount">no match</span>
      <span class="roster-toggle" aria-hidden="true"><span class="rt-hide">Hide</span><span class="rt-show">Show</span></span></summary>
    <ol class="tiles" id="tiles"></ol>
  </details>
  <div class="feeds">
    <form class="talk" id="talk" autocomplete="off">
      <label class="talk-label" for="talkText">Talk to Agent</label>
      <div class="talk-row">
        <textarea id="talkText" rows="1" maxlength="2000"
          placeholder="For example: build a church"></textarea>
        <button type="submit" class="btn" id="talkSend" disabled>Send</button>
      </div>
      <p class="talk-hint" id="talkHint" aria-live="polite">Enter sends. The agent reads it with its next command.</p>
    </form>
    <section class="feed feed-actions" aria-labelledby="actHead">
      <div class="standing" id="standing" hidden>
        <p class="standing-text">Standing orders: <span class="standing-count" id="standingCount"></span> <span class="standing-note" id="standingNote" aria-live="polite"></span></p>
        <span class="standing-acts">
          <button type="button" class="btn btn-small btn-quiet" id="planHold">Hold</button>
          <button type="button" class="btn btn-small btn-go" id="planGo" title="Lets the engine send the standing orders again." hidden>Go on</button>
        </span>
      </div>
      <h2 class="feed-head" id="actHead">Agent actions <span class="count" id="actCount">0</span></h2>
      <ol class="acts" id="acts"></ol>
      <p class="empty" id="actEmpty">The agent hasn't done anything yet.</p>
    </section>
    <details class="feed feed-log" id="logBox" open>
      <summary class="feed-head">Game output <span class="count" id="logCount">0</span>
        <span class="popcount" id="popCount" hidden></span></summary>
      <ol class="logs" id="logs"></ol>
      <p class="empty" id="logEmpty">No debug output or pop-ups yet.</p>
    </details>
  </div>
</main>
<dialog class="setup" id="battleDlg" aria-labelledby="battleTitle">
  <form class="setup-form" id="battleForm" method="dialog" novalidate>
    <header class="setup-head">
      <h2 class="setup-title" id="battleTitle">New battle</h2>
      <p class="setup-sub">The game's own setup choices. The agent plays player 1, and the match starts unpaused.</p>
    </header>
    <div class="setup-body" id="battleBody">
      <section class="setup-players" aria-labelledby="plHead">
        <h3 class="setup-h" id="plHead">Players <span class="count" id="plCount"></span></h3>
        <table class="pl-table">
          <thead><tr><th scope="col" class="pl-n"><span class="vh">Player</span></th><th scope="col">Name</th>
            <th scope="col">Nation</th><th scope="col">Colour</th><th scope="col">Handicap</th>
            <th scope="col"><span class="vh">Remove</span></th></tr></thead>
          <tbody id="plRows"></tbody>
        </table>
        <button type="button" class="btn btn-quiet btn-small" id="plAdd">Add a computer player</button>
        <p class="setup-note">Teams follow Teams &amp; allies. Computer players take a leader's name in the game.</p>
      </section>
      <section class="setup-rules" id="ruleGroups" aria-label="Rules"></section>
    </div>
    <footer class="setup-foot">
      <p class="setup-msg" id="battleMsg" aria-live="polite"></p>
      <button type="button" class="btn btn-link" id="battleReset"
        title="Back to the settings in the game's autostart.ini">Reset</button>
      <button type="button" class="btn btn-quiet" id="battleCancel">Cancel</button>
      <button type="submit" class="btn btn-go" id="battleStart">Start battle</button>
    </footer>
  </form>
</dialog>
<dialog class="setup setup-small" id="ctwDlg" aria-labelledby="ctwTitle">
  <form class="setup-form" id="ctwForm" method="dialog" novalidate>
    <header class="setup-head">
      <h2 class="setup-title" id="ctwTitle">New Conquer the World campaign</h2>
      <p class="setup-sub">The Entire World, from the first turn. The agent plays the nation you pick.</p>
    </header>
    <div class="setup-body">
      <div class="rule-row">
        <label class="rule-l" for="ctwNation">Nation</label>
        <select class="rule-v" id="ctwNation"></select>
      </div>
    </div>
    <footer class="setup-foot">
      <p class="setup-msg" id="ctwMsg" aria-live="polite"></p>
      <button type="button" class="btn btn-quiet" id="ctwCancel">Cancel</button>
      <button type="submit" class="btn btn-go" id="ctwStart">Start campaign</button>
    </footer>
  </form>
</dialog>`;
}
