"""Which action types, items, actors and target cells one observation allows."""

import numpy as np

from . import frames as F
from .vocab import (
    ATTACK, ATTACK_MOVE, CANCEL, HARVEST, ITEMS, ITEM_INDEX, ITEM_TYPES, MAP, MOVE, NOOP, PLACE, PRODUCE,
    RALLY, SELECT_TYPES, SUPPORT, SUPPORT_KEYS, TYPES,
)


def producible(queue):
    return [item for item in F.buildable(queue) if item in ITEM_INDEX]


def cancellable(queue):
    return [item for item in queue.get("queued") or () if item in ITEM_INDEX]


def placeable(frame, queue):
    """The finished building of a queue, if it has a legal cell."""
    item = queue.get("placementBuilding") or queue.get("current")
    if item in ITEM_INDEX and queue.get("ready") and F.placement_mask(frame, queue).any():
        return item
    return None


def supports(frame):
    if F.support_actor(frame) is None:
        return []
    powers = F.economy(frame).get("supportPowers") or ()
    return sorted({p["key"] for p in powers if p.get("ready") and p["key"] in SUPPORT_KEYS})


def item_mask(frame):
    mask = np.zeros((len(TYPES), len(ITEMS)), dtype=bool)
    for queue in F.queues(frame):
        placed = placeable(frame, queue)
        for action, items in ((PRODUCE, producible(queue)), (CANCEL, cancellable(queue)),
                              (PLACE, [placed] if placed else [])):
            mask[action, [ITEM_INDEX[item] for item in items]] = True
    mask[SUPPORT, [ITEM_INDEX[key] for key in supports(frame)]] = True
    return mask


def token_mask(frame, own):
    """Legal action types per own token. Queue actions belong to the actor holding the queue."""
    legal = np.zeros((len(own), len(TYPES)), dtype=bool)
    legal[:, NOOP] = True
    holders = {action: set() for action in ITEM_TYPES}
    for queue in F.queues(frame):
        for action, found in ((PRODUCE, producible(queue)), (PLACE, placeable(frame, queue)),
                              (CANCEL, cancellable(queue))):
            if found:
                holders[action].add(queue["actor"])
    if supports(frame):
        holders[SUPPORT].add(F.support_actor(frame))
    for row, actor in enumerate(own):
        names = set(F.legal_actions(actor))
        for action in SELECT_TYPES:
            legal[row, action] = TYPES[action] in names
        for action in ITEM_TYPES:
            legal[row, action] = actor["id"] in holders[action]
    return legal


def type_mask(legal, items, has_target, has_resources):
    mask = np.zeros(len(TYPES), dtype=bool)
    mask[NOOP] = True
    mask[list(SELECT_TYPES)] = legal[:, list(SELECT_TYPES)].any(0)
    mask[list(ITEM_TYPES)] = items[list(ITEM_TYPES)].any(1)
    mask[ATTACK] &= has_target
    mask[HARVEST] &= has_resources
    return mask


def _in_bounds(frame):
    left, top, right, bottom = F.bounds(frame)
    mask = np.zeros((MAP, MAP), dtype=bool)
    mask[:bottom - top, :right - left] = True
    return mask.reshape(-1)


def cell_mask(frame, action, item=-1):
    """Legal relative target cells of an action type; ``item`` is an ITEMS index or -1."""
    if action in (MOVE, ATTACK_MOVE, RALLY, SUPPORT):
        return _in_bounds(frame)
    mask = np.zeros(MAP * MAP, dtype=bool)
    if action == HARVEST:
        cells = [F.rel_cell(frame, x, y) for x, y in F.resource_cells(frame)]
        mask[[index for index in cells if index >= 0]] = True
    elif action == PLACE and item >= 0:
        for queue in F.queues(frame):
            if placeable(frame, queue) == ITEMS[item]:
                mask |= F.placement_mask(frame, queue)
    return mask
