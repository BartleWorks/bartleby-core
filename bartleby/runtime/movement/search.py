"""The route search's inner loop, compiled by numba to run without the GIL.

:func:`search` is the A* and Dijkstra search :func:`~bartleby.runtime.movement.route.astar` and
:meth:`~bartleby.runtime.movement.route.ZonePlanner.seconds_to` share. It was a Python loop, and
a plan runs in a worker thread, so a long one held the GIL for seconds. The event loop gives up
the GIL for every memory read, a ctypes call, and waited to get it back after each, so four
walks planning together stalled it for up to a second (Stage 1 of BartleBot epic #301, 74
stalls in ten minutes of a four-client run). Compiled with ``nogil=True``, the search runs in
parallel with the loop and plans about ten times faster. Core's ``docs/WALKING.md``, *Where
planning runs*, has the numbers.

It finds the same routes as the Python loop it replaced, node for node: the same steps and
costs, in the same float arithmetic, and a heap whose pops come out in the same order, since
entries compare as the old ``(priority, cost, node)`` tuples did. The one difference is the
straight line to the goal, the square root of a whole number of cells squared where the loop
called ``math.hypot``; the two agreed on every route compared.
``tests/runtime/movement/python_search.py`` keeps that loop as the reference the tests compare
against.

The kernel runs in chunks of *every* nodes, so a plan still looks at its stop event as often as
before, between chunks, holding the GIL only there. numba compiles it once, about 3 s, and saves
it under ``%LocalAppData%/Bartleby/cache/numba``; :func:`warm` does that ahead of the first plan.
numba is imported here, and this module is imported on the first plan, so it costs an app
nothing at startup.
"""

from __future__ import annotations

import math
import os
import sys
from collections.abc import Callable, Mapping, Sequence, Set
from pathlib import Path

import numba
import numpy as np
from numba.core.caching import UserWideCacheLocator

from bartleby.runtime.movement.zone_grid import STEP_TOL, Grid, Node
from bartleby.shared.vendor import local_vendor_dir


def cache_dir() -> Path:
    """``%LocalAppData%/Bartleby/cache/numba``: the compiled kernel, this machine's, shared by
    every product, and compiled again whenever it is gone."""
    return local_vendor_dir() / "cache" / "numba"


class FrozenCacheLocator(UserWideCacheLocator):
    """Where a packaged app keeps the kernel: numba's own locator for a frozen app, which keys
    the cache to the exe since there is no source file to read, saving into
    ``numba.config.CACHE_DIR`` rather than numba's folder in %LocalAppData%. numba's locator
    for ``CACHE_DIR`` needs the source file, which a build leaves out, so without this a
    packaged app wrote outside the vendor's folder. Not used from a checkout.

    A build's code names its file by a path relative to nothing, which numba makes absolute
    against the working folder, so a start from another folder (a shortcut, a file opened from
    Explorer) found no cache and compiled again. The folder is the exe's instead."""

    def __init__(self, py_func, py_file) -> None:
        super().__init__(py_func, py_file)
        beside_exe = os.path.join(os.path.dirname(sys.executable), py_file)
        self._cache_path = os.path.join(numba.config.CACHE_DIR, self.get_suitable_cache_subpath(beside_exe))

    @classmethod
    def from_function(cls, py_func, py_file):
        if not getattr(sys, "frozen", False):
            return None
        return super().from_function(py_func, py_file)


# Where numba saves the compiled kernel, read when this module is imported: the decorators below
# find their cache through it. NUMBA_CACHE_DIR, when set, wins: the suites point it beside
# pytest's own cache, which outlives a run, where each test has its own %LocalAppData%. The
# locators are numba's, in its order, with the frozen app's first.
if not numba.config.CACHE_DIR:
    numba.config.CACHE_DIR = str(cache_dir())
if not numba.config.CACHE_LOCATOR_CLASSES:
    numba.config.CACHE_LOCATOR_CLASSES = (
        f"{__name__}.FrozenCacheLocator,UserProvidedCacheLocator,InTreeCacheLocator,UserWideCacheLocator"
    )

#: What the kernel returns: the search is over, its chunk of nodes is spent, or its heap is
#: full and must grow before it goes on.
FINISHED, CHUNK_SPENT, HEAP_FULL = 0, 1, 2

#: What share of the floor spots the heap starts with room for. It doubles whenever it fills,
#: which a search rarely needs: the longest plan in the Outback held under 1 in 200.
FIRST_HEAP = 1 / 64

