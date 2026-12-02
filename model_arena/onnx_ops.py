"""Validate the shapes and work of the supported dense ONNX operators."""

import math
from itertools import zip_longest

from onnx import AttributeProto

from .weights import ModelFormatError


def fields(message, allowed):
    for field, _ in message.ListFields():
        if field.name not in allowed:
            raise ModelFormatError(f"unsupported ONNX field {field.full_name}")


def broadcast(a, b):
    shape = []
    for left, right in zip_longest(reversed(a), reversed(b), fillvalue=1):
        if left != right and min(left, right) != 1:
            raise ModelFormatError("incompatible ONNX broadcast shapes")
        shape.append(max(left, right))
    return tuple(reversed(shape))


def matrix_product(a, b):
    if len(a) != 2 or len(b) != 2 or a[1] != b[0]:
        raise ModelFormatError("ONNX matrix operands must have compatible rank-2 shapes")
    return (a[0], b[1]), a[0] * a[1] * b[1]


def gemm_attributes(attributes):
    values = {}
    for attr in attributes:
        key = attr.name
        if key in values:
            raise ModelFormatError("duplicate ONNX Gemm attribute")
        if key in ("alpha", "beta") and attr.type == AttributeProto.FLOAT and attr.HasField("f"):
            fields(attr, {"name", "type", "f", "doc_string"})
            value = attr.f
            if not math.isfinite(value):
                raise ModelFormatError("non-finite ONNX Gemm scale")
        elif key in ("transA", "transB") and attr.type == AttributeProto.INT and attr.HasField("i"):
            fields(attr, {"name", "type", "i", "doc_string"})
            value = attr.i
            if value not in (0, 1):
                raise ModelFormatError("invalid ONNX Gemm transpose")
        else:
            raise ModelFormatError("unsupported ONNX Gemm attribute")
        values[key] = value
    return values


def operation(node, shapes):
    fields(node, {"name", "op_type", "domain", "input", "output", "attribute", "doc_string"})
    if node.domain:
        raise ModelFormatError("ONNX operators must use the default domain")
    op = node.op_type
    count = len(shapes)
    if op == "Gemm" and count in (2, 3):
        attrs = gemm_attributes(node.attribute)
        a, b = shapes[:2]
        a = a[::-1] if attrs.get("transA", 0) else a
        b = b[::-1] if attrs.get("transB", 0) else b
        shape, cost = matrix_product(a, b)
        if count == 3 and broadcast(shape, shapes[2]) != shape:
            raise ModelFormatError("invalid ONNX Gemm bias shape")
        return shape, cost + 3 * math.prod(shape)
    if node.attribute:
        raise ModelFormatError("unexpected ONNX operator attributes")
    if op == "MatMul" and count == 2:
        return matrix_product(*shapes)
    if op == "Add" and count == 2:
        shape = broadcast(*shapes)
        return shape, math.prod(shape)
    if op in ("Tanh", "Relu", "Identity") and count == 1:
        return shapes[0], math.prod(shapes[0])
    raise ModelFormatError(f"unsupported ONNX operator or operand count: {op[:100]!r}")
