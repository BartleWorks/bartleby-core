"""Tests for bartleby.runtime.combat.strategy_summary.

Pure functions over strategy models — no QApplication.  Covers each summarize_*
over an empty config, a full one, a linked one, a missing-reference one,
and a broken-DSL one, plus the school counting that spans a multi-player
assignment and a linked preset.
"""

from __future__ import annotations

from bartleby.runtime.combat.strategy_summary import (
    Health,
    HealthStatus,
    UsageCount,
    find_references,
    format_entry,
    format_order,
    format_players,
    slot_order_warning,
    summarize_deck,
    summarize_duel,
    summarize_player,
)
from bartleby.shared.strategy_models import (
    DeckData,
    DeckPreset,
    DuelCombatStrategy,
    DuelConfig,
    EntryStep,
    PlayerAssignment,
    PlayerCombatStrategy,
    one_at_a_time,
)
from tests.runtime.combat.owners import FakeOwner

NOUNS = FakeOwner.nouns

_VALID_DSL = "any<blade>[sharp]@ally(2)"
_BROKEN_DSL = "@@@ not a dsl"


# ---------------------------------------------------------------------------
# format_players
# ---------------------------------------------------------------------------


def test_format_players_single():
    assert format_players([2]) == "P2"


def test_format_players_contiguous_range():
    assert format_players([1, 2, 3]) == "P1–P3"


def test_format_players_non_contiguous():
    assert format_players([1, 3]) == "P1, P3"


def test_format_players_empty():
    assert format_players([]) == "no players"


# ---------------------------------------------------------------------------
# summarize_duel
# ---------------------------------------------------------------------------


def test_summarize_empty_duel_config_is_empty_health():
    summary = summarize_duel(DuelConfig(), [])

    assert summary.health.status is HealthStatus.EMPTY
    assert summary.lines == []
    assert summary.facets == ["Any players", "Simultaneous"]


def test_summarize_duel_with_inline_assignments():
    config = DuelConfig(
        min_players=2,
        max_players=2,
        entry=one_at_a_time([1, 2]),
        description="Boss fight — P1 tanks, P2 heals",
        player_assignments=[
            PlayerAssignment(players=[1], dsl=_VALID_DSL, schools=["Storm"]),
            PlayerAssignment(players=[2], dsl="", schools=["Life"]),
        ],
    )

    summary = summarize_duel(config, [])

    assert summary.description == "Boss fight — P1 tanks, P2 heals"
    assert summary.facets == ["2 players", "P2 ← P1"]
    assert summary.schools == {"Storm": 1, "Life": 1}
    assert summary.health.status is HealthStatus.OK
    assert [line.players for line in summary.lines] == ["P1", "P2"]
    assert summary.lines[0].label == _VALID_DSL
    assert summary.lines[1].label == "(default)"


def test_summarize_duel_school_requirement_covers_a_multi_player_assignment():
    config = DuelConfig(player_assignments=[PlayerAssignment(players=[1, 2], dsl=_VALID_DSL, schools=["Storm"])])

    assert summarize_duel(config, []).schools == {"Storm": 2}


def test_summarize_duel_resolves_school_through_a_linked_preset():
    pcs = PlayerCombatStrategy(name="Storm DPS", dsl=_VALID_DSL, schools=["Storm"])
    config = DuelConfig(player_assignments=[PlayerAssignment(players=[1], player_combat_strategy_id=pcs.id)])

    summary = summarize_duel(config, [pcs])

    assert summary.schools == {"Storm": 1}
    assert summary.lines[0].label == "Storm DPS"
    assert summary.lines[0].is_linked is True


def test_summarize_duel_linked_assignment_with_missing_preset():
    config = DuelConfig(player_assignments=[PlayerAssignment(players=[1], player_combat_strategy_id="missing-id")])

    summary = summarize_duel(config, [])

    assert summary.lines[0].label == "(unknown)"
    # A missing preset resolves no DSL, which validate_dsl treats as empty/valid.
    assert summary.health.status is HealthStatus.OK


def test_summarize_duel_flags_a_broken_dsl():
    config = DuelConfig(player_assignments=[PlayerAssignment(players=[1], dsl=_BROKEN_DSL)])

    summary = summarize_duel(config, [])

    assert summary.health.status is HealthStatus.INVALID_DSL
    assert summary.health.reason


def test_summarize_duel_skips_an_assignment_with_no_players():
    config = DuelConfig(player_assignments=[PlayerAssignment(players=[], dsl=_VALID_DSL)])

    assert summarize_duel(config, []).lines == []


def test_summarize_duel_takes_an_explicit_name():
    assert summarize_duel(DuelConfig(), [], name="Frenzy AoE").name == "Frenzy AoE"


# ---------------------------------------------------------------------------
# summarize_player
# ---------------------------------------------------------------------------


