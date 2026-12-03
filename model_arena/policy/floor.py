"""Select a reinforcement target once per match at visible ground contact."""

from .field import AIR, teams, wallet
from .reinforcement import append_reinforcement, armed_ground
from .selection import choose

FLOORS = (8, 4, 0)


def floor_features(frame, count):
    queues = frame["economy"]["queues"]
    legal_infantry = sum(q["type"] == "Infantry" and "e1" in q["buildable"] for q in queues)
    return [
        min(count / 8, 1.0),
        min(max(wallet(frame), 0) / 2000, 1.0),
        min(frame["tick"] / 12000, 1.0),
        min(legal_infantry / 3, 1.0),
    ]


class ReinforcementFloor:
    def __init__(self, inner, model, *, mixed_infantry=False):
        self.inner, self.model = inner, model
        self.target = None
        self.mixed_infantry = mixed_infantry

    def orders(self, frame):
        own, visible = teams(frame)
        count = sum(bool(armed_ground(actor)) for actor in own)
        if self.target is None and any(actor["type"] not in AIR for actor in visible):
            features = floor_features(frame, count)
            self.target = FLOORS[choose(self.model.logits("floor", features), (True,) * len(FLOORS))]
        orders = self.inner.orders(frame)
        if not self.target:
            return orders
        reinforced = append_reinforcement(frame, orders, count, self.target)
        if self.mixed_infantry and len(reinforced) > len(orders) and wallet(frame) >= 150:
            rifles = sum(actor["type"] == "e1" for actor in own)
            grenadiers = sum(actor["type"] == "e2" for actor in own)
            supplemental = reinforced[-1]
            if rifles >= 4 and grenadiers < 4 and any(
                queue["actor"] == supplemental["actor"] and queue["current"] is None
                and "e2" in queue["buildable"] for queue in frame["economy"]["queues"]
            ):
                reinforced[-1] = supplemental | {"item": "e2"}
        return reinforced
