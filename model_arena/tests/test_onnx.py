"""Exercise topology-independent CPU inference and model validation."""

import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from model_arena.weights import (
    ENDGAME_ARCHITECTURE, EXIT_ORE_SCOUT_ARCHITECTURE, FLOOR_ARCHITECTURE, MECHANIZED_ARCHITECTURE, MIXED_ARCHITECTURE,
    POSTCONTACT_ARCHITECTURE, REINFORCEMENT_ARCHITECTURE, VEHICLE_FLOOR_ARCHITECTURE,
    ModelFormatError, load_model,
)


HAS_ONNX = all(importlib.util.find_spec(name) for name in ("onnx", "onnxruntime"))
if HAS_ONNX:
    import numpy as np
    from onnx import AttributeProto, TensorProto, helper, numpy_helper

    from model_arena.onnx_graph import MAX_MODEL_BYTES, MAX_NODES
    from model_arena.weights import _ARCHITECTURES


def fixture(hidden_widths=(), architecture="ra-g8-v1"):
    heads = _ARCHITECTURES[architecture]
    inputs, outputs, initializers, nodes = [], [], [], []

    def port(name, width):
        return helper.make_tensor_value_info(name, TensorProto.FLOAT, [1, width])

    def linear(source, width, target, size):
        name = f"{target}_weights"
        weights = np.zeros((width, size), dtype=np.float32)
        weights[0, :] = 1
        initializers.append(numpy_helper.from_array(weights, name))
        nodes.append(helper.make_node("MatMul", [source, name], [target]))

    for head, dimensions in heads.items():
        width, size = dimensions[0], dimensions[-1]
        source = f"{head}_obs"
        inputs.append(port(source, width))
        for layer, hidden in enumerate(hidden_widths):
            target = f"{head}_hidden_{layer}"
            linear(source, width, target, hidden)
            source, width = f"{target}_relu", hidden
            nodes.append(helper.make_node("Relu", [target], [source]))
        if head == "macro":
            linear(source, width, "macro_embedding", 64)
            outputs.append(port("macro_embedding", 64))
            source, width = "macro_embedding", 64
        logits = f"{head}_logits"
        linear(source, width, logits, size)
        outputs.append(port(logits, size))

    model = helper.make_model(
        helper.make_graph(nodes, "arena", inputs, outputs, initializers),
        ir_version=8, opset_imports=[helper.make_opsetid("", 17)],
    )
    helper.set_model_props(model, {"openra.architecture": architecture, "openra.format_version": "1"})
    return model


def floor_fixture():
    model = fixture(architecture=POSTCONTACT_ARCHITECTURE)
    helper.set_model_props(model, {
        "openra.architecture": FLOOR_ARCHITECTURE, "openra.format_version": "1",
    })
    model.graph.input.append(helper.make_tensor_value_info("floor_obs", TensorProto.FLOAT, [1, 4]))
    model.graph.output.append(helper.make_tensor_value_info("floor_logits", TensorProto.FLOAT, [1, 3]))
    model.graph.initializer.extend([
        numpy_helper.from_array(np.eye(3, 4, dtype=np.float32), "floor_weights"),
        numpy_helper.from_array(np.array([0., 1., 2.], dtype=np.float32), "floor_bias"),
    ])
    model.graph.node.append(helper.make_node(
        "Gemm", ["floor_obs", "floor_weights", "floor_bias"], ["floor_logits"], transB=1,
    ))
    return model


