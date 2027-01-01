"""Stage an existing four-player map for a one-on-one match between any two of its seats."""

import hashlib
from pathlib import Path
import re


# The user map folder of mods/ra/mod.yaml. Development builds keep the version placeholder in the path.
USER_MAPS = Path("maps", "ra", "{DEV_VERSION}")
FILES = ("map.bin", "map.ftl", "map.png", "map.yaml")
SEATS = tuple(f"Multi{index}" for index in range(4))
FOG = {"FogCheckboxEnabled": "true", "FogCheckboxLocked": "true",
       "ExploredMapCheckboxEnabled": "false", "ExploredMapCheckboxLocked": "true"}


def read_tree(text):
    """Read tab-indented MiniYaml as ``{key: (value, children)}``."""
    levels = [{}]
    for number, line in enumerate(text.split("\n"), start=1):
        content = line.split("#", 1)[0].rstrip()
        if not content:
            continue
        name = content.lstrip("\t")
        depth = len(content) - len(name)
        key, _, value = name.partition(":")
        if name[0].isspace() or depth >= len(levels) or key in levels[depth]:
            raise ValueError(f"Unsupported map.yaml line {number}")
        children = {}
        levels[depth][key] = (value.strip(), children)
        levels[depth + 1:] = [children]
    return levels[0]


def duel_spawns(text):
    """Return the four seat homes of ``map.yaml``, or raise if a pair of seats cannot play a fair duel."""
    tree = read_tree(text)

    def section(*keys):
        value, children = "", tree
        for key in keys:
            value, children = children.get(key, ("", {}))
        return value, children

    players = {key: {name: value for name, (value, _) in fields.items()}
               for key, (_, fields) in section("Players")[1].items()}
    playable = {key for key, fields in players.items() if fields.get("Playable", "False").lower() != "false"}
    if playable != {f"PlayerReference@{seat}" for seat in SEATS}:
        raise ValueError("The playable seats must be Multi0 to Multi3")
    homes = []
    for seat in SEATS:
        fields = players[f"PlayerReference@{seat}"]
        if fields.get("Name") != seat:
            raise ValueError(f"{seat} must be named after its seat")
        if fields.get("Faction") != "soviet" or fields.get("LockFaction", "").lower() != "true":
            raise ValueError(f"{seat} must be locked to the Soviet faction")
        if fields.get("Required", "False").lower() != "false":
            raise ValueError(f"{seat} cannot stay empty")
        if not set(SEATS) - {seat} <= set(re.split(r", *", fields.get("Enemies", ""))):
            raise ValueError(f"{seat} must be an enemy of every other seat")
        homes.append(re.fullmatch(r"(\d+), *(\d+)", fields.get("HomeLocation", "")))

    if section("Rules")[0]:
        raise ValueError("The map rules must be written in map.yaml")
    world = section("Rules", "World")[1]
    # With starting locations the engine would draw spawns at random instead of using the homes.
    if ("-MapStartingLocations" not in world or None in homes
            or any(kind == "mpspawn" for kind, _ in section("Actors")[1].values())):
        raise ValueError("Every seat must start at a fixed home")
    spawns = [(int(home[1]), int(home[2])) for home in homes]
    left, top, width, height = map(int, section("Bounds")[0].split(","))
    if len(set(spawns)) != len(SEATS) or not all(
            left <= x < left + width and top <= y < top + height for x, y in spawns):
        raise ValueError("Seat homes must be different cells inside the map bounds")
    # This trait removes the bases of the two seats that nobody plays.
    if "SlotMapActors" not in world:
        raise ValueError("The map must support empty seats with SlotMapActors")
    shroud = section("Rules", "Player", "Shroud")[1]
    if any(shroud.get(name, ("",))[0].lower() != value for name, value in FOG.items()):
        raise ValueError("The map must lock fog on and the explored map off")
    return spawns


def stage_duel_map(directory, scratch, uid, pair):
    """Copy a host-chosen map folder into the support directory ``scratch`` for one match.

    ``pair`` holds two different seat indices in submission order. Returns their slots in that order
    and the spawns of all four seats by index. The spawns are public map data: give every policy the
    whole list, and never the pair, because it tells where the opponent starts.
    """
    if (not isinstance(pair, (tuple, list)) or len(pair) != 2 or pair[0] == pair[1]
            or any(type(index) is not int or not 0 <= index < len(SEATS) for index in pair)):
        raise ValueError("The seat pair must be two different integers from 0 to 3")
    directory = Path(directory)
    if sorted(path.name for path in directory.iterdir()) != list(FILES):
        raise ValueError(f"The map folder must contain exactly {', '.join(FILES)}")
    files = {name: (directory / name).read_bytes() for name in FILES}
    # Map.ComputeUID hashes these files in name order. It leaves out map.ftl, which only holds texts.
    digest = hashlib.sha1(files["map.bin"] + files["map.png"] + files["map.yaml"]).hexdigest()
    if digest != uid:
        raise ValueError(f"The map folder has UID {digest}, not the requested one")
    spawns = duel_spawns(files["map.yaml"].decode("utf-8-sig"))
    target = Path(scratch) / USER_MAPS / uid
    target.mkdir(parents=True)
    for name, data in files.items():
        (target / name).write_bytes(data)
    return tuple(SEATS[index] for index in pair), spawns