def test_summarize_empty_player_strategy():
    summary = summarize_player(PlayerCombatStrategy(name="Blank"))

    assert summary.health.status is HealthStatus.EMPTY
    assert summary.lines[0].label == "(empty DSL)"
    assert summary.facets == []


def test_summarize_player_strategy_with_school_and_dsl():
    pcs = PlayerCombatStrategy(name="Storm DPS", dsl=_VALID_DSL, schools=["Storm"], description="Blade + hit")

    summary = summarize_player(pcs)

    assert summary.facets == ["Storm"]
    assert summary.description == "Blade + hit"
    assert summary.lines[0].label == _VALID_DSL
    assert summary.health.status is HealthStatus.OK


def test_summarize_player_strategy_flags_broken_dsl():
    summary = summarize_player(PlayerCombatStrategy(name="Broken", dsl=_BROKEN_DSL))

    assert summary.health.status is HealthStatus.INVALID_DSL


# ---------------------------------------------------------------------------
# summarize_deck
# ---------------------------------------------------------------------------


def test_summarize_empty_deck_preset():
    summary = summarize_deck(DeckPreset(name="Blank"))

    assert summary.facets == ["empty"]
    assert summary.health.status is HealthStatus.EMPTY


def test_summarize_deck_preset_with_cards():
    preset = DeckPreset(name="Fire Deck", deck=DeckData(normal={"Fire Cat": 4, "Sunbird": 1}))

    summary = summarize_deck(preset)

    assert summary.facets == ["5 cards"]
    assert summary.health.status is HealthStatus.OK


# ---------------------------------------------------------------------------
def test_summarize_duel_warns_when_a_slot_is_left_to_chance():
    """No combat order, so ``ally(2)`` is whoever sat down third (#212)."""
    config = DuelConfig(player_assignments=[PlayerAssignment(players=[1, 2], dsl=_VALID_DSL)])

    health = summarize_duel(config, []).health

    assert health.status is HealthStatus.SLOT_ORDER
    assert health.is_ok and health.is_warning
    assert health.reason.startswith("P1–P2 target ally(2), a slot on the team")
    assert "Set a combat order" in health.reason


def test_a_broken_dsl_outranks_the_slot_warning():
    config = DuelConfig(
        player_assignments=[
            PlayerAssignment(players=[1], dsl=_VALID_DSL),
            PlayerAssignment(players=[2], dsl=_BROKEN_DSL),
        ]
    )

    assert summarize_duel(config, []).health.status is HealthStatus.INVALID_DSL


def test_the_slot_warning_names_each_assignment_and_reads_a_linked_strategy():
    pcs = PlayerCombatStrategy(name="Support", dsl="any<ward> @ ally(0) | any<blade> @ ally(last)")
    config = DuelConfig(
        player_assignments=[
            PlayerAssignment(players=[1], dsl=_VALID_DSL),
            PlayerAssignment(players=[2, 3], player_combat_strategy_id=pcs.id),
        ]
    )

    warning = slot_order_warning(config, {pcs.id: pcs.dsl})

    assert warning.startswith("P1 targets ally(2); P2–P3 target ally(0) and ally(last), a slot")


def test_a_duel_with_an_order_has_no_slot_warning():
    config = DuelConfig(
        entry=one_at_a_time([2, 1]), player_assignments=[PlayerAssignment(players=[1, 2], dsl=_VALID_DSL)]
    )

    assert slot_order_warning(config, {}) is None
    assert summarize_duel(config, []).health.status is HealthStatus.OK


# Health
# ---------------------------------------------------------------------------


def test_health_is_ok_true_only_when_not_invalid():
    assert Health(HealthStatus.OK).is_ok
    assert Health(HealthStatus.EMPTY).is_ok
    assert not Health(HealthStatus.INVALID_DSL, "boom").is_ok
    assert Health(HealthStatus.SLOT_ORDER, "why").is_ok


def test_health_is_warning_only_for_a_slot_left_to_chance():
    assert Health(HealthStatus.SLOT_ORDER, "why").is_warning
    assert not Health(HealthStatus.OK).is_warning
    assert not Health(HealthStatus.INVALID_DSL, "boom").is_warning


# ---------------------------------------------------------------------------
# find_references — what breaks if this is removed
# ---------------------------------------------------------------------------


def test_find_references_counts_an_owner_naming_a_duel():
    dcs = DuelCombatStrategy(name="Boss")
    owner = FakeOwner(name="Farm", names={dcs.id})
    assert find_references(dcs.id, [owner], []) == UsageCount(owners=1, owner_names=("'Farm'",), nouns=NOUNS)


def test_find_references_counts_a_player_strategy_in_a_duel():
    pcs = PlayerCombatStrategy(name="Blade")
    dcs = DuelCombatStrategy(
        name="Boss",
        player_assignments=[PlayerAssignment(players=[1], player_combat_strategy_id=pcs.id)],
    )
    assert find_references(pcs.id, [], [dcs]) == UsageCount(duels=1, names=("'Boss — P1'",))


