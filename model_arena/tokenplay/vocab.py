"""Fixed vocabularies and actor classes. Positions are embedding rows of the trained network."""

from .contract import ITEMS, TYPES


(NOOP, MOVE, ATTACK_MOVE, ATTACK, HARVEST, DEPLOY, PRODUCE, PLACE, REPAIR, STOP, CANCEL,
 POWER_DOWN, SELL, DOCK, RALLY, SUPPORT) = range(len(TYPES))
SELECT_TYPES = (MOVE, ATTACK_MOVE, ATTACK, HARVEST, DEPLOY, REPAIR, STOP, POWER_DOWN, SELL, DOCK, RALLY)
ITEM_TYPES = (PRODUCE, PLACE, CANCEL, SUPPORT)
CELL_TYPES = (MOVE, ATTACK_MOVE, HARVEST, PLACE, RALLY, SUPPORT)

MAP, SIDE = 96, 3  # cells per map axis and per grid bin axis
GRID = MAP // SIDE
MAX_OWN, MAX_ENEMY = 160, 96
TOKEN_FEATURES = 15 + len(TYPES) - 1
SCALARS = 14 + len(TYPES)
BUILDING_BUSY = 6 + len(TYPES)  # first scalar after the previous action type
MICROSTEPS = 4

ITEM_INDEX = {name: i for i, name in enumerate(ITEMS)}
SUPPORT_KEYS = ITEMS[ITEMS.index("SovietSpyPlane"):]
ACTOR_ITEMS = ITEMS[:-len(SUPPORT_KEYS)]

UNKNOWN = 1  # row 0 is padding
UNIT_TYPES = (
    "<pad>", "<unknown>", *ITEMS, "camera", "minv", "minp", "oilb", "hosp", "fcom", "bio", "miss", "barl",
    "brl3", "v19", "lhus", "windmill", "powr.husk", "harv.emptyhusk", "harv.fullhusk", "mcv.husk",
)
ACTIVITIES = (
    "<none> <unknown> LeaveProductionActivity AttackActivity AttachUnit Attack AttackMoveActivity "
    "AttackTDGunboatTurretedActivity CallFunc ChargeAttack ChargeFire DeliverBulkOrder DeliverUnit "
    "DeployForGrantedCondition DeployInner DetonationSequence Drag Enter FallToEarth FindAndDeliverResources "
    "Fly FlyAttack FlyAttackRun FlyFollow FlyForward FlyIdle FlyOffMap Follow GenericDockSequence "
    "HarvestResource Hunt IssueOrderAfterTransform Land LayMines Leap LeapAttack LocalMoveIntoTarget Move "
    "MoveAdjacentTo MovePart MoveToDock Nudge Parachute PickupUnit ReleaseUnit RemoveSelf Resupply ReturnToBase "
    "Sell SimpleTeleport StrafeAttackRun TakeOff Teleport Transform Turn UnloadCargo Wait WaitFor"
).split()
_UNIT_INDEX = {name: i for i, name in enumerate(UNIT_TYPES)}
_ACTIVITY_INDEX = {name: i for i, name in enumerate(ACTIVITIES)}

STRUCTURES = frozenset((
    "mslo", "gap", "spen", "syrd", "iron", "pdox", "tsla", "agun", "dome", "pbox", "hbox", "gun", "ftur", "sam",
    "atek", "weap", "fact", "proc", "silo", "hpad", "afld", "powr", "apwr", "stek", "barr", "kenn", "tent", "fix",
    "sbag", "fenc", "brik"))
PRODUCTION = frozenset(("fact", "barr", "tent", "weap", "kenn", "hpad", "afld", "spen", "syrd"))
AIRCRAFT = frozenset(("yak", "mig", "hind", "heli", "tran", "mh60", "badr"))
NAVAL = frozenset(("ss", "msub", "dd", "ca", "pt", "lst"))
ENEMY_UNITS = frozenset(ACTOR_ITEMS) - STRUCTURES - {"harv", "mcv", "truk"}


def unit_index(name):
    return _UNIT_INDEX.get(name, UNKNOWN)


def activity_index(name):
    return 0 if name is None else _ACTIVITY_INDEX.get(name, UNKNOWN)
