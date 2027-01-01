"""Limit one Tokenplay seat to what its player can know during a match on a map with empty seats.

Engine actor IDs count every actor created so far. An empty seat creates none, so the first own ID
tells which seats are occupied, and later IDs count hidden enemy production. The policy sees labels in
order of first sight instead, and its orders are translated back. Public spawn cells may be passed to
the policy, but never the chosen seat pair. The match seed is not part of an observation. A host that
hands it to a controller for sampling must keep it out of the policy's decisions.
"""

FRAME = ("kind", "version", "slot", "episode", "tick", "rejectedOrders")
MAP = ("left", "top", "right", "bottom", "spawns")
GRID = ("width", "height", "cellsPerBin", "explored", "visible", "resources", "passable")
# killsCost is left out because it confirms kills under fog.
ECONOMY = ("cash", "resources", "earned", "spent", "resourceCells", "supportPowers", "deathsCost")
POWER = ("provided", "drained")
QUEUE = ("actor", "type", "buildable", "current", "ready", "queued", "placementMask", "placementBuilding", "progress")
DELIVERY = ("actor", "delivered")
APPEARANCE = ("type", "cellX", "cellY", "x", "y", "z", "facing", "hp", "maxHp")
ENEMY = ("id", "own", *APPEARANCE, "idle", "speed", "legalActions", "attackTargets", "activity", "cargo")
OWN = (*ENEMY, "owner")


def _pick(source, keys):
    return {key: source[key] for key in keys if key in source}


class BlindController:
    """Hide the opponent's identity from ``inner``, the controller of one seat for one match."""

    def __init__(self, inner):
        self.inner, self.labels, self.ids = inner, {}, {}

    def orders(self, frame):
        """Return the engine orders of the wrapped controller for one observation."""
        return [self._restore(order) for order in self.inner.orders(self._observe(frame))]

    def _restore(self, order):
        # A value that is no label becomes null. The engine rejects it without shifting later order indices.
        return dict(order, **{key: self.ids.get(order[key]) if type(order[key]) is int else None
                              for key in ("actor", "target") if key in order})

    def _label(self, ident):
        if ident not in self.labels:
            self.labels[ident] = len(self.labels) + 1
            self.ids[self.labels[ident]] = ident
        return self.labels[ident]

    def _observe(self, frame):
        seen = _pick(frame, FRAME)
        for key, keys in (("map", MAP), ("grid", GRID)):
            if key in frame:
                seen[key] = _pick(frame[key], keys)
        # Own labels come first, so that they depend on the enemies seen earlier only.
        actors = frame.get("actors", ())
        own = [dict(_pick(a, OWN), id=self._label(a["id"]))
               for a in sorted((a for a in actors if a["own"]), key=lambda a: a["id"])]
        if "economy" in frame:
            seen["economy"] = self._economy(frame["economy"])
        enemies = self._enemies([a for a in actors if not a["own"]])
        if "actors" in frame:
            seen["actors"] = sorted(own, key=lambda a: a["id"]) + enemies
        if "frozen" in frame:
            seen["frozen"] = self._enemies(frame["frozen"])
        for actor in own:
            if actor.get("attackTargets"):
                actor["attackTargets"] = sorted(map(self._label, actor["attackTargets"]))
        return seen

    def _economy(self, economy):
        seen = _pick(economy, ECONOMY)
        if "power" in economy:
            seen["power"] = _pick(economy["power"], POWER)
        for key, keys in (("queues", QUEUE), ("harvesterDeliveries", DELIVERY)):
            if key in economy:
                seen[key] = [dict(_pick(item, keys), actor=self._label(item["actor"])) for item in economy[key]]
        return seen

    def _enemies(self, actors):
        # The engine lists actors by ID. Simultaneous first sights are labeled by what is visible instead.
        fresh = [a for a in actors if a["id"] not in self.labels]
        for actor in sorted(fresh, key=lambda a: repr([a.get(key) for key in APPEARANCE])):
            self._label(actor["id"])
        seen = [dict(_pick(a, ENEMY), id=self._label(a["id"]), owner="Enemy") for a in actors]
        return sorted(seen, key=lambda a: a["id"])