def test_find_references_of_something_unused():
    assert find_references("orphan-id", [], []) == UsageCount()


def test_usage_phrase_reads_as_a_sentence():
    assert UsageCount().phrase() == "Not used yet"
    assert UsageCount(owners=1, nouns=NOUNS).phrase() == "Used by 1 Bot Combat Strategy"
    assert UsageCount(duels=2).phrase() == "Used by 2 duel strategies"
    assert UsageCount(owners=3, duels=1, nouns=NOUNS).phrase() == (
        "Used by 3 Bot Combat Strategies and 1 duel strategy"
    )


def test_an_assignment_line_carries_its_slots_as_numbers():
    """A range like P1–P3 cannot wear three accounts' colors, so the members travel too."""
    config = DuelConfig(player_assignments=[PlayerAssignment(players=[3, 1, 2], dsl="x")])

    line = summarize_duel(config, []).lines[0]

    assert line.players == "P1–P3"
    assert line.slots == (1, 2, 3)


def test_a_duel_summary_carries_its_order():
    config = DuelConfig(min_players=2, max_players=2, entry=one_at_a_time([2, 1]))

    summary = summarize_duel(config, [])

    assert summary.team_order == (2, 1)
    # Stored first-to-last; the facet reads right to left, as the duel is laid out.
    assert summary.facets[-1] == "P1 ← P2"


def test_a_simultaneous_duel_has_no_order():
    assert summarize_duel(DuelConfig(), []).team_order == ()


def test_a_step_of_several_players_has_no_order():
    config = DuelConfig(entry=[EntryStep(players=[1, 2, 3]), EntryStep(players=[4])])

    assert summarize_duel(config, []).team_order == ()


def test_an_order_reads_right_to_left():
    assert format_entry(one_at_a_time([4, 3, 2])) == "P2 ← P3 ← P4"
    assert format_order([4, 3, 2]) == "P2 ← P3 ← P4"


def test_no_entry_is_simultaneous():
    assert format_entry([]) == "Simultaneous"


def test_steps_of_several_players_or_a_round_are_said_step_by_step():
    entry = [EntryStep(players=[1, 2, 3]), EntryStep(players=[4], round=2)]

    assert format_entry(entry) == "P1–P3 together, then P4 in round 2"


def test_a_slot_warning_names_a_step_of_several_players():
    config = DuelConfig(
        entry=[EntryStep(players=[1, 2, 3]), EntryStep(players=[4])],
        player_assignments=[PlayerAssignment(players=[2], dsl="any<blade> @ ally(last)")],
    )

    warning = slot_order_warning(config, {})

    assert warning.startswith("P2 targets ally(last)")
    assert "walk in together" in warning


def test_find_references_counts_a_link_from_an_owners_own_duel():
    """BartleBot #118: a library player strategy used only by one owner's own duel is not unused."""
    pcs = PlayerCombatStrategy(name="Blade")
    own = DuelCombatStrategy(
        name="Own", player_assignments=[PlayerAssignment(players=[2, 3], player_combat_strategy_id=pcs.id)]
    )
    owner = FakeOwner(name="Solo", duels=[own])

    usage = find_references(pcs.id, [owner], [])

    assert usage.total == 1
    assert usage.phrase() == "Used by 'Own — P2–P3'"


def test_the_usage_phrase_names_the_duels():
    usage = UsageCount(duels=2, names=("'Boss — P2'", "'Trash — P1'"))
    assert usage.phrase() == "Used by 'Boss — P2' and 'Trash — P1'"


def test_the_usage_phrase_names_the_owner_level_once_before_its_names():
    """The writing rule (BartleBot #204): the full name once, then the names, never once per name."""
    one = UsageCount(owners=1, duels=1, owner_names=("'Solo'",), names=("'Boss — P2'",), nouns=NOUNS)
    assert one.phrase() == "Used by the Bot Combat Strategy 'Solo' and 'Boss — P2'"
    two = UsageCount(owners=2, duels=1, owner_names=("'Solo'", "'Team'"), names=("'Boss — P2'",), nouns=NOUNS)
    assert two.phrase() == "Used by the Bot Combat Strategies 'Solo' and 'Team', and 'Boss — P2'"
    only = UsageCount(owners=1, owner_names=("'Solo'",), nouns=NOUNS)
    assert only.phrase() == "Used by the Bot Combat Strategy 'Solo'"


def test_the_usage_phrase_counts_past_three_names():
    usage = UsageCount(duels=5, names=tuple(f"'D{i}'" for i in range(5)))
    assert usage.phrase() == "Used by 'D0', 'D1', 'D2' and 2 more"
