import hashlib
from itertools import permutations
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from model_arena.duel_map import stage_duel_map
from model_arena.engine import ROOT


HOMES = [(32, 33), (88, 25), (50, 101), (99, 97)]
ENEMIES = {f"Multi{i}": ", ".join(f"Multi{j}" for j in range(4) if j != i) for i in range(4)}
RULES = """Rules:
\tWorld:
\t\t-MapStartingLocations:
\t\t-SpawnStartingUnits:
\t\tSlotMapActors:
\tPlayer:
\t\tShroud:
\t\t\tFogCheckboxEnabled: True
\t\t\tFogCheckboxLocked: True
\t\t\tExploredMapCheckboxEnabled: False
\t\t\tExploredMapCheckboxLocked: True
"""


def map_text(order=range(4)):
    players = "".join(
        f"\tPlayerReference@Multi{i}:\n\t\tHomeLocation: {HOMES[i][0]},{HOMES[i][1]}\n\t\tName: Multi{i}\n"
        f"\t\tPlayable: True\n\t\tLockFaction: True\n\t\tFaction: soviet\n\t\tEnemies: Creeps, {ENEMIES[f'Multi{i}']}\n"
        for i in order)
    return ("MapFormat: 12\n\nBounds: 16,16,96,96\n\nPlayers:\n\tPlayerReference@Neutral:\n\t\tName: Neutral\n"
            f"\t\tOwnsWorld: True\n{players}\nActors:\n\tMulti0Yard: fact\n\t\tOwner: Multi0\n"
            f"\t\tLocation: 31,32\n\n{RULES}\nFluentMessages: map.ftl\n")


class DuelMapTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory(prefix="OpenRA duel map ")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.scratch = self.root / "scratch"

    def source(self, text=None):
        """Write a source map folder and return it with the engine's UID for it."""
        files = {"map.bin": b"\x02tiles\r\n", "map.ftl": b"name = Duel\r\n", "map.png": b"\x89PNG",
                 "map.yaml": (text or map_text()).encode("utf-8")}
        folder = self.root / "source"
        folder.mkdir(exist_ok=True)
        for name, data in files.items():
            (folder / name).write_bytes(data)
        return folder, hashlib.sha1(files["map.bin"] + files["map.png"] + files["map.yaml"]).hexdigest()

    def test_the_map_is_staged_unchanged_in_the_engine_user_map_folder(self):
        folder, uid = self.source()
        stage_duel_map(folder, self.scratch, uid, (0, 1))
        self.assertIn("~^SupportDir|maps/ra/{DEV_VERSION}: User",
                      (ROOT / "mods" / "ra" / "mod.yaml").read_text(encoding="utf-8"))
        staged = self.scratch / "maps" / "ra" / "{DEV_VERSION}" / uid
        self.assertEqual({file.name: file.read_bytes() for file in staged.iterdir()},
                         {file.name: file.read_bytes() for file in folder.iterdir()})

    def test_every_ordered_pair_returns_its_seats_with_all_public_spawns(self):
        # Player blocks may come in any order, but spawns follow the seat index.
        folder, uid = self.source(map_text(order=(2, 0, 3, 1)))
        for pair in permutations(range(4), 2):
            with self.subTest(pair=pair):
                slots, spawns = stage_duel_map(folder, self.scratch / str(pair), uid, pair)
                self.assertEqual(slots, (f"Multi{pair[0]}", f"Multi{pair[1]}"))
                self.assertEqual(spawns, HOMES)

    def assert_rejected(self, message, folder, uid, pair=(0, 1)):
        with self.assertRaisesRegex(ValueError, message):
            stage_duel_map(folder, self.scratch, uid, pair)
        self.assertFalse(self.scratch.exists())

    def test_invalid_pairs_are_rejected(self):
        folder, uid = self.source()
        for pair in ((0, 0), (0, 4), (-1, 2), (0,), (0, 1, 2), (True, 2), ("0", "1"), None):
            with self.subTest(pair=pair):
                self.assert_rejected("pair", folder, uid, pair)

    def test_a_map_with_another_uid_is_rejected(self):
        folder, uid = self.source()
        for wrong in ("0" * 40, uid.upper(), "../" + uid):
            with self.subTest(uid=wrong):
                self.assert_rejected("UID", folder, wrong)
        for name in ("map.bin", "map.png", "map.yaml"):
            with self.subTest(changed=name):
                self.source()
                with (folder / name).open("ab") as file:
                    file.write(b"\n")
                self.assert_rejected("UID", folder, uid)

    def test_files_outside_the_map_format_are_rejected(self):
        folder, uid = self.source()
        (folder / "extra.lua").write_bytes(b"")
        self.assert_rejected("exactly", folder, uid)
        (folder / "extra.lua").unlink()
        (folder / "map.ftl").unlink()
        self.assert_rejected("exactly", folder, uid)

    def test_maps_without_four_fixed_soviet_seats_in_fog_are_rejected(self):
        home = "HomeLocation: 99,97"
        seat = map_text().split("\tPlayerReference@Multi3:\n")[1].split("\nActors:")[0]
        for message, old, new in (
            ("Multi0 to Multi3", "\tPlayerReference@Multi3:\n" + seat, ""),
            ("Multi0 to Multi3", "Name: Neutral\n", "Name: Neutral\n\t\tPlayable: True\n"),
            ("Multi3", "\t\tName: Multi3", "\t\tName: Multi9"),
            ("Soviet", "Faction: soviet\n\t\tEnemies: Creeps, Multi0, Multi1, Multi2",
             "Faction: allies\n\t\tEnemies: Creeps, Multi0, Multi1, Multi2"),
            ("Soviet", "\t\tLockFaction: True\n", "\t\tLockFaction: False\n"),
            ("empty", home, home + "\n\t\tRequired: True"),
            ("enemy", "Creeps, Multi0, Multi1, Multi2", "Creeps, Multi0, Multi1"),
            ("home", home, "HomeLocation: 32,33"),
            ("home", home, "HomeLocation: 112,97"),
            ("home", "\t\t" + home + "\n", ""),
            ("home", "Multi0Yard: fact", "Multi0Yard: mpspawn"),
            ("home", "\t\t-MapStartingLocations:\n", ""),
            ("empty", "\t\tSlotMapActors:\n", ""),
            ("fog", "FogCheckboxEnabled: True", "FogCheckboxEnabled: False"),
            ("fog", "\t\t\tFogCheckboxLocked: True\n", ""),
            ("fog", "ExploredMapCheckboxEnabled: False", "ExploredMapCheckboxEnabled: True"),
            ("fog", "\t\t\tExploredMapCheckboxLocked: True\n", "\t\t\t# ExploredMapCheckboxLocked: True\n"),
            ("rules", "Rules:\n", "Rules: ra|rules/other.yaml\n"),
            ("line", "\tWorld:\n", "    World:\n"),
            ("line", "\t\tSlotMapActors:\n", "\t\tSlotMapActors:\n\t\tSlotMapActors:\n"),
        ):
            with self.subTest(old=old, new=new):
                text = map_text()
                self.assertIn(old, text)
                self.assert_rejected(message, *self.source(text.replace(old, new)))


if __name__ == "__main__":
    unittest.main()
