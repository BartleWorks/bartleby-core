"""The compiled route search: the same routes as the Python loop it replaced, and an event loop
that keeps its beat while four walks plan at once (Stage 3.5 of BartleBot epic #301)."""

from __future__ import annotations

import asyncio
import ctypes
import dataclasses
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import numba
import pytest

from bartleby.runtime.movement import route, search
from bartleby.runtime.movement.route import PlanStopped, ZonePlanner
from bartleby.runtime.movement.zone_maps import ZoneMaps
from tests.runtime.movement.python_search import python_search

#: Two storeys, volume and interact links and five exits, built in about 5 s: the shipped map
#: the search is checked on. A long route there took the Python loop 1.5 s.
TRITON = "WizardCity/WC_Streets/WC_Triton"
#: Two storeys and eight exits, built in half a second.
OLDE_TOWN = "WizardCity/WC_Streets/WC_OldeTown"


@pytest.fixture(scope="module")
def maps(tmp_path_factory) -> ZoneMaps:
    """The maps core ships, built into a cache of this module's own."""
    return ZoneMaps(cache=tmp_path_factory.mktemp("zone_maps"))


def _pairs(planner: ZonePlanner, count: int) -> list[tuple[tuple, tuple]]:
    """*count* pairs of the zone's arrival points, the furthest apart first."""
    points = list(planner.named.values())
    pairs = [(a, b) for k, a in enumerate(points) for b in points[k + 1 :]]
    pairs.sort(key=lambda ab: -((ab[0][0] - ab[1][0]) ** 2 + (ab[0][1] - ab[1][1]) ** 2))
    return pairs[:count]


def _by_python(monkeypatch, run):
    """What *run* returns with the search the Python loop it was."""
    with monkeypatch.context() as patch:
        patch.setattr(route, "_search", python_search)
        return run()


def _same_route(one, other) -> None:
    assert (one is None) == (other is None)
    if one is not None:
        assert one.nodes == other.nodes
        assert one.jumps == other.jumps


@pytest.mark.parametrize("zone", [TRITON, OLDE_TOWN])
def test_routes_on_shipped_maps_are_node_for_node_the_python_search_s(maps, monkeypatch, zone):
    planner = maps.planner(zone)
    for start, goal in _pairs(planner, 2):
        for kw in ({"avoid": True}, {"avoid": False}, {"avoid": True, "fight": True}):
            compiled = planner.route(start, goal, **kw)
            _same_route(compiled, _by_python(monkeypatch, lambda: planner.route(start, goal, **kw)))  # noqa: B023


def test_a_route_taking_links_on_a_shipped_map_is_the_python_search_s(maps, monkeypatch):
    planner = maps.planner(TRITON)
    found = ((ab, planner.route(*ab)) for ab in _pairs(planner, 60))
    pair, compiled = next(((ab, r) for ab, r in found if r is not None and r.jumps), (None, None))
    assert pair is not None, "no route between Triton Avenue's arrival points takes a link"
    _same_route(compiled, _by_python(monkeypatch, lambda: planner.route(*pair)))


@pytest.mark.parametrize("zone", [TRITON, OLDE_TOWN])
def test_seconds_to_on_shipped_maps_is_the_python_search_s(maps, monkeypatch, zone):
    planner = maps.planner(zone)
    points = list(planner.named.values())
    start, goals = points[0], points[1:8]
    for avoid in (True, False):
        compiled = planner.seconds_to(start, goals, avoid)
        assert compiled == _by_python(monkeypatch, lambda: planner.seconds_to(start, goals, avoid))  # noqa: B023
        assert any(s is not None for s in compiled)


def test_warm_compiles_the_one_signature_every_plan_uses(maps):
    search.warm()
    planner = maps.planner(TRITON)  # two storeys: a cost per cell is broadcast to each
    start, goal = _pairs(planner, 1)[0]
    planner.route(start, goal, avoid=True)
    planner.route(start, goal, avoid=False)
    planner.seconds_to(start, [goal])
    # With no room priced, the cost is per cell, and spread to each storey it is a copy, not a
    # read-only view: the one way the arrays used to differ.
    dataclasses.replace(planner, wall_room=None).route(start, goal)
    assert len(search._kernel.signatures) == 1  # anything else would compile again on a walk


