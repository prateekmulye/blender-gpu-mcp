"""Faults that damaged work: keys, render settings, export numbers and ocean time.

Each test repeats one reported fault inside Blender and checks the result a user would see.
Run with blender -b --factory-startup --python-exit-code 1 -P tests/faults_blender.py."""
# proof: in-blender
import json
import math
import os
import shutil
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import bpy
import mathutils
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
from gpu_mcp_bridge import ops, ops_anim as anim, ops_render as render, ops_vfx as vfx


def curves(o):
    return {(f.data_path, f.array_index): f for f in anim._fcurves(o)}


def key(f, frame):
    return next(k for k in f.keyframe_points if abs(k.co.x - frame) < 1e-4)


def handles(f):
    return [(tuple(k.co), k.interpolation, k.easing, k.handle_left_type, k.handle_right_type,
             tuple(k.handle_left), tuple(k.handle_right)) for k in f.keyframe_points]


class Kept(unittest.TestCase):
    """One change asked for, one change made. The artist's other choices stay, and the reply says from what to what."""

    def setUp(self):
        ops.op_reset_scene({})
        for n in ("Bell", "Pot"):
            ops.op_add_primitive({"kind": "cube", "name": n})
        ops.op_set_material({"name": "Bell", "material": "Bronze", "base_color": [0.6, 0.3, 0.1, 1], "metallic": 1, "roughness": 0.2})
        ops.op_set_camera({"location": [3, -9, 2], "target": [0, 1, 1], "lens_mm": 35})
        ops.op_set_world({"color": [0.9, 0.2, 0.1], "strength": 0.4})
        ops.op_set_timeline({"frame_start": 10, "frame_end": 90, "frame": 33})
        self.cam = bpy.context.scene.camera

    def seen(self):
        c, w = self.cam, bpy.context.scene.world.node_tree.nodes["Background"].inputs
        return {"place": tuple(c.location), "turn": tuple(c.rotation_euler), "lens": c.data.lens, "type": c.data.type, "ortho": c.data.ortho_scale,
                "clip": c.data.clip_end, "sky": tuple(w["Color"].default_value), "light": w["Strength"].default_value,
                "time": (bpy.context.scene.frame_start, bpy.context.scene.frame_end, bpy.context.scene.frame_current)}

    def only(self, op, args, *changed):
        was = self.seen()
        out = getattr(ops, op)(args)
        now = self.seen()
        self.assertEqual({k for k in was if was[k] != now[k]}, set(changed), (op, args))
        return out

    def look(self, name):
        m = bpy.data.objects[name].material_slots[0].material
        i = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED").inputs
        return m.name, [round(v, 3) for v in i["Base Color"].default_value], i["Metallic"].default_value, round(i["Roughness"].default_value, 3)

    def test_delete_says_what_went_and_what_sounds_like_it(self):
        ops.op_add_primitive({"kind": "cube", "name": "Bell.small"})
        bpy.data.objects["Pot"].parent = bpy.data.objects["Bell"]
        r = ops.op_delete({"name": "Bell"})
        self.assertEqual((r["name"], r["similar_names_left"], r["children_left"]), ("Bell", ["Bell.small"], ["Pot"]))
        self.assertIn("undo", r["undo"])

    def test_a_color_is_told_as_the_screen_shows_it(self):
        r = ops.op_set_material({"name": "Pot", "material": "Green", "base_color": [0, 0.4, 0, 1]})
        self.assertEqual(r["base_color_on_screen"], "#00aa00")

    def test_a_longer_lens_keeps_the_shot(self):
        r = self.only("op_set_camera", {"lens_mm": 65}, "lens")
        self.assertEqual(r["changed"], {"lens_mm": [35, 65]})
        r = self.only("op_set_camera", {"location": [0, -9, 2]}, "place")
        self.assertIn("still points", r["note"])
        self.only("op_set_camera", {"target": [0, 0, 5]}, "turn")
        self.only("op_set_camera", {"ortho_scale": 7}, "ortho")
        self.only("op_set_camera", {"projection": "orthographic"}, "type")
        with self.assertRaises(ops.OpError):
            ops.op_set_camera({})

    def test_a_camera_on_a_dolly_goes_where_it_is_told(self):
        dolly = bpy.data.objects.new("Dolly", None)
        bpy.context.scene.collection.objects.link(dolly)
        dolly.location, dolly.rotation_euler, dolly.scale = (1, 2, 3), (0, 0.2, 1), (2, 2, 2)
        self.cam.parent = dolly
        r = ops.op_set_camera({"location": [4, -4, 2], "target": [0, 0, 0]})
        bpy.context.view_layer.update()
        self.assertLess((self.cam.matrix_world.translation - mathutils.Vector((4, -4, 2))).length, 1e-4)
        self.assertLess((self.cam.matrix_world.to_3x3() @ mathutils.Vector((0, 0, -1))).angle(mathutils.Vector((-4, 4, -2))), 1e-3)
        self.assertNotIn("held", r)

    def test_sky_color_and_strength_are_separate(self):
        self.assertEqual(self.only("op_set_world", {"strength": 2}, "light")["changed"], {"strength": [0.4, 2]})
        self.only("op_set_world", {"color": [0, 0, 1]}, "sky")

    def test_the_playhead_stays_while_it_can(self):
        self.only("op_set_timeline", {"frame_end": 60}, "time")
        self.assertEqual(self.seen()["time"], (10, 60, 33))
        r = ops.op_set_timeline({"frame_start": 40})
        self.assertEqual(self.seen()["time"], (40, 60, 40))
        self.assertIn("33", r["note"])

    def test_a_bit_rougher_is_still_bronze(self):
        r = ops.op_set_material({"name": "Bell", "roughness": 0.5})
        self.assertEqual(self.look("Bell"), ("Bronze", [0.6, 0.3, 0.1, 1], 1, 0.5))
        self.assertEqual((r["applied"], r["changed"]), (["roughness"], {"roughness": [0.2, 0.5]}))

    def test_a_material_used_elsewhere_is_copied_first(self):
        ops.op_set_material({"name": "Pot", "material": "Bronze"})
        r = ops.op_set_material({"name": "Bell", "roughness": 0.7})
        self.assertEqual(self.look("Pot"), ("Bronze", [0.6, 0.3, 0.1, 1], 1, 0.2))
        self.assertEqual(self.look("Bell")[1:], ([0.6, 0.3, 0.1, 1], 1, 0.7))
        self.assertEqual(r["copied_from"], "Bronze")

    def test_a_glow_keeps_its_strength(self):
        ops.op_set_material({"name": "Bell", "emission_color": [1, 0, 0, 1], "emission_strength": 6})
        ops.op_set_material({"name": "Bell", "emission_color": [0, 1, 0, 1]})
        i = bpy.data.materials["Bronze"].node_tree.nodes["Principled BSDF"].inputs
        self.assertEqual(i["Emission Strength"].default_value, 6)

    def test_a_setting_that_does_not_show_is_said(self):
        tree = bpy.data.materials["Bronze"].node_tree
        noise = tree.nodes.new("ShaderNodeTexNoise")
        tree.links.new(noise.outputs[0], tree.nodes["Principled BSDF"].inputs["Roughness"])
        self.assertIn("Noise", ops.op_set_material({"name": "Bell", "roughness": 0.9})["held"])
        tree.nodes.remove(tree.nodes["Principled BSDF"])
        with self.assertRaisesRegex(ops.OpError, "without a Principled"):
            ops.op_set_material({"name": "Bell", "roughness": 0.9})

    def test_a_render_gives_back_the_settings_it_filled_in(self):
        sc = bpy.context.scene
        sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = 1998, 1080, 50
        sc.render.engine, sc.cycles.samples, sc.cycles.use_denoising = "CYCLES", 777, False
        sc.render.film_transparent = True
        read = lambda: (sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage, sc.cycles.samples,
                        sc.cycles.use_denoising, sc.render.film_transparent, sc.render.engine)
        with tempfile.TemporaryDirectory() as d, mock.patch.object(ops, "WORKSPACE", d):
            out = os.path.join(d, "a.png")
            ops.op_render({"output": out, "width": 32, "engine": "workbench"})
            self.assertEqual(read(), (1998, 1080, 50, 777, False, True, "CYCLES"))  # a test picture costs the artist nothing
            ops.op_render({"output": out, "width": 32, "engine": "workbench", "isolated": False})
            self.assertEqual(read(), (32, 17, 100, 777, False, True, "BLENDER_WORKBENCH"))  # what was given stays, in the shape of the scene
            sc.render.engine = "CYCLES"
            ops.op_render({"output": out, "width": 32, "height": 16, "samples": 1, "isolated": False})
            self.assertEqual(read(), (32, 16, 100, 1, False, True, "CYCLES"))

    def test_fog_keeps_its_box_and_where_the_artist_moved_it(self):
        ops.OPS["fog"]({"visibility_m": 80, "size": [9, 8, 3], "location": [1, 2, 0], "patchy": 0.6, "ground_layer_m": 2, "color": [0.5, 0.6, 0.7]})
        o = bpy.data.objects["Fog"]
        o.location.x = 5  # by hand
        out = ops.OPS["fog"]({"visibility_m": 30})
        made = json.loads(o["bgmcp_fog"])
        self.assertEqual(out["changed"], {"visibility_m": [80, 30]})
        self.assertEqual([round(v, 3) for v in o.location], [5, 2, 0])
        self.assertEqual([round(v, 2) for v in o.dimensions[:2]], [9, 8])
        self.assertEqual((made["patchy"], made["ground_layer_m"], made["made_with"]["color"]), (0.6, 2, [0.5, 0.6, 0.7]))
        with self.assertRaisesRegex(ops.OpError, "visibility_m"):
            ops.OPS["fog"]({"name": "Mist", "size": [1, 1, 1]})

    def test_a_soft_body_and_a_drawing_layer_keep_the_rest(self):
        ops.OPS["soft_body"]({"object": "Pot", "mass": 3, "stiffness": 0.8, "bend": 2, "goal": 0.4, "self_collision": True})
        ops.OPS["soft_body"]({"object": "Pot", "friction": 5})
        sb = bpy.data.objects["Pot"].soft_body
        self.assertEqual((sb.mass, round(sb.pull, 3), sb.bend, sb.use_goal, round(sb.goal_default, 3), sb.use_self_collision, sb.friction), (3, 0.8, 2, True, 0.4, True, 5))
        ops.OPS["soft_body"]({"object": "Pot", "goal": False})
        self.assertEqual((sb.use_goal, sb.mass), (False, 3))
        ops.OPS["gp_new"]({"name": "Ink"})
        ops.OPS["gp_layer"]({"object": "Ink", "layer": "Wash", "tint_color": [1, 0, 0], "tint_factor": 0.25, "opacity": 0.5})
        ops.OPS["gp_layer"]({"object": "Ink", "layer": "Wash", "tint_color": [0, 0, 1]})
        layer = bpy.data.objects["Ink"].data.layers["Wash"]
        self.assertEqual((tuple(layer.tint_color), layer.tint_factor, layer.opacity), ((0, 0, 1), 0.25, 0.5))
        ops.OPS["gp_layer"]({"object": "Ink", "layer": "Wash", "tint_factor": 0.75})
        self.assertEqual(layer.tint_factor, 0.75)

    def test_an_ocean_keeps_its_waves_and_its_timing(self):
        ops.OPS["ocean"]({"object": "Sea", "size": 60, "wind": 12, "choppiness": 0.3, "wave_scale": 2, "seed": 5, "resolution": 4, "frames": [20, 68], "speed": 0.5})
        m = bpy.data.objects["Sea"].modifiers["Ocean"]
        curve = lambda: [tuple(round(v, 4) for v in k.co) for k in ops._fcurves(m.id_data.animation_data)[0].keyframe_points]
        was = curve()
        ops.OPS["ocean"]({"object": "Sea", "foam": 0.2})
        self.assertEqual((m.spatial_size, m.wind_velocity, round(m.choppiness, 3), m.wave_scale, m.random_seed, m.resolution), (60, 12, 0.3, 2, 5, 4))
        self.assertEqual(curve(), was)
        ops.OPS["ocean"]({"object": "Sea", "speed": 1})
        self.assertEqual(curve(), [was[0], (68, round(was[1][1] * 2, 4))])


