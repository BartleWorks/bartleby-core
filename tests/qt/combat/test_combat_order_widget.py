"""The combat order row: a duel's entry steps as chips, joined, split and given a round."""

from __future__ import annotations

import pytest
from PyQt6.QtCore import QByteArray, QEvent, QMimeData, QPoint, QPointF, Qt
from PyQt6.QtGui import QContextMenuEvent, QDragEnterEvent, QDragLeaveEvent, QDragMoveEvent, QDropEvent, QKeyEvent
from PyQt6.QtWidgets import QApplication

from bartleby.qt.art_signal import announce_art_changed
from bartleby.qt.combat.combat_order_widget import (
    MOVE_LEFT,
    MOVE_RIGHT,
    ROW_NAME,
    WALK_IN_ALONE,
    WALK_IN_WITH,
    WITH_THE_TEAM,
    CombatOrderWidget,
    DropTarget,
    drop_target,
)
from bartleby.qt.testing.drag_helpers import show
from bartleby.qt.testing.extracted_art import write_extracted_art
from bartleby.qt.widgets.cards.duel_slot_gem import DuelSlotGem
from bartleby.shared.strategy_models import EntryStep, one_at_a_time


def test_new_art_shows_every_slots_gem(qapp):
    widget = CombatOrderWidget()
    gems = widget.findChildren(DuelSlotGem)
    assert len(gems) == 4
    assert all(gem.isHidden() for gem in gems)

    write_extracted_art(icons=[f"duel_slot_{slot}" for slot in range(1, 5)])
    announce_art_changed()

    assert sorted(gem.slot for gem in gems if not gem.isHidden()) == [1, 2, 3, 4]


def _steps(*shape) -> list[EntryStep]:
    return [EntryStep(players=s[0], round=s[1]) if isinstance(s, tuple) else EntryStep(players=list(s)) for s in shape]


def _row(qapp, entry, *, stagger=False, min_players=1, max_players=4) -> CombatOrderWidget:
    widget = CombatOrderWidget(stagger=stagger)
    widget.set_player_range(min_players, max_players)
    widget.set_value(entry)
    return show(qapp, widget, width=520, height=120)


def _bands(widget) -> list[list[int]]:
    """Each band's players, by the chips its rectangle covers."""
    return [
        sorted(chip.player for chip in widget.chips if rect.contains(chip.geometry().center()))
        for rect in widget._band_rects()
    ]


# -- its value is the entry's steps (BartleBot #337) -------------------------------------


def test_everyone_at_once_is_one_band_and_no_steps(qapp):
    widget = _row(qapp, [])

    assert widget.get_value() == []
    assert widget.steps == [EntryStep(players=[1, 2, 3, 4])]
    assert _bands(widget) == [[1, 2, 3, 4]]


def test_an_order_is_one_player_per_step_and_no_band(qapp):
    widget = _row(qapp, one_at_a_time([4, 3, 2, 1]))

    assert widget.get_value() == one_at_a_time([4, 3, 2, 1])
    assert _bands(widget) == []


def test_a_partial_order_is_padded_in_ascending_order(qapp):
    widget = CombatOrderWidget()
    widget.set_value(one_at_a_time([3]))

    assert widget.get_value() == one_at_a_time([3, 1, 2, 4])


def test_steps_of_several_players_are_drawn_as_bands_right_to_left(qapp):
    widget = _row(qapp, _steps([1, 2, 3], ([4], 2)))

    assert widget.get_value() == _steps([1, 2, 3], ([4], 2))
    assert [chip.player for chip in widget.chips] == [4, 3, 2, 1]
    assert _bands(widget) == [[1, 2, 3]]


def test_fewer_players_drops_them_from_their_steps(qapp):
    widget = CombatOrderWidget()
    widget.set_value(_steps([3, 4], ([1, 2], 1)))

    widget.set_max_players(2)

    assert widget.get_value() == _steps(([1, 2], 1))


