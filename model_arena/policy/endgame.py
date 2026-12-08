"""Search for surviving opponents using only the player's observation."""

from .field import AIR, side_x, teams
from .frontier import STATIC_OBJECTIVES
from .orders import PASSABLE, cell, gap, terrain_view
from .reinforcement import armed_ground
from .schedule import FIELD_ACTIONS, MAX_ORDERS

START_TICK = 4800
PURSUIT_TICK = 6000
NEGLECT_TICKS = 144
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
        self.last_seen = {}
        self.terrain = {}
        self.static = {}
        self.scouts = set()
        self.routes = {}
        self.attempted = {}
        self.visited = {}
        self.active_attacks = {}
        self.damage = {}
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
        reserved = [order for order in baseline if order["action"] not in FIELD_ACTIONS]
        rejected = {entry["index"] for entry in frame.get("rejectedOrders", ())}
        waiting = self.available(frame, army, baseline, rejected)
        reserved_ids = {order["actor"] for order in reserved}
        capacity = MAX_ORDERS - len(baseline)
        if tick < START_TICK or len(army) < 4 or not capacity:
            self.mode = None
            self.routes.clear()
            self.scouts.clear()
            self.last_orders = baseline
            return baseline

        approach = [unit for unit in safe if unit["id"] in waiting - reserved_ids]
        attackers = self.support(tick, approach, enemy, baseline, capacity)
        detached = {order["actor"] for order in attackers}
        scouts = [unit for unit in approach if unit["id"] not in detached and unit.get("terrain")]
        rejected_actors = {order["actor"] for i, order in enumerate(self.last_orders) if i in rejected}
        moves = self.explore(frame, scouts, rejected_actors, min(capacity - len(attackers),
                                                                 2 if len(army) >= 8 else 1))
        orders = attackers + moves
        controlled = detached | self.scouts
        self.mode = "pursue" if attackers else "search" if self.scouts else None
        if not controlled:
            self.last_orders = baseline
            return baseline
        self.issued = tuple(orders)
        for order in orders:
            if order["action"] == "attack":
                self.attacks += 1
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

    def available(self, frame, army, baseline, rejected):
        visible = {actor["id"] for actor in frame["actors"] if not actor["own"]}
        for i, order in enumerate(self.last_orders):
            if i in rejected:
                continue
            if order["action"] == "attack":
                self.active_attacks[order["actor"]] = order["target"]
            elif order["action"] in FIELD_ACTIONS:
                self.active_attacks.pop(order["actor"], None)
        active = {unit["id"] for unit in army if not unit["idle"]}
        self.active_attacks = {uid: target for uid, target in self.active_attacks.items()
                               if uid in active and target in visible}
        allocated = {order["actor"] for order in baseline if order["action"] == "attack"}
        return ({unit["id"] for unit in army if unit["idle"]} | self.scouts) - (
            self.active_attacks.keys() | allocated
        )

    def support(self, tick, army, enemy, baseline, capacity):
        objectives = [actor for actor in enemy if not actor["weapons"]
                      and (actor["type"] in STATIC or actor["type"] == "mcv")]
        damage = {}
        for target in objectives:
            previous_hp, changed = self.damage.get(target["id"], (None, tick))
            damage[target["id"]] = target["hp"], changed if previous_hp == target["hp"] else tick
        self.damage = damage
        if tick < PURSUIT_TICK or not army:
            return []
        engaged = set(self.active_attacks.values())
        engaged.update(order["target"] for order in baseline if order["action"] == "attack")
        moving = {order["actor"] for order in baseline if order["action"] == "move"}
        candidates = [(gap(cell(unit), cell(target)), target["hp"], target["id"], unit["id"])
                      for target in objectives if target["id"] not in engaged
                      and tick - damage[target["id"]][1] >= NEGLECT_TICKS
                      for unit in army if unit["idle"] and unit["id"] not in moving
                      and gap(cell(unit), cell(target)) <= 12]
        if not candidates:
            return []
        _, _, target, _ = min(candidates)
        nearby = [uid for _, _, tid, uid in sorted(candidates) if tid == target]
        return [dict(actor=uid, action="attack", target=target) for uid in nearby[:min(2, capacity)]]

    def explore(self, frame, army, rejected, count):
        bounds = frame["map"]
        home_x, home_y = self.home or ((bounds["left"] if frame["slot"] == "Multi0"
                                      else bounds["right"] - 1), (bounds["top"] + bounds["bottom"]) // 2)
        enemy_base = bounds["left"] + bounds["right"] - 1 - home_x, home_y
        candidates = sorted(army, key=lambda actor: (
            actor["id"] not in self.scouts, gap(cell(actor), enemy_base),
            -(actor.get("speed") or 0), actor["id"],
        ))
        selected = candidates[:1] if count else []
        if selected and count == 2:
            selected.extend([unit for unit in candidates[1:]
                             if gap(cell(unit), cell(selected[0])) >= 8][:1])
        self.scouts = {unit["id"] for unit in selected}
        self.routes = {uid: route for uid, route in self.routes.items() if uid in self.scouts}
        orders = []
        for unit in selected:
            uid = unit["id"]
            waypoint = self.waypoint(frame, unit, uid in rejected, enemy_base)
            if waypoint is not None:
                orders.append(dict(actor=uid, action="move", x=waypoint[0], y=waypoint[1]))
        return orders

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
        other_goals = [route[0] for route in self.routes.values()]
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
                      if point != position and all(gap(point, other) >= 8 for other in other_goals)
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
