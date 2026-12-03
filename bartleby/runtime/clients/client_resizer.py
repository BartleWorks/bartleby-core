"""Changing the size of a running client: the lease, the two config nodes, the apply, and giving back.

``docs/WINDOW_SIZING.md``, "Resizing a running client", has the recipe and what was measured.
wizwalker's ``client.video_manager`` holds the apply, and this holds everything that decides
when one may happen:

**Latest target only.** :meth:`ClientResizer.resize` only says what size a client should be. One
worker per client waits out any lease it can't preempt, and reads the target at the last
moment, so targets sent during a wait run only the last. A fight is not waited out: the tiles
have already changed shape, so a wait would leave a game cut off for the whole fight.

**Nor is a loading screen.** Every step of a resize needs only the process: the nodes, the
video manager and its byte. ``is_loading`` was the one read that needed the root window hook,
and it can't see the load-in from character select at all. A resize asked for during the
load-in after Play applied in game, at the right HUD scale, which is what lets a product resize
a game before it is hooked. One during a zone's loading screen has not been seen to apply yet;
if the game holds its apply back there, ``RESIZE_APPLY_TIMEOUT`` takes the byte back as for any
byte that never clears.

**A lease, below hotkeys.** It writes memory, so it holds ``Owner.DISPLAY``: movement and the
quester are preempted and resume from their own state, and a hotkey, combat or recovery goes
first. Finding the nodes is reads alone, a millisecond or two by the static route and seconds by
the heap scan it falls back to (:func:`find_config_nodes`), so it happens before the lease, and a
follower walks through it.

**An apply can't be recalled.** The writes and the wait for the byte run as one task of their own
that no cancel reaches, so Stop all can't land between the UI size and the byte, and whoever
embeds the window hears how it ended, as the game has taken it out of its tile by then. Stop all
before that task starts simply ends the resize.

**Any failure means today's behavior.** One warning, the client keeps its last size, and nothing
more is tried on it until :meth:`ClientResizer.forget` and it is hooked again, or, for one asked
of before its hook, :meth:`ClientResizer.clear_failure` as it is hooked. Finding no node pair is
a failure only once the scan is sure: a pass that skipped a region the game changed under it is
made once more first (:func:`find_config_nodes`).

**Except behind a secure screen.** A lock's PIN prompt, Ctrl+Alt+Del or a UAC prompt held past
``RESIZE_APPLY_TIMEOUT`` takes the device away from every game, so the byte is taken back as
for any other, but nothing about the client is wrong (core #44). Taken back while the input
desktop is not ours (:mod:`~bartleby.runtime.clients.input_desktop`), the target is kept and
asked for once more when the screen is ours again, with no lease held while it waits. A
second take-back for that same target is a failure as any other.

**Giving back is to the user's size.** A client goes back to the size it was first measured at,
or, launched at its tile's size to spare it a resize, to the size it would have launched at,
which the product names with :meth:`ClientResizer.give_back_to`, resized since or not.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import logging
import struct
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from wizwalker.constants import Primitive
from wizwalker.errors import WizWalkerMemoryError

from bartleby.runtime import run_trace
from bartleby.runtime.arbiter import Arbiter, Owner, Preempted, Revoked, client_key
from bartleby.runtime.clients import heap_scan, input_desktop, static_routes
from bartleby.runtime.game.game_sizing import ui_size_for
from bartleby.runtime.launcher import launch_profile
from bartleby.runtime.timing import (
    RESIZE_APPLY_POLL,
    RESIZE_APPLY_TIMEOUT,
    RESIZE_GIVE_BACK_TIMEOUT,
    RESIZE_SECURE_SCREEN_POLL,
)

logger = logging.getLogger(__name__)

# A config node's fields, from BartleBot's tools/probe_runtime_resize.py, RESULTS (2026-11-01).
NODE_INT, NODE_STRING, NODE_PARENT, NODE_TYPE, NODE_MARK, NODE_NAME = 0x14, 0x18, 0x38, 0x44, 0x45, 0x50
# What +0x44 holds on a node: a string, an int or a float. Anything else is no node.
NODE_TYPES = frozenset({0x00, 0x02, 0x08})

_UI_SIZE = b"UISize"
_RESOLUTION = b"Resolution"

#: Called with a client and the size it measures at, each time an apply has ended, however it did.
Resized = Callable[[object, tuple[int, int]], None]


class _Refused(Exception):
    """An apply did not end at the size asked for."""


class _BehindSecureScreen(Exception):
    """The byte was taken back while a secure screen had the input desktop: the size is asked for again later."""


@dataclass(frozen=True)
class ConfigNodes:
    """The two live config nodes of one client, by address."""

    ui_size: int
    resolution: int


@dataclass(frozen=True)
class _Node:
    address: int
    marked: bool
    has_string: bool
    parent: int


async def _nodes_at(reader, hits: list[int]) -> list[_Node]:
    """The config nodes among a scan's *hits* for a name: a check of the object around each."""
    module = reader.process.process_base
    found = []
    for hit in hits:
        try:
            raw = await reader.read_bytes(hit - NODE_NAME, NODE_NAME)
        except WizWalkerMemoryError:  # the name was only some other string, near the end of a region
            continue
        vtable = struct.unpack_from("<Q", raw)[0]
        in_module = module.lpBaseOfDll <= vtable < module.lpBaseOfDll + module.SizeOfImage
        if in_module and raw[NODE_TYPE] in NODE_TYPES and raw[NODE_MARK] <= 1:
            found.append(
                _Node(
                    hit - NODE_NAME,
                    marked=raw[NODE_MARK] == 1,
                    has_string=struct.unpack_from("<Q", raw, NODE_STRING)[0] != 0,
                    parent=struct.unpack_from("<Q", raw, NODE_PARENT)[0],
                )
            )
    return found


