"""Order assembly of a whole Tokenplay seat and its map metadata.

Set OPENRA_TOKENPLAY_MODEL to a Tokenplay ONNX file to also drive the controller with the real network.
"""

import importlib.util
import json
import os
from pathlib import Path
import unittest
import warnings

from model_arena.tests.test_tokenplay_controller_support import FakeModel, actor, building, frame, np, prefer, queue
from model_arena.tests.test_tokenplay_controller_aircraft import plane

from model_arena.tokenplay import vocab as V
from model_arena.tokenplay.contract import BUILDINGS
from model_arena.tokenplay.controller import make_controller
from model_arena.tokenplay.spawns import map_spawns


SPAWNS = [(20, 20), (80, 80)]
REAL_MODEL = os.environ.get("OPENRA_TOKENPLAY_MODEL")
HAS_ONNX = all(importlib.util.find_spec(name) for name in ("onnx", "onnxruntime"))


def battle(tick=48, shift=0, **options):
    own = [building(1), building(2, "barr", 24, 20, legalActions=["rally", "power_down"]),
           actor(3, "harv", 26 + shift, 24, legal=("move", "harvest", "stop"), cargo=5),
           *(actor(10 + i, kind, 30 + i + shift, 30) for i, kind in enumerate(["e1", "e1", "3tnk", "v2rl"])),
           plane(20, [50], x=22, y=22)]
    queues = [queue(buildable=["powr", "proc"]), queue("Infantry", buildable=["e1", "e2"]),
              queue("Vehicle", buildable=["harv", "3tnk"])]
    enemies = [actor(50, "e1", 60, 60, own=False), building(51, "powr", 70, 70, own=False)]
    return frame(tick, [*own, *enemies], [building(52, "weap", 74, 74, own=False)], queues,
                 resources=[(30, 24)], **options)


