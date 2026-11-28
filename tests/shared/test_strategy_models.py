"""Tests for bartleby.shared.strategy_models: player strategies, duel strategies and decks."""

import json
from pathlib import Path

import pytest

from bartleby.shared import strategy_models
from bartleby.shared.strategy_models import (
    DUEL_FORMAT,
    MAX_JOIN_ROUND,
    DeckData,
    DeckPreset,
    DuelCombatStrategy,
    DuelConfig,
    EntryStep,
    PlayerAssignment,
    PlayerCombatStrategy,
    one_at_a_time,
)

# ---------------------------------------------------------------------------
# PlayerCombatStrategy
# ---------------------------------------------------------------------------


def test_pcs_auto_uuid():
    pcs = PlayerCombatStrategy(name="Test", dsl="some dsl")
    assert len(pcs.id) == 36  # UUID4 format
    assert pcs.dsl == "some dsl"


def test_pcs_save_load_roundtrip(tmp_path: Path):
    pcs = PlayerCombatStrategy(name="Blade", dsl="trap @ self")
    path = tmp_path / f"{pcs.id}.json"
    pcs.save(path)
    assert path.exists()
    loaded = PlayerCombatStrategy.load(path)
    assert loaded.id == pcs.id
    assert loaded.name == pcs.name
    assert loaded.dsl == pcs.dsl


def test_pcs_save_atomic(tmp_path: Path):
    """save() creates parent directories and writes valid JSON."""
    pcs = PlayerCombatStrategy(name="X", dsl="y")
    path = tmp_path / "sub" / "dir" / f"{pcs.id}.json"
    pcs.save(path)
    with open(path) as f:
        data = json.load(f)
    assert data["name"] == "X"


# ---------------------------------------------------------------------------
# DeckData
# ---------------------------------------------------------------------------


def test_deck_data_is_empty():
    assert DeckData().is_empty()
    assert not DeckData(normal={"Fireball": 1}).is_empty()


def test_deck_data_total_cards():
    """Normal and item cards count; tc is legacy and never applied."""
    d = DeckData(normal={"Fireball": 4}, tc={"Feint": 2}, item={"Reshuffle": 1})
    assert d.total_cards() == 5


def test_deck_data_item_only_is_not_empty():
    assert not DeckData(item={"Reshuffle": 1}).is_empty()


def test_deck_data_treasure_only_is_empty():
    """A deck holding only unrestorable treasure cards counts as empty."""
    assert DeckData(tc={"Feint": 3}).is_empty()


# ---------------------------------------------------------------------------
# DuelCombatStrategy
# ---------------------------------------------------------------------------


def test_dcs_resolve_dsl_for_player():
    pcs_id_a = "aaa"
    pcs_id_b = "bbb"
    pcs_map = {"aaa": "dsl_a", "bbb": "dsl_b"}
    dcs = DuelCombatStrategy(
        name="Test",
        player_assignments=[
            PlayerAssignment(players=[1, 2], player_combat_strategy_id=pcs_id_a),
            PlayerAssignment(players=[3, 4], player_combat_strategy_id=pcs_id_b),
        ],
    )
    assert dcs.resolve_dsl_for_player(1, pcs_map) == "dsl_a"
    assert dcs.resolve_dsl_for_player(2, pcs_map) == "dsl_a"
    assert dcs.resolve_dsl_for_player(3, pcs_map) == "dsl_b"
    assert dcs.resolve_dsl_for_player(5, pcs_map) is None  # unassigned


def test_dcs_resolve_inline_dsl():
    """Inline assignments resolve from their own dsl, with no library lookup."""
    dcs = DuelCombatStrategy(
        name="Inline",
        player_assignments=[
            PlayerAssignment(players=[1, 2], dsl="inline_a"),
            PlayerAssignment(players=[3], dsl="inline_b"),
        ],
    )
    assert dcs.resolve_dsl_for_player(1, {}) == "inline_a"
    assert dcs.resolve_dsl_for_player(2, {}) == "inline_a"
    assert dcs.resolve_dsl_for_player(3, {}) == "inline_b"
    assert dcs.resolve_dsl_for_player(4, {}) is None  # unassigned


