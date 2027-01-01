"""Check that OPENRA_FAST_HEADLESS=1 leaves a Tokenplay match unchanged, and time both runs.

One model plays itself twice on the same map and seed, first without the flag and then with it. Each
match gets a new Python worker, engine process and support directory. Needs psutil in addition to
model_arena/requirements-onnx.txt. A file named PAUSED in the output directory or any parent stops the run.
"""

import argparse
import asyncio
from collections import Counter
from contextlib import suppress
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from unittest.mock import patch

from . import match
from .engine import DEFAULT_MAP, SLOTS, TOKENPLAY, engine_path, public_spawns, resolve_map, stage_content


WALL_CLOCK = ("wallSeconds", "serverWaitSeconds", "ticksPerSecond")
LOAD_LIMIT = 80
LOGICAL_CPUS = 10
LEGS = ("default", "fast")


class TimedModel:
    """Count and time the network evaluations of one seat."""

    def __init__(self, model, clock=time.perf_counter):
        self.model, self.clock = model, clock
        self.metadata, self.sha256 = model.metadata, model.sha256
        self.seconds, self.calls = 0.0, 0

    def run(self, names, feeds):
        started = self.clock()
        try:
            return self.model.run(names, feeds)
        finally:
            self.seconds += self.clock() - started
            self.calls += 1


class Recorder:
    """Hash the order stream of one seat and time its controller."""

    def __init__(self, controller, clock=time.perf_counter):
        self.controller, self.clock = controller, clock
        self.first, self.seconds = None, 0.0
        self.decisions = self.count = 0
        self.digest, self.reasons = hashlib.sha256(), Counter()

    def orders(self, frame):
        started = self.clock()
        if self.first is None:
            self.first = started
        orders = self.controller.orders(frame)
        self.seconds += self.clock() - started
        self.decisions += 1
        self.count += len(orders)
        line = json.dumps([frame["tick"], orders], sort_keys=True, separators=(",", ":"), allow_nan=False)
        self.digest.update(line.encode() + b"\n")
        self.end(frame)
        return orders

    def end(self, frame):
        self.reasons.update(item["reason"] for item in frame["rejectedOrders"])

    def summary(self):
        return {"decisions": self.decisions, "orders": self.count, "ordersSha256": self.digest.hexdigest(),
                "rejected": self.reasons.total(), "rejectedReasons": dict(sorted(self.reasons.items()))}


def breakdown(started, ended, recorders, inference):
    """Split a match; remaining covers simulation, observations, transport, parsing and shutdown."""
    total = ended - started
    startup = min(recorder.first for recorder in recorders) - started
    policy = sum(recorder.seconds for recorder in recorders)
    return {"total": total, "startup": startup, "inference": inference,
            "policyHost": policy - inference, "remaining": total - startup - policy}


def differences(first, second):
    """Name the match facts that differ, ignoring wall-clock measurements."""
    def facts(leg):
        result = {f"result.{key}": value for key, value in leg["result"].items() if key not in WALL_CLOCK}
        return {**result, **{key: leg[key] for key in ("modelSha256", "damageSha256", "slots")}}

    left, right = facts(first), facts(second)
    return sorted(key for key in left.keys() | right.keys() if left.get(key) != right.get(key))


def leg_environment(parent, fast, labels):
    env = {key: value for key, value in parent.items() if not key.upper().startswith("OPENRA_")}
    if fast:
        env["OPENRA_FAST_HEADLESS"] = "1"
    if labels:
        env.update(OPENRA_DAMAGE_AUDIT="1", OPENRA_STRUCTURE_LABELS=str(labels))
    return env


def engine_timers(text):
    """Return top-level perf.log timers in milliseconds and the number of map packages examined."""
    timers, maps, group = Counter(), 0, None
    for line in text.splitlines():
        timed = re.match(r"\s*(\d+) ms (.*)", line)
        name = timed[2] if timed else line.strip()
        if name.startswith("|"):
            maps += bool(timed) and group == "LoadMaps" and not name.startswith("|   |")
        elif not timed:
            group = name
        elif not name.startswith("["):
            timers[group if name.startswith("-") else name] += float(timed[1])
            group = None
    return dict(timers), maps


def damage_summary(text):
    rows = [json.loads(line) for line in text.splitlines()]
    damage = Counter()
    for row in rows:
        damage[f"{row['attacker']}->{row['victim']}"] += row["damage"]
    return {"events": len(rows), "kills": sum(row["killed"] for row in rows),
            "unnamedWeapons": sum(not row["weapon"] for row in rows), "damage": dict(damage)}


