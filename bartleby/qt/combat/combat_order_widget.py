"""CombatOrderWidget: a duel's entry, as chips a user drags into steps.

The row runs **right to left**, and each position wears the game's own gem beside its
ordinal. :mod:`bartleby.qt.widgets.cards.duel_slot_gem` has the why, and is the one place
that reasoning is written down. What matters here is that the first step walks in *first*
and is drawn *rightmost*, so every loop that builds the row reverses, and every loop that
reads or writes the value does not.

WHAT IT DRAWS

Its value is a duel's entry steps (:class:`~bartleby.shared.strategy_models.EntryStep`),
every one of them (BartleBot #337, Stage 5). A step's players are chips on one band, so a
step of several players reads as one thing, and one of its own is a plain chip. Everyone at
once is one band of every chip: there is no checkbox, since that would be a second way to
say it. With *stagger*, a product that walks a late step in at its round (BartleBot), a
late step's leftmost chip wears an hourglass and the round.

HOW IT IS EDITED

Every gesture is one of :mod:`bartleby.shared.entry_edits`' edits, and the row keeps only
steps that edit module :func:`~bartleby.shared.entry_edits.allowed`: in round order, and with a
starter for every team size from Min to Max players.

- **A drag.** A drop on the middle of a chip joins its step, and so its round. A drop on a
  chip's outer edge, in a gap, or past either end puts the player in a step of its own there,
  keeping its round, which splits it out of a step of several. Inside a band, every drop
  joins. :func:`drop_target` is that rule, without Qt. A drop the rules refuse shows no
  marker and does nothing, as ``DragReorder`` skips a slot its ``accepts`` refuses.
- **A click, or the keyboard.** A chip takes focus. Alt+Left and Alt+Right move it one gap
  (:func:`~bartleby.shared.entry_edits.nudge`), and a click, Space, Enter, the Menu key or a
  right-click opens its menu: with *stagger* the step's round, then Walk in with, Walk in
  alone, and the two moves with their keys.

Moved from BartleBot's ``gui/sidebar/sections/combat_order_widget.py``.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from PyQt6.QtCore import QByteArray, QEvent, QMimeData, QPoint, QRect, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QDrag, QKeySequence, QPainter, QPen
from PyQt6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QMenu, QVBoxLayout, QWidget

from bartleby.qt.art_signal import follow_art
from bartleby.qt.menu_utils import popup_menu
from bartleby.qt.theming.account_accent import account_accent, account_tint
from bartleby.qt.theming.icon_utils import svg_pixmap
from bartleby.qt.theming.theme import THEME
from bartleby.qt.theming.themed import set_style_sheet
from bartleby.qt.widgets.cards.duel_slot_gem import DuelSlotGem, duel_slot_tooltip
from bartleby.qt.widgets.layout.discard import discard_widget
from bartleby.shared import entry_edits
from bartleby.shared.strategy_models import MAX_JOIN_ROUND, EntryStep, collapse_entry

_CHIP_MIME = "application/x-bartleby-combat-order-chip"
_CHIP_NAME = "combatOrderChip"
_ORDINALS = ["1st", "2nd", "3rd", "4th"]

#: How many positions a duel has. A Wizard101 team is four wizards, and the header row is
#: built to all four and hidden down -- see the header build in ``__init__``.
_MAX_SLOTS = 4

#: The gap between two chips, in the chip row and the header row alike, so each header
#: cell stays over its own chip. Wide enough that two bands side by side read as two.
CHIP_SPACING = 10
#: How far a band reaches past its chips, all round.
BAND_MARGIN = 3
#: The share of a chip, at each end, where a drop makes a step of its own rather than
#: joining the chip's step. The middle is the larger target, since joining is the gesture
#: nothing else offers by mouse, and an edge still reads as "beside this one".
EDGE_SHARE = 0.3
#: The hourglass on a late step's chip, in logical pixels.
BADGE_ICON_PX = 12

#: The chip menu's two moves, with the keys they show: the row is drawn right to left, so
#: left is later.
MOVE_LEFT = "Move left"
MOVE_RIGHT = "Move right"
MOVE_LEFT_KEYS = QKeySequence("Alt+Left")
MOVE_RIGHT_KEYS = QKeySequence("Alt+Right")
WALK_IN_WITH = "Walk in with"
WALK_IN_ALONE = "Walk in alone"
WITH_THE_TEAM = "With the team"
ROW_NAME = "Combat order"


def _ordinal(n: int) -> str:
    return _ORDINALS[n - 1] if 1 <= n <= len(_ORDINALS) else f"{n}th"


def round_label(joins: int) -> str:
    """A round's entry in the chip menu: ``With the team``, ``Round 2``."""
    return f"Round {joins}" if joins else WITH_THE_TEAM


