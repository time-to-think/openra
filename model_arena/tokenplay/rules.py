"""Validate ra-rules-v1 ONNX files and run them with ONNX Runtime's CPU provider.

A submission is parsed for its rules only. ONNX Runtime receives the trusted template rebuilt
from those rules, after the submitted graph is found identical to it.

The graph returns raw scores. :class:`RulesModel` applies the host's masks to them, as the
ra-tokenplay-v1 network does inside its graph, so it can drive the same controller.
"""

import json
import math
from pathlib import Path

from google.protobuf.message import DecodeError
import numpy as np
from onnx import ModelProto, TensorProto

from model_arena.onnx_ops import fields
from model_arena.weights import ModelFormatError, _read_model

from . import contract
from .loader import TokenplayModel, _text
from .rules_schema import FLOAT_MAX, PARAMETERS, check_weights, decode_rules
from .rules_template import ARCHITECTURE, MAX_MODEL_BYTES, build_model
from .vocab import GRID, SIDE

__all__ = ["ILLEGAL", "MAX_MODEL_BYTES", "RulesModel", "apply_masks", "build_model", "load_model"]

ILLEGAL = -1e9
_ELEMENTS = {"float32": TensorProto.FLOAT, "int32": TensorProto.INT32}


def _tensors(graph):
    """Read the rule tensors, which precede the template's constants."""
    if len(graph.initializer) < len(PARAMETERS):
        raise ModelFormatError("missing rule tensor")
    rows = list(graph.initializer[len(PARAMETERS) - 1].dims)
    tensors = {}
    for (name, dtype, shape), tensor in zip(PARAMETERS, graph.initializer):
        fields(tensor, {"name", "dims", "data_type", "raw_data"})
        expected = [*rows, *shape]
        if (tensor.name != name or tensor.data_type != _ELEMENTS[dtype] or len(rows) != 1 or rows[0] < 0
                or list(tensor.dims) != expected or len(tensor.raw_data) != 4 * math.prod(expected)):
            raise ModelFormatError(f"invalid rule tensor {name!r}")
        tensors[name] = np.frombuffer(tensor.raw_data, np.dtype(dtype).newbyteorder("<")).reshape(expected)
    return tensors


def _check_metadata(model):
    metadata = {_text(entry.key): _text(entry.value) for entry in model.metadata_props}
    if len(metadata) != len(model.metadata_props):
        raise ModelFormatError("duplicate ONNX metadata")
    if metadata.get("openra.architecture") != ARCHITECTURE:
        raise ModelFormatError(f"ONNX metadata architecture must be {ARCHITECTURE!r}")
    if metadata.get("decoder") != contract.DECODER:
        raise ModelFormatError(f"ONNX metadata decoder must be {contract.DECODER!r}")
    values = {}
    for key in (*contract.VOCABULARIES, "economy", "weights"):
        try:
            values[key] = json.loads(metadata[key])
        except (KeyError, ValueError, RecursionError) as exc:
            raise ModelFormatError(f"missing or invalid ONNX metadata {key!r}") from exc
    for key, expected in {**contract.VOCABULARIES, "economy": contract.ECONOMY}.items():
        if values[key] != expected:
            raise ModelFormatError(f"ONNX metadata {key!r} differs from {ARCHITECTURE}")
    return metadata, check_weights(values["weights"])


def _validate(raw):
    """Return the rebuilt model bytes, the metadata and the rules of a submission."""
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
        raise ModelFormatError(f"{ARCHITECTURE} requires ONNX IR version 8 and default opset 17")
    metadata, weights = _check_metadata(model)
    rules = decode_rules(_tensors(model.graph))
    trusted = build_model(rules, weights)
    if model.graph != trusted.graph:
        raise ModelFormatError(f"the ONNX graph differs from the {ARCHITECTURE} template")
    return trusted.SerializeToString(), metadata, rules


def _legal(name, feeds):
    """The entries of an output that the inputs allow, or None if no input limits them."""
    if name == "types":
        return feeds["type_mask"]
    if name == "items":
        return feeds["item_mask"][:, int(feeds["action_type"][0])]
    if name == "selection":
        return feeds["selection_legal"]
    if name == "target":
        return feeds["enemy_valid"]
    if name == "army_target":
        return feeds["valid_targets"][:, None]
    if name in ("coarse", "fine"):
        cells = feeds["cell_mask"].reshape(GRID, SIDE, GRID, SIDE).transpose(0, 2, 1, 3).reshape(GRID * GRID, -1)
        return cells.any(1)[None] if name == "coarse" else cells[int(feeds["cell_bin"][0])][None]
    return None


def apply_masks(name, scores, feeds):
    """Mark illegal entries of one raw output and limit the reserve to its source group.

    ``feeds`` must hold all inputs. The controller masks the army and building choices itself.
    """
    if name == "reserve_keep":
        limits = [FLOAT_MAX, feeds["home_count"][0], feeds["field_count"][0]]
        return np.clip(scores, 0, np.array([limits], np.float32))
    legal = _legal(name, feeds)
    return scores if legal is None else np.where(legal, scores, np.float32(ILLEGAL))


class RulesModel(TokenplayModel):
    architecture = ARCHITECTURE

    def __init__(self, raw, graph, metadata, rules):
        self.rules = rules
        super().__init__(raw, graph, metadata)

    def run(self, names, feeds):
        """Return the named outputs in order. Inputs missing from feeds keep their empty default."""
        names = list(names)
        arrays = super().run(names, feeds)
        complete = {**self._defaults, **feeds}
        return [apply_masks(name, array, complete) for name, array in zip(names, arrays, strict=True)]


def load_model(path: str | Path) -> RulesModel:
    raw = _read_model(path, MAX_MODEL_BYTES)
    if len(raw) > MAX_MODEL_BYTES:
        raise ModelFormatError(f"ONNX model exceeds {MAX_MODEL_BYTES} bytes")
    return RulesModel(raw, *_validate(raw))
