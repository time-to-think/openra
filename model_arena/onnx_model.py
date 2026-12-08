"""Run validated arena graphs with ONNX Runtime's CPU provider."""

import hashlib
from collections.abc import Sequence
from pathlib import Path

import numpy as np
import onnxruntime as ort

from .onnx_graph import MAX_MODEL_BYTES, validate
from .weights import ModelFormatError, _MAX_FLOAT32, _read_model


class OnnxModel:
    def __init__(self, raw, graph, architecture, inputs, outputs):
        self.architecture = architecture
        self.sha256 = hashlib.sha256(raw).hexdigest()
        self._outputs = outputs
        self._zeros = {name: np.zeros(shape, dtype=np.float32) for name, shape in inputs.items()}
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
        try:
            self._session = ort.InferenceSession(graph, options, providers=["CPUExecutionProvider"])
        except Exception as exc:
            raise ModelFormatError(f"ONNX Runtime could not load the validated model: {exc}") from exc
        self._run(list(outputs), self._zeros)

    def _run(self, names, inputs):
        options = ort.RunOptions()
        options.only_execute_path_to_fetches = True
        try:
            arrays = self._session.run(names, inputs, options)
        except Exception as exc:
            raise ModelFormatError(f"ONNX Runtime inference failed: {exc}") from exc
        for name, array in zip(names, arrays, strict=True):
            if (array.shape != self._outputs[name] or array.dtype != np.float32
                    or not np.isfinite(array).all()):
                raise ModelFormatError(f"invalid or non-finite ONNX output {name!r}")
        return arrays

    def _head(self, module: str, output: str, features: Sequence[float]) -> tuple[float, ...]:
        input_name = f"{module}_obs"
        width = self._zeros[input_name].shape[1]
        if len(features) != width:
            raise ValueError(f"expected {width} model features, got {len(features)}")
        if any(not -_MAX_FLOAT32 <= value <= _MAX_FLOAT32 for value in features):
            raise ValueError("model features must be finite and in float32 range")
        if output not in self._outputs:
            raise ValueError(f"model does not provide ONNX output {output!r}")
        inputs = {**self._zeros, input_name: np.asarray(features, dtype=np.float32).reshape(1, width)}
        return tuple(self._run([output], inputs)[0][0].tolist())

    def macro_features(self, features: Sequence[float]) -> tuple[float, ...]:
        return self._head("macro", "macro_embedding", features)

    def logits(self, module: str, features: Sequence[float]) -> tuple[float, ...]:
        return self._head(module, f"{module}_logits", features)

    def value(self, module: str, features: Sequence[float]) -> float:
        return self._head(module, f"{module}_value", features)[0]


def load_onnx(path: str | Path) -> OnnxModel:
    raw = _read_model(path, MAX_MODEL_BYTES)
    if len(raw) > MAX_MODEL_BYTES:
        raise ModelFormatError(f"ONNX model exceeds {MAX_MODEL_BYTES} bytes")
    return OnnxModel(raw, *validate(raw))
