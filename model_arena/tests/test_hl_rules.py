"""Scores of ra-rules-v1 files, run through the real ONNX Runtime."""

import importlib.util
from pathlib import Path
import tempfile
import unittest


if any(importlib.util.find_spec(name) is None for name in ("numpy", "onnx", "onnxruntime")):
    raise unittest.SkipTest("optional ONNX dependencies are unavailable")

import numpy as np
import onnx
import onnxruntime as ort

from model_arena.tokenplay import contract, rules


def rule(output, index, score, *when):
    return dict(when=[list(condition) for condition in when], output=output, index=index, score=score)


def opened():
    """Feeds that make every masked choice legal."""
    return {name: np.ones(contract.INPUTS[name][1], bool)
            for name in ("type_mask", "item_mask", "selection_legal", "enemy_valid", "cell_mask", "valid_targets")}


class RulesCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "rules.onnx"

    def load(self, model):
        self.path.write_bytes(model.SerializeToString())
        return rules.load_model(self.path)

    def score(self, rule_list, name, **feeds):
        return self.load(rules.build_model(rule_list)).run([name], feeds)[0]


class RulesScoreTest(RulesCase):
    def test_a_condition_includes_both_bounds(self):
        low, high = np.float32(0.1), np.float32(0.7)
        below, above = np.nextafter(low, np.float32(-1)), np.nextafter(high, np.float32(1))
        model = self.load(rules.build_model([rule("gate", 0, 2.5, ("scalars", 3, 0.1, 0.7))]))
        for value, expected in ((below, 0), (low, 2.5), (high, 2.5), (above, 0)):
            scalars = np.zeros((1, 30), np.float32)
            scalars[0, 3] = value
            with self.subTest(value=value):
                self.assertEqual(model.run(["gate"], {"scalars": scalars})[0].tolist(), [expected])

    def test_every_condition_of_a_rule_must_hold(self):
        conditions = [("tick", 0, 100, 200), ("harvesters", 0, 2, 2), ("item_id", 0, -1, -1), ("operation", 0, 0, 1)]
        model = self.load(rules.build_model([rule("gate", 0, 1, *conditions)]))
        held = {"tick": np.array([150], np.float32), "harvesters": np.array([2], np.float32)}
        self.assertEqual(model.run(["gate"], held)[0].tolist(), [1])
        for change in ({"tick": np.array([99], np.float32)}, {"harvesters": np.array([3], np.float32)},
                       {"item_id": np.array([0])}, {"operation": np.array([2])}):
            with self.subTest(change=change):
                self.assertEqual(model.run(["gate"], {**held, **change})[0].tolist(), [0])

    def test_scores_of_fired_rules_add_up_per_output(self):
        scores = self.score([rule("buildings", 2, 1.5), rule("buildings", 2, -4), rule("buildings", 16, 3),
                             rule("buildings", 2, 8, ("tick", 0, 1, 2))], "buildings")
        expected = np.zeros((1, 17))
        expected[0, [2, 16]] = -2.5, 3
        np.testing.assert_array_equal(scores, expected)

    def test_conditions_address_every_input_in_c_order(self):
        for name, (dtype, shape) in contract.INPUTS.items():
            last = int(np.prod(shape)) - 1
            model = self.load(rules.build_model([rule("gate", 0, 1, (name, last, 1, 1))]))
            value = np.zeros(shape, dtype)
            with self.subTest(name=name):
                self.assertEqual(model.run(["gate"], {name: value})[0].tolist(), [0])
                value.reshape(-1)[last] = 1
                self.assertEqual(model.run(["gate"], {name: value})[0].tolist(), [1])

    def test_rules_address_every_output_in_c_order(self):
        sizes = {name: int(np.prod(shape)) for name, shape in contract.OUTPUTS.items()}
        counts = {"home_count": np.array([9], np.float32), "field_count": np.array([9], np.float32)}
        model = self.load(rules.build_model([rule(name, size - 1, 7) for name, size in sizes.items()]))
        for name, array in zip(sizes, model.run(list(sizes), {**opened(), **counts})):
            with self.subTest(name=name):
                self.assertEqual(array.shape, contract.OUTPUTS[name])
                self.assertEqual(array.reshape(-1).tolist(), [0] * (sizes[name] - 1) + [7])

    def test_a_graph_without_rules_scores_zero(self):
        session = ort.InferenceSession(rules.build_model([]).SerializeToString(), providers=["CPUExecutionProvider"])
        feeds = {name: np.ones(shape, dtype) for name, (dtype, shape) in contract.INPUTS.items()}
        for array in session.run(list(contract.OUTPUTS), feeds):
            self.assertFalse(array.any())


class RulesMaskTest(RulesCase):
    """The host applies the masks that the v1 network carries inside its graph."""

    def legal(self, name, **feeds):
        scores = self.score([rule(name, index, 5) for index in range(3)], name, **feeds).reshape(-1)
        return np.flatnonzero(scores > rules.ILLEGAL / 2).tolist()

    def mask(self, name, *indices):
        value = np.zeros(contract.INPUTS[name][1], bool)
        value.reshape(-1)[list(indices)] = True
        return {name: value}

    def test_missing_masks_leave_every_choice_illegal(self):
        for name in ("types", "items", "selection", "target", "coarse", "fine", "army_target"):
            with self.subTest(name=name):
                self.assertEqual(self.legal(name), [])

    def test_each_mask_limits_its_output(self):
        for name, mask, size in (("types", "type_mask", 16), ("selection", "selection_legal", 160),
                                 ("target", "enemy_valid", 96)):
            with self.subTest(name=name):
                self.assertEqual(self.legal(name, **self.mask(mask, 1, size - 1)), [1, size - 1])
        self.assertEqual(self.legal("army_target", **self.mask("valid_targets", 3)), [3, 14])

    def test_items_follow_the_chosen_action_type(self):
        mask = self.mask("item_mask", 6 * 81 + 2, 7 * 81 + 5)
        self.assertEqual(self.legal("items", action_type=np.array([6]), **mask), [2])
        self.assertEqual(self.legal("items", action_type=np.array([7]), **mask), [5])

    def test_cells_are_grouped_by_bin(self):
        # Row 7, column 11 lies in bin (2, 3) at offset (1, 2).
        mask = self.mask("cell_mask", 7 * 96 + 11)
        self.assertEqual(self.legal("coarse", **mask), [2 * 32 + 3])
        self.assertEqual(self.legal("fine", cell_bin=np.array([2 * 32 + 3]), **mask), [1 * 3 + 2])
        self.assertEqual(self.legal("fine", cell_bin=np.array([0]), **mask), [])

    def test_the_reserve_stays_within_its_source_group(self):
        rule_list = [rule("reserve_keep", index, score) for index, score in enumerate((-3, 50, 50))]
        counts = {"home_count": np.array([4], np.float32), "field_count": np.array([6], np.float32)}
        self.assertEqual(self.score(rule_list, "reserve_keep", **counts).tolist(), [[0, 4, 6]])
        self.assertEqual(self.score(rule_list, "reserve_keep").tolist(), [[0, 0, 0]])
        self.assertEqual(self.score([rule("reserve_keep", 1, -2)], "reserve_keep", **counts).tolist(), [[0, 0, 0]])

    def test_outputs_keep_the_requested_order(self):
        model = self.load(rules.build_model([rule("gate", 0, 1), rule("types", 3, 2)]))
        types, gate = model.run(["types", "gate"], self.mask("type_mask", 3))
        self.assertEqual((int(np.argmax(types)), gate.tolist()), (3, [1]))


if __name__ == "__main__":
    unittest.main()
