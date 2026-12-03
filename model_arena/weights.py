"""Read fixed-architecture OpenRA policies and run CPU inference."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import math
import os
import stat
import struct
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Mapping

if TYPE_CHECKING:
    from .onnx_model import OnnxModel


MAX_MODEL_BYTES = 256 * 1024
MODEL_FORMAT = "openra-ra-policy"
G8_ARCHITECTURE = "ra-g8-v1"
POSTCONTACT_ARCHITECTURE = "ra-g8-postcontact-v1"
REINFORCEMENT_ARCHITECTURE = "ra-g8-postcontact-reinforce8-v1"
FLOOR_ARCHITECTURE = "ra-g8-postcontact-floor-ppo-v1"
MECHANIZED_ARCHITECTURE = "ra-g8-postcontact-floor-ppo-mechanized-v1"
EXIT_ORE_SCOUT_ARCHITECTURE = "ra-g8-postcontact-floor-ppo-exit-ore-scout-v1"
VEHICLE_FLOOR_ARCHITECTURE = "ra-g8-postcontact-floor-ppo-vehicle-floor-v1"
MIXED_ARCHITECTURE = "ra-g8-postcontact-floor-ppo-mixed-v1"
ENDGAME_ARCHITECTURE = "ra-g8-postcontact-floor-ppo-endgame-v2"

_G8_SIZES = {
    "macro": (31, 64, 64, 10),
    "tactics": (72, 32, 3),
    "factory": (69, 32, 2),
    "terrain": (69, 32, 3),
    "fog": (70, 32, 3),
}
_ARCHITECTURES = {
    G8_ARCHITECTURE: _G8_SIZES,
    POSTCONTACT_ARCHITECTURE: {**_G8_SIZES, "postcontact": (12, 64, 64, 3)},
}
_FLOAT32 = struct.Struct("<f")
_MAX_FLOAT32 = float.fromhex("0x1.fffffep+127")


class ModelFormatError(ValueError):
    """The submitted file violates the model format."""


def _float32(value: float) -> float:
    return _FLOAT32.unpack(_FLOAT32.pack(value))[0]


@dataclass(frozen=True)
class _Linear:
    rows: tuple[tuple[float, ...], ...]
    biases: tuple[float, ...]

    def __call__(self, features: Sequence[float]) -> tuple[float, ...]:
        # Float64 accumulation keeps affine scores finite even at float32 limits.
        return tuple(
            math.fsum(weight * feature for weight, feature in zip(row, features)) + bias
            for row, bias in zip(self.rows, self.biases)
        )


@dataclass(frozen=True)
class _Module:
    width: int
    body: tuple[_Linear, ...]
    actor: _Linear
    critic: _Linear

    def encode(self, features: Sequence[float]) -> tuple[float, ...]:
        if len(features) != self.width:
            raise ValueError(f"expected {self.width} model features, got {len(features)}")
        if any(not -_MAX_FLOAT32 <= value <= _MAX_FLOAT32 for value in features):
            raise ValueError("model features must be finite and in float32 range")
        hidden = tuple(_float32(value) for value in features)
        for layer in self.body:
            hidden = tuple(_float32(math.tanh(value)) for value in layer(hidden))
        return hidden


def _round_score(value: float) -> float:
    # Preserve the ordering of exceptionally large logits for action selection.
    return _float32(value) if abs(value) <= _MAX_FLOAT32 else value


@dataclass(frozen=True)
class Model:
    architecture: str
    sha256: str
    _modules: Mapping[str, _Module]

    def macro_features(self, features: Sequence[float]) -> tuple[float, ...]:
        return self._modules["macro"].encode(features)

    def logits(self, module: str, features: Sequence[float]) -> tuple[float, ...]:
        head = self._modules[module]
        return tuple(_round_score(score) for score in head.actor(head.encode(features)))

    def value(self, module: str, features: Sequence[float]) -> float:
        head = self._modules[module]
        return _round_score(head.critic(head.encode(features))[0])


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ModelFormatError(f"duplicate JSON key {key[:100]!r}")
        result[key] = value
    return result


def _invalid_constant(value):
    raise ModelFormatError(f"invalid JSON constant {value}")


def _decode_tensor(tensors: dict, key: str, count: int) -> tuple[float, ...]:
    value = tensors.pop(key, None)
    if not isinstance(value, str):
        raise ModelFormatError(f"missing or invalid tensor {key}")
    size = count * _FLOAT32.size
    if len(value) != 4 * ((size + 2) // 3):
        raise ModelFormatError(f"wrong tensor size for {key}")
    try:
        encoded = value.encode("ascii")
        data = base64.b64decode(encoded, validate=True)
    except (binascii.Error, UnicodeEncodeError) as exc:
        raise ModelFormatError(f"invalid base64 for {key}") from exc
    if base64.b64encode(data) != encoded:
        raise ModelFormatError(f"invalid base64 for {key}")
    if len(data) != size:
        raise ModelFormatError(f"wrong tensor size for {key}")
    values = struct.unpack(f"<{count}f", data)
    if any(not math.isfinite(item) for item in values):
        raise ModelFormatError(f"non-finite tensor element in {key}")
    return values


def _load_module(tensors: dict, name: str, sizes: tuple[int, ...]) -> _Module:
    def linear(layer: str, inputs: int, outputs: int) -> _Linear:
        weights = _decode_tensor(tensors, f"{name}.{layer}.weight", inputs * outputs)
        biases = _decode_tensor(tensors, f"{name}.{layer}.bias", outputs)
        rows = tuple(weights[start:start + inputs] for start in range(0, len(weights), inputs))
        return _Linear(rows, biases)

    body = tuple(linear(f"body.{2 * index}", sizes[index], outputs)
                 for index, outputs in enumerate(sizes[1:-1]))
    return _Module(
        sizes[0], body, linear("actor", sizes[-2], sizes[-1]), linear("critic", sizes[-2], 1)
    )


def _nonblocking_open(path, flags):
    return os.open(path, flags | getattr(os, "O_NONBLOCK", 0))


def _read_model(path: str | Path, max_bytes: int = MAX_MODEL_BYTES) -> bytes:
    path = Path(path)
    if not stat.S_ISREG(path.stat().st_mode):
        raise ModelFormatError("model must be a regular file")
    # The path can change after stat, so check the descriptor before reading.
    with open(path, "rb", opener=_nonblocking_open) as file:
        if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
            raise ModelFormatError("model must be a regular file")
        return file.read(max_bytes + 1)


def load_model(path: str | Path) -> Model | OnnxModel:
    if Path(path).suffix.lower() == ".onnx":
        try:
            from .onnx_model import load_onnx
        except ImportError as exc:
            raise ModelFormatError(
                "ONNX requires optional dependencies from model_arena/requirements-onnx.txt"
            ) from exc
        return load_onnx(path)
    raw = _read_model(path)
    if len(raw) > MAX_MODEL_BYTES:
        raise ModelFormatError(f"model exceeds {MAX_MODEL_BYTES} bytes")
    try:
        data = json.loads(
            raw.decode("utf-8"), object_pairs_hook=_unique_object, parse_constant=_invalid_constant
        )
    except ModelFormatError:
        raise
    except (ValueError, RecursionError) as exc:
        raise ModelFormatError("model must be a UTF-8 JSON object") from exc
    if not isinstance(data, dict) or data.keys() != {"format", "version", "architecture", "tensors"}:
        raise ModelFormatError("unexpected model fields")
    if data["format"] != MODEL_FORMAT or type(data["version"]) is not int or data["version"] != 1:
        raise ModelFormatError("unsupported model format or version")
    architecture = data["architecture"]
    if not isinstance(architecture, str) or architecture not in _ARCHITECTURES:
        raise ModelFormatError("unsupported model architecture")
    tensors = data["tensors"]
    if not isinstance(tensors, dict):
        raise ModelFormatError("tensors must be a JSON object")
    modules = {
        name: _load_module(tensors, name, sizes)
        for name, sizes in _ARCHITECTURES[architecture].items()
    }
    if tensors:
        raise ModelFormatError("unexpected model tensors")
    return Model(architecture, hashlib.sha256(raw).hexdigest(), MappingProxyType(modules))
