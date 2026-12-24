"""Blender-side proof for trails and roads that find their own way in editable
worlds. A route is walked here with this file's own steps over the meshes in the
scene: rays down for the ground, the road and its bridges, rays up for headroom.

    "$BLENDER_PATH" -b --factory-startup --python-exit-code 1 --python tests/routes.py -- [TestClass ...]
"""
# proof: in-blender
import hashlib
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
from gpu_mcp_bridge import ops
from gpu_mcp_bridge import ops_editable as E

TMP = tempfile.TemporaryDirectory()
ops.WORKSPACE = str(Path(TMP.name).resolve())
call = lambda op, **a: ops.OPS[op](a)
LAND = {"seed": 4, "size": 120, "resolution": 257, "ground": {"relief": 9, "feature_size": 45}}
RIVER = {"streams": [{"id": "brook", "points": [[4, 60], [0, 20], [5, -15], [0, -60]], "width": 4, "depth": 0.8}]}


def fresh(**change):
    call("reset_scene")
    return call("world_apply", world="Vale", change={**LAND, **change})


def change(**c):
    return call("world_apply", world="Vale", change=c)


def state(name=None):
    rows = {r["id"]: r for r in call("world_state", world="Vale")["routes"]}
    return rows if name is None else rows[name]


def line_of(name):
    """Where the tool says the middle of a route runs. Its heights are not taken from it but from the scene."""
    from gpu_mcp_bridge import route_math
    spec = E._book(bpy.data.collections["Vale"])["spec"]
    return route_math.found(spec)[name]["line"].copy()


def tris(o):
    ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
    me = ev.to_mesh()
    me.calc_loop_triangles()
    m = np.array(o.matrix_world)
    co = np.array([v.co[:] for v in me.vertices]).reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]
    f = np.array([t.vertices[:] for t in me.loop_triangles]).reshape(-1, 3)
    ev.to_mesh_clear()
    return co, f


def tree(*objects):
    co, f, n = [], [], 0
    for o in objects:
        c, t = tris(o)
        co.append(c)
        f.append(t + n)
        n += len(c)
    return BVHTree.FromPolygons(np.vstack(co).tolist(), np.vstack(f).tolist())


def parts(prefix, *ends):
    book = E._book(bpy.data.collections["Vale"])
    return [E.entity("Vale", i) for i in book["parts"] if i.startswith(prefix) and (not ends or i.endswith(ends))]


def walk(name, line=None, step=0.25):
    """Feet along a route: x, y and the height of the highest thing made to be walked on there."""
    line = line_of(name) if line is None else line
    s = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(line, axis=0).T))])
    t = np.linspace(0, s[-1], int(s[-1] / step) + 1)
    p = np.column_stack([np.interp(t, s, line[:, k]) for k in (0, 1)])
    floor = tree(E.entity("Vale", "ground"), *parts("", ".deck", ".surface"))
    z = []
    for x, y in p:
        hits = [floor.ray_cast((x + a, y + b, 500), (0, 0, -1))[0] for a, b in ((-0.03, 0), (0.03, 0), (0, 0.03), (0, -0.03))]  # a foot is wider than the gap between two planks
        z.append(max((h.z for h in hits if h is not None), default=math.nan))
    return np.column_stack([p, z]), t


def steepest(w, t, over=2.0):
    """The steepest rise per metre between feet a stride of `over` metres apart."""
    k = max(1, round(over / (t[1] - t[0])))
    return float(np.abs((w[k:, 2] - w[:-k, 2]) / (t[k:] - t[:-k])).max())


def tightest(line):
    """The smallest circle through any three places about two metres apart."""
    s = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(line, axis=0).T))])
    t = np.linspace(0, s[-1], int(s[-1] / 2) + 1)
    p = np.column_stack([np.interp(t, s, line[:, k]) for k in (0, 1)])
    a, b, c = p[:-2], p[1:-1], p[2:]
    la, lb, lc = (np.hypot(*(u - v).T) for u, v in ((b, a), (c, b), (c, a)))
    area = np.abs((b - a)[:, 0] * (c - a)[:, 1] - (b - a)[:, 1] * (c - a)[:, 0]) / 2
    return float((la * lb * lc / np.maximum(4 * area, 1e-9)).min())


def shore(p):
    """How far places are from the water, negative in it: from the ground's own attribute."""
    o = E.entity("Vale", "ground")
    a = np.empty(len(o.data.vertices), np.float32)
    o.data.attributes["shore"].data.foreach_get("value", a)
    n = round(math.sqrt(len(a)))
    a = a.reshape(n, n)
    i = np.clip(np.round((p[:, 0] + LAND["size"] / 2) / LAND["size"] * (n - 1)).astype(int), 0, n - 1)
    j = np.clip(np.round((p[:, 1] + LAND["size"] / 2) / LAND["size"] * (n - 1)).astype(int), 0, n - 1)
    return a[j, i]


