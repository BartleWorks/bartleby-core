"""Tests for hold: a fighter's cast waits for the players joining its fight, first cast (FirstCastHold) or any round's (RoundHold).

Moved from BartleBot's ambient combat tests, which drove it through ``AmbientSession._released``.
"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

import pytest
from wizwalker.memory import DuelPhase

from bartleby.runtime.combat import hold as hold_module
from bartleby.runtime.combat.hold import FirstCastHold, RoundHold, hold_ends
from bartleby.runtime.timing import AMBIENT_HELP_HOLD
from tests.conftest import FakeClient


class _Clock:
    def __init__(self, now: float = 100.0):
        self.now = now

    def __call__(self) -> float:
        return self.now


def _held(clock: _Clock, *, phase=DuelPhase.planning):
    fighter, joining = FakeClient(), FakeClient()
    fighter.duel.duel_phase = AsyncMock(return_value=phase)
    return fighter, joining, FirstCastHold([joining], started=clock.now, clock=clock)


def _waiting(_player) -> bool:
    return False


async def test_the_hold_expires_twenty_seconds_after_the_first_planning_phase():
    clock = _Clock(100.0)
    fighter, _joining, hold = _held(clock)

    assert await hold.ready(fighter, _waiting, {}) is False  # planning first seen at 100
    clock.now = 100.0 + AMBIENT_HELP_HOLD - 0.1
    assert await hold.ready(fighter, _waiting, {}) is False
    clock.now = 100.0 + AMBIENT_HELP_HOLD
    assert await hold.ready(fighter, _waiting, {}) is True


async def test_a_join_moves_the_anchor_since_the_game_restarts_its_timer():
    clock = _Clock(100.0)
    fighter, joining, hold = _held(clock)
    await hold.ready(fighter, _waiting, {})
    joined_at = {joining: 110.0}

    clock.now = 110.0 + AMBIENT_HELP_HOLD - 0.1
    assert await hold.ready(fighter, _waiting, joined_at) is False
    clock.now = 110.0 + AMBIENT_HELP_HOLD
    assert await hold.ready(fighter, _waiting, joined_at) is True


async def test_the_hold_waits_for_planning_to_start_counting():
    clock = _Clock(100.0)
    fighter, _joining, hold = _held(clock, phase=DuelPhase.execution)

    clock.now = 500.0
    assert await hold.ready(fighter, _waiting, {}) is False


async def test_an_unreadable_phase_counts_the_hold_from_when_the_fight_was_seen():
    clock = _Clock(100.0)
    fighter, _joining, hold = _held(clock)
    fighter.duel.duel_phase = AsyncMock(side_effect=RuntimeError("unreadable"))

    clock.now = 100.0 + AMBIENT_HELP_HOLD
    assert await hold.ready(fighter, _waiting, {}) is True


async def test_the_hold_ends_once_everyone_joining_is_in_or_has_given_up():
    fighter, joining, hold = _held(_Clock())

    assert await hold.ready(fighter, lambda player: player is joining, {}) is True


async def test_once_released_it_stays_released():
    """A joiner that is no longer settled, or a phase read again, never takes a cast back."""
    fighter, joining, hold = _held(_Clock())
    await hold.ready(fighter, lambda player: player is joining, {})
    fighter.duel.duel_phase = AsyncMock(side_effect=AssertionError("read again"))

    assert await hold.ready(fighter, _waiting, {}) is True


async def test_a_fighter_nobody_is_joining_casts_at_once():
    fighter = FakeClient()
    fighter.duel.duel_phase = AsyncMock(side_effect=AssertionError("no need to read it"))

    assert await FirstCastHold([], started=0.0).ready(fighter, _waiting, {}) is True


async def test_a_hold_ends_twenty_seconds_after_the_later_of_planning_and_the_latest_join():
    assert hold_ends(100.0, []) == 100.0 + AMBIENT_HELP_HOLD
    assert hold_ends(100.0, [90.0, 110.0]) == 110.0 + AMBIENT_HELP_HOLD


# ---------------------------------------------------------------------------
# RoundHold: a cast held in any round, inside a combat already running (BartleBot #351)
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _fast_polls(monkeypatch):
    monkeypatch.setattr(hold_module, "POLL_INTERVAL", 0)


def _planning_fighter(clock: _Clock | None = None, step: float = 0.0, phase=DuelPhase.planning) -> FakeClient:
    """A fighter whose every phase read moves *clock* on by *step* seconds."""
    fighter = FakeClient()

    async def _phase():
        if clock is not None:
            clock.now += step
        return phase

    fighter.duel.duel_phase = AsyncMock(side_effect=_phase)
    return fighter


def test_a_round_waits_for_the_players_due_by_it_still_on_their_way():
    late = object()
    rounds = RoundHold()
    rounds.expect(late, 2)

    assert rounds.waiting_for(1) == []
    assert rounds.waiting_for(2) == [late]
    # Still on its way to where it waits in round 3: it walks in as soon as it gets there.
    assert rounds.waiting_for(3) == [late]


def test_a_player_walking_in_is_waited_for_in_the_round_it_walks_in_during():
    """Due in round 2 and at its spot after round 2's planning phase: it walks in during round 3."""
    late = object()
    rounds = RoundHold()
    rounds.expect(late, 2)
    rounds.walking_in(late, 3)

    assert rounds.waiting_for(2) == []
    assert rounds.waiting_for(3) == [late]
    assert rounds.waiting_for(4) == []


