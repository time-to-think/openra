import unittest
from unittest.mock import Mock

from model_arena.policy import make_controller
from model_arena.policy.floor import ReinforcementFloor
from model_arena.policy.macro import DecisionController
from model_arena.policy.reinforcement import Reinforcement
from model_arena.policy.schedule import MAX_ORDERS, OrderSchedule
from model_arena.policy.vehicle_floor import VehicleFloor
from model_arena.weights import REINFORCEMENT_ARCHITECTURE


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
    def test_diagonal_east_slot_uses_the_same_macro_encoding_as_the_adjacent_east_slot(self):
        barracks = actor(1, "barr", 40, 22)
        controller = DecisionController()
        adjacent = controller.observe(frame(16, [barracks], slot="Multi1"))
        diagonal = controller.observe(frame(16, [barracks], slot="Multi2"))
        self.assertEqual(adjacent, diagonal)
        self.assertEqual(diagonal[3][9], 10 / 24)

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

    def test_reinforcement_is_opt_in_and_latches_visible_ground_contact_per_game(self):
        model = TestModel(REINFORCEMENT_ARCHITECTURE)
        model.scores["macro"][6] = 11
        controller = make_controller(model, "Multi0", 42)
        barracks = queue(1, "Infantry", buildable=["e1"])
        air = actor(2, "heli", 5, 10, own=False)
        ground = actor(3, "harv", 20, 10, own=False)
        busy = queue(1, "Infantry", buildable=["e1"], current="e1")
        self.assertEqual(controller.orders(frame(1, [air], barracks)), [])
        self.assertEqual(controller.orders(frame(17, [ground], busy)), [])
        hidden = frame(33, [], barracks)
        order = dict(actor=1, action="produce", item="e1", queue="Infantry")
        self.assertEqual(controller.orders(hidden), [order])
        self.assertEqual(make_controller(model, "Multi0", 42).orders(hidden), [])
        stock = TestModel("ra-g8-postcontact-v1")
        stock.scores["macro"][6] = 11
        legacy = make_controller(stock, "Multi0", 42)
        self.assertEqual(legacy.orders(frame(17, [ground], barracks)), [])

    def test_contextual_floor_uses_first_ground_contact_and_latches_all_choices(self):
        enemy = actor(1, "harv", 20, 10, own=False)
        air = actor(2, "heli", 20, 10, own=False)
        army = [actor(uid, "e1", 5, 10, ("move", "attack"), armed=True) for uid in range(10, 14)]
        busy = queue(3, "Infantry", buildable=["e1"], current="e1")
        idle = queue(3, "Infantry", buildable=["e1"])
        added = dict(actor=3, action="produce", item="e1", queue="Infantry")

        for logits, four_units, three_units in (
            ((1., 1., 1.), [added], [added]),
            ((0., 1., 0.), [], [added]),
            ((0., 0., 1.), [], []),
        ):
            with self.subTest(logits=logits):
                inner, model = Mock(), Mock()
                inner.orders.return_value = []
                model.logits.return_value = logits
                controller = ReinforcementFloor(inner, model)
                self.assertEqual(controller.orders(frame(1, [air, *army], idle)), [])
                seen = frame(6000, [enemy, *army], busy)
                seen["economy"].update(cash=250, resources=750)
                self.assertEqual(controller.orders(seen), [])
                self.assertEqual(controller.orders(frame(6016, army, idle)), four_units)
                self.assertEqual(controller.orders(frame(6032, army[:-1], idle)), three_units)
                model.logits.assert_called_once_with("floor", [0.5, 0.5, 0.5, 1 / 3])

    def test_mixed_floor_only_substitutes_an_eligible_supplemental_order(self):
        inner, model = Mock(), Mock()
        model.logits.return_value = [1., 0., 0.]
        enemy = actor(1, "harv", 20, 10, own=False)
        rifles = [actor(uid, "e1", 5, 10) for uid in range(10, 14)]
        grenadiers = [actor(uid, "e2", 5, 10) for uid in range(14, 18)]
        primary = dict(actor=5, action="produce", item="e1", queue="Infantry")
        stock = dict(actor=3, action="produce", item="e1", queue="Infantry")
        for cash, units, buildable, expected in (
            (150, rifles, ["e1", "e2"], [primary, stock | {"item": "e2"}]),
            (149, rifles, ["e1", "e2"], [primary, stock]),
            (150, rifles[:-1], ["e1", "e2"], [primary, stock]),
            (150, rifles + grenadiers, ["e1", "e2"], [primary, stock]),
            (150, rifles, ["e1"], [primary, stock]),
        ):
            with self.subTest(cash=cash, units=len(units), buildable=buildable):
                controller = ReinforcementFloor(inner, model, mixed_infantry=True)
                inner.orders.return_value = [primary]
                observed = frame(1, [enemy, *units], queue(3, "Infantry", buildable=buildable))
                observed["economy"].update(cash=cash, resources=0)
                self.assertEqual(controller.orders(observed), expected)
                self.assertEqual(inner.orders.return_value, [primary])

    def test_mechanized_floor_remembers_sighting_but_requires_current_vehicle(self):
        inner, model = Mock(), Mock()
        model.logits.return_value = [1., 0., 0.]
        inner.orders.return_value = []
        controller = ReinforcementFloor(inner, model, mixed_infantry=True, require_vehicle_support=True)
        objective = actor(1, "apwr", 20, 10, own=False)
        scout = actor(2, "harv", 20, 10, own=False)
        tank = actor(4, "3tnk", 5, 10, ("move", "attack"), armed=True)
        unarmed_tank = actor(4, "3tnk", 5, 10, ("move",))
        armed_apc = actor(4, "apc", 5, 10, ("move", "attack"), armed=True)
        rifles = [actor(uid, "e1", 5, 10) for uid in range(10, 14)]
        barracks = queue(3, "Infantry", buildable=["e1", "e2"])
        for tick, actors, item in (
            (1, [scout, tank], "e1"),
            (17, [objective], None),
            (33, [unarmed_tank], "e1"),
            (49, [tank], "e2"),
            (65, [armed_apc], "e1"),
            (81, [tank], "e2"),
        ):
            with self.subTest(tick=tick):
                observed = frame(tick, [*rifles, *actors], barracks)
                if item is None:
                    observed["economy"].update(cash=0, resources=0)
                expected = [dict(actor=3, action="produce", item=item, queue="Infantry")] if item else []
                self.assertEqual(controller.orders(observed), expected)

    def test_vehicle_floor_preserves_primary_orders_and_uses_the_first_eligible_queue(self):
        inner, model = Mock(), Mock()
        model.logits.return_value = [1., 0., 0.]
        primary = dict(actor=2, action="produce", queue="Building", item="powr")
        inner.orders.return_value = [primary]
        controller = ReinforcementFloor(inner, model, mixed_infantry=True, vehicle_floor=VehicleFloor())
        enemy = actor(1, "3tnk", 20, 10, own=False, armed=True)
        factory = actor(2, "weap", 5, 10)
        infantry = queue(3, "Infantry", buildable=["e1"])
        queues = [
            queue(9, "Vehicle", buildable=["ftrk"]),
            queue(2, "Vehicle", buildable=["ftrk"]),
            queue(6, "Vehicle", buildable=["ftrk"]),
            queue(4, "Vehicle", buildable=["ftrk"], current="ftrk"),
            queue(5, "Vehicle", buildable=["3tnk"]),
        ]
        observed = frame(1, [enemy, factory], infantry, *queues)
        observed["economy"].update(cash=599, resources=1)
        self.assertEqual(controller.orders(observed), [
            primary, dict(actor=6, action="produce", queue="Vehicle", item="ftrk"),
        ])
        observed["economy"]["resources"] = 0
        self.assertEqual(controller.orders(observed), [primary])
        claimed = frame(17, [factory], infantry, queues[1])
        self.assertEqual(controller.orders(claimed), [primary])
        self.assertEqual(controller.orders(frame(33, [factory], queues[0])), [primary])
        self.assertEqual(inner.orders.return_value, [primary])

    def test_vehicle_floor_remembers_peak_even_before_supplement_or_factory(self):
        inner, model = Mock(), Mock()
        inner.orders.return_value = []
        model.logits.return_value = [1., 0., 0.]
        controller = ReinforcementFloor(inner, model, mixed_infantry=True, vehicle_floor=VehicleFloor())
        enemy = [actor(uid, "3tnk", 20, 10, own=False, armed=True) for uid in (1, 2)]
        factory = actor(3, "weap", 5, 10)
        trucks = [actor(uid, "ftrk", 7, 10, ("move", "attack"), armed=True) for uid in range(6, 10)]
        rifles = [actor(uid, "e1", 5, 10) for uid in range(10, 14)]
        infantry = queue(4, "Infantry", buildable=["e1", "e2"])
        vehicle = queue(5, "Vehicle", buildable=["ftrk"])
        self.assertEqual(controller.orders(frame(1, enemy)), [])
        self.assertEqual(controller.orders(frame(17, [factory, *trucks[:3], *rifles], infantry, vehicle)),
                         [dict(actor=5, action="produce", queue="Vehicle", item="ftrk")])
        self.assertEqual(controller.orders(frame(33, [factory, *trucks, *rifles], infantry, vehicle)),
                         [dict(actor=4, action="produce", queue="Infantry", item="e2")])

    def test_reinforcement_respects_final_dispatch_and_army_limit(self):
        inner = Mock()
        controller = Reinforcement(inner)
        enemy = actor(1, "fact", 20, 10, own=False)
        queues = [queue(uid, "Infantry", buildable=["e1"]) for uid in (5, 4, 3)]
        ground = [
            actor(uid, "e1", 5, 10, ("move", "attack"), armed=True)
            for uid in range(10, 18)
        ]
        attack = dict(actor=3, action="attack", target=1)
        added = dict(actor=4, action="produce", item="e1", queue="Infantry")
        observed = frame(1, [enemy, *ground[:-1]], *queues)
        observed["economy"].update(cash=50, resources=50)
        inner.orders.return_value = [attack]
        self.assertEqual(controller.orders(observed), [attack, added])
        observed["economy"]["cash"] = 49
        self.assertEqual(controller.orders(observed), [attack])
        observed = frame(17, [*ground], *queues)
        self.assertEqual(controller.orders(observed), [attack])
        observed["actors"].pop()
        for stock in ([added], [dict(actor=i, action="stop") for i in range(MAX_ORDERS)],
                      [dict(actor=i, action="stop") for i in (3, 4, 5)]):
            with self.subTest(stock=stock):
                inner.orders.return_value = stock
                self.assertEqual(controller.orders(observed), stock)


if __name__ == "__main__":
    unittest.main()