def check_damage(summary):
    for attacker, victim in (SLOTS, SLOTS[::-1]):
        if summary["damage"].get(f"{attacker}->{victim}", 0) <= 0:
            raise ValueError(f"The damage audit has no damage from {attacker} to {victim}")


def load_summary(samples):
    summary = {}
    for key in samples[0] if samples else ():
        values = [sample[key] for sample in samples if sample[key] is not None]
        if values:
            summary[key] = {"average": round(sum(values) / len(values), 1), "maximum": max(values),
                            "samples": len(values), "over80": sum(value > LOAD_LIMIT for value in values)}
    return summary


def check_paused(output):
    for directory in (output, *output.parents):
        if (directory / "PAUSED").exists():
            raise ValueError(f"PAUSED marker in {directory}")


def system_load():
    import psutil

    load = {"cpu": psutil.cpu_percent(), "ram": psutil.virtual_memory().percent, "gpu": None, "vram": None}
    with suppress(OSError, ValueError, subprocess.SubprocessError):
        text = subprocess.run(
            ["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total", "--format=csv,noheader,nounits"],
            check=True, capture_output=True, text=True, timeout=10).stdout
        gpu, used, total = map(float, text.splitlines()[0].split(","))
        load.update(gpu=gpu, vram=round(100 * used / total, 1))
    return load


def check_capacity():
    """Refuse to start beside another engine or on a busy machine."""
    import psutil

    for process in psutil.process_iter(["pid", "cmdline"]):
        if any(Path(part).name.lower() in ("openra.dll", "openra.exe") for part in process.info["cmdline"] or ()):
            raise ValueError(f"OpenRA is already running as process {process.info['pid']}")
    psutil.cpu_percent()
    samples = []
    for _ in range(5):
        time.sleep(1)
        samples.append(system_load())
    summary = load_summary(samples)
    busy = [key for key, value in summary.items() if value["average"] > LOAD_LIMIT]
    if busy:
        raise ValueError(f"The machine is above {LOAD_LIMIT}% load: {', '.join(busy)}")
    return summary


def limit_resources():
    """Lower this process's priority and CPU share. Child processes inherit both."""
    import psutil

    process = psutil.Process()
    process.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS if os.name == "nt" else 10)
    if hasattr(process, "cpu_affinity"):
        process.cpu_affinity(process.cpu_affinity()[-LOGICAL_CPUS:])


def run_match(engine, content, model_path, map_name, seed, fast, audit, output, scratch):
    """Play one match in the current process and write its record."""
    from .tokenplay.controller import make_controller
    from .tokenplay.loader import load_model

    labels = scratch / "labels.jsonl" if audit else None
    env = leg_environment(os.environ, fast, labels)
    os.environ.clear()
    os.environ.update(env)
    started = time.perf_counter()
    models = {slot: TimedModel(load_model(model_path)) for slot in SLOTS}
    loaded = time.perf_counter()
    stage_content(engine, content, scratch)
    spawns = public_spawns(engine, map_name)
    recorders = {slot: Recorder(make_controller(models[slot], slot, seed, spawns=spawns)) for slot in SLOTS}
    check_result = match.check_result

    def check_and_record(result, frames, *args):
        # Rejections of the last action only arrive in the end frames, which play() does not return.
        for slot, frame in frames.items():
            recorders[slot].end(frame)
        return check_result(result, frames, *args)

    began = time.perf_counter()
    try:
        with patch.object(match, "check_result", check_and_record):
            result = asyncio.run(match.play(
                engine, scratch, resolve_map(map_name)[1], seed, True, recorders, tokens=True))
        ended = time.perf_counter()
    finally:
        for path in (scratch / "engine.log", *scratch.glob("Logs/*.log"), *scratch.glob("labels.jsonl*")):
            if path.is_file():
                shutil.copyfile(path, output / path.name)
    inference = sum(model.seconds for model in models.values())
    timers, maps = engine_timers((output / "perf.log").read_text(encoding="utf-8"))
    record = {
        "result": result, "modelSha256": models[SLOTS[0]].sha256, "damageSha256": None,
        "slots": {slot: recorder.summary() for slot, recorder in recorders.items()},
        "seconds": {"modelLoad": loaded - started, "contentStaging": began - loaded,
                    **breakdown(began, ended, recorders.values(), inference)},
        "inferenceCalls": sum(model.calls for model in models.values()),
        "engineTimersMs": timers, "mapPackagesExamined": maps,
    }
    if audit:
        damage = (output / "labels.jsonl.damage.jsonl").read_bytes()
        record.update(damageSha256=hashlib.sha256(damage).hexdigest(), damage=damage_summary(damage.decode()))
    (output / "match.json").write_text(json.dumps(record, indent=2), encoding="utf-8")