def test_everyone_at_once_takes_in_a_new_player(qapp):
    widget = CombatOrderWidget(max_players=3)
    widget.set_value([])

    widget.set_max_players(4)

    assert widget.steps == [EntryStep(players=[1, 2, 3, 4])]


def test_more_players_pads_an_order_after_the_steps_with_the_team(qapp):
    widget = CombatOrderWidget(max_players=2)
    widget.set_value(_steps([2], ([1], 2)))

    widget.set_max_players(3)

    assert widget.steps == _steps([2], [3], ([1], 2))


# -- where a drop lands: the rule, without Qt --------------------------------------------

# Four chips left to right, 100 wide with 10 between: P4, P3, P2 and P1, each its own step,
# so step 3 is leftmost.
_ONE_EACH = [(0, 100, 3, 4), (110, 210, 2, 3), (220, 320, 1, 2), (330, 430, 0, 1)]
# P1–P3 together (step 0, on the right), then P4 (step 1).
_BANDED = [(0, 100, 1, 4), (110, 210, 0, 3), (220, 320, 0, 2), (330, 430, 0, 1)]


@pytest.mark.parametrize(
    ("x", "expected"),
    [
        (160, DropTarget(join=3)),  # the middle of P3's chip
        (115, DropTarget(before=3)),  # its left edge: after its step, the row being mirrored
        (205, DropTarget(before=2)),  # its right edge: before its step
        (105, DropTarget(before=3)),  # the gap between P4 and P3
        (-5, DropTarget(before=4)),  # past the left end: last
        (500, DropTarget(before=0)),  # past the right end: first
    ],
)
def test_a_chip_s_middle_joins_and_its_edges_and_the_gaps_insert(x, expected):
    assert drop_target(x, _ONE_EACH) == expected


@pytest.mark.parametrize(
    ("x", "expected"),
    [
        (215, DropTarget(join=2)),  # the gap between P3 and P2, inside the band
        (112, DropTarget(before=1)),  # P3's left edge, the band's own edge
        (425, DropTarget(before=0)),  # P1's right edge
        (325, DropTarget(join=1)),  # P2's right edge, against P1 in the same band
    ],
)
def test_inside_a_band_every_drop_joins(x, expected):
    assert drop_target(x, _BANDED) == expected


def test_no_chips_is_nowhere_to_drop():
    assert drop_target(10, []) is None


# -- a drop, as Qt delivers one ------------------------------------------------------------


def _mime(player: int) -> QMimeData:
    mime = QMimeData()
    mime.setData("application/x-bartleby-combat-order-chip", QByteArray(str(player).encode()))
    return mime


