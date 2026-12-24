"""Blender-side proof for exact edits: one point, handle, place or setting is changed by a measured amount, a preview
that no longer fits is refused, and only that edit comes out again after a rename, a reversal, hand work and a save.

    "$BLENDER_PATH" -b --factory-startup --python-exit-code 1 --python tests/exact.py -- [TestClass ...]
"""
# proof: in-blender
import json
import math
import os
import sys
import tempfile
import unittest
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Euler, Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
import editable as T
from gpu_mcp_bridge import ops
from gpu_mcp_bridge import ops_exact as X
from gpu_mcp_bridge import ops_rna as R
from gpu_mcp_bridge import seen

WAVY = [(0, 0, 0), (.4, .13, .05), (.71, -.2, .31), (1.3, .02, .27), (1.62, .5, -.11), (2.2, .41, .07), (2.31, -.3, .4)]


def clean():
    bpy.ops.wm.read_homefile(use_empty=True)
    seen.forget()
    X._PLANS.clear()


def curve(name, places, kind="AUTO", at=(0, 0, 0), cyclic=False, type="BEZIER"):
    c = bpy.data.curves.new(name, "CURVE")
    c.dimensions, c.bevel_depth, c.resolution_u = "3D", 0.01, 8
    add_spline(c, places, kind, cyclic, type)
    o = bpy.data.objects.new(name, c)
    o.location = at
    bpy.context.scene.collection.objects.link(o)
    bpy.context.view_layer.update()
    return o


def add_spline(c, places, kind="AUTO", cyclic=False, type="BEZIER"):
    s = c.splines.new(type)
    pts = s.bezier_points if type == "BEZIER" else s.points
    pts.add(len(places) - 1)
    for p, co in zip(pts, places):
        if type == "BEZIER":
            p.co, p.handle_left_type, p.handle_right_type = co, kind, kind
            if kind in ("FREE", "ALIGNED"):
                p.handle_left, p.handle_right = Vector(co) - Vector((.1, .03, 0)), Vector(co) + Vector((.1, .03, 0))
        else:
            p.co = (*co, 1)
        p.radius, p.tilt = 1 + co[0] / 9, co[1]
    s.use_cyclic_u = cyclic
    return s


def bits(o):
    """Every stored number of a shape, by a reader of the test's own."""
    d, out = o.data, []

    def take(items, name, width, t=np.float32):
        a = np.empty(len(items) * width, t)
        items.foreach_get(name, a)
        out.append(a.tobytes())
    if isinstance(d, bpy.types.Curve):
        for s in d.splines:
            if s.type == "BEZIER":
                for n in ("co", "handle_left", "handle_right"):
                    take(s.bezier_points, n, 3)
                for n in ("handle_left_type", "handle_right_type"):
                    take(s.bezier_points, n, 1, np.int32)
                take(s.bezier_points, "radius", 1), take(s.bezier_points, "tilt", 1)
            else:
                take(s.points, "co", 4)
    elif isinstance(d, bpy.types.Lattice):
        take(d.points, "co_deform", 3)
    elif isinstance(d, bpy.types.Mesh):
        take(d.vertices, "co", 3)
    return out


def places(o, s=0):
    return [tuple(p.co)[:3] for p in (o.data.splines[s].bezier_points if o.data.splines[s].type == "BEZIER" else o.data.splines[s].points)]


def hand(name, o, s=0):
    """What an artist does in edit mode, with Blender's own operator."""
    bpy.ops.object.select_all(action="DESELECT")
    bpy.context.view_layer.objects.active = o
    o.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    if name == "reverse":
        bpy.ops.curve.select_all(action="SELECT")
        bpy.ops.curve.switch_direction()
    elif name == "subdivide":
        bpy.ops.curve.select_all(action="SELECT")
        bpy.ops.curve.subdivide()
    bpy.ops.object.mode_set(mode="OBJECT")


def drop_point(o, i):
    bpy.ops.object.select_all(action="DESELECT")
    bpy.context.view_layer.objects.active = o
    o.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.curve.select_all(action="DESELECT")
    o.data.splines[0].bezier_points[i].select_control_point = True
    bpy.ops.curve.delete(type="VERT")
    bpy.ops.object.mode_set(mode="OBJECT")


def do(**args):
    p = X.op_exact_plan(args)
    return X.op_exact_apply({**args, "plan": p["plan"]})


def at(o, i, s=0):
    return f"objects/{o.name}/data/splines/{s}/{'bezier_points' if o.data.splines[s].type == 'BEZIER' else 'points'}/{i}"


MM = {"by": [1, 0, 0], "unit": "mm"}


class Case(unittest.TestCase):
    def setUp(self):
        clean()

    def no(self, words, f, args):
        with self.assertRaises(ops.OpError) as e:
            f(args)
        for w in [words] if isinstance(words, str) else words:
            self.assertIn(w, str(e.exception))
        return str(e.exception)

    def close(self, a, b, tol):
        self.assertLessEqual(max(abs(x - y) for x, y in zip(a, b)), tol, f"{tuple(a)} is not {tuple(b)}")


