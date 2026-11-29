"""Tests for dsl.validate_dsl, the shared Lark parser cache, and parsing a fight's strategies ahead of it.

validate_dsl exists so a malformed combat DSL is reported in the pre-run warning
dialog rather than raising mid-fight inside SprintyCombat.
"""

from __future__ import annotations

import threading
from unittest.mock import patch

import pytest

from bartleby.runtime.combat import dsl as combat_dsl
from bartleby.runtime.combat.dsl import (
    _combat_provider,
    _lark_parser,
    check_dsl_uncached,
    dsl_check,
    dsl_error,
    dsl_warning_text,
    dsl_warnings,
    validate_dsl,
)
from bartleby.shared.combat_defaults import LAST_RESORT_DSL

# Real DSLs taken from strategies/player/*.json.
_VALID_DSLS = [
    LAST_RESORT_DSL,
    "any<blade>[sharp]@ally(2)",
    "feint mass | any<blade>[sharp]@ally(2)",
    "any<aura & out_damage> | any<aoe>[epic]",
    # `!` inside any<…>: a negated type, a loosely excluded name, an exactly excluded one.
    "any<trap & !aoe>",
    "any<trap & !feint>",
    'any<trap & !"Feint">',
]


@pytest.mark.parametrize("dsl", _VALID_DSLS)
def test_valid_dsl_returns_none(dsl):
    assert validate_dsl(dsl) is None


def test_builtin_default_is_valid():
    """The fallback every unassigned player runs must always parse."""
    assert validate_dsl(LAST_RESORT_DSL) is None


@pytest.mark.parametrize("dsl", ["", "   ", "\n\n", "\t \n "])
def test_empty_dsl_is_treated_as_valid(dsl):
    """An empty DSL resolves to the built-in default and is never executed, so
    flagging it would fire on every newly created preset."""
    assert validate_dsl(dsl) is None


def test_malformed_dsl_returns_a_message():
    result = validate_dsl("@@@ not a dsl")

    assert result is not None
    assert isinstance(result, str)
    assert result


def test_error_message_is_a_single_line():
    """The message goes into a bulleted warning dialog, so it must not be a
    multi-line lark parse dump."""
    result = validate_dsl("@@@ not a dsl")

    assert "\n" not in result


def test_error_message_is_not_the_whole_traceback():
    result = validate_dsl("any<blade")

    assert result is not None
    assert "Traceback" not in result


def test_validation_does_not_mutate_the_input():
    dsl = "any<blade>[sharp]@ally(2)"
    validate_dsl(dsl)

    assert dsl == "any<blade>[sharp]@ally(2)"


# ---------------------------------------------------------------------------
# Parser caching
# ---------------------------------------------------------------------------


def test_lark_grammar_is_compiled_only_once():
    """Compiling the grammar costs ~77 ms and every strategy card checks its DSL, so it
    must be compiled once and shared."""
    import lark

    real_lark = lark.Lark
    build_count = 0

    def counting_lark(*args, **kwargs):
        nonlocal build_count
        build_count += 1
        return real_lark(*args, **kwargs)

    _lark_parser.cache_clear()
    dsl_check.cache_clear()  # else validate_dsl's cache answers 4 of the 5
    try:
        with patch("lark.Lark", side_effect=counting_lark):
            for _ in range(5):
                assert validate_dsl("any<blade>[sharp]@ally(2)") is None

        assert build_count == 1
    finally:
        _lark_parser.cache_clear()
        dsl_check.cache_clear()


def test_parser_returns_the_same_object_every_time():
    _lark_parser.cache_clear()
    first = _lark_parser()
    second = _lark_parser()

    assert first is second


def test_repeated_validation_of_one_dsl_parses_it_once():
    """A parse plus a transform is ~60-90 ms, and the strategy dialog validates
    every entry's DSL each time it redraws a card. Without this cache, typing one
    character in the filter box cost seconds (#43)."""
    dsl = "any<blade>[sharp]@ally(2)"
    dsl_check.cache_clear()
    try:
        with patch("bartleby.runtime.combat.dsl._lark_parser", wraps=_lark_parser) as parser:
            for _ in range(10):
                assert validate_dsl(dsl) is None
                assert dsl_error(dsl) is None

        assert parser.call_count == 1
    finally:
        dsl_check.cache_clear()