def test_dcs_resolve_empty_inline_dsl_is_none():
    """An empty inline DSL falls through to the caller's built-in default."""
    dcs = DuelCombatStrategy(name="Empty", player_assignments=[PlayerAssignment(players=[1], dsl="")])
    assert dcs.resolve_dsl_for_player(1, {}) is None


def test_dcs_resolve_link_wins_over_inline_dsl():
    """When a preset is linked, the stale inline dsl is ignored."""
    dcs = DuelCombatStrategy(
        name="Mixed",
        player_assignments=[
            PlayerAssignment(players=[1], dsl="stale", player_combat_strategy_id="pcs-1"),
            PlayerAssignment(players=[2], dsl="inline"),
        ],
    )
    assert dcs.resolve_dsl_for_player(1, {"pcs-1": "from_preset"}) == "from_preset"
    assert dcs.resolve_dsl_for_player(2, {"pcs-1": "from_preset"}) == "inline"


def test_assignment_is_linked():
    assert PlayerAssignment(players=[1], dsl="x").is_linked is False
    assert PlayerAssignment(players=[1], player_combat_strategy_id="pcs-1").is_linked is True


def test_dcs_linked_pcs_ids_skips_inline():
    dcs = DuelCombatStrategy(
        name="Mixed",
        player_assignments=[
            PlayerAssignment(players=[1], dsl="inline"),
            PlayerAssignment(players=[2], player_combat_strategy_id="pcs-1"),
            PlayerAssignment(players=[3], player_combat_strategy_id="pcs-2"),
        ],
    )
    assert dcs.linked_pcs_ids() == ["pcs-1", "pcs-2"]


def test_dcs_loads_legacy_assignment_without_dsl(tmp_path: Path):
    """Pre-migration files have no 'dsl' key and a required PCS id — still parse."""
    path = tmp_path / "legacy.json"
    path.write_text(
        json.dumps(
            {
                "id": "dcs-legacy",
                "name": "Legacy",
                "player_assignments": [{"players": [1], "player_combat_strategy_id": "pcs-1"}],
            }
        ),
        encoding="utf-8",
    )
    loaded = DuelCombatStrategy.load(path)
    assignment = loaded.player_assignments[0]
    assert assignment.is_linked is True
    assert assignment.dsl == ""
    assert loaded.resolve_dsl_for_player(1, {"pcs-1": "legacy_dsl"}) == "legacy_dsl"


def test_dcs_save_load_roundtrip(tmp_path: Path):
    dcs = DuelCombatStrategy(
        name="Boss Fight",
        min_players=2,
        max_players=4,
        entry=one_at_a_time([4, 3, 2, 1]),
        player_assignments=[
            PlayerAssignment(players=[1], player_combat_strategy_id="pcs-1"),
        ],
    )
    path = tmp_path / f"{dcs.id}.json"
    dcs.save(path)
    loaded = DuelCombatStrategy.load(path)
    assert loaded.id == dcs.id
    assert loaded.entry == one_at_a_time([4, 3, 2, 1])
    assert len(loaded.player_assignments) == 1
    assert loaded.player_assignments[0].players == [1]


def test_dcs_with_no_entry_round_trips_with_none(tmp_path: Path):
    """No entry (everyone at once) is left out of the file and survives a round-trip."""
    dcs = DuelCombatStrategy(name="X")
    path = tmp_path / f"{dcs.id}.json"
    dcs.save(path)
    assert "entry" not in json.loads(path.read_text(encoding="utf-8"))
    assert DuelCombatStrategy.load(path).entry == []


# ---------------------------------------------------------------------------
# DuelConfig entry (BartleBot #337)
# ---------------------------------------------------------------------------


def test_a_step_with_the_team_leaves_its_round_out_of_the_file():
    dcs = DuelCombatStrategy(name="X", entry=[EntryStep(players=[1, 2, 3]), EntryStep(players=[4], round=2)])

    assert dcs.file_dump()["entry"] == [{"players": [1, 2, 3]}, {"players": [4], "round": 2}]


def test_every_duel_is_written_in_the_duel_format():
    assert DuelCombatStrategy(name="X").file_dump()["format"] == DUEL_FORMAT == 2


def test_the_format_sits_where_it_always_has_after_the_name():
    keys = list(DuelCombatStrategy(name="X", history=["a"]).file_dump())

    assert keys[keys.index("name") + 1] == "format"


