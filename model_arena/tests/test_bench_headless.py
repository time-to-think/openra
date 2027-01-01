import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from model_arena import bench_headless as bench


PERF_LOG = """\
    12 ms SpriteFonts
          LoadMaps
     3 ms |   arena-a
          |   arena-b
     1 ms |   |   Map
     4 ms |   -----------------------------------------------
    90 ms --------------------------------------------------
    25 ms [7] Activity: harv
     5 ms NewWorld
     6 ms NewWorld
"""


def leg(**changes):
    result = {
        "map": "uid", "seed": 1, "endReason": "timeout", "worldTicks": 28800, "syncHash": 7,
        "wallSeconds": 9.0, "serverWaitSeconds": 1.0, "ticksPerSecond": 3200.0,
        "players": [{"slot": "Multi0", "outcome": "undecided"}],
    }
    record = {
        "result": result, "modelSha256": "m", "damageSha256": None,
        "slots": {"Multi0": {"orders": 4, "ordersSha256": "o", "rejected": 1}},
    }
    result.update({key: value for key, value in changes.items() if key in result})
    record.update({key: value for key, value in changes.items() if key in record})
    return record


class FakeClock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


class BenchHeadlessTest(unittest.TestCase):
    def test_recorder_hashes_every_decision_and_times_the_controller(self):
        clock = FakeClock()
        answers = iter([[{"actor": 1, "action": "stop"}], []])

        def orders(frame):
            clock.now += 0.5
            return next(answers)

        recorder = bench.Recorder(SimpleNamespace(orders=orders), clock)
        self.assertEqual(recorder.orders({"tick": 4, "rejectedOrders": []}), [{"actor": 1, "action": "stop"}])
        clock.now += 2
        recorder.orders({"tick": 8, "rejectedOrders": [{"index": 0, "reason": "invalid-actor"}]})
        recorder.end({"rejectedOrders": [{"index": 1, "reason": "invalid-actor"}, {"index": 2, "reason": "invalid-cell"}]})

        lines = b'[4,[{"action":"stop","actor":1}]]\n[8,[]]\n'
        self.assertEqual(recorder.summary(), {
            "decisions": 2, "orders": 1, "ordersSha256": hashlib.sha256(lines).hexdigest(),
            "rejected": 3, "rejectedReasons": {"invalid-actor": 2, "invalid-cell": 1},
        })
        self.assertEqual((recorder.first, recorder.seconds), (100.0, 1.0))

    def test_order_hash_covers_ticks_without_orders(self):
        digests = []
        for tick in (4, 8):
            recorder = bench.Recorder(SimpleNamespace(orders=lambda frame: []))
            recorder.orders({"tick": tick, "rejectedOrders": []})
            digests.append(recorder.summary()["ordersSha256"])
        self.assertNotEqual(*digests)

    def test_model_timer_forwards_inference(self):
        clock = FakeClock()

        def run(names, feeds):
            clock.now += 0.25
            return names, feeds

        model = bench.TimedModel(SimpleNamespace(run=run, metadata={"weights": "[]"}, sha256="m"), clock)
        self.assertEqual(model.run(["a"], {"b": 1}), (["a"], {"b": 1}))
        self.assertEqual((model.seconds, model.calls, model.metadata, model.sha256), (0.25, 1, {"weights": "[]"}, "m"))

    def test_comparison_ignores_only_wall_clock_fields(self):
        self.assertEqual(bench.differences(leg(), leg(wallSeconds=1.0, serverWaitSeconds=0.0, ticksPerSecond=9.0)), [])
        for change in (
            {"syncHash": 8}, {"worldTicks": 28796}, {"endReason": "gameover"}, {"modelSha256": "x"},
            {"damageSha256": "d"}, {"players": []},
            {"slots": {"Multi0": {"orders": 4, "ordersSha256": "x", "rejected": 1}}},
            {"slots": {"Multi0": {"orders": 4, "ordersSha256": "o", "rejected": 2}}},
        ):
            with self.subTest(change=change):
                self.assertEqual(len(bench.differences(leg(), leg(**change))), 1)

    def test_environment_differs_only_by_the_fast_flag(self):
        parent = {"PATH": "p", "OPENRA_FAST_HEADLESS": "1", "openra_policy_port": "4", "OPENRA_DAMAGE_AUDIT": "1"}
        baseline = bench.leg_environment(parent, False, None)
        fast = bench.leg_environment(parent, True, None)
        self.assertEqual(baseline, {"PATH": "p"})
        self.assertEqual(fast, {"PATH": "p", "OPENRA_FAST_HEADLESS": "1"})
        labels = Path("labels.jsonl")
        self.assertEqual(bench.leg_environment(parent, False, labels),
                         {"PATH": "p", "OPENRA_DAMAGE_AUDIT": "1", "OPENRA_STRUCTURE_LABELS": str(labels)})

    def test_perf_log_reports_map_loading_and_sums_repeated_timers(self):
        self.assertEqual(bench.engine_timers(PERF_LOG),
                         ({"SpriteFonts": 12.0, "LoadMaps": 90.0, "NewWorld": 11.0}, 2))

    def test_time_breakdown_covers_the_whole_match(self):
        recorders = [SimpleNamespace(first=13.0, seconds=4.0), SimpleNamespace(first=12.0, seconds=3.0)]
        self.assertEqual(bench.breakdown(10.0, 30.0, recorders, 5.0), {
            "total": 20.0, "startup": 2.0, "inference": 5.0, "policyHost": 2.0, "remaining": 11.0})

    def test_damage_summary_needs_both_sides(self):
        rows = [
            {"attacker": "Multi0", "victim": "Multi1", "weapon": "90mm", "damage": 5, "killed": False},
            {"attacker": "Multi1", "victim": "Multi0", "weapon": "", "damage": 7, "killed": True},
            {"attacker": "", "victim": "Multi0", "weapon": "", "damage": 2, "killed": False},
        ]
        text = "".join(json.dumps(row) + "\n" for row in rows)
        self.assertEqual(bench.damage_summary(text), {
            "events": 3, "kills": 1, "unnamedWeapons": 2,
            "damage": {"Multi0->Multi1": 5, "Multi1->Multi0": 7, "->Multi0": 2}})
        bench.check_damage(bench.damage_summary(text))
        with self.assertRaisesRegex(ValueError, "Multi1"):
            bench.check_damage(bench.damage_summary(json.dumps(rows[0]) + "\n"))

    def test_load_summary_reports_average_maximum_and_excess(self):
        samples = [{"cpu": 50, "gpu": None}, {"cpu": 90, "gpu": 10}]
        self.assertEqual(bench.load_summary(samples), {
            "cpu": {"average": 70.0, "maximum": 90, "samples": 2, "over80": 1},
            "gpu": {"average": 10.0, "maximum": 10, "samples": 1, "over80": 0}})

    def test_paused_marker_in_any_parent_stops_the_run(self):
        with TemporaryDirectory() as directory:
            output = Path(directory, "probe", "pair")
            bench.check_paused(output)
            Path(directory, "PAUSED").touch()
            with self.assertRaisesRegex(ValueError, "PAUSED"):
                bench.check_paused(output)


if __name__ == "__main__":
    unittest.main()