def prints():
    out = {}
    for o in bpy.data.objects:
        if o.type == "MESH":
            co = np.empty(len(o.data.vertices) * 3, np.float32)
            o.data.vertices.foreach_get("co", co)
            out[o.name] = hashlib.sha256(co.tobytes() + np.array(o.matrix_basis, np.float32).tobytes()).hexdigest()
    return out


class Way(unittest.TestCase):
    def test_over_hills_never_steeper_than_asked(self):
        fresh(routes=[{"id": "trail", "from": [-52, -48], "to": [50, 46], "grade": 0.12}])
        w, t = walk("trail")
        self.assertTrue(np.isfinite(w).all())
        self.assertLess(math.dist(w[0, :2], (-52, -48)), 0.05)
        self.assertLess(math.dist(w[-1, :2], (50, 46)), 0.05)
        straight = np.array([[-52, -48], [50, 46]], float)
        over, s = walk("trail", straight)
        self.assertGreater(steepest(over, s), 0.2)  # straight ahead it would be much steeper
        self.assertLess(steepest(w, t), 0.125)

    def test_bends_are_as_wide_as_asked(self):
        fresh(routes=[{"id": "road", "from": [-52, -48], "to": [50, 46], "kind": "gravel", "width": 4, "bend": 9, "grade": 0.12}])
        self.assertGreater(tightest(line_of("road")), 9 * 0.93)
        self.assertLess(steepest(*walk("road")), 0.125)

    def test_says_where_it_cannot_go_and_what_would_do(self):
        call("reset_scene")
        steep = {**LAND, "ground": {"relief": 0}, "hills": [{"id": "peak", "at": [0, 0], "radius": 30, "height": 14}],
                 "routes": [{"id": "up", "from": [-55, 0], "to": [0, 0], "grade": 0.03, "dig": 0.3}]}
        got = call("world_plan", world="Vale", change=steep)["conflicts"]
        self.assertEqual([c["kind"] for c in got], ["no_way"])
        least = got[0]["least_grade"]
        self.assertGreater(least, 0.03)
        steep["routes"][0]["grade"] = least
        call("world_apply", world="Vale", change=steep)
        w, t = walk("up")
        self.assertLess(math.dist(w[-1, :2], (0, 0)), 0.05)
        self.assertLess(steepest(w, t), least * 1.05)


    def test_passes_the_places_it_is_told_to(self):
        fresh(routes=[{"id": "road", "from": [-40, 0], "via": [[0, 0]], "to": [0, 40], "kind": "gravel", "width": 3, "bend": 8, "grade": 0.2}])
        line = line_of("road")
        t = np.linspace(0, len(line) - 1, 20000)
        near = np.hypot(np.interp(t, np.arange(len(line)), line[:, 0]), np.interp(t, np.arange(len(line)), line[:, 1])).min()
        self.assertLess(near, 0.05)
        self.assertGreater(tightest(line), 8 * 0.93)

    def test_a_bend_wider_than_the_ground_goes_straight(self):
        fresh(ground={"relief": 0}, routes=[{"id": "road", "from": [-40, 0], "to": [40, 0], "bend": 1000}])
        self.assertLess(np.abs(line_of("road")[:, 1]).max(), 0.5)