def test_a_duel_from_a_newer_format_keeps_its_format():
    assert DuelCombatStrategy(name="X", format=DUEL_FORMAT + 1).format == DUEL_FORMAT + 1


def test_a_duel_nested_in_another_file_carries_its_format_too():
    """exclude_defaults would drop a format of 2 if 2 were the default; a nested duel keeps it."""

    class Holder(PlayerAssignment):
        duels: list[DuelCombatStrategy] = []

    holder = Holder(players=[1], duels=[DuelCombatStrategy(name="X")])

    assert holder.model_dump(exclude_defaults=True)["duels"][0]["format"] == DUEL_FORMAT


@pytest.fixture
def fresh_legacy_warnings(monkeypatch):
    monkeypatch.setattr(strategy_models, "_LEGACY_WARNED", set())


def test_a_file_still_holding_combat_order_loads_with_no_entry_and_names_the_file(
    tmp_path: Path, caplog, fresh_legacy_warnings
):
    path = tmp_path / "old.json"
    path.write_text(json.dumps({"name": "Old", "id": "old-id", "combat_order": [4, 3, 2, 1]}), encoding="utf-8")

    with caplog.at_level("WARNING"):
        loaded = DuelCombatStrategy.load(path)

    assert loaded.entry == []
    assert "combat_order" not in loaded.file_dump()
    warning = next(r for r in caplog.records if "combat_order" in r.getMessage())
    assert warning.levelname == "WARNING"
    assert str(path) in warning.getMessage()
    assert "'Old' (old-id)" in warning.getMessage()


def test_the_combat_order_warning_is_logged_once_per_duel(caplog, fresh_legacy_warnings):
    data = {"name": "Old", "id": "old-id", "combat_order": [1, 2]}

    with caplog.at_level("WARNING"):
        DuelCombatStrategy.model_validate(data)
        DuelCombatStrategy.model_validate(data)

    assert sum("combat_order" in r.getMessage() for r in caplog.records) == 1


def test_a_player_named_twice_keeps_its_first_step(caplog):
    with caplog.at_level("WARNING"):
        config = DuelConfig(max_players=2, entry=[EntryStep(players=[2]), EntryStep(players=[1, 2])])

    assert config.entry == one_at_a_time([2, 1])
    assert "named twice" in caplog.text


def test_a_player_out_of_range_is_dropped(caplog):
    with caplog.at_level("WARNING"):
        config = DuelConfig(max_players=2, entry=one_at_a_time([3, 2, 0, 1]))

    assert config.entry == one_at_a_time([2, 1])
    assert "outside 1 to 2" in caplog.text


def test_a_round_out_of_range_joins_with_the_team(caplog):
    with caplog.at_level("WARNING"):
        config = DuelConfig(
            max_players=2,
            entry=[EntryStep(players=[1]), EntryStep(players=[2], round=MAX_JOIN_ROUND + 1)],
        )

    assert config.entry == one_at_a_time([1, 2])
    assert "outside 0 to 5" in caplog.text


def test_a_round_below_zero_joins_with_the_team():
    config = DuelConfig(max_players=2, entry=[EntryStep(players=[1]), EntryStep(players=[2], round=-1)])

    assert config.entry == one_at_a_time([1, 2])


def test_an_empty_step_is_dropped(caplog):
    with caplog.at_level("WARNING"):
        config = DuelConfig(max_players=2, entry=[EntryStep(players=[]), *one_at_a_time([2, 1])])

    assert config.entry == one_at_a_time([2, 1])
    assert "no player in it" in caplog.text


def test_the_steps_are_sorted_stably_by_round():
    config = DuelConfig(
        max_players=4,
        entry=[
            EntryStep(players=[4], round=2),
            EntryStep(players=[3]),
            EntryStep(players=[2], round=1),
            EntryStep(players=[1]),
        ],
    )

    assert [(s.players, s.round) for s in config.entry] == [([3], 0), ([1], 0), ([2], 1), ([4], 2)]


def test_a_player_no_step_names_joins_with_the_team_after_the_others():
    config = DuelConfig(max_players=4, entry=[EntryStep(players=[2]), EntryStep(players=[1], round=2)])

    assert [(s.players, s.round) for s in config.entry] == [([2], 0), ([3], 0), ([4], 0), ([1], 2)]


