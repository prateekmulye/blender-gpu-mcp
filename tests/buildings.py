"""Blender-side proof for the buildings toolset: rules make a temple, a workshop
and towns, and what an artist did to them stays. Everything is measured from the
scene with this file's own sums, not from a tool's reply.

    "$BLENDER_PATH" -b --factory-startup --python-exit-code 1 --python tests/buildings.py -- [TestClass ...]
"""
# proof: in-blender
import hashlib
import itertools
import math
import sys
import tempfile
import unittest
from pathlib import Path

import bpy
import mathutils
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
from gpu_mcp_bridge import ops
from gpu_mcp_bridge import ops_editable as E
from gpu_mcp_bridge import editable_plants as F

TMP = tempfile.TemporaryDirectory()
ops.WORKSPACE = str(Path(TMP.name).resolve())
call = lambda op, **a: ops.OPS[op](a)
LAND = {"size": 90, "resolution": 257, "ground": {"relief": 4, "feature_size": 35}}


def co(o, world=True):
    a = np.empty(len(o.data.vertices) * 3, np.float32)
    o.data.vertices.foreach_get("co", a)
    a = a.reshape(-1, 3).astype(float)
    m = np.array(o.matrix_world)
    return a @ m[:3, :3].T + m[:3, 3] if world else a


def part(name, world="World"):
    return E.entity(world, name)


def pose(o):
    return np.array(o.matrix_world).round(6).tobytes()


def print_of(o):
    me = o.data
    h = hashlib.sha256(np.array(o.matrix_basis, np.float32).tobytes())
    h.update(co(o, False).tobytes())
    for a in sorted(me.attributes, key=lambda a: a.name):
        if a.data_type in ("FLOAT_COLOR", "BYTE_COLOR"):
            v = np.empty(len(a.data) * 4, np.float32)
            a.data.foreach_get("color", v)
            h.update(a.name.encode() + v.tobytes())
    h.update(repr([m.name if m else None for m in me.materials]).encode())
    return h.hexdigest()


def everything():
    return {o.name: print_of(o) for o in bpy.data.objects if o.type == "MESH" and o.users_scene}


def box(name, at, size, parent=None):
    import bmesh
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1)
    bmesh.ops.scale(bm, vec=size, verts=bm.verts)
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(o)
    o.location = at
    bpy.context.view_layer.update()
    return o


def swap(change, resolve=None, world="World", **more):
    ask = {"world": world, **({"change": change} if change is not None else {}), **more}
    plan = call("world_plan", **ask, resolve=resolve or {})
    return call("world_apply", **ask, resolve=resolve or {}, plan=plan["plan"])


class Fresh(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)

    def refused(self, op, words, **a):
        with self.assertRaises(ops.OpError) as e:
            call(op, **a)
        for w in words.split("|"):
            self.assertIn(w, str(e.exception))


