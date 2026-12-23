"""Everyday jobs fresh agents could not find: retime keys that exist, go to a frame, play pictures on a surface.

Each test does the job inside Blender and measures what an artist would see: where things are at a
frame, and which picture a render shows.
Run with blender -b --factory-startup --python-exit-code 1 -P tests/keys_pictures.py."""
# proof: in-blender
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
from gpu_mcp_bridge import ops, ops_anim as anim, ops_render as render

DO = ops.OPS
COLORS = [(1, 0, 0), (0, 1, 0), (0, 0, 1), (1, 1, 0)]


def frames(o, path="location", i=0):
    f = next(f for f in anim._fcurves(o, path) if f.array_index == i)
    return [round(k.co.x, 3) for k in f.keyframe_points]


def x_at(o, frame):
    bpy.context.scene.frame_set(frame)
    return o.evaluated_get(bpy.context.evaluated_depsgraph_get()).matrix_world.translation.x


class Base(unittest.TestCase):
    def setUp(self):
        ops.op_reset_scene({})
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        ops.WORKSPACE = str(Path(folder.name).resolve())
        self.ws = Path(ops.WORKSPACE)


class Keys(Base):
    def cube(self, name="Cube", keys=((1, 0), (11, 5), (21, 10)), interpolation="BEZIER"):
        DO["add_primitive"]({"kind": "cube", "name": name})
        for f, x in keys:
            DO["keyframe"]({"name": name, "frame": f, "location": [x, 0, 0], "interpolation": interpolation})
        return bpy.data.objects[name]

    def test_motion_that_exists_is_seen_before_it_is_changed(self):
        self.cube(keys=((1, 0), (25, 5)))
        DO["add_light"]({"kind": "point", "name": "Lamp"})
        DO["animate"]({"target": "objects/Lamp/data", "prop": "energy", "keys": [[4, 10], [8, 500]]})
        DO["add_primitive"]({"kind": "cube", "name": "Still"})
        page = DO["list_objects"]({})
        rows = {r["name"]: r.get("animated") for r in page["objects"]}
        self.assertEqual(rows["Cube"], {"frames": [1, 25], "keys": 2, "of": ["location"]})
        self.assertEqual((rows["Lamp"]["frames"], rows["Still"]), ([4, 8], None))
        self.assertIn("edit_keys", page["animated_note"])
        self.assertEqual(DO["anim_info"]({"object": "Cube"})["object"]["keys"], {"location": [1, 25]})
        r = DO["keyframe"]({"name": "Cube", "frame": 40, "location": [9, 0, 0]})
        self.assertEqual(r["other_keys"], [1, 25])
        self.assertIn("edit_keys", r["note"])
        self.assertNotIn("other_keys", DO["keyframe"]({"name": "Still", "frame": 1, "location": [0, 0, 0]}))

    def test_move_keeps_the_motion_and_only_shifts_it(self):
        o = self.cube()
        was = [x_at(o, f) for f in range(1, 22)]
        r = DO["edit_keys"]({"targets": ["Cube"], "do": "move", "by": 10})
        now = [x_at(o, f) for f in range(11, 32)]
        self.assertLess(max(abs(a - b) for a, b in zip(was, now)), 1e-4)
        self.assertEqual((r["were"], r["now"], r["keys"]), ([1, 21], [11, 31], 9))

    def test_twice_as_long_passes_the_same_places(self):
        o = self.cube()
        was = [x_at(o, f) for f in range(1, 22)]
        DO["edit_keys"]({"targets": ["Cube"], "do": "stretch", "factor": 2})
        now = [x_at(o, f) for f in range(1, 42, 2)]
        self.assertLess(max(abs(a - b) for a, b in zip(was, now)), 1e-3)
        self.assertEqual(frames(o), [1, 21, 41])

    def test_last_key_later_leaves_the_rest(self):
        o = self.cube()
        r = DO["edit_keys"]({"targets": ["Cube"], "do": "move", "pick": "last", "by": 15})
        self.assertEqual(frames(o), [1, 11, 36])
        self.assertIn("frame_end", r["note"] if bpy.context.scene.frame_end < 36 else "frame_end")

    def test_delete_and_copy(self):
        o = self.cube()
        DO["edit_keys"]({"targets": ["Cube"], "do": "delete", "from": 11, "to": 11})
        self.assertEqual(frames(o), [1, 21])
        DO["edit_keys"]({"targets": ["Cube"], "do": "copy", "by": 30})
        self.assertEqual(frames(o), [1, 21, 31, 51])
        self.assertAlmostEqual(x_at(o, 51), 10, places=4)
        DO["edit_keys"]({"targets": ["Cube"], "do": "delete"})
        self.assertEqual(anim._fcurves(o), [])

    def test_landing_on_other_keys_is_refused_and_changes_nothing(self):
        o = self.cube()
        with self.assertRaisesRegex(ops.OpError, "already at frame 11"):
            DO["edit_keys"]({"targets": ["Cube"], "do": "move", "pick": "first", "by": 10})
        self.assertEqual(frames(o), [1, 11, 21])  # refused, and nothing moved
        DO["edit_keys"]({"targets": ["Cube"], "do": "move", "pick": "first", "by": 10, "replace": True})
        self.assertEqual(frames(o), [11, 21])
        self.assertAlmostEqual(x_at(o, 11), 0, places=4)

    def test_objects_that_share_a_motion_stay_put(self):
        a = self.cube("A")
        DO["add_primitive"]({"kind": "cube", "name": "B"})
        b = bpy.data.objects["B"]
        b.animation_data_create().action = a.animation_data.action
        b.animation_data.action_slot = a.animation_data.action_slot
        r = DO["edit_keys"]({"targets": ["A"], "do": "move", "by": 10})
        self.assertEqual((frames(a), frames(b)), ([11, 21, 31], [1, 11, 21]))
        self.assertIn("own_motion", r)
        r = DO["edit_keys"]({"targets": ["A"], "do": "move", "by": -10})
        self.assertNotIn("own_motion", r)
        b.animation_data.action = a.animation_data.action
        b.animation_data.action_slot = a.animation_data.action_slot
        r = DO["edit_keys"]({"targets": ["A"], "do": "move", "by": 5, "shared": True})
        self.assertEqual((frames(b), r["also_changed"]), ([6, 16, 26], ["B"]))
        r = DO["edit_keys"]({"targets": ["A", "B"], "do": "move", "by": -5})
        self.assertEqual((frames(a), frames(b), r["keys"]), ([1, 11, 21], [1, 11, 21], 9))

    def test_one_bone_one_setting_and_a_light(self):
        DO["armature_new"]({"name": "Rig", "bones": [{"name": "Up", "head": [0, 0, 0], "tail": [0, 0, 1]},
                                                       {"name": "Tip", "head": [0, 0, 1], "tail": [0, 0, 2], "parent": "Up"}]})
        DO["pose_keys"]({"armature": "Rig", "keys": [{"frame": f, "bones": {b: {"rotation_deg": [d, 0, 0]} for b in ("Up", "Tip")}} for f, d in ((1, 0), (20, 40))]})
        rig = bpy.data.objects["Rig"]
        DO["edit_keys"]({"targets": ["Rig"], "bones": ["Tip"], "do": "move", "by": 4})
        paths = {f.data_path.split('"')[1]: [k.co.x for k in f.keyframe_points] for f in anim._fcurves(rig)}
        self.assertEqual(paths, {"Up": [1, 20], "Tip": [5, 24]})
        DO["add_light"]({"name": "Lamp", "kind": "point"})
        light = bpy.data.objects["Lamp"].data
        DO["animate"]({"target": f"lights/{light.name}", "prop": "energy", "keys": [[1, 0], [10, 100]]})
        DO["edit_keys"]({"targets": ["Lamp"], "prop": "energy", "do": "stretch", "factor": 2})
        self.assertEqual(frames(light, "energy"), [1, 19])
        with self.assertRaisesRegex(ops.OpError, "no keys match"):
            DO["edit_keys"]({"targets": ["Lamp"], "prop": "location", "do": "delete"})

    def test_locked_motion_is_kept(self):
        o = self.cube()
        anim._fcurves(o)[2].lock = True
        with self.assertRaisesRegex(ops.OpError, "locked"):
            DO["edit_keys"]({"targets": ["Cube"], "do": "move", "by": 3})
        self.assertEqual(frames(o), [1, 11, 21])


