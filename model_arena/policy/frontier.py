"""Scout a visible frontier without displacing the lower combat controller."""

from collections import Counter, defaultdict

from .field import AIR, STRUCTURES, side_x
from .orders import cell, gap, production, terrain_view

STATIC_OBJECTIVES = (*STRUCTURES, "ftur", "tsla", "agun", "sam")
CARDINAL = ((-1, 0), (1, 0), (0, -1), (0, 1))


class FrontierMemory:
    def __init__(self):
        self.seen = set()
        self.static = {}
        self.recent = {}
        self.passable = defaultdict(set)
        self.visited = Counter()
        self.scout = None
        self.entered = None

    def observe(self, frame, own, enemy):
        visible = set()
        self.passable.clear()
        for actor in own:
            for point, state in terrain_view(actor).items():
                if state in (2, 3):
                    visible.add(point)
                if state == 3:
                    self.passable[actor["type"]].add(point)
        self.seen.update(visible)
        contacts = {
            a["id"]: (cell(a), frame["tick"], a["type"])
            for a in enemy
            if a["type"] not in AIR
        }
        self.static = {
            i: item
            for i, item in self.static.items()
            if i not in contacts and item[0] not in visible
        }
        self.recent = {
            i: item
            for i, item in self.recent.items()
            if i not in contacts
            and item[0] not in visible
            and frame["tick"] - item[1] <= 192
        }
        for uid, item in contacts.items():
            destination = self.static if item[2] in STATIC_OBJECTIVES else self.recent
            destination[uid] = item
        scout = next((a for a in own if a["id"] == self.scout), None)
        if scout is not None and cell(scout) != self.entered:
            self.entered = cell(scout)
            self.visited[self.entered] += 1

    def waypoint(self, frame, scout, goal):
        current = cell(scout)
        bounds = frame["map"]
        view = self.passable[scout["type"]]

        def score(point):
            x, y = point
            unknown = sum(
                (x + dx, y + dy) not in self.seen
                and bounds["left"] <= x + dx < bounds["right"]
                and bounds["top"] <= y + dy < bounds["bottom"]
                for dx, dy in CARDINAL
            )
            return (
                gap(point, goal) + 2 * self.visited[point] - unknown,
                gap(point, current),
                point[1],
                side_x(frame, point[0]),
            )

        waypoint = min((p for p in view if p != current), key=score, default=None)
        if waypoint is None:
            return []
        x, y = waypoint
        return [dict(actor=scout["id"], action="move", x=x, y=y)]

    def options(self, frame, army, enemy, base):
        if base is None or any(a["type"] not in AIR for a in enemy):
            return [], {}
        bounds = frame["map"]
        home = cell(base)
        goal = bounds["left"] + bounds["right"] - 1 - home[0], home[1]
        if not army:
            for queue in frame["economy"]["queues"]:
                if queue["current"] is None and "e1" in queue["buildable"]:
                    return [min(len(self.seen) / 500, 1), 0, 0, 1, 1, 0], {
                        "scout": production(queue, "produce", "e1"),
                    }
            return [], {}

        scout = next((a for a in army if a["id"] == self.scout), None)
        if scout is None:
            scout = min(army, key=lambda a: (a["type"] != "e1", gap(cell(a), goal)))
            self.scout = scout["id"]
        last_seen = self.static or self.recent
        recalled = min(
            last_seen.items(),
            key=lambda item: (gap(cell(scout), item[1][0]), -item[1][1]),
            default=None,
        )
        if recalled is not None:
            target = recalled[1][0]
        else:
            target = None
        readings = [
            min(len(self.seen) / 500, 1),
            bool(self.static),
            min(len(last_seen) / 16, 1),
            min(gap(cell(scout), goal) / 30, 1),
            min(gap(cell(scout), target) / 30, 1) if target is not None else 1,
            min(gap(cell(scout), home) / 30, 1),
        ]
        return readings, {
            "scout": self.waypoint(frame, scout, goal),
            "investigate": self.waypoint(frame, scout, target)
            if target is not None
            else [],
        }

    def note_move(self, order):
        self.visited[order["x"], order["y"]] += 1