def test_a_heap_that_fills_grows_and_the_route_is_unchanged(maps, monkeypatch):
    planner = maps.planner(OLDE_TOWN)
    start, goal = _pairs(planner, 1)[0]
    roomy = planner.route(start, goal)
    monkeypatch.setattr(search, "FIRST_HEAP", 0.0)  # room for one node's steps: it fills at once
    grown = planner.route(start, goal)
    assert roomy is not None
    _same_route(grown, roomy)


def test_a_stop_set_from_another_thread_ends_the_search_between_chunks(maps, monkeypatch):
    planner = maps.planner(TRITON)
    start, goal = _pairs(planner, 1)[0]
    monkeypatch.setattr(route, "STOP_EVERY", 64)  # many chunks, so the stop is looked at mid-search
    stop = threading.Event()
    chunks = 0
    kernel = search._kernel

    def counted(*args):
        nonlocal chunks
        chunks += 1
        if chunks == 3:
            stop.set()
        return kernel(*args)

    monkeypatch.setattr(search, "_kernel", counted)
    with pytest.raises(PlanStopped):
        planner.route(start, goal, stop=stop)
    assert chunks == 3


#: A call that gives up the GIL as each of the loop's memory reads does (pymem's
#: ReadProcessMemory is a ctypes call): the loop then waits for the GIL back after every one, so
#: a heartbeat without them would hide most of what a planning thread costs the loop.
_GIL_RELEASING_CALL = ctypes.windll.kernel32.GetTickCount64 if sys.platform == "win32" else lambda: time.sleep(0)
#: The calls the heartbeat makes each beat: the loop's 2,100 reads a second (Stage 1).
_CALLS_PER_BEAT = 20


async def _heartbeat(stop: asyncio.Event) -> list[float]:
    """Every gap between the loop's 10 ms beats until *stop* is set, in seconds."""
    gaps, last = [], time.perf_counter()
    while not stop.is_set():
        for _ in range(_CALLS_PER_BEAT):
            _GIL_RELEASING_CALL()
        await asyncio.sleep(0.01)
        now = time.perf_counter()
        gaps.append(now - last)
        last = now
    return gaps


async def test_four_walks_planned_at_once_never_stall_the_event_loop_over_100_ms(maps):
    planners = [maps.planner(TRITON) for _ in range(4)]
    pairs = _pairs(planners[0], 4)

    def plan(planner: ZonePlanner, k: int) -> None:
        for start, goal in pairs[k:] + pairs[:k]:  # each walk the same long routes, in its own order
            planner.legs(planner.route(start, goal))

    stop = asyncio.Event()
    beats = asyncio.create_task(_heartbeat(stop))
    await asyncio.sleep(0.05)
    began = time.perf_counter()
    await asyncio.gather(*(asyncio.to_thread(plan, p, k) for k, p in enumerate(planners)))
    planning = time.perf_counter() - began
    stop.set()
    gaps = await beats

    assert planning > 0.3, "the walks planned too quickly for the heartbeat to show anything"
    assert max(gaps) < 0.1, f"the loop stalled {max(gaps) * 1000:.0f} ms while four walks planned"


def test_the_kernel_is_cached_under_the_vendor_folder_unless_numba_is_told_another(tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "NUMBA_CACHE_DIR"} | {"LOCALAPPDATA": str(tmp_path)}
    shown = subprocess.run(
        [
            sys.executable,
            "-c",
            "import numba; from bartleby.runtime.movement import search; print(numba.config.CACHE_DIR)",
        ],
        env=env,
        capture_output=True,
        text=True,
        check=True,
        cwd=Path(__file__).resolve().parents[3],
    ).stdout.strip()
    assert Path(shown) == tmp_path / "Bartleby" / "cache" / "numba"


def test_a_packaged_app_caches_the_kernel_in_numba_s_cache_dir_though_it_has_no_source(monkeypatch, tmp_path):
    def planned():
        pass

    monkeypatch.setattr(numba.config, "CACHE_DIR", str(tmp_path / "numba"))
    source = "bartleby/runtime/movement/search.py"  # a build's code names a path relative to nothing
    assert search.FrozenCacheLocator.from_function(planned, source) is None  # a checkout uses numba's own
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    found = search.FrozenCacheLocator.from_function(planned, source)
    assert Path(found.get_cache_path()).parent == tmp_path / "numba"
    assert (tmp_path / "numba").is_dir()
    monkeypatch.chdir(tmp_path)  # started from another folder: the same cache
    assert search.FrozenCacheLocator.from_function(planned, source).get_cache_path() == found.get_cache_path()
