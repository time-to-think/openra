"""Building head: features, decision points and production orders."""

import unittest

from model_arena.tests.test_tokenplay_controller_support import FakeModel, actor, building, frame, np, prefer, queue

from model_arena.tokenplay import vocab as V
from model_arena.tokenplay.contract import BUILDINGS
from model_arena.tokenplay.production import BuildingHead


YARD = building(1)
OPEN = queue(buildable=["powr", "proc", "barr"])


class BuildingHeadTest(unittest.TestCase):
    def setUp(self):
        self.model = FakeModel(buildings=prefer(17, BUILDINGS.index("proc")))
        self.head = BuildingHead(self.model, 1, "Multi0")

    def features(self):
        return self.model.calls[-1][1]["building_features"][0]

    def test_chosen_building_becomes_a_production_action(self):
        actions = self.head.step(frame(16, [YARD], queues=[OPEN]))
        self.assertEqual([(a["type"], V.ITEMS[a["item"]]) for a in actions], [(V.PRODUCE, "proc")])

    def test_wait_and_illegal_buildings_issue_nothing(self):
        self.model.outputs["buildings"] = prefer(17, 0)
        self.assertEqual(self.head.step(frame(16, [YARD], queues=[OPEN])), [])
        self.model.outputs["buildings"] = prefer(17, 0, scale=500.0) + prefer(17, BUILDINGS.index("weap"))
        self.assertEqual(self.head.step(frame(32, [YARD], queues=[OPEN])), [])

    def test_decides_every_16_ticks_on_an_idle_queue_with_a_legal_item(self):
        self.head.step(frame(4, [YARD], queues=[OPEN]))
        self.head.step(frame(16, [YARD], queues=[OPEN]))
        self.assertEqual(len(self.model.calls), 1)
        self.head.step(frame(20, [YARD], queues=[queue(buildable=["proc"], current="powr")]))
        self.head.step(frame(36, [YARD], queues=[queue()]))
        self.head.step(frame(52, [YARD], queues=[queue("Defense", buildable=["ftur"])]))
        self.assertEqual(len(self.model.calls), 1)
        self.head.step(frame(68, [YARD], queues=[OPEN]))
        self.assertEqual(len(self.model.calls), 2)

    def test_counts_feed_the_technology_residual(self):
        own = [YARD, building(2, "powr"), building(3, "powr"), actor(4, "harv")]
        self.head.step(frame(16, own, queues=[OPEN]))
        feeds = self.model.calls[0][1]
        self.assertEqual((float(feeds["tick"][0]), float(feeds["harvesters"][0])), (16, 1))
        counts = feeds["building_counts"][0]
        self.assertEqual({BUILDINGS[i]: int(counts[i]) for i in np.flatnonzero(counts)}, {"powr": 2, "fact": 1})

    def test_known_items_stay_known_while_their_queue_exists(self):
        self.head.step(frame(4, [YARD], queues=[queue(buildable=["weap"])]))
        self.head.step(frame(20, [YARD], queues=[OPEN]))
        tech, buy = self.features()[17:93], self.features()[93:169]
        self.assertEqual([V.ITEMS[i] for i in np.flatnonzero(tech)], ["powr", "proc", "barr", "weap"])
        self.assertEqual([V.ITEMS[i] for i in np.flatnonzero(buy)], ["powr", "proc", "barr"])

    def test_income_covers_the_last_480_ticks_between_decisions(self):
        for tick, earned in ((4, 1000), (8, 1400), (484, 1500), (488, 2400)):
            self.head.step(frame(tick, [YARD], queues=[OPEN], earned=earned))
        self.head.step(frame(500, [YARD], queues=[OPEN], earned=2400))
        self.assertAlmostEqual(float(self.features()[11]), (2400 - 1500) / 2000, places=6)

    def test_economy_summary_columns(self):
        own = [YARD, building(2, "proc"), actor(3, "harv"), actor(4, "3tnk"), actor(5, "e1")]
        self.head.step(frame(288, own, queues=[OPEN]))
        summary = self.features()[263:]
        self.assertEqual(summary.shape, (24,))
        np.testing.assert_allclose(summary[:6], [0.3, 0.04, 0.5, 0.2, 0.3, 0], rtol=1e-6)
        np.testing.assert_allclose(summary[[8, 17, 18, 19, 20, 21]],
                                   [0.25, 0.25, 1 / 6, 0.125, 2 / 30, 0.01], rtol=1e-6)


if __name__ == "__main__":
    unittest.main()
