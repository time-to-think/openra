"""Drive one seat with a ra-tokenplay-v1 network.

The network only scores choices. This host encodes token observations, samples the heads with
draws keyed by match seed, slot and tick, and expands the chosen actions into legal orders:

- the base policy, at every observation, for production, placement and support commands;
- the building head, every 16 ticks, for the Building queue;
- the army head, every 48 ticks, for all ground combat units;
- the strike head, on the army's schedule, for combat aircraft.

Observations must come from an engine run with ``OPENRA_POLICY_TOKENS=1``. The network was
trained and evaluated with ``OPENRA_POLICY_INTERVAL=4``.
"""

import json
import warnings

from .actions import decode, latest_per_actor, without_army
from .aircraft import Aircraft
from .army import ArmyCommander
from .contract import WEIGHT_NAMES
from .features import GameState, encode
from .policy import BasePolicy
from .production import BuildingHead
from .vocab import NOOP


class Controller:
    def __init__(self, model, slot, seed, spawns=()):
        weights = dict(zip(WEIGHT_NAMES, json.loads(model.metadata["weights"]), strict=True))
        self.history, self.spawns = GameState(), spawns
        self.base, self.buildings = BasePolicy(model, seed, slot), BuildingHead(model, seed, slot)
        # Formation geometry lives in this host; the other coefficients are part of the graph.
        self.army = ArmyCommander(model, seed, slot, spawns, weights["formation"])
        self.aircraft = Aircraft(model, seed, slot) if weights["air"] else None
        self.started = False

    def orders(self, frame):
        """Return the engine orders for one observation."""
        if not self.started:
            self._start(frame)
        tick = frame["tick"]
        arrays, view = encode(frame, self.history)
        actions = without_army(self.base.act(arrays, view), view)
        actions += self.buildings.step(frame)
        army_due = self.army.due(tick)
        actions += self.army.step(view)
        if army_due and self.aircraft:
            actions += self.aircraft.step(arrays, view)
        batches = latest_per_actor([decode(chosen, view) for chosen in actions])
        if not actions:
            self.history.commit(tick, NOOP)
        for chosen, orders in zip(actions, batches):
            self.history.commit(tick, chosen["type"], [order["actor"] for order in orders])
        return [order for orders in batches for order in orders]

    def _start(self, frame):
        self.started = True
        if not self.spawns:
            self.spawns = [(s["x"], s["y"]) for s in frame["map"].get("spawns") or ()]
            self.army.state.spawns = self.spawns
        if not self.spawns:
            warnings.warn("Tokenplay has no map spawn points, so the army cannot target unexplored starts",
                          RuntimeWarning, stacklevel=3)


def make_controller(model, slot, seed, spawns=()):
    """Create the controller of one seat for one match.

    ``spawns`` lists the map's public spawn cells (see :func:`.spawns.map_spawns`). Without it,
    the controller reads ``map.spawns`` from the first frame if the engine provides it.
    """
    return Controller(model, slot, seed, [tuple(spawn) for spawn in spawns])
