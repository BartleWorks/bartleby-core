"""Unit tests for wizard name detection and caching."""

import asyncio
import logging
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from wizwalker.errors import HookNotReady, MemoryInvalidated, MemoryReadError

import bartleby.runtime.actions.node_helpers as nh
import bartleby.runtime.game.wizard_names as wn
from tests.conftest import FakeClient


@pytest.fixture(autouse=True)
def _clear_cache():
    """The name cache is module-level state, so it must not leak between tests."""
    wn.clear_cache()
    yield
    wn.clear_cache()


@pytest.fixture(autouse=True)
def _character_page(monkeypatch):
    """The character page, a page of the spellbook: C toggles it, so it shows after an odd number of presses."""

    async def page_open(client) -> bool:
        return client.send_key.await_count % 2 == 1

    monkeypatch.setattr(nh, "is_spellbook_open", page_open)
    monkeypatch.setattr(nh, "POLL_INTERVAL", 0.005)


def _title_window(text: str | None) -> MagicMock:
    """Build a TitleScroll window whose single child carries `text`."""
    child = MagicMock()
    child.maybe_text = AsyncMock(return_value=text)
    window = MagicMock()
    window.children = AsyncMock(return_value=[child])
    return window


def _client_with_title(text: str | None) -> FakeClient:
    c = FakeClient()
    c.root_window.get_windows_with_name = AsyncMock(return_value=[_title_window(text)])
    return c


def _client_without_page() -> FakeClient:
    c = FakeClient()
    c.root_window.get_windows_with_name = AsyncMock(return_value=[])
    return c


# ---------------------------------------------------------------------------
# Markup stripping
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("<Color;255,255,255>Wolf Deathblade</Color>", "Wolf Deathblade"),
        ("<center>Iridian Spellthief</center>", "Iridian Spellthief"),
        ("Plain Name", "Plain Name"),
        ("<Color;FFFFFFFF>  Spaced   Out  </Color>", "Spaced Out"),
        ("", ""),
        (None, ""),
    ],
)
def test_strip_markup(raw, expected):
    assert wn.strip_markup(raw) == expected


def test_strip_markup_handles_attribute_changes():
    """A fixed [8:-9] slice (as Deimos uses) breaks when the tag length changes."""
    assert wn.strip_markup("<Color;12,34,56;extra>Name Here</Color>") == "Name Here"


# ---------------------------------------------------------------------------
# detect_wizard_name
# ---------------------------------------------------------------------------


async def test_detect_reads_and_cleans_the_title():
    client = _client_with_title("<Color;FFFFFFFF>Wolf Deathblade</Color>")

    with patch.object(wn, "CHARACTER_PAGE_SETTLE", 0):
        assert await wn.detect_wizard_name(client) == "Wolf Deathblade"


async def test_detect_closes_the_character_page():
    """Two C presses: one to open, one to close."""
    client = _client_with_title("Wolf Deathblade")

    with patch.object(wn, "CHARACTER_PAGE_SETTLE", 0):
        await wn.detect_wizard_name(client)

    assert client.send_key.await_count == 2


async def test_detect_closes_the_page_even_when_reading_fails():
    """Leaving the character page open would obscure the HUD for every later node."""
    client = _client_without_page()

    with patch.object(wn, "CHARACTER_PAGE_SETTLE", 0), patch.object(wn, "TRIGGER_TIMEOUT", 0.01):
        assert await wn.detect_wizard_name(client) is None

    assert client.send_key.await_count == 2


async def test_detect_returns_none_when_the_page_never_appears():
    client = _client_without_page()

    with patch.object(wn, "CHARACTER_PAGE_SETTLE", 0), patch.object(wn, "TRIGGER_TIMEOUT", 0.01):
        assert await wn.detect_wizard_name(client) is None


async def test_detect_returns_none_on_empty_title():
    client = _client_with_title("")

    with patch.object(wn, "CHARACTER_PAGE_SETTLE", 0), patch.object(wn, "TRIGGER_TIMEOUT", 0.01):
        assert await wn.detect_wizard_name(client) is None