class Temple(Fresh):
    """The case from the backlog: a temple goes from three to five bays."""

    def setUp(self):
        super().setUp()
        call("world_apply", world="World", change=LAND)
        call("building_make", id="temple", style="temple", at=[4, 6], turn=20)

    def posts(self):
        out = {}
        for o in bpy.data.objects:
            t = o.get(E.TAG, "")
            if ".post." in t:
                _p, _s, x, y = t.split("/")[1].split(".")[1:]
                out[int(x), int(y)] = np.array(o.matrix_world.translation)
        return out

    def test_three_to_five_bays(self):
        # What an artist did: a lantern of their own under the front beam, paint on a post, a window slid along its wall.
        door = np.array(part("temple.front.1.0.door").matrix_world.translation)
        lantern = box("my lantern", door + [0, 0, 0], (0.3, 0.3, 0.4))
        roof = part("temple.front.1.wall")
        lantern.parent, lantern.matrix_parent_inverse = roof, roof.matrix_world.inverted()
        lantern.location = door + np.array([math.sin(math.radians(20)), -math.cos(math.radians(20)), 0]) * 0.75 + [0, 0, 2.2]
        post = part("temple.post.1.1.-1")
        c = post.data.attributes["tint"]
        v = np.empty(len(c.data) * 4, np.float32)
        c.data.foreach_get("color", v)
        v.reshape(-1, 4)[: len(c.data) // 2] = [0.02, 0.2, 0.5, 1]
        c.data.foreach_set("color", v)
        window = part("temple.front.1.1.window")
        window.location.z += 0.21
        bpy.context.view_layer.update()
        kept = {o.name: print_of(o) for o in (lantern, post, window)}
        where = pose(lantern)
        before, then = self.posts(), everything()
        tiles = len(co(part("temple.roof.tiles")))

        r = swap({"buildings": [{"id": "temple", "bays": 5}]})
        bpy.context.view_layer.update()
        self.assertEqual({k: print_of(bpy.data.objects[k]) for k in kept}, kept)
        self.assertEqual(pose(lantern), where)
        self.assertEqual(r["conflicts"], [])
        # Posts line up: one straight row, 3 m apart, and those that stay have not moved.
        after = self.posts()
        front = np.array([after[i, -1] for i in range(-2, 4)])
        step = np.diff(front, axis=0)
        self.assertLess(np.abs(np.linalg.norm(step, axis=1) - 3.0).max(), 1e-4)
        self.assertLess(np.abs(np.cross(step[:-1], step[1:])).max(), 1e-4)
        same = [k for k in before if k in after and k[1] in (-1, 2) and k[0] in range(-1, 3)]
        self.assertEqual(len(same), 8)
        for k in same:
            self.assertLess(np.abs(before[k] - after[k]).max(), 1e-6)
        self.assertGreater(len(co(part("temple.roof.tiles"))), tiles * 1.15)
        self.eaves()
        self.openings()
        # And back, exactly, and forward again, exactly.
        five = everything()
        swap(None, undo=True)
        self.assertEqual(everything(), then)
        swap(None, redo=True)
        self.assertEqual(everything(), five)

    def eaves(self):
        """The lowest tiles run along the curved edge of the roof under them, corner to corner."""
        tiles, deck = part("temple.roof.tiles"), part("temple.roof.frame")
        turn = mathutils.Matrix.Rotation(math.radians(-20), 3, "Z")
        a, b = (co(o) @ np.array(turn).T for o in (tiles, deck))
        edge = a[:, 1].min()
        half = np.abs(a[a[:, 1] < edge + 0.3][:, 0] - a[:, 0].mean()).max()
        rise = []
        for x in np.linspace(-half * 0.92, half * 0.92, 25) + a[:, 0].mean():
            t = a[(a[:, 1] < edge + 0.35) & (np.abs(a[:, 0] - x) < 0.35)][:, 2]
            d = b[(b[:, 1] < edge + 0.45) & (np.abs(b[:, 0] - x) < 0.6)][:, 2]
            self.assertTrue(len(t) and len(d), x)
            gap = t.min() - d.max()
            self.assertLess(abs(gap), 0.3, f"tiles {gap:.2f} m off the eave at {x:.1f}")
            rise.append(t.min())
        self.assertGreater(rise[0] - min(rise), 0.25)  # the corners do lift
        self.assertLess(abs(rise[0] - rise[-1]), 0.05)

    def openings(self):
        """A straight line through the middle of every window and door meets only what fills it."""
        dg = bpy.context.evaluated_depsgraph_get()
        n = 0
        for o in list(bpy.data.objects):
            t = o.get(E.TAG, "")
            if not t.endswith((".window", ".door")):
                continue
            a = co(o)
            mid = (a.min(0) + a.max(0)) / 2
            out = np.array(o.matrix_world)[:3, 1] * -1
            own = t.rpartition(".")[0]
            at = mathutils.Vector(mid + out * 0.6)
            for _ in range(20):
                hit, where, _nor, _i, q, _m = bpy.context.scene.ray_cast(dg, at, mathutils.Vector(-out), distance=float((mathutils.Vector(mid - out * 0.5) - at).dot(mathutils.Vector(-out))))
                if not hit:
                    break
                self.assertEqual(q.get(E.TAG, q.name).rpartition(".")[0], own, f"{q.name} stands across {o.name}")
                at = where + mathutils.Vector(-out) * 1e-3
            n += 1
        self.assertGreaterEqual(n, 10)

    def test_a_window_turned_by_hand_is_yours(self):
        w = part("temple.left.1.0.window")
        w.rotation_euler.z += 0.1
        bpy.context.view_layer.update()
        row = next(p for p in call("world_state", world="World")["parts"] if p["id"] == "temple.left.1.0.window")
        self.assertEqual(row["edited"], ["place"])
        plan = call("world_plan", world="World", change={"buildings": [{"id": "temple", "bays": 5}]})
        self.assertEqual([c["id"] for c in plan["conflicts"]], ["temple.left.1.0.window:place"])
        was = np.array(w.matrix_world)
        swap({"buildings": [{"id": "temple", "bays": 5}]}, {"temple.left.1.0.window:place": "carry"})
        bpy.context.view_layer.update()
        now = np.array(w.matrix_world)
        self.assertLess(np.abs(was[:3, :3] - now[:3, :3]).max(), 1e-5)
        self.assertAlmostEqual(float(np.linalg.norm(now[:3, 3] - was[:3, 3])), 3.0, 4)

    def test_nothing_reads_as_edited_after_making(self):
        for turn in (0, 90, 137.5, 270, -45):
            swap({"buildings": [{"id": "temple", "turn": turn}]})
            self.assertEqual([p["id"] for p in call("world_state", world="World")["parts"] if p.get("edited")], [])

    def test_your_things_are_asked_about(self):
        a = part("temple.right.1.wall")
        at = co(a).mean(0)
        lamp = box("wall lamp", at + np.array([math.cos(math.radians(20)), math.sin(math.radians(20)), 0]) * 0.12, (0.2, 0.2, 0.3))
        plan = call("world_plan", world="World", change={"buildings": [{"id": "temple", "bays": 5}]})
        self.assertIn("wall lamp", str([c["id"] for c in plan["conflicts"]]))
        r = call("building_make", id="temple", bays=5)
        self.assertFalse(r["changed"])
        where = pose(lamp)
        r = call("building_make", id="temple", bays=5, resolve={c["id"]: "leave" for c in r["conflicts"]})
        self.assertTrue(r["changed"])
        self.assertEqual(pose(lamp), where)

    def test_plants_keep_off_and_water_is_asked_about(self):
        swap({"layers": [{"id": "stones", "kind": "rock", "density": 0.4, "spacing": 1.0}]})
        p = co(part("stones"))
        c, s = math.cos(math.radians(-20)), math.sin(math.radians(-20))
        u, v = (p[:, 0] - 4) * c - (p[:, 1] - 6) * s, (p[:, 0] - 4) * s + (p[:, 1] - 6) * c
        a = part("temple.base")
        b = co(a, False)
        self.assertFalse(((np.abs(u) < b[:, 0].max()) & (v > b[:, 1].min()) & (v < b[:, 1].max())).any())
        swap({"layers": [{"id": "trees", "kind": "broadleaf", "density": 0.03, "spacing": 4, "size": 8}]})
        t = co(part("trees"))
        u, v = (t[:, 0] - 4) * c - (t[:, 1] - 6) * s, (t[:, 0] - 4) * s + (t[:, 1] - 6) * c
        off = np.hypot(np.maximum(np.abs(u) - b[:, 0].max(), 0), np.maximum(np.maximum(b[:, 1].min() - v, v - b[:, 1].max()), 0))
        self.assertGreater(len(t), 60)
        self.assertGreater(off.min(), 2.6)  # the crown of the smallest tree, not only its trunk, stays out of the walls
        swap({"layers": [{"id": "trees", "remove": True}]})
        for kind in ("oak", "maple", "birch", "blossom", "pine", "bush"):
            size = 2 if kind == "bush" else 8
            swap({"layers": [{"id": kind, "kind": kind, "density": 0.05, "spacing": 2.5, "size": size}]})
            o = part(kind)
            t, n = co(o), len(o.data.vertices)
            which, grow = np.empty(n, np.int32), np.empty(n, np.float32)
            o.data.attributes["variant"].data.foreach_get("value", which)
            o.data.attributes["grow"].data.foreach_get("value", grow)
            reach = np.array([F.crown_of_mesh(part(f"{kind}.{i}"))[0] for i in range(which.max() + 1)])
            u, v = (t[:, 0] - 4) * c - (t[:, 1] - 6) * s, (t[:, 0] - 4) * s + (t[:, 1] - 6) * c
            off = np.hypot(np.maximum(np.abs(u) - b[:, 0].max(), 0), np.maximum(np.maximum(b[:, 1].min() - v, v - b[:, 1].max()), 0))
            self.assertGreater(n, 200)
            self.assertGreater((off - reach[which] * grow).min(), 0, kind)  # no leaf of any tree reaches the walls
            swap({"layers": [{"id": kind, "remove": True}]})
        plan = call("world_plan", world="World", change={"ponds": [{"id": "pond", "at": [4, 6], "radius": 9}]})
        kinds = {c["kind"] for c in plan["conflicts"]}
        self.assertIn("water", " ".join(c["id"] + " " + c["kind"] for c in plan["conflicts"]), kinds)


class Rules(Fresh):
    def test_the_same_rules_make_a_workshop(self):
        r = call("building_make", id="shop1", style="workshop", at=[0, 0])
        self.assertEqual(r["bays"], [4, 2])
        names = {o[E.TAG].split("/")[1] for o in bpy.data.objects if E.TAG in o}
        for want in ("shop1.base", "shop1.roof.tiles", "shop1.front.1.0.door", "shop1.front.1.0.leaf1", "shop1.chimney"):
            self.assertIn(want, names)
        self.assertTrue(call("building_check")["ok"], call("building_check")["problems"])

    def test_every_style_is_sound_closed_and_checked(self):
        from gpu_mcp_bridge.building_math import STYLES
        for i, s in enumerate(STYLES):
            call("building_make", id=s, style=s, at=[i * 40, 0], collision=True)
        for o in bpy.data.objects:
            if o.type == "MESH":
                self.assertFalse(o.data.validate(verbose=False), o.name)
                self.assertTrue(np.isfinite(co(o)).all())
        r = call("building_check", id="temple")
        self.assertTrue(r["ok"], r["problems"])
        for s in STYLES:
            r = call("building_check", id=s)
            self.assertTrue(r["ok"], (s, r["problems"]))
            self.assertIn("landing", r["sockets"])
        c = part("workshop.collision")
        self.assertTrue(c.hide_render)
        self.assertLess(len(c.data.vertices), 400)

    def test_the_front_door_is_measured_and_a_too_low_one_is_named(self):
        call("building_make", id="home", style="house", at=[0, 0], turn=35)
        call("building_make", id="hut", style="shed", at=[30, 0])
        r = call("building_check", id="home")
        self.assertTrue(r["ok"], r["problems"])
        self.assertNotIn("note", r["front_door"])
        frame = part("home.front.1.0.door")
        p = np.array([v.co[:] for v in frame.data.vertices])
        self.assertTrue(0.8 < r["front_door"]["clear_width"] < np.ptp(p[:, 0]), r["front_door"])
        self.assertTrue(1.9 < r["front_door"]["clear_height"] < 2.2, r["front_door"])
        self.assertIn("duck", call("building_check", id="hut")["front_door"]["note"])
        for v in frame.data.vertices:  # somebody pulls the frame down
            v.co.z -= 0.6
        frame.data.update()
        bpy.context.view_layer.update()
        r = call("building_check", id="home")
        self.assertIn(("door_too_small", "home.front.1.0.door"), {(q["kind"], q["about"]) for q in r["problems"]})
        self.assertLess(r["front_door"]["clear_height"], 1.6)

    def test_openings_colors_and_going_back_to_the_rules(self):
        call("building_make", id="a", style="cottage", at=[0, 0])
        self.assertIsNotNone(part("a.front.1.1.window"))
        call("building_make", id="a", openings={"front.1.1": "door"}, colors={"wall": "#3366aa"})
        self.assertIsNone(part("a.front.1.1.window"))
        self.assertIsNotNone(part("a.front.1.1.leaf1"))
        r = call("building_make", id="a", openings={"front.1.1": None})
        self.assertTrue(r["changed"])
        self.assertIsNotNone(part("a.front.1.1.window"))
        d = E._book(bpy.data.collections["World"])["spec"]["buildings"][0]
        self.assertAlmostEqual(d["colors"]["wall"][2], 0.40198, 4)
        self.assertFalse(call("building_make", id="a", style="cottage")["changed"])

    def test_a_building_stands_on_the_floor_that_is_there(self):
        box("stage", (0, 0, 1.0), (40, 40, 2.0))
        r = call("building_make", id="hut", style="shed", at=[0, 0])
        self.assertAlmostEqual(r["level"], 2.0, 4)
        self.assertEqual([c.name for c in bpy.data.objects["stage"].users_collection], ["Scene Collection"])

    def test_the_start_up_cube_is_not_a_floor(self):
        box("Cube", (0, 0, 0), (2, 2, 2))
        r = call("building_make", id="temple", style="temple", bays=3)
        self.assertEqual(r["level"], 0.0)
        self.assertEqual([n for n in r["notes"] if n.startswith("Cube ")], r["notes"])
        self.assertEqual(len(r["notes"]), 1)
        self.assertEqual(call("building_make", id="temple", bays=5)["notes"], [])

    def test_a_walk_that_starts_indoors_starts_outside(self):
        call("building_make", id="temple", style="temple", bays=3)
        r = call("building_check", id="temple", **{"from": [0, 0]})
        self.assertTrue(r["ok"], r["problems"])
        self.assertIn("inside temple", r["note"])
        self.assertNotIn("note", call("building_check", id="temple", **{"from": [0, -14]}))

    def test_houses_that_belong_to_no_town_are_walked_to_as_well(self):
        swap({**LAND, "buildings": [{"id": "a", "style": "house", "at": [-25, 20]}, {"id": "b", "style": "cottage", "at": [22, 24]}]})
        r = call("building_check")
        self.assertTrue(r["ok"], r["problems"])
        self.assertEqual({k for w in r["walk"] for k in w["reached"]}, {"a", "b"})
        self.assertEqual({k for k in call("building_check", **{"from": [0, 0]})["walk"]["reached"]}, {"a", "b"})
        swap({"towns": [{"id": "row", "layout": "street", "houses": 2, "at": [0, -15]}]})
        r = call("building_check")
        self.assertEqual({k for w in r["walk"] for k in w["reached"]}, {"a", "b", "row.1", "row.2"})
        x, y = call("building_check", id="b")["sockets"]["landing"][:2]
        box("Skip", (x, y - 0.6, 1.0), (5, 3, 6))
        self.assertEqual({q["about"] for q in call("building_check")["problems"] if q["kind"] == "no_way_there"}, {"b"})

    def test_a_ring_of_fences_round_the_way_in_is_seen(self):
        """The walk may go six metres round its start, so what stands there has to be known too."""
        swap({**LAND, "buildings": [{"id": "a", "style": "house", "at": [0, 0], "bays": [3, 2], "bay": 2.4, "storeys": 1, "plinth": 0, "porch": "none"}]})
        r = call("building_check")
        self.assertTrue(r["ok"], r["problems"])
        x, y = r["sockets"]["landing"][:2]
        for i, (at, size) in enumerate((((x - 2, y - 5.5, 1.5), (0.2, 7.2, 3)), ((x + 2, y - 5.5, 1.5), (0.2, 7.2, 3)), ((x, y - 2, 1.5), (4.2, 0.2, 3)), ((x, y - 9, 1.5), (4.2, 0.2, 3)))):
            box(f"Fence {i}", at, size)
        self.assertIn(("no_way_there", "a"), {(q["kind"], q["about"]) for q in call("building_check")["problems"]})

    def test_joined_to_a_bridge_and_to_a_neighbour(self):
        swap({**LAND, "ground": {"relief": 0.5, "feature_size": 40}, "streams": [{"id": "brook", "points": [[-40, 0], [40, 0]], "width": 5}], "bridges": [{"id": "bridge", "from": [0, -6], "to": [0, 6]}],
              "buildings": [{"id": "tea", "style": "teahouse", "join": "bridge.to"}, {"id": "annex", "style": "shed", "join": "tea.right"}]})
        s = call("building_check", id="tea")["sockets"]
        self.assertLess(math.dist(s["landing"][:2], (0, 6)), 1.3)
        at = part("tea.base").matrix_world.translation.copy()
        swap({"bridges": [{"id": "bridge", "to": [3, 7]}]})
        self.assertGreater((part("tea.base").matrix_world.translation - at).length, 1.0)
        a, b = (call("building_check", id=i)["sockets"] for i in ("tea", "annex"))
        gap = np.array(a["right"][:2]) - np.array(b["left"][:2])
        way = np.array(a["right"][:2]) - np.array(a["left"][:2])
        self.assertLess(abs(gap @ way / np.linalg.norm(way)), 0.02)

    def test_refusals_say_what_would_work(self):
        self.refused("building_make", "style|temple|workshop", id="x", style="castle")
        self.refused("building_make", "bays", id="x", style="temple", bays=0)
        self.refused("building_make", "front.1.0", id="x", style="house", openings={"door": "window"})
        self.refused("building_make", "at most 480", id="x", style="apartment", bays=[40, 40])
        self.refused("building_make", "no building or bridge", id="x", style="house", join="nothing.left")
        self.refused("town_make", "layout|market", id="t", layout="maze")
        self.refused("town_make", "lots", id="t", lots={"1": {"turn": 4}})
        self.refused("building_check", "no editable world")
        self.assertFalse([c for c in bpy.data.collections if c.get(E.BOOK)])

    def test_two_buildings_in_one_place(self):
        call("building_make", id="a", style="cottage", at=[0, 0])
        r = call("building_make", id="b", style="cottage", at=[3, 0])
        self.assertEqual([c["kind"] for c in r["conflicts"]], ["buildings_overlap"])
        self.assertFalse(r["changed"])
        self.assertIsNone(E._find(E._book(bpy.data.collections["World"])["id"]).get("b.base"))


class Towns(Fresh):
    def town(self, **a):
        call("world_apply", world="World", change=LAND | {"size": 130})
        r = call("town_make", id="town", at=[0, 0], **a)
        self.assertTrue(r["changed"], r)
        return r

    def sound(self, layout, look, least):
        self.town(layout=layout, look=look)
        r = call("building_check")
        self.assertEqual(r["problems"], [])
        self.assertEqual(r["walk"]["not_reached"], [])
        self.assertGreaterEqual(len(r["walk"]["reached"]), least)
        return r

    def test_street(self):
        self.sound("street", "village", 10)

    def test_crossroads(self):
        self.sound("crossroads", "temple_town", 12)

    def test_apartments(self):
        self.sound("apartments", "old_town", 3)

    def test_market(self):
        r = self.sound("market", "old_town", 16)
        self.assertIn("town.stall1", r["walk"]["reached"])
        # Buildings of a town do not stand in each other: measured from their walls.
        from gpu_mcp_bridge.town_math import overlap
        rects = {}
        for o in bpy.data.objects:
            t = o.get(E.TAG, "").split("/")[-1]
            if t.endswith(".body") and "stall" not in t:
                p = co(o, False)
                c = np.array([(p[:, 0].min(), p[:, 1].min(), 0), (p[:, 0].max(), p[:, 1].min(), 0), (p[:, 0].max(), p[:, 1].max(), 0), (p[:, 0].min(), p[:, 1].max(), 0)])
                m = np.array(o.matrix_world)
                rects[t] = (c @ m[:3, :3].T + m[:3, 3])[:, :2]
        for a, b in itertools.combinations(rects, 2):
            self.assertEqual(overlap(rects[a], rects[b]), 0.0, (a, b))

    def test_a_village_market(self):
        self.sound("market", "village", 10)

    def test_courtyard_keeps_a_moved_chair(self):
        self.sound("courtyard", "farm", 3)
        chair = part("town.chair1")
        chair.location.x -= 1.4
        chair.rotation_euler.z += 0.7
        bpy.context.view_layer.update()
        was = print_of(chair)
        r = call("town_make", id="town", houses=5)
        self.assertTrue(r["changed"], r)
        self.assertEqual(print_of(part("town.chair1")), was)
        self.assertEqual(call("building_check")["walk"]["not_reached"], [])
        swap(None, undo=True)
        self.assertEqual(print_of(part("town.chair1")), was)

    def test_what_is_in_the_way_is_found(self):
        self.town(layout="courtyard", look="farm")
        # A chair pushed against the house door stops its leaf, a crate in the air hangs there, a wall across the gate shuts the farm.
        door = part("town.1.front.1.0.leaf1") or next(o for o in bpy.data.objects if o.get(E.TAG, "").split("/")[-1].startswith("town.1.front") and "leaf" in o[E.TAG])
        a = co(door)
        n = np.array(door.matrix_world)[:3, 1]
        reach = np.linalg.norm(np.ptp(a, axis=0)[:2])
        box("a box behind the door", a.mean(0) + n * reach * 0.75 - [0, 0, 0.6], (0.35, 0.35, 0.8))
        box("a floating crate", (3, 0, 6), (0.5, 0.5, 0.5))
        r = call("building_check")
        kinds = {q["kind"]: q for q in r["problems"]}
        self.assertIn("unsupported", kinds)
        self.assertEqual(kinds["unsupported"]["about"], "a floating crate")
        self.assertIn("door_blocked", kinds)
        self.assertIn("a box behind the door", kinds["door_blocked"]["by"])
        gate = part("town.gate").matrix_world.translation
        box("a wall", (0, gate.y, gate.z + 1), (120, 0.4, 3))
        r = call("building_check")
        self.assertEqual(sorted(r["walk"]["not_reached"]), ["town.1", "town.2", "town.3"])

    def test_more_houses_leave_the_first_ones_alone(self):
        self.town(layout="street", houses=6)
        then = {o.name: print_of(o) for o in bpy.data.objects if o.get(E.TAG, "").split("/")[-1].startswith(tuple(f"town.{i}." for i in range(1, 7)))}
        self.assertGreater(len(then), 20)
        call("town_make", id="town", houses=11)
        now = {k: print_of(bpy.data.objects[k]) for k in then}
        where = [k for k in then if now[k] != then[k]]
        self.assertEqual(where, [])

    def test_one_lot_changed(self):
        self.town(layout="street", houses=6)
        others = {o.name: print_of(o) for o in bpy.data.objects if "town.2." in o.get(E.TAG, "") or "town.1." in o.get(E.TAG, "")}
        r = call("town_make", id="town", lots={"3": {"style": "barn"}, "4": {"style": "none"}})
        self.assertEqual(r["lots"]["3"], "barn")
        self.assertNotIn("4", r["lots"])
        self.assertEqual({k: print_of(bpy.data.objects[k]) for k in others}, others)


class Rooms(Fresh):
    """Rooms and furniture inside, measured from the meshes that are there."""
    LIES = ("rug", "cushion")  # flat things others may stand on or over

    def home(self, **a):
        r = call("building_make", id="home", **{"at": [0, 0], "inside": "furnished", **a})
        self.assertTrue(r["changed"], r)
        return r

    def pieces(self):
        """Every piece of furniture: its room, its kind and the box round it."""
        out = {}
        for o in bpy.data.objects:
            t = o.get(E.TAG, "").split("/")[-1].split(".")
            kind = t[-1].rstrip("0123456789")
            if len(t) == 5 and t[1] == "inside" and kind not in ("floor", "wall", "door", "leaf"):
                p = co(o)
                out[".".join(t[2:])] = (f"{t[2]}.{t[3]}", kind, p.min(0), p.max(0))
        return out

    def floors(self):
        out = {}
        for o in bpy.data.objects:
            t = o.get(E.TAG, "").split("/")[-1].split(".")
            if len(t) == 5 and t[1] == "inside" and t[4] == "floor":
                p = co(o)
                out[f"{t[2]}.{t[3]}"] = (p.min(0), p.max(0))
        return out

    def test_every_style_has_rooms_one_can_walk_through(self):
        most = 0
        for style in ("house", "cottage", "townhouse", "shop", "workshop", "temple", "pagoda", "teahouse", "barn", "shed", "apartment"):
            with self.subTest(style):
                bpy.ops.wm.read_factory_settings(use_empty=True)
                made = self.home(style=style)
                floors, pieces = self.floors(), self.pieces()
                self.assertEqual(set(floors), set(made["rooms"]))
                self.assertGreater(len(pieces), 2)
                for name, (room, kind, lo, hi) in pieces.items():
                    a, b = floors[room]
                    self.assertTrue((lo[:2] > a[:2] - 0.06).all() and (hi[:2] < b[:2] + 0.06).all(), f"{name} reaches through a wall")
                    if kind != "lamp":
                        self.assertLess(abs(lo[2] - (a[2] + 0.025)), 0.03, f"{name} does not stand on its floor")
                for (n, (r, k, lo, hi)), (m, (q, j, lo2, hi2)) in itertools.combinations(pieces.items(), 2):
                    if r != q or {k, j} & {*self.LIES, "lamp"} or "chair" in (k, j) and {k, j} & {"table", "small_table", "desk"}:
                        continue
                    into = np.minimum(hi, hi2) - np.maximum(lo, lo2)
                    self.assertFalse((into > 0.05).all(), f"{n} stands in {m}")
                c = call("building_check")
                self.assertEqual(c["problems"], [])
                self.assertEqual(set(c["indoors"]["home"]["rooms"]), set(made["rooms"]))
                most = max(most, len(made["rooms"]))
        self.assertGreaterEqual(most, 40)

    def test_upper_rooms_are_reached_by_the_stairs(self):
        self.home(style="house", storeys=3)
        far = call("building_check")["indoors"]["home"]["rooms"]
        by = {n: min(v for k, v in far.items() if k.startswith(n)) for n in "123"}
        # A flight is two metres and more of walking for each floor.
        self.assertGreater(by["2"], by["1"] + 2)
        self.assertGreater(by["3"], by["2"] + 2)
        o = part("home.inside.1.stairs")
        p = co(o)
        box("a trunk on the stairs", (p[:, 0].min() + 0.5, p[:, 1].min() + 0.6, p[:, 2].min() + 1.0), (0.9, 0.5, 0.9))
        r = call("building_check")
        said = [q for q in r["problems"] if q["kind"] == "stairs_blocked"]
        self.assertEqual([q["by"] for q in said], ["a trunk on the stairs"])
        self.assertEqual({k[0] for k in r["indoors"]["home"]["not_reached"]}, {"2", "3"})

    def test_what_blocks_a_room_is_named(self):
        self.home(style="house")
        door = part("home.inside.2.0_0_to_1_0.door")
        p = co(door)
        mid = (p.min(0) + p.max(0)) / 2
        box("a heavy chest", (mid[0], mid[1], p[:, 2].min() + 0.6), (1.1, 1.1, 1.1))
        r = call("building_check")
        kinds = {q["kind"]: q for q in r["problems"]}
        self.assertIn("a heavy chest", kinds["room_not_reached"]["near"])
        self.assertIn("a heavy chest", [q.get("by") for q in r["problems"] if q["kind"] == "door_blocked"])
        self.assertEqual(r["indoors"]["home"]["not_reached"], ["2.1_0"])

    def chair(self):
        o = next(o for o in bpy.data.objects if o.get(E.TAG, "").split(".")[-1] == "chair1")
        o.location.x += 0.3
        o.rotation_euler.z += 0.4
        bpy.context.view_layer.update()
        return o, o[E.TAG].split("/")[-1]

    def test_a_moved_chair_stays(self):
        self.home(style="house")
        chair, name = self.chair()
        was, called = pose(chair), chair.name
        for change in ({"lit": 0.6}, {"cover": "thatch"}, {"colors": {"wall": "#aa8866"}}, {"openings": {"left.1.0": "blank"}}, {"ajar": 40}):
            r = call("building_make", id="home", **change)
            self.assertTrue(r["changed"], (change, r))
            self.assertEqual(pose(part(name)), was, change)
        # Wider bays lay its room out anew, and fewer rooms would take it away: both are asked, and nothing is written until then.
        everything_was = {o.name: print_of(o) for o in bpy.data.objects if o.type == "MESH"}
        for change in ({"bay": 2.9}, {"inside": "rooms"}, {"inside": "none"}):
            r = call("building_make", id="home", **change)
            self.assertFalse(r["changed"], change)
            self.assertEqual([c["about"][0] for c in r["conflicts"]], [name])
        self.assertEqual({o.name: print_of(o) for o in bpy.data.objects if o.type == "MESH"}, everything_was)
        ask = call("building_make", id="home", bay=2.9)["conflicts"][0]["id"]
        self.assertTrue(call("building_make", id="home", bay=2.9, resolve={ask: "keep"})["changed"])
        self.assertEqual(pose(part(name)), was)
        ask = call("building_make", id="home", inside="rooms")["conflicts"][0]["id"]
        self.assertTrue(call("building_make", id="home", inside="rooms", resolve={ask: "keep"})["changed"])
        self.assertEqual(pose(bpy.data.objects[called]), was)
        self.assertEqual(self.pieces(), {})

    def test_a_chair_in_the_air_is_found(self):
        self.home(style="house")
        chair, name = self.chair()
        chair.location.z += 0.5
        bpy.context.view_layer.update()
        self.assertEqual([q["about"] for q in call("building_check")["problems"] if q["kind"] == "unsupported"], [name])

    def test_a_room_changes_its_use(self):
        made = self.home(style="house")
        room = next(k for k, v in made["rooms"].items() if v == "small_bedroom")
        others = {k: v for k, v in self.pieces().items() if v[0] != room}
        r = call("building_make", id="home", rooms={room: "bath"})
        self.assertEqual(r["rooms"][room], "bath")
        now = self.pieces()
        self.assertIn("tub", {v[1] for v in now.values() if v[0] == room})
        self.assertNotIn("single_bed", {v[1] for v in now.values()})
        for k, v in others.items():
            np.testing.assert_array_equal(v[2], now[k][2], k)
        self.assertEqual(call("building_make", id="home", rooms={room: None})["rooms"][room], "small_bedroom")
        with self.assertRaisesRegex(ops.OpError, "kitchen"):
            call("building_make", id="home", rooms={room: "ballroom"})
        with self.assertRaisesRegex(ops.OpError, "9.9_9"):
            call("building_make", id="home", rooms={"9.9_9": "study"})
        with self.assertRaisesRegex(ops.OpError, "open walls"):
            call("building_make", id="stand", style="stall", at=[30, 0], inside="rooms")

    def test_a_shell_stays_the_same_when_rooms_come_and_go(self):
        call("building_make", id="home", style="workshop", at=[0, 0])
        was = {o.name: print_of(o) for o in bpy.data.objects if o.type == "MESH"}
        call("building_make", id="home", inside="furnished")
        self.assertGreater(len(self.pieces()), 5)
        call("building_make", id="home", inside="none")
        self.assertEqual({o.name: print_of(o) for o in bpy.data.objects if o.type == "MESH"}, was)

    def test_apartments_market_and_courtyard(self):
        for layout, look, least in (("apartments", "old_town", 100), ("market", "old_town", 80), ("courtyard", "farm", 6)):
            with self.subTest(layout):
                bpy.ops.wm.read_factory_settings(use_empty=True)
                call("world_apply", world="World", change=LAND | {"size": 130})
                call("town_make", id="town", at=[0, 0], layout=layout, look=look, inside="furnished")
                r = call("building_check")
                self.assertEqual(r["problems"], [])
                self.assertEqual(r["walk"]["not_reached"], [])
                got = r["indoors"]
                n = int(got.split()[1]) if isinstance(got, str) else sum(len(v["rooms"]) for v in got.values())
                self.assertGreaterEqual(n, least)


if __name__ == "__main__":
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    unittest.main(argv=["buildings", *args], verbosity=1)
