"""Allocate a supplemental production order to Mobile Flak below the armor target."""

from .field import ARMOR, wallet
from .orders import production
from .reinforcement import armed_ground


class VehicleFloor:
    def __init__(self):
        self.peak_visible_armor = 0

    def observe(self, visible):
        armor = sum(actor["type"] in ARMOR and bool(actor["weapons"]) for actor in visible)
        self.peak_visible_armor = max(self.peak_visible_armor, armor)

    def redirect(self, frame, own, orders):
        queues = [queue for queue in frame["economy"]["queues"] if queue["type"] == "Vehicle"]
        if not queues or not any(actor["type"] == "weap" for actor in own):
            return None
        trucks = sum(actor["type"] == "ftrk" and bool(armed_ground(actor)) for actor in own)
        if trucks >= self.peak_visible_armor + 2:
            return None
        if wallet(frame) >= 600:
            busy = {order["actor"] for order in orders}
            queue = min(
                (queue for queue in queues if queue["current"] is None and "ftrk" in queue["buildable"]
                 and queue["actor"] not in busy),
                key=lambda queue: queue["actor"], default=None,
            )
            if queue is not None:
                return orders + production(queue, "produce", "ftrk")
        return orders
