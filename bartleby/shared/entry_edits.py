"""The edits the combat order row makes to a duel's entry: join, move, split and a round.

The row (:class:`~bartleby.qt.combat.combat_order_widget.CombatOrderWidget`) draws a duel's
:class:`~bartleby.shared.strategy_models.EntryStep`\\ s as chips, a step of several players
joined on one band, and every gesture on it is one of these functions: a drop onto a chip
is :func:`join`, a drop between chips :func:`move`, the menu's "Walk in alone"
:func:`split`, Alt+Left and Alt+Right :func:`nudge`, and a round :func:`with_round`. They
are here, without Qt, so each is tested on its own (BartleBot #337, Stage 5).

Each takes the row's *full* steps (:func:`full_steps`): every player from P1 to
``max_players`` in exactly one step, sorted by round. Each returns new steps, or None when
the edit changes nothing. What may be kept is :func:`allowed`'s question: the steps stay in
round order, since a later round never walks in first, and every team size the duel takes
keeps a starter (:meth:`~bartleby.shared.strategy_models.DuelConfig.unstarted`).
"""

from __future__ import annotations

from collections.abc import Sequence

from bartleby.shared.combat_defaults import counts_text
from bartleby.shared.strategy_models import DuelConfig, EntryStep


def full_steps(entry: Sequence[EntryStep], max_players: int) -> list[EntryStep]:
    """*entry* as the row draws it: every player from P1 to *max_players* in a step, sorted by round.

    The model's repair does the work, as it does for a file, so a player no step names gets
    a step of its own after the others with the team. No entry is one step of everyone.
    """
    steps = DuelConfig(max_players=max_players, entry=[step.model_copy(deep=True) for step in entry]).entry
    return steps or [EntryStep(players=list(range(1, max_players + 1)))]


def step_of(steps: Sequence[EntryStep], player: int) -> int:
    """The index of the step holding *player*, or -1."""
    return next((index for index, step in enumerate(steps) if player in step.players), -1)


def join(steps: Sequence[EntryStep], player: int, target: int) -> list[EntryStep] | None:
    """*player* walks in with *target*'s step, and so in its round; None when they already do."""
    mine, theirs = step_of(steps, player), step_of(steps, target)
    if mine < 0 or theirs < 0 or mine == theirs:
        return None
    joined = []
    for index, step in enumerate(steps):
        players = [p for p in step.players if p != player]
        if index == theirs:
            players.append(player)
        if players:
            joined.append(EntryStep(players=players, round=step.round))
    return joined


def move(steps: Sequence[EntryStep], player: int, before: int) -> list[EntryStep] | None:
    """*player* on its own, in a step of its own just before step *before*, keeping its round.

    *before* counts the steps as they are now, so ``len(steps)`` is after the last. A player
    taken out of a step of several splits it; one whose step was its own moves it.
    """
    mine = step_of(steps, player)
    if mine < 0 or not 0 <= before <= len(steps):
        return None
    alone = EntryStep(players=[player], round=steps[mine].round)
    moved = []
    for index, step in enumerate(steps):
        if index == before:
            moved.append(alone)
        players = [p for p in step.players if p != player]
        if players:
            moved.append(EntryStep(players=players, round=step.round))
    if before == len(steps):
        moved.append(alone)
    return None if moved == list(steps) else moved


def split(steps: Sequence[EntryStep], player: int) -> list[EntryStep] | None:
    """*player* walks in alone, right after the rest of its step; None when it already does."""
    mine = step_of(steps, player)
    if mine < 0 or len(steps[mine].players) < 2:
        return None
    return move(steps, player, mine + 1)


def with_round(steps: Sequence[EntryStep], player: int, joins: int) -> list[EntryStep] | None:
    """*player*'s step joins in round *joins*, 0 being with the team, and the steps re-sorted by round."""
    mine = step_of(steps, player)
    if mine < 0 or steps[mine].round == joins:
        return None
    changed = [step.model_copy(deep=True) for step in steps]
    changed[mine].round = joins
    return sorted(changed, key=lambda step: step.round)


def in_round_order(steps: Sequence[EntryStep]) -> bool:
    """Whether no step walks in before a step of an earlier round."""
    return all(a.round <= b.round for a, b in zip(steps, steps[1:], strict=False))


def unstarted(steps: Sequence[EntryStep], min_players: int, max_players: int) -> list[int]:
    """The team sizes from *min_players* to *max_players* that *steps* leave with nobody to start the fight."""
    return DuelConfig(min_players=min_players, max_players=max_players, entry=list(steps)).unstarted()


def allowed(steps: Sequence[EntryStep], min_players: int, max_players: int) -> bool:
    """Whether the row may keep *steps*: in round order, and with a starter for every size the duel takes."""
    return in_round_order(steps) and not unstarted(steps, min_players, max_players)


def nudge(
    steps: Sequence[EntryStep], player: int, direction: int, min_players: int, max_players: int
) -> list[EntryStep] | None:
    """The keyboard's drag: *player* one gap later (*direction* 1) or earlier (-1), alone.

    The first gap that changes the steps and is :func:`allowed`, stepping on past any that
    isn't, as ``DragReorder.move`` steps past a refused slot. From a step of several players
    the first gap splits it; from a step of its own, the first one passes the next step.
    """
    mine = step_of(steps, player)
    if mine < 0:
        return None
    gap = mine + 1 if direction > 0 else mine
    while 0 <= gap <= len(steps):
        moved = move(steps, player, gap)
        if moved is not None and allowed(moved, min_players, max_players):
            return moved
        gap += 1 if direction > 0 else -1
    return None


# -- in words ---------------------------------------------------------------------------


def players_words(players: Sequence[int]) -> str:
    """``Player 1``, ``Player 1 and Player 2``, ``Player 1, Player 2 and Player 3``."""
    names = [f"Player {p}" for p in players]
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def round_text(joins: int) -> str:
    """When a step joins, as a menu or a tooltip says it: ``Joins during round 2's planning phase``."""
    return f"Joins during round {joins}'s planning phase" if joins else "Walks in with the team"


def nobody_starts_text(sizes: Sequence[int], max_players: int) -> str:
    """Why an edit is refused: ``Nobody would start the fight with 1 or 2 players``.

    When every refused size is below *max_players*, it also names the Min players that would
    allow the edit, since the duel takes those sizes only because Min players lets it.
    """
    noun = "player" if list(sizes) == [1] else "players"
    text = f"Nobody would start the fight with {counts_text(sizes)} {noun}"
    if max(sizes) < max_players:
        text += f". Set Min players to {max(sizes) + 1} to allow this."
    return text


def step_description(steps: Sequence[EntryStep], player: int) -> str:
    """How *player* walks in, for its chip's screen-reader description and tooltip.

    ``Walks in first``, ``Walks in after Player 4``, ``Walks in with Player 2 and Player 3,
    in whatever order they arrive``, and a late step's round.
    """
    mine = step_of(steps, player)
    if mine < 0:
        return ""
    step = steps[mine]
    others = [p for p in step.players if p != player]
    when = "Walks in first" if mine == 0 else f"Walks in after {players_words(steps[mine - 1].players)}"
    parts = [when]
    if others:
        parts.append(f"with {players_words(others)}, in whatever order they arrive")
    text = ", ".join(parts)
    if step.round:
        text += f". {round_text(step.round)}"
    return text
