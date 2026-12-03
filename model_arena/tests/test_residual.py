import unittest
from unittest.mock import Mock

from model_arena.policy.exit_ore_scout import ExitOreScout
from model_arena.policy.resource_scout import ResourceScout
from model_arena.tests.test_policy import actor, frame, queue


class ResidualPolicyTests(unittest.TestCase):
    def test_exit_recovery_waits_for_continuous_blockage_and_releases_stock_cache(self):
        stock, arena = Mock(), Mock()
        stock.orders.return_value = [dict(actor=3, action="harvest", x=8, y=10)]
        arena.schedule.destinations = {}
        wrapper = ExitOreScout(stock, arena)
        factory = actor(2, "weap", 5, 8)
        harvester = actor(3, "harv", 6, 10, ("move", "harvest"))
        vehicle = queue(2, "Vehicle", current="ftrk", placement=[0])
        self.assertEqual(wrapper.orders(frame(16, [factory, harvester], vehicle)), stock.orders.return_value)
        self.assertEqual(wrapper.orders(frame(96, [factory, harvester], vehicle)), stock.orders.return_value)
        self.assertEqual(wrapper.orders(frame(112, [factory, harvester], vehicle)),
                         [dict(actor=3, action="move", x=6, y=8)])
        self.assertEqual(wrapper.orders(frame(128, [factory, harvester], vehicle)), stock.orders.return_value)
        arena.release_field_control.assert_called_once_with((3,))

    def test_ore_scout_requires_drought_and_can_route_a_harvester_to_fresh_ore(self):
        scout = ResourceScout()
        rifle = actor(1, "e1", 10, 10, ("move", "attack"), armed=True)
        harvester = actor(2, "harv", 10, 15, ("move", "harvest"))
        own = [rifle, harvester]
        scout.observe(frame(16, own), own)
        later = frame(528, own)
        self.assertIsNone(scout.scouting(later, [], own, [], {rifle["id"]}))
        uid, order = scout.scouting(later, [], own, [], set())
        self.assertEqual(uid, rifle["id"])
        self.assertEqual(order["action"], "move")
        scout.last_scout_tick = later["tick"]
        discovery = frame(544, own)
        discovery["economy"]["resourceCells"] = [{"x": 12, "y": 10}]
        offered = scout.observe(discovery, own)
        self.assertIsNone(scout.harvest_order(discovery, [], own, offered, {(10, 15)}))
        self.assertEqual(scout.harvest_order(discovery, [], own, offered, set()),
                         dict(actor=2, action="harvest", x=12, y=10))
        self.assertIsNone(scout.harvest_order(discovery, [], own, offered, set()))
