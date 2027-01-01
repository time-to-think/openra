"""Exercise the fixed-graph Tokenplay validation and CPU inference.

Set OPENRA_TOKENPLAY_MODEL to a Tokenplay ONNX file to also check the published graph.
"""

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from model_arena.weights import ModelFormatError, load_model as load_arena_model


HAS_ONNX = all(importlib.util.find_spec(name) for name in ("onnx", "onnxruntime"))
REAL_MODEL = os.environ.get("OPENRA_TOKENPLAY_MODEL")
if HAS_ONNX:
    import numpy as np
    import onnx
    import onnxruntime as ort
    from onnx import TensorProto, helper, numpy_helper

    from model_arena.tokenplay import contract, loader

ILLEGAL = -1e9


def fixture():
    """A small graph with the Tokenplay ports; tests pin the contract to its digest."""
    elements = {"float32": TensorProto.FLOAT, "int64": TensorProto.INT64, "bool": TensorProto.BOOL}
    inputs = [helper.make_tensor_value_info(name, elements[dtype], shape)
              for name, (dtype, shape) in contract.INPUTS.items()]
    outputs = [helper.make_tensor_value_info(name, TensorProto.FLOAT, shape)
               for name, shape in contract.OUTPUTS.items()]
    coefficients = [2.5, 2.0, 3.0, 3.0, 1.0, 0.0, 0.0, 1.5, 2, 0.0, 0.8, 0.0, 0.0]
    weights = {name: np.full(shape, 0.5, np.float32) for name, shape in contract.OUTPUTS.items()
               if name not in ("fine", "reserve_keep")}
    weights["fine"] = np.arange(1024 * 9, dtype=np.float32).reshape(1024, 9)
    weights["reserve_keep"] = np.arange(9, dtype=np.float32).reshape(3, 3)
    weights["std"] = np.ones(287, np.float32)
    weights["coefficients"] = np.array(coefficients, np.float32)
    nodes = [
        helper.make_node("Constant", [], ["illegal"], value=numpy_helper.from_array(np.float32(ILLEGAL))),
        helper.make_node("Constant", [], ["axis"], value=numpy_helper.from_array(np.array([1], np.int64))),
        helper.make_node("Constant", [], ["parts"], value=numpy_helper.from_array(np.array([1, 12], np.int64))),
        helper.make_node("Split", ["w_coefficients", "parts"], ["sortie", "rest"], axis=0),
        helper.make_node("Add", ["tick", "sortie"], ["tick_sortie"]),
        helper.make_node("Add", ["tick_sortie", "w_gate"], ["gate"]),
        helper.make_node("Where", ["type_mask", "w_types", "illegal"], ["types"]),
        helper.make_node("Gather", ["w_fine", "cell_bin"], ["fine"], axis=0),
        helper.make_node("Gather", ["w_reserve_keep", "operation"], ["reserve_keep"], axis=0),
        helper.make_node("Div", ["building_features", "w_std"], ["scaled"]),
        helper.make_node("ReduceSum", ["scaled", "axis"], ["total"], keepdims=1),
        helper.make_node("Add", ["total", "w_buildings"], ["buildings"]),
    ]
    produced = {name for node in nodes for name in node.output}
    nodes += [helper.make_node("Identity", [f"w_{name}"], [name])
              for name in contract.OUTPUTS if name not in produced]
    model = helper.make_model(
        helper.make_graph(nodes, "fixture", inputs, outputs,
                          [numpy_helper.from_array(value, f"w_{name}") for name, value in weights.items()]),
        ir_version=8, opset_imports=[helper.make_opsetid("", 17)],
    )
    helper.set_model_props(model, {
        "weights": json.dumps(coefficients), "decoder": "legacy", "economy": "[0.0, 0.0]",
        **{key: json.dumps(value) for key, value in contract.VOCABULARIES.items()},
    })
    return model


def replace_weight(model, name, change):
    tensor = next(tensor for tensor in model.graph.initializer if tensor.name == name)
    values = numpy_helper.to_array(tensor).copy()
    change(values)
    tensor.CopyFrom(numpy_helper.from_array(values, name))


def rename_tensors(model):
    """Rename everything except the ports, as a different exporter run does."""
    ports = {port.name for port in (*model.graph.input, *model.graph.output)}

    def renamed(name):
        return name if not name or name in ports else f"renamed::{name}"

    for tensor in model.graph.initializer:
        tensor.name = renamed(tensor.name)
    for index, node in enumerate(model.graph.node):
        node.name = f"renamed::{index}"
        node.input[:] = [renamed(name) for name in node.input]
        node.output[:] = [renamed(name) for name in node.output]


class LoaderCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "model.onnx"

    def load(self, model):
        self.path.write_bytes(model.SerializeToString())
        return loader.load_model(self.path)

    def assert_rejected(self, model, pattern):
        with patch.object(loader.ort, "InferenceSession") as session:
            with self.assertRaisesRegex(ModelFormatError, pattern):
                self.load(model)
            session.assert_not_called()


@unittest.skipUnless(HAS_ONNX, "optional ONNX dependencies are unavailable")
class TokenplayLoaderTest(LoaderCase):
    def setUp(self):
        super().setUp()
        self.proto = fixture()
        pinned = patch.object(contract, "GRAPH_SHA256", loader.graph_digest(self.proto.graph))
        pinned.start()
        self.addCleanup(pinned.stop)

    def test_exposes_identity_and_runs_requested_outputs_in_order(self):
        model = self.load(self.proto)
        self.assertEqual(model.sha256, hashlib.sha256(self.path.read_bytes()).hexdigest())
        self.assertEqual(model.architecture, "ra-tokenplay-v1")
        self.assertEqual(model.metadata["decoder"], "legacy")
        fine, gate = model.run(["fine", "gate"], {
            "cell_bin": np.array([2], np.int64), "tick": np.array([4.], np.float32)})
        np.testing.assert_array_equal(fine, [np.arange(18, 27)])
        np.testing.assert_array_equal(gate, [7.])

    def test_accepts_other_weights_and_tensor_names(self):
        rename_tensors(self.proto)
        replace_weight(self.proto, "renamed::w_gate", lambda values: values.fill(-1))
        self.assertEqual(self.load(self.proto).run(["gate"], {})[0].tolist(), [1.5])

    def node(self, output):
        return next(node for node in self.proto.graph.node if output in node.output)

    def set_metadata(self, **changes):
        metadata = {entry.key: entry.value for entry in self.proto.metadata_props}
        helper.set_model_props(self.proto, {**metadata, **changes})

    def test_rejects_changed_structure(self):
        def constant(model):
            self.node("illegal").attribute[0].t.CopyFrom(numpy_helper.from_array(np.float32(-5)))

        def attribute(model):
            self.node("total").attribute[0].i = 0

        def operator(model):
            self.node("gate").op_type = "Mul"

        def wiring(model):
            self.node("gate").input[0] = "tick"

        def weight_shape(model):
            tensor = next(t for t in model.graph.initializer if t.name == "w_gate")
            tensor.dims[:] = [1, 1]

        def extra_node(model):
            model.graph.node.append(helper.make_node("Identity", ["tick"], ["unused"]))

        def extra_constant(model):
            model.graph.node.append(helper.make_node(
                "Constant", [], ["unused"], value=numpy_helper.from_array(np.float32(1))))

        def extra_weight(model):
            model.graph.initializer.append(numpy_helper.from_array(np.zeros(1, np.float32), "unused"))

        def undefined(model):
            self.node("gate").input[0] = "missing"

        def duplicate(model):
            self.node("total").output[0] = "scaled"

        for change in (constant, attribute, operator, wiring, weight_shape, extra_node, extra_constant,
                       extra_weight, undefined, duplicate):
            with self.subTest(change=change.__name__):
                original = onnx.ModelProto()
                original.CopyFrom(self.proto)
                change(self.proto)
                self.assert_rejected(self.proto, "graph|tensor")
                self.proto = original

    def test_rejects_changed_ports(self):
        self.proto.graph.input[0].type.tensor_type.shape.dim[0].dim_param = "batch"
        self.assert_rejected(self.proto, "ports")
        self.proto = fixture()
        del self.proto.graph.output[-1]
        self.assert_rejected(self.proto, "ports")

    def test_rejects_external_data_and_nested_or_custom_code(self):
        tensor = self.proto.graph.initializer[0]
        tensor.data_location = TensorProto.EXTERNAL
        tensor.external_data.add(key="location", value="separate.bin")
        self.assert_rejected(self.proto, "external_data|data_location")

        self.proto = fixture()
        constant = self.node("illegal").attribute[0].t
        constant.external_data.add(key="location", value="separate.bin")
        self.assert_rejected(self.proto, "external_data")

        self.proto = fixture()
        self.proto.functions.add(name="unused", domain="custom")
        self.assert_rejected(self.proto, "functions")

        self.proto = fixture()
        self.node("gate").domain = "custom"
        self.assert_rejected(self.proto, "domain")

        self.proto = fixture()
        self.node("gate").attribute.append(helper.make_attribute("body", self.proto.graph))
        self.assert_rejected(self.proto, "attribute")

    def test_rejects_invalid_files(self):
        for raw, pattern in ((b"", "IR version"), (b"\xff" * 64, "protobuf"),
                             (self.proto.SerializeToString() + b"\xfa\x3f\x01x", "unknown")):
            with self.subTest(pattern=pattern):
                self.path.write_bytes(raw)
                with self.assertRaisesRegex(ModelFormatError, pattern):
                    loader.load_model(self.path)
        with self.path.open("wb") as file:
            file.truncate(loader.MAX_MODEL_BYTES + 1)
        with self.assertRaisesRegex(ModelFormatError, "exceeds"):
            loader.load_model(self.path)
        self.proto.opset_import[0].version = 18
        self.assert_rejected(self.proto, "opset")

    def test_rejects_text_that_is_not_utf8(self):
        raw = self.proto.SerializeToString()
        for text in (b"ReduceSum", b"keepdims", b"legacy", b"w_gate"):
            with self.subTest(text=text):
                self.assertIn(text, raw)
                self.path.write_bytes(raw.replace(text, b"\xff" + text[1:]))
                with self.assertRaises(ModelFormatError):
                    loader.load_model(self.path)

    def test_rejects_unusable_weights(self):
        for value in (np.nan, np.inf):
            replace_weight(self.proto, "w_types", lambda values: values.fill(value))
            self.assert_rejected(self.proto, "non-finite")
        self.proto = fixture()
        replace_weight(self.proto, "w_std", lambda values: values.fill(0))
        self.assert_rejected(self.proto, "positive")
        self.proto = fixture()
        self.proto.graph.initializer[0].raw_data = b""
        self.assert_rejected(self.proto, "size")
        for dtype in (np.float64, np.int64):
            self.proto = fixture()
            tensor = next(t for t in self.proto.graph.initializer if t.name == "w_gate")
            tensor.CopyFrom(numpy_helper.from_array(np.ones(1, dtype), tensor.name))
            self.assert_rejected(self.proto, "float32")

    def test_rejects_metadata_that_contradicts_the_host_or_graph(self):
        for changes, pattern in (
            ({"types": json.dumps(contract.TYPES[::-1])}, "types"),
            ({"items": json.dumps(contract.ITEMS[:-1])}, "items"),
            ({"buildings": "["}, "buildings"),
            ({"weight_names": "[" * 100_000}, "weight_names"),
            ({"decoder": "modern"}, "decoder"),
            ({"economy": "[0.5, 0.0]"}, "economy"),
            ({"weights": json.dumps([0.0] * 13)}, "weights"),
            ({"weights": "[NaN]"}, "weights"),
            ({"weights": json.dumps([10 ** 400] * 13)}, "weights"),
            ({"openra.architecture": "ra-g8-v1"}, "architecture"),
        ):
            with self.subTest(pattern=pattern):
                self.proto = fixture()
                self.set_metadata(**changes)
                self.assert_rejected(self.proto, pattern)
        self.proto = fixture()
        del self.proto.metadata_props[0]
        self.assert_rejected(self.proto, "weights")
        self.proto = fixture()
        self.proto.metadata_props.add(key="decoder", value="legacy")
        self.assert_rejected(self.proto, "duplicate")

    def test_rejects_coercible_non_numeric_coefficients(self):
        for name, value in (("formation", "1.5"), ("hold", False)):
            with self.subTest(name=name):
                self.proto = fixture()
                coefficients = json.loads(self.proto.metadata_props[0].value)
                coefficients[contract.WEIGHT_NAMES.index(name)] = value
                self.set_metadata(weights=json.dumps(coefficients))
                self.assert_rejected(self.proto, "weights")

    def test_rejects_coefficients_the_graph_ignores(self):
        coefficients = json.loads(self.proto.metadata_props[0].value)
        coefficients[contract.WEIGHT_NAMES.index("hold")] = 1.0
        self.set_metadata(weights=json.dumps(coefficients))
        replace_weight(self.proto, "w_coefficients", lambda values: np.copyto(values, coefficients))
        self.assert_rejected(self.proto, "hold")

    def test_the_regular_arena_loader_still_rejects_tokenplay(self):
        self.path.write_bytes(self.proto.SerializeToString())
        with self.assertRaises(ModelFormatError):
            load_arena_model(self.path)

    def test_missing_inputs_leave_every_action_illegal(self):
        types, reserve, fine = self.load(self.proto).run(["types", "reserve_keep", "fine"], {})
        np.testing.assert_array_equal(types, np.full((1, 16), np.float32(ILLEGAL)))
        np.testing.assert_array_equal(reserve, [[0, 1, 2]])
        np.testing.assert_array_equal(fine, [np.arange(9)])
        self.assertEqual(loader.default_feeds()["item_id"].tolist(), [-1])

    def test_rejects_invalid_feeds(self):
        model = self.load(self.proto)
        for name, value, pattern in (
            ("unknown", np.zeros(1, np.float32), "unknown"),
            ("tick", [1.0], "float32"),
            ("tick", np.zeros(1), "float32"),
            ("tick", np.zeros((1, 1), np.float32), "shape"),
            ("tick", np.array([np.nan], np.float32), "finite"),
            ("field_count", np.array([-1], np.float32), "negative"),
            ("type_mask", np.ones((1, 16), np.int64), "bool"),
            ("action_type", np.array([-1]), "between 0 and 15"),
            ("action_type", np.array([16]), "between 0 and 15"),
            ("item_id", np.array([-2]), "between -1 and 80"),
            ("item_id", np.array([81]), "between -1 and 80"),
            ("cell_bin", np.array([1024]), "between 0 and 1023"),
            ("operation", np.array([3]), "between 0 and 2"),
        ):
            with self.subTest(name=name, pattern=pattern):
                with self.assertRaisesRegex(ValueError, pattern):
                    model.run(["gate"], {name: value})

    def test_rejects_invalid_output_requests(self):
        model = self.load(self.proto)
        for names in ([], ["unknown"], ["gate", "gate"], "gate"):
            with self.subTest(names=names), self.assertRaisesRegex(ValueError, "output"):
                model.run(names, {})

    def test_rejects_non_finite_outputs(self):
        replace_weight(self.proto, "w_gate", lambda values: values.fill(np.finfo(np.float32).max))
        model = self.load(self.proto)
        with self.assertRaisesRegex(ModelFormatError, "non-finite"):
            model.run(["gate"], {"tick": np.full(1, np.finfo(np.float32).max)})


