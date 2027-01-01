"""Approach lanes that the network's tower coefficient favors when it places a defense."""

import numpy as np

from .features import ENEMY_BUILDINGS, ENEMY_UNITS, OWN_BUILDINGS
from .vocab import GRID, ITEM_INDEX, MAP, SIDE


TOWERS = frozenset(ITEM_INDEX[name] for name in ("ftur", "tsla", "sam"))
NEAR, FAR, WIDTH = 6, 16, 5  # covered span of a lane and its softness, in cells


def _centers(channel):
    """Occupied bins of a grid channel as cell coordinates with their actor counts."""
    y, x = np.nonzero(channel)
    return np.column_stack((x, y)) * SIDE + SIDE // 2, channel[y, x].astype(float)


def lanes(grid, cell_mask):
    """Coverage of the enemy's approach per legal cell, shaped (bins, cells per bin)."""
    scores = np.zeros(MAP * MAP)
    home, weight = _centers(grid[OWN_BUILDINGS])
    if len(home):
        origin = np.average(home, axis=0, weights=weight)
        sources, counts = _centers(grid[ENEMY_UNITS])
        if not len(sources):
            sources, counts = _centers(grid[ENEMY_BUILDINGS])
        if not len(sources):
            # Before contact, assume an approach through the center of the trained cell space.
            sources, counts = np.full((1, 2), (MAP - 1) / 2), np.ones(1)
        rays = sources - origin
        distance = np.linalg.norm(rays, axis=1)
        direction = rays / distance.clip(min=1)[:, None]
        cells = np.flatnonzero(cell_mask)
        offsets = np.column_stack((cells % MAP, cells // MAP)) - origin
        along = (offsets @ direction.T).clip(NEAR, FAR)
        gap = offsets[:, None, :] - along[:, :, None] * direction
        coverage = np.exp(-np.sum(gap ** 2, axis=2) / (2 * WIDTH ** 2))
        scores[cells] = np.average(coverage, axis=1, weights=counts / (6 + distance))
    bins = scores.reshape(GRID, SIDE, GRID, SIDE).transpose(0, 2, 1, 3)
    return bins.reshape(GRID * GRID, SIDE * SIDE).astype(np.float32)
