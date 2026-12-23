# Standing orders: the agent sets rules and a list of orders, the engine carries them out

Status: approved by the user on 2026-12-22; approaches 1 and 2 chosen by the user. Built in 1.3.0.

"The person" is whoever watches in the window; "the agent" is the Claude session that plays (`ron-player`).
Items marked *(my call)* were decided by the writer, not the user.

## 1. Why

The agent now plays one program at a time (docs/code-mode.md). The user finds that it saves no tokens and plays
worse, and asked for this: the agent looks at the situation, gives the engine a list of orders for units, groups and
buildings, waits, then checks what worked, what failed and why, and sends new orders; an emergency makes it change
its orders at once.

What the session logs of 2026-12-22 show (four Code Mode matches, each under 4 minutes, so small samples):

- **The player ran on Sonnet, not the chosen Haiku**, in all four. The main agent passed `model: "sonnet"` when it
  started `ron-player`, following the person's own CLAUDE.md ("name a model in every Agent call"), which was in
  each session's context. The 2026-12-12 match, before that rule existed, ran its players on Haiku.
- **The agent plays blind.** In the latest match, four programs that wait and loop on their own took 23 to 58 s each,
  about 70% of the match. Nothing that happens during a program (an attack, a message from the person) reaches the
  agent until the program ends.
- **Orders are dropped for being a little short**: a Farm at 46 of 52 timber, Written Word at 111 of 120. The agent
  has to notice and send them again.
- Each turn re-reads the whole context, so tokens follow the number of turns (GitHub issue #15).

## 2. Goals, non-goals, anti-goals

Goals:
- The agent sets its rules in its first turn; the engine keeps them for the whole match; the agent can change one
  at any time.
- A list of orders that wait for what they need (resources, a finished building, an earlier order) and end in
  "done" or "failed: why". "Failed, reason not known" is an acceptable answer.
- The agent sleeps until its time is up or something needs it, and an emergency wakes it at once.
- A good pack of ready-made rules, and rules the agent writes itself when the pack does not cover something.
- Fewer agent turns and tokens per game minute, with play at least as good.

Non-goals (this version):
- The engine reacting to an attack by itself (option C, not chosen). The pack has no such rule: an attack wakes the
  agent, which decides.
- Choosing strategy: where to found a city, whom to attack, which government. The engine says when a choice is open.
- The strategic map of Conquer the World (its battles are covered).
- Play-by-LMH (it has no orders) and games the person plays.
- Moving working Citizens from one resource to another.

Anti-goals (a failure even if it works):
- A rule that undoes what the agent just ordered, or spends what the agent is saving for.
- A way around Wire / Hybrid / LMH, Matrix Vision or You play.
- A person's message or an attack that waits for a timer.
- An engine that acts and does not say so in the window.
- An agent that writes its own rules out of habit where a ready-made one would do.

## 3. Approaches considered

1. **Ready-made rules in the engine (chosen).** A fixed menu; the agent picks and fills in numbers. Short to send,
   hard to get wrong, each rule tested and able to say why it is stuck. Cost: a new kind of rule needs a new version.
2. **Rules the agent writes as small programs (chosen, as the fallback).** Any rule is possible. Cost: tokens to
   write and fix code. So it is bounded (section 7) and used only when neither the pack nor a listed order will do.
3. **The game's own automation only** (endless queue, auto-explore, gather points). Least to build, but few rules and
   no reports; the endless queue stops when food runs short and nothing restarts it. Not chosen; the rules use
   auto-explore and gather points where they work.

## 4. The tool: `plan`

One new tool in `mcp_tools.TOOLS`, op `plan`, plain JSON arguments. It is the agent's normal turn.

It is a sixth MCP tool in Code Mode, not only a function inside `run_code` *(my call)*: the agent then needs no
TypeScript for normal play and reads `api_reference` only before its first `run_code`. Programs can call it too, as
`order.plan({...})`. In the classic toolset it is a tool like the others.

| Argument | Meaning |
|---|---|
| `rules` | Rules to add or change, each `{rule, ...its settings}`. Same name: the new settings replace the old. |
| `orders` | Orders to add at the end of the list (section 5). |
| `drop` | Names of rules and numbers of orders to remove (`["caravans", 4]`); `"orders"` empties the list. |
| `undo` | `true`: dropped orders under way are also taken back in the game (below, "Dropping and holding"). |
| `first` | Order numbers to move to the front. |
| `hold` | `true`: the engine carries out nothing until `false`. |
| `handshake` | `{every: 60, intro: true}`: the first call of every player (below, "The handshake"). `every`: the sync times, in game seconds (default 60, 10 to 300). `intro`: the answer also brings what a fresh player reads first. |
| `sync` | `{every: 30}`: other sync times from now on. |
| `now` | `true`: the report as it stands, at once, without waiting for the sync time. |
| `resync` | `true`: read everything again from the game and give the full report (below, "Resynchronizing"). |
| `reply`, `to`, `check` | The answer to the person, as the tool `reply` gives it (its `text`, `to`, `check`): it shows in the feed and the message, or the play check, counts as answered. |
| `lesson` | One line that is kept for every match, at the end of the lessons in the agent's `ronplay.md`. |
| `notes` | What the next player of this match must know (800 characters; they replace the last). |

Every tool call makes the agent read its whole context once more, so what it says beside its orders goes in the same call:

- `reply` goes in first, then `lesson`, then `notes`, then the rest of the call. A `check` with no play check to answer,
  or a `to` that is no number, refuses the whole call before anything goes in. A `to` that names no message of the person's
  refuses nothing: the text is shown without a number (`reply shown without a number: no message #11 from the user`), so a
  slip costs no turn.
- They go in once, before the call's first slice, whatever becomes of its orders. The answer begins with a line for each:
  `reply shown`; `lesson kept: ...` or `lesson not kept: WHY`; `notes kept` or `notes not kept: WHY`. When the orders did not
  go in, it says `nothing else of this call went in`.
- `notes` belong to the match, not to its runner: a second handshake keeps them, another match has none. A call with `notes`
  and nothing else is a turn like `plan({})` and sleeps until the report; only a player the engine asked to hand over
  (`HANDOVER: ...`) is answered at once, so that it can end. (In a live match a third of a player's calls were notes alone,
  each a reply that read its whole context for one line.)
- The MCP server adds the hidden argument `guides`, the folder of the agent's guides, for `lesson` and `intro`: it runs in the
  agent's folder, the engine does not. Without it the engine looks for the folder itself (`guides.folder`).
- The tool's description and its arguments' texts are read again each turn, so each fact stands in one of the two only: what an
  argument means is in the schema (`plantool.py`).

### The handshake

The agent starts by shaking hands with the engine (user; what it holds is my call). `plan({handshake: {every: 60}})` says
"I play this match, and I expect a report every 60 s". The engine answers when the match plays (it waits up to 180 s while
one loads), so the agent needs no other read to begin:

```
HANDSHAKE: ready. You are player 1, Agent Smith (Americans), team 1. Wire, Matrix Vision off
sync every 60 s: the first report at 1:00
rules you can set: citizens work scholars caravans merchants ... (settings: api_reference({name: "plan"}))
```

and then the full report ("Resynchronizing" below): the own cities, buildings, units and ids, and the rules and orders
already there. The agent's rules and first orders may go in with the handshake, or in the next call.

With `intro: true` these blocks stand between those lines and the full report, each under its own first line, so a fresh player
starts with one call (`planbrief.py`):

| First line | What follows |
|---|---|
| `NOTES from the player before you:` | the last `notes` of this match, as they were before this call |
| `LESSONS (the person's rules, above yours):` | the lessons in `ronplay.md` |
| `GUIDE nation Americans:` | the strategy guide's section on the player's nation |
| `GUIDE opening:` | its section on the opening, while the match is younger than 5:00 |
| `API for run_code (...):` | the play functions of Code Mode in a short line each; the rest with `api_reference()` |

A block with nothing in it, or whose file cannot be read, is left out. The run's timeline gets the report without them.

- **Before a handshake `plan` carries out nothing**; it answers `NO HANDSHAKE: call plan({handshake: {every: 60}}) first`.
- **It belongs to one match and one engine.** A new match, a restart or an engine that started again ends it: a sleeping
  call returns at once with `HANDSHAKE ENDED: a new match started; the rules and orders are gone` (or `the game ended`,
  `the match is over`, `the engine started again`), and the agent shakes hands again.
- **A fresh player after a handover shakes hands too.** The rules, the orders and the clock of the match stay; its `every`
  replaces the old one.
- When the engine cannot be ready it says why in place of `ready`: no match, the person plays (You play), Play-by-LMH, the
  person's Hold, a seed sweep, a message of the person not answered yet (then nothing of the call went in).

### Sync times

The agent says once, in the handshake, when it expects reports (user; the mechanism is my call). From then
on both sides know the times (1:00, 2:00, 3:00 ... for `{every: 60}` in a handshake at 0:00), and the engine never has
to be asked:

1. The engine works all the time: each second it adds what happened to the report under way.
2. At each sync time it publishes the report: finished, numbered, and kept in the engine's memory (user: RAM, not a
   file). An emergency publishes one early (section 8), and the next sync time is then `every` after that one: after an
   early report at 3:56 the one of 4:00 comes at 4:56, and the later ones at 5:56, 6:56. So no report at a sync time
   follows another by less than `every`. Without an early one the times stay on their grid, except in a quiet stretch
   (below).