class Water(unittest.TestCase):
    def test_builds_its_own_bridge_with_dry_feet_and_air_beneath(self):
        fresh(**RIVER, routes=[{"id": "trail", "from": [-50, 10], "to": [50, 0], "grade": 0.15}])
        self.assertEqual(len(state("trail")["bridges"]), 1)
        self.assertGreater(tightest(line_of("trail")), 2.5 * 0.9)
        w, t = walk("trail")
        self.assertLess(np.abs(np.diff(w[:, 2])).max(), 0.13)  # no gap and no step on the way over
        self.assertLess(steepest(w, t), 0.16)
        wet = shore(w) < 0
        self.assertTrue(wet.any())
        water = tree(E.entity("Vale", "brook.water"))
        under = tree(*parts("trail.bridge1.", ".frame", ".deck"))
        for x, y, _z in w[wet]:
            top = water.ray_cast((x, y, 500), (0, 0, -1))[0]
            low = under.ray_cast((x, y, -500), (0, 0, 1))[0]
            if top is not None and low is not None:
                self.assertGreater(low.z - top.z, 0.29)
        for b in state("trail")["bridges"]:
            self.assertGreater(shore(np.array([b["from"], b["to"]])).min(), 0.15)

    def test_no_ground_comes_up_through_a_bridge(self):
        fresh(**{**RIVER, "ground": {"relief": 13, "feature_size": 50}}, routes=[{"id": "road", "from": [-58, -20], "to": [58, -12], "kind": "paved", "width": 4.5}])
        bridge = state("road")["bridges"][0]
        a, b = np.array(bridge["from"]), np.array(bridge["to"])
        e = (b - a) / math.dist(a, b)
        soil, deck = tree(E.entity("Vale", "ground")), tree(*parts("road.bridge1.", ".deck"))
        gaps = []
        for t in np.arange(0.5, math.dist(a, b) - 0.4, 0.4):
            for off in (-2.2, -1, 0, 1, 2.2):
                x, y = a + e * t + np.array([-e[1], e[0]]) * off
                low = deck.ray_cast((x, y, -500), (0, 0, 1))[0]  # the underside of a plank
                if low is not None:
                    gaps.append(low.z - soil.ray_cast((x, y, 500), (0, 0, -1))[0].z)
        self.assertGreater(len(gaps), 100)
        self.assertGreater(min(gaps), 0)

    def test_a_brook_that_runs_higher_than_the_far_bank_stays_under_the_deck(self):
        fresh(seed=30, size=140, ground={"relief": 12, "feature_size": 60}, routes=[{"id": "road", "from": [-70, -7.8], "to": [31.1, 70], "kind": "paved", "width": 5.5}],
              streams=[{"id": "brook", "points": [[11.53, 70], [12.07, 0], [-8.72, -70]], "width": 4}])
        bridge = state("road")["bridges"][0]
        a, b = np.array(bridge["from"]), np.array(bridge["to"])
        e, long = (b - a) / math.dist(a, b), math.dist(a, b)
        under = tree(*[o for o in bpy.data.objects if o.type == "MESH" and (o == E.entity("Vale", "ground") or str(o.get(E.TAG, "")).endswith(".water"))])
        deck, gaps = tree(*parts("road.bridge1.", ".deck")), []
        for t in np.arange(0.5, long - 0.4, 0.4):
            for off in (-2.5, -1, 0, 1, 2.5):
                x, y = a + e * t + np.array([-e[1], e[0]]) * off
                low = deck.ray_cast((x, y, -500), (0, 0, 1))[0]
                if low is not None:
                    gaps.append(low.z - under.ray_cast((x, y, 500), (0, 0, -1))[0].z)
        self.assertGreater(len(gaps), 100)
        self.assertGreater(min(gaps), 0)
        way, t = walk("road")
        self.assertLess(steepest(way, t), state("road")["steepest"] + 0.03)  # and how steep that makes it is told

    def test_goes_over_a_bridge_that_is_there(self):
        fresh(**RIVER, bridges=[{"id": "old", "from": [-7, 38], "to": [12, 38], "width": 2}],
              routes=[{"id": "trail", "from": [-50, -10], "to": [50, -10], "via": ["old"]}])
        self.assertEqual(state("trail")["bridges"], [])
        line = line_of("trail")
        for end in ((-7, 38), (12, 38)):
            self.assertLess(np.hypot(*(line - end).T).min(), 0.3)

    def test_follows_a_bridge_it_passes_when_that_moves(self):
        fresh(**{**RIVER, "ground": {"relief": 0}}, bridges=[{"id": "old", "from": [-7, 38], "to": [12, 38], "width": 2}],
              routes=[{"id": "trail", "from": [-50, -10], "to": [50, -10], "via": ["old"]}])
        change(bridges=[{"id": "old", "from": [-8, 26], "to": [12, 26]}])
        line = line_of("trail")
        for end in ((-8, 26), (12, 26)):
            self.assertLess(np.hypot(*(line - end).T).min(), 0.3)

    def test_without_bridges_it_stays_on_its_side(self):
        call("reset_scene")
        got = call("world_plan", world="Vale", change={**LAND, **RIVER, "routes": [{"id": "trail", "from": [-50, 10], "to": [50, 0], "longest_bridge": 0}]})
        self.assertEqual([c["kind"] for c in got["conflicts"]], ["no_way"])