def test_one_step_of_everyone_is_stored_as_no_entry():
    assert DuelConfig(max_players=3, entry=[EntryStep(players=[3, 1, 2])]).entry == []


def test_one_late_step_of_everyone_is_kept():
    config = DuelConfig(max_players=2, entry=[EntryStep(players=[1, 2], round=1)])

    assert config.entry == [EntryStep(players=[1, 2], round=1)]


def test_a_valid_entry_is_left_alone():
    entry = [EntryStep(players=[1, 2, 3]), EntryStep(players=[4], round=2)]

    assert DuelConfig(entry=entry).entry == entry


def test_entry_steps_drop_players_not_connected():
    config = DuelConfig(min_players=2, entry=one_at_a_time([4, 3, 2, 1]))

    assert config.entry_steps(2) == one_at_a_time([2, 1])


def test_entry_steps_drop_a_step_left_empty():
    config = DuelConfig(entry=[EntryStep(players=[3, 4]), EntryStep(players=[1, 2], round=1)])

    assert config.entry_steps(2) == [EntryStep(players=[1, 2], round=1)]


def test_a_player_above_max_players_walks_in_with_the_team_after_the_steps_with_it():
    """A pick run anyway with more players than it was written for: nobody is left standing outside (#351)."""
    config = DuelConfig(max_players=2, entry=[EntryStep(players=[2]), EntryStep(players=[1], round=2)])

    assert config.entry_steps(4) == [
        EntryStep(players=[2]),
        EntryStep(players=[3]),
        EntryStep(players=[4]),
        EntryStep(players=[1], round=2),
    ]
    assert config.team_order(4) == [2, 3, 4, 1]
    assert config.entry_steps(2) == [EntryStep(players=[2]), EntryStep(players=[1], round=2)]


def test_with_no_entry_a_player_above_max_players_is_in_the_one_step():
    assert DuelConfig(max_players=2).entry_steps(3) == [EntryStep(players=[1, 2, 3])]


def test_no_entry_is_one_step_of_everyone_connected():
    assert DuelConfig().entry_steps(3) == [EntryStep(players=[1, 2, 3])]
    assert DuelConfig().entry_steps(0) == []


def test_the_team_order_is_the_steps_flattened_when_each_holds_one_player():
    config = DuelConfig(entry=one_at_a_time([4, 3, 2, 1]))

    assert config.team_order(4) == [4, 3, 2, 1]
    assert config.team_order(2) == [2, 1]


def test_there_is_no_team_order_with_a_step_of_several_players():
    config = DuelConfig(entry=[EntryStep(players=[1, 2, 3]), EntryStep(players=[4], round=2)])

    assert config.team_order(4) is None
    assert config.team_order(1) == [1]


def test_there_is_no_team_order_with_no_entry():
    assert DuelConfig().team_order(4) is None


def test_the_starters_are_the_first_step_with_the_team():
    config = DuelConfig(entry=[EntryStep(players=[1, 2, 3]), EntryStep(players=[4], round=2)])

    assert config.starters(4) == [1, 2, 3]
    assert DuelConfig().starters(2) == [1, 2]


def test_a_first_step_that_waits_for_a_round_starts_nobody():
    config = DuelConfig(entry=[EntryStep(players=[3, 4]), EntryStep(players=[1, 2], round=1)])

    assert config.starters(4) == [3, 4]
    # With two connected, their first step is the one that waits for round 1.
    assert config.starters(2) == []


def test_a_duel_accepts_no_team_whose_first_step_waits_for_a_round():
    config = DuelConfig(min_players=1, entry=[EntryStep(players=[3, 4]), EntryStep(players=[1, 2], round=1)])

    assert config.accepts(4)
    assert not config.accepts(2)
    assert not config.accepts(5)


# ---------------------------------------------------------------------------
# DuelConfig player range
# ---------------------------------------------------------------------------


def test_duel_config_repairs_an_inverted_player_range():
    """A hand-edited strategy file is the door the editor's spin-box coupling misses.

    An inverted range is unsatisfiable rather than merely odd: combat_warnings wants
    min_players clients connected, while only max_players of them can be assigned a
    strategy at all.
    """
    config = DuelConfig(min_players=4, max_players=1)
    assert (config.min_players, config.max_players) == (4, 4)


def test_duel_config_leaves_a_valid_range_alone():
    config = DuelConfig(min_players=2, max_players=3)
    assert (config.min_players, config.max_players) == (2, 3)