def worker(*args, output, **options):
    try:
        run_match(*args, output=output, **options)
    except Exception:
        (output / "error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        raise SystemExit(1) from None


def run_leg(args, engine, name, output):
    """Run one match in a fresh process while sampling load, and stop it if PAUSED appears."""
    import psutil

    check_paused(output)
    before = check_capacity()
    directory = output / name
    directory.mkdir()
    samples, usage, settings = [], {}, {}
    with tempfile.TemporaryDirectory(prefix="openra-bench-", ignore_cleanup_errors=True) as scratch:
        process = multiprocessing.get_context("spawn").Process(target=worker, args=(
            engine, args.content, args.model, args.map, args.seed, name == "fast", args.damage_audit,
        ), kwargs={"output": directory, "scratch": Path(scratch).resolve()})
        started = time.perf_counter()
        process.start()
        tree = []
        try:
            while process.is_alive():
                check_paused(output)
                samples.append(system_load())
                with suppress(psutil.Error):
                    root = psutil.Process(process.pid)
                    tree = [root, *root.children(recursive=True)]
                for member in tree:
                    with suppress(psutil.Error):
                        role = "engine" if member.name().lower().startswith("dotnet") else "policy"
                        times = member.cpu_times()
                        usage[member.pid] = {"role": role, "cpuSeconds": times.user + times.system,
                                             "peakRssMb": max(member.memory_info().rss // 2**20,
                                                              usage.get(member.pid, {}).get("peakRssMb", 0))}
                        if role == "engine":
                            settings = {"priority": int(member.nice())}
                            if hasattr(member, "cpu_affinity"):
                                settings["logicalCpus"] = len(member.cpu_affinity())
                process.join(1)
            elapsed = time.perf_counter() - started
        finally:
            if process.is_alive():
                for member in reversed(tree):
                    with suppress(psutil.Error):
                        member.kill()
                process.kill()
                process.join()
    if process.exitcode:
        raise ValueError(f"The {name} match failed. See {directory}")
    record = json.loads((directory / "match.json").read_text(encoding="utf-8"))
    record.update(processSeconds=elapsed, matchesPerHour=3600 / elapsed, loadBefore=before, engineProcess=settings,
                  ticksPerSecond=record["result"]["worldTicks"] / record["seconds"]["total"],
                  load=load_summary(samples), processes=list(usage.values()))
    (directory / "match.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    return record


def warm_file_cache(engine):
    """Read engine files once so that the first match does not pay for a cold disk cache."""
    for directory in ("bin", "mods"):
        for path in (engine / directory).rglob("*"):
            if path.is_file():
                path.read_bytes()


def run(args):
    args.map, uid = resolve_map(args.map)
    args.model = args.model.expanduser().resolve()
    engine, output = engine_path(args.engine), args.output.expanduser().resolve()
    check_paused(output)
    output.mkdir(parents=True)
    limit_resources()
    warm_file_cache(engine)
    legs = {name: run_leg(args, engine, name, output) for name in LEGS}
    changed = differences(*legs.values())
    report = {
        "equivalent": not changed, "differences": changed, "map": args.map, "mapUid": uid, "seed": args.seed,
        "tickLimit": TOKENPLAY.ticks, "interval": TOKENPLAY.interval,
        "engineSha256": {name: hashlib.sha256((engine / "bin" / name).read_bytes()).hexdigest()
                         for name in ("OpenRA.Game.dll", "OpenRA.Mods.Common.dll")},
        "legs": legs,
    }
    (output / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    if args.damage_audit:
        for leg in legs.values():
            check_damage(leg["damage"])
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m model_arena.bench_headless", description=__doc__)
    parser.add_argument("model", type=Path, help="Tokenplay .onnx file for both seats")
    parser.add_argument("--output", type=Path, required=True, help="new directory for the report and logs")
    parser.add_argument("--map", default=DEFAULT_MAP, help="arena map name or UID")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--engine", type=Path, help="path to a built OpenRA checkout")
    parser.add_argument("--content", type=Path, help="path to installed Red Alert Content/ra")
    parser.add_argument("--damage-audit", action="store_true", help="also record and compare damage events")
    try:
        report = run(parser.parse_args(argv))
    except (ImportError, OSError, ValueError) as exc:
        print(f"Headless bench: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2))
    return 0 if report["equivalent"] else 1


if __name__ == "__main__":
    sys.exit(main())
