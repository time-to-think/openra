"""Which ra-rules-v1 rules and files are accepted. Rejected files must never reach ONNX Runtime."""

import hashlib
import json
import unittest
from unittest.mock import patch

from model_arena.tests.test_hl_rules import RulesCase, np, onnx, rule, rules

from onnx import TensorProto, helper, numpy_helper

from model_arena.tokenplay import contract, loader, rules_schema as schema, rules_template as template
from model_arena.weights import ModelFormatError, load_model as load_arena_model


SAMPLE = [rule("gate", 0, 2, ("tick", 0, 10, 20), ("scalars", 4, -1, 0.5)), rule("types", 6, -3.5)]
COEFFICIENTS = [0.0] * 7 + [1.5, 2] + [0.0] * 4


class RuleValidationTest(unittest.TestCase):
    def assert_invalid(self, rule_list, pattern):
        with self.assertRaisesRegex(ModelFormatError, pattern):
            rules.build_model(rule_list)

    def test_rejects_malformed_rules(self):
        valid = rule("gate", 0, 1)
        for bad, pattern in (
            ("gate", "rule 1"), ({}, "keys"), ({**valid, "note": "x"}, "keys"), ({**valid, "when": None}, "when"),
            (rule("gate", 0, 1, *[("tick", 0, 0, 1)] * 5), "4 conditions"),
            (rule("gate", 0, 1, ("tick", 0, 0)), "condition"),
            (rule("unknown", 0, 1), "output"), (rule("gate", 1, 1), "index"), (rule("gate", -1, 1), "index"),
            (rule("gate", 0.0, 1), "index"), (rule("gate", False, 1), "index"), (rule([], 0, 1), "output"),
            (rule("gate", 0, 1, ("unknown", 0, 0, 1)), "input"), (rule("gate", 0, 1, ("tick", 1, 0, 1)), "index"),
            (rule("gate", 0, 1, ("tick", 0, 2, 1)), "bounds"),
            (rule("gate", 0, 1, ("tick", 0, float("nan"), 1)), "number"),
            (rule("gate", 0, 1, ("tick", 0, 0, float("inf"))), "number"),
            (rule("gate", 0, 1, ("tick", 0, 0, 1e39)), "number"),
            (rule("gate", 0, 1, ("tick", 0, "0", 1)), "number"),
            (rule("gate", 0, 1, ("tick", 0, 0, 10 ** 400)), "number"),
            (rule("gate", 0, float("nan")), "number"), (rule("gate", 0, True), "number"),
        ):
            with self.subTest(bad=bad):
                self.assert_invalid([valid, bad], pattern)

    def test_rejects_scores_that_could_reach_the_illegal_value_together(self):
        limit = schema.MAX_TOTAL_SCORE
        rules.build_model([rule("types", 1, limit / 2), rule("types", 1, -limit / 2), rule("types", 2, limit)])
        self.assert_invalid([rule("types", 1, limit / 2), rule("types", 1, -limit / 2), rule("types", 1, 1)], "total")

    def test_rejects_coefficients_the_host_does_not_use(self):
        rules.build_model([], COEFFICIENTS)
        hold = list(COEFFICIENTS)
        hold[contract.WEIGHT_NAMES.index("hold")] = 1
        for weights, pattern in ((COEFFICIENTS[:-1], "13"), (hold, "hold"),
                                 ([0.0] * 7 + [-1.0] + [0.0] * 5, "formation"),
                                 ([0.0] * 7 + [float("nan")] + [0.0] * 5, "formation"), ([False] * 13, "sortie"),
                                 ([0.0] * 7 + ["1.5"] + [0.0] * 5, "formation")):
            with self.subTest(weights=weights), self.assertRaisesRegex(ModelFormatError, pattern):
                rules.build_model([], weights)

    def test_rejects_rule_lists_that_exceed_the_file_limit(self):
        self.assert_invalid([rule("gate", 0, 0)] * 18_000, "1000000 bytes")


