// ---- Battle teams: a team per player for an autostart match ---------------------------------------------------
// autostart.ini has no team key and GameInfo::init leaves every Player::team at 8 (NO_TEAM), so the daemon arms
// this with the teams of a New battle. Game::init_rules_and_teams (int __thiscall Game*(int, int), ecx = the
// Game) runs once at the start of the match; on entry the teams are written into the game's player slots
// (Game+0xC info, GameInfo+0x38 player[8], 0x8C each, Player+0x34 team: game+0x78+n*0x8C; 0-3 teams 1-4,
// 5 RANDOM_TEAM, 8 NO_TEAM). Game::init_teams, called from it, then keeps 0-3, deals out 5 and leaves 8, as
// for a match from the setup screen. On leaving, what the game made of them is logged ("teams: ...").
// Only the first call is changed: a later match in the same process keeps its own setup.
// rpc teams arms it (teamsArm; Python: battle.team_overrides, game.py).
const TEAM_SLOT0 = 0x78, TEAM_SLOT_BYTES = 0x8c, TEAM_FLAGS = 0x74;
const tm = {armed: null, done: false, game: null};    // the teams armed, whether the first call ran, its Game

function teamsLine(game) {
  const out = [];
  for (let n = 0; n < 8; n++) {
    const at = game.add(n * TEAM_SLOT_BYTES);
    if ((at.add(TEAM_FLAGS).readU8() & 1) === 0) continue;          // slot not in the game
    const b = at.add(TEAM_SLOT0).readS8();
    out.push('player ' + (n + 1) + ' ' + (b >= 0 && b < 4 ? 'team ' + (b + 1) : b === 8 ? 'none' : 'byte ' + b));
  }
  return out.join(', ');
}

function teamsArm(opts) {
  tm.armed = (opts.teams || []).map((t) => [t[0] | 0, t[1] | 0]).filter((t) => t[0] >= 0 && t[0] < 8);
  tm.done = false;
  keep.push(Interceptor.attach(va(opts.initRules), {
    onEnter() {
      this.ours = false;
      if (tm.done || !tm.armed) return;
      tm.done = true;
      this.ours = true;
      const game = this.context.ecx;
      tm.game = game;
      try {
        for (const [n, b] of tm.armed) game.add(TEAM_SLOT0 + n * TEAM_SLOT_BYTES).writeU8(b);
        send({type: 'log', src: 'H', frame: frame(), text: 'teams written at the match start: ' +
              tm.armed.map(([n, b]) => 'player ' + (n + 1) + ' ' + (b === 5 ? 'random' : b === 8 ? 'none' : 'team ' + (b + 1))).join(', ')});
      } catch (e) {
        send({type: 'log', src: 'H', frame: frame(), text: 'teams NOT written: ' + e});
      }
    },
    onLeave() {
      if (!this.ours) return;
      try {
        const game = tm.game;
        send({type: 'log', src: 'H', frame: frame(), text: 'teams as the match starts: ' + teamsLine(game) +
              '; num_teams ' + game.add(0x6a4).readS32() + ', num_sides ' + game.add(0x6a8).readS32()});
      } catch (e) { /* the log line only */ }
    },
  }));
  return {armed: tm.armed.length};
}
// ---- end of Battle teams