def _enter(widget, player: int, x: float, mime: QMimeData | None = None) -> bool:
    """A drag of *player*'s chip entering the chip row at *x*: Qt delivers a drop only after one."""
    # Held in a name: the event keeps only a pointer to it, and a temporary is collected.
    mime = mime or _mime(player)
    event = QDragEnterEvent(
        QPoint(int(x), widget._chip_row.height() // 2),
        Qt.DropAction.MoveAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(widget._chip_row, event)
    return event.isAccepted()


def _leave(widget) -> None:
    """End a drag that only entered. Qt keeps the row as the drag's target until a drop or a
    leave, and a later test's drag event would go to it after it is deleted."""
    QApplication.sendEvent(widget._chip_row, QDragLeaveEvent())


def _drop(qapp, widget, player: int, x: float) -> bool:
    """Drop *player*'s chip at *x* in the chip row, as constructed Qt events. Whether it was taken."""
    mime = _mime(player)
    if not _enter(widget, player, x, mime):
        return False
    point = QPointF(x, widget._chip_row.height() / 2)
    event = QDropEvent(point, Qt.DropAction.MoveAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(widget._chip_row, event)
    qapp.processEvents()  # the rebuilt chips' layout
    return event.isAccepted()


def _middle_of(widget, player: int) -> float:
    return widget.chip_for(player).geometry().center().x()


def _left_edge_of(widget, player: int) -> float:
    return widget.chip_for(player).geometry().left() + 2


def test_dropping_p2_onto_p3_joins_them_and_dragging_p2_out_splits_it(qapp):
    widget = _row(qapp, one_at_a_time([4, 3, 2, 1]))
    seen = []
    widget.changed.connect(lambda: seen.append(True))

    assert _drop(qapp, widget, 2, _middle_of(widget, 3))
    assert widget.get_value() == _steps([4], [3, 2], [1])
    assert _bands(widget) == [[2, 3]]

    # Out of the band, onto the gap between it and P1: a step of its own there again.
    gap = (widget.chip_for(1).geometry().left() + widget.chip_for(2).geometry().right()) / 2
    assert _drop(qapp, widget, 2, gap)
    assert widget.get_value() == one_at_a_time([4, 3, 2, 1])
    assert seen == [True, True]


def test_a_drop_the_rounds_would_undo_is_refused(qapp):
    """A late step dragged ahead of the team would only be sorted back, so it never lands."""
    widget = _row(qapp, _steps([4], [3], [2], ([1], 2)), stagger=True)

    assert not _drop(qapp, widget, 1, widget.width() - 2)
    assert widget.get_value() == _steps([4], [3], [2], ([1], 2))


def test_a_drop_that_leaves_nobody_to_start_is_refused(qapp):
    widget = _row(qapp, _steps([1], ([2], 2)), stagger=True, max_players=2)

    assert not _drop(qapp, widget, 1, _middle_of(widget, 2))
    assert widget.get_value() == _steps([1], ([2], 2))


def test_a_drop_onto_its_own_step_is_refused(qapp):
    widget = _row(qapp, _steps([1, 2], [3], [4]))

    assert not _drop(qapp, widget, 1, _middle_of(widget, 2))


def test_a_read_only_row_takes_no_drop(qapp):
    widget = _row(qapp, one_at_a_time([4, 3, 2, 1]))
    widget.set_editable(False)

    assert not _drop(qapp, widget, 2, _middle_of(widget, 3))


def test_a_drag_over_a_chip_s_middle_lights_its_whole_step(qapp):
    widget = _row(qapp, _steps([1, 2], [3], [4]))

    assert _enter(widget, 3, _middle_of(widget, 1))

    assert {chip.player for chip in widget.chips if chip._drop_highlight} == {1, 2}
    assert widget._chip_row.marker_x is None
    _leave(widget)
    assert not any(chip._drop_highlight for chip in widget.chips)


def _move(widget, player: int, x: float, mime: QMimeData) -> bool:
    """The drag of *player*'s chip moving on to *x*: whether a drop there would be taken."""
    event = QDragMoveEvent(
        QPoint(int(x), widget._chip_row.height() // 2),
        Qt.DropAction.MoveAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(widget._chip_row, event)
    return event.isAccepted()


def test_a_drag_that_begins_over_its_own_chip_is_taken_and_lands_where_it_is_dropped(qapp):
    """A real drag enters the row where it began, over the chip it lifts. Ignored there, Qt
    would send the row nothing more, and no drag could land anywhere."""
    widget = _row(qapp, _steps([1], [2], ([3], 2)), stagger=True, max_players=3)
    mime = _mime(1)

    assert _enter(widget, 1, _middle_of(widget, 1), mime)
    assert widget._chip_row.marker_x is None
    assert not any(chip._drop_highlight for chip in widget.chips)
    # Still over its own chip: a drop there would change nothing, so none is taken.
    assert not _move(widget, 1, _middle_of(widget, 1), mime)

    # P2's far edge, toward the late step: P1 walks in second.
    far_edge = _left_edge_of(widget, 2)
    assert _move(widget, 1, far_edge, mime)
    assert widget._chip_row.marker_x is not None
    event = QDropEvent(
        QPointF(far_edge, widget._chip_row.height() / 2),
        Qt.DropAction.MoveAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(widget._chip_row, event)
    qapp.processEvents()

    assert event.isAccepted()
    assert widget.get_value() == _steps([2], [1], ([3], 2))


def test_a_drag_of_something_else_is_not_taken(qapp):
    widget = _row(qapp, one_at_a_time([4, 3, 2, 1]))
    mime = QMimeData()
    mime.setText("not a chip")

    assert not _enter(widget, 1, _middle_of(widget, 2), mime)


def test_a_drag_over_a_gap_shows_the_marker(qapp):
    widget = _row(qapp, one_at_a_time([4, 3, 2, 1]))

    assert _enter(widget, 1, _left_edge_of(widget, 4))

    assert widget._chip_row.marker_x is not None
    assert not any(chip._drop_highlight for chip in widget.chips)
    _leave(widget)
    assert widget._chip_row.marker_x is None


# -- the round: a click on a chip, with stagger -------------------------------------------


def _action(menu, text):
    for action in menu.actions():
        if action.text().split("\t")[0] == text:
            return action
        if action.menu() is not None and (found := _action(action.menu(), text)) is not None:
            return found
    return None


def test_a_click_sets_its_step_s_round_shows_it_and_resorts_the_row(qapp):
    widget = _row(qapp, one_at_a_time([1, 2, 3, 4]), stagger=True)
    seen = []
    widget.changed.connect(lambda: seen.append(True))

    _action(widget.menu_for(2), "Round 2").trigger()

    assert widget.get_value() == _steps([1], [3], [4], ([2], 2))
    assert widget.chip_for(2).badge_round == 2
    assert widget.chip_for(2).toolTip().endswith("Joins during round 2's planning phase")
    # Re-sorted: the late step is now drawn leftmost, last to walk in.
    assert widget.chips[0].player == 2
    assert seen == [True]


def test_the_round_menu_checks_the_current_round_and_explains_each(qapp):
    widget = _row(qapp, _steps([1], ([2], 3)), stagger=True, max_players=2)
    menu = widget.menu_for(2)

    labels = [a.text() for a in menu.actions() if a.isCheckable()]
    assert labels == [WITH_THE_TEAM, "Round 1", "Round 2", "Round 3", "Round 4", "Round 5"]
    assert _action(menu, "Round 3").isChecked()
    assert _action(menu, "Round 1").toolTip() == "Joins during round 1's planning phase"


def test_the_round_entries_are_disabled_on_a_step_that_would_leave_no_starter(qapp):
    widget = _row(qapp, _steps([4], [3], [2], [1]), stagger=True)
    menu = widget.menu_for(1)

    assert not _action(menu, "Round 1").isEnabled()
    assert _action(menu, "Round 1").toolTip() == (
        "Nobody would start the fight with 1 player. Set Min players to 2 to allow this."
    )
    assert _action(menu, WITH_THE_TEAM).isEnabled()


def test_a_round_refused_only_for_a_team_below_max_players_names_min_players(qapp):
    # The Sub-Aquaticer boss duel: P1 already late, and Min players 2 leaves P2 the only
    # starter of a team of two, which P3 and P4 are never on.
    widget = _row(qapp, _steps([4], [3], [2], ([1], 1)), stagger=True, min_players=2)

    late_p2 = _action(widget.menu_for(2), "Round 1")
    assert not late_p2.isEnabled()
    assert late_p2.toolTip() == "Nobody would start the fight with 2 players. Set Min players to 3 to allow this."
    assert _action(widget.menu_for(3), "Round 1").isEnabled()
    assert _action(widget.menu_for(4), "Round 1").isEnabled()


def test_the_first_step_can_join_late_when_another_starts_the_fight(qapp):
    """The plan disabled the first step's rounds; re-sorted, P3 starts the fight."""
    widget = _row(qapp, one_at_a_time([4, 3, 2, 1]), stagger=True, min_players=4)

    assert _action(widget.menu_for(4), "Round 1").isEnabled()


def test_a_raised_min_players_frees_a_round(qapp):
    widget = _row(qapp, _steps([4], [3], [2], [1]), stagger=True)
    assert not widget.set_round(1, 1)

    widget.set_min_players(2)

    assert widget.set_round(1, 1)


def test_everyone_at_once_has_no_round_to_give(qapp):
    widget = _row(qapp, [], stagger=True)
    menu = widget.menu_for(1)

    assert not any(a.isEnabled() for a in menu.actions() if a.isCheckable() and not a.isChecked())
    assert _action(menu, WALK_IN_ALONE) is not None
    assert _action(menu, WALK_IN_WITH) is None


def test_a_late_step_wears_its_round_on_its_leftmost_chip_only(qapp):
    widget = _row(qapp, _steps([1, 2], ([3, 4], 2)), stagger=True)

    assert {chip.player: chip.badge_round for chip in widget.chips} == {4: 2, 3: 0, 2: 0, 1: 0}


# -- with stagger off, as BartleBuddy has it ------------------------------------------------


def test_with_stagger_off_there_is_no_hourglass_and_no_round_menu(qapp):
    widget = _row(qapp, _steps([1, 2], ([3, 4], 2)))

    assert all(chip.badge_round == 0 for chip in widget.chips)
    assert not widget.chip_for(3).toolTip().endswith("planning phase")
    menu = widget.menu_for(3)
    assert not any(a.isCheckable() for a in menu.actions())
    assert not widget.set_round(1, 1)


def test_with_stagger_off_joining_chips_still_works_and_rounds_are_kept(qapp):
    widget = _row(qapp, _steps([1], [2], ([3], 2)), max_players=3)

    assert _drop(qapp, widget, 2, _middle_of(widget, 1))
    assert widget.get_value() == _steps([1, 2], ([3], 2))


# -- the chip menu and the keyboard ---------------------------------------------------------


def test_walk_in_with_joins_and_walk_in_alone_splits(qapp):
    widget = _row(qapp, one_at_a_time([1, 2, 3]), max_players=3)

    _action(widget.menu_for(3), "Player 1").trigger()
    assert widget.get_value() == _steps([1, 3], [2])

    _action(widget.menu_for(3), WALK_IN_ALONE).trigger()
    assert widget.get_value() == one_at_a_time([1, 3, 2])


def test_a_join_that_would_leave_no_starter_is_grayed_out_with_the_reason(qapp):
    widget = _row(qapp, _steps([1], ([2], 2)), stagger=True, max_players=2)

    join = _action(widget.menu_for(1), "Player 2")

    assert not join.isEnabled()
    assert join.toolTip() == "Nobody would start the fight with 1 or 2 players"


def test_the_moves_show_their_keys_and_gray_out_at_the_ends(qapp):
    widget = _row(qapp, one_at_a_time([1, 2]), max_players=2)
    menu = widget.menu_for(2)

    left, right = _action(menu, MOVE_LEFT), _action(menu, MOVE_RIGHT)
    assert left.text().endswith("Alt+Left")
    assert not left.isEnabled()  # P2 is last already, drawn leftmost
    right.trigger()
    assert widget.get_value() == one_at_a_time([2, 1])


def _press(chip, key, mods=Qt.KeyboardModifier.NoModifier):
    QApplication.sendEvent(chip, QKeyEvent(QEvent.Type.KeyPress, key, mods))


def test_alt_left_moves_a_chip_one_gap_later_and_keeps_its_focus(qapp):
    widget = _row(qapp, one_at_a_time([1, 2, 3, 4]))
    widget.chip_for(1).setFocus()
    qapp.processEvents()

    _press(widget.chip_for(1), Qt.Key.Key_Left, Qt.KeyboardModifier.AltModifier)
    qapp.processEvents()

    assert widget.get_value() == one_at_a_time([2, 1, 3, 4])
    if QApplication.focusWidget() is not None:
        assert QApplication.focusWidget() is widget.chip_for(1)


def test_alt_right_moves_a_chip_earlier(qapp):
    widget = _row(qapp, one_at_a_time([1, 2, 3, 4]))

    _press(widget.chip_for(4), Qt.Key.Key_Right, Qt.KeyboardModifier.AltModifier)

    assert widget.get_value() == one_at_a_time([1, 2, 4, 3])


@pytest.mark.parametrize("key", [Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Menu])
def test_the_keyboard_opens_the_chip_s_menu(qapp, monkeypatch, key):
    widget = _row(qapp, one_at_a_time([1, 2]), max_players=2)
    opened = []
    monkeypatch.setattr(widget, "open_menu", lambda player, at: opened.append(player))

    _press(widget.chip_for(2), key)
    assert opened == []  # a turn later, outside the chip's own event
    qapp.processEvents()

    assert opened == [2]


def test_a_right_click_opens_the_chip_s_menu(qapp, monkeypatch):
    widget = _row(qapp, one_at_a_time([1, 2]), max_players=2)
    opened = []
    monkeypatch.setattr(widget, "open_menu", lambda player, at: opened.append(player))
    chip = widget.chip_for(1)

    QApplication.sendEvent(chip, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, chip.rect().center()))
    qapp.processEvents()

    assert opened == [1]


def test_a_click_opens_the_menu_and_a_press_without_release_does_not(qapp, monkeypatch):
    from PyQt6.QtTest import QTest  # noqa: PLC0415

    widget = _row(qapp, one_at_a_time([1, 2]), max_players=2)
    opened = []
    monkeypatch.setattr(widget, "open_menu", lambda player, at: opened.append(player))
    chip = widget.chip_for(2)

    QTest.mousePress(chip, Qt.MouseButton.LeftButton)
    qapp.processEvents()
    assert opened == []
    QTest.mouseRelease(chip, Qt.MouseButton.LeftButton)
    qapp.processEvents()

    assert opened == [2]


def test_a_read_only_row_has_no_menu_and_ignores_the_keys(qapp):
    widget = _row(qapp, one_at_a_time([1, 2]), max_players=2, stagger=True)
    widget.set_editable(False)

    assert widget.menu_for(1) is None
    _press(widget.chip_for(1), Qt.Key.Key_Left, Qt.KeyboardModifier.AltModifier)
    assert widget.get_value() == one_at_a_time([1, 2])


# -- screen readers ---------------------------------------------------------------------------


def test_each_chip_is_named_and_says_how_it_walks_in(qapp):
    widget = _row(qapp, _steps([4], [3, 2], ([1], 2)), stagger=True)

    assert widget._chip_row.accessibleName() == ROW_NAME
    assert widget.chip_for(4).accessibleName() == "Player 4"
    assert widget.chip_for(4).accessibleDescription() == "Walks in first"
    assert widget.chip_for(3).accessibleDescription() == (
        "Walks in after Player 4, with Player 2, in whatever order they arrive"
    )
    assert widget.chip_for(1).accessibleDescription().endswith("Joins during round 2's planning phase")


def test_an_entry_picked_from_a_clicked_chip_s_menu_rebuilds_the_row(qapp, monkeypatch):
    """The menu is the row's, and opens a turn after the click, so the rebuild that takes the
    clicked chip away happens with no handler of that chip's still running."""
    from PyQt6.QtTest import QTest  # noqa: PLC0415
    from PyQt6.QtWidgets import QMenu  # noqa: PLC0415

    widget = _row(qapp, one_at_a_time([1, 2]), max_players=2)
    clicked = widget.chip_for(1)

    def pick(menu, _at):
        _action(menu, MOVE_LEFT).trigger()

    monkeypatch.setattr(QMenu, "exec", pick)
    QTest.mouseClick(clicked, Qt.MouseButton.LeftButton)
    qapp.processEvents()

    assert widget.get_value() == one_at_a_time([2, 1])
    assert clicked not in widget.chips