def test_the_cache_does_not_confuse_two_dsls():
    dsl_check.cache_clear()
    try:
        assert validate_dsl("any<blade>[sharp]@ally(2)") is None
        assert validate_dsl("@@@ not a dsl") is not None
        assert validate_dsl("any<blade>[sharp]@ally(2)") is None
    finally:
        dsl_check.cache_clear()


def test_the_error_and_the_name_warnings_come_from_one_parse():
    """Selecting a strategy asks for both, and the second parse of a long DSL was the
    same 800 ms over again."""
    dsl = "Strom Lord @ aoe"
    dsl_check.cache_clear()
    try:
        with patch("bartleby.runtime.combat.dsl._lark_parser", wraps=_lark_parser) as parser:
            assert dsl_error(dsl) is None
            (warning,) = dsl_warnings(dsl)

        assert parser.call_count == 1
        assert warning.message.endswith("Did you mean Storm Lord?")
    finally:
        dsl_check.cache_clear()


def test_a_new_session_answers_from_disk_without_parsing(monkeypatch):
    from bartleby.runtime.combat import dsl_check_cache

    dsl = "Strom Lord @ aoe\nany<blade>[sharp]@ally(2)"
    broken = "pass @ self\nany<damag> @ enemy"
    dsl_check.cache_clear()
    try:
        first = (dsl_check(dsl), dsl_check(broken))
        # The memory of a session that has ended: the answers, and the file as it was read.
        dsl_check.cache_clear()
        monkeypatch.setattr(dsl_check_cache, "_instances", {})

        with patch("bartleby.runtime.combat.dsl._lark_parser", side_effect=AssertionError("parsed again")):
            assert (dsl_check(dsl), dsl_check(broken)) == first
        assert first[1].error is not None and (first[1].error.line, first[1].error.column) == (2, 5)
        assert first[0].warnings, "the warnings survive the round trip as well as the error"
    finally:
        dsl_check.cache_clear()


def test_an_answer_stored_in_another_shape_is_checked_again():
    from bartleby.runtime.combat.dsl import _check_fingerprint
    from bartleby.runtime.combat.dsl_check_cache import shared_cache

    dsl = "any<blade>[sharp]@ally(2)"
    shared_cache(_check_fingerprint()).put(dsl, {"something": "else"})
    dsl_check.cache_clear()
    try:
        assert dsl_error(dsl) is None
        assert shared_cache(_check_fingerprint()).get(dsl) == {
            "error": None,
            "warnings": [],
            "rounds": [],
            "ally_slots": [2],
        }
    finally:
        dsl_check.cache_clear()


# ---------------------------------------------------------------------------
# What a duel's entry asks of a DSL (epic BartleWorks/BartleBot#337, Stage 3)
# ---------------------------------------------------------------------------


def test_a_check_names_the_rounds_of_its_numbered_lines():
    """From the parse's own specific_rounds, so a "{1}" inside a quoted name is no round."""
    check = check_dsl_uncached('{3} pass\n{1} "Feint {2}" @ boss\npass')

    assert check.rounds == (1, 3)


@pytest.mark.parametrize(
    "dsl, slots",
    [
        ("any<blade>[sharp] @ ally(last) | pass", (-1,)),
        ("any<blade> @ ally(-1) | any<heal> @ ally(-2)", (-2, -1)),
        ("?(ally(last).health == 0) any<damage> @ enemy | pass", (-1,)),
        ("?(self.health > 1 && ally(-3).health < 50%) any<heal> @ self", (-3,)),
        ("any<blade> @ select(ally(-2), self) | any<heal> @ ally(0)", (-2, 0)),
        ("any<heal> @ ally | any<blade> @ self", ()),
        ('"ally(last)" @ boss', ()),
    ],
)
def test_a_check_names_every_ally_slot_a_move_or_a_condition_aims_at(dsl, slots):
    """ally(last) is -1, as the parser spells it; ally with no index picks by the move and is none."""
    assert check_dsl_uncached(dsl).ally_slots == slots


def test_a_dsl_that_does_not_parse_names_no_round_and_no_slot():
    check = check_dsl_uncached("{1} any<blade> @ ally(last) |")

    assert check.error is not None
    assert (check.rounds, check.ally_slots) == ((), ())


