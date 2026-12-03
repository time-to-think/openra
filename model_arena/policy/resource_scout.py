"""Choose observed, connected waypoints to explore after a resource drought."""

from collections import Counter, defaultdict, deque

from .field import AIR, side_x
from .orders import PASSABLE, cell, gap, terrain_view
from .reinforcement import armed_ground
from .schedule import MAX_ORDERS

CARDINAL = ((1, 0), (-1, 0), (0, 1), (0, -1))
DROUGHT = 512
WAYPOINT_TIMEOUT = 96
SCOUT_ATTRIBUTION_WINDOW = 320


def neighbors(point):
    x, y = point
    return [(x + dx, y + dy) for dx, dy in CARDINAL]


def reachable(origin, passable):
    parent = {origin: None}
    distance = {origin: 0}
    pending = deque([origin])
    while pending:
        point = pending.popleft()
        for other in neighbors(point):
            if other in passable and other not in parent:
                parent[other] = point
                distance[other] = distance[point] + 1
                pending.append(other)
    return parent, distance


class ResourceScout:
    def __init__(self):
        self.seen = set()
        self.passable = defaultdict(set)
        self.visits = Counter()
        self.attempted = set()
        self.failed = {}
        self.blocked_waypoints = {}
        self.dry_since = None
        self.assign_after = -1
        self.discovery_targets = set()
        self.last_scout_tick = None
        self.last_cell = None
        self.actor = None
        self.target = None
        self.waypoint = None
        self.sent = None
        self.resources_seen = set()
        self.harvester_still = {}

    def observe(self, frame, own):
        for actor in own:
            for point, status in terrain_view(actor).items():
                if status in (2, PASSABLE):
                    self.seen.add(point)
                if status == PASSABLE:
                    self.passable[actor["type"]].add(point)
        tick = frame["tick"]
        resource = {(c["x"], c["y"]) for c in frame["economy"]["resourceCells"]}
        fresh = resource - self.resources_seen
        scout = next((a for a in own if a["id"] == self.actor), None)
        if scout is not None and self.last_scout_tick is not None and tick - self.last_scout_tick <= SCOUT_ATTRIBUTION_WINDOW:
            nearby = {p for p in fresh if max(abs(p[0] - scout["cellX"]), abs(p[1] - scout["cellY"])) <= 5}
            if nearby:
                self.assign_after = tick
                self.discovery_targets = nearby
        self.resources_seen.update(resource)
        self.dry_since = None if resource else tick if self.dry_since is None else self.dry_since
        return resource

    def frontier(self, frame, scout, parent, distance):
        origin = cell(scout)
        bounds = frame["map"]

        def in_map(p):
            return bounds["left"] <= p[0] < bounds["right"] and bounds["top"] <= p[1] < bounds["bottom"]

        candidates = []
        for point in parent.keys() - {origin}:
            unknown = sum(in_map(other) and other not in self.seen for other in neighbors(point))
            if not unknown or point in self.attempted or self.failed.get(point, -1) > frame["tick"]:
                continue
            candidates.append((distance[point] - 3 * unknown + 4 * self.visits[point],
                               point[1], side_x(frame, point[0]), point))
        return min(candidates)[-1] if candidates else None

    def scouting(self, frame, stock, own, visible, protected):
        tick = frame["tick"]
        if self.dry_since is None or tick - self.dry_since < DROUGHT:
            self.actor = self.target = self.waypoint = None
            return None
        busy = protected | {o["actor"] for o in stock if o["action"] == "attack"}
        army = [a for a in own if armed_ground(a) and a["id"] not in busy and not any(
            e["type"] not in AIR and e["weapons"] and gap(cell(a), cell(e)) <= 6 for e in visible
        )]
        if len(stock) >= MAX_ORDERS:
            replaceable = {order["actor"] for order in stock}
            army = [a for a in army if a["id"] in replaceable]
        scouts = sorted(army, key=lambda a: (a["id"] != self.actor, a["type"] != "e1", a["id"]))
        for scout in scouts:
            origin = cell(scout)
            uid = scout["id"]
            if uid == self.actor and origin != self.last_cell:
                self.visits[origin] += 1
            if uid != self.actor:
                self.actor, self.target, self.waypoint = uid, None, None
            self.last_cell = origin
            if self.waypoint is not None:
                if origin == self.waypoint:
                    self.waypoint = None
                elif tick - self.sent < WAYPOINT_TIMEOUT:
                    return uid, None
                else:
                    self.failed[self.target] = tick + 640
                    self.blocked_waypoints[scout["type"], self.waypoint] = tick + 640
                    self.target = self.waypoint = None
            obstructed = {cell(a) for a in own if a["type"] in {"harv", "weap", "fact", "proc", "barr", "powr", "ftur"}}
            obstructed.update(point for (kind, point), expiry in self.blocked_waypoints.items()
                              if kind == scout["type"] and tick < expiry)
            parent, distance = reachable(origin, self.passable[scout["type"]] - obstructed)
            if origin == self.target:
                self.attempted.add(origin)
                self.target = None
            if self.target not in parent:
                self.target = self.frontier(frame, scout, parent, distance)
            if self.target is None:
                continue
            path = [self.target]
            while parent[path[-1]] != origin:
                path.append(parent[path[-1]])
            goal = list(reversed(path))[min(2, len(path) - 1)]
            self.waypoint, self.sent = goal, tick
            return uid, dict(actor=uid, action="move", x=goal[0], y=goal[1])
        self.actor = self.target = self.waypoint = None
        return None

    def harvest_order(self, frame, stock, own, resource, exits):
        tick = frame["tick"]
        present = [a for a in own if a["type"] == "harv"]
        busy = {o["actor"] for o in stock}
        for actor in present:
            uid, spot = actor["id"], cell(actor)
            previous = self.harvester_still.get(uid)
            if previous is None or previous[0] != spot:
                self.harvester_still[uid] = spot, tick
        offered = resource & self.discovery_targets
        if not offered or self.assign_after < 0 or tick - self.assign_after > 512 or len(stock) >= MAX_ORDERS:
            return None
        eligible = [a for a in present if a["id"] not in busy and cell(a) not in exits
                    and "harvest" in a["legalActions"]
                    and (a["idle"] or tick - self.harvester_still[a["id"]][1] >= 128)]
        if not eligible:
            return None
        actor, point = min(((a, p) for a in eligible for p in offered),
                           key=lambda pair: (gap(cell(pair[0]), pair[1]), pair[0]["id"], pair[1]))
        self.assign_after = -1
        return dict(actor=actor["id"], action="harvest", x=point[0], y=point[1])