def test_a_player_that_got_in_or_gave_up_is_waited_for_no_more():
    got_in, gave_up = object(), object()
    rounds = RoundHold()
    rounds.expect(got_in, 1)
    rounds.expect(gave_up, 1)
    assert rounds.pending == [got_in, gave_up]

    rounds.joined(got_in)
    rounds.gave_up(gave_up)

    assert rounds.pending == []
    assert rounds.waiting_for(1) == []


async def test_a_round_nobody_joins_in_holds_nothing():
    fighter = FakeClient()
    fighter.duel.duel_phase = AsyncMock(side_effect=AssertionError("no need to read it"))
    rounds = RoundHold()
    rounds.expect(object(), 2)

    await asyncio.wait_for(rounds.wait(fighter, 1), 5)


async def test_the_hold_ends_once_the_players_walking_in_are_in():
    late = object()
    rounds = RoundHold(clock=_Clock())
    rounds.expect(late, 2)
    rounds.walking_in(late, 2)
    held = asyncio.create_task(rounds.wait(_planning_fighter(), 2))
    await asyncio.sleep(0.01)
    assert not held.done()

    rounds.joined(late)

    await asyncio.wait_for(held, 5)


async def test_the_hold_ends_once_their_joins_give_up():
    late = object()
    rounds = RoundHold(clock=_Clock())
    rounds.expect(late, 2)
    held = asyncio.create_task(rounds.wait(_planning_fighter(), 2))
    await asyncio.sleep(0.01)
    assert not held.done()

    rounds.gave_up(late)

    await asyncio.wait_for(held, 5)


async def test_the_hold_runs_out_twenty_seconds_after_the_rounds_planning_phase():
    clock = _Clock(100.0)
    rounds = RoundHold(clock=clock)
    rounds.expect(object(), 2)

    await asyncio.wait_for(rounds.wait(_planning_fighter(clock, step=1.0), 2), 5)

    assert clock.now == pytest.approx(100.0 + AMBIENT_HELP_HOLD)


async def test_a_join_in_the_round_moves_the_end_on_since_the_game_restarts_its_timer():
    clock = _Clock(100.0)
    first, second = object(), object()
    rounds = RoundHold(clock=clock)
    rounds.expect(first, 2)
    rounds.expect(second, 2)
    await asyncio.wait_for(rounds.wait(_planning_fighter(clock, step=1.0), 2, stop=lambda: clock.now >= 110.0), 5)
    rounds.joined(first)  # at 110

    await asyncio.wait_for(rounds.wait(_planning_fighter(clock, step=1.0), 2), 5)

    assert clock.now == pytest.approx(110.0 + AMBIENT_HELP_HOLD)


async def test_the_hold_counts_from_the_first_fighter_to_hold_in_the_round():
    """Every fighter in the round casts by one end: the first one held saw the planning phase begin."""
    clock = _Clock(100.0)
    rounds = RoundHold(clock=clock)
    rounds.expect(object(), 2)
    await asyncio.wait_for(rounds.wait(_planning_fighter(clock, step=1.0), 2, stop=lambda: clock.now >= 105.0), 5)

    await asyncio.wait_for(rounds.wait(_planning_fighter(clock, step=1.0), 2), 5)

    assert clock.now == pytest.approx(100.0 + AMBIENT_HELP_HOLD)


async def test_the_hold_ends_once_the_planning_phase_has():
    rounds = RoundHold(clock=_Clock())
    rounds.expect(object(), 2)

    await asyncio.wait_for(rounds.wait(_planning_fighter(phase=DuelPhase.execution), 2), 5)


async def test_the_hold_ends_once_stop_says_so():
    rounds = RoundHold(clock=_Clock())
    rounds.expect(object(), 2)
    stop = False
    held = asyncio.create_task(rounds.wait(_planning_fighter(), 2, stop=lambda: stop))
    await asyncio.sleep(0.01)
    assert not held.done()

    stop = True

    await asyncio.wait_for(held, 5)


async def test_an_unreadable_phase_holds_on_until_the_hold_runs_out():
    clock = _Clock(100.0)
    fighter = FakeClient()

    async def _unreadable():
        clock.now += 1.0
        raise RuntimeError("unreadable")

    fighter.duel.duel_phase = AsyncMock(side_effect=_unreadable)
    rounds = RoundHold(clock=clock)
    rounds.expect(object(), 1)

    await asyncio.wait_for(rounds.wait(fighter, 1), 5)

    assert clock.now == pytest.approx(100.0 + AMBIENT_HELP_HOLD)
