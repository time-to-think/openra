"""Army features, group membership, command decoding and formation."""

import unittest

from model_arena.tests.test_tokenplay_controller_support import FakeModel, actor, building, frame, np, prefer

from model_arena.tokenplay import army_features as A, vocab as V
from model_arena.tokenplay.army import ArmyCommander, COMMIT, HOLD, MARCH, RECALL
from model_arena.tokenplay.features import View
from model_arena.tokenplay.formation import split


SPAWNS = [(20, 20), (80, 20), (20, 80), (80, 80)]
YARD = building(1, x=20, y=20)


def squad(first, count, x, y=20, kind="e1", **extra):
    return [actor(first + i, kind, x + i, y, **extra) for i in range(count)]


def orders_by_group(actions, view):
    return {(a["type"], a["target_cell"]): [view.own[row]["id"] for row in a["select"]] for a in actions}


def features(observation, state=None, field=()):
    state = state or A.ArmyState(SPAWNS)
    units = [a for a in observation["actors"] if a["type"] == "e1" and a["own"]]
    groups = [[a for a in units if a["id"] not in field], [a for a in units if a["id"] in field]]
    return A.observe(observation, state, groups)


class ArmyFeatureTest(unittest.TestCase):
    def test_candidates_cover_home_enemies_structures_and_other_spawns(self):
        enemies = [actor(50 + i, own=False, x=30 + i, y=20) for i in range(3)]
        weap = building(60, "weap", 70, 20, own=False)
        powr = building(61, "powr", 60, 20, own=False)
        cells, valid, x = features(frame(48, [YARD, *squad(2, 2, 40), *enemies, powr], [weap]), field={3})
        self.assertEqual(cells[:8], [(20, 20), None, (31, 20), (60, 20), (60, 20), (70, 20), (31, 20), (41, 20)])
        self.assertEqual(cells[8:], [(80, 20), (20, 80), (80, 80)])
        self.assertEqual(np.flatnonzero(~valid).tolist(), [1])
        self.assertEqual((x.shape, x.dtype), ((113,), np.float32))
        np.testing.assert_allclose(x[[9, 10, 11, 12, 13, 14, 15, 20]],
                                   [2 / 30, 1 / 30, 1 / 30, 0.15, 0.05, 0.05, 0.3, 1])

    def test_enemy_army_is_remembered_until_it_is_stale(self):
        state = A.ArmyState(SPAWNS)
        enemies = [actor(50 + i, own=False, x=70, y=70) for i in range(3)]
        features(frame(48, [YARD, *enemies]), state)
        cells, _, x = features(frame(48 + 1200, [YARD]), state)
        self.assertEqual(cells[6], (70, 70))
        self.assertAlmostEqual(float(x[36 + 6 * 7 + 4]), 0.5)
        self.assertIsNone(features(frame(48 + 2401, [YARD]), state)[0][6])

    def test_newly_damaged_building_becomes_a_target_once(self):
        state = A.ArmyState(SPAWNS)
        plant = building(2, "powr", 24, 20)
        features(frame(48, [YARD, plant]), state)
        hit = frame(96, [YARD, dict(plant, hp=600)])
        self.assertEqual(features(hit, state)[0][1], (24, 20))
        self.assertIsNone(features(dict(hit, tick=144), state)[0][1])

    def test_unexplored_spawns_are_marked(self):
        observation = frame(48, [YARD])
        observation["grid"]["explored"] = [0] * 1024
        _, _, x = features(observation)
        self.assertEqual(float(x[19]), 1)
        self.assertEqual([float(x[36 + slot * 7 + 6]) for slot in (7, 8, 9, 10)], [0, 1, 1, 1])


