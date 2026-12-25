"""Blender-side proof for the traffic of an editable world. Everything is measured on the cars Blender would draw at a
frame, after modifiers: whether two of them touch, whether all wheels stand on the road, which side they keep, whether a
queue forms at a red light and clears again, and whether a frame looks the same opened alone.

    "$BLENDER_PATH" -b --factory-startup --python-exit-code 1 --python tests/traffic.py -- [TestClass ...]
"""
# proof: in-blender
import math
import sys
import tempfile
import unittest
from pathlib import Path

import bpy
import numpy as np
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
from gpu_mcp_bridge import ops
from gpu_mcp_bridge import ops_editable as E
from gpu_mcp_bridge import ops_traffic
from gpu_mcp_bridge import route_math as R
from gpu_mcp_bridge import shapes

TMP = tempfile.TemporaryDirectory()
ops.WORKSPACE = str(Path(TMP.name).resolve())
call = lambda op, **a: ops.OPS[op](a)
LAND = {"seed": 4, "size": 140, "resolution": 257, "ground": {"relief": 1.5, "feature_size": 60},
        "routes": [{"id": "main", "from": [-66, -3], "to": [66, 5], "kind": "paved", "width": 6.5}, {"id": "side", "from": [4, -66], "to": [-4, 66], "kind": "paved", "width": 6}]}
CARS = {"id": "cars", "on": ["main", "side"], "count": 10, "round": 60}


def fresh(**change):
    call("reset_scene")
    bpy.context.scene.render.fps = 24
    return call("world_apply", world="Vale", change={**LAND, **change})


def change(**c):
    return call("world_apply", world="Vale", change=c)


def plan(**c):
    return call("world_plan", world="Vale", change=c)


def state(name="cars"):
    return {r["id"]: r for r in call("world_state", world="Vale")["traffic"]}[name]


def ways(name="cars"):
    return E.entity("Vale", name + ".ways")


def drawn(frame, name="cars"):
    """The cars on the road at a frame: {car: points}. One that is not there yet is drawn with no size."""
    s = bpy.context.scene
    s.frame_set(int(frame), subframe=float(frame) % 1)
    o = ways(name)
    ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
    me = ev.to_mesh()
    co, who = np.empty(len(me.vertices) * 3), np.empty(len(me.vertices), np.int32)
    me.vertices.foreach_get("co", co)
    me.attributes["who"].data.foreach_get("value", who)
    ev.to_mesh_clear()
    co = co.reshape(-1, 3)
    return {int(w): co[who == w] for w in np.unique(who) if np.ptp(co[who == w], axis=0).max() > 0.5}


def body(name="cars"):
    return E.entity("Vale", name + ".body").data


def faces():
    me = body()
    me.calc_loop_triangles()
    t = np.empty(len(me.loop_triangles) * 3, np.int32)
    me.loop_triangles.foreach_get("vertices", t)
    return t.reshape(-1, 3).tolist()


def touching(cars, tri):
    trees = {k: BVHTree.FromPolygons(v.tolist(), tri) for k, v in cars.items()}
    return [(a, b) for a in cars for b in cars if a < b and np.linalg.norm(cars[a].mean(0) - cars[b].mean(0)) < 9 and trees[a].overlap(trees[b])]


def road_tree():
    co, tri = [], []
    for o in bpy.data.objects:
        if str(o.get(E.TAG, "")).endswith((".surface", ".deck", "/ground")):
            v, t = shapes.tris(o)
            tri.append(np.asarray(t) + sum(len(c) for c in co))
            co.append(v)
    return BVHTree.FromPolygons(np.vstack(co).tolist(), np.vstack(tri).tolist())


def attribute(name):
    me = body()
    v = np.empty(len(me.vertices) * 3, np.float32)
    me.attributes[name].data.foreach_get("vector", v)
    return v.reshape(-1, 3)


def mids(frames):
    """Middle of each car at each frame, or nothing where it is not on the road: [frame, car, xyz]."""
    n = state()["count"]
    out = np.full((len(frames), n, 3), np.nan)
    for i, f in enumerate(frames):
        for k, v in drawn(f).items():
            out[i, k] = (v.min(0) + v.max(0)) / 2
    return out