async def test_detect_never_raises_on_a_broken_client():
    client = FakeClient()
    client.send_key = AsyncMock(side_effect=RuntimeError("client is gone"))

    assert await wn.detect_wizard_name(client) is None


class _DroppingPage:
    """The character page behind C, losing the first `dropped` presses; `open_` is where it starts."""

    def __init__(self, *, dropped: int = 0, open_: bool = False):
        self.dropped, self.open = dropped, open_
        self.presses = 0

    async def send_key(self, _key, _seconds=0) -> None:
        self.presses += 1
        if self.dropped:
            self.dropped -= 1
        else:
            self.open = not self.open

    async def page_open(self, _client) -> bool:
        return self.open


def _client_on(page: _DroppingPage, monkeypatch, title: str | None = "Wolf Deathblade") -> FakeClient:
    client = _client_with_title(title)
    client.send_key = AsyncMock(side_effect=page.send_key)
    monkeypatch.setattr(nh, "is_spellbook_open", page.page_open)
    monkeypatch.setattr(wn, "CHARACTER_PAGE_SETTLE", 0)
    monkeypatch.setattr(wn, "RESEND_INTERVAL", 0.02)
    return client


async def test_detect_presses_a_dropped_open_again(monkeypatch):
    page = _DroppingPage(dropped=1)
    client = _client_on(page, monkeypatch)

    assert await wn.detect_wizard_name(client) == "Wolf Deathblade"
    assert page.presses == 3, "the dropped open, the open, the close"
    assert page.open is False


async def test_a_page_that_never_opened_is_not_pressed_open_by_the_close(monkeypatch):
    """C is a toggle: the unconditional close press once opened a page whose open was dropped, over the HUD."""
    page = _DroppingPage(dropped=1)
    client = _client_on(page, monkeypatch)
    # One open press in the whole wait, and it is dropped.
    monkeypatch.setattr(wn, "TRIGGER_TIMEOUT", 0.01)

    assert await wn.detect_wizard_name(client) is None
    assert page.presses == 1
    assert page.open is False


async def test_a_spellbook_open_on_another_page_is_closed_first(monkeypatch):
    """What C does on another spellbook page was never established, so the book is shut first."""
    page = _DroppingPage(open_=True)
    client = _client_on(page, monkeypatch)
    closed: list = []

    async def close_spellbook(c) -> bool:
        closed.append(c)
        page.open = False
        return True

    monkeypatch.setattr(nh, "close_spellbook", close_spellbook)

    assert await wn.detect_wizard_name(client) == "Wolf Deathblade"
    assert closed == [client]
    assert page.presses == 2
    assert page.open is False


# ---------------------------------------------------------------------------
# Cache
# ---------------------------------------------------------------------------


async def test_resolve_names_detects_once_and_caches():
    client = _client_with_title("Wolf Deathblade")

    with patch.object(wn, "CHARACTER_PAGE_SETTLE", 0):
        first = await wn.resolve_names([client])
        second = await wn.resolve_names([client])

    assert first == ["Wolf Deathblade"]
    assert second == ["Wolf Deathblade"]
    # Detection ran only for the first call (2 keypresses, not 4).
    assert client.send_key.await_count == 2


async def test_resolve_names_keeps_positional_alignment_with_unknowns():
    known = _client_with_title("Wolf Deathblade")
    unknown = _client_without_page()

    with patch.object(wn, "CHARACTER_PAGE_SETTLE", 0), patch.object(wn, "TRIGGER_TIMEOUT", 0.01):
        names = await wn.resolve_names([known, unknown])

    assert names == ["Wolf Deathblade", None]


