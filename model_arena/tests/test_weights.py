import base64
import hashlib
import json
import math
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from model_arena.weights import MAX_MODEL_BYTES, REINFORCEMENT_ARCHITECTURE, ModelFormatError, load_model


def submission(postcontact=False):
    sizes = {
        "macro": (31, 64, 64, 10),
        "tactics": (72, 32, 3),
        "factory": (69, 32, 2),
        "terrain": (69, 32, 3),
        "fog": (70, 32, 3),
    }
    architecture = "ra-g8-v1"
    if postcontact:
        sizes["postcontact"] = (12, 64, 64, 3)
        architecture = "ra-g8-postcontact-v1"
    tensors = {}
    for module, layers in sizes.items():
        connections = [(f"body.{2 * i}", layers[i], n) for i, n in enumerate(layers[1:-1])]
        connections.extend((("actor", layers[-2], layers[-1]), ("critic", layers[-2], 1)))
        for name, inputs, outputs in connections:
            tensors[f"{module}.{name}.weight"] = base64.b64encode(bytes(4 * inputs * outputs)).decode()
            tensors[f"{module}.{name}.bias"] = base64.b64encode(bytes(4 * outputs)).decode()
    return dict(format="openra-ra-policy", version=1, architecture=architecture, tensors=tensors)


def set_tensor(data, name, values):
    data["tensors"][name] = base64.b64encode(struct.pack(f"<{len(values)}f", *values)).decode()


class WeightsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "fixture.oramdl"

    def load(self, data):
        self.path.write_bytes(data if isinstance(data, bytes) else json.dumps(data).encode("utf-8"))
        return load_model(self.path)

    def test_load_both_architectures_with_real_affine_scores(self):
        for postcontact in (False, True):
            with self.subTest(postcontact=postcontact):
                data = submission(postcontact)
                set_tensor(data, "macro.body.0.weight", [1] + [0] * (31 * 64 - 1))
                set_tensor(data, "macro.body.2.weight", [2] + [0] * (64 * 64 - 1))
                set_tensor(data, "macro.actor.weight", [3] + [0] * (64 * 10 - 1))
                set_tensor(data, "macro.actor.bias", [1] + [0] * 9)
                set_tensor(data, "macro.critic.bias", [0.5])
                model = self.load(data)
                expected_embedding = math.tanh(2 * math.tanh(0.25))
                obs = [0.25] + [0] * 30
                self.assertEqual(model.architecture, data["architecture"])
                self.assertEqual(model.sha256, hashlib.sha256(self.path.read_bytes()).hexdigest())
                self.assertAlmostEqual(model.macro_features(obs)[0], expected_embedding, places=6)
                self.assertAlmostEqual(model.logits("macro", obs)[0], 1 + 3 * expected_embedding, places=6)
                self.assertEqual(model.value("macro", obs), 0.5)
                if postcontact:
                    self.assertEqual(model.logits("postcontact", [0] * 12), (0, 0, 0))

    def test_rejects_invalid_documents(self):
        for data in (
            b"{" + b" " * MAX_MODEL_BYTES,
            b'{"format": "\xff"}',
            b'{"version": 1, "version": 1}',
            b'{"tensors": {"macro.actor.bias": "", "macro.actor.bias": ""}}',
            b'{"tensors": {"bad": {"inside": 1, "inside": 2}}}',
            b'{"version": NaN}',
            b"[" * 1500 + b"]" * 1500,
            {**submission(), "version": True},
            {**submission(), "version": 1.0},
            {**submission(), "architecture": []},
            {**submission(postcontact=True), "architecture": REINFORCEMENT_ARCHITECTURE},
            {**submission(), "tensors": []},
            {**submission(), "extra": {}},
        ):
            with self.assertRaises(ModelFormatError):
                self.load(data)

    def test_rejects_invalid_tensor_data(self):
        for value in (None, "", "!" * 8, "AAAAAA=A", "AAAAAB==", "AAAAAAAA", "AAAA+H8="):
            with self.subTest(value=value), self.assertRaises(ModelFormatError):
                data = submission()
                data["tensors"]["fog.critic.bias"] = value
                self.load(data)
        for change in ("missing", "extra"):
            with self.subTest(change=change), self.assertRaises(ModelFormatError):
                data = submission()
                if change == "missing":
                    del data["tensors"]["macro.critic.weight"]
                else:
                    data["tensors"]["extra.actor.weight"] = ""
                self.load(data)

    def test_rejects_directory(self):
        with self.assertRaisesRegex(ModelFormatError, "regular file"):
            load_model(self.path.parent)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "requires POSIX FIFO support")
    def test_rejects_fifo(self):
        os.mkfifo(self.path)
        with self.assertRaisesRegex(ModelFormatError, "regular file"):
            load_model(self.path)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "requires POSIX FIFO support")
    def test_rejects_fifo_swapped_in_after_stat(self):
        os.mkfifo(self.path)
        probe = """
import stat
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from model_arena.weights import ModelFormatError, load_model

with patch.object(Path, "stat", return_value=SimpleNamespace(st_mode=stat.S_IFREG)):
    try:
        load_model(sys.argv[1])
    except ModelFormatError as error:
        if str(error) == "model must be a regular file":
            sys.exit(0)
sys.exit(1)
"""
        result = subprocess.run([sys.executable, "-B", "-c", probe, str(self.path)], timeout=5)
        self.assertEqual(result.returncode, 0)

    @unittest.skipUnless(os.name == "posix", "symlinks may need extra privileges")
    def test_loads_symlink_to_regular_file(self):
        expected = self.load(submission())
        link = self.path.with_name("link.oramdl")
        link.symlink_to(self.path.name)
        self.assertEqual(load_model(link).sha256, expected.sha256)

    def test_finite_float32_limits_do_not_overflow_inference(self):
        data = submission()
        limit = float.fromhex("0x1.fffffep+127")
        set_tensor(data, "macro.body.0.weight", [limit] * (31 * 64))
        set_tensor(data, "macro.body.2.weight", [limit] * (64 * 64))
        set_tensor(data, "macro.actor.weight", [limit] * (64 * 10))
        set_tensor(data, "macro.actor.bias", [limit, 0] + [-limit] * 8)
        model = self.load(data)
        logits = model.logits("macro", [limit] * 31)
        self.assertTrue(all(math.isfinite(score) for score in logits))
        self.assertGreater(logits[0], logits[1])
        with self.assertRaises(ValueError):
            model.logits("macro", [math.inf] * 31)
        with self.assertRaises(ValueError):
            model.logits("macro", [0] * 30)