@dataclass(frozen=True)
class DropTarget:
    """Where a dropped chip goes: onto *player*'s step (``join``), or alone before step *before*."""

    join: int | None = None
    before: int | None = None


def drop_target(x: float, cells: Sequence[tuple[float, float, int, int]]) -> DropTarget | None:
    """Where a drop at *x* lands, among *cells*, each ``(left, right, step, player)`` drawn left to right.

    The middle of a chip joins its step, and its outer :data:`EDGE_SHARE` at either end, a
    gap, or anywhere past an end puts the player in a step of its own there. A chip's edge
    against another chip of its own step, and the gap between them, join, since a step's
    players walk in together and have no order to drop between. The row runs right to left,
    so the left of step *s* is before step *s* + 1. None with no cells.
    """
    if not cells:
        return None
    for k, (left, right, step, player) in enumerate(cells):
        same_left = k > 0 and cells[k - 1][2] == step
        same_right = k + 1 < len(cells) and cells[k + 1][2] == step
        if x < left:
            return DropTarget(join=player) if same_left else DropTarget(before=step + 1)
        if x < right:
            edge = (right - left) * EDGE_SHARE
            if x < left + edge and not same_left:
                return DropTarget(before=step + 1)
            if x >= right - edge and not same_right:
                return DropTarget(before=step)
            return DropTarget(join=player)
    return DropTarget(before=cells[-1][2])


