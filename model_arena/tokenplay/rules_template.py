"""The fixed ONNX template of ra-rules-v1: additive threshold rules over the Tokenplay ports.

Every file holds the same graph and differs only in five rule tensors and its metadata. The
graph computes

    state   = concat(float32(input).reshape(-1) for input in contract.INPUTS)       # C order
    fires   = all(low <= state[index] <= high for the rule's four conditions)
    outputs = zeros, then outputs[target] += score for every rule that fires        # concatenated
              in contract.OUTPUTS order, C order

With R rules, the initializers are stored in this order as little-endian ``raw_data``:

    condition_index  int32   [R, 4]  position in ``state``
    condition_low    float32 [R, 4]  inclusive lower bound
    condition_high   float32 [R, 4]  inclusive upper bound
    rule_target      int32   [R]     position in the concatenated outputs
    rule_score       float32 [R]

Unused conditions follow the used ones and hold index 0 with the full finite float32 range. A
rule without conditions always fires. Conditions compare float32 values, so integers above 2**24
lose precision. Sums are added in rule order.

This module needs onnx but not ONNX Runtime, so an exporter can import it without the loader.
"""

import hashlib
import json

import numpy as np
from onnx import TensorProto, helper, numpy_helper

from model_arena.weights import ModelFormatError

from . import contract
from .rules_schema import OUTPUT_SPANS, PARAMETERS, SCORE_SIZE, check_weights, encode_rules


ARCHITECTURE = "ra-rules-v1"
MAX_MODEL_BYTES = 1_000_000
# Digest of the graph without rules. An exporter can compare its own build. See template_digest.
TEMPLATE_SHA256 = "f124eb2bc2c56422c444da1d80e5ec9f1eeebfed8f6565c52e8e53d5fb48621b"
_ELEMENTS = {"float32": TensorProto.FLOAT, "int64": TensorProto.INT64, "bool": TensorProto.BOOL}


def build_graph(parameters):
    """Build the template around validated rule tensors."""
    constants = {
        "flat": [-1], "score_size": [SCORE_SIZE], "split_sizes": [size for _, size in OUTPUT_SPANS.values()],
        **{f"{name}_shape": shape for name, shape in contract.OUTPUTS.items()},
    }
    nodes = []
    for name in contract.INPUTS:
        nodes += [helper.make_node("Cast", [name], [f"{name}_float"], to=TensorProto.FLOAT),
                  helper.make_node("Reshape", [f"{name}_float", "flat"], [f"{name}_flat"])]
    nodes += [
        helper.make_node("Concat", [f"{name}_flat" for name in contract.INPUTS], ["state"], axis=0),
        helper.make_node("Gather", ["state", "condition_index"], ["values"], axis=0),
        helper.make_node("GreaterOrEqual", ["values", "condition_low"], ["above"]),
        helper.make_node("LessOrEqual", ["values", "condition_high"], ["below"]),
        helper.make_node("And", ["above", "below"], ["met"]),
        helper.make_node("Cast", ["met"], ["met_float"], to=TensorProto.FLOAT),
        helper.make_node("ReduceMin", ["met_float"], ["fires"], axes=[1], keepdims=0),
        helper.make_node("Mul", ["fires", "rule_score"], ["contributions"]),
        helper.make_node("ConstantOfShape", ["score_size"], ["zeros"]),
        helper.make_node("ScatterElements", ["zeros", "rule_target", "contributions"], ["scores"],
                         axis=0, reduction="add"),
        helper.make_node("Split", ["scores", "split_sizes"], [f"{name}_scores" for name in contract.OUTPUTS], axis=0),
    ]
    nodes += [helper.make_node("Reshape", [f"{name}_scores", f"{name}_shape"], [name]) for name in contract.OUTPUTS]
    return helper.make_graph(
        nodes, ARCHITECTURE,
        [helper.make_tensor_value_info(name, _ELEMENTS[dtype], shape)
         for name, (dtype, shape) in contract.INPUTS.items()],
        [helper.make_tensor_value_info(name, TensorProto.FLOAT, shape) for name, shape in contract.OUTPUTS.items()],
        [numpy_helper.from_array(parameters[name], name) for name, _, _ in PARAMETERS]
        + [numpy_helper.from_array(np.array(value, np.int64), name) for name, value in constants.items()],
    )


def template_digest():
    graph = build_graph(encode_rules([]))
    return hashlib.sha256(graph.SerializeToString(deterministic=True)).hexdigest()


def build_model(rules, weights=None):
    """Validate ``rules`` (see :mod:`.rules_schema`) and return their ONNX ModelProto.

    ``weights`` lists the 13 Tokenplay coefficients. Only ``formation`` and ``air`` may be set,
    because the host reads them. Rules replace the others. The default disables both.
    """
    weights = check_weights([0.0] * len(contract.WEIGHT_NAMES) if weights is None else weights)
    model = helper.make_model(build_graph(encode_rules(rules)), ir_version=contract.IR_VERSION,
                              opset_imports=[helper.make_opsetid("", contract.OPSET_VERSION)])
    helper.set_model_props(model, {
        "openra.architecture": ARCHITECTURE, "decoder": contract.DECODER, "economy": json.dumps(contract.ECONOMY),
        **{key: json.dumps(value) for key, value in contract.VOCABULARIES.items()}, "weights": json.dumps(weights),
    })
    if model.ByteSize() > MAX_MODEL_BYTES:
        raise ModelFormatError(f"the rules exceed {MAX_MODEL_BYTES} bytes")
    return model
