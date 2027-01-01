"""Autoregressive base policy: masks, microsteps, item, actor and cell choices."""

import unittest

from model_arena.tests.test_tokenplay_controller_support import FakeModel, actor, building, frame, np, prefer, queue
from model_arena.tests.test_tokenplay_controller_features import packed

from model_arena.tokenplay import towers, vocab as V
from model_arena.tokenplay.features import GameState, encode
from model_arena.tokenplay.policy import BasePolicy


INFANTRY = queue("Infantry", buildable=["e1", "e2"], holder=99)
BARRACKS = building(4, "barr", 30, 30, legalActions=["rally", "sell", "power_down"])


def decide(model, observation):
    arrays, view = encode(observation, GameState())
    return BasePolicy(model, 1, "Multi0").act(arrays, view)


def typed(**outputs):
    """Selects the type named by each microstep through the issued action count."""
    return FakeModel(gate=50.0, **outputs)


class BasePolicyTest(unittest.TestCase):
    def test_closed_gate_ends_the_decision_after_one_inference(self):
        model = FakeModel()
        self.assertEqual(decide(model, frame(queues=[INFANTRY])), [])
        self.assertEqual([names for names, _ in model.calls], [("gate", "types")])

    def test_nothing_legal_needs_no_sample(self):
        self.assertEqual(decide(typed(), frame()), [])

    def test_army_commands_selling_and_building_production_are_masked(self):
        model = FakeModel()
        units = [actor(1, legal=("move", "attack_move", "attack"), attackTargets=[8]), actor(8, own=False), BARRACKS]
        decide(model, frame(actors=units, queues=[queue(buildable=["powr"], current="proc"), INFANTRY]))
        feeds = model.calls[0][1]
        self.assertEqual(np.flatnonzero(feeds["type_mask"][0]).tolist(),
                         [V.NOOP, V.PRODUCE, V.POWER_DOWN, V.RALLY])
        self.assertEqual([V.ITEMS[i] for i in np.flatnonzero(feeds["item_mask"][0, V.PRODUCE])], ["e1", "e2"])
        self.assertFalse(feeds["item_mask"][0, V.CANCEL].any())

    def test_requested_items_are_not_requested_twice(self):
        model = typed(types=prefer(16, V.PRODUCE), items=prefer(81, V.ITEM_INDEX["e1"]))
        model.outputs["items"] = lambda feeds: np.where(feeds["item_mask"][0, V.PRODUCE], model_items, -1e9)
        model_items = prefer(81, V.ITEM_INDEX["e1"])
        actions = decide(model, frame(queues=[INFANTRY]))
        self.assertEqual([V.ITEMS[a["item"]] for a in actions], ["e1", "e2"])
        second = [feeds for names, feeds in model.calls if "gate" in names][1]
        self.assertAlmostEqual(float(second["micro"][0, 0]), 1 / 3, places=6)
        self.assertEqual(second["micro"][0, 1 + V.PRODUCE], 0.25)

    def test_at_most_four_actions_mark_their_actors_as_issued(self):
        model = typed(types=prefer(16, V.POWER_DOWN), selection=50.0)
        actions = decide(model, frame(actors=[building(3, "powr", legalActions=["power_down"]), BARRACKS]))
        self.assertEqual([a["type"] for a in actions], [V.POWER_DOWN] * 4)
        second = [feeds for names, feeds in model.calls if "gate" in names][1]
        self.assertEqual(np.flatnonzero(second["own_issued"][0]).tolist(), [0, 1])

    def test_empty_selection_falls_back_to_the_best_actor(self):
        model = typed(types=prefer(16, V.POWER_DOWN), selection=np.where(np.arange(160) == 1, -60.0, -90.0))
        actions = decide(model, frame(actors=[building(3, "powr", legalActions=["power_down"]), BARRACKS]))
        self.assertEqual(actions[0]["select"], [1])

    def test_cells_combine_the_coarse_bin_and_fine_offset(self):
        model = typed(types=prefer(16, V.RALLY), selection=50.0, coarse=prefer(1024, 2 * 32 + 3), fine=prefer(9, 5))
        action = decide(model, frame(actors=[BARRACKS]))[0]
        self.assertEqual(action["target_cell"], (2 * 3 + 1) * 96 + 3 * 3 + 2)
        fine = next(feeds for names, feeds in model.calls if names == ("fine",))
        self.assertEqual(fine["cell_bin"].tolist(), [67])
        self.assertTrue(fine["selected"][0, 0])

    def test_only_towers_receive_approach_lanes(self):
        for item, expected in (("ftur", True), ("silo", False)):
            ready = queue("Defense", current=item, ready=True, placementBuilding=item,
                          placementMask=packed(96, 96, (30, 30), (36, 36)))
            model = typed(types=prefer(16, V.PLACE), items=prefer(81, V.ITEM_INDEX[item]), coarse=prefer(1024, 330))
            decide(model, frame(actors=[building(1)], queues=[ready]))
            coarse = next(feeds for names, feeds in model.calls if names == ("coarse",))
            self.assertEqual("tower_lanes" in coarse and bool(coarse["tower_lanes"].any()), expected)

    def test_army_composition_feeds_the_production_residual(self):
        model = FakeModel()
        units = [actor(1, "e1"), actor(2, "e2"), actor(3, "3tnk"), actor(4, "harv"), actor(5, "e4", own=False)]
        decide(model, frame(tick=2500, actors=units, queues=[INFANTRY]))
        feeds = model.calls[0][1]
        self.assertEqual([float(feeds[k][0]) for k in
                          ("tick", "harvesters", "infantry_count", "armor_count", "splash_count")], [2500, 1, 2, 1, 1])


class TowerLaneTest(unittest.TestCase):
    def setUp(self):
        self.grid = np.zeros((8, 32, 32), np.uint8)
        self.grid[5, 10, 10] = 1

    def score(self, *cells):
        mask = np.zeros(96 * 96, bool)
        mask[[y * 96 + x for x, y in cells]] = True
        lanes = towers.lanes(self.grid, mask)
        return [float(lanes[y // 3 * 32 + x // 3, y % 3 * 3 + x % 3]) for x, y in cells]

    def test_cells_toward_the_visible_enemy_score_higher(self):
        self.grid[6, 10, 30] = 2
        toward, away = self.score((41, 31), (21, 31))
        self.assertGreater(toward, 0.9)
        self.assertLess(away, 0.05)

    def test_visible_units_take_precedence_over_remembered_buildings(self):
        self.grid[6, 10, 30] = 1
        before = self.score((41, 31))
        self.grid[7, 30, 10] = 9
        self.assertEqual(self.score((41, 31)), before)

    def test_without_own_buildings_there_is_no_lane(self):
        self.grid[5] = 0
        self.assertFalse(towers.lanes(self.grid, np.ones(96 * 96, bool)).any())


if __name__ == "__main__":
    unittest.main()