class _PlayerChip(QFrame):
    """One player's chip: a drag source, a focus stop and its menu's anchor."""

    def __init__(self, player_num: int, widget: CombatOrderWidget, color_key: int | None = None) -> None:
        super().__init__()
        self._player_num = player_num
        self._widget = widget
        self._drag_start_pos: QPoint | None = None
        self._drop_highlight = False
        self._enabled_visual = True
        # The round a late step's badge says, on the step's leftmost chip; 0 is no badge.
        self._badge_round = 0
        # The account currently in this slot, as a palette slot rather than a color, so a
        # theme switch re-resolves. ``None`` is the normal case -- nothing hooked -- and
        # draws the chip exactly as it always did. See gui/theming/account_accent.py.
        self._color_key = color_key
        # Named, so its rule reaches it and not its label, a QFrame too.
        self.setObjectName(_CHIP_NAME)
        self.setFixedHeight(28)
        self.setMinimumWidth(40)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(f"Player {player_num}")
        self._label = QLabel(f"P{player_num}")
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(self._label)
        self._refresh_style()

    @property
    def player(self) -> int:
        """The player this chip is."""
        return self._player_num

    @property
    def badge_round(self) -> int:
        """The round this chip's hourglass says, or 0 when it wears none."""
        return self._badge_round

    def set_badge_round(self, joins: int) -> None:
        self._badge_round = joins
        self.update()

    def set_drop_highlight(self, on: bool) -> None:
        if on != self._drop_highlight:
            self._drop_highlight = on
            self._refresh_style()

    def _refresh_style(self) -> None:
        if not self._enabled_visual:
            # Matches the app-wide disabled palette (surface_disabled /
            # text_disabled) rather than inventing a third "off" look -- these
            # chips sit inches from real disabled buttons in the combat tab.
            bg = THEME.surface_disabled
            text_color = THEME.text_disabled
            border = THEME.surface_disabled
            border_width = "1px"
        else:
            # Tinted and outlined in the account's color rather than filled with it. That
            # is the app's whole convention for account color -- see ``AccountPill`` --
            # and it matters more here than anywhere: four saturated fills in a row would
            # make the combat order the loudest thing on the panel, when what it is
            # actually saying is an *order*, which the positions already say.
            tinted = self._color_key is not None and not self._drop_highlight
            bg = account_tint(self._color_key) if tinted else THEME.surface
            text_color = THEME.text
            if self._drop_highlight:
                border, border_width = THEME.accent, "2px"
            elif self._color_key is not None:
                border, border_width = account_accent(self._color_key), "1px"
            else:
                border, border_width = THEME.border, "1px"
        # Focus is said in the accent, as a drop target is: the keyboard's chip is the one
        # Alt+Left and the menu act on, and nothing else on the chip says which it is.
        chip = f"QFrame#{_CHIP_NAME}"
        focus = f" {chip}:focus {{ border: 2px solid {THEME.accent}; }}" if self._enabled_visual else ""
        set_style_sheet(
            self, f"{chip} {{ background: {bg}; border: {border_width} solid {border}; border-radius: 4px; }}{focus}"
        )
        set_style_sheet(
            self._label, f"color: {text_color}; font-size: {THEME.font_small_px}px; font-weight: 600; border: none;"
        )

    def set_enabled_visual(self, enabled: bool) -> None:
        self._enabled_visual = enabled
        self.setCursor(Qt.CursorShape.OpenHandCursor if enabled else Qt.CursorShape.ArrowCursor)
        self._refresh_style()

    def paintEvent(self, event) -> None:  # noqa: ANN001
        super().paintEvent(event)
        if not self._badge_round:
            return
        # The hourglass and the round, at the chip's left end: the end its band reaches
        # toward the later steps, and clear of the centered name. Read from ``THEME`` here,
        # so a theme switch has nothing baked to re-derive.
        color = THEME.text_disabled if not self._enabled_visual else THEME.text_muted
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        ratio = self.devicePixelRatioF()
        icon = svg_pixmap("hourglass", round(BADGE_ICON_PX * ratio), tint=color).copy()
        icon.setDevicePixelRatio(ratio)
        top = (self.height() - BADGE_ICON_PX) // 2
        painter.drawPixmap(6, top, icon)
        font = painter.font()
        font.setPixelSize(THEME.font_subtext_px)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor(color))
        text_rect = QRect(6 + BADGE_ICON_PX + 2, 0, self.width(), self.height())
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, str(self._badge_round))
        painter.end()

    # ------------------------------------------------------------------
    # A press: a drag, or a click that opens the menu
    # ------------------------------------------------------------------

    def mousePressEvent(self, event) -> None:  # noqa: ANN001
        if event.button() == Qt.MouseButton.LeftButton and self._widget.editable:
            self._drag_start_pos = event.pos()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: ANN001
        if (
            self._drag_start_pos is not None
            and event.buttons() & Qt.MouseButton.LeftButton
            and self._widget.editable
            and (event.pos() - self._drag_start_pos).manhattanLength() >= QApplication.startDragDistance()
        ):
            self._start_drag()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: ANN001
        # A release with no drag started is a click. A drag never gets here: QDrag.exec
        # takes the release, and ``_start_drag`` has cleared the press already.
        clicked = self._drag_start_pos is not None and event.button() == Qt.MouseButton.LeftButton
        self._drag_start_pos = None
        super().mouseReleaseEvent(event)
        if clicked:
            self._widget.request_menu(self._player_num, self.mapToGlobal(QPoint(0, self.height())))

    def contextMenuEvent(self, event) -> None:  # noqa: ANN001
        self._widget.request_menu(self._player_num, event.globalPos())

    def keyPressEvent(self, event) -> None:  # noqa: ANN001
        key, mods = event.key(), event.modifiers()
        if mods == Qt.KeyboardModifier.AltModifier and key in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            # Left is later: the row is drawn right to left.
            self._widget.nudge(self._player_num, 1 if key == Qt.Key.Key_Left else -1)
            return
        if not mods and key in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Menu):
            self._widget.request_menu(self._player_num, self.mapToGlobal(QPoint(0, self.height())))
            return
        super().keyPressEvent(event)

    def _start_drag(self) -> None:
        self._drag_start_pos = None
        mime = QMimeData()
        mime.setData(_CHIP_MIME, QByteArray(str(self._player_num).encode()))
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.setPixmap(self.grab())
        drag.setHotSpot(self.rect().center())
        self._widget._drag_began()
        drag.exec(Qt.DropAction.MoveAction)
        # The drop is applied only now. Rebuilding the row inside the drop would delete
        # this chip while QDrag.exec, below it on the stack, is still running.
        self._widget._drag_ended()