async def find_config_nodes(
    reader, *, priority: heap_scan.Priority | Callable[[], heap_scan.Priority] = heap_scan.Priority.URGENT
) -> ConfigNodes | None:
    """The client's live UISize and Resolution nodes, or None without exactly one of each.

    Each name has several nodes, and the count moves. The live UISize is the one marked at
    +0x45 with a pointer at +0x18. Its parent is the user's settings, so the live Resolution is
    the one with a pointer under that parent: the other parent holds the defaults, and the
    second class's copies, some of them marked, hold no pointer.

    The static route comes first: from the config object's slot to the user's group of
    VideoSettings, whose two children are checked as the heap's are, and their parent must be
    that group (:func:`config_nodes_at`). A millisecond or two. Any miss falls back to the heap
    (``static_routes.follow``).

    There both names are found in one pass over the process, urgent by default, since a player
    waits on it (``heap_scan``); *priority* may be a callable, asked before each pass. A pass
    that skipped a region the game changed under it, and found no single pair, is made once
    more after ``HEAP_SCAN_RETRY_DELAY`` (``heap_scan.lookup``), so a client still settling after
    its hook does not cost the resizer that client.
    """
    nodes = await static_routes.follow(reader, static_routes.CONFIG, config_nodes_at)
    if nodes is not None:
        return nodes
    return await heap_scan.lookup(
        reader,
        _UI_SIZE + b"\x00",
        _RESOLUTION + b"\x00",
        priority=priority,
        usable=functools.partial(_live_pair, reader),
        caller="resize.config_nodes",
    )


async def config_nodes_at(reader, config_slot: int) -> ConfigNodes:
    """The live pair through the config object's static slot at *config_slot*, checked.

    Of the VideoSettings groups holding both names, the one pair whose UISize is marked with a
    pointer, whose Resolution has one too, and whose parent is their own group, as
    ``_live_pair`` checks a scan's. Raises ``static_routes.Missed`` without exactly one.
    """
    found = []
    for candidate in await static_routes.config_groups(reader, config_slot):
        ui_sizes = await _nodes_at(reader, [candidate.ui_size + NODE_NAME])
        resolutions = await _nodes_at(reader, [candidate.resolution + NODE_NAME])
        live = (
            len(ui_sizes) == len(resolutions) == 1
            and ui_sizes[0].marked
            and ui_sizes[0].has_string
            and resolutions[0].has_string
            and ui_sizes[0].parent == resolutions[0].parent == candidate.group
        )
        if live:
            found.append(ConfigNodes(candidate.ui_size, candidate.resolution))
    if len(found) != 1:
        raise static_routes.Missed("no single live pair")
    return found[0]


