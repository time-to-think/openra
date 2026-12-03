"""Play the frozen RA G8 and post-contact inference controllers.

Frame encoders and order composition derive from time-to-think/openra-lab-pre
at 7e43ca9e62405efac55f7773cb4529bc5e02d94f.
"""

from ..weights import (
    ENDGAME_ARCHITECTURE, EXIT_ORE_SCOUT_ARCHITECTURE, FLOOR_ARCHITECTURE, G8_ARCHITECTURE,
    MECHANIZED_ARCHITECTURE,
    MIXED_ARCHITECTURE, POSTCONTACT_ARCHITECTURE, REINFORCEMENT_ARCHITECTURE,
    VEHICLE_FLOOR_ARCHITECTURE,
)
from .endgame import EndgameSearch
from .exit_ore_scout import ExitOreScout
from .floor import ReinforcementFloor
from .fortification import FORTIFY_ACTIONS, Fortification
from .frontier import FrontierMemory
from .macro import WAIT, DecisionController
from .postcontact import PostContact
from .reinforcement import Reinforcement
from .schedule import MAX_ORDERS, OrderSchedule
from .selection import choose
from .tactics import factory_option, tactical_options
from .vehicle_floor import VehicleFloor

CADENCE = {"tactics": 128, "factory": 128, "terrain": 96, "fog": 64}


class ArenaController:
    def __init__(self, model, slot, postcontact):
        self.model, self.slot = model, slot
        self.macro = DecisionController()
        self.schedule = OrderSchedule()
        self.fortification = Fortification()
        self.frontier = FrontierMemory()
        self.postcontact = postcontact
        self.tactic = "attack"
        self.last = {stage: -cooldown for stage, cooldown in CADENCE.items()}

    def release_field_control(self, actors):
        for uid in actors:
            self.macro.targets.pop(uid, None)
            self.schedule.destinations.pop(uid, None)

    def orders(self, frame):
        if frame["slot"] != self.slot:
            raise ValueError("Policy frame belongs to another slot")

        tick = frame["tick"]
        own, enemy, production, obs, mask = self.macro.observe(frame)
        decision = (
            choose(self.model.logits("macro", obs), mask) if sum(mask) > 1 else WAIT
        )
        previous_targets = self.macro.targets.copy()
        baseline = self.macro.order(frame, own, enemy, production, decision)
        options, tactics, base, army = tactical_options(frame, own, enemy)
        overrides = {}
        hidden = None

        def select(stage, labels, features, available):
            nonlocal hidden
            if sum(available) < 2 or tick - self.last[stage] < CADENCE[stage]:
                return None
            self.last[stage] = tick
            if hidden is None:
                hidden = list(self.model.macro_features(obs))
            logits = self.model.logits(stage, hidden + features)
            return labels[choose(logits, available)]

        choice = select(
            "tactics",
            ("attack", "defend", "regroup"),
            options,
            [True, bool(tactics.get("defend")), bool(tactics.get("regroup"))],
        )
        if choice is not None:
            self.tactic = choice
        for order in tactics.get(self.tactic, ()):
            overrides[order["actor"]] = order, "tactics"

        features, factory = factory_option(frame, own, base)
        choice = select(
            "factory", ("army", "factory"), features, [True, bool(features)]
        )
        if factory and (not features or choice == "factory"):
            for order in factory:
                overrides[order["actor"]] = order, "factory"

        self.frontier.observe(frame, own, enemy)
        features, fog = self.frontier.options(frame, army, enemy, base)
        choice = select(
            "fog",
            ("keep", "scout", "investigate"),
            features,
            [True, bool(fog.get("scout")), bool(fog.get("investigate"))],
        )
        for order in fog.get(choice, ()):
            overrides[order["actor"]] = order, "fog"

        if self.postcontact is not None:
            field = self.postcontact.field_orders(
                frame, own, enemy, self.macro, self.frontier.seen
            )
            overrides.update(
                (actor, (order, "postcontact")) for actor, order in field.items()
            )

        issued = self.schedule.apply(
            tick,
            own,
            baseline,
            overrides,
            self.macro.targets,
            previous_targets,
            self.frontier,
        )
        extension = self.fortification.orders(
            frame,
            own,
            enemy,
            issued,
            lambda extras: select(
                "terrain", FORTIFY_ACTIONS, extras, (True,) * len(FORTIFY_ACTIONS)
            ),
            MAX_ORDERS,
        )
        self.schedule.last_sent.update((order["actor"], tick) for order in extension)
        return issued + extension


def make_controller(model, slot, seed):
    """Create fresh policy state. Argmax inference has no random choices."""
    if slot not in ("Multi0", "Multi1", "Multi2"):
        raise ValueError(f"Unsupported model arena slot: {slot}")
    if model.architecture == G8_ARCHITECTURE:
        return ArenaController(model, slot, None)
    if model.architecture == POSTCONTACT_ARCHITECTURE:
        return ArenaController(model, slot, PostContact(model))
    if model.architecture == REINFORCEMENT_ARCHITECTURE:
        return Reinforcement(ArenaController(model, slot, PostContact(model)))
    if model.architecture in (
        FLOOR_ARCHITECTURE, MIXED_ARCHITECTURE, MECHANIZED_ARCHITECTURE, VEHICLE_FLOOR_ARCHITECTURE,
    ):
        return ReinforcementFloor(
            ArenaController(model, slot, PostContact(model)), model,
            mixed_infantry=model.architecture != FLOOR_ARCHITECTURE,
            require_vehicle_support=model.architecture == MECHANIZED_ARCHITECTURE,
            vehicle_floor=VehicleFloor() if model.architecture == VEHICLE_FLOOR_ARCHITECTURE else None,
        )
    if model.architecture == EXIT_ORE_SCOUT_ARCHITECTURE:
        arena = ArenaController(model, slot, PostContact(model))
        floor = ReinforcementFloor(arena, model, mixed_infantry=True, vehicle_floor=VehicleFloor())
        return ExitOreScout(floor, arena)
    if model.architecture == ENDGAME_ARCHITECTURE:
        arena = ArenaController(model, slot, PostContact(model))
        return EndgameSearch(ReinforcementFloor(arena, model), on_control=arena.release_field_control)
    raise ValueError(f"Unsupported model arena architecture: {model.architecture}")
