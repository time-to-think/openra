"""Apply the learned field overlay after visible contact."""

from .field import AIR, STRUCTURES, side_x
from .orders import cell, gap, moves
from .selection import choose

ACTIONS = ("attack", "regroup", "rescout")
CONTACT_RADIUS = 12
HOLD_TICKS = 128


class PostContact:
    def __init__(self, model):
        self.model = model
        self.last_contact = None
        self.goal = None
        self.next_decision = 0
        self.action = "attack"
        self.anchor = None
        self.scout_id = None
        self.scout_goal = None

    def field_orders(self, frame, own, enemy, macro, explored):
        tick = frame["tick"]
        army = [
            a
            for a in own
            if a["type"] not in AIR and {"attack", "move"} <= set(a["legalActions"])
        ]
        if not army:
            return {}
        threats = [
            a
            for a in enemy
            if a["type"] not in AIR and (a["weapons"] or a["type"] in STRUCTURES)
        ]
        target, separation = nearest_contact(frame, army, threats)
        if target is not None and separation <= CONTACT_RADIUS:
            self.last_contact = tick
            self.goal = cell(target)
        if self.last_contact is None:
            return {}

        if tick >= self.next_decision:
            self.decide(frame, own, army, threats, separation, explored)

        if self.action == "regroup":
            orders = regroup_orders(frame, army, self.anchor)
        else:
            orders = attack_orders(frame, army, enemy, macro)
            if self.action == "rescout":
                scouts = [unit for unit in army if unit["id"] == self.scout_id]
                orders.update(scout_orders(frame, scouts, self.scout_goal, explored))
        return orders

    def decide(self, frame, own, army, threats, separation, explored):
        tick = frame["tick"]
        base = next((a for a in own if a["type"] == "fact"), None)
        home = cell(base) if base is not None else cell(army[0])
        self.anchor = (
            cell(min(army, key=lambda a: proximity(frame, a, home)))
            if len(army) > 1
            else home
        )
        scout = min(army, key=lambda a: proximity(frame, a, self.goal))
        self.scout_id = scout["id"]
        self.scout_goal = self.goal
        regroup = regroup_orders(frame, army, self.anchor)
        scouting = scout_orders(frame, [scout], self.scout_goal, explored)
        center = tuple(sum(axis) / len(army) for axis in zip(*(cell(a) for a in army)))
        features = [
            min(len(army) / 24, 1),
            min(len(threats) / 24, 1),
            sum(a["hp"] for a in army) / max(1, sum(a["maxHp"] for a in army)),
            min(separation / 24, 1),
            min(gap(center, home) / 24, 1),
            min(sum(gap(cell(a), center) for a in army) / (12 * len(army)), 1),
            min((tick - self.last_contact) / 512, 1),
            min(tick / 9600, 1),
            sum(a["idle"] for a in army) / len(army),
            *[float(self.action == label) for label in ACTIONS],
        ]
        mask = [True, bool(regroup), bool(scouting)]
        self.action = (
            ACTIONS[choose(self.model.logits("postcontact", features), mask)]
            if sum(mask) > 1
            else "attack"
        )
        self.next_decision = tick + HOLD_TICKS


def proximity(frame, actor, point):
    return (
        gap(cell(actor), point),
        actor["cellY"],
        side_x(frame, actor["cellX"]),
        actor["id"],
    )


def nearest_contact(frame, army, threats):
    def key(actor):
        return (
            min(gap(cell(actor), cell(unit)) for unit in army),
            actor["cellY"],
            side_x(frame, actor["cellX"]),
            actor["id"],
        )

    target = min(threats, key=key, default=None)
    return target, key(target)[0] if target is not None else 24


def attack_orders(frame, army, enemy, macro):
    if not enemy:
        return {}
    orders = {}
    for unit in army:
        target = min(enemy, key=lambda a: macro.priority(frame, unit, a))
        orders[unit["id"]] = dict(
            actor=unit["id"], action="attack", target=target["id"]
        )
    return orders


def regroup_orders(frame, army, anchor):
    returning = [unit for unit in army if gap(cell(unit), anchor) > 2]
    orders = {order["actor"]: order for order in moves(frame, returning, anchor)}
    for unit in army:
        if unit["id"] not in orders and "stop" in unit["legalActions"]:
            orders[unit["id"]] = dict(actor=unit["id"], action="stop")
    return orders


def scout_orders(frame, units, goal, explored):
    for unit in units:
        if gap(cell(unit), goal) <= 1:
            return {}
        adjacent = moves(frame, [unit], goal, explored=explored)
        if adjacent:
            order = adjacent[0]
            return {order["actor"]: order}
    return {}
