"""Play two pretrained models against each other in OpenRA."""

import argparse
import asyncio
import json
from pathlib import Path
import secrets
import sys
import tempfile

from .engine import DEFAULT_MAP, FOUR_CORNERS, MAPS, SLOTS, engine_path, public_spawns, resolve_map, stage_content
from .match import OUTCOMES, play


def seed_value(value):
    try:
        seed = int(value)
        if -(2**31) <= seed < 2**31:
            return seed
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("use a signed 32-bit integer")


def arguments(argv):
    parser = argparse.ArgumentParser(prog="python -m model_arena", description=__doc__)
    parser.add_argument("model_a", type=Path, metavar="MODEL_A", help="path to an .oramdl or .onnx submission")
    parser.add_argument("model_b", type=Path, metavar="MODEL_B", help="path to an .oramdl or .onnx submission")
    parser.add_argument(
        "--map",
        help=f"training map name ({', '.join(MAPS)}) or UID (default: {DEFAULT_MAP})",
    )
    parser.add_argument("--pairing", choices=("adjacent", "diagonal"),
                        help="four-corner start pairing (default: adjacent)")
    parser.add_argument("--profile", choices=("arena", "tokenplay"), default="arena",
                        help="shared submission contract for both players (default: arena)")
    parser.add_argument("--seed", type=seed_value, default=1, help="match seed (default: 1)")
    parser.add_argument("--headless", action="store_true", help="run without a window and unthrottle the match")
    parser.add_argument("--swap-sides", action="store_true", help="play a second match with the same seed and reversed seats")
    parser.add_argument("--engine", type=Path, help="path to a compatible built OpenRA checkout")
    parser.add_argument("--content", type=Path, help="path to installed Red Alert Content/ra or Content/ra/v2")
    parser.add_argument("--duel-dir", type=Path, help="trusted host four-start map directory")
    parser.add_argument("--duel-uid", help="expected UID of the host map")
    parser.add_argument("--slots", type=int, choices=range(4), nargs=2, help="ordered seats; random if omitted")
    parser.add_argument("--contracts", nargs=2, choices=("rules", "neural"), help="duel contracts for A and B")
    args = parser.parse_args(argv)
    if args.duel_dir is not None:
        if args.profile != "tokenplay" or not args.duel_uid or args.map or args.pairing:
            parser.error("--duel-dir requires --profile tokenplay and --duel-uid instead of --map or --pairing")
        if args.slots and args.slots[0] == args.slots[1]:
            parser.error("select two different slots")
        args.slots = args.slots or secrets.SystemRandom().sample(range(4), 2)
    elif args.duel_uid is not None or args.slots or args.contracts:
        parser.error("duel options require --duel-dir")
    args.map = args.map or DEFAULT_MAP
    args.pairing = args.pairing or "adjacent"
    args.contracts = args.contracts or ("neural", "neural")
    return args


def load_submission(path):
    from .weights import load_model

    try:
        return load_model(path)
    except (OSError, ValueError) as exc:
        raise ValueError(f"{path}: {exc}") from exc


def run(args):
    paths = (args.model_a, args.model_b)
    if args.profile == "tokenplay":
        try:
            from .tokenplay.controller import make_controller
            from .tokenplay.loader import load_model
        except ImportError as exc:
            raise ValueError(f"Tokenplay needs model_arena/requirements-onnx.txt: {exc}") from exc
        loaders = {"neural": load_model}
        if args.duel_dir:
            from .duel_map import stage_duel_map
            from .tokenplay.blind import BlindController
            if "rules" in args.contracts:
                from .tokenplay.rules import load_model as load_rules
                loaders["rules"] = load_rules
        models = tuple(loaders[kind](path) for kind, path in zip(args.contracts, paths, strict=True))
    else:
        from .policy import make_controller
        models = tuple(load_submission(path) for path in paths)
    map_name, map_uid = resolve_map(args.map)
    if args.pairing == "diagonal" and map_name != FOUR_CORNERS:
        raise ValueError("Diagonal pairing requires the Four Corners map")
    slots = ("Multi0", "Multi2") if args.pairing == "diagonal" else SLOTS
    engine = engine_path(args.engine)
    inputs = {}
    if args.duel_dir:
        map_name, map_uid = args.duel_dir.name, args.duel_uid
    elif args.profile == "tokenplay":
        inputs["spawns"] = public_spawns(engine, map_name)
    assignments = [(0, 1), (1, 0)] if args.swap_sides else [(0, 1)]
    with tempfile.TemporaryDirectory(prefix="openra-model-arena-") as directory:
        for leg, assignment in enumerate(assignments, start=1):
            scratch = Path(directory, str(leg)).resolve()
            stage_content(engine, args.content, scratch)
            if args.duel_dir:
                slots, inputs["spawns"] = stage_duel_map(args.duel_dir, scratch, map_uid, tuple(args.slots))
            indices = dict(zip(slots, assignment))
            controllers = {
                slot: make_controller(models[index], slot, args.seed, **inputs)
                for slot, index in indices.items()
            }
            if args.duel_dir:
                controllers = {slot: BlindController(ctrl) for slot, ctrl in controllers.items()}
            seats = {
                slot: {
                    "submission": ("A", "B")[index], "filename": paths[index].name,
                    "sha256": models[index].sha256, "architecture": models[index].architecture,
                }
                for slot, index in indices.items()
            }
            players = ", ".join(f"{slot}={seat['filename']!r}" for slot, seat in seats.items())
            print(f"Leg {leg}, {map_name}, seed {args.seed}, {players}", file=sys.stderr)
            options = {"tokens": True} if args.profile == "tokenplay" else {}
            if args.duel_dir:
                options["blind"] = True
            result = asyncio.run(play(engine, scratch, map_uid, args.seed, args.headless, controllers, **options))
            result.update(leg=leg, mapName=map_name)
            for player in result["players"]:
                player.update(seats[player["slot"]], result=OUTCOMES[player["outcome"]])
            print(json.dumps(result, ensure_ascii=True, allow_nan=False), flush=True)


def main(argv=None):
    args = arguments(argv)
    try:
        run(args)
    except KeyboardInterrupt:
        print("Model arena interrupted.", file=sys.stderr)
        return 130
    except (OSError, ValueError) as exc:
        print(f"Model arena: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
