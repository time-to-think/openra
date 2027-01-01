"""Shared frames and a contract-checking model double for the Tokenplay controller tests."""

import importlib.util
import unittest


if importlib.util.find_spec("numpy") is None:
    raise unittest.SkipTest("Tokenplay needs numpy")

import numpy as np

from model_arena.tokenplay import contract


WEIGHTS = "[2.5, 2.0, 3.0, 3.0, 1.0, 0.0, 0.0, 1.5, 2, 0.0, 0.8, 0.0, 0.0]"


def actor(ident, kind="e1", x=10, y=12, own=True, legal=("move", "attack_move"), **extra):
    data = dict(id=ident, type=kind, own=own, owner="Multi0" if own else "Multi1", cellX=x, cellY=y,
                hp=100, maxHp=100, facing=256, idle=True if own else None, speed=56 if own else None,
                legalActions=list(legal) if own else None, attackTargets=None, activity=None, cargo=None)
    return {**data, **extra}


def building(ident, kind="fact", x=20, y=20, own=True, **extra):
    return actor(ident, kind, x, y, own, (), **{"speed": None, "maxHp": 1000, "hp": 1000, **extra})


def queue(kind="Building", buildable=(), current=None, ready=False, holder=99, **extra):
    return {**dict(actor=holder, type=kind, buildable=list(buildable), current=current, ready=ready,
                   progress=0, queued=[current] if current else []), **extra}


def frame(tick=4, actors=(), frozen=(), queues=(), size=(96, 96), origin=(2, 3), resources=(), **economy):
    width, height = ((side + 2) // 3 for side in size)
    left, top = origin
    bins = width * height
    return dict(
        kind="observation", version=1, slot="Multi0", episode=1, tick=tick,
        map=dict(left=left, top=top, right=left + size[0], bottom=top + size[1]),
        actors=list(actors), frozen=list(frozen), rejectedOrders=[],
        grid=dict(width=width, height=height, cellsPerBin=3, explored=[9] * bins, visible=[0] * bins,
                  resources=[0] * bins, passable=[9] * bins),
        economy={**dict(cash=1500, resources=200, earned=0, queues=list(queues), supportPowers=[],
                        resourceCells=[dict(x=x, y=y) for x, y in resources],
                        power=dict(provided=100, drained=40)), **economy})


class FakeModel:
    """Returns scripted logits and rejects feeds outside the published contract."""

    def __init__(self, **outputs):
        self.metadata = {"weights": WEIGHTS}
        self.outputs, self.calls = {"gate": -50.0, "air_gate": -50.0, **outputs}, []

    def run(self, names, feeds):
        for name, value in feeds.items():
            dtype, shape = contract.INPUTS[name]
            if value.dtype != dtype or value.shape != shape:
                raise AssertionError(f"{name}: {value.dtype} {value.shape}")
        self.calls.append((tuple(names), feeds))
        result = []
        for name in names:
            value = self.outputs.get(name, 0.0)
            value = value(feeds) if callable(value) else value
            result.append(np.array(np.broadcast_to(value, contract.OUTPUTS[name]), np.float32))
        return result


def prefer(size, *indices, scale=1000.0):
    """Logits that make the given classes dominate any Gumbel noise."""
    values = np.zeros(size)
    values[list(indices)] = scale
    return values