class Locked(unittest.TestCase):
    """An agent moved an object the artist had locked, and said it had not. Now nothing moves it until it is unlocked."""

    def setUp(self):
        ops.op_reset_scene({})
        ops.op_add_primitive({"kind": "cube", "name": "Statue", "location": [1, 2, 3]})
        self.o = bpy.data.objects["Statue"]
        self.o.lock_location = (True, True, False)

    def refused(self, op, args):
        o = self.o
        was = tuple(o.location), tuple(o.rotation_euler), tuple(o.scale)
        with self.assertRaisesRegex(ops.OpError, "locked in Blender"):
            ops.OPS[op](args)
        self.assertEqual((tuple(o.location), tuple(o.rotation_euler), tuple(o.scale)), was)

    def test_a_locked_object_stays_until_it_is_unlocked(self):
        self.refused("transform", {"name": "Statue", "location": [5, 2, 3]})
        self.refused("transform", {"name": "Statue", "move_by": [0, 1, 0], "rotation_deg": [0, 0, 20]})
        self.refused("keyframe", {"name": "Statue", "frame": 5, "location": [5, 2, 3]})
        self.refused("set_props", {"target": "objects/Statue", "props": {"location": [5, 2, 3]}})
        self.refused("animate", {"target": "objects/Statue", "prop": "location", "keys": [[1, [1, 2, 3]], [9, [4, 2, 3]]]})
        self.refused("animate", {"target": "objects/Statue", "prop": "location", "index": 0, "keys": [[1, 1], [9, 4]]})
        self.assertIsNone(self.o.animation_data)
        ops.OPS["animate"]({"target": "objects/Statue", "prop": "location", "index": 2, "keys": [[1, 3], [9, 4]]})
        self.o.animation_data_clear()
        ops.OPS["transform"]({"name": "Statue", "location": [1, 2, 7], "scale": [2, 2, 2]})  # height and size are free
        self.assertEqual(tuple(self.o.location), (1, 2, 7))
        ops.OPS["set_props"]({"target": "objects/Statue", "props": {"lock_location": [False, False, False]}})
        ops.OPS["transform"]({"name": "Statue", "location": [5, 2, 3]})
        self.assertEqual(tuple(self.o.location), (5, 2, 3))

    def test_the_list_says_what_is_locked(self):
        self.o.lock_scale = (True, True, True)
        ops.op_add_primitive({"kind": "cube", "name": "Free"})
        rows = {r["name"]: r.get("locked") for r in ops.op_list_objects({})["objects"]}
        self.assertEqual(rows, {"Statue": ["location x", "location y", "scale"], "Free": None})

    def test_a_locked_camera_can_still_change_its_lens(self):
        ops.op_set_camera({"location": [3, -9, 2]})
        cam = bpy.context.scene.camera
        cam.lock_location = cam.lock_rotation = (True, True, True)
        with self.assertRaisesRegex(ops.OpError, "locked in Blender"):
            ops.op_set_camera({"location": [0, -9, 2], "lens_mm": 85})
        self.assertEqual((tuple(cam.location), cam.data.lens), ((3, -9, 2), 50))
        ops.op_set_camera({"lens_mm": 85})
        self.assertEqual((tuple(cam.location), cam.data.lens), ((3, -9, 2), 85))


