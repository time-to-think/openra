"""The army head: moves units between a home and a field group and gives each group one command."""

from math import dist

import numpy as np

from . import frames as F
from .actions import action
from .army_features import HOME, TARGETS, ArmyState, observe
from .formation import split
from .sampling import choose, stream
from .vocab import ATTACK_MOVE, MOVE


INTERVAL = 48  # ticks between decisions
NONE, COMMIT, RECALL = range(3)
HOLD, WALK, MARCH = range(3)
ORDER_TYPES = {HOLD: ATTACK_MOVE, WALK: MOVE, MARCH: ATTACK_MOVE}
HOLD_RADIUS, ARRIVE_RADIUS, SNAP_RADIUS = 8, 4, 4


def _snap(view, kind, cell):
    """Relative index of the nearest legal cell within ``SNAP_RADIUS``, or -1."""
    mask, (x, y) = view.cell_mask(kind), map(round, cell)
    reach = range(-SNAP_RADIUS, SNAP_RADIUS + 1)
    best = min(((dx * dx + dy * dy, dy, dx) for dy in reach for dx in reach
                if (index := F.rel_cell(view.frame, x + dx, y + dy)) >= 0 and mask[index]), default=None)
    return -1 if best is None else F.rel_cell(view.frame, x + best[2], y + best[1])


class ArmyCommander:
    def __init__(self, model, seed, slot, spawns, formation):
        self.model, self.seed, self.slot, self.formation = model, seed, slot, formation
        self.state, self.field, self.last, self.next_tick = ArmyState(spawns), set(), {}, 0

    def due(self, tick):
        return tick >= self.next_tick

    def step(self, view):
        """Group actions of the decision at this frame, or none between decisions."""
        frame = view.frame
        tick = frame["tick"]
        if not self.due(tick):
            return []
        self.next_tick = tick + INTERVAL
        units = [a for a in F.own_actors(frame) if F.is_army_unit(a)]
        self.field &= {a["id"] for a in units}
        groups = self._groups(units)
        cells, valid, features = observe(frame, self.state, groups)
        if not units:
            return []
        operation, commands, targets, keep = self._decide(features, valid, groups, tick)
        self._transfer(operation, groups, cells[HOME], keep)
        actions = []
        # A transfer empties its source as far as the network knows, so the reserve keeps its old order.
        emptied = {COMMIT: 0, RECALL: 1}.get(operation)
        for index, members in enumerate(self._groups(units)):
            command, target = commands[index], targets[index]
            if members and index != emptied:
                actions += self._order(view, members, command, cells[HOME if command == HOLD else target])
        return actions

    def _groups(self, units):
        return [[a for a in units if (a["id"] in self.field) == in_field] for in_field in (False, True)]

    def _decide(self, features, valid, groups, tick):
        sizes = [len(group) for group in groups]
        rng = stream(self.seed, self.slot, tick, 2, "alc")
        draws = rng.random(3), rng.random((2, 3)), rng.random((2, TARGETS))
        feeds = dict(army_features=features[None], valid_targets=valid[None],
                     home_count=np.array(sizes[:1], np.float32), field_count=np.array(sizes[1:], np.float32))
        logits, keep = self.model.run(["army_op", "reserve_keep"], feeds)
        operation = choose(logits[0], [True, sizes[0] > 0, sizes[1] > 0], draws[0])
        commands, targets = self.model.run(
            ["army_cmd", "army_target"], {**feeds, "operation": np.array([operation], np.int64)})
        any_target = bool(valid.any())
        chosen = [choose(commands[0, g], [True, any_target, any_target], draws[1][g]) for g in range(2)]
        cells = [choose(targets[0, g], valid, draws[2][g]) for g in range(2)]
        return operation, chosen, cells, int(keep[0, operation])

    def _transfer(self, operation, groups, home, keep):
        """Move a whole group except the reserve that the network keeps in place."""
        if operation == NONE:
            return
        source = groups[0] if operation == COMMIT else groups[1]
        ranked = sorted(source, key=lambda a: (dist(F.cell(a), home), a["id"]))
        if operation == COMMIT:
            self.field |= {a["id"] for a in ranked[keep:]}
        else:
            self.field = {a["id"] for a in ranked[len(ranked) - keep:]}

    def _order(self, view, members, command, cell):
        """Order members whose command changed and idle members that have not arrived."""
        kind = ORDER_TYPES[command]
        index = -1 if cell is None else _snap(view, kind, cell)
        if index < 0:
            return []
        target, rows = F.abs_cell(view.frame, index), []
        for actor in members:
            distance, row = dist(F.cell(actor), target), view.own_index.get(actor["id"])
            if row is None or command == HOLD and distance <= HOLD_RADIUS:
                continue
            stale = self.last.get(actor["id"]) != (command, target)
            if stale or actor.get("idle") and distance > ARRIVE_RADIUS:
                rows.append(row)
                self.last[actor["id"]] = command, target
        if not rows:
            return []
        order = action(kind, select=sorted(rows), target_cell=index)
        if command == MARCH and self.formation > 0:
            return split(view, members, order, self.formation)
        return [order]