#: Each of the 8 steps to a neighboring cell: (dj, di, its length in cells).
_STEPS = np.array([(dj, di, math.hypot(dj, di)) for dj in (-1, 0, 1) for di in (-1, 0, 1) if dj or di])

_jit = numba.njit(cache=True, nogil=True)


@_jit
def _before(hf, hg, hn, a, b):
    """Whether heap entry a pops before b: as the tuples (priority, cost, node) compare."""
    if hf[a] != hf[b]:
        return hf[a] < hf[b]
    if hg[a] != hg[b]:
        return hg[a] < hg[b]
    return hn[a] < hn[b]


@_jit
def _swap(hf, hg, hn, a, b):
    hf[a], hf[b] = hf[b], hf[a]
    hg[a], hg[b] = hg[b], hg[a]
    hn[a], hn[b] = hn[b], hn[a]


@_jit
def _push(hf, hg, hn, size, f, g, n):
    hf[size] = f
    hg[size] = g
    hn[size] = n
    k = size
    while k > 0:
        parent = (k - 1) >> 1
        if not _before(hf, hg, hn, k, parent):
            break
        _swap(hf, hg, hn, k, parent)
        k = parent
    return size + 1


@_jit
def _pop(hf, hg, hn, size):
    """The first entry's cost and node, and the heap's new size."""
    g, n = hg[0], hn[0]
    size -= 1
    hf[0], hg[0], hn[0] = hf[size], hg[size], hn[size]
    k = 0
    while True:
        child = 2 * k + 1
        if child >= size:
            break
        if child + 1 < size and _before(hf, hg, hn, child + 1, child):
            child += 1
        if not _before(hf, hg, hn, child, k):
            break
        _swap(hf, hg, hn, child, k)
        k = child
    return g, n, size


@_jit
def _standing(ok, z, total, plane, at, height, tol):
    """Whether some storey's floor at flat cell *at* is within *tol* of *height*."""
    n = at
    while n < total:
        if ok[n] and abs(z[n] - height) <= tol:
            return True
        n += plane
    return False


