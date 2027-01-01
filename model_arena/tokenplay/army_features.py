"""Target candidates and the feature vector of the army head.

The vector holds 24 match features, 6 features each for the home and field groups, then 7
features for each of the 11 target candidates. Everything comes from the player's own view and
the map's public spawn points.
"""

from math import dist

import numpy as np

from . import frames as F
from .features import TRAINED_TICKS
from .vocab import GRID, MAP, PRODUCTION, STRUCTURES


HOME, DAMAGED, NEAR_ARMY, NEAREST, CLUSTER, PROD, MEMORY, FIELD_CENTER = range(8)
SPAWNS = (8, 9, 10)
TARGETS, GLOBAL, GROUP, CANDIDATE = 11, 24, 6, 7
MEMORY_TICKS, NEAR_HOME, CLUSTER_RADIUS, TARGET_RADIUS, GROUP_RADIUS = 2400, 24, 10, 10, 12


class ArmyState:
    """What earlier decisions of the match observed."""

    def __init__(self, spawns=()):
        self.spawns = [tuple(spawn) for spawn in spawns]
        self.health, self.units, self.most_enemies = {}, set(), 0
        self.army_seen = self.first_structure_tick = None


def centroid(cells):
    return tuple(sum(axis) / len(cells) for axis in zip(*cells)) if cells else None


def _distance(a, b):
    return 0.0 if a is None or b is None else dist(a, b)


def _home(own):
    yard = next((F.cell(a) for a in own if a["type"] == "fact"), None)
    if yard or not own:
        return yard
    center = centroid([F.cell(a) for a in own if a["type"] in STRUCTURES] or [F.cell(a) for a in own])
    return round(center[0]), round(center[1])


def _newly_damaged(own, state):
    """The weakest own building that lost health since the last decision."""
    damaged = []
    for actor in own:
        hp, top = F.health(actor)
        if hp < state.health.get(actor["id"], hp):
            damaged.append((hp / top if top else 0, F.cell(actor)))
    state.health = {a["id"]: F.health(a)[0] for a in own}
    return min(damaged)[1] if damaged else None


def _candidates(tick, own, enemies, known, state, field):
    """Target cells by slot (None if absent) and the age of remembered information."""
    cells, ages = [None] * TARGETS, [0.0] * TARGETS
    cells[HOME] = home = _home(own)
    cells[DAMAGED] = _newly_damaged([a for a in own if a["type"] in STRUCTURES], state)
    if home:
        cells[NEAR_ARMY] = centroid([c for c in enemies if dist(c, home) <= NEAR_HOME])
    if len(enemies) >= 3:
        state.army_seen = centroid(enemies), tick
    structures = [F.cell(a) for a in known]
    if structures and home:
        cells[NEAREST] = min(structures, key=lambda c: dist(c, home))
        cells[CLUSTER] = max(structures, key=lambda c: (
            sum(dist(c, other) <= CLUSTER_RADIUS for other in structures), -dist(c, home)))
        cells[PROD] = min((F.cell(a) for a in known if a["type"] in PRODUCTION),
                          key=lambda c: dist(c, home), default=None)
    if state.army_seen and tick - state.army_seen[1] <= MEMORY_TICKS:
        cells[MEMORY], ages[MEMORY] = state.army_seen[0], (tick - state.army_seen[1]) / MEMORY_TICKS
    cells[FIELD_CENTER] = centroid([F.cell(a) for a in field])
    spawns = state.spawns
    if home and spawns:
        own_spawn = min(spawns, key=lambda s: dist(s, home))
        spawns = sorted((s for s in spawns if s != own_spawn), key=lambda s: dist(s, home))
    cells[SPAWNS[0]:] = [*spawns, None, None, None][:len(SPAWNS)]
    return cells, ages


def _group(members, home, enemies):
    if not members:
        return [0.0] * GROUP
    cells = [F.cell(a) for a in members]
    center, size = centroid(cells), len(members)
    return [
        size / 30, sum(hp / top if top else 0 for hp, top in map(F.health, members)) / size,
        _distance(center, home) / MAP, sum(dist(c, center) for c in cells) / size / 24,
        sum(bool(a.get("idle")) for a in members) / size,
        sum(dist(c, center) <= GROUP_RADIUS for c in enemies) / 10,
    ]


def observe(frame, state, groups):
    """Return ``(cells, valid, features)`` for the ``[home, field]`` groups and update ``state``."""
    tick, own = frame["tick"], F.own_actors(frame)
    visible, fogged = F.visible_enemies(frame), F.remembered(frame)
    enemies = [F.cell(a) for a in visible if F.is_enemy_unit(a)]
    seen, remembered = ([a for a in side if a["type"] in STRUCTURES] for side in (visible, fogged))
    state.most_enemies = max(state.most_enemies, len(enemies))
    if (seen or remembered) and state.first_structure_tick is None:
        state.first_structure_tick = tick
    cells, ages = _candidates(tick, own, enemies, seen + remembered, state, groups[1])
    home, first = cells[HOME], state.first_structure_tick
    alive = {a["id"] for group in groups for a in group}
    explored = F.bins(frame, "explored").reshape(-1)

    def unexplored(cell):
        index = F.bin_of(frame, *cell)
        return not (0 <= index < GRID * GRID and explored[index] > 0)

    (money, ore), (provided, drained) = F.cash(frame), F.power(frame)
    kinds = [a["type"] for a in own]
    values = [
        tick / TRAINED_TICKS, min(money / 5000, 4), min(ore / 5000, 4), provided / 200, drained / 200,
        sum(kind in STRUCTURES for kind in kinds) / 20, "fact" in kinds,
        sum(kind in PRODUCTION for kind in kinds) / 6, kinds.count("harv") / 6,
        len(alive) / 30, len(groups[0]) / 30, len(groups[1]) / 30,
        len(enemies) / 20, len(seen) / 20, len(remembered) / 20,
        sum(home is not None and dist(c, home) <= NEAR_HOME for c in enemies) / 10, cells[DAMAGED] is not None,
        *(sum(v > 0 for v in frame["grid"][name]) / len(frame["grid"][name]) for name in ("explored", "visible")),
        sum(unexplored(cells[slot]) for slot in SPAWNS if cells[slot]) / 3,
        first is not None, 0 if first is None else min((tick - first) / 9600, 3),
        len(state.units - alive) / 10, state.most_enemies / 20,
    ]
    state.units = alive
    centers = [centroid([F.cell(a) for a in group]) for group in groups]
    for group in groups:
        values += _group(group, home, enemies)
    for slot, cell in enumerate(cells):
        values += [0.0] * CANDIDATE if cell is None else [
            1, _distance(cell, home) / MAP, *(_distance(cell, center) / MAP for center in centers), ages[slot],
            sum(dist(c, cell) <= TARGET_RADIUS for c in enemies) / 10, slot in SPAWNS and unexplored(cell),
        ]
    return cells, np.array([cell is not None for cell in cells]), np.array(values, np.float32)
