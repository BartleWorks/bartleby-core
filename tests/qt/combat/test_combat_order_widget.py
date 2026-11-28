"""The combat order's header gems follow art extracted while it is on screen (#239)."""

from __future__ import annotations

from bartleby.qt.art_signal import announce_art_changed
from bartleby.qt.combat.combat_order_widget import CombatOrderWidget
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


# -- its value is the entry's steps (BartleBot #337) -------------------------------------


def test_simultaneous_is_no_steps(qapp):
    widget = CombatOrderWidget()
    widget.set_value([])

    assert widget._checkbox.isChecked()
    assert widget.get_value() == []


def test_an_order_is_one_player_per_step(qapp):
    widget = CombatOrderWidget()
    widget.set_value(one_at_a_time([4, 3, 2, 1]))

    assert not widget._checkbox.isChecked()
    assert widget.get_value() == one_at_a_time([4, 3, 2, 1])


def test_a_partial_order_is_padded_in_ascending_order(qapp):
    widget = CombatOrderWidget()
    widget.set_value(one_at_a_time([3]))

    assert widget.get_value() == one_at_a_time([3, 1, 2, 4])


def test_steps_it_cannot_draw_come_back_unchanged(qapp):
    steps = [EntryStep(players=[1, 2, 3]), EntryStep(players=[4], round=2)]
    widget = CombatOrderWidget()
    widget.set_value(steps)

    assert widget.get_value() == steps
    assert [chip._player_num for chip in widget._chips] == [4, 3, 2, 1]


def test_a_reorder_makes_them_an_order(qapp):
    widget = CombatOrderWidget()
    widget.set_value([EntryStep(players=[1, 2, 3]), EntryStep(players=[4], round=2)])

    widget._swap_players(1, 4)

    assert widget.get_value() == one_at_a_time([4, 2, 3, 1])


def test_fewer_players_drops_them_from_held_steps(qapp):
    widget = CombatOrderWidget()
    widget.set_value([EntryStep(players=[3, 4]), EntryStep(players=[1, 2], round=1)])

    widget.set_max_players(2)

    assert widget.get_value() == [EntryStep(players=[1, 2], round=1)]
