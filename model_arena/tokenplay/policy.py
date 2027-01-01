"""The base policy: production, placement, support powers, harvesters and building commands.

One decision is up to four microsteps on the same observation. Each microstep runs the network
again for every choice that later heads condition on: gate and type, item, actors, coarse bin
and fine cell.
"""

import numpy as np

from .actions import action, decode
from .sampling import policy_key, policy_noise, sigmoid
from .towers import TOWERS, lanes
from .vocab import (
    ATTACK, ATTACK_MOVE, CANCEL, CELL_TYPES, GRID, ITEM_INDEX, ITEM_TYPES, MAP, MAX_ENEMY, MAX_OWN, MICROSTEPS,
    MOVE, NOOP, PLACE, PRODUCE, SELECT_TYPES, SELL, SIDE, TYPES, unit_index,
)
from .contract import BUILDINGS


# Separate heads own unit combat and the Building queue. Selling was never enabled in play.
EXCLUDED_TYPES = [MOVE, ATTACK_MOVE, ATTACK, SELL]
BUILDING_ITEMS = [ITEM_INDEX[name] for name in BUILDINGS[1:]]
INFANTRY = [unit_index(name) for name in ("e1", "e2", "e3", "e4", "dog")]
ARMOR = [unit_index(name) for name in ("3tnk", "v2rl", "4tnk")]
SPLASH = [unit_index(name) for name in ("arty", "v2rl", "e2", "e4", "ftur", "4tnk")]


def pad(rows, size, dtype):
    rows = np.asarray(rows)
    out = np.zeros((1, size, *rows.shape[1:]), dtype)
    out[0, :len(rows)] = rows
    return out


def scalar(value, dtype=np.float32):
    return np.array([value], dtype)


def observation_feeds(arrays):
    """Padded observation inputs shared by every run on one frame."""
    own, enemy = len(arrays["own_type"]), len(arrays["enemy_type"])
    return dict(
        own_feat=pad(arrays["own_feat"], MAX_OWN, np.float32),
        own_type=pad(arrays["own_type"], MAX_OWN, np.int64),
        own_activity=pad(arrays["own_activity"], MAX_OWN, np.int64),
        own_valid=pad(np.ones(own, bool), MAX_OWN, bool),
        enemy_feat=pad(arrays["enemy_feat"], MAX_ENEMY, np.float32),
        enemy_type=pad(arrays["enemy_type"], MAX_ENEMY, np.int64),
        enemy_valid=pad(np.ones(enemy, bool), MAX_ENEMY, bool),
        grid=arrays["grid"][None].astype(np.float32), scalars=arrays["scalars"][None],
    )


def production_feeds(arrays, tick):
    """Army composition read by the production coefficients inside the graph."""
    def count(side, kinds):
        return scalar(np.isin(arrays[side], kinds).sum())

    return dict(
        tick=scalar(tick), harvesters=count("own_type", [unit_index("harv")]),
        infantry_count=count("own_type", INFANTRY), armor_count=count("own_type", ARMOR),
        splash_count=count("enemy_type", SPLASH),
    )


def _by_bin(mask):
    return mask.reshape(GRID, SIDE, GRID, SIDE).transpose(0, 2, 1, 3).reshape(GRID * GRID, SIDE * SIDE)


class BasePolicy:
    def __init__(self, model, seed, slot):
        self.model, self.seed, self.slot = model, seed, slot

    def act(self, arrays, view):
        """Sample the actions of one decision."""
        tick = view.frame["tick"]
        types, items = arrays["type_mask"].copy(), arrays["item_mask"].copy()
        types[EXCLUDED_TYPES] = False
        for kind in (PRODUCE, CANCEL):
            items[kind, BUILDING_ITEMS] = False
            types[kind] &= items[kind].any()
        shared = {**observation_feeds(arrays), **production_feeds(arrays, tick)}
        issued, counts, actions = np.zeros(MAX_OWN, bool), np.zeros(len(TYPES)), []
        for step in range(MICROSTEPS):
            micro = np.concatenate(([step / (MICROSTEPS - 1)], counts / MICROSTEPS)).astype(np.float32)
            feeds = {**shared, "own_issued": issued[None].copy(), "micro": micro[None],
                     "type_mask": types[None].copy(), "item_mask": items[None].copy()}
            noise = policy_noise(policy_key(self.seed, self.slot, tick, step))
            chosen = self._microstep(feeds, view, arrays, noise)
            if chosen is None:
                break
            actions.append(chosen)
            kind, item = chosen["type"], chosen["item"]
            counts[kind] += 1
            commanded = {order["actor"] for order in decode(chosen, view)}
            issued[[row for row, a in enumerate(view.own) if a["id"] in commanded]] = True
            if item >= 0:
                # The engine rejects an identical queue request within one reply.
                items[kind, item] = False
                types[kind] &= items[kind].any()
        return actions

    def _run(self, name, feeds):
        return self.model.run([name], feeds)[0][0]

    def _microstep(self, feeds, view, arrays, noise):
        legal_types = feeds["type_mask"][0]
        if not legal_types[NOOP + 1:].any():
            return None
        gate, logits = self.model.run(["gate", "types"], feeds)
        if not noise["gate"][0] < sigmoid(gate[0]):
            return None
        kind = int(np.argmax(logits[0] + noise["type"]))
        chosen = action(kind)
        feeds = {**feeds, "action_type": scalar(kind, np.int64)}
        if kind in ITEM_TYPES:
            chosen["item"] = int(np.argmax(self._run("items", feeds) + noise["item"]))
            feeds["item_id"] = scalar(chosen["item"], np.int64)
        if kind in SELECT_TYPES:
            legal = pad(arrays["own_legal"][:, kind], MAX_OWN, bool)
            logits = self._run("selection", {**feeds, "selection_legal": legal})
            selected = legal[0] & (noise["select"].astype(np.float32) < sigmoid(logits))
            if not selected.any():
                selected[int(np.argmax(logits))] = True
            chosen["select"] = np.flatnonzero(selected).tolist()
            feeds["selected"] = selected[None]
        if kind in CELL_TYPES:
            chosen["target_cell"] = self._cell(feeds, view, arrays, chosen, noise)
        return chosen

    def _cell(self, feeds, view, arrays, chosen, noise):
        mask = view.cell_mask(chosen["type"], chosen["item"])
        if not mask.any():
            return -1
        feeds = {**feeds, "cell_mask": mask[None]}
        if chosen["type"] == PLACE and chosen["item"] in TOWERS:
            feeds["tower_lanes"] = lanes(arrays["grid"], mask)[None]
        coarse = int(np.argmax(self._run("coarse", feeds) + noise["coarse"]))
        fine = int(np.argmax(self._run("fine", {**feeds, "cell_bin": scalar(coarse, np.int64)}) + noise["fine"]))
        y, x = (SIDE * part + offset for part, offset in zip(divmod(coarse, GRID), divmod(fine, SIDE)))
        return y * MAP + x
