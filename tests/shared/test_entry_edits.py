"""The combat order row's edits to a duel's entry, without the row (BartleBot #337, Stage 5)."""

from bartleby.shared.entry_edits import (
    allowed,
    full_steps,
    in_round_order,
    join,
    move,
    nobody_starts_text,
    nudge,
    players_words,
    round_text,
    split,
    step_description,
    unstarted,
    with_round,
)
from bartleby.shared.strategy_models import DuelConfig, EntryStep, one_at_a_time


def _steps(*shape: tuple[list[int], int] | list[int]) -> list[EntryStep]:
    return [EntryStep(players=s[0], round=s[1]) if isinstance(s, tuple) else EntryStep(players=list(s)) for s in shape]


# -- what the row draws ------------------------------------------------------------------


def test_no_entry_is_one_step_of_everyone():
    assert full_steps([], 3) == _steps([1, 2, 3])


def test_a_partial_entry_is_padded_after_the_steps_with_the_team():
    assert full_steps(_steps([3], ([1], 2)), 4) == _steps([3], [2], [4], ([1], 2))


def test_full_steps_leaves_what_it_was_handed_alone():
    entry = _steps([1, 2])
    full_steps(entry, 4)
    assert entry == _steps([1, 2])


# -- join --------------------------------------------------------------------------------


def test_dropping_p2_onto_p3_joins_them_in_one_step():
    assert join(one_at_a_time([4, 3, 2, 1]), 2, 3) == _steps([4], [3, 2], [1])


def test_a_joined_player_takes_the_round_of_the_step_it_joins():
    assert join(_steps([1, 2], ([3], 2)), 1, 3) == _steps([2], ([3, 1], 2))


def test_joining_a_player_to_its_own_step_changes_nothing():
    assert join(_steps([1, 2], [3]), 1, 2) is None


# -- move and split ----------------------------------------------------------------------


def test_dragging_p2_out_of_its_step_splits_it_again():
    assert move(_steps([4], [3, 2], [1]), 2, 2) == one_at_a_time([4, 3, 2, 1])


def test_a_player_moves_before_the_step_named_counting_the_steps_as_they_are():
    assert move(one_at_a_time([4, 3, 2, 1]), 1, 0) == one_at_a_time([1, 4, 3, 2])
    assert move(one_at_a_time([4, 3, 2, 1]), 4, 4) == one_at_a_time([3, 2, 1, 4])


def test_a_move_into_the_gap_beside_its_own_step_changes_nothing():
    assert move(one_at_a_time([4, 3, 2, 1]), 3, 1) is None
    assert move(one_at_a_time([4, 3, 2, 1]), 3, 2) is None


def test_a_moved_player_keeps_its_round():
    assert move(_steps([1], ([2, 3], 2)), 3, 2) == _steps([1], ([2], 2), ([3], 2))


def test_walk_in_alone_puts_the_player_right_after_its_step():
    assert split(_steps([1, 2, 3], [4]), 2) == _steps([1, 3], [2], [4])


def test_a_player_already_alone_has_nothing_to_split():
    assert split(one_at_a_time([1, 2]), 1) is None


# -- rounds ------------------------------------------------------------------------------


def test_a_round_resorts_the_steps_by_round():
    assert with_round(one_at_a_time([4, 3, 2, 1]), 4, 1) == _steps([3], [2], [1], ([4], 1))


def test_a_round_back_to_the_team_resorts_too():
    assert with_round(_steps([1], ([2], 1), ([3], 2)), 3, 0) == _steps([1], [3], ([2], 1))


def test_the_same_round_again_changes_nothing():
    assert with_round(_steps([1], ([2], 1)), 2, 1) is None


def test_round_order():
    assert in_round_order(_steps([1], ([2], 1), ([3], 1)))
    assert not in_round_order(_steps(([2], 1), [1]))


# -- the starter rule: the model is asked, for every team size the duel takes ----------------


def test_a_first_step_can_join_late_when_another_starts_the_fight():
    """The plan's rule disabled the first step's rounds. Re-sorted, P3 starts the fight."""
    steps = with_round(one_at_a_time([4, 3, 2, 1]), 4, 1)
    assert unstarted(steps, 4, 4) == []


