"""Validate ra-tokenplay-v1 ONNX files and run them with ONNX Runtime's CPU provider."""

import hashlib
import json
import math
from pathlib import Path

import numpy as np
import onnxruntime as ort
from google.protobuf.message import DecodeError
from onnx import AttributeProto, ModelProto, TensorProto

from model_arena.onnx_ops import fields
from model_arena.weights import ModelFormatError, _read_model

from . import contract


MAX_MODEL_BYTES = 8 * 1024 * 1024
_ELEMENTS = {TensorProto.FLOAT: "float32", TensorProto.INT64: "int64", TensorProto.BOOL: "bool"}


def _text(value):
    # Protobuf returns bytes for strings that are not valid UTF-8.
    if not isinstance(value, str):
        raise ModelFormatError("ONNX text must be UTF-8")
    return value


def _tensor(tensor):
    """Return the type, shape and little-endian bytes of an embedded tensor."""
    fields(tensor, {"name", "dims", "data_type", "raw_data", "doc_string"})
    dtype, shape = _ELEMENTS.get(tensor.data_type), list(tensor.dims)
    if dtype is None or any(size < 0 for size in shape):
        raise ModelFormatError("ONNX tensors must be float32, int64 or bool with static shapes")
    if len(tensor.raw_data) != math.prod(shape) * np.dtype(dtype).itemsize:
        raise ModelFormatError("invalid ONNX tensor size or encoding")
    return dtype, shape, tensor.raw_data


def _literal(tensor):
    dtype, shape, data = _tensor(tensor)
    return [dtype, shape, hashlib.sha256(data).hexdigest()]


def _attribute(attr):
    kind = attr.type
    if kind == AttributeProto.TENSOR:
        field, value = "t", _literal(attr.t)
    elif kind == AttributeProto.FLOAT:
        field, value = "f", attr.f.hex()
    elif kind == AttributeProto.INT:
        field, value = "i", attr.i
    elif kind == AttributeProto.INTS:
        field, value = "ints", list(attr.ints)
    elif kind == AttributeProto.STRING:
        field, value = "s", attr.s.decode("utf-8")
    else:
        raise ModelFormatError("unsupported ONNX attribute type")
    fields(attr, {"name", "type", "doc_string", field})
    return [_text(attr.name), int(kind), value]


def graph_digest(graph):
    """Hash the graph without weight values or the tensor names an exporter generates."""
    shapes = {tensor.name: list(tensor.dims) for tensor in graph.initializer}
    references = {"": None}
    constants, used = set(), set()
    weights, operators = [], []

    def define(name, reference):
        if name in references or name in shapes:
            raise ModelFormatError("empty or duplicate ONNX tensor name")
        references[name] = reference

    def use(name):
        if name not in references:
            if name not in shapes:
                raise ModelFormatError("undefined ONNX tensor")
            references[name] = ["weight", len(weights)]
            weights.append(shapes.pop(name))
        used.add(name)
        return references[name]

    for port in graph.input:
        define(port.name, ["input", port.name])
    for node in graph.node:
        fields(node, {"name", "op_type", "domain", "input", "output", "attribute", "doc_string"})
        if node.domain:
            raise ModelFormatError("ONNX operators must use the default domain")
        attributes = sorted((_attribute(attr) for attr in node.attribute), key=lambda item: item[0])
        if node.op_type == "Constant":
            if (node.input or len(node.output) != 1 or len(attributes) != 1
                    or attributes[0][:2] != ["value", AttributeProto.TENSOR]):
                raise ModelFormatError("unsupported ONNX graph constant")
            define(node.output[0], ["constant", *attributes[0][2]])
            constants.add(node.output[0])
            continue
        operators.append([_text(node.op_type), [use(_text(name)) for name in node.input], len(node.output), attributes])
        for index, name in enumerate(node.output):
            define(_text(name), ["node", len(operators) - 1, index])
    outputs = [[port.name, use(port.name)] for port in graph.output]
    if shapes or constants - used:
        raise ModelFormatError("duplicate or unused ONNX tensor in the graph")
    structure = json.dumps([operators, weights, outputs], separators=(",", ":"))
    return hashlib.sha256(structure.encode()).hexdigest()


def _check_ports(graph):
    for ports, expected in (
        (graph.input, contract.INPUTS),
        (graph.output, {name: ("float32", shape) for name, shape in contract.OUTPUTS.items()}),
    ):
        actual = {}
        for port in ports:
            tensor = port.type.tensor_type
            dims = tuple(dim.dim_value if dim.HasField("dim_value") else None for dim in tensor.shape.dim)
            actual[port.name] = (_ELEMENTS.get(tensor.elem_type), dims)
        if len(ports) != len(expected) or actual != expected:
            raise ModelFormatError("the ONNX ports differ from ra-tokenplay-v1")


def _check_weights(graph):
    weights = {}
    for tensor in graph.initializer:
        dtype, shape, data = _tensor(tensor)
        if dtype != "float32":
            raise ModelFormatError("ONNX weights must be float32")
        weights[tensor.name] = np.frombuffer(data, "<f4").reshape(shape)
        if not np.isfinite(weights[tensor.name]).all():
            raise ModelFormatError("non-finite ONNX weight")
    for node in graph.node:
        if node.op_type == "Div" and node.input[1] in weights and not (weights[node.input[1]] > 0).all():
            raise ModelFormatError("ONNX normalization scales must be positive")
    # The fixed graph has exactly one tensor of this shape, the action coefficients.
    return next(value for value in weights.values() if value.shape == (len(contract.WEIGHT_NAMES),))