class Places(unittest.TestCase):
    """An agent asked for a height 15 times and never got it: the object had a scaled, turned parent."""

    def setUp(self):
        ops.op_reset_scene({})
        ops.op_add_primitive({"kind": "cube", "name": "Boat", "location": [3, 1, 2]})
        ops.op_add_primitive({"kind": "cube", "name": "Lamp", "size": 0.4})
        self.boat, self.lamp = bpy.data.objects["Boat"], bpy.data.objects["Lamp"]
        self.boat.rotation_euler, self.boat.scale = (0.3, -0.2, 1.1), (0.5, 2, 3)
        self.lamp.parent = self.boat
        self.lamp.location, self.lamp.rotation_euler = (0.2, -0.1, 0.9), (0.1, 0.4, 0)
        self.lamp.scale = (1, 0.5, 2)

    def lowest(self, name="Lamp"):
        bpy.context.view_layer.update()
        ev = bpy.data.objects[name].evaluated_get(bpy.context.evaluated_depsgraph_get())
        return min((ev.matrix_world @ v.co).z for v in ev.data.vertices)

    def world(self):
        bpy.context.view_layer.update()
        return self.lamp.matrix_world.translation.copy()

    def test_one_call_puts_it_at_the_height_asked_for(self):
        was, shape = self.world(), (tuple(self.lamp.rotation_euler), tuple(self.lamp.scale))
        r = ops.op_transform({"name": "Lamp", "bottom": 5})
        self.assertAlmostEqual(self.lowest(), 5, places=3)
        self.assertAlmostEqual(r["bottom"], 5, places=3)
        self.assertLess((self.world() - was).xy.length, 1e-4)
        self.assertEqual((tuple(self.lamp.rotation_euler), tuple(self.lamp.scale)), shape)
        self.assertEqual(r["parent"], "Boat")
        self.assertLess((mathutils.Vector(r["world_location"]) - self.world()).length, 1e-5)

    def test_move_by_is_in_the_world(self):
        was = self.world()
        ops.op_transform({"name": "Lamp", "move_by": [1, 0, -2]})
        self.assertLess((self.world() - was - mathutils.Vector((1, 0, -2))).length, 1e-4)
        ops.op_transform({"name": "Boat", "move_by": [0, 0, 1]})
        self.assertLess((self.world() - was - mathutils.Vector((1, 0, -1))).length, 1e-4)

    def test_a_hidden_object_is_measured_where_it_is(self):
        """Blender does not refresh what is hidden, nor place it when a file is opened: heights were off by the whole distance."""
        ops.op_add_primitive({"kind": "cube", "name": "Far", "location": [0, 0, -500]})
        for name in ("Lamp", "Far"):
            bpy.data.objects[name].hide_viewport = True
        self.lamp.hide_viewport = False
        true = (self.lowest(), self.world())
        self.lamp.hide_viewport = True
        with tempfile.TemporaryDirectory() as d:
            bpy.ops.wm.save_as_mainfile(filepath=d + "/hidden.blend", copy=True)
            bpy.ops.wm.open_mainfile(filepath=d + "/hidden.blend")
            self.boat, self.lamp = bpy.data.objects["Boat"], bpy.data.objects["Lamp"]
        rows = {o["name"]: o for o in ops.op_list_objects({})["objects"]}
        self.assertAlmostEqual(rows["Far"]["bottom"], -500.5, places=3)
        self.assertLess((mathutils.Vector(rows["Lamp"]["world_location"]) - true[1]).length, 1e-4)
        r = ops.op_transform({"name": "Lamp", "bottom": 5})
        self.assertNotIn("held", r)
        self.assertAlmostEqual(r["bottom"], 5, places=3)
        self.assertTrue(self.lamp.hide_viewport)
        self.lamp.hide_viewport = False
        self.assertAlmostEqual(self.lowest(), 5, places=3)

    def test_a_move_says_which_way_it_went_in_the_picture(self):
        """An agent moved a thing right and told the artist left: the camera looked from behind."""
        ops.op_set_camera({"location": [3, 12, 2], "target": [3, 1, 2]})  # from behind: the world's +x is left
        self.assertEqual(ops.op_transform({"name": "Boat", "move_by": [0.1, 0, 0]})["moved_in_picture"], "0.1 m left")
        self.assertEqual(ops.op_transform({"name": "Boat", "move_by": [0, 0.5, 0]})["moved_in_picture"], "0.5 m toward the camera")
        self.assertEqual(ops.op_transform({"name": "Boat", "move_by": [0, 0, -1]})["moved_in_picture"], "1 m down")
        self.assertEqual(ops.op_transform({"name": "Lamp", "move_by": [-0.2, 0, 0]})["moved_in_picture"], "0.2 m right")  # inside a turned, scaled parent
        self.assertNotIn("moved_in_picture", ops.op_transform({"name": "Boat", "rotation_deg": [0, 0, 5]}))

    def test_a_held_object_says_what_holds_it(self):
        self.lamp.parent = None
        c = self.lamp.constraints.new("COPY_LOCATION")
        c.name, c.target = "Glue", self.boat
        self.assertIn("Glue", ops.op_transform({"name": "Lamp", "move_by": [0, 0, 1]})["held"])
        self.assertNotIn("held", ops.op_transform({"name": "Boat", "move_by": [0, 0, 1]}))

    def test_the_reply_warns_about_the_mesh_and_the_keys(self):
        self.assertIn("rewritten", ops.op_transform({"name": "Boat", "apply": True})["applied"])
        self.assertNotIn("applied", ops.op_transform({"name": "Boat", "apply": True}))
        ops.OPS["keyframe"]({"name": "Boat", "frame": 1, "location": [0, 0, 0]})
        self.assertIn("edit_keys", ops.op_transform({"name": "Boat", "move_by": [1, 0, 0]})["keyed"])

    def test_unclear_moves_are_refused(self):
        was = tuple(self.lamp.location)
        for bad in ({"bottom": 1, "on": "ground"}, {"location": [0, 0, 0], "move_by": [0, 0, 1]}):
            with self.assertRaises(ops.OpError):
                ops.op_transform({"name": "Lamp", **bad})
        ops.OPS["add_light"]({"name": "Sun", "kind": "sun"})
        with self.assertRaisesRegex(ops.OpError, "no bottom"):
            ops.op_transform({"name": "Sun", "bottom": 0, "location": [9, 9, 9]})
        self.assertNotEqual(tuple(bpy.data.objects["Sun"].location), (9, 9, 9))
        self.assertEqual(tuple(self.lamp.location), was)

    def test_the_list_gives_world_numbers_and_finds_names(self):
        rows = ops.op_list_objects({"name": "lam"})["objects"]
        self.assertEqual([o["name"] for o in rows], ["Lamp"])
        bpy.context.view_layer.update()
        ev = self.lamp.evaluated_get(bpy.context.evaluated_depsgraph_get())
        pts = np.array([ev.matrix_world @ v.co for v in ev.data.vertices])
        row = ops.op_list_objects({"name": "lam"})["objects"][0]
        self.assertLess(np.abs(np.ptp(pts, axis=0) - row["world_size"]).max(), 1e-4)
        self.assertLess((mathutils.Vector(row["world_location"]) - self.world()).length, 1e-5)
        self.assertEqual(row["parent"], "Boat")

    def test_moves_without_a_refresh_end_up_the_same(self):
        """The quick way for lone meshes gives the numbers Blender itself gives after a full refresh."""
        r = ops.op_transform({"name": "Boat", "location": [1, 2, 3], "rotation_deg": [20, 30, 40], "scale": [1, 2, 0.5]})
        self.assertAlmostEqual(r["bottom"], self.lowest("Boat"), places=5)
        ops.op_add_primitive({"kind": "cube", "name": "Lid", "size": 0.2, "on": "Boat"})
        bpy.context.view_layer.update()
        self.assertGreater(self.lowest("Lid"), self.lowest("Boat"))


