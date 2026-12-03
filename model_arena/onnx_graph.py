"""Validate submitted ONNX protobufs before handing them to ONNX Runtime."""

import math

import numpy as np
from google.protobuf.message import DecodeError
from onnx import ModelProto, TensorProto

from .onnx_ops import fields, gemm_attributes, operation
from .weights import (
    _ARCHITECTURES, ENDGAME_ARCHITECTURE, EXIT_ORE_SCOUT_ARCHITECTURE,
    FLOOR_ARCHITECTURE, MECHANIZED_ARCHITECTURE,
    MIXED_ARCHITECTURE, POSTCONTACT_ARCHITECTURE, REINFORCEMENT_ARCHITECTURE,
    VEHICLE_FLOOR_ARCHITECTURE, ModelFormatError,
)


MAX_MODEL_BYTES = 4 * 1024 * 1024
MAX_NODES = 128
MAX_WIDTH = 512
MAX_WORK = 2_000_000
_FLOOR_HEADS = {**_ARCHITECTURES[POSTCONTACT_ARCHITECTURE], "floor": (4, 3)}
_ONNX_ARCHITECTURES = {
    **_ARCHITECTURES,
    REINFORCEMENT_ARCHITECTURE: _ARCHITECTURES[POSTCONTACT_ARCHITECTURE],
    FLOOR_ARCHITECTURE: _FLOOR_HEADS,
    ENDGAME_ARCHITECTURE: _FLOOR_HEADS,
    MIXED_ARCHITECTURE: _FLOOR_HEADS,
    MECHANIZED_ARCHITECTURE: _FLOOR_HEADS,
    VEHICLE_FLOOR_ARCHITECTURE: _FLOOR_HEADS,
    EXIT_ORE_SCOUT_ARCHITECTURE: _FLOOR_HEADS,
}


def dimension_sizes(dims):
    shape = tuple(dims)
    if len(shape) > 2 or any(not 1 <= dim <= MAX_WIDTH for dim in shape):
        raise ModelFormatError("ONNX tensor dimensions exceed the supported bounds")
    return shape


def declared_shape(info):
    fields(info, {"name", "type", "doc_string"})
    fields(info.type, {"tensor_type", "denotation"})
    tensor = info.type.tensor_type
    fields(tensor, {"elem_type", "shape"})
    if tensor.elem_type != TensorProto.FLOAT or not tensor.HasField("shape"):
        raise ModelFormatError("ONNX tensors must have static float32 shapes")
    for dim in tensor.shape.dim:
        if not dim.HasField("dim_value"):
            raise ModelFormatError("ONNX tensors must have static float32 shapes")
        fields(dim, {"dim_value", "denotation"})
    return dimension_sizes(dim.dim_value for dim in tensor.shape.dim)


def initializer_shape(tensor):
    fields(tensor, {"name", "dims", "data_type", "float_data", "raw_data", "doc_string", "data_location"})
    if tensor.data_type != TensorProto.FLOAT or tensor.data_location != TensorProto.DEFAULT:
        raise ModelFormatError("ONNX initializers must contain inline float32 data")
    shape = dimension_sizes(tensor.dims)
    size = math.prod(shape)
    if tensor.HasField("raw_data"):
        if len(tensor.raw_data) != 4 * size or tensor.float_data:
            raise ModelFormatError("invalid ONNX initializer size or encoding")
        values = np.frombuffer(tensor.raw_data, dtype="<f4")
    else:
        if len(tensor.float_data) != size:
            raise ModelFormatError("invalid ONNX initializer size")
        values = np.asarray(tensor.float_data, dtype=np.float32)
    if not np.isfinite(values).all():
        raise ModelFormatError("non-finite ONNX initializer")
    return shape


def validated_proto(raw):
    model = ModelProto()
    try:
        model.ParseFromString(raw)
    except DecodeError as exc:
        raise ModelFormatError("invalid ONNX protobuf") from exc
    normalized = model.SerializeToString()
    model.DiscardUnknownFields()
    if normalized != model.SerializeToString():
        raise ModelFormatError("unknown ONNX protobuf fields")
    fields(model, {"ir_version", "opset_import", "producer_name", "producer_version",
                   "domain", "model_version", "doc_string", "graph", "metadata_props"})
    if model.ir_version != 8 or len(model.opset_import) != 1:
        raise ModelFormatError("ONNX requires IR version 8 and default opset 17")
    opset = model.opset_import[0]
    if opset.domain or opset.version != 17 or not model.HasField("graph"):
        raise ModelFormatError("ONNX requires a graph with default opset 17")

    metadata = {entry.key: entry.value for entry in model.metadata_props}
    architecture = metadata.get("openra.architecture")
    if (len(metadata) != len(model.metadata_props)
            or metadata.get("openra.format_version") != "1" or architecture not in _ONNX_ARCHITECTURES):
        raise ModelFormatError("unsupported ONNX model architecture or format version")
    return model, architecture


