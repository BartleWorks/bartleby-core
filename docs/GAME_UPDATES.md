# Game updates

What to do when a Wizard101 update reaches the Test realm, so that BartleBot and our two
libraries are ready the day it reaches live. The tools are in `tools/game_update/`; each
one's docstring has its options. Run them from the repo root.

## The branches

An update gets one branch, named for it (`ahmarra-test-realm` for r811339), in this repo
and, if they need changes, in wizwalker and wizsprinter, cut from `master` and `dev`. **None
of them merges until the update is live.** Until then the live realm is what users run, so
everything shipped has to keep matching it: the snapshots in `bartlebot/game/data/`, the
type dump art extraction reads, and the offsets and patterns the libraries pin. On the day
it goes live: rerun the steps below against the live install (the Test realm build can
change before release), merge the library branches into `dev`, promote and pin them
(`docs/UPSTREAM.md`), then merge this branch.

r811339 is the one exception so far. `ahmarra-test-realm` reached `master` early, inside
`walk-planner` (Stage 1 of epic #167), because the shared library needed the key-binding
reader it holds before Ahmarra went live. The merge reverted the branch's game data and
its type dump on `master` (the record below lists them), and they stay on
`ahmarra-test-realm` until the live day, when the rerun replaces them anyway.

The Test realm installs to `C:\ProgramData\KingsIsle Entertainment\Wizard101 Test` and
**downloads zone wads on demand**, so it holds a third of live's. Anything that reads every
zone's wad is wrong there until the install is complete, and the tools say so where it
matters. **A live install does the same for a zone no one has entered:** on the day a new
world goes live, its zones are missing until visited, so list the world's wads in
`Data/GameData` before trusting a zone tool's answer for it.

## 1. What changed

```bash
uv run python tools/game_update/compare_installs.py --report <scratch>/root_wad.txt
```

The client revision, every `Bin/` file that differs, the wads only the new install has
(a new world shows up here first), and `Root.wad` entry by entry, hashed by content. The
summary leaves out the per-object folders (`ObjectData/`, `Spells/`, templates, quest text)
and lists the rest, which is the short list of tables a reader of ours might use. Search
the repo for each name in it.

## 2. The shipped game data

```bash
uv run python tools/game_update/diff_snapshots.py --out <scratch>/snapshots
```

Regenerates every snapshot from the Test realm into a scratch folder, never into
`bartlebot/game/data/`, and diffs each with the shipped one. The three that read every
zone wad (zone names, entity names, reagent nodes) need `--zone-wads` and a complete
install, so on the Test realm they wait.

Core's own are not among them: in a core checkout, run `dump_dialog_captions.py`,
`dump_name_tables.py`, `dump_realm_names.py` and `dump_deck_names.py` from `tools/`, each with
`--wad` naming the update's `Root.wad` and `--out` a scratch file, and diff those.
`dump_deck_names.py --verify --wad <Root.wad>` is that diff: a new world adds a `Class_N`.

**The zone maps** (`WALKING.md`, *The shipped zone maps*) are rebuilt from the live install
once the update is live, since only a complete install has every zone's wad. From core's
checkout, with BartleBot's beside it:

```bash
B=../BartleBot
ARGS="--types $B/bartlebot/game/data/r<rev>_WizardDev.json --zone-nav $B/bartlebot/game/data/zone_nav.json --names $B/bots --names $B/subgraphs --names $B/bartlebot/game/data/scales_of_knowledge.json"
uv run python tools/build_zone_maps.py $ARGS --verify     # which zones the update changed
uv run python tools/build_zone_maps.py $ARGS              # rebuild every map, in about a minute
git status bartleby/runtime/game/data/zone_maps           # the maps that changed
uv run python tools/build_zone_maps.py $ARGS --compare --zone <a changed zone>
```

`--verify` names every zone whose map-building entries changed (`changed:`), lost its wad
(`no wad:`), or has no map (`no map:`, a zone newly in `zone_nav.json` or a bot). It cannot see a
change in Root.wad's templates, a mob's trigger radius or what a placed object does, which is
why the rebuild runs anyway: the build is deterministic, so an unchanged zone writes the same
bytes, and `git status` lists exactly what the update changed. The type list is the update's,
from step 4. `--compare` plans on a rebuilt map and on its wad, cell for cell; run it on a
changed zone or two. A build that reports `failed:` for a zone has met something the reader
does not know yet, as the world data wads' templates were once. Users' saved copies of a
changed map are rebuilt on their own (`zone_maps.CACHE_VERSION` covers a change to the planner).

What a diff usually means:

| the diff shows | change |
|---|---|
| a new world in `world_names`, `badge_categories` | the world's entry in `zone_nav.json`, `worlds.SPIRAL_DOOR_WORLDS`, its emblem in art extraction's `WORLD_TEXTURES` (the badge category names the texture), a Scales of Knowledge entry or `stat_caps.WORLD_LEVELS_WITHOUT_SCALES` once it has Challenge Mode |
| a new level in `stat_caps` | `stat_caps.MAX_LEVEL`, and what its comments say about the old max level |
| spells renamed | a search of `bots/`, `templates/`, `subgraphs/` and `strategies/` for the old names |

A new world's entry in `zone_nav.json` needs its door named (`test_zone_names.py`), and a
zone's name needs its own wad, so before the install is complete it declares only what can
be named. `tools/zone_graph/main_zones.py --game-data <Test GameData> --world <key>` reads
the world's hub and door from `Root.wad`, which a Test realm install has whole, and
proposes its main zones. `dump_zone_names.py --game-data <Test GameData> --out <scratch>`
then names the zones whose wads are there; merge only the new world's rows into the
shipped file, since every other zone the Test install lacks would drop out. The full
rerun on the day the update goes live replaces the merge.

## 3. Which hooks break

```bash
uv run python tools/game_update/check_hook_patterns.py
```

Every byte pattern in the installed wizwalker, scanned against the live and the Test realm
exe on disk; the code bytes are the same as in a running client, so no client is needed.
**broken** is a hook that will not install on the new build, **changed** a pattern whose
match count moved, which matters to a scan that takes the first match, and **new only** a
pattern written for the new build. The literals that match neither are mostly the code
wizwalker writes into the client, and say nothing. To check the update's wizwalker branch
rather than the installed pin, pass `--source ../wizwalker/wizwalker`: a fixed pattern moves
from broken to new only.

**A pattern that holds can still be wrong.** It says only that the bytes still occur, not
that they are still the site the code meant, nor that what the code does at an offset from
the match is still there. On r811339 the teleport hook's `event_dispatch` pattern held while
landing on a different block's `je`. So for every hook whose other patterns broke, and for
any pattern used with an offset (`+15`, `+24`) or whose overwritten bytes are replayed from
the bytecode, look at the code around the match on both builds.

`AUTOBOT_PATTERNS` (`memory/handler.py`) is the one to look at first: it finds the code cave
every `SimpleHook` is written into, so when it breaks, every such hook does too.

**KingsIsle builds the client with two compilers, and has switched between them both ways**:
the old one for r806919, r812087 and r814353, the new one for r811339 and r813697. The two
share almost no prologue, so a hook whose site each compiles differently keeps a pattern for
each: `AUTOBOT_PATTERNS` holds two, tried in turn, and a `SimpleHook` lists one `HookSite` per
shape in `sites` (the drops hook does), whose bytecode then replays what the jump overwrote by
reading it from the site. **Keep the pattern for the build that just went away**: the next
update may bring its compiler back, as r814353 did two days after r813697.

**`VideoManager`'s two patterns** (`memory/memory_objects/video_manager.py`) find no hook site,
so a broken one costs resizing and nothing else: it raises before anything is written, and the
client keeps its size. `_SLOT_PATTERN` is the base constructor's store of `this` in the
manager's static slot. `_FRAME_PATTERN` is `GamebryoClient::VidRestart`, the function that
applies a pending mode change, from `mov rbx, rcx` on, past its prologue. Its code is read at
fixed distances from the match for the device pointer (twice, which must agree), the device's
size and the pending byte's clear. The pattern can hold while one of those moves, which raises
`VideoManagerError`. To replace `_FRAME_PATTERN`, find VidRestart by the strings it names
(`find_function.py --string "GamebryoClient::VidRestart() - Presenter failed to restart!"`,
which gives it on both builds at once); the frame function, `GamebryoClient::PreRender`, tests
the byte and calls it, and r806919 and r812087 inlined it there too. To replace `_SLOT_PATTERN`,
the manager's class overrides the frame function and calls it directly: the frame function's
one direct caller loads `this` from `r15`, the entry of that override leads to the class's
vtable and so its constructors, and the base constructor they call holds the store, the only
write to the slot but the destructor's clear. BartleBot's `tools/probe_runtime_resize.py slot
<w> <h>`, on one client of the build in the world, compares the answer with what a hook on
PreRender's test captures and resizes there and back.

**The login** (`wizwalker/login.py`) has one pattern of its own, `LOGIN_CALL_PATTERN`, the
login window's call to the game's command dispatcher, and borrows `RootWindowHook`'s site. A
broken one costs nothing but the way in: the launcher types the login instead, as every launch
did before 2026-11-16, and logs why. The pattern matches twice on the new compiler's builds and
once on the old one's, and every copy must resolve to the same client global and dispatcher,
read at fixed distances from the match (`+13` and `+18`), or it refuses; look at each when it
changes count.

**The static routes** (`bartleby/runtime/clients/static_routes.py`) are core's own patterns, not
wizwalker's, so `check_hook_patterns.py` does not report them. Each finds a slot the resizer's
config nodes or the key map's bindings hang off, and a broken one costs only time: the finder falls
back to its heap scan, and the session log says why once per client, at INFO (`The static route to
the config nodes missed in process ... (no single pattern match)`), as does the trace's
`config.route` or `key_map.route` span. After a patch, on clients of the new build in the world:

```bash
uv run --no-sync python tools/probe_static_paths.py              # each pattern's matches, both chains against the heap
uv run --no-sync python tools/probe_static_paths.py --search     # the slots found again, when a pattern no longer matches
```

The default run says how often each pattern matched and the slot each gives, follows both chains
with core's own code, and says SAME or DIFFERENT against the heap finders, client by client. Check:

- **The patterns** (`CONFIG.patterns`, `BINDINGS.patterns`), each to match once. A tuple per
  slot, tried in turn, so a build of the other compiler gets a second form beside the old one,
  as `AUTOBOT_PATTERNS` has; none was written for the new compiler (r811339, r813697), so its
  next build is expected to miss both routes until one is. `--search --depth 2` finds the two
  slots from today's targets in about 20 s a client; a new pattern is then written around an
  instruction that stores `this` in the slot, from the code at the probe's references.
- **The offsets:** `CONFIG_SECTIONS` (+0x80; the probe counts the code's uses of each offset
  right after a load of the slot, 64 of them +0x80 on r814353), the std::map node's fields, the
  group's (`GROUP_CHILDREN`, `CHILD_STRIDE`, `CHILD_NAME`) and `HOLDER_BINDINGS` (+0xB0, used by
  one load only, so trust the list's class there, not the count).
- **The checks still hold:** each finder checks the end of its chain as the heap's would, so a
  moved offset is a miss, never a wrong write.

**The config nodes**, when the route misses, are found by name, not by a pattern.
`client_resizer.find_config_nodes` checks the object around each name at fixed offsets. If
those move, it finds no single live pair, and each client gets one warning and keeps its size.
`tools/probe_resize_scan.py`, in BartleBuddy, on a client of the build in the world, says what it
finds, and BartleBot's `tools/probe_runtime_resize.py nodes --dump` shows the bytes.

## 4. The type dump

```bash
uvx --from wiztype==0.1.13 python tools/game_update/capture_type_dump.py
uv run python tools/typedump.py diff tools/r<old>_WizardDev.json tools/r<new>_WizardDev.json
```

The capture runs under `uvx` in wiztype's own environment, since wiztype pins an old
`pefile` that has no place in the project's. Open exactly one client of the build to dump;
it need not be logged in. The capture uses wiztype's own scan when it still matches, and
otherwise finds the type registry by the code that builds it, named on a reference exe
(the live one) where wiztype's scan still works. Its docstring has how; r811339 is the
build that needed it.

**Capture the live build too, before the update ships**, if its dump is not checked in.
Once live is patched there is no client of the old build left, and the dump is the only
record of the layout the current code was written against (`tools/CLAUDE.md`, *Type
dumps*).

A dump is named `r<number>_WizardDev.json` whichever realm it came from. The suffix is the
Test realm's: its `revision.dat` reads `r811339.WizardDev`, live's `r806919.Wizard_1_610`,
and the first dump checked in was a Test realm capture. Everything that finds a dump
matches that name, so the capture keeps it rather than following the realm.

Where a dump goes: `tools/` by default. On the update's branch, the new build's dump goes
in `bartlebot/game/data/` and the one it replaces moves to `tools/` with `git mv`, the rule
`tools/CLAUDE.md` gives, because the branch merges only once that build is live. Never put a
Test realm dump in `game/data/` on `master`: art extraction reads that one at run time,
against the live game's files.

Then the offsets, which a moved field breaks without failing anything: the read just
returns a neighbor's value.

```bash
uv run python tools/typedump.py stale ../wizwalker/wizwalker --old tools/r<old>_WizardDev.json
uv run python tools/typedump.py stale ../wizwalker/wizwalker --old tools/r<old>_WizardDev.json --fix
```

`stale` reads every `read_*`/`write_*` call given a literal offset, takes the property the
old dump has there on the game class of the wizwalker class's name (`GameStats` is
`WizGameStats`), and says where the new dump has it: **moved**, **gone**, or **raw**, an
unreflected member with properties within 16 bytes that moved, which the dump cannot settle.
`--fix` rewrites the moved ones in place, in each literal's own base. **Do not rerun `stale`
against the old dump after `--fix`**: the source then holds new offsets, and the old dump
names their old occupants. Check a fix by pairing each changed line's offset before
(`git show HEAD:`) on the old dump with the same line's after on the new one; every pair
should name one property.

