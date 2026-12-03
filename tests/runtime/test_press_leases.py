"""A lease for each press: installed by a product for its run, taken at the press, never through a wait."""

import asyncio
import re
from unittest.mock import AsyncMock, MagicMock

import pytest
from wizwalker import Keycode

import bartleby.runtime.actions.node_helpers as nh
from bartleby.runtime.arbiter import Arbiter, Owner, Preempted, held_here
from bartleby.runtime.clients import game_keys
from bartleby.runtime.game.key_bindings import GameAction
from bartleby.runtime.press_leases import leasing_clicks, leasing_presses, press_hold, press_lease
from tests.conftest import FakeClient

PRESS = "press"


@pytest.fixture
def arbiter():
    return Arbiter()


def _hotkey(arbiter):
    return lambda client: arbiter.acquire(client, Owner.HOTKEY, detail=PRESS)


def _recording(arbiter, client, seen: list):
    """Make *client*'s key and click record who held it as each went out."""

    async def record(*_args, **_kwargs):
        lease = arbiter.holder(client)
        seen.append(None if lease is None else (lease.owner, lease.detail))

    client.send_key = AsyncMock(side_effect=record)
    client.mouse_handler.click_window = AsyncMock(side_effect=record)
    return client


def _window(grayed: bool = False):
    window = MagicMock()
    window.is_control_grayed = AsyncMock(return_value=grayed)
    return window


async def test_with_no_hold_installed_a_press_takes_no_lease(arbiter):
    seen = []
    client = _recording(arbiter, FakeClient(), seen)

    await game_keys.press(client, GameAction.INTERACT)
    await nh.click_window(client, _window())

    assert seen == [None, None]
    assert press_hold() is None


async def test_each_press_takes_the_installed_hold_for_itself_alone(arbiter):
    seen = []
    client = _recording(arbiter, FakeClient(), seen)

    with leasing_presses(_hotkey(arbiter)):
        await game_keys.press(client, GameAction.INTERACT)
        assert arbiter.holder(client) is None, "the lease outlived its press"
        await nh.click_window(client, _window())
        await nh._press_action(client, Keycode.ESC)

    assert seen == [(Owner.HOTKEY, PRESS)] * 3
    assert arbiter.holder(client) is None


async def test_a_grayed_window_is_never_clicked_and_its_lease_is_let_go(arbiter):
    seen = []
    client = _recording(arbiter, FakeClient(), seen)

    with leasing_presses(_hotkey(arbiter)):
        assert not await nh.click_window(client, _window(grayed=True))

    assert seen == []
    assert arbiter.holder(client) is None


async def test_a_press_inside_a_lease_its_code_holds_takes_none_of_its_own(arbiter):
    """A step that reads and clicks under one lease: the presses inside are the step's."""
    seen = []
    client = _recording(arbiter, FakeClient(), seen)

    with leasing_presses(_hotkey(arbiter)):
        async with arbiter.acquire(client, Owner.HOTKEY, detail="deck apply"):
            await game_keys.press(client, GameAction.INTERACT)
            await nh.click_window(client, _window())

    assert seen == [(Owner.HOTKEY, "deck apply")] * 2


async def test_a_press_while_another_task_holds_the_client_waits_its_turn(arbiter):
    """Someone else's lease is not the code's own: the press waits for it, then takes its own."""
    seen = []
    client = _recording(arbiter, FakeClient(), seen)
    holding = asyncio.Event()
    release = asyncio.Event()

    async def other():
        async with arbiter.acquire(client, Owner.HOTKEY, detail="dialogue"):
            holding.set()
            await release.wait()

    task = asyncio.create_task(other())
    await holding.wait()
    with leasing_presses(_hotkey(arbiter)):
        press = asyncio.create_task(game_keys.press(client, GameAction.INTERACT))
        await asyncio.sleep(0.01)
        assert seen == [], "the press went out under another task's lease"
        release.set()
        await press
    await task

    assert seen == [(Owner.HOTKEY, PRESS)]


