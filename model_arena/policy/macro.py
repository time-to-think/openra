from .field import (
    AIR,
    ARMOR,
    INFANTRY,
    STRUCTURES,
    Controller,
    teams,
    wallet,
)
from .orders import production

ITEMS = ("e1", "e2", "e3", "harv", "apc", "ftrk")
TARGETS = ("army", "barracks", "factory")
WAIT = len(ITEMS)
TACTICS = WAIT + 1
TACTICAL_INTERVAL = 128


def building_health(team):
    return sum(a["hp"] for a in team if a["type"] in STRUCTURES)


def features(frame, own, enemy, queues, tactical, target):
    def count(actors, kinds):
        return min(sum(a["type"] in kinds for a in actors) / 8, 1)

    readings = []
    for actors in (own, enemy):
        army = [a for a in actors if a["type"] in INFANTRY + ARMOR]
        barracks = next((a for a in actors if a["type"] == "barr"), None)
        # OpenRA's world position is the building center, independent of its footprint anchor.
        center_x = 0
        if barracks:
            center_x = barracks["x"] / 1024
            if frame["slot"] != "Multi0":
                center_x = frame["map"]["left"] + frame["map"]["right"] - center_x
        readings.extend(
            [
                count(actors, ("e1",)),
                count(actors, ("e2",)),
                count(actors, ("e3",)),
                count(actors, ARMOR),
                count(actors, ("harv",)),
                bool(barracks),
                any(a["type"] == "weap" for a in actors),
                building_health(actors) / 300_000,
                sum(a["hp"] / a["maxHp"] for a in army) / 8,
                center_x / 24,
            ]
        )
    return [
        *readings,
        min(wallet(frame) / 900, 2),
        min(frame["tick"] / 3200, 3),
        *(
            any(q["current"] is None and q["type"] == name for q in queues)
            for name in ("Infantry", "Vehicle")
        ),
        *(item == target for item in TARGETS),
        tactical,
        *(any(item in q["buildable"] for q in queues) for item in ("e2", "e3", "harv")),
    ]


class DecisionController(Controller):
    def __init__(self):
        super().__init__()
        self.last_tactic = -TACTICAL_INTERVAL

    def observe(self, frame):
        own, enemy = teams(frame)
        production_orders = [[] for _ in ITEMS]
        queues = frame["economy"]["queues"]
        unused = [q for q in queues if q["current"] is None]
        for i, item in enumerate(ITEMS):
            for queue in unused:
                if item in queue["buildable"]:
                    production_orders[i] = production(queue, "produce", item)
                    break

        ground_enemies = [a for a in enemy if a["type"] not in AIR]
        tactical = (
            ground_enemies
            and any("attack" in a["legalActions"] for a in own)
            and frame["tick"] - self.last_tactic >= TACTICAL_INTERVAL
        )
        if tactical:
            mask = [False] * TACTICS + [True] * len(TARGETS)
        else:
            mask = (
                [bool(orders) for orders in production_orders]
                + [True]
                + [False] * len(TARGETS)
            )
        obs = features(frame, own, enemy, queues, bool(tactical), self.attack)
        return own, ground_enemies, production_orders, obs, mask

    def order(self, frame, own, enemy, production_orders, action):
        orders = production_orders[action] if action < WAIT else []
        if action >= TACTICS:
            self.attack = TARGETS[action - TACTICS]
            self.last_tactic = frame["tick"]
        return orders + self.field_orders(frame, own, enemy)