class ControllerTest(unittest.TestCase):
    def model(self, **outputs):
        return FakeModel(**{"army_op": prefer(3, 1), "army_cmd": prefer(3, 2), "army_target": prefer(11, 3), **outputs})

    def test_every_head_contributes_legal_orders(self):
        model = self.model(gate=50.0, types=prefer(16, V.PRODUCE), air_gate=50.0, selection=50.0,
                           items=lambda feeds: np.where(feeds["item_mask"][0, V.PRODUCE], 0, -1e9),
                           buildings=prefer(17, BUILDINGS.index("proc")))
        orders = make_controller(model, "Multi0", 1, SPAWNS).orders(battle())
        produced = [(o["queue"], o["item"]) for o in orders if o["action"] == "produce"]
        self.assertEqual(sorted(produced), [("Building", "proc"), ("Infantry", "e1"), ("Infantry", "e2"),
                                            ("Vehicle", "3tnk"), ("Vehicle", "harv")])
        self.assertEqual(sorted(o["actor"] for o in orders if o["action"] == "attack_move"), [10, 11, 12, 13])
        self.assertEqual([o for o in orders if o["action"] == "attack"], [dict(actor=20, action="attack", target=50)])
        json.dumps(orders, allow_nan=False)

    def test_base_policy_never_orders_army_units(self):
        model = self.model(gate=50.0, types=prefer(16, V.STOP), selection=50.0, army_cmd=prefer(3, 0))
        observation = battle()
        for unit in observation["actors"]:
            if unit["own"]:
                unit["legalActions"] = [*unit["legalActions"], "stop"]
        orders = make_controller(model, "Multi0", 1, SPAWNS).orders(observation)
        self.assertEqual({o["actor"] for o in orders if o["action"] == "stop"}, {1, 2, 3, 20})

    def test_a_later_order_replaces_an_earlier_one_for_the_same_actor(self):
        kinds = iter([V.STOP, V.HARVEST, V.STOP, V.STOP])
        model = self.model(gate=lambda feeds: 50.0 if feeds["micro"][0, 0] < 0.5 else -50.0, selection=50.0,
                           types=lambda feeds: prefer(16, next(kinds)),
                           coarse=prefer(1024, 7 * 32 + 9), fine=prefer(9, 1))
        orders = make_controller(model, "Multi0", 1, SPAWNS).orders(battle())
        self.assertEqual([o for o in orders if o["actor"] == 3], [dict(actor=3, action="harvest", x=30, y=24)])

    def test_issued_orders_become_the_next_observation_history(self):
        model = self.model(gate=-50.0)
        controller = make_controller(model, "Multi0", 1, SPAWNS)
        controller.orders(battle(48))
        controller.orders(battle(52))
        scalars = [feeds["scalars"][0] for names, feeds in model.calls if "gate" in names][-1]
        self.assertEqual(np.flatnonzero(scalars[6:22]).tolist(), [V.ATTACK_MOVE])
        self.assertAlmostEqual(float(scalars[5]), 4 / 256)
        controller.orders(battle(56))
        scalars = [feeds["scalars"][0] for names, feeds in model.calls if "gate" in names][-1]
        self.assertEqual(np.flatnonzero(scalars[6:22]).tolist(), [V.NOOP])

    def test_zero_air_coefficient_grounds_the_strike_head(self):
        model = self.model(air_gate=50.0, selection=50.0)
        weights = json.loads(model.metadata["weights"])
        weights[8] = 0
        model.metadata = {"weights": json.dumps(weights)}
        orders = make_controller(model, "Multi0", 1, SPAWNS).orders(battle())
        self.assertFalse([o for o in orders if o["action"] == "attack"])

    def test_spawns_come_from_the_host_or_the_frame(self):
        for given, observed in ((SPAWNS, None), ((), [dict(x=x, y=y) for x, y in SPAWNS])):
            model = self.model()
            observation = battle()
            if observed:
                observation["map"]["spawns"] = observed
            make_controller(model, "Multi0", 1, given).orders(observation)
            valid = next(feeds["valid_targets"][0] for names, feeds in model.calls if "army_op" in names)
            self.assertEqual(valid[8:].tolist(), [True, False, False])

    def test_missing_spawns_are_reported_once(self):
        controller = make_controller(self.model(), "Multi0", 1)
        with self.assertWarnsRegex(RuntimeWarning, "spawn"):
            controller.orders(battle(48))
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            controller.orders(battle(52))


class SpawnTest(unittest.TestCase):
    def test_spawn_points_come_from_actors_or_player_homes(self):
        maps = Path(__file__).resolve().parents[2] / "mods" / "ra" / "maps"
        for name, expected in (("economy-league-four-corners-fog", [(11, 11), (49, 11), (49, 49), (11, 49)]),
                               ("economy-league-crossroads-fog", [(4, 6), (32, 6)])):
            self.assertEqual(map_spawns((maps / name / "map.yaml").read_text(encoding="utf-8-sig")), expected)

    def test_a_map_without_spawn_points_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "spawn"):
            map_spawns("Actors:\n\tActor0: fact\n\t\tLocation: 1,1\n")


@unittest.skipUnless(REAL_MODEL and HAS_ONNX, "set OPENRA_TOKENPLAY_MODEL")
class RealModelTest(unittest.TestCase):
    def test_a_sequence_replays_identically_with_legal_json_orders(self):
        from model_arena.tokenplay.loader import load_model

        model = load_model(REAL_MODEL)
        runs = []
        for _ in range(2):
            controller = make_controller(model, "Multi0", 7, SPAWNS)
            runs.append([controller.orders(battle(4 * i, shift=i % 9, earned=10 * i)) for i in range(1, 60)])
        self.assertEqual(runs[0], runs[1])
        orders = [order for reply in runs[0] for order in reply]
        self.assertTrue(orders)
        json.dumps(orders, allow_nan=False)


if __name__ == "__main__":
    unittest.main()