async def test_resolve_names_detects_concurrently():
    """Every client must reach the page read before any of them finishes.

    The barrier only releases once all three arrive, so a sequential implementation
    deadlocks here and trips the timeout rather than quietly costing three settles.
    """
    barrier = asyncio.Barrier(3)

    def _barriered_client() -> FakeClient:
        c = FakeClient()

        async def _get_windows(_name):
            await barrier.wait()
            return [_title_window("Wolf Deathblade")]

        c.root_window.get_windows_with_name = AsyncMock(side_effect=_get_windows)
        return c

    clients = [_barriered_client() for _ in range(3)]

    with patch.object(wn, "CHARACTER_PAGE_SETTLE", 0):
        names = await asyncio.wait_for(wn.resolve_names(clients), timeout=5)

    assert names == ["Wolf Deathblade"] * 3


async def test_resolve_names_only_detects_the_uncached_clients():
    cached = _client_with_title("Wolf Deathblade")
    with patch.object(wn, "CHARACTER_PAGE_SETTLE", 0):
        await wn.resolve_names([cached])

    fresh = _client_with_title("Iridian Spellthief")
    with patch.object(wn, "CHARACTER_PAGE_SETTLE", 0):
        names = await wn.resolve_names([cached, fresh])

    assert names == ["Wolf Deathblade", "Iridian Spellthief"]
    # The cached client was not re-opened: still just its original two keypresses.
    assert cached.send_key.await_count == 2
    assert fresh.send_key.await_count == 2


async def test_a_relaunched_client_is_redetected():
    """A recovered client has a new window handle, so its name is confirmed afresh."""
    original = _client_with_title("Wolf Deathblade")
    with patch.object(wn, "CHARACTER_PAGE_SETTLE", 0):
        await wn.resolve_names([original])

    relaunched = _client_with_title("Wolf Deathblade")
    assert wn.cached_name(relaunched) is None

    with patch.object(wn, "CHARACTER_PAGE_SETTLE", 0):
        assert await wn.resolve_names([relaunched]) == ["Wolf Deathblade"]
    assert relaunched.send_key.await_count == 2


def test_remember_ignores_empty_names():
    client = FakeClient()
    wn.remember(client, "")
    assert wn.cached_name(client) is None


# ---------------------------------------------------------------------------
# memory route
# ---------------------------------------------------------------------------

# "Luke SkullHunter" in the shipped tables — synthetic, see CLAUDE.md "No real player data".
LUKE_KEYS = 56900648
LUKE = "Luke SkullHunter"


def _behavior(name: str, name_keys: int = LUKE_KEYS, gender: int = 1) -> MagicMock:
    """A behavior instance reporting `name` and carrying packed name keys."""
    behavior = MagicMock()
    behavior.behavior_name = AsyncMock(return_value=name)
    behavior.read_value_from_offset = AsyncMock(
        side_effect=lambda offset, _p: {wn.NAME_KEYS_OFFSET: name_keys, wn.GENDER_OFFSET: gender}[offset]
    )
    return behavior


def _client_with_name_behavior(*behaviors: MagicMock) -> FakeClient:
    client = FakeClient()
    client.client_object.inactive_behaviors = AsyncMock(return_value=list(behaviors))
    return client


async def test_reads_the_name_from_memory():
    client = _client_with_name_behavior(_behavior("WizPlayerNameBehavior"))
    assert await wn.read_name_from_memory(client) == LUKE


async def test_finds_the_behavior_among_many():
    """A real client lists ~38 behaviors; only the name one should be picked."""
    client = _client_with_name_behavior(
        _behavior("AnimationBehavior"),
        _behavior("PetOwnerBehavior"),
        _behavior("WizPlayerNameBehavior"),
    )
    assert await wn.read_name_from_memory(client) == LUKE


async def test_ignores_the_pet_name_behavior():
    """ClientPetNameBehavior inherits m_nameKeys at the same offset."""
    client = _client_with_name_behavior(_behavior("PetNameBehavior", name_keys=64109768))
    assert await wn.read_name_from_memory(client) is None


async def test_prefers_the_wizard_behavior_over_a_pet_one():
    client = _client_with_name_behavior(
        _behavior("PetNameBehavior", name_keys=64109768),
        _behavior("WizPlayerNameBehavior"),
    )
    assert await wn.read_name_from_memory(client) == LUKE