class _ChipRow(QWidget):
    """The chips' row: lays them out, paints each step's band behind them, and takes the drops."""

    def __init__(self, owner: CombatOrderWidget) -> None:
        super().__init__(owner)
        self._owner = owner
        self.setAcceptDrops(True)
        self.setAccessibleName(ROW_NAME)
        # Where the insertion marker stands during a drag, in this row's x, or None.
        self.marker_x: int | None = None

    def paintEvent(self, event) -> None:  # noqa: ANN001
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        # One band per step of several players, behind its chips: a fill rather than an
        # outline, so the chips read as one thing without another line around them.
        band = QColor(THEME.border)
        band.setAlpha(110)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(band)
        for rect in self._owner._band_rects():
            painter.drawRoundedRect(rect, 6, 6)
        if self.marker_x is not None:
            painter.setPen(QPen(QColor(THEME.accent), 2))
            top, bottom = BAND_MARGIN - 1, self.height() - BAND_MARGIN
            painter.drawLine(self.marker_x, top, self.marker_x, bottom)
        painter.end()

    def dragEnterEvent(self, event) -> None:  # noqa: ANN001
        self._owner._drag_over(event)

    def dragMoveEvent(self, event) -> None:  # noqa: ANN001
        self._owner._drag_over(event)

    def dragLeaveEvent(self, event) -> None:  # noqa: ANN001
        self._owner._clear_preview()

    def dropEvent(self, event) -> None:  # noqa: ANN001
        self._owner._drop(event)


