"""Observation tokens, grids, scalars and legality masks."""

import base64
import unittest

from model_arena.tests.test_tokenplay_controller_support import actor, building, frame, np, queue

from model_arena.tokenplay import vocab as V
from model_arena.tokenplay.features import GameState, View, encode


def packed(width, height, *cells):
    bits = np.zeros((height, width), np.uint8)
    for x, y in cells:
        bits[y, x] = 1
    return base64.b64encode(np.packbits(bits)).decode()


class VocabularyTest(unittest.TestCase):
    def test_embedding_rows_keep_their_trained_positions(self):
        self.assertEqual([V.unit_index(name) for name in ("powr", "e1", "harv", "camera", "mcv.husk", "nope")],
                         [2, 33, 45, 83, 99, 1])
        self.assertEqual([V.activity_index(name) for name in (None, "Move", "WaitFor", "nope")], [0, 37, 57, 1])


class TokenTest(unittest.TestCase):
    def test_own_token_columns(self):
        state = GameState()
        state.commit(40, V.HARVEST, [7])
        unit = actor(7, "harv", 50, 27, legal=("move", "harvest"), hp=50, maxHp=500, facing=256, idle=False,
                     speed=64, cargo=10, activity="Move")
        arrays, _ = encode(frame(104, [unit]), state)
        token = arrays["own_feat"][0]
        np.testing.assert_allclose(token[:15], [0.5, 0.25, 0.1, 0.5, 0, 0, 1, 0, 0.5, 1, 0.25, 0.5, 1, 0, 1],
                                   atol=1e-3)
        self.assertEqual(np.flatnonzero(token[15:]).tolist(), [V.MOVE - 1, V.HARVEST - 1])
        self.assertEqual(arrays["own_feat"].dtype, np.float16)
        self.assertEqual((arrays["own_type"][0], arrays["own_activity"][0]), (45, 37))

    def test_enemies_list_visible_then_remembered_actors_and_skip_neutrals(self):
        neutral = dict(actor(3, "oilb", own=False), owner="Neutral")
        arrays, view = encode(frame(4, [actor(9, own=False), neutral, actor(1)],
                                    [building(5, own=False)]), GameState())
        self.assertEqual(arrays["enemy_feat"][:, 7].tolist(), [0, 1])
        self.assertEqual(view.enemy_index, {9: 0})

    def test_tokens_are_truncated_to_the_model_capacity(self):
        arrays, view = encode(frame(4, [actor(i) for i in range(200, 0, -1)]), GameState())
        self.assertEqual(len(arrays["own_type"]), 160)
        self.assertEqual(view.own[0]["id"], 1)
        self.assertAlmostEqual(float(arrays["scalars"][V.BUILDING_BUSY + 5]), 200 / 160, places=5)

    def test_scalars_report_economy_and_queues(self):
        state = GameState()
        state.commit(36, V.PRODUCE)
        queues = [queue(current="powr", progress=500), queue("Infantry"),
                  queue("Vehicle", current="harv", progress=200)]
        scalars = encode(frame(100, queues=queues), state)[0]["scalars"]
        np.testing.assert_allclose(scalars[:6], [1.5, 0.2, 1, 0.4, 100 / 28800, 0.25], rtol=1e-6)
        self.assertEqual(np.flatnonzero(scalars[6:22]).tolist(), [V.PRODUCE])
        np.testing.assert_allclose(scalars[22:27], [1, 0.5, 0, 0.5, 0.1], rtol=1e-6)

    def test_small_map_grid_is_padded_on_the_right_and_bottom(self):
        small = frame(4, [building(1, x=36, y=3)], size=(35, 27))
        small["grid"]["resources"][13] = 4
        grid = encode(small, GameState())[0]["grid"]
        self.assertEqual(grid.shape, (8, 32, 32))
        self.assertEqual(grid[1, 1, 1], 4)
        self.assertEqual(grid[0, :9, :12].min(), 9)
        self.assertEqual(grid[0].sum(), 9 * 9 * 12)
        self.assertEqual(grid[5, 0, 11], 1)

    def test_token_observations_are_required(self):
        plain = frame()
        del plain["grid"]
        with self.assertRaisesRegex(ValueError, "OPENRA_POLICY_TOKENS"):
            encode(plain, GameState())


class MaskTest(unittest.TestCase):
    def test_attack_needs_a_visible_listed_target(self):
        units = [actor(1, legal=("attack",), attackTargets=[8, 9]), actor(2, legal=("attack",), attackTargets=None),
                 actor(8, own=False)]
        view = View(frame(actors=units, frozen=[building(9, own=False)]))
        self.assertTrue(view.types[V.ATTACK])
        self.assertEqual(view.attackable().tolist(), [True, False])
        self.assertTrue(view.can_attack(0, 8))
        self.assertFalse(view.can_attack(0, 9) or view.can_attack(1, 8))

    def test_items_follow_the_queues(self):
        ready = queue("Defense", current="ftur", ready=True, placementBuilding="ftur",
                      placementMask=packed(96, 96, (10, 4)))
        view = View(frame(queues=[queue(buildable=["powr", "unknown"]), ready]))
        items = {t: [V.ITEMS[i] for i in np.flatnonzero(view.items[t])] for t in (V.PRODUCE, V.PLACE, V.CANCEL)}
        self.assertEqual(items, {V.PRODUCE: ["powr"], V.PLACE: ["ftur"], V.CANCEL: ["ftur"]})
        self.assertEqual(np.flatnonzero(view.cell_mask(V.PLACE, V.ITEMS.index("ftur"))).tolist(), [4 * 96 + 10])

    def test_ready_building_without_a_legal_cell_cannot_be_placed(self):
        ready = queue(current="powr", ready=True, placementBuilding="powr", placementMask=packed(96, 96))
        self.assertFalse(View(frame(queues=[ready])).types[V.PLACE])

    def test_movement_stays_inside_the_map(self):
        mask = View(frame(size=(35, 27))).cell_mask(V.RALLY).reshape(96, 96)
        self.assertEqual(mask.sum(), 35 * 27)
        self.assertTrue(mask[:27, :35].all())

    def test_harvest_needs_visible_resources(self):
        harvester = actor(1, "harv", legal=("harvest",))
        self.assertFalse(View(frame(actors=[harvester])).types[V.HARVEST])
        view = View(frame(actors=[harvester], resources=[(5, 6)]))
        self.assertTrue(view.types[V.HARVEST])
        self.assertEqual(np.flatnonzero(view.cell_mask(V.HARVEST)).tolist(), [3 * 96 + 3])

    def test_support_power_uses_the_queue_holder(self):
        view = View(frame(queues=[queue()], supportPowers=[dict(key="SovietSpyPlane", ready=True),
                                                            dict(key="SovietParatroopers", ready=False)]))
        self.assertEqual(np.flatnonzero(view.items[V.SUPPORT]).tolist(), [V.ITEMS.index("SovietSpyPlane")])


if __name__ == "__main__":
    unittest.main()
