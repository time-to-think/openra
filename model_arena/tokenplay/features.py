"""Encode one observation into the network's token, grid and scalar inputs.

Own tokens are ordered by actor ID. Enemy tokens are the visible actors, then the remembered
structures, each by ID. The columns below are the layout the network was trained on.
"""

from math import cos, pi, sin

import numpy as np

from . import frames as F, masks as M
from .vocab import (
    ATTACK, BUILDING_BUSY, GRID, MAP, MAX_ENEMY, MAX_OWN, NOOP, SCALARS, STRUCTURES, TOKEN_FEATURES,
    activity_index, unit_index,
)


TRAINED_TICKS = 28800  # match length that scales the clock feature
CHANNELS = ("passable", "resources", "explored", "visible")
OWN_UNITS, OWN_BUILDINGS, ENEMY_UNITS, ENEMY_BUILDINGS = range(4, 8)


class GameState:
    """Commands this controller issued earlier in the match."""

    def __init__(self):
        self.last_command, self.previous, self.last_action_tick = {}, NOOP, None

    def commit(self, tick, action, actors=()):
        self.previous = action
        if action != NOOP:
            self.last_action_tick = tick
        self.last_command.update(dict.fromkeys(actors, tick))


class View:
    """The tokens of one frame and everything needed to decode actions against them."""

    def __init__(self, frame):
        if "grid" not in frame:
            raise ValueError("Tokenplay needs token observations. Run the engine with OPENRA_POLICY_TOKENS=1")
        self.frame = frame
        own, visible, fogged = F.own_actors(frame), F.visible_enemies(frame), F.remembered(frame)
        self.counts = len(own), len(visible), len(fogged)
        self.own = own[:MAX_OWN]
        self.enemy = [*((a, False) for a in visible), *((a, True) for a in fogged)][:MAX_ENEMY]
        self.own_index = {a["id"]: i for i, a in enumerate(self.own)}
        self.enemy_index = {a["id"]: i for i, (a, fog) in enumerate(self.enemy) if not fog}
        self.targets = [self.enemy_index.keys() & set(a.get("attackTargets") or ()) for a in self.own]
        self.legal = M.token_mask(frame, self.own)
        self.items = M.item_mask(frame)
        self.types = M.type_mask(self.legal, self.items, self.attackable().any(),
                                 any(F.rel_cell(frame, x, y) >= 0 for x, y in F.resource_cells(frame)))

    def cell_mask(self, action, item=-1):
        return M.cell_mask(self.frame, action, item)

    def can_attack(self, row, target):
        return bool(self.legal[row, ATTACK]) and target in self.targets[row]

    def attackable(self, rows=None):
        """Enemy tokens that some own token in ``rows`` (default all) can attack."""
        rows = range(len(self.own)) if rows is None else rows
        targets = set().union(*(self.targets[row] for row in rows if self.legal[row, ATTACK]))
        return np.array([not fog and a["id"] in targets for a, fog in self.enemy], dtype=bool)


def _token(frame, actor, fog, own, since, legal=None):
    left, top, _, _ = F.bounds(frame)
    x, y = F.cell(actor)
    hp, top_hp = F.health(actor)
    value = np.zeros(TOKEN_FEATURES, dtype=np.float32)
    value[0], value[1] = (x - left) / MAP, (y - top) / MAP
    value[2], value[3] = hp / top_hp if top_hp else 0, min(top_hp / 1000, 2)
    value[4], value[5], value[6] = bool(actor.get("idle")), actor["type"] in STRUCTURES, F.speed(actor) > 0
    value[7] = fog
    if (load := actor.get("cargo")) is not None:
        value[8], value[9] = min(load / 20, 1), 1
    value[10] = min(since / 256, 1)
    value[11] = min(F.speed(actor) / 128, 2)
    if (facing := actor.get("facing")) is not None:
        angle = facing * 2 * pi / 1024
        value[12], value[13] = sin(angle), cos(angle)
    value[14] = own
    if legal is not None:
        value[15:] = legal[1:]
    return value


def _stack(rows):
    # Training stored tokens in half precision, so the rounding is part of the input.
    return np.array(rows, np.float32).reshape(-1, TOKEN_FEATURES).astype(np.float16)


def _grid(frame, view):
    grid = np.zeros((8, GRID * GRID), dtype=np.int16)
    for channel, name in enumerate(CHANNELS):
        grid[channel] = F.bins(frame, name)
    placed = [(OWN_BUILDINGS if a["type"] in STRUCTURES else OWN_UNITS, a) for a in view.own]
    placed += [(ENEMY_BUILDINGS if a["type"] in STRUCTURES else ENEMY_UNITS, a)
               for a, fog in view.enemy if not fog or a["type"] in STRUCTURES]
    for channel, actor in placed:
        index = F.bin_of(frame, *F.cell(actor))
        if index >= 0:
            grid[channel, index] += 1
    return np.clip(grid, 0, 9).astype(np.uint8).reshape(8, GRID, GRID)


def _scalars(frame, view, state):
    value = np.zeros(SCALARS, dtype=np.float32)
    tick, (money, ore), (provided, drained) = frame["tick"], F.cash(frame), F.power(frame)
    value[:5] = (min(money / 1000, 20), min(ore / 1000, 20), provided / 100, drained / 100, tick / TRAINED_TICKS)
    last = state.last_action_tick
    value[5] = 1 if last is None else min((tick - last) / 256, 1)
    value[6 + state.previous] = 1
    building = [q for q in F.queues(frame) if q["type"] in ("Building", "Defense")]
    other = [q for q in F.queues(frame) if q["type"] not in ("Building", "Defense")]
    p = BUILDING_BUSY
    if building:
        queue = building[0]
        value[p:p + 3] = (queue.get("current") is not None, (queue.get("progress") or 0) / 1000,
                          bool(queue.get("ready")))
    if other:
        value[p + 3] = sum(q.get("current") is not None for q in other) / len(other)
        value[p + 4] = sum(q.get("progress") or 0 for q in other) / len(other) / 1000
    own, visible, fogged = view.counts
    value[p + 5:p + 8] = own / MAX_OWN, visible / MAX_ENEMY, fogged / MAX_ENEMY
    return value


def encode(frame, state):
    """Return the unpadded network arrays of a frame and its :class:`View`."""
    view = View(frame)
    never = float("inf")
    since = [frame["tick"] - state.last_command.get(a["id"], -never) for a in view.own]
    return dict(
        own_feat=_stack([_token(frame, a, False, True, age, view.legal[i])
                         for i, (a, age) in enumerate(zip(view.own, since))]),
        enemy_feat=_stack([_token(frame, a, fog, False, never) for a, fog in view.enemy]),
        own_type=np.array([unit_index(a["type"]) for a in view.own], dtype=np.int64),
        own_activity=np.array([activity_index(a.get("activity")) for a in view.own], dtype=np.int64),
        enemy_type=np.array([unit_index(a["type"]) for a, _ in view.enemy], dtype=np.int64),
        own_legal=view.legal, type_mask=view.types, item_mask=view.items,
        grid=_grid(frame, view), scalars=_scalars(frame, view, state),
    ), view
