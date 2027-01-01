"""Information hiding and order translation around one Tokenplay seat."""

import copy
import json
import unittest

from model_arena.tests.test_tokenplay_controller_support import FakeModel, actor, building, frame, prefer, queue
from model_arena.tests.test_tokenplay_controller import battle

from model_arena.tokenplay import vocab as V
from model_arena.tokenplay.blind import BlindController
from model_arena.tokenplay.controller import make_controller


PLAYER = 7  # actor ID of the seat's player actor, which holds its production queues


class Probe:
    """Records what reaches the policy and replies with ``reply(frame)``."""

    def __init__(self, reply=lambda seen: []):
        self.reply, self.frames = reply, []

    def orders(self, seen):
        self.frames.append(seen)
        return self.reply(seen)


def match(offset=0, tick=4, enemies=(), frozen=(), born=(), targets=None):
    """A frame of one seat. ``offset`` is how far the occupied earlier seats push its actor IDs."""
    own = [building(200 + offset), actor(201 + offset, attackTargets=targets),
           actor(202 + offset, "harv", 26, 24, cargo=0), *(actor(ident, x=30) for ident in born)]
    return frame(tick, sorted([*own, *enemies], key=lambda a: a["id"]), frozen,
                 [queue(holder=PLAYER + offset // 6), queue("Infantry", holder=PLAYER + offset // 6)],
                 size=(9, 9), harvesterDeliveries=[dict(actor=202 + offset, delivered=0)])


def observe(*frames):
    probe = Probe()
    controller = BlindController(probe)
    for item in frames:
        controller.orders(item)
    return probe.frames


class BlindObservationTest(unittest.TestCase):
    def test_frames_before_contact_do_not_reveal_occupied_seats(self):
        first, second = observe(match(0)), observe(match(6))
        self.assertEqual(first, second)
        self.assertEqual([a["id"] for a in first[0]["actors"]], [1, 2, 3])

    def test_labels_do_not_count_hidden_production(self):
        few, many = (observe(match(), match(tick=8, born=[300 + hidden])) for hidden in (1, 40))
        self.assertEqual(few, many)

    def test_enemy_order_shows_nothing_about_creation_order(self):
        def contact(first, second, third, fourth):
            return observe(match(), match(
                tick=8, targets=sorted([first, second]),
                enemies=[actor(first, "3tnk", 50, 50, own=False), actor(second, "e1", 52, 50, own=False)],
                frozen=sorted([dict(id=third, type="powr", owner="Multi1", cellX=70, cellY=70, hp=None, maxHp=None),
                               dict(id=fourth, type="fact", owner="Multi1", cellX=74, cellY=70, hp=9, maxHp=9)],
                              key=lambda a: a["id"])))

        self.assertEqual(contact(90, 310, 91, 92), contact(310, 90, 92, 91))
        seen = contact(90, 310, 91, 92)[1]
        enemies = [a["id"] for a in seen["actors"] if not a["own"]]
        self.assertEqual(next(a for a in seen["actors"] if a["own"] and a["type"] == "e1")["attackTargets"], enemies)
        self.assertFalse({a["id"] for a in seen["frozen"]} & {a["id"] for a in seen["actors"]})

    def test_enemy_names_are_withheld(self):
        enemy = actor(90, own=False, owner="Multi3")
        frozen = dict(id=91, type="fact", owner="Multi3", cellX=70, cellY=70, hp=5, maxHp=9)
        seen = observe(match(enemies=[enemy], frozen=[frozen]))[0]
        self.assertNotIn("Multi3", json.dumps(seen))
        self.assertEqual({a["owner"] for a in seen["actors"] if a["own"]}, {"Multi0"})

    def test_an_enemy_keeps_its_label_in_and_out_of_fog(self):
        enemy = building(90, "fact", 70, 70, own=False)
        frozen = dict(id=90, type="fact", owner="Multi1", cellX=70, cellY=70, hp=5, maxHp=9)
        first, hidden, fogged, again = observe(match(enemies=[enemy]), match(tick=8), match(tick=12, frozen=[frozen]),
                                               match(tick=16, enemies=[enemy]))
        labels = {next(a["id"] for a in seen["actors"] if not a["own"]) for seen in (first, again)}
        self.assertEqual(labels, {fogged["frozen"][0]["id"]})
        self.assertEqual(hidden["frozen"], [])

    def test_only_listed_fields_reach_the_policy(self):
        source = match(enemies=[actor(90, own=False)], frozen=[dict(id=91, type="fact", owner="Multi1", secret=1)])
        source["map"]["spawns"] = [dict(x=10, y=10), dict(x=80, y=80)]
        places = [source, source["map"], source["grid"], source["economy"], source["economy"]["power"],
                  *source["actors"], *source["frozen"], *source["economy"]["queues"],
                  *source["economy"]["harvesterDeliveries"]]
        for place in places:
            place.update(secret=1)
        source.update(seed=77, players=["Multi0", "Multi1"], botOrders=[], botSquads={}, finalObservation={})
        seen = observe(source)[0]
        self.assertNotIn("secret", json.dumps(seen))
        self.assertEqual(seen.keys(), {"kind", "version", "slot", "episode", "tick", "map", "grid", "actors", "frozen",
                                       "economy", "rejectedOrders"})
        self.assertEqual(seen["map"]["spawns"], source["map"]["spawns"])
        self.assertEqual(seen["slot"], "Multi0")

    def test_missing_and_null_fields_stay_as_the_engine_sent_them(self):
        seen = observe(dict(kind="observation", tick=4, map=dict(left=1), actors=[actor(0, attackTargets=None)],
                            rejectedOrders=[dict(index=0, reason="invalid-target")]))[0]
        self.assertEqual(seen.keys(), {"kind", "tick", "map", "actors", "rejectedOrders"})
        self.assertEqual(seen["actors"][0], actor(1, attackTargets=None))
        self.assertEqual(seen["rejectedOrders"], [dict(index=0, reason="invalid-target")])

    def test_the_host_frame_is_not_changed(self):
        source = match(targets=[90], enemies=[actor(90, own=False)])
        before = copy.deepcopy(source)
        observe(source)
        self.assertEqual(source, before)

    def test_every_key_of_the_engine_serializer_is_kept_or_withheld_on_purpose(self):
        # Written by DuelPolicyProtocol.SerializeFrame for the record types of PolicyObservation and PolicyEconomy.
        unit = dict(x=1024, y=2048, z=0, cellX=21, cellY=5, hp=10, maxHp=20, facing=None, idle=None, speed=None,
                    legalActions=None, attackTargets=None, activity=None, cargo=None)
        source = dict(
            kind="observation", version=1, slot="Multi2", episode=1, tick=4, map=dict(left=1, top=1, right=97, bottom=97),
            actors=[dict(id=90, type="e1", own=False, owner="Multi3", **unit),
                    dict(id=202, type="harv", own=True, owner="Multi2", **{**unit, "attackTargets": [90], "cargo": 0})],
            projectiles=[], rejectedOrders=[dict(index=0, reason="invalid-target")],
            economy=dict(cash=0, resources=0, earned=0, spent=0, resourceCells=[dict(x=11, y=12)],
                         queues=[dict(actor=4, type="Building", buildable=[], current=None, ready=False, queued=[],
                                      placementMask="AAA=", placementBuilding=None, progress=0)],
                         harvesterDeliveries=[dict(actor=202, delivered=0)],
                         supportPowers=[dict(key="SovietSpyPlane", ready=True)], power=dict(provided=100, drained=0),
                         killsCost=0, deathsCost=0),
            frozen=[dict(id=91, type="fact", owner="Multi3", cellX=7, cellY=8, hp=None, maxHp=None)],
            grid=dict(width=1, height=1, cellsPerBin=3, explored=[9], visible=[9], resources=[0], passable=[9]))
        expected = copy.deepcopy(source)
        del expected["projectiles"], expected["economy"]["killsCost"]
        enemy, own = expected["actors"]
        expected["actors"] = [dict(own, id=1, attackTargets=[3]), dict(enemy, id=3, owner="Enemy")]
        expected["economy"]["queues"][0]["actor"] = 2
        expected["economy"]["harvesterDeliveries"][0]["actor"] = 1
        expected["frozen"][0].update(id=4, owner="Enemy")
        self.assertEqual(observe(source), [expected])


class BlindOrderTest(unittest.TestCase):
    def reply(self, orders, *frames):
        """Engine orders for ``orders(seen)``, answered to the last of ``frames``."""
        controller = BlindController(Probe(lambda seen: orders(seen) if seen["tick"] == frames[-1]["tick"] else []))
        return [controller.orders(item) for item in frames][-1]

    def test_orders_reach_the_actors_the_policy_meant(self):
        def orders(seen):
            unit = next(a for a in seen["actors"] if a["own"] and a["type"] == "e1")
            holder = seen["economy"]["queues"][1]["actor"]
            return [dict(actor=unit["id"], action="attack", target=unit["attackTargets"][0]),
                    dict(actor=holder, action="produce", queue="Infantry", item="e1"),
                    dict(actor=holder, action="support", item="SovietSpyPlane", x=3, y=4)]

        source = match(6, targets=[90], enemies=[actor(90, own=False)])
        self.assertEqual(self.reply(orders, source), [
            dict(actor=207, action="attack", target=90),
            dict(actor=PLAYER + 1, action="produce", queue="Infantry", item="e1"),
            dict(actor=PLAYER + 1, action="support", item="SovietSpyPlane", x=3, y=4)])

    def test_an_actor_seen_earlier_can_still_be_ordered(self):
        later = match(tick=8)
        later["actors"] = []
        self.assertEqual(self.reply(lambda seen: [dict(actor=2, action="stop")], match(), later),
                         [dict(actor=201, action="stop")])

    def test_values_that_are_no_label_cannot_address_engine_actors(self):
        # The engine rejects a null actor or target, so the order count and the rejection indices stay aligned.
        for value in (0, 201, -1, None, True, 1.0, "1"):
            with self.subTest(value=value):
                given = [dict(actor=value, action="stop"), dict(actor=2, action="attack", target=value)]
                self.assertEqual(self.reply(lambda seen: given, match()), [
                    dict(actor=None, action="stop"), dict(actor=201, action="attack", target=None)])
                self.assertIs(given[0]["actor"], value)

    def test_seats_do_not_share_labels(self):
        first, second = (BlindController(Probe(lambda seen: [dict(actor=1, action="stop")])) for _ in range(2))
        self.assertEqual(first.orders(match()) + second.orders(match(6)),
                         [dict(actor=200, action="stop"), dict(actor=206, action="stop")])

    def test_the_tokenplay_controller_plays_the_same_from_every_seat(self):
        model = dict(army_op=prefer(3, 1), army_cmd=prefer(3, 2), army_target=prefer(11, 3), air_gate=50.0,
                     gate=50.0, types=prefer(16, V.PRODUCE), selection=50.0)
        replies = []
        for offset in (0, 600):
            controller = BlindController(make_controller(FakeModel(**model), "Multi0", 1, [(20, 20), (80, 80)]))
            source = battle()
            for item in (*source["actors"], *source["frozen"]):
                item["id"] += offset
                item["attackTargets"] = [target + offset for target in item["attackTargets"] or ()] or None
            orders = controller.orders(source)
            self.assertIn(dict(actor=20 + offset, action="attack", target=50 + offset), orders)
            self.assertEqual({o["actor"] for o in orders if o["action"] == "produce"}, {99})
            replies.append([{**o, **{key: o[key] - offset for key in ("actor", "target") if key in o and "item" not in o}}
                            for o in orders])
        self.assertEqual(*replies)


if __name__ == "__main__":
    unittest.main()
