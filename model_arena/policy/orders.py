"""Construct native production and terrain movement orders."""

from .field import side_x

RADIUS = 2
DIAMETER = 2 * RADIUS + 1
PASSABLE = 3


def cell(actor):
    return actor["cellX"], actor["cellY"]


def gap(first, second):
    return abs(first[0] - second[0]) + abs(first[1] - second[1])


def terrain_view(unit):
    x, y = cell(unit)
    return {
        (x + i % DIAMETER - RADIUS, y + i // DIAMETER - RADIUS): status
        for i, status in enumerate(unit.get("terrain") or ())
    }


def moves(frame, units, goal, *, explored=()):
    orders = []
    for unit in units:
        view = terrain_view(unit)
        current = cell(unit)
        candidates = [
            p
            for p, status in view.items()
            if status == PASSABLE and p != current and gap(p, goal) < gap(current, goal)
        ]
        if candidates:
            x, y = min(
                candidates,
                key=lambda p: (
                    p in explored,
                    gap(p, goal),
                    p[1],
                    side_x(frame, p[0]),
                ),
            )
            orders.append(dict(actor=unit["id"], action="move", x=x, y=y))
    return orders


def production(queue, action, item, **options):
    return [
        dict(
            actor=queue["actor"],
            action=action,
            queue=queue["type"],
            item=item,
            **options,
        )
    ]
