"""Aircraft strikes sampled from the fog-free pointer head."""

import unittest

from model_arena.tests.test_tokenplay_controller_support import FakeModel, actor, building, frame, np

from model_arena.tokenplay import vocab as V
from model_arena.tokenplay.aircraft import Aircraft
from model_arena.tokenplay.features import GameState, encode


def plane(ident, targets, kind="mig", **extra):
    return actor(ident, kind, legal=("attack",) if targets else (), attackTargets=targets or None, speed=None, **extra)


class AircraftTest(unittest.TestCase):
    def setUp(self):
        self.model = FakeModel(air_gate=50.0, selection=50.0, target=np.arange(96) * 100.0)
        self.air = Aircraft(self.model, 1, "Multi0")

    def step(self, actors, frozen=(), tick=48):
        arrays, view = encode(frame(tick, actors, frozen), GameState())
        return [(view.own[a["select"][0]]["id"], view.enemy[a["target_token"]][0]["id"])
                for a in self.air.step(arrays, view)]

    def test_each_aircraft_points_at_its_own_legal_targets(self):
        enemies = [actor(ident, own=False) for ident in (5, 6, 7)]
        actors = [plane(2, [5, 6]), plane(3, [7], "yak"), plane(4, []), *enemies,
                  actor(1, "3tnk", legal=("attack",), attackTargets=[5])]
        self.assertEqual(self.step(actors), [(2, 6), (3, 7)])
        pointers = [feeds for names, feeds in self.model.calls if names == ("target",)]
        self.assertEqual([np.flatnonzero(feeds["selected"][0]).tolist() for feeds in pointers], [[1], [2]])

    def test_remembered_structures_are_hidden_from_the_strike_inputs(self):
        actors = [plane(2, [5]), building(5, "powr", 40, 40, own=False)]
        self.step(actors, [building(9, "fact", 70, 70, own=False)])
        feeds = self.model.calls[0][1]
        self.assertEqual(int(feeds["enemy_valid"].sum()), 1)
        self.assertEqual(float(feeds["scalars"][0, V.BUILDING_BUSY + 7]), 0)
        self.assertEqual(float(feeds["grid"][0, 7].sum()), 1)

    def test_closed_gate_or_unselected_aircraft_stay(self):
        actors = [plane(2, [5]), actor(5, own=False)]
        for output in ("air_gate", "selection"):
            self.model.outputs.update(air_gate=50.0, selection=50.0)
            self.model.outputs[output] = -50.0
            self.assertEqual(self.step(actors), [])

    def test_a_busy_aircraft_keeps_its_current_target(self):
        target = actor(5, own=False)
        self.assertEqual(self.step([plane(2, [5]), target]), [(2, 5)])
        self.assertEqual(self.step([plane(2, [5], idle=False), target], tick=96), [])
        self.assertEqual(self.step([plane(2, [5]), target], tick=144), [(2, 5)])

    def test_no_eligible_aircraft_needs_no_inference(self):
        self.assertEqual(self.step([plane(2, []), actor(5, own=False)]), [])
        self.assertEqual(self.model.calls, [])


if __name__ == "__main__":
    unittest.main()
