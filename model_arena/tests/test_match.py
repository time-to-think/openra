import asyncio
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from model_arena import __main__ as arena
from model_arena.engine import DEFAULT_MAP, FOUR_CORNERS, MAPS, ROOT, SLOTS, engine_arguments, required_content
from model_arena.match import check_result, read_frame


UID = MAPS[DEFAULT_MAP]


def frames_and_result():
    frames = {slot: {"reason": "gameover", "tick": 34, "outcome": outcome}
              for slot, outcome in zip(SLOTS, ("win", "loss"))}
    players = [{"slot": slot, "botType": "external", "outcome": outcome}
               for slot, outcome in zip(SLOTS, ("won", "lost"))]
    result = {"endReason": "gameover", "worldTicks": 34, "players": players,
              "map": UID, "seed": 1}
    return frames, result


class ModelArenaTest(unittest.TestCase):
    def test_map_uids_resolve_to_training_fog_maps(self):
        self.assertEqual(DEFAULT_MAP, "economy-league-crossroads-fog")
        self.assertEqual(set(MAPS), {f"economy-league-{name}-fog" for name in ("crossroads", "basin", "ridge", "fork", "two-routes", "four-corners")})
        for name, uid in MAPS.items():
            with self.subTest(map=name):
                self.assertEqual(arena.resolve_map(name), (name, uid))
                self.assertEqual(arena.resolve_map(uid.upper()), (name, uid))
                rules = (ROOT / "mods" / "ra" / "maps" / name / "map.yaml").read_text(encoding="utf-8")
                for setting in ("FogCheckboxEnabled: True", "FogCheckboxLocked: True",
                                "ExploredMapCheckboxEnabled: False", "ExploredMapCheckboxLocked: True"):
                    self.assertIn(setting, rules)
        with self.assertRaisesRegex(ValueError, "Unknown arena map"):
            arena.resolve_map("economy-league-fork")

    def test_stage_only_required_game_assets(self):
        with TemporaryDirectory(prefix="OpenRA assets ") as tmp:
            source = Path(tmp) / "Original" / "ra"
            scratch = Path(tmp) / "Staged"
            required = required_content(ROOT)
            self.assertIn(Path("v2/allies.mix"), required)
            self.assertIn(Path("v2/cnc/desert.mix"), required)
            for name in required + [Path("v2/movies/optional.vqa")]:
                file = source / name
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_bytes(b"game content")
            stage = scratch / "Content" / "ra"
            arena.stage_content(ROOT, source / "v2", scratch)
            self.assertEqual((stage / required[0]).read_bytes(), b"game content")
            self.assertFalse((stage / "v2/movies").exists())

    def test_invalid_second_model_prevents_engine_start(self):
        policy = SimpleNamespace(make_controller=None)
        with patch.dict(sys.modules, {"model_arena.policy": policy}), \
                patch.object(arena, "load_submission", side_effect=[object(), ValueError("bad model B")]), \
                patch.object(arena, "engine_path") as engine, redirect_stderr(StringIO()) as errors:
            self.assertEqual(arena.main(["a.oramdl", "b.oramdl"]), 1)
        engine.assert_not_called()
        self.assertIn("bad model B", errors.getvalue())

    def test_side_swap_reports_each_submission_even_with_same_filename(self):
        models = [SimpleNamespace(sha256="a", architecture="G8"),
                  SimpleNamespace(sha256="b", architecture="U50")]
        created = []

        def make_controller(model, slot, seed):
            controller = object()
            created.append((model.sha256, slot, seed, controller))
            return controller

        async def play(engine, scratch, uid, seed, headless, controllers):
            self.assertEqual(tuple(controllers), SLOTS)
            self.assertTrue(headless)
            self.assertEqual(seed, 37)
            return frames_and_result()[1]

        policy = SimpleNamespace(make_controller=make_controller)
        with patch.dict(sys.modules, {"model_arena.policy": policy}), \
                patch.object(arena, "load_submission", side_effect=models), \
                patch.object(arena, "engine_path"), patch.object(arena, "stage_content"), \
                patch.object(arena, "play", play), redirect_stderr(StringIO()), redirect_stdout(StringIO()) as output:
            self.assertEqual(arena.main(["a/entry.oramdl", "b/entry.oramdl",
                                         "--seed", "37", "--headless", "--swap-sides"]), 0)
        results = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual([match["leg"] for match in results], [1, 2])
        self.assertEqual([[p["submission"] for p in match["players"]] for match in results],
                         [["A", "B"], ["B", "A"]])
        self.assertEqual([match["players"][0]["sha256"] for match in results], ["a", "b"])
        self.assertEqual([match["players"][0]["filename"] for match in results], ["entry.oramdl"] * 2)
        self.assertEqual([entry[:3] for entry in created],
                         [("a", "Multi0", 37), ("b", "Multi1", 37), ("b", "Multi0", 37), ("a", "Multi1", 37)])
        self.assertEqual(len({entry[3] for entry in created}), 4)

    def test_four_corners_diagonal_binds_only_the_opposite_policy_slots(self):
        model = SimpleNamespace(sha256="a", architecture="G8")
        slots = ("Multi0", "Multi2")
        play_results = []

        async def play(engine, scratch, uid, seed, headless, controllers):
            self.assertEqual(uid, MAPS[FOUR_CORNERS])
            self.assertEqual(tuple(controllers), slots)
            launch = engine_arguments(engine, scratch, scratch / "result.json", uid, seed, headless, slots)
            self.assertIn("Launch.Bots=Multi0:external,Multi2:external", launch)
            result = {"players": [dict(slot=slot, outcome="undecided") for slot in slots]}
            play_results.append(result)
            return result

        policy = SimpleNamespace(make_controller=lambda model, slot, seed: object())
        with patch.dict(sys.modules, {"model_arena.policy": policy}), \
                patch.object(arena, "load_submission", return_value=model), \
                patch.object(arena, "engine_path", return_value=ROOT), patch.object(arena, "stage_content"), \
                patch.object(arena, "play", side_effect=play), redirect_stderr(StringIO()), redirect_stdout(StringIO()):
            args = ["a.oramdl", "b.oramdl", "--pairing", "diagonal", "--swap-sides"]
            self.assertEqual(arena.main(args), 1)
            self.assertEqual(arena.main([*args, "--map", FOUR_CORNERS, "--headless"]), 0)
        self.assertEqual([[player["submission"] for player in match["players"]] for match in play_results],
                         [["A", "B"], ["B", "A"]])

    def test_native_result_requires_both_external_slots(self):
        frames, result = frames_and_result()
        self.assertEqual(check_result(result, frames, UID, 1), result)
        result["players"][0]["botType"] = "normal"
        with self.assertRaisesRegex(ValueError, "disagrees"):
            check_result(result, frames, UID, 1)

    def test_policy_frames_require_correct_slot_and_cadence(self):
        async def parse(frame, slot, last_tick):
            reader = asyncio.StreamReader()
            reader.feed_data(json.dumps(frame).encode() + b"\n")
            return await read_frame(reader, slot, last_tick)

        frame = {"slot": "Multi1", "version": 1, "episode": 1, "tick": 32, "kind": "observation"}
        self.assertEqual(asyncio.run(parse(frame, "Multi1", 16)), frame)
        with self.assertRaisesRegex(ValueError, "invalid policy frame header"):
            asyncio.run(parse(frame, "Multi0", 16))
        with self.assertRaisesRegex(ValueError, "invalid observation cadence"):
            asyncio.run(parse(frame, "Multi1", 0))


if __name__ == "__main__":
    unittest.main()
