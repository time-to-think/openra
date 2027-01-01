"""Aircraft strikes, sampled from the same network on an observation without remembered enemies."""

import numpy as np

from . import frames as F
from .actions import action
from .features import ENEMY_BUILDINGS
from .policy import observation_feeds, pad
from .sampling import stream
from .vocab import ATTACK, BUILDING_BUSY, GRID, MAX_OWN, STRUCTURES


STRIKERS = frozenset(("mig", "yak", "hind", "heli"))


def _without_fogged(arrays, frame):
    """Hide structures under fog from the tokens, the grid and the token counts."""
    visible = arrays["enemy_feat"][:, 7] == 0
    scalars, grid = arrays["scalars"].copy(), arrays["grid"].copy()
    scalars[BUILDING_BUSY + 7] = 0
    bins = [F.bin_of(frame, *F.cell(a)) for a in F.visible_enemies(frame) if a["type"] in STRUCTURES]
    counts = np.bincount([index for index in bins if index >= 0], minlength=GRID * GRID)
    grid[ENEMY_BUILDINGS] = np.minimum(counts, 9).reshape(GRID, GRID)
    return dict(arrays, enemy_feat=arrays["enemy_feat"][visible], enemy_type=arrays["enemy_type"][visible],
                scalars=scalars, grid=grid)


class Aircraft:
    def __init__(self, model, seed, slot):
        self.model, self.seed, self.slot, self.last = model, seed, slot, {}

    def step(self, arrays, view):
        rows = [row for row, a in enumerate(view.own)
                if a["type"] in STRIKERS and view.legal[row, ATTACK] and view.targets[row]]
        if not rows:
            return []
        feeds = observation_feeds(_without_fogged(arrays, view.frame))
        feeds["action_type"] = np.array([ATTACK], np.int64)
        feeds["selection_legal"] = pad(arrays["own_legal"][:, ATTACK], MAX_OWN, bool)
        gate, selection = self.model.run(["air_gate", "selection"], feeds)
        rng = stream(self.seed, self.slot, view.frame["tick"], "c32-air", "alc")
        actions = []
        for row in rows:
            # The pointer noise is drawn only for a launched aircraft, which fixes the stream's order.
            if float(gate[0]) + rng.logistic() <= 0 or selection[0, row] + rng.logistic() <= 0:
                continue
            selected = np.zeros((1, MAX_OWN), bool)
            selected[0, row] = True
            scores = self.model.run(["target"], {**feeds, "selected": selected})[0][0]
            legal = np.flatnonzero(view.attackable([row]))
            token = int(legal[np.argmax(scores[legal] + rng.gumbel(size=len(legal)))])
            actor, target = view.own[row], view.enemy[token][0]["id"]
            if self.last.get(actor["id"]) == target and not actor.get("idle"):
                continue
            self.last[actor["id"]] = target
            actions.append(action(ATTACK, select=[row], target_token=token))
        return actions
