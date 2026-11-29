# Qt conventions

The family's GUI rules: for everything under `bartleby/qt/`, and for each product's GUI,
whose own `CLAUDE.md` imports this file. Each was learned in BartleBot and moved here word for
word (BartleBot #167, Stage 2), so "the app" and "here" in them mean BartleBot. Each holds for
every product.

A path is relative to `bartleby/qt/`, except one starting `bartleby/` or `docs/`, which is
from core's root. A path written as BartleBot's names a module still in BartleBot, under
`bartlebot/gui/` unless it says otherwise, until the stage that moves it updates the path.
The guards named here are in `testing/guards.py`, and each product runs them over its own
package.

## GUI theming
Use `THEME` singleton from `theming/theme.py`. No hardcoded colors in widget code.

### Font sizes come from a token, and are always px

`THEME.font_body_px` is the app font and the one number the rest hang off:
`font_heading_px`, `font_small_px`, `font_subtext_px` and `font_micro_px` are read
relative to it, so moving the body size moves all of them. Node text is the exception
(`font_node_px`, `font_node_sub_px`): it is drawn in scene units against fixed node
geometry, so it does not follow the body size.

A size no token names is an *offset* from one at the call site —
`f"font-size: {THEME.font_body_px + 1}px"` — never a literal, and never a
`_FONT_PX` constant in the module. `literal_font_sizes` (`testing/guards.py`) fails the build on any
of those, on a size in points, and on the two traps below. The sizes lived as literals
in about eighty places before, which is why they had drifted into six values doing
four jobs.

- **Never read a size back off a font.** `pointSize()` returns `-1` on a font sized in
  px, so `font.setPointSize(font.pointSize() + 1)` silently resolves to 0, and a
  `pointSizeF()` read into a `max(..., 6.0)` floor silently resolves to that floor.
  Both shipped here. Size from a token: `font.setPixelSize(THEME.font_body_px + 1)`.
- **A stylesheet `font-size` never reaches `QWidget.font()`.** A widget that measures
  its own text — anything eliding, sizing a slot, or growing to fit lines — must set
  the size on the font as well, or it measures at the app font and lays out for the
  wrong size.

Use `THEME.ui_font(px, bold=...)` to build one. For text drawn at a fractional scale
(the canvas region labels), `THEME.scaled_ui_font(px, scale)` keeps the fractional
size that `setPixelSize`'s whole pixels would step between.

There is deliberately **no user setting for font size**, so nothing re-reads these at
run time: a stylesheet built once in a constructor is fine.

Anything a widget builds from `THEME` is a snapshot of whichever theme was active at
the time, and Qt never recomputes it: `QApplication.setStyleSheet()` delivers
`StyleChange` to every widget, but a stylesheet the widget set on *itself* always
wins and is left exactly as it was. The widget has to re-derive it.

**Inherit `ThemedMixin` (`theming/themed.py`) and put the work in
`apply_theme_styles`.** It is enforced: `theme_refresh_offenders` (`testing/guards.py`) fails any
class that builds a `THEME`-derived value without either the mixin or a
`changeEvent` that handles `StyleChange`.

```python
class MyPanel(ThemedMixin, QWidget):          # mixin FIRST — see below
    def __init__(self) -> None:
        super().__init__()
        self._label = QLabel("hello")
        self.refresh_theme_styles()           # call this; implement the other

    def apply_theme_styles(self) -> None:
        self._label.setStyleSheet(f"color: {THEME.text};")
```

Five things that are not obvious:

- **`refresh_theme_styles()` is what you call; `apply_theme_styles()` is what you
  write.** The first carries a re-entrancy guard, and `setStyleSheet` on `self`
  delivers `StyleChange` synchronously back into `changeEvent`. Calling the hook
  directly applies twice, or recurses until the app dies in its own constructor.
- **The mixin goes first in the base list.** `class P(QWidget, ThemedMixin)` does not
  merely skip the mixin — sending `StyleChange` to such a widget aborts the process
  inside `sendEvent`, with no exception. The guard test checks base order statically
  because nothing can catch it at runtime.
- **A bare `svg_icon(name)` is themed.** Its `tint` defaults to `THEME.icon_tint`, so
  an icon set once and kept goes stale with no stylesheet anywhere to grep for. Pass
  `tint=""` for an icon that should keep its own colors.
- **Write the rule through `set_style_sheet(widget, sheet)`, not `setStyleSheet`.**
  A re-assignment is never local: Qt re-parses the rule and delivers `StyleChange` to
  the whole subtree, every themed child answers by re-deriving *its* rule and setting
  it, and that broadcasts again. The re-entrancy guards stop it recursing forever;
  they do not stop it being quadratic in the depth of a card. Re-deriving from `THEME`
  almost always reproduces the string already there, so the helper compares first and
  writes only on a real change — 132 tests in BartleBot's `test_combat_tab.py` were paying 40,151
  `setStyleSheet` and 288,522 `changeEvent` calls for it. A genuine theme switch does
  change the string, so the cascade still runs the one time it has to. The guard test
  knows both spellings; if you add a third, teach `_direct_themed` about it or the
  rename silently empties the guard.
- **A factory cannot restyle what it returns.** `field_label(text)` hands a label to a
  caller that has nothing to re-apply, so the staleness lands on the *caller* — which
  is why the guard blames a themed helper's callers. Return a
  `ThemedTextLabel` (`widgets/labels/themed_label.py`) instead; it owns its own
  color, named by token so it is re-read rather than snapshotted.

Widgets that read `THEME` at paint time (e.g. `QGraphicsItem.paint()`, `_RowWidget`)
hold no baked value and need none of this.

**Never destroy a widget from inside `apply_theme_styles`.** A theme switch arrives as
`QApplication.setStyleSheet()`, which is iterating over every widget when it does, and
freeing a subtree mid-iteration aborts the process with no traceback. BartleBot's `_DetailPanel`
(`node_browser_dialog.py`) is the one place that rebuilds rather than restyles — its
`QScrollArea.setWidget()` deletes the old container outright — so it defers the rebuild
to the next event-loop turn via a `QTimer` parented to itself, which dies with the panel
instead of firing into a destroyed widget.

Two failure modes the guard cannot see, so check them by hand:

- **A color inside rich text.** The required-field marker in BartleBot's `param_form` is a
  `<span>` carrying `THEME.error` in the label's own *text*, so restyling means
  rewriting the text. The guard looks for `setStyleSheet`.
- **A widget styled only on the next switch.** The guard checks that
  `refresh_theme_styles()` is called *somewhere* outside `changeEvent`, not that
  construction reaches it. BartleBot's `WikiImportDialog` passed while its only caller was
  `_set_status`, and opened unstyled.
- **A hand-written `changeEvent` that only restyles some of the widget.** The guard
  asks whether a class handles `StyleChange`, not whether it handles all of it, so a
  partial handler passes and reads as done. BartleBot's `_ParamPanel` restyled three of its ten
  themed widgets that way, leaving the node help button in the old palette. Prefer
  the mixin — one hook that restyles everything is easier to keep complete than a
  handler someone extended once.

## Popup menus

Build every `QMenu` through `bartleby/qt/menu_utils.py` — `popup_menu(anchor)` for a
menu built per invocation, `anchor_menu_to_window(QMenu(btn))` for a long-lived one
handed to `QToolButton.setMenu()`.

Qt gives a popup the `QWindow` of its parent's nearest *native* ancestor as transient
parent. Embedding a game client makes `ClientTile` native, and its ancestors with it —
`GameView`, its panel, the splitter. A menu parented to a button inside one resolves
to a `QWidgetWindow` that is not top level, which Qt refuses outright: `... must be a
top level window`, leaving the popup with no transient parent at all.

Qt would also promote every *sibling* of those to a native window — the left sidebar,
the canvas — and BartleBot's `bartlebot.py` turns that off with `AA_DontCreateNativeWidgetSiblings`
(`native_widgets.py`). Leave it on. With promotion on, this helper's reparenting
made every child of the canvas's view native, and a native `ViewFrame` took every
click on the canvas (#126). A widget that has to draw over the tiles asks for its own
native window with `WA_NativeWindow`, as `GameView`'s overlay button does.

**A native widget sets a cursor of its own** (#258). With none, its window borrows its
parent window's, which can be a pointing hand left by a widget the pointer is nowhere
near. `ClientTile` gives itself and its ancestors an arrow through
`give_native_ancestors_a_cursor` (`native_widgets.py`, which has the mechanism), and
the overlay button sets its own pointer. For the same reason a disabled button unsets its
cursor rather than setting an arrow, and none calls `setCursor` when nothing changed, as
`IconButton.setEnabled` shows.

The helper swaps the menu onto its top-level window on `aboutToShow` and hands it back
on `aboutToHide`. The swap cannot happen at construction: a menu built in a widget's
`__init__` has no window yet, and `window()` would return the widget itself.

A menu with no parent, or one parented directly to a window or dialog, is already fine.

## The title bar is ours, not Windows'

The main window has no native caption. `TitleBar` (`title_bar/title_bar.py`) is the one row
above the panes, holding the logo, the menu bar, the title, the pane toggles and the
window buttons, and `NativeFrame` (`title_bar/native_frame.py`) is what makes it a title bar:
Qt's `ExpandedClientAreaHint` for the frame, plus the four things Qt leaves undone. Its
docstring has each one and the spike that found it. The rules:

- **A control in the bar is a `QAbstractButton` or the `QMenuBar`.** `is_control_at`
  decides by class, and everything else in the bar is caption: it drags the window, and a
  click on it never reaches the widget. A new kind of control needs adding there.
- **Never `menuBar()` or `setMenuBar()` on `MainWindow`.** The menu bar is the title bar's
  child, installed with `setMenuWidget`. `QMainWindow.menuBar()` would quietly create a
  second, empty one.
- **Every `WM_NCHITTEST` is answered by `NativeFrame`, never by Qt.** Qt's answer for the
  expanded area fakes a mouse press from inside the hit test; with a menu bar in the strip,
  File never opened. Outside the bar the answer is Windows' `DefWindowProc`.
- **A pane shown or hidden in code goes through its View action**, or the title bar's
  toggle and the menu's check mark go stale: `show_game_view`, `show_bot_canvas`, or
  `_sync_pane_actions` after changing several at once, as Maximize Game View does.
- **The window's edge is drawn once, and never by a status bar** (#271). Windows' 1px border
  wears `edge_color` (`title_bar/bottom_edge.py`), which is `border`. Where Windows draws
  none (maximized, full screen, before Windows 11), `BottomEdge` draws the bottom one as a
  splitter handle is drawn, so it reads as one more divider. Maximized, Qt's client area
  runs a physical pixel past the work area, so the rule's last pixel row can sit under the
  taskbar. **Never answer `WM_NCCALCSIZE` to fix that**: answering it with the work area
  left Qt's geometry at the restored size and froze the whole window, opened maximized on a
  4K screen at 125%, until it was dragged out. `native_frame.py`'s docstring has it.
- **Probing it from another process needs per-monitor DPI awareness.** A DPI-unaware sender
  has the coordinates it sends scaled by the display scale, so at 125% every answer lands
  1.25x inside where it should, and a posted click misses the window. Call
  `SetProcessDpiAwarenessContext(-4)` first.

## Buttons: `ActionButton` and its four weights

Use `ActionButton` (`widgets/buttons/action_button.py`), not a bare `QPushButton`. Fusion's
default chrome is a beveled 3D frame sized to its own label, which flattens SVG icons
against it and makes a row of buttons size each one to its own text.

`ActionStyle` says how much weight a button carries, on Bootstrap's model and for its
reason — a row of buttons cannot say which one it expects unless they are drawn at
different weights:

| style | look | for |
|---|---|---|
| `PRIMARY` | filled with `accent` | the one thing the surface expects you to do |
| `SECONDARY` | outlined in `accent` over a faint wash of it | a way forward that is not the commit |
| `TERTIARY` | no accent — **the default** | everything else |
| `CAUTION` | filled with `error` | a verb that costs something to undo |

Five rules that are easy to get wrong:

- **`TERTIARY` is the default, and a style is opted into.** Most rows here are
  equal-weight verbs beside a destructive one (`+ New` / `Duplicate` / `Delete`), and
  nothing in such a row should look more important than the dangerous button next to
  it. At most one `PRIMARY` per surface — but a `SECONDARY` does not imply a `PRIMARY`.
  Most of them sit on surfaces that have no commit at all (`assignment_card`'s *Save as
  Player Strategy…*, the toolbar's *New Bot*): the weight means "worth reaching for, but
  not the default thing to do here", which needs nothing beside it to be true.
- **A weight varies color and nothing else.** Every style shares the padding, the
  radius, the height and one disabled look. A style that also changed the shape would
  stop being a weight. That rule is why `SECONDARY` carries a wash rather than a 2px
  outline: drawn unfilled it read as a tinted `TERTIARY` on the light theme's near-white
  field, and thickening the border to fix it would have been a shape change.
- **A disabled button has no outline.** Its border is drawn in `surface_disabled`, the
  same color as its fill, because an enabled `TERTIARY` (`surface`) sits only a shade off
  that fill (1.1:1 to 1.2:1) — losing the outline does much of the work of separating off
  from on. It matters most
  on the inspector surfaces, where most buttons start disabled.
- **Derive, never hardcode.** `SECONDARY`'s wash is mixed from `THEME.accent` over
  `THEME.bg` at style time, and how much of it shows through is read off `bg`'s own
  lightness. A custom light theme is not required to be `#ffffff`, so a literal
  comparison there would silently give it the dark theme's wash.
- **`fill=False` for a trailing pair.** These expand by default so a row of them splits
  its width evenly. A dialog's `[Cancel] [Save]` sits *after* a stretch, and an
  expanding button there eats the stretch and spreads the pair across the whole footer.

BartleBot's issue #47 is the rollout; `bartleby/qt/combat/dialog.py` is the worked example.

`bare_buttons`, `extra_primaries` and `compound_widget_qss` (`testing/guards.py`) keep it
from eroding: they fail on a bare
`QPushButton` that is not on its allowlist, on a second `PRIMARY` in one module, and on
QSS that targets a compound widget's subcontrols. Every allowlist entry carries the
reason it is exempt, and the failure prints it — so adding one is writing down a
decision, not silencing a check.

### A dialog's footer comes from `dialog_footer()`

Never lay a `[Cancel] [Save]` row out by hand, and never reach for `QDialogButtonBox` —
none is left under BartleBot's `gui/`. `dialog_footer()` (`bartleby/qt/widgets/layout/dialog_footer.py`) builds
`[extras…] <stretch> [Cancel] [Commit]` and returns the buttons, so a dialog that
disables or retitles its commit still can.

What it is really for is the keyboard. `QDialogButtonBox` owned the platform button
order, the Esc wiring and the default button, and the last of those is a trap: Qt hands
"default" to the first `autoDefault` button *constructed*, and a button acquires
`autoDefault` when it is reparented into a dialog. So the helper sweeps every other
button in the dialog **on show**, not at build time — at build time most of a dialog's
widgets are still parentless, sitting in layouts nobody has installed yet.

Two things follow:

- **The reject slot is "the button that does not commit", not "the quiet one."**
  `recovery_dialog`'s Discard All takes that slot at `CAUTION`, because it permanently
  drops every recovered unsaved bot file.
- **`safety_warning_dialog`'s Run Bot is `TERTIARY` on purpose**, the one commit in the
  app that declines the accent: that dialog exists to make the user hesitate, and
  filling the button that dismisses a safety warning argues with its own purpose. It is
  still the default button — Enter runs. Raise it on issue #89 before changing it.

Core's `tests/qt/widgets/layout/test_dialog_footer.py` tests the helper, and BartleBot's
`tests/gui/widgets/layout/test_dialog_footer.py` presses Enter and Esc on every converted dialog.

### What is *not* an `ActionButton`

`ActionButton` is specifically *a labeled verb that expands to share a row*. Roughly a
seventh of this app's buttons are none of those, and forcing one into the action
vocabulary stretches a 22px affordance across a toolbar. Two other named classes cover
them, and both follow the same conventions — `ThemedMixin` first in the base list, all
`THEME` work in `apply_theme_styles()`:

| widget | look | for |
|---|---|---|
| `IconButton` (`widgets/buttons/icon_button.py`) | fixed square, glyph, no label | a remove `✕`, a close `×`, a help `?`, a favorite star |
| `LinkButton` (`widgets/buttons/link_button.py`) | accent text, no frame, underline on hover | a control sitting inline in prose or under a card |

Three things about them:

- **An `IconButton`'s tooltip is a required keyword argument.** It carries no label, so
  without one it is unusable to anyone who does not already recognize the glyph, and
  making it required is what stops that being an oversight rather than a decision.
- **`IconTint` varies color and nothing else**, the same rule the four weights follow:
  the size is the caller's to choose, because a toolbar's 44px and a flag row's 24px are
  both right. `DANGER` is what makes a remove read as one; `ACCENT_WHEN_ENABLED` is the
  Option Values gutter's revert, where *being* enabled is the signal.
- **A `LinkButton` underlines on hover, not always.** The accent alone says "clickable"
  while the pointer is elsewhere.

### Bar A is an `ActionBar`, and a product only lists its buttons

Bar A, the strip over the game windows, is `GamePanel` with an `ActionBar` in its middle
(`game_embed/game_view_panel.py`). A product hands groups of `BarAction`s and writes no button
of its own; BartleBot's list is `AUTHORING_GROUPS`, BartleBuddy's `BAR_GROUPS`. The rules:

- **Icons, never labels.** Bar A's height is a term in the window-sizing arithmetic
  (`GAME_PANEL_CHROME_PX`), and a labeled button is taller than the caption row it sits in.
  The 24px buttons set the row's height, whatever the list, so every product's bar is as tall
  as every other's. An icon the set lacks is drawn to its 24-unit grid with a 2-unit round
  stroke, in `#404040`, which the tint replaces.
- **A tooltip leads with the name, then the key, then what it does**: `Speed (on) [F3] —
  Make every player walk faster…`, as BartleBot's `authoring_tooltip` writes it. A toggle
  says when it is on, a menu action names its current choice (`Layout: Grid — …`), and a
  disabled button adds `(Unavailable: …)` with the reason.
- **A toggle shows what the product reports, never what the press left.** A `checkable`
  action is not a Qt-checkable button: a press only reports its id, and the glyph turns the
  accent when `set_state(id, checked=True)` says the runtime switched it on. A toggle the
  runtime refused reads off.
- **A choice of several is a menu action**, its menu built fresh on every press by the
  builder handed to `set_menu`, through `popup_menu`, with the current choice checked.
  BartleBuddy's mode and tile layout are; a combo box on Bar A is not.
- **Groups, with a divider between them**, by what the buttons do; the divider is shorter
  than the buttons, so it reads as a break rather than a wall.

Four `QPushButton`s stay bare on purpose, and the reason is the same for all of them:
**their background is the data they display.** Any shared class writes `background`,
which paints over the one thing they exist to show. Those are BartleBot's color swatches in
`settings/theme_tab.py`, `canvas/region_page.py` and `canvas/edit_scene.py`, and
`bot_canvas`'s `_warning_pill` — a status pill that happens to be clickable.

**`theme_tab.py`'s "Reset to System Default" is the last one, and it is the sharpest
case**: it keeps a hardcoded stylesheet so that it stays legible *whatever* the user has
done to the running theme. It is the escape hatch from a custom theme that has made the
app unreadable, and `ActionButton` derives everything from `THEME` — which is precisely
what would break it. Leave the literal colors and the comment above them alone;
BartleBot's `tests/gui/widgets/buttons/test_surface_button_weights.py` says so too.

## Settings rows

The Settings dialog, its rows and the tabs both products have (Theme and Game) are
`bartleby/qt/settings/`, moved from BartleBot in Stage 11 of #167. A product hands the
dialog its tabs (`SettingsTab(name, title, build)`), its settings through the store
(`settings/store.py`: a `SettingsStore`, handed as a function that gives it, so a test's
replacement is the one read), and its folding groups (`rows.declare_folds`). What a
product's own tab holds, and where each of its settings is kept, is the product's rule file.

- **A row explains itself on the page, not on hover — in one line.** Every
  setting is a `rows.SettingRow` (`bartleby/qt/settings/rows.py`): the title, one line under it saying what the
  setting does, and the control right-aligned in a fixed-width slot. The line is
  always on screen; anything the user needs in order to choose, and doesn't get from
  the line, goes in `details=` and folds behind the row's `?`. That means a cost, when
  the change applies, what overrides it, or what Off costs. The *why* goes in no row at
  all. `bartleby-core/docs/UI_TEXT.md` has the rules for all three layers. The page's *Show descriptions · Hide descriptions* open or
  fold every row at once (BartleBot #148); a form with no `details=` to open hides them
  (`SettingsForm.finish`). Before the description-row rework the Log, Layout
  and Auto-save rows had no explanation at all; after it every row carried a
  paragraph, and BartleBot's Bot tab was 1,392px tall. A tooltip still never carries the
  whole explanation on its own.
  BartleBot's `test_every_settings_row_explains_itself_on_the_page` checks every row has its
  line, and that no tab still builds a `QFormLayout` row.
- **Build a tab from `rows`, not by hand.** A form tab subclasses
  `rows.SettingsForm` (`add_heading`, `add_row`, `add_group`, `finish`); a tab that
  is not all form — Theme, Game — holds one with `margin=0` for its rows. The
  dialog finds every form, so one tab's description links reach the others. A row
  gets the sidebar's gutter through `build_gutter_row`: the override bar lights
  when the value has left the app's default (the product's `default_for`, in the
  control's own terms), and `RevertButton` puts the default back — as pending as
  any other edit until OK. Each setting is its own bordered card; sections stay
  `RuleHeading`s.
- **Only a setting with dependents folds.** A `rows.SettingGroup` is the parent's
  own row (a check box) with the assignment card's chevron in its last slot, and the rows
  that only count while it is on: BartleBot's Quicksell, Auto-save and Grid. Off grays them,
  never hides them; collapsed, a change inside lights the header's bar. Layout is
  not a group: Maximize being *on* is what makes the window size moot. Every group
  id is declared with `rows.declare_folds`, or the others' reads prune its fold.
- **Folds go in `ui_state.json`, not `settings.json`.** Which groups a reader left
  open is view state, safe to lose: core's `bartleby/qt/app/ui_state.py` keeps only departures
  from a default, keyed by surface and group, and reads the file afresh on every
  call so two holders cannot overwrite each other. Whether descriptions are shown
  is a setting of its own, the store's `show_setting_descriptions`, written at once
  whatever the dialog's OK or Cancel; BartleBot keeps it apart from its sidebar's
  `show_option_descriptions`.
- **A section is a `RuleHeading`, not a bold label.** A tab is long, and on a
  long page a bold line of text is not enough to stop the eye — BartleBot's Bot tab's five sections ran together as one column of
  rows. Core's `bartleby/qt/widgets/labels/rule_heading.py` is the same heading the detail panes use: the
  name at the left margin the fields align to, and a hairline out to the right.
  It carries its own space above, so a section adds the heading and nothing else.
  BartleBot's `test_every_settings_section_is_a_rule_heading` is the guard.
- **The dialog fits the screen; the tabs do not have to.** A visible hint under
  every row once grew the dialog taller than a 1080p screen and put OK and Cancel
  under the taskbar. A tab with every description and group open is still taller
  than the dialog, so every form tab is wrapped in `rows.ScrollableTab`,
  which caps the column at `PAGE_MAX_WIDTH_PX`, centers it, and reserves the scroll
  bar's space so a fold does not jolt the column sideways (BartleBot #112). Wrap a new
  form tab too. Do **not** wrap a tab that carries the layout's stretch, as the Game tab's two card columns do:
  inside a scroll area they collapse to a couple of visible rows, and a column
  that scrolls inside a page that scrolls is two bars for one list. `_fit_to_screen` caps the
  dialog at `screen_fit.size_within_screen` on the way up as the last defense, and
  a wrapper forwards `apply()` so the tab in the bar is still one `apply_all` can
  call.

### Card actions

Every write to an account or a launch profile goes through one of the module-level
functions in `bartleby/qt/settings/accounts_tab.py` — `add_`/`edit_`/`delete_account`, and
`add_`/`edit_`/`duplicate_`/`delete_launch_profile`. **Never open `_AccountDialog` or
`ProfileDialog` yourself, and never write `store().accounts` or `store().launch_profiles`
from a widget.** Two surfaces manage these, and since the Game tab card rework they draw the same cards out of
the same `CardColumn`; a second copy of the delete cascade is how they drift.
`reorder_accounts` and `reorder_launch_profiles` are the same rule for a drag —
both refuse a permutation that no longer describes the stored list, and both go through
core's `bartleby.shared.ordering.apply_order`, which is where that guard lives now that
three surfaces take a permutation from a column.

The profile editor is `profile_editor.py`, not this module: it draws the same
`AccountCard`s in the same `CardColumn` as the Game tab, in `CardMode.MEMBER`. Its two
controls divide one job — the picker owns *which* accounts, the column owns *what order*
— and both removal routes go through `reconcile_membership`. Do not give either control
its own list; that is how a card whose cross removes it is left ticked in the popup.

Three things every one of them does, and a new one must:

- **Return whether anything was written.** That is the caller's cue to refresh. It is
  false for a cancelled dialog, a declined confirm, and a name that was refused.
- **Persist it.** Assigning `store().accounts` or `store().launch_profiles` writes the
  shared store through, so no `save()` follows — but an action that changes
  *both*, as `delete_account` does, goes through `store().account_store` with `save=False` on
  the first so the pair reaches disk once. A card on the launch screen has no Settings
  dialog behind it, so an action that persists nothing survives until the process exits
  and no further — which is exactly how the Add-card work shipped.
- **Be called from a synchronous Qt slot.** Each runs `exec()`, and Python 3.13 forbids
  re-entering Qt's event loop from inside a running asyncio task.

Deleting an account cascades: the credential, the character roster, and the username in
every profile that launched it. That is why it is a function and not a button handler.

`SettingsDialog.apply_all` iterates the tab bar rather than naming four tabs.
A hand-written list is one line to forget when a tab is added, and forgetting it
discards everything the user typed into the new tab with no error anywhere;
Everything on the Game tab that a card action writes persists eagerly, so
`AccountsTab.apply` writes only its own form rows — the launch options under
*On launch*, which wait for OK like every other row in the dialog. Two ways to
persist on one tab is not an oversight: a card on the launch screen has no
Settings dialog behind it to press OK on, and a check box in this dialog that
ignored Cancel would be the odd one out.

### The Game folder row

The first row on General (`game_folder_row.py`), and the one row there that is **not** a
`settings.json` key: it writes `game.install_dir` in the vendor-wide `preferences.json`,
because both products launch the game from the same folder. Setup's game folder page writes
the same key through the same `shared/game_install.set_install_dir`, so the two always
agree; core's `docs/FIRST_RUN.md` ("The game folder") has where the folder is looked for.

- **Its value is the folder chosen, or None for detected.** Detected is the default, so
  Detect and the row's reset are the same move: the key is cleared on OK, and the folder is
  found again wherever it is. The line under the title says where the folder shown came
  from, or that nothing was found.
- **The apply rule holds,** as on BartleBot's Combat tab: OK writes it only when it changed since
  the tab opened, so a folder the other product chose meanwhile stands. A folder without
  the game is never stored; the row says so in its line, in the error color.
- **A write is handed to wizwalker at once** (core's `runtime/clients/install_location.apply_install`), so
  the next launch uses it without a restart.
- **A folder found from the running game is stored on OK**, even left on detected: the
  game is the last place looked, there only while it runs, so `apply_install` keeps what
  it finds there. OK on an unchanged detected row runs it for that, and it never writes
  over a folder stored, since a stored folder is looked at first.
- It is on General rather than the Game tab because nothing about it is applied to a
  client as it starts: it is where the game is, which every launch and every read of the
  game's `Bin` files asks first.

## Setup is a list of pages

Setup's frame and the pages every product asks (the game folder, the accounts, the launch
profile, the combat question) are `bartleby/qt/dialogs/first_run_dialog.py`, moved from
BartleBot in Stage 11 of #167. A product hands `FirstRunDialog` its list, these and its own,
asks `needs_asking` of the same list's types, and names itself through the product in use.
A product none of whose pages is Custom's alone builds it with `ask_mode=False`, and walks
Quick's pages without the question, as BartleBuddy does. A shared page reads and writes only
the vendor's files, so an answer in one product is an answer in the other.

A page writes a choice (BartleBot's epics #201 and #215; core's `docs/FIRST_RUN.md` lists the
shared pages). A page that only explains gets skipped, so a page asks something whose
answer is stored and can be changed again in Settings. The dialog opens on Quick or Custom
(`ModePage`) when it asks, then walks the pages that apply. The rules for a page:

- **It is a `FirstRunPage`**, with a `heading`, `answered()`, `applies(mode)` and
  `record() -> bool`, and joins its product's page list and the types `needs_asking` is asked of. What it stores lives in a Qt-free module, as
  core's `shared/first_run.py` does for the combat page, so the other product asks the same
  question and writes the same keys, and it writes through the function its Settings row
  uses.
- **Its classmethod `asks_first_run(prefs)` answers for it before it is built**: whether it
  is unanswered and applies under Quick, read from the stores alone, since every launch
  asks it and building every page is slow. It must agree with `not answered() and
  applies(SetupMode.QUICK)` on the page built; BartleBot's
  `test_each_page_asks_a_first_run_as_its_answer_and_walk_say` checks each page across
  several machine states, so a page that changes one changes the other.
- **`answered()` is "the setting already exists"**, not a key of the dialog's own: an
  account, a found install, or the page's record key. A first run passes an answered page
  over; a rerun shows it on the current value.
- **There is no Skip.** Next calls `record()` and moves on only when it returns true; a
  failed write keeps the user on the page and says so. Back records nothing. Escape and
  the close button write nothing more, so the next launch resumes at the first
  unanswered page. A page never records on its own: only Next does.
- **A page whose answer changes what follows emits `walk_changed`**, and the dialog
  recounts Step N of M and Next or Finish. `ModePage` does, on a change of mode.
- **A page that can't be answered as it stands says so with `ready()`**, and emits
  `ready_changed` when that may have changed; the dialog disables Next until it is true.
  The game folder page is ready only for a folder holding the client. A page that is
  always ready, as most are, leaves the default.
- **A page with work running says so with `busy()`**, and the dialog disables Back and Next
  until it ends, so the user can't change an earlier answer under it: Back to the Options
  page could turn the art off under a run installing it. Escape and the close button
  still leave. It emits `ready_changed` when that may have changed.
- **A page with work running stops it in `stop()`**, which the dialog calls from `done()`
  whenever setup closes, finished or not. The Game art page stops its extraction there;
  the extractor removes what it wrote, and the page stays unanswered. A page's work runs
  in a task it owns, started from `enter()`, and only when a loop is running, so the tests
  that never await build the page without starting anything (`ArtExtraction.start`).
- **A page that draws what an earlier page wrote rereads it in `enter()`**, which the
  dialog calls each time it turns to the page, by Next or Back. The Launch profile page
  lists the accounts the Accounts page added there. `showEvent` is not the place: the
  tests drive a dialog that is never shown.
- **A page that applies only once an earlier page is answered is unanswered until its
  own setting exists**, never "doesn't apply yet", or it is not in the walk when the
  dialog opens and the earlier page can't bring it in. `needs_asking` keeps such a page
  from opening setup on its own: it counts only a page that applies under Quick, so
  neither one that applies under no mode yet nor a Custom-only page opens setup by itself.
  The Options page's choices are the ones Quick applies, and a setup opened for it alone
  would end on Quick or Custom with nothing asked, and open again next launch.
- **A card that selects itself on focus needs the selected one focused on show**, or the
  focus chain hands it to the first card and changes the answer. `_CardsPage` does it in
  `showEvent`, and with no card selected focuses the page itself. In the constructor it
  is lost when the page joins the dialog.
- **A page that sets what a Settings card holds shows that card's rows**, built by the
  same code, as the Quicksell page shows `gui/settings/quicksell_group.QuicksellSettings`.
  Answers that bundle several settings into one card are a second way to think about the
  same switches, and leave combinations no card names. A group shown in setup is built
  with `foldable=False`, so every row is on the page and the user's fold is left alone.
- **Setup shows every description, and none can be hidden.** On a first run each is part
  of the question, so a page's `SettingsForm` is built with `always_describe=True`: no
  Show · Hide descriptions, no `?` on a row (its slot kept, so rows line up), and the
  Settings dialog's own preference neither read nor written. A row's text says what the
  setting does to the app, not what the game item is for.
- **Wrapped text is fitted by the dialog, not the page.** Qt sizes a window from its
  layout's minimum, which guesses a wrapped label's height at a width of the label's own
  choosing, and does not always fit the window to its height at the real width: with the
  Windows fonts, Always keep's summary lost its second line. `FirstRunDialog._fit_height`
  grows the dialog to the layout's `totalHeightForWidth` on show and on every
  `LayoutRequest`, so a page turn, or a page that grows as it is used, is fitted too. It
  grows about its center, only moves the dialog once the first show has placed it (a
  `move()` before then stops Qt placing it), and never shrinks it.

## Section headings

Four, and they are not interchangeable:

| widget | look | for |
|---|---|---|
| `SidebarSection` (`bartleby/qt/sidebar/sidebar_section.py`) | disclosure triangle + bold label | a region that **folds** |
| `OptionCard`'s band (BartleBot's `sidebar/option_card.py`) | bordered card, surface band, muted triangle + semibold title | a **group of options that folds**, inside a section |
| `CardColumn`'s heading | centered bold label + full-width rule | a **column of cards** |
| `RuleHeading` (`bartleby/qt/widgets/labels/rule_heading.py`) | left bold label + rule to the right | the regions of a **form** |

A triangle promises a fold, so do not use `SidebarSection` for a region that does not
have one; a centered heading over left-aligned fields reads as belonging to something
else. `RuleHeading` draws its rule from `THEME.border` rather than as a sunken `QFrame`
on purpose — Qt draws a sunken HLine from the palette's Mid/Light pair, which the dark
theme leaves all but invisible against `surface`.

It also carries its own leading gap, more above than below, so a surface using one gets
the rhythm without setting a spacer — and so the rule sits nearer what it introduces
than what it follows, which is what makes it read as a heading rather than a divider.

## Lines need room, or they read as walls

The commonest way a screen here looks crowded is not too many lines; it is lines with
nothing beside them. Two rules:

- **A line earns its place by separating things that are otherwise ambiguous.** Chrome
  *around* a group — a border on the list widget holding a column of cards, the box
  `QTabWidget::pane` used to draw around a whole page — separates nothing: the cards
  draw their own edges, and a splitter handle already says where a pane stops. The pane
  keeps only its `border-top`, which is load-bearing (it anchors the tab strip). Borders
  on the individual elements *stay* — a card, a chip, a field is a thing, and the outline
  is how it says so.
- **Inset the contents of anything bordered.** A tab page whose fields run edge to edge
  inside the pane reads as crowded however few lines are on it. `CombatStrategyDialog`
  is the worked example: a page inset on all four sides, and a wider gutter on the
  detail pane, because the gap the eye sees beside a splitter handle is the handle plus
  the margin while the gap beside a border is only the margin.

## Account colors, and what a colored thing may claim

A palette slot per account (`bartleby/shared/account_slots.py`), resolved to a color against the
live theme (`theming/account_accent.py`). It is a **match target** — find the card wearing
the same hue — never an identifier, and three rules keep it one:

- **Hold the slot, not the hex.** A widget that stores `account_accent(3)` repaints
  stale after a theme switch, with nothing in any stylesheet to grep for.
- **Outline and tint, not a saturated fill.** Four filled pills in a row make the row
  the loudest thing on the screen when the point of the surface is a *name*. See
  `AccountPill` (`bartleby/qt/widgets/pills/pill.py`).
- **No account known means no color, never a default one.** A color is a claim about
  which account is behind something; picking one for an unidentified client, or for an
  account that has been deleted, puts a hue on screen that matches nothing anywhere
  else. `account_stripe_keys` returns `None` for exactly these, and callers must keep it.

A **player slot** is colored but never renamed: `P1` stays `P1` on the pill and the
combat-order chip, with the account's name in the tooltip. A `DuelConfig` stores slots,
is authored offline and outlives whichever account is in slot 1 tonight — a pill reading
`Farmer` would be a claim the stored data does not make, and the same card would read
differently depending on what happened to be hooked. Issue #40 is the rollout.

On BartleBot's Combat tab every `P#` is a `PlayerBadge` (`widgets/pills/player_badge.py`) — the deck
cards, each assignment line and the combat order — and each deck card carries the same
left stripe as the player card for its slot. Colors are held **per slot, not per
position**, so a `P3 → P1` order puts slot 3's hue first. The tab polls its account
source on a timer (`PLAYER_COLOR_REFRESH_INTERVAL`) only while it is visible, because an
identity arrives after its client and nothing announces it; a card built between ticks
takes the last answer at construction, since a tick with an unchanged answer repaints
nothing.

A player card's `P#` pill is the same `PlayerBadge`, keyed off the card's stripe. The
game view's tile caption is painted (`client_tile.tile_pill_colors`) in the same capsule
shape and colors at its original size, and a focused window's border is its account's
color, falling back to the accent. `GameView.sync_tiles` pushes the key from
`TileSlot.username` on every tick, alongside the captions.

## The Combat Strategies window is one window, and a product adds to it

`bartleby/qt/combat/` is the shared strategy library's one editor, moved from BartleBot in
Stage 6 of BartleBuddy #31: `CombatStrategyDialog` (`dialog.py`) over a `StrategyWorkingSet`,
the editors of its three tabs, the filter bar, and the checks of its DSLs. It opens in
`LIBRARY`, to edit, or `PICK`, to choose one entry of one kind and edit nothing.

- **A product hands it a working set and its settings, and nothing else is required**:
  `CombatStrategyDialog(ws, settings)`, with `settings` a `StrategySettings`
  (`strategy_settings.py`), which is the favorites, kept per app. Without a `deck_link` the
  Deck tab has no Import, no Apply and no New, since only a client fills a preset; without an
  `archmastery_default` it says nothing of an app setting; without account colors the player
  slots are uncolored.
- **What one product has is a subclass**, through the hooks the module docstring lists, never
  a flag in core and never a copy. BartleBot's window is one
  (`bartlebot/gui/combat_strategies/dialog.py`): its Bot Combat Strategy's section and mode,
  Add to library, Export… and F1. A hook core's constructor calls is called before the
  subclass's own constructor continues, so what it reads is set before `super().__init__`.
- **Core has no word for an owner.** The page knows an owner's entry from the library's, since
  the working set does; its pill, its Source word and its section come from the subclass.
- **A message naming the app names the running one** (`product.current().name`).
- **Open it from a synchronous slot**: it is modal, and the qasync rule below is about it too.
- **A duel kept in settings is a `DuelCard`** (`duel_card.py`): the duel in use, Change…, which opens
  the product's window in Pick, and a verb back to no choice. It stores nothing. What answers with
  no choice, its words and its notes are the product's, handed in, and a card that answers as another
  does is redrawn when the other changes.

## Never parse a combat DSL on the GUI thread

A DSL check is an Earley parse, up to ~800 ms for a long strategy. `bartleby.runtime.combat.dsl.dsl_check`
caches answers in memory and on disk, but a strategy just written or imported, or every
strategy after a wizsprinter bump, has none, and asking for it from a widget freezes the
window -- once per card in a list, and once per *keystroke* in a DSL box, since every
edit redraws the strategy's card. A surface drawing health passes
`DeferredDslChecks.validator(key)` to `summarize_duel`/`summarize_player`, and
`checker(key)` as `summarize_duel`'s `check` for the stagger lines, and calls
`request_unknown()` afterwards; an editor's debounce calls `checker().request(text)` and
listens for `checked`. Both live in `bartleby/qt/combat/dsl_checks.py`, which also has
why the checks run in a child process rather than a thread (the interpreter lock). The child
imports no Qt: its initializer is `bartleby/runtime/combat/dsl_check_worker.py`.

One known exception, kept on purpose: loading a strategy into `PlayerStrategyEditor`, or
refreshing an `AssignmentCard`, still parses an unknown DSL on the GUI thread, because a
loaded strategy shows its error at once and tests hold it to that. It costs up to ~800 ms
only for a DSL with no answer yet (just imported, or after a wizsprinter bump).

## Never show a widget before it has a parent

`setVisible(True)` — or `show()` — on a widget with no parent makes that widget a
**top-level window**. Qt maps it there and then, and unmaps it again the moment the
next `addWidget` reparents it, so a list of rows assembled this way flashes one real
frame per row on screen. It is invisible in a test that only inspects the finished
tree, because by then nothing is a window any more.

Build first, then set visibility:

```python
row = build_gutter_row(bar, edit_btn, help_btn, body)   # this is what parents them
edit_btn.setVisible(self._editable)                     # only now
```

**A widget in a layout nothing has installed yet has no parent either.** `addWidget`
on a free-standing layout parents nothing; the widgets in it get a parent only when
that layout is set on a widget, or added to a layout that already is. So the builder
in the example above is only one way to get here. The other is three lines apart in
one constructor:

```python
text = QVBoxLayout()                 # free-standing
text.addWidget(self._blurb)          # still no parent
self._blurb.setVisible(bool(blurb))  # a window, once per card
row.addLayout(text)                  # too late
```

Attach the layout before putting anything in it (`row.addLayout(text)` first), or pass
the parent to the layout's constructor. The New Bot dialog flashed one window per
template card this way.

`setVisible(False)` is safe, and so is showing a child of a hidden parent — only the
parentless case opens a window. It bites hardest where a rebuild is on a hot path:
one click of a check box in Edit mode mapped and unmapped **eight** windows on a
shipped bot, because each row's description and Edit button were shown while still
loose. `test_building_a_row_never_shows_a_parentless_widget` is the guard, and the
way it catches it is the `parentless_shows` fixture in BartleBot's `tests/conftest.py` — an event
filter on the `QApplication` recording every `Show` delivered to a widget whose
`parent()` is `None`. **A new dialog, card or row builder gets a test that asks for
it**, builds the surface and asserts the list is empty; reading the code for this bug
has missed it more than once.

The same window opens on the way *out*. **Discard a widget with `discard_widget`
(`bartleby/qt/widgets/layout/discard.py`)**, never a bare `setParent(None)` + `deleteLater()`: a widget
shown earlier in the same event-loop turn still has that show to come, and once it is
unparented the show maps it as a window. Import all redrew each deck card once per slot
in one turn, and every art tile from the discarded redraws flashed in the corner (#120).
The helper hides first, which is the whole fix. Core's `test_discard.py` guards it.
When a flash appears that you can't place, run with `BARTLEBOT_DEV=1`:
BartleBot's `gui/debug/window_show_trace.py` logs each stray window's class and geometry, which usually
names it, plus the Python stack. A deferred show has no Python caller, so for one of those
the stack ends at the event loop. It also logs windows shown by the game processes.

The inverse trap sits one line away: **a hidden widget in a `QBoxLayout` reserves no
space at all.** The layout skips it outright rather than laying out a zero-size cell,
so a spacer or placeholder that is parented but never shown holds nothing open and
every widget after it lands a row early — with the layout, the size hints and the
geometry all internally consistent about the wrong answer, which is why it reads as an
arithmetic bug rather than a visibility one. `DragReorder._begin_drag` is the case:
the placeholder standing in for a lifted card has to be `show()`n by hand, after the
parent it was constructed with. (`setRetainSizeWhenHidden` is the other way, and is what
the launch cards' hover-revealed buttons use — but it only applies to a widget the layout
is still asked about.)


## Game art is optional, and missing is the ordinary case

Spell art is the game's own and is never in this repo: BartleBot extracts it on the user's
machine (its `game/art_extraction.py`, from setup's last page or Settings › General › Game
art), and `bartleby/runtime/game/card_art.py` is the only thing that knows where it is. A
product reads its own `%APPDATA%/Bartleby/<product>/art`, and where it has none, another
Bartleby product's, found by looking through the vendor folder, so BartleBuddy draws the art
BartleBot extracted. An extractor writes to `own_art_dir()`, whatever is read. Icon keys only
one product draws stay in it, over core's `icon_path`: BartleBot's `game/bot_art.py` has its
worlds, badges and drops.

**Every lookup can return `None`** — a user can turn the art off in Custom setup, an
extraction can fail and setup still finishes, an install from before setup asked has none
until the user extracts it, a few templates name a texture the game's own files do not
contain, and the names snapshot can be older than the game. Setup offering the art made
none of this rarer to plan for. So a surface showing art needs a form that
works without it, and must never log the absence as an error.

`_DeckCard` is the worked example: the strip is hidden outright when nothing resolves,
the summary line carries the counts either way, and a single card with no art is
skipped rather than given a placeholder — a placeholder per missing card turns an
install with no art at all into a grid of gray squares.

**A deck is listed by `DeckCardList` (`widgets/cards/deck_card_list.py`), on both surfaces
that list one** — BartleBot's sidebar card's unfolded rows and the dialog's Deck Presets page.
It was the sidebar's own rows against `QLabel(f"  {name} × {count}")` off the raw dict,
so the library page listed a deck unsorted, unheaded and unillustrated while the
sidebar three panels away did all three. The grouping and the order are
`deck_groups`' on both, never the surface's, and a row whose card has no art is the
row minus its tile — the count and the name still carry it.

Look art up by the **template name** (a saved deck's own key), never the display name: one
display name covers many templates, and a tiered variant draws its base spell's
texture, so two identical-looking tiles can be different cards. That is what the tile's
tooltip names the template for.

The same cache holds the school and archmastery icons, under `card_art.icon_path` and
logical keys rather than texture names. `ArchmasteryBadge` is the worked example, and
the fallback is the same shape: the deck card keeps its `Archmastery: Fire · always
set` line, on a row of its own, for every install that has not extracted them. Two
rules it is easy to lose:

- **Both icons or neither.** A lone archmastery spiral says the deck has an opinion
  without saying what it is, so `has_icons()` is false unless the mark *and* the
  medallion both resolved — which also covers an icon set missing the one school this
  deck happens to name.
- **The medallion names the school only when the school will actually be set.** A deck
  can carry a school it will never apply: the override resolves through an app setting
  whose shipped default is off. A Fire medallion on a card whose apply leaves
  archmastery alone is a claim about the wizard that the deck does not make, so the
  universal mark stands in. That means the badge asks `resolve_apply_archmastery`
  (`runtime/combat/deck_content.py`), not `deck.archmastery_school` alone. The app setting
  is the product's, handed in; a product with none answers None, and the mark is universal.

BartleBot's library's category list uses these too, under the same rule: each folder under
`bots/` is a game badge category (`bartlebot/content/bot_folders.py`), the row wears that
category's badge when one was extracted, and a row with none is its caption alone — at
the compact height, since only a row with an icon reserves room for one. Rows are looked
up by the folder name stored in `Qt.UserRole`, never by the caption, which comes from the
game's own wording.

Bot tags use them too (`card_art.tag_icon_path`, drawn at `TAG_ICON_PX` = 20 — 16 was
too small to read). Each surface degrades to what it was before: a picker row shows its
group dot, and a `TagChip` or `TagPill` its plain text form. With a medallion, both are
**drawn** by `paint_medallion_pill`: exactly `TAG_ICON_PX` tall, so the medallion *is* the
rounded left end, and the group-colored body starts at its center and carries the name.
An icon-only pill was tried and dropped, because the art alone was not enough to read a
card by. A stylesheet cannot do this shape: padding and border-radius will not put an icon
flush with a rounded end. The Type tags have no art, so they are always text, and a mixed
row is the normal case.

Drop categories use them in the Category column of both drop tables (Possible Drops and
the quicksell keep-list picker), through `drop_tree.drop_icon`, drawn at `DROP_ICON_PX` = 20
for the same reason as the tags. The icon sits beside the category text, never in place of
it, and an uncategorized row or an install with no art keeps the text alone. A pin row's
icon depends on its name (BartleBot's `bot_art.drop_icon_name`), so pass the item name as well as the
category.

**The combat order is drawn right to left, and it is not a style choice.** A duel puts
four wizards around a circle and turns run clockwise, which puts a team's own players
right to left: slot 1 is the rightmost, and the game's own "Set Sigil Slot Preference"
dialog lists 4, 3, 2, 1 in that order with a gold gem on each. `widgets/cards/duel_slot_gem.py` holds
the reasoning and the lookup; `CombatOrderWidget` (where an order is set) and
`PlayerBadgeRow(duel_order=True)` (where it is summarized) both mirror, and
`strategy_summary.format_order` mirrors the text with them. **All four have to
agree** — a half-mirrored app is worse than the unmirrored one, because two surfaces then
disagree about which end enters first.

Only the *drawing* is mirrored. The value stays an ordinary first-to-last list everywhere
it is stored, passed or read, and the reversal happens once, at the point of layout. A
widget that also reversed its value would silently invert every bot file it saved.

Three things follow, and each has already been got wrong once in review. The gem names the
**position**, not the player in it, so on a reorder the gem stays put and the `P` number
moves. Hiding slots down to a duel's `max_players` hides them **by slot number**, not by
layout position — hiding "the last few" cells hides slots 1 and 2, the two a two-player
duel actually has. And the ordinal text stays beside the gem: the symbols are the *game's*
vocabulary, nothing on screen teaches them, and most installs have no gem at all.

**Art is a `QIcon` holding the full-size image, painted with `QIcon.paint`** — never a
`QPixmap` scaled to the logical size in advance. `card_art_tile.art_icon` is the one way to
load it. Users run any display scaling, and one machine can mix two (125% and 100% here), so
the resolution has to be chosen as each screen paints: `paint` asks for the logical size
times that device's pixel ratio and Qt scales down from the original, caching per ratio. A
20px pixmap is stretched to 25 physical pixels at 125% and drew soft with a jagged ring;
one pre-scaled for a single ratio is wrong on every other. So lay out by the size constant
(`TAG_ICON_PX`, `ROW_ICON_PX`, `SECTION_ICON_PX`), not by the image's own size, and where a
`QLabel` would have held the pixmap use `ArtIconView`.

An icon is artwork in its own colors, so a widget drawing one reads no `THEME` value
and needs neither `ThemedMixin` nor a `changeEvent` — the guard test agrees, and this is
the same exemption the card art tiles take.

### Art extracted while the app is open

Art can arrive while everything is on screen: setup's Game art page runs straight after an
install, with the bot library behind it, and Settings › General › Game art runs again after
a patch, with Settings open behind it. `extract_art` ends with `card_art.forget_cache()`, so
every *later* lookup sees the new files, but a widget that looked once and drew what it
found keeps it. So `ArtExtraction` announces **`art_changed`** once per run that wrote art
(`bartleby/qt/art_signal.py`, BartleBot #239), and a surface that draws art follows it with
`follow_art(self, redraw)`. A failed or stopped run announces nothing. `card_art` stays
free of Qt; the signal is in core's Qt tier.

- **The widget that chooses between art and text is the one that follows**, and it reruns
  its own fill method. A deck card shows its `CardArtStrip` or its summary line and its
  `ArchmasteryBadge` or its sentence, so `_DeckCard` follows and reruns `set_deck`; the strip
  and the badge do not follow on their own, or the card would keep showing the text form
  beside them. The same goes for a `TagPill` or `TagChip`, which is drawn in one form or the
  other when it is made: `TagsField` and the bot library rebuild theirs.
- **Rows that hold an icon are given it again.** `TagPickerButton` and `SchoolPickerButton`
  rebuild their sections, counts kept, and both drop tables re-icon each row in place
  (`drop_tree.follow_drop_icons`), so a sort, a selection and the keep list's ticks stay.
- **A surface built afresh each time it opens needs no connection.** The zone and Scales
  pickers resolve their section icons as each popup opens, and the New Bot, Templates and
  node browser dialogs look art up as they are built. The pickers and New Bot have a test
  each showing that a later open wears art extracted after the button or dialog was made.
- **Follow through `follow_art`, never by connecting to the signal directly.** It hangs the
  connection on a child `QObject`, so it ends when the widget is destroyed, and catches
  what the redraw raises, since a slot that raises aborts the process under PyQt6.

## A widget that wraps has to say so in its size policy

`FlowLayout` wraps correctly and the parent still reserves **one row**, because a
`QBoxLayout` asks the *size policy* whether an item's height depends on its width, and
a widget that has not said so answers no. The deck card's art strip laid out fourteen
tiles, drew seven and clipped the rest, in a card exactly as tall as a five-tile one —
with the layout, the size hints and the geometry all internally consistent about the
wrong answer, which is why it reads as a painting bug rather than a layout one.

Three things together, or none of them work: a `QSizePolicy` with
`setHeightForWidth(True)`, a `heightForWidth` that delegates to the layout, and a
`sizeHint` that answers for the width the widget *has* — `FlowLayout.sizeHint` is one
row of everything, which is what it would like rather than what it needs.
`test_the_strip_reports_a_taller_height_when_it_has_to_wrap` is the guard.

## A scroll area whose content grows under the user reserves its gutter

An as-needed vertical bar takes its width out of the viewport when the content
overflows and hands it back when it shrinks, so every card in the pane narrows and
widens by the bar's width — on a folding card, under the very click that folded it
(#112). A scroll area of cards, or of a form with sections that fold, calls
`reserve_scrollbar_gutter` (`bartleby/qt/widgets/layout/scroll_gutter.py`), the Qt stand-in for CSS
`scrollbar-gutter: stable`. Text editors, trees and tables keep the as-needed bar:
re-wrapping text costs nothing, and a permanent gutter there only costs width.

Do not "simplify" it into a viewport margin toggled with the bar's visibility. Qt
decides whether the bar is needed against the viewport *less its margins*, so the two
states measure different widths and content in the gap between them loops; the module
docstring has the detail.

## The first offscreen render costs 150-200ms

A widget with a `QGraphicsEffect` on it, and a `QWidget.grab()` or `render()` for a
`QDrag` pixmap, are all painted into an offscreen surface rather than into the window.
Qt flushes the whole top-level's withheld move and resize events before the first such
render — it holds them back from hidden widgets, so every unopened tab, menu and dialog
page built at startup is sitting on a layout that has never run, and they all run at
once. It is the same 150-200ms whether the target pixmap is full size or **1x1**: the
cost is the layout flush, not the paint. The second one is free.

Left alone it lands wherever the first offscreen render happens to be, which is a
gesture — the first card drag of a session stalled for a fifth of a second while the
shadow went on, and no later one did. Call `warm_offscreen_render(widget)`
(`bartleby/qt/offscreen_warmup.py`) a turn after the surface is shown instead; it is per window,
because the flush is, so a dialog does not inherit the main window's.
`DragReorder.watch_for_show` is the pattern, and every card list that drags gets it. It is per window *and* once: the flag means the layouts outstanding at
that moment ran, not that the window is immune. Nothing warms the other offscreen sites
(BartleBot's `favorites_bar`, `combat_order_widget`) — if one ever stalls,
warm its window; do not add a call per widget class.

## qasync + Python 3.13 task re-entrancy rule

**Never call a blocking Qt method (e.g. `QDialog.exec()`, `QMessageBox.exec()`) from inside an `async` function that is running as an asyncio Task.**

Python 3.13 enforces that only one asyncio task may be executing at a time. `QDialog.exec()` re-enters Qt's event loop synchronously, but the calling task's frame remains on the Python call stack. While the dialog is open, any asyncio sleep or future that completes will attempt a `task_wakeup()` callback. Python 3.13 detects the calling task is still "being executed" and raises `RuntimeError: Cannot enter into task while another task is being executed`. qasync catches and logs this error, but the woken task is permanently stuck — its sleep Future is consumed and it never resumes.

**Rule:** If you need to show a blocking dialog before starting an async operation, do it in the synchronous Qt slot *before* calling `asyncio.create_task()`. Example pattern in BartleBot's `Run.on_run_requested()` (`controller/run.py`) — the safety warning dialog runs there, in the slot, so no asyncio task exists yet when `.exec()` blocks.

A coroutine that has something to say afterwards defers it: `QTimer.singleShot(0, lambda: ...)`, a
queued signal, or `QMenu.popup` rather than `exec`. `test_no_coroutine_opens_a_modal_itself` reads
every `async def` and fails on a modal opened in its own body.

This bug caused the client section sidebar (zone/XYZ display) to freeze for the entire duration of any bot run that included a node with `safety_warning` set in its `NodeSpec`. The `SafetyWarningDialog.exec()` call inside the async `_start_bot()` task was killing the `_refresh_loop` and `_client_loop` tasks on every run.

## Background task lifetime in GUI widgets

Any `asyncio.Task` started inside a `QWidget` or `QDialog` must be explicitly cleaned up in `closeEvent` to prevent callbacks from firing on a destroyed widget.

Pattern for asyncio tasks:
```python
def __init__(self):
    self._my_task: asyncio.Task | None = None
    self._closed = False

def closeEvent(self, event):
    self._closed = True
    if self._my_task:
        self._my_task.cancel()
    super().closeEvent(event)

async def _some_async_method(self):
    if self._closed:
        return
    # ... do work ...
```

Blocking work goes off the GUI thread through `asyncio.to_thread` inside such a task, never a
`QThread`: Nuitka documents Qt threading as unsupported under PyQt6, and the packaged build
must not depend on it (BartleBot's `docs/RELEASING.md`). `test_no_qthread_remains_in_bartlebot` keeps it out.
Cancelling the task does not stop the thread; it only makes sure nothing it returns is shown.

## How big a game window is, and what will not fit

`docs/WINDOW_SIZING.md` is the file. The short form, because both halves are easy to
undo by accident:

- **Resolution and UI size are one coupled setting.** The HUD is fixed-pixel, so a
  resolution below 800x600 needs the game's own UI scale clamped down to match, and the
  pairing is `bartleby/runtime/game/game_sizing.py`'s ladder. `Resolution` is written to
  `preferences.xml`, `UISize` only to `config.xml`; neither file holds both. The user's
  own UI scale is captured **once** into `settings.json` and given back on quit — never
  re-read from `config.xml`, which after one session holds our clamp rather than their
  preference.
- **A configuration that will not fit cannot be launched**, and the entry that cannot
  launch is **disabled with the reason, never hidden**. `bartleby/qt/screen_fit.py` is
  the one place that asks; the surfaces that must agree are `ProfileCard`/`AccountCard`,
  the Launch menu, `LauncherPopup`, and both resolution combos (`accounts_tab.py` and
  `profile_editor.py`). Disabled where it would *launch*, though (the Quick Launch
  screen, where a click selects and the Launch button or a double-click launches): the same cards
  draw the Game settings tab and the profile editor, where a click edits or does nothing
  at all and the refusal is a note instead. That is the card's `CardMode` and the
  `refuses_when_unfit` that reads it, never a fresh test of the fit result.
- **The user never scrolls to see a game window.** Screen space caps the game size
  (configured layout, not the panel minimums), and `minimum_window_size` runs the other
  way to keep the window and the splitters off the game. Both are kept; they are not
  alternatives.
- **The game is DPI-aware only because we start it so.** It declares no awareness, so
  Windows stretches it on a scaled display. Every launch goes through
  `launch_profile.start_instance`, never wizwalker's, and a window that is scaled anyway
  is held detached under a `ScaledTile`, never embedded (`bartleby/shared/game_dpi.py`).
- **The budget is the larger of the configured layout and the *live* game area.**
  Sidebar widths and the canvas height are startup seeds — nothing persists a splitter
  drag — so without the live term a user who makes room by dragging is still refused.
  Re-judging on a resize calls `set_unavailable` on the cards that already exist; it must
  never rebuild them, or a drag destroys and recreates every card several times a second.

## Game view slots vs. player indices

A tile's position and a tile's caption come from **two different numbers**, and conflating
them is the bug class this split exists to prevent. The full reasoning is in
`bartleby/runtime/clients/tile_slots.py`; the short form:

| | is a position in | pinned by | decides |
|---|---|---|---|
| **slot** | `ClientManager._client_order` | `reserve_slots`, before any window exists | *where* a tile sits |
| **player** | `ClientManager.clients` (hooked only, compacted) | whichever clients are in game right now | what the tile is *called* |

They agree only while every account in the ordering is in game. Any window at character
select, crashed, or unhooked by hand pulls them apart.

**Which one to look at when something is wrong:** a tile in the wrong grid cell, or one
that moved when it should not have, is a *slot* problem — `_client_order` and
`build_tile_slots`. A wrong caption, or a wizard name on the wrong tile, is a *player*
problem — `ClientManager.clients` and whatever compacted it. A game window that flashes or
pops out of the grid is `plan_tile_changes`, which exists so a slot change is a re-key and
never a re-embed.

Things to preserve:

- **A window is embedded as soon as it is identified, not when it is in game.** Embedding
  is `SetParent` and `ClientTile` takes an hwnd; the account comes from the *window title*,
  which the launcher sets right after login. That is what makes `auto_select_character`
  off usable: every window arrives in the game view at character select and the user picks
  characters in one place. It is also why `_refresh_account_map` runs over
  `self._handler.clients` rather than the hooked list.
- **A window that is not in game has `player is None`, and is captioned by its account.**
  Not a fallback — a bot cannot route to it, so it is not Player anything yet. Do not
  invent a number for it; the sidebar and the FSM would disagree with it immediately.
- **`ClientManager.clients` stays hooked-only and contiguous.** Bot nodes address players
  by position in that list. A hole in it is not expressible, which is why the slot index
  could not simply replace it.
- **A Main tile held for a wizard still launching is named by slot**, `set_layout`'s
  `played_slots`, since that wizard has no player index to name it by. Handing Main to the
  wizards in game instead moved it, with a resize, as each one before it in slot order came in.
- **`_sync_tiles()` runs every detection tick, not only when the client list changes.** A
  window reaching character select changes no client list — it is not a client — and it is
  precisely the window that needs to appear. `sync_tiles` is a no-op when nothing moved.
- **Vacate every moving slot before filling any.** A player swap moves two tiles at once;
  clearing them one at a time throws away the tile the previous move just wrote. That bug
  was live in the first draft of `_apply_moves` and the swap test is what caught it.
- **A resize is asked for and answered, never waited on.** A product that places tiles by rung
  hears `game_size_wanted` once a target has settled, and calls `game_resized` when the runtime has
  an answer, and `refit` embeds the game again then, since an apply takes it out of its tile.
  `docs/WINDOW_SIZING.md`, "Resizing a running client", has the rest. `ClientTile` never moves a
  game that is out of its tile: it is a top-level window until `refit`.
- **Whether a game is away is read from the window**, by `watch_game` on the focus poll, and not
  kept from who asked for what. A resize can wait out a fight, or end with nobody told, and a
  ring drawn from a flag would outlast its reason.

## Player cards are drawn from views

A player card (`sidebar/player_card.py`) draws a `PlayerView` (`bartleby.runtime.views`), a
frozen value, and holds no client: `player_card.py` imports nothing from wizwalker, and a test
fails if it does. `PlayerColumn` (`sidebar/player_column.py`) is the Players tab: a `CardColumn`
of the hooked clients' cards, a `SidebarSection` of the unhooked, and the bulk row above both,
and it supplies the tab's *only* scroll area, the column's. **Whoever builds the view keeps the
refresh contract**, since that is where the client is: BartleBot's `ClientSection` refresh loop,
on the GUI's loop, and BartleBuddy's session, from its state reader on the runtime thread.

- **Refresh rate is the builder's.** BartleBot's is adaptive, decided by
  `client_refresh_interval(bot_running, players_visible)`: `CLIENT_REFRESH_INTERVAL_IDLE`
  (0.1 s) while idle, `CLIENT_REFRESH_INTERVAL_RUN` (0.5 s) during a bot run, and
  `CLIENT_REFRESH_INTERVAL_HIDDEN` (2.0 s) whenever the Players tab is not the current tab;
  visibility is checked *first*, so a hidden tab during a run polls at the slowest rate. It
  never stops entirely, because the zone dropdown reads each card's cached zone through
  `client_zones()`. These constants live in `bartleby/runtime/timing.py`. BartleBuddy's
  session publishes a view only when it changed, at most every `PUBLISH_INTERVAL`.
- **Per-card timeout**: each read is wrapped in `asyncio.wait_for(timeout=CLIENT_REFRESH_TIMEOUT)`
  inside the gather, so a single slow client read can't stall the whole cycle.
- **Loading guard**: a builder checks `is_loading()` first and sends a `loading` view, with the
  rows it had, skipping the `zone_name()` and `body.position()` reads that produce stale or slow
  results during zone transitions. The card keeps the zone it drew last.
- **WizWalker reads are synchronous**: despite the `async def` signatures, WizWalker memory reads
  (`zone_name()`, `body.position()`, etc.) call `ReadProcessMemory` synchronously on the event
  loop thread — they are not truly non-blocking. Keep this in mind when reasoning about latency
  or contention.
- **The wizard name costs nothing**: a view's `wizard_name` is `wizard_names.cached_name()`, a
  dict lookup that the client manager's loop fills once per character. Do not make a card trigger
  detection — `resolve_names()` can open the character page, which would flash the game UI every
  refresh. The card applies Streamer Mode itself.
- **The account's color is in every view**, because the client manager learns an identity
  inside its loop and signals nothing when it does. Anything resolved once in a card's
  constructor is resolved before the client is identified.
- **A view changes what a card says; a list change rebuilds the column.** `show_views` hands
  each card its newest view and builds nothing; `set_players` is for a change of the client
  list, and a product calls it only then, since a rebuild cancels a drag under way.
- **Cards are re-keyed, not rebuilt.** `set_players` holds each card against its `hwnd` and
  re-uses it while that window is still in the same bucket, calling `set_index` rather than
  constructing a replacement — otherwise a drag-reorder resets what a card keeps (BartleBot's
  freecam toggle) and blanks every row. A client that crosses between hooked and unhooked *is*
  rebuilt, because whether a card has a drag grip is fixed at construction; so is one whose view
  names other product verbs.
- **What a product adds**: rows and badges in the view, its own verbs as `PlayerVerb`s that
  answer on `verb_triggered(hwnd, id)`, and a card subclass, through `PlayerColumn`'s
  `card_factory`, for anything more (`_header_extras`, `_build_extras`). A reorder leaves the
  column as `order_changed`, the windows in their new order; the product turns it into the
  permutation its client manager's `reorder_clients` takes.

## Every drag-reordered list takes the keyboard too

A drag is not reachable from the keyboard, so every list `DragReorder` hosts also takes
**Alt+Up / Alt+Down** and offers **Move up / Move down** first in a card's right-click menu
(#155). The combat order, a row rather than a column, takes Alt+Left / Alt+Right in the same
way (below). Both go through `DragReorder.move`, the path a drop takes, so a host needs nothing
for it; `set_cards` hands each card the route (`CardFrame.set_reorder_route`). A new card
list gets it by using `DragReorder` -- do not give one its own arrows.

- **The route holds the engine and the card weakly.** A card keeps its route, and a strong
  reference closed a cycle the collector broke by clearing the engine's attributes while
  Qt still had it filtering the grips' events -- an `AttributeError` in `eventFilter`, in
  an unrelated test, only under `-n auto`.
- **A Move entry's keys are text in its label** (`add_move_actions`), never the action's
  shortcut: the card already owns Alt+Up as a `QShortcut`, and two bindings for one key
  are ambiguous, so Qt fires neither.

## The combat order row: chips joined into steps

`CombatOrderWidget` draws a duel's entry steps (BartleBot #337, Stage 5): a step's players are
chips on one band, filled rather than outlined, and a chip of its own has none, so a
one-at-a-time order looks as it always did. Everyone at once is one band of every chip; there
is no checkbox. The rules:

- **Every gesture is an edit in `shared/entry_edits.py`**, which has no Qt, and the row keeps
  only what `allowed` passes: in round order, with a starter for every team size from Min to
  Max players, asked of the model (`DuelConfig.unstarted`). Never write a second rule for
  either here: the plan's first one ("the first step, or one after only bigger players")
  refused rounds that are fine.
- **Where a drop lands is `drop_target`**: a chip's middle joins its step, its outer
  `EDGE_SHARE`, a gap or past an end puts the player alone there, and inside a band every
  drop joins. A refused drop marks nothing and changes nothing, but the drag's enter is
  taken anywhere: every drag begins over its own chip, where nothing would land, and Qt sends
  a widget that ignored the enter no move and no drop for the rest of that drag.
- **A drop is applied after `QDrag.exec` returns**, and a chip's menu opens a turn after its
  click (`request_menu`) and belongs to the row. Each edit rebuilds the chips, so either one
  done inside a chip's own handler deletes the chip under the call.
- **The keyboard has every gesture**: Alt+Left and Alt+Right move a chip a gap (left is
  later, the row being mirrored), and its menu, from a click, Space, Enter, the Menu key or a
  right-click, holds Walk in with, Walk in alone and the moves, their keys in the label.
- **The round is `stagger`'s**: the menu's With the team and Round 1 to 5, and the hourglass
  on a late step's leftmost chip. Off, as BartleBuddy has it, a round a shared duel carries is
  kept and never shown.
- **The header row and the chip row share `CHIP_SPACING` and `BAND_MARGIN`**, so each gem
  stays over its chip.

**A control whose meaning is drawn names itself for a screen reader.** A chip, a pill or a
painted mark says nothing to one: set `setAccessibleName` to what it is ("Player 2") and
`setAccessibleDescription` to what its drawing says ("Walks in after Player 4, with Player 3,
in whatever order they arrive"), as the combat order's chips do.

## Measure a layout bug before theorising

Moved from BartleBot's `tools/CLAUDE.md` (2026-10-30). The probe and the widgets it names are
BartleBot's, as the worked example; the method is the family's.

`tools/probe_layout.py` is the equivalent of the rule above for BartleBot's *own* GUI.
It builds a real `BotCanvas` offscreen, drives a scripted interaction, and prints what
Qt did: each widget's height at every step, the event stream, and each paint's damage
rect. No game client, so it is cheap to re-run.

```bash
uv run python tools/probe_layout.py mode            # Run/Edit switches
uv run python tools/probe_layout.py mode --tags 6   # a heavily tagged bot, whose tags wrap
uv run python tools/probe_layout.py paints --show   # paint damage; --show to really paint
```

`bartlebot/gui/debug/qt_layout_debug.py` is the reusable half — `LayoutTracer` and
`size_snapshot` — so the same instrumentation can be attached to the live app when a bug
only reproduces there. It is installed nowhere by default and hooks nothing.

**Widths measured offscreen are not the app's widths.** The offscreen platform resolves
`fusion`, and the app resolves `windows11`; fusion's controls are much wider at the same
font metrics — a "Gear" tag pill is 80px there and 59px in the app, a ~35% error that
compounds across a row. Heights are close enough to reason about, widths are not. So
**anything about wrapping, eliding or how much room a row needs must be measured with
`--show`**, which uses the real platform and therefore the real style. This is the same
trap `tests/CLAUDE.md` describes for CI, arriving through a different door: there the
runner has the wrong style, here the probe does.

**Reach for it before forming a theory about a layout or repaint bug.** #83's toolbar
flicker took four wrong guesses — deferred `deleteLater`, height-for-width propagation,
`setUpdatesEnabled`, a forced re-layout — each of which sounded right and measured as
having no effect. One run of this printed the answer: Bar B was given six different
heights per Run/Edit round trip, four of them heights no mode had asked for, and it ended
18px taller than its own size hint said it should be.

Two readings carry most of the diagnostic weight:

- **Geometry that disagrees with the widget's own `sizeHint` after the event loop has
  turned** means a parent laid the widget out from a hint that has since changed, and
  nothing is coming to correct it. Qt delivers `LayoutRequest` as a *posted* event, so a
  parent whose request is served before its child's measures the state the child is
  leaving. Fix it by removing the dependence — a height that never changes cannot be read
  at the wrong moment — not by forcing a re-measure afterwards, which in #83 landed on the
  right pixel for two cycles and then stopped.
- **A height the widget passed through that no resting state asked for** is a frame that
  was painted. That is what a flicker *is*, and counting them is the difference between a
  bar that is legitimately taller in Edit mode and one that overshoots on the way there.

One Qt trap the tool was built around, worth knowing before reading a trace:
**`QWidgetItem` answers `heightForWidth` from the widget's *layout*, never from the
widget's own override.** So a wrapping widget — anything holding a `FlowLayout` — cannot
floor its height by overriding `sizeHint` or `heightForWidth`; the parent reads straight
past both. `setMinimumHeight` is the floor a parent honors. `_TagsField` in
`bartlebot/gui/canvas/bot_header.py` sets both, and the comment there says why.

## `setSpacing` does not reach a spacer

`QHBoxLayout.setSpacing(n)` puts `n` px between consecutive **widgets**, not after an item
added with `addSpacing()` or `addStretch()`. A row with `setSpacing(4)`, `addSpacing(18)`,
`addWidget(frame, 1)` places the frame at x=18, not 22. It bit BartleBot's `CardFrame`: a
non-draggable card stood a spacer in for the grip, and its frame sat 4 px left of every
draggable card's. When a spacer stands in for a hidden or absent widget, add the widget's
width **and** the row's spacing (`GRIP_GUTTER`), and measure `.x()` after `processEvents()`
rather than trust the arithmetic.

## `unsetCursor()` on a `QGraphicsView` item can segfault

Qt 6's `QGraphicsViewPrivate::_q_unsetViewportCursor()` reads `lastMouseEvent->position()`
without the `useLastMouseEvent` guard every other reader has. On a view that has never
received a mouse event that storage is uninitialized, so `QGraphicsItem::unsetCursor()`
crashes when the view is under the mouse and the item is at the pointer: timing and
pointer dependent, and any probing before the call makes it vanish. Qt 5.15 initialized the
member; Qt 6 dropped it, and the guard is still missing in `dev`, so a pin bump will not fix
it. Deliver one synthetic `QMouseEvent` to the viewport in the view's `showEvent`, as
BartleBot's `GraphView` does (BartleBot #95). Do not chase it in the item.