async def _live_pair(reader, hits: heap_scan.Hits) -> ConfigNodes | None:
    """The one live pair among a pass's hits for the two names, or None."""
    ui_size_hits, resolution_hits = hits
    ui_sizes = [n for n in await _nodes_at(reader, ui_size_hits) if n.marked and n.has_string]
    if len(ui_sizes) != 1:
        return None
    parent = ui_sizes[0].parent
    resolutions = [n for n in await _nodes_at(reader, resolution_hits) if n.has_string and n.parent == parent]
    if len(resolutions) != 1:
        return None
    return ConfigNodes(ui_sizes[0].address, resolutions[0].address)


async def _still_holds(reader, address: int, name: bytes) -> bool:
    try:
        raw = await reader.read_bytes(address, NODE_NAME + len(name) + 1)
    except WizWalkerMemoryError:
        return False
    return raw[NODE_NAME:] == name + b"\x00" and struct.unpack_from("<Q", raw, NODE_STRING)[0] != 0


@dataclass(eq=False)
class _Entry:
    """What the resizer knows of one client."""

    target: tuple[int, int] | None = None
    task: asyncio.Task | None = None
    scan: asyncio.Task | None = None
    nodes: ConfigNodes | None = None
    failed: bool = False
    #: What a give back returns it to: the size first measured, or the one ``give_back_to`` named.
    launch: tuple[int, int] | None = None
    #: The UI size first read with it, or None for the user's own at that size (``ui_size_for``).
    launch_ui_size: int | None = None
    #: Whether the scan under way was started in the background, with nobody waiting on it yet.
    background: bool = False
    #: A target taken back behind a secure screen, asked for again once the screen is ours.
    behind: tuple[int, int] | None = None
    #: The target being asked for again after one, whose second take-back is a failure.
    retried: tuple[int, int] | None = None


