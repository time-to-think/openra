"""The fixed interface of the ra-tokenplay-v1 network.

Every accepted file shares one graph and differs only in its float32 weights and
descriptive metadata. Masks are true for legal entries.
"""

ARCHITECTURE = "ra-tokenplay-v1"
IR_VERSION = 8
OPSET_VERSION = 17

# Digest of the operators, attributes, constants, wiring and weight shapes. See loader.graph_digest.
GRAPH_SHA256 = "1a965da0fee484b9903b991c39595c0f2e70b71ce28b5ae428cbffa7717ce67b"

INPUTS = {
    "own_feat": ("float32", (1, 160, 30)),
    "own_type": ("int64", (1, 160)),
    "own_activity": ("int64", (1, 160)),
    "own_valid": ("bool", (1, 160)),
    "own_issued": ("bool", (1, 160)),
    "enemy_feat": ("float32", (1, 96, 30)),
    "enemy_type": ("int64", (1, 96)),
    "enemy_valid": ("bool", (1, 96)),
    "grid": ("float32", (1, 8, 32, 32)),
    "scalars": ("float32", (1, 30)),
    "micro": ("float32", (1, 17)),
    "type_mask": ("bool", (1, 16)),
    "item_mask": ("bool", (1, 16, 81)),
    "action_type": ("int64", (1,)),
    "item_id": ("int64", (1,)),
    "selection_legal": ("bool", (1, 160)),
    "selected": ("bool", (1, 160)),
    "cell_mask": ("bool", (1, 9216)),
    "cell_bin": ("int64", (1,)),
    "tower_lanes": ("float32", (1, 1024, 9)),
    "army_features": ("float32", (1, 113)),
    "valid_targets": ("bool", (1, 11)),
    "home_count": ("float32", (1,)),
    "field_count": ("float32", (1,)),
    "operation": ("int64", (1,)),
    "building_features": ("float32", (1, 287)),
    "tick": ("float32", (1,)),
    "harvesters": ("float32", (1,)),
    "building_counts": ("float32", (1, 17)),
    "infantry_count": ("float32", (1,)),
    "armor_count": ("float32", (1,)),
    "splash_count": ("float32", (1,)),
}
OUTPUTS = {
    "gate": (1,),
    "types": (1, 16),
    "items": (1, 81),
    "selection": (1, 160),
    "target": (1, 96),
    "coarse": (1, 1024),
    "fine": (1, 9),
    "army_op": (1, 3),
    "army_cmd": (1, 2, 3),
    "army_target": (1, 2, 11),
    "buildings": (1, 17),
    "air_gate": (1,),
    "reserve_keep": (1, 3),
}

# The graph indexes tables with these values. Item -1 means that no item applies.
INDEX_RANGES = {"action_type": (0, 15), "item_id": (-1, 80), "cell_bin": (0, 1023), "operation": (0, 2)}
COUNTS = ("home_count", "field_count", "tick", "harvesters", "building_counts",
          "infantry_count", "armor_count", "splash_count")

TYPES = ("noop move attack_move attack harvest deploy produce place repair stop cancel "
         "power_down sell dock rally support").split()
ITEMS = (
    "powr apwr proc silo barr tent kenn weap fix dome spen syrd afld hpad stek atek ftur tsla sam agun "
    "gun pbox hbox gap iron pdox mslo fact brik sbag fenc e1 e2 e3 e4 e6 e7 medi mech spy thf shok dog "
    "harv mcv apc ftrk jeep arty v2rl 1tnk 2tnk 3tnk 4tnk ttnk mnly mgg mrj stnk ctnk qtnk dtrk truk "
    "yak mig hind heli tran mh60 badr ss msub dd ca pt lst SovietSpyPlane SovietParatroopers "
    "UkraineParabombs NukePowerInfoOrder GrantExternalConditionPowerInfoOrder"
).split()
BUILDINGS = "WAIT powr apwr proc barr tent kenn weap fix dome spen syrd afld hpad stek atek fact".split()
WEIGHT_NAMES = ("sortie sustain tower tech mix opening armor formation air hold reserve "
                "persistence reinforcement").split()
VOCABULARIES = {"types": TYPES, "items": ITEMS, "buildings": BUILDINGS, "weight_names": WEIGHT_NAMES}

# Host behavior that the graph does not carry. Only these settings match the v1 host.
DECODER = "legacy"
ECONOMY = [0.0, 0.0]
# The graph ignores these coefficients, so a file that sets them expects a different network.
UNSUPPORTED_WEIGHTS = ("opening", "armor", "hold", "persistence", "reinforcement")