class Faults(unittest.TestCase):
    def setUp(self):
        ops.op_reset_scene({})
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        ops.WORKSPACE = str(Path(folder.name).resolve())
        self.ws = Path(ops.WORKSPACE)

    # ------------------------------------------------- R02: keys stay where they were put

    def walker(self):
        anim.op_armature_new({"name": "Dog", "bones": [
            {"name": "root", "head": [0, 0, 0], "tail": [0, 1, 0]},
            {"name": "tail", "head": [0, 1, 0], "tail": [0, 2, 0], "parent": "root"}]})
        anim.op_pose_keys({"armature": "Dog", "interpolation": "LINEAR", "keys": [
            {"frame": 1, "bones": {"root": {"location": [0, 0, 0]}}},
            {"frame": 49, "bones": {"root": {"location": [0, 4, 0]}}}]})
        return bpy.data.objects["Dog"]

    def at(self, rig, bone, frame):
        bpy.context.scene.frame_set(frame)
        return rig.evaluated_get(bpy.context.evaluated_depsgraph_get()).pose.bones[bone]

    def test_looping_the_tail_leaves_the_walk_alone(self):
        rig = self.walker()
        root = 'pose.bones["root"].location'
        before = handles(curves(rig)[(root, 1)])
        wag = {"armature": "Dog", "interpolation": "SINE", "easing": "EASE_IN_OUT", "cycle": True, "keys": [
            {"frame": 1, "bones": {"tail": {"rotation_deg": [0, 0, -20]}}},
            {"frame": 7, "bones": {"tail": {"rotation_deg": [0, 0, 20]}}},
            {"frame": 13, "bones": {"tail": {"rotation_deg": [0, 0, -20]}}}]}
        anim.op_pose_keys(wag)
        anim.op_pose_keys(wag)  # asking twice must not loop twice
        path = str(self.ws / "dog.blend")
        for reopened in (False, True):
            if reopened:
                bpy.ops.wm.save_as_mainfile(filepath=path)
                bpy.ops.wm.open_mainfile(filepath=path)
                rig = bpy.data.objects["Dog"]
            self.assertAlmostEqual(self.at(rig, "root", 61).location.y, 4.0, places=5)
            self.assertAlmostEqual(self.at(rig, "root", 25).location.y, 2.0, places=5)
            fcs = curves(rig)
            self.assertEqual(handles(fcs[(root, 1)]), before)
            self.assertEqual([m.type for m in fcs[(root, 1)].modifiers], [])
            wagging = fcs[('pose.bones["tail"].rotation_euler', 2)]
            self.assertEqual([m.type for m in wagging.modifiers], ["CYCLES"])
            self.assertAlmostEqual(math.degrees(self.at(rig, "tail", 19).rotation_euler.z), 20, places=3)

    def test_each_curve_is_styled_only_at_its_own_keys(self):
        rig = self.walker()
        anim.op_pose_keys({"armature": "Dog", "interpolation": "CONSTANT", "keys": [
            {"frame": 49, "bones": {"tail": {"rotation_deg": [0, 0, 5]}}},
            {"frame": 60, "bones": {"root": {"location": [0, 5, 0]}}}]})
        root = curves(rig)[('pose.bones["root"].location', 1)]
        self.assertEqual([key(root, f).interpolation for f in (1, 49, 60)], ["LINEAR", "LINEAR", "CONSTANT"])

    def test_a_key_without_values_holds_the_pose(self):
        bpy.ops.mesh.primitive_cube_add(location=(1, 2, 3))
        o = bpy.context.object
        got = ops.op_keyframe({"name": o.name, "frame": 5})
        self.assertEqual(got["keyed"], ["location", "rotation_deg", "scale"])
        self.assertIn("pose it has now", got["pose"])
        bpy.ops.mesh.primitive_cube_add()
        o = bpy.context.object
        ops.op_keyframe({"name": o.name, "frame": 1, "location": [4, 0, 0]})
        bpy.context.scene.frame_set(1)
        got = ops.op_keyframe({"name": o.name, "frame": 9})  # only what moves already
        self.assertEqual((got["keyed"], got["other_keys"]), (["location"], [1.0]))
        bpy.context.scene.frame_set(9)
        self.assertEqual(tuple(o.location), (4, 0, 0))

    def test_keying_a_size_leaves_the_path_alone(self):
        ops.op_add_primitive({"kind": "cube", "name": "Box"})
        ops.op_keyframe({"name": "Box", "frame": 1, "location": [0, 0, 0], "interpolation": "BEZIER"})
        ops.op_keyframe({"name": "Box", "frame": 20, "location": [4, 0, 0], "interpolation": "BEZIER"})
        o = bpy.data.objects["Box"]
        before = handles(curves(o)[("location", 0)])
        ops.op_keyframe({"name": "Box", "frame": 1, "scale": [2, 2, 2], "interpolation": "CONSTANT"})
        self.assertEqual(handles(curves(o)[("location", 0)]), before)
        self.assertEqual(key(curves(o)[("scale", 0)], 1).interpolation, "CONSTANT")

    # ------------------------------------------------- R03: a render never damages the scene

    def shot(self, camera=True):
        ops.op_add_primitive({"kind": "cube", "name": "Box"})
        sc = bpy.context.scene
        if camera:
            ops.op_set_camera({})
        r = sc.render
        r.engine = ops._eevee_id()
        r.resolution_x, r.resolution_y, r.resolution_percentage = 1920, 1080, 50
        r.fps, r.fps_base, sc.frame_start, sc.frame_end = 30, 1.001, 5, 90
        r.filepath = "//mine/"
        ops._render_format(r.image_settings, "OPEN_EXR")
        r.image_settings.color_mode, r.image_settings.color_depth = "RGBA", "32"
        r.film_transparent = True
        sc.view_settings.view_transform = "Standard"
        sc.eevee.taa_render_samples = 17
        sc.cycles.samples, sc.cycles.use_denoising = 33, False
        bpy.context.view_layer.use_pass_z = False
        sc.world.mist_settings.depth = 12
        sc.frame_set(8)
        return self.state()

    def state(self):
        sc = bpy.context.scene
        r, c, vl = sc.render, sc.cycles, bpy.context.view_layer
        return {"engine": r.engine, "size": (r.resolution_x, r.resolution_y, r.resolution_percentage),
                "fps": (r.fps, round(r.fps_base, 6)), "frames": (sc.frame_start, sc.frame_end, sc.frame_step, sc.frame_current),
                "path": r.filepath, "ext": r.use_file_extension,
                "format": (r.image_settings.media_type, r.image_settings.file_format, r.image_settings.color_mode, r.image_settings.color_depth),
                "film": r.film_transparent, "view": sc.view_settings.view_transform, "eevee": sc.eevee.taa_render_samples,
                "cycles": (c.device, c.samples, c.use_adaptive_sampling, c.use_denoising),
                "video": (r.ffmpeg.format, r.ffmpeg.codec, r.ffmpeg.audio_codec, r.ffmpeg.constant_rate_factor),
                "passes": (vl.use_pass_z, vl.use_pass_mist), "mist": sc.world.mist_settings.depth,
                "camera": sc.camera.name if sc.camera else None, "objects": sorted(o.name for o in bpy.data.objects),
                "cameras": sorted(x.name for x in bpy.data.cameras)}

    def calls(self, **more):
        base = {"engine": "cycles", "device": "cpu", "samples": 1, "width": 32, "height": 18, "denoise": False, **more}
        return {
            "still.png": (ops.op_render, {**base, "output": str(self.ws / "still.png"), "look": "filmic"}),
            "clip.mp4": (render.op_render_animation, {**base, "video": str(self.ws / "clip.mp4"), "start": 1, "end": 2, "fps": 24}),
            "seq_0001.png": (render.op_render_animation, {**base, "frames": str(self.ws / "seq_"), "start": 1, "end": 2}),
            "p.exr": (render.op_render_passes, {**base, "output": str(self.ws / "p.exr"), "passes": ["z", "mist"], "mist_depth": 40}),
        }

    def test_a_missing_gpu_changes_nothing(self):
        before = self.shot()
        for name, (op, args) in self.calls(device="gpu").items():
            (self.ws / name).write_bytes(b"mine")
            with self.subTest(name), mock.patch.object(ops, "setup_device", side_effect=ops.OpError("no supported GPU found")):
                with self.assertRaisesRegex(ops.OpError, "no supported GPU"):
                    op(args)
                self.assertEqual(self.state(), before)
                self.assertEqual((self.ws / name).read_bytes(), b"mine")

    def test_a_render_that_fails_half_way_puts_everything_back(self):
        for camera in (True, False):
            before = self.shot(camera)

            def lose_the_disk(*_):
                # By now every setting has changed. Take the folder away, so Blender itself fails to write.
                for d in self.ws.glob(".bgmcp-render-*"):
                    if d.is_dir():
                        shutil.rmtree(d)
                        d.write_bytes(b"")

            bpy.app.handlers.render_pre.append(lose_the_disk)
            for name, (op, args) in self.calls().items():
                (self.ws / name).write_bytes(b"mine")
                with self.subTest(name, camera=camera):
                    with self.assertRaises((ops.OpError, RuntimeError)):
                        op(args)
                    self.assertEqual(self.state(), before)
                    self.assertEqual((self.ws / name).read_bytes(), b"mine")
            bpy.app.handlers.render_pre.remove(lose_the_disk)
            self.assertEqual(sorted(p.name for p in self.ws.iterdir() if p.is_file() and not p.name.startswith(".")), ["clip.mp4", "p.exr", "seq_0001.png", "still.png"])
            path = str(self.ws / "keep" / "scene.blend")
            Path(path).parent.mkdir(exist_ok=True)
            bpy.ops.wm.save_as_mainfile(filepath=path)
            bpy.ops.wm.open_mainfile(filepath=path)
            self.assertEqual(self.state(), before)
            ops.op_reset_scene({})

    def test_an_isolated_render_writes_the_file_and_changes_nothing(self):
        before = self.shot(camera=False)
        for name, (op, args) in self.calls(isolated=True).items():
            with self.subTest(name):
                op(args)
                self.assertGreater((self.ws / name).stat().st_size, 50)
                self.assertEqual(self.state(), before)

    def test_a_normal_render_leaves_the_artists_settings(self):
        self.shot(camera=False)
        before = self.state()
        out = ops.op_render(self.calls()["still.png"][1])
        self.assertTrue(out["scene_changed"])  # the scene had no camera, and now it has one
        self.assertEqual(bpy.context.scene.camera.name, "Camera")
        bpy.data.cameras.remove(bpy.data.cameras["Camera"], do_unlink=True)
        self.assertEqual(self.state(), before)
        self.assertIn("a movie, uses " + before["view"], out["look_note"])
        self.shot()
        before = self.state()
        for name, (op, args) in self.calls().items():
            with self.subTest(name):
                self.assertNotIn("scene_changed", op(args))
                self.assertEqual(self.state(), before)

    def test_isolated_false_keeps_what_was_given(self):
        self.shot(camera=False)
        out = ops.op_render(self.calls(isolated=False)["still.png"][1])
        sc = bpy.context.scene
        self.assertEqual((sc.render.engine, sc.render.resolution_x, sc.cycles.samples, sc.camera.name), ("CYCLES", 32, 1, "Camera"))
        self.assertEqual(sc.render.filepath, str(self.ws / "still.png"))
        self.assertTrue(out["scene_changed"])
        self.assertNotIn("scene_changed", ops.op_render(self.calls(isolated=False)["still.png"][1]))

    # ------------------------------------------------- R04: export numbers describe the file

    def measured(self, path):
        """An independent GLB reader: every corner of every drawn triangle, in world space."""
        raw = Path(path).read_bytes()
        n = struct.unpack_from("<I", raw, 12)[0]
        doc, blob = json.loads(raw[20:20 + n]), raw[28 + n:]
        points, triangles, drawn = [], 0, 0

        def read(i):
            a, kinds = doc["accessors"][i], {5126: "f4", 5125: "u4", 5123: "u2", 5121: "u1"}
            v = doc["bufferViews"][a["bufferView"]]
            width = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}[a["type"]]
            start = v.get("byteOffset", 0) + a.get("byteOffset", 0)
            return np.frombuffer(blob, "<" + kinds[a["componentType"]], a["count"] * width, start).reshape(-1, width)

        def walk(i, parent):
            nonlocal triangles, drawn
            node = doc["nodes"][i]
            q = node.get("rotation", [0, 0, 0, 1])
            local = mathutils.Matrix.LocRotScale(node.get("translation", [0, 0, 0]), mathutils.Quaternion((q[3], *q[:3])), node.get("scale", [1, 1, 1]))
            world = parent @ local
            if "mesh" in node:
                drawn += 1
                for p in doc["meshes"][node["mesh"]]["primitives"]:
                    used = read(p["indices"]).ravel()
                    triangles += len(used) // 3
                    points.extend(tuple(world @ mathutils.Vector(map(float, v))) for v in read(p["attributes"]["POSITION"])[used])
            for c in node.get("children", []):
                walk(c, world)

        for i in doc["scenes"][doc.get("scene", 0)]["nodes"]:
            walk(i, mathutils.Matrix())
        return {"min": [min(p[i] for p in points) for i in range(3)], "max": [max(p[i] for p in points) for i in range(3)],
                "triangles": triangles, "occurrences": drawn}

    def agree(self, stats, truth):
        for a, b in zip(stats["bounds_min"] + stats["bounds_max"], truth["min"] + truth["max"]):
            self.assertAlmostEqual(a, b, places=4)
        self.assertEqual((stats["triangles"], stats["occurrences"]), (truth["triangles"], truth["occurrences"]))

    def kit(self):
        ops.op_add_primitive({"kind": "cube", "name": "Box", "size": 2})
        box = bpy.data.objects["Box"]
        kit = bpy.data.collections.new("Kit")
        for c in list(box.users_collection):
            c.objects.unlink(box)
        kit.objects.link(box)
        box.location = (0, 0, 0)
        return kit

    def place(self, kit, name, **at):
        e = bpy.data.objects.new(name, None)
        e.instance_type, e.instance_collection = "COLLECTION", kit
        for k, v in at.items():
            setattr(e, k, v)
        bpy.context.scene.collection.objects.link(e)
        return e

    def test_three_copies_are_counted_and_measured(self):
        kit = self.kit()
        for i in range(3):
            self.place(kit, f"Copy{i}", location=(10 * i, 0, 0))
        bpy.context.view_layer.update()
        out = str(self.ws / "three.glb")
        stats = ops.op_export_gltf({"output": out})["stats"]
        self.agree(stats, self.measured(out))
        self.assertEqual([stats["bounds_min"][0], stats["bounds_max"][0]], [-1, 21])
        self.assertEqual((stats["occurrences"], stats["triangles"], stats["meshes"]), (3, 36, 1))
        self.assertEqual(stats["vertices"], 3 * stats["unique_vertices"])
        self.assertGreater(stats["vertices"], 0)
        self.assertEqual(stats["objects"], ["Copy0", "Copy1", "Copy2"])
        one = ops.op_export_gltf({"output": out, "objects": ["Copy1"]})["stats"]
        self.agree(one, self.measured(out))
        self.assertEqual([one["bounds_min"][0], one["bounds_max"][0]], [9, 11])

    def test_nested_and_mirrored_copies_are_measured(self):
        kit = self.kit()
        bpy.data.objects["Box"].location = (1.5, 0, 0)
        inner = bpy.data.collections.new("Inner")
        e = self.place(kit, "In", location=(0, 3, 0), rotation_euler=(0.3, 0.2, 0.7), scale=(1, 2, 0.5))
        bpy.context.scene.collection.objects.unlink(e)
        inner.objects.link(e)
        parent = self.place(inner, "Out", location=(5, 0, 1), scale=(-2, 1, 1), rotation_euler=(0, 0.4, 0))
        self.place(kit, "Child", location=(0, 0, 4), scale=(1, -1, 1)).parent = parent
        bpy.context.view_layer.update()
        out = str(self.ws / "nested.glb")
        stats = ops.op_export_gltf({"output": out})["stats"]
        self.agree(stats, self.measured(out))
        self.assertEqual(stats["occurrences"], 2)

    def test_a_posed_character_is_measured_as_posed(self):
        anim.op_armature_new({"name": "Rig", "bones": [
            {"name": "low", "head": [0, 0, 0], "tail": [0, 0, 1]},
            {"name": "high", "head": [0, 0, 1], "tail": [0, 0, 2], "parent": "low"}]})
        ops.op_add_primitive({"kind": "cube", "name": "Skin", "scale": [0.2, 0.2, 2]})
        o = bpy.data.objects["Skin"]
        o.location = (0, 0, 1)
        bpy.context.view_layer.update()
        o.data.transform(o.matrix_world)
        o.matrix_world = mathutils.Matrix()
        o.vertex_groups.new(name="low").add([v.index for v in o.data.vertices if v.co.z < 1], 1, "REPLACE")
        o.vertex_groups.new(name="high").add([v.index for v in o.data.vertices if v.co.z >= 1], 1, "REPLACE")
        o.modifiers.new("Rig", "ARMATURE").object = bpy.data.objects["Rig"]
        o.parent = bpy.data.objects["Rig"]
        pb = bpy.data.objects["Rig"].pose.bones["high"]
        pb.rotation_mode, pb.rotation_euler = "XYZ", (0, 0, math.radians(90))
        ops.op_add_primitive({"kind": "cube", "name": "Stone", "location": [-5, 0, 0]})
        bpy.context.view_layer.update()
        out = str(self.ws / "posed.glb")
        stats = ops.op_export_gltf({"output": out, "animations": False})["stats"]
        # The bone turns the top of the box about its head at (0, 0, 1): +Z goes to one side.
        ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
        pts = [ev.matrix_world @ v.co for v in ev.data.vertices]
        self.assertLess(max(p.z for p in pts), 1.2)
        self.assertAlmostEqual(stats["bounds_max"][1], max(p.z for p in pts), places=4)
        self.assertAlmostEqual(stats["bounds_max"][0], max(p.x for p in pts), places=4)
        self.assertAlmostEqual(stats["bounds_min"][0], -5.5, places=4)
        self.assertEqual(stats["skinned"], {"occurrences": 1, "bounds": "pose at frame 1"})
        self.assertEqual((stats["occurrences"], stats["triangles"]), (2, 24))

    # ------------------------------------------------- R06: the sea keeps real time

    def test_the_sea_moves_in_seconds_at_every_frame_rate(self):
        sc = bpy.context.scene
        for fps, base, start in ((24, 1.0, 1), (30, 1.0, 1), (30000 / 1001, None, 1), (25, 1.0, 1001)):
            ops.op_reset_scene({})
            sc = bpy.context.scene
            sc.render.fps, sc.render.fps_base = (30, 1.001) if base is None else (int(fps), base)
            sc.frame_start, sc.frame_end = start, start + 100
            vfx.op_ocean({"object": "Sea", "resolution": 4, "speed": 1.0})
            m = next(x for x in bpy.data.objects["Sea"].modifiers if x.type == "OCEAN")

            def t(frame):
                sc.frame_set(frame)
                return bpy.data.objects["Sea"].evaluated_get(bpy.context.evaluated_depsgraph_get()).modifiers[m.name].time

            with self.subTest(fps=fps, start=start):
                self.assertAlmostEqual(t(start), 0.0, places=5)
                self.assertAlmostEqual(t(start + 30) - t(start), 30 / fps, places=4)


