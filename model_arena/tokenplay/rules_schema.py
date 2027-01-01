"""The rules of an ra-rules-v1 policy and their tensor encoding.

A rule is ``{"when": [[input, index, low, high], ...], "output": str, "index": int, "score":
float}``. Indices are C-order positions within the named Tokenplay port. ``score`` is added to
the output when all of the up to four conditions hold, with both bounds included.
"""

import math

import numpy as np

from model_arena.weights import ModelFormatError

from . import contract


MAX_CONDITIONS = 4
# Bounds the absolute scores added to one output entry. Sums stay finite and far above ILLEGAL.
MAX_TOTAL_SCORE = 1e6
MAX_COEFFICIENT = 10
# The only coefficients that the host itself reads. See controller.Controller.
HOST_COEFFICIENTS = ("formation", "air")
FLOAT_MAX = float(np.finfo(np.float32).max)
UNUSED = (0, -FLOAT_MAX, FLOAT_MAX)
# Name, element type and trailing shape of each rule tensor.
PARAMETERS = (
    ("condition_index", "int32", (MAX_CONDITIONS,)),
    ("condition_low", "float32", (MAX_CONDITIONS,)),
    ("condition_high", "float32", (MAX_CONDITIONS,)),
    ("rule_target", "int32", ()),
    ("rule_score", "float32", ()),
)


def _spans(shapes):
    """Map each port to its start and size in the concatenation."""
    spans, start = {}, 0
    for name, shape in shapes.items():
        spans[name] = start, math.prod(shape)
        start += math.prod(shape)
    return spans, start


INPUT_SPANS, STATE_SIZE = _spans({name: shape for name, (_, shape) in contract.INPUTS.items()})
OUTPUT_SPANS, SCORE_SIZE = _spans(contract.OUTPUTS)


def _position(spans, kind, name, index):
    if not isinstance(name, str) or name not in spans:
        raise ModelFormatError(f"unknown {kind} {name!r}")
    start, size = spans[name]
    if isinstance(index, bool) or not isinstance(index, (int, np.integer)) or not 0 <= index < size:
        raise ModelFormatError(f"{kind} {name!r} index must be an integer between 0 and {size - 1}")
    return start + int(index)


def _number(value, kind):
    if isinstance(value, bool) or not isinstance(value, (int, float, np.integer, np.floating)) \
            or not abs(value) <= FLOAT_MAX:
        raise ModelFormatError(f"{kind} must be a finite float32 number")
    return float(value)


def _condition(condition):
    if not isinstance(condition, (list, tuple)) or len(condition) != 4:
        raise ModelFormatError("a condition must be [input, index, low, high]")
    name, index, low, high = condition
    position = _position(INPUT_SPANS, "input", name, index)
    low, high = _number(low, "a lower bound"), _number(high, "an upper bound")
    if low > high:
        raise ModelFormatError("condition bounds must not be reversed")
    return position, low, high


def _rule(rule):
    if not isinstance(rule, dict):
        raise ModelFormatError("expected a dictionary")
    if rule.keys() != {"when", "output", "index", "score"}:
        raise ModelFormatError("the keys must be when, output, index and score")
    when = rule["when"]
    if not isinstance(when, (list, tuple)) or len(when) > MAX_CONDITIONS:
        raise ModelFormatError(f"'when' must list at most {MAX_CONDITIONS} conditions")
    conditions = [_condition(condition) for condition in when]
    target = _position(OUTPUT_SPANS, "output", rule["output"], rule["index"])
    return conditions + [UNUSED] * (MAX_CONDITIONS - len(when)), target, _number(rule["score"], "the score")


def encode_rules(rules):
    """Validate rule dictionaries and return their tensors by name."""
    encoded, totals = [], {}
    for number, rule in enumerate(rules):
        try:
            conditions, target, score = _rule(rule)
            totals[target] = totals.get(target, 0) + abs(score)
            if totals[target] > MAX_TOTAL_SCORE:
                raise ModelFormatError(f"the total absolute score of an output entry exceeds {MAX_TOTAL_SCORE:g}")
        except ModelFormatError as exc:
            raise ModelFormatError(f"rule {number}: {exc}") from None
        encoded.append((conditions, target, score))
    columns = [[[condition[part] for condition in conditions] for conditions, _, _ in encoded] for part in range(3)]
    columns += [[target for _, target, _ in encoded], [score for _, _, score in encoded]]
    return {name: np.array(values, dtype).reshape(len(encoded), *shape)
            for (name, dtype, shape), values in zip(PARAMETERS, columns, strict=True)}


def _locate(spans, kind, position):
    for name, (start, size) in spans.items():
        if start <= position < start + size:
            return name, position - start
    raise ModelFormatError(f"{kind} position {position} is out of range")


def decode_rules(tensors):
    """Return the rule dictionaries of rule tensors. ``encode_rules`` validates their values."""
    rules = []
    for *columns, target, score in zip(*(tensors[name].tolist() for name, _, _ in PARAMETERS), strict=True):
        conditions = list(zip(*columns, strict=True))
        while conditions and conditions[-1] == UNUSED:
            conditions.pop()
        output, index = _locate(OUTPUT_SPANS, "output", target)
        when = [[*_locate(INPUT_SPANS, "input", position), low, high] for position, low, high in conditions]
        rules.append(dict(when=when, output=output, index=index, score=score))
    return rules


def check_weights(weights):
    """Return the 13 Tokenplay coefficients. Rules replace every one that the host does not read."""
    if not isinstance(weights, (list, tuple)) or len(weights) != len(contract.WEIGHT_NAMES):
        raise ModelFormatError(f"weights must list {len(contract.WEIGHT_NAMES)} coefficients")
    for name, value in zip(contract.WEIGHT_NAMES, weights):
        limit = MAX_COEFFICIENT if name in HOST_COEFFICIENTS else 0
        if type(value) not in (int, float) or not 0 <= value <= limit:
            raise ModelFormatError(f"weights: coefficient {name!r} must be a number between 0 and {limit}")
    return list(weights)
