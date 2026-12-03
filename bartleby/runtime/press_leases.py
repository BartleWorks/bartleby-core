"""A lease for each press the running code makes while holding none.

Core's helpers press, wait for the game and press again inside one call: ``press_until_shown``,
``click_until_gone``, ``port_clients``' re-issues, a dialogue page at a time. A lease taken
around such a call would be held through its waits, and shut out whoever else needs the
client meanwhile (the dialogue watcher, a resize). So the lease is taken at the press itself,
in the few places every press goes through: ``node_helpers.click_window``,
``game_keys.press``, a ``Keycode`` press, and a dialogue page's press. A WizWalker helper that
clicks through the mouse handler itself is handed :func:`leasing_clicks` of the client instead.

A product says how a press is leased by installing a *hold* for the code that runs under it::

    with leasing_presses(lambda client: arbiter.acquire(client, Owner.HOTKEY, detail="press")):
        await run()

Inside, each press takes ``hold(client)`` for itself alone, unless the code making it already
holds a lease on that client (:func:`~bartleby.runtime.arbiter.held_here`): a step that must
read and click under one lease, or a watcher's own lease, takes it around the step and the
presses inside take nothing more. With no hold installed a press takes no lease, as before:
BartleBuddy presses through its leases' own ``input``, and installs none.

The hold lives in a context variable, so it reaches every task started under it, and no
other.
"""

from __future__ import annotations

import contextlib
import contextvars
from collections.abc import Callable, Iterator
from contextlib import AbstractAsyncContextManager

#: Given a client, an async context manager holding a lease on it for one press.
PressHold = Callable[[object], AbstractAsyncContextManager]

_PRESS_HOLD: contextvars.ContextVar[PressHold | None] = contextvars.ContextVar("press_hold", default=None)


@contextlib.contextmanager
def leasing_presses(hold: PressHold) -> Iterator[None]:
    """Lease every press made under this block, and in the tasks started in it, with *hold*."""
    token = _PRESS_HOLD.set(hold)
    try:
        yield
    finally:
        _PRESS_HOLD.reset(token)


def press_hold() -> PressHold | None:
    """The hold installed for the running code, or None."""
    return _PRESS_HOLD.get()


def press_lease(client) -> AbstractAsyncContextManager:
    """A lease on *client* for one press: the installed hold's, or nothing.

    Nothing when no hold is installed, or when the running code already holds a lease on
    *client*. A lease it cannot have raises as the hold's own does: ``LeaseLost`` once taken
    and lost, ``Busy`` for a hold that would not wait.
    """
    from bartleby.runtime.arbiter import held_here  # noqa: PLC0415 - the arbiter's imports lead back here

    hold = _PRESS_HOLD.get()
    if hold is None or held_here(client) is not None:
        return contextlib.nullcontext()
    return hold(client)


def leasing_clicks(client):
    """*client* as a WizWalker helper that clicks through its ``mouse_handler`` should see it.

    WizWalker's scripting helpers (the friends list's ``_cycle_to_online_friends``,
    ``_cycle_friends_list`` and ``_click_on_friend``) click with ``client.mouse_handler``
    directly, never through ``node_helpers.click_window``, and wait for the game between
    clicks. Handed this instead of the client, each ``click`` and ``click_window`` they make
    takes :func:`press_lease` for itself, and their waits hold nothing. Everything else is the
    client's own.
    """
    return _ClickLeasingClient(client)


class _ClickLeasingClient:
    """A client whose mouse handler leases each click; every other attribute is the client's."""

    def __init__(self, client) -> None:
        self._client = client
        self.mouse_handler = _ClickLeasingMouse(client)

    def __getattr__(self, name):
        return getattr(self._client, name)


class _ClickLeasingMouse:
    """``client.mouse_handler``, with ``click`` and ``click_window`` under a press lease each."""

    def __init__(self, client) -> None:
        self._client = client

    @property
    def _mouse(self):
        return self._client.mouse_handler

    def __getattr__(self, name):
        return getattr(self._mouse, name)

    async def __aenter__(self):
        return await self._mouse.__aenter__()

    async def __aexit__(self, *exc):
        return await self._mouse.__aexit__(*exc)

    async def click(self, *args, **kwargs):
        async with press_lease(self._client):
            return await self._mouse.click(*args, **kwargs)

    async def click_window(self, window, **kwargs):
        async with press_lease(self._client):
            return await self._mouse.click_window(window, **kwargs)
