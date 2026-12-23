"""Blender-side proof for the layout toolset. Every scene here is built so that the answer is known before the tool is
asked: a stone 5 cm up, beams crossed by 20 cm, a wall in front of the falls. Places and matrices are read from Blender
itself, never from the tool's reply.

    "$BLENDER_PATH" -b --factory-startup --python-exit-code 1 --python tests/layout.py -- [TestClass ...]
"""
# proof: in-blender
import json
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
from gpu_mcp_bridge import ops_framing, ops_layout, ops_review, ops_tree

TMP = tempfile.TemporaryDirectory()
WS = Path(TMP.name).resolve()
ops.WORKSPACE = str(WS)

tree, group, arrange, check, frame, review = (m.OPS[k] for m, k in ((ops_tree, "scene_tree"), (ops_tree, "scene_group"), (ops_layout, "arrange"), (ops_layout, "layout_check"), (ops_framing, "frame_check"), (ops_review, "review_sheet")))


# ------------------------------------------------ building

def box(name, at=(0, 0, 0), size=(1, 1, 1), turn=(0, 0, 0), into=None):
    """A box whose measurements are in its mesh, with a scale of 1."""
    x, y, z = (s / 2 for s in size)
    me = bpy.data.meshes.new(name)
    v = [(a, b, c) for c in (-z, z) for a, b in ((-x, -y), (x, -y), (x, y), (-x, y))]
    me.from_pydata(v, [], [(3, 2, 1, 0), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)])
    o = bpy.data.objects.new(name, me)
    o.location, o.rotation_euler = at, [math.radians(a) for a in turn]
    (into or bpy.context.scene.collection).objects.link(o)
    return o


def merged(name, *parts):
    """Several objects as one mesh, their pieces kept apart, as generators and Join leave them."""
    co, faces = [], []
    for o in parts:
        n = len(co)
        co += [o.matrix_basis @ v.co for v in o.data.vertices]
        faces += [[i + n for i in p.vertices] for p in o.data.polygons]
        bpy.data.objects.remove(o)
    me = bpy.data.meshes.new(name)
    me.from_pydata(co, [], faces)
    o = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(o)
    return o


def fog(name, at, size):
    o = box(name, at, size)
    m = bpy.data.materials.new(name)
    if m.node_tree is None:
        m.use_nodes = True
    t = m.node_tree
    t.nodes.clear()
    t.links.new(t.nodes.new("ShaderNodeVolumeScatter").outputs[0], t.nodes.new("ShaderNodeOutputMaterial").inputs["Volume"])
    o.data.materials.append(m)
    return o


def floor(name="Floor", size=20, turn=(0, 0, 0), at=(0, 0, 0)):
    s = size / 2
    me = bpy.data.meshes.new(name)
    me.from_pydata([(-s, -s, 0), (s, -s, 0), (s, s, 0), (-s, s, 0)], [], [(0, 1, 2, 3)])
    o = bpy.data.objects.new(name, me)
    o.location, o.rotation_euler = at, [math.radians(a) for a in turn]
    bpy.context.scene.collection.objects.link(o)
    return o


def empty(name, at=(0, 0, 0), into=None):
    o = bpy.data.objects.new(name, None)
    o.location = at
    (into or bpy.context.scene.collection).objects.link(o)
    return o


def camera(name, at, to, lens=50):
    o = bpy.data.objects.new(name, bpy.data.cameras.new(name))
    o.data.lens = lens
    o.location = at
    o.rotation_euler = (mathutils.Vector(to) - mathutils.Vector(at)).to_track_quat("-Z", "Y").to_euler()
    bpy.context.scene.collection.objects.link(o)
    if bpy.context.scene.camera is None:
        bpy.context.scene.camera = o
    return o


def world(o):
    bpy.context.view_layer.update()
    return np.array(o.matrix_world)


def verts(o):
    m = world(o)
    return np.array([list(v.co) for v in o.data.vertices]) @ m[:3, :3].T + m[:3, 3]


def everything():
    """All that a check must leave alone."""
    sc = bpy.context.scene
    bpy.context.view_layer.update()
    r, c = sc.render, sc.cycles

    def plain(x):
        return {p.identifier: repr(getattr(x, p.identifier)) for p in x.bl_rna.properties if p.type in ("BOOLEAN", "INT", "FLOAT", "STRING", "ENUM") and not getattr(p, "is_array", False)}
    vl = bpy.context.view_layer
    return {"objects": {o.name: (np.array(o.matrix_world).tobytes(), o.hide_render, o.hide_get(), o.select_get(), o.parent and o.parent.name) for o in sc.objects},
            "camera": sc.camera and sc.camera.name, "dof": [cam.dof.use_dof for cam in bpy.data.cameras], "render": plain(r), "image": plain(r.image_settings), "cycles": plain(c), "layer": plain(vl),
            "override": repr(vl.material_override), "view": plain(sc.view_settings), "frame": (sc.frame_current, sc.frame_subframe), "world": sc.world and sc.world.name,
            "counts": {k: len(getattr(bpy.data, k)) for k in ("objects", "meshes", "materials", "worlds", "scenes", "cameras", "collections")}, "images": [i.name for i in bpy.data.images if i.type != "RENDER_RESULT"]}


def kinds(r):
    return [p["kind"] for p in r["problems"]]