def test_a_step_before_which_only_bigger_players_walk_can_still_join_late():
    """The plan's rule disabled P3 here, since P2 walks in before it, and P2 is above Min 1.
    A team of 1 is started by P1, and 2 and 3 by P2."""
    steps = with_round(_steps([2], [3], [1]), 3, 1)
    assert unstarted(steps, 1, 3) == []


def test_a_round_that_leaves_a_team_size_unstarted_is_not_allowed():
    steps = with_round(_steps([4], [3], [2], [1]), 1, 2)
    assert unstarted(steps, 1, 4) == [1]
    assert not allowed(steps, 1, 4)
    assert allowed(steps, 2, 4)


def test_one_step_of_everyone_can_not_join_late():
    assert unstarted(with_round(_steps([1, 2, 3, 4]), 1, 1), 1, 4) == [1, 2, 3, 4]


def test_a_join_into_a_late_step_can_leave_nobody_to_start():
    joined = join(_steps([1], ([2], 2)), 1, 2)
    assert not allowed(joined, 1, 2)


def test_out_of_round_order_is_not_allowed():
    assert not allowed(_steps(([2], 1), [1]), 1, 2)


def test_the_model_answers_unstarted_sizes_for_its_own_range():
    config = DuelConfig(min_players=1, max_players=4, entry=_steps([4], [3], [2], ([1], 2)))
    assert config.unstarted() == [1]
    assert DuelConfig().unstarted() == []


# -- the keyboard's moves ------------------------------------------------------------------


def test_nudging_later_passes_the_next_step():
    assert nudge(one_at_a_time([4, 3, 2, 1]), 4, 1, 1, 4) == one_at_a_time([3, 4, 2, 1])


def test_nudging_earlier_passes_the_step_before():
    assert nudge(one_at_a_time([4, 3, 2, 1]), 1, -1, 1, 4) == one_at_a_time([4, 3, 1, 2])


def test_nudging_out_of_a_step_of_several_splits_it_first():
    assert nudge(_steps([1, 2], [3]), 2, 1, 1, 3) == _steps([1], [2], [3])
    assert nudge(_steps([1, 2], [3]), 2, -1, 1, 3) == _steps([2], [1], [3])


def test_nudging_steps_past_a_gap_the_rounds_refuse():
    # P1 can't walk in after a later round's step, and there is nowhere further.
    assert nudge(_steps([2], [1], ([3], 2)), 1, 1, 1, 3) is None
    assert nudge(_steps([2], [1], ([3], 2)), 2, 1, 1, 3) == _steps([1], [2], ([3], 2))


def test_nudging_off_either_end_does_nothing():
    assert nudge(one_at_a_time([1, 2]), 1, -1, 1, 2) is None
    assert nudge(one_at_a_time([1, 2]), 2, 1, 1, 2) is None


# -- in words ----------------------------------------------------------------------------


def test_players_in_words():
    assert players_words([1]) == "Player 1"
    assert players_words([1, 2]) == "Player 1 and Player 2"
    assert players_words([3, 1, 2]) == "Player 3, Player 1 and Player 2"


def test_a_round_in_words():
    assert round_text(2) == "Joins during round 2's planning phase"
    assert round_text(0) == "Walks in with the team"


def test_why_an_edit_is_refused_in_words():
    assert nobody_starts_text([1], 1) == "Nobody would start the fight with 1 player"
    assert nobody_starts_text([1, 2], 2) == "Nobody would start the fight with 1 or 2 players"


def test_a_refusal_names_the_min_players_that_would_allow_the_edit():
    assert nobody_starts_text([2], 4) == (
        "Nobody would start the fight with 2 players. Set Min players to 3 to allow this."
    )
    assert nobody_starts_text([1, 2], 3) == (
        "Nobody would start the fight with 1 or 2 players. Set Min players to 3 to allow this."
    )


def test_how_a_player_walks_in_in_words():
    steps = _steps([4], [3, 2], ([1], 2))
    assert step_description(steps, 4) == "Walks in first"
    assert step_description(steps, 2) == "Walks in after Player 4, with Player 3, in whatever order they arrive"
    assert step_description(steps, 1) == ("Walks in after Player 3 and Player 2. Joins during round 2's planning phase")