What `stale` cannot see: the wizwalker classes with no reflected game class (the camera
controllers, the scene manager, the duel and quest managers, `GameClient`, the deck and spell
list entries), the `maybe_*` reads on wizwalker's `Window`, each an offset of one subclass
that `stale` checks against `Window` (`SpellCheckBox`'s spell and grayed flag,
`CombatantDataControl`'s participant, which has no reflected class at all; *Record: r815378*),
and BartleBot's own offsets, which are not in classes named for the game's:
`bartleby/runtime/game/wizard_names.py` (`ClientWizPlayerNameBehavior` and `ClientObject`) and
`bartlebot/combat/deck_io.py` (the deck lists, a raw gap of `DeckListControl`). Check
those by hand with `typedump.py at` on both dumps, and the probes `tools/README.md` lists
under *Probes to rerun after a game patch*. wizsprinter reads no offsets of its own.

`stale` only sees what moved between the two dumps it is given, so **an offset a move once
missed stays wrong through every dump after it**. `is_monster` was one: r811339 moved it with
the rest of `CombatParticipant` and `--fix` passed it by, so it read `m_curMaxHP` until
r814353. `misnamed` checks every offset against the new dump alone, and reports each whose
property is not the one its accessor is named for:

```bash
uv run python tools/typedump.py misnamed ../wizwalker/wizwalker/memory
```

It should report nothing. A finding is a wrong offset, or an accessor named for the same
thing in other words, which goes on its `_ACCEPTED_NAMES` once checked.

**`GameClient`, which has no reflected class**, is checked another way. Most of its fields are
found by patterns over the client's code that read the offset out of an instruction: the
camera fields from the client's own camera switches, which the patterns name none of, so they
follow a move. The rest are fixed offsets, checked in a live client against what else knows
them: the root object is the top of the player's `parent()` chain, `player_gid` is the
player's global id, `character_registry` is what `Client.character_registry`'s pattern finds.
Each says how it was checked beside it. Look for the code that uses a fixed offset (an
instruction whose displacement it is), and the strings it names, before trusting it.

## 5. Replacing a broken pattern

Check Laurenz's wizwalker first (`docs/UPSTREAM.md`); she often has the fix before we
look. When she does not, `find_function.py` does the finding, with capstone for the
disassembly (not a project dependency, so `uv run --with capstone`):

```bash
uv run --with capstone python tools/game_update/find_function.py --pattern 'rb"<the old pattern>"'
uv run --with capstone python tools/game_update/find_function.py --string "<a string it names>"
```

The first says, on the live exe, which function the old pattern matched (its bounds from
`.pdata`, the x64 unwind table that lists every function), where in it, its callers, and
every string it names. The second finds the function naming that string on both builds,
and prints both openings side by side to write the new pattern from. Then:

- **Find what the old pattern matched on the live exe**, and what the code there does.
- **Anchor on what the code does, not on its bytes.** r811339 was rebuilt with different
  code generation: not one getter of the shape wiztype's target had survived, though the
  getter itself had. Constants, field offsets and the order of operations survive a
  recompile far better than prologues and register choices do.
- **A function that names no string** is found by what else survives: a field offset it
  reads that the type diff says did not move, the function it calls, its size and its
  number of callers. List every site of that kind on both builds; they tend to come in the
  same order, and the counterpart is the one whose size and callers agree.
- **Try the smallest change first.** Compare the old match's function with its new
  counterpart instruction by instruction: often one stack slot or register moved, and a
  wildcard on that byte gives a pattern that matches once on both builds, which keeps the
  library branch running against live too. Rewrite the pattern only when the code around
  the site was really recompiled.
- **Prove the new anchor on the live exe first**: it has to find what the old pattern
  found there, at the same address, before its answer on the new build means anything.
- **Count, don't assume.** Where an anchor matches several sites, take one by position
  only when both builds have the same number, in the same order, and say so in the code.
- **A pattern can carry a size, too.** Where the code assumes something about what the
  match finds beyond its start, check that against the new build. `AUTOBOT_SIZE` is the
  case: wizwalker zeroes that many bytes from the autobot's start, and on r811339 the
  function had shrunk below it, so the old size would have overwritten the code after it.
- **Then a test in wizwalker** that runs the new pattern over the prologue assembled with
  made-up operands, and one that it does not match the prologue alone, where that is
  shared (`tests/memory/test_handler.py` is the pattern). The game's own bytes stay out of
  the repo, as its art does.

## 6. Running against the update

The update's wizwalker branch is neither pushed nor pinned, so it goes into the venv by
hand, as a normal install of the checkout, never an editable one: wizsprinter installs
into `wizwalker/extensions/`, and an editable wizwalker hides it, which breaks every
wizsprinter import.

```bash
uv pip install --no-deps --reinstall ../wizwalker   # the checkout, on the update's branch
uv run --no-sync python tools/game_update/smoke_test_client.py
uv sync                                              # the pin again, when done
```

Every command needs `--no-sync` while it is in, or the first plain `uv run` puts the pin back
without a word (`docs/UPSTREAM.md`, *Bumping a pin*). That includes `uv run --with capstone`
for `find_function.py`: `--with` adds to the environment but still syncs it first, and its
"Uninstalled 1 package" is the branch going. Reinstall after each change to the checkout; the
install is a copy. Check which is in before trusting a run against a client:
`uv run --no-sync python -c "import wizwalker.memory.handler as h; print(h.HookHandler.AUTOBOT_SIZE)"`.

The smoke test hooks one client, in the world, and goes through each hook and offset group a
bot uses, saying which failed; `--in-duel`, run in a fight, reads every participant. Close
BartleBot first. Then a bot: start the Test realm client by hand, log in, and run BartleBot
with `uv run --no-sync python bartlebot.py`, which attaches to it.

**A client started by hand misses what BartleBot does at launch**, since BartleBot's game
folder is the live install: chiefly `QuickFriendTeleport = 0` in `Bin/config.xml`
(`launcher/launch_profile.py`). With the game's *Options › Gameplay Options 4 › Dblclick Go
To Friend* on, a click on a friends list row closes the list instead of opening the
friend's profile, and grouping and every friend port fail as if the friend were not on the
list. Turn it off on each Test realm character before a team run; it cost r811339 an
evening of looking for a patch fault that was not there.

## Record: r811339 (Ahmarra)

Found on the Test realm on 2026-10-21, against live r806919. Its dump was captured the same
day (`tools/r806919_WizardDev.json`); the one checked in before was r800294's.

- **Game data:** the world Ahmarra (124 zones; hub `AH_Z00_BaleFlotilla`;
  `AH_Z04_PrimalArchipelago` links to every world's spiral chamber), its badge category,
  the level cap raised to 190, 409 new spells and 182 renamed (nearly all Beastmoon `BG_`
  cards, none named by shipped content), four spells moved school. Nothing removed from
  the zone map. Key rebinding arrives: `Data/GameData/LocalInputBindings.xml`, and new
  `InputBindings.xml` and `InputActions.lang` in `Root.wad`.
- **Game data on the branch:** the `Root.wad` snapshots regenerated (badge categories,
  spell names and schools, stat caps, world names); `MAX_LEVEL` 190, so Darkmoor (180) now
  scales a level 190 player; Ahmarra on the World Gate list (`SPIRAL_DOOR_WORLDS`), with
  its emblem (`Button_World_Ahmarra`, the texture its badge category names). In
  `zone_nav.json` it has only its hub and door, Bale Flotilla, the one main zone whose wad
  the Test install had; its name is merged into `zone_names.json` from a Test realm dump
  (English only so far). Still waiting on the world's wads: the other main zones
  `main_zones.py` proposes (`AH_Z01_WesternSea`, `AH_Z02_FloodedCity`,
  `AH_Z03_IslandOfTheStorm` and its `_B`, `AH_Z04_PrimalArchipelago`, `AH_Z05_EasternSea`,
  `AH_Z06_ForbiddenCity`, `AH_Z07_AkashicCityB`, `AH_Z08_AkashicCityY`,
  `AH_Z09_AkashicCityW`, `AH_Z10_DarkWaterTrench`), the zone, entity and reagent snapshots,
  Ahmarra's World Gate and links, which need recording in game, a Scales of Knowledge entry
  once it has Challenge Mode, and a `bots/` folder once a bot for it exists (the folders
  after it renumber then). **None of it is on `master`:** the walk-planner merge reverted
  it, along with `game/data/`'s r811339 dump, where `master` ships live's r806919 instead.
  The rest of the branch (the tools, the key bindings and this record) did merge.
- **wiztype:** its scan no longer matched; `capture_type_dump.py` was written for it. The
  registry is the first of four map globals built the same way in both builds
  (`0x3372898` live, `0x379c618` on r811339). 7,033 types, from 6,981 on live.
- **Type layout:** 168 classes changed from r806919. Among them `ClientObject`
  (`m_turnSpeedMultiplier` added), `CombatParticipant` (+8 up to `m_shadowSpellEffects`, -8
  from `m_deathActivatedEffects`), `ClientObjectInfo` (+8) and `ClientWizPlayerNameBehavior`
  (`m_isRaidVisitor` added). Against r800294 it is 219: 51 had already changed by r806919,
  among them the UI controls' `Grayed` fields renamed `Greyed`, which is why a diff runs
  from the live build's own dump.
- **In game, 2026-10-21:** `smoke_test_client.py` passed every check on a Test realm client
  (each hook, the moved `m_fScale`, a teleport of +40 that landed at +40.0 and back to 0.0),
  then BartleBot ran a solo bot through a fight, and a two-player team bot five times in a
  row: pre-run grouping added P2 and sync ported P2 through the friends list every time.
  The team failures before those five were the game's *Dblclick Go To Friend*, on in the
  hand-launched clients (section 6), not the update.
- **Offsets:** 127 in wizwalker moved, all in `combat_participant.py` (+8 up to
  `m_shadowSpellEffects`, -8 from `m_deathActivatedEffects`) and `core_object.py`
  (`m_nMobileID`, `m_fScale`, after the new `m_turnSpeedMultiplier`); `--fix` rewrote them
  and every pair checked. `CoreObject.parent()` at 208 is raw and stays: the block from
  `m_fScale` to `m_inactiveBehaviors` (224, unmoved) shrank by four bytes, which an 8-aligned
  pointer at 208 does not need. `WizGameStats` did not move. BartleBot's own (`m_characterId`
  at 0x1C0, `m_nameKeys` at 0x160, `m_eGender` at 0x1B0, `DeckListControl`'s layout) are
  unchanged; `m_isRaidVisitor` went into padding.
- **Hooks:** nine patterns broken. Their replacements:

| pattern | hook | replacement |
|---|---|---|
| `AUTOBOT_PATTERN` (`memory/handler.py`) | the code cave of every `SimpleHook` | The cave is `AutobotManager::Initialize`, found on both builds by the string naming it. Recompiled with a `mov rax, rsp` frame and an EH state store; the new pattern runs from that prologue to the body's first `cmp byte [rax+?], 0; je`, which it alone of 296 such prologues has. The function shrank from 4,188 bytes to 3,975, so `AUTOBOT_SIZE` went from 4,100 to 3,968; every hook at once reserves 1,050. |
| `ClientHook.pattern` | the current client | The site names no strings. Found by the field it reads, `[reg+0x1C0]` (`ClientObject.m_characterId`, which the update did not move), straight after the getter's result: six such sites on each build, in the same order, and the one in a function of 230 bytes and 8 callers on live is 240 and 8 on r811339. Only the stack slot of the next `mov rdi, [rsp+?]` moved (0x38 to 0x40), so that byte is a wildcard and the pattern matches once on both builds. |
| `MovementTeleportHook.pattern` | teleport | The client object's set-position function (`rcx` the object, `rdx` the position), found by its position store `movsd [rcx+0xA8]; ...; or dword [rcx+0x160], 1`. r811339 gave it a longer prologue, which the old site (`push rdi; sub rsp, 0x20`, replayed from the bytecode) sat in. The hook now goes on the first instruction after either prologue, `mov rbx, [rcx+0x1B8]`, 7 bytes with 2 `nop`s, and the bytecode replays whatever it overwrote, read from the site. Matches once on both builds. |
| `MovementTeleportHook` `inside_event_je` scan | teleport | The movement function has two collision blocks, each a `[rax+0x10]` call on `[rdi+0xA0]` and then an event dispatch `[rax+0x18]`; the patched one hands the call a stack buffer (`lea r8, [rsp+?]`), the other `r8 = r15`. The stack slots the old patterns named swapped between the blocks on r811339, so `event_dispatch`'s pattern still matched, on the **other** block's dispatch. Now the check is found by its `lea r8` (a fixed-width lookbehind, so the match is the `je`), and the dispatch as the first `[rax+0x18]` call's `je` after it. Both find exactly the live pair on r806919. The `je`s at +15 and +24 of `\x8B\x5F\x70\xF3` were checked too: the same on both. |
| `DropsToggleHook.pattern` | drops | The function that sends the "Loot" event, hooked at entry to return 0. Found by the string: an immediate (`mov dword [rsp+?], 'Loot'`) on r806919, a `lea rdx, [rip+"Loot"]` on r811339, which turned both of live's inline "Loot"s into `.rdata` references (two referrers became four). New pattern from r811339's prologue through that string's setup, which only it has; the jump overwrites `sub rsp, 0x68` and the EH state store, 13 bytes, replayed from the site. New build only: live's prologue is a different shape. |
| `RootWindowHook.pattern` (held) | the root window | Not broken, and wrong: its pattern wildcards the site, `mov rcx, [reg+0xD8]`, but its bytecode named `r13`, both reading the window and replaying the instruction, and r811339 loads from `r15`. It would have exported garbage and loaded `rcx` from it, ahead of a vtable call. The pattern now asks that the site load `rcx` (ModRM `0x88`-`0x8F`, not `0x8C`, which takes a SIB byte), and the hook replays the instruction as read and then exports `rcx`, naming no register. Found by comparing every hook's replayed bytes with its site on both builds; the other five matched. |
| `ChatHook.pattern` | chat | Deferred: neither BartleBot nor wizsprinter activates it (`activate_all_hooks` does not). |
| `ChatSendHook._SEND_PATTERN` | sending chat | Deferred, as `ChatHook`. |
| `ChatSendHook._BUDDY_PATTERN` | buddy requests | Deferred, as `ChatHook`. |
| `_SSM_CONSTRUCTOR_PATTERN` (`social_systems_manager.py`) | the social systems manager | Deferred: BartleBot reads group state from the UI instead, the memory route being dead already (`clients/group_manager.py`). |

- **Key rebinding:** bindings belong to the account, not the install, and each client holds
  its own in memory, one `InputBindingList` (`tools/probe_binding_memory.py`); the shared
  `LocalInputBindings.xml` holds one account's at most. A binding with a modifier did not
  reach the game by any of three ways of sending it (`tools/probe_key_bindings.py`).
  The game names the main `.` key `comma` and the `,` key `period`, swapped (seen binding by
  hand on 2026-10-22, and pressing each code opened the other's action), which reads as a bug
  KingsIsle may fix; the live build kept it (*Record: r813697*). Whether the numpad `.` key,
  code `0x6E` with no name in the game's table, lands on N's binding, as sending `0x6E`
  toggled the compass (N) here, is untried for want of a numpad. `docs/KEY_BINDINGS.md` has
  the rest: how BartleBot reads a client's bindings, and what a press of an action can use.

## Record: r813697 (Ahmarra live)

Live on 2026-11-16, read against the Test realm's r812087, since no copy of r806919 was kept.

- **The code is r811339's.** r812087 had put every hook site back to r806919's bytes, and
  word was that KingsIsle had gone back to the old compiler. Live did not: wizwalker's
  r806919 patterns for the autobot, the client, teleport and drops match nothing on it, and
  the r811339 replacements match once each. Every site disassembles as r811339's did,
  including the bytes the hooks replay by hand, and the autobot function is 3,975 bytes
  again. The type dump has no class whose layout differs from r811339's; 9 are new (the
  school-switch spell effect and its element, and `ZoneAdjectiveChangeList`). So a Test realm
  build that walks a change back is no promise that live will.
- **In game:** `smoke_test_client.py` passed every check on a live client, and a 12,842-unit
  teleport across Olde Town held 15 s each way with no reset: the server-side reset of long
  teleports Ahmarra first shipped with has been rolled back (`docs/WIZARD101.md`, *Moving*, has the
  resets as they were). The `comma`/`period` swap is still there.
- **BartleBot's game data** was regenerated from the live install the same day, and
  r813697's dump went into its `game/data/` with r806919's moved to `tools/`; the r811339
  data `master` had held back was replaced by it, not restored. **A live install fetches a
  new world's zone wads on first visit too:** this one had only Bale Flotilla's of
  Ahmarra's, so its zones and entities in the snapshots are the hub's, and the rest of the
  world's wait on a rerun once each zone has been visited, with its links recorded in game.
- **The video manager's `_FRAME_PATTERN`** matched nothing, so resizing a running client failed
  before it wrote, until wizwalker `78929a9` (BartleBuddy #30). r813697 no longer inlines
  VidRestart into PreRender, and the old pattern was over the inlined copy; the new one is
  VidRestart's own body, which r812087 also has, at the same distances. The field offsets did
  not move: the pending byte +0x222A3, the device +0x222A8, its size +0x1C and +0x20. The
  size's registers did, from `esi`/`r14d` to `edi`/`esi`, so their check takes any.
- **The login window** came with its account field moved to its first child and its password
  field saved focused, and the launcher's typed login, a tab between the two, stopped getting
  in: the focus it typed into was no longer the account field's. The launcher now sends the login through the client's memory, the command
  Deimos' wizlaunch calls (`wizwalker/login.py`), and types it only when that fails.
- **Character select** moved its focus the same way: Enter no longer takes Play, and Space
  does, so auto-select presses Space (`auto_select.press_character_select_play` says what
  clicking `btnPlay` instead would take, if a later patch moves it again).
- **Broken and not yet replaced:** the chat and social systems manager patterns,
  deferred as on r811339.
- **Tools:** `dump_zone_names.py` cannot read the new zone records with the r806919 dump as
  its type list, and reads them with r813697's, which is why the new build's dump goes into
  `game/data/` before the snapshots are regenerated.

## Record: r814353

Live on 2026-11-19, three days after r813697, with no Test realm build ahead of it. Read
against the Test realm's r812087, since no copy of r813697 was kept.

- **The old compiler is back.** Every wizwalker pattern matches r814353 as often as r812087,
  and the old compiler's autobot, drops, client and teleport sites are there again;
  `AutobotManager::Initialize` is 4,188 bytes, as on r806919. The new compiler's patterns,
  which r813697 needed, match nothing. The autobot's failing took every `SimpleHook` with it,
  and so the first visible break was the launcher: with no root window hook the UI tree never
  read, and auto-select could not tell a loading screen from character select. The fix keeps
  both compilers' patterns (section 3). The login through memory was unaffected: its own
  patterns held, and it uses no autobot.
- **Every hook site and replay checked by hand on both old-compiler builds:** the bytes the
  player, stat, quest, client and render context hooks replay are the bytes at their sites,
  the root window hook reads `r13` again, and the teleport site, its collision `je` and its
  dispatch are r812087's.
- **The mouseless cursor's flag clear** moved the window into `r14` and zeroes `esi`
  (`41 C6 86 90 01 00 00 00 33 F6`), so its pattern broke and clicks sent while the real
  cursor was elsewhere were dropped. That came with r812087's code, not the compiler: r812087
  has it too. Both forms are kept. The looser `C6 86 ... 33 FF` finds the mouse-look flag on
  r814353 instead, and forcing that on drops every click.
- **Type layout:** no class changed from r813697. The dump showed `is_monster` wrong since
  r811339 (420, `m_curMaxHP`; it is at 428), and `misnamed` (section 4), written for it, found
  four older ones: `ReqHangingEffectType`'s four fields 4 low, `SpellEffect.rank` on
  `m_shadowPactCasterSC`, and a `Duel.duel` bool inside `m_maxArchmasteryTeam0`, now
  `max_archmastery_team0`/`_team1`.
- **`GameClient`**, checked statically and in a live client: the camera controllers are
  shared pointers from 0x222D0 (elastic 0x222D0, free 0x222E0, selected 0x22300, the freecam
  flag 0x22318), 8 past where wizwalker read them since May, and the call that selects one is
  vtable slot 0x498, not 0x478, so freecam set its flag and never switched. Every camera
  pattern was dead, each naming an offset of years ago in its bytes; the new ones are anchored
  on the client's camera switches and read the slot too. Also wrong and fixed: the frame rate
  (0x21A7C), account permissions (0x21DC4), membership (0x21DC8), the presenter's fallback,
  the fishing manager (0x231D0; 0x231A8 is an id), the root object (0x21378), `player_gid`
  (0x213A8), `machine_id` (0x21508) and the character registry (0x227A0). `user_id`
  (0x21258), which core's account identity reads, was right.
- **In game:** `smoke_test_client.py` passed every check on a live client, and a freecam round
  trip switched the camera and back.
- **Game data:** one Beastmoon spell renamed (`Quick Recovery` to `Steady Recovery`), seven
  Ahmarra NPCs, three cages named, two Arcanum interiors. Core's snapshots are unchanged.
- **The chat and social systems manager patterns:** the manager's constructor matches once
  again; the chat hook's patterns match 10 and 4 times, their sites unchecked. Nothing of ours
  activates either.
- **The static routes** were found on this build (2026-11-20, `tools/probe_static_paths.py`): the
  config object's slot at `+0x33BD0B0` and the bindings holder's at `+0x33BD518`, each pattern
  matching once, and once too on the Test realm's r812087 exe on disk, at `+0x33A06D0` and
  `+0x33A0B38`. Both finders take them first since then.

## Record: r815378

Live on 2026-11-24 (`r815378.Wizard_1_620_0_Live`), with no Test realm build ahead of it.
Read against r814353, whose dump was checked in.

- **Auto-combat passed every round**, for every wizard, before the strategy was read:
  wizsprinter found no combatant window holding its own client and gave the turn up, and
  no card in any hand had a readable spell. Hooks, follow, auto-select and the duel's own
  participant list all worked, and so did every check `smoke_test_client.py --in-duel` then
  made, which read the participants through the duel rather than through the combat screen.
  It now goes through wizwalker's `CombatHandler` too, in the planning phase: the client
  among the combatants, each card's name and whether it is castable. Run against the old pin,
  those checks fail the way the fights did.
- **Type layout:** 42 classes changed, all of them `ControlButton`'s subclasses but one
  (`MountItemBehavior`, `m_housingDisplayID` added). `ControlButton`'s unreflected block after
  `m_labelOffset` grew from 44 bytes to 52, so every member after it moved +8, the reflected
  ones (`m_nGroupID`, `m_bChecked`, the checked states) and the unreflected ones after them.
  `CombatParticipant`, `WizGameStats`, `ClientObject` and `Window` did not move. `stale` and
  `misnamed` found nothing: the reads that broke are `Window`'s `maybe_*` (section 4).
- **Offsets**, each found again in a live duel by the type name of what it points at:
  `maybe_graphical_spell` 1104 to 1112 (`GraphicalSpell`) and `maybe_combat_participant` 1888
  to 1896 (`ClientCombatParticipant`). `maybe_spell_grayed` 1208 to 1216, by the same move:
  with a hand holding one card short of pips, that card alone read 1 there, and 0 at 1208
  like the rest. `maybe_checked` read 1028,
  wrong before this build too, and now reads `m_bChecked` at 1044; nothing calls it.
- **Hooks:** nothing broken. Every pattern matches as often as on the Test realm's r812087,
  old-compiler code, and the smoke test's hooks passed in game.
- **In game, 2026-11-25:** with wizwalker `e795605` installed, BartleBuddy ran a four-wizard boss
  fight and every wizard cast. A game crashed in that fight as it was resized; the same crash
  hit three clients on r814353, so it is not this build's.
- **Game data:** six Beastmoon sigil spells renamed (`The Pips Fairy` to `Glorious Unicorn`,
  `Redirect Current` to `Furious Resolve`, I to III), one Ahmarra boss respelled and one NPC
  added; no shipped content names any of them. The live install now holds Ahmarra's other
  zone wads, so `zone_names.json` gained its 140 zones. Core's other snapshots are unchanged.

## Record: r815541

Live on 2026-12-03 (`r815541.Wizard_1_620_0_Live`), with no Test realm build ahead of it. Read
against r815378, whose dump was checked in. No copy of r815378's install was kept, so the hooks
were checked from the Test realm's r812087 exe to live's: every pattern had matched r812087 as
often as r815378 (*Record: r815378*), which makes it a fair stand-in.

- **Type layout:** `Window` grew 8 bytes past its last reflected member, and `ControlButton`'s
  unreflected tail, which r815378 had grown from 44 bytes to 52, went back to 44. So every member
  of a direct `Window` subclass moved +8 (65 classes: `ControlText`, `ControlButton`,
  `ControlEdit`, the sprites and globes, `DeckListControl`, `SpellListControl`,
  `GraphicalSpellWindow` and the rest), while `ControlButton`'s own subclasses kept theirs, at
  r815378's offsets: `ControlCheckBox`, `SpellCheckBox` and the unreflected
  `CombatantDataControl`. No other class changed; `ClientObject`, `CombatParticipant`,
  `WizGameStats` and the behaviors did not move.
- **Offsets**, wizwalker `19df452`: `maybe_text`'s `m_sLabel` 736 to 744 and `m_sText` 712 to 720,
  `is_control_grayed` 808 to 816, `GraphicalSpellWindow.m_spell` 712 to 720, the deck list's
  entries 0x300 to 0x308 and start index 0x320 to 0x328, the spell list's entries 0x300 to 0x308
  and start index 0x388 to 0x390, and their card sizes and spacing with them. `maybe_checked`
  (1044), `maybe_graphical_spell` (1112), `maybe_spell_grayed` (1216) and
  `maybe_combat_participant` (1896) stay. `stale` found the lists' reflected moves and `misnamed`
  two of the same lines; neither sees `Window`'s own `maybe_*` reads (section 4), which is where
  the break showed. The lists' unreflected entry vectors and start indexes were taken to have
  moved with their neighbors, and a deck read, an item card toggle and a deck applied through the
  spellbook's pages bore that out. BartleBot's `deck_io` reads the entry vector through wizwalker
  since, rather than through an offset of its own.
- **Seen before the fix:** a team bot's pre-run grouping timed out on the friends list, whose
  label (`lblFriendsList`) never read "Online Friends", and Remember Realm could not read its
  option. Hooks, auto-select and the login worked.
- **Unchecked, and used by nothing of ours:** `maybe_chat_channel_is_active` (1016, in
  `ControlButton`'s tail), wizsprinter's `read_control_checkbox_text` (616, in `Window`'s tail,
  which is what grew), and `TradeWindow`'s offsets, which are an older build's.
- **Hooks:** nothing broken. Seven patterns changed their match count, none a scan that takes the
  first match: `EVENT_DISPATCH_JE` is searched within 0x100 of the collision check, which still
  matches once, and the rest are collectors, disambiguation bytes or file magic. The static
  routes were not probed.
- **In game, 2026-12-03:** with wizwalker `19df452` installed, a four-wizard Captain Nemo team bot
  looped through six fights, its grouping, Remember Realm, deck reads and item card toggle
  working, and a deck was applied through the spellbook's pages.
- **Game data:** `zone_names.json` gained five zones (`EM_Z07_AethyrTestLab`, two
  `KR_Z03_ShadowedCave` interiors, two `WC_Triton_Underwater` hollows); every other snapshot,
  BartleBot's and core's, is unchanged. 324 zones' wad entries changed, and no walk grid did:
  the Challenge Mode copy of Legion of the Deep gained three firm `BossBlocker`s, and the rest
  rebuilt to the same maps. Many of the re-saved zones' sphere volumes carry an empty shape
  record, which `zone_links.parse_volumes` read as `""` until it was taken as `Sphere` like a
  missing one; the planner treated both alike, so only the map files changed.