def _check_metadata(metadata, coefficients):
    def parsed(key):
        try:
            return json.loads(metadata[key])
        except (KeyError, ValueError, RecursionError) as exc:
            raise ModelFormatError(f"missing or invalid ONNX metadata {key!r}") from exc

    if metadata.get("openra.architecture", contract.ARCHITECTURE) != contract.ARCHITECTURE:
        raise ModelFormatError("unsupported ONNX model architecture")
    if metadata.get("decoder") != contract.DECODER:
        raise ModelFormatError(f"ONNX metadata decoder must be {contract.DECODER!r}")
    for key, expected in {**contract.VOCABULARIES, "economy": contract.ECONOMY}.items():
        if parsed(key) != expected:
            raise ModelFormatError(f"ONNX metadata {key!r} differs from ra-tokenplay-v1")
    try:
        values = parsed("weights")
        if not isinstance(values, list) or any(type(value) not in (int, float) for value in values):
            raise ValueError("expected numeric coefficients")
        declared = np.array(values, np.float32)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ModelFormatError("invalid ONNX metadata 'weights'") from exc
    if not np.array_equal(declared, coefficients):
        raise ModelFormatError("ONNX metadata 'weights' differs from the embedded coefficients")
    for name in contract.UNSUPPORTED_WEIGHTS:
        if coefficients[contract.WEIGHT_NAMES.index(name)] != 0:
            raise ModelFormatError(f"ra-tokenplay-v1 does not implement the {name!r} coefficient")


def _validate(raw):
    model = ModelProto()
    try:
        model.ParseFromString(raw)
    except DecodeError as exc:
        raise ModelFormatError("invalid ONNX protobuf") from exc
    size = model.ByteSize()
    model.DiscardUnknownFields()
    if model.ByteSize() != size:
        raise ModelFormatError("unknown ONNX protobuf fields")
    fields(model, {"ir_version", "opset_import", "producer_name", "producer_version",
                   "domain", "model_version", "doc_string", "graph", "metadata_props"})
    opsets = [(opset.domain, opset.version) for opset in model.opset_import]
    if model.ir_version != contract.IR_VERSION or opsets != [("", contract.OPSET_VERSION)]:
        raise ModelFormatError("Tokenplay requires ONNX IR version 8 and default opset 17")
    graph = model.graph
    fields(graph, {"name", "doc_string", "input", "output", "initializer", "node"})
    _check_ports(graph)
    if graph_digest(graph) != contract.GRAPH_SHA256:
        raise ModelFormatError("the ONNX graph differs from ra-tokenplay-v1")
    coefficients = _check_weights(graph)
    metadata = {_text(entry.key): _text(entry.value) for entry in model.metadata_props}
    if len(metadata) != len(model.metadata_props):
        raise ModelFormatError("duplicate ONNX metadata")
    _check_metadata(metadata, coefficients)
    return model.SerializeToString(), metadata


def default_feeds():
    """Describe an empty state: nothing is visible or legal, and no choice has been made."""
    feeds = {name: np.zeros(shape, dtype) for name, (dtype, shape) in contract.INPUTS.items()}
    feeds["item_id"][:] = -1
    return feeds


def _check_feed(name, value):
    if name not in contract.INPUTS:
        raise ValueError(f"unknown model input {name!r}")
    dtype, shape = contract.INPUTS[name]
    if not isinstance(value, np.ndarray) or value.dtype != dtype:
        raise ValueError(f"model input {name!r} must be a {dtype} array")
    if value.shape != shape:
        raise ValueError(f"model input {name!r} must have shape {shape}")
    if dtype == "float32" and not np.isfinite(value).all():
        raise ValueError(f"model input {name!r} must be finite")
    if name in contract.COUNTS and (value < 0).any():
        raise ValueError(f"model input {name!r} must not be negative")
    if name in contract.INDEX_RANGES:
        low, high = contract.INDEX_RANGES[name]
        if (value < low).any() or (value > high).any():
            raise ValueError(f"model input {name!r} must be between {low} and {high}")


class TokenplayModel:
    architecture = contract.ARCHITECTURE

    def __init__(self, raw, graph, metadata):
        self.sha256 = hashlib.sha256(raw).hexdigest()
        self.metadata = metadata
        self._defaults = default_feeds()
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
        try:
            self._session = ort.InferenceSession(graph, options, providers=["CPUExecutionProvider"])
        except Exception as exc:
            raise ModelFormatError(f"ONNX Runtime could not load the validated model: {exc}") from exc
        self.run(list(contract.OUTPUTS), {})

    def run(self, names, feeds):
        """Return the named outputs in order. Inputs missing from feeds keep their empty default."""
        names = list(names)
        if not names or len(set(names)) != len(names) or not contract.OUTPUTS.keys() >= set(names):
            raise ValueError("request distinct, known model output names")
        for name, value in feeds.items():
            _check_feed(name, value)
        try:
            arrays = self._session.run(names, {**self._defaults, **feeds})
        except Exception as exc:
            raise ModelFormatError(f"ONNX Runtime inference failed: {exc}") from exc
        for name, array in zip(names, arrays, strict=True):
            if (array.shape != contract.OUTPUTS[name] or array.dtype != np.float32
                    or not np.isfinite(array).all()):
                raise ModelFormatError(f"invalid or non-finite ONNX output {name!r}")
        return arrays


def load_model(path: str | Path) -> TokenplayModel:
    raw = _read_model(path, MAX_MODEL_BYTES)
    if len(raw) > MAX_MODEL_BYTES:
        raise ModelFormatError(f"ONNX model exceeds {MAX_MODEL_BYTES} bytes")
    try:
        return TokenplayModel(raw, *_validate(raw))
    except UnicodeDecodeError as exc:
        raise ModelFormatError("ONNX text must be UTF-8") from exc
