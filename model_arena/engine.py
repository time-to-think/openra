"""Locate a built engine and stage the required Red Alert assets."""

import os
from pathlib import Path
import re
import shutil
import sys
from typing import NamedTuple


FOUR_CORNERS = "economy-league-four-corners-fog"
MAPS = {
    "economy-league-crossroads-fog": "eb6ddcfc8d1aaafd6b9e1669648e2b70489e2c7d",
    "economy-league-basin-fog": "7238c1bc2798c2d5a1b29acd647637b5d7e7a131",
    "economy-league-ridge-fog": "eec14e40a7ae38c9b8f9752213257f6c0a57c319",
    "economy-league-fork-fog": "f20376e9540257a03795d6496191ec0b1bfa29da",
    FOUR_CORNERS: "849bd948f4c269ade4ae21e9046f331688d77ca4",
    "economy-league-two-routes-fog": "79b1a55ba46bad11ab99a988ec524d44e69ff118",
}
DEFAULT_MAP = next(iter(MAPS))
ROOT = Path(__file__).resolve().parents[1]
CONTENT = Path("Content", "ra")
CONTENT_REFERENCE = "^SupportDir|Content/ra/"
SLOTS = ("Multi0", "Multi1")
INTERVAL = 16
TICK_CAP = 9600


class Limits(NamedTuple):
    interval: int
    ticks: int
    orders: int
    timeout_seconds: int


STANDARD = Limits(INTERVAL, TICK_CAP, 64, 20 * 60)
TOKENPLAY = Limits(4, 28800, 512, 60 * 60)


def public_spawns(engine, map_name):
    from .tokenplay.spawns import map_spawns

    if map_name not in MAPS:
        raise ValueError("Expected a registered arena map")
    path = engine / "mods" / "ra" / "maps" / map_name / "map.yaml"
    return map_spawns(path.read_text(encoding="utf-8-sig"))


def resolve_map(value):
    if value in MAPS:
        return value, MAPS[value]
    for name, uid in MAPS.items():
        if value.lower() == uid:
            return name, uid
    raise ValueError(f"Unknown arena map {value!r}. Choose {' or '.join(MAPS)}, or its UID.")


def engine_path(path):
    engine = (path or ROOT).expanduser().resolve()
    if not (engine / "bin" / "OpenRA.dll").is_file():
        raise ValueError(f"No bin/OpenRA.dll in {engine}. Build the engine using INSTALL.md.")
    if not shutil.which("dotnet"):
        raise ValueError("The dotnet command is missing. Install the .NET SDK listed in INSTALL.md.")
    return engine


def required_content(engine):
    manifest = engine / "mods" / "ra-content" / "mod.yaml"
    packages = re.split(r"(?m)^\t\tContentPackage@[^\n]*\n", manifest.read_text(encoding="utf-8"))
    paths = []
    for package in packages[1:]:
        if not re.search(r"(?m)^\t{3}Required: true$", package):
            continue
        files = re.search(r"(?m)^\t{3}TestFiles: (.+)$", package)
        if files is None:
            raise ValueError(f"Required package has no TestFiles in {manifest}")
        for item in files[1].split(","):
            item = item.strip()
            if not item.startswith(CONTENT_REFERENCE):
                raise ValueError(f"Unexpected Red Alert asset path {item!r}")
            path = Path(item[len(CONTENT_REFERENCE):])
            if not path.parts or path.anchor or ".." in path.parts:
                raise ValueError(f"Invalid Red Alert asset path {item!r}")
            paths.append(path)
    if not paths:
        raise ValueError(f"No required Red Alert asset packages found in {manifest}")
    return paths


def content_paths(engine):
    home = Path.home()
    yield engine / "Support" / CONTENT
    if sys.platform == "win32":
        roaming = Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming")
        yield roaming / "OpenRA" / CONTENT
        yield home / "Documents" / "OpenRA" / CONTENT
    elif sys.platform == "darwin":
        yield home / "Library" / "Application Support" / "OpenRA" / CONTENT
    else:
        config = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")
        yield config / "openra" / CONTENT
        yield home / ".openra" / CONTENT


def stage_content(engine, explicit, scratch):
    required = required_content(engine)
    if explicit is None:
        candidates = tuple(content_paths(engine))
    else:
        path = explicit.expanduser().absolute()
        candidates = (path.parent if path.name.casefold() == "v2" else path,)
    for candidate in candidates:
        if all((candidate / name).is_file() for name in required):
            for name in required:
                destination = scratch / CONTENT / name
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(candidate / name, destination)
            return
    searched = ", ".join(str(candidate) for candidate in candidates)
    raise ValueError(
        "Required Red Alert assets are missing. Install them through the game or pass "
        f"--content to the installed Content/ra folder. Checked {searched}."
    )


def engine_arguments(engine, scratch, result_path, map_uid, seed, headless, slots=SLOTS, limits=STANDARD):
    bots = ",".join(f"{slot}:external" for slot in slots)
    args = [
        "dotnet", str(engine / "bin" / "OpenRA.dll"), "Game.Mod=ra",
        f"Engine.EngineDir={engine}", f"Engine.SupportDir={scratch}", f"Launch.Map={map_uid}",
        f"Launch.Bots={bots}", "Launch.Spectate=true",
        f"Launch.Seed={seed}", f"Launch.MaxTicks={limits.ticks}", f"Launch.ResultFile={result_path}",
        "Sound.Mute=true", "Game.FetchNews=false",
    ]
    if headless:
        return [*args, "Game.Platform=Null", "Launch.Unthrottled=true"]
    return [*args, "Graphics.Mode=Windowed", "Graphics.WindowedSize=1280,800",
            "Launch.SpectatorControls=true"]
