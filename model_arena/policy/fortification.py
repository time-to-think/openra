"""Plan a single optional terrain-sited defensive structure."""

from math import dist

from .field import AIR, side_x, wallet
from .orders import cell, gap, production, terrain_view

FORTIFY_ACTIONS = ("skip", "near", "approach")
POWER = dict(powr=100, apwr=200, proc=-30, weap=-30, barr=-20, ftur=-20)
COST = 600
ARMY_RESERVE = 900


def power_margin(own):
    return sum(
        POWER.get(actor["type"], 0) * (100 * actor["hp"] // actor["maxHp"]) // 100
        if actor["type"] in ("powr", "apwr")
        else POWER.get(actor["type"], 0)
        for actor in own
    )


def ground_threats(enemy):
    return [actor for actor in enemy if actor["type"] not in AIR and actor["weapons"]]


def site_geometry(frame, own, enemy, base):
    refinery = next((actor for actor in own if actor["type"] == "proc"), base)
    home = cell(refinery)
    threats = ground_threats(enemy)
    nearest = min(
        threats,
        key=lambda a: (gap(cell(a), home), a["cellY"], side_x(frame, a["cellX"])),
        default=None,
    )
    bounds = frame["map"]
    target = (
        cell(nearest)
        if nearest is not None
        else (bounds["left"] + bounds["right"] - 1 - home[0], home[1])
    )
    dx, dy = target[0] - home[0], target[1] - home[1]
    length = max(1, dist(target, home))
    ingress = home[0] + dx * 4 / length, home[1] + dy * 4 / length
    view = {
        point: status
        for actor in own
        for point, status in terrain_view(actor).items()
        if status in (2, 3)
    }
    return home, target, ingress, view


def fortification_sites(frame, own, enemy, base, legal_cells):
    home, target, ingress, view = site_geometry(frame, own, enemy, base)
    candidates = [(p["x"], p["y"]) for p in legal_cells]

    def tie(point):
        return point[1], side_x(frame, point[0])

    def approach(point):
        x, y = point
        neighbors = ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1))
        obstruction = sum(view.get(p) == 2 for p in neighbors)
        return (
            dist(point, ingress) + max(0, gap(point, home) - 5) + 0.2 * obstruction,
            dist(point, target),
            tie(point),
        )

    return dict(
        near=min(candidates, key=lambda p: (gap(p, cell(base)), tie(p))),
        approach=min(candidates, key=approach),
    )


class Fortification:
    def __init__(self):
        self.plan = None
        self.produced = False
        self.placed = False

    def orders(self, frame, own, enemy, lower, choose, max_orders):
        queues = frame["economy"]["queues"]
        defense = next((q for q in queues if q["type"] == "Defense"), None)
        base = next((actor for actor in own if actor["type"] == "fact"), None)
        if (
            defense is None
            or base is None
            or self.placed
            or self.plan == "skip"
            or len(lower) >= max_orders
            or any(order["actor"] == defense["actor"] for order in lower)
        ):
            return []

        tick = frame["tick"]
        factory = any(actor["type"] == "weap" for actor in own)
        if self.produced:
            if (
                factory
                and defense["current"] == "ftur"
                and defense["ready"]
                and defense["placementCells"]
            ):
                sites = fortification_sites(
                    frame, own, enemy, base, defense["placementCells"]
                )
                x, y = sites[self.plan]
                self.placed = True
                return production(defense, "place", "ftur", x=x, y=y)
            return []

        committed = factory or any(
            q["type"] == "Building" and q["current"] == "weap" for q in queues
        )
        margin = power_margin(own)
        funds = wallet(frame)
        if (
            not committed
            or tick > 2400
            or defense["current"] is not None
            or "ftur" not in defense["buildable"]
            or funds < COST + ARMY_RESERVE
            or margin < 20 + (0 if factory else 30)
        ):
            return []
        home, target, _, view = site_geometry(frame, own, enemy, base)
        resources = [(p["x"], p["y"]) for p in frame["economy"]["resourceCells"]]
        extras = [
            min(funds / 4000, 1),
            min(gap(home, target) / 32, 1),
            sum(status == 2 for status in view.values()) / max(1, len(view)),
            min(min((gap(home, p) for p in resources), default=20) / 20, 1),
            min(len(ground_threats(enemy)) / 12, 1),
        ]
        self.plan = choose(extras)
        if self.plan in ("near", "approach"):
            self.produced = True
            return production(defense, "produce", "ftur")
        return []