def wheels_stand(case):
    """All four wheels of every car touch the highest thing under them."""
    tree, hub = road_tree(), attribute("hub")
    rest = np.array([v.co for v in body().vertices])
    wheels = [np.flatnonzero((np.abs(hub - h) < 1e-4).all(1) & (rest[:, 2] < 1.0)) for h in np.unique(np.round(hub[np.abs(hub).sum(1) > 0], 4), axis=0)]
    case.assertEqual(len(wheels), 4)
    for f in range(1, 1441, 60):
        for car in drawn(f).values():
            for w in wheels:
                p = car[w][car[w][:, 2].argmin()]
                hits = [tree.ray_cast((p[0] + a, p[1] + b, p[2] + 1.5), (0, 0, -1))[0] for a, b in ((-0.04, -0.03), (0.05, 0.02), (-0.01, 0.05))]  # a tyre is wider than the gap between two planks
                case.assertLess(abs(max(h.z for h in hits if h is not None) - p[2]), 0.05, (f, p))


class Drive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.made = fresh(traffic=[CARS])
        cls.tri = faces()

    def test_all_find_room_and_the_numbers_are_told(self):
        got = state()
        self.assertEqual(got["count"], 10)
        self.assertGreater(got["closest_m"], 0.3)
        self.assertEqual(got["round_s"], 60)

    def test_no_two_touch_in_the_whole_round(self):
        for f in range(1, 1441, 10):
            self.assertEqual(touching(drawn(f), self.tri), [], f)

    def test_all_four_wheels_stand_on_the_road(self):
        wheels_stand(self)

    def test_they_keep_to_the_right(self):
        ways_ = R.found(E._book(E._root("Vale"))["spec"])
        a, seen = mids(range(1, 1441, 12)), 0
        for q in ways_.values():
            line = q["line"]
            for i in range(len(a) - 1):
                for k in range(a.shape[1]):
                    p, go = a[i, k], a[i + 1, k] - a[i, k]
                    if np.isnan(p).any() or np.isnan(go).any() or np.hypot(*p[:2]) < 14 or np.hypot(*go[:2]) < 0.2:
                        continue
                    j = int(np.hypot(*(line - p[:2]).T).argmin())
                    if np.hypot(*(line[j] - p[:2])) > 3.2 or not 2 < j < len(line) - 3:
                        continue
                    off = p[:2] - line[j]
                    self.assertGreater(off[0] * go[1] - off[1] * go[0], 0)
                    seen += 1
        self.assertGreater(seen, 100)

    def test_wheels_roll_and_do_not_slip(self):
        hub, limb = attribute("hub"), attribute("limb")
        rest = np.array([v.co for v in body().vertices])
        rear = np.flatnonzero((limb[:, 0] > 0) & (limb[:, 1] == 0))
        h = hub[rear[0]]
        w = rear[(np.abs(hub[rear] - h) < 1e-4).all(1)]
        radius = np.linalg.norm((rest[w] - h)[:, 1:], axis=1).max()
        rim = w[np.linalg.norm((rest[w] - h)[:, 1:], axis=1) > 0.9 * radius]
        checked = 0
        for f in range(100, 1300, 97):
            a, b = drawn(f), drawn(f + 0.25)
            for k in a.keys() & b.keys():
                go = np.linalg.norm(b[k][rim].mean(0) - a[k][rim].mean(0))
                if go < 0.02:
                    continue
                low = rim[a[k][rim][:, 2].argsort()[:2]]
                self.assertLess(np.linalg.norm(b[k][low] - a[k][low], axis=1).max(), 0.45 * go)  # the lowest points hardly move
                checked += 1
        self.assertGreater(checked, 10)

    def test_they_turn_like_cars(self):
        rest = np.array([v.co for v in body().vertices])
        front, back = rest[:, 1].argmin(), rest[:, 1].argmax()
        last = {}
        for f in range(200, 700, 4):
            cars = drawn(f)
            for k, v in cars.items():
                a = math.atan2(*(v[front] - v[back])[1::-1])
                if k in last:
                    self.assertLess(abs((a - last[k] + math.pi) % math.tau - math.pi), math.radians(16))
            last = {k: math.atan2(*(v[front] - v[back])[1::-1]) for k, v in cars.items()}

    def test_a_frame_opened_alone_is_the_same_and_the_round_closes(self):
        rows = {f: drawn(f) for f in range(300, 340)}
        for f in (333, 301, 320):
            drawn(1000)
            for k, v in drawn(f).items():
                np.testing.assert_array_equal(v, rows[f][k])
        a, b = drawn(100), drawn(1540)
        self.assertEqual(a.keys(), b.keys())
        for k in a:
            np.testing.assert_allclose(a[k], b[k], atol=5e-3)