async def test_returns_none_when_there_is_no_name_behavior():
    assert await wn.read_name_from_memory(FakeClient()) is None


async def test_returns_none_when_the_behavior_list_fails():
    client = FakeClient()
    client.client_object.inactive_behaviors = AsyncMock(side_effect=RuntimeError("boom"))
    assert await wn.read_name_from_memory(client) is None


async def test_returns_none_when_a_field_read_fails():
    behavior = _behavior("WizPlayerNameBehavior")
    behavior.read_value_from_offset = AsyncMock(side_effect=RuntimeError("boom"))
    assert await wn.read_name_from_memory(_client_with_name_behavior(behavior)) is None


async def test_returns_none_when_the_tables_cannot_resolve_the_keys():
    """A name added by the game but missing from the shipped snapshot."""
    client = _client_with_name_behavior(_behavior("WizPlayerNameBehavior", name_keys=0x03FF01FF))
    assert await wn.read_name_from_memory(client) is None


async def test_gender_is_read_and_passed_through():
    """m_eGender is 0 for female, and the female table has different first names."""
    male = _client_with_name_behavior(_behavior("WizPlayerNameBehavior", gender=1))
    female = _client_with_name_behavior(_behavior("WizPlayerNameBehavior", gender=0))
    assert await wn.read_name_from_memory(male) != await wn.read_name_from_memory(female)


# ---------------------------------------------------------------------------
# resolution order
# ---------------------------------------------------------------------------


async def test_memory_route_avoids_the_character_page_entirely():
    client = _client_with_name_behavior(_behavior("WizPlayerNameBehavior"))
    with patch.object(wn, "CHARACTER_PAGE_SETTLE", 0):
        assert await wn.resolve_names([client]) == [LUKE]
    assert client.send_key.await_count == 0, "no keypresses when memory answers"


async def test_falls_back_to_the_character_page_when_memory_cannot_resolve():
    client = _client_with_title("Wolf Deathblade")
    client.client_object.inactive_behaviors = AsyncMock(
        return_value=[_behavior("WizPlayerNameBehavior", name_keys=0x03FF01FF)]
    )
    with patch.object(wn, "CHARACTER_PAGE_SETTLE", 0):
        assert await wn.resolve_names([client]) == ["Wolf Deathblade"]
    assert client.send_key.await_count == 2, "the keypress route still runs when tables are stale"


async def test_cache_beats_both_routes():
    client = _client_with_name_behavior(_behavior("WizPlayerNameBehavior"))
    with patch.object(wn, "CHARACTER_PAGE_SETTLE", 0):
        await wn.resolve_names([client])
        client.client_object.inactive_behaviors = AsyncMock(side_effect=AssertionError("should not re-read"))
        assert await wn.resolve_names([client]) == [LUKE]


async def test_mixed_fleet_uses_the_cheapest_route_per_client():
    from_memory = _client_with_name_behavior(_behavior("WizPlayerNameBehavior"))
    from_page = _client_with_title("Wolf Deathblade")
    with patch.object(wn, "CHARACTER_PAGE_SETTLE", 0):
        assert await wn.resolve_names([from_memory, from_page]) == [LUKE, "Wolf Deathblade"]
    assert from_memory.send_key.await_count == 0
    assert from_page.send_key.await_count == 2


async def test_a_memory_read_name_is_cached_with_its_character_id():
    client = _client_with_name_behavior(_behavior("WizPlayerNameBehavior"))
    _set_character_id(client, 111)
    with patch.object(wn, "CHARACTER_PAGE_SETTLE", 0):
        await wn.resolve_names([client])
    assert wn.cached_character_id(client) == 111, "so the next character switch is detectable"


# ---------------------------------------------------------------------------
# character switch detection
# ---------------------------------------------------------------------------


