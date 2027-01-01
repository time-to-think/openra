"""Drive the real Tokenplay controller with a fixed ra-rules-v1 graph that uses every kind of head.

The rules only make each behavior visible. They are not a tuned strategy. Write them to a file with
``python -m model_arena.tests.test_hl_rules_smoke --write PATH``.
"""

import json
from pathlib import Path
import sys
import unittest

from model_arena.tests.test_hl_rules import RulesCase, rule, rules
from model_arena.tests.test_tokenplay_controller import SPAWNS, battle
from model_arena.tests.test_tokenplay_controller_features import packed
from model_arena.tests.test_tokenplay_controller_support import actor, building, frame, queue

from model_arena.tokenplay import vocab as V
from model_arena.tokenplay.army import COMMIT, HOLD, MARCH, NONE
from model_arena.tokenplay.army_features import NEAREST, SPAWNS as SPAWN_SLOTS
from model_arena.tokenplay.contract import BUILDINGS, INPUTS, WEIGHT_NAMES
from model_arena.tokenplay.controller import make_controller


UNITS = ("e1", "e3", "harv", "3tnk", "2tnk", "ftur", "pbox")
MANY = 1e6


def chosen(kind):
    return "action_type", 0, kind, kind


def legal(kind, item):
    return "item_mask", kind * len(V.ITEMS) + item, 1, 1


def _base_rules():
    mcv, harvester = V.unit_index("mcv"), V.ITEM_INDEX["harv"]
    yield rule("gate", 0, 50)
    # No other type wins while none of these rules fires.
    yield rule("types", V.NOOP, 40)
    yield rule("types", V.PLACE, 1000, ("type_mask", V.PLACE, 1, 1))
    for name in UNITS:
        item = V.ITEM_INDEX[name]
        wanted = [("harvesters", 0, 0, 3)] if item == harvester else []
        yield rule("types", V.PRODUCE, 80, legal(V.PRODUCE, item), *wanted)
        yield rule("items", item, 100, chosen(V.PRODUCE), *wanted)
    for token in range(V.MAX_OWN):
        is_mcv = "own_type", token, mcv, mcv
        yield rule("types", V.DEPLOY, 2000, is_mcv)
        yield rule("selection", token, 100, chosen(V.DEPLOY), is_mcv)
        yield rule("selection", token, -50, chosen(V.DEPLOY))
        yield rule("selection", token, 50, chosen(V.ATTACK))


def _building_rules():
    yield rule("buildings", 0, 40)
    yield rule("buildings", BUILDINGS.index("powr"), 300, ("building_features", 5, 0, 0))
    # Scores add up, so the two refinery rules cover separate counts.
    for name, count, score in (("powr", 0, 250), ("proc", 0, 200), ("barr", 0, 160), ("tent", 0, 160),
                               ("weap", 0, 120), ("proc", 1, 80)):
        index = BUILDINGS.index(name)
        yield rule("buildings", index, score, ("building_counts", index, count, count))


def _army_rules():
    yield rule("army_op", NONE, 40)
    yield rule("army_op", COMMIT, 80, ("home_count", 0, 4, MANY))
    yield rule("army_cmd", HOLD, 50)
    yield rule("army_cmd", 3 + MARCH, 50)
    targets = INPUTS["valid_targets"][1][1]
    for slot, score in ((NEAREST, 200), *zip(SPAWN_SLOTS, (150, 100, 50))):
        yield rule("army_target", targets + slot, score)
    yield rule("air_gate", 0, 50)


def smoke_model():
    weights = [1.0 if name == "air" else 0.0 for name in WEIGHT_NAMES]
    return rules.build_model([*_base_rules(), *_building_rules(), *_army_rules()], weights)


class RulesControllerTest(RulesCase):
    def orders(self, *frames, seed=1):
        controller = make_controller(self.load(smoke_model()), "Multi0", seed, SPAWNS)
        return [controller.orders(observation) for observation in frames]

    def test_produces_units_and_the_missing_building(self):
        for seed in range(20):
            orders = self.orders(battle(), seed=seed)[0]
            produced = sorted((o["queue"], o["item"]) for o in orders if o["action"] == "produce")
            with self.subTest(seed=seed):
                self.assertEqual(produced, [("Building", "powr"), ("Infantry", "e1"), ("Vehicle", "3tnk"),
                                            ("Vehicle", "harv")])

    def test_commits_the_army_toward_the_nearest_known_structure_and_launches_aircraft(self):
        orders = self.orders(battle())[0]
        marches = [o for o in orders if o["action"] == "attack_move"]
        self.assertEqual(sorted(o["actor"] for o in marches), [10, 11, 12, 13])
        self.assertEqual({(o["x"], o["y"]) for o in marches}, {(70, 70)})
        self.assertEqual([o for o in orders if o["action"] == "attack"], [dict(actor=20, action="attack", target=50)])

    def test_places_a_finished_building_on_a_legal_cell(self):
        ready = queue(current="powr", ready=True, placementBuilding="powr",
                      placementMask=packed(96, 96, (30, 30), (36, 36)))
        for seed in range(20):
            orders = self.orders(frame(actors=[building(1)], queues=[ready]), seed=seed)[0]
            with self.subTest(seed=seed):
                self.assertEqual({(o["action"], o["item"]) for o in orders}, {("place", "powr")})
                self.assertLessEqual({(o["x"], o["y"]) for o in orders}, {(32, 33), (38, 39)})

    def test_deploys_only_the_construction_vehicle(self):
        actors = [actor(1, "mcv", legal=("move", "deploy")), building(2, "fact", legalActions=["deploy"])]
        orders = self.orders(frame(actors=actors))[0]
        self.assertEqual(orders, [dict(actor=1, action="deploy")])

    def test_stays_idle_when_no_rule_applies(self):
        barracks = building(2, "barr", legalActions=["rally", "power_down", "sell"])
        self.assertEqual(self.orders(frame(actors=[barracks], queues=[queue(buildable=["dome"])])), [[]])

    def test_a_sequence_replays_identically_with_json_orders(self):
        frames = [battle(4 * i, shift=i % 9, earned=10 * i) for i in range(1, 60)]
        first = self.orders(*frames, seed=7)
        self.assertEqual(first, self.orders(*frames, seed=7))
        self.assertTrue(any(first))
        json.dumps(first, allow_nan=False)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--write"]:
        Path(sys.argv[2]).write_bytes(smoke_model().SerializeToString())
    else:
        unittest.main()