class Fresh(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        r = bpy.context.scene.render
        r.resolution_x, r.resolution_y = 960, 540


# ------------------------------------------------ M01

class Tree(Fresh):
    def test_reparent_keeps_the_world_matrix(self):
        old, new = empty("Cart", (3, 1, 0)), empty("Gate", (-2, 4, 1))
        old.rotation_euler, old.scale = (0.3, 0.2, 1.1), (1.5, 1.5, 1.5)
        new.rotation_euler, new.scale = (-0.4, 0.9, 2.0), (2, 0.5, 3)
        prop = box("Lantern", (0.4, 0.2, 1.7), turn=(10, 20, 30))
        prop.parent = old
        prop.scale = (0.5, 0.7, 0.9)
        before, own = world(prop), [tuple(prop.location), tuple(prop.rotation_euler), tuple(prop.scale)]
        r = group({"action": "parent", "objects": ["Lantern"], "to": "Gate"})
        off = float(np.abs(world(prop) - before).max())
        self.assertLess(off, 1e-5)
        self.assertEqual(prop.parent, new)
        self.assertEqual([tuple(prop.location), tuple(prop.rotation_euler), tuple(prop.scale)], own)
        self.assertEqual(r["changed"][0]["was_under"], "Cart")

    def test_keys_play_the_same_after_reparenting(self):
        a, b = empty("A", (1, 2, 3)), empty("B", (-4, 0, 1))
        b.rotation_euler, b.scale = (0.5, 0, 0.7), (2, 2, 2)
        o = box("Swing")
        o.parent = a
        for f, x in ((1, 0), (12, 3), (24, -1)):
            o.location, o.rotation_euler = (x, x / 2, 0), (0, x, 0)
            o.keyframe_insert("location", frame=f)
            o.keyframe_insert("rotation_euler", frame=f)
        sc = bpy.context.scene

        def play():
            out = []
            for f in range(1, 25):
                sc.frame_set(f)
                out.append(np.array(o.matrix_world))
            sc.frame_set(7)
            return np.array(out)
        before = play()
        group({"action": "parent", "objects": ["Swing"], "to": "B"})
        self.assertLess(float(np.abs(play() - before).max()), 1e-5)

    def test_bones_and_back(self):
        arm = bpy.data.objects.new("Rig", bpy.data.armatures.new("Rig"))
        bpy.context.scene.collection.objects.link(arm)
        bpy.context.view_layer.objects.active = arm
        bpy.ops.object.mode_set(mode="EDIT")
        b = arm.data.edit_bones.new("hand")
        b.head, b.tail = (0, 0, 1), (0.3, 0, 1.6)
        bpy.ops.object.mode_set(mode="OBJECT")
        arm.location, arm.rotation_euler = (2, 0, 0), (0, 0, 1)
        arm.pose.bones["hand"].rotation_quaternion = (0.9, 0.3, 0.1, 0)
        o = box("Torch", (1, 1, 1), turn=(0, 40, 0))
        before = world(o)
        group({"action": "parent", "objects": ["Torch"], "to": "Rig", "bone": "hand"})
        self.assertEqual((o.parent_type, o.parent_bone), ("BONE", "hand"))
        self.assertLess(float(np.abs(world(o) - before).max()), 1e-5)
        group({"action": "unparent", "objects": ["Torch"]})
        self.assertIsNone(o.parent)
        self.assertLess(float(np.abs(world(o) - before).max()), 1e-5)

    def test_refusals_leave_everything_as_it_was(self):
        a, b = empty("Top"), box("Child", (1, 0, 0))
        b.parent = a
        flat = empty("Flat")
        flat.scale = (1, 1, 0)
        lean = empty("Lean")
        lean.rotation_euler, lean.scale = (0.5, 0.4, 0), (3, 1, 1)
        c = box("Held", turn=(0, 0, 45))
        c.parent = lean
        keyed = box("Keyed")
        keyed.parent = lean
        keyed.keyframe_insert("location", frame=1)
        before = everything()
        for args, says in (({"action": "parent", "objects": ["Top"], "to": "Child"}, "hangs from"), ({"action": "parent", "objects": ["Child"], "to": "Flat"}, "scale of 0"),
                           ({"action": "unparent", "objects": ["Held"]}, "cannot be taken off exactly"), ({"action": "unparent", "objects": ["Keyed"]}, "has keys"), ({"action": "parent", "objects": ["Nobody"], "to": "Top"}, "nothing in this scene")):
            with self.assertRaisesRegex(ops.OpError, says):
                group(args)
            self.assertEqual(everything(), before, args)

    def test_isolating_one_view_layer_keeps_the_other(self):
        sc = bpy.context.scene
        for n in ("Hero", "Set", "Trees"):
            c = bpy.data.collections.new(n)
            sc.collection.children.link(c)
            box(f"{n} thing", into=c)
        other = sc.view_layers.new("Backdrop")
        other.layer_collection.children["Trees"].exclude = True

        def state(v):
            return [(k.name, k.exclude, k.hide_viewport) for k in v.layer_collection.children]
        first, second = state(sc.view_layers[0]), state(other)
        group({"action": "isolate", "objects": ["Hero thing"]})
        self.assertEqual([x[1] for x in state(sc.view_layers[0])], [False, True, True])
        self.assertEqual(state(other), second, "the other layer changed")
        group({"action": "show_all"})
        self.assertEqual(state(sc.view_layers[0]), first)
        self.assertEqual(state(other), second)

    def test_a_hidden_nested_instance_is_found(self):
        sc = bpy.context.scene
        lamp, gate = bpy.data.collections.new("Lamp parts"), bpy.data.collections.new("Gate parts")
        bulb = box("Bulb", (0, 0, 0.5), into=lamp)
        bulb.hide_render = True
        hook = empty("Hook", (1, 0, 3), into=gate)
        hook.instance_type, hook.instance_collection = "COLLECTION", lamp
        g = empty("Gate copy", (10, 0, 0))
        g.instance_type, g.instance_collection = "COLLECTION", gate
        g.rotation_euler = (0, 0, math.pi / 2)
        self.assertNotIn("Bulb", sc.objects)
        r = tree({"find": "bulb*".title()})
        hit = r["inside_instances"][0]
        self.assertEqual((hit["name"], hit["inside"]), ("Bulb", ["Gate copy", "Hook"]))
        for a, b in zip(hit["world_location"], (10, 1, 3.5)):
            self.assertAlmostEqual(a, b, places=3)
        self.assertIn("Bulb is off for renders", hit["not_rendered"])

    def test_shared_data_sizes_and_reasons(self):
        a = box("Pine", size=(1, 2, 3))
        b = bpy.data.objects.new("Pine twin", a.data)
        copy = bpy.data.objects.new("Pine own", a.data.copy())
        c = bpy.data.collections.new("Wood")
        bpy.context.scene.collection.children.link(c)
        for o in (b, copy):
            c.objects.link(o)
        b.scale = (2, 2, 2)
        bpy.context.view_layer.layer_collection.children["Wood"].exclude = True
        rows = {o["name"]: o for o in tree({})["objects"]}
        self.assertEqual(rows["Pine"]["shares_data_with"], ["Pine twin"])
        self.assertNotIn("shares_data_with", rows["Pine own"])
        self.assertEqual(rows["Pine"]["size_m"], [1, 2, 3])
        self.assertIn("collection Wood is excluded from view layer ViewLayer", rows["Pine twin"]["not_rendered"])
        self.assertEqual({o["name"] for o in tree({"only": ["hidden"]})["objects"]}, {"Pine twin", "Pine own"})


# ------------------------------------------------ M02

class Layout(Fresh):
    def test_a_stone_five_centimetres_up(self):
        floor()
        box("Stone", (2, 1, 0.3), (0.5, 0.5, 0.5))
        box("Resting", (-2, 1, 0.25), (0.5, 0.5, 0.5))
        r = check({})
        self.assertEqual(kinds(r), ["floating"])
        p = r["problems"][0]
        self.assertEqual((p["object"], p["above"]), ("Stone", "Floor"))
        self.assertAlmostEqual(p["distance_m"], 0.05, places=3)

    def test_things_that_hold_each_other_are_one(self):
        floor()
        box("Post", (0, 0, 1.5), (0.2, 0.2, 3))
        box("Arm", (0.6, 0, 2.9), (1, 0.1, 0.1))
        box("Lamp", (1, 0, 2.7), (0.2, 0.2, 0.3))
        self.assertTrue(check({"checks": ["floating"]})["ok"])
        bpy.data.objects["Post"].location.x = -1
        r = check({"checks": ["floating"]})
        self.assertEqual(len(r["problems"]), 1)
        self.assertEqual((r["problems"][0]["object"], r["problems"][0]["with"]), ("Lamp", ["Arm"]))

    def test_beams_and_joints_you_meant(self):
        floor(at=(0, 0, -5))
        box("Beam A", (0, 0, 0), (4, 0.2, 0.2))
        box("Beam B", (0, 0, 0), (0.2, 4, 0.2))
        box("Beam C", (0, 1.5, 0.205), (4, 0.2, 0.2))
        r = check({"checks": ["intersections"]})
        self.assertEqual([sorted(p["objects"]) for p in r["problems"]], [["Beam A", "Beam B"]])
        self.assertAlmostEqual(r["problems"][0]["distance_m"], 0.1, delta=0.012)
        r = check({"checks": ["intersections"], "allow": [{"a": "Beam A", "b": "Beam B"}]})
        self.assertEqual((r["ok"], r["allowed_intersections"]), (True, 1))
        r = check({"checks": ["intersections"], "allow": [{"a": "Beam*", "b": "Beam*", "max_depth": 0.05}]})
        self.assertFalse(r["ok"])

    def test_a_backdrop_wider_than_the_ground(self):
        floor(size=10)
        for i in range(4):
            box(f"Crate {i}", (i * 2 - 3, 0, 0.5))
        floor("Sky", 100, at=(0, 200, 30))
        self.assertTrue(check({})["ok"])
        bpy.data.objects["Crate 2"].location.z = 0.6
        self.assertEqual([(p["kind"], p["object"]) for p in check({})["problems"]], [("floating", "Crate 2")])

    def test_fog_is_not_a_wall(self):
        floor()
        box("Crate", (0, 0, 0.5))
        fog("Mist", (0, 0, 2), (18, 18, 5))
        r = check({})
        self.assertTrue(r["ok"], r["problems"])
        self.assertIn("Mist", " ".join(r["notes"]))

    def test_depth_of_scattered_pieces_is_that_of_the_deepest_one(self):
        """Two stones 16 m apart in one mesh, sunk 10 and 70 cm: 0.7 m, not 16."""
        floor()
        merged("Stones", box("a", (-8, 0, 0.4)), box("b", (8, 0, -0.2)), box("c", (0, 4, 3)))
        r = check({"checks": ["intersections"]})
        self.assertEqual(len(r["problems"]), 1)
        self.assertAlmostEqual(r["problems"][0]["distance_m"], 0.7, places=3)
        self.assertEqual((r["problems"][0]["kind"], r["problems"][0]["share_of_height"]), ("sunk", 0.7))
        self.assertAlmostEqual(abs(r["problems"][0]["at"][0] - 8), 0.5, places=3)

    def test_a_leaf_is_not_the_ground_of_a_post(self):
        floor(at=(0, 0, -1))
        box("Post", (0, 0, 0), (0.3, 0.3, 2))
        floor("Leaf", 0.2, (5, 0, 0), (0.15, 0, 0.5))
        r = check({"checks": ["intersections"]})
        self.assertEqual([(p["kind"], sorted(p["objects"])) for p in r["problems"]], [("cuts_into", ["Leaf", "Post"])])
        self.assertLess(r["problems"][0]["distance_m"], 0.12)

    def test_asking_about_one_thing_gives_what_asking_about_all_gives(self):
        """Forty blocks thrown at random: for every one, the short way and the long way agree."""
        floor(size=6)
        rng = np.random.default_rng(5)
        for i in range(40):
            box(f"B{i}", (*rng.uniform(-2.5, 2.5, 2), rng.uniform(0.2, 2.5)), rng.uniform(0.2, 1, 3), rng.uniform(-30, 30, 3))
        whole = check({"limit": 500})["problems"]
        self.assertGreater(len({p["kind"] for p in whole}), 1)

        def about(p, n):
            return n in (p.get("objects") or [p["object"], *p.get("with", [])])
        self.assertTrue(any(p["kind"] == "floating" and p.get("with") for p in whole))
        for i in range(40):
            got = check({"objects": [f"B{i}"], "limit": 500})["problems"]
            key = lambda p: (p["kind"], str(p.get("objects") or p["object"]), p.get("distance_m"))
            self.assertEqual(sorted(map(key, got)), sorted(key(p) for p in whole if about(p, f"B{i}")), i)

    def test_whole_inside_and_sunk(self):
        floor()
        box("Crate", (0, 0, 1), (2, 2, 2))
        box("Coin", (0, 0, 1), (0.1, 0.1, 0.1))
        box("Rock", (5, 0, -0.3), (1, 1, 1))
        box("Drowned", (-5, 0, -0.35), (1, 1, 1.0))
        bpy.data.objects["Rock"].location.z = 0.3
        r = check({"checks": ["intersections"]})
        got = {p["kind"]: p for p in r["problems"]}
        self.assertEqual(set(got), {"inside", "sunk"}, r["problems"])
        self.assertEqual(got["inside"]["whole"], "Coin")
        self.assertIn("Drowned", got["sunk"]["objects"])

    def stairs(self):
        for i in range(8):
            box(f"Step {i}", (0, i * 0.3, (i + 1) * 0.17 / 2), (1.2, 0.3, (i + 1) * 0.17))
        floor()
        box("Landing", (0, 3.25, 8 * 0.17 / 2), (1.2, 2, 8 * 0.17 - 1e-4))
        return {"points": [[0, -2, 0], [0, 2.2, 1.36], [0, 4, 1.36]], "width": 0.7}

    def test_a_blocked_stair(self):
        way = self.stairs()
        r = check({"checks": ["floating"], "paths": [way]})
        self.assertTrue(r["paths"][0]["clear"], r["problems"])
        crate = box("Crate", (0.1, 1.2, 0.85 + 0.2), (0.4, 0.3, 0.4))
        r = check({"checks": ["floating"], "paths": [way]})
        self.assertEqual({p["object"] for p in r["problems"] if p["kind"] == "blocked"}, {"Crate"})
        crate.location.z = 0.85 + 1.5
        r = check({"checks": ["floating"], "may_float": ["Crate"], "paths": [way]})
        low = [p for p in r["problems"] if p["kind"] == "blocked"]
        self.assertEqual({p["object"] for p in low}, {"Crate"})
        crate.location.x = 3
        self.assertTrue(check({"checks": ["floating"], "may_float": ["Crate"], "paths": [way]})["ok"])

    def test_a_hole_in_the_bridge(self):
        for i in range(10):
            if i != 6:
                box(f"Plank {i}", (0, i, -0.05), (1, 1, 0.1))
        r = check({"checks": ["intersections"], "paths": [{"points": [[0, 0, 0], [0, 9, 0]]}]})
        self.assertEqual(kinds(r), ["no_floor"])
        self.assertAlmostEqual(r["problems"][0]["at"][1], 5.5, delta=0.15)

    def test_distances_and_containers(self):
        box("Wall", (0, 0, 1), (4, 0.2, 2))
        box("Lamp", (0, 0.85, 1), (0.3, 0.3, 0.3))
        box("Bar", (1.3, 0, 3.0), (3, 0.1, 0.1), turn=(0, 0, 90))
        r = check({"checks": ["intersections"], "clearance": [{"a": "Lamp", "b": "Wall", "min": 0.8}, {"a": "Bar", "b": "Wall", "min": 0.9}], "inside": [{"object": "Lamp", "of": "Wall"}]})
        got = {p["kind"]: p for p in r["problems"]}
        self.assertAlmostEqual(got["too_close"]["distance_m"], 0.6, places=3)
        self.assertAlmostEqual(got["sticks_out"]["distance_m"], 0.9, places=3)
        self.assertAlmostEqual(r["fine"][0]["distance_m"], 0.95, places=3)

    def test_one_bad_copy_among_hundreds(self):
        floor(size=60)
        stone = box("Pebble", (100, 0, 0.1), (0.2, 0.2, 0.2))
        stone.hide_render = True
        me = bpy.data.meshes.new("Points")
        at = [(i % 30 - 15, i // 30 - 10, 0.1) for i in range(600)]
        at[417] = (at[417][0], at[417][1], 0.15)
        me.from_pydata(at, [], [])
        me.attributes.new("id", "INT", "POINT").data.foreach_set("value", [9000 + i for i in range(600)])
        o = bpy.data.objects.new("Pebbles", me)
        bpy.context.scene.collection.objects.link(o)
        stone.parent, stone.location = o, (0, 0, 0)
        o.instance_type = "VERTS"
        stone.hide_render = False
        r = check({"checks": ["floating"]})
        rows = [p for p in r["problems"] if isinstance(p["object"], dict)]
        self.assertEqual(len(rows), 1, r["problems"][:3])
        self.assertEqual((rows[0]["object"]["object"], rows[0]["object"]["copy"], rows[0]["object"]["id"]), ("Pebbles", 417, 9417))
        self.assertAlmostEqual(rows[0]["distance_m"], 0.05, places=3)

    def test_checks_change_nothing(self):
        self.stairs()
        before = everything()
        check({"paths": [{"points": [[0, -2, 0], [0, 4, 1.4]]}]})
        tree({"detail": True})
        self.assertEqual(everything(), before)


class Arrange(Fresh):
    def test_upright_on_a_tilted_surface(self):
        floor("Hill", 40, turn=(20, 0, 0))
        house = box("House", (3, 2, 9), (2, 3, 4), turn=(0, 0, 35))
        turn = world(house)[:3, :3]
        r = arrange({"action": "snap", "objects": ["House"], "to": "Hill"})
        self.assertLess(float(np.abs(world(house)[:3, :3] - turn).max()), 1e-6)
        v = verts(house)
        height = v[:, 2] - v[:, 1] * math.tan(math.radians(20))  # above the slope, straight up
        foot = height[v[:, 2] < v[:, 2].min() + 0.01]
        self.assertAlmostEqual(float(foot.max()), 0, places=3)
        self.assertAlmostEqual(r["stands"]["House"]["slope_deg"], 20, places=1)
        self.assertAlmostEqual(r["stands"]["House"]["deepest_in_surface_m"], float(-foot.min()), delta=0.01)
        arrange({"action": "snap", "objects": ["House"], "to": "Hill", "contact": "touch"})
        v = verts(house)
        self.assertAlmostEqual(float((v[:, 2] - v[:, 1] * math.tan(math.radians(20))).min()), 0, places=3)

    def test_leaning_with_the_surface(self):
        hill = floor("Hill", 40, turn=(20, 0, 0))
        rock = box("Rock", (3, 2, 9), (2, 3, 1))
        arrange({"action": "snap", "objects": ["Rock"], "to": "Hill", "lean": 1})
        up, normal = world(rock)[:3, 2], world(hill)[:3, 2]
        self.assertGreater(float(up @ normal), 0.99999)
        d = verts(rock) @ normal
        self.assertAlmostEqual(float(d.min()), 0, places=3)
        self.assertEqual(int((d < 0.001).sum()), 4)

    def test_a_peak_between_the_corners(self):
        me = bpy.data.meshes.new("Peak")
        me.from_pydata([(-5, -5, 0), (5, -5, 0), (5, 5, 0), (-5, 5, 0), (0.1, 0.1, 1)], [], [(0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4)])
        bpy.context.scene.collection.objects.link(bpy.data.objects.new("Peak", me))
        table = box("Table", (0, 0, 5), (2, 2, 0.1))
        arrange({"action": "snap", "objects": ["Table"], "to": "Peak", "contact": "touch"})
        self.assertAlmostEqual(float(verts(table)[:, 2].min()), 1.0, places=3)

    def test_under_a_roof_and_on_a_wall(self):
        floor()
        box("Floor slab", (0, 0, 0.1), (10, 10, 0.2))
        box("Roof", (0, 0, 5), (10, 10, 0.2))
        chair = box("Chair", (0, 0, 2), (0.5, 0.5, 1))
        both = bpy.data.collections.new("House")
        bpy.context.scene.collection.children.link(both)
        for n in ("Floor slab", "Roof"):
            both.objects.link(bpy.data.objects[n])
        arrange({"action": "snap", "objects": ["Chair"], "to": "House"})
        self.assertAlmostEqual(float(verts(chair)[:, 2].min()), 0.2, places=4)
        box("Wall", (0, 5, 2.5), (10, 0.2, 5))
        frame_ = box("Frame", (1, 2, 2), (1, 0.05, 0.7))
        arrange({"action": "snap", "objects": ["Frame"], "to": "Wall", "direction": [0, 1, 0], "clearance": 0.01})
        self.assertAlmostEqual(float(verts(frame_)[:, 1].max()), 4.89, places=4)

    def test_in_line_and_evenly_spaced(self):
        sizes = (1, 0.4, 2, 0.6)
        obs = [box(f"P{i}", (i * 3 + i * i, i, i), (s, 1, 1)) for i, s in enumerate(sizes)]
        bpy.context.view_layer.update()
        lid = box("Lid", (4, 1, 1.9), (0.1, 0.1, 0.1))
        lid.parent = obs[1]
        lid.matrix_parent_inverse = obs[1].matrix_world.inverted()
        bpy.context.view_layer.update()
        ends = verts(obs[0])[:, 0].min(), verts(obs[3])[:, 0].max()
        off = world(lid)[:3, 3] - world(obs[1])[:3, 3]
        arrange({"action": "distribute", "objects": ["P*"], "axes": ["x"]})
        arrange({"action": "align", "objects": ["P*"], "axes": ["y", "z"], "side": "min"})
        gaps = [verts(b)[:, 0].min() - verts(a)[:, 0].max() for a, b in zip(obs, obs[1:])]
        self.assertLess(float(np.ptp(gaps)), 1e-5)
        self.assertAlmostEqual(verts(obs[0])[:, 0].min(), ends[0], places=5)
        self.assertAlmostEqual(verts(obs[3])[:, 0].max(), ends[1], places=5)
        self.assertLess(float(np.abs(world(lid)[:3, 3] - world(obs[1])[:3, 3] - off).max()), 1e-5)

    def test_the_origin_moves_and_the_mesh_does_not(self):
        o = box("Vase", (1, 2, 3), (1, 1, 2), turn=(0, 30, 0))
        kid = box("Flower", (0, 0, 1.2), (0.1, 0.1, 0.4))
        kid.parent = o
        o.shape_key_add(name="Basis")
        k = o.shape_key_add(name="Wide")
        k.data[0].co.x -= 1
        k.value = 0.5
        shape = lambda: ops_layout.G.Thing(o.name, o, o.evaluated_get(bpy.context.evaluated_depsgraph_get()).matrix_world).co  # noqa: E731
        bpy.context.view_layer.update()
        before, flower = shape(), verts(kid)
        arrange({"action": "origin", "objects": ["Vase"]})
        self.assertLess(float(np.abs(shape() - before).max()), 1e-5)
        self.assertLess(float(np.abs(verts(kid) - flower).max()), 1e-5)
        self.assertAlmostEqual(o.matrix_world.translation.z, float(before[:, 2].min()), places=5)

    def test_preview_and_refusals_write_nothing(self):
        floor("Hill", 40, turn=(20, 0, 0))
        box("Free", (0, 0, 5))
        box("Locked", (3, 0, 5)).lock_location = (True, False, False)
        box("Keyed", (6, 0, 5)).keyframe_insert("location", frame=1)
        box("Outside", (90, 0, 5))
        held = box("Held", (9, 0, 5))
        c = held.constraints.new("LIMIT_LOCATION")
        c.use_min_z, c.min_z = True, 4
        bpy.data.objects.new("Twin", bpy.data.objects["Free"].data)
        before = everything()
        r = arrange({"action": "snap", "objects": ["Free"], "to": "Hill", "preview": True})
        self.assertGreater(r["would_change"][0]["moved_m"], 3)
        self.assertEqual(everything(), before)
        for names, says in ((["Free", "Locked"], "locked by the artist"), (["Free", "Keyed"], "keys or a driver"), (["Free", "Outside"], "no surface"), (["Free", "Held"], "constraint")):
            with self.assertRaisesRegex(ops.OpError, says):
                arrange({"action": "snap", "objects": names, "to": "Hill"})
            self.assertEqual(everything(), before, names)
        with self.assertRaisesRegex(ops.OpError, "shares its mesh"):
            arrange({"action": "origin", "objects": ["Free"]})


# ------------------------------------------------ C01

def valley():
    """Bridge, gate and falls in a row, with two cameras that see all three."""
    floor(size=60)
    box("Falls", (0, 12, 3), (5, 0.5, 6))
    g = empty("Gate", (-4, 4, 0))
    for n, at, s in (("Gate post L", (-1, 0, 1.5), (0.3, 0.3, 3)), ("Gate post R", (1, 0, 1.5), (0.3, 0.3, 3)), ("Gate lintel", (0, 0, 3.15), (2.8, 0.4, 0.3))):
        box(n, at, s).parent = g
    box("Bridge", (4, 2, 0.6), (4, 1.2, 0.3))
    for x in (2.2, 5.8):
        box(f"Pier {x}", (x, 2, 0.225), (0.3, 1, 0.45))
    camera("Hero", (0, -14, 4), (0, 6, 1.5), 32)
    camera("Side", (14, -9, 5), (0, 6, 1.5), 32)


def rows(r, cam="Hero", f=None):
    return {x["landmark"]: x for p in r["pictures"] if p["camera"] == cam and (f is None or p["frame"] == f) for x in p["landmarks"]}


LAND = ["Bridge", "Gate", "Falls"]


class Framing(Fresh):
    def test_a_good_shot_is_clear(self):
        valley()
        before = everything()
        r = frame({"cameras": ["*"], "landmarks": LAND})
        self.assertTrue(r["ok"], r["problems"])
        self.assertEqual(everything(), before)

    def test_three_faults_told_apart_from_two_cameras(self):
        valley()
        bpy.data.objects["Bridge"].location.x = 40
        for o in bpy.data.objects["Gate"].children:
            o.hide_render = True
        box("Wall", (0, 9, 4), (7, 0.3, 8))
        r = frame({"cameras": ["Hero", "Side"], "landmarks": LAND})
        got = rows(r)
        self.assertEqual({k: v["status"] for k, v in got.items()}, {"Bridge": "out_of_frame", "Gate": "not_rendered", "Falls": "hidden"})
        self.assertGreater(got["Bridge"]["off"]["right"], 0)
        self.assertIn("the object is off for renders", got["Gate"]["why"])
        self.assertEqual(got["Falls"]["hidden_by"][0]["object"], "Wall")
        side = rows(r, "Side")
        self.assertEqual(side["Gate"]["status"], "not_rendered")
        self.assertEqual(side["Falls"]["hidden_by"][0]["object"], "Wall")
        self.assertGreater(side["Falls"]["visible"], got["Falls"]["visible"] + 0.03)

    def test_a_floating_prop_is_caught(self):
        valley()
        box("Drum", (-1, 1, 0.45), (0.8, 0.8, 0.8))
        r = frame({"landmarks": [*LAND, "Drum"]})
        self.assertEqual(rows(r)["Drum"]["status"], "clear")
        self.assertEqual(r["floating"][0]["object"], "Drum")
        self.assertAlmostEqual(r["floating"][0]["distance_m"], 0.05, places=3)
        self.assertFalse(r["ok"])

    def veil(self, **inputs):
        o = floor("Veil", 12, turn=(90, 0, 0), at=(0, 8, 0))
        m = bpy.data.materials.new("Veil")
        if m.node_tree is None:
            m.use_nodes = True
        for k, v in inputs.items():
            m.node_tree.nodes["Principled BSDF"].inputs[k].default_value = v
        o.data.materials.append(m)

    def test_a_partly_transparent_veil(self):
        valley()
        self.veil(Alpha=0.3)
        got = rows(frame({"landmarks": ["Falls"]}))["Falls"]
        self.assertAlmostEqual(got["visible"], 0.7, delta=0.02)
        self.assertEqual((got["hidden_by"][0]["object"], got["hidden_by"][0]["partly_transparent"]), ("Veil", True))

    def test_glass_is_not_a_wall(self):
        valley()
        self.veil(**{"Transmission Weight": 1.0})
        got = rows(frame({"landmarks": ["Falls"]}))["Falls"]
        self.assertEqual(got["status"], "clear")
        self.assertGreater(got["behind_glass"], 0.95)

    def test_numbers_against_geometry(self):
        """A flat board square to the lens: size, share and distance follow from similar triangles."""
        floor("Board", 2, turn=(90, 0, 0))
        camera("Cam", (0, -10, 0), (0, 0, 0), 36)
        got = rows(frame({"landmarks": ["Board"], "contact": False, "width": 768}), "Cam")["Board"]
        wide = 2 / 10 * 36 / 36  # a 36 mm lens on a 36 mm sensor sees as wide as it is far
        self.assertAlmostEqual((got["box_percent"][2] - got["box_percent"][0]) / 100, wide, delta=0.003)
        self.assertAlmostEqual(got["share_of_picture"], wide * wide * 16 / 9, delta=0.002)
        self.assertAlmostEqual(got["distance_m"][0], 10, places=2)
        self.assertAlmostEqual(got["mm_per_pixel"], 10000 / 960, delta=0.02)
        box("Half", (0.5, -1, 0), (0.9, 0.01, 4))  # covers x from 0.05 to 0.95, seen from 9 m
        got = rows(frame({"landmarks": ["Board"], "contact": False, "width": 768}), "Cam")["Board"]
        self.assertAlmostEqual(got["visible"], 1 - (min(1, 0.95 / 9 * 10) - 0.05 / 9 * 10) / 2, delta=0.01)

    def test_clipping_cut_off_and_behind(self):
        valley()
        c = bpy.data.objects["Hero"].data
        c.clip_end = 20
        self.assertEqual(rows(frame({"landmarks": ["Falls"]}))["Falls"]["status"], "clipped")
        c.clip_end = 1000
        box("Back", (0, -30, 1))
        box("Edge", (-8.6, 0, 1), (3, 1, 1))
        got = rows(frame({"landmarks": ["Back", "Edge"], "contact": False}))
        self.assertEqual((got["Back"]["status"], got["Edge"]["status"]), ("behind_camera", "cut_off"))

    def test_shifted_and_flat_lenses(self):
        valley()
        cam = bpy.data.objects["Hero"]
        cam.data.shift_x, cam.data.shift_y = 0.1, -0.05
        a = rows(frame({"landmarks": LAND}))
        self.assertTrue(all(v["visible"] > 0.97 for v in a.values()), a)
        cam.data.type, cam.data.ortho_scale = "ORTHO", 24
        a = rows(frame({"landmarks": LAND}))
        self.assertTrue(all(v["visible"] > 0.97 for v in a.values()), a)
        self.assertAlmostEqual((a["Falls"]["box_percent"][2] - a["Falls"]["box_percent"][0]) / 100, 5 / 24, delta=0.006)
        bpy.context.scene.render.resolution_x, bpy.context.scene.render.resolution_y = 540, 960
        a = rows(frame({"landmarks": LAND}))
        self.assertAlmostEqual((a["Falls"]["box_percent"][3] - a["Falls"]["box_percent"][1]) / 100, 6 * math.cos(math.atan(2.5 / 20)) / 24, delta=0.02)

    def test_a_layout_to_hold_to(self):
        valley()
        r = frame({"cameras": ["*"], "landmarks": LAND, "save": str(WS / "keep.json")})
        again = frame({"cameras": ["*"], "compare": str(WS / "keep.json")})
        self.assertTrue(again["ok"], again["problems"])
        self.assertEqual(min(x["overlap_with_layout"] for p in again["pictures"] for x in p["landmarks"]), 1.0)
        box("New tree", (4, -4, 1.5), (3, 0.5, 3))
        r = frame({"cameras": ["*"], "compare": str(WS / "keep.json")})
        self.assertEqual([(p["camera"], p["landmark"]) for p in r["problems"]], [("Hero", "Bridge")])
        self.assertIn("behind New tree", r["problems"][0]["say"])
        bpy.data.objects.remove(bpy.data.objects["New tree"])
        bpy.data.objects["Falls"].location.x += 3
        r = frame({"cameras": ["Hero"], "compare": str(WS / "keep.json")})
        self.assertRegex(r["problems"][0]["say"], r"moved \+\d+\.\d% across")

    def test_what_the_shot_needs_and_when_it_fails(self):
        valley()
        cart = box("Cart", (-14, -2, 3), (3, 1, 6))
        for f, x in ((1, -14), (21, 6)):
            cart.location.x = x
            cart.keyframe_insert("location", frame=f)
        r = frame({"frames": [1, 5, 14, 21], "expect": [{"landmark": "Falls", "visible": 0.9}, {"landmark": "Gate", "box_percent": [10, 0, 50, 100]}]})
        falls = [p["frame"] for p in r["problems"] if p["landmark"] == "Falls"]
        self.assertEqual(falls, [14], r["problems"])

    def test_leaves_with_holes(self):
        """A card with an alpha pattern hides only where the pattern is."""
        valley()
        self.veil()
        m = bpy.data.materials["Veil"]
        nt = m.node_tree
        ck = nt.nodes.new("ShaderNodeTexChecker")
        ck.inputs["Scale"].default_value = 3.0
        ck.inputs["Color1"].default_value, ck.inputs["Color2"].default_value = (1, 1, 1, 1), (0, 0, 0, 1)
        co = nt.nodes.new("ShaderNodeTexCoord")
        nt.links.new(co.outputs["Object"], ck.inputs["Vector"])
        nt.links.new(ck.outputs["Color"], nt.nodes["Principled BSDF"].inputs["Alpha"])
        got = rows(frame({"landmarks": ["Falls"]}))["Falls"]
        self.assertAlmostEqual(got["visible"], 0.5, delta=0.06)


# ------------------------------------------------ C02

def tail(good):
    """A body with a wagging tail over 24 frames. The bad one stops short of coming round."""
    arm = bpy.data.objects.new("Rig", bpy.data.armatures.new("Rig"))
    bpy.context.scene.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    for n, a, b in (("body", (0, 0, 1), (1, 0, 1)), ("tail", (1, 0, 1), (2, 0, 1))):
        e = arm.data.edit_bones.new(n)
        e.head, e.tail = a, b
    bpy.ops.object.mode_set(mode="OBJECT")
    me = bpy.data.meshes.new("Fox")
    x = np.linspace(0, 2, 21)
    me.from_pydata([(a, y, z) for a in x for y, z in ((-.1, .9), (.1, .9), (.1, 1.1), (-.1, 1.1))], [], [(4 * i + j, 4 * i + (j + 1) % 4, 4 * i + 4 + (j + 1) % 4, 4 * i + 4 + j) for i in range(20) for j in range(4)])
    o = bpy.data.objects.new("Fox", me)
    bpy.context.scene.collection.objects.link(o)
    for n, pick in (("body", x < 1), ("tail", x >= 1)):
        o.vertex_groups.new(name=n).add([4 * int(i) + j for i in np.flatnonzero(pick) for j in range(4)], 1, "REPLACE")
    m = o.modifiers.new("Armature", "ARMATURE")
    m.object = arm
    b = arm.pose.bones["tail"]
    b.rotation_mode = "XYZ"
    sc = bpy.context.scene
    sc.frame_start, sc.frame_end = 1, 24
    for f in range(1, 25):
        b.rotation_euler = (0, 0, 0.6 * math.sin((f - 1) / 24 * 2 * math.pi * (1 if good else 0.8)))
        b.keyframe_insert("rotation_euler", frame=f)
    sc.frame_set(1)


class Review(Fresh):
    def shot(self):
        floor(size=8)
        camera("Cam", (0, -8, 3), (0, 0, 1), 40)
        sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN"))
        sun.data.energy, sun.rotation_euler = 3, (0.7, 0.2, 0)
        bpy.context.scene.collection.objects.link(sun)

    def test_faults_are_named_and_the_rest_is_not(self):
        self.shot()
        box("Good", (-2, 0, 1))
        bad = box("Inside out", (0, 0, 1))
        bad.data.flip_normals()
        part = box("One face", (2, 0, 1))
        part.data.polygons[1].flip()
        part.data.update()
        m = bpy.data.materials.new("Label")
        if m.node_tree is None:
            m.use_nodes = True
        n = m.node_tree.nodes.new("ShaderNodeTexImage")
        img = bpy.data.images.new("gone", 4, 4)
        img.source, img.filepath = "FILE", "//textures/gone.png"
        n.image = img
        m.node_tree.links.new(n.outputs[0], m.node_tree.nodes["Principled BSDF"].inputs["Base Color"])
        bpy.data.objects["Good"].data.materials.append(m)
        cam = bpy.data.objects["Cam"].data
        cam.dof.use_dof = True
        extra = camera("Other", (3, -3, 3), (0, 0, 1))
        bpy.context.scene.camera = extra
        before = everything()
        r = review({"name": "faults", "cameras": ["Cam"], "width": 320, "samples": 4})
        self.assertEqual(everything(), before)
        got = {(p["kind"], p.get("object") or p.get("material")): p for p in r["found"]}
        self.assertEqual(set(got), {("inside_out", "Inside out"), ("inside_out", "One face"), ("missing_map", "Label"), ("no_uvs", "Good")})
        self.assertEqual(got["inside_out", "Inside out"]["share_of_faces"], 1.0)
        self.assertAlmostEqual(got["inside_out", "One face"]["share_of_faces"], 1 / 6, places=2)
        self.assertEqual(got["missing_map", "Label"]["objects"], ["Good"])
        self.assertIn("no viewport was open", r["evidence"])
        px = ops_review._load(str(WS / "review/faults/Cam-normals.png"))
        red = (px[:, :, 0] > 0.4) & (px[:, :, 2] < 0.3)
        self.assertGreater(int(red[:, 130:190].sum()), 200)
        self.assertEqual(int(red[:, :110].sum()), 0)
        self.assertTrue((WS / "review/faults/sheet.png").exists())

    def test_pieces_merged_into_one_mesh_are_judged_alone(self):
        """Overlapping planks are no fault, nor is the inner skin of a hollow ball. One plank turned over is."""
        self.shot()
        merged("Lattice", *(box(f"p{i}", (i * 0.3, 0, 1), (0.1, 0.1, 1)) for i in range(4)), box("rail", (0.45, 0, 1), (2, 0.08, 0.08)))
        core = box("core", (-2, 0, 1), (0.8, 0.8, 0.8))
        core.data.flip_normals()
        merged("Hollow", box("skin", (-2, 0, 1)), core)
        self.assertEqual(ops_review._faces([t for t in ops_review.G.things()[0] if t.name in ("Lattice", "Hollow")]), [])
        turned = box("turned", (2, 0, 1))
        turned.data.flip_normals()
        merged("Mixed", box("fine", (2.2, 0.2, 1.2)), turned)
        got = ops_review._faces(ops_review.G.things()[0])
        self.assertEqual([(g["object"], g["share_of_faces"], g["pieces_with_it"]) for g in got], [("Mixed", 0.5, 1)])

    def test_fog_does_not_cover_the_clay(self):
        self.shot()
        box("Good", (0, 0, 1))
        plain = review({"name": "clear", "passes": ["clay"], "width": 200, "samples": 8})
        fog("Mist", (0, 0, 2), (30, 30, 12))
        review({"name": "misty", "passes": ["clay"], "width": 200, "samples": 8})
        a, b = (ops_review._load(str(WS / f"review/{n}/Cam-clay.png")) for n in ("clear", "misty"))
        self.assertLess(float(np.abs(a - b).mean()), 0.004)
        self.assertFalse(bpy.data.objects["Mist"].hide_render)
        self.assertEqual(plain["found"], [])

    def test_the_stand_in_says_so(self):
        self.shot()
        r = review({"name": "view", "passes": ["viewport"], "width": 200, "samples": 2})
        self.assertIn("no viewport was open", r["evidence"])

    def test_a_tail_that_does_not_come_round(self):
        self.shot()
        tail(True)
        r = review({"name": "good", "passes": ["clay"], "width": 200, "samples": 2, "strip": {"loop": True, "count": 4}})
        self.assertEqual(r["found"], [])
        self.assertEqual(r["loop"]["moving_objects"], 1)
        bpy.data.objects.remove(bpy.data.objects["Fox"])
        bpy.data.objects.remove(bpy.data.objects["Rig"])
        tail(False)
        before = everything()
        r = review({"name": "bad", "passes": ["clay"], "width": 200, "samples": 2, "strip": {"loop": True, "count": 4}})
        self.assertEqual(everything(), before)
        self.assertEqual([(p["kind"], p["object"], p["part"]) for p in r["found"]], [("loop_jumps", "Fox", "tail")])
        self.assertGreater(r["found"][0]["distance_m"], 2 * r["found"][0]["usual_step_m"])

    def test_before_and_after(self):
        self.shot()
        a = box("Left", (-1.5, 0, 1))
        box("Right", (1.5, 0, 1))
        review({"name": "v1", "passes": ["picture"], "width": 320, "samples": 16})
        a.scale = (1, 1, 1.5)
        r = review({"name": "v2", "passes": ["picture"], "width": 320, "samples": 16, "before": "v1", "crops": [{"box_percent": [20, 10, 48, 90], "name": "left"}, {"box_percent": [58, 10, 85, 60]}]})
        left, right = r["compared"]
        self.assertGreater(left["changed_share"], 0.03)
        self.assertLess(right["changed_share"], 0.005)
        self.assertNotIn("camera_changed", left)
        bpy.data.objects["Cam"].location.x += 0.1
        r = review({"name": "v3", "passes": ["picture"], "width": 320, "samples": 4, "before": "v1"})
        self.assertEqual(r["compared"][0]["camera_changed"], ["matrix"])

    def test_refusals(self):
        self.shot()
        before = everything()
        for args, says in (({"name": "../x"}, "not allowed"), ({"before": "nothing"}, "no review called"), ({"crops": [{"box_percent": [0, 0, 10, 10]}]}, "earlier review"), ({"strip": {"start": 5, "end": 5}}, "end after its start")):
            with self.assertRaisesRegex(ops.OpError, says):
                review({"width": 64, "samples": 1, **args})
            self.assertEqual(everything(), before, args)


if __name__ == "__main__":
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    done = unittest.main(argv=["layout", *argv], exit=False, verbosity=2).result
    if not done.wasSuccessful():
        raise SystemExit(1)
    print(json.dumps({"layout": "passed", "tests": done.testsRun}))