class SettingsWrites(Case):
    """describe and set_props: the plain way to change a setting."""

    def test_an_address_that_was_read_cannot_write_to_another_point_after_a_reversal(self):
        o = curve("Cable", WAVY)
        R.op_describe({"target": at(o, 1)})
        hand("reverse", o)
        was = bits(o)
        said = self.no(["runs the other way", at(o, 5)], R.op_set_props, {"target": at(o, 1), "props": {"radius": 2}})
        self.assertIn("Nothing was changed", said)
        self.assertEqual(bits(o), was)
        R.op_describe({"target": at(o, 5)})
        R.op_set_props({"target": at(o, 5), "props": {"radius": 2}})
        self.close(o.data.splines[0].bezier_points[5].co, WAVY[1], 1e-6)
        self.assertEqual(o.data.splines[0].bezier_points[5].radius, 2)

    def test_a_name_that_went_to_another_object(self):
        a, b = curve("Cable", WAVY), curve("Spare", WAVY[::-1])
        R.op_describe({"target": at(a, 1)})
        a.name = "Main"
        b.name = "Cable"
        self.no("Main", R.op_set_props, {"target": at(b, 1), "props": {"radius": 2}})
        R.op_describe({"target": "objects/Main"})
        a.name = "Old"
        b.name = "Main"
        self.no("Old", R.op_set_props, {"target": "objects/Main", "props": {"hide_render": True}})
        self.assertFalse(b.hide_render)

    def test_a_rotation_that_blender_ignores_is_refused(self):
        o = T.box("Import", (1, 2, 3), (0, 0, 0))
        rig = bpy.data.objects.new("Rig", bpy.data.armatures.new("Rig"))
        bpy.context.scene.collection.objects.link(rig)
        bpy.context.view_layer.objects.active = rig
        bpy.ops.object.mode_set(mode="EDIT")
        rig.data.edit_bones.new("Arm").tail = (0, 0, 1)
        bpy.ops.object.mode_set(mode="OBJECT")
        ways = {"rotation_euler": [0, 0, 1], "rotation_quaternion": [.8, 0, 0, .6], "rotation_axis_angle": [1, 0, 0, 1]}
        for q, address, help_ in ((o, "objects/Import", "transform"), (rig.pose.bones["Arm"], "objects/Rig/pose/bones/Arm", "set_props")):
            for mode, live in (("QUATERNION", "rotation_quaternion"), ("AXIS_ANGLE", "rotation_axis_angle"), ("XYZ", "rotation_euler"), ("ZYX", "rotation_euler")):
                q.rotation_mode = mode
                for k, v in ways.items():
                    was = {w: tuple(getattr(q, w)) for w in ways}
                    if k == live:
                        self.assertIn(k, R.op_set_props({"target": address, "props": {k: v}})["set"])
                        self.assertNotEqual(tuple(getattr(q, k)), was[k])
                        setattr(q, k, was[k])
                        continue
                    words = [mode, live, "Nothing was changed"]
                    self.no([*words, help_], R.op_set_props, {"target": address, "props": {k: v, "lock_scale": [True] * 3}})
                    self.no(words, X.op_exact_plan, {"id": "turn", "target": address, "set": {k: v}})
                    self.no(words, X.op_exact_plan, {"id": "turn", "target": address, "add": {k: v}})
                    self.assertEqual({w: tuple(getattr(q, w)) for w in ways}, was)
                    self.assertFalse(any(q.lock_scale))
        o.rotation_mode = "QUATERNION"
        self.no(["QUATERNION", "delta_rotation_quaternion"], R.op_set_props, {"target": "objects/Import", "props": {"delta_rotation_euler": [0, 0, 1]}})
        for props in ({"rotation_mode": "XYZ", "rotation_euler": [0, 0, 1]}, {"rotation_euler": [0, 0, 1], "rotation_mode": "XYZ"}):  # the order they are given in does not matter
            o.rotation_mode, o.rotation_quaternion = "QUATERNION", (1, 0, 0, 0)
            R.op_set_props({"target": "objects/Import", "props": props})
            bpy.context.view_layer.update()
            self.close(o.matrix_world.to_euler(), (0, 0, 1), 1e-6)
        self.no("QUATERNION", R.op_set_props, {"target": "objects/Import", "props": {"rotation_mode": "QUATERNION", "rotation_euler": [0, 0, 2]}})
        self.assertEqual(o.rotation_mode, "XYZ")
        self.no("rotation_mode", X.op_exact_plan, {"id": "turn", "target": "objects/Import", "set": {"rotation_mode": "QUATERNION", "rotation_euler": [0, 0, 2]}})
        R.op_set_props({"target": "objects/Import", "props": ways})  # every way at once, as describe reads them: the one it turns by counts

    def test_modifiers_in_another_order(self):
        o = T.box("Box", (1, 1, 1), (0, 0, 0))
        o.modifiers.new("One", "BEVEL"), o.modifiers.new("Two", "BEVEL")
        R.op_describe({"target": "objects/Box/modifiers/0"})
        o.modifiers.move(0, 1)
        self.no("objects/Box/modifiers/1", R.op_set_props, {"target": "objects/Box/modifiers/0", "props": {"width": .3}})

    def later(self, *steps, restart=True):
        """The artist works on the file and it is opened again, in a new Blender (which remembers nothing by itself) or not."""
        for s in steps:
            s()
        path = os.path.join(self.home, "a.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        if restart:
            seen.forget()
            seen._FILE["path"] = None

    def in_a_workspace(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        was = ops.WORKSPACE

        def back():
            ops.WORKSPACE = was
            seen._FILE["path"] = None
        self.addCleanup(back)
        ops.WORKSPACE = self.home = d.name
        os.mkdir(os.path.join(d.name, ".bgmcp"))

    def test_work_by_hand_before_the_file_is_opened_again(self):
        """Each kind of renumbering, with Blender still running and after it was started again."""
        self.in_a_workspace()

        def swap():
            a, b = bpy.data.objects["Cable"], bpy.data.objects["Rope"]
            a.name = "x"
            b.name, a.name = "Cable", "Rope"

        def replaced():
            bpy.data.objects["Cable"].name = "Old"
            curve("Cable", [(9, 9, 9), (8, 9, 9), (7, 7, 9), (7, 8, 9), (7, 9, 9), (6, 9, 9), (5, 9, 8)], at=(3, 3, 3))
        o = lambda: bpy.data.objects["Cable"]  # noqa: E731
        for restart in (False, True):
            for listed in (False, True):
                for name, hand_, said in (("reversed", lambda: hand("reverse", o()), "bezier_points/4"), ("an earlier point deleted", lambda: drop_point(o(), 0), "bezier_points/1"),
                                          ("the point deleted", lambda: drop_point(o(), 2), None), ("points added", lambda: hand("subdivide", o()), "bezier_points/4"),
                                          ("names swapped", swap, "'Rope'"), ("name taken over", replaced, "'Old'"), ("nothing", lambda: None, "")):
                    with self.subTest(name, restart=restart, listed=listed):
                        clean()
                        seen._FILE["path"] = None
                        if os.path.exists(os.path.join(self.home, ".bgmcp", "seen.jsonl")):
                            os.remove(os.path.join(self.home, ".bgmcp", "seen.jsonl"))
                        curve("Cable", WAVY), curve("Rope", [(p[2] * 3, p[0], 1) for p in WAVY], at=(4, 0, 0))
                        t = at(o(), 2)
                        R.op_describe({"target": t.rpartition("/")[0], "props": ["co"]} if listed else {"target": t})
                        R.op_describe({"target": "objects/Cable"})
                        self.later(hand_, restart=restart)
                        was = bits(o())
                        ask = {"target": t, "props": {"radius": 2}}
                        if said == "":
                            R.op_set_props(ask)
                            self.assertEqual(o().data.splines[0].bezier_points[2].radius, 2)
                            continue
                        got = self.no("Nothing was changed", R.op_set_props, ask)
                        self.assertIn(said or "not there any more", got)
                        self.assertEqual(bits(o()), was)
                        if name.startswith("name"):
                            self.no(said, R.op_set_props, {"target": "objects/Cable", "props": {"hide_render": True}})
                            self.assertFalse(o().hide_render)

    def test_ordinary_work_by_hand_is_no_other_object(self):
        """Moved, or reshaped, or painted: it is still the same thing, among others that share its shape."""
        self.in_a_workspace()
        a = T.box("Crate", (1, 1, 1), (0, 0, 0))
        for n in range(3):
            q = bpy.data.objects.new(f"Crate {n}", a.data)
            q.location.x = 3 + n
            bpy.context.scene.collection.objects.link(q)
        lamp = bpy.data.objects.new("Lamp", bpy.data.lights.new("Lamp", "POINT"))
        bpy.context.scene.collection.objects.link(lamp)
        for n in ("objects/Crate", "objects/Lamp", "lights/Lamp"):
            R.op_describe({"target": n})
        self.later(lambda: setattr(a, "location", (0, 9, 0)), lambda: setattr(lamp, "location", (0, 9, 5)), lambda: setattr(lamp.data, "energy", 7))
        for n in ("objects/Crate", "objects/Lamp", "lights/Lamp"):
            R.op_set_props({"target": n, "props": {"color": [1, .5, .5]} if n[0] == "l" else {"hide_render": True}})

    def test_a_thing_the_assistant_makes_itself_is_not_held_to_an_older_one(self):
        self.in_a_workspace()
        o = curve("Cable", WAVY)
        R.op_describe({"target": at(o, 2)})
        clean_ = bpy.ops.wm.read_homefile
        clean_(use_empty=True)
        absent = seen.missing()
        self.assertEqual(seen.missing(), absent)
        self.assertEqual(absent, {("objects", "Cable")})
        o = curve("Cable", [(p[1], p[0], 5) for p in WAVY])
        seen.made(absent)
        R.op_set_props({"target": at(o, 2), "props": {"radius": 2}})

    def test_a_modifier_known_from_its_list(self):
        o = T.box("Box", (1, 1, 1), (0, 0, 0))
        o.modifiers.new("One", "BEVEL"), o.modifiers.new("Two", "BEVEL")
        R.op_describe({"target": "objects/Box/modifiers"})
        o.modifiers.move(0, 1)
        self.no("objects/Box/modifiers/1", R.op_set_props, {"target": "objects/Box/modifiers/0", "props": {"width": .3}})

    def test_expect(self):
        o = curve("Cable", WAVY)
        o.data.splines[0].bezier_points[2].radius = 1.7
        self.no("as expected", R.op_set_props, {"target": at(o, 2), "props": {"radius": 3}, "expect": {"radius": 1}})
        R.op_set_props({"target": at(o, 2), "props": {"radius": 3}, "expect": {"radius": 1.7}})
        self.assertEqual(o.data.splines[0].bezier_points[2].radius, 3)

    def test_names_with_dots_and_names_that_are_elsewhere(self):
        lamp = bpy.data.objects.new("L", bpy.data.lights.new("Bulb", "POINT"))
        twin = bpy.data.objects.new("M", lamp.data)
        for o in (lamp, twin):
            bpy.context.scene.collection.objects.link(o)
        r = R.op_set_props({"target": "objects/L", "props": {"data.energy": 50, "hide_render": True, "location": [1, 2, 3]}, "expect": {"data.energy": lamp.data.energy}})
        self.assertEqual((lamp.data.energy, lamp.hide_render, tuple(lamp.location)), (50, True, (1, 2, 3)))
        self.assertEqual(r["changed"]["data.energy"][1], 50)
        self.assertIn("M", r["notes"][0])
        # All or nothing, across the blocks as well.
        self.no("no setting named 'nonsense'", R.op_set_props, {"target": "objects/L", "props": {"hide_render": False, "data.energy": 7, "data.nonsense": 1}})
        self.assertEqual((lamp.data.energy, lamp.hide_render), (50, True))
        self.no("render.fps", R.op_set_props, {"target": "scene", "props": {"fps": 30}})
        R.op_set_props({"target": "scene", "props": {"render.fps": 30}})
        self.assertEqual(bpy.context.scene.render.fps, 30)
        self.no("data.energy", R.op_set_props, {"target": "objects/L", "props": {"energy": 5}})
        T.box("Box", (1, 1, 1), (0, 0, 0))
        self.no("objects/Box", R.op_set_props, {"target": "meshes/" + bpy.data.objects["Box"].data.name, "props": {"dimensions": [1, 1, 1]}})
        with self.assertRaises(ops.OpError):
            R.op_set_props({"target": "scene", "props": {"render.filepath": "/tmp/x"}})

    def test_reports_what_was_stored(self):
        o = curve("Cable", WAVY, at=(0, 0, 0))
        r = R.op_set_props({"target": "objects/Cable", "props": {"location": [8192.001, 0, 0]}})
        self.assertEqual(np.float32(r["changed"]["location"][1][0]), o.location.x)
        o.location.x = 8192
        r = R.op_set_props({"target": "objects/Cable", "props": {"location": [8192.001, 0, 0]}})
        self.assertAlmostEqual(r["not_exact"]["location"]["off_by"], 0.001 - 0.0009765625, 6)

    def test_a_change_that_cannot_be_stored_is_refused(self):
        o = curve("Cable", WAVY, at=(1e6, 0, 0))
        self.no("smaller than the steps", R.op_set_props, {"target": "objects/Cable", "props": {"location": [1000000.001, 0, 0]}})
        self.assertEqual(o.location.x, 1e6)
        # The same value again is no lost change.
        R.op_set_props({"target": "objects/Cable", "props": {"location": [1e6, 0, 0]}})

    def test_part_of_a_move_that_is_lost_is_said(self):
        curve("Cable", WAVY, at=(1e6, 0, 0))
        r = R.op_set_props({"target": "objects/Cable", "props": {"location": [1000000.001, 5, 0]}})
        self.assertIn("location", r["changed"])

    def test_handles_that_move_too_are_named(self):
        o = curve("Cable", WAVY)
        r = R.op_set_props({"target": at(o, 3), "props": {"co": [1.3, .1, .27]}})
        self.assertEqual(r["also"]["handles_placed_again"], [f"splines/0/bezier_points/{i}" for i in (2, 3, 4)])

    def test_small_numbers_never_read_as_zero(self):
        o = curve("Cable", WAVY)
        o.location.x = 0.00001234
        self.assertAlmostEqual(R.op_describe({"target": "objects/Cable"})["values"]["location"][0], 0.0000123, 9)
        v = R.op_describe({"target": "objects/Cable", "props": ["location"]})["props"]["location"]["value"][0]
        self.assertEqual(np.float32(v), np.float32(o.location.x))


class Moves(Case):
    def test_a_plan_changes_nothing_and_an_edit_changes_one_point(self):
        for kind in ("AUTO", "FREE", "ALIGNED", "VECTOR"):
            clean()
            o = curve("Cable", WAVY, kind)
            was, co = bits(o), places(o)
            p = X.op_exact_plan({"id": "tip", "target": at(o, 3), "move": MM})
            self.assertEqual(bits(o), was, kind)
            X.op_exact_apply({"id": "tip", "target": at(o, 3), "move": MM, "plan": p["plan"]})
            now = places(o)
            self.close(now[3], (1.301, .02, .27), 2e-7)
            self.assertEqual(now[:3] + now[4:], co[:3] + co[4:])
            r = do(undo="tip")
            self.assertTrue(r["changed"])
            self.assertEqual(bits(o), was, kind)

    def test_handles_go_along_or_stay(self):
        o = curve("Cable", WAVY, "FREE")
        h = o.data.splines[0].bezier_points[3].handle_left.copy()
        do(id="a", target=at(o, 3), move=MM)
        self.close(o.data.splines[0].bezier_points[3].handle_left, h + Vector((.001, 0, 0)), 2e-7)
        do(undo="a")
        do(id="b", target=at(o, 3), move=MM, handles="stay")
        self.assertEqual(o.data.splines[0].bezier_points[3].handle_left, h)

    def test_neighbours(self):
        o = curve("Cable", WAVY, "AUTO")
        was, s = bits(o), o.data.splines[0]
        p = X.op_exact_plan({"id": "a", "target": at(o, 3), "move": MM})
        self.assertEqual(p["also"]["handles_placed_again"], [f"splines/0/bezier_points/{i}" for i in (2, 3, 4)])
        self.no("bend the curve", X.op_exact_plan, {"id": "a", "target": at(o, 3), "move": MM, "neighbours": "refuse"})
        self.assertEqual(bits(o), was)
        hands = [(tuple(q.handle_left), tuple(q.handle_right)) for q in s.bezier_points]
        do(id="a", target=at(o, 3), move=MM, neighbours="pin")
        self.assertEqual([hands[i] for i in (0, 1, 2, 4, 5, 6)], [(tuple(s.bezier_points[i].handle_left), tuple(s.bezier_points[i].handle_right)) for i in (0, 1, 2, 4, 5, 6)])
        do(undo="a")
        self.assertEqual(bits(o), was)

    def test_a_handle_alone(self):
        o = curve("Cable", WAVY, "FREE")
        co, was = places(o), bits(o)
        do(id="h", target=at(o, 2) + "/handle_right", move={"by": [0, 2, 0], "unit": "mm"})
        self.assertEqual(places(o), co)
        self.assertNotEqual(bits(o), was)
        do(undo="h")
        self.assertEqual(bits(o), was)

    def test_an_automatic_handle_asks(self):
        o = curve("Cable", WAVY, "AUTO")
        ask = {"id": "h", "target": at(o, 2) + "/handle_right", "move": MM}
        p = X.op_exact_plan(ask)
        self.assertEqual([c["id"] for c in p["conflicts"]], ["handle"])
        self.no("first answer", X.op_exact_apply, {**ask, "plan": p["plan"]})
        was = bits(o)
        do(**ask, resolve={"handle": "free"})
        self.assertEqual(o.data.splines[0].bezier_points[2].handle_right_type, "FREE")
        do(undo="h")
        self.assertEqual(bits(o), was)

    def test_turned_and_scaled_hulls(self):
        """The four ships of the release demo: 1 mm along the hull's own X, measured in the world."""
        for n, (k, turn) in enumerate(((1, (0, 0, 0)), (1.25, (.3, -.8, 1.1)), (.85, (2, .1, -.4)), (1.1, (-1, 2.2, .7)))):
            clean()
            hull = T.box(f"Hull {n}", (4, 2, 1), (30, -12, 7))
            hull.rotation_euler, hull.scale = turn, (k, k, k)
            o = curve("Antenna", [(0, 0, 0), (.05, 0, .5), (-.03, .02, 1.1), (.01, 0, 1.6)], at=(1, 0, .5))
            o.parent, o.rotation_euler = hull, (.2, .1, 0)
            bpy.context.view_layer.update()
            tip = lambda: o.matrix_world @ o.data.splines[0].bezier_points[-1].co
            a, others = tip(), places(o)[:-1]
            r = do(id="tip", target=at(o, 3), move={**MM, "axes_of": hull.name})
            axis = (hull.matrix_world.to_3x3() @ Vector((1, 0, 0))).normalized()
            self.close(tip() - a, axis * .001, 6e-6)  # the picture is made in 32 bits, 30 m out
            self.assertLess(r["stored"]["off_by_mm"], .001)
            self.assertEqual(places(o)[:-1], others)
            self.assertEqual("scaled" in r["meaning"], k != 1)
            do(id="tip", move={**MM, "axes_of": hull.name, "own_units": True})
            self.close(tip() - a, axis * .001 * k, 6e-6)
            do(undo="tip")
            self.assertEqual(tip(), a)

    def test_uneven_scale_and_shear(self):
        base = T.box("Base", (1, 1, 1), (1, 2, 3))
        base.scale, base.rotation_euler = (2, .5, 1), (.4, .5, .6)
        o = curve("Wire", WAVY, "FREE")
        o.parent, o.rotation_euler = base, (.7, -.3, .2)
        bpy.context.view_layer.update()
        a = o.matrix_world @ o.data.splines[0].bezier_points[4].co
        do(id="w", target=at(o, 4), move={"by": [0, 0, 5], "unit": "mm", "space": "world"})
        self.close(o.matrix_world @ o.data.splines[0].bezier_points[4].co - a, (0, 0, .005), 1e-6)

    def test_move_to_a_place(self):
        o = curve("Wire", WAVY, "ALIGNED", at=(3, 1, 0))
        do(id="w", target=at(o, 6), move={"to": [5.5, .7, .4], "unit": "m"})
        self.close(o.matrix_world @ o.data.splines[0].bezier_points[6].co, (5.5, .7, .4), 1e-6)

    def test_an_object_under_a_parent(self):
        base = T.box("Base", (1, 1, 1), (1, 2, 3))
        base.scale, base.rotation_euler = (2, .5, 1), (.4, .5, .6)
        o = T.box("Lamp", (.1, .1, .1), (0, 0, 0))
        o.parent, o.location = base, (.2, .3, .4)
        o.matrix_parent_inverse = Matrix.Rotation(.3, 4, "X")
        bpy.context.view_layer.update()
        a, was = o.matrix_world.translation.copy(), o.location.copy()
        do(id="l", target="objects/Lamp", move={"by": [0, 0, 10], "unit": "mm", "space": "world"})
        self.close(o.matrix_world.translation - a, (0, 0, .01), 2e-6)
        do(undo="l")
        self.assertEqual(o.location, was)

    def test_far_from_the_origin(self):
        for far, fine in ((0, True), (8192, False), (1e6, False)):
            clean()
            o = curve("Cable", WAVY, at=(far, 0, 0))
            ask = {"id": "o", "target": "objects/Cable", "move": {**MM, "space": "world"}}
            if fine:
                do(**ask)
                self.assertAlmostEqual(o.location.x, .001, 9)
            else:
                self.no(["can't be stored", "Nothing was changed"], X.op_exact_plan, ask)
                self.assertEqual(o.location.x, far)
            # The point keeps the millimetre, and the plan says when the picture can't show it.
            r = do(id="p", target=at(o, 3), move=MM)
            self.assertAlmostEqual(o.data.splines[0].bezier_points[3].co.x, 1.301, 6)
            self.assertEqual(any("will not be seen right" in n for n in r["notes"]), far > 1000)

    def test_tolerance_can_be_given(self):
        o = curve("Cable", WAVY, at=(8192, 0, 0))
        r = do(id="o", target="objects/Cable", move={**MM, "space": "world"}, tolerance_mm=.1)
        self.assertEqual(r["stored"], {"asked_mm": 1, "stored_mm": .9765625, "off_by_mm": .0234})
        self.assertEqual(o.location.x, 8192.0009765625)

    def test_needs_a_unit(self):
        o = curve("Cable", WAVY)
        self.no("unit", X.op_exact_plan, {"id": "a", "target": at(o, 1), "move": {"by": [1, 0, 0]}})

    def test_scene_units(self):
        bpy.context.scene.unit_settings.system, bpy.context.scene.unit_settings.scale_length = "METRIC", .01
        o = curve("Cable", WAVY)
        r = do(id="a", target=at(o, 3), move=MM)
        self.assertAlmostEqual(o.data.splines[0].bezier_points[3].co.x, 1.4, 6)
        self.assertAlmostEqual(r["stored"]["stored_mm"], 1, 4)

    def test_other_shapes(self):
        m = T.box("Box", (1, 1, 1), (0, 0, 0))
        l = bpy.data.objects.new("Cage", bpy.data.lattices.new("Cage"))
        l.data.points_u = l.data.points_v = l.data.points_w = 3
        bpy.context.scene.collection.objects.link(l)
        n = curve("Nurbs", WAVY, type="NURBS")
        for o, target in ((m, "objects/Box/data/vertices/5"), (l, "objects/Cage/data/points/13"), (n, at(n, 2))):
            was = bits(o)
            r = do(id="x", target=target, move=MM)
            self.assertNotEqual(bits(o), was)
            self.assertLess(r["stored"]["off_by_mm"], .001)
            do(undo="x")
            self.assertEqual(bits(o), was, o.name)
            X.op_exact_mark({"name": "x", "remove": True})

    def test_hair_curves(self):
        c = bpy.data.hair_curves.new("Fur")
        c.add_curves([4, 5])
        c.position_data.foreach_set("vector", np.random.default_rng(1).random(27, np.float32))
        o = bpy.data.objects.new("Fur", c)
        bpy.context.scene.collection.objects.link(o)
        read = lambda: [tuple(p.position) for p in c.points]
        was = read()
        do(id="f", target="objects/Fur/data/points/6", move=MM)
        self.assertEqual([i for i, (a, b) in enumerate(zip(was, read())) if a != b], [6])
        do(undo="f")
        self.assertEqual(read(), was)

    def test_settings(self):
        o = curve("Cable", WAVY)
        lamp = bpy.data.objects.new("Lamp", bpy.data.lights.new("Bulb", "POINT"))
        bpy.context.scene.collection.objects.link(lamp)
        lamp.data.energy = 40
        do(id="r", target=at(o, 2), set={"radius": 2.5}, add={"tilt": .1})
        self.assertEqual(o.data.splines[0].bezier_points[2].radius, 2.5)
        do(id="e", target="lights/Bulb", add={"energy": 10})
        self.assertEqual(lamp.data.energy, 50)
        lamp.data.energy = 70  # by hand
        do(undo="e")
        self.assertEqual(lamp.data.energy, 60)
        do(undo="r")
        self.close([o.data.splines[0].bezier_points[2].radius, o.data.splines[0].bezier_points[2].tilt], [1 + .71 / 9, -.2], 1e-6)


class Stale(Case):
    def plan(self, o, i, **more):
        ask = {"id": "tip", "target": at(o, i), "move": MM, **more}
        return {**ask, "plan": X.op_exact_plan(ask)["plan"]}

    def fresh(self, said):
        """The request a refusal offers."""
        return json.loads(said[said.index("exact_apply with ") + 17:])

    def test_reversed_and_renamed(self):
        o = curve("Antenna", WAVY)
        ask = self.plan(o, 6)
        hand("reverse", o)
        o.name = "Mast"
        was = bits(o)
        said = self.no(["stale", "found again as objects/Mast/data/splines/0/bezier_points/0"], X.op_exact_apply, ask)
        self.assertEqual(bits(o), was)
        X.op_exact_apply(self.fresh(said))
        self.close(places(o)[0], Vector(WAVY[6]) + Vector((.001, 0, 0)), 3e-7)
        self.assertEqual(places(o)[1:], [tuple(Vector(p)) for p in WAVY[5::-1]])

    def test_in_a_file_that_was_worked_on_and_opened_again(self):
        o, twin = curve("Antenna", WAVY), curve("Twin", WAVY, at=(3, 0, 0))
        lamp = T.box("Lamp", (1, 1, 1), (2, 2, 2))
        ask = self.plan(o, 6)
        place = {"id": "l", "target": "objects/Lamp", "move": MM}
        place["plan"] = X.op_exact_plan(place)["plan"]
        hand("reverse", o)
        o.name, lamp.name = "Mast", "Lantern"
        with tempfile.TemporaryDirectory() as d:
            bpy.ops.wm.save_as_mainfile(filepath=os.path.join(d, "a.blend"))
            bpy.ops.wm.open_mainfile(filepath=os.path.join(d, "a.blend"))
        said = self.no("found again as objects/Mast/data/splines/0/bezier_points/0", X.op_exact_apply, ask)
        X.op_exact_apply(self.fresh(said))
        self.close(places(bpy.data.objects["Mast"])[0], Vector(WAVY[6]) + Vector((.001, 0, 0)), 3e-7)
        self.no("found again as objects/Lantern", X.op_exact_apply, place)

    def test_the_same_file_opened_again_keeps_the_plan(self):
        """Nothing changed, so what was agreed to still holds. Shapes that others share and a turned hull count too."""
        for kind in ("AUTO", "FREE", "ALIGNED"):
            clean()
            hull = curve("Hull", WAVY, at=(5, 2, 1))
            hull.rotation_euler, hull.scale = (.3, .2, 1), (1.5, 1.5, 1.5)
            o, b = curve("Antenna", WAVY, kind), curve("Other", WAVY)
            o.parent, b.data = hull, o.data
            bpy.context.view_layer.update()
            ask = self.plan(o, 6, resolve={"shared": "all", "handle": "free"} if kind == "AUTO" else {"shared": "all"}, move={**MM, "axes_of": "Hull"})
            with tempfile.TemporaryDirectory() as d:
                bpy.ops.wm.save_as_mainfile(filepath=os.path.join(d, "a.blend"))
                bpy.ops.wm.open_mainfile(filepath=os.path.join(d, "a.blend"))
            self.assertTrue(X.op_exact_apply(ask)["changed"], kind)

    def test_a_point_that_was_left_alone_is_found_whatever_happened_beside_it(self):
        """A neighbour dragged, both dragged, the curve closed or opened, with the file open or opened again."""
        def drag(*which):
            def go():
                for i in which:
                    p = bpy.data.objects["Antenna"].data.splines[0].bezier_points[i]
                    p.co.z += .5
            return go

        def ring(on):
            return lambda: setattr(bpy.data.objects["Antenna"].data.splines[0], "use_cyclic_u", on)
        for i, cyclic, step in ((6, False, drag(5)), (3, False, drag(2, 4)), (3, False, drag(1, 2, 4, 5)), (3, False, drag(0, 1, 2, 4, 5, 6)), (6, False, ring(True)), (0, True, ring(False)), (3, False, ring(True)), (6, False, drag(4, 5))):
            for again in (False, True):
                with self.subTest(i=i, cyclic=cyclic, again=again):
                    clean()
                    o = curve("Antenna", WAVY, "FREE", cyclic=cyclic)
                    curve("Other", [(p[2] * 3, p[0], 1) for p in WAVY])
                    ask = self.plan(o, i)
                    step()
                    if again:
                        with tempfile.TemporaryDirectory() as d:
                            bpy.ops.wm.save_as_mainfile(filepath=os.path.join(d, "a.blend"))
                            bpy.ops.wm.open_mainfile(filepath=os.path.join(d, "a.blend"))
                    said = self.no("The same wish would now do this", X.op_exact_apply, ask)
                    X.op_exact_apply(self.fresh(said))
                    self.close(places(bpy.data.objects["Antenna"])[i], Vector(WAVY[i]) + Vector((.001, 0, 0)), 3e-7)

    def test_one_more_object_that_shares_the_shape_makes_it_stale(self):
        o, b, c = curve("Antenna", WAVY, "FREE"), curve("Other", WAVY), curve("Third", WAVY)
        b.data = o.data
        ask = self.plan(o, 6, resolve={"shared": "all"})
        c.data = o.data
        self.no("stale", X.op_exact_apply, ask)

    def test_two_that_could_be_it_are_named_and_neither_is_written(self):
        o = curve("Antenna", WAVY)
        curve("Twin", WAVY)
        ask = self.plan(o, 6)
        o.name = "Mast"
        with tempfile.TemporaryDirectory() as d:
            bpy.ops.wm.save_as_mainfile(filepath=os.path.join(d, "a.blend"))
            bpy.ops.wm.open_mainfile(filepath=os.path.join(d, "a.blend"))
        was = [bits(bpy.data.objects[n]) for n in ("Mast", "Twin")]
        self.no(["could be any of these now", "Mast", "Twin"], X.op_exact_apply, ask)
        self.assertEqual([bits(bpy.data.objects[n]) for n in ("Mast", "Twin")], was)

    def test_reversed_alone(self):
        o = curve("Antenna", WAVY)
        ask = self.plan(o, 1)
        hand("reverse", o)
        self.no("bezier_points/5", X.op_exact_apply, ask)

    def test_the_name_went_to_another(self):
        o, b = curve("Antenna", WAVY), curve("Spare", WAVY)
        ask = self.plan(o, 6)
        o.name = "Mast"
        b.name = "Antenna"
        was = bits(b)
        self.no("objects/Mast/", X.op_exact_apply, ask)
        self.assertEqual(bits(b), was)

    def test_something_else_moved(self):
        o = curve("Antenna", WAVY)
        ask = self.plan(o, 6)
        o.data.splines[0].bezier_points[2].co.z += .1
        said = self.no(["stale", "the shape of Antenna"], X.op_exact_apply, ask)
        self.assertNotIn("found again", said)

    def test_hull_turned(self):
        hull = T.box("Hull", (1, 1, 1), (0, 0, 0))
        o = curve("Antenna", WAVY)
        ask = self.plan(o, 6, move={**MM, "axes_of": "Hull"})
        hull.rotation_euler.z = 1
        bpy.context.view_layer.update()
        self.no("how Hull is turned", X.op_exact_apply, ask)

    def test_the_camera_moved(self):
        T.camera((0, -9, 2), (1, 0, 0)) if hasattr(T, "camera") else None
        cam = bpy.context.scene.camera or bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
        if not cam.users_scene:
            bpy.context.scene.collection.objects.link(cam)
        bpy.context.scene.camera = cam
        cam.location, cam.rotation_euler = (0, -9, 2), (1.4, 0, 0)
        o = curve("Antenna", WAVY)
        ask = self.plan(o, 6, move={**MM, "space": "camera"})
        cam.rotation_euler.z = .2
        bpy.context.view_layer.update()
        self.no("the camera", X.op_exact_apply, ask)

    def test_point_deleted(self):
        o = curve("Antenna", WAVY)
        ask = self.plan(o, 2)
        drop_point(o, 2)
        was = bits(o)
        self.no("stale", X.op_exact_apply, ask)
        self.assertEqual(bits(o), was)

    def test_repeat_does_not_move_twice(self):
        o = curve("Antenna", WAVY)
        ask = self.plan(o, 6)
        X.op_exact_apply(ask)
        was = bits(o)
        r = X.op_exact_apply(ask)
        self.assertEqual((r["already_applied"], r["changed"]), (True, False))
        self.assertEqual(bits(o), was)

    def test_without_memory_of_the_plan(self):
        """After a restart Blender knows no plans; a valid one still applies and a stale one is still refused."""
        o = curve("Antenna", WAVY)
        ask = self.plan(o, 6)
        X._PLANS.clear()
        seen.forget()
        X.op_exact_apply(ask)
        b = curve("Other", WAVY)
        ask = {"id": "b", "target": at(b, 1), "move": MM}
        ask["plan"] = X.op_exact_plan(ask)["plan"]
        X._PLANS.clear()
        seen.forget()
        hand("reverse", b)
        self.no("stale", X.op_exact_apply, ask)


class Removal(Case):
    def cycle(self, path):
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        seen.forget()
        X._PLANS.clear()

    def test_only_the_edit_comes_out_after_hand_work_and_a_reopened_file(self):
        o = curve("Antenna", WAVY, "FREE")
        do(id="tip", target=at(o, 6), move=MM)
        want = [Vector(p) for p in WAVY]
        with tempfile.TemporaryDirectory() as d:
            self.cycle(os.path.join(d, "a.blend"))
            o = bpy.data.objects["Antenna"]
            # The artist renames it, turns it round, moves another point and drags the very same one 2 cm up.
            o.name = "Mast"
            hand("reverse", o)
            s = o.data.splines[0].bezier_points
            s[4].co.y += .07
            want[2].y += .07
            for n in ("co", "handle_left", "handle_right"):
                getattr(s[0], n).z += .02
            want[6].z += .02
            self.cycle(os.path.join(d, "b.blend"))
            o = bpy.data.objects["Mast"]
            r = do(undo="tip")
            self.assertEqual(r["target"], "objects/Mast/data/splines/0/bezier_points/0")
            for a, b in zip(places(o)[::-1], want):
                self.close(a, b, 3e-7)

    def test_handles_after_a_reversal(self):
        o = curve("Antenna", WAVY, "FREE")
        was = bits(o)
        do(id="h", target=at(o, 2) + "/handle_right", move=MM)
        do(id="t", target=at(o, 2), add={"tilt": .3})
        hand("reverse", o)
        do(undo="h")
        do(undo="t")
        hand("reverse", o)
        now = bits(o)
        self.assertEqual(now[:5], was[:5])
        self.close(np.frombuffer(now[6], np.float32), np.frombuffer(was[6], np.float32), 1e-6)

    def test_more_points_added(self):
        o = curve("Antenna", WAVY, "FREE")
        do(id="tip", target=at(o, 6), move=MM)
        hand("subdivide", o)
        do(undo="tip")
        self.close(places(o)[-1], WAVY[6], 3e-7)

    def test_two_points_in_one_place(self):
        """Two cables that end at the same plug: the other one is never touched."""
        o = curve("Loom", WAVY)
        add_spline(o.data, [(4, 1, 1), (3, 1, 0), WAVY[6]])
        bpy.context.view_layer.update()
        do(id="tip", target=at(o, 6), move=MM)
        self.close(places(o, 1)[2], WAVY[6], 1e-6)
        hand("reverse", o)
        do(undo="tip")
        self.close(places(o)[0], WAVY[6], 3e-7)
        self.close(places(o, 1)[0], WAVY[6], 1e-6)

    def test_every_point_reshaped_asks(self):
        o = curve("Antenna", WAVY)
        do(id="tip", target=at(o, 3), move=MM)
        for q in o.data.splines[0].bezier_points:
            q.co = q.co * 1.1 + Vector((.1, .2, .3))
        was = bits(o)
        p = X.op_exact_plan({"undo": "tip"})
        self.assertEqual(p["conflicts"][0]["id"], "where")
        self.assertEqual(bits(o), was)
        do(undo="tip", resolve={"where": at(o, 3)})
        # The hand stretched the edit's millimetre to 1.1; only the millimetre itself is this edit's part.
        self.close(places(o)[3], Vector(WAVY[3]) * 1.1 + Vector((.1001, .2, .3)), 3e-7)

    def test_deleted_object(self):
        o = curve("Antenna", WAVY)
        do(id="tip", target=at(o, 6), move=MM)
        bpy.data.objects.remove(o)
        self.no("deleted", X.op_exact_plan, {"undo": "tip"})
        self.assertIn("problem", X.op_exact_plan({})["edits"][0])

    def test_two_edits_come_out_in_any_order(self):
        for first, second in (("a", "b"), ("b", "a")):
            clean()
            o = curve("Antenna", WAVY)
            was = bits(o)
            do(id="a", target=at(o, 3), move=MM)
            do(id="b", target=at(o, 3), move={"by": [0, 2, 0], "unit": "mm"})
            do(undo=first)
            want = Vector(WAVY[3]) + (Vector((0, .002, 0)) if first == "a" else Vector((.001, 0, 0)))
            self.close(places(o)[3], want, 3e-7)
            do(undo=second)
            self.close(places(o)[3], WAVY[3], 2.4e-7)
            if first == "b":
                self.assertEqual(bits(o), was)

    def test_neighbouring_edits_find_themselves(self):
        o = curve("Antenna", WAVY, "FREE")
        was = bits(o)
        for i in range(7):
            do(id=f"p{i}", target=at(o, i), move={"by": [0, i + 1, 0], "unit": "mm"})
        hand("reverse", o)
        for i in (3, 0, 6, 1, 5, 2, 4):
            do(undo=f"p{i}")
        hand("reverse", o)
        self.close(np.array(places(o)).ravel(), np.array(WAVY).ravel(), 3e-7)

    def test_redo(self):
        o = curve("Antenna", WAVY)
        do(id="tip", target=at(o, 6), move=MM)
        on = bits(o)
        do(undo="tip")
        self.no("already", X.op_exact_plan, {"undo": "tip"})
        do(redo="tip")
        self.assertEqual(bits(o), on)

    def test_the_same_wish_again_after_it_was_taken_out(self):
        o = curve("Antenna", WAVY)
        first = X.op_exact_plan({"id": "tip", "target": at(o, 6), "move": MM})["plan"]
        X.op_exact_apply({"id": "tip", "target": at(o, 6), "move": MM, "plan": first})
        on = bits(o)
        do(undo="tip")
        self.assertTrue(do(id="tip", target=at(o, 6), move=MM)["changed"])
        self.assertEqual(bits(o), on)
        self.assertTrue(X.op_exact_apply({"id": "tip", "target": at(o, 6), "move": MM, "plan": first})["already_applied"])

    def test_a_variant_replaces(self):
        o = curve("Antenna", WAVY)
        was = bits(o)
        do(id="tip", target=at(o, 6), move=MM)
        do(id="tip", move={"by": [3, 0, 0], "unit": "mm"})
        self.close(places(o)[6], Vector(WAVY[6]) + Vector((.003, 0, 0)), 3e-7)
        self.assertEqual(len(X.op_exact_plan({})["edits"]), 1)
        do(undo="tip")
        self.assertEqual(bits(o), was)

    def test_a_setting_changed_by_hand_stays(self):
        o = curve("Antenna", WAVY)
        do(id="r", target=at(o, 1), set={"radius": 3})
        o.data.splines[0].bezier_points[1].radius = 4
        r = do(undo="r")
        self.assertEqual(o.data.splines[0].bezier_points[1].radius, 4)
        self.assertTrue(any("stays" in n for n in r["notes"]))


class Rebuilt(Case):
    """What artists do to a whole shape between an edit and taking it out."""

    def edit(self, o, *steps):
        bpy.ops.object.select_all(action="DESELECT")
        o.select_set(True)
        bpy.context.view_layer.objects.active = o
        bpy.ops.object.mode_set(mode="EDIT")
        for s in steps:
            s()
        bpy.ops.object.mode_set(mode="OBJECT")

    def test_a_closed_curve(self):
        o = curve("Loop", WAVY, "AUTO", cyclic=True)
        was = bits(o)
        do(id="a", target=at(o, 0), move=MM)
        do(undo="a")
        self.assertEqual(bits(o), was)
        do(id="b", target=at(o, 0), move=MM)
        hand("reverse", o)
        self.assertEqual(do(undo="b")["target"][-1], str([i for i, p in enumerate(places(o)) if (Vector(p) - Vector(WAVY[0])).length < 1e-6][0]))
        self.close(np.array(sorted(places(o))).ravel(), np.array(sorted(WAVY)).ravel(), 3e-7)

    def test_a_curve_opened_up(self):
        o = curve("Loop", WAVY, "FREE", cyclic=True)
        do(id="a", target=at(o, 6), move=MM)
        o.data.splines[0].use_cyclic_u = False
        do(undo="a")
        self.close(places(o)[6], WAVY[6], 3e-7)

    def test_joined_with_another(self):
        o, b = curve("Cable", WAVY, "FREE"), curve("Other", [(9, 9, 9), (8, 9, 9), (7, 7, 9)])
        do(id="a", target=at(o, 6), move=MM)
        bpy.ops.object.select_all(action="DESELECT")
        o.select_set(True), b.select_set(True)
        bpy.context.view_layer.objects.active = o
        bpy.ops.object.join()
        do(undo="a")
        found = [k for k in range(len(o.data.splines)) if len(places(o, k)) == 7][0]
        self.close(places(o, found)[6], WAVY[6], 3e-7)

    def test_split_off_into_another_object(self):
        """The point is in a new object now. That is said, and nothing is written."""
        o = curve("Cable", WAVY, "FREE")
        add_spline(o.data, [(9, 9, 9), (8, 9, 9), (7, 7, 9)])
        do(id="a", target=at(o, 6), move=MM)

        def pick():
            for s in o.data.splines:
                for p in s.bezier_points:
                    p.select_control_point = p.select_left_handle = p.select_right_handle = len(s.bezier_points) == 7
        self.edit(o, pick, bpy.ops.curve.separate)
        was = {q.name: bits(q) for q in bpy.data.objects}
        self.assertEqual(len(was), 2)
        self.no("not on Cable any more", X.op_exact_plan, {"undo": "a"})
        self.assertEqual({q.name: bits(q) for q in bpy.data.objects}, was)

    def test_a_mesh_sorted_and_cut(self):
        bpy.ops.mesh.primitive_grid_add(x_subdivisions=9, y_subdivisions=7)
        o = bpy.context.object
        for v in o.data.vertices:
            v.co.z = math.sin(v.co.x * 3) * .2 + v.co.y * .1
        want = {tuple(v.co) for v in o.data.vertices}
        do(id="a", target=f"objects/{o.name}/data/vertices/31", move={"by": [0, 0, 1], "unit": "mm"})
        self.edit(o, lambda: bpy.ops.mesh.select_all(action="SELECT"), lambda: bpy.ops.mesh.sort_elements(type="RANDOMIZE", elements={"VERT"}, seed=5))
        r = do(undo="a")
        self.assertNotEqual(r["target"].split("/")[-1], "31")
        far = max(min((Vector(a) - v.co).length for a in want) for v in o.data.vertices)
        self.assertLess(far, 3e-7)

    def test_one_of_two_identical_loops_is_not_guessed(self):
        o = curve("Twice", WAVY)
        add_spline(o.data, WAVY)
        bpy.context.view_layer.update()
        do(id="a", target=at(o, 6), move=MM)
        do(undo="a")
        X.op_exact_mark({"name": "end", "target": at(o, 6)})
        hand("reverse", o)
        was = bits(o)
        self.no("could be", X.op_exact_plan, {"id": "b", "target": "mark:end", "move": MM})
        self.assertEqual(bits(o), was)


class Shared(Case):
    def pair(self):
        a = curve("A", WAVY)
        b = bpy.data.objects.new("B", a.data)
        bpy.context.scene.collection.objects.link(b)
        bpy.context.view_layer.update()
        return a, b

    def test_asks_and_gives_its_own(self):
        a, b = self.pair()
        ask = {"id": "x", "target": at(a, 2), "move": MM}
        p = X.op_exact_plan(ask)
        self.assertEqual(p["conflicts"][0]["id"], "shared")
        shapes, was = len(bpy.data.curves), bits(b)
        p = X.op_exact_plan({**ask, "resolve": {"shared": "own"}})
        self.assertEqual((len(bpy.data.curves), a.data), (shapes, b.data))
        do(**ask, resolve={"shared": "own"})
        self.assertNotEqual(a.data, b.data)
        self.assertEqual(bits(b), was)
        do(undo="x")
        self.assertEqual(a.data, b.data)
        self.assertEqual(bits(a), was)
        self.assertEqual(len(bpy.data.curves), shapes)

    def test_the_reply_to_an_undo_says_whose_shape_it_is(self):
        for kind in ("AUTO", "FREE"):
            for reshaped in (False, True):
                for again in (False, True):
                    with self.subTest(kind=kind, reshaped=reshaped, again=again):
                        clean()
                        o, b = curve("One", WAVY, kind), curve("Two", WAVY)
                        b.data = o.data
                        do(id="a", target=at(o, 3), move=MM, resolve={"shared": "own", "handle": "free"} if kind == "AUTO" else {"shared": "own"})
                        self.assertNotEqual(o.data, b.data)
                        if reshaped:
                            o.data.splines[0].bezier_points[0].co.z += 1
                        if again:
                            with tempfile.TemporaryDirectory() as d:
                                bpy.ops.wm.save_as_mainfile(filepath=os.path.join(d, "a.blend"))
                                bpy.ops.wm.open_mainfile(filepath=os.path.join(d, "a.blend"))
                            o, b = bpy.data.objects["One"], bpy.data.objects["Two"]
                        r = do(undo="a")
                        self.assertEqual(o.data != b.data, reshaped)
                        self.assertIn("keeps its own copy" if reshaped else "shares its shape with Two again", " ".join(r["notes"]))

    def test_all(self):
        a, b = self.pair()
        do(id="x", target=at(a, 2), move=MM, resolve={"shared": "all"})
        self.assertEqual(a.data, b.data)
        self.close(places(b)[2], Vector(WAVY[2]) + Vector((.001, 0, 0)), 3e-7)


class Refusals(Case):
    def test_keys_and_drivers(self):
        o = curve("Cable", WAVY)
        o.keyframe_insert("location", frame=1)
        self.no("keys", X.op_exact_plan, {"id": "o", "target": "objects/Cable", "move": MM})
        o.data.splines[0].bezier_points[2].keyframe_insert("co", frame=1)
        self.no("keys", X.op_exact_plan, {"id": "o", "target": at(o, 2), "move": MM})
        do(id="o", target=at(o, 3), move=MM)

    def test_shape_keys_and_edit_mode(self):
        o = curve("Cable", WAVY)
        bpy.context.view_layer.objects.active = o
        bpy.ops.object.mode_set(mode="EDIT")
        self.no("Edit mode", X.op_exact_plan, {"id": "o", "target": at(o, 2), "move": MM})
        bpy.ops.object.mode_set(mode="OBJECT")
        o.shape_key_add(name="Basis")
        self.no("shape keys", X.op_exact_plan, {"id": "o", "target": at(o, 2), "move": MM})

    def test_linked(self):
        o = curve("Cable", WAVY)
        with tempfile.TemporaryDirectory() as d:
            bpy.data.libraries.write(os.path.join(d, "lib.blend"), {o})
            clean()
            with bpy.data.libraries.load(os.path.join(d, "lib.blend"), link=True) as (_a, b):
                b.objects = ["Cable"]
            bpy.context.scene.collection.objects.link(b.objects[0])
            bpy.context.view_layer.update()
            self.no("linked", X.op_exact_plan, {"id": "o", "target": "objects/Cable/data/splines/0/bezier_points/2", "move": MM})

    def test_locks(self):
        o = curve("Cable", WAVY)
        o.lock_location[0] = True
        self.no("lock", X.op_exact_plan, {"id": "o", "target": "objects/Cable", "move": MM})
        self.assertEqual(o.location.x, 0)

    def test_keep(self):
        o = curve("Cable", WAVY)
        far, near = T.box("Far", (1, 1, 1), (9, 0, 0)), T.box("Rider", (.1, .1, .1), (0, 0, 0))
        near.parent, near.parent_type, near.parent_vertices = o, "OBJECT", (0, 0, 0)
        c = near.constraints.new("FOLLOW_PATH")
        c.target, c.use_fixed_location, c.offset_factor = o, True, .5
        o.data.use_path = True
        bpy.context.view_layer.update()
        ask = {"id": "o", "target": at(o, 3), "move": MM}
        p = X.op_exact_plan(ask)
        self.assertIn("Rider", p["also"].get("other_objects", []))
        p = X.op_exact_plan({**ask, "keep": ["Far", "Rider"]})
        self.assertEqual([c["id"] for c in p["conflicts"]], ["keep:Rider"])
        do(**ask, keep=["Far"])

    def test_unknown_words(self):
        o = curve("Cable", WAVY)
        self.no("unknown", X.op_exact_plan, {"id": "o", "target": at(o, 3), "move": MM, "by": 1})
        self.no("not asked", X.op_exact_plan, {"id": "o", "target": at(o, 3), "move": MM, "resolve": {"nonsense": "x"}})


class Bent(Case):
    """What modifiers do to a point between where it is stored and where it is seen."""

    def arm(self, turn=.9):
        bpy.ops.mesh.primitive_grid_add(x_subdivisions=9, y_subdivisions=5, size=2)
        o = bpy.context.object
        o.name = "Sleeve"
        o.location, o.rotation_euler, o.scale = (4, 1, 2), (.2, .1, .5), (1.2, 1.2, 1.2)
        ad = bpy.data.armatures.new("Rig")
        rig = bpy.data.objects.new("Rig", ad)
        bpy.context.scene.collection.objects.link(rig)
        rig.matrix_world = o.matrix_basis
        bpy.context.view_layer.objects.active = rig
        bpy.ops.object.mode_set(mode="EDIT")
        for n, x in (("low", -1), ("high", 0)):
            b = ad.edit_bones.new(n)
            b.head, b.tail = (x, 0, 0), (x + 1, 0, 0)
        ad.edit_bones["high"].parent = ad.edit_bones["low"]
        bpy.ops.object.mode_set(mode="OBJECT")
        low, high = o.vertex_groups.new(name="low"), o.vertex_groups.new(name="high")
        for v in o.data.vertices:
            w = min(1, max(0, v.co.x + .5))
            low.add([v.index], 1 - w, "REPLACE"), high.add([v.index], w, "REPLACE")
        o.modifiers.new("Rig", "ARMATURE").object = rig
        rig.pose.bones["high"].rotation_mode = "XYZ"
        rig.pose.bones["high"].rotation_euler = (.2, turn, .4)
        bpy.context.view_layer.update()
        return o

    def seen_at(self, o, i):
        ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
        return np.array(ev.matrix_world @ ev.data.vertices[i].co)

    def test_a_posed_body_moves_where_it_is_seen(self):
        for space, way in (("world", (0, 0, 1)), ("object", (1, 0, 0))):
            clean()
            o = self.arm()
            for i in (44, 24):  # turned by one bone, and shared by two
                was, others = self.seen_at(o, i), [self.seen_at(o, k) for k in (0, 10, 43)]
                want = np.array(way, float) if space == "world" else np.array(o.matrix_world.to_3x3().normalized() @ Vector(way))
                r = do(id=f"a{i}{space}", target=f"objects/Sleeve/data/vertices/{i}", move={"by": list(way), "unit": "mm", "space": space})
                self.close(self.seen_at(o, i) - was, want / 1000, 2e-6)
                self.assertEqual([tuple(self.seen_at(o, k)) for k in (0, 10, 43)], [tuple(q) for q in others])
                self.assertIn("Rig", " ".join(r["notes"]))
                bits_ = bits(o)
                do(undo=f"a{i}{space}")
                self.assertNotEqual(bits(o), bits_)
                self.close(self.seen_at(o, i), was, 1e-6)

    def test_a_posed_point_is_found_where_it_is_seen(self):
        o = self.arm()
        want = self.seen_at(o, 44)
        r = X.op_exact_find({"object": "Sleeve", "near": want.tolist(), "within_mm": 5})
        self.assertEqual([p["target"] for p in r["points"]], ["objects/Sleeve/data/vertices/44"])
        o.modifiers.new("Smooth", "SUBSURF")
        r = X.op_exact_find({"object": "Sleeve", "near": want.tolist(), "within_mm": 5})
        self.assertEqual([p["target"] for p in r["points"]], ["objects/Sleeve/data/vertices/44"])
        do(id="a", target="objects/Sleeve/data/vertices/44", move={"to": (want + [0, 0, .01]).tolist(), "unit": "m"})
        o.modifiers.remove(o.modifiers["Smooth"])
        bpy.context.view_layer.update()
        self.close(self.seen_at(o, 44), want + [0, 0, .01], 2e-6)

    def test_own_units_stay_in_the_stored_shape(self):
        o = self.arm()
        co = o.data.vertices[44].co.copy()
        do(id="a", target="objects/Sleeve/data/vertices/44", move={"by": [1, 0, 0], "unit": "mm", "own_units": True})
        self.close(o.data.vertices[44].co - co, (.001, 0, 0), 1e-7)

    def test_a_modifier_that_makes_other_points_is_no_reason_to_guess(self):
        o = T.box("Box", (1, 1, 1), (0, 0, 0))
        o.modifiers.new("Smooth", "SUBSURF").levels = 2
        co = o.data.vertices[0].co.copy()
        do(id="a", target="objects/Box/data/vertices/0", move=MM)
        self.close(o.data.vertices[0].co - co, (.001, 0, 0), 1e-7)

    def test_a_tube_that_rolls_far_more_than_the_move_asks(self):
        o = curve("Loop", [(0, 0, 0), (0, 0, 1), (0, 0, 1), (0, 0, 2)], "AUTO")
        o.data.bevel_depth = .2
        ask = {"id": "a", "target": at(o, 1), "move": {"by": [1, 0, 0], "unit": "mm"}, "handles": "follow"}
        p = X.op_exact_plan(ask)
        far = p["also"]["surface"]["most_mm"]
        self.assertGreater(far, 5)
        self.assertEqual([c["id"] for c in p["conflicts"]], ["surface"])
        was = bits(o)
        self.no("surface", X.op_exact_apply, {**ask, "plan": p["plan"]})
        self.assertEqual(bits(o), was)
        r = do(**ask, resolve={"surface": "allow"})
        self.assertTrue(r["changed"])
        do(undo="a")
        self.assertEqual(bits(o), was)


class Marks(Case):
    def test_a_mark_follows_its_point(self):
        o = curve("Cable", WAVY)
        X.op_exact_mark({"name": "plug", "target": at(o, 6)})
        do(id="near", target=at(o, 5), move={"by": [40, 0, 0], "unit": "mm"})
        hand("reverse", o)
        o.name = "Loom"
        do(id="tip", target="mark:plug", move=MM)
        self.close(places(o)[0], Vector(WAVY[6]) + Vector((.001, 0, 0)), 3e-7)
        self.assertEqual(X.op_exact_plan({})["marks"], [{"mark": "plug", "target": "objects/Loom/data/splines/0/bezier_points/0"}])
        X.op_exact_mark({"name": "plug", "remove": True})
        self.no("no mark", X.op_exact_plan, {"id": "z", "target": "mark:plug", "move": MM})

    def test_the_file_is_clean_when_everything_is_forgotten(self):
        o = curve("Cable", WAVY)
        do(id="tip", target=at(o, 6), move=MM)
        X.op_exact_mark({"name": "tip", "remove": True})
        self.assertNotIn("bgmcp_exact", bpy.context.scene)


class Finding(Case):
    def setUp(self):
        clean()
        sc = bpy.context.scene
        cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
        sc.collection.objects.link(cam)
        sc.camera, cam.location, cam.rotation_euler = cam, (1, -6, .2), (math.pi / 2, 0, 0)
        sc.render.resolution_x, sc.render.resolution_y = 800, 600
        self.o = curve("Cable", WAVY)

    def test_ends_and_places(self):
        r = X.op_exact_find({"object": "Cable", "which": "ends"})
        self.assertEqual(sorted(p["target"][-1] for p in r["points"]), ["0", "6"])
        self.assertFalse(r["sure"])
        r = X.op_exact_find({"object": "Cable", "which": "last"})
        self.assertTrue(r["sure"])
        r = X.op_exact_find({"near": [1.29, .02, .27], "within_mm": 50})
        self.assertEqual((r["points"][0]["target"], r["sure"]), (at(self.o, 3), True))

    def test_pixel(self):
        from bpy_extras.object_utils import world_to_camera_view
        for i in range(7):
            v = world_to_camera_view(bpy.context.scene, bpy.context.scene.camera, Vector(WAVY[i]))
            r = X.op_exact_find({"pixel": [v.x * 800, (1 - v.y) * 600]})
            self.assertEqual((r["points"][0]["target"], r["sure"]), (at(self.o, i), True))
            self.assertLess(r["points"][0]["pixels_away"], .1)

    def test_something_in_front(self):
        T.box("Wall", (9, .1, 9), (0, -2, 0))
        bpy.context.view_layer.update()
        r = X.op_exact_find({"object": "Cable", "which": "last", "camera": "Cam"})
        self.assertEqual(r["points"][0]["hidden_by"], "Wall")
        self.assertFalse(r["sure"])

    def test_selected(self):
        self.o.data.splines[0].bezier_points[4].select_control_point = True
        for i, p in enumerate(self.o.data.splines[0].bezier_points):
            p.select_control_point = i == 4
        r = X.op_exact_find({"which": "selected"})
        self.assertEqual([p["target"] for p in r["points"]], [at(self.o, 4)])

    def test_screen_size_of_a_move(self):
        r = X.op_exact_plan({"id": "a", "target": at(self.o, 3), "move": {"by": [100, 0, 0], "unit": "mm"}})
        from bpy_extras.object_utils import world_to_camera_view as see
        a, b = (see(bpy.context.scene, bpy.context.scene.camera, Vector(WAVY[3]) + Vector((d, 0, 0))) for d in (0, .1))
        self.assertAlmostEqual(r["screen"]["moves_pixels"], (b - a).x * 800, 1)


class Pictures(Case):
    def scene(self):
        o = curve("Antenna", WAVY)
        cam = bpy.data.cameras.new("Camera")
        c = bpy.data.objects.new("Camera", cam)
        bpy.context.scene.collection.objects.link(c)
        c.location, c.rotation_euler = (1, -9, 0), (math.pi / 2, 0, 0)
        bpy.context.scene.camera = c
        cam.dof.use_dof = True
        for f, lens, shift, focus in ((1, 24, .1, 3), (148, 35, .3, 9), (200, 50, -.2, 12)):
            cam.lens, cam.shift_x, cam.dof.focus_distance = lens, shift, focus
            for where, k in ((cam, "lens"), (cam, "shift_x"), (cam.dof, "focus_distance")):
                where.keyframe_insert(k, frame=f)
        bpy.context.scene.frame_set(148)
        return o, c

    def test_a_close_up_through_a_lens_with_keys(self):
        """The keys of the artist's camera must not take over the closer one when Blender renders."""
        o, c = self.scene()
        at_ = o.matrix_world @ Vector(WAVY[6])
        near = X._close_up(c, at_, 0.04)
        bpy.context.scene.frame_set(148)  # what a render does first
        lens = c.data.lens
        self.assertAlmostEqual(lens, 35, 4)
        self.assertEqual((near.data.shift_x, near.data.shift_y), (0, 0))
        self.assertGreater(near.data.lens, 1000)
        self.assertAlmostEqual(near.data.dof.focus_distance, c.data.dof.focus_distance, 4)
        acts = len(bpy.data.actions)
        X._throw(near)
        self.assertEqual(len(bpy.data.actions), acts)
        self.assertIsNotNone(c.data.animation_data.action)

    def test_a_bad_name_says_what_is_wrong(self):
        o, _c = self.scene()
        self.no(["name", "one mm"], X.op_exact_options, {"id": "tip", "target": at(o, 6), "options": [{"name": "one mm", "move": MM}]})


class Crowds(Case):
    def test_only_the_named_ship_changes(self):
        """Many ships share a hull; one antenna is its own, and nothing else moves by a bit."""
        hull = T.box("Hull", (4, 2, 1), (0, 0, 0))
        ships = []
        for n in range(200):
            q = bpy.data.objects.new(f"Ship {n}", hull.data)
            q.location = (n * 7, (n * 37) % 11, 0)
            bpy.context.scene.collection.objects.link(q)
            ships.append(q)
        o = curve("Antenna", WAVY)
        o.parent = ships[148]
        bpy.context.view_layer.update()
        was = {q.name: tuple(map(tuple, q.matrix_world)) for q in ships}
        r = do(id="tip", target=at(o, 6), move={**MM, "axes_of": "Ship 148"})
        self.assertEqual(was, {q.name: tuple(map(tuple, q.matrix_world)) for q in ships})
        self.assertNotIn("other_objects", r.get("also", {}))


    def test_copies_that_move_are_counted(self):
        m = bpy.data.meshes.new("Belt")
        m.from_pydata([(i, 0, 0) for i in range(300)], [], [])
        belt = bpy.data.objects.new("Belt", m)
        bpy.context.scene.collection.objects.link(belt)
        rock = T.box("Rock", (.1, .1, .1), (0, 0, -9))
        t = bpy.data.node_groups.new("Belt", "GeometryNodeTree")
        for way in ("INPUT", "OUTPUT"):
            t.interface.new_socket("Geometry", in_out=way, socket_type="NodeSocketGeometry")
        a, z, on, of = (t.nodes.new(k) for k in ("NodeGroupInput", "NodeGroupOutput", "GeometryNodeInstanceOnPoints", "GeometryNodeObjectInfo"))
        of.inputs["Object"].default_value = rock
        for x, y in ((a.outputs[0], on.inputs["Points"]), (of.outputs["Geometry"], on.inputs["Instance"]), (on.outputs[0], z.inputs[0])):
            t.links.new(x, y)
        belt.modifiers.new("Belt", "NODES").node_group = t
        bpy.context.view_layer.update()
        r = do(id="one", target="objects/Belt/data/vertices/148", move=MM)
        self.assertEqual(r["also"]["copies"], {"changed": 1, "of": 300})


def scattered(name="Belt", n=300, scale=(1, 1, 1), at=(0, 0, 0), shift=0.0):
    """n rocks on the points of a mesh, each turned its own way."""
    m = bpy.data.meshes.new(name)
    m.from_pydata([(i * .5 + shift, math.sin(i), .1 * (i % 7)) for i in range(n)], [], [])
    o = bpy.data.objects.new(name, m)
    o.scale, o.location, o.rotation_euler = scale, at, (.2, .5, 1.1)
    bpy.context.scene.collection.objects.link(o)
    rock = T.box("Rock", (.1, .1, .1), (0, 0, -90))
    t = bpy.data.node_groups.new(name, "GeometryNodeTree")
    for way in ("INPUT", "OUTPUT"):
        t.interface.new_socket("Geometry", in_out=way, socket_type="NodeSocketGeometry")
    a, z, on, of, any_ = (t.nodes.new(k) for k in ("NodeGroupInput", "NodeGroupOutput", "GeometryNodeInstanceOnPoints", "GeometryNodeObjectInfo", "FunctionNodeRandomValue"))
    any_.data_type = "FLOAT_VECTOR"
    of.inputs["Object"].default_value = rock
    for x, y in ((a.outputs[0], on.inputs["Points"]), (of.outputs["Geometry"], on.inputs["Instance"]), ([q for q in any_.outputs if q.enabled][0], on.inputs["Rotation"]), (on.outputs[0], z.inputs[0])):
        t.links.new(x, y)
    o.modifiers.new(name, "NODES").node_group = t
    bpy.context.view_layer.update()
    return o


def stood(o):
    """Where every copy is in the world, by another reader than the tool's own: what Blender hands to a render."""
    dg = bpy.context.evaluated_depsgraph_get()
    return [tuple(v for r in i.matrix_world for v in r) for i in dg.object_instances if i.is_instance and i.parent and i.parent.original == o]


class OneCopy(Case):
    def find(self, o, i):
        r = X.op_exact_find({"object": o.name, "copies": True, "near": [stood(o)[i][k] for k in (3, 7, 11)], "within_mm": 1})
        self.assertTrue(r["sure"], r)
        return r["target"]

    def only(self, was, now, i):
        self.assertEqual(len(was), len(now))
        self.assertEqual([k for k in range(len(was)) if was[k] != now[k]], [i])

    def test_one_rock_moves_a_millimetre_and_no_other_changes(self):
        o = scattered(scale=(2, .5, 3), at=(4, 5, 6))
        was = stood(o)
        r = do(id="rock", target=self.find(o, 148), move={"by": [1, 0, 0], "unit": "mm", "space": "world"})
        now = stood(o)
        self.only(was, now, 148)
        self.assertEqual(r["also"]["copies"], {"changed": 1, "of": 300})
        step = np.array(now[148]).reshape(4, 4)[:3, 3] - np.array(was[148]).reshape(4, 4)[:3, 3]
        self.close(step, (.001, 0, 0), 1.6e-5)  # one step of Blender's numbers, 150 m from the origin
        self.assertLess(r["stored"]["off_by_mm"], .01)

    def test_a_plan_leaves_nothing_behind(self):
        o = scattered()
        was, mods = stood(o), len(o.modifiers)
        X.op_exact_plan(dict(id="rock", target=self.find(o, 7), set={"size": 3}))
        self.assertEqual((stood(o), len(o.modifiers), len(bpy.data.node_groups)), (was, mods, 1))

    def test_turn_size_and_hide(self):
        o = scattered()
        was = stood(o)
        a = self.find(o, 20)
        do(id="rock", target=a, set={"turn": [0, 0, 90], "size": 2})
        m, w = Matrix(np.array(stood(o)[20]).reshape(4, 4)), Matrix(np.array(was[20]).reshape(4, 4))
        self.close([v for r in m for v in r], [v for r in w @ Matrix.Rotation(math.pi / 2, 4, "Z") @ Matrix.Scale(2, 4) for v in r], 2e-6)
        do(id="gone", target=self.find(o, 21), set={"hide": True})
        self.assertEqual(len(stood(o)), 299)
        self.assertEqual([q for k, q in enumerate(stood(o)) if k != 20], [q for k, q in enumerate(was) if k not in (20, 21)])
        do(undo="gone")
        do(undo="rock")
        self.assertEqual(stood(o), was)
        self.assertEqual(len(o.modifiers), 1)

    def test_another_version_counts_from_the_start(self):
        o = scattered()
        was = stood(o)
        a = self.find(o, 9)
        do(id="rock", target=a, move={"by": [1, 0, 0], "unit": "cm", "space": "world"})
        do(id="rock", move={"by": [0, 0, 3], "unit": "cm", "space": "world"})
        got = np.array(stood(o)[9]) - np.array(was[9])
        self.close((got[3], got[7], got[11]), (0, 0, .03), 2e-6)
        self.no("already", X.op_exact_plan, dict(id="other", target=self.find(o, 9), set={"size": 2}))
        self.no("something else", X.op_exact_plan, dict(id="rock", target=self.find(o, 10), set={"size": 2}))
        do(undo="rock")
        self.assertEqual(stood(o), was)
        do(redo="rock")
        self.close(np.array(stood(o)[9]) - np.array(was[9]), got, 1e-9)

    def test_a_changed_scatter_is_never_hit_in_the_wrong_place(self):
        o = scattered()
        a = self.find(o, 148)
        ask = {"id": "rock", "target": a, "set": {"size": 4}}
        p = X.op_exact_plan(ask)
        o.data.vertices[148].co.x += .3
        o.data.update()
        self.no("no copy of Belt stands at that place", X.op_exact_apply, {**ask, "plan": p["plan"]})
        self.no("nearest one now is", X.op_exact_plan, ask)
        do(id="rock", target=self.find(o, 148), set={"size": 4})
        o.data.vertices[148].co.x += .3
        o.data.update()
        bpy.context.view_layer.update()
        self.assertLess(max(math.sqrt(q[0] ** 2 + q[4] ** 2 + q[8] ** 2) for q in stood(o)), 1.001)
        self.assertIn("no copy", X.op_exact_plan({})["edits"][0]["problem"])
        do(undo="rock")
        self.assertEqual(len(o.modifiers), 1)

    def test_fewer_points_with_numbers_of_their_own_keep_the_edit(self):
        o = scattered()
        own = o.data.attributes.new("id", "INT", "POINT")
        own.data.foreach_set("value", [7000 + 3 * i for i in range(300)])
        bpy.context.view_layer.update()
        do(id="rock", target=self.find(o, 148), set={"size": 4})
        there = [stood(o)[148][k] for k in (3, 7, 11)]
        drop = bmesh.new()
        drop.from_mesh(o.data)
        drop.verts.ensure_lookup_table()
        bmesh.ops.delete(drop, geom=drop.verts[:100], context="VERTS")
        drop.to_mesh(o.data)
        drop.free()
        bpy.context.view_layer.update()
        self.assertEqual(len(stood(o)), 200)
        big = self.big(o)
        self.assertEqual(len(big), 1)
        self.close(big[0], there, 1e-9)
        self.assertNotIn("problem", X.op_exact_plan({})["edits"][0])

    def big(self, o):
        return [[q[k] for k in (3, 7, 11)] for q in stood(o) if math.sqrt(q[0] ** 2 + q[4] ** 2 + q[8] ** 2) > 1.5]

    def test_a_grid_pushed_along_or_mirrored_never_hands_an_edit_to_a_neighbour(self):
        for how in ("pushed", "mirrored", "row"):
            T.fresh() if hasattr(T, "fresh") else bpy.ops.wm.read_factory_settings(use_empty=True)
            o = scattered(n=100)
            o.data.vertices.foreach_set("co", [v for i in range(100) for v in (.5 * (i % 10), .5 * (i // 10), 0)])
            o.data.update()
            bpy.context.view_layer.update()
            old = self.find(o, 44)
            for i in (22, 44, 45, 57):
                do(id=f"e{i}", target=self.find(o, i), set={"size": 2})
            do(id="gone", target=self.find(o, 63), set={"hide": True})
            self.assertEqual((len(self.big(o)), len(stood(o))), (4, 99))
            if how == "row":
                drop = bmesh.new()
                drop.from_mesh(o.data)
                drop.verts.ensure_lookup_table()
                bmesh.ops.delete(drop, geom=drop.verts[:10], context="VERTS")
                drop.to_mesh(o.data)
                drop.free()
            else:
                for v in o.data.vertices:
                    v.co.x = v.co.x + .5 if how == "pushed" else 4.5 - v.co.x
                o.data.update()
            bpy.context.view_layer.update()
            self.assertEqual((self.big(o), len(stood(o))), ([], 90 if how == "row" else 100), how)
            said = X.op_exact_plan({})["edits"]
            self.assertTrue(all("problem" in e for e in said), (how, said))
            self.assertIn("another number now", said[1]["problem"])
            self.no("another number now", X.op_exact_plan, dict(id="new", target=old, set={"size": 2}))
            # Told which one it is, the edit works there again.
            do(id="e44", target=self.find(o, 34 if how == "row" else 44), set={"size": 2})
            self.assertEqual(len(self.big(o)), 1)
            for e in said:
                do(undo=e["id"])
            self.assertEqual((len(o.modifiers), self.big(o)), (1, []))

    def test_two_copies_at_one_place_are_told_apart_by_their_number(self):
        o = scattered()
        o.data.vertices[6].co = o.data.vertices[5].co
        o.data.update()
        bpy.context.view_layer.update()
        was = stood(o)
        a = X.op_exact_find({"object": "Belt", "copies": True, "near": [was[6][k] for k in (3, 7, 11)], "within_mm": 1})
        self.assertFalse(a["sure"])
        do(id="x", target=next(c["target"] for c in a["copies"] if "/6/at:" in c["target"]), set={"size": 2})
        self.only(was, stood(o), 6)
        do(undo="x")
        self.assertEqual(stood(o), was)

    def test_after_a_rename_a_save_and_hand_work_only_the_edit_goes(self):
        o = scattered()
        was = stood(o)
        do(id="rock", target=self.find(o, 30), move={"by": [5, 0, 0], "unit": "cm", "space": "world"})
        o.name, o.modifiers[1].name = "Ring", "Mine now"
        o.location.z += 1
        with tempfile.TemporaryDirectory() as d:
            bpy.ops.wm.save_as_mainfile(filepath=os.path.join(d, "a.blend"))
            bpy.ops.wm.open_mainfile(filepath=os.path.join(d, "a.blend"))
        o = bpy.data.objects["Ring"]
        self.assertEqual(X.op_exact_plan({})["edits"][0]["state"], "in the scene")
        do(undo="rock")
        want = [(*q[:11], q[11] + 1, *q[12:]) for q in was]
        self.close([v for q in stood(o) for v in q], [v for q in want for v in q], 1e-5)
        self.assertEqual(len(o.modifiers), 1)

    def test_sliders_moved_by_hand_stay(self):
        o = scattered()
        was = stood(o)
        do(id="rock", target=self.find(o, 30), move={"by": [5, 0, 0], "unit": "cm", "space": "world"}, set={"size": 2})
        X.one_copy.give(o.modifiers[1], Turn=[0, 0, 1.0])
        self.assertEqual(X.op_exact_plan(dict(id="rock", set={"size": 3}))["conflicts"][0]["id"], "by_hand")
        do(undo="rock")
        self.only(was, stood(o), 30)
        self.close(X.one_copy.held(o.modifiers[1])["Turn"], (0, 0, 1), 1e-7)
        self.close([stood(o)[30][k] for k in (3, 7, 11)], [was[30][k] for k in (3, 7, 11)], 1e-7)
        o.modifiers.remove(o.modifiers[1])
        bpy.context.view_layer.update()
        self.assertEqual(stood(o), was)

    def test_a_modifier_deleted_by_hand_is_said(self):
        o = scattered()
        do(id="rock", target=self.find(o, 30), set={"size": 2})
        o.modifiers.remove(o.modifiers[1])
        self.assertIn("deleted by hand", " ".join(do(undo="rock")["notes"]))

    def test_what_can_not_be_done_is_refused(self):
        o = scattered()
        a = self.find(o, 5)
        self.no("handles", X.op_exact_plan, dict(id="x", target=a, move=MM, handles="stay"))
        self.no("no settings of its own", X.op_exact_plan, dict(id="x", target=a, set={"radius": 2}))
        self.no("say what to change", X.op_exact_plan, dict(id="x", target=a))
        self.no("not the address of a copy", X.op_exact_plan, dict(id="x", target="objects/Belt/copies/at:1,2", set={"size": 2}))
        twin = o.data.vertices[6]
        twin.co = o.data.vertices[5].co
        o.data.update()
        bpy.context.view_layer.update()
        self.no("2 copies", X.op_exact_plan, dict(id="x", target=a.replace("/5/at:", "/at:"), set={"size": 2}))
        box = T.box("Plain", (1, 1, 1), (0, 0, 0))
        self.no("no copies", X.op_exact_find, {"object": box.name, "copies": True, "near": [0, 0, 0]})

    def test_a_scatter_that_flows_is_refused_and_one_that_stands_is_not(self):
        o = scattered()
        a = self.find(o, 5)
        t = o.modifiers[0].node_group
        now, move = t.nodes.new("GeometryNodeInputSceneTime"), t.nodes.new("GeometryNodeTranslateInstances")
        on = next(n for n in t.nodes if n.bl_idname == "GeometryNodeInstanceOnPoints")
        out = next(n for n in t.nodes if n.bl_idname == "NodeGroupOutput")
        t.links.new(on.outputs[0], move.inputs[0])
        t.links.new(move.outputs[0], out.inputs[0])
        bpy.context.view_layer.update()
        X.op_exact_plan(dict(id="x", target=a, set={"size": 2}))
        t.links.new(now.outputs["Seconds"], move.inputs["Translation"])
        bpy.context.view_layer.update()
        self.no("moves during the shot", X.op_exact_plan, dict(id="x", target=self.find(o, 5), set={"size": 2}))

    def test_a_mark_goes_along(self):
        o = scattered()
        X.op_exact_mark({"name": "mine", "target": self.find(o, 60)})
        was = stood(o)
        do(id="rock", target="mark:mine", move={"by": [5, 0, 0], "unit": "cm", "space": "world"})
        self.only(was, stood(o), 60)
        do(id="rock", target="mark:mine", move={"by": [7, 0, 0], "unit": "cm", "space": "world"})
        self.assertEqual(X.op_exact_plan({})["marks"][0]["target"], X.op_exact_plan({})["edits"][0]["target"])
        do(undo="rock")
        self.assertEqual(X.op_exact_plan({})["marks"][0]["target"], self.find(o, 60))
        self.assertEqual(stood(o), was)

    def test_the_rock_under_a_pixel(self):
        o = scattered(n=12)
        cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
        bpy.context.scene.collection.objects.link(cam)
        bpy.context.scene.camera = cam
        at = Vector([stood(o)[4][k] for k in (3, 7, 11)])
        cam.location = at + Vector((0, 0, 3))
        bpy.context.view_layer.update()
        x, y, _z = X._project(cam, at + Vector((.03, .02, 0)))
        r = X.op_exact_find({"copies": True, "pixel": [x, y]})
        self.assertTrue(r["sure"] and r["copies"][0]["under_the_pixel"], r)
        was = stood(o)
        do(id="rock", target=r["target"], set={"size": 1.5})
        self.only(was, stood(o), 4)

    def test_animated_ground_is_refused_and_ground_that_stays_put_is_not(self):
        o = scattered(n=30)
        sc = bpy.context.scene
        sc.frame_start, sc.frame_end = 1, 40
        o.shape_key_add(name="Basis")
        up = o.shape_key_add(name="Up")
        for p in up.data:
            p.co.z += 2
        for f, v in ((1, 0), (20, 1), (40, 0)):  # back at the end, so the two ends alone look still
            up.value = v
            up.keyframe_insert("value", frame=f)
        sc.frame_set(1)
        self.no("moves during the shot", X.op_exact_plan, dict(id="x", target=self.find(o, 5), set={"size": 2}))
        self.assertEqual((sc.frame_current, len(o.modifiers)), (1, 1))
        for p, q in zip(up.data, o.data.vertices):
            p.co = q.co
        o.data.update()
        free = T.box("Free", (1, 1, 1), (0, 0, 9))
        free.keyframe_insert("location", frame=1)
        sc.frame_set(1)
        do(id="x", target=self.find(o, 5), set={"size": 2})
        free.location.x += 1  # a pose without a key somewhere else is not lost
        r = X.op_exact_plan(dict(id="y", target=self.find(o, 6), set={"size": 2}))
        self.assertIn("not keyed", " ".join(r["notes"]))
        self.assertAlmostEqual(free.location.x, 1, 6)

    def test_hiding_one_leaves_the_random_colour_of_the_others(self):
        def chance(o):
            return {tuple(round(v, 4) for r in i.matrix_world for v in r): i.random_id for i in bpy.context.evaluated_depsgraph_get().object_instances if i.is_instance and i.parent and i.parent.original == o}
        o = scattered(n=35)
        was = chance(o)
        do(id="big", target=self.find(o, 7), set={"size": 1.5})
        self.assertEqual(sorted(chance(o).values()), sorted(was.values()))
        do(undo="big")
        do(id="gone", target=self.find(o, 4), set={"hide": True})
        now = chance(o)
        self.assertEqual(len(now), 34)
        self.assertEqual({k: v for k, v in was.items() if k in now}, now)
        do(undo="gone")
        self.assertEqual(chance(o), was)

    def test_nudged_ground_keeps_the_edit_and_a_far_push_asks(self):
        o = scattered(n=60)
        was = stood(o)
        do(id="rock", target=self.find(o, 9), move={"by": [0, 0, 5], "unit": "cm", "space": "world"})
        for v in o.data.vertices:  # less than a quarter of the way to the next one
            v.co.z += .02
        o.data.update()
        bpy.context.view_layer.update()
        base = stood(o)
        m = o.matrix_world.to_3x3()
        self.close([base[9][k] - was[9][k] for k in (3, 7, 11)], m @ Vector((0, 0, .02)) + Vector((0, 0, .05)), 1e-5)
        self.close([base[8][k] - was[8][k] for k in (3, 7, 11)], m @ Vector((0, 0, .02)), 1e-5)
        self.assertNotIn("problem", X.op_exact_plan({})["edits"][0])
        o.data.vertices[9].co.z += 1
        o.data.update()
        bpy.context.view_layer.update()
        row = X.op_exact_plan({})["edits"][0]
        self.assertIn("attach", row["problem"])
        with tempfile.TemporaryDirectory() as d:
            from gpu_mcp_bridge import ops_session as S
            bpy.ops.wm.save_as_mainfile(filepath=os.path.join(d, "pushed.blend"))
            ops.WORKSPACE, before = d, ops.WORKSPACE
            try:
                said = S.op_open_blend({"path": os.path.join(d, "pushed.blend"), "discard": True})
            finally:
                ops.WORKSPACE = before
        self.assertEqual([e["id"] for e in said["exact_edits_that_lost_their_place"]], ["rock"])
        o = bpy.data.objects["Belt"]
        a = self.find(o, 9)
        loose = stood(o)
        r = do(target=a, **row["request"])
        self.assertIn("attached", " ".join(r["notes"]))
        self.only(loose, stood(o), 9)
        self.assertEqual(len(o.modifiers), 2)
        do(undo="rock")
        self.assertEqual(stood(o), loose)
        self.assertEqual(len(o.modifiers), 1)

    def test_renumbered_and_nudged_never_takes_another_copy(self):
        o = scattered(n=60)
        do(id="rock", target=self.find(o, 9), set={"size": 3})
        drop = bmesh.new()
        drop.from_mesh(o.data)
        drop.verts.ensure_lookup_table()
        bmesh.ops.delete(drop, geom=[drop.verts[2]], context="VERTS")
        drop.to_mesh(o.data)
        drop.free()
        for v in o.data.vertices:
            v.co.z += .02
        o.data.update()
        bpy.context.view_layer.update()
        sizes = [np.linalg.norm(np.array(q).reshape(4, 4)[:3, 0]) for q in stood(o)]
        self.assertLess(max(sizes), 1.01)  # the number belongs to another copy now, and that one stands too far away
        self.assertIn("problem", X.op_exact_plan({})["edits"][0])

    def test_keep_and_a_modifier_behind_the_scatter(self):
        o = scattered()
        p = X.op_exact_plan(dict(id="rock", target=self.find(o, 3), set={"size": 2}, keep=[self.find(o, 4), "Belt"]))
        self.assertEqual([c["id"] for c in p["conflicts"]], ["keep:Belt"])


def shot(frames=5):
    """A lit wall, a ball that crosses in front of it, a post that hides it for a while, and a camera."""
    sc = bpy.context.scene
    r = sc.render
    r.engine, sc.cycles.samples, sc.cycles.use_denoising, r.threads_mode = "CYCLES", 2, False, "AUTO"
    r.resolution_x, r.resolution_y, r.resolution_percentage, r.use_persistent_data = 160, 90, 100, False
    r.image_settings.file_format, r.image_settings.color_depth = "OPEN_EXR", "32"
    sc.frame_start, sc.frame_end = 1, frames
    m = bpy.data.materials.new("Red")
    m.use_nodes = True
    m.node_tree.nodes.clear()
    glow, out = m.node_tree.nodes.new("ShaderNodeEmission"), m.node_tree.nodes.new("ShaderNodeOutputMaterial")
    glow.inputs[0].default_value = (.6, .2, .1, 1)
    m.node_tree.links.new(glow.outputs[0], out.inputs[0])
    made = {}
    for name, size, at in (("Wall", (20, .1, 12), (0, 4, 0)), ("Ball", (.5, .5, .5), (-1.5, 0, 0)), ("Post", (.7, .1, 4), (0, -1, 0))):
        bpy.ops.mesh.primitive_cube_add(size=1, location=at) if name != "Ball" else bpy.ops.mesh.primitive_uv_sphere_add(radius=1, location=at)
        o = made[name] = bpy.context.object
        o.name, o.scale = name, size
        o.data.materials.append(m)
    ball = made["Ball"]
    for f, x in ((1, -1.5), (frames, 1.5)):
        ball.location.x = x
        ball.keyframe_insert("location", frame=f)
    cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
    sc.collection.objects.link(cam)
    cam.location, cam.rotation_euler, sc.camera = (0, -10, 0), (math.pi / 2, 0, 0), cam
    sc.frame_set(1)
    bpy.context.view_layer.update()
    return ball


def picture(folder, f=1):
    """The finished picture of a frame as numbers, rows from the top."""
    sc = bpy.context.scene
    sc.frame_set(f)
    sc.render.filepath = os.path.join(folder, "p.exr")
    bpy.ops.render.render(write_still=True)
    im = bpy.data.images.load(sc.render.filepath, check_existing=False)
    im.colorspace_settings.name = "Non-Color"
    a = np.empty(len(im.pixels), np.float32)
    im.pixels.foreach_get(a)
    w, h = im.size
    bpy.data.images.remove(im)
    return a.reshape(h, w, 4)[::-1].copy()


class PictureOnly(Case):
    def setUp(self):
        super().setUp()
        self.dir = tempfile.mkdtemp()
        self.ball = shot()

    def world(self):
        """Everything in the scene, by its own numbers."""
        return [(o.name, [v for r in o.matrix_world for v in r], bits(o) if o.type == "MESH" else None, [q.name for q in o.modifiers]) for o in bpy.data.objects]

    def differs(self, a, b):
        return (a != b).any(axis=2)

    def inside(self, x, y, r):
        yy, xx = np.mgrid[:90, :160]
        return (xx + .5 - x) ** 2 + (yy + .5 - y) ** 2 < (r + 1) ** 2

    def test_only_the_circle_changes_in_every_frame_and_it_comes_out_alone(self):
        was = {f: picture(self.dir, f) for f in (1, 2, 5)}
        bpy.context.scene.frame_set(1)
        scene = self.world()
        p = X.op_exact_plan(dict(id="lift", target="objects/Ball", picture={"exposure": 1, "radius_px": 9}))
        self.assertIsNone(bpy.context.scene.compositing_node_group)
        self.assertIn("only the picture", p["changes"] if isinstance(p["changes"], str) else json.dumps(p))
        r = do(id="lift", target="objects/Ball", picture={"exposure": 1, "radius_px": 9})
        self.assertEqual(self.world(), scene)
        self.assertEqual(r["also"]["picture"]["follows"], "the target in frames 1-5")
        for f in was:
            bpy.context.scene.frame_set(f)
            x, y, _z = X._project(bpy.context.scene.camera, self.ball.matrix_world.translation)
            now = picture(self.dir, f)
            d = self.differs(was[f], now)
            self.assertGreater(d.sum(), 100, f)
            self.assertFalse((d & ~self.inside(x, y, 9)).any(), f)
            self.close(now[int(y), int(x), :3] / was[f][int(y), int(x), :3], (2, 2, 2), 1e-5)
        bpy.context.scene.frame_set(1)
        do(undo="lift")
        self.assertIsNone(bpy.context.scene.compositing_node_group)
        self.assertEqual([t.name for t in bpy.data.node_groups], [])
        self.assertEqual(len([a for a in bpy.data.actions if a.name != self.ball.animation_data.action.name]), 0)
        for f in was:
            self.assertFalse(self.differs(was[f], picture(self.dir, f)).any(), f)
        bpy.context.scene.frame_set(1)
        do(redo="lift")
        self.assertTrue(self.differs(was[1], picture(self.dir, 1)).any())

    def test_the_place_is_right_with_a_shifted_wide_lens_and_a_part_size_picture(self):
        sc = bpy.context.scene
        sc.camera.data.shift_x, sc.camera.data.shift_y, sc.camera.data.lens = .1, -.05, 28
        sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = 320, 180, 50
        was = picture(self.dir)
        x, y, _z = X._project(sc.camera, self.ball.matrix_world.translation)
        do(id="lift", target="objects/Ball", picture={"exposure": 1, "radius_px": 6, "softness": 0})
        d = self.differs(was, picture(self.dir))
        yy, xx = np.nonzero(d)
        self.close((xx.mean() + .5, yy.mean() + .5), (x, y), .6)
        self.assertLess(abs(d.sum() - math.pi * 36), 12)

    def test_an_object_is_circled_around_its_middle_and_whole(self):
        for v in self.ball.data.vertices:
            v.co.z += 1  # its origin is at its foot now
        self.ball.data.update()
        bpy.context.view_layer.update()
        was = picture(self.dir)
        r = do(id="lift", target="objects/Ball", picture={"exposure": 1, "softness": 0})
        x, y, _z = X._project(bpy.context.scene.camera, self.ball.matrix_world.translation + Vector((0, 0, .5)))
        d = self.differs(was, picture(self.dir))
        yy, xx = np.nonzero(d)
        self.close((xx.mean() + .5, yy.mean() + .5), (x, y), .6)
        ball = .5 * 160 / 36 * 50 / 10
        self.assertTrue(1.2 * ball < r["also"]["picture"]["radius_px"] < 1.8 * ball, r["also"])
        self.assertNotIn("problem", X.op_exact_plan({})["edits"][0])

    def test_a_target_the_camera_can_not_see_is_refused(self):
        self.no("can't be seen", X.op_exact_plan, dict(id="x", target="objects/Cam", picture={"exposure": 1}))
        far = bpy.data.objects.new("Behind", None)
        bpy.context.scene.collection.objects.link(far)
        far.location = (0, -20, 0)
        bpy.context.view_layer.update()
        self.no("can't be seen", X.op_exact_plan, dict(id="x", target="objects/Behind", picture={"exposure": 1}))

    def test_what_a_render_leaves_out_hides_nothing(self):
        bpy.ops.mesh.primitive_cube_add(size=1, location=(-1.5, -3, 0))
        guide = bpy.context.object
        guide.name, guide.scale, guide.hide_render = "Guide", (4, .1, 4), True
        bpy.context.view_layer.update()
        r = X.op_exact_plan(dict(id="lift", target="objects/Ball", picture={"exposure": 1}))
        self.assertEqual(r["also"]["picture"]["shows"], ["Ball", "Wall"])
        self.assertFalse([n for n in r["notes"] if "Guide" in n or "hidden by Ball" in n], r["notes"])
        guide.hide_render = False
        r = X.op_exact_plan(dict(id="lift", target="objects/Ball", picture={"exposure": 1}))
        self.assertIn("Guide", " ".join(r["notes"]))

    def test_the_circle_grows_with_a_target_that_comes_closer(self):
        for f, y in ((1, 0), (5, -4)):
            self.ball.location.y = y
            self.ball.keyframe_insert("location", index=1, frame=f)
        bpy.context.scene.frame_set(1)
        was = {f: picture(self.dir, f) for f in (1, 5)}
        bpy.context.scene.frame_set(1)
        r = do(id="lift", target="objects/Ball", picture={"exposure": 1, "radius_px": 9})
        self.assertIn("from 9.0 to", r["also"]["picture"]["follows"])
        for f, wide in ((1, 9), (5, 9 * 10 / 6)):
            bpy.context.scene.frame_set(f)
            x, y, _z = X._project(bpy.context.scene.camera, self.ball.matrix_world.translation)
            d = self.differs(was[f], picture(self.dir, f))
            self.assertGreater(d.sum(), 100)
            self.assertFalse((d & ~self.inside(x, y, wide)).any(), f)

    def test_the_rest_of_the_compositor_stays(self):
        sc = bpy.context.scene
        t = bpy.data.node_groups.new("Artist", "CompositorNodeTree")
        t.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
        a, b, c = (t.nodes.new(k) for k in ("CompositorNodeRLayers", "CompositorNodeExposure", "NodeGroupOutput"))
        b.inputs["Exposure"].default_value = .5
        t.links.new(a.outputs["Image"], b.inputs["Image"])
        t.links.new(b.outputs[0], c.inputs[0])
        sc.compositing_node_group = t
        was, shape = picture(self.dir), X.picture_fix.shape(sc)
        do(id="warm", target="objects/Ball", picture={"tint": [1, .8, .6], "radius_px": 8})
        do(id="grey", picture={"saturation": 0, "pixel": [120, 20], "radius_px": 10})
        both = picture(self.dir)
        self.assertTrue(self.differs(was, both)[20, 120])
        self.assertAlmostEqual(both[20, 120, 0], both[20, 120, 2], 4)
        do(undo="warm")  # the one that was put in first comes out, and the other stays
        d = self.differs(was, picture(self.dir))
        self.assertTrue(d[20, 120])
        self.assertFalse((d & ~self.inside(120, 20, 10)).any())
        b.inputs["Exposure"].default_value = .25  # hand work since
        do(undo="grey")
        self.assertEqual(X.picture_fix.shape(sc), shape)
        self.assertEqual(b.inputs["Exposure"].default_value, .25)

    def test_another_version_replaces_and_a_hand_changed_slider_asks(self):
        do(id="lift", target="objects/Ball", picture={"exposure": 1, "radius_px": 9})
        do(id="lift", target="objects/Ball", picture={"exposure": .5, "radius_px": 9})
        sc = bpy.context.scene
        self.assertEqual(len([n for n in sc.compositing_node_group.nodes if n.get(X.picture_fix.MADE)]), 1)
        node = X.picture_fix.node_of(sc, "lift")
        self.assertEqual(node.inputs["Exposure"].default_value, .5)
        node.inputs["Exposure"].default_value = .7
        p = X.op_exact_plan({"undo": "lift"})
        self.assertEqual([c["id"] for c in p["conflicts"]], ["by_hand"])
        self.no("by_hand", X.op_exact_apply, {"plan": p["plan"], "undo": "lift"})
        self.assertAlmostEqual(X.picture_fix.node_of(sc, "lift").inputs["Exposure"].default_value, .7, 6)
        do(undo="lift", resolve={"by_hand": "remove"})
        self.assertIsNone(sc.compositing_node_group)

    def test_saved_renamed_and_opened_again(self):
        was = picture(self.dir)
        do(id="lift", target="objects/Ball", picture={"exposure": 1, "radius_px": 9})
        t = bpy.context.scene.compositing_node_group
        t.name = "comp v2"
        X.picture_fix.node_of(bpy.context.scene, "lift").name = "keep this"
        self.ball.name = "Hero ball"
        f = os.path.join(self.dir, "s.blend")
        bpy.ops.wm.save_as_mainfile(filepath=f)
        bpy.ops.wm.read_homefile(use_empty=True)
        bpy.ops.wm.open_mainfile(filepath=f)
        X._PLANS.clear()
        self.assertTrue(self.differs(was, picture(self.dir)).any())
        do(undo="lift")
        self.assertFalse(self.differs(was, picture(self.dir)).any())
        self.assertIsNone(bpy.context.scene.compositing_node_group)

    def test_it_says_what_else_is_inside_and_when_the_target_is_hidden(self):
        r = X.op_exact_plan(dict(id="lift", target="objects/Ball", picture={"exposure": 1, "radius_px": 14}))
        text = json.dumps(r)
        self.assertIn("Wall", r["also"]["picture"]["shows"])
        self.assertIn("hidden by Post in frames 3", text)

    def test_the_compositor_tool_keeps_it(self):
        from gpu_mcp_bridge import ops_render as O
        do(id="lift", target="objects/Ball", picture={"exposure": 1, "radius_px": 9})
        r = O.OPS["compositor"]({"effects": [{"effect": "vignette"}]})
        self.assertEqual(r["kept"], ["the picture correction lift"])
        self.assertIsNotNone(X.picture_fix.node_of(bpy.context.scene, "lift"))
        do(undo="lift")
        self.assertIsNotNone(bpy.context.scene.compositing_node_group)

    def test_candidates_are_numbered_where_they_are(self):
        o = curve("Wire", [(-1, -2, .5), (-.8, -2, .52), (1.2, -2, -.6), (0, 9, 0)], kind="VECTOR")
        three = [at(o, i) for i in (0, 1, 3)]
        before = self.world()
        ops.WORKSPACE, was = self.dir, ops.WORKSPACE
        try:
            r = X.op_exact_options({"show": three, "engine": "cycles", "samples": 1, "width": 320, "folder": "which"})
            self.no("twice", X.op_exact_options, {"show": [three[0], three[0]]})
        finally:
            ops.WORKSPACE = was
        self.assertEqual(self.world(), before)
        self.assertEqual((r["camera"], bpy.context.scene.camera.name, len(bpy.data.cameras)), ("Cam", "Cam", 1))
        self.assertEqual(sorted(os.listdir(os.path.join(self.dir, "options", "which"))), ["1.png", "2.png", "3.png", "all.png", "group.png", "sheet.png"])  # 1 and 2 are close together
        self.assertEqual(os.listdir(os.path.join(self.dir, "options")), ["which"])
        self.assertEqual([p["number"] for p in r["points"]], [1, 2, 3])
        self.assertIn("hidden_by", r["points"][2])  # behind the post, seen from the camera
        self.assertIn("behind Post", r["ask"])
        self.assertIn("seen from Cam", r["ask"])
        self.assertEqual(len({p["where"] for p in r["points"]}), 3)
        for n, want in ((1, 1), (2, 1), (3, 1)):
            im = bpy.data.images.load(os.path.join(self.dir, "options", "which", f"{n}.png"))
            w, h = im.size
            a = np.array(im.pixels[:]).reshape(h, w, 4)
            ring = (np.abs(a[..., :3] - (1, .35, 0)) < .02).all(axis=2)
            yy, xx = np.nonzero(ring)
            self.assertGreater(len(xx), 50)
            self.close((xx.mean() + .5, yy.mean() + .5), (w / 2, h / 2), 6)  # the plate with the number covers a bit of the ring

    def test_words_say_which_is_which(self):
        cam = bpy.context.scene.camera  # looks along +Y
        say = lambda *p: X._whereabouts(cam, [np.array(q, float) for q in p])  # noqa: E731
        self.assertEqual(say((-1, 0, 0), (1, 0, 0)), ["on the left", "on the right"])
        self.assertEqual(say((0, 0, 1), (0.01, 0, -1)), ["at the top", "at the bottom"])
        self.assertEqual(say((0, 5, 0), (0, 0, 0)), ["at the back", "in front"])
        self.assertEqual(say((0, 0, 0), (2, 0, 0), (1, 0, 0), (3, 0, 0)), ["leftmost", "third from the left", "second from the left", "rightmost"])
        self.assertEqual(say((-1, 0, 1), (1, 0, 1), (-1, 0, -1), (1, 0, -1)), ["on the left, at the top", "on the right, at the top", "on the left, at the bottom", "on the right, at the bottom"])
        self.assertEqual(say(*((x + .1 * y, y, 0) for x in (-1, 1) for y in (0, 1, 2))), [f"{a}, {b}" for a in ("on the left", "on the right") for b in ("in front", "halfway back", "at the back")])  # two columns seen a little from the side
        self.assertEqual(say(*((x, 0, 0) for x in range(6)))[1:3], ["second from the left", "third from the left"])
        self.assertEqual(say((0, 0, 0), (0, 0, 0)), [None, None])
        self.assertEqual(say((0, 0, 0)), [None])
        # Further away and further right in space, but further left in the picture.
        self.assertEqual(say((4, 0, 0), (5, 10, 0)), ["on the right", "on the left"])

    def test_points_of_a_mesh_are_shown_too(self):
        bpy.ops.mesh.primitive_plane_add(size=1, location=(0, -2, 0), rotation=(math.pi / 2, 0, 0))
        name = bpy.context.object.name
        ops.WORKSPACE, was = self.dir, ops.WORKSPACE
        try:
            r = X.op_exact_options({"show": [f"objects/{name}/data/vertices/{i}" for i in range(4)], "engine": "cycles", "samples": 1, "width": 320, "folder": "mesh"})
        finally:
            ops.WORKSPACE = was
        co = [bpy.context.object.matrix_world @ v.co for v in bpy.context.object.data.vertices]
        self.assertEqual([p["where"] for p in r["points"]], [f"on the {'left' if c.x < 0 else 'right'}, at the {'top' if c.z > 0 else 'bottom'}" for c in co])

    def test_numbers_of_a_far_group_do_not_cover_each_other(self):
        o = scattered(n=6)
        o.data.vertices.foreach_set("co", [v for i in range(6) for v in (.4 * (i % 3), 0, .4 * (i // 3))])
        o.data.update()
        o.location, o.rotation_euler = (0, 40, 5), (0, 0, 0)
        bpy.context.view_layer.update()
        six = [X.one_copy.address(o, X.one_copy.rows(o)[0][i, 12:15], i) for i in range(6)]
        ops.WORKSPACE, was = self.dir, ops.WORKSPACE
        plates, stamp = [], X._stamp

        def noted(a, x, y, n, main=True, taken=None):
            had = len(taken)
            stamp(a, x, y, n, main, taken)
            plates.append((a.shape, taken[had:], list(taken[:had])))
        X._stamp = noted
        try:
            r = X.op_exact_options({"show": six, "engine": "cycles", "samples": 1, "width": 320, "folder": "six"})
        finally:
            ops.WORKSPACE, X._stamp = was, stamp
        self.assertEqual(r["group"], "options/six/group.png")
        self.assertEqual(len({p["where"] for p in r["points"]}), 6)
        for _shape, (new,), old in plates[-12:]:  # the whole picture and the group
            for q in old[6:]:
                self.assertFalse(new[0] < q[2] and q[0] < new[2] and new[1] < q[3] and q[1] < new[3], (new, q))

    def test_versions_side_by_side_fit_the_full_size_picture(self):
        ops.WORKSPACE, before = self.dir, ops.WORKSPACE
        try:
            v = {"target": "objects/Ball", "picture": {"exposure": 1, "radius_px": 9}}
            r = X.op_exact_options({"id": "lift", "target": v["target"], "engine": "cycles", "samples": 1, "width": 80, "options": [{"name": "bright", "picture": v["picture"]}, {"name": "dim", "picture": {"exposure": -1, "radius_px": 9}}]})
        finally:
            ops.WORKSPACE = before
        sc = bpy.context.scene
        self.assertEqual((sc.render.resolution_x, sc.compositing_node_group), (160, None))
        a, b = r["options"][1:]
        self.assertTrue(a["image"] and b["image"])
        self.assertEqual(a["also"]["picture"]["in_a_picture_of"], [160, 90])
        self.assertTrue(X.op_exact_apply({"id": "lift", "plan": a["plan"], **v})["changed"])

    def test_a_circle_moved_by_hand_is_not_thrown_away(self):
        w = dict(id="lift", target="objects/Ball", picture={"exposure": 1, "radius_px": 9})
        do(**w)
        sc = bpy.context.scene
        node = X.picture_fix.node_of(sc, "lift")
        k = [c for _b, c in X.picture_fix.curves(sc.compositing_node_group, node) if "default_value" in c.data_path and c.array_index == 1][0]
        for q in k.keyframe_points:
            q.co.y += .05
        self.assertIn("circle", X.op_exact_plan({"undo": "lift"})["conflicts"][0]["say"])
        self.assertIn("circle", X.op_exact_plan(w)["conflicts"][0]["say"])
        from gpu_mcp_bridge import ops_render as O
        before = X.picture_fix.path(node, [1, 3, 5])
        O.OPS["compositor"]({"effects": [{"effect": "vignette"}]})
        self.assertEqual(X.picture_fix.path(X.picture_fix.node_of(sc, "lift"), [1, 3, 5]), before)

    def test_a_pose_that_was_not_keyed_is_not_thrown_away(self):
        w = dict(id="lift", target="objects/Ball", picture={"exposure": 1, "radius_px": 9})
        self.ball.location.x = -1.2
        bpy.context.view_layer.update()
        self.no(("Ball", "not keyed"), X.op_exact_plan, w)
        self.no(("Ball", "not keyed"), X.op_exact_plan, {**w, "frame": 3})
        self.assertAlmostEqual(self.ball.location.x, -1.2, 6)
        w["picture"]["follow"] = False
        do(**w)
        self.assertAlmostEqual(self.ball.location.x, -1.2, 6)

    def test_it_says_when_what_it_follows_has_moved_on(self):
        do(id="lift", target="objects/Ball", picture={"exposure": 1, "radius_px": 9})
        self.assertNotIn("problem", X.op_exact_plan({})["edits"][0])
        self.ball.name = "Hero"
        self.assertNotIn("problem", X.op_exact_plan({})["edits"][0])
        bpy.context.scene.camera.location.x += .5
        bpy.context.view_layer.update()
        self.assertIn("pixels from the middle", X.op_exact_plan({})["edits"][0]["problem"])
        do(id="lift", target="objects/Hero", picture={"exposure": 1, "radius_px": 9})
        self.assertNotIn("problem", X.op_exact_plan({})["edits"][0])
        bpy.data.objects.remove(self.ball)
        self.assertIn("deleted", X.op_exact_plan({})["edits"][0]["problem"])
        do(undo="lift")
        self.assertIsNone(bpy.context.scene.compositing_node_group)

    def test_a_cut_to_another_camera(self):
        sc = bpy.context.scene
        two = bpy.data.objects.new("Two", bpy.data.cameras.new("Two"))
        sc.collection.objects.link(two)
        two.location, two.rotation_euler = (2, -7, 0), (math.pi / 2, 0, .3)
        for f, c in ((1, sc.camera), (4, two)):
            sc.timeline_markers.new(f"m{f}", frame=f).camera = c
        was = picture(self.dir, 5)
        x, y, _z = X._project(sc.camera, self.ball.matrix_world.translation)
        sc.frame_set(1)
        do(id="lift", target="objects/Ball", picture={"exposure": 1, "radius_px": 9})
        d = self.differs(was, picture(self.dir, 5))
        self.assertTrue(d[int(y), int(x)])
        self.assertEqual(sc.camera, two)

    def test_a_moved_target_makes_the_old_plan_unfit(self):
        w = dict(id="lift", target="objects/Ball", picture={"exposure": 1, "radius_px": 9})
        p = X.op_exact_plan(w)
        bpy.context.scene.camera.location.x += .5
        bpy.context.view_layer.update()
        self.no("where the target is in the picture", X.op_exact_apply, {"plan": p["plan"], **w})
        self.assertIsNone(bpy.context.scene.compositing_node_group)

    def test_refusals(self):
        t = "objects/Ball"
        for words, w in (("say what to correct", dict(target=t, picture={"radius_px": 5})), ("not both", dict(target=t, picture={"exposure": 1, "pixel": [3, 3]})),
                         ("outside the picture", dict(picture={"exposure": 1, "pixel": [900, 3]})), ("say where", dict(picture={"exposure": 1})),
                         ("about the scene", dict(target=t, picture={"exposure": 1}, move={"by": [1, 0, 0], "unit": "mm", "space": "world"})),
                         ("need a target", dict(picture={"exposure": 1, "pixel": [3, 3], "radius_mm": 4}))):
            self.no(words, X.op_exact_plan, dict(id="x", **w))
        self.assertIsNone(bpy.context.scene.compositing_node_group)


class PlanDependsOn(Case):
    """A plan is only good while everything its numbers were worked out from is still so."""

    def stale(self, args, change, *words):
        was, seen_ = X.op_exact_plan(args), None
        change()
        bpy.context.view_layer.update()
        seen_ = [bits(o) for o in bpy.data.objects if o.data is not None and points_of(o)]
        said = self.no(["stale", *words], X.op_exact_apply, {**args, "plan": was["plan"]})
        self.assertEqual(seen_, [bits(o) for o in bpy.data.objects if o.data is not None and points_of(o)])
        return was, said

    def test_the_size_of_a_unit(self):
        o, u = curve("Antenna", WAVY), bpy.context.scene.unit_settings
        args = {"id": "tip", "target": at(o, 6), "move": MM}
        self.stale(args, lambda: setattr(u, "scale_length", 0.01), "how big a unit is")
        do(**args)
        self.close(places(o)[6], Vector(WAVY[6]) + Vector((.1, 0, 0)), 3e-7)
        self.stale({"undo": "tip"}, lambda: setattr(u, "system", "NONE"), "how big a unit is")

    def test_the_size_of_a_unit_for_a_copy_and_a_picture(self):
        o, u = scattered(), bpy.context.scene.unit_settings
        args = {"id": "rock", "target": rock(o), "move": MM}
        self.stale(args, lambda: setattr(u, "scale_length", 0.01), "how big a unit is")
        shot()
        bpy.context.view_layer.update()
        ball = T.box("Ball", (1, 1, 1), (0, 0, 0))
        bpy.context.view_layer.update()
        self.stale({"id": "lift", "target": f"objects/{ball.name}", "picture": {"exposure": 1, "radius_mm": 30}}, lambda: setattr(u, "scale_length", 0.02), "how big a unit is")

    def test_a_modifier_that_was_added(self):
        o = curve("Antenna", WAVY)
        args = {"id": "tip", "target": at(o, 6), "move": MM}
        before, said = self.stale(args, lambda: setattr(o.modifiers.new("Row", "ARRAY"), "count", 4), "the modifiers")
        now = X.op_exact_plan(args)["also"]["surface"]
        self.assertEqual(now["of"], 4 * before["also"]["surface"]["of"])
        self.assertIn(f'"points_moved": {now["points_moved"]}', said)
        self.stale(args, lambda: setattr(o.modifiers["Row"], "count", 5), "the modifiers")
        self.stale(args, lambda: setattr(o.modifiers["Row"], "show_viewport", False), "the modifiers")

    def test_a_thickness_that_changed(self):
        o = curve("Antenna", WAVY)
        for id_, args in (("tip", {"move": MM}), ("fat", {"set": {"radius": 3}})):
            for k, v in (("bevel_depth", .02), ("bevel_resolution", 7), ("resolution_u", 5)):
                self.stale({"id": id_, "target": at(o, 6), **args}, lambda k=k, v=v: setattr(o.data, k, v + (id_ == "fat")), "thickness")

    def test_something_the_finished_surface_leans_on(self):
        o, profile = curve("Antenna", WAVY), curve("Profile", WAVY[:3])
        o.data.bevel_mode, o.data.bevel_object = "OBJECT", profile
        profile.data.bevel_depth = 0
        bpy.context.view_layer.update()
        self.stale({"id": "tip", "target": at(o, 6), "move": MM}, lambda: setattr(profile.data, "resolution_u", 3), "the finished surface")

    def test_a_modifier_beside_a_copy(self):
        o = scattered()
        m = o.modifiers.new("Row", "ARRAY")
        bpy.context.view_layer.update()
        self.stale({"id": "rock", "target": rock(o), "move": MM}, lambda: setattr(m, "count", 3), "the modifiers")

    def test_what_does_not_matter_keeps_a_plan_good(self):
        o = curve("Antenna", WAVY)
        m = o.modifiers.new("Row", "ARRAY")
        args = {"id": "tip", "target": at(o, 6), "move": MM}
        plan = X.op_exact_plan(args)["plan"]
        m.show_expanded = not m.show_expanded
        curve("Else", WAVY)
        o.select_set(True)
        self.assertTrue(X.op_exact_apply({**args, "plan": plan})["changed"])


def rock(o):
    return X.op_exact_find({"object": o.name, "copies": True, "near": [stood(o)[4][k] for k in (3, 7, 11)], "within_mm": 1})["target"]


def points_of(o):
    return isinstance(o.data, (bpy.types.Curve, bpy.types.Lattice, bpy.types.Mesh))


class LettingGo(Case):
    """The notes of the edits must not keep alive what an artist deleted, and still find what was only renamed."""

    def again(self, change=lambda: None):
        """Save, change the file in a Blender without the add-on, and open it again."""
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "a.blend")
            for _ in range(2):
                bpy.ops.wm.save_as_mainfile(filepath=f)
                bpy.ops.wm.open_mainfile(filepath=f)
                getattr(X, "_HELD", {}).clear()
                change()
                change = lambda: None

    def delete(self, *names):
        """The normal delete of an artist."""
        bpy.ops.object.select_all(action="DESELECT")
        for n in names:
            bpy.data.objects[n].select_set(True)
        bpy.ops.object.delete()

    def test_a_deleted_object_is_gone(self):
        o, b = curve("Antenna", WAVY), T.box("Ball", (1, 1, 1), (0, 0, 0))
        shot()
        do(id="tip", target=at(o, 6), move=MM)
        do(id="up", target="objects/Ball", move=MM)
        X.op_exact_mark({"name": "end", "target": at(o, 6)})
        X.op_exact_mark({"name": "ball", "target": "objects/Ball"})
        do(id="lift", target="objects/Ball", picture={"exposure": 1, "radius_px": 9})
        self.assertEqual((o.users, b.users), (1, 1), "only the scene's own collection may hold them")
        self.delete("Antenna", "Ball")
        self.assertFalse([n for n in ("Antenna", "Ball") if n in bpy.data.objects])
        self.again()
        self.assertFalse([n for n in ("Antenna", "Ball") if n in bpy.data.objects or n in bpy.data.curves or n in bpy.data.meshes])
        r = X.op_exact_plan({})
        self.assertEqual({e["id"] for e in r["edits"] if "deleted" in e["problem"]}, {"tip", "up", "lift"})
        self.assertEqual(len([m for m in r["marks"] if "deleted" in m["problem"]]), 2)
        self.no("deleted", X.op_exact_plan, {"undo": "tip"})
        do(undo="lift")

    def test_the_shape_it_shared_is_not_kept_either(self):
        a = curve("A", WAVY)
        b = bpy.data.objects.new("B", a.data)
        bpy.context.scene.collection.objects.link(b)
        bpy.context.view_layer.update()
        shared = a.data.name
        do(id="tip", target=at(a, 6), move=MM, resolve={"shared": "own"})
        self.assertEqual(bpy.data.curves[shared].users, 1)
        self.delete("B")
        self.again()
        self.assertNotIn(shared, bpy.data.curves)
        do(undo="tip")
        self.close(places(bpy.data.objects["A"])[6], WAVY[6], 2.4e-7)

    def test_a_shared_shape_is_shared_again_after_a_rename(self):
        a = curve("A", WAVY)
        b = bpy.data.objects.new("B", a.data)
        bpy.context.scene.collection.objects.link(b)
        bpy.context.view_layer.update()
        do(id="tip", target=at(a, 6), move=MM, resolve={"shared": "own"})
        self.again(lambda: setattr(bpy.data.objects["B"].data, "name", "Wire"))
        do(undo="tip")
        self.assertEqual(bpy.data.objects["A"].data, bpy.data.objects["B"].data)

    def test_a_rename_while_no_add_on_runs(self):
        o, ball = curve("Antenna", WAVY), T.box("Ball", (1, 1, 1), (0, 0, 0))
        was = bits(o)
        do(id="tip", target=at(o, 6), move=MM)
        do(id="up", target="objects/Ball", move=MM)
        X.op_exact_mark({"name": "ball", "target": "objects/Ball"})

        def change():
            bpy.data.objects["Antenna"].name = "Mast"
            bpy.data.objects["Ball"].name = "Hero"
            bpy.data.objects["Hero"].location.z = 4
            curve("Antenna", WAVY), T.box("Ball", (1, 1, 1), (0, 0, 0))
        self.again(change)
        r = X.op_exact_plan({})
        self.assertEqual([e["target"].split("/")[1] for e in r["edits"]], ["Mast", "Hero"])
        self.assertEqual(r["marks"][0]["target"], "objects/Hero")
        do(undo="tip")
        self.assertEqual(bits(bpy.data.objects["Mast"]), was)

    def test_a_copy_an_artist_made_is_not_taken_for_it(self):
        o = curve("Antenna", WAVY)
        do(id="tip", target=at(o, 6), move=MM)

        def twin(name=None):
            bpy.ops.object.select_all(action="DESELECT")
            bpy.data.objects["Antenna"].select_set(True)
            bpy.ops.object.duplicate()
            if name:
                bpy.context.selected_objects[0].name = name
        twin()
        edits = lambda: X.op_exact_plan({})["edits"][0]
        self.assertEqual(edits()["target"], at(o, 6))
        o.name = "Old"  # the two change names while the add-on looks on
        bpy.data.objects["Antenna.001"].name = "Antenna"
        self.assertEqual(edits()["target"], at(o, 6))
        self.delete("Old")
        self.assertIn("deleted", edits()["problem"])
        clean()
        o = curve("Antenna", WAVY)
        do(id="tip", target=at(o, 6), move=MM)
        twin()
        self.again()
        self.assertEqual(edits()["target"], at(bpy.data.objects["Antenna"], 6))
        self.again(lambda: self.delete("Antenna"))
        self.assertIn("deleted", edits()["problem"])

    def test_two_that_could_be_it_are_never_guessed(self):
        o = curve("Antenna", WAVY)
        do(id="tip", target=at(o, 6), move=MM)

        def swap():
            bpy.ops.object.select_all(action="DESELECT")
            bpy.data.objects["Antenna"].select_set(True)
            bpy.ops.object.duplicate()
            twin = bpy.context.selected_objects[0]
            bpy.data.objects["Antenna"].name = "Left"
            twin.name = "Antenna"
        self.again(swap)
        was = {n: bits(bpy.data.objects[n]) for n in ("Left", "Antenna")}
        ask = X.op_exact_plan({"undo": "tip"})["conflicts"][0]
        self.assertEqual((ask["id"], {c.split("/")[1] for c in ask["choices"]}), ("where", {"Left", "Antenna"}))
        self.no("first answer", X.op_exact_apply, {"undo": "tip", "plan": X.op_exact_plan({"undo": "tip"})["plan"]})
        self.assertIn("Left", X.op_exact_plan({})["edits"][0]["problem"])
        do(undo="tip", resolve={"where": at(bpy.data.objects["Left"], 6)})
        self.assertEqual(bits(bpy.data.objects["Antenna"]), was["Antenna"])
        self.close(places(bpy.data.objects["Left"])[6], WAVY[6], 2.4e-7)
        do(redo="tip")  # and it is known from now on
        self.assertEqual(bits(bpy.data.objects["Left"]), was["Left"])

    def test_an_edit_of_a_copy_is_the_copys_own(self):
        o = curve("Antenna", WAVY)
        do(id="tip", target=at(o, 6), move=MM)
        bpy.ops.object.select_all(action="DESELECT")
        o.select_set(True)
        bpy.ops.object.duplicate()
        two = bpy.context.selected_objects[0]
        two.name = "Two"
        do(id="other", target=at(two, 5), move=MM)
        self.again(lambda: setattr(bpy.data.objects["Antenna"], "name", "One"))
        self.assertEqual({e["id"]: e["target"].split("/")[1] for e in X.op_exact_plan({})["edits"]}, {"tip": "One", "other": "Two"})

    def test_a_file_from_before_lets_go_when_it_is_opened(self):
        o = curve("Antenna", WAVY)
        was = bits(o)
        do(id="tip", target=at(o, 6), move=MM)
        g = bpy.context.scene[X.BOOK]["notes"]["tip"]
        n = json.loads(g["json"])
        n.pop("ref")
        bpy.context.scene[X.BOOK]["notes"]["tip"] = {"json": json.dumps(n), "root": o}
        del o[X.TAG]
        self.assertEqual(o.users, 2)
        X.let_go()
        self.assertEqual(o.users, 1)
        o.name = "Mast"
        do(undo="tip")
        self.assertEqual(bits(o), was)

    def test_nothing_is_left_on_an_object_that_no_note_is_about(self):
        o = curve("Antenna", WAVY)
        do(id="tip", target=at(o, 6), move=MM)
        X.op_exact_mark({"name": "end", "target": at(o, 6)})
        X.op_exact_mark({"name": "tip", "remove": True})
        self.assertIn(X.TAG, o)
        X.op_exact_mark({"name": "end", "remove": True})
        self.assertNotIn(X.TAG, o)


    def test_a_full_copy_of_the_scene_has_edits_of_its_own(self):
        o, first = curve("Antenna", WAVY), bpy.context.scene
        was = bits(o)
        do(id="tip", target=at(o, 6), move=MM)
        moved = bits(o)
        bpy.ops.scene.new(type="FULL_COPY")
        two = bpy.context.scene
        self.assertNotEqual(two, first)
        name = next(q.name for q in two.objects if q.type == "CURVE")
        self.assertNotEqual(name, "Antenna")
        for _ in range(2):
            self.assertEqual(X.op_exact_plan({})["edits"][0]["target"].split("/")[1], name)
            self.again()
        do(undo="tip")
        self.assertEqual((bits(bpy.data.objects[name]), bits(bpy.data.objects["Antenna"])), (was, moved))


class OnlyLooking(Case):
    """Pictures of options leave no trace, not even a setting that was never set and now holds its own default."""

    def settings(self, o, path="scene", out=None, deep=0):
        out = {} if out is None else out
        for q in o.bl_rna.properties:
            k = q.identifier
            if k == "rna_type" or q.type == "COLLECTION":
                continue
            v = getattr(o, k)
            if q.type != "POINTER":
                out[f"{path}.{k}"] = (repr(tuple(v) if getattr(q, "is_array", False) else v), o.is_property_set(k))
            elif v is not None and not isinstance(v, bpy.types.ID) and deep < 3:
                self.settings(v, f"{path}.{k}", out, deep + 1)
            else:
                out[f"{path}.{k}"] = repr(v)
        return out

    def test_the_settings_of_the_scene(self):
        o, sc = curve("Antenna", WAVY), bpy.context.scene
        shot()
        im = sc.render.image_settings

        def as_new():
            pass

        def exr():
            im.file_format, im.color_mode, im.color_depth = "OPEN_EXR", "RGBA", "32"
            im.linear_colorspace_settings.name = "ACEScg"

        def film():
            im.media_type = "VIDEO"
        for start in (as_new, exr, film):
            start()
            for engine in ("cycles",):
                was = self.settings(sc)
                with tempfile.TemporaryDirectory() as d:
                    home, ops.WORKSPACE = ops.WORKSPACE, d
                    try:
                        X.op_exact_options({"id": "tip", "target": at(o, 6), "engine": engine, "samples": 1, "width": 80, "options": [{"name": "one", "move": MM}]})
                        X.op_exact_options({"show": [at(o, 6), at(o, 5)], "engine": engine, "samples": 1, "width": 80})
                    finally:
                        ops.WORKSPACE = home
                now = self.settings(sc)
                self.assertEqual({k: (was[k], now.get(k)) for k in was if was[k] != now.get(k)}, {}, (start.__name__, engine))


if __name__ == "__main__":
    unittest.main(argv=[__file__, *sys.argv[sys.argv.index("--") + 1:]] if "--" in sys.argv else [__file__])
