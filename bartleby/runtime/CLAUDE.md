# Runtime conventions

The family's rules for the client runtime: for everything under `bartleby/runtime/`, and for
each product's code that drives a client, whose own `CLAUDE.md` imports this file. Most were
learned writing BartleBot's nodes, moved here word for word (BartleBot #167, Stage 2), and
name BartleBot's helpers. `node_helpers` is two modules until BartleBot adopts core's (Stage
3): core's `bartleby/runtime/actions/node_helpers.py` holds the part that needs no machine
(dialogue, modals, UI paths, clicking until gone, porting to a friend), and BartleBot's
`bartlebot/nodes/node_helpers.py` the rest (polling across clients, prompts, turns, zone
waits). A path written as BartleBot's names a module still in BartleBot.

## Every input goes through an arbiter lease

`bartleby.runtime.arbiter` gives each client one owner at a time. No feature presses a key,
clicks or writes memory on a client without owning it at that moment. A Player client is
never pressed except on the user's command. BartleBot has one arbiter for the app, which its
run and its authoring tools share; its walks, hops, fights, dialogue watcher, relog and
authoring tools take leases on it, and so does every press its run makes.

**A press the running code makes holding no lease takes one for itself** when a product has
installed a hold for that code (`press_leases.py`): BartleBot's run installs `Owner.HOTKEY` for
its whole task. Core's helpers press, wait for the game and press again inside one call
(`press_until_shown`, `click_until_gone`, `port_clients`' re-issues, a dialogue page at a time),
so a lease around the call would be held through its waits; the lease is taken at the press
instead, in `node_helpers.click_window`, `game_keys.press`, a `Keycode` press and
`advance_dialog_once`. A new place that sends input on a client takes `press_lease(client)`
around the send. A WizWalker helper that clicks through `client.mouse_handler` itself (the
friends list's page turns and row click) is handed `leasing_clicks(client)` instead of the
client, so each of its clicks takes the lease and its waits hold none. A step that must read and click under one lease holds it around the step, and
the presses inside take nothing more (`held_here`). **A dialogue page takes the press's lease
before its lock**, the order the watcher takes them in: the other way round, a node's page and the
watcher each hold what the other waits for. With no hold installed a press takes no lease, as in
BartleBuddy, which presses through its leases' own `input`.

**The run trace names each input's lease** (`run_trace.py`): every key, hotkey and click
record carries the `owner` and `detail` of the lease its *sender* held on that client, from
`arbiter.held_here`, or `owner` null. Who held the client then is not asked
(`Arbiter.holder`): a watcher's press during another task's walk is unleased, and must read
so. A lease covers the code inside its `async with` and the tasks started there, never a task
started before it. The keys posted to a window by `auto_select._press` (the launch's drive,
the relog's Esc and Play) are traced too, as `posted` key records, since they never reach
wizwalker's `send_key`.

`run_fight(hold=)` and `CombatRun(hold=)` make each round, its casts or its flee, under the
caller's hold, so between rounds the client is free; both products pass an `Owner.COMBAT` lease.

A launch's drive (`launcher/auto_select.py`) presses through the loading screens and character
select with no lease: launching is the user's command, and until it is hooked the client is on
no team for anything else to own. Its cleanup presses on a hooked client, so BartleBuddy holds
a lease around it, by `drive_client_in`'s `hold`.

**A resize holds `Owner.DISPLAY`**, labeled "resizing" (`clients/client_resizer.py`): it writes
memory, though it presses nothing, and a click sent during an apply would land on a window on its
way somewhere else. So it preempts the quester and movement, which resume from their own state,
and it waits for a hotkey, combat and recovery. A fight alone is not waited out, since a tile
that has changed shape would cut its game off until the fight ended, though the combat lease
still goes first. Nor is a loading screen: nothing a resize does needs a hook, so a product may
ask during the load-in after Play, on the client the drive borrowed (`auto_select`'s `on_play`),
and one during a zone's loading screen is not yet proven in game (`docs/WINDOW_SIZING.md`). Finding its config nodes takes seconds and is reads alone, so it comes before the
lease, and a follower walks through it. Once the writes begin they run out of any cancel's reach,
since the game can't be asked to stop: a higher owner or Stop all waits the length of an apply,
and whoever embeds the window always hears how it ended.

**A walk presses through its lease, and core never writes a position.** `movement/walk.py`'s
`RouteWalker` takes the lease and sends every key and yaw through `lease.input`; it writes no
`speed_multiplier` until the user's go-ahead, and no position ever, and
`test_nothing_in_the_walker_writes_speed_or_a_position` reads the module for either. Its plans run
in a worker thread, never on the loop, since one takes seconds in a big zone (`docs/WALKING.md`,
*Walking a route*).

**Core writes no position, anywhere.** No module under `bartleby/` calls `.teleport(`,
`.tp_to(`, a body's or a helper's `write_position`, or `write_xyz`, and
`tests/test_no_position_writes.py` fails on one. The planner never plans a hop: a gate it meets
closed ends the walk naming the gate and the crossing past it (`docs/WALKING.md`, *Gates*), and
the one hop the products keep is BartleBot's own node, measured from where the wizard stands
(its epic #322, Stage 7). A port through the friends list or the group menu is the server's
own move, and is not a write.

**A held event loop lets go of every held key.** `ClientInput` beats on each repeat of a held
key, and its watchdog thread sends key-up for all of them once the loop is
`HELD_KEY_LOOP_LATE` behind, and forgets them, so a holder finds them no longer `held` and holds
them again when it means to. A holder that keeps state on a key being held (a stall window
started when forward went down) restarts it when `hold` says the key was not held. The watchdog
only ever lets a key go.

**Speed is never written above 2.0x in total** (the field holds a mount's bonus too), and
there is one Speed toggle, `actions/helpers.py`'s `SpeedBoost`: BartleBot's authoring tools
hold one too, on an arbiter of their own, since a run switches them off first.

**A client object is written to only once `actions/live_character.py` says so.** The hook
keeps a logged-out character's freed address until the next one loads, so a read is garbage
and a write corrupts the game's heap. Speed's every 0.3 s crashed three clients.

**The GUI never touches a wizwalker object.** In BartleBuddy, snapshots cross out of the
runtime and commands cross in, by `bartleby.qt.runtime_bridge`. A shared widget takes a
snapshot or a view model and emits a command.

## Timing

Import all timing constants from `bartleby/runtime/timing.py`. Never define a local timeout
or interval constant in a node or a task. BartleBot's are these too, since Stage 3 of #167.

## Logging

Per-module loggers, never `print()` for diagnostics:

```python
import logging
logger = logging.getLogger(__name__)
```

Every app configures them with `bartleby.qt.app.logging_setup.configure_logging`: per-session
timestamped files in the product's `logs/` (`%APPDATA%/Bartleby/<product>/logs/`, or BartleBot's
repo in developer mode), 10 most recent kept, plus a bridge handler for the in-app log widget.
To say which client a line is about, log it with `extra={CLIENT_SLOT: slot}`.

- Pass `logging.WARNING`, the int constant, not `"WARNING"`.
- **Never log a wizard name, or its `m_nameKeys`.** Logs get pasted into bug reports,
  and BartleBot's `tools/name_keys.py --decode` turns the key straight back into the
  name, so it is not a safer stand-in.
- **Never log an account's username, either.** It identifies a person as surely as a
  wizard name, and it is half of a login. Name an account by its slot (`P1`) or by
  `credentials.account_label` (its alias, or the username censored).
  BartleBot's `test_no_log_call_names_an_account_or_a_wizard` fails on a log call handed
  `username`, `friend_name`, `cached_name` and the like.

## Pressing a game key

Press an action, never a letter: `await game_keys.press(client, GameAction.INTERACT, 0.1)`
sends whatever key that client's account has Interact on, since a player can rebind it and
X may then do something else. A new action a product needs joins `GameAction` and
`DEFAULT_KEYS` in `bartleby/runtime/game/key_bindings.py`, which also makes every run require it. Only Space
(dialogue) and Escape (`CloseUI`) stay `Keycode`s, being no rebindable action;
`fixed_key_presses` (`testing/guards.py`) fails on any other. `docs/KEY_BINDINGS.md`.

## A task can be cancelled at any await

Any task can be cancelled at an await, and the rules below hold for every one, not only a
node: in BartleBuddy, a lease preempted by a higher holder cancels its holder the same way
(`Preempted`). In BartleBot, two things cancel a running node: `stop()` after its grace period, and the ambient combat
watcher when a client is pulled into a fight mid-node (#116). The watcher's cancel is not an
end: the run loop runs the same state again from the start once the fight is over, with no
result counted. So:

- **Never swallow `CancelledError`.** Catch `Exception`, not `BaseException`, and never a bare
  `except:`. A node that turns the cancel into a return value is treated as having finished,
  so the FSM moves on as if the step had worked, and the watcher fights beside a node that
  never actually stopped.
- **Clean up in `finally` or `async with`**, which run on a cancel. WizWalker's
  `mouse_handler` is an `async with`, so a click cut short still releases the hook. A
  cleanup that awaits can be cut short in turn, by a second cancel (a preempt, then Stop
  all), so what must happen whatever comes goes in a `finally` of its own: the arbiter's
  give-back once ended at its keys' release, and left a client held by a task gone.
- **Expect to be run again from a half-done state.** A client may be somewhere else, or a
  window may still be open. A node that cannot pick up from there should fail, which sends
  the run to recovery; it must not assume the world is as it was before its first run.

BartleBot's `handle_combat` and `relog` are never cancelled this way (`machine.NEVER_PREEMPTED`).
BartleBot's `docs/AMBIENT_COMBAT.md` has the rest of what the watcher does once the node is out of the way.

## Multi-client coordination
Use `poll_each_until_seen()` from `bartlebot/nodes/node_helpers.py` for operations that must complete across all clients (zone changes, prompts, loading screens).

A node that walks its clients to a point until a prompt shows uses `reach_prompt()` with
a `PromptKind` (`INTERACT_PROMPT`, `DUNGEON_ENTRANCE_PROMPT`) rather than its own loop: it
clears a stale prompt via `reset_xyz`, retries up to `MAX_RETRIES`, and logs the failure.
It lived six times over until #104, and a fix to it had to be made six times.

**Every move inside a zone walks** (BartleBot's Stage 4 of #322): every client of a step at
once, each from where it stands, under a movement lease on the run's one arbiter, through
BartleBot's `walking.walk_clients` on `movement.walk.RouteWalker` (`docs/WALKING.md`, *A bot
run*). A walk that can't get there ends the step, logged with the zone and both points, and
is never retried the same way nor replaced by a teleport. A walk that runs into a fight
waits for ambient combat to preempt the node rather than failing it, since the node is the
watcher's to rerun.

The game sometimes drops one client's press of Interact, leaving it at the prompt while the
rest load in, and a node that pressed once lost the whole team a relog to it (BartleBot's
Enter Gauntlet, four times running on 2026-11-07, until the recovery-loop guard stopped the
run). A node that presses Interact at a prompt and waits for the zone change uses BartleBot's
`press_interact_until_through()` after its first press and instance prompt: it presses again
for a client still showing the prompt and not on its way, Safety Delay apart and up to
`MAX_RETRIES` times, answering a modal first. `enter_gauntlet` and `enter_dungeon` use it;
`enter_zone_via_object`'s own re-press loop predates it.

Every approach starts from `reset_xyz`, whether or not a prompt shows, and waits there for
the prompt to read absent for `PROMPT_CLEAR_SETTLE`. A prompt reading absent may only be on
its way: off a loading screen beside another object, that object's prompt comes up a moment
later, and an approach straight from the spawn carries it to the target (#152, the World
Gate's spiral door answering an X meant for the Tamed Demox). A prompt that will not clear
at reset fails the node rather than being approached through.

Some world objects only serve one player at a time — a second client interacting while the
first is mid-interaction has its keypress silently swallowed. Use `take_turns()` for those:
it walks every client to `reset_xyz`, then sends them to the object one at a time, handing
each to a `turn_fn` that owns the object until it returns. The release moment is what varies
between nodes (a menu confirmed open, a zone list dismissed, a loading screen begun), which
is why it is a callback rather than a fixed sequence.

This is offered as an optional `sequential` param on `interact`, `interact_menu` and
`enter_zone_via_object`; it defaults off. `enter_zone_via_list` still reads it, but nothing
sets it any more: it stopped being a node with #36, and every list object the map knows serves
players in parallel. `handle_level_scaling` predates the helper and is unconditionally
sequential against its one station (`apply_elixir`).

`enter_zone_via_object`'s parallel path also falls back to turns on its own: when some clients
went through and the rest are still standing there after the re-press window, the rest take
turns and a warning names the object, since nothing says an object serves one player at a time
until someone has watched it happen. It never gives a turn to a client that is loading (#70).
A sequential turn that fails for one client no longer fails the step for the group; the arrival
check decides, as it does for the parallel path.

`wait_for_zone_with_recovery`'s teleport-to-player recovery can be switched off for everything
inside a block with `node_helpers.without_straggler_recovery()`. Zone navigation does this
around every step it runs, because a straggler ported partway through a route lands in a zone
the others are about to leave; it ports them once, at the end (see BartleBot's `docs/ZONE_NAVIGATION.md`).

Pass `park_after_turn=False` when the interaction removes the client itself (a zone
transition) — otherwise the helper aims a teleport at a client already on a loading screen.

**One zone is not one realm.** Players on different realms enter separate dungeons and battles,
and a zone name cannot tell them apart. Where a node needs its players together, check it by
sight -- `read_sightings`, and `ensure_together` to repair -- and let the `Player Realms` option
decide whether they should be (`docs/PLAYER_REALMS.md`). A node that moves players declares
`player_realms.SPEC`; one that puts them all on one realm by nature, or needs them there, declares
`merges_players`.
A zone-entry node calls `note_realm_peers` just before its transition, so straggler recovery in
a Separate bot knows who shares whose realm.

### Never act on a client that is loading

A client on a loading screen reports the zone it *left*, the position it left from, and the
UI it left behind, for as long as the screen is up — and a client whose trigger has just
fired has not started its screen yet. Both read exactly like a client that never moved, so a
retry loop watching anything other than `is_loading()` will chase one that is already on its
way. The retry is then applied when it lands: a teleport issued mid-load pulls the client
straight back out of the zone it just reached, which is issue #70 and looks on screen like a
successful transition being undone.

Two guards, and a node that moves clients between zones wants whichever fits:

- `skip_while_loading(action_fn)` wraps `poll_each_until_seen`'s `action_fn` whenever
  `check_fn` is *not* `is_loading()` — a zone name, a position, a window. A loop whose
  `check_fn` is `is_loading()` already counts a loading client as seen and needs nothing.
- `wait_for_zone_with_recovery()` holds off both its teleport-to-player recovery and its
  own timeout verdict while any client that is not yet in the destination is loading, and
  gives a non-loading straggler `ZONE_SETTLE_GRACE` to start loading before treating it as
  stuck. Callers get this for free; a caller passing `settle_grace=0` is opting out of the
  second half only.

`poll_until(none_loading(clients), ...)` is not this guard. It answers "has every screen
finished", and a screen that has not started yet answers yes — which is how a stale zone
read reaches the check that follows it.

### A port to a player does not always load

Porting to a player shows a loading screen only when it changes zone or realm. Within one
zone and realm the player's position jumps onto the target instead, and a port onto someone
you are already standing beside does nothing visible at all. A wait that counts only loading
screens re-ports a player that already arrived, forever (#69), and cannot tell a player that
was already there from one whose port failed (#14).

`node_helpers.port_clients` accepts all three, so start any port to a player through it
(`port_to_friend`, `group_manager.port_to_group_member`, `group_manager.port_to_leader`)
rather than watching `is_loading()`
yourself. Pass `maybe_there` only for clients with a reason to already be at the target: those
alone may be presumed there after a re-issue, and every presumption should be logged by player
number. Realm cannot be read without opening the spellbook, so never skip porting a player for
sharing the target's zone or coordinates. When the target is one of ours, use
`gather_at_player`, which checks arrival against the target's own zone and position.

### Where the server thinks a player stands

A walk is the server's own movement: each step is sent as the wizard takes it, so when a walk
ends, the server has the wizard where `body.position()` says, give or take a step. A written
position is not: `client.teleport()` moves the client at once and the server hears of it a
moment later (or undoes it, past a short distance), so `body.position()` matches the target the
instant the write returns and proves nothing about the server. Since Stage 7 of BartleBot's
#322 its one write is `walking.hop`, Teleport to XYZ's few steps past a gate, which reads back
only once a second has passed; everything else walks. So an action the server places by where it thinks
the player stands, with no prompt to confirm it, still waits Safety Delay before it is sent,
whether or not this node moved the player. Mark is the one today: clicked half a second after a
teleport, it sometimes landed where the player had stood before, and the recall missed by the
length of the jump. `mark_location.mark_client` waits, and a recall that misses forgets the
mark (`mark_location.forget`), since the run's record of it is the client's position too.
Interactions need no wait: the prompt they wait for is the confirmation.

A walk stops within `ARRIVE_GOAL` (50) of its goal, not on it, so a check of "is the client
at the point" allows that margin.

## The client manager

`bartleby.runtime.clients.client_manager.ClientManager` finds, hooks, names and orders the
game clients for every product. Five rules, each the cost of a bug or of a crash avoided:

- **Hooking runs in the background.** `activate_hooks()` waits for a character to be in a
  game zone, with no timeout, so a window at login or character select never returns from
  it. Awaited inline, it stopped the whole loop: no embedding, no crash detection, for as
  long as one window sat at character select, which auto-select makes every launch.
  `_start_activation` runs it as a task per window, and the window waits in
  `_activating_hwnds` meanwhile.
- **A window a launch is logging in is not hooked until its login is sent.** The login
  goes through wizwalker's `memory_login`, which borrows the root window hook's site, and
  two jumps on one site crash the game. `launcher/login_gate.py` holds every new window
  while a launch spawns and each of its own until its login is out; `_activate_ungated`
  hooks the rest and keeps the held ones in `_gated_clients` for a later pass.
- **A failed activation is never retried.** `activate_all_hooks()` installs every hook
  before it waits, so one abandoned mid-wait leaves jumps into wizwalker's autobot scratch
  region, and a fresh `Client` for the same process re-runs `_prepare_autobot`, which zeroes
  that region under them. The window goes in `_failed_hook_hwnds` until it closes, and gets
  no tile.
- **A failed read keeps the list as it was.** The next pass compares against it, and that
  comparison is the only thing that reports a client that died. Emptying the list on an
  error, as BartleBot's loop once did, lost the removal of a client whose last reads were
  what failed, and popped every game window out of its tile (BartleBot #154).
- **Publishing a client waits only on what places it.** A window its title placed is
  published without its user id, which only teaches the account its fingerprint, and is read
  in a task per window (`_learn_identities`). Only a window the title could not place is read
  before the list is compared, since its slot depends on the answer (`_adopt_by_identity`). A
  first read is a pattern scan of up to 9 s at startup, and reading every client's in the pass
  kept a four-client launch's last two wizards off the list for 15 s after their hooks.

What a product adds to it goes through its listeners or a subclass, never a copy: BartleBot
subclasses it for recovery and relogging (`docs/ARCHITECTURE.md`, "The client manager, in two
halves"). A listener is called inside the loop's pass, so one that answers `clients_removed`
can hold the slot before anything else takes it, and one that does slow work starts a task.

## Scanning a client's whole memory

**A static route comes first, and the heap is its fallback.** Both heap lookups,
`find_config_nodes` and `find_binding_list`, first follow a chain of reads from a slot in the
game's image (`clients/static_routes.py`): a code pattern, one of a tuple tried in turn, finds the
slot once per process, a few reads follow the chain, and the owner checks what it reaches as its
scan checks a hit. A millisecond or two against seconds a pass, measured on four live clients. Any
miss (no single pattern match, an empty slot, a failed read, a chain that stops, a check that
fails) falls back to the scan unchanged, is logged once per client at INFO, since the scan still
finds the object, and is traced as `config.route` or `key_map.route` with its `outcome` and
`reason`. A new lookup of the heap looks for such a route first: core's
`tools/probe_static_paths.py --search` is the bounded reverse pointer search that found these two,
and `docs/GAME_UPDATES.md` says what a patch can break in them.

**Every heap scan goes through `clients/heap_scan.py`**, never wizwalker's `pattern_scan` with
no module. A heap scan reads all of a client's 1.1 GB, and a four-client startup ran twenty at
once, the resizer's names and the key map's chain, so the first resize landed 17 s after it was
asked for and the event loop stalled for up to 1.6 s. `heap_scan.scan(reader, *patterns,
priority=…)` queues a request instead: one pass serves every request waiting for that client,
`URGENT` (a player waits) before `BACKGROUND`, and one pass at a time across every client
(`HEAP_SCAN_PASSES`): in a traced launch two at once took as long as one after the other, and
each requester waited twice as long. A client's background work waits `HEAP_SCAN_BACKGROUND_GRACE`
after its first request unless its first resize comes first, since the key map's scan begins at
hook, just before the GUI asks for a size. **Background is for work nobody waits on yet**, and
`heap_scan.promote(reader)` raises a client's waiting requests to urgent, in place, and ends its
grace, once somebody does: the key map's warm-up at hook is the one background caller, and every
other `key_map` caller (a press, a held key, a run's pre-check) asks at urgent, promoting a lookup
still under way, its later stages included. A promoted request is still one request in one pass. A region that changes under the read (the game frees
regions all the time as a client settles after a load) is read once more, then skipped and
counted, never a failed pass; wizwalker's walk failed the whole scan on one, and cost a client its
key map for the session. Only an exited process or a bad handle fails a pass. **A lookup that finds
nothing in a pass that skipped a region tries once more** before it concludes the object isn't
there: `scan` returns `Hits`, a list that is `incomplete` when its pass skipped a region, and
`heap_scan.lookup(reader, *patterns, priority=…, usable=…, caller=…)` scans, and if `usable` makes
nothing of an incomplete pass, waits `HEAP_SCAN_RETRY_DELAY`, holding no place in the queue, and
scans once more at the priority asked for then, whose answer stands. A requester that concludes
anything from finding nothing goes through `lookup`, as `find_config_nodes` and each of the key
map's three stages do, since concluding wrongly turns its feature off for the client until the next
hook. The trace marks a retry `heap_scan.retry`, naming its `caller`. Ask for every
pattern a step needs in one call, as `find_config_nodes` does for both names. A pattern is a
literal or a set of literals, never a regex: the pass searches with `bytes.find`, since
wizwalker's `regex` gives up and retakes the GIL constantly while it searches for an
alternation, and beside one busy thread ran 240 times slower. An unhook or a closed window calls
`heap_scan.forget`, which ends that client's waiting requests, and its lookups waiting to retry,
with `ScanDropped`; a cancel ends a waiting retry too. Module scans
(`module=`) are wizwalker's, and stay so.

## Comparing a zone a bot names with one a client is in

Always through `node_helpers.zone_matches`, never `==` or `!=`. Besides globs, it treats every
duplicate of one place as the same zone, comparing both sides as `zone_names.canonical_zone`:

- **A Challenge Mode copy** (#143) is a separate zone whose id is the ordinary one plus
  `_Challenge`, `_Hard` or `_Adv`. Its canonical zone is the ordinary one.
- **A gauntlet room in another level band.** The game picks the band from the players' levels,
  and each band is its own zone (`PA_Gauntlet_40/PA_Gauntlet_40_03`). Its canonical zone is the
  same room in the lowest band. The families are declared in `zone_names.TIERED_GAUNTLETS`,
  never found by a suffix: `_T1`…`_T9` and Treasure Tower's `_L01`…`_L30` are different rooms.

A raw `!=` in `enter_zone` read a client standing in the copy of `from_zone` as having already
left it. Two clients' live zones can be compared directly, since all of them are in one copy.

Anything that writes a client's zone into a bot writes its canonical zone, as Record and Fill
from Player do, so no bot needs a glob to take in a duplicate.

Skeleton keys look like the same problem and are not: a key's boss changes with the players'
levels, but inside one zone. That is an enemy name, not a zone.

## Keeping a session log readable

A five-hour four-client run writes tens of thousands of lines, and the difference
between a log you can debug from and one you scroll past is entirely in what does
*not* get written twice. Three rules keep it that way:

- **BartleBot's `machine.log()` is the node-facing API, and files the record under the running
  node** — `bartlebot.node.quicksell`, not `bartlebot.bot.machine`. That is what makes
  "everything quicksell did" a grep. The machine's own bookkeeping uses
  `self._log_machine()` instead, which always lands on `bartlebot.bot.machine`. The
  split is not cosmetic: the ambient dialog and combat watchers run *concurrently*
  with whatever node is executing, so a watcher using `log()` would file its message
  under a node that had nothing to do with it.
- **Never log the same event twice.** A GUI widget that restates something another
  logger already wrote passes `extra=GUI_ONLY`, which keeps it in the in-app log
  widget and out of the session file. `bot_canvas`'s `Entered:` / `Result:` lines are
  the case this exists for — they were a fifth of the file.
- **Never log a wizard name, or its `m_nameKeys`.** Logs get pasted into bug reports,
  and BartleBot's `tools/name_keys.py --decode` turns the key straight back into the name, so it
  is not a safer stand-in. See *No real player data*. Not a friend's, either, and not at
  DEBUG: the session file keeps DEBUG. Say a name was found, not which.
- **Never log an account's username.** Name the account by its slot (`P1`) or by
  `credentials.account_label`. `test_no_log_call_names_an_account_or_a_wizard` guards
  both rules.

`RepeatCollapsingFilter` keeps the first of a run of identical messages and reports a
count when the streak ends. It only collapses *consecutive* repeats, deliberately: two
failures alternating are the case where a count would hide something. That also limits
what it can do — a warning that fires once per loop pass is separated by everything else
that pass logged, so it does not collapse. `=== pass N ===` is what makes that shape
legible instead.

## Closing a window, answering a dialog

One click is never enough for anything expected to go away. The game drops clicks while it
is busy, straight after a sale or mid-animation, and a modal takes every click aimed behind
it. Quicksell once clicked the backpack's close button once, watched it for Safety Delay,
and reported success over a backpack left open. So click until it is gone:

- **A window:** `click_until_gone(client, button, is_open=…)`, with `is_open` reading the
  window itself, never its button. A control keeps reading visible once its window has
  closed (see `is_visible_by_path`). `close_spellbook` is this for the spellbook, on any page:
  backpack, settings, realms, housing. `press_key_until_gone` is the same for a key toggle.
- **A dialog:** `click_until_dialog_gone(client, button)`, which clicks until the caption
  changes. A different caption is the next box in the stack, and it is the caller's to read
  and answer. Decide the button from the caption (`identify_modal`) before each one.
- **Check before every click.** Both helpers do. These buttons sit on toggles, and a click on
  a window already gone lands on whatever is behind it.
- **Give up at the timeout, and say so.** A node whose job ends with a window shut fails if
  it stays open, since it takes every click the next node sends; a close that is only
  tidying up (housing's) warns.
- **A click that starts something with no window to watch** (joining the Team-Up queue,
  confirming a flee) is confirmed by its effect instead, and repeated only while the window
  holding its button is still up.

## Telling modal dialogs apart

Every in-game modal is the same `MessageBoxModalWindow` tree, so "a modal is up"
does not say which one. Identify it by caption, comparing against the key constants
in `bartleby/runtime/game/dialog_captions.py`.

Most nodes want `resolve_modal()` rather than `identify_modal()` — it acts on the
dialog and reports only what the caller has to decide about:

```python
outcome = await node_helpers.resolve_modal(client)
if outcome.refusal:                       # the game said no; stop
    machine.log(f"FAILURE: … — {dialog_captions.describe(outcome.refusal)}")
    return "FAILURE"
if outcome.answered:                      # a question was confirmed; skip this tick's retry
    return
```

Pick by the shape of the wait that follows:

| wait | use |
|---|---|
| a retry loop on `is_loading()` | `ModalAwareRetry(action_fn)` as `poll_each_until_seen`'s `action_fn`, then check `.refusal` |
| a *sticky* condition (left the zone, arrived) | `await_instance_prompt()`, or `answer_instance_prompts()` for a whole group |
| one-off, mid-loop | `resolve_modal()` directly |

`await_instance_prompt()` answers once, within the Safety Delay, so a prompt that comes up later or
is missed stays open with nothing left to press it (#281: a client left at the dungeon exit). The waits
that follow keep answering instead. `wait_for_zone_with_recovery` confirms the prompt of each client not
yet in the zone and not loading, every poll until its deadline, and ends at once on a refusal; the
straggler in `enter_zone`'s leave-zone poll is `ModalAwareRetry`'s. Both pass `recognized_only`, so a
wait that lasts half a minute never confirms or declines a dialog the snapshot does not know, such as
an invitation.

Never answer a dialog with a blocking wait ahead of an `is_loading()` check: it
costs the full Safety Delay whenever no dialog appears, and three seconds spent
before watching for a loading screen can miss it entirely.

A node that must click through a menu (the spellbook) while a dialog may be up it did not
raise calls `clear_modals(client, timeout, poll_interval)` first. It *cancels* whatever is up (the right
button, else the center, else the left), where `resolve_modal` confirms questions: confirming a
dialog the node never asked about leaves a dungeon or enters one. It rereads after each click for a
stack, says which dialog stayed when it gives up, and leaves a disconnect alone (#281).

Do **not** infer identity from which buttons are showing. That only works while no
two dialogs a node can hit share a layout, and it already broke once: the dungeon
exit warning and the friend-busy dialog both show a right button, so
`teleport_to_friend` reported every dungeon exit as an unreachable friend.

Captions come from `bartleby/runtime/game/data/dialog_captions.json`, all seven locales per key
— memory holds the *resolved* text, so an English substring match fails silently on
any other locale. To add a dialog: append to `KNOWN_KEYS`, run
`uv run python tools/dump_dialog_captions.py` here, and commit the regenerated JSON.
`--verify` re-checks the snapshot for keys whose text no longer identifies them
uniquely. An unrecognized caption returns `None`, and callers must fall back rather
than treat it as "no dialog".

## NPC dialogue, and side quests

NPC dialogue is a different window, `WorldView/wndDialogMain`, and is pressed only
through `node_helpers.advance_dialog_once` — never a bare SPACEBAR or a click on
`ADVANCE_DIALOG_PATH`. A side quest's offer page puts ACCEPT on the right button, the
one SPACEBAR presses on every other page, so pressing blind takes every side quest an
NPC offers. The helper clicks DECLINE (`DECLINE_QUEST_PATH`, the left button) instead.

That check reads which buttons are showing, which the section above forbids for
modals. It holds here because the left button appears on the offer page and nowhere
else in this window. It is also read only while the right button shows, because a
child's visibility flag outlives its closed parent. The helper holds a per-client lock
across each read and press, so the ambient watcher and a node's own advance loop cannot
both press the page before an offer.

## Ambiguous UI paths

Window-tree paths match on **name only**. `_get_window_from_path` walks depth-first and
returns the first branch that completes the path, backtracking out of dead ends — which is
what makes Wizard101's duplicate `ButtonLayout` siblings safe to path through, as long as
only one branch completes.

When *several* branches complete it — a list menu whose rows are structurally identical —
the first wins silently. Narrow it instead:

| need | use |
|---|---|
| every match, to count or iterate | `find_windows_by_path(parent, path)` |
| one match, chosen by label or position | `resolve_path_match(client, path, match_text=…, match_index=…)` |
| click the one you chose | `click_window(client, window)`, not `click_by_path` |

`click_path` exposes this as **Match Text** / **Match Text: Exact** / **Match Index**, and
warns when a path matched more than one element and neither param narrowed it. Match Index
applies *after* Match Text. The text is matched against the element and any element inside
it, case-insensitively, with the game's HTML wrapping stripped (`strip_html`).

Find the text in the **UI Tree Browser's Text column** — that is what distinguishes rows a
path cannot. Select a row to read its text, or press **Load Text** to fill the column for
the selected element and everything inside it; Copy Text puts the full string on the
clipboard. Text is never read for the whole tree: `maybe_text()` is one synchronous
`ReadProcessMemory` each, and doing it for several thousand windows freezes the dialog on
load. Any new per-node read in that browser has the same problem.

Resolve once and act on the window: re-walking the path for the visibility check and again
for the click can land on two different rows.

## A path nothing uses may be wrong

A constant in `paths.py` counts as known only if code that runs in game already uses it.
One that is declared and never referenced may never have been checked against the game:
BartleBot reused `FRIENDS_LIST_BUTTON_PATH` (`WorldView/windowHUD/btnFriends`) as if it
were known, and it was wrong. Opening a closed friends list failed after a 1.6 s retry, and
group forming reported it could not find P2 in the leader's online friends. Before reusing
a path, `git grep` it outside `paths.py`; if no live code uses it, take the path from the UI
Tree Browser's Copy Path, as for an unknown one.