class Paint(unittest.TestCase):
    """Painting one thing must not repaint another without saying so."""

    def setUp(self):
        ops.op_reset_scene({})
        for n in ("A", "Alone"):
            ops.op_add_primitive({"kind": "cube", "name": n})
        a = bpy.data.objects["A"]
        for n in ("B", "C"):
            bpy.context.scene.collection.objects.link(bpy.data.objects.new(n, a.data))
        ops.op_set_material({"name": "A", "material": "Old", "base_color": [0, 0, 1, 1], "metallic": 1, "shared": True})

    def paint(self):
        return {n: bpy.data.objects[n].material_slots[0].material.name for n in "ABC"}

    def test_objects_that_share_a_mesh_keep_their_paint(self):
        self.assertEqual(self.paint(), {"A": "Old", "B": "Old", "C": "Old"})
        got = ops.op_set_material({"name": "B", "material": "Red", "base_color": [1, 0, 0, 1]})
        self.assertEqual(self.paint(), {"A": "Old", "B": "Red", "C": "Old"})
        self.assertNotIn("also_changed", got)
        self.assertEqual(bpy.data.objects["A"].data, bpy.data.objects["B"].data)
        ops.op_set_material({"name": "B", "material": "Green"})  # its own slot is used again
        self.assertEqual(self.paint(), {"A": "Old", "B": "Green", "C": "Old"})

    def test_painting_a_shared_mesh_on_purpose_names_everything(self):
        got = ops.op_set_material({"name": "A", "material": "All", "shared": True})
        self.assertEqual(self.paint(), {"A": "All", "B": "All", "C": "All"})
        self.assertEqual(got["also_changed"], ["B", "C"])

    def test_a_shared_mesh_without_any_paint(self):
        bpy.data.objects["A"].data.materials.clear()
        ops.op_set_material({"name": "B", "material": "Red"})
        self.assertIsNone(bpy.data.objects["A"].material_slots[0].material)
        self.assertEqual(bpy.data.objects["B"].material_slots[0].material.name, "Red")

    def test_reusing_a_material_keeps_its_look(self):
        got = ops.op_set_material({"name": "Alone", "material": "Old"})
        inputs = bpy.data.materials["Old"].node_tree.nodes["Principled BSDF"].inputs
        self.assertEqual(tuple(inputs["Base Color"].default_value), (0, 0, 1, 1))
        self.assertEqual(inputs["Metallic"].default_value, 1)
        self.assertNotIn("also_changed", got)
        got = ops.op_set_material({"name": "Alone", "material": "Old", "roughness": 0.1})
        self.assertEqual(got["also_changed"], ["A", "B", "C"])
        self.assertEqual(tuple(inputs["Base Color"].default_value), (0, 0, 1, 1))

    def test_a_refused_call_changes_nothing(self):
        with self.assertRaises(ops.OpError):
            ops.op_set_material({"name": "Alone", "material": "New", "base_color": [1, 0, 0, 1], "sheen": 9})
        self.assertIsNone(bpy.data.materials.get("New"))


