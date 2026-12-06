"""Limit native orders and commit caches only for issued commands."""

MAX_ORDERS = 64
FIELD_ACTIONS = ("move", "attack", "stop")


class OrderSchedule:
    def __init__(self):
        self.destinations = {}
        self.last_sent = {}

    def apply(
        self, tick, own, baseline, overrides, targets, previous_targets, frontier
    ):
        active = {actor["id"]: actor for actor in own}
        baseline_by_actor = {order["actor"]: order for order in baseline}
        orders = [order for order in baseline if order["actor"] not in overrides]
        orders.extend(order for order, _ in overrides.values())

        ready = []
        for order in orders:
            uid = order["actor"]
            if uid in overrides and order["action"] in FIELD_ACTIONS:
                same_order = self.destinations.get(uid) == order
                if same_order and (
                    not active[uid]["idle"] or order["action"] == "stop"
                ):
                    continue
            ready.append(order)

        if len(ready) > MAX_ORDERS:
            ready.sort(key=lambda order: self.last_sent.get(order["actor"], -1))
            ready = ready[:MAX_ORDERS]

        sent = {order["actor"] for order in ready}
        for uid, order in baseline_by_actor.items():
            if order["action"] == "attack" and (uid in overrides or uid not in sent):
                if uid in previous_targets:
                    targets[uid] = previous_targets[uid]
                else:
                    targets.pop(uid, None)

        for order in ready:
            uid = order["actor"]
            if uid in overrides:
                _, stage = overrides[uid]
                if order["action"] in FIELD_ACTIONS:
                    targets.pop(uid, None)
                if (
                    stage == "fog"
                    and order["action"] == "move"
                    and baseline_by_actor.get(uid) != order
                ):
                    frontier.note_move(order)
            self.destinations[uid] = order.copy()
            self.last_sent[uid] = tick
        return ready