async def test_the_hold_reaches_tasks_started_under_it_and_no_others(arbiter):
    hold = _hotkey(arbiter)
    with leasing_presses(hold):
        inside = asyncio.create_task(asyncio.sleep(0, result=None))
        assert await asyncio.create_task(_read_hold()) is hold
        await inside
    assert await asyncio.create_task(_read_hold()) is None


async def _read_hold():
    return press_hold()


async def test_press_lease_is_nothing_once_the_code_holds_one(arbiter):
    client = FakeClient()
    with leasing_presses(_hotkey(arbiter)):
        async with press_lease(client):
            assert held_here(client).detail == PRESS
            async with press_lease(client):  # a second would be the same task claiming twice
                assert held_here(client).detail == PRESS


async def test_a_press_preempted_raises_lease_lost_to_its_caller(arbiter):
    client = FakeClient()
    pressing = asyncio.Event()

    async def slow_key(*_args, **_kwargs):
        pressing.set()
        await asyncio.sleep(10)

    client.send_key = AsyncMock(side_effect=slow_key)

    async def node():
        with leasing_presses(_hotkey(arbiter)):
            await game_keys.press(client, GameAction.INTERACT)

    task = asyncio.create_task(node())
    await pressing.wait()
    async with arbiter.acquire(client, Owner.COMBAT):
        with pytest.raises(Preempted):
            await task


async def test_press_until_shown_holds_no_lease_while_it_waits_for_the_game(arbiter, monkeypatch):
    """The point of leasing at the press: between presses the client is free for anyone else."""
    monkeypatch.setattr(nh, "POLL_INTERVAL", 0.005)
    client = FakeClient()
    holders_while_waiting = []
    presses = 0

    async def send_key(*_args, **_kwargs):
        nonlocal presses
        presses += 1

    async def is_shown():
        holders_while_waiting.append(arbiter.holder(client))
        return presses >= 2

    client.send_key = AsyncMock(side_effect=send_key)
    with leasing_presses(_hotkey(arbiter)):
        assert await nh.press_until_shown(client, GameAction.INTERACT, is_shown, interval=0.02, timeout=2)

    assert presses == 2
    assert holders_while_waiting and all(h is None for h in holders_while_waiting)


@pytest.fixture
def open_dialogue(monkeypatch):
    """A dialogue that stays open, with the page settle shortened."""

    async def visible(_client, path):
        return path == nh.ADVANCE_DIALOG_PATH

    monkeypatch.setattr(nh, "is_visible_by_path", visible)
    monkeypatch.setattr(nh, "DIALOG_PAGE_SETTLE", 0.01)


async def test_a_dialogue_page_is_pressed_under_the_installed_hold(arbiter, open_dialogue):
    seen = []
    client = _recording(arbiter, FakeClient(), seen)

    with leasing_presses(_hotkey(arbiter)):
        assert await nh.advance_dialog_once(client)

    assert seen == [(Owner.HOTKEY, PRESS)]


async def test_a_nodes_dialogue_page_never_waits_on_the_watcher_holding_its_lease(arbiter, open_dialogue):
    """The watcher takes its lease and then the page's lock, so a node's page takes them in that order too.

    Taken the other way round, the node would hold the lock waiting for the lease while the
    watcher held the lease waiting for the lock.
    """
    client = FakeClient()
    has_lease = asyncio.Event()

    async def watcher():
        async with arbiter.acquire(client, Owner.HOTKEY, detail="dialogue"):
            has_lease.set()
            await asyncio.sleep(0.05)  # the node's page starts meanwhile
            await nh.advance_dialog_once(client)

    async def node():
        with leasing_presses(_hotkey(arbiter)):
            await nh.advance_dialog_once(client)

    watching = asyncio.create_task(watcher())
    await has_lease.wait()
    await asyncio.wait_for(asyncio.gather(watching, node()), timeout=2)
    assert client.send_key.await_count == 2


def _recording_clicks(arbiter, client, seen: list):
    """Make *client*'s mouse clicks, by point and by window, record who held it as each went out."""
    _recording(arbiter, client, seen)
    client.mouse_handler.click = client.mouse_handler.click_window
    return client


