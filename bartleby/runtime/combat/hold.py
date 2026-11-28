"""Holding a fighter's cast until the players joining its fight in that round are in.

A player who walks into a fight first would cast in round one with the rest of the team
still on its way. The game restarts its planning timer each time a player joins, and every
card already chosen stays chosen, so waiting costs nothing: the fighter holds its cast
until every player joining it has got in or given up, or until AMBIENT_HELP_HOLD has passed
since the later of the planning phase and the latest join (:func:`hold_ends`), and it still
casts in that round.

Two holds share that rule:

- :class:`FirstCastHold` holds a fighter's first cast, by not starting its combat until it
  says so. BartleBot's ambient watcher and BartleBuddy's auto-combat each hold one per
  fighter. Moved from BartleBot's ``bot/ambient_combat.py`` (BartleBuddy #31, Stage 2).
- :class:`RoundHold` holds a cast in any round, inside a combat already running: the
  players already in hold their round-N cast for those walking in during round N. One is
  shared by a fight's run (``CombatRun(round_hold=)``), and BartleBot's Handle Combat feeds
  it the players who join late (BartleBot #351).

Pure but for reads of the fighter's duel phase.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field

from bartleby.runtime.timing import AMBIENT_HELP_HOLD, POLL_INTERVAL


def hold_ends(planning_at: float, joins: Iterable[float]) -> float:
    """When a hold runs out: AMBIENT_HELP_HOLD after the later of *planning_at* and the latest of *joins*.

    The game restarts its planning timer at every join, so a join moves the end on.
    """
    return max([planning_at, *joins]) + AMBIENT_HELP_HOLD


@dataclass
class FirstCastHold:
    """One fighter's held first cast. Build one per fighter, and ask :meth:`ready` until it says so."""

    joining: list
    """The players joining this fighter's fight."""
    started: float
    """When the fight was seen: what the hold counts from when the duel's phase cannot be read."""
    clock: Callable[[], float] = time.monotonic
    planning_at: float | None = None
    """When the fighter was first seen planning, once it has been."""
    released: bool = False

    async def ready(self, fighter, settled: Callable[[object], bool], joined_at: Mapping[object, float]) -> bool:
        """Whether *fighter* may start casting: everyone joining it is settled, or the hold ran out.

        *settled* says whether a joining player has got in or given up. *joined_at* holds when
        each one read in battle, by the same clock, since the game's timer restarts at each join.
        Once released, it stays released.
        """
        if self.released:
            return True
        now = self.clock()
        if all(settled(player) for player in self.joining):
            self.released = True
            return True
        if self.planning_at is None:
            try:
                from wizwalker.memory import DuelPhase  # noqa: PLC0415

                if await fighter.duel.duel_phase() == DuelPhase.planning:
                    self.planning_at = now
            except Exception:
                self.planning_at = self.started  # unreadable: count from when the fight was seen
        if self.planning_at is not None:
            self.released = now >= hold_ends(self.planning_at, (joined_at.get(p, 0.0) for p in self.joining))
        return self.released


@dataclass
class RoundHold:
    """The casts of a fight's players held, round by round, for the players walking in during it.

    The caller says who will join late and in which round (:meth:`expect`), and when one's
    round has come and it walks in (:meth:`walking_in`); whoever runs the fight says when it
    got in (:meth:`joined`) or gave up (:meth:`gave_up`). Each fighter's combat asks, at the
    start of every planning phase, before anything else (:meth:`wait`).

    In round R the cast waits for every player still to join that is walking in during R,
    or that is due by R and still on its way to where it waits, since it walks in as soon as
    it gets there. A player due in round 2 that reaches its spot after round 2's planning
    phase walks in during round 3, and round 3 waits for it then. The wait ends once nobody
    is left to wait for, or AMBIENT_HELP_HOLD after the later of round R's planning phase,
    as the first fighter to ask saw it, and the latest join in R (:func:`hold_ends`), or once
    the planning phase has ended, or once *stop* says so: a flee is called for.

    One hold covers every fight the run's players are in, so in a run split across two fights
    a player walking into one holds the other's casts too, for AMBIENT_HELP_HOLD at most.
    """

    clock: Callable[[], float] = time.monotonic
    _due: dict = field(default_factory=dict)  # player -> the round it joins in
    _walking: dict = field(default_factory=dict)  # player -> the round it is walking in during
    _settled: set = field(default_factory=set)  # players that got in or gave up
    _planning_at: dict = field(default_factory=dict)  # round -> when it was first held in
    _joined_in: dict = field(default_factory=dict)  # round -> when its latest join got in

    def expect(self, player, round_num: int) -> None:
        """*player* is still to join, during round *round_num*'s planning phase."""
        self._due[player] = round_num
        self._settled.discard(player)

    def walking_in(self, player, round_num: int) -> None:
        """*player*'s round has come: it walks in now, during round *round_num*."""
        self._walking[player] = round_num

    def joined(self, player) -> None:
        """*player* got into the fight. The game restarts its planning timer, so the hold counts on from now."""
        if player in self._due and player not in self._settled:
            self._settled.add(player)
            round_num = self._walking.get(player, self._due[player])
            self._joined_in[round_num] = self.clock()

    def gave_up(self, player) -> None:
        """*player* won't get into the fight: nobody waits for it any more."""
        if player in self._due:
            self._settled.add(player)

    @property
    def pending(self) -> list:
        """The players still to join, in the order they were expected."""
        return [player for player in self._due if player not in self._settled]

    def waiting_for(self, round_num: int) -> list:
        """The players a cast in round *round_num* waits for."""
        return [
            player
            for player in self.pending
            if self._walking.get(player) == round_num
            or (player not in self._walking and self._due[player] <= round_num)
        ]

    def _ran_out(self, round_num: int) -> bool:
        joins = [self._joined_in[round_num]] if round_num in self._joined_in else []
        return self.clock() >= hold_ends(self._planning_at[round_num], joins)

    async def wait(self, fighter, round_num: int, *, stop: Callable[[], bool] = lambda: False) -> None:
        """Hold *fighter*'s cast in round *round_num* until nobody is left to wait for, or the hold ends.

        A phase that cannot be read holds on: the hold still runs out.
        """
        from wizwalker.memory import DuelPhase  # noqa: PLC0415

        self._planning_at.setdefault(round_num, self.clock())
        while self.waiting_for(round_num) and not stop() and not self._ran_out(round_num):
            try:
                if await fighter.duel.duel_phase() != DuelPhase.planning:
                    return
            except Exception:
                pass
            await asyncio.sleep(POLL_INTERVAL)
