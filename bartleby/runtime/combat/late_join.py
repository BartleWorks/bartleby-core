"""Waiting for the round a late player joins a fight in, watching the duel through a player already in it.

A duel's entry can have a player join during a later round's planning phase (BartleBot
#337). The player waits outside the fight, so its own duel reads say nothing: a client
outside a fight still holds the last fight's duel. It watches through the players already
in, and walks in once one of them reads that round's planning phase. The wait follows the
duel's own round and phase, never a timer, since a delay lands in the wrong phase as soon as
the server is slow.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterable

from bartleby.runtime.timing import POLL_INTERVAL


async def _watch(member, round_num: int) -> tuple[bool, bool]:
    """(still in battle, at round *round_num*'s planning phase or a later one's), as *member* reads it.

    A member whose battle cannot be read counts as still in it: giving up on a fight still
    going leaves the late player out of it. One whose duel cannot be read says nothing of the round.
    """
    from wizwalker.memory import DuelPhase  # noqa: PLC0415

    try:
        if await member.in_battle() is not True:
            return False, False
    except Exception:
        return True, False
    try:
        # Read only while in battle: the duel still holds the last fight's round outside one.
        at_round = await member.duel.round_num() >= round_num
        return True, at_round and await member.duel.duel_phase() == DuelPhase.planning
    except Exception:
        return True, False


async def wait_for_planning(members: Callable[[], Iterable], round_num: int) -> int | None:
    """Wait for the planning phase of round *round_num* or a later one, in the fight *members* are in.

    *members* returns the players of ours in the fight now, read again at every poll, since
    more of them get in as it goes. Returns the round a member in battle read once one reads
    ``duel.round_num() >= round_num`` and ``duel_phase() == DuelPhase.planning``, and None once
    no member is in battle: the fight is over, or there was none. Polls at POLL_INTERVAL.
    """
    while True:
        in_fight = list(members())
        seen = await asyncio.gather(*(_watch(member, round_num) for member in in_fight))
        if not any(in_battle for in_battle, _ready in seen):
            return None
        for member, (_in_battle, ready) in zip(in_fight, seen):
            if ready:
                try:
                    return int(await member.duel.round_num())
                except Exception:
                    return round_num
        await asyncio.sleep(POLL_INTERVAL)