class CombatOrderWidget(QWidget):
    """A duel's entry: the gems and ordinals of its positions over the players' chips, laid out as the duel is.

    **Both rows run right to left**, so the player who enters first sits at the right-hand
    end under the Sun gem, which is where the duel itself puts them. See
    :mod:`bartleby.qt.widgets.cards.duel_slot_gem`. Only the *drawing* is mirrored: the value
    is still an ordinary first-to-last list, so nothing outside this widget changes.

    :meth:`get_value` is the steps, or [] for one step of everyone with the team, the one
    stored form of everyone at once (``collapse_entry``). :meth:`set_value` takes any
    entry and draws every player from P1 to Max players, padding as the model does.
    """

    changed = pyqtSignal()

    def __init__(self, max_players: int = 4, parent=None, *, stagger: bool = False) -> None:
        """*stagger* is a product that walks a late step in at its round, BartleBot: a late step
        then wears its round, and a chip's menu sets it. Off, a step's round is kept as it is
        and never shown, since the product walks everyone in with the team."""
        super().__init__(parent)
        self._stagger = stagger
        self._min_players = 1
        self._max_players = max_players
        self._steps: list[EntryStep] = entry_edits.full_steps([], max_players)
        self._editable = True
        # A drop made during a real drag, applied once QDrag.exec has returned.
        self._dragging = False
        self._pending: list[EntryStep] | None = None
        self._highlighted: set[int] = set()

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(4)

        # Row 1: whatever the embedder puts at the right-hand end. A layout rather than a
        # bare widget, so a surface can hang its own controls here: the duel editor's Min
        # and Max players belong over the order, being the other half of the same question.
        self._header_layout = QHBoxLayout()
        self._header_layout.setContentsMargins(0, 0, 0, 0)
        self._header_layout.setSpacing(6)
        self._header_layout.addStretch(1)
        outer.addLayout(self._header_layout)

        # Row 2: one header cell per position -- the duel's gem, then the ordinal.
        #
        # Built for all four slots and hidden down to ``max_players``, rather than built
        # to the current maximum: the cells are laid out reversed, so growing the row
        # would otherwise have to insert at the *front* to keep slot 1 on the right, and
        # an insert index computed from a reversed layout is the kind of arithmetic that
        # is right until the first two-player duel.
        self._header_row = QWidget()
        header_layout = QHBoxLayout(self._header_row)
        # The chip row's margins and spacing, so each cell stays over its chip.
        header_layout.setContentsMargins(BAND_MARGIN, 0, BAND_MARGIN, 0)
        header_layout.setSpacing(CHIP_SPACING)
        self._header_cells: list[QWidget] = []
        self._header_labels: list[QLabel] = []
        self._gems: list[DuelSlotGem] = []
        for slot in reversed(range(1, _MAX_SLOTS + 1)):
            cell, label = self._build_header_cell(slot)
            header_layout.addWidget(cell, 1)
            # Indexed by slot, not by layout position, so every other method can say
            # ``self._header_labels[slot - 1]`` and mean it.
            self._header_cells.insert(0, cell)
            self._header_labels.insert(0, label)
        self._sync_header_visibility()
        outer.addWidget(self._header_row)
        # A gem shows or hides on whether its art resolved, so each looks again. Only its
        # cell is ever hidden for the duel's size, so the gem's own visibility is its own.
        follow_art(self, lambda: [gem.set_slot(gem.slot) for gem in self._gems])

        # Row 3: the chips, on their bands.
        self._chip_row = _ChipRow(self)
        self._chip_layout = QHBoxLayout(self._chip_row)
        self._chip_layout.setContentsMargins(BAND_MARGIN, BAND_MARGIN, BAND_MARGIN, BAND_MARGIN)
        self._chip_layout.setSpacing(CHIP_SPACING)
        self._chips: list[_PlayerChip] = []
        # A palette slot per player, or empty when nothing is hooked. Held rather than
        # applied, because the chips are rebuilt on every edit and every max-players
        # change and each rebuild has to arrive already colored.
        self._color_keys: list[int | None] = []
        outer.addWidget(self._chip_row)

        self._rebuild_chips()

    def _sync_header_visibility(self) -> None:
        """Show one header cell per slot this duel has.

        By slot rather than by layout position. The cells are laid out reversed, so
        hiding "the last few" would hide slots 1 and 2 -- the two a two-player duel
        actually has -- and leave Star and Moon standing over nothing.
        """
        for slot, cell in enumerate(self._header_cells, start=1):
            cell.setVisible(slot <= self._max_players)

    def _build_header_cell(self, slot: int) -> tuple[QWidget, QLabel]:
        """One position's header: its gem and its ordinal, centered over the chip below.

        The ordinal stays beside the gem rather than being replaced by it. The gems are
        the *game's* vocabulary -- nothing on this screen teaches a user who has never
        opened the sigil dialog that a purple moon means "last" -- and on the majority of
        installs, which have never run the extractor, the gem is not there at all.
        """
        cell = QWidget(self._header_row)
        row = QHBoxLayout(cell)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(3)
        row.addStretch(1)
        gem = DuelSlotGem(slot, parent=cell)
        self._gems.append(gem)
        row.addWidget(gem, 0, Qt.AlignmentFlag.AlignVCenter)
        label = QLabel(_ordinal(slot), cell)
        set_style_sheet(label, f"color: {THEME.text_muted}; font-size: {THEME.font_subtext_px}px;")
        row.addWidget(label, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addStretch(1)
        cell.setToolTip(duel_slot_tooltip(slot))
        return cell, label

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    @property
    def editable(self) -> bool:
        """Whether the chips can be dragged, moved and given a round."""
        return self._editable

    @property
    def steps(self) -> list[EntryStep]:
        """Every step the row draws, first to last, everyone at once included as one step."""
        return [step.model_copy(deep=True) for step in self._steps]

    @property
    def chips(self) -> list[_PlayerChip]:
        """The chips, in the order they are drawn: left to right, so the last to walk in first."""
        return list(self._chips)

    def chip_for(self, player: int) -> _PlayerChip | None:
        return next((chip for chip in self._chips if chip.player == player), None)

    def set_player_color_keys(self, keys: list[int | None]) -> None:
        """Color each chip by the account currently in that player slot.

        Shorter lists are the normal case and are fine: two clients hooked colors P1 and
        P2 and leaves the rest plain, which is the truth about what is running.
        """
        self._color_keys = list(keys)
        self._rebuild_chips()

    def _color_key_for(self, player_num: int) -> int | None:
        index = player_num - 1
        return self._color_keys[index] if 0 <= index < len(self._color_keys) else None

    def add_header_widget(self, widget: QWidget) -> None:
        """Add *widget* to the right-hand end of the row over the gems.

        For a surface whose own controls answer the same question this widget does -- the
        duel editor's Min/Max players spin boxes, which say how many players there are
        while the chips say in what order they enter.
        """
        self._header_layout.addWidget(widget)

    def get_value(self) -> list[EntryStep]:
        """The entry the row shows: [] for one step of everyone with the team, else the steps."""
        return collapse_entry(self.steps, self._max_players)

    def set_value(self, steps: list[EntryStep]) -> None:
        """Show *steps*, every player from P1 to Max players in one, silently: this is loading, not an edit."""
        self._steps = entry_edits.full_steps(steps, self._max_players)
        self._rebuild_chips()

    def set_player_range(self, min_players: int, max_players: int) -> None:
        """The duel's Min and Max players: the team sizes a round or a join must leave a starter for.

        Set before :meth:`set_value` when a duel is loaded, so its players aren't cut to the
        previous duel's size on the way in.
        """
        self._min_players = min_players
        self.set_max_players(max_players)

    def set_min_players(self, n: int) -> None:
        self._min_players = n

    def set_max_players(self, n: int) -> None:
        """Update the number of player slots shown, dropping a player above *n* and padding one below.

        Everyone at once stays everyone at once: a new player joins the one band, as the
        stored form, no entry, means for any size.
        """
        if n == self._max_players:
            return
        everyone = len(self._steps) == 1 and not self._steps[0].round
        self._max_players = n
        # By slot rather than by layout position. The cells are laid out reversed, so
        # hiding "the last few" would hide slots 1 and 2 -- the two a two-player duel
        # actually has -- and leave Star and Moon standing.
        self._sync_header_visibility()
        if everyone:
            self._steps = entry_edits.full_steps([], n)
        else:
            kept = [EntryStep(players=[p for p in s.players if p <= n], round=s.round) for s in self._steps]
            self._steps = entry_edits.full_steps([s for s in kept if s.players], n)
        self._rebuild_chips()

    def set_editable(self, enabled: bool) -> None:
        self._editable = enabled
        for chip in self._chips:
            chip.set_enabled_visual(enabled)

    # ------------------------------------------------------------------
    # The edits, by player: what a drop, the menu and the keys call
    # ------------------------------------------------------------------

    def join(self, player: int, target: int) -> bool:
        """*player* walks in with *target*'s step. False, and nothing changed, when it is refused."""
        return self._apply(entry_edits.join(self._steps, player, target))

    def move_player(self, player: int, before: int) -> bool:
        """*player* alone, just before step *before*. False when it is refused."""
        return self._apply(entry_edits.move(self._steps, player, before))

    def split(self, player: int) -> bool:
        """*player* walks in alone, right after the rest of its step. False when it is refused."""
        return self._apply(entry_edits.split(self._steps, player))

    def nudge(self, player: int, direction: int) -> bool:
        """The keyboard's drag: *player* one gap later (1) or earlier (-1)."""
        if not self._editable:
            return False
        moved = entry_edits.nudge(self._steps, player, direction, self._min_players, self._max_players)
        return self._apply(moved, focus=player)

    def set_round(self, player: int, joins: int) -> bool:
        """*player*'s step joins in round *joins*, 0 with the team, and the row re-sorts by round."""
        if not self._stagger:
            return False
        return self._apply(entry_edits.with_round(self._steps, player, joins))

    def refusal(self, steps: list[EntryStep] | None) -> str:
        """Why the row would not keep *steps*, or "" when it would. None is an edit that changes nothing."""
        if steps is None:
            return "No change"
        if not entry_edits.in_round_order(steps):
            return "A later round can't walk in first"
        sizes = entry_edits.unstarted(steps, self._min_players, self._max_players)
        return entry_edits.nobody_starts_text(sizes, self._max_players) if sizes else ""

    def _apply(self, steps: list[EntryStep] | None, *, focus: int | None = None) -> bool:
        if not self._editable or steps is None or self.refusal(steps):
            return False
        had_focus = focus if focus is not None else self._focused_player()
        self._steps = steps
        self._rebuild_chips()
        if had_focus is not None and (chip := self.chip_for(had_focus)) is not None:
            chip.setFocus(Qt.FocusReason.OtherFocusReason)
        self.changed.emit()
        return True

    def _focused_player(self) -> int | None:
        focus = QApplication.focusWidget()
        return focus.player if isinstance(focus, _PlayerChip) and focus in self._chips else None

    # ------------------------------------------------------------------
    # The chip menu
    # ------------------------------------------------------------------

    def menu_for(self, player: int) -> QMenu | None:
        """*player*'s chip menu, or None while the row is read-only.

        With *stagger*, the step's round first, the current one checked and each that the
        rules refuse disabled with the reason as its tooltip. Then Walk in with, a submenu of
        the other steps, Walk in alone for a step of several players, and the two moves, with
        their keys in the label.
        """
        if not self._editable or entry_edits.step_of(self._steps, player) < 0:
            return None
        # Owned by the row, never by a chip: an entry rebuilds the chips.
        menu = popup_menu(self)
        menu.setToolTipsVisible(True)
        mine = entry_edits.step_of(self._steps, player)
        if self._stagger:
            current = self._steps[mine].round
            for joins in range(MAX_JOIN_ROUND + 1):
                action = menu.addAction(round_label(joins))
                action.setCheckable(True)
                action.setChecked(joins == current)
                refused = "" if joins == current else self.refusal(entry_edits.with_round(self._steps, player, joins))
                action.setEnabled(not refused)
                action.setToolTip(refused or entry_edits.round_text(joins))
                action.triggered.connect(lambda _=False, r=joins: self.set_round(player, r))
            menu.addSeparator()
        others = [step for index, step in enumerate(self._steps) if index != mine]
        if others:
            walk_with = menu.addMenu(WALK_IN_WITH)
            walk_with.setToolTipsVisible(True)
            for step in others:
                target = step.players[0]
                action = walk_with.addAction(entry_edits.players_words(step.players))
                refused = self.refusal(entry_edits.join(self._steps, player, target))
                action.setEnabled(not refused)
                if refused:
                    action.setToolTip(refused)
                action.triggered.connect(lambda _=False, t=target: self.join(player, t))
        if len(self._steps[mine].players) > 1:
            menu.addAction(WALK_IN_ALONE).triggered.connect(lambda: self.split(player))
        menu.addSeparator()
        for label, keys, direction in ((MOVE_LEFT, MOVE_LEFT_KEYS, 1), (MOVE_RIGHT, MOVE_RIGHT_KEYS, -1)):
            # The keys are text in the label, never the action's shortcut: the chip owns
            # them, and two bindings for one key are ambiguous, so Qt fires neither.
            action = menu.addAction(f"{label}\t{keys.toString(QKeySequence.SequenceFormat.NativeText)}")
            moved = entry_edits.nudge(self._steps, player, direction, self._min_players, self._max_players)
            action.setEnabled(moved is not None)
            action.triggered.connect(lambda _=False, d=direction: self.nudge(player, d))
        return menu

    def request_menu(self, player: int, at: QPoint) -> None:
        """Open *player*'s chip menu once the chip's own event is over.

        Deferred a turn, so the menu's event loop never runs inside a chip's handler: an
        entry rebuilds the chips, and the chip whose click opened the menu is then gone.
        """
        QTimer.singleShot(0, lambda: self.open_menu(player, at))

    def open_menu(self, player: int, at: QPoint) -> None:
        """Show *player*'s chip menu at *at*, a global position. Nothing while read-only."""
        menu = self.menu_for(player)
        if menu is not None:
            menu.exec(at)
            menu.deleteLater()

    # ------------------------------------------------------------------
    # Drag and drop
    # ------------------------------------------------------------------

    def _cells(self) -> list[tuple[int, int, int, int]]:
        """Each chip as ``(left, right, step, player)`` in the chip row's x, left to right."""
        steps = {p: index for index, step in enumerate(self._steps) for p in step.players}
        return [(c.x(), c.x() + c.width(), steps[c.player], c.player) for c in self._chips if c.player in steps]

    def _band_rects(self) -> list[QRect]:
        """Where each step of several players' band goes, in the chip row's coordinates."""
        rects = []
        for step in self._steps:
            if len(step.players) < 2:
                continue
            chips = [chip for chip in self._chips if chip.player in step.players]
            rect = chips[0].geometry()
            for chip in chips[1:]:
                rect = rect.united(chip.geometry())
            rects.append(rect.adjusted(-BAND_MARGIN, -BAND_MARGIN, BAND_MARGIN, BAND_MARGIN))
        return rects

    def _dragged_player(self, event) -> int | None:  # noqa: ANN001
        """The player a drag carries, when it is one of this row's chips, else None."""
        if not self._editable or not event.mimeData().hasFormat(_CHIP_MIME):
            return None
        source = event.source()
        if source is not None and source not in self._chips:
            return None
        try:
            return int(bytes(event.mimeData().data(_CHIP_MIME)).decode())
        except ValueError:
            return None

    def _result(self, player: int, target: DropTarget | None) -> list[EntryStep] | None:
        """The steps a drop of *player* on *target* would make, or None when it is refused."""
        if target is None:
            return None
        if target.join is not None:
            steps = entry_edits.join(self._steps, player, target.join)
        else:
            steps = entry_edits.move(self._steps, player, target.before)
        return None if steps is None or self.refusal(steps) else steps

    def _drag_over(self, event) -> None:  # noqa: ANN001
        player = self._dragged_player(event)
        target = drop_target(event.position().x(), self._cells()) if player is not None else None
        if player is None or self._result(player, target) is None:
            self._clear_preview()
            # The enter of a drag carrying one of this row's chips is taken wherever it is:
            # Qt sends a widget that ignored the enter no move and no drop for the rest of
            # the drag, and every drag begins over the chip it lifts, where a drop changes
            # nothing. A move over a refused spot is still ignored, so no drop lands there.
            if player is not None and event.type() == QEvent.Type.DragEnter:
                event.acceptProposedAction()
            else:
                event.ignore()
            return
        if target.join is not None:
            mine = entry_edits.step_of(self._steps, target.join)
            self._preview(set(self._steps[mine].players), None)
        else:
            self._preview(set(), self._marker_x(target.before))
        event.acceptProposedAction()

    def _marker_x(self, before: int) -> int:
        """The x of the gap before step *before*: right of its chips, the row being mirrored."""
        cells = self._cells()
        right_of = [c for c in cells if c[2] < before]  # earlier steps, drawn to the right
        left_of = [c for c in cells if c[2] >= before]
        if not left_of:
            return BAND_MARGIN // 2 + 1
        if not right_of:
            return self._chip_row.width() - BAND_MARGIN // 2 - 1
        return (max(c[1] for c in left_of) + min(c[0] for c in right_of)) // 2

    def _preview(self, players: set[int], marker_x: int | None) -> None:
        if players != self._highlighted:
            for chip in self._chips:
                chip.set_drop_highlight(chip.player in players)
            self._highlighted = players
        if marker_x != self._chip_row.marker_x:
            self._chip_row.marker_x = marker_x
            self._chip_row.update()

    def _clear_preview(self) -> None:
        self._preview(set(), None)

    def _drop(self, event) -> None:  # noqa: ANN001
        self._clear_preview()
        player = self._dragged_player(event)
        steps = None
        if player is not None:
            steps = self._result(player, drop_target(event.position().x(), self._cells()))
        if steps is None:
            event.ignore()
            return
        event.acceptProposedAction()
        if self._dragging:
            self._pending = steps
        else:
            self._apply(steps)

    def _drag_began(self) -> None:
        self._dragging = True
        self._pending = None

    def _drag_ended(self) -> None:
        self._dragging = False
        self._clear_preview()
        pending, self._pending = self._pending, None
        if pending is not None:
            self._apply(pending)

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _rebuild_chips(self) -> None:
        for chip in self._chips:
            discard_widget(chip, self._chip_layout)
        self._chips.clear()
        self._highlighted = set()
        # A product that doesn't stagger walks everyone in with the team, so its chips say
        # nothing of a round a shared duel carries, and keep it.
        said = self._steps if self._stagger else [EntryStep(players=s.players) for s in self._steps]
        # Reversed: the first step enters first and so belongs at the *right-hand* end,
        # under the Sun gem, and so does the first player of a step. ``_chips`` keeps the
        # layout's order, which is what makes ``_chips[i]`` the chip under the i-th visible
        # header cell.
        for step in reversed(said):
            for k, player_num in enumerate(reversed(step.players)):
                chip = _PlayerChip(player_num, self, self._color_key_for(player_num))
                chip.set_enabled_visual(self._editable)
                description = entry_edits.step_description(said, player_num)
                chip.setAccessibleDescription(description)
                if len(step.players) > 1 or step.round:
                    chip.setToolTip(description)
                if k == 0 and step.round:
                    chip.set_badge_round(step.round)
                self._chip_layout.addWidget(chip, 1)
                self._chips.append(chip)
        self._chip_row.update()

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.StyleChange:
            for lbl in self._header_labels:
                set_style_sheet(lbl, f"color: {THEME.text_muted}; font-size: {THEME.font_subtext_px}px;")
            for chip in self._chips:
                chip._refresh_style()
