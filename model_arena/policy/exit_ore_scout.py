"""Recover stalled vehicle exits and resume scouting and harvesting after ore drought."""

from .field import side_x, teams
from .orders import PASSABLE, cell, gap, terrain_view
from .resource_scout import ResourceScout, reachable
from .schedule import MAX_ORDERS

STALL_TICKS = 96
RETRY_TICKS = 160


def factory_exits(own):
    return {(a["cellX"] + 1, a["cellY"] + 2) for a in own if a["type"] == "weap"}


class FactoryExit:
    def __init__(self):
        self.stalls = {}
        self.last_sent = {}

    def order(self, frame, own, visible, exits, stock):
        tick = frame["tick"]
        ready = [q for q in frame["economy"]["queues"] if q["type"] == "Vehicle"
                 and q["current"] and q["ready"]]
        if not ready:
            self.stalls.clear()
            return None
        queue = min(ready, key=lambda q: q["actor"])
        occupied = {cell(a) for a in (*own, *visible)}
        blockers = [a for a in own if a["type"] == "harv" and cell(a) in exits
                    and "move" in a["legalActions"]]
        current = {}
        choice = None
        replaceable = {o["actor"] for o in stock}
        for harvester in sorted(blockers, key=lambda a: a["id"]):
            uid, origin = harvester["id"], cell(harvester)
            key = uid, origin, queue["actor"], queue["current"]
            current[key] = self.stalls.get(key, tick)
            if len(stock) >= MAX_ORDERS and uid not in replaceable:
                continue
            if choice or tick - current[key] < STALL_TICKS or tick - self.last_sent.get(uid, -RETRY_TICKS) < RETRY_TICKS:
                continue
            passable = {p for p, status in terrain_view(harvester).items()
                        if status == PASSABLE and p not in occupied and p not in exits}
            _, distance = reachable(origin, passable)
            goal = min((p for p, steps in distance.items() if 1 <= steps <= 4),
                       key=lambda p: (gap(p, origin) < 2, distance[p], p[1], side_x(frame, p[0])),
                       default=None)
            if goal is not None:
                self.last_sent[uid] = tick
                choice = dict(actor=uid, action="move", x=goal[0], y=goal[1])
        self.stalls = current
        return choice


class ExitOreScout:
    def __init__(self, inner, arena):
        self.inner = inner
        self.arena = arena
        self.exit_clear = FactoryExit()
        self.ore_scout = ResourceScout()

    def orders(self, frame):
        own, visible = teams(frame)
        stock = self.inner.orders(frame).copy()
        exits = factory_exits(own)
        clear = self.exit_clear.order(frame, own, visible, exits, stock)
        if clear is not None:
            self.apply(stock, clear)

        resource = self.ore_scout.observe(frame, own)
        visible_ids = {actor["id"] for actor in visible}
        protected = {
            actor["id"] for actor in own if not actor["idle"] and
            self.arena.schedule.destinations.get(actor["id"], {}).get("target") in visible_ids
        }
        explore = self.ore_scout.scouting(frame, stock, own, visible, protected)
        if explore:
            uid, order = explore
            if order is not None:
                if self.apply(stock, order):
                    self.ore_scout.last_scout_tick = frame["tick"]
            else:
                retained = [o for o in stock if o["actor"] != uid or o["action"] not in {"move", "stop"}]
                if len(retained) != len(stock):
                    stock = retained
                    self.arena.release_field_control((uid,))
        harvest = self.ore_scout.harvest_order(frame, stock, own, resource, exits)
        if harvest is not None:
            self.apply(stock, harvest)
        return stock

    def apply(self, orders, order):
        uid = order["actor"]
        index = next((i for i, previous in enumerate(orders) if previous["actor"] == uid), None)
        if index is None:
            if len(orders) >= MAX_ORDERS:
                return False
            orders.append(order)
        elif orders[index] == order:
            return False
        else:
            orders[index] = order
        self.arena.release_field_control((uid,))
        return True
