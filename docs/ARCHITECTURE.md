# Architecture

How the Bartleby family is put together: one library, bartleby-core, and the products built
from it, BartleBot and BartleBuddy today. Every surface and every lesson lives once, here,
and both apps are built from it. BartleBot's #167 was the plan that got there, one surface a
stage, and it is complete; this file is the part of it that governs code.

## The tiers

| tier | holds | may import |
|---|---|---|
| `bartleby.shared` | the data every product reads and writes under `%APPDATA%/Bartleby/`: accounts, launch profiles, preferences, the strategy library, the vendor's name, share files; the game's deck names by key, with their text per locale (`deck_names`), and its locales; the user's deck sets (`deck_sets`); the running product; and two small helpers, a Qt-free signal (`listeners.Listeners`) and a drag's permutation applied (`ordering.apply_order`) | stdlib, pydantic, keyring |
| `bartleby.runtime` | game clients at run time, with no Qt: launching, the client manager (finding, hooking, naming and ordering clients), the resizer, the state reader, the arbiter and the one input API, movement (following a leader, and planning a route across a zone from its files, on the zone maps core ships: `docs/WALKING.md`), the helpers, a wizard's decks, the one on, and equipping one by its name (`decks`), where the game is installed, the game facts (key bindings, the game's own and a product's hotkeys against them, captions, names, spell names and schools, realms, sizing and tile layouts), combat (running a fight and fleeing one, checking a DSL, holding the first cast, and the Combat Strategies window's Qt-free half: the strategy working set, the summaries, the tags, what a deck holds and the DSL check's child process: `combat/`), reading the extracted game art (`game/card_art.py`), timing and the run trace; and the view models a shared widget draws (`views`) | `shared`, wizwalker, wizsprinter |
| `bartleby.qt` | theming and icons, buttons, labels and pills, the title bar and native frame, window embedding and the client tile, global hotkeys, Streamer Mode; cards and their drag reordering, card columns, sidebar sections, popup menus, dialog footers, the art signal and the Log tab; the player cards and their column; the game view with its launch screen and launch cards, Bar A's game panel and action bar, and the screen fit; the settings rows, the Settings dialog and its Theme and Game tabs, setup's frame and shared pages, and an app's theme; the Combat Strategies window and its editors (`combat/`), with the strategy and deck cards, tag and school pickers and tag pills it is drawn from; the deck sets' cards and editor (`combat/deck_sets.py`) and the picker of a deck's name; an app's startup (`app/`) and the runtime bridge, with the crossing a client manager's tiles take | `shared`, `runtime`, PyQt6 |

Each tier imports only from those before it, so the runtime runs without a GUI and the data
without a game. Core imports neither product. `tests/test_layers.py` holds both rules.

Each tier's `testing/` holds what a product's tests run against core: `SimClient`, a client
with no game behind it, `SimHandler`, the windows a client manager polls (`runtime/testing/sim_client.py`), `SimBackpack`, a simulated client's decks and backpack (`runtime/testing/sim_backpack.py`), the guards (`runtime/testing/guards.py`
and `qt/testing/guards.py`), the render sheet (`qt/testing/render_sheet.py`), the startup
check (`qt/testing/startup.py`), a drag on a `DragReorder` card list (`qt/testing/drag_helpers.py`),
a sample strategy library for a sheet that draws the Combat Strategies window (`qt/testing/sample_library.py`), a made-up art cache (`qt/testing/extracted_art.py`), picking rows in a picker (`qt/testing/picker_helpers.py`), and the per-test widget reaping and the `parentless_shows` fixture every repo's `conftest.py` imports (`qt/testing/widget_lifetime.py`).

## What stays in a product

Code about a product's own concepts stays in it. In BartleBot that is the canvas, nodes,
the FSM, bot options, the bot library and the Bot Combat Strategy; in BartleBuddy, control per
task and the team's objective, the session and the quest map. When a product's need really differs from BartleBot's, for
example Main and Side tiles where BartleBot has one equal grid, the shared module is extended
to cover both, and BartleBot's answers stay identical. It is never forked. A thing neither
product has yet, such as the arbiter, is written here directly.