async def test_a_click_through_leasing_clicks_takes_the_hold_for_itself_alone(arbiter):
    """WizWalker's helpers click through the mouse handler, never through click_window."""
    seen = []
    client = _recording_clicks(arbiter, FakeClient(), seen)
    clicking = leasing_clicks(client)

    with leasing_presses(_hotkey(arbiter)):
        await clicking.mouse_handler.click(10, 20)
        assert arbiter.holder(client) is None, "the lease outlived its click"
        await clicking.mouse_handler.click_window(_window())

    assert seen == [(Owner.HOTKEY, PRESS)] * 2


async def test_leasing_clicks_is_the_client_in_everything_but_its_clicks(arbiter):
    client = FakeClient()
    clicking = leasing_clicks(client)

    assert clicking.root_window is client.root_window
    assert clicking.window_handle == client.window_handle
    assert clicking.mouse_handler.set_mouse_position is client.mouse_handler.set_mouse_position


async def test_leasing_clicks_takes_none_of_its_own_inside_a_lease_its_code_holds(arbiter):
    seen = []
    client = _recording_clicks(arbiter, FakeClient(), seen)

    with leasing_presses(_hotkey(arbiter)):
        async with arbiter.acquire(client, Owner.HOTKEY, detail="group"):
            await leasing_clicks(client).mouse_handler.click(10, 20)

    assert seen == [(Owner.HOTKEY, "group")]


@pytest.fixture
def friends_list(monkeypatch):
    """WizWalker's friends-list helpers as stand-ins that click as the real ones do."""
    from wizwalker.extensions.scripting import utils

    async def cycle_to_online(client, _friends_window):
        await client.mouse_handler.click_window(_window())

    async def cycle_friends_list(client, right_button, *_args):
        await client.mouse_handler.click_window(right_button)
        return object(), 0

    async def click_on_friend(client, _friends_list, _index):
        await client.mouse_handler.click(10, 20)

    async def named_window(_parent, name, retries=4):
        window = MagicMock()
        text = {"listFriends": "<icon>x</icon>Alice StormBlade", "PageNumber": "1/1"}.get(name, "")
        window.maybe_text = AsyncMock(return_value=text)
        return window

    monkeypatch.setattr(utils, "_cycle_to_online_friends", cycle_to_online)
    monkeypatch.setattr(utils, "_cycle_friends_list", cycle_friends_list)
    monkeypatch.setattr(utils, "_click_on_friend", click_on_friend)
    monkeypatch.setattr(utils, "_maybe_get_named_window", named_window)
    monkeypatch.setattr(utils, "_maybe_get_window_at_path", AsyncMock(return_value=MagicMock()))
    monkeypatch.setattr(utils, "_friend_list_entry", re.compile(r"<icon>.*?</icon>(?P<name>[^<]+)"))
    monkeypatch.setattr(nh, "open_friends_list", AsyncMock(return_value=MagicMock()))


async def test_listing_online_friends_leases_its_click_in_wizwalker(arbiter, friends_list):
    seen = []
    client = _recording_clicks(arbiter, FakeClient(), seen)

    with leasing_presses(_hotkey(arbiter)):
        assert await nh.list_online_friends(client) == ["Alice StormBlade"]

    assert seen == [(Owner.HOTKEY, PRESS)]


async def test_opening_a_friends_profile_leases_each_click_in_wizwalker_and_none_of_its_waits(
    arbiter, friends_list, monkeypatch
):
    """The page turns and the click on the friend's row went out under no lease (epic #301)."""
    seen = []
    client = _recording_clicks(arbiter, FakeClient(), seen)
    holders = []

    from wizwalker.extensions.scripting import utils

    for name in ("_cycle_to_online_friends", "_cycle_friends_list", "_click_on_friend"):
        helper = getattr(utils, name)

        async def watched(clicking, *args, _helper=helper):
            result = await _helper(clicking, *args)
            holders.append(arbiter.holder(client))  # the game's wait after the click
            return result

        monkeypatch.setattr(utils, name, watched)

    with leasing_presses(_hotkey(arbiter)):
        await nh.open_friend_profile(client, "alice stormblade")

    assert seen == [(Owner.HOTKEY, PRESS)] * 3
    assert holders == [None] * 3, "a lease was held through the game's wait after a click"