class Reserved(unittest.TestCase):
    def test_from_the_edge_to_the_door_round_what_stands(self):
        fresh(buildings=[{"id": "temple", "at": [30, 30], "turn": 20}, {"id": "shed", "at": [0, 0]}], routes=[])
        bpy.ops.mesh.primitive_cube_add(size=6, location=(14, 14, 4))
        bpy.context.object.name = "My statue"
        change(routes=[{"id": "trail", "from": [-50, -50], "to": "temple"}], layers=[{"id": "oaks", "kind": "oak", "count": 40, "spacing": 5}, {"id": "pines", "kind": "pine", "count": 90, "spacing": 3}])
        w, t = walk("trail")
        self.assertTrue(np.isfinite(w).all())
        for name, room in (("shed.", 0.7), ("temple.", 0.0)):
            walls = np.vstack([tris(o)[0][:, :2] for o in parts(name) if "step" not in o.name and "collision" not in o.name])
            self.assertGreater(min(np.hypot(*(walls - p).T).min() for p in w[:, :2]), room)
        near = np.vstack([tris(o)[0][:, :2] for o in parts("temple.")])
        self.assertLess(np.hypot(*(near - w[-1, :2]).T).min(), 2.0)
        box = np.abs(w[:, :2] - 14).max(1)
        self.assertGreater(box.min(), 3.7)
        # nothing hangs lower than a head over the middle or either edge
        things = [o for o in bpy.data.objects if o.type == "MESH" and o.name != "My statue" and o.visible_get()]
        dg = bpy.context.evaluated_depsgraph_get()
        side = np.gradient(w[:, :2], axis=0)
        side = np.column_stack([-side[:, 1], side[:, 0]]) / np.hypot(*side.T)[:, None]
        self.assertGreater(len(things), 5)
        for off in (-0.7, 0, 0.7):
            for p, n in zip(w[::4], side[::4]):
                x, y = p[:2] + n * off
                hit = bpy.context.scene.ray_cast(dg, (x, y, p[2] + 0.4), (0, 0, 1), distance=2.0)
                self.assertFalse(hit[0], f"{hit[4].name if hit[4] else ''} hangs over ({x:.1f}, {y:.1f})")

    def test_goes_round_a_copy_the_artist_put_down(self):
        fresh(ground={"relief": 0}, buildings=[{"id": "hut", "at": [0, 40]}])
        first = E.entity("Vale", "hut.base")
        o = first.copy()
        o.data = first.data.copy()
        bpy.context.scene.collection.objects.link(o)
        o.location.y -= 40
        bpy.context.view_layer.update()
        box = np.array([o.matrix_world @ Vector(v) for v in o.bound_box])
        change(routes=[{"id": "trail", "from": [-40, 0], "to": [40, 0]}])
        line = line_of("trail")
        inside = ((line > box[:, :2].min(0)) & (line < box[:, :2].max(0))).all(1)
        self.assertFalse(inside.any())

    def test_a_copy_left_on_top_of_the_road_does_not_move_it(self):
        fresh(routes=[{"id": "road", "from": [-45, 0], "to": [45, 0], "kind": "paved", "width": 4}])
        was = line_of("road")
        for first in parts("road", ".surface"):
            o = first.copy()
            o.data = first.data.copy()
            bpy.context.scene.collection.objects.link(o)
        change(season="autumn")
        self.assertTrue(np.array_equal(was, line_of("road")))

    def test_two_routes_meet_at_one_height(self):
        fresh(routes=[{"id": "road", "from": [-60, 0], "to": [60, 10], "kind": "paved", "width": 4}, {"id": "trail", "from": [10, 50], "to": "road"}, {"id": "lane", "from": [-20, 50], "to": [-15, -50], "kind": "gravel", "width": 3}])
        w, t = walk("trail")
        road = line_of("road")
        self.assertLess(np.hypot(*(road - w[-1, :2]).T).min(), 0.6)
        floor = tree(E.entity("Vale", "road.surface"))
        z = floor.ray_cast((*w[-1, :2], 500), (0, 0, -1))[0].z
        self.assertLess(abs(w[-1, 2] - z), 0.02)
        self.assertLess(np.abs(np.diff(w[:, 2])).max(), 0.2)  # over the kerb, no cliff
        soil = tree(E.entity("Vale", "ground"))
        near = road[np.hypot(*(road - w[-1, :2]).T) < 8]
        for x, y in near:
            for off in (-1.8, -0.9, 0, 0.9, 1.8):
                self.assertGreater(floor.ray_cast((x, y + off, 500), (0, 0, -1))[0].z, soil.ray_cast((x, y + off, 500), (0, 0, -1))[0].z)


class Road(unittest.TestCase):
    def test_the_ground_stays_under_the_road(self):
        for n in (257, 129):
            call("reset_scene")
            call("world_apply", world="Vale", change={**LAND, "resolution": n, "routes": [{"id": "road", "from": [-52, -48], "to": [50, 46], "kind": "paved", "width": 5}]})
            line = line_of("road")
            g, r = tree(E.entity("Vale", "ground")), tree(E.entity("Vale", "road.surface"))
            way = np.gradient(line, axis=0)
            way /= np.hypot(*way.T)[:, None]
            for off in (-2.3, -1, 0, 1, 2.3):
                for (x, y), (a, b) in zip(line[3:-3:3], way[3:-3:3]):
                    x, y = x - b * off, y + a * off
                    top, soil = r.ray_cast((x, y, 500), (0, 0, -1))[0], g.ray_cast((x, y, 500), (0, 0, -1))[0]
                    self.assertGreater(top.z, soil.z, (n, off, x, y))
                    self.assertLess(top.z - soil.z, 0.3)