def sample_feeds(seed):
    random = np.random.default_rng(seed)
    feeds = {}
    for name, (dtype, shape) in contract.INPUTS.items():
        if dtype == "bool":
            feeds[name] = random.random(shape) < 0.5
        elif dtype == "int64":
            low, high = contract.INDEX_RANGES.get(name, (0, 63))
            feeds[name] = random.integers(low, high, shape, np.int64, endpoint=True)
        else:
            feeds[name] = random.random(shape, np.float32)
    return feeds


@unittest.skipUnless(HAS_ONNX and REAL_MODEL, "OPENRA_TOKENPLAY_MODEL is not set")
class TokenplayPublishedGraphTest(LoaderCase):
    def setUp(self):
        super().setUp()
        self.proto = onnx.load(REAL_MODEL, load_external_data=False)

    def test_matches_a_plain_runtime_session_for_all_index_extremes(self):
        model = loader.load_model(REAL_MODEL)
        session = ort.InferenceSession(REAL_MODEL, providers=["CPUExecutionProvider"])
        names = list(contract.OUTPUTS)
        for seed in range(6):
            feeds = sample_feeds(seed)
            if seed < 2:
                for name, limits in contract.INDEX_RANGES.items():
                    feeds[name][:] = limits[seed]
            for name, actual, expected in zip(names, model.run(names, feeds), session.run(names, feeds)):
                with self.subTest(seed=seed, name=name):
                    np.testing.assert_allclose(actual, expected, rtol=1e-4, atol=3e-4)

    def test_masks_block_illegal_choices(self):
        model = loader.load_model(REAL_MODEL)
        for name in ("types", "items", "selection", "target", "coarse", "fine"):
            with self.subTest(name=name):
                self.assertTrue((model.run([name], {})[0] < ILLEGAL / 2).all())
        mask = np.zeros((1, 16), bool)
        mask[0, 4] = True
        self.assertEqual((model.run(["types"], {"type_mask": mask})[0] > ILLEGAL / 2).nonzero()[1].tolist(), [4])

    def test_accepts_retrained_weights_and_rejects_a_changed_constant(self):
        before = loader.load_model(REAL_MODEL)
        for tensor in self.proto.graph.initializer:
            if list(tensor.dims) != [13]:
                replace_weight(self.proto, tensor.name, lambda values: np.multiply(values, 1.01, out=values))
        rename_tensors(self.proto)
        after = self.load(self.proto)
        self.assertNotEqual(before.sha256, after.sha256)
        self.assertFalse(np.array_equal(before.run(["gate"], {})[0], after.run(["gate"], {})[0]))
        for node in self.proto.graph.node:
            if node.op_type == "Constant" and numpy_helper.to_array(node.attribute[0].t).tolist() == ILLEGAL:
                node.attribute[0].t.CopyFrom(numpy_helper.from_array(np.float32(0)))
                break
        self.assert_rejected(self.proto, "graph")


if __name__ == "__main__":
    unittest.main()