def test_the_rounds_and_slots_survive_the_disk_cache(monkeypatch):
    from bartleby.runtime.combat import dsl_check_cache

    dsl = "{1} pass\nany<blade> @ ally(last)"
    dsl_check.cache_clear()
    try:
        first = dsl_check(dsl)
        dsl_check.cache_clear()
        monkeypatch.setattr(dsl_check_cache, "_instances", {})

        with patch("bartleby.runtime.combat.dsl._lark_parser", side_effect=AssertionError("parsed again")):
            assert dsl_check(dsl) == first
        assert (first.rounds, first.ally_slots) == ((1,), (-1,))
    finally:
        dsl_check.cache_clear()


def test_a_parse_error_says_where_the_parser_stopped():
    error = dsl_error("pass @ self\nany<damag> @ enemy")

    assert error is not None
    assert (error.line, error.column) == (2, 5)
    assert error.message == validate_dsl("pass @ self\nany<damag> @ enemy")


@pytest.mark.parametrize(
    "dsl, line, column",
    [
        ("pass @ self\n?(boss.hp > 0) pass", 2, 8),
        ("?(self.power_pips < 50%) pass", 1, 8),
        ("any<gambit(chrams)> @ enemy", 1, 12),
    ],
)
def test_an_error_found_while_transforming_is_placed_at_its_rule(dsl, line, column):
    """The editor underlines the misspelled name, not nothing (#214)."""
    error = dsl_error(dsl)

    assert error is not None
    assert (error.line, error.column) == (line, column)


def test_an_unknown_attribute_suggests_the_close_one():
    assert validate_dsl("?(boss.heath > 0) pass") == "Unknown condition attribute 'heath'. Did you mean 'health'?"


def test_an_error_with_no_position_reports_zero_rather_than_lark_s_minus_one():
    error = dsl_error("any<blade")

    assert error is not None
    assert error.line >= 0
    assert error.column >= 0


@pytest.mark.parametrize("dsl", ["any<!>", "any<trap & !>", "any<trap !aoe>"])
def test_a_bang_needs_a_type_or_a_name_after_it_and_an_ampersand_before_it(dsl):
    assert validate_dsl(dsl) is not None


def test_stacks_is_accepted():
    """The stacking check the shipped defaults order their buffs by (#219)."""
    assert validate_dsl("any<blade & stacks>[sharp] @ ally(last) | any<trap & stacks>[potent] @ boss") is None


def test_harmful_aura_and_stronger_are_accepted():
    """The negative aura on the boss that the supports cast (#224)."""
    assert validate_dsl("any<harmful_aura & inc_damage & stronger> @ boss | any<trap & !harmful_aura> @ boss") is None


@pytest.mark.parametrize(
    "dsl",
    ["any<trap & !gambit(charms)>", "any<damage & !req_met>", "any<blade & !stacks>", "any<aura & !stronger>"],
)
def test_only_a_spell_type_can_be_negated(dsl):
    """A hanging verb, req_met, stacks and stronger are checked after selection, so a negation of one
    could never exclude a card. The transformer says so, and the message is its own
    rather than Lark's wrapper naming the rule."""
    assert validate_dsl(dsl).startswith("Only a spell type can be negated")


def test_a_fights_provider_parses_without_a_client():
    """The provider _run_combat builds needs no game running, nor a file."""
    provider = _combat_provider("any<blade>[sharp]@ally(2)", cast_time=0.3)

    assert provider.config.infinite_rounds
    assert provider.filename == "<inline>"
    assert provider.cast_time == 0.3


def test_validation_refuses_what_a_fights_provider_would():
    """validate_dsl transforms the tree rather than building the provider, so the two
    must refuse the same DSLs: one it passed would raise mid-fight."""
    dsl = "?(boss.heath > 0) pass"

    assert validate_dsl(dsl) is not None
    with pytest.raises(Exception, match="heath"):
        _combat_provider(dsl)


# ---------------------------------------------------------------------------
# Spell names no card has — against the real snapshot
# ---------------------------------------------------------------------------


def _warned_names(dsl: str) -> list[str]:
    lines = dsl.split("\n")
    return [lines[w.line - 1][w.column - 1 : w.column - 1 + w.length] for w in dsl_warnings(dsl)]


def test_names_that_find_a_card_are_not_warned_about():
    dsl = "feint mass | feint[potent]@boss\nTempest | Storm Lord | any<blade>[Sharpened Blade] @ self"
    assert dsl_warnings(dsl) == ()


