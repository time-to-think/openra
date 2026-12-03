"""Test scoped endgame interventions on fog-limited policy frames."""

import unittest

from model_arena.policy.endgame import EndgameSearch, NEGLECT_TICKS, PURSUIT_TICK, START_TICK, STALL_TICKS
from model_arena.policy.orders import terrain_view
from model_arena.policy.schedule import MAX_ORDERS


def unit(uid, x=12, y=12):
    return dict(id=uid, cellX=x, cellY=y, type="e1", own=True, weapons=[{}], idle=True,
                speed=20, legalActions=["move", "attack"], terrain=[3] * 25)


def frame(tick, own, enemy=(), rejected=()):
    return dict(tick=tick, slot="Multi0", actors=[*own, *enemy], rejectedOrders=rejected,
                map=dict(left=1, right=30, top=1, bottom=24))


class EndgameTest(unittest.TestCase):
    def setUp(self):
        self.search = EndgameSearch()
        self.army = [unit(uid) for uid in range(1, 5)]
        self.baseline = [dict(actor=unit["id"], action="stop") for unit in self.army]
        self.baseline.append(dict(actor=99, action="produce", item="e1"))
        self.assertEqual(self.search.orders(frame(1, self.army), self.baseline), self.baseline)

    def test_search_uses_passable_steps_and_preserves_economy_and_reserves(self):
        for unit in self.army:
            unit["terrain"] = [2] * 12 + [3, 3] + [2] * 11
        observed = frame(START_TICK, self.army)
        orders = self.search.orders(observed, self.baseline)
        moves = [order for order in orders if order["action"] == "move"]
        self.assertEqual(len(moves), 1)
        for order in moves:
            view = terrain_view(self.army[order["actor"] - 1])
            self.assertEqual(view[(order["x"], order["y"])], 3)
        self.assertIn(self.baseline[-1], orders)
        self.assertIn(self.baseline[-2], orders)
        self.assertEqual(self.search.orders(observed, self.baseline), [
            self.baseline[-1], *self.baseline[1:-1],
        ])

    def test_known_structure_is_attacked_while_visible_and_forgotten_if_verified_empty(self):
        structure = dict(id=20, type="weap", cellX=13, cellY=13, weapons=[], own=False, hp=1)
        self.search.orders(frame(PURSUIT_TICK, self.army, [structure]), self.baseline)
        tick = PURSUIT_TICK + NEGLECT_TICKS
        orders = self.search.orders(frame(tick, self.army, [structure]), self.baseline)
        self.assertEqual(self.search.mode, "pursue")
        self.assertEqual({order["target"] for order in orders if order["action"] == "attack"}, {20})
        self.assertEqual(self.search.static, {20: (13, 13)})
        distant = [unit(uid, x=24) for uid in range(1, 5)]
        orders = self.search.orders(frame(tick + 16, distant), self.baseline)
        self.assertFalse(any(order["action"] == "attack" for order in orders))
        self.assertEqual(self.search.static, {20: (13, 13)})
        self.search.orders(frame(tick + 32, self.army), self.baseline)
        self.assertEqual(self.search.static, {})

    def test_capacity_and_stall_bookkeeping(self):
        reserved = [dict(actor=100 + i, action="produce") for i in range(MAX_ORDERS)]
        self.assertEqual(self.search.orders(frame(START_TICK, self.army), reserved), reserved)
        self.assertEqual(self.search.routes, {})
        orders = self.search.orders(frame(START_TICK + 16, self.army), self.baseline)
        first_order = next(order for order in orders if order["action"] == "move")
        point = (first_order["x"], first_order["y"])
        self.search.orders(frame(START_TICK + 16 + STALL_TICKS, self.army), self.baseline)
        self.assertIn(point, self.search.attempted)

    def test_strong_ground_contact_leaves_combat_to_baseline(self):
        enemies = [dict(id=11 + i, type="e1", cellX=13, cellY=12, own=False, weapons=[{}])
                   for i in range(3)]
        self.assertEqual(self.search.orders(frame(START_TICK, self.army, enemies), self.baseline),
                         self.baseline)
        self.assertIsNone(self.search.mode)

    def test_a_spare_scout_can_move_during_unrelated_combat(self):
        distant = [unit(1), unit(2), unit(3), unit(4, x=23)]
        enemies = [dict(id=11, type="e1", cellX=13, cellY=12, own=False, weapons=[{}])]
        attack = dict(actor=1, action="attack", target=11)
        orders = self.search.orders(frame(START_TICK, distant, enemies), [attack])
        self.assertIn(attack, orders)
        self.assertEqual(self.search.mode, "search")
        self.assertEqual([(order["actor"], order["action"]) for order in self.search.issued], [(4, "move")])
        enemies[0]["cellX"] = 23
        orders = self.search.orders(frame(START_TICK + 16, distant, enemies), [attack])
        self.assertIn(attack, orders)
        self.assertNotIn(4, self.search.scouts)
        self.assertFalse(any(order["actor"] == 4 for order in self.search.issued))

    def test_building_takes_precedence_over_nearby_harvester_in_quiet_pursuit(self):
        structure = dict(id=20, type="weap", cellX=18, cellY=13, weapons=[], own=False, hp=3)
        harvester = dict(id=21, type="harv", cellX=13, cellY=12, weapons=[], own=False, hp=1)
        self.search.orders(frame(PURSUIT_TICK, self.army, [harvester, structure]), self.baseline)
        self.search.orders(frame(PURSUIT_TICK + NEGLECT_TICKS, self.army, [harvester, structure]), self.baseline)
        attacks = [order for order in self.search.issued if order["action"] == "attack"]
        self.assertEqual(len(attacks), 2)
        self.assertEqual({order["target"] for order in attacks}, {20})

    def test_accepted_busy_attack_preserves_stock_and_avoids_detachment(self):
        structure = dict(id=20, type="weap", cellX=13, cellY=13, weapons=[], own=False, hp=3)
        attack = dict(actor=1, action="attack", target=20)
        self.search.orders(frame(PURSUIT_TICK, self.army, [structure]), [attack])
        self.army[0]["idle"] = False
        self.search.orders(frame(PURSUIT_TICK + NEGLECT_TICKS, self.army, [structure]), [])
        self.assertEqual(self.search.active_attacks, {1: 20})
        self.assertFalse(any(order["action"] == "attack" for order in self.search.issued))

    def test_two_available_scouts_follow_separate_goals_with_eight_units(self):
        dispersed = [unit(uid, x=14 if uid <= 4 else 23, y=5 if uid <= 4 else 19)
                     for uid in range(1, 9)]
        self.search.orders(frame(START_TICK, dispersed), [])
        self.assertEqual(len(self.search.issued), 2)
        goals = [route[0] for route in self.search.routes.values()]
        self.assertGreaterEqual(abs(goals[0][0] - goals[1][0]) + abs(goals[0][1] - goals[1][1]), 8)