class Odd(unittest.TestCase):
    """What trying many made-up worlds turned up."""

    def tearDown(self):
        LAND["size"] = 120

    def test_an_end_in_the_water_is_said_at_once(self):
        fresh(**RIVER)
        plan = call("world_plan", world="Vale", change={"routes": [{"id": "road", "from": [-50, 10], "to": [0.5, 20], "kind": "gravel", "width": 3}]})
        said = [c for c in plan["conflicts"] if c["kind"] == "no_way"]
        self.assertEqual(len(said), 1)
        self.assertIn("in the water", said[0]["say"])
        near = np.array(said[0]["dry_place"])
        self.assertLess(np.hypot(*(near - [0.5, 20])), 9)
        change(routes=[{"id": "road", "from": [-50, 10], "to": near.tolist(), "kind": "gravel", "width": 3}])
        self.assertGreater(state("road")["length_m"], 30)

    def test_a_route_that_joins_one_without_a_way(self):
        fresh(**RIVER, routes=[{"id": "road", "from": [-50, 10], "to": [50, 0], "kind": "gravel", "width": 3}, {"id": "trail", "from": [30, 40], "to": "road"}])
        asked = {"routes": [{"id": "road", "longest_bridge": 0}]}
        plan = call("world_plan", world="Vale", change=asked)
        said = {c["id"]: c["say"] for c in plan["conflicts"]}
        self.assertEqual(sorted(said), ["route:road", "route:trail"])
        self.assertIn("road has no way itself", said["route:trail"])
        call("world_apply", world="Vale", change=asked, resolve={"route:road": "allow", "route:trail": "allow"})
        self.assertIsNone(state("trail")["way"])
        change(routes=[{"id": "road", "longest_bridge": 40}])
        self.assertGreater(state("trail")["length_m"], 20)

    def test_a_bridge_that_lands_close_to_the_end(self):
        fresh(seed=3, ground={"relief": 9, "feature_size": 45, "erosion": 0.6}, springs=[{"id": "river", "width": 3}])
        change(routes=[{"id": "road", "from": [-54, -23.1], "to": [54, -25.5], "kind": "gravel", "width": 3.5}])
        w, t = walk("road")
        self.assertTrue(state("road")["bridges"])
        self.assertLess(np.hypot(*(w[-1, :2] - [54, -25.5])), 0.1)
        self.assertLess(steepest(w, t), 0.13)
        self.assertGreater(tightest(line_of("road")), 4.5)

    def test_on_ground_made_of_wide_faces(self):
        LAND["size"] = 1500
        fresh(seed=6, resolution=129, ground={"relief": 40, "feature_size": 340})
        change(routes=[{"id": "road", "from": [-675, -200], "to": [675, 300], "kind": "gravel", "width": 3.5}])
        ground, road = tree(E.entity("Vale", "ground")), tree(E.entity("Vale", "road.surface"))
        gaps = []
        for x, y in line_of("road")[2:-2:3]:
            up = road.ray_cast((x, y, 5000), (0, 0, -1))[0]
            gaps.append(up.z - ground.ray_cast((x, y, 5000), (0, 0, -1))[0].z)
        self.assertGreater(min(gaps), 0)  # the ground comes up through it nowhere
        foot = tris(E.entity("Vale", "road.surface"))[0].reshape(-1, 7, 3)[:, [0, 6]].reshape(-1, 3)
        self.assertLess(max(p[2] - ground.ray_cast((p[0], p[1], 5000), (0, 0, -1))[0].z for p in foot), 0)  # and its sides reach into it
        w, t = walk("road", step=1)
        self.assertLess(steepest(w, t, 8), 0.125)
        self.assertAlmostEqual(state("road")["ground_faces_m"], 1500 / 128, places=1)



