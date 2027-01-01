"""Accessors for the engine's token observations (``OPENRA_POLICY_TOKENS=1``).

Cells in frames are absolute map cells. Relative indices are ``y * MAP + x`` from the map's
top-left bound, which is the layout of the network's 96 by 96 cell space.
"""

import base64

import numpy as np

from .vocab import AIRCRAFT, ENEMY_UNITS, GRID, MAP, NAVAL, SIDE, STRUCTURES


def bounds(frame):
    area = frame["map"]
    return area["left"], area["top"], area["right"], area["bottom"]


def _actors(frame):
    return frame.get("actors") or ()


def own_actors(frame):
    return sorted((a for a in _actors(frame) if a["own"]), key=lambda a: a["id"])


def visible_enemies(frame):
    return sorted((a for a in _actors(frame) if not a["own"] and a.get("owner") not in (None, "", "Neutral")),
                  key=lambda a: a["id"])


def remembered(frame):
    """Enemy structures seen earlier that are under fog now."""
    return sorted(frame.get("frozen") or (), key=lambda a: a["id"])


def cell(actor):
    return actor["cellX"], actor["cellY"]


def health(actor):
    return actor.get("hp") or 0, actor.get("maxHp") or 0


def speed(actor):
    return actor.get("speed") or 0


def legal_actions(actor):
    return actor.get("legalActions") or ()


def is_army_unit(actor):
    """Own ground units that the army head commands; the base policy never orders them."""
    kind = actor["type"]
    return (kind not in STRUCTURES and kind not in AIRCRAFT and kind not in NAVAL and kind not in ("harv", "mcv")
            and speed(actor) > 0 and "attack_move" in legal_actions(actor))


def is_enemy_unit(actor):
    # Enemy actors carry no speed, so mobility comes from the unit type.
    return actor["type"] in ENEMY_UNITS


def economy(frame):
    return frame.get("economy") or {}


def cash(frame):
    return economy(frame).get("cash", 0), economy(frame).get("resources", 0)


def power(frame):
    values = economy(frame).get("power") or {}
    return values.get("provided", 0), values.get("drained", 0)


def queues(frame):
    return economy(frame).get("queues") or ()


def buildable(queue):
    return queue.get("buildable") or ()


def is_idle_queue(queue):
    return queue.get("current") is None and not queue.get("ready")


def support_actor(frame):
    """The player actor, which also holds the classic production queues."""
    holders = queues(frame)
    return holders[0]["actor"] if holders else None


def resource_cells(frame):
    return [(c["x"], c["y"]) for c in economy(frame).get("resourceCells") or ()]


def placement_mask(frame, queue):
    """Legal top-left cells for the queue's finished building, as a relative cell mask."""
    mask = np.zeros((MAP, MAP), dtype=bool)
    if packed := queue.get("placementMask"):
        left, top, right, bottom = bounds(frame)
        width, height = right - left, bottom - top
        bits = np.unpackbits(np.frombuffer(base64.b64decode(packed), np.uint8), count=width * height)
        bits = bits.reshape(height, width)[:MAP, :MAP]
        mask[:bits.shape[0], :bits.shape[1]] = bits
    return mask.reshape(-1)


def bins(frame, channel):
    """One engine grid channel in the fixed 32 by 32 layout; cells outside the map count zero."""
    grid = frame["grid"]
    values = np.asarray(grid[channel], np.int16).reshape(grid["height"], grid["width"])[:GRID, :GRID]
    out = np.zeros((GRID, GRID), np.int16)
    out[:values.shape[0], :values.shape[1]] = values
    return out.reshape(-1)


def rel_cell(frame, x, y):
    """Relative index of an absolute cell, or -1 outside the map or the network's cell space."""
    left, top, right, bottom = bounds(frame)
    x, y = x - left, y - top
    if 0 <= x < min(right - left, MAP) and 0 <= y < min(bottom - top, MAP):
        return y * MAP + x
    return -1


def abs_cell(frame, index):
    left, top, _, _ = bounds(frame)
    return left + index % MAP, top + index // MAP


def bin_of(frame, x, y):
    index = rel_cell(frame, x, y)
    return -1 if index < 0 else index // MAP // SIDE * GRID + index % MAP // SIDE