class Copies(unittest.TestCase):
    """A copy is the thing itself again, not a look-alike, and leaves the original and the artist's selection alone."""

    def setUp(self):
        ops.op_reset_scene({})
        self.crate = bpy.data.objects[ops.op_add_primitive({"kind": "cube", "name": "Crate", "location": [1, 2, 0.5]})["name"]]
        ops.op_add_primitive({"kind": "cylinder", "name": "Lid", "location": [1, 2, 1.1], "size": 0.2})
        self.lid = bpy.data.objects["Lid"]
        bpy.context.view_layer.update()
        self.lid.parent, self.lid.matrix_parent_inverse = self.crate, self.crate.matrix_world.inverted()
        ops.op_set_material({"name": "Crate", "material": "Wood", "base_color": [0.4, 0.2, 0.1, 1]})
        self.crate.data.vertices[0].co.x -= 0.3  # a hand edit, which a new cube would not have
        self.crate.modifiers.new("Bevel", "BEVEL").width = 0.07

    def copy(self, **more):
        return ops.op_add_primitive({"kind": "copy", "of": "Crate", "name": "Crate 2", **more})

    def test_it_has_the_edits_the_paint_and_the_parts(self):
        got = self.copy(location=[4, 2, 0.5])
        new = bpy.data.objects["Crate 2"]
        self.assertEqual([tuple(v.co) for v in new.data.vertices], [tuple(v.co) for v in self.crate.data.vertices])
        self.assertEqual((new.modifiers[0].width, new.material_slots[0].material.name), (self.crate.modifiers[0].width, "Wood"))
        self.assertEqual((got["copy_of"], got["with_parts"], len(new.children)), ("Crate", 1, 1))
        bpy.context.view_layer.update()
        self.assertAlmostEqual((new.children[0].matrix_world.translation - self.lid.matrix_world.translation - mathutils.Vector((3, 0, 0))).length, 0, places=5)
        self.assertEqual(tuple(self.crate.location), (1, 2, 0.5))

    def test_changing_the_copy_leaves_the_original(self):
        self.copy(location=[4, 2, 0.5])
        before = [tuple(v.co) for v in self.crate.data.vertices]
        bpy.data.objects["Crate 2"].data.vertices[3].co.z += 1
        self.assertEqual([tuple(v.co) for v in self.crate.data.vertices], before)

    def test_an_animated_copy_moves_at_its_own_place(self):
        for frame, x in ((1, 1), (20, 3)):
            ops.OPS["keyframe"]({"name": "Crate", "frame": frame, "location": [x, 2, 0.5]})
        bpy.context.scene.frame_set(1)
        self.copy(location=[1, 7, 0.5])
        bpy.context.scene.frame_set(20)
        self.assertAlmostEqual((bpy.data.objects["Crate 2"].location - mathutils.Vector((3, 7, 0.5))).length, 0, places=4)
        self.assertAlmostEqual((self.crate.location - mathutils.Vector((3, 2, 0.5))).length, 0, places=4)

    def test_hidden_locked_from_selecting_and_selection(self):
        ops.op_add_primitive({"kind": "cube", "name": "Mine"})
        ops._select_only([bpy.data.objects["Mine"]])
        self.crate.hide_render, self.crate.hide_select = True, True
        self.crate.hide_set(True)
        self.assertIn("hidden", self.copy(location=[4, 2, 0.5])["shown"])
        new = bpy.data.objects["Crate 2"]
        self.assertEqual((self.crate.hide_get(), self.crate.hide_select, self.crate.hide_render), (True, True, True))
        self.assertEqual((new.hide_get(), new.hide_render, new.hide_select), (False, False, False))
        self.assertEqual([o.name for o in bpy.context.view_layer.objects if o.select_get()], ["Mine"])

    def test_what_cannot_be_copied_changes_nothing(self):
        names = {o.name for o in bpy.data.objects}
        for bad in ({"of": "Nobody"}, {"size": 2}, {"on": "Nobody"}):
            with self.assertRaises(ops.OpError):
                self.copy(**bad)
        with self.assertRaisesRegex(ops.OpError, "goes with kind copy"):
            ops.op_add_primitive({"kind": "cube", "name": "B", "of": "Crate"})
        self.assertEqual({o.name for o in bpy.data.objects}, names)

    def test_a_copy_in_the_same_place_and_a_look_alike_say_so(self):
        self.assertIn("same place", self.copy()["note"])
        self.assertIn("not a copy of Lid", ops.op_add_primitive({"kind": "cube", "name": "Lid copy"})["note"])


