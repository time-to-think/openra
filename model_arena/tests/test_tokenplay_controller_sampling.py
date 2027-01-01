"""Keyed draws must reproduce the generators that trained and evaluated the policy."""

import unittest

from model_arena.tests.test_tokenplay_controller_support import np

from model_arena.tokenplay import sampling


class SamplingTest(unittest.TestCase):
    def test_uniforms_match_the_torch_cpu_generator(self):
        # torch.rand(..., dtype=torch.float64) after Generator().manual_seed(key).
        values = sampling.torch_uniforms(0xFEDCBA9876543210, 42)
        np.testing.assert_array_equal(
            values[[0, 1, 2, 39, 40, 41]],
            [0.8856925442776927, 0.019288834606470906, 0.2358487395514356,
             0.8741265352189986, 0.7123418071875511, 0.39397122297499176])

    def test_policy_noise_keeps_the_head_order(self):
        uniforms = sampling.torch_uniforms(7, 1387)
        noise = sampling.policy_noise(7)
        self.assertEqual({name: len(value) for name, value in noise.items()},
                         dict(type=16, item=81, target=96, coarse=1024, fine=9, gate=1, select=160))
        np.testing.assert_allclose(noise["item"], -np.log(-np.log(uniforms[16:97])))
        self.assertEqual(noise["gate"][0], uniforms[1226])
        np.testing.assert_array_equal(noise["select"], uniforms[1227:])

    def test_policy_key_depends_on_the_microstep_only_after_the_first(self):
        first = sampling.policy_key(3, "Multi0", 16)
        self.assertEqual(first, sampling.digest_key("3|Multi0|16|policy"))
        self.assertEqual(sampling.policy_key(3, "Multi0", 16, 2), sampling.digest_key("3|Multi0|16|policy|2"))

    def test_streams_are_independent_and_repeatable(self):
        draws = [sampling.stream(1, slot, 48, salt, "alc").random(3).tolist()
                 for slot, salt in (("Multi0", 2), ("Multi0", 2), ("Multi1", 2), ("Multi0", "c32-air"))]
        self.assertEqual(draws[0], draws[1])
        self.assertNotEqual(draws[0], draws[2])
        self.assertNotEqual(draws[0], draws[3])

    def test_masked_choice_never_returns_an_illegal_class(self):
        mask = np.array([False, True, False])
        self.assertEqual(sampling.choose(np.array([1e6, 0, 1e6]), mask, np.full(3, 0.5)), 1)


if __name__ == "__main__":
    unittest.main()
