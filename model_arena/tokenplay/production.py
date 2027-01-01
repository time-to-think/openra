"""The building head: picks the next structure, or waits, whenever the Building queue is idle."""

import numpy as np

from . import frames as F
from .actions import action
from .contract import BUILDINGS
from .features import TRAINED_TICKS
from .sampling import choose, digest_key
from .vocab import ACTOR_ITEMS, ITEM_INDEX, PRODUCE, PRODUCTION, STRUCTURES


INTERVAL, INCOME_WINDOW = 16, 480
QUEUES = ("Building", "Defense", "Infantry", "Vehicle", "Aircraft", "Ship")
SUMMARY = ("powr", "apwr", "proc", "weap", "fix", "dome", "barr", "tent", "kenn", "stek", "atek", "fact")
CLASS_ITEMS = [ITEM_INDEX[name] for name in BUILDINGS[1:]]
ACTOR_INDEX = {name: i for i, name in enumerate(ACTOR_ITEMS)}

# Unit costs that scaled the army value during training. Structures and economy vehicles count zero.
COSTS = {
    "v2rl": 900, "1tnk": 700, "2tnk": 850, "3tnk": 1150, "4tnk": 2000, "arty": 850, "jeep": 500, "apc": 850,
    "mnly": 800, "truk": 500, "mgg": 1000, "mrj": 1000, "ttnk": 1350, "ftrk": 600, "dtrk": 2500, "ctnk": 1350,
    "qtnk": 2000, "stnk": 1000, "dog": 200, "e1": 100, "e2": 150, "e3": 300, "e4": 300, "e6": 400, "spy": 500,
    "e7": 1800, "medi": 200, "mech": 500, "thf": 500, "shok": 350, "mig": 2000, "yak": 1350, "tran": 900,
    "heli": 2000, "hind": 1500, "mh60": 1500, "ss": 950, "msub": 2000, "dd": 1000, "ca": 2400, "lst": 500, "pt": 500,
}


class BuildingHead:
    def __init__(self, model, seed, slot):
        self.model, self.seed, self.slot, self.next_tick = model, seed, slot, 0
        self.known, self.earnings = {}, []

    def step(self, frame):
        """Production actions of the decision at this frame, or none between decisions."""
        tick = frame["tick"]
        self._observe(frame, tick)
        if tick < self.next_tick:
            return []
        self.next_tick = tick + INTERVAL
        known, buildable = self._items(frame)
        legal = np.concatenate(([True], buildable[CLASS_ITEMS]))
        queues = [q for q in F.queues(frame) if q["type"] == "Building"]
        if not any(map(F.is_idle_queue, queues)) or not legal[1:].any():
            return []
        own = [a["type"] for a in F.own_actors(frame)]
        counts = np.array([0, *(own.count(name) for name in BUILDINGS[1:])], np.float32)
        logits = self.model.run(["buildings"], dict(
            building_features=self._features(frame, known, buildable)[None], building_counts=counts[None],
            tick=np.array([tick], np.float32), harvesters=np.array([own.count("harv")], np.float32)))[0][0]
        draws = np.random.default_rng(digest_key(f"{self.seed}|{self.slot}|{tick}|Building|c23-ph"))
        choice = choose(logits, legal, draws.random(len(legal)))
        return [action(PRODUCE, item=CLASS_ITEMS[choice - 1])] if choice else []

    def _observe(self, frame, tick):
        for queue in F.queues(frame):
            self.known.setdefault(queue["type"], set()).update(ACTOR_INDEX.keys() & set(F.buildable(queue)))
        self.earnings.append((tick, F.economy(frame).get("earned", 0)))
        self.earnings = [entry for entry in self.earnings if entry[0] >= tick - INCOME_WINDOW]

    def _items(self, frame):
        """Items whose technology is known in an existing queue, and items an idle queue can start."""
        known, buildable = np.zeros((2, len(ACTOR_ITEMS)), dtype=bool)
        for queue in F.queues(frame):
            known[[ACTOR_INDEX[name] for name in self.known[queue["type"]]]] = True
            if F.is_idle_queue(queue):
                buildable[[ACTOR_INDEX[name] for name in F.buildable(queue) if name in ACTOR_INDEX]] = True
        return known, buildable

    def _features(self, frame, known, buildable):
        own, visible, fogged = F.own_actors(frame), F.visible_enemies(frame), F.remembered(frame)
        kinds = [a["type"] for a in own]
        (money, ore), (provided, drained) = F.cash(frame), F.power(frame)
        structures = sum(a["type"] in STRUCTURES for a in (*visible, *fogged))
        income = self.earnings[-1][1] - self.earnings[0][1]
        general = np.array([
            frame["tick"] / TRAINED_TICKS, min(money / 5000, 4), min(ore / 5000, 4), provided / 200, drained / 200,
            provided >= drained, sum(kind in STRUCTURES for kind in kinds) / 20, "fact" in kinds,
            sum(kind in PRODUCTION for kind in kinds) / 6, kinds.count("harv") / 6, kinds.count("proc") / 4,
            min(income / 2000, 4), sum(map(F.is_army_unit, own)) / 30, sum(map(F.is_enemy_unit, visible)) / 20,
            structures / 20, structures > 0, sum(kind not in STRUCTURES for kind in kinds) / 40,
        ], np.float32)
        counts = np.minimum([kinds.count(name) for name in ACTOR_ITEMS], 30)
        queues = np.zeros((len(QUEUES), 3), np.float32)
        for queue in F.queues(frame):
            if queue["type"] in QUEUES:
                row = queues[QUEUES.index(queue["type"])]
                row[:] = np.maximum(row, [1, F.is_idle_queue(queue), bool(queue.get("ready"))])
        surplus = general[3] - general[4]
        summary = [
            *general[1:5], surplus, surplus < 0, *(counts[ACTOR_INDEX[name]] / 4 for name in SUMMARY),
            counts[ACTOR_INDEX["harv"]] / 6, counts @ [COSTS.get(name, 0) for name in ACTOR_ITEMS] / 10000,
            general[12], general[0], general[15], general[11],
        ]
        return np.concatenate([general, known, buildable, counts / 10, queues.reshape(-1), summary]).astype(np.float32)