@unittest.skipUnless(HAS_ONNX, "optional ONNX dependencies are unavailable")
class OnnxTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "model.ONNX"

    def load(self, proto):
        self.path.write_bytes(proto.SerializeToString())
        return load_model(self.path)

    def assert_rejected(self, proto, pattern):
        with patch("model_arena.onnx_model.ort.InferenceSession") as session:
            with self.assertRaisesRegex(ModelFormatError, pattern):
                self.load(proto)
            session.assert_not_called()

    def test_different_topologies_with_same_ports(self):
        for hidden in ((), (5, 19, 2)):
            with self.subTest(hidden=hidden):
                model = self.load(fixture(hidden, "ra-g8-postcontact-v1"))
                self.assertEqual(len(model.macro_features([2.] * 31)), 64)
                self.assertEqual(model.logits("macro", [2.] * 31), (2.,) * 10)
                self.assertEqual(model.logits("postcontact", [3.] * 12), (3.,) * 3)
                self.assertEqual(model.logits("factory", [-1.] * 69), ((0. if hidden else -1.),) * 2)
                with self.assertRaisesRegex(ValueError, "does not provide"):
                    model.value("macro", [0.] * 31)
                with self.assertRaisesRegex(ValueError, "must be finite"):
                    model.logits("macro", [float("nan")] * 31)

    def test_optional_value_with_gemm_and_bias(self):
        model = fixture()
        width = 31
        model.graph.initializer.append(numpy_helper.from_array(
            np.ones((1, width), dtype=np.float32), "value_weights",
        ))
        model.graph.initializer.append(numpy_helper.from_array(np.array([3.], dtype=np.float32), "value_bias"))
        model.graph.node.append(helper.make_node(
            "Gemm", ["macro_obs", "value_weights", "value_bias"], ["macro_value"], transB=1, alpha=0.5,
        ))
        model.graph.output.append(helper.make_tensor_value_info("macro_value", TensorProto.FLOAT, [1, 1]))
        loaded = self.load(model)
        self.assertEqual(loaded.value("macro", [2.] * width), 34.)

    def test_reinforcement_profile_uses_stock_postcontact_ports(self):
        proto = fixture((5, 19, 2), "ra-g8-postcontact-v1")
        stock = self.load(proto)
        helper.set_model_props(proto, {
            "openra.architecture": REINFORCEMENT_ARCHITECTURE, "openra.format_version": "1",
        })
        loaded = self.load(proto)
        self.assertEqual(loaded.architecture, REINFORCEMENT_ARCHITECTURE)
        self.assertEqual(loaded.logits("postcontact", [3.] * 12), stock.logits("postcontact", [3.] * 12))

        proto = fixture()
        helper.set_model_props(proto, {
            "openra.architecture": REINFORCEMENT_ARCHITECTURE, "openra.format_version": "1",
        })
        self.assert_rejected(proto, "output ports")

    def test_floor_profile_requires_an_independent_affine_head(self):
        proto = floor_fixture()
        loaded = self.load(proto)
        self.assertEqual(loaded.architecture, FLOOR_ARCHITECTURE)
        self.assertEqual(loaded.logits("floor", [4., 1., 1., 0.]), (4., 2., 3.))
        self.assertEqual(loaded.logits("postcontact", [3.] * 12), (3.,) * 3)
        proto.graph.node.append(helper.make_node("Identity", ["floor_logits"], ["unused"]))
        self.assert_rejected(proto, "one affine operator")
        del proto.graph.node[-1]
        proto.graph.node[-1].attribute.append(helper.make_attribute("alpha", 0.0))
        self.assert_rejected(proto, "one affine operator")
        del proto.graph.output[-1]
        self.assert_rejected(proto, "output ports")

    def test_endgame_profile_uses_the_same_floor_graph_contract(self):
        from model_arena.policy import make_controller
        from model_arena.policy.endgame import EndgameSearch

        proto = floor_fixture()
        stock = self.load(proto)
        helper.set_model_props(proto, {
            "openra.architecture": ENDGAME_ARCHITECTURE, "openra.format_version": "1",
        })
        loaded = self.load(proto)
        self.assertIsInstance(make_controller(loaded, "Multi0", 0), EndgameSearch)
        self.assertEqual(loaded.logits("floor", [4., 1., 1., 0.]), stock.logits("floor", [4., 1., 1., 0.]))
        proto.graph.node[-1].attribute.append(helper.make_attribute("alpha", 0.0))
        self.assert_rejected(proto, "one affine operator")

    def test_infantry_profiles_use_the_same_floor_graph_contract(self):
        from model_arena.policy import make_controller

        stock = self.load(floor_fixture())
        self.assertFalse(make_controller(stock, "Multi1", 0).mixed_infantry)
        for architecture, requires_support in (
            (MIXED_ARCHITECTURE, False), (MECHANIZED_ARCHITECTURE, True),
            (VEHICLE_FLOOR_ARCHITECTURE, False),
        ):
            with self.subTest(architecture=architecture):
                proto = floor_fixture()
                helper.set_model_props(proto, {
                    "openra.architecture": architecture, "openra.format_version": "1",
                })
                loaded = self.load(proto)
                controller = make_controller(loaded, "Multi1", 0)
                self.assertTrue(controller.mixed_infantry)
                self.assertEqual(controller.require_vehicle_support, requires_support)
                self.assertEqual(controller.vehicle_floor is not None, architecture == VEHICLE_FLOOR_ARCHITECTURE)
                features = [4., 1., 1., 0.]
                self.assertEqual(loaded.logits("floor", features), stock.logits("floor", features))
                proto.graph.node[-1].attribute.append(helper.make_attribute("alpha", 0.0))
                self.assert_rejected(proto, "one affine operator")

    def test_exit_ore_scout_uses_the_same_affine_floor_contract(self):
        from model_arena.policy import make_controller
        from model_arena.policy.exit_ore_scout import ExitOreScout

        proto = floor_fixture()
        helper.set_model_props(proto, {
            "openra.architecture": EXIT_ORE_SCOUT_ARCHITECTURE, "openra.format_version": "1",
        })
        loaded = self.load(proto)
        controller = make_controller(loaded, "Multi2", 0)
        self.assertIsInstance(controller, ExitOreScout)
        self.assertIsNotNone(controller.inner.vehicle_floor)
        proto.graph.node[-1].attribute.append(helper.make_attribute("alpha", 0.0))
        self.assert_rejected(proto, "one affine operator")

    def test_rejects_unbounded_file_and_graph(self):
        with self.path.open("wb") as file:
            file.truncate(MAX_MODEL_BYTES + 1)
        with self.assertRaisesRegex(ModelFormatError, "exceeds"):
            load_model(self.path)
        model = fixture()
        for index in range(MAX_NODES):
            model.graph.node.append(helper.make_node("Identity", ["macro_obs"], [str(index)]))
        self.assert_rejected(model, "complexity")

    def test_rejects_excessive_tensor_width_and_unreferenced_work(self):
        model = fixture()
        model.graph.initializer[0].dims[1] = 513
        self.assert_rejected(model, "dimensions")
        model = fixture()
        matrix = np.zeros((512, 512), dtype=np.float32)
        model.graph.initializer.append(numpy_helper.from_array(matrix, "large"))
        model.graph.node.append(helper.make_node("MatMul", ["large", "large"], ["unused"]))
        self.assert_rejected(model, "computation budget")

    def test_rejects_external_tensors_and_hidden_tensor_fields(self):
        model = fixture()
        tensor = model.graph.initializer.add(name="unused", data_type=TensorProto.FLOAT)
        tensor.external_data.add(key="location", value="separate.bin")
        self.assert_rejected(model, "external_data")

        model = fixture()
        attr = model.graph.node[0].attribute.add(name="unused", type=AttributeProto.TENSOR)
        attr.t.external_data.add(key="location", value="separate.bin")
        self.assert_rejected(model, "unexpected ONNX operator attributes")

    def test_rejects_custom_operators_and_local_functions(self):
        model = fixture()
        model.graph.node[0].domain = "custom"
        self.assert_rejected(model, "default domain")
        model = fixture()
        model.functions.add(name="unused", domain="custom")
        self.assert_rejected(model, "functions")

    def test_rejects_invalid_ports_and_head_dependencies(self):
        model = fixture()
        model.graph.input[0].type.tensor_type.shape.dim[0].dim_param = "batch"
        self.assert_rejected(model, "static float32")
        model = fixture()
        node = next(node for node in model.graph.node if node.output[0] == "macro_logits")
        node.input[0] = "macro_with_other_head"
        index = next(i for i, n in enumerate(model.graph.node) if n == node)
        model.graph.node.insert(index, helper.make_node(
            "Add", ["macro_embedding", "post_tactics"], ["macro_with_other_head"],
        ))
        model.graph.initializer.append(numpy_helper.from_array(
            np.zeros((72, 64), dtype=np.float32), "tactical_weights",
        ))
        model.graph.node.insert(index, helper.make_node(
            "MatMul", ["tactics_obs", "tactical_weights"], ["post_tactics"],
        ))
        self.assert_rejected(model, "depend on its own observation")

    def test_rejects_non_finite_tensor_and_scores(self):
        model = fixture()
        weights = numpy_helper.to_array(model.graph.initializer[0]).copy()
        weights[0, 0] = np.inf
        model.graph.initializer[0].CopyFrom(numpy_helper.from_array(weights, "macro_embedding_weights"))
        self.assert_rejected(model, "non-finite ONNX initializer")

        weights[0, 0] = np.finfo(np.float32).max
        model.graph.initializer[0].CopyFrom(numpy_helper.from_array(weights, "macro_embedding_weights"))
        loaded = self.load(model)
        with self.assertRaisesRegex(ModelFormatError, "non-finite ONNX output"):
            loaded.logits("macro", [2.] * 31)