class RulesFileTest(RulesCase):
    def setUp(self):
        super().setUp()
        self.proto = rules.build_model(SAMPLE, COEFFICIENTS)

    def assert_rejected(self, model, pattern):
        raw = model if isinstance(model, bytes) else model.SerializeToString()
        self.path.write_bytes(raw)
        with patch.object(loader.ort, "InferenceSession") as session:
            with self.assertRaisesRegex(ModelFormatError, pattern):
                rules.load_model(self.path)
            session.assert_not_called()

    def changed(self, change):
        model = onnx.ModelProto()
        model.CopyFrom(self.proto)
        change(model)
        return model

    def tensor(self, model, name):
        return next(tensor for tensor in model.graph.initializer if tensor.name == name)

    def test_exposes_identity_metadata_and_rules(self):
        model = self.load(self.proto)
        self.assertEqual(model.sha256, hashlib.sha256(self.path.read_bytes()).hexdigest())
        self.assertEqual(model.architecture, "ra-rules-v1")
        self.assertEqual(json.loads(model.metadata["weights"]), COEFFICIENTS)
        self.assertEqual(model.rules, SAMPLE)
        self.assertEqual(rules.build_model(model.rules).graph, self.proto.graph)

    def test_the_template_is_pinned(self):
        onnx.checker.check_model(self.proto, full_check=True)
        self.assertEqual(template.template_digest(), template.TEMPLATE_SHA256)

    def test_runs_the_largest_rule_list(self):
        count = 17_000
        model = self.load(rules.build_model([rule("gate", 0, 0.5, ("tick", 0, i, i + 1)) for i in range(count)]))
        self.assertLessEqual(self.path.stat().st_size, rules.MAX_MODEL_BYTES)
        self.assertEqual(model.run(["gate"], {"tick": np.array([count - 1], np.float32)})[0].tolist(), [1])

    def test_rejects_changes_to_the_template(self):
        def operator(model):
            next(node for node in model.graph.node if node.op_type == "ReduceMin").op_type = "ReduceMax"

        def reduction(model):
            next(node for node in model.graph.node if node.op_type == "ScatterElements").attribute[1].s = b"mul"

        def wiring(model):
            model.graph.node[-1].input[0] = "gate_scores"

        def extra_node(model):
            model.graph.node.append(helper.make_node("Identity", ["tick"], ["unused"]))

        def custom_domain(model):
            model.graph.node[0].domain = "custom"

        def subgraph(model):
            model.graph.node[0].attribute.append(helper.make_attribute("body", model.graph))

        def constant(model):
            self.tensor(model, "score_size").CopyFrom(numpy_helper.from_array(np.array([10 ** 12]), "score_size"))

        def port(model):
            model.graph.input[0].type.tensor_type.shape.dim[0].dim_param = "batch"

        def external(model):
            self.tensor(model, "flat").external_data.add(key="location", value="other.bin")

        for change in (operator, reduction, wiring, extra_node, custom_domain, subgraph, constant, port, external):
            with self.subTest(change=change.__name__):
                self.assert_rejected(self.changed(change), "template")

    def test_rejects_invalid_rule_tensors(self):
        def replace(name, value):
            return lambda model: self.tensor(model, name).CopyFrom(numpy_helper.from_array(value, name))

        def external(model):
            tensor = self.tensor(model, "rule_score")
            tensor.ClearField("raw_data")
            tensor.data_location = TensorProto.EXTERNAL
            tensor.external_data.add(key="location", value="other.bin")

        def truncated(model):
            self.tensor(model, "rule_score").raw_data = b"\0"

        def huge(model):
            self.tensor(model, "rule_score").dims[:] = [2 ** 40]

        def missing(model):
            del model.graph.initializer[0]

        def reordered(model):
            first = onnx.TensorProto()
            first.CopyFrom(model.graph.initializer[0])
            del model.graph.initializer[0]
            model.graph.initializer.insert(1, first)

        index = np.zeros((2, 4), np.int32)
        for change, pattern in (
            (external, "external_data|data_location"), (truncated, "tensor"), (huge, "tensor"), (missing, "tensor"),
            (reordered, "tensor"), (replace("rule_score", np.zeros(2)), "tensor"),
            (replace("rule_score", np.zeros(3, np.float32)), "tensor"),
            (replace("rule_score", np.array([np.nan, 0], np.float32)), "number"),
            (replace("rule_score", np.array([np.inf, 0], np.float32)), "number"),
            (replace("rule_score", np.array([3e38, 0], np.float32)), "total"),
            (replace("rule_target", np.array([0, schema.SCORE_SIZE], np.int32)), "range"),
            (replace("rule_target", np.array([0, -1], np.int32)), "range"),
            (replace("condition_index", index + schema.STATE_SIZE), "range"),
            (replace("condition_index", index - 1), "range"),
            (replace("condition_low", np.full((2, 4), np.nan, np.float32)), "number"),
            (replace("condition_low", np.full((2, 4), 99, np.float32)), "bounds"),
        ):
            with self.subTest(pattern=pattern):
                self.assert_rejected(self.changed(change), pattern)

    def test_rejects_invalid_files(self):
        raw = self.proto.SerializeToString()
        self.assert_rejected(b"", "IR version")
        self.assert_rejected(b"\xff" * 64, "protobuf")
        self.assert_rejected(raw + b"\xfa\x3f\x01x", "unknown")
        self.assert_rejected(raw.replace(b"legacy", b"\xffegacy"), "UTF-8|protobuf")
        self.assert_rejected(raw + b"\0" * rules.MAX_MODEL_BYTES, "exceeds")
        self.assert_rejected(self.changed(lambda model: setattr(model.opset_import[0], "version", 18)), "opset")
        self.assert_rejected(self.changed(lambda model: model.opset_import.add(domain="custom", version=1)), "opset")
        self.assert_rejected(self.changed(lambda model: model.functions.add(name="f", domain="custom")), "functions")

    def test_rejects_metadata_of_another_host(self):
        metadata = {entry.key: entry.value for entry in self.proto.metadata_props}
        for key, value in (("openra.architecture", "ra-tokenplay-v1"), ("openra.architecture", None),
                           ("decoder", "modern"),
                           ("economy", "[1, 0]"), ("types", "[]"), ("items", None), ("buildings", "["),
                           ("weight_names", "[" * 100_000), ("weights", None), ("weights", "[NaN]"), ("weights", "13"),
                           ("weights", json.dumps([0] * 12 + [10 ** 400]))):
            changed = {**metadata, key: value}
            if value is None:
                del changed[key]
            with self.subTest(key=key, value=str(value)[:20]):
                self.assert_rejected(self.changed(lambda model: helper.set_model_props(model, changed)),
                                     "architecture" if key == "openra.architecture" else key)
        duplicated = self.changed(lambda model: model.metadata_props.add(key="decoder", value="legacy"))
        self.assert_rejected(duplicated, "duplicate")

    def test_the_other_loaders_reject_rules(self):
        self.path.write_bytes(self.proto.SerializeToString())
        for load in (loader.load_model, load_arena_model):
            with self.assertRaises(ModelFormatError):
                load(self.path)

    def test_rejects_invalid_feeds_and_requests(self):
        model = self.load(self.proto)
        for names, feeds in ((["gate"], {"tick": np.array([np.nan], np.float32)}), (["gate"], {"tick": np.zeros(1)}),
                             (["gate"], {"action_type": np.array([16])}), (["gate"], {"unknown": np.zeros(1)}),
                             (["unknown"], {}), ([], {})):
            with self.subTest(names=names, feeds=feeds), self.assertRaises(ValueError):
                model.run(names, feeds)


if __name__ == "__main__":
    unittest.main()