@_jit
def _kernel(
    ok, z, mult, layers, ny, nx, s, goal, gj, gi, aim, cell, steps, max_rise, step_tol,
    link_start, link_to, link_cost, taken, best, came, by_link, done, hf, hg, hn, state, every, room,
):  # fmt: skip
    """Search on until finished, *every* nodes are expanded, or the heap has under *room* free.

    *state* carries the search between calls: the heap's size and the goals left. A goal flag
    is 1 for a goal not yet settled and 2 once it is."""
    plane = ny * nx
    total = layers * plane
    size, remaining = state[0], state[1]
    status = 0  # FINISHED
    expanded = 0
    while size > 0:
        if expanded >= every:
            status = 1  # CHUNK_SPENT
            break
        if size + room > hf.shape[0]:
            status = 2  # HEAP_FULL
            break
        g_cost, cur, size = _pop(hf, hg, hn, size)
        if done[cur]:
            continue
        expanded += 1
        if goal[cur] == 1:
            goal[cur] = 2
            remaining -= 1
            if remaining == 0:
                break
        done[cur] = True
        rest = cur % plane
        cj, ci = rest // nx, rest % nx
        height = z[cur]
        if not (taken[cur] and cur != s):
            for k in range(steps.shape[0]):
                dj, di = int(steps[k, 0]), int(steps[k, 1])
                length = steps[k, 2] * cell
                nj, ni = cj + dj, ci + di
                if not (0 <= nj < ny and 0 <= ni < nx):
                    continue
                tol = max_rise * length + step_tol
                if dj != 0 and di != 0:  # no cutting a wall's corner
                    if not (
                        _standing(ok, z, total, plane, cj * nx + ni, height, tol)
                        and _standing(ok, z, total, plane, nj * nx + ci, height, tol)
                    ):
                        continue
                nb = nj * nx + ni
                while nb < total:
                    if not done[nb] and ok[nb] and abs(z[nb] - height) <= tol:
                        ng = g_cost + length * (mult[cur] + mult[nb]) / 2
                        if ng < best[nb]:
                            best[nb] = ng
                            came[nb] = cur
                            by_link[nb] = False
                            ahead = math.sqrt(float((nj - gj) ** 2 + (ni - gi) ** 2)) * aim
                            size = _push(hf, hg, hn, size, ng + ahead, ng, nb)
                    nb += plane
        for q in range(link_start[cur], link_start[cur + 1]):
            nb = link_to[q]
            if done[nb]:
                continue
            ng = g_cost + link_cost[q]
            if ng < best[nb]:
                best[nb] = ng
                came[nb] = cur
                by_link[nb] = True
                rest = nb % plane
                ahead = math.sqrt(float((rest // nx - gj) ** 2 + (rest % nx - gi) ** 2)) * aim
                size = _push(hf, hg, hn, size, ng + ahead, ng, nb)
    state[0], state[1] = size, remaining
    return status


def _links(
    links: Mapping[int, list[tuple[int, float]]] | None, total: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray, int]:
    """*links* (astar's portals) as compressed rows: where each node's links start in the other
    two arrays, each link's landing and its cost, and the most links any one node has."""
    items = sorted(links.items()) if links else []
    count = np.zeros(total + 1, np.int64)
    for node, out in items:
        count[node + 1] = len(out)
    to = np.array([landing for _, out in items for landing, _ in out], np.int64)
    cost = np.array([extra for _, out in items for _, extra in out], np.float64)
    return np.cumsum(count), to, cost, int(count.max())


def search(
    grid: Grid,
    passable: np.ndarray,
    cost: np.ndarray,
    start: Node,
    goals: Sequence[Node],
    max_rise: float,
    portals: Mapping[int, list[tuple[int, float]]] | None,
    taken_only: Set[int] | None,
    aim: bool,
    check: Callable[[], None],
    every: int,
) -> tuple[np.ndarray, np.ndarray, set[int]]:
    """Out from *start* until every one of *goals* is settled or nothing is left to reach: the
    node each node was best reached from (-1 for none), whether by a link's step, each by flat
    index, and the flat index of every goal settled. *check* is called every *every* nodes, and
    raises to stop the search. The rest is :func:`~bartleby.runtime.movement.route._search`'s."""
    layers, ny, nx = grid.levels.shape
    plane = ny * nx
    total = layers * plane
    # Writable and in C order, always: numba compiles the kernel again for a read-only array, as
    # a broadcast cost is, and :func:`warm` compiles only the one signature.
    ok = np.require(passable, np.bool_, ["C", "W"]).ravel()
    z = np.require(np.nan_to_num(grid.levels), np.float64, ["C", "W"]).ravel()
    mult = np.require(np.broadcast_to(cost, grid.levels.shape), np.float64, ["C", "W"]).ravel()
    s = start[0] * plane + start[1] * nx + start[2]
    goal = np.zeros(total, np.uint8)
    flat_goals = {g[0] * plane + g[1] * nx + g[2] for g in goals}
    goal[list(flat_goals)] = 1
    _, gj, gi = goals[0]
    link_start, link_to, link_cost, most = _links(portals, total)
    taken = np.zeros(total, np.bool_)
    if taken_only:
        taken[np.fromiter(taken_only, np.int64, len(taken_only))] = True
    best = np.full(total, np.inf)
    came = np.full(total, -1, np.int64)
    by_link = np.zeros(total, np.bool_)
    done = np.zeros(total, np.bool_)
    room = 8 * layers + most  # the most one node's expansion pushes
    capacity = max(2 * room, int(total * FIRST_HEAP))
    hf, hg, hn = np.empty(capacity), np.empty(capacity), np.empty(capacity, np.int64)
    best[s] = hf[0] = hg[0] = 0.0
    hn[0] = s
    state = np.array([1, len(flat_goals)], np.int64)
    while True:
        status = _kernel(
            ok, z, mult, layers, ny, nx, s, goal, int(gj), int(gi), float(grid.cell if aim else 0.0),
            float(grid.cell), _STEPS, float(max_rise), float(STEP_TOL), link_start, link_to, link_cost,
            taken, best, came, by_link, done, hf, hg, hn, state, int(every), int(room),
        )  # fmt: skip
        if status == FINISHED:
            break
        if status == HEAP_FULL:
            hf, hg, hn = (np.concatenate([a, np.empty_like(a)]) for a in (hf, hg, hn))
        check()
    return came, by_link, set(np.flatnonzero(goal == 2).tolist())


def warm() -> None:
    """Compile the kernel, or load it from numba's cache, with a search on a grid of two cells:
    numba compiles on the first call, about 3 s holding the GIL, so a product calls this from a
    thread of its own at startup rather than leave it to the first plan."""
    grid = Grid.from_arrays(np.zeros((1, 1, 2)), np.zeros((1, 1, 2), np.bool_), 0.0, 0.0, 1.0)
    passable = np.ones((1, 1, 2), np.bool_)
    search(grid, passable, np.ones((1, 2)), (0, 0, 0), [(0, 0, 1)], 1.0, {0: [(1, 1.0)]}, {1}, True, lambda: None, 1)