3. The agent, done with its changes, calls `plan({})`. The call sleeps until the next report is published and gives
   its text. If it is there already, because the agent was still thinking at the sync time, it comes at once. If
   the agent missed more than one, it gets them joined as one, so nothing is lost.
4. **No report in time means out of sync.** Then the call gives, instead of a report, `OUT OF SYNC: report 15 was due at
   4:00; the last is 14, from 3:00`, with the cause when known (the game stopped answering, the runner stopped). The
   agent answers with `resync`.

Every report that goes out between the sync times counts as an early one: a wake's, the one a message of the person's
brings, `now`, `resync`, and the full report that ends the handshake. The handshake's line names the time that holds
after its own report (a handshake at 3:58 says `the next report at 4:58`), and `sync` counts from the call. The play
check keeps its own times (docs/play-check.md): with something broken it is a wake like the others.

**The quiet sync.** An on-time report that the agent answers with nothing for the plan puts the next one off. Each reply
costs the player its whole context, and in a live match about a third of them were `plan({})` after a report that needed
nothing; what is urgent ends the sleep early anyway, so the on-time report is only the chance to plan ahead.

- The next sync time is then the answered report's time + `every` x 2, and x 3 from the second such answer in a row on
  (`every: 60`: 120 s, then 180 s), never more than 300 s.
- Nothing for the plan: no `rules`, `orders`, `drop`, `first`, `hold`, `sync`, `now`, `resync` or `handshake`. `reply`,
  `check`, `lesson` and `notes` do not count as something. A report whose call was lost on its way was not answered.
- It ends with a call that brings something for the plan, with an order the agent gives outside `plan` (a program's
  `order.order`, an army order), with any early report (every wake), a handshake, a resync, a new match and other
  sync times. The next sync time is then `every` after the last report again; when that has passed,
  the report comes at once.
- A report after such a gap says so in its first line: `REPORT 14, 9:23 to 11:23, quiet: every 120 s until something
  happens or you give orders`.
- Wakes and the play check keep their own times, and `now` still gives the report at once: nothing urgent waits longer.

How "in time" is judged: game time can pause or change speed, so the runner also stamps, every second of wall time and
on pause too, the frame, the last report's number and when the next is due. The report counts as missing when that stamp
is over 5 s old, or when the frame is over 3 game seconds past the sync time and no report is there. Two watchers, so that
nothing that hangs can also silence the alarm:
- the engine's thread that serves the call judges the stamp: it sees a stopped runner or a game that does not answer;
- the **MCP server**, a process of its own, asks the engine in slices of a few seconds: when the engine itself does not
  answer, it gives the `OUT OF SYNC` line.

Why one call that sleeps and then hands the report over: an agent has no clock and cannot wake itself, and waking first
and fetching after would cost one more turn each time.

**What is kept.** The engine keeps the reports not handed over yet, and the last 20, in memory. A report whose call was
cancelled on its way to the agent is given again with the next call, and so is the line that ends the handshake; one that
arrived never is (`planops.py` says how the calls are numbered for it). The match's recording
stays as it is (user): every order the engine sends, from the list or a rule, goes into it as the agent's orders do today,
marked with its order number or rule. Each report's text, `OUT OF SYNC` lines included, also goes into the run's timeline
with the time it was handed over (user), so a review can tell what the agent had been told from what it then did. The
agent never reads it back. If the
engine itself is restarted, its memory is gone, rules and orders with it: the next call says `HANDSHAKE ENDED`, and the
agent shakes hands and sends its rules again.

Everything is optional. Changes are checked first: a bad entry is refused with
its reason, and the good ones still go in. Changes apply before the sleep starts.

A call may outlast the client's own limit at slow game speeds: the sleep also ends after 300 s of wall time, and the
tool's timeout is set above that.

### The report

```
REPORT 14, 3:11 to 3:41, early: Washington under attack (2 Hoplites, seen) at (44, 228)
3:41 Classical Age | Science 2, Commerce 1, Civic 1, Military 0 | food 120 (+70) timber 46 (+55) wealth 210 (+20) | pop 24/50, 2 idle | 2 cities | army 6
kept back: 180 food for Medieval Age (rule research)
orders: 7 done: Market in Washington | 8 waiting: Farm, short 6 timber | 9 failed: Barracks, site blocked (3 spots tried)
rules: citizens 18 of 30 | upgrades stuck: no Temple yet | 6 more running
built: Farm #2011, Library #2014 | trained: 4 Citizens | researched: Science 2 | lost: Citizen #12
Citizens 2: 2 idle
idle Citizens 2: #14 at (44, 61), no free work | #15 at (45, 61), no free work
idle Scouts 1: #0 at (70, 88)
army 6: 5 Hoplites near Washington, guarding
nothing queued: Barracks #2016
```

- First its number, the time it covers and why it came early if it did, then one line of state, the claims (section 6), what changed in the list since the last report,
  the rules with something to say, what was built, trained, researched and lost, the roster ("Who does what"), and the
  production buildings with an empty queue; with the rule `army` at its number only the docks, for the others are empty
  as they should be.
- A Citizen or a Merchant that a rule or an order was given work for in the tick of the report counts as moving, not as idle, though
  the match was read just before: "idle" is who needs an order.
