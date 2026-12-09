# Wire: battle diplomacy, leader commands, modal buttons (2026-12-09)

For Play-by-Wire (`docs/wire-play.md`). Static reading of the stock exe (0x6674863F) with `ron.py`
(pseudocode, disassembly) and rise.pdb (`pdb_types.py`); names from `sbl\rise_z.map`. Each line names its
evidence. "Live" marks what a run must confirm. Atlas `re/diplomacy.html` (#stances, #deals, #computer,
#demands) and `re/sync.html#commands` are not repeated here.

## Calling convention (all ten diplomacy `CommandManager::issue_*`)

- Map names: `?issue_treaty@CommandManager@@QAEXPBVLeaderOut@@HH@Z` and the same shape for the rest: the first
  stack argument is a `LeaderOut const *`, i.e. **a leader record** (`leaders` 0x00E3A390 + who * 0x6EEC; a
  `Leader` starts with `LeaderOut` -> `LeaderData`, pdb). Not a group: no `add_group` in any of them (disasm).
- Declared `__thiscall`, ECX ignored (loads `0xE8FF60` / `0xE8FF88` itself), callee pops, as in `orders.md`.
- The package's `who` is `[leader + 8]` (`LeaderData::who`), so the sending player comes from the record we
  pass. Wire must pass the local player's record (`leaders + console.play * 0x6EEC`, `console+0x298`).
- Each (except ping, rename, leader_option) checks `leaders[who].leader_flags & 1` and `leaders[whom] & 1`
  (`test byte [x*0x6EEC + 0xE3A390], 1`); if either fails it raises `Error::report` "issue_treaty called with
  illegal leader. Safe to Ignore" (same text reused in all ten; a dialog unless `ignore_always`) and sends
  nothing (disasm 0x0094213D..0x00942184). **Refuse a dead/empty `whom` before calling** to avoid the dialog.
- `CommandManager::check_accept_issue` 0x00940A70 first, as for unit orders.

## The diplomacy commands (layouts from the `issue_*` disassembly, checked against `process_*`)

| Verb | `CommandManager::issue_*` (VA, `ret`) | args after the leader | bytes (offset:field) | len | `process_*` -> action |
|---|---|---|---|---|---|
| treaty | `issue_treaty` 0x00942100, `ret 0xC` | `int whom, int treaty` | 0:`25` 1:who 5:whom 9:treaty | 0xD | `process_treaty` 0x009473C0 -> `Leader::action_treaty(whom, treaty)` 0x006D1570 |
| declare | `issue_declare` 0x00942200, `ret 0xC` | `int whom, int cancel_alliance` | 0:`26` 1:who 5:whom 9:arg | 0xD | `process_declare` 0x009472B0 -> `Leader::action_declare(whom, arg, 0, 0)` 0x006DAB50 |
| clear_tributes | `issue_clear_tributes` 0x00942300, `ret 8` | `int whom` | 0:`27` 1:who 5:whom | 9 | `process_clear_tributes` 0x009471B0 -> `Leader::action_clear_tributes(whom)` 0x006D1690 |
| clear_all | `issue_clear_all` 0x00942400, `ret 8` | `int whom` | 0:`28` 1:who 5:whom | 9 | `process_clear_all` 0x009470B0 -> `Leader::action_clear_all(whom)` 0x006D15E0 |
| accept | `issue_accept` 0x00942500, `ret 8` | `int whom` | 0:`29` 1:who 5:whom | 9 | `process_accept` 0x00946FB0 -> `Leader::action_respond(whom, 1)` 0x006D03C0 |
| reject | `issue_reject` 0x00942600, `ret 8` | `int whom` | 0:`2A` 1:who 5:whom | 9 | `process_reject` 0x00946E90 -> `action_respond(whom, 0)` when the sender's `dip[whom].agree == 1`, else `action_respond(whom, 2)` |
| tribute | `issue_tribute` 0x00942700, `ret 0x10` | `int whom, int good, int amount` | 0:`2B` 1:who 5:whom 9:good 13:amount | 0x11 | `process_tribute` 0x00946D70 -> `Leader::action_offer(whom, good, amount)` 0x006D1780 |
| demand_tribute | `issue_demand_tribute` 0x00942810, `ret 0x10` | `int whom, int good, int amount` | 0:`2C` 1:who 5:whom 9:good 13:amount | 0x11 | `process_demand_tribute` 0x00946C50 -> `action_offer(whom, good, -amount)` |
| propose_attack | `issue_propose_attack` 0x00942920, `ret 0x10` | `int whom, int whose, int onoff` | 0:`2D` 1:who 5:whom 9:whose 13:onoff | 0x11 | `process_propose_attack` 0x00946B30 -> Ghidra's `Leader::action_attack(whom, whose, onoff)` (see below) |

- Every `process_*` runs the action on `leaders + [cmd+1] * 0x6EEC` (`imul ecx, [eax], 0x6EEC; add ecx,
  0xE3A390` before `call Leader::action_treaty` at 0x009474AA, disasm); field names from the SyncLogger formats
  ("process_treaty who: %d whom: %d treaty: %d", "... good: %d amount: %d", "... whose: %d onoff: %d").
- `LeaderOut::*` wrappers (ECX = leader record, `ret` = 4 per arg): all return at once while a replay plays
  (`game+0x820 & 0x10`), then forward unchanged, except:
  - `LeaderOut::issue_tribute(whom, good, amount)` 0x006D3F90 clamps: avail = stock[good] (`[leader+0x6EB8]`
    -> dword[good] ^ 0x8221) - `dip[whom].offers[good]`; sends 0 if avail < 0 or amount < 0, else min(amount,
    avail) (disasm 0x006D3F9E..0x006D3FD7). Calling `CommandManager::issue_tribute` directly skips the clamp but
    `action_offer` re-checks (below).
  - `LeaderOut::issue_accept(whom)` 0x006D4010: if the own `dip[whom].agree == 1` (already agreed) it sends
    **reject** instead (so the Accept button toggles), else accept (disasm 0x006D4026).
  - `LeaderOut::issue_declare(whom, cancel_alliance)` 0x006D4080: asks `LeaderData::afford_dow(whom,
    cancel_alliance, &out)` 0x006D5CE0; if it cannot pay, `LeaderOut::warn_resources(0x29C or 0x2A4 + whom,
    -1, -1)` (the craft types "Declare War"/"Cancel Alliance": 0x2A4 when the 2nd arg is non-zero) and sends
    nothing. So the 2nd arg selects "cancel alliance" pricing (disasm 0x006D40A8..0x006D40C6).
  - `LeaderOut::issue_ping(x, y)` 0x006D3240: `Console::chat_flood_protection()` != 0 -> "FLOOD PROTECTION.
    YOU MAY NOT CHAT OR SIGNAL FOR 5 SECONDS." and nothing sent; else `CommandManager::issue_ping` (pseudo).

## Read-back per verb (R = `0x00E3A390 + who*0x6EEC + 0x692C + whom*0x5C`, the sender's record)

| Verb | Field that shows it took effect |
|---|---|
| treaty | `R+8` (`treaty`) = the value (also in whom's record about who); both `agree` (+0) = 0 |
| tribute / demand_tribute | `R+0xC + good*4` (`offers[good]`) changed by +amount / -amount |
| propose_attack | `R+0x3C + whose*4` (`attacks[whose]`) = onoff |
| clear_tributes | `offers[0..5]` all 0 in both records |
| clear_all | `treaty` -1, `offers`/`dows`/`attacks` 0 in both records |
| accept (propose) | `R+0` (`agree`) = 1, or when the deal ran: both records cleared and `diplos` (+0x74) changed |
| reject | both `agree` 0 and both records cleared (r=2), or only my `agree` 0 (r=0, withdraw) |
| declare | `leaders[who].diplos[whom]` (+0x74 + whom*4) = 0 war / 1 alliance cancelled |
| ping | none in game state (open) |
| rename_city | `CityData::name` (+0x90) of the building's city |

## The Diplomacy record (rise.pdb; Atlas #deals)

- `LeaderData::dip` +0x692C, `Diplomacy[8]` of 0x5C: `agree` +0, `any_offer` +4, `treaty` +8, `offers` +0xC
  (int[6], one per resource), `dows` +0x24 (int[6]), `attacks` +0x3C (int[8], per player). pdb.
- Address of leader a's record about b: `0x00E3A390 + a*0x6EEC + 0x692C + b*0x5C`.
- `offers[g]` is signed and mirrored: `action_offer` adds `amount` to `leaders[who].dip[whom].offers[g]` and
  subtracts it from `leaders[whom].dip[who].offers[g]` (pseudo 0x006D1780). Positive in my record = I give.
- `treaty` is written to both sides' records by `action_treaty` (pseudo: two stores at 0xE40CC4 = leaders +
  0x6934 = dip+8).

## What each action does (pseudo of `Leader::action_*`; `this` = sender's leader record)

- **Every action except clear_tributes starts with `IFaceDiploNeg::check_click_stamp(who, whom)` 0x008035E0**
  (UI only: stamps the open window's `click_stamp`, see "How a computer answers").
- `Leader::clear_agree(p)` 0x006D1AF0: when my `dip[p].agree == 1`, refunds the escrow held in `tributes`
  (LeaderData +0x498, int[6]) back to the stock (`bucket_add`) for the `dows` (+0x24) and positive `offers`;
  then clears `agree`. Every term change calls it for both sides, so **changing any term withdraws both
  sides' agreement** (pseudo 0x006D1AF0).
- `action_treaty(whom, treaty)` 0x006D1570: `dip[whom].any_offer = 1`, clear_agree both, `treaty` written into
  both records. Values: **-1 none, 1 peace, 2 alliance** (on_spot_left_click sends exactly these for spots 0/1/2;
  `action_respond` prints ": Propose PEACE!" for 1, ": Propose ALLIANCE!" otherwise). No ceasefire value seen.
- `action_offer(whom, good, amount)` 0x006D1780 (tribute; demand passes -amount): accepted when amount < 1 or
  `offers[good] + amount <= stock[good]` (stock = `[data_encrypted +0x6EB8] + good*4` ^ 0x8221); then
  `any_offer = 1`, clear_agree both, mirrored add (see the record). Refused: sound 0x40 on the sender's machine,
  nothing changes. So **a tribute larger than the stock is dropped whole**, a demand is never checked against
  the target's stock (pseudo).
- `action_attack(whom, whose, onoff)` 0x006D14E0 (map: `Leader::action_propose_attack` 0x006D14D0 is a `jmp` to
  it): `any_offer = 1`; if whose >= 0: clear_agree both, `attacks[whose] = onoff` in both records (pseudo;
  `0xE40CF8` = leaders + 0x6968 = dip+0x3C).
- `action_clear_tributes(whom)` 0x006D1690: clear_agree both, `Diplomacy::clear_offers` on both records (only
  the six `offers`); ": Withdraw all financial proposals." to whom when whom is the local player and any offer
  was non-zero.
- `action_clear_all(whom)` 0x006D15E0: clear_agree both, `Diplomacy::clear_all` 0x0047E030 on both records
  (treaty, offers, dows, attacks); ": Withdraw all offers." to a local whom when `LeaderData::any_proposals`.
- `action_respond(whom, r)` 0x006D03C0 (accept r=1, reject: r=0 if I had agreed, else 2). First clears
  `counteroffer[whom]` (+0x314) and `tribute_demanded[whom]` (+0x334) (pdb names).
  - r=0: clear_agree(whom) (my agreement withdrawn, escrow refunded); ": We withdraw our offer!" to a local whom.
  - r=1 when I have not yet agreed: for each resource, sums the declare-war price of every `attacks[x]` target
    not already an enemy (doubled for an ally; counted only when I am human, `leader_flags & 4`) plus my
    positive offer; if the stock is short: "You don't have
    enough $GOODTYPE0 to declare war!" (to me if local) and stop. Else moves offers + war costs into escrow
    (`tributes`, `dows`), sets **`dip[whom].agree = 1`** and `leaders[whom].agendas[who] |= 4` (+0xB4).
    Any `attacks[x]` where x is an ally of either side cancels the deal ("Deal cancelled; nations cannot
    declare war on their current allies.").
  - Then if the other side has agreed (`leaders[whom].dip[who].agree == 1`), or the deal asks nothing of the
    other side (no treaty, no attacks, no positive offer from them: a pure gift), it executes; otherwise it
    tells a local whom the terms as chat lines from me (": Propose PEACE!" / ": Propose ALLIANCE!", ": Mutual
    attack on $X", ": Demands N $GOOD!", ": Offers N $GOOD!", ": Gives you N $GOOD!" for a gift) with sound
    0x62 (gift only) or 0x3B, and waits.
  - Execute: alliance (treaty 2) is refused unless both sides may take one more ally (`num_team_members(1)` /
    `num_allies`): "Deal cancelled; only one ally allowed per nation.". Goods move taxed (`scale_tribute`,
    `consider_tribute`); both stances set to `max(treaty, current diplos)` with `Leader::set_diplo`; treaty 1
    stamps both `made_peace[...]` (+0x2D0) with the frame; in Team Diplomacy neutrals' team-mates are
    pulled along (`notify_deal`); if `Game::war_allowed`, war is declared on every `attacks[x]` target by both;
    both records `clear_all`; ": ACCEPTS offer!" + sound 3 to a local whom; `Leader::notify_deal` for both.
  - r=2: clear_agree both, `clear_all` both, ": We REJECT your offer!" to a local whom, sound 0x18. Special case:
    a human rejecting an allied computer (`leader_flags & 4` = `LeaderData::is_human` 0x006EC170) whose offer held
    attacks makes the computer end the alliance ("Since you will not assist us against our enemies, ...").
- `action_declare(whom, cancel_alliance, x, y)` 0x006DAB50: see "Declare" below.

## How a proposal works (for an agent event and answer)

- There is no proposal object: **a proposal is the pair of Diplomacy records plus the proposer's `agree`.**
  Building terms = treaty / tribute / demand_tribute / propose_attack commands (each resets both `agree`).
  "Propose" = `issue_accept(whom)` (the window's `accept` button, whose label `update_visibility` sets to
  Propose / Accept / Pay Tribute / ...). The other side answers with accept (deal runs) or reject (both
  records wiped).
- Kinds: alliance (treaty 2), peace (treaty 1; ends a war, no ceasefire kind), gifts/demands per resource,
  mutual attack on a third player, or any mix.
- **Event "X proposes Y" for us (local = L)**: `leaders[X].dip[L].agree == 1` (address `0xE3A390 + X*0x6EEC +
  0x692C + L*0x5C`) while `leaders[L].dip[X].agree == 0`. Terms: `leaders[L].dip[X]`: `.treaty` (-1/1/2),
  `.offers[g]` (in MY record positive = I give, negative = X gives me; a demand from X
  shows as positive), `.attacks[p]` (1 = attack p together). Answer: `issue_accept(L-record, X)` or
  `issue_reject(L-record, X)`.
- The game tells the human with **chat lines only** (`Leader::chat_to_local` 0x006EC520, from X, kind 2) and a
  sound; no popup (no `Popup::init` in action_respond: outline). Computer demands also arrive as chat ("Pay
  tribute to my nation's glory, or be destroyed!", Atlas #demands), marking `leaders[X].tribute_demanded[L]`.
- Read-back after accept/reject: `leaders[L].diplos[X]` (+0x74 + X*4: 0 war, 1 peace, 2 alliance, Atlas
  #stances) and the record's `agree`/`treaty` back to 0/-1 after `clear_all`.

## Where the interface sends each command

- **Options page** (`Options::exec` 0x007188C0, second switch at 0x00719D7D: `opt.option - 0x39`, byte table
  0x0071BE04, jump table 0x0071BDB4; decoded from the exe bytes). `whom` = `options.mode_data` (+0x78), `obj` =
  `opt.object` (+4), sender = local leader (`leadersc + console.play*0x6EEC`). The switch is skipped when the
  match is decided (`game+0x820 & 0x40`) or the local slot's `Player::flags` (+0x30, word at game+0x74 +
  play*0x8C) lacks PLAYER_VALID or has 0x100 (WON) or any of 0xD0 (DROPPED, RESIGNED, DEFEATED)
  (disasm 0x00719D37..0x00719D75; `PlayerFlags` pdb).
  | OptionIndex (pdb) | case | sends |
  |---|---|---|
  | 68 OPTION_TREATY | 0x00719DC5 | `issue_treaty(whom, obj)`, or `-1` when `dip[whom].treaty == obj` already (toggle) |
  | 69 OPTION_DECLARE | 0x00719E1C | whom = obj: ally -> `issue_declare(obj, 1)`; at peace (`is_peace`) -> `issue_declare(obj, 0)`; at war nothing. **No popup on this path** |
  | 70 OPTION_TRIBUTE | 0x00719EFE | obj != -1: `issue_tribute(whom, obj, 100)` (good = obj) |
  | 71 OPTION_CLEAR_TRIBUTES | 0x00719E76 | `issue_clear_tributes(whom)` |
  | 72 OPTION_CLEAR_ALL | 0x00719E98 | `issue_clear_all(whom)` |
  | 75 OPTION_PROPOSE, 76 OPTION_ACCEPT | 0x00719EBA | `issue_accept(whom)` (same case: propose = accept) |
  | 77 OPTION_REJECT | 0x00719EDC | `issue_reject(whom)` |
  | 73 OPTION_DEMAND_TRIBUTE | 0x00719F2C | obj != -1: `issue_demand_tribute(whom, obj, 100)` |
  | 74 OPTION_PROPOSE_ATTACK | 0x00719F5A | obj != -1: `issue_propose_attack(whom, obj, 1)` (always on) |
- **Negotiation window** `IFaceDiploNeg` (0x4D4; `whom` +0x4B0, `accept_concept` +0x4B4, `reject_concept`
  +0x4B8, `button_good_lookup` +0x4BC int[6], pdb). `on_button_clicked(Button *)` 0x00804320 dispatches on the
  button's **name string** (`[btn+0x10]`, `String::operator==`) and reads the button's index `[btn+0xC]` into
  `button_good_lookup`: "offer" -> `LeaderOut::issue_tribute(whom, good, 100 | 500 Shift | whole stock Alt)`;
  "demand" -> `CommandManager::issue_demand_tribute(local, whom, good, 100 | 500 Shift | 1000 Alt)` (no
  clamp); "accept" -> `issue_accept`; "clear" -> `issue_reject` when `reject_concept` is 1 or 2, else
  `issue_clear_all`; "status" -> `Options::do_declare_war(whom)`; "back" -> `Options::exec(0xA3 OPTION_DIPLO, -1,
  0)`; else `IFaceDiploBase::on_button_clicked`. **It reads Shift/Alt with `GetKeyState`** (0x10, 0x12): a
  direct call made while the user holds a key changes the amount.
- `IFaceDiploNeg::on_check_clicked(String const &name, int idx)` 0x00803BD0: "propose_peace" -> treaty 1 (or -1
  if already 1), "propose_ally" -> treaty 2 (or -1), anything else (the mutual-attack boxes) ->
  `issue_propose_attack(whom, idx, attacks[idx] == 0)` (toggle). Each skipped during a replay.
- `IFaceDiploNeg::on_spot_left_click(spot, kind, rect)` 0x008041D0: kind 0, spot 0/1/2 -> treaty -1/1/2 (only
  when different); kind 2 on spot 1 or 2 -> `Options::do_declare_war(whom)`.

## Declare

- `Options::do_declare_war(whom)` 0x007216B0 (the "status" button, the stance spots) checks, in order (disasm
  strings): scenario `ScenarioData::war_blocked[local*8 + whom]` (scenario/campaign only); peace->war only:
  `broke_alliance` (+0x2B0) of either side within `ally_to_war_delay` (constants +0xCF8) frames -> "It is too
  soon after the alliance was broken to declare war!"; team style not 0/8/11 (Team Diplomacy: unless whom has
  no team) -> "Teams are locked; you cannot declare war or change alliances"; `afford_dow` else
  `warn_resources`; `Game::war_allowed` else `Game::say_no_war` feedback. Then opens **the confirm popup** (global
  `popup` 0x00EB4FD0, `Popup::init(0x1000040)`): "Declare war on $X? The cost is ..." (`popup_id` 0) or "Cancel
  alliance with $X? ..." (`popup_id` 1), `extra_data` = whom.
- `Popup::on_modal_end` case 0/1 sends `CommandManager::issue_declare(local, whom, 0 | 1)` when `result >= 0`
  (disasm 0x007C1442..0x007C149A). So **arg 2 of issue_declare is 1 for "cancel alliance", 0 for "declare war"**.
- Wire should copy do_declare_war's checks (all readable from outside) and call `LeaderOut::issue_declare`
  (it re-checks the price) rather than raise the popup. The OPTION_DECLARE button path already does exactly
  that without a popup.
- `Leader::action_declare(whom, cancel_alliance, free, silent)` 0x006DAB50 (process passes `(whom, arg, 0, 0)`;
  `action_respond` passes `free` = 1 for a computer): returns at once when already at war; peace->war refused
  within `ally_to_war_delay` of `broke_alliance` (text to a local sender); unless `free`: `afford_dow` else
  `warn_resources` and stop; war (cancel 0) also needs `Game::war_allowed`; `Leader::pay_dow`; on an ally stamps
  `broke_alliance[whom]` (+0x2B0); **`Leader::set_diplo(whom, cancel_alliance)`** (new stance 1 = peace when
  cancelling an alliance, 0 = war); team-mates follow (`Leader::ally_diplo`); a local whom hears ": Declare WAR!"
  or ": CANCEL Alliance!" (disasm 0x006DAB5D..0x006DAD99, pseudo).
- Side finding (for the Atlas #demands open item "what raises blacken"): declaring war (cancel 0) on a player
  who is an ally, or whose `invaders` (+0x290) count is below 5, adds 1 to `dow[whom]` (+0x270), and when
  `dow[whom]` was already non-zero adds 1 to the declarer's own `blacken` (+0x20C) (pseudo 0x006DAD14..).
  So repeated unprovoked declarations raise the declarer's `blacken`. Static only.
- Read-back: `leaders[L].diplos[whom]` (+0x74) = 0 (war) or 1 (alliance cancelled).

## Rename city

- `CommandManager::issue_rename_city(int who, int ox, String const &name)` 0x009411D0, `ret 0xC`, **no leader
  record**: bytes 0:`4B` 1:who 5:ox 9:name as wchar_t, at most 20 chars + NUL (`cmovae` to 0x14), len 0x35.
  `who` is a plain player number (on_modal_end pushes `console.play`, 0x007C18A2).
- `ox` is an object id of player `who`: Options::exec case for OPTION_RENAME_CITY (279) passes the selected
  building's id and pre-fills the edit box with `Cities[who][building.city (+0x72)].name` (+0x90), 21 chars
  (0x0071B9E5..0x0071BA9B).
- `process_rename_city` 0x00944090: if `objects[who][ox]` has flag `+8 & 0x20` (a building), `cities[who][that
  building's city].name = name` (`[0xC09970 + who*4]`, +0x90); then `HotKeyGroups::find_group(ox, who)` and
  `HotKeyGroupOut::update_name`. Read-back: `CityData::name` (+0x90, buttons.md "Layouts").
- In multiplayer (`game+0x820 & 4`) Popup case 6 first runs the profanity check in a nested modal; Wire need not.

## Ping (map signal)

- `CommandManager::issue_ping(LeaderOut const *, Coord x, Coord y)` 0x00942AD0, `ret 0xC`: **the leader argument is
  not used** (no read of `[ebp+8]`, disasm); bytes 0:`32` 1:x 5:y, len 9. The sender is the package's sender
  (`process_ping` reads `game[pkg.sender*0x8C + 0x77]`, pseudo 0x009453F0).
- x, y are world Coords as in `orders.md` (the same units `picked_spot` gets for a move; 192 per tile). The
  interface clamps them to 0 .. `worldc[0]*0x300 - 1` / `worldc[1]*0x300 - 1` (picked_spot); the receiver
  clamps again (`WorldData::restrict`).
- Path: `Options::do_ping(0)` 0x0071C0E0 sets `selecting_spot` (+0x24) = 1 and "Left-click or drag where you
  want to send a signal."; the click lands in `Options::picked_spot` 0x00721C40 when `opt.option == 0x56`
  (86 OPTION_PING) or `console+0x2DC == 4`: fewer than 3 drag points -> `LeaderOut::issue_ping(x, y)` on the
  local leader (0x007236C1), else a drawn arrow (`PingSplineGenerator::issue_spline`, command 0x33). An
  observer in multiplayer sends a net message (type 6) instead. Then clears `selecting_spot`.
- `LeaderOut::issue_ping` adds the chat flood check (5 s); call it rather than the CommandManager one.
- Who sees it: `process_ping` calls `Leader::action_ping(x, y, sender)` 0x006D18A0 on every valid leader i with
  `leaders[sender].chat_status[i] == 0` and `leaders[i].chat_status[sender] != 2`, or on all once the match is
  decided (`game+0x820 & 0x40`); action_ping shows it (`Leader::receive_ping`) and, for a human sender, may send
  a computer ally's army (Atlas `ai.html`, "chat states" for chat_status).
- Read-back: none in the sender's state (open: a receive_ping field to watch; the minimap marker is UI only).

## leader_option (skip)

- `CommandManager::issue_leader_option(LeaderOptionData *)` 0x00942080, `ret 4`, command 0x49 len 0x21, sent by
  `LeaderOptionOut::update` 0x006F1A60 from the options screen. It carries the nation-wide standing options
  (Citizens' and military stance, idle-Citizen wait, five switch bits), Atlas `ai.html` "Standing options".
  Not a battle action the agent needs; **skip** (if ever wanted: fill `my_leader_option` and call update).

## How a computer answers, and what the human sees

- `IFaceDiploNeg::check_click_stamp(who, whom)` 0x008035E0 (first call of each action) only stamps the open
  window's `click_stamp` (+0x4AC) with `game+0x844` when the pair is (local, window.whom): UI only (pseudo).
- `Leader::chat_to_local(msg, p, kind, x)` 0x006EC520 shows the line only when p is the local player
  (`Leader::receive_chat` from the acting leader). All proposal / answer feedback goes this way.
- A computer answers in `Leader::diplomacy` 0x006BC950 (`action_respond` from 22 call sites there; xref),
  per pair on its frame beat (Atlas #computer). Proposing to it (`action_respond(…, 1)`) sets
  `leaders[it].agendas[me] |= 4` (+0xB4), and `diplomacy` skips the beat test when that bit is set and clears it
  (pseudo lines 148-172): **the computer looks at our proposal on its next strategy pass**. It skips pairs
  without contact (`treaties[x] & 1`, +0x94) or with `treaties[x] & 4`. A pending `tribute_demanded` (+0x334)
  or `counteroffer` (+0x314) changes the beat. Open: which terms it accepts (the 13 difficulty checks, Atlas).
- A computer's own proposal reaches us the same way as a human's: its `dip[L].agree = 1` and chat lines from
  it. So one Wire event covers both: poll `leaders[X].dip[L].agree` for X != L (8 dwords, cheap) and diff
  `leaders[L].dip[X]` terms; a computer's demand additionally sets `leaders[X].tribute_demanded[L]`.

## Pressing a modal window's button without a click

- Modal state (map): `Window::modal` 0x00E334D8 (top modal window), `Window::modal_stack` 0x00E3339C (up to 4),
  `Window::modal_count` 0x00E33504, `Window::mouse_capture` 0x00E334F4, `BasePop::current_popup` 0x00E33530,
  the game's one `popup` (class Popup) 0x00EB4FD0, `end_game_win` (EndGameWin) 0x00EBF1D0,
  `IFaceDiploBase::current` 0x00CBE458 (the open diplomacy panel; not modal).
- A click: `Button::on_left_click` 0x00525B70 (ECX = the Button) releases `mouse_capture`, clears `state`
  (+0x318) bits 0 and 3, requires the parent enabled and `flags & 0x18 == 0`, runs `ButtonGroup::button_click`
  when the button is in a group (+0x324), then calls **three virtuals on `parent` (+0x74), in order**:
  `on_button_clicked(Button *)` (vtable +0x2A8), `on_button_clicked(int id)` (+0x2B0, `id` = Window +0xC),
  `on_button_clicked(String const &id_string)` (+0x2AC, Window +0x10) (disasm 0x00525BFB..0x00525C21). The
  `Window` defaults (0x0041D520/50/80) forward to the grandparent only when `style & 0x400000`.
- Popups use the **int** overload: `Popup::on_button_clicked(int)` 0x007C1A20 (sound 0x151) ->
  `BasePop::on_button_clicked(int)` 0x0052F730: `result` (+0x288) = the list box's selected item or 0; id -2
  with `popup_flags` (+0x1708) CANCEL (0x40) -> `result = -1`; `special` (+0x1764) = id (0 for -1/-2); unless
  `popup_flags & 0x100` calls `release_modal` (vtable +0x3C4) on `external_parent` (+0x270) or itself.
  `Window::release_modal` 0x00A552C0 pops the modal stack and calls `on_modal_end` (vtable +0x3CC).
  Buttons made by `BasePop::exec` 0x0052D970: "OK" id **-1**, "Cancel" id **-2**, extra buttons from its list.
- `EndGameWin` uses the **String** overload: `EndGameWin::on_button_clicked(String const &)` 0x0083AC70 on
  "quit", "quit_ctw", "achievements", "examine_map", "game_report", "view_playback". `IFaceDiploNeg` uses the
  **Button*** overload (it reads `id_string` and `id` from the button itself).
- Popup vtable (`Popup::vftable` 0x00B50C9C, read from the exe): +0x18 show, +0x1C hide, +0x2A8/+0x2AC Window
  defaults, +0x2B0 `Popup::on_button_clicked(int)`, +0x3C4 `Window::release_modal`, +0x3C8
  `Popup::on_modal_begin`, +0x3CC `Popup::on_modal_end`, +0x3D0 `BasePop::on_modal`.
- The modal loop: `Window::set_modal(int, std::function, Window *)` 0x00A55460 runs a nested loop on the game
  thread (`wait_task`, then `Window::modal_idle_func`) until the window leaves the stack. In a match the idle
  function is `System::modal_idle` 0x005994A0, which calls `Game::loop`: the game keeps running inside a popup.
  **Built 2026-12-09:** the press is agent.js "Deferred calls" `press`: the button's own `on_left_click` (vtable
  +0xD8; only Button, CheckBox, DropButton, which never read the point), with the checks above made first, run
  from a one-shot thread timer the game's message loop dispatches, outside every hook. A job (run inside our hook,
  where hooks do not fire) would leave a popup it opens with no pump. Live 2026-12-09: the game menu's Resign Game,
  then the "Resign" pop-up's Cancel, both pressed this way in a battle; the match carried on.
- **Safe press, on the game thread**: take `w = Window::modal`; for a popup check `w == 0x00EB4FD0` (or its
  vtable == 0x00B50C9C) and read `popup_id` (+0x18F8) and `extra_data` (+0x18FC) to name it; then call
  `w->vtable[0x2B0](id)` (thiscall, 1 arg, `ret 4`) with -1 (OK/Yes) or -2 (Cancel). For a window with named
  buttons call `w->vtable[0x2AC](&String)` with the id_string; for a Button* window find the child in
  `children` (+0x9C, PtrArray) whose `id_string` matches and call `w->vtable[0x2A8](btn)`.
- Skipped by a direct call (harmless unless noted): mouse-capture release, the button's `state` bits, the
  ButtonGroup step (radio buttons), the other two overloads (no-ops for Popup and EndGameWin), and the enabled
  checks (`parent` enabled, button not disabled `flags & 0x18`): **check those before pressing**, since a
  disabled button must not fire. A rename popup's name comes from its edit box: `BasePop::on_modal_end`
  0x0052CCD0 copies the Dialog's (+0x1690) edit texts into `parse_strings` 0x00ED7150 before the switch, so
  setting `parse_strings` first is overwritten. Prefer `issue_rename_city` directly.
- **Never open a popup from a Wire job** (`Options::do_declare_war`, `Options::exec` RESIGN / RENAME / DISBAND):
  `BasePop::exec` would block the job with no pump (hooks do not fire inside our hook). Call the `issue_*` the
  popup would have called, or, where a prompt is wanted, make the call a deferred call and answer with a press.

## Popup kinds (`Popup::on_modal_end` 0x007C13F0; `PopupTypes` pdb; switch on `popup_id` +0x18F8, table 0x007C1900)

All act only when `result >= 0` (OK), then `Window::pending_close`; `popup_id` is reset to -1 at the end.
| `popup_id` | PopupTypes | set by | on OK |
|---|---|---|---|
| 0 | DECLARE_WAR | `Options::do_declare_war` 0x00721B39 | `CommandManager::issue_declare(local, extra_data, 0)`, sound 0x7E |
| 1 | CANCEL_ALLIANCE | `Options::do_declare_war` 0x00721BDC | `issue_declare(local, extra_data, 1)` |
| 2 | REALLY_DISBAND | never set in this build (`refs 0xEB68C8` and `refs 0x18F8`: no store of 2) | `Options::exec(15 OPTION_DISBAND, extra_data, 0)` |
| 3 | RESIGN | `Options::exec` 0x00718CF7 ("Do you want to resign this game?", `extra_data` = `console+0x2A0`) | `CommandManager::issue_resign(console+0x2A0)` 0x00941170 |
| 4 | QUIT | `Options::exec` 0x00718F6F, `ScenarioEditor::quit` | campaign save if in CTW, then `issue_quit` (Cancel restores the CTW state) |
| 5 | SYSTEM_QUIT | never set in this build (same census) | save (CTW) and quit the program or `issue_quit` |
| 6 | RENAME_CITY | `Options::exec` 0x0071BA8B (`extra_data` = the building's id) | trimmed name, MP profanity check, `issue_rename_city(console+0x298, extra_data, name)` |
| 7 | KEYMAP_OVERWRITE_WARNING | `KeyMap::assign_key` | `KeyMap::do_assign` |
| 8 | SAVE_OVERWRITE_WARNING | `SaveGame::save_game` | `SaveGame::save_game` |
| other | - | - | hide unless `popup_flags & 0x200`; keep result/special |
- Diplomacy itself opens no popup (proposals and answers are chat lines), so the battle windows Wire must press
  are the five above plus EndGameWin.

## Tribute: arguments and limits

- `good` = resource index 0..5 (GoodType order; 2 wealth, 3 knowledge as in buttons.md), `amount` = units (not
  lots). Offer adds to the pending deal; nothing moves until the deal executes (a pure gift executes on the
  sender's accept), and then the receiver gets `LeaderData::scale_tribute(amount)` (51 % + 7 % per Commerce
  tech, Atlas #deals).
- Limits: `LeaderOut::issue_tribute` clamps to stock minus what is already offered; `action_offer` drops an
  offer that would exceed the stock (whole, with sound 0x40); demands are unchecked and unbounded (the window
  sends 100 / 500 / 1000). No minimum; amount 0 is a no-op change that still clears both `agree`.
- The window (`IFaceDiploNeg::update_visibility` 0x00804890) lists a resource only when both may use it
  (`type_avail`) and it is not knowledge (index 3); the offer/demand buttons are enabled when the team style is
  0, 8 or 11 (alliances can change), or the two are mutual allies, or either is neutral (Team Diplomacy); so
  **in locked team styles tribute and demands go to allies only** (pseudo lines 150-215). The commands
  themselves do not check this. The "status" (declare) button is disabled under a victory timer toward an
  ally, and in locked styles unless a neutral is involved (pseudo lines 141-148).
- `clear_tributes` empties only `offers[6]` on both records (`Diplomacy::clear_offers` 0x0047DFD0);
  `clear_all` empties treaty, offers, dows and attacks (`Diplomacy::clear_all` 0x0047E030). Both first undo
  both `agree` and refund escrow.

## Wire: one-line refusals (all readable from outside)

- Any verb: replay playing (`game+0x820 & 0x10`); match decided (`& 0x40`); local `Player::flags` lacks VALID
  or has WON/DROPPED/RESIGNED/DEFEATED; `whom` == local, < 0, > 7, or `leaders[whom].leader_flags & 1 == 0`
  (else an Error::report dialog). No contact (`leaders[L].treaties[whom] & 1 == 0`): open whether the game
  refuses; the window is only reachable for met players (Live).
- offer / demand: team style not 0, 8, 11 and not mutual allies or neutral -> refuse (window enablement,
  verified); the same for treaty / propose_attack is inferred (open: the spots' enablement was not read).
  alliance: `num_allies` check happens only at execution ("only one ally allowed per nation").
- tribute: `amount > stock[good] - offers[good]` -> clamp (LeaderOut) or refuse; good 3 (knowledge) or not
  `type_avail` for both -> refuse.
- declare: already at war (`is_enemy`) -> nothing; `ScenarioData::war_blocked`; `broke_alliance` within
  `ally_to_war_delay`; teams locked; `afford_dow` (80 Wealth, Atlas #stances); `Game::war_allowed` (war only).
- accept: when our `dip[whom].agree == 1` already, `LeaderOut::issue_accept` sends reject (withdraws): use
  `CommandManager::issue_accept` to avoid the toggle, or check first.
- ping: `Console::chat_flood_protection` (5 s).

## Corrections and additions (2026-12-09, built: rondbg `diplomacy`, `order signal`, `order rename`)

Static, each checked in the disassembly; the build is in `devtools/rondbg/diplomacy.py` and agent.js "Diplomacy".

- **Cities stride (correction to "Rename city")**: the city list is `[0x00C09970 + who * 0x1C]` (cities + 0x10 + 0x1C
  per player), not `who * 4`: process_rename_city computes `esi = who * 7` and reads `[esi*4 + 0xC09970]`
  (0x009440F2..0x0094411A), as `Cities::operator[](int)` 0x0046F990 does (`citiesc + who * 0x1C`). The building's
  city index is read through its vtable +0xAC (process) or +0x3C (Options::exec), then `+0x72` (short).
- **The local leader**: `console+0x298` is `Console::who` (the leader index, pdb); `console+0x2A0` is `play` (the
  setup slot). The leader record is `leaders + console.who * 0x6EEC`; the Player flags word is read with `play`
  (`game + 0x74 + play * 0x8C`, Options::exec 0x00719D4F).
- **Flood check online only**: `Console::chat_flood_protection` 0x007CB920 returns 0 at once unless
  `gamec+0x820 & 4` (multiplayer) (0x007CB93A). So `LeaderOut::issue_ping` never refuses a signal in single player.
- **The panel's list** (IFaceDiplo::update_visibility 0x008004F0): a leader with `leader_flags & 1` shows when
  `& 2` (LEADER_ACTIVE), or the match is decided, or `defeat_type` (+0x7DC) is 6 or 7; the "who" (negotiate) button
  is enabled only when `treaties[x] & 1` and not `& 4`; the stance spot is drawn only with `treaties[x] & 1`; "who"
  blinks while `leaders[x].dip[local].agree == 1` and `game+0x844 & 8`. The window reads only your own stock
  (IFaceDiploNeg::draw_current_resources 0x00802E10).
- **do_declare_war in full order** (0x007216B0): war_blocked is read only when `gamec+0x821 & 0x10` or
  `gamec+0x822 & 2` (a scenario or campaign); a match with locked teams passes when the local leader is neutral
  (inline: `gamec+0x24 == 7` and its Player byte +0x78 == 8) or `LeaderData::is_neutral(whom)` 0x006EBAE0. Neither
  `issue_declare` nor `action_declare` checks war_blocked: a command sent past the window would declare war in a
  scenario that forbids it, so Wire checks it first.
- **A computer's demand is a proposal**: Leader::diplomacy calls `action_offer(whom, 2, -n)` (wealth) at 0x006BE83E,
  `action_respond(whom, 1)` at 0x006BE848, then sets `agendas[whom] |= 8` and `tribute_demanded[whom] = 1`
  (0x006BE84D, 0x006BE85D). `action_respond` 0x006D03C0 has one exit (`ret 8` at 0x006D1351) and first clears the
  answering leader's `tribute_demanded[whom]` and `counteroffer[whom]` (0x006D03D8, 0x006D03E0). So hooking it sees
  every proposal and answer, a computer's and a human's.
- `LeaderData::afford_dow(whom, cancel, int *short)` 0x006D5CE0 returns 1 when it can pay (and at once when either
  side is at war already, or for a cancel that is not between allies); else 0 with the short resource (-1 for
  several) in `*short`. Its price: `get_cost` of type `0x29C + whom` (war) or `0x2A4 + whom` (cancel).
- `Game::teams_locked` 0x00594880: `game+0x24` not 0, 8 or 11. `Game::war_allowed` 0x00594670: `game+0x32` (the
  no-war-until age) is 0, or the current age reached it, or a frame timer for that age (`game+0x550` against a table
  entry * 900) passed under a condition Ghidra reads from DL (not resolved here).
- `CommandManager::issue_rename_city` and `process_rename_city` check no sender: `objects[who][ox]` is dereferenced
  without a null test (0x00944102), so the building must be alive when the command runs; Wire names only its own.

## Live probes still needed

- Propose alliance to a computer (treaty 2 + accept) and read `leaders[cpu].dip[L].agree` and `diplos` over the
  next frames: confirms the agenda bit gives an answer on the next pass.
- Gift 100 food (tribute + accept) and read both stocks: confirms immediate execution and the tax.
- Press an open RESIGN popup with `vtable[0x2B0](-2)` from the frame hook: confirms the nested-loop call is safe.