def test_duel_config_defaults_span_every_player():
    config = DuelConfig()
    assert (config.min_players, config.max_players) == (1, 4)


def test_an_inverted_range_is_repaired_on_load_not_rejected():
    """Repair, not ValidationError — a strategy file must still open."""
    dcs = DuelCombatStrategy.model_validate(
        {"name": "Legacy", "min_players": 3, "max_players": 1},
    )
    assert (dcs.min_players, dcs.max_players) == (3, 3)


# ---------------------------------------------------------------------------
# Authored metadata: description, school, note (phase 1)
# ---------------------------------------------------------------------------


def test_new_fields_round_trip_under_exclude_defaults(tmp_path: Path):
    pcs = PlayerCombatStrategy(name="Blade", dsl="trap @ self", schools=["Storm"], description="Storm blade support")
    path = tmp_path / f"{pcs.id}.json"
    pcs.save(path)
    data = json.loads(path.read_text())
    assert data == {
        "id": pcs.id,
        "name": "Blade",
        "dsl": "trap @ self",
        "schools": ["Storm"],
        "description": "Storm blade support",
    }
    loaded = PlayerCombatStrategy.load(path)
    assert loaded.schools == ["Storm"]
    assert loaded.description == "Storm blade support"


def test_default_valued_new_fields_are_not_written(tmp_path: Path):
    """A strategy that never sets the new fields writes no trace of them."""
    pcs = PlayerCombatStrategy(name="Plain", dsl="x")
    path = tmp_path / f"{pcs.id}.json"
    pcs.save(path)
    data = json.loads(path.read_text())
    assert "school" not in data
    assert "schools" not in data
    assert "tags" not in data
    assert "description" not in data


def test_id_survives_exclude_defaults(tmp_path: Path):
    """A uuid4 default_factory value never equals a freshly generated default, so id is always written."""
    dcs = DuelCombatStrategy(name="X")
    path = tmp_path / f"{dcs.id}.json"
    dcs.save(path)
    loaded = DuelCombatStrategy.load(path)
    assert loaded.id == dcs.id


def test_description_only_config_is_still_empty():
    """A description alone is not a real config — is_empty() must not change."""
    config = DuelConfig(description="Boss enters at 50% health")
    assert config.is_empty()


def test_player_assignment_school_and_note_round_trip(tmp_path: Path):
    dcs = DuelCombatStrategy(
        name="Boss",
        player_assignments=[
            PlayerAssignment(players=[1], dsl="blade @ self", schools=["Storm"], note="Sets up the kill"),
        ],
    )
    path = tmp_path / f"{dcs.id}.json"
    dcs.save(path)
    loaded = DuelCombatStrategy.load(path)
    assignment = loaded.player_assignments[0]
    assert assignment.schools == ["Storm"]
    assert assignment.note == "Sets up the kill"


# ---------------------------------------------------------------------------
# DuelConfig.school_requirements
# ---------------------------------------------------------------------------


def test_school_requirements_counts_players_per_assignment():
    config = DuelConfig(
        player_assignments=[
            PlayerAssignment(players=[1, 2], dsl="x", schools=["Storm"]),
            PlayerAssignment(players=[3], dsl="y", schools=["Life"]),
        ],
    )
    assert config.school_requirements({}) == {"Storm": 2, "Life": 1}


def test_school_requirements_ignores_assignments_with_no_school():
    config = DuelConfig(player_assignments=[PlayerAssignment(players=[1], dsl="x")])
    assert config.school_requirements({}) == {}


def test_school_requirements_resolves_through_a_linked_preset():
    """An unset assignment school falls back to the linked preset's own school."""
    pcs = PlayerCombatStrategy(name="Storm Blade", dsl="x", schools=["Storm"])
    config = DuelConfig(
        player_assignments=[PlayerAssignment(players=[1, 2], player_combat_strategy_id=pcs.id)],
    )
    assert config.school_requirements({pcs.id: pcs}) == {"Storm": 2}


def test_school_requirements_assignment_school_wins_over_linked_preset():
    pcs = PlayerCombatStrategy(name="Storm Blade", dsl="x", schools=["Storm"])
    config = DuelConfig(
        player_assignments=[
            PlayerAssignment(players=[1], player_combat_strategy_id=pcs.id, schools=["Life"]),
        ],
    )
    assert config.school_requirements({pcs.id: pcs}) == {"Life": 1}