@pytest.mark.parametrize(
    ("dsl", "advice"),
    [
        # The usual opener: the AoE feint, then a single feint on the boss if needed.
        ("mass feint | feint[potent]@boss", "so write Feint Mass instead."),
        ("Incindiate @ aoe", "the card is named Detonate All."),
        ("Fire Elemental @ self", "the card is named Minion Fire."),
        ("Strom Lord @ aoe", "Did you mean Storm Lord?"),
    ],
)
def test_the_common_mistakes_are_warned_about_with_what_to_write(dsl, advice):
    (warning,) = dsl_warnings(dsl)
    assert warning.message.endswith(advice)


def test_a_warning_covers_the_name_where_it_is_written():
    dsl = "Tempest @ aoe\n  Strom Lord[Epic] @ enemy | pass"
    (warning,) = dsl_warnings(dsl)
    assert (warning.line, warning.column, warning.length) == (2, 3, 10)


# ---------------------------------------------------------------------------
# Lines are rounds
# ---------------------------------------------------------------------------


def _rounds(dsl: str) -> list[list[str]]:
    config = _combat_provider(dsl).config
    lines = [*config.specific_rounds.values(), *config.infinite_rounds]  # {n} lines, then the rest
    return [[getattr(p.move.card, "name", p.move.card) for p in line.priorities] for line in lines]


@pytest.mark.parametrize(
    "dsl",
    [
        "pass\nStorm Lord @ enemy",
        "{1} pass\n{2} Storm Lord @ enemy",
        "  pass\n  Storm Lord @ enemy",
        "pass\n\n\nStorm Lord @ enemy\n",
    ],
)
def test_a_multi_word_spell_on_a_later_line_stays_one_move(dsl):
    """The grammar once let a line end anywhere, and past the first line it ended one
    between the words of a spell name: ``Storm Lord`` ran as a round casting Storm and
    another casting Lord, shifting every round after it."""
    names = [name for round_ in _rounds(dsl) for name in round_]
    assert "Storm Lord" in names
    assert "Storm" not in names and "Lord" not in names


def test_moves_on_one_line_need_a_pipe_between_them():
    # Once two rounds from one line, silently; a newline or a | says which was meant.
    assert validate_dsl("Tempest @ aoe Storm Lord @ enemy") is not None
    assert validate_dsl("Tempest @ aoe | Storm Lord @ enemy") is None


def test_enchants_and_discard_lists_are_checked_but_combatants_and_keywords_are_not():
    dsl = "Tempest[Zzyzx] @ Lord Zzyzx | discard @ spell(Incindiate, any<aoe>) | pass"
    assert _warned_names(dsl) == ["Zzyzx", "Incindiate"]


def test_an_excluded_name_is_checked_but_a_negated_type_is_not():
    assert dsl_warnings("any<trap & !feint & !aoe> @ boss") == ()
    assert _warned_names("any<trap & !Fient> @ boss") == ["Fient"]


def test_a_number_in_an_unquoted_name_is_warned_about_across_the_whole_name():
    dsl = "Detonate All 200 @ aoe"
    (warning,) = dsl_warnings(dsl)
    assert "read a digit at a time" in warning.message
    assert _warned_names(dsl) == ["Detonate All 200"]


def test_a_dsl_that_does_not_parse_has_no_name_warnings():
    assert dsl_warnings("Strom Lord @ @") == ()


def test_each_warning_message_is_listed_once():
    warnings = dsl_warnings("Strom Lord @ aoe | Strom Lord @ boss")
    assert len(warnings) == 2
    assert dsl_warning_text(warnings) == warnings[0].message


# ---------------------------------------------------------------------------
# Parsing a fight's strategies ahead of it
# ---------------------------------------------------------------------------


async def test_each_distinct_strategy_is_parsed_once_off_the_event_loop(monkeypatch):
    parsed = []

    def provider(dsl, cast_time=0.2):
        parsed.append((dsl, threading.current_thread() is threading.main_thread()))

    monkeypatch.setattr(combat_dsl, "_combat_provider", provider)
    await combat_dsl.parse_strategies(["{1} shatter @ boss", "pass", "{1} shatter @ boss", "pass"])

    assert parsed == [("{1} shatter @ boss", False), ("pass", False)]


async def test_a_strategy_that_does_not_parse_is_left_to_the_fight(monkeypatch):
    def provider(dsl, cast_time=0.2):
        raise ValueError("no parse")

    monkeypatch.setattr(combat_dsl, "_combat_provider", provider)
    await combat_dsl.parse_strategies(["not a strategy"])