class Corner(unittest.TestCase):
    ROADS = [{"id": "main", "from": [-56, -3], "to": [56, 5], "kind": "paved", "width": 6.5}, {"id": "side", "from": [4, -56], "to": [-4, 56], "kind": "paved", "width": 6}]

    def test_a_road_that_lies_wholly_on_an_earlier_one_is_no_error(self):
        flat = {"ground": {"relief": 0}, "routes": [{"id": "wide", "from": [-56, 0], "to": [56, 0], "kind": "paved", "width": 11}, {"id": "thin", "from": [-56, 0], "to": [56, 0], "kind": "gravel", "width": 3.4}]}
        got = fresh(**flat)
        self.assertTrue(any("thin" in n and "wide" in n for n in got["notes"]), got["notes"])  # it is said that nothing of it shows
        self.assertEqual({r["id"] for r in call("world_state", world="Vale")["routes"]}, {"wide", "thin"})
        change(routes=[{"id": "thin", "from": [-56, 30], "to": [56, 30]}])
        self.assertGreater(len(E.entity("Vale", "thin.surface").data.polygons), 50)

    def test_a_road_of_two_points_can_be_asked_about(self):
        fresh(ground={"relief": 0}, routes=[{"id": "drive", "from": [0, 0], "to": [6.2, 0], "kind": "gravel", "width": 3}])
        self.assertLess(state("drive")["length_m"], 7)

    def meeting(self, half):
        """Where the two roads cross, which way each runs there, and the four corners between their edges."""
        a, b = line_of("main"), line_of("side")
        a, b = (np.column_stack([np.interp(np.arange(0, len(p) - 1, 0.05), np.arange(len(p)), p[:, c]) for c in (0, 1)]) for p in (a, b))
        d = np.hypot(*(a[:, None] - b[None]).T).T
        i, j = np.unravel_index(d.argmin(), d.shape)
        da, db = ((p[min(k + 20, len(p) - 1)] - p[max(k - 20, 0)]) for p, k in ((a, i), (b, j)))
        da, db = da / np.hypot(*da), db / np.hypot(*db)
        skew = abs(da[0] * db[1] - da[1] * db[0])
        return a[i], da, db, [(a[i] + (u * da * half[1] + v * db * half[0]) / skew, (u * da + v * db) / np.hypot(*(u * da + v * db))) for u in (1, -1) for v in (1, -1)]

    def test_corners_are_rounded_so_that_a_car_can_turn(self):
        fresh(ground={"relief": 3, "feature_size": 60}, routes=self.ROADS)
        paved, ground = tree(*parts("", ".surface")), tree(E.entity("Vale", "ground"))
        for corner, out in self.meeting((3.25, 3.0))[3]:
            for far in (0.2, 0.5, 0.8):
                p = corner + out * far
                top, earth = paved.ray_cast((*p, 500), (0, 0, -1))[0], ground.ray_cast((*p, 500), (0, 0, -1))[0]
                self.assertIsNotNone(top, f"no road {far} m past the corner")
                self.assertGreater(top.z, earth.z)

    def test_no_kerb_runs_across_the_mouth_of_a_road(self):
        fresh(ground={"relief": 3, "feature_size": 60}, routes=self.ROADS)
        paved = tree(*parts("", ".surface"))
        mid, da, db, _ = self.meeting((3.25, 3.0))
        for side in (1, -1):
            for k in np.linspace(-2.2, 2.2, 11):
                z = [paved.ray_cast((*(mid + side * db * f + da * k), 500), (0, 0, -1))[0].z for f in np.linspace(2.4, 5.6, 65)]
                self.assertLess(np.abs(np.diff(z)).max(), 0.025)

    def test_a_road_that_ends_at_another_has_two_round_corners(self):
        fresh(ground={"relief": 3, "feature_size": 60}, routes=[self.ROADS[0], {**self.ROADS[1], "from": "main", "via": []}])
        paved = tree(*parts("", ".surface"))
        mid, da, db, corners = self.meeting((3.25, 3.0))
        for c, out in corners:
            if out @ db > 0:
                self.assertIsNotNone(paved.ray_cast((*(c + out * 0.5), 500), (0, 0, -1))[0])
        far = np.array([-da[1], da[0]]) * (-1 if -da[1] * db[0] + da[0] * db[1] > 0 else 1)
        z = [paved.ray_cast((*(mid + far * f), 500), (0, 0, -1))[0] for f in (2.9, 3.25, 3.32, 3.36)]
        self.assertGreater(max(h.z for h in z if h) - z[0].z, 0.05)  # the kerb on the far side goes on


class Meeting(unittest.TestCase):
    def test_a_road_that_crosses_another_after_a_bridge_ends_at_its_edge(self):
        from gpu_mcp_bridge import ops_routes, route_math as R
        flat = lambda n, line: {"r": {"id": n, "kind": "paved"}, "line": np.array(line, float), "s": M_s(line), "z": np.zeros(len(line)), "half": 3.0, "sink": 0.0, "spans": [], "bridges": []}
        M_s = lambda line: np.r_[0, np.cumsum(np.hypot(*np.diff(np.array(line, float), axis=0).T))]
        early = flat("early", [[60 + 0.0, y] for y in range(-20, 21, 2)])
        late = flat("late", [[x, 0.0] for x in range(0, 81, 2)])
        late["spans"] = [(10, 15, "new")]
        was, meet = R._stretches, R.meet
        try:
            R._stretches = lambda q: [(0, 10), (15, 40)]
            R.meet = lambda q, over, x, y, z: z
            got = ops_routes.surface(late, [early], 1)
        finally:
            R._stretches, R.meet = was, meet
        x = np.asarray(got["co"])[:, 0]
        self.assertFalse(((x > 57.5) & (x < 62.5)).any(), "the road runs on over the one that was there")

    def test_two_edges_side_by_side_do_not_cross(self):
        from gpu_mcp_bridge import route_math as R
        a, b = (np.column_stack([np.arange(50.0), np.full(50, y)]) for y in (0.0, 3.0))
        self.assertEqual(R._cross(a, b), [])
        self.assertEqual(R._cross(a, np.array([[10.5, -1.0], [10.5, 1.0]])), [(10.5, 0.5)])