def checked_ports(graph, heads):
    inputs = {f"{head}_obs": (1, sizes[0]) for head, sizes in heads.items()}
    output_widths = {f"{head}_logits": sizes[-1] for head, sizes in heads.items()}
    output_widths["macro_embedding"] = 64
    optional = {f"{head}_value" for head in heads if head != "floor"}
    actual = {port.name for port in graph.output}
    if (len(actual) != len(graph.output) or not output_widths.keys() <= actual
            or actual - output_widths.keys() - optional):
        raise ModelFormatError("unexpected ONNX output ports")
    if len(graph.input) != len(inputs) or {port.name for port in graph.input} != inputs.keys():
        raise ModelFormatError("unexpected ONNX input ports")
    return inputs, {name: (1, output_widths.get(name, 1)) for name in sorted(actual)}


def validate_floor(graph):
    floor_nodes = [node for node in graph.node if "floor_obs" in node.input]
    if len(floor_nodes) != 1:
        raise ModelFormatError("ONNX floor head must use one affine operator")
    node = floor_nodes[0]
    if (node.op_type != "Gemm" or list(node.output) != ["floor_logits"]
            or len(node.input) != 3 or node.input[0] != "floor_obs"
            or gemm_attributes(node.attribute) != {"transB": 1}
            or any("floor_logits" in other.input for other in graph.node)):
        raise ModelFormatError("ONNX floor head must use one affine operator")

    initializers = {tensor.name: tensor for tensor in graph.initializer}
    weight, bias = (initializers.get(name) for name in node.input[1:])
    if (weight is None or tuple(weight.dims) != (3, 4)
            or bias is None or tuple(bias.dims) != (3,)):
        raise ModelFormatError("ONNX floor head requires embedded [3, 4] weights and [3] bias")
    if any(name in other.input for name in (weight.name, bias.name)
           for other in graph.node if list(other.output) != ["floor_logits"]):
        raise ModelFormatError("ONNX floor parameters must be exclusive to the floor head")


def validate(raw):
    model, architecture = validated_proto(raw)
    graph = model.graph
    fields(graph, {"name", "doc_string", "input", "output", "initializer", "node", "value_info"})
    if (len(graph.node) > MAX_NODES or len(graph.initializer) > MAX_NODES * 3
            or len(graph.value_info) > MAX_NODES * 4):
        raise ModelFormatError("ONNX graph exceeds the supported complexity")
    heads = _ONNX_ARCHITECTURES[architecture]
    inputs, outputs = checked_ports(graph, heads)
    tensors = {}

    def add_tensor(name, shape, sources):
        if not name or "\0" in name or name in tensors:
            raise ModelFormatError("empty, invalid or duplicate ONNX tensor name")
        tensors[name] = (shape, sources)

    for port in graph.input:
        if declared_shape(port) != inputs[port.name]:
            raise ModelFormatError(f"incorrect ONNX input shape for {port.name!r}")
        add_tensor(port.name, inputs[port.name], {port.name})
    for tensor in graph.initializer:
        add_tensor(tensor.name, initializer_shape(tensor), set())

    work = 0
    for node in graph.node:
        if (len(node.output) != 1 or not 1 <= len(node.input) <= 3
                or any(name not in tensors for name in node.input)):
            raise ModelFormatError("ONNX operators need known input tensors and one output tensor")
        shapes, sources = zip(*(tensors[name] for name in node.input))
        shape, cost = operation(node, shapes)
        work += cost
        if work > MAX_WORK:
            raise ModelFormatError("ONNX graph exceeds the supported computation budget")
        add_tensor(node.output[0], shape, set().union(*sources))

    annotated = set()
    for info in graph.value_info:
        shape = declared_shape(info)
        if info.name in annotated or info.name not in tensors or shape != tensors[info.name][0]:
            raise ModelFormatError("invalid ONNX intermediate tensor annotation")
        annotated.add(info.name)

    for port in graph.output:
        if port.name not in tensors:
            raise ModelFormatError("ONNX output tensor is undefined")
        shape, sources = tensors[port.name]
        if shape != outputs[port.name] or shape != declared_shape(port):
            raise ModelFormatError(f"incorrect ONNX output shape for {port.name!r}")
        if sources != {f"{port.name.rsplit('_', 1)[0]}_obs"}:
            raise ModelFormatError(f"ONNX output {port.name!r} must depend on its own observation")
    if heads is _FLOOR_HEADS:
        validate_floor(graph)
    return model.SerializeToString(), architecture, inputs, outputs
