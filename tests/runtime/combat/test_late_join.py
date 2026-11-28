"""Tests for late_join.wait_for_planning: a late player watches the duel through a player already in it (BartleBot #351)."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

import pytest
from wizwalker.memory import DuelPhase

from bartleby.runtime.combat import late_join
from bartleby.runtime.combat.late_join import wait_for_planning
from tests.conftest import FakeClient


@pytest.fixture(autouse=True)
def _fast_polls(monkeypatch):
    monkeypatch.setattr(late_join, "POLL_INTERVAL", 0)


class _Duel:
    """A fight's round and phase, as the test drives them, read alike by every member in it."""

    def __init__(self, round_num: int = 1, phase: DuelPhase = DuelPhase.planning):
        self.round_num = round_num
        self.phase = phase


def _member(duel: _Duel, *, in_battle: bool = True) -> FakeClient:
    member = FakeClient()
    member.in_battle = AsyncMock(return_value=in_battle)
    member.duel.round_num = AsyncMock(side_effect=lambda: duel.round_num)
    member.duel.duel_phase = AsyncMock(side_effect=lambda: duel.phase)
    return member


async def test_it_returns_at_the_rounds_planning_phase():
    duel = _Duel(1, DuelPhase.planning)

    assert await asyncio.wait_for(wait_for_planning(lambda: [_member(duel)], 1), 5) == 1


async def test_it_waits_through_an_earlier_round_for_its_own():
    duel = _Duel(1, DuelPhase.planning)
    member = _member(duel)
    waiting = asyncio.create_task(wait_for_planning(lambda: [member], 2))
    await asyncio.sleep(0.01)
    assert not waiting.done()
    duel.phase = DuelPhase.execution
    await asyncio.sleep(0.01)
    assert not waiting.done()

    duel.round_num, duel.phase = 2, DuelPhase.planning

    assert await asyncio.wait_for(waiting, 5) == 2


async def test_once_its_rounds_planning_phase_has_ended_it_walks_in_at_the_next_one():
    """At its spot after round 2's planning phase has ended: round 3's."""
    duel = _Duel(2, DuelPhase.execution)
    member = _member(duel)
    waiting = asyncio.create_task(wait_for_planning(lambda: [member], 2))
    await asyncio.sleep(0.01)
    assert not waiting.done()

    duel.round_num, duel.phase = 3, DuelPhase.planning

    assert await asyncio.wait_for(waiting, 5) == 3


async def test_it_returns_none_once_no_member_is_in_battle():
    duel = _Duel(1, DuelPhase.execution)
    member = _member(duel)
    waiting = asyncio.create_task(wait_for_planning(lambda: [member], 2))
    await asyncio.sleep(0.01)
    assert not waiting.done()

    member.in_battle.return_value = False

    assert await asyncio.wait_for(waiting, 5) is None


async def test_with_nobody_in_the_fight_there_is_nothing_to_wait_for():
    assert await asyncio.wait_for(wait_for_planning(lambda: [], 1), 5) is None


async def test_the_duel_of_a_member_out_of_battle_is_never_read():
    """Outside a fight the duel still holds the last fight's round, which would read as this one's."""
    stale = _member(_Duel(9, DuelPhase.planning), in_battle=False)
    duel = _Duel(1, DuelPhase.execution)
    member = _member(duel)
    waiting = asyncio.create_task(wait_for_planning(lambda: [stale, member], 2))
    await asyncio.sleep(0.01)

    assert not waiting.done()
    stale.duel.round_num.assert_not_awaited()
    waiting.cancel()


async def test_a_member_whose_battle_cannot_be_read_still_counts_as_in_it():
    member = FakeClient()
    member.in_battle = AsyncMock(side_effect=RuntimeError("unreadable"))
    waiting = asyncio.create_task(wait_for_planning(lambda: [member], 1))
    await asyncio.sleep(0.01)

    assert not waiting.done()
    waiting.cancel()


async def test_members_who_get_in_later_are_watched_too():
    duel = _Duel(2, DuelPhase.planning)
    first = _member(_Duel(1, DuelPhase.execution))
    members = [first]
    waiting = asyncio.create_task(wait_for_planning(lambda: members, 2))
    await asyncio.sleep(0.01)
    assert not waiting.done()

    members.append(_member(duel))

    assert await asyncio.wait_for(waiting, 5) == 2
