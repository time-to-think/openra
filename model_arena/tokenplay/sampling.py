"""Keyed random draws of the Tokenplay host.

Every draw is a pure function of the match seed, slot, tick and purpose, so a match replays
identically. The token policy drew its noise from a torch CPU generator during training, which
is a 32-bit Mersenne Twister. ``torch_uniforms`` reproduces that stream with numpy.
"""

from hashlib import sha256

import numpy as np


# The draw order is part of the contract: each head keeps its noise whichever heads are used.
GUMBEL_HEADS = (("type", 16), ("item", 81), ("target", 96), ("coarse", 1024), ("fine", 9))
SELECTION = 160


def digest_key(text):
    return int.from_bytes(sha256(text.encode()).digest()[:8], "little")


def policy_key(seed, slot, tick, step=0):
    return digest_key(f"{seed}|{slot}|{tick}|policy" + (f"|{step}" if step else ""))


def stream(seed, slot, tick, salt, purpose):
    return np.random.default_rng(digest_key(f"{seed}|{slot}|{tick}|{salt}|{purpose}"))


def torch_uniforms(key, size):
    """``torch.rand(size, dtype=float64)`` of a CPU generator seeded with ``key``."""
    words = np.random.RandomState(key & 0xFFFFFFFF).randint(0, 2**32, 2 * size, dtype=np.uint32)
    words = words.astype(np.uint64).reshape(size, 2)
    bits = (words[:, 0] << np.uint64(32) | words[:, 1]) & np.uint64(2**53 - 1)
    return bits * 2.0**-53


def gumbel(uniforms, margin):
    return -np.log(-np.log(np.clip(uniforms, margin, 1 - margin)))


def sigmoid(logits):
    return 1 / (1 + np.exp(-np.clip(logits, -80, 80)))


def policy_noise(key):
    """Gumbel noise per categorical head, then the gate and selection uniforms."""
    total = sum(size for _, size in GUMBEL_HEADS)
    uniforms = torch_uniforms(key, total + 1 + SELECTION)
    noise, start = {}, 0
    for name, size in GUMBEL_HEADS:
        noise[name] = gumbel(uniforms[start:start + size], 1e-12)
        start += size
    return {**noise, "gate": uniforms[total:total + 1], "select": uniforms[total + 1:]}


def choose(logits, mask, uniforms):
    """Sample one legal class from ``softmax(logits)``."""
    return int(np.argmax(np.where(mask, logits + gumbel(uniforms, 1e-9), -np.inf)))