## The three cuts

A surface moves from BartleBot whole, with its docstring, its tests and its rules, and keeps
its file name. What it needs from BartleBot becomes one named cut, the same three everywhere:

- **A view model.** A shared widget takes a frozen dataclass and emits signals, and never
  holds a wizwalker client. BartleBot builds the view where its client is; BartleBuddy builds
  it from the state reader on the runtime thread. The view models are `bartleby.runtime.views`,
  in the runtime tier so that a runtime thread can build one; the first is `PlayerView`.
- **A settings protocol.** A shared widget that reads settings takes a small `Protocol`, as
  `bartleby.runtime.launcher.launch_profile.LaunchSettings` does, and each product's settings
  object answers it. There is no core settings class to subclass: BartleBot's
  `SettingsManager` is 1,239 lines of bot settings BartleBuddy has no use for.
- **The product.** Name, version, accent, logo background, data folder, dev mode and build kind arrive as
  one `Product` (`bartleby.shared.product`), never as literals in shared code. Code an entry
  point calls takes it as an argument; code reached from deep in a run, such as a message
  naming the app, reads `current()`, which the entry point sets with `use()` first. It is
  Qt-free, since the shared and runtime tiers need the name and folders too; the tree itself
  is the family's, in `bartleby.qt.logo`. `tests/test_product_literals.py` fails on a product's
  name or a version written as a string in core.

## How a product takes core

The three repos sit side by side under one folder, and each product names core in its
`[tool.uv.sources]`:

- **BartleBuddy**, by local path, editable, while core is in motion. It moves to a release
  tag before its first CI build (BartleBuddy #4).
- **BartleBot**, by git URL and a release tag, `tag = "vX.Y.Z"`, since its release build
  cannot build from a path. A release is cut when a product needs a change, and
  `CHANGELOG.md` says what each one breaks (`docs/UPSTREAM.md`, *Core's releases*). A stage
  branch may use the path while it is built; its merge carries the new tag.

A change that belongs to both products goes in core, never copied into one. A stage of a
family plan changes the three repos together: a branch in each named for the stage, merged
core first, then BartleBot, then BartleBuddy, each suite green against the others' merged
trees. The stage's issue lives in BartleBot.

## BartleBot on core

Since Stage 3 of #167 BartleBot imports every module core holds, and holds no copy of one:
`bartlebot/shared/`, its theming, buttons, labels, title bar, client tile and window
embedding, global hotkeys and Streamer Mode, the clients modules core's runtime has, the game
facts, launching, timing, the UI paths and the run trace are core's. Its icons and the three
snapshots core's runtime reads are core's too; its packaged build bundles them under
`bartleby/`, where core's modules look for them. `nodes/node_helpers.py` stays BartleBot's,
with the helpers that read a bot, and imports core's `bartleby.runtime.actions.node_helpers`,
so a node reaches every helper through one module. Since Stage 6, so are its cards
(`CardFrame`, `AddCard`), `DragReorder`, the family pills (`widgets/pills/pill.py`, where its
`tag_pill.py` keeps the bot-tag pills), `SidebarSection`, `RuleHeading`, `LogoDisc`, the layout
helpers, `menu_utils`, `art_signal` and the Log tab. Since Stage 7, so is the client
manager's Qt-free half, below. Since Stage 8, so are the player cards and their column,
`CardColumn` and `PlayerBadge`, also below. Since Stage 9, so are the game view, its launch
screen and launch cards, and the screen fit, below too. Since Stage 11, so are the settings
rows, the Settings dialog, the Theme and Game tabs with the card actions, the game folder row,
setup's frame and its shared pages, and what they are built from: the option gutter, the
search field, the picker popup, `StartCard` and `ArtIconView`, below as well. Since Stage 2 of
BartleBuddy #31, so are its fight runner, its DSL checks with their disk cache, the hold on a
fighter's first cast and the spell-name snapshot (`bartleby.runtime.combat`,
`runtime/game/spell_names.py`). Its `nodes/combat_runner.py` keeps what reads a bot: resolving
a fight's DSLs through its four levels, watching chat for drops, and joining a fight under way
(`FightCenter`, `join_fight`). Since Stage 5, so is the strategy layer under its Combat
Strategies window: the working set, the summaries and the tags, the DSL's vocabulary, slot
targets and card kinds (`bartleby.runtime.combat`), and the spell-school snapshot
(`runtime/game/spell_schools.py`). Its Bot Combat Strategy, which keeps duels and player
strategies of its own, reaches the working set as a `StrategyOwner`
(`combat/bot_strategy_owner.py`); summarizing one, `summarize_bot`, stays BartleBot's. How a
duel's players walk in is core's too: `DuelConfig.entry`, a list of `EntryStep`s in file format 2
(`shared/strategy_models.py`), and the questions every reader asks of it, `entry_steps(n)`,
`team_order(n)`, `starters(n)` and `unstarted()` (BartleBot #337), with the edits the duel editor's
chips make to it, without Qt, in `shared/entry_edits.py`. An own duel in a newer format is read-only,
and the owner holding one is not saved. Since Stage 6, so is the window itself (`bartleby.qt.combat`), with the widgets it is drawn from,
the read side of the game art (`runtime/game/card_art.py`) and what a deck holds
(`runtime/combat/deck_content.py`). Its own `gui/combat_strategies/dialog.py` is a subclass
(below); reading a deck from a client and putting one on it stay `combat/deck_io.py`'s, and
art extraction `game/art_extraction.py`'s, which writes to BartleBot's own folder as before.
Since Stage 7, so is the card of its Settings › Combat (`qt/combat/duel_card.py`), which
BartleBuddy's mob and boss duels are chosen on too, with what is wrong with a choice
(`combat_defaults.choice_notes`).

BartleBot supplies what core's copies cut away:

| core reads | BartleBot hands it |
|---|---|
| `launch_profile.configure(settings)`, a `LaunchSettings` | its `SettingsManager`, whenever the singleton is made |
| `streamer_mode.configure(setting)` | a read of `SettingsManager.streamer_mode` |
| `TitleBar(menu_bar, logo)` | `bartleby.qt.logo.logo_icon()`, the family's tree |
| `group_manager.form_group(..., safety_delay=)` | the user's Safety Delay at every call; core's default is BartleBot's 3.0 s |
| `run_trace.start(slot_of, directory)` | `controller/run.py`'s `start_run_trace`, which traces only in developer mode, under `logs/trace/` |
| `product.use(product)`, `configure_logging(product, settings)`, `SingleInstance(product)` | `bartlebot.packaging.product.product()`, built at startup, and its `SettingsManager` |
| `GameAction`, which names the movement keys BartleBuddy holds | `run_probe.PRESSED_ACTIONS`, the actions a run needs keys for |
| `LogPanel(settings)`, a `LogSettings` | its `SettingsManager`; it clears the panel itself as a run starts, when `clear_log_on_run` says to |
| `ClientManager(handler, settings, game_view=)`, a `ClientSettings` and a `TileView` | its `SettingsManager` and its `GameView`, from its own `ClientManager`, a subclass |
| `PlayerColumn(verbs, card_factory=)`, of `PlayerView`s | its `ClientSection`, a subclass, with the Entities and UI Tree verbs and a `ClientCard` per client |
| `GameView(settings)`, a `GameViewSettings` | its `SettingsManager`, through `game_view_panel.new_game_view` |
| `GamePanel(game_view, action_bar)`, an `ActionBar` of `BarAction` groups | its `GameViewPanel`, a subclass, with an `AuthoringBar` over `AUTHORING_GROUPS` |
| `screen_fit.configure(settings, panes)`, a `FitSettings` | an adapter reading whichever `SettingsManager` is current, and `gui/window_panes.panes`: its two sidebars at their measured floors and the bot canvas |
| `settings.store.configure(settings)`, a `SettingsStore` | `SettingsManager.instance`, so whichever singleton is current answers, handed as `settings_manager` is imported |
| `rows.declare_folds(defaults)` | its three folding groups, declared as `gui/settings` is imported |
| `SettingsDialog(tabs)`, `SettingsTab`s | its `SettingsDialog`, a subclass listing its seven tabs |
| `AccountsTab.AUTO_SELECT_DETAILS` | its `AccountsTab`, a subclass adding that crash recovery reads the setting too |
| `FirstRunDialog(pages)`, `needs_asking(prefs, page_types)` | `setup_pages`, the shared pages with its texts and setup area and its own four, and its `needs_asking` over their types |
| `apply_app_theme(app, mode, custom)` | its theme setting, at startup and on Settings' OK |
| `StartCard(pill=)` | a template's Source pill, on New Bot's and the Templates dialog's cards |
| `run_fight(clients, dsls, numbers, time_limit=, log=)` and `CombatRun(numbers, log, time_limit)` | the DSLs `resolve_combat` reads from its four levels, `machine.log`, and what follows from the result itself: the flee limit (`note_flee`), the drop poll, a stopped bot |
| `run_fight(..., order=)` and `CombatRun(..., order=)`, the duel's order | `DuelConfig.team_order(n)` of the duel `resolve_combat` returns, for a node's fight and an ambient one: its entry's steps flattened, or None when a step holds several players. BartleBuddy sets `CombatRun.order` once it resolves a fight's duel |
| `Follower(..., join_gate=)` and `JoinOrder` | nothing: BartleBot walks its clients in itself (`join_fight`). BartleBuddy's followers share a `JoinOrder`, set to the duel's `team_order(n)` as the leader's fight starts, or held with `wait()` while which duel it is depends on the fight's kind |
| `FirstCastHold.ready(fighter, settled, joined_at)` | `AmbientSession`'s join tasks, and when each helper read in battle |
| `RoundHold(fight_of=)` and `RoundHold.planning_began(round, at, fighter)` | which fight each player is in, from its `FightCenter`, in Handle Combat and in `AmbientSession`; the ambient session also tells the round hold when the fighter's first cast was released, since its `FirstCastHold` held that round first. BartleBuddy hands no round hold |
| `run_fight(..., joins=, round_hold=)`, a `RoundHold`, and `wait_for_planning(members, round)` | Handle Combat's late steps: each late player's join, which waits at its hold point, watches the fight through the players already in it (`wait_for_planning` over `FightCenter.members_for`), and walks in during its round; the `RoundHold` it tells who is due in which round and who is walking in. BartleBuddy hands none |
| `CombatRun(..., casts=, hold=)` | a run's fights hand nothing: every player is cast for, under no hold. Its authoring tools' Auto-combat hands an `Owner.COMBAT` lease on the app's one arbiter (BartleBot #301, Stage 2). BartleBuddy hands the session's answer to who is cast for, asked at each planning phase, and its `Owner.COMBAT` lease |
| `StrategyWorkingSet(..., roots=, owner=, others=, make_owner=)` and `StrategyWorkingSet.from_store(roots, ...)` | the shared library's `(shipped, user)` roots, from `store_roots.resolve_shared_roots`; every Bot Combat Strategy as a `BotStrategyOwner` among `others`, the loaded bot's as `owner`, and a `make_owner` for a bot with none (`load_working_set`). BartleBuddy has no owner, so its working set is the library alone |
| `tag_groups(own_source)`, `facets_match(..., groups)` | `THIS_BOT_SOURCE`, the word on a Bot Combat Strategy's own entries, which its filter chips OR with the library's Source words |
| `CombatStrategyDialog(ws, settings, ...)`, a `StrategySettings` | its `SettingsManager`, for the favorites, from its own `CombatStrategyDialog`, a subclass adding the Bot Combat Strategy's mode and section, Add to library, Export… and F1 |
| `CombatStrategyDialog(deck_link=, archmastery_default=)` | the controller's deck jobs as a `DeckClientLink`, and `deck_io.app_default_apply_archmastery`. BartleBuddy hands neither: its Deck tab has no Import, Apply or New |
| `DuelCard(size, text, chosen, library=, unset=, notes=, window=, same_as_unset=)` | its words, `load_working_set`, the shipped duel as what answers with no choice and as the same as none, `default_choice_notes`, and its own dialog. BartleBuddy hands its library and words, a shared default or the mob duel as what answers, and no `same_as_unset` |
| `fight_kind(client)` | nothing: its fights are its nodes', and an ambient one runs the same default either way. BartleBuddy picks the duel by it |
| `duel_members(client)` and `own_id(client)` | nothing: its fights are its nodes', and `FightWatch` groups an ambient one's players itself. BartleBuddy tells its wizards' fights apart by them |
| `TagPickerButton`, `TagPill`, `TagChip` and `tag_sections`, which take a `TagVocabulary` | the bot and subgraph vocabularies, `gui/widgets/pickers/tag_vocabularies.py` |
| `card_art.own_art_dir()` and `card_art.icon_path(key)` | where its extractor writes, and its own icon keys (`game/bot_art.py`) |
| `dsl_check_cache.cache_path()`, by `product.current()` | `product.use`, at startup, so the cache stays under `BartleBot/cache/` |

### The client manager, in two halves

Core's `bartleby.runtime.clients.client_manager.ClientManager` finds the game windows, hooks
each in the background, ties each to an account (by its launch title or the user id it
reports), learns each account's characters, tracks launches, holds the slot order, and
unhooks and rehooks. It publishes on `Listeners`, which have a Qt signal's `connect` and
`emit`: `clients_changed`, `all_clients_changed`, `wizard_names_changed`,
`clients_reordered` and `clients_removed`. It reads accounts through `ClientSettings` and
hands its tiles to a `TileView`.

BartleBot's `bartlebot/clients/client_manager.py` subclasses it and keeps what a running bot
needs: Qt signals in place of the first three listeners (on a `QObject` of their own), the
machine handed each published list, a reorder refused mid-run (`_refuse_reorder`), the drop
tables following `clients_reordered`, and recovery and relogging. Core reports each lost
client on `clients_removed` as a `Removal` (its window, account, slot and title), after
emptying the slot; BartleBot's `_recover_removed` holds the slot in `_pending_recovery`,
which core's slot code honors, and runs the recovery queue. A subclass, not a wrapper:
recovery reads and writes the same ordering, account map and held slots at every step, and
moving it whole kept every line and its tests as they were.

BartleBuddy uses core's manager as it is, on its runtime thread: its session listens to
`clients_changed`, so a reorder or an unhook reaches the team, and its launches go through
`begin_launch` and `end_launch`, with the session's `drive_client_in` as each launch's drive. It
has no recovery until its phase 3.

### Player cards, drawn from views

Core's `PlayerCard` (`qt/sidebar/player_card.py`) draws a `PlayerView` and holds no client, and
`PlayerColumn` (`qt/sidebar/player_column.py`) is the Players tab: the hooked cards in a
`CardColumn`, the unhooked in a section beneath, and the bulk row. `bartleby/qt/CLAUDE.md`,
"Player cards are drawn from views", has the refresh contract a view's builder keeps.

BartleBot's `bartlebot/gui/sidebar/client_card.py` is a `ClientCard`, core's card with its
client behind it: the reads that build the view, XYZ and Enemy as the view's rows, the
Entities and UI Tree verbs, and the freecam pair under the rows. Its `ClientSection`
subclasses `PlayerColumn` and keeps the refresh loop, the account stripe asked for every tick,
and the permutation its `reorder_clients` takes.

BartleBuddy's Team tab (`bartlebuddy/gui/team_tab.py`) is a `PlayerColumn` of `TeamCard`s,
drawn from the session's `TeamView`: Holder as a row, the leader as a badge and a menu verb,
and a control button on the header that opens a menu of the tasks.

### The game view, in two layouts

Core's `GameView` (`qt/game_embed/game_view.py`) holds the game windows a client manager hands
it as `TileSlot`s, pending tiles for the launches still opening, and, while nothing is
embedded, the launch screen: the accounts and the launch profiles as launch cards
(`launch_cards.py`), each judged by `screen_fit` against the game area and refused with its
reason when it will not fit. `screen_fit` asks `game_sizing`'s arithmetic about the product's
panes, a list of `Pane`s; `docs/WINDOW_SIZING.md`, "Panes and tiles are lists", has the rules.

BartleBot hands it nothing more and gets its equal grid. BartleBuddy hands it a
`tile_layouts.Layout` and which wizard is Active (`set_layout`), so the Active wizard has the
Main tile and the rest sit Side; captions per player (`set_captions`); a role icon per player
on each pill (`set_pill_roles`) and the Active wizard's mark (`set_active_player`). It listens
to `caption_clicked` to make that wizard Active, and to `role_clicked` for its role menu, a
press that, unlike the caption's, leaves the keyboard where it was. Under its swap first setting
(`set_swap_first`) a press on a Side tile's game reaches the tile instead, as `body_clicked`,
which makes that wizard Active too.
Its launch screen is built with `editing=False`, offering no verb, Add card or settings link
until BartleBuddy edits accounts itself. Its client manager runs on the runtime thread, so the
tiles cross to the view as queued signals, through `runtime_bridge.TileCrossing`.

### Bar A, from a list of actions

Above the view sits Bar A, core's `GamePanel` (`qt/game_embed/game_view_panel.py`): the
clients connected on the left, what the product is doing on the right, and between them an
`ActionBar` of the product's own buttons. A product hands groups of `BarAction(id, icon,
tooltip, checkable, menu)` and gets 24px `IconButton`s with a divider between groups, a press
reported by id, a toggle's state shown only as `set_state` reports it, and a menu action's
menu filled by the builder `set_menu` was handed. The bar's height is the buttons', whatever
the list, so every product's Bar A fits `GAME_PANEL_CHROME_PX`.

BartleBot's list is its authoring utilities (`AUTHORING_GROUPS`, with `AuthoringBar` turning
the tools' state into each button's); BartleBuddy's is the helpers, the mode and the tile
layout as menus, and Stop all (`gui/game_panel.py`). Neither writes a button of its own.

A name patched in a BartleBot test is patched where its callers read it, and core's helpers
read core's module: `tests/node_helper_patches.py` patches a helper on both modules at once.
A session log drops `bartleby.` from core's logger names, as it drops the product's own prefix.

### Settings and setup, for both products

Settings is core's `SettingsDialog` over a product's list of `SettingsTab`s
(`qt/settings/`). Its rows, cards, folding groups and description links are core's, and so
are the two tabs both products have: Theme, and Game, the vendor's accounts and launch
profiles edited through the card actions every surface calls. A shared tab reads the
product's settings through `settings.store`, a `SettingsStore` the product hands as a
function, so a test's replacement settings are the ones read. BartleBot's tabs are its
General, Bot, Combat, Canvas and Authoring, and BartleBuddy's its General and Hotkeys.

Setup is core's `FirstRunDialog` over a product's list of pages (`qt/dialogs/`), with the
four pages both can ask: the game folder, the accounts, the launch profile and the combat
question. Each reads and writes only the vendor's files, so an answer in one product is an
answer in the other; `docs/FIRST_RUN.md` has the pages. BartleBot adds its four after
Quick or Custom; BartleBuddy asks three, with no Quick or Custom, and the combat question
waits for its phase 2.

A product applies its theme with `apply_app_theme`, at startup and when Settings closes
with OK. BartleBuddy passes its orange as the accents; a custom theme keeps the colors the
user chose.

### The Combat Strategies window, and a product's part of it

Core's `CombatStrategyDialog` (`qt/combat/dialog.py`) edits the shared library, in Library
mode, or picks one entry of it, in Pick. It is a view of a `StrategyWorkingSet`, whose Save is
the only write, so an edit made in one product is there at the other's next open, and one made
meanwhile is a conflict the window asks about. Each product keeps its own favorites.

BartleBot subclasses the window, its page, its card and its About section, through hook
methods core's docstring lists, and keeps what only it has: the Bot Combat Strategy's mode
(its Duel and Player tabs, with the strategy's own entries in a section at the top), the This
bot pill and Source word, Add to library, Export…, the F1 topic, and the bot's name in the Save
confirmation. A subclass, not flags: each hook is one place core asks what to draw, and the
answer core gives itself is the one a product with no owner wants.

BartleBuddy opens core's window as it is, in Library mode.

## Starting an app

Every app of the family starts the same way, from core's pieces in the same order. BartleBot's
`bartlebot.py` and BartleBuddy's `bartlebuddy.py` are that order, with the app's own steps
between:

1. **`product.use(PRODUCT)`**, first: the running app, for the code that reads
   `bartleby.shared.product.current()`.
2. **The keyring backend** (`keyring_backend.use_windows_backend`), before anything reads a
   password.
3. **Qt's diagnostics** (`qt_paint_debug.install`) and `keep_siblings_alien()`, before the
   `QApplication`.
4. **`SingleInstance(product).claim(argv)`**, once the `QApplication` exists. A later launch
   hands its arguments to the running app and exits here, before the log is started, so it
   neither writes a session log nor prunes a real one.
5. **`configure_logging(product, settings, libraries=...)`**: the session file
   `<slug>_<date>.log` under `product.log_dir`, the ten newest kept, and the header naming the
   app, its version and build, and the libraries the app lists. `settings` answers
   `LogSettings`.
6. **`install_excepthook()`**, before the controller: PyQt6 aborts the process, silently, on
   an exception that escapes a slot without one (BartleBot #154).
7. **The app's controller**, which listens for later launches (`LaunchQueue`, `raise_window`).
8. **`exit_skipping_teardown(code)`** once the event loop returns.

Each product's suite checks its own startup with `qt/testing/startup.py`: its entry point's
logging and hook, then an exception in a Qt slot and one in a worker thread, in a process of
its own, must each be logged at CRITICAL with its traceback while the app runs on.

| module | holds |
|---|---|
| `bartleby.shared.product` | `Product`, `use`, `current` |
| `bartleby.qt.app.logging_setup` | the session file and its header, the GUI bridge (each record as a `LogEntry`), the excepthook, the turn trace |
| `bartleby.qt.app.single_instance` | `SingleInstance`, `LaunchQueue`, `raise_window`; the pipe's name is the vendor's, the product's and the user's |
| `bartleby.qt.app.app_exit` | `exit_skipping_teardown`, past the teardown that crashed in sip on quit |
| `bartleby.qt.app.ui_state` | `UiState`: view state the app may lose, folds and each window's place, in the product's `ui_state.json` |
| `bartleby.qt.debug.qt_paint_debug` | Qt's own messages into the log, with a stack for a QPainter error |
| `bartleby.qt.offscreen_warmup` | the first offscreen render, paid on a show rather than on the first drag |
| `bartleby.qt.runtime_bridge` | `RuntimeThread` and `RuntimeSignals`, for an app whose runtime runs on a thread of its own |

What differs between the two is the loop. BartleBot runs one qasync loop for everything, and
BartleBuddy runs Qt's own `exec()` with its runtime on a `RuntimeThread` (below). So the Log
tab's records reach BartleBot's through `add_gui_callback`, and BartleBuddy's through
`add_gui_callback(signals.log_record.emit, any_thread=True)`: with no asyncio loop on its GUI
thread, a record logged on the runtime thread crosses by the queued signal instead.
BartleBuddy's window comes back where it closed, from `UiState`.

## Where the runtime runs

Anything synchronous on Qt's thread holds every coroutine on a loop that shares it. A tile
resize waits for the game's window thread to answer a move, which BartleWorks/bartleby-core#9 (BartleBot's #285) measured
at 1.1 to 1.4 s, and an embed at up to 3.6 s. So the two products differ, by what their
runtime does:

- **BartleBuddy runs its runtime on a thread of its own**, a plain asyncio loop
  (`bartleby.qt.runtime_bridge.RuntimeThread`), because a follower steers every `FOLLOW_TICK`. Only
  snapshots cross out, as queued signals, and only commands cross in, as coroutines.
- **BartleBot runs everything on one qasync loop.** Its nodes press, read and wait; nothing
  of its steers on a tick, so a held loop delays a node without walking a wizard off course.

The difference was measured, in Stage 4 of #167, by BartleBuddy's
`tools/probe_follow_jitter.py`: three followers on `SimClient`s under BartleBot's GUI load,
four embedded tiles with one resized every 10 s and each move held 1.2 s, for 5 minutes per
model. On one loop, every resize stopped every follower for 1.27 s, and all 29 broke the
rule that no steering gap through a resize may reach 250 ms. On the runtime thread the GUI
was held as long, and no follower went more than 66 ms without steering. The probe's
docstring has the full table.

What follows for core:

- **A runtime that drives clients on a tick runs off Qt's thread.** The GUI never holds a
  runtime object; it gets the snapshots and view models that cross, which is what the view
  model cut is for. `RuntimeThread` and the crossing are core's, in
  `bartleby.qt.runtime_bridge`, product-free, since Stage 5 of #167.
- **Code in `bartleby.runtime` assumes no Qt and no particular thread**: it runs on whichever
  loop calls it, BartleBot's qasync one or BartleBuddy's own.
- **A tick is 62.5 ms on Windows, not 50.** `asyncio.sleep` wakes on the system's 15.6 ms
  timer, on either loop, so a cadence is rounded up to a whole number of ticks.

## How the rules reach a session

Instructions only help where they load. A Claude Code session loads its repo's root
`CLAUDE.md` at the start, and a subfolder's `CLAUDE.md` when a file under it is read, but
never a file outside the repo it was started in, and its memory is per repo. So:

| rules for | live in | loaded by |
|---|---|---|
| the family | core's `CLAUDE.md` | each product's root `CLAUDE.md`, which imports it (`@../bartleby-core/CLAUDE.md`) |
| Qt code | `bartleby/qt/CLAUDE.md` | BartleBot's `bartlebot/gui/CLAUDE.md` and BartleBuddy's `bartlebuddy/gui/CLAUDE.md` |
| driving a client | `bartleby/runtime/CLAUDE.md` | BartleBot's `bartlebot/nodes/CLAUDE.md` and BartleBuddy's `bartlebuddy/runtime/CLAUDE.md` |
| tests | `tests/CLAUDE.md` | each product's `tests/CLAUDE.md` |
| the user's preferences | `~/.claude/CLAUDE.md` | every session, in every repo |
| landing and planning | the `merge` and `epic-plan` skills, in `~/.claude/skills/` | every session, when the task calls for one |

An import is a relative `@` path at the top of the importing file, so a subfolder's rules
still load only when its files are touched. Claude Code asks once, per repo, before it
follows an import out of the repo; until that is approved, a session sees the product's own
rules alone. `/memory` lists what loaded.

A rule exists once. When one moves here, it is deleted from the product it left, and
`tests/test_rule_files.py` fails on a section heading found in two files across core and the
sibling checkouts that import it, and on a root `CLAUDE.md` of 200 lines or more, since a
root file loads in full every session.

## Guards and render sheets

A rule kept only in a document erodes, so each convention a test can read from the source is
a guard: a function taking a package root and an allowlist, returning the offenders and the
allowlist entries that match nothing. Core runs them over `bartleby/`, and each product over
its own package. An allowlist entry carries the reason it is exempt, and may name a whole
module: BartleBuddy listed each stand-in for a BartleBot surface that way, naming the stage of
#167 that deleted it. BartleBuddy's allowlists have been empty since Stage 11, so a new
entry there is a new exception and needs its own reason.

| guard | holds |
|---|---|
| `theme_refresh_offenders`, `mixin_misuse` | a widget that bakes in a theme value re-derives it on a switch |
| `literal_font_sizes` | every font size comes from a token |
| `bare_buttons`, `extra_primaries`, `compound_widget_qss` | the button vocabulary, one primary per surface, no QSS that breaks a compound widget |
| `modals_in_coroutines` | no coroutine opens a modal (the qasync rule) |
| `fixed_key_presses` | every game action is pressed by the account's binding |
| `core_copies` | no module of a product is a copy of one of core's: the same file name and, imports and docstrings aside, the same code |
| `product_literals` | no string in core names a product or a version; run by core alone, over `bartleby/` |

A render sheet is a product's surfaces, each built with sample data at a fixed size,
rendered offscreen in the light and dark themes. Each product's `tools/render_sheet.py` lists
its surfaces and writes the PNGs; `--compare` names every surface whose pixels differ from
another run. A stage renders BartleBot's sheet on `master` before it starts and on its branch
before it merges, and nothing outside what the stage names may change.