class SaidBefore(unittest.TestCase):
    """The list of objects says what is easy to mix up, before anything is moved."""

    def setUp(self):
        ops.op_reset_scene({})

    def add(self, *names):
        for n in names:
            ops.op_add_primitive({"kind": "cube", "name": n})

    def test_look_alikes_are_named_in_the_list(self):
        self.add("Lamp left", "Lamp right", "Crate", "Crate.001", "Boat")
        page = ops.op_list_objects({})
        self.assertEqual(page["look_alikes"], ["Crate, Crate.001", "Lamp left, Lamp right"])
        self.assertIn("ask", page["look_alikes_note"])
        self.assertNotIn("look_alikes", ops.op_list_objects({"name": "Boat"}))

    def test_many_copies_take_one_line(self):
        self.add(*(f"Tree {i}" for i in range(9)))
        self.assertEqual(ops.op_list_objects({})["look_alikes"], ["Tree 0, Tree 1, Tree 2, Tree 3 and 5 more"])

    def test_the_parts_of_one_thing_are_not_look_alikes(self):
        self.add("House roof", "House door", "House wall", "House floor", "House step")
        self.assertNotIn("look_alikes", ops.op_list_objects({}))

    def test_the_list_says_when_left_is_not_minus_x(self):
        self.add("Boat")
        self.assertNotIn("picture_note", ops.op_list_objects({}))
        ops.op_set_camera({"location": [0, -9, 2], "target": [0, 0, 2]})
        self.assertNotIn("picture_note", ops.op_list_objects({}))
        ops.op_set_camera({"location": [0, 9, 2], "target": [0, 0, 2]})
        self.assertIn("right in its picture is world -X", ops.op_list_objects({})["picture_note"])
        self.assertIn("left", ops.op_transform({"name": "Boat", "move_by": [-1, 0, 0], "in_view": True})["moved_in_picture"])


