import unittest
from pathlib import Path

from model_arena.__main__ import arguments


class ProfileTest(unittest.TestCase):
    def test_hidden_cells_are_filtered_only_for_blind_duels(self):
        from model_arena.match import policy_environment
        parent = {"OPENRA_POLICY_BLIND": "1"}
        self.assertNotIn("OPENRA_POLICY_BLIND", policy_environment(parent, True))
        self.assertEqual(policy_environment({}, True, blind=True)["OPENRA_POLICY_BLIND"], "1")
        with self.assertRaises(ValueError):
            policy_environment({}, False, blind=True)

    def test_tokens_are_scoped_to_the_match(self):
        from model_arena import match
        inherited = {"OpenRA_Policy_Tokens": "1", "OPENRA_POLICY_PORT_Multi0": "80", "PATH": "bin"}
        standard = match.policy_environment(inherited, False)
        self.assertFalse(any(k.upper() == "OPENRA_POLICY_TOKENS" for k in standard))
        self.assertNotIn("OPENRA_POLICY_PORT_Multi0", standard)
        self.assertEqual(standard["PATH"], "bin")
        tokens = match.policy_environment(inherited, True)
        self.assertEqual(tokens["OPENRA_POLICY_TOKENS"], "1")
        self.assertNotIn("OPENRA_POLICY_TOKENS", inherited)
        self.assertEqual(tokens["OPENRA_POLICY_INTERVAL"], "4")
        self.assertEqual(standard["OPENRA_POLICY_INTERVAL"], "16")

    def test_profile_limits_and_public_spawn_cells(self):
        from model_arena import engine
        self.assertEqual(engine.TOKENPLAY, (4, 28800, 512, 3600))
        self.assertEqual(engine.STANDARD, (16, 9600, 64, 1200))
        for name in engine.MAPS:
            cells = engine.public_spawns(engine.ROOT, name)
            self.assertEqual(len(set(cells)), 4 if name == engine.FOUR_CORNERS else 2)

    def test_tokenplay_is_explicit_for_both_seats(self):
        paths = ['player one.onnx', 'player two.onnx']
        self.assertEqual(arguments(paths).profile, 'arena')
        args = arguments([*paths, '--profile', 'tokenplay', '--swap-sides'])
        self.assertEqual(args.profile, 'tokenplay')
        self.assertEqual([args.model_a, args.model_b], list(map(Path, paths)))
        self.assertTrue(args.swap_sides)
