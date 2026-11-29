"""Qt-free summaries of a strategy — the shared vocabulary behind every card.

Pickers, the Strategy Library window, and the Combat tab panels each used to
format their own one-line description of the same models, and the three had
already drifted: ``1-4 players`` in one, ``Any players`` in another, for the
same config.  A :class:`StrategySummary` is the single place that formatting
happens, and every surface renders from one.

Everything here is pure and Qt-free: no ``QApplication`` is needed to test it. It came
from BartleBot (BartleBuddy #31, Stage 5), and its summary of a Bot Combat Strategy stayed
there with the Bot Combat Strategy. What uses an entry is counted over the library's duels
and every :class:`~bartleby.runtime.combat.strategy_workset.StrategyOwner`, which is how a
Bot Combat Strategy is seen from here.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING

from bartleby.runtime.combat.dsl import DslCheck, dsl_check, validate_dsl
from bartleby.runtime.combat.slot_order import unfixed_slot_uses
from bartleby.shared.combat_defaults import counts_text
from bartleby.shared.store_files import Origin
from bartleby.shared.strategy_library import StrategyKind

#: Answers a DSL's parse error, or None: :func:`validate_dsl`, or a stand-in that answers
#: only from checks already known (``bartleby/qt/combat/dsl_checks.py``).
Validate = Callable[[str], str | None]
#: Answers everything checking a DSL says, or None when that is not known yet: :func:`dsl_check`,
#: or a stand-in that answers only from checks already known (``bartleby/qt/combat/dsl_checks.py``).
Check = Callable[[str], DslCheck | None]

if TYPE_CHECKING:
    from collections.abc import Iterable

    from bartleby.runtime.combat.strategy_workset import StrategyOwner
    from bartleby.shared.strategy_models import DeckPreset, DuelConfig, EntryStep, PlayerCombatStrategy

# Truncation length for an inline DSL preview — the picker's own figure, now
# canonical everywhere.  Surfaces that elide visually (the Combat tab's
# ElidedLabel) still benefit from the extra context in the tooltip.
_DSL_PREVIEW_CHARS = 70


class HealthStatus(Enum):
    OK = "ok"
    EMPTY = "empty"
    INVALID_DSL = "invalid_dsl"
    #: Runs, but a strategy aims at a slot the duel leaves to chance (:mod:`~bartleby.runtime.combat.slot_order`).
    SLOT_ORDER = "slot_order"
    #: Runs, but a player who joins late misses a ``{K}`` line, or ``ally(last)`` is someone
    #: else until a late step joins (:func:`stagger_warnings`). The reason holds the slot-order
    #: text as well when both apply.
    STAGGER = "stagger"


@dataclass(frozen=True)
class Health:
    """Whether a strategy's DSL is safe to run, and why not when it isn't.

    EMPTY is not a problem — a fight substitutes the built-in default
    for an unset config, same as validate_dsl treats an empty string as valid.
    It exists as its own status because a picker still wants to say "nothing
    configured yet" rather than "OK", which reads as "checked and fine".

    SLOT_ORDER and STAGGER are not problems either, in that the strategy runs: each is a
    warning, which the user may mean (``is_warning``).
    """

    status: HealthStatus
    reason: str = ""

    @property
    def is_ok(self) -> bool:
        return self.status is not HealthStatus.INVALID_DSL

    @property
    def is_warning(self) -> bool:
        return self.status in (HealthStatus.SLOT_ORDER, HealthStatus.STAGGER)


_OK = Health(HealthStatus.OK)
_EMPTY = Health(HealthStatus.EMPTY)


@dataclass(frozen=True)
class AssignmentLine:
    """One player-assignment row within a duel config summary.

    ``players`` is pre-formatted ("P1", "P1–P3", "P1, P3") via
    :func:`format_players`.  A :class:`PlayerCombatStrategy` summary, which has
    no player assignments of its own, uses a single line with ``players=""``
    to carry its DSL preview instead.

    ``slots`` is the same players as numbers, sorted, for a surface that draws one
    account-colored pill per slot -- a range like ``P1–P3`` cannot wear three
    accounts' colors, so the Combat tab needs the members rather than the phrase.
    """

    players: str
    label: str  # linked preset name, inline DSL preview, or "(default)"
    is_linked: bool
    note: str = ""
    slots: tuple[int, ...] = ()


#: How many uses a usage sentence names before it counts the rest.
_NAMED_USES = 3


def name_list(names: list[str] | tuple[str, ...], limit: int = _NAMED_USES) -> str:
    """ "A", "A and B", "A, B and C", or "A, B, C and 2 more" — names already quoted."""
    names = list(names)
    if len(names) > limit:
        return f"{', '.join(names[:limit])} and {len(names) - limit} more"
    if len(names) <= 1:
        return "".join(names)
    return f"{', '.join(names[:-1])} and {names[-1]}"


@dataclass(frozen=True)
class UsageCount:
    """Where a strategy is already referenced — a delete confirmation or detail pane.

    ``owner_names`` and ``names`` say *what* uses it, one entry per use, already quoted:
    an owner as ``'Solo'`` and a duel as ``'Boss — P2'``, the duel's name and the slots
    that run this strategy in it. A count alone made a user go looking (BartleBot #118).
    The two are kept apart so the phrase can name the level once, before its names,
    rather than once per name. ``nouns`` is what one owner and several are called, as
    :attr:`StrategyOwner.nouns <bartleby.runtime.combat.strategy_workset.StrategyOwner.nouns>`
    says.
    """

    owners: int = 0
    duels: int = 0
    names: tuple[str, ...] = ()
    owner_names: tuple[str, ...] = ()
    nouns: tuple[str, str] = ("", "")

    @property
    def total(self) -> int:
        return self.owners + self.duels

    def _owner_noun(self, count: int) -> str:
        return self.nouns[0] if count == 1 else self.nouns[1]

    def phrase(self) -> str:
        """ "Used by the Bot Combat Strategy 'Solo' and 'Boss — P2'" — one sentence, or "Not used yet".

        Lives here rather than in the dialog because a delete confirmation and a
        detail pane both say it, and two surfaces counting the same references
        differently is the drift :class:`StrategySummary` exists to prevent. A count
        with no names behind it is said as counts.
        """
        if self.names or self.owner_names:
            parts = []
            if self.owner_names:
                parts.append(f"the {self._owner_noun(len(self.owner_names))} {name_list(self.owner_names)}")
            if self.names:
                parts.append(name_list(self.names))
            # A comma once either side is itself a list, so the "and" inside it is not misread.
            joiner = " and " if len(self.owner_names) <= 1 and len(self.names) <= 1 else ", and "
            return "Used by " + joiner.join(parts)
        parts = []
        if self.owners:
            parts.append(f"{self.owners} {self._owner_noun(self.owners)}")
        if self.duels:
            parts.append(f"{self.duels} duel strateg{'ies' if self.duels != 1 else 'y'}")
        if not parts:
            return "Not used yet"
        return "Used by " + " and ".join(parts)


def _duel_use(duel, uuid: str) -> str | None:
    """``'Boss — P2'`` if *duel* links *uuid*, naming the slots that run it; else None."""
    players = sorted({p for a in duel.player_assignments if a.player_combat_strategy_id == uuid for p in a.players})
    if not any(a.player_combat_strategy_id == uuid for a in duel.player_assignments):
        return None
    return f"'{duel.name} — {format_players(players)}'" if players else f"'{duel.name}'"


def find_references(uuid: str, owners: Iterable[StrategyOwner] = (), duel_strategies=()) -> UsageCount:
    """Count what would break if ``uuid`` were removed.

    Takes the lists rather than reading the store, for two reasons. The dialog
    holds a working set of *unsaved* copies, and a delete confirmation that
    counted what is on disk would miss a reference added a minute ago; and
    keeping it pure is what lets it be tested without a sandbox.

    Both kinds of reference are followed, whichever kind ``uuid`` names:

    - an owner naming a duel strategy itself (:meth:`StrategyOwner.refers_to
      <bartleby.runtime.combat.strategy_workset.StrategyOwner.refers_to>`): a Bot Combat
      Strategy's default, or one of its fights
    - a duel strategy linking a player strategy through an assignment: a library duel,
      or one of an owner's own (BartleBot #118). Missing the second kind would call a
      library player strategy that only one owner's own duel uses "Not used yet", and
      delete it without a warning.

    An owner naming the same id twice (a Bot Combat Strategy's default plus a fight)
    counts once. What the user is being told is how many *things* change, not how many
    fields do.
    """
    owners = list(owners)
    count = 0
    duels = 0
    names: list[str] = []
    owner_names: list[str] = []
    nouns = ("", "")
    for owner in owners:
        if owner.refers_to(uuid):
            count += 1
            owner_names.append(f"'{owner.name}'")
            nouns = owner.nouns
    for duel in [*(d for owner in owners for d in owner.own(StrategyKind.DUEL)), *duel_strategies]:
        use = _duel_use(duel, uuid)
        if use is not None:
            duels += 1
            names.append(use)
    return UsageCount(owners=count, duels=duels, names=tuple(names), owner_names=tuple(owner_names), nouns=nouns)


@dataclass(frozen=True)
class StrategySummary:
    """Everything a card needs to render, for any strategy kind."""

    name: str
    description: str
    facets: list[str] = field(default_factory=list)
    schools: dict[str, int] = field(default_factory=dict)
    lines: list[AssignmentLine] = field(default_factory=list)
    health: Health = field(default_factory=lambda: _OK)
    usage: UsageCount | None = None
    #: A duel's order, as slot numbers, when its entry walks one player in at a time
    #: (:meth:`~bartleby.shared.strategy_models.DuelConfig.team_order`); empty for everyone
    #: at once, for a step of several players, or for any other kind. The facet already says
    #: it in words; this is for a surface that draws the order as colored pills and has to
    #: leave that facet out when it does (its words are :func:`format_order`'s).
    team_order: tuple[int, ...] = ()
    #: Official, modified or custom, for a surface that shows it; None where the question
    #: does not arise. Supplied by whoever knows the working set — the summarize_*
    #: functions see one entry and cannot tell (#124).
    source: Origin | None = None
    #: Whether the entry overrides an Official one that has changed since (#169): its
    #: pill then adds "Official updated". Supplied with ``source``, by the same caller.
    official_updated: bool = False
    #: The owner's name when the entry is one of its own rather than the library's
    #: (BartleBot #118); None for a library entry. A card shows it in place of ``source``.
    owner_name: str | None = None
    #: Stored tags (the Role group of :mod:`bartleby.runtime.combat.strategy_tags`), in vocabulary order.
    tags: tuple[str, ...] = ()
    #: The schools a deck is built for, in the order it lists them, for a card that draws
    #: each beside its icon. The same schools the first facet spells out in words.
    school_names: tuple[str, ...] = ()
    #: One school set per player slot, empty meaning any school — what the "works with"
    #: filter asks. One slot for a Player Strategy or a deck (#174), ``max_players`` for a
    #: duel (#125).
    slot_schools: tuple[frozenset[str], ...] = ()
    #: A duel's ``(min_players, max_players)``, for the team-size filter; None otherwise.
    player_range: tuple[int, int] | None = None

    def subtitle_line(self) -> str:
        """One line for a compact card: the facets, plus a bare DSL preview if
        that is all this summary has (a PlayerCombatStrategy has no facets of
        its own beyond an optional school).
        """
        parts = list(self.facets)
        if len(self.lines) == 1 and not self.lines[0].players:
            parts.append(self.lines[0].label)
        return " · ".join(parts)


def format_players(players: list[int]) -> str:
    """'P1', 'P1-P3', or 'P1, P3' depending on whether the run is contiguous."""
    ordered = sorted(players)
    if not ordered:
        return "no players"
    if len(ordered) == 1:
        return f"P{ordered[0]}"
    if ordered == list(range(ordered[0], ordered[-1] + 1)):
        return f"P{ordered[0]}–P{ordered[-1]}"
    return ", ".join(f"P{p}" for p in ordered)


def _truncate(text: str, limit: int) -> str:
    text = " ".join(text.split())
    if not text:
        return ""
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _duel_facets(config: DuelConfig) -> list[str]:
    if config.min_players == 1 and config.max_players == 4:
        players = "Any players"
    elif config.min_players == config.max_players:
        players = f"{config.min_players} player{'s' if config.min_players != 1 else ''}"
    else:
        players = f"{config.min_players}–{config.max_players} players"
    return [players, format_entry(config.entry)]


def format_entry(entry: Sequence[EntryStep]) -> str:
    """A duel's entry in words, the combat-order facet: 'P2 ← P3 ← P4', or 'Simultaneous' for none.

    One player per step, with the team, is an order (:func:`format_order`). Anything else
    is said step by step, first to last: 'P1–P3 together, then P4 in round 2'.
    """
    if not entry:
        return "Simultaneous"
    if all(len(step.players) == 1 and not step.round for step in entry):
        return format_order([step.players[0] for step in entry])
    parts = []
    for step in entry:
        text = format_players(step.players) + (" together" if len(step.players) > 1 else "")
        parts.append(f"{text} in round {step.round}" if step.round else text)
    return ", then ".join(parts)


def format_order(order: Sequence[int]) -> str:
    """'P3 ← P2 ← P1', or 'Simultaneous' for an empty order: one player per step, in words.

    Right to left, because that is the order a duel lines a team up in: slot 1 is the
    rightmost wizard and turns run clockwise from there. Every surface that shows a combat
    order is mirrored the same way -- the editor, the summary pills, and this text, which
    is what the pills' tooltip says (#29). The arrow keeps meaning "then" and turns with
    the row, so its head is on whoever enters *after*.

    *order* is first-to-last, as it is stored and as every caller has it; the reversal
    happens here and only here.
    """
    return " ← ".join(f"P{p}" for p in reversed(list(order))) if order else "Simultaneous"


def slot_order_warning(config: DuelConfig, pcs_dsl: dict[str, str]) -> str | None:
    """Say which players aim at a slot this duel leaves to chance, or None.

    ``pcs_dsl`` maps a linked player strategy's id to its DSL.
    """
    uses = unfixed_slot_uses(config, pcs_dsl)
    if not uses:
        return None
    clauses = [
        f"{format_players(players)} {'targets' if len(players) == 1 else 'target'} {' and '.join(slots)}"
        for players, slots in uses
    ]
    return (
        f"{'; '.join(clauses)}, a slot on the team rather than a player. Players who walk in "
        "together fill the slots in the order they arrive, so that slot can be a different "
        "player each fight. Set a combat order, one player at a time, to fix who is in which slot."
    )


def no_starter_warning(config: DuelConfig) -> str | None:
    """Say which team sizes the duel takes that nobody starts the fight for, or None.

    ``This duel starts nobody with the team with 1 player.``: the words of
    :func:`~bartleby.shared.combat_defaults.choice_notes`, for the duel editor, where a lower
    Min players or a hand-edited file can leave a size with only late steps (BartleBot #337).
    """
    sizes = config.unstarted()
    if not sizes:
        return None
    noun = "player" if sizes == [1] else "players"
    return f"This duel starts nobody with the team with {counts_text(sizes)} {noun}."


def stagger_warnings(
    config: DuelConfig, pcs_dsl: Mapping[str, str], players: int | None = None, *, check: Check = dsl_check
) -> list[str]:
    """What a late step costs its strategies, one line each, or none (epic BartleWorks/BartleBot#337).

    First, one line per player in a late step whose strategy has a ``{K}`` line for a round
    before its own: "P1 joins in round 2, so its {1} line never runs." wizsprinter matches
    ``{K}`` against the duel's round, so that line is dead. Then one line per assignment
    aiming at ``ally(last)`` or ``ally(-N)`` while a late step changes who that is, counting
    only the rounds its own players are in: "P2–P4 target ally(last), which is P2 until
    round 2, then P1." The team sits in the order its steps walk in, and a step of several
    players in whatever order they arrive, so a slot that falls in one is "whichever of
    P1–P3 sat last", or "one of P1–P3". ``ally(0)`` and the other counts from the front name
    the same player as others join behind it, so they get no line.

    *players* is the team the lines are for, ``max_players`` when None: a card's lines are
    for a full team, a run's for the players connected, and a player above that is in no
    line. A team nobody starts the fight for gets none, since the run then walks its first
    step in with the team, and the pre-run check makes it a fault. ``pcs_dsl`` maps a linked
    player strategy's id to its DSL. *check* answers what a DSL names, and a DSL it has no
    answer for yet adds nothing.
    """
    n = config.max_players if players is None else players
    steps = config.entry_steps(n)
    if not any(step.round for step in steps) or not config.starters(n):
        return []
    linked = dict(pcs_dsl)
    lines: list[str] = []
    for step in steps:
        if not step.round:
            continue
        for player in step.players:
            facts = check(config.resolve_dsl_for_player(player, linked) or "")
            missed = [k for k in (facts.rounds if facts is not None else ()) if k < step.round]
            if missed:
                named = name_list([f"{{{k}}}" for k in missed], limit=len(missed))
                noun, verb = ("line", "runs") if len(missed) == 1 else ("lines", "run")
                lines.append(f"P{player} joins in round {step.round}, so its {named} {noun} never {verb}.")
    joins = {player: step.round for step in steps for player in step.players}
    for assignment in config.player_assignments:
        members = sorted(p for p in assignment.players if p in joins)
        if not members:
            continue
        dsl = linked.get(assignment.player_combat_strategy_id, "") if assignment.is_linked else assignment.dsl
        facts = check(dsl or "")
        slots = sorted((slot for slot in facts.ally_slots if slot < 0), reverse=True) if facts is not None else []
        first_in = max(1, min(joins[p] for p in members))
        clauses = [clause for slot in slots if (clause := _slot_clause(steps, slot, first_in))]
        aim = "targets" if len(members) == 1 else "target"
        if clauses:
            lines.append(" ".join(f"{format_players(members)} {aim} {clause}" for clause in clauses))
    return lines


def _slot_name(slot: int) -> str:
    return "ally(last)" if slot == -1 else f"ally({slot})"


def _seat(steps: Sequence[EntryStep], slot: int, round_: int) -> tuple[int, ...]:
    """Who ``ally(slot)``, a count from the back, can be in *round_*: one player, a step's several, or nobody."""
    count = -slot
    for step in reversed([step for step in steps if step.round <= round_]):
        if count <= len(step.players):
            return tuple(sorted(step.players))
        count -= len(step.players)
    return ()


def _seat_text(seat: tuple[int, ...], slot: int) -> str:
    if not seat:
        return "nobody"
    if len(seat) == 1:
        return f"P{seat[0]}"
    if slot == -1:
        return f"whichever of {format_players(list(seat))} sat last"
    return f"one of {format_players(list(seat))}"


def _slot_clause(steps: Sequence[EntryStep], slot: int, first_in: int) -> str | None:
    """ "ally(last), which is P2 until round 2, then P1.", or None when it is one seat from *first_in* on."""
    seats: list[tuple[int, tuple[int, ...]]] = []
    for start in [first_in, *sorted({step.round for step in steps if step.round > first_in})]:
        seat = _seat(steps, slot, start)
        if not seats or seats[-1][1] != seat:
            seats.append((start, seat))
    if len(seats) < 2:
        return None
    until = [f"{_seat_text(seat, slot)} until round {seats[i + 1][0]}" for i, (_start, seat) in enumerate(seats[:-1])]
    return f"{_slot_name(slot)}, which is {', '.join(until)}, then {_seat_text(seats[-1][1], slot)}."


def _duel_health(
    config: DuelConfig,
    pcs_by_id: dict[str, PlayerCombatStrategy],
    validate: Validate = validate_dsl,
    check: Check | None = None,
) -> Health:
    """The duel's health. *check* answers :func:`stagger_warnings`; None leaves them out."""
    if config.is_empty():
        return _EMPTY
    for assignment in config.player_assignments:
        if assignment.player_combat_strategy_id is not None:
            pcs = pcs_by_id.get(assignment.player_combat_strategy_id)
            dsl = pcs.dsl if pcs is not None else ""
        else:
            dsl = assignment.dsl
        error = validate(dsl)
        if error:
            return Health(HealthStatus.INVALID_DSL, error)
    pcs_dsl = {pcs_id: pcs.dsl for pcs_id, pcs in pcs_by_id.items()}
    warning = slot_order_warning(config, pcs_dsl)
    stagger = stagger_warnings(config, pcs_dsl, check=check) if check is not None else []
    if stagger:
        return Health(HealthStatus.STAGGER, "\n".join([warning, *stagger] if warning else stagger))
    if warning:
        return Health(HealthStatus.SLOT_ORDER, warning)
    return _OK


def summarize_duel(
    config: DuelConfig,
    all_pcs: list[PlayerCombatStrategy],
    name: str = "",
    *,
    validate: Validate = validate_dsl,
    check: Check = dsl_check,
    stagger: bool = False,
) -> StrategySummary:
    """Summarize a duel-level config. Pass ``name`` for a named DuelCombatStrategy.

    *validate* decides the health; the default parses whatever it has not seen. *stagger*
    adds :func:`stagger_warnings` to it, answered by *check*: on in a product that walks a
    late step in at its round, as BartleBot does, and off in one that walks everyone in with
    the team, where the lines would be wrong.
    """
    pcs_by_id = {p.id: p for p in all_pcs}
    lines: list[AssignmentLine] = []
    for assignment in config.player_assignments:
        if not assignment.players:
            continue
        players = format_players(assignment.players)
        if assignment.player_combat_strategy_id is not None:
            preset = pcs_by_id.get(assignment.player_combat_strategy_id)
            label = preset.name if preset is not None else "(unknown)"
        else:
            dsl = _truncate(assignment.dsl, _DSL_PREVIEW_CHARS)
            label = dsl or "(default)"
        lines.append(
            AssignmentLine(
                players=players,
                label=label,
                is_linked=assignment.is_linked,
                note=assignment.note,
                slots=tuple(sorted(assignment.players)),
            )
        )
    return StrategySummary(
        name=name,
        description=config.description,
        facets=_duel_facets(config),
        schools=config.school_requirements(pcs_by_id),
        lines=lines,
        health=_duel_health(config, pcs_by_id, validate, check if stagger else None),
        team_order=tuple(config.team_order(config.max_players) or ()),
        slot_schools=tuple(config.slot_schools(pcs_by_id)),
        player_range=(config.min_players, config.max_players),
    )


def summarize_player(pcs: PlayerCombatStrategy, *, validate: Validate = validate_dsl) -> StrategySummary:
    """Summarize a shared Player Combat Strategy preset. *validate* as for :func:`summarize_duel`."""
    dsl = pcs.dsl.strip()
    preview = _truncate(dsl, _DSL_PREVIEW_CHARS) if dsl else "(empty DSL)"
    facets = ["/".join(pcs.schools)] if pcs.schools else []
    lines = [AssignmentLine(players="", label=preview, is_linked=False)]
    if not dsl:
        health = _EMPTY
    else:
        error = validate(dsl)
        health = Health(HealthStatus.INVALID_DSL, error) if error else _OK
    return StrategySummary(
        name=pcs.name,
        description=pcs.description,
        facets=facets,
        lines=lines,
        health=health,
        tags=tuple(pcs.tags),
        slot_schools=(frozenset(pcs.schools),),
    )


def summarize_deck(preset: DeckPreset) -> StrategySummary:
    """Summarize a Deck Preset: the schools it is built for, and how many cards it holds."""
    total = preset.deck.total_cards()
    facets = ["/".join(preset.schools)] if preset.schools else []
    facets.append(f"{total} cards" if total else "empty")
    health = _EMPTY if preset.deck.is_empty() else _OK
    return StrategySummary(
        name=preset.name,
        description=preset.description,
        facets=facets,
        health=health,
        tags=tuple(preset.tags),
        school_names=tuple(preset.schools),
        slot_schools=(frozenset(preset.schools),),
    )