def _set_character_id(client: FakeClient, character_id: int) -> None:
    client.client_object.read_value_from_offset = AsyncMock(return_value=character_id)


async def test_read_character_id_returns_the_value():
    client = FakeClient()
    _set_character_id(client, 12345)
    assert await wn.read_character_id(client) == 12345


async def test_read_character_id_survives_a_failed_read():
    client = FakeClient()
    client.client_object.read_value_from_offset = AsyncMock(side_effect=RuntimeError("boom"))
    assert await wn.read_character_id(client) == wn.NO_CHARACTER


async def test_switching_character_drops_the_cached_name():
    client = FakeClient()
    _set_character_id(client, 111)
    wn.remember(client, "Wolf Deathblade", 111)

    _set_character_id(client, 222)
    assert await wn.refresh_identity(client) == 222
    assert wn.cached_name(client) is None, "the name belonged to the previous character"


async def test_staying_on_the_same_character_keeps_the_cached_name():
    client = FakeClient()
    _set_character_id(client, 111)
    wn.remember(client, "Wolf Deathblade", 111)

    await wn.refresh_identity(client)
    assert wn.cached_name(client) == "Wolf Deathblade"


async def test_character_select_does_not_drop_the_cached_name():
    """A zero id means character select or mid-login, not a switch to a different wizard."""
    client = FakeClient()
    _set_character_id(client, 111)
    wn.remember(client, "Wolf Deathblade", 111)

    _set_character_id(client, wn.NO_CHARACTER)
    assert await wn.refresh_identity(client) == wn.NO_CHARACTER
    assert wn.cached_name(client) == "Wolf Deathblade"


async def test_an_unreadable_id_does_not_drop_the_cached_name():
    """A loading screen must not throw away a good name once per client-loop cycle."""
    client = FakeClient()
    _set_character_id(client, 111)
    wn.remember(client, "Wolf Deathblade", 111)

    client.client_object.read_value_from_offset = AsyncMock(side_effect=RuntimeError("boom"))
    await wn.refresh_identity(client)
    assert wn.cached_name(client) == "Wolf Deathblade"


async def test_a_name_cached_without_an_id_adopts_the_live_one():
    """capture_from_combat has no id to give; that must not read as a switch."""
    client = FakeClient()
    _set_character_id(client, 111)
    wn.remember(client, "Wolf Deathblade")  # no character_id
    assert wn.cached_character_id(client) == wn.NO_CHARACTER

    await wn.refresh_identity(client)
    assert wn.cached_name(client) == "Wolf Deathblade"
    assert wn.cached_character_id(client) == 111, "adopting the id makes the next switch detectable"


async def test_adopted_id_makes_the_following_switch_detectable():
    client = FakeClient()
    _set_character_id(client, 111)
    wn.remember(client, "Wolf Deathblade")
    await wn.refresh_identity(client)

    _set_character_id(client, 222)
    await wn.refresh_identity(client)
    assert wn.cached_name(client) is None


async def test_refresh_identity_on_an_uncached_client_is_harmless():
    client = FakeClient()
    _set_character_id(client, 111)
    assert await wn.refresh_identity(client) == 111
    assert wn.cached_name(client) is None


async def test_refresh_identities_is_positionally_aligned():
    a, b = FakeClient(), FakeClient()
    _set_character_id(a, 111)
    _set_character_id(b, 222)
    assert await wn.refresh_identities([a, b]) == [111, 222]


async def test_resolve_names_redetects_after_a_character_switch():
    """The whole point: a switch must not be answered from a cache naming the old wizard."""
    client = _client_with_title("Wolf Deathblade")
    _set_character_id(client, 111)
    with patch.object(wn, "CHARACTER_PAGE_SETTLE", 0):
        assert await wn.resolve_names([client]) == ["Wolf Deathblade"]
    assert client.send_key.await_count == 2

    client.root_window.get_windows_with_name = AsyncMock(return_value=[_title_window("Fire Stormblade")])
    _set_character_id(client, 222)
    with patch.object(wn, "CHARACTER_PAGE_SETTLE", 0):
        assert await wn.resolve_names([client]) == ["Fire Stormblade"]
    assert client.send_key.await_count == 4, "the switch forced a fresh character-page read"


