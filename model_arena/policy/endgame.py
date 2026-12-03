"""Search for surviving opponents using only the player's observation."""

from .field import AIR, side_x, teams
from .frontier import STATIC_OBJECTIVES
from .orders import PASSABLE, cell, gap, terrain_view
from .reinforcement import armed_ground
from .schedule import FIELD_ACTIONS, MAX_ORDERS

START_TICK = 4800
PURSUIT_TICK = 6000
QUIET_TICKS = 144
STALL_TICKS = 144
GOAL_TICKS = 480
RESCAN_TICKS = 600
RETRY_TICKS = 960
STRIDE = 5
THREAT_RADIUS = 7
STATIC = (*STATIC_OBJECTIVES, "afld", "apwr", "atek", "bio", "facf", "gun",
          "hpad", "iron", "kenn", "mslo", "pbox", "silo", "spen", "stek", "tent", "syrd")


class EndgameSearch:
    def __init__(self, inner=None, on_control=None):
        self.inner = inner
        self.on_control = on_control
        self.mode = None
        self.waypoints = self.attacks = 0
        self.home = None
        self.quiet_since = None
        self.last_seen = {}
        self.terrain = {}
        self.static = {}
        self.scouts = set()
        self.routes = {}
        self.attempted = {}
        self.visited = {}
        self.targets = {}
        self.last_orders = []
        self.issued = ()

    def orders(self, frame, baseline_orders=None):
        baseline = self.inner.orders(frame) if baseline_orders is None else baseline_orders
        self.issued = ()
        own, enemy = teams(frame)
        enemy = [actor for actor in enemy if actor["type"] not in AIR]
        army = [actor for actor in own if armed_ground(actor)]
        tick = frame["tick"]
        self.observe(tick, own, enemy)
        armed_enemy = [actor for actor in enemy if actor["weapons"]]
        safe = [unit for unit in army if all(
            gap(cell(unit), cell(threat)) > THREAT_RADIUS for threat in armed_enemy
        )]
        if len(safe) != len(army) or any(actor["type"] not in STATIC for actor in armed_enemy):
            self.quiet_since = None
        elif self.quiet_since is None:
            self.quiet_since = tick

        reserved = [order for order in baseline if order["action"] not in FIELD_ACTIONS]
        capacity = MAX_ORDERS - len(reserved)
        rejected = {self.last_orders[index]["actor"] for entry in frame.get("rejectedOrders", ())
                    if 0 <= (index := entry["index"]) < len(self.last_orders)}
        targets = [actor for actor in enemy if not actor["weapons"]]
        if (len(army) >= 2 and targets and tick >= PURSUIT_TICK
                and self.quiet_since is not None and tick - self.quiet_since >= QUIET_TICKS):
            self.mode = "pursue"
            orders = self.pursue(frame, army, targets, rejected)[:capacity]
            controlled = {actor["id"] for actor in army}
        elif tick >= START_TICK and len(army) >= 4 and capacity:
            attacking = {order["actor"] for order in baseline if order["action"] == "attack"}
            scouts = [unit for unit in safe if unit["id"] not in attacking and unit.get("terrain")
                      and (unit["idle"] or unit["id"] in self.scouts)]
            orders = self.explore(frame, scouts, rejected)
            controlled = self.scouts
            self.mode = "search" if controlled else None
        else:
            orders = []
            controlled = set()
            self.mode = None
            self.routes.clear()
            self.scouts.clear()
            self.targets.clear()

        if not controlled:
            self.last_orders = baseline
            return baseline
        self.issued = tuple(orders)
        for order in orders:
            if order["action"] == "attack":
                self.attacks += 1
                self.targets[order["actor"]] = (order["target"], tick)
            else:
                self.waypoints += 1
        kept = [order for order in baseline if order["action"] in FIELD_ACTIONS
                and order["actor"] not in controlled]
        self.last_orders = (reserved + orders + kept)[:MAX_ORDERS]
        if self.on_control is not None:
            self.on_control(controlled)
        return self.last_orders

    def observe(self, tick, own, enemy):
        if self.home is None:
            base = next((actor for actor in own if actor["type"] == "fact"), None)
            if base is not None:
                self.home = cell(base)
        for actor in own:
            if not actor.get("terrain"):
                continue
            for point, state in terrain_view(actor).items():
                if state >= 2:
                    self.last_seen[point] = tick
                    self.terrain[actor["type"], point] = state
        visible = {actor["id"] for actor in enemy}
        self.static = {uid: point for uid, point in self.static.items()
                       if uid in visible or self.last_seen.get(point) != tick}
        self.static.update((actor["id"], cell(actor)) for actor in enemy if actor["type"] in STATIC)

    def pursue(self, frame, army, enemy, rejected):
        self.routes.clear()
        self.scouts.clear()
        tick = frame["tick"]
        orders = []
        for unit in army:
            uid = unit["id"]
            if uid in rejected:
                self.targets.pop(uid, None)
            target = min(enemy, key=lambda actor: (
                actor["type"] not in STATIC and actor["type"] != "mcv", gap(cell(unit), cell(actor)),
                actor["hp"], actor["cellY"], side_x(frame, actor["cellX"]), actor["id"],
            ))
            previous, sent = self.targets.get(uid, (None, 0))
            if previous != target["id"] or (unit["idle"] and tick - sent >= 24):
                orders.append(dict(actor=uid, action="attack", target=target["id"]))
        return orders

    def explore(self, frame, army, rejected):
        self.targets.clear()
        bounds = frame["map"]
        home_x, home_y = self.home or ((bounds["left"] if frame["slot"] == "Multi0"
                                      else bounds["right"] - 1), (bounds["top"] + bounds["bottom"]) // 2)
        enemy_base = bounds["left"] + bounds["right"] - 1 - home_x, home_y
        unit = min(army, key=lambda actor: (
            actor["id"] not in self.scouts, gap(cell(actor), enemy_base),
            -(actor.get("speed") or 0), actor["id"],
        ), default=None)
        if unit is None:
            self.scouts.clear()
            self.routes.clear()
            return []
        uid = unit["id"]
        self.scouts = {uid}
        self.routes = {key: route for key, route in self.routes.items() if key == uid}
        waypoint = self.waypoint(frame, unit, uid in rejected, enemy_base)
        if waypoint is None:
            return []
        return [dict(actor=uid, action="move", x=waypoint[0], y=waypoint[1])]

    def waypoint(self, frame, unit, rejected, enemy_base):
        tick, uid, position = frame["tick"], unit["id"], cell(unit)
        route = self.routes.pop(uid, None)
        if route is not None:
            goal, started, last_step, sent = route
            if not rejected and position != last_step and tick - sent < STALL_TICKS:
                self.routes[uid] = route
                return None
            if position == goal or position != last_step or tick - started >= GOAL_TICKS:
                self.attempted[goal] = tick
                self.attempted[last_step] = tick
                goal = None
        else:
            goal = None
        bounds = frame["map"]
        left, top, right, bottom = (bounds[key] for key in ("left", "top", "right", "bottom"))
        contacts = tuple(self.static.values())
        grid = ((x, y) for x in range(left + 2, right, STRIDE)
                for y in range(top + 2, bottom, STRIDE))
        reachable = {position}
        view = terrain_view(unit)
        while True:
            expanded = reachable | {(x + dx, y + dy) for x, y in reachable
                                    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))
                                    if view.get((x + dx, y + dy)) == PASSABLE}
            if expanded == reachable:
                break
            reachable = expanded

        def score(point):
            x, y = point
            age = sum(min(tick - self.last_seen.get((x + dx, y + dy), -RESCAN_TICKS), RESCAN_TICKS)
                      for dx, dy in ((0, 0), (2, 0), (-2, 0), (0, 2), (0, -2))
                      if left <= x + dx < right and top <= y + dy < bottom)
            recalled = min((gap(point, contact) for contact in contacts), default=8)
            enemy_half = (x * 2 < left + right) == (enemy_base[0] * 2 < left + right)
            return (age // 20 + 10 * max(0, 8 - recalled) - 2 * gap(point, position)
                    + (32 + max(0, 18 - gap(point, enemy_base)) if enemy_half else 0),
                    -y, -side_x(frame, x))

        candidates = (point for point in grid
                      if point != position
                      and self.terrain.get((unit["type"], point)) != 2
                      and tick - self.attempted.get(point, -RETRY_TICKS) >= RETRY_TICKS)
        if goal is None:
            goal = max(candidates, key=score, default=None)
            started = tick
        if goal is not None:
            steps = {point for point in reachable - {position}
                     if tick - self.attempted.get(point, -RETRY_TICKS) >= STALL_TICKS}
            if steps:
                self.visited[position] = tick
                step = max(steps, key=lambda p: (
                    -2 * gap(p, goal) - max(0, 8 - (tick - self.visited.get(p, -96)) // 24),
                    score(p),
                ))
                self.routes[uid] = goal, started, step, tick
                return step
        return None
