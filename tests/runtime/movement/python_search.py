"""The route search as the Python loop it was before it was compiled (``search.py``): the
reference the compiled search is checked against, node for node. Copied whole from
``route.py`` as of bartleby-core v0.18.5, and never changed to follow the kernel.
"""

from __future__ import annotations

import heapq
import math
import threading
from collections.abc import Mapping, Sequence, Set

import numpy as np

from bartleby.runtime.movement.route import STOP_EVERY, _check
from bartleby.runtime.movement.zone_grid import STEP_TOL, Grid, Node


def python_search(
    grid: Grid,
    passable: np.ndarray,
    cost: np.ndarray,
    start: Node,
    goals: Sequence[Node],
    max_rise: float,
    portals: Mapping[int, list[tuple[int, float]]] | None,
    taken_only: Set[int] | None,
    stop: threading.Event | None,
    aim: bool,
) -> tuple[dict[int, int], dict[int, bool], set[int]]:
    """The search :func:`astar` and :meth:`ZonePlanner.seconds_to` share, out from *start* until
    every one of *goals* is settled or nothing is left to reach: the node each settled node was
    best reached from, whether by a link's step, and the flat index of every goal settled. With
    *aim*, it heads for the first goal by straight-line distance (A*); without, it spreads
    evenly by cost (Dijkstra), so every goal it settles has its cheapest way there."""
    layers, ny, nx = grid.levels.shape
    plane = ny * nx
    ok = passable.ravel().tolist()
    z = np.nan_to_num(grid.levels).ravel().tolist()
    mult = np.broadcast_to(cost, grid.levels.shape).ravel().tolist()
    s = start[0] * plane + start[1] * nx + start[2]
    remaining = {g[0] * plane + g[1] * nx + g[2] for g in goals}
    reached: set[int] = set()
    _, gj, gi = goals[0]
    c = grid.cell if aim else 0.0  # what a cell of straight line to the first goal adds to a node's priority
    steps = [(dj, di, math.hypot(dj, di) * grid.cell) for dj in (-1, 0, 1) for di in (-1, 0, 1) if dj or di]

    def standing(j: int, i: int, height: float, tol: float) -> bool:
        return any(ok[n] and abs(z[n] - height) <= tol for n in range(j * nx + i, layers * plane, plane))

    best = {s: 0.0}
    came = {s: -1}
    by_link = {s: False}  # whether the best way yet onto a node is a link's step
    heap = [(0.0, 0.0, s)]
    done = set()
    while heap:
        _, g_cost, cur = heapq.heappop(heap)
        if cur in done:
            continue
        if len(done) % STOP_EVERY == 0:
            _check(stop)
        if cur in remaining:
            remaining.discard(cur)
            reached.add(cur)
            if not remaining:
                break
        done.add(cur)
        rest = cur % plane
        cj, ci = divmod(rest, nx)
        height = z[cur]
        walks_on = not (taken_only and cur in taken_only and cur != s)
        for dj, di, length in steps if walks_on else ():
            nj, ni = cj + dj, ci + di
            if not (0 <= nj < ny and 0 <= ni < nx):
                continue
            tol = max_rise * length + STEP_TOL
            if dj and di and not (standing(cj, ni, height, tol) and standing(nj, ci, height, tol)):
                continue  # no cutting a wall's corner
            for nb in range(nj * nx + ni, layers * plane, plane):
                if nb in done or not ok[nb] or abs(z[nb] - height) > tol:
                    continue
                ng = g_cost + length * (mult[cur] + mult[nb]) / 2
                if ng < best.get(nb, math.inf):
                    best[nb] = ng
                    came[nb] = cur
                    by_link[nb] = False
                    heapq.heappush(heap, (ng + math.hypot(nj - gj, ni - gi) * c, ng, nb))
        for nb, extra in portals.get(cur, ()) if portals else ():
            if nb in done:
                continue
            ng = g_cost + extra
            if ng < best.get(nb, math.inf):
                best[nb] = ng
                came[nb] = cur
                by_link[nb] = True
                nj, ni = divmod(nb % plane, nx)
                heapq.heappush(heap, (ng + math.hypot(nj - gj, ni - gi) * c, ng, nb))
    return came, by_link, reached
