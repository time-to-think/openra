"""Run the fixed reinforcement rule after stock post-contact inference.

The dispatch rule follows time-to-think/openra-lab-pre at e64b95d.
"""

from .field import AIR, teams, wallet
from .orders import production
from .schedule import MAX_ORDERS

E1_COST = 100
TARGET = 8


def armed_ground(actor):
    return actor["type"] not in AIR and actor["weapons"] and {
        "attack", "move"
    } <= set(actor["legalActions"])


class Reinforcement:
    def __init__(self, inner):
        self.inner = inner
        self.contact = False

    def orders(self, frame):
        orders = self.inner.orders(frame)
        own, enemy = teams(frame)
        self.contact = self.contact or any(actor["type"] not in AIR for actor in enemy)
        count = sum(bool(armed_ground(actor)) for actor in own)
        if not self.contact:
            return orders
        return append_reinforcement(frame, orders, count, TARGET)


def append_reinforcement(frame, orders, count, target):
    if count >= target:
        return orders
    queues = [
        queue for queue in frame["economy"]["queues"]
        if queue["type"] == "Infantry" and queue["current"] is None
        and "e1" in queue["buildable"]
    ]
    if wallet(frame) < E1_COST or not queues:
        return orders
    queue_actors = {queue["actor"] for queue in queues}
    if any(order["actor"] in queue_actors and order["action"] == "produce"
           and order.get("item") == "e1" for order in orders):
        return orders
    if len(orders) >= MAX_ORDERS:
        return orders
    busy = {order["actor"] for order in orders}
    queue = min((queue for queue in queues if queue["actor"] not in busy),
                key=lambda queue: queue["actor"], default=None)
    if queue is None:
        return orders
    return orders + production(queue, "produce", "e1")