class Bridge(unittest.TestCase):
    """A road that runs over water, on a bridge that arches."""
    BROOK = [{"id": "brook", "points": [[-30, 70], [-28, 0], [-30, -70]], "width": 6}]

    def test_wheels_stand_on_the_bridge_a_road_builds(self):
        fresh(streams=self.BROOK, traffic=[CARS])
        self.assertGreater(state()["count"], 5)
        wheels_stand(self)

    def test_wheels_stand_on_a_bridge_that_was_there(self):
        fresh(streams=self.BROOK, bridges=[{"id": "old", "from": [-39, -1], "to": [-17, 0], "width": 8, "rise": 1.8}], routes=[{**LAND["routes"][0], "via": ["old"]}, LAND["routes"][1]], traffic=[CARS])
        self.assertFalse([b for b in {r["id"]: r for r in call("world_state", world="Vale")["routes"]}["main"]["bridges"]])  # it goes over the old one
        wheels_stand(self)


class Lights(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fresh(traffic=[{**CARS, "count": 20, "signals": True}])
        cls.tri = faces()

    def test_a_queue_forms_at_red_and_clears(self):
        a = mids(range(1, 1441, 6))
        v = np.linalg.norm(np.diff(a, axis=0), axis=2) * 4
        still = v < 0.05
        self.assertGreater(still.sum(1).max(), 1)  # more than one waits at the same moment
        got = state()
        self.assertGreater(got["longest_wait_s"], 1.5)
        self.assertLess(got["longest_wait_s"], 40)
        self.assertEqual(got["arrive"], got["count"])  # none is stuck

    def test_nobody_touches_and_nobody_crosses_at_red(self):
        for f in range(1, 1441, 15):
            self.assertEqual(touching(drawn(f), self.tri), [], f)
        self.assertEqual(state()["ran_a_red_light"], 0)

    def test_the_lamps_show_what_the_cars_do(self):
        o = E.entity("Vale", "cars.lights")
        seen = set()
        for f in range(1, 1441, 40):
            bpy.context.scene.frame_set(f)
            me = o.evaluated_get(bpy.context.evaluated_depsgraph_get()).to_mesh()
            lit = np.empty(len(me.vertices), np.float32)
            me.attributes["lit"].data.foreach_get("value", lit)
            seen.add(tuple(np.flatnonzero(lit > 0.5)[:3].tolist()))
        self.assertGreater(len(seen), 1)


    def test_nobody_crosses_at_red_where_two_crossings_lie_close(self):
        fresh(routes=[LAND["routes"][0], {"id": "side", "from": [-6.5, -66], "to": [-6.5, 66], "kind": "paved", "width": 6}, {"id": "next", "from": [6.5, -66], "to": [6.5, 66], "kind": "paved", "width": 6}],
              traffic=[{**CARS, "on": ["main", "side", "next"], "count": 8, "signals": True}])
        got = state()
        self.assertGreaterEqual(got["count"], 4)
        self.assertEqual(got["ran_a_red_light"], 0)


class Artist(unittest.TestCase):
    def test_a_moved_road_takes_the_cars_along(self):
        fresh(traffic=[CARS])
        change(routes=[{"id": "main", "to": [60, 30]}])
        tree = road_tree()
        for v in drawn(400).values():
            p = v[v[:, 2].argmin()]
            self.assertLess(abs(tree.ray_cast((p[0], p[1], p[2] + 1.5), (0, 0, -1))[0].z - p[2]), 0.06)
        self.assertGreater(state()["count"], 4)

    def test_what_does_not_concern_them_leaves_them_alone(self):
        fresh(traffic=[CARS])
        a = drawn(300)
        change(season="autumn", layers=[{"id": "tufts", "kind": "grass", "count": 30}])
        b = drawn(300)
        for k in a:
            np.testing.assert_array_equal(a[k], b[k])

    def test_a_reshaped_body_is_driven_by_all_and_kept(self):
        fresh(traffic=[CARS])
        high = max(np.ptp(v[:, 2]) for v in drawn(300).values())
        me = body()
        for v in me.vertices:
            if v.co.z > 1.0:
                v.co.z += 0.4
        me.update()
        change(traffic=[{"id": "cars", "speed": 7}])
        self.assertGreater(max(np.ptp(v[:, 2]) for v in drawn(300).values()), high + 0.3)

    def test_wheels_follow_a_road_raised_by_hand(self):
        fresh(traffic=[CARS])
        for o in bpy.data.objects:
            if str(o.get(E.TAG, "")).endswith(".surface"):
                for v in o.data.vertices:
                    v.co.z += 0.3
                o.data.update()
        change(season="autumn")
        wheels_stand(self)

    def test_a_way_kept_by_hand_keeps_its_tables(self):
        """Tables of a road that was turned would point the cars across the way that stayed."""
        fresh(traffic=[CARS])
        me = ways().data
        me.vertices[0].co.z += 0.01
        me.update()
        tables = lambda: [np.array([v.vector[:] for v in ways().data.attributes[k].data]) for k in ops_traffic.TABLE]
        was = tables()
        for c in ({"routes": [{"id": "main", "to": [60, 30]}]}, {"traffic": [{"id": "cars", "speed": 6}]}):
            ask = {"world": "Vale", "change": c, "resolve": {"cars.ways:shape": "keep"}}
            got = call("world_apply", **ask, plan=call("world_plan", **ask)["plan"])
            for x, y in zip(was, tables()):
                np.testing.assert_array_equal(x, y)
            self.assertIn("keeps its old times", " ".join(got["notes"]))

    def test_a_change_of_light_later_asks_nothing_about_the_cars(self):
        """What the cars drive on is read from the plan the first time and from the scene the next: both must say the same."""
        fresh(traffic=[CARS])
        change(routes=[{"id": "side", "from": [9, -66], "to": [1, 66]}])
        for undone in (False, True):
            if undone:
                call("world_apply", world="Vale", undo=True, plan=call("world_plan", world="Vale", undo=True)["plan"])
            E.MADE.clear()  # as after opening the file again
            got = plan(light={"elevation": 25})
            self.assertFalse([k for k in str([got["create"], got["update"], got["remove"]]).split("'") if k.startswith("cars")], got)
            self.assertEqual(got["conflicts"], [])

    def test_slow_cars_stay_as_slow_as_asked(self):
        from gpu_mcp_bridge import traffic_math as T
        line = np.column_stack([np.linspace(0, 100, 201), np.zeros(201), np.zeros(201)])
        self.assertLessEqual(T.limits(line, 100, 0.5).max(), 0.5)
        self.assertGreaterEqual(T.limits(line, 100, 8).min(), 1.0)

    def test_removed_traffic_leaves_nothing(self):
        fresh(traffic=[CARS])
        change(traffic=[{"id": "cars", "remove": True}])
        self.assertIsNone(ways())
        self.assertFalse([c.name for c in bpy.data.collections if "cars" in c.name])


class Refuses(unittest.TestCase):
    def test_a_road_that_is_too_narrow_or_not_there_is_named(self):
        fresh(routes=[*LAND["routes"], {"id": "path", "from": [-60, 40], "to": [-20, 60], "width": 1.4}])
        for on, say in (["path"], "path"), (["nowhere"], "nowhere"):
            with self.assertRaisesRegex(ops.OpError, say):
                change(traffic=[{**CARS, "on": on}])

    def test_a_road_that_never_was_is_named_after_cars_drove_everywhere(self):
        fresh(traffic=[{**CARS, "on": None}])
        with self.assertRaisesRegex(ops.OpError, "nowhere"):
            change(traffic=[{"id": "cars", "on": ["nowhere"]}])

    def test_a_single_lane_is_driven_one_way_and_said(self):
        got = fresh(routes=[{**LAND["routes"][0], "width": 3.4, "kind": "gravel"}], traffic=[{**CARS, "on": ["main"], "count": 3}])
        self.assertIn("one way", " ".join(got["notes"]))
        self.assertGreater(state()["count"], 1)

    def test_more_than_fit_says_how_many(self):
        got = fresh(traffic=[{**CARS, "count": 120}])
        n = state()["count"]
        self.assertGreater(n, 8)
        self.assertLess(n, 120)
        self.assertIn(f"{n} of 120", " ".join(got["notes"]))

    def test_roads_that_run_on_top_of_each_other_are_named(self):
        twin = {"id": "twin", "from": [-66, 0], "to": [66, 9], "kind": "paved", "width": 6}
        with self.assertRaisesRegex(ops.OpError, "main and twin run on top of each other"):  # all the way: no car finds a way in
            fresh(routes=[LAND["routes"][0], twin], traffic=[{**CARS, "on": None}])
        got = fresh(routes=[LAND["routes"][0], *({**twin, "id": k, "from": [x, -66], "to": [x, 66]} for k, x in (("one", -6.5), ("two", 6.5)))], traffic=[{**CARS, "on": None}])
        self.assertRegex(" ".join(got["notes"]), "one and two run on top of each other")
        self.assertNotIn("on top of", " ".join(fresh(traffic=[CARS])["notes"]))

    def test_a_road_that_goes_later_is_told(self):
        fresh(traffic=[CARS])
        got = change(routes=[{"id": "side", "remove": True}])
        self.assertIn("side", " ".join(got["notes"]))
        self.assertGreater(state()["count"], 1)


if __name__ == "__main__":
    names = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    here = sys.modules[__name__]
    load = unittest.defaultTestLoader
    suite = unittest.TestSuite(load.loadTestsFromTestCase(getattr(here, n)) for n in names) if names else load.loadTestsFromModule(here)
    got = unittest.TextTestRunner(verbosity=2).run(suite)
    sys.exit(not got.wasSuccessful())