class HiddenThings(unittest.TestCase):
    """Blender does not work out where a hidden object is after a file is opened, or after it was moved."""

    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        floor = bpy.data.objects.new("Holder", None)
        floor.location = (0, 0, -100)
        floor.scale = (2, 2, 2)
        bpy.context.collection.objects.link(floor)
        for name, parent in (("Loose", None), ("Held", floor)):
            bpy.ops.mesh.primitive_cube_add(size=2, location=(3, 0, -400))
            o = bpy.context.object
            o.name, o.parent = name, parent
            o.modifiers.new("Bevel", "BEVEL")
            o.hide_viewport = True
        floor.hide_viewport = True
        path = os.path.join(tempfile.mkdtemp(), "hidden.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)

    def test_hidden_things_are_listed_where_they_are(self):
        got = {o["name"]: o for o in ops.op_list_objects({})["objects"]}
        self.assertEqual((got["Loose"]["bottom"], got["Loose"]["top"]), (-401, -399))
        self.assertEqual((got["Held"]["bottom"], got["Held"]["world_location"], got["Held"]["world_size"]), (-902, [6, 0, -900], [4, 4, 4]))

    def test_hidden_things_are_set_down_where_asked(self):
        for name in ("Loose", "Held"):
            got = ops.op_transform({"name": name, "bottom": 5})
            self.assertAlmostEqual(got["bottom"], 5, 4)
            self.assertNotIn("held", got)
            for o in bpy.data.objects:
                o.hide_viewport = False
            bpy.context.view_layer.update()
            low = min((bpy.data.objects[name].matrix_world @ mathutils.Vector(c)).z for c in bpy.data.objects[name].bound_box)
            self.assertAlmostEqual(low, 5, 4)
            self.setUp()


if __name__ == "__main__":
    unittest.main(argv=["faults"], verbosity=2)