async def test_resolve_names_records_the_character_id_it_detected():
    client = _client_with_title("Wolf Deathblade")
    _set_character_id(client, 111)
    with patch.object(wn, "CHARACTER_PAGE_SETTLE", 0):
        await wn.resolve_names([client])
    assert wn.cached_character_id(client) == 111


async def test_resolve_names_still_caches_across_calls_on_one_character():
    client = _client_with_title("Wolf Deathblade")
    _set_character_id(client, 111)
    with patch.object(wn, "CHARACTER_PAGE_SETTLE", 0):
        await wn.resolve_names([client])
        await wn.resolve_names([client])
    assert client.send_key.await_count == 2, "no re-detection while the character is unchanged"


# ---------------------------------------------------------------------------
# capture_from_combat
# ---------------------------------------------------------------------------


def _member(*, is_client: bool, name: str) -> MagicMock:
    m = MagicMock()
    m.is_client = AsyncMock(return_value=is_client)
    m.name = AsyncMock(return_value=name)
    return m


def _handler_with(members=None, *, side_effect=None):
    """Patch the CombatHandler capture_from_combat builds, to one answering *members*.

    The handler is patched where wizard_names looks it up, never set on the client: a
    client has no combat handler, and a FakeClient that had one hid exactly that (#6).
    """
    handler = MagicMock()
    handler.get_members = AsyncMock(return_value=members or [], side_effect=side_effect)
    return patch.object(wn, "CombatHandler", return_value=handler)


async def test_capture_from_combat_picks_the_local_player():
    client = FakeClient()
    members = [
        _member(is_client=False, name="Some Enemy"),
        _member(is_client=True, name="<Color;FFFFFFFF>Wolf Deathblade</Color>"),
    ]

    with _handler_with(members) as build:
        assert await wn.capture_from_combat(client) == "Wolf Deathblade"
    build.assert_called_once_with(client)


async def test_capture_from_combat_answers_none_for_an_empty_nameplate():
    with _handler_with([_member(is_client=True, name="<Color;FFFFFFFF></Color>")]):
        assert await wn.capture_from_combat(FakeClient()) is None


async def test_capture_from_combat_returns_none_outside_combat(caplog):
    """wizwalker's own handler, on a client with no combatant windows: None, and nothing logged."""
    client = FakeClient()
    client.root_window.get_windows_with_name = AsyncMock(return_value=[])

    with caplog.at_level(logging.DEBUG, logger=wn.__name__):
        assert await wn.capture_from_combat(client) is None
    assert caplog.records == []


@pytest.mark.parametrize(
    "error",
    [
        MemoryInvalidated("This combat member is no longer valid"),
        MemoryReadError(0x1000),
        HookNotReady("Root window"),
        ValueError("Couldn't find name child"),
    ],
    ids=["invalidated", "read-error", "hook-not-ready", "no-name-window"],
)
async def test_capture_from_combat_logs_an_expected_failure_at_debug(error, caplog):
    member = _member(is_client=True, name="unused")
    member.name.side_effect = error

    with _handler_with([member]), caplog.at_level(logging.DEBUG, logger=wn.__name__):
        assert await wn.capture_from_combat(FakeClient()) is None
    assert [r.levelno for r in caplog.records] == [logging.DEBUG]


async def test_capture_from_combat_warns_of_an_unexpected_failure_and_never_raises(caplog):
    with (
        _handler_with(side_effect=AttributeError("'Client' object has no attribute 'combat_handler'")),
        caplog.at_level(logging.DEBUG, logger=wn.__name__),
    ):
        assert await wn.capture_from_combat(FakeClient()) is None
    [record] = caplog.records
    assert record.levelno == logging.WARNING
    assert record.exc_info is not None and record.exc_info[0] is AttributeError
