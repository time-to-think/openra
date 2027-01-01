import unittest
from contextlib import redirect_stderr
from io import StringIO
from itertools import permutations

from model_arena.__main__ import arguments


class DuelOptionsTest(unittest.TestCase):
    base = ["a.onnx", "b.onnx", "--profile", "tokenplay", "--duel-dir", "map one",
            "--duel-uid", "a" * 40, "--contracts", "rules", "neural"]

    def test_reproducible_pair_when_explicit(self):
        for pair in permutations(range(4), 2):
            args = arguments(self.base + ["--slots", *map(str, pair)])
            self.assertEqual(tuple(args.slots), pair)
            self.assertEqual(args.contracts, ["rules", "neural"])

    def test_malformed_or_ambiguous_options(self):
        for argv in (self.base + ["--slots", "3", "3"], self.base + ["--slots", "0", "4"],
                     self.base + ["--profile", "arena"], self.base + ["--pairing", "diagonal"],
                     self.base[:6], self.base[:4] + ["--slots", "1", "2"],
                     self.base[:4] + ["--contracts", "rules", "neural"]):
            with self.subTest(argv=argv), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                arguments(argv)