class CommanderTest(unittest.TestCase):
    def setUp(self):
        self.model = FakeModel()
        self.commander = ArmyCommander(self.model, 1, "Multi0", SPAWNS, formation=0)

    def step(self, tick, actors, op, commands=(HOLD, HOLD), targets=(0, 0), keep=(0, 0, 0)):
        self.model.outputs.update(
            army_op=op if isinstance(op, np.ndarray) else prefer(3, op),
            army_cmd=np.stack([prefer(3, c) for c in commands])[None],
            army_target=np.stack([prefer(11, target) for target in targets])[None], reserve_keep=np.array(keep))
        view = View(frame(tick, actors))
        return self.commander.step(view), view

    def test_decisions_are_48_ticks_apart(self):
        actors = [YARD, *squad(2, 3, 40)]
        self.assertTrue(self.step(4, actors, 0)[0])
        calls = len(self.model.calls)
        self.assertEqual(self.step(48, actors, 0)[0], [])
        self.assertEqual(len(self.model.calls), calls)
        self.step(52, actors, 0)
        self.assertGreater(len(self.model.calls), calls)

    def test_commit_sends_the_far_units_and_keeps_the_reserve_nearest_home(self):
        actors = [YARD, *squad(2, 4, 24)]
        actions, view = self.step(48, actors, COMMIT, (HOLD, MARCH), (0, 8), keep=(0, 1, 0))
        self.assertEqual(self.commander.field, {3, 4, 5})
        self.assertEqual(orders_by_group(actions, view), {(V.ATTACK_MOVE, 17 * 96 + 78): [3, 4, 5]})
        op_feeds = self.model.calls[0][1]
        self.assertEqual((float(op_feeds["home_count"][0]), float(op_feeds["field_count"][0])), (4, 0))

    def test_recall_leaves_the_farthest_units_in_the_field(self):
        actors = [YARD, *squad(2, 4, 24)]
        self.step(48, actors, COMMIT, (HOLD, MARCH), (0, 8))
        self.step(96, actors, RECALL, (HOLD, MARCH), (0, 8), keep=(0, 0, 1))
        self.assertEqual(self.commander.field, {5})

    def test_reserves_receive_no_command_in_the_decision_that_splits_them(self):
        actors = [YARD, *squad(2, 4, 24)]
        actions, view = self.step(48, actors, COMMIT, (MARCH, MARCH), (9, 8), keep=(0, 1, 0))
        self.assertEqual(list(orders_by_group(actions, view).values()), [[3, 4, 5]])
        actions, view = self.step(96, actors, RECALL, (MARCH, MARCH), (9, 8), keep=(0, 0, 1))
        self.assertEqual(list(orders_by_group(actions, view).values()), [[2, 3, 4]])

    def test_impossible_transfers_are_masked(self):
        self.step(48, [YARD, *squad(2, 2, 24)], np.array([500, 0, 1000]))
        self.assertEqual(self.commander.field, set())
        self.assertEqual(int(self.model.calls[1][1]["operation"][0]), 0)

    def test_hold_moves_only_units_away_from_the_rally(self):
        actors = [YARD, actor(2, x=22, y=20), actor(3, x=40, y=20)]
        actions, view = self.step(48, actors, 0)
        self.assertEqual(orders_by_group(actions, view), {(V.ATTACK_MOVE, 17 * 96 + 18): [3]})

    def test_orders_repeat_only_for_new_targets_or_idle_stragglers(self):
        moving = [YARD, actor(2, x=40, idle=False), actor(3, x=41, idle=True)]
        self.step(48, moving, COMMIT, (HOLD, MARCH), (0, 8))
        actions, view = self.step(96, moving, 0, (HOLD, MARCH), (0, 8))
        self.assertEqual(list(orders_by_group(actions, view).values()), [[3]])
        actions, view = self.step(144, moving, 0, (HOLD, MARCH), (0, 9))
        self.assertEqual(list(orders_by_group(actions, view).values()), [[2, 3]])

    def test_no_army_units_need_no_inference(self):
        self.assertEqual(self.step(48, [YARD, actor(2, "harv")], COMMIT)[0], [])
        self.assertFalse(self.commander.field)


class FormationTest(unittest.TestCase):
    def split(self, members, enemies=(), weight=1.5, target=(80, 50)):
        view = View(frame(48, [*members, *enemies]))
        base = dict(type=V.ATTACK_MOVE, item=-1, select=list(range(len(members))), target_token=-1,
                    target_cell=(target[1] - 3) * 96 + target[0] - 2)
        parts = split(view, members, base, weight)
        return {view.own[row]["id"]: (a["target_cell"] % 96 + 2, a["target_cell"] // 96 + 3)
                for a in parts for row in a["select"]}

    def test_roles_spread_around_the_target(self):
        members = [actor(1, "3tnk", 30, 50), actor(2, "v2rl", 30, 50), *squad(3, 2, 30, 50), actor(5, "apc", 30, 50)]
        self.assertEqual(self.split(members), {1: (83, 50), 2: (76, 50), 3: (80, 49), 4: (80, 51), 5: (80, 50)})

    def test_visible_splash_weapons_widen_the_flanks(self):
        cells = self.split(squad(1, 2, 30, 50), [actor(9, "v2rl", 34, 50, own=False)])
        self.assertEqual(cells, {1: (80, 46), 2: (80, 54)})

    def test_short_or_solo_moves_keep_the_target(self):
        self.assertEqual(set(self.split(squad(1, 3, 77, 50)).values()), {(80, 50)})
        self.assertEqual(self.split([actor(1, "3tnk", 30, 50)]), {1: (80, 50)})


if __name__ == "__main__":
    unittest.main()