class ClientResizer:
    """Each client's size, by lease. One per runtime, used from its event loop only."""

    def __init__(self, arbiter: Arbiter, on_resized: Resized) -> None:
        self._arbiter = arbiter
        self._on_resized = on_resized
        self._entries: dict[int, _Entry] = {}

    def _entry(self, client) -> _Entry:
        return self._entries.setdefault(client_key(client), _Entry())

    # -- asking -------------------------------------------------------------------------------

    def prepare(self, clients: Iterable) -> None:
        """Find what a resize needs ahead of the first swap, once a second client is here.

        With one client this does nothing, so a one-account session never scans. Each client
        scans once, off the event loop, and a failure is that client's one warning.
        """
        clients = list(clients)
        if len(clients) < 2:
            return
        for client in clients:
            entry = self._entry(client)
            scanning = entry.scan is not None and not entry.scan.done()
            if not entry.failed and entry.nodes is None and not scanning:
                entry.scan = asyncio.create_task(self._find(client, entry), name="resize-scan")

    def resize(self, client, size: tuple[int, int]) -> None:
        """Have *client* run at *size*, as soon as it may. Returns at once; ``on_resized`` says how it ended.

        *client* need not be hooked: nothing a resize reads or writes needs a hook, so a product
        can ask during the load-in after Play, on the client its drive borrowed. It names the home
        first (``give_back_to``), and clears a failure as the client is hooked (``clear_failure``).
        """
        entry = self._entry(client)
        if entry.failed:
            return
        entry.target = tuple(size)
        if entry.task is None or entry.task.done():
            entry.task = asyncio.create_task(self._run(client, entry, RESIZE_APPLY_TIMEOUT), name="resize")

    def give_back_to(self, client, size: tuple[int, int]) -> None:
        """Have every give back of *client* return it to *size*, not to the size it was first measured at.

        For a client launched at another size than the user's own, to spare it a resize: a
        product launching a team at its tiles' size names here the size each client would have
        launched at, so the user's games still go back to it, resized or not. The UI size given
        back with it is ``ui_size_for`` the user's own, as a launch at *size* writes it.

        Its nodes are found now, in the background, so a give back as the app quits doesn't wait
        on a scan; a client just hooked shares that pass with its key map's. A resize or a give
        back that comes first makes it urgent. Call it before anything is asked of the client, as
        it joins or before a resize asked of it earlier; ``forget`` drops it with the rest.
        Called again, it keeps what was found.
        """
        entry = self._entry(client)
        entry.launch, entry.launch_ui_size = tuple(size), None
        scanning = entry.scan is not None and not entry.scan.done()
        if not entry.failed and entry.nodes is None and not scanning:
            entry.background = True
            entry.scan = asyncio.create_task(self._find(client, entry), name="resize-scan")

    async def give_back(self, client) -> None:
        """Put *client* back at its launch size and UI size, on a short timeout, as it leaves its tile.

        The launch size is the one ``give_back_to`` named, else the size measured before the
        first resize. A client with neither, so never resized, or one given up on, has nothing to
        give back. One loading is given back all the same, as any resize is; one held by a higher
        lease until the time is up is left as it is, with a warning.
        """
        entry = self._entries.get(client_key(client))
        if entry is None or entry.failed or entry.launch is None:
            return
        await self._now(client, entry, entry.launch, "go back to its launch size")

    async def resize_now(self, client, size: tuple[int, int]) -> None:
        """Put *client* at *size* and wait for it, on ``give_back``'s short timeout, in place of any target waiting.

        For a product that must have a game at a size before it goes on, as BartleBot's run
        brings each game to its run target before its first press. A lease above the
        resizer's still goes first; one that holds past the timeout leaves the game as it is,
        with a warning. Nothing for a client given up on.
        """
        entry = self._entry(client)
        if entry.failed:
            return
        size = tuple(size)
        await self._now(client, entry, size, f"reach {size[0]}x{size[1]}")

    async def _now(self, client, entry: _Entry, size: tuple[int, int], what: str) -> None:
        await self._end_waiting(entry)
        entry.target = size
        entry.task = asyncio.create_task(self._run(client, entry, RESIZE_GIVE_BACK_TIMEOUT), name="resize-now")
        done, _pending = await asyncio.wait({entry.task}, timeout=RESIZE_GIVE_BACK_TIMEOUT)
        if not done:
            await self._end_waiting(entry)
            if not entry.failed:
                logger.warning("Window %s could not %s in time", client_key(client), what)

    async def stop_all(self) -> None:
        """Stop all: every waiting resize ends. An apply under way finishes and reports first."""
        await asyncio.gather(*(self._end_waiting(entry) for entry in self._entries.values()))

    def failed(self, client) -> bool:
        """Whether resizing is off for *client* after a failure, until ``forget`` or ``clear_failure``."""
        entry = self._entries.get(client_key(client))
        return entry is not None and entry.failed

    def clear_failure(self, client) -> bool:
        """*client* is hooked now, after a resize asked of it before failed: it may be resized again.

        For a product that asks before the hook, as BartleBuddy does during the load-in after
        Play. What that attempt found, the nodes and the home, is kept, and the nodes are checked
        again before they are used, so a client still settling costs no scan. Unlike ``forget``
        it ends nothing under way. Whether there was a failure to clear.
        """
        entry = self._entries.get(client_key(client))
        if entry is None or not entry.failed:
            return False
        entry.failed = False
        return True

    async def forget(self, client) -> None:
        """*client* is unhooked or gone: a client hooked again starts afresh, failures included."""
        entry = self._entries.pop(client_key(client), None)
        if entry is None:
            return
        await self._end_waiting(entry)
        if entry.scan is not None:
            entry.scan.cancel()

    @staticmethod
    async def _end_waiting(entry: _Entry) -> None:
        entry.target = entry.behind = None
        if entry.task is not None:
            entry.task.cancel()
            await asyncio.gather(entry.task, return_exceptions=True)

    # -- finding --------------------------------------------------------------------------------

    async def _find(self, client, entry: _Entry) -> None:
        """Everything a resize reads once, or this client's one warning. Never raises."""
        with run_trace.span("resize.find", client=client, hwnd=client_key(client), background=entry.background):
            try:
                video = client.video_manager
                with run_trace.span("resize.base_address"):
                    await video.read_base_address()
                with run_trace.span("resize.pending_flag"):
                    await video.pending_flag_offset()
                with run_trace.span("resize.config_nodes"):
                    nodes = await find_config_nodes(
                        client.hook_handler,
                        priority=lambda: (
                            heap_scan.Priority.BACKGROUND if entry.background else heap_scan.Priority.URGENT
                        ),
                    )
                if nodes is None:
                    raise _Refused("no single live UISize and Resolution node")
            except Exception as exc:  # noqa: BLE001 - whatever it was, it means leaving this client alone
                run_trace.note(failed=type(exc).__name__)
                self._fail(client, entry, exc)
                return
            entry.nodes = nodes

    async def _nodes(self, client, entry: _Entry) -> ConfigNodes | None:
        """The nodes, checked again since an address can go stale, and found again if it has."""
        nodes = entry.nodes
        if nodes is not None:
            reader = client.hook_handler
            if await _still_holds(reader, nodes.ui_size, _UI_SIZE) and await _still_holds(
                reader, nodes.resolution, _RESOLUTION
            ):
                return nodes
            entry.nodes = None
        if entry.scan is None or entry.scan.done():
            entry.background = False
            entry.scan = asyncio.create_task(self._find(client, entry), name="resize-scan")
        elif entry.background:
            # Someone waits on it now: raised to urgent, its retry too.
            entry.background = False
            heap_scan.promote(client.hook_handler)
        # Shielded: a Stop all ends this wait, and the scan is worth keeping.
        await asyncio.shield(entry.scan)
        return entry.nodes

    # -- the worker ------------------------------------------------------------------------------

    async def _run(self, client, entry: _Entry, timeout: float) -> None:
        """Bring *client* to its latest target, until there is none."""
        with run_trace.span("resize.worker", client=client, hwnd=client_key(client), target=entry.target):
            try:
                while True:
                    while entry.target is not None:
                        with run_trace.span("resize.nodes"):
                            nodes = await self._nodes(client, entry)
                        if nodes is not None:
                            await self._under_lease(client, entry, timeout)
                    if entry.behind is None:
                        return
                    await self._ask_again_once_ours(entry)
            except Exception as exc:  # noqa: BLE001 - a read that failed: the client may be going away
                self._fail(client, entry, exc)

    @staticmethod
    async def _ask_again_once_ours(entry: _Entry) -> None:
        """Wait, holding nothing, for the secure screen to go, then ask for the size it took back once more."""
        with run_trace.span("resize.secure_screen", size=entry.behind):
            while not input_desktop.is_ours():
                await asyncio.sleep(RESIZE_SECURE_SCREEN_POLL)
        size, entry.behind = entry.behind, None
        if entry.target is None and size is not None:  # a newer target asked for meanwhile goes instead
            entry.target = entry.retried = size

    async def _under_lease(self, client, entry: _Entry, timeout: float) -> None:
        asked = time.perf_counter()
        try:
            async with self._arbiter.acquire(client, Owner.DISPLAY):
                run_trace.mark(
                    "resize.leased",
                    client=client,
                    hwnd=client_key(client),
                    waited=round(time.perf_counter() - asked, 4),
                )
                if entry.target is None:
                    return
                # A target taken back behind a secure screen is superseded by this newer one,
                # which goes behind in its stead if the screen still holds the device.
                size, entry.target, entry.behind = entry.target, None, None
                await self._commit(client, entry, size, timeout)
        except Preempted:
            pass  # a higher owner goes first, and the target stands
        except Revoked:
            entry.target = None

    async def _commit(self, client, entry: _Entry, size: tuple[int, int], timeout: float) -> None:
        """Run the apply out of any cancel's reach, and hold the lease until it has ended."""
        apply = asyncio.create_task(self._apply(client, entry, size, timeout), name="resize-apply")
        try:
            await asyncio.shield(apply)
        except asyncio.CancelledError:
            # Not swallowed: raised again below, once nothing is left under way.
            while not apply.done():
                with contextlib.suppress(asyncio.CancelledError):
                    await asyncio.wait({apply})
            raise

    # -- the apply ---------------------------------------------------------------------------------

    async def _apply(self, client, entry: _Entry, size: tuple[int, int], timeout: float) -> None:
        """Change *client* to *size*, and report what it measures. Never raises, and never cancelled."""
        video = client.video_manager
        measured = None
        try:
            with run_trace.span("resize.apply", client=client, hwnd=client_key(client), size=size):
                measured = await video.read_device_size()
                if measured != size:
                    await self._write_and_wait(client, entry, measured, size, timeout)
                    logger.info("Window %s now runs at %dx%d", client_key(client), *size)
        except _BehindSecureScreen:
            logger.info("Window %s is asked for %dx%d again once the secure screen is gone", client_key(client), *size)
            entry.behind = size
        except Exception as exc:  # noqa: BLE001 - whatever it was, the client keeps its last size
            self._fail(client, entry, exc)
        if measured is None:
            return
        with contextlib.suppress(Exception):
            measured = await video.read_device_size()
        try:
            self._on_resized(client, measured)
        except Exception:
            logger.exception("The listener to a resize raised")

    async def _write_and_wait(
        self, client, entry: _Entry, was: tuple[int, int], size: tuple[int, int], timeout: float
    ) -> None:
        video, reader, nodes = client.video_manager, client.hook_handler, entry.nodes
        preferred = launch_profile.capture_game_settings()
        ui_was = await reader.read_typed(nodes.ui_size + NODE_INT, Primitive.int32)
        if entry.launch is None:
            entry.launch, entry.launch_ui_size = was, ui_was
        if size == entry.launch and entry.launch_ui_size is not None:
            ui_size = entry.launch_ui_size
        else:
            ui_size = ui_size_for(preferred, size)
        if ui_size is None:
            raise _Refused("the game has no UI scale to size from")

        await reader.write_typed(nodes.ui_size + NODE_INT, ui_size, Primitive.int32)
        try:
            await video.apply_resolution(nodes.resolution, *size)
        except Exception:
            await self._put_back(client, nodes, was, ui_was)
            raise

        cleared = await self._byte_clears(video, timeout)
        if not cleared:
            # Left set, the game would apply it whenever it next could, with nobody watching for
            # a window it takes out of its tile. Set by us, so it is ours to take back.
            await video.write_value_to_offset(await video.pending_flag_offset(), False, Primitive.bool)
        reached = await video.read_device_size()
        if reached != size:
            await self._put_back(client, nodes, was, ui_was)
            if not cleared:
                if entry.retried != size and not input_desktop.is_ours():
                    raise _BehindSecureScreen
                raise _Refused(f"the pending byte did not clear in {timeout:.0f} s")
            raise _Refused(f"the device is {reached[0]}x{reached[1]}, not {size[0]}x{size[1]}")
        entry.retried = None

    @staticmethod
    async def _byte_clears(video, timeout: float) -> bool:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while await video.apply_pending():
            if loop.time() >= deadline:
                return False
            await asyncio.sleep(RESIZE_APPLY_POLL)
        return True

    @staticmethod
    async def _put_back(client, nodes: ConfigNodes, size: tuple[int, int], ui_size: int) -> None:
        """The nodes back as they were, so a later apply of the game's own keeps this size. Best effort."""
        reader = client.hook_handler
        with contextlib.suppress(Exception):
            string = await reader.read_typed(nodes.resolution + NODE_STRING, Primitive.int64)
            await client.video_manager.write_string(string, f"{size[0]}x{size[1]}")
            await reader.write_typed(nodes.ui_size + NODE_INT, ui_size, Primitive.int32)

    # -- failing -------------------------------------------------------------------------------------

    @staticmethod
    def _fail(client, entry: _Entry, why: Exception) -> None:
        entry.target = entry.behind = None
        if not entry.failed:
            entry.failed = True
            logger.warning("Resizing is off for window %s until it is hooked again: %s", client_key(client), why)
