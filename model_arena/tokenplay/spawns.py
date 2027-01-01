"""Public spawn points of a map, which the army head uses as scouting and attack targets."""

import re


_SPAWN = re.compile(r"^\t[^\t\n]+: mpspawn\r?\n(?:\t\t.*\n)*?\t\tLocation: *(\d+), *(\d+)", re.MULTILINE)
_HOME = re.compile(r"^\t\tHomeLocation: *(\d+), *(\d+)", re.MULTILINE)


def map_spawns(text):
    """Spawn cells of a ``map.yaml``: its spawn actors, or the fixed homes of its players."""
    found = _SPAWN.findall(text) or _HOME.findall(text)
    if not found:
        raise ValueError("the map has no spawn points")
    return [(int(x), int(y)) for x, y in found]
