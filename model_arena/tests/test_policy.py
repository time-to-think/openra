import unittest

from model_arena.policy import make_controller
from model_arena.policy.schedule import MAX_ORDERS, OrderSchedule


class TestModel:
    def __init__(self, architecture="ra-g8-v1"):
        self.architecture = architecture
        self.calls = []
        self.scores = {
            "macro": [10, 1, 0, 0, 0, 0, 2, 2, 1, 0],
            "tactics": [0, 5, 0],
            "factory": [0, 5],
            "terrain": [0, 0, 5],
            "fog": [0, 5, 0],
            "postcontact": [1, 5, 0],
        }

    def macro_features(self, features):
        return (0.0,) * 64

    def logits(self, module, features):
        self.calls.append((module, tuple(features)))
        return self.scores[module]


def actor(uid, kind, x, y, legal=(), *, own=True, armed=False, idle=True):
    return dict(
        id=uid,
        type=kind,
        own=own,
        x=x * 1024,
        y=y * 1024,
        cellX=x,
        cellY=y,
        hp=100,
        maxHp=100,
        legalActions=legal,
        idle=idle,
        weapons=[{"range": 4000}] if armed else [],
        terrain=[3] * 25 if "move" in legal else None,
    )


def frame(tick, actors, *queues, slot="Multi0"):
    return dict(
        tick=tick,
        slot=slot,
        actors=actors,
        map=dict(left=0, top=0, right=50, bottom=32),
        economy=dict(cash=4000, resources=0, queues=queues, resourceCells=[]),
    )


def queue(uid, kind, *, buildable=(), current=None, placement=()):
    return dict(
        actor=uid,
        type=kind,
        buildable=buildable,
        current=current,
        ready=bool(placement),
        placementCells=placement,
    )


class ArenaPolicyTests(unittest.TestCase):
    def test_factory_frontier_and_fortification_issue_native_orders(self):
        model = TestModel()
        policy = make_controller(model, "Multi0", 42)
        base = actor(1, "fact", 5, 10)
        power = actor(2, "powr", 7, 10)
        scout = actor(3, "e1", 9, 10, ("attack", "move", "stop"), armed=True)
        building = queue(1, "Building", buildable=["weap"])
        orders = policy.orders(frame(1, [base, power, scout], building))
        self.assertEqual(
            orders,
            [
                dict(actor=1, action="produce", queue="Building", item="weap"),
                dict(actor=3, action="move", x=11, y=10),
            ],
        )
        self.assertEqual(
            [(stage, len(obs)) for stage, obs in model.calls],
            [("factory", 69), ("fog", 70)],
        )
        building = queue(1, "Building", current="weap")
        defense = queue(1, "Defense", buildable=["ftur"])
        orders = policy.orders(frame(17, [base, power, scout], building, defense))
        self.assertEqual(
            orders, [dict(actor=1, action="produce", queue="Defense", item="ftur")]
        )

        building = queue(1, "Building", current="weap", placement=[{"x": 8, "y": 7}])
        defense = queue(1, "Defense", current="ftur", placement=[{"x": 9, "y": 10}])
        orders = policy.orders(frame(33, [base, power, scout], building, defense))
        self.assertEqual(
            orders,
            [dict(actor=1, action="place", queue="Building", item="weap", x=8, y=7)],
        )

        factory = actor(4, "weap", 8, 7)
        orders = policy.orders(frame(49, [base, power, factory, scout], defense))
        self.assertEqual(
            orders,
            [dict(actor=1, action="place", queue="Defense", item="ftur", x=9, y=10)],
        )

    def test_postcontact_uses_legal_argmax_with_128_tick_hold(self):
        model = TestModel("ra-g8-postcontact-v1")
        policy = make_controller(model, "Multi0", 42)
        base = actor(1, "fact", 4, 10)
        unit = actor(2, "e1", 6, 10, ("attack", "move", "stop"), armed=True)
        enemy = actor(3, "e1", 17, 10, own=False, armed=True)
        unit_orders = policy.orders(frame(1, [base, unit, enemy]))
        self.assertEqual(unit_orders, [dict(actor=2, action="stop")])
        decisions = [data for stage, data in model.calls if stage == "postcontact"]
        self.assertEqual(len(decisions), 1)
        self.assertEqual(len(decisions[0]), 12)
        self.assertEqual(decisions[0][-3:], (1.0, 0.0, 0.0))

        model.scores["postcontact"] = [5, 0, 0]
        self.assertEqual(policy.orders(frame(128, [base, unit, enemy])), [])
        self.assertEqual(
            policy.orders(frame(129, [base, unit, enemy])),
            [dict(actor=2, action="attack", target=3)],
        )
        decisions = [data for stage, data in model.calls if stage == "postcontact"]
        self.assertEqual(len(decisions), 2)
        self.assertEqual(decisions[1][-3:], (0.0, 1.0, 0.0))

    def test_postcontact_waits_for_contact_and_controller_is_episode_local(self):
        model = TestModel("ra-g8-postcontact-v1")
        base = actor(1, "fact", 4, 10)
        unit = actor(2, "e1", 6, 10, ("attack", "move", "stop"), armed=True)
        close_enemy = actor(3, "e1", 14, 10, own=False, armed=True)
        far_enemy = actor(3, "e1", 19, 10, own=False, armed=True)
        first = make_controller(model, "Multi0", 42)
        first.orders(frame(1, [base, unit, close_enemy]))
        model.calls.clear()
        second = make_controller(model, "Multi0", 42)
        second.orders(frame(1, [base, unit, far_enemy]))
        self.assertTrue(all(stage != "postcontact" for stage, _ in model.calls))

    def test_oversized_order_set_rotates_and_does_not_cache_unsent_targets(self):
        schedule = OrderSchedule()
        baseline = [
            dict(actor=uid, action="attack", target=999)
            for uid in range(MAX_ORDERS + 3)
        ]
        own = [{"id": order["actor"], "idle": True} for order in baseline]
        targets = {order["actor"]: 999 for order in baseline}
        sent = schedule.apply(1, own, baseline, {}, targets, {}, None)
        self.assertEqual(sent, baseline[:MAX_ORDERS])
        self.assertEqual(set(targets), set(range(MAX_ORDERS)))
        sent = schedule.apply(17, own, baseline, {}, targets, {}, None)
        self.assertEqual(sent[:3], baseline[MAX_ORDERS:])


if __name__ == "__main__":
    unittest.main()