class Gone(unittest.TestCase):
    """What a road ends at, joins or passes may be deleted, renamed or taken away without anything being asked about the road."""

    def start(self, **more):
        call("reset_scene")
        call("add_primitive", kind="cube", name="Shrine", size=3, location=[25, 10, 1.5])
        call("world_apply", world="Vale", change={**LAND, "routes": [{"id": "road", "from": [-45, 0], "to": "Shrine"}, {"id": "path", "from": [0, 45], "to": "road"}], **more})
        self.line = line_of("road")

    def test_the_road_stays_when_its_end_goes(self):
        def delete():
            bpy.data.objects.remove(bpy.data.objects["Shrine"])

        def rename():
            bpy.data.objects["Shrine"].name = "Temple"

        def carry_off():
            bpy.data.objects["Shrine"].location.x = 400

        for do in (delete, rename, carry_off):
            with self.subTest(do.__name__):
                self.start()
                path = line_of("path")
                do()
                self.assertEqual(state("road")["gone"], ["Shrine"])
                was = prints()
                plan = call("world_plan", world="Vale", change={"season": "autumn"})
                self.assertEqual(plan["conflicts"], [])
                got = change(season="autumn")
                self.assertTrue(np.array_equal(self.line, line_of("road")))
                self.assertTrue(np.array_equal(path, line_of("path")))
                self.assertTrue(any("road" in n and "Shrine" in n for n in got["notes"]), got["notes"])
                call("world_apply", world="Vale", undo=True, plan=call("world_plan", world="Vale", undo=True)["plan"])
                self.assertEqual(prints(), was)

    def test_it_can_still_be_changed_and_go_another_way(self):
        self.start()
        bpy.data.objects.remove(bpy.data.objects["Shrine"])
        at = self.line[len(self.line) // 2]
        change(buildings=[{"id": "hut", "at": at.tolist()}])
        new = line_of("road")
        self.assertGreater(np.hypot(*(new - at).T).min(), 2.0)
        self.assertLess(math.dist(new[-1], self.line[-1]), 0.5)
        change(routes=[{"id": "road", "width": 2.2}])
        self.assertLess(math.dist(line_of("road")[-1], self.line[-1]), 0.5)

    def test_naming_what_is_not_there_is_refused(self):
        self.start()
        bpy.data.objects.remove(bpy.data.objects["Shrine"])
        was = prints()
        with self.assertRaises(ops.OpError):
            change(routes=[{"id": "road", "to": "Shrine"}])
        self.assertEqual(prints(), was, "a refused road changed something")
        change(routes=[{"id": "road", "to": [20, -20]}])
        self.assertLess(math.dist(line_of("road")[-1], [20, -20]), 0.5)
        self.assertNotIn("gone", state("road"))

    def test_an_end_that_comes_back_is_followed_again(self):
        self.start()
        o = bpy.data.objects["Shrine"]
        o.name = "Temple"
        change(season="autumn")
        o.name = "Shrine"
        o.location.y = -20
        change(season="summer")
        self.assertLess(math.dist(line_of("road")[-1], [25, -20]), 5)

    def test_a_part_of_the_world_it_ends_at_or_joins_may_go(self):
        self.start(pads=[{"id": "square", "at": [-20, -30], "radius": 5, "level": 1}])
        change(routes=[{"id": "lane", "from": [30, -40], "to": "square"}])
        lane, path = line_of("lane"), line_of("path")
        call("world_apply", world="Vale", change={"pads": [{"id": "square", "remove": True}], "routes": [{"id": "road", "remove": True}]}, resolve={"on:Shrine": "leave"})
        self.assertLess(math.dist(line_of("lane")[-1], lane[-1]), 0.5)
        self.assertLess(math.dist(line_of("path")[-1], path[-1]), 0.5)
        change(routes=[{"id": "road", "from": [-45, 0], "to": [25, 0]}])  # now it comes after the path that joined it
        self.assertLess(math.dist(line_of("path")[-1], path[-1]), 0.5)

    def test_a_road_without_a_way_does_not_stop_the_world_either(self):
        call("reset_scene")
        call("add_primitive", kind="cube", name="Shrine", size=3, location=[40, 10, 1.5])
        call("world_apply", world="Vale", change={**LAND, **RIVER, "routes": [{"id": "road", "from": [-50, 10], "to": "Shrine", "longest_bridge": 0}]}, resolve={"route:road": "allow"})
        self.assertIsNone(state("road")["way"])
        bpy.data.objects.remove(bpy.data.objects["Shrine"])
        got = change(season="autumn")
        self.assertTrue(any("road" in n and "Shrine" in n for n in got["notes"]), got["notes"])
        self.assertEqual(state("road")["gone"], ["Shrine"])

    def test_a_bridge_it_passes_may_go(self):
        fresh(**RIVER, bridges=[{"id": "old", "from": [-7, 38], "to": [12, 38], "width": 2}],
              routes=[{"id": "trail", "from": [-50, -10], "to": [50, -10], "via": ["old"]}])
        got = change(bridges=[{"id": "old", "remove": True}])
        self.assertEqual(len(state("trail")["bridges"]), 1)
        self.assertTrue(any("trail" in n and "old" in n for n in got["notes"]), got["notes"])
        change(season="autumn")
        with self.assertRaises(ops.OpError):
            change(routes=[{"id": "trail", "via": ["old"]}])


class Editing(unittest.TestCase):
    def test_changes_elsewhere_leave_it_alone_and_one_in_its_way_moves_it(self):
        fresh(**RIVER, routes=[{"id": "trail", "from": [-50, 10], "to": [50, 0]}])
        rail = parts("trail.bridge1.", ".rail_left")[0]
        for v in list(rail.data.vertices)[:20]:
            v.co.z += 0.3
        rail.data.update()
        by_hand = prints()[rail.name]
        line = line_of("trail")
        change(hills=[{"id": "far", "at": [-48, -48], "radius": 8, "height": 2}])
        self.assertTrue(np.array_equal(line, line_of("trail")))
        self.assertEqual(prints()[rail.name], by_hand)
        at = line[len(line) // 6]
        got = change(buildings=[{"id": "hut", "at": [float(at[0]), float(at[1])]}])
        new = line_of("trail")
        self.assertGreater(np.hypot(*(new - at).T).min(), 2.0)
        self.assertTrue(any("trail" in n and "hut" in n for n in got["notes"]), got["notes"])

    def test_shift_moves_the_places_on_the_way_too(self):
        fresh(ground={"relief": 0}, routes=[{"id": "trail", "from": [-40, 0], "via": [[0, 12]], "to": [40, 0]}])
        ask = {"world": "Vale", "change": {"routes": [{"id": "trail", "shift": [0, 10]}]}}
        call("world_apply", **ask, plan=call("world_plan", **ask)["plan"])
        self.assertEqual(state("trail") and next(r for r in call("world_state", world="Vale")["description"]["routes"])["via"], [[0, 22]])
        self.assertLess(np.hypot(*(line_of("trail") - (0, 22)).T).min(), 0.5)

    def test_a_named_end_said_again_beside_a_stream_that_goes_too_far(self):
        fresh(ground={"relief": 0}, **RIVER, pads=[{"id": "square", "at": [-40, -40], "radius": 5, "level": 1}],
              bridges=[{"id": "old", "from": [-3, 38], "to": [8, 38], "width": 2}], routes=[{"id": "trail", "from": [-50, 30], "to": "square"}])
        got = call("world_plan", world="Vale", change={"streams": [{"id": "brook", "shift": [-5, 0]}], "routes": [{"id": "trail", "to": "square", "from": [-50, 20]}]})
        wet = next(c for c in got["conflicts"] if c["kind"] == "footing_in_water")
        self.assertEqual(wet["instead"]["routes"][0]["to"], "square")
        got = call("world_plan", world="Vale", change={"streams": [{"id": "brook", "shift": [-5, 0]}], "routes": [{"id": "trail", "to": [-30, 0]}]})
        self.assertIn("footing_in_water", [c["kind"] for c in got["conflicts"]])

    def test_a_file_from_a_newer_version_is_left_alone(self):
        fresh(routes=[{"id": "trail", "from": [-40, 0], "to": [40, 0]}])
        root = bpy.data.collections["Vale"]
        book = json.loads(root[E.BOOK])
        book["spec"]["moons"] = [{"id": "one"}]
        root[E.BOOK] = text = json.dumps(book)
        with self.assertRaisesRegex(ops.OpError, "newer.*moons"):
            change(season="autumn")
        self.assertEqual(root[E.BOOK], text)

    def test_a_step_from_a_newer_version_is_not_brought_back(self):
        fresh(routes=[{"id": "trail", "from": [-40, 0], "to": [40, 0]}])
        change(season="autumn")
        call("world_apply", world="Vale", undo=True, plan=call("world_plan", world="Vale", undo=True)["plan"])
        root = bpy.data.collections["Vale"]
        book = json.loads(root[E.BOOK])
        book["redo"][-1]["spec"]["moons"] = [{"id": "one"}]
        root[E.BOOK] = text = json.dumps(book)
        with self.assertRaisesRegex(ops.OpError, "newer.*moons"):
            call("world_plan", world="Vale", redo=True)
        self.assertEqual(root[E.BOOK], text)
        change(season="winter")  # going on from here is no trouble

    def test_undo_brings_back_every_point(self):
        fresh(**RIVER)
        was = prints()
        change(routes=[{"id": "trail", "from": [-50, 10], "to": [50, 0]}])
        self.assertNotEqual(prints(), was)
        call("world_apply", world="Vale", undo=True, plan=call("world_plan", world="Vale", undo=True)["plan"])
        self.assertEqual(prints(), was)

    def test_the_same_request_gives_the_same_way(self):
        ask = {"routes": [{"id": "trail", "from": [-50, 10], "to": [50, 0]}]}
        fresh(**RIVER, **ask)
        a = prints()
        fresh(**RIVER, **ask)
        self.assertEqual(prints(), a)

    def test_refuses_what_it_does_not_know(self):
        fresh()
        was = prints()
        for bad in ({"to": [500, 0]}, {"to": "nowhere"}, {"to": [10, 0], "kind": "rail"}, {"to": [10, 0], "grade": 9}, {"to": [10, 0], "line": [[0, 0]]}, {"to": [0.2, 0]}):
            with self.assertRaises(ops.OpError):
                change(routes=[{"id": "trail", "from": [0, 0], **bad}])
        self.assertEqual(prints(), was)


if __name__ == "__main__":
    unittest.main(argv=["routes", *(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])], verbosity=2)