def test_school_requirements_missing_preset_reference_is_ignored():
    config = DuelConfig(
        player_assignments=[PlayerAssignment(players=[1], player_combat_strategy_id="missing-id")],
    )
    assert config.school_requirements({}) == {}


# ---------------------------------------------------------------------------
# #125: a school is a set, and entries carry stored tags
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "schools"),
    [({"school": "Fire"}, ["Fire"]), ({"school": None}, []), ({"school": ""}, []), ({}, [])],
)
def test_a_file_with_a_single_school_still_loads(raw, schools):
    assert PlayerCombatStrategy.model_validate({"name": "Old", **raw}).schools == schools
    assert PlayerAssignment.model_validate({"players": [1], **raw}).schools == schools


def test_a_file_carrying_both_keeps_schools_and_drops_school():
    pcs = PlayerCombatStrategy.model_validate({"name": "Both", "school": "Fire", "schools": ["Ice"]})
    assert pcs.schools == ["Ice"]
    assert "school" not in pcs.model_dump()


def test_an_old_file_is_rewritten_with_schools_on_save(tmp_path: Path):
    path = tmp_path / "old.json"
    path.write_text(json.dumps({"id": "x", "name": "Old", "school": "Storm"}), encoding="utf-8")
    PlayerCombatStrategy.load(path).save(path)
    data = json.loads(path.read_text())
    assert data["schools"] == ["Storm"]
    assert "school" not in data


def test_schools_drop_repeats_and_blanks_but_keep_the_authors_order():
    assert PlayerCombatStrategy(name="x", schools=["Storm", "", "Fire", "Storm"]).schools == ["Storm", "Fire"]


def test_tags_are_normalized_on_load():
    pcs = PlayerCombatStrategy.model_validate({"name": "x", "tags": ["Healer", "Custom", "Hitter", "Healer"]})
    assert pcs.tags == ["Hitter", "Healer"]
    assert PlayerCombatStrategy.model_validate({"name": "x", "tags": ["Solo", "Hitter"]}).tags == ["Hitter", "Solo"]


def test_a_deck_preset_carries_tags_and_schools(tmp_path: Path):
    """Schools joined tags in #174; before it a deck carried none."""
    preset = DeckPreset(name="Deck", tags=["Support"], schools=["Storm"])
    path = tmp_path / "deck.json"
    preset.save(path)
    assert json.loads(path.read_text())["tags"] == ["Support"]
    assert json.loads(path.read_text())["schools"] == ["Storm"]
    loaded = DeckPreset.load(path)
    assert (loaded.tags, loaded.schools) == (["Support"], ["Storm"])


def test_slot_schools_has_one_set_per_slot_and_uncovered_slots_accept_any():
    config = DuelConfig(
        max_players=3,
        player_assignments=[PlayerAssignment(players=[1, 3], dsl="x", schools=["Storm", "Fire"])],
    )
    assert config.slot_schools({}) == [frozenset({"Storm", "Fire"}), frozenset(), frozenset({"Storm", "Fire"})]


def test_slot_schools_resolves_a_linked_preset_and_ignores_slots_past_max():
    pcs = PlayerCombatStrategy(name="Heals", dsl="x", schools=["Life"])
    config = DuelConfig(
        max_players=2,
        player_assignments=[PlayerAssignment(players=[2, 4], player_combat_strategy_id=pcs.id)],
    )
    assert config.slot_schools({pcs.id: pcs}) == [frozenset(), frozenset({"Life"})]


def test_school_requirements_keys_a_set_by_its_schools():
    config = DuelConfig(player_assignments=[PlayerAssignment(players=[1, 2], dsl="x", schools=["Storm", "Fire"])])
    assert config.school_requirements({}) == {"Storm/Fire": 2}


def test_an_empty_assignment_set_falls_through_to_the_linked_preset():
    pcs = PlayerCombatStrategy(name="Heals", dsl="x", schools=["Life", "Myth"])
    assignment = PlayerAssignment(players=[1], player_combat_strategy_id=pcs.id)
    assert DuelConfig.assignment_schools(assignment, {pcs.id: pcs}) == ["Life", "Myth"]