- At most 1,500 characters *(my call)*; what is cut is counted. Unchanged orders and rules are only counted.
- A line of the roster (a city's, `Citizens`, `idle Citizens` and each other idle class, `army`, `others`) that is word for word as the last report left it
  is not written again; one line names them all: `as before: Citizens, Washington, Portland, idle Citizens, army`. A line that is
  neither written nor named has nothing to tell any more: no idle units of that class, nobody at work in that city. A line the limit
  cut counts as not told and is written the next time. The state line, `kept back`, `orders`, `rules`, what was built
  or lost, attacks and failures are always written. After a full report (a handshake, a resync) the next report writes every
  line, since a player that has just taken over has read only the full one.
- Each report starts where the last one ended, so nothing is told twice or left out.
- It is made from what the runner already has: publishing reads nothing from the game.
- The person's messages, game notices and the board's lines follow, as on every reply. While a plan runs, a `plan`
  answer leaves out the game notices that its reports tell themselves: a unit created, a building completed and its
  bonus (`University: +25 Knowledge`), a research completed, and `Our city of X is under attack by Y!`
  (`gametext.REPORT_TELLS`). Any other notice stays, such as ruins, plunder, a raid, a Wonder, the population limit;
  the feed and the `notices` tool have them all.

### Resynchronizing

The agent calls for it after `OUT OF SYNC`, and also when its own picture has drifted from the game: an order for a unit
that does not exist, a gap in the report numbers, a report that does not fit what it expects. It calls `plan({resync: true})`. The engine then drops what it had worked out, reads the match again, checks
every open order and rule against it, and gives the **full report**: every rule with its settings, every open order, all
own cities, buildings and units by type with ids, and what the check changed ("order 8 was already done"). Rules and
orders stay; the next report comes `every` after this one. At most 6,000 characters *(my call)*. The handshake's answer ends with it too.

If the runner had stopped, `resync` starts it again. If the game does not answer, it says so, and the agent follows its
rule for a game that stops answering.

The engine resynchronizes by itself, without a full report, when events were lost (the ring overflowed) or the game was
read incompletely; the next report says so in one line *(my call)*.

## 5. The order list

An entry takes the fields of `order.order` or, with `army: true`, of `order.army`, plus:

| Field | Meaning |
|---|---|
| `after` | The number of an order that must be done first; `"last"` is the entry before it. |
| `within` | Give up when it has not started after this many game seconds. Without it an order waits up to 600 s for its price and 120 s for anything else. For a `collect`: when it is not done by then, with no limit of its own. Time spent waiting on `after`, and time on hold, does not count. |

A `research` of a line's name (`Commerce`) becomes one of its next level that no other open order names; `Commerce 2`
names a level.

Numbers run through the match (1, 2, 3 ...). Independent orders do not wait for each other.

A `build` with `city` and `count: 5` goes in as five orders, up to 10; the next order's `after: "last"` waits for the
fifth. With a tile, `count` is the number of Citizens. A `build` that names no Citizens takes up to 4 idle ones for a
Woodcutter's Camp or a Mine, 1 for a Farm, else 1 to 2; with nobody idle at most 2 who work: who builds a gathering building works there next.

**States:** waiting, under way, done, failed, dropped.

**Waiting, tried again** as the state changes: too few resources, the queue full, the building unfinished, the
population limit, the turn's command package full, and research the type needs first: the order says which
(`needs Barter (Commerce 1); you have Commerce 0`). While that research is `on its way` (under way, or wanted by a rule or
another open order) it waits up to 600 s, as for its price. **Failed at once:** a refusal that time does not change (unknown
name, not to be had by your nation, at the city limit, not at war, not yours). A `build` with `city` whose spot turns out blocked
tries the next spot, up to 3; a unit-production building (Barracks, Stable, Siege Factory ...) goes just outside the
city's circle, as the rule `buildings` puts it, any other inside. An order the game drops without a word
("the engine: nothing") is tried once more,
then fails with "the game did nothing, reason not known".

An order for what is there already is done at once: a technology you have, or a building the city has one of and takes
no second. While that building is still going up the order waits for it.

**Done** means the thing happened, not that it was sent:

| Verb | Done when |
|---|---|
| `build` | the building is finished |
| `train` | the last unit has come out |
| `research` | the technology is in |
| `move`, `attack` on a tile | most of the units still alive are within 5 tiles, or stand there with no order |
| `attack` on a target | the target is destroyed or taken |
| `garrison` | the units are inside |
| `collect` | the stock holds the amounts and 10% more, all at once |
| others | the engine's own outcome line says it took effect |

`within` ends only the waiting. Once under way, an order ends by being done or by failing, however long it takes, with
one limit: a `move`, `attack` or `garrison` whose units have not come closer to the target for 30 game seconds fails with
"stopped short at (x, y)" *(my call)*. Units that fight count as under way, from a distance or on the way.

An order that nobody carries out any more ends too, so that its units are free again: once all its units have stood
idle for 30 game seconds, an `attack` whose target is not in sight fails with "the target is out of sight", and a `build`
whose site nobody builds with "left unfinished".

An order under way fails when what carries it out is gone: the builders died, the building was lost, the research was
cancelled. `build` without `ids` takes 1 to 2 Citizens, chosen
as "Who does what" below says *(my call)*.

**Which building** *(my call)*. `train` and `research` need no `ids`: the engine takes a finished building of yours whose
own buttons offer the thing, the one with the shortest queue (for `train` with a `count`, one building queues them all).
With none that offers it the order waits, and says so. If that building is lost before the thing is done, the order goes
back to waiting and takes the next one that offers it; the report says so. An order that names its building fails
instead, since the agent chose that one.

**A wonder race** *(my call)*. Several nations may build the same wonder; the first to finish it keeps it, and the game
then removes every other site and pays its whole price back. The order fails with that reason ("the Greeks finished
Pyramids first; its price came back"), not as a lost building, and is not sent again. A wait for a wonder that someone
completed fails the same way. No rule builds a wonder. A rival that starts the wonder you are building wakes the agent
soon and says so by name; whether to send more Citizens, cancel, attack the site or go on is the agent's to decide.

The game shows every player how far each started wonder is, its owner and percent, whether its site is in sight or not
(the statistics overlay's Wonders page; user). So the view reads it with Matrix Vision off too. While you build a wonder
that a rival builds too, every report has a line with both percents and, once two readings give a pace, when each will be
finished, and what more Citizens would change:

```
wonder race: Pyramids #2031, you 40% with 3 Citizens (done about 14:20; with 6 13:35; with 10 13:15) | Greeks 55% (about 13:50)
```

So the agent can judge whether the Citizens are worth taking from their work (user). The engine can say it because each
further builder adds less: the first counts 1, the second 1/2, the third 1/3 and so on. A site under attack is built at a
quarter of the speed. The agent is woken once more when the rival's pace becomes the faster one.

**Adding Citizens to a site, and cancelling it** (user; the form is my call). For any building, not only a wonder:
- `{verb: "build", target: 2031, count: 3}` sends three more Citizens to a site already there: chosen as
  "Who does what" below says; `ids` names them instead. It is done when the building is finished. `order.order` takes the same form with
  `ids`. It sends what a click on an unfinished building sends; the order `repair` does nothing for one today, and does
  the same as this from now on.
- `drop` with `undo: true` on the `build` that placed a site not finished yet cancels the site too, and the game pays back
  the part not built. On a `build` with `target` it only halts the Citizens that order sent; the site stays *(my call)*.
  `order.order({verb: "disband", ids})` cancels any site by its id.
- The report says what came back, and the Citizens that are free again stand under `idle` (the rule `work` takes them).

**Pausing and cancelling a building** (user: two plain decisions). Both name the site, for any unfinished building of
yours, and need no units:
- `{verb: "pause-build", target: 2031}` stops the work there and leaves the site: every Citizen of yours building it
  halts and is free. Done when nobody builds it. The site keeps what was built, for nothing wears it off; only an
  enemy's hits do (`Object::take_damage` takes from `job_counter`, which decides when it is finished). So `{verb: "build", target: 2031, ...}` goes on from there,
  and ends the pause. The rules send nobody to a paused site and do not wait for it.
- The game itself sends an idle Citizen, and one who has just finished a building, to an unfinished site in range
  (`Unit::think_peasant`, `Unit::build_done`). So the engine keeps a paused site under watch: whoever turns up there
  without an order of yours for it gets a free place at a farm, camp or mine, or is halted where there is none, at most
  once in 3 game seconds a site and as long as the pause lasts *(my call)*. That wakes nobody, and a hold stops it. A
  click in the game itself is not told from the game's own doing; only an order ends the pause.
- `{verb: "cancel-build", target: 2031}` removes the site at once; the game pays back the part not built. Done when it
  is gone; the report gives the percent. No rule puts the same type up again in that city (a Senate: in the nation;
  `work`: on that tile), nor after a `drop` with `undo`, until you order one there or send that rule anew. Repairing
  a finished one is no such order. Both hold for a rule of your own too: its order is left out, and its word says why.
- An order of the list that was building the site ends as dropped, "paused at 45%" or "cancelled at 45%", and wakes
  nobody. A finished building is refused by both, so neither can raze one.
- Which of the two is the agent's judgement: pause what it will want later, cancel when it needs the resources back or
  the building is not wanted any more. To move the builders:
  `[{verb: "pause-build", target: 2031}, {verb: "build", target: 2040, take: {count: 3}, after: "last"}]`.
- Every report lists the sites nobody builds, with their percent, until they go on or are gone:
  `unfinished: Granary #2031 45%, paused | Temple #2044 10%, nobody builds it`. It wakes nobody. Nor does a rival that
  gets ahead of a wonder you paused; the race line then says "you 40%, paused".

**Collecting for an order: the goal** (user; the numbers are my calls). An order that only lacks resources is not left to
wait: the engine sets itself the goal of getting them, and sends the order by itself when they are there.
- **When:** the present income would take over 60 game seconds to bring what is missing, or brings none; or the order
  has lacked it for 60 game seconds, whatever the income says.
- **How much:** the price, plus a margin of 10% of what was missing of each resource when the goal began. The order goes
  out when price and margin are both there (user), and both are kept back from the rules until then. When only the
  margin cannot be had, or the time is over, the bare price will do. Several goals add up, served in the order of the list.
- **A goal is a level of the national stock,** never "this much more" (user): each second it is compared with the stock
  as it is then. What is spent meanwhile has to come in again, and what orders before it keep back does not count.
- **Everything else goes on** (user): other orders, before it or after, go out when what is not kept back pays for them,
  and the rules work on.
- **Growth is not stopped** (user). While a goal has more than 15 game seconds to go (user) at the income seen, the rules
  that give Citizens work (`citizens`, `work`, `cities`, `buildings`) may spend what it is collecting, for an order as for
  a `collect`, and so may the goal's own gathering buildings. In the last 15 s all of it is kept back, so that it ends; it
  stays so until the time left passes 30 s. The same holds for what the rule `research` saves up for a technology or an
  age. Before a deadline (`within`, or the last 300 s of the 600 s for a price) all is
  kept back too, from when the time left is no more than the goal still needs at the income seen, plus 30 s, until it is
  90 s more than that; what does not come in at all is not counted there. What a finished
  `collect` saved, and the price of an order that needs no goal, growth may never spend.
- **Market:** with a finished Market that trades, it buys what is missing with wealth nobody has spoken for. When wealth
  is what is missing it sells what is over: a resource no goal seeks, of which 100 stay after the sale and after
  everything kept back. One lot in 10 game seconds, shared with the rule `trade`, which sells nothing a goal seeks. Not
  over twice the first price. What a rule saves for and lacks (the next age under `research`) is not over, nor is it
  for 60 s after: it is not sold, and its gatherers stay. Only when nobody gathers what a goal seeks and nothing else
  brings it, up to 2 Citizens come from there too, never the last 2 of a resource.
- **Workers:** the free places for that resource are filled (farms for food, camps for timber, mines for metal): idle
  Citizens first, then gatherers of the resource there is most of that no goal seeks, at most half of those. With no
  free place, one more building at a time is put up as the rule `work` would, unless the income brings the rest within
  60 s. Its price is kept back from the rules until it is there, and may come out of what later orders keep back
  (`80 timber for a Mine, to collect metal`). No rule takes a builder from what a goal seeks while there are others.
  Citizens it moved go back to a free place of what they gathered when the goal ends; with none for 30 s they stay.
  A goal outlasts 10 s in which its order waits for something else, such as the population limit.
  For knowledge it fills the Universities, for wealth the Caravans, as those rules do. Nobody goes near an enemy soldier
  or to a paused site, and no building goes up where the agent cancelled one, as with the rule `work`. Builders,
  fighters and Citizens an order holds stay.
- **Technologies:** what the Granary (food), Lumber Mill (timber) and Smelter (metal) still offer in this age is
  bought, when its price takes nothing that a goal seeks and nothing kept back.
- **No way:** when none of these can bring a missing resource (no income, nothing to buy it with, no place and no site)
  for 30 game seconds, the order fails at once and says why: "no way to get metal: no Market, no Mine and no site for
  one". Otherwise the 600 s, or the order's own `within`, still end it.
- It works with every rule off, and does not send what a rule has already sent. A rule's own settings hold for it too
  (`trade`: `buy_below`; `upgrades`: `skip`; `scholars`: `per`). A hold stops it like everything else. A fault in it
  switches it off and wakes the agent once; the Citizens it moved go back, and the orders wait as they would without it.
- **The report** has one line, and it wakes nobody. "So far" is the stock now, so it can also go down:
  `goal: 220 metal for Barracks (order 8), 140 so far, about 1:10 | buying at the Market | 3 Citizens moved from wood`.

**Collecting ahead of need: `collect`** (user). `{verb: "collect", amounts: {metal: 300, timber: 200}}` starts a goal at
once, with no order that lacks anything, by the same means and with the same 10%:
- The amounts are a level of the stock: with 100 metal there, 300 ends at 330 in stock, not at 430, and with 330 there it
  is done at once. If 100 is spent on the way, that comes in again first.
- It is under way while it collects, and what it has is kept back from the rules as a waiting order's price is. Done
  when all of it is in stock at once, free of what orders before it keep back.
- What it saved stays kept back for the next order with `after` it, until that one has gone out, so neither a rule nor
  another order takes it in between, whatever that one still lacks; what that one does not need passes to the next with
  the same `after` *(my call)*. If a direct order spends it, it is gone, and the next order gets a goal like any other:
  `[{verb: "collect", amounts: {metal: 300}}, {verb: "build", type: "Barracks", city: "Boston", after: "last"}]`.
- `within` is the time to be done in; when it is over the bare amounts will do, else it fails. Without it there is no
  limit while something can still come in. It fails early with the same "no way to get ...". `drop` ends it and frees
  what it kept.
- Refused at once: an unknown resource, an amount not above 0, no `amounts`, and `ids` or `take`.
- The report: `goal: 330 metal, 140 so far, about 2:10 (order 9)`.

**When something else takes the units** *(my calls)*. A direct order, or a later order from the list, to units or a
builder of an order under way ends that order as failed, "replaced by a direct order" or "replaced by 12". It is never
sent again, so the list cannot undo a fight order. The book knows because every order passes through it: `op_order` and
`op_army` report the ids they were sent for. If only some of the units were taken, the order goes on with the rest. An
order that still waits keeps its named units and takes them when it starts. A direct order to a building only adds to its
queue and replaces nothing.

**Dropping and holding** *(my calls)*. `drop` forgets the order and leaves the game as it is: what is queued or building
goes on. With `undo: true` the engine also halts the units that still carry it out, and takes its units or research out of
the queue for the refund; for this the book keeps, for each `train` and `research`, the building and how many it queued.
Only entries of the order's own type go, the newest first. A queue that cannot be read, or holds fewer of them than the
order still has there, is left alone, and the report says so. A
building not finished is cancelled, for the price of the part not built; a finished one stays. `hold` sends nothing new, stops the clock of `within`, and lets what is under way finish.

### Who does what: the roster

The engine knows of each own unit what it does, where and for how long (user), read from the game's own order of the unit:
- **Citizens:** gathering at a building (farming, wood, mining and so on), building or repairing one, walking to it,
  inside a building, idle. With the building, its city, and the tile.
- **Military:** standing, moving to a tile, attacking a target, guarding, inside a building; with the nearest own city
  and how many are hurt.

**What the agent sees** is grouped, since a line for each unit costs too much. `units.roster({city, job, id})` gives it, all
arguments optional: without one the groups with their ids, for a city, a job or one unit a line each.

```
Citizens 18: 15 gathering, 2 building, 1 idle
Washington: Farms 6 of 10 (#14 15 16 20 21 22) | Wood 4 of 5 (#23 24 25 26) | building Temple #2040 (#30 31)
Boston: Mine 5 of 5 (#33 34 35 36 37)
idle Citizens 1: #12 at (24, 58), nearest free work: Farm #2011 in Washington
army 12: 8 Hoplites near Boston, 2 hurt, moving to (60, 90) (#50 51 ...) | 4 Bowmen inside Fort #2050 (#60 61 62 63)
```

**Idle units** (user: the agent can always tell them, each class apart). Every idle unit stands in the line of its class, in
this order; a class with none has no line:

```
idle Citizens 2: #12 at (24, 58), nearest free work: Farm #2011 in Washington | #13 at (25, 58), no free work
idle Merchants 2: #1 at (181, 212) | #2 at (182, 212); free: Spice (218, 226), Cotton (201, 189)
idle Scouts 1: #9 at (40, 52)
idle military 5: 3 Hoplites near Edam (#31 32 33) | 2 Bowmen near Edam (#40 41)
idle ships 2: 2 Triremes near Edam (#50 51)
idle aircraft 1: 1 Biplane near Edam (#60)
idle others 1: Scholar #6 at (10, 10)
```

- `free:` names the rare resources in your territory that no Merchant stands at or walks to. A Merchant within 3 tiles of
  one is at work there, though the game shows it with no order: it stands in the `army` or `others` line as `on Spice`.
- A builder with nothing to build is not idle, and neither is a unit inside a building.
- The `army` line counts all military units, armed Merchants and Scouts among them, and lists only those that are not idle;
  with all of them idle it says `army 7: all idle`.
- `units.roster({job: "idle"})` gives these lines alone.

The report has the same without the ids of those at work, only the counts; idle ones keep theirs *(my call)*. The full
report has it with ids. Ids are the game's own, as orders use them. The game gives a dead unit's number to a new one
later, so the engine tells the two apart by its own watch and an order never passes to the new unit.

**Orders by description** (user). Wherever an order takes `ids`, in the list, in `order.order` and in `order.army`, it
takes `take` instead:

```
{verb: "build", target: 2031, take: {count: 3, job: "wood", city: "Washington"}}
{army: true, order: "attack-to", x: 60, y: 90, take: {type: "Hoplites", near: "Boston"}}
```

`job`, `city`, `type`, `near` and `count` are all optional. **Who is taken,** in this order (user): the nearest idle one,
then any other idle one, then those who gather the resource there is most of and no order is short of, the nearest
first, then the other gatherers, the nearest first. Citizens who build or repair stay, unless the order names that job or
their ids. Units held by the list or commanded directly in the last 30 s stay too. The rules and `build` without `ids`
choose the same way.

`job` takes what the roster shows, `city` is the city a unit's roster line stands under and `near` the city it stands
nearest; both are your own city names. Without `type` or `job`, a fight order (`attack`, `patrol`, `guard`, an army
order) and any order that is not Citizens' work takes military units; `build`, `gather` and `repair` take Citizens.
Without `count`, move, attack and army orders take all that fit; `gather` as many as the building has free room for, 1
when that is not known; `repair` 1; a build up to 2 idle Citizens, else 2 gatherers, and 1 for a site already there. The
ids named by orders that can start now are left to them, and an id the game refused is not picked again for that order. Orders that take no units (`train`, `research` ...) and `disband` refuse `take`. A unit inside a building is
taken only by `come-out`: a move given to it goes to the building (static, not run), so it has to come out first.

The reply and the report say who was taken and what it leaves: `took #23 24 25 from wood in Washington (now 1 of 5)`. With
fewer than asked for, it sends those and says so; with none the order waits.

## 6. The rules

### How rules, the list and direct orders share the match

- **Resources.** The first claim is the list's, from the top; then the rules', in the order the agent sent them. An
  order claims its price only when money is the one thing it waits for; one that also waits on `after`, the population
  limit, a full queue or an unfinished building claims nothing, so a `train` stuck at the limit cannot starve the
  Military research that raises it. What is claimed, nothing later may spend. A rule claims only if it saves
  (`work`, `research` and `pop-cap` do; the others buy when what is left covers it). So `work` comes before `citizens`
  in the opening: a place for the Citizens there are goes before one more Citizen. Growth may spend what a goal still collects
  (section 5). `keep: {food: 100}` on the rule `budget`
  holds back an amount from all rules, but not from the list. An expired order gives its claim back.
- **Units.** A rule never takes a unit that an order from the list is using, or that the agent ordered directly in the
  last 30 game seconds. The one exception is `defend`: a city under attack comes before any plan, so it takes soldiers
  from the list's orders too, and it runs before the list, so its soldiers are paid first. While they defend, the list
  and the other rules cannot have them.
- **Builders.** With the rule `builders` on, whatever has to be built or repaired, by the list or by a rule, goes to
  builders: those of the city it is in, else others who are free, else idle Citizens. It never goes to one who gathers;
  with all of them busy the order waits. Orders with `ids` or a `take` of your own still take whom you name. Without
  the rule, Citizens at work are taken when nobody is idle.
- **Direct orders** (`order.order`, `order.army`) still work, for a fight; they go out at once and ignore claims.
- **Buying ahead.** Rules queue at most 2 units a building, so little money sits in queues.

### The pack

Every rule has defaults, so `{rule: "caravans"}` is enough. Sources: the person's lessons and tips in
`agent/ronplay.md`, and the play check (docs/play-check.md).

| Rule | Settings (default) | What it does |
|---|---|---|
| `defend` | none | Finds the army that attacks a city or a building of yours, and attacks it until it is gone and the city has been quiet for 15 s. See "Defending" below. |
| `focus` | none | In an attack-move of yours, up to 8 soldiers within 12 tiles of an enemy general, hero or Supply Wagon go for it first, then on to where they were sent. |
| `builders` | `per` (2) | That many Citizens a city only build and repair, as the group `builders-CITY`. See "Builders" below. |
| `recover` | none | Citizens hiding in a city's buildings come out once no enemy soldier has been near for 10 s: the all clear, or an order to each where no alarm was raised. |
| `citizens` | `to` (30) | Trains Citizens at the City Centers up to that number, spread over the cities; the builders come on top. A city with free places or damage and fewer than 4 Citizens near gets new ones first, over `to` as well. Waits while 3 are idle: they need places first. With all of them trained and room for 5 more under the population limit, its word says that a higher `to` trains more. |
| `work` | `share` (food 3, timber 3, metal 2), `farms` (5 a city), `camps` (2 a city) | Plans for all idle Citizens at once: each to a free place at a farm, camp or mine, by share; those left over to a site with room for more (4 at a camp or mine), else to new ones inside a city's circle, as many at once as there are Citizens and money for. Saves up for the places still missing. It sends nobody to a place with an enemy soldier in sight within 8 tiles. |
| `cities` | none | One more city as soon as the game allows it, one at a time, at the best spot round yours: a forest, a mountain, open ground for Farms, not far off. Up to 4 idle Citizens build it, or 2 from their work. Keeps its price back when it is 30 s away or less. Your own order for a city goes first. |
| `scholars` | `per` (7) | Fills each University. |
| `caravans` | none | Keeps Caravans at the HUD's maximum. |
| `merchants` | none | One Merchant on each rare resource in your territory that the player knows of. The nearest idle Merchant is sent to its tile, where it sets itself up; only with none idle is one trained at a Market, never more Merchants than resources. A resource a Merchant was sent to 3 times without getting there is given up for it, and the rule says so. |
| `trade` | `sell_above`, `buy_below` (none: must be set) | At the Market, sells a surplus and buys what is short, one lot at a time. Both settings are {resource: amount}, e.g. `sell_above: {timber: 500}`, `buy_below: {food: 100}`. It buys at the price the Market shows, and stops buying a resource while a lot costs over twice what it first cost. A Market stands from Commerce 1, but buying and selling needs Commerce 2 (Coinage): until then the rule waits and its word says so. |
| `budget` | `keep` (none) | The amounts all rules leave alone. |
| `buildings` | `types` in order (Market, Temple, Library, University, then what the city lacks), `cities` (all) | One of each in every city. Skips a Granary, Lumber Mill or Smelter where the city has nothing for it. Unit-production buildings go just outside the city's circle. |
| `towers` | `per` (1) | Towers for each city. |
| `repair` | none | Repairs damaged buildings with no enemy soldier near, City Centers first with up to 4 Citizens, those who gather near it among them; the others with one each. Without builders at most 2 at a time, and one who gathers is called only to a building under 75% of its hit points. |
| `research` | `order` (science, commerce, civic, military), `ages` (true) | Researches the next level of each line in turn, and the next age as soon as it is offered (the first one after level 1 of Science, Commerce and Civic). Saves up. `order` also takes names of single technologies. |
| `upgrades` | `skip` (none) | Buys the upgrades that finished buildings offer, after each age. Never picks a government: that wakes the agent. |
| `pop-cap` | `margin` (8) | Researches Military when the population is within that many of the limit. Saves up. |
| `army` | `mix` (must be set, e.g. `{"Hoplites": 2, "Bowmen": 1}`), `to` (12, and 6 more in each later age), `rally`, `group` | Trains to that size and mix; new units gather at the rally point and join the named group. |
| `scout` | none | Keeps a Scout on auto-explore; trains another when it dies. |

**Defending.** `defend` keeps one fight for each city in trouble.

- *Who attacks:* enemy soldiers on land near a city or a building of yours, whoever hits one from farther away
  (artillery outranges a city), and those within 6 tiles of them. Aircraft, ships, Scouts and civilians are not chased. They are
  followed up to 30 tiles past the city's circle; one out of sight is looked for where it was last seen for 10 s.
- *Who defends:* every free soldier within 25 tiles, and from farther away the nearest until there are two for each
  attacker, 6 at least; those under an order come last. They are the group `defend-CITY` and go back to their old
  group afterwards. Scouts, garrisons and anti-aircraft units stay out of it.
- *Whom they attack:* artillery first, then generals and Supply Wagons, then the rest, 6 soldiers to a target. They
  keep their target until it is dead. In an attack of yours generals and Supply Wagons come first (`focus`).
- *More soldiers:* too few of them, and the 4 Barracks, Stables and Auto Plants nearest the fight train more: heavy
  infantry against cavalry and tanks, light infantry against foot, and the costliest unit that is unlocked at a Stable or Auto Plant.
- *The Citizens:* 3 enemy soldiers inside the city's circle, and it sounds the alarm once; `recover` ends it.
- The word reads `Boston: 5 of yours against 12`. The agent is woken with `Boston is safe: the attackers are gone`, and
  by a stuck rule when it is outnumbered and nothing can be trained.

**Builders.** They start with the second city or the Classical Age, and with 8 Citizens: in the opening every Citizen
gathers (in the simulated opening, builders from the start put the second city's technology off by 76 s). At most one
Citizen in 3 is a builder. An idle one near is chosen first; after 45 s without one, a Citizen at work. Farms, camps
and mines are built by those who will gather there. Builders free for 4 s with nothing to do at home join the
nearest site that takes more people anywhere in the nation, Wonders too (5 to a site, 10 to a Wonder), and are the one
group `builders` meanwhile. The report counts the free ones as `builders ready`, not as idle.

- `upgrades` leaves Wonders to the agent, and a city's own upgrade alone: a city grows by itself, and its button is
  never lit. One upgrade that the game refuses holds up none of the others.
- "Fort" builds what the menu holds of that line now: Fort, Castle, Fortress or Redoubt, by age and nation. The same goes for
  the Tower, Stable, Siege Factory and Dock lines; the order's line then says "Fort (Fortress here)".
- Unit and building names are the game's own; a line name keeps meaning the current upgrade.
- A type that the nation cannot build or that the game ignores (Lakota Farms) is dropped by the rule for the match and
  reported once.
- `work`: a Citizen with no place anywhere, whom no other rule took for 4 s, helps at the nearest site of yours, up to 5 on
  one (not at a paused one or a wonder). When 3 or more have nothing at all to do for 30 s and no new city is coming, the
  rule says so, which wakes the agent: `idle Citizens, no place left in your cities`.
- `cities`: the spots are the engine's (`cityspots.py`): the ground from 10 to 46 tiles past your cities' circles, one tile
  in 4 each way, asked with the game's own placement check. A spot is worth what its circle would hold: up to 60 tiles of
  forest, 60 of mountain (each half as much again while none of your cities has it) and 600 of open ground, less a little
  for the way. With Matrix Vision off, unexplored ground is no spot and counts for nothing. `sites "Small City"` shows the
  list, and an order `{verb: "build", type: "Small City"}` with no tile takes the first; `city` keeps it near that city.
- `buildings`: one building at a time a city, and one more for each 2 idle Citizens, 3 at most; stopping at the first in order it cannot pay yet. While an order, the
  budget or a rule before it keeps back what that one is short of, a later one that costs nothing of the same goes ahead
  (a Barracks for timber, while the food is saved for the next age). `types` takes building names (no wonder), `cities`
  your city names; unit production goes just outside the circle and counts for the nearest city; one Senate for the
  nation. A tile the game refuses is left out, and after 3 the type is given up in that city.
- `research`: level 1 of Science, Commerce and Civic (those in `order`) before the Classical Age, for they open the
  Temple, the Market and the second city; then the next age, then technologies `order` names, then the next of each line, the lowest level first. The
  Library shows every level of a line, those you have and the locked ones too: the next is the lowest you lack. Only
  the price of the one chosen is kept back. A wait of over 2 game minutes at the present income (or with no income)
  lets the next that can be bought now go first. For the next age that wait is 10 game minutes, for else the
  rules after it would spend what it is short of again and again.
- `army` and `scout` cannot see what a queue holds: they count what they queued, and `army` counts anything else in a
  barracks' queue toward `to` with no type. `scout` also waits for a Scout that an order of the list is training.
- A rule whose reads of the game fail does nothing that tick; after 30 game s on end its word is "does nothing: ..."
  with the reason. That wakes nobody.
- A nation's own unit counts for the one it replaces, and a later form for the earlier one: "Hoplites" trains or
  takes what the nation has, in a rule and in an order of the list, whose line then says "Hoplites (... here)". An
  order learns the name once such a unit is offered or yours.
- A building that is missing (for a unit: the one that trains it), that you could put up now, and that no builder, rule
  or order is bringing, is stuck after the usual 30 game s, whatever is being researched.
- A building not offered yet, or a unit that its standing building does not offer, is only the word "waits for
  research" while research goes on (`research` on and not stuck, with something offered or under way, or an order or a
  claim), for 10 game minutes at most: then it is stuck. A hold does not count, and the time starts over once the thing
  was there. With no research going on it is stuck after 30 game s.
- A building is coming only when its site has a builder, or a rule or an order will put it up and the game offers it
  now; one left out or given up is not. The population limit is being raised only while a Military technology is under
  way or claimed, or is on offer or behind an age and a rule or order is after it; the same limit reached for 10 game
  minutes on end is stuck even so.
- A site nobody builds gets an idle Citizen if it is one of the buildings the rule wants, or one it placed, and no
  order of the list is on it. A Wonder or a Fort of the agent's does not hold a city up.
- A technology that one rule or the list has claimed, sent for or is researching, another does not buy or save for.
- A refused send of any of these pauses that try for 10 game s; one that stays refused is the rule's stuck word.
  `buildings` gives the next building its turn before it tries the refused one again.
- `buildings` and `towers` send no worker within 10 tiles of any enemy in sight; for `work`, `repair` and `builders`
  only soldiers count (`work`: within 8 tiles).
- `merchants` sends an idle Merchant by a plain `move` to the resource's tile (seen live: it walks there and sets itself
  up). That a Market's gather point set on the resource by order makes the next Merchant claim it is not proven (the
  person says it works by mouse); one that comes out idle is sent like any other.

A rule with nothing to do is silent. One that cannot act for 30 game seconds on something the agent must decide or
put right is **stuck** and says so: a lasting refusal, no building that offers the thing and none coming (also while
the rule gets other things done), no spot, types the game ignores, or a population limit that no rule or order raises.
All else is only a word in the report (short of money or resources, a full or moving queue, a build of the rule's own
under way, and for 10 game minutes what research may still bring), so that a sleeping agent is not woken by every
opening.

## 7. Rules the agent writes

```
{rule: "custom", name: "wall-of-pikes", every: 10, why: "no ready-made rule for keeping spearmen on the bridge",
 code: "const n = view.army.filter(u => u.type === 'Hoplites').length; ..."}
```

- `code` is the body of a TypeScript function. It gets `view` (time, treasury, claims, own units, buildings, cities,
  queues, idle Citizens, enemies the player may see) and `memo` (a small value it may keep between runs, at most 2,000
  characters as JSON). `api_reference` has the types of both and of the answer (`declare namespace rule`).
- **It returns what it wants; it does not send**: `{orders?: [...], wake?: "text", memo?}`. The orders pass through the
  list's checks and claims, in the rule's place in line. In the code, only the read functions of the API are available;
  any other call is refused.
- At most 20 orders a run, without `after` and `within`. One that cannot go now is dropped and named in the report; the
  next run returns it again if it is still wanted. One the engine cannot read, or for a type there is none of, fails the
  run and nothing of it goes out; so does a place with only one of `x` and `y`, or with NaN. The trainings of one run
  share the room under the population limit. The rule is stuck only on what the agent must put right (no building offers
  the unit, a population limit that nothing raises, a refusal of the game), once a second run finds the same, not when
  short of money or with a full queue.
- The same `wake` text wakes once while the runs keep giving it; a number that changes in it makes it no other text.
- Every `every` game seconds (default 10, at least 5), with at most 2 s of wall time and 64 MB for a run.
- **A run goes on beside the runner**, on the view of the tick that started it, and a later tick takes its answer in. So it
  delays no report, wake or other rule. A rule has one run at a time and skips its turn while one is not back. The answer
  is thrown away when the rule was dropped or replaced, the match ended, or a hold or a switch stopped the orders since.
- **Checked when sent:** it is compiled and run once without sending anything, and the reply, which comes at once, shows
  the orders it would have given or its error, with line and column. A rule that fails the check is not kept. Several in
  one call are tried for about 3 s together; those left are refused, to be sent again. The trial sees `busy` units and
  `claimed` resources as a tick does, before the other changes of the same call. The reply ends with how to sleep on;
  with `now: true` the report follows instead. When a newer call came during the trial, or the match ended, nothing of
  the call goes in but its hold, and its answer says so; a call whose changes went in before a newer one took over still
  says which.
- Code that cannot be stopped keeps a processor core busy. While that of a rule still runs, no new rule goes in; the
  ready-made rules and orders still work.
- Three failed runs in a row switch it off and wake the agent with the error. Sent again, it starts anew.
- `drop` takes its `name`; the same `name` again replaces it.
- At most 5 at a time. `why` is required and goes in the action log: reasons that repeat show which rule to add to the
  pack next.
- `routine: "name"` in place of `code` uses a saved routine, so a rule that worked can be used again in another match.

## 8. Waking the agent

| How soon | What |
|---|---|
| At once | A message from the person or a press in the window; a city, building or army under attack (how often: below); a city lost; an ally's request; a window that waits for an answer; the match over; a severe problem or a game that stops answering. |
| Within 10 s, several together | An order failed; the list became empty; a rule is stuck or switched off; an age reached; a government or a new city can be chosen; an enemy army near a city; a rival starts or completes a wonder (named, and whether you are building the same one); a play check with something broken. |
| In the report at the next sync time | Everything else. |

- **An attack** wakes at once when its place was not told of in the last 60 s; any two attacks are told at least 10 s
  apart. The place is the city, the building outside the cities, or your units in the open. While it goes on there,
  the newest word is held: it goes out with any report that goes out anyway, and wakes by itself once 60 s have
  passed since the place was last told. So a siege costs about one report a minute.
- **Attackers that grew a lot wake at once**: at least twice as many seen as the most told for the place, and at
  least 3 more. A place not attacked for 3 minutes is forgotten.
- Wakes of the second kind are at least 15 s apart. An empty list wakes once, not again until it was filled.
- A thing that happens while the agent is thinking is not lost: the next `plan` returns at once with it.
- An early report puts the next sync time off, and ends a quiet stretch, in which the on-time reports come up to three
  times as far apart ("Sync times" in section 4). A wake never waits for a sync time, however far off it is.
- Only what the player could know wakes it when Matrix Vision is off.
- The play check leaves out what an active rule is already dealing with, so it asks for fewer answers.

## 9. How it sits in the engine

- `plan.py` is the book (rules, list, claims; no game access, so it tests without a game), with `planwords.py`,
  `planpick.py`, `planpickunits.py`, `plansites.py`, `planpause.py` (a building paused or cancelled), `planstray.py`
  (it stays paused), `planstates.py`, `planborn.py` and `planrace.py` as its parts.
  `planrules.py` is the pack (each rule a function from a view to wanted orders and a word on its state),
  `plancustom.py` section 7. Goals (section 5): `plangoals.py` says what is sought and for which order, with `plangoal.py` for
  one goal and the time it takes, `planmeans.py`
  how (Market, technologies, gatherers), `planhands.py` moves the Citizens and sends them back, `planways.py` finds that
  nothing can bring a resource, and `planreserve.py` keeps what a `collect` saved for the order after it. `planops.py`
  is the Daemon mixin (ops `plan` and `plan_hold`), `planrun.py` one match's runner and its thread, `planview.py` one
  read of the match with `planpercent.py` (how far a site is), `planask.py` the questions a view does not answer,
  `planwatch.py` and `planwakes.py` what wakes the agent and when, `planreport.py` the reports, `plancamera.py` the
  camera, and `plansync.py` the published reports in memory, the runner's stamp, the wait and the out-of-sync test.
  `planbrief.py` is what one player leaves for the next (lessons, the blocks of `intro`), `plantool.py` the MCP tool's
  text and `planclient.py` the caller's side of the op.
- **The runner** is a background thread like the board's scanner. About once a second while the match runs it reads one
  view, settles orders under way, runs the rules, and sends. When the frame number has not moved (paused), it does nothing.
- It sends through the daemon's `_dispatch` with its own source, `plan`, which is not trusted: the You gate and both switches
  check every order as they check the agent's. If they refuse (the person switched to LMH), the runner holds and the
  report says so.
- One order leaves at a time; the agent's direct order goes before the runner's next one.
- **Events.** Each event is handed out once today. The runner gets its own copy where the drains meet
  (`_events_take`, `_you_events`), so `game.events` loses nothing.
- **What a tick asks.** Direct orders wait while a tick asks the game, so its questions go by the view just read, not by
  the game's status each time; a name's type is looked up once a match, and memory is read with a process handle.
- After a time in which nothing was read (the switches forbade it, the game did not answer, events were lost) every order
  is checked against the next view, and no clock runs on from before it. When Matrix Vision is switched, the match is
  read again, in a pause too.
- **Costs come from the engine** (`info`'s price now), and "available" from the game's own button checks, never from a table.
- `sandbox.pending()` counts every unfinished call. A custom rule's calls must not block the agent's `run_code`, so the
  count is kept per owner.
- **Attacks have two sources.** The event hook (`take_damage`) wakes the agent first. As a backstop the view compares
  the health of the player's own units and buildings with the second before: a loss with no event counts as an attack too,
  except a building under construction and attrition in enemy land (the agent hears of attrition once a minute). One live
  test of the hook with script damage saw no event (`events.py`), so the hook is not trusted alone.
- **The camera.** With the agent asleep the engine shows the action, about every 8 s, in single player: a fight first, then
  the army on the move, then the latest building or unit made; never a Scout. The agent's own `input.camera`, its looks
  and hands, the person's own scrolling, and an army being followed keep it still for 20 s. Health
  lost to attrition is no fight. Orders sent by rules do not start the camera follow.
- **Life.** The book belongs to one match. A new match, a restart or a loaded save starts an empty one. It survives a
  handover, and the agent's session ending: the rules play on until the match ends or the person holds them.
- Online, the runner follows the board scanner's limit on game-thread time and slows down when it is over.
- A seed sweep has no book; `plan` is refused while one runs.
- An error in one rule is logged, switches that rule off and wakes the agent; the runner goes on.

## 10. What the person sees

- The feed shows what the engine sends by itself, marked with its rule or order number, repeats merged
  ("rule citizens: 4 Citizens"), and each wake with its reason.
- One line above the feed: "Standing orders: 8 rules, 3 orders", with **Hold** / **Go on** *(my call: the engine now
  acts while the agent is silent, so the person needs a way to stop it)*. The agent is told of a press, and cannot undo
  the person's Hold. The buttons are the op `plan_hold` (`POST /api/plan {"hold": true | false}`).
- "stop playing" in Talk: the agent sends `hold: true` first.

## 11. The model fix (first step, on its own)

- The launch text and the agent's CLAUDE.md name the model picked in the window: "start `ron-player` with model
  haiku". A named model agrees with a personal rule that asks for one, where "leave it out" would fight it.
- When a player's transcript shows another model than the one picked, the feed says so in one line (`agentuse.py`
  already reads these transcripts).
- Checked with a launch that loads the person's own CLAUDE.md, and one that does not.

## 12. Guides to change

- `agent/.claude/agents/ron-player.md`: rewritten around `plan`, and shorter: the start (the handshake, then the rules, with
  one example set to adapt), the turn (read the report, change what needs it, `plan`), when to resynchronize, what to do for each kind of wake,
  direct orders in a fight, custom rules last. The waiting program in its example goes.
- `agent/CLAUDE.md`, `agent/rules/play.md`, the skill `rvdbg-play`; the wire section of `agent/ronplay.md`.
- `docs/code-mode.md` (six tools), `docs/design.md`, `docs/play-check.md`, the engine's README.
- In the workspace: the `rondbg` skill, its `ron-player`, and `notes/locations/ron-rv-debugger.md`.

## 13. Checks

- **Without a game:** each rule against small made-up views, its stuck reasons included; claims (list before rules, a
  saving rule, an expired order); every order state; the wakes and their spacing; the sync times (early, on
  time, a late agent, two missed); reports that join without a gap; a stopped runner, a pause and a speed change against
  the out-of-sync test; resync after a changed match; the report's size; a custom rule that
  loops, throws, or calls something it may not; the switches refusing the runner; a direct order
  taking a list order's units; drop with and without `undo`; an attack seen only by lost health.
- **Live, in a stock mirror:** each rule seen acting once; an attack wakes the agent within 3 s; a message from the person
  within 1 s; a report within 1 s of its sync time; the engine
  stopped on purpose gives OUT OF SYNC, and resync recovers; the handshake while a match loads; a handover keeps the rules; Hold stops new orders; the camera stays with the action; a Market's gather point and a Merchant.
- **Measured, on Haiku**, 10 game minutes of the same setup on the same 3 seeds: 1.2.2 with only the model fix, then 1.3.0.

| Measure | Target |
|---|---|
| Tokens per game minute | at most half |
| Score at 10:00, average of the 3 seeds | no lower |
| Idle Citizen time | lower |
| Longest time an attack went unseen by the agent | under 5 s |

If tokens fall and the score falls too, it is not done.

## 14. Left to the builder

File split inside section 9; the exact wording of reasons and report lines within the size limit; the view's field
names; how nearest Citizens are chosen; the look of the line above the feed, within the window's present style.
