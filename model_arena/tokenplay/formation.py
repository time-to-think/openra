"""Spread a marching group around its target: tanks ahead, rocket artillery behind, infantry on the flanks."""

from math import dist

from . import frames as F
from .army_features import centroid


SPLASH = frozenset(("arty", "v2rl", "e2", "e4", "ftur", "4tnk"))
TANKS = frozenset(("1tnk", "2tnk", "3tnk", "4tnk", "ttnk"))
INFANTRY = frozenset(("e1", "e2", "e3", "e4", "e7", "shok"))
REACH = 4  # the largest offset from the group's target, in cells


def _offset(view, mask, origin, axis, strength):
    """The legal cell along ``axis`` with the best offset score; staying on the target scores zero."""
    best, index = 0.0, F.rel_cell(view.frame, *origin)
    for distance in range(1, REACH + 1):
        score = 2 * distance * strength - distance * distance
        if score <= best:
            continue
        cell = tuple(round(x + distance * u) for x, u in zip(origin, axis))
        candidate = F.rel_cell(view.frame, *cell)
        if candidate >= 0 and mask[candidate] and dist(cell, origin) <= REACH:
            best, index = score, candidate
    return index


def _splash_threat(frame, center, origin):
    """How close visible splash weapons are to the group or its target, from 0 to 1."""
    cells = [F.cell(a) for a in F.visible_enemies(frame) if a["type"] in SPLASH]
    nearest = min((min(dist(c, center), dist(c, origin)) for c in cells), default=16)
    return min(1.0, max(0.0, (16 - nearest) / 8))


def split(view, members, order, weight):
    """Replace one group action with one action per occupied formation cell."""
    origin = F.abs_cell(view.frame, order["target_cell"])
    center = centroid([F.cell(a) for a in members])
    length = dist(origin, center)
    if length < REACH or len(members) < 2:
        return [order]
    x, y = ((target - start) / length for target, start in zip(origin, center))
    mask = view.cell_mask(order["type"])
    flank = weight * (1 + 2 * _splash_threat(view.frame, center, origin))
    front = _offset(view, mask, origin, (x, y), 2 * weight)
    rear = _offset(view, mask, origin, (-x, -y), 3 * weight)
    sides = [_offset(view, mask, origin, (side * y, -side * x), flank) for side in (1, -1)]
    targets, rank = {}, 0
    for actor in sorted(members, key=lambda a: a["id"]):
        row, kind = view.own_index.get(actor["id"]), actor["type"]
        if kind in TANKS:
            targets[row] = front
        elif kind == "v2rl":
            targets[row] = rear
        elif kind in INFANTRY:
            targets[row] = sides[rank % 2]
            rank += 1
    parts = {}
    for row in order["select"]:
        parts.setdefault(targets.get(row, order["target_cell"]), []).append(row)
    return [dict(order, select=rows, target_cell=cell) for cell, rows in parts.items()]