class Timeline(Base):
    def test_what_is_not_named_stays(self):
        DO["set_timeline"]({"frame_start": 5, "frame_end": 90, "fps": 30})
        r = DO["set_timeline"]({"frame": 40})
        self.assertEqual(r, {"frame_start": 5, "frame_end": 90, "fps": 30, "frame": 40})
        r = DO["set_timeline"]({"fps": 25})
        self.assertEqual(r, {"frame_start": 5, "frame_end": 90, "fps": 25, "frame": 40})


class Pictures(Base):
    def numbered(self, numbers, size=(64, 32)):
        for n in numbers:
            img = bpy.data.images.new("x", *size)
            img.pixels = [*COLORS[n % 4], 1] * (size[0] * size[1])
            img.filepath_raw, img.file_format = str(self.ws / f"shot_{n:04d}.png"), "PNG"
            img.save()
            bpy.data.images.remove(img)

    def shown(self, frame):
        """The color in the middle of a render at this frame, as red, green, blue on or off."""
        sc = bpy.context.scene
        sc.frame_set(frame)
        out = self.ws / "look.png"
        sc.render.engine, sc.cycles.samples = "CYCLES", 1
        sc.render.resolution_x = sc.render.resolution_y = 16
        sc.view_settings.view_transform = "Standard"
        sc.render.filepath = str(out)
        bpy.ops.render.render(write_still=True)
        img = bpy.data.images.load(str(out), check_existing=False)
        px = np.array(img.pixels[:]).reshape(16, 16, 4)[8, 8, :3]
        bpy.data.images.remove(img)
        return tuple(int(v > 0.5) for v in px)

    def camera(self):
        DO["set_camera"]({"location": [0, -2, 0], "target": [0, 0, 0]})

    def test_numbered_pictures_play_from_their_frame(self):
        self.numbered(range(4, 8))
        r = DO["show_picture"]({"path": str(self.ws / "shot_0004.png"), "play": True, "start": 10, "name": "Screen"})
        self.camera()
        self.assertEqual((r["frames"], r["plays"], r["size"]), (4, [10, 13], [1.0, 0.5]))
        self.assertEqual([self.shown(f) for f in range(10, 14)], COLORS)
        self.assertEqual((self.shown(5), self.shown(30)), (COLORS[0], COLORS[3]))
        self.assertIn("holds its last picture", r["note"])

    def test_loop_starts_again(self):
        self.numbered(range(4))
        DO["show_picture"]({"path": str(self.ws / "shot_0000.png"), "play": True, "start": 1, "loop": True})
        self.camera()
        self.assertEqual([self.shown(f) for f in (1, 4, 5, 8)], [COLORS[0], COLORS[3], COLORS[0], COLORS[3]])

    def test_a_gap_is_named(self):
        self.numbered([1, 2, 4])
        before = len(bpy.data.objects), len(bpy.data.images)
        with self.assertRaisesRegex(ops.OpError, "frame 3 is missing"):
            DO["show_picture"]({"path": str(self.ws / "shot_0001.png"), "play": True})
        self.assertEqual((len(bpy.data.objects), len(bpy.data.images)), before)
        r = DO["show_picture"]({"path": str(self.ws / "shot_0001.png"), "play": True, "frames": 2})
        self.assertEqual(r["frames"], 2)

    def test_only_the_named_object_and_slot_change(self):
        self.numbered([1])
        for n in ("Tv", "Other"):
            DO["add_primitive"]({"kind": "cube", "name": n})
        tv, other = bpy.data.objects["Tv"], bpy.data.objects["Other"]
        other.data = tv.data
        DO["set_material"]({"name": "Tv", "shared": True, "material": "Plastic", "base_color": [0.1, 0.1, 0.1, 1]})
        r = DO["show_picture"]({"path": str(self.ws / "shot_0001.png"), "object": "Tv"})
        self.assertEqual((r["replaced"], other.material_slots[0].material.name), ("Plastic", "Plastic"))
        self.assertEqual(r["kind"], "still")
        tv.data.uv_layers.remove(tv.data.uv_layers[0])
        with self.assertRaisesRegex(ops.OpError, "no UV map"):
            DO["show_picture"]({"path": str(self.ws / "shot_0001.png"), "object": "Tv"})

    def test_a_picture_in_a_material_is_named_and_swapped(self):
        self.numbered(range(2))
        for n in ("Sign", "Copy"):
            DO["add_primitive"]({"kind": "plane", "name": n})
        DO["show_picture"]({"path": str(self.ws / "shot_0000.png"), "object": "Sign"})
        sign, copy = bpy.data.objects["Sign"], bpy.data.objects["Copy"]
        paper = sign.material_slots[0].material
        copy.data.materials.append(paper)
        tree = paper.node_tree
        node = next(n for n in tree.nodes if n.type == "TEX_IMAGE")
        mapping = tree.nodes.new("ShaderNodeMapping")
        mapping.inputs["Scale"].default_value = (3, 3, 3)
        tree.links.new(mapping.outputs[0], node.inputs[0])
        old, was = node.image.name, node.image
        was.colorspace_settings.name = "Non-Color"
        with mock.patch.object(ops, "WORKSPACE", str(self.ws)):
            seen = lambda: {r["name"]: r.get("pictures") for r in DO["list_objects"]({})["objects"]}
            self.assertEqual(seen()["Sign"], {old: "shot_0000.png"})
            self.assertEqual(DO["set_material"]({"name": "Sign", "material": paper.name, "roughness": 0.4})["pictures"], {old: "shot_0000.png"})
            with self.assertRaisesRegex(ops.OpError, "It has: " + old):
                DO["show_picture"]({"path": str(self.ws / "shot_0001.png"), "object": "Sign", "replaces": "wood.png"})
            r = DO["show_picture"]({"path": str(self.ws / "shot_0001.png"), "object": "Sign", "replaces": old})
            self.assertEqual(seen(), {"Sign": {r["picture"]: "shot_0001.png"}, "Copy": {old: "shot_0000.png"}})
        mine = sign.material_slots[0].material.node_tree.nodes
        new = next(n for n in mine if n.type == "TEX_IMAGE")
        self.assertEqual((new.image.colorspace_settings.name, tuple(new.inputs[0].links[0].from_node.inputs["Scale"].default_value)), ("Non-Color", (3, 3, 3)))
        self.assertEqual(r["copied_from"], paper.name)

    def test_movie_plays_and_tells_its_speed(self):
        self.numbered(range(4, 8), (64, 64))
        DO["show_picture"]({"path": str(self.ws / "shot_0004.png"), "play": True, "start": 1, "width": 4, "name": "Source"})
        self.camera()
        DO["set_timeline"]({"frame_start": 1, "frame_end": 4, "fps": 12})
        render.op_render_animation({"video": str(self.ws / "clip.mp4"), "engine": "cycles", "samples": 1, "width": 64, "height": 64, "look": "standard"})
        bpy.data.objects.remove(bpy.data.objects["Source"])
        DO["set_timeline"]({"fps": 24})
        r = DO["show_picture"]({"path": str(self.ws / "clip.mp4"), "start": 11, "width": 4})
        self.assertEqual((r["kind"], r["frames"], r["movie_fps"]), ("movie", 4, 12))
        self.assertIn("2.00 times as fast", r["note"])
        self.assertEqual([self.shown(f) for f in (3, *range(11, 15), 40)], [COLORS[0], *COLORS, COLORS[3]])


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0], "-v"])
