"""Translate shared economy and combat behavior into native orders."""

INFANTRY = ("e1", "e2", "e3", "e4", "e7", "shok", "spy", "thf", "medi", "mech")
ARMOR = ("apc", "ftrk", "3tnk", "4tnk", "v2rl", "1tnk", "2tnk", "jeep", "ttnk", "stnk")
AIR = ("yak", "mig", "heli", "hind", "tran", "u2", "badr")
STRUCTURES = ("barr", "weap", "proc", "powr", "fact", "fix", "dome")


def teams(frame):
    return (
        [a for a in frame["actors"] if a["own"]],
        [a for a in frame["actors"] if not a["own"]],
    )


def wallet(frame):
    return frame["economy"]["cash"] + frame["economy"]["resources"]


def side_x(frame, x):
    return (
        x
        if frame["slot"] == "Multi0"
        else frame["map"]["left"] + frame["map"]["right"] - 1 - x
    )


def distance(a, b):
    return abs(a["x"] - b["x"]) + abs(a["y"] - b["y"])


class Controller:
    def __init__(self):
        self.attack = "army"
        self.targets = {}

    def field_orders(self, frame, own, enemy):
        orders = []
        resources = frame["economy"]["resourceCells"]
        for actor in own:
            if resources and actor["idle"] and "harvest" in actor["legalActions"]:
                cell = min(
                    resources,
                    key=lambda c: (
                        abs(c["x"] - actor["cellX"]) + abs(c["y"] - actor["cellY"]),
                        c["y"],
                        side_x(frame, c["x"]),
                    ),
                )
                orders.append(
                    dict(actor=actor["id"], action="harvest", x=cell["x"], y=cell["y"])
                )

        for unit in own:
            if "attack" not in unit["legalActions"]:
                continue
            candidates = [a for a in enemy if a["type"] not in AIR]
            if not candidates:
                continue
            target = min(candidates, key=lambda a: self.priority(frame, unit, a))
            uid, tid = unit["id"], target["id"]
            if unit["idle"] or self.targets.get(uid) != tid:
                orders.append(dict(actor=uid, action="attack", target=tid))
                self.targets[uid] = tid
        return orders

    def priority(self, frame, unit, enemy):
        d = distance(unit, enemy)
        kind = enemy["type"]
        opponent_weapon = bool(enemy["weapons"])
        if opponent_weapon and d < 7800:
            rank = 0
        elif self.attack == "barracks" and kind == "barr":
            rank = 1
        elif self.attack == "factory" and kind == "weap":
            rank = 1
        elif self.attack == "army" and opponent_weapon:
            rank = 1
        elif kind in STRUCTURES:
            rank = 2
        elif kind == "harv":
            rank = 4
        else:
            rank = 3
        return (
            rank,
            d + 1800 * (enemy["hp"] / enemy["maxHp"]),
            enemy["cellY"],
            side_x(frame, enemy["cellX"]),
        )
