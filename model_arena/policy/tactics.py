"""Compute G8 contact and factory options from account-visible frames."""

from .field import AIR, STRUCTURES, side_x, wallet
from .orders import cell, gap, production


def tactical_options(frame, own, enemy):
    structures = [a for a in own if a["type"] in STRUCTURES]
    base = next((a for a in structures if a["type"] == "fact"), None)
    base = base or next(iter(structures), None)
    army = [
        a for a in own if "attack" in a["legalActions"] and "move" in a["legalActions"]
    ]
    if base is None or not army:
        return [], {}, base, army

    base_cell = cell(base)
    threats = [
        a
        for a in enemy
        if a["type"] not in AIR and a["weapons"] and gap(cell(a), base_cell) <= 9
    ]
    center = tuple(sum(value) // len(army) for value in zip(*(cell(a) for a in army)))
    defenders, regroup = contact_orders(frame, army, enemy, threats, base_cell)
    observations = [
        min(len(army) / 24, 1),
        min(len(threats) / 12, 1),
        min(gap(center, base_cell) / 24, 1),
        min(sum(gap(cell(u), center) for u in army) / (len(army) * 12), 1),
        min(sum(a["weapons"] != [] for a in enemy) / 24, 1),
        sum(a["hp"] for a in army) / max(1, sum(a["maxHp"] for a in army)),
        min((gap(cell(a), center) for a in enemy), default=24) / 24,
        sum(a["hp"] for a in structures) / max(1, sum(a["maxHp"] for a in structures)),
    ]
    return (
        observations,
        {"defend": defenders, "regroup": regroup},
        base,
        army,
    )


def contact_orders(frame, army, enemy, threats, base):
    """Gather a short push at the friendly exit and release it at contact."""
    defenders = []
    for unit in army:
        nearby = [target for target in threats if gap(cell(target), cell(unit)) <= 12]
        if nearby:
            target = min(
                nearby,
                key=lambda a: (
                    gap(cell(a), base),
                    a["hp"],
                    gap(cell(a), cell(unit)),
                    a["cellY"],
                    side_x(frame, a["cellX"]),
                ),
            )
            defenders.append(
                dict(actor=unit["id"], action="attack", target=target["id"])
            )

    armed = [
        target for target in enemy if target["weapons"] and target["type"] not in AIR
    ]
    rush = any(gap(cell(e), cell(u)) <= 6 for e in armed for u in army)
    if not armed or rush or len(army) >= 3:
        return defenders, []
    return defenders, [dict(actor=u["id"], action="stop") for u in army]


def factory_option(frame, own, base):
    if base is None or base["type"] != "fact" or any(u["type"] == "weap" for u in own):
        return [], []
    for queue in frame["economy"]["queues"]:
        if queue["current"] == "weap" and queue["ready"] and queue["placementCells"]:
            position = min(
                queue["placementCells"],
                key=lambda p: (
                    gap((p["x"], p["y"]), cell(base)),
                    p["y"],
                    side_x(frame, p["x"]),
                ),
            )
            return [], production(queue, "place", "weap", **position)
        if queue["current"] is None and "weap" in queue["buildable"]:
            obs = [
                min(wallet(frame) / 5000, 1),
                min(frame["tick"] / 9600, 1),
                min(sum("attack" in u["legalActions"] for u in own) / 24, 1),
                min(sum(u["type"] == "harv" for u in own) / 3, 1),
                any(
                    q["type"] == "Infantry" and q["current"]
                    for q in frame["economy"]["queues"]
                ),
            ]
            return obs, production(queue, "produce", "weap")
    return [], []
