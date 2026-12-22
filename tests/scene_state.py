"""Blender-only fixtures. Run with blender -b --factory-startup --python-exit-code 1 -P tests/scene_state.py."""
from contextlib import redirect_stderr
from io import StringIO
import sys
import tempfile
import unittest
from pathlib import Path

import bpy
from mathutils.kdtree import KDTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
from gpu_mcp_bridge import ops, ops_handoff as handoff, ops_render as render, ops_sculpt as sculpt, ops_vfx as vfx


def positions(o, frame):
    bpy.context.scene.frame_set(frame)
    mesh = o.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
    return [v.co.copy() for v in mesh.vertices]


class SceneTests(unittest.TestCase):
    def setUp(self):
        ops.op_reset_scene({})
        self.a = bpy.context.scene
        self.b = bpy.data.scenes.new("Other")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        ops.WORKSPACE = folder.name

    def test_renumber_checks_all_frames_before_moving(self):
        folder = Path(ops.WORKSPACE)
        for f in (0, 2):
            (folder / f"beauty_{f:04d}.png").write_bytes(bytes([f]))
        before = {p.name: p.read_bytes() for p in folder.iterdir()}
        with self.assertRaisesRegex(ops.OpError, "beauty_0001.png"):
            handoff._renumber(folder, "beauty_", [0, 2])
        self.assertEqual({p.name: p.read_bytes() for p in folder.iterdir()}, before)

    def test_renumber_leaves_other_frames_alone(self):
        folder = Path(ops.WORKSPACE)
        for f in (2, 3, 4, 5):
            (folder / f"depth_{f:04d}.png").write_bytes(bytes([f]))
        handoff._renumber(folder, "depth_", [2, 4])
        self.assertEqual({p.name: p.read_bytes() for p in folder.iterdir()},
                         {"depth_0001.png": b"\x02", "depth_0002.png": b"\x03",
                          "depth_0003.png": b"\x04", "depth_0005.png": b"\x05"})

    def test_gpu_request_fails_without_cycles_preferences(self):
        addons = bpy.context.preferences.addons
        self.addCleanup(bpy.ops.preferences.addon_enable, module="cycles")
        # Remove only the preference entry so the registered Cycles engine and RNA remain.
        addons.remove(addons["cycles"])
        self.a.cycles.device = "GPU"

        with self.assertRaisesRegex(ops.OpError, "Cycles add-on preferences unavailable"):
            ops.op_gpu_info({"prefer": "gpu"})
        self.assertEqual(self.a.cycles.device, "GPU")

        output = Path(ops.WORKSPACE, "strict.exr")
        with self.assertRaisesRegex(ops.OpError, "Cycles add-on preferences unavailable"):
            render.op_render_passes({"device": "gpu", "passes": ["z"], "output": str(output)})
        self.assertFalse(output.exists())

        self.assertEqual(ops.op_gpu_info({"prefer": "auto"}),
                         {"device": "CPU", "backend": "CPU", "gpus": [],
                          "note": "Cycles add-on preferences unavailable"})
        self.assertEqual(self.a.cycles.device, "CPU")

    def test_cycles_requests_fail_without_cycles_preferences(self):
        addons = bpy.context.preferences.addons
        self.addCleanup(bpy.ops.preferences.addon_enable, module="cycles")
        # Blender still has the Cycles engine and RNA in this state, but an actual
        # render crashes when the native renderer looks up the preferences entry.
        addons.remove(addons["cycles"])
        self.a.cycles.device = "GPU"
        self.a.render.engine = "BLENDER_WORKBENCH"
        self.a.render.resolution_x = 512
        output = Path(ops.WORKSPACE, "crash.png")
        for mode in ("gpu", "auto", "cpu"):
            with self.subTest(device=mode):
                with self.assertRaisesRegex(ops.OpError, "Cycles add-on preferences unavailable"):
                    ops.op_gpu_info({"prefer": mode})
                with self.assertRaisesRegex(ops.OpError, "Cycles add-on preferences unavailable"):
                    ops.op_render({"device": mode, "output": str(output),
                                   "width": 16, "height": 16, "samples": 1})
                self.assertEqual(self.a.cycles.device, "GPU")
                self.assertFalse(output.exists())

        ops.op_add_primitive({"kind": "cube", "name": "Sprite"})
        sprite = Path(ops.WORKSPACE, "sprite.png")
        before = tuple(self.a.objects)
        stderr = StringIO()
        with redirect_stderr(stderr):
            with self.assertRaisesRegex(ops.OpError, "Cycles add-on preferences unavailable"):
                ops.op_render_sprites({"output": str(sprite), "frame_size": 16})
        self.assertNotIn('key "cycles" not found', stderr.getvalue())
        self.assertEqual(tuple(self.a.objects), before)
        self.assertFalse(sprite.exists())

        default_passes = Path(ops.WORKSPACE, "crash.exr")
        with self.assertRaisesRegex(ops.OpError, "Cycles add-on preferences unavailable"):
            render.op_render_passes({"passes": ["z"], "output": str(default_passes)})
        self.assertFalse(default_passes.exists())
        self.assertEqual(self.a.render.engine, "BLENDER_WORKBENCH")
        self.assertEqual(self.a.render.resolution_x, 512)

    def test_non_cycles_output_requires_preferences_for_cycles_scene_strips(self):
        source = self.b
        source.render.engine = "CYCLES"
        cuts = self.a.sequence_editor_create()
        cuts.strips.new_scene("Source", source, 1, 1)
        self.a.render.use_sequencer = True
        self.a.render.engine = "BLENDER_WORKBENCH"
        self.a.render.resolution_x = 512

        addons = bpy.context.preferences.addons
        self.addCleanup(bpy.ops.preferences.addon_enable, module="cycles")
        addons.remove(addons["cycles"])
        output = Path(ops.WORKSPACE, "nested.png")
        with self.assertRaisesRegex(ops.OpError, "Cycles add-on preferences unavailable"):
            ops.op_render({"engine": "workbench", "output": str(output), "width": 16, "height": 16})
        self.assertEqual(self.a.render.resolution_x, 512)
        self.assertFalse(output.exists())

        passes = Path(ops.WORKSPACE, "nested.exr")
        with self.assertRaisesRegex(ops.OpError, "Cycles add-on preferences unavailable"):
            render.op_render_passes({"engine": "workbench", "passes": ["z"], "output": str(passes)})
        self.assertFalse(passes.exists())

    def test_animation_checks_scene_strips_that_can_unmute_at_later_frames(self):
        source = self.b
        source.render.engine = "CYCLES"
        middle = bpy.data.scenes.new("Nested edit")
        middle.sequence_editor_create().strips.new_scene("Leaf render", source, 1, 1)
        strip = self.a.sequence_editor_create().strips.new_scene("Nested edit", middle, 1, 1)
        strip.scene_input = "SEQUENCER"
        strip.mute = True
        self.assertTrue(strip.keyframe_insert(data_path="mute", frame=1))
        strip.mute = False
        self.assertTrue(strip.keyframe_insert(data_path="mute", frame=2))
        self.a.render.use_sequencer = True
        self.a.frame_set(1)
        self.assertTrue(strip.mute)

        addons = bpy.context.preferences.addons
        self.addCleanup(bpy.ops.preferences.addon_enable, module="cycles")
        addons.remove(addons["cycles"])
        output = Path(ops.WORKSPACE, "animated-")
        with self.assertRaisesRegex(ops.OpError, "Cycles add-on preferences unavailable"):
            render.op_render_animation({"engine": "workbench", "frames": str(output),
                                         "start": 1, "end": 2, "width": 16, "height": 16})
        self.assertFalse(any(output.parent.glob("animated-*")))
        self.assertTrue(strip.mute)
        self.assertEqual(self.a.frame_current, 1)

    def test_non_cycles_output_requires_preferences_for_compositor_scene_inputs(self):
        source = self.b
        source.render.engine = "CYCLES"
        group = bpy.data.node_groups.new("Render Layers source", "CompositorNodeTree")
        group.interface.new_socket(name="Image", in_out="OUTPUT", socket_type="NodeSocketColor")
        layer = group.nodes.new("CompositorNodeRLayers")
        layer.scene = source
        output_node = group.nodes.new("NodeGroupOutput")
        group.links.new(layer.outputs["Image"], output_node.inputs["Image"])
        self.a.compositing_node_group = group
        self.a.render.use_compositing = True
        self.a.render.use_sequencer = False
        self.a.render.resolution_x = 512

        addons = bpy.context.preferences.addons
        self.addCleanup(bpy.ops.preferences.addon_enable, module="cycles")
        addons.remove(addons["cycles"])
        output = Path(ops.WORKSPACE, "composite.png")
        with self.assertRaisesRegex(ops.OpError, "Cycles add-on preferences unavailable"):
            ops.op_render({"engine": "eevee", "output": str(output), "width": 16, "height": 16})
        self.assertEqual(self.a.render.resolution_x, 512)
        self.assertFalse(output.exists())

    def test_normal_bake_requires_cycles_preferences_before_changing_mesh(self):
        ops.op_add_primitive({"kind": "cube", "name": "High"})
        ops.op_add_primitive({"kind": "cube", "name": "Low"})
        low = self.a.objects["Low"]
        before = (len(low.data.uv_layers), len(low.data.materials))
        addons = bpy.context.preferences.addons
        self.addCleanup(bpy.ops.preferences.addon_enable, module="cycles")
        addons.remove(addons["cycles"])
        output = Path(ops.WORKSPACE, "normal.png")
        with self.assertRaisesRegex(ops.OpError, "Cycles add-on preferences unavailable"):
            sculpt.op_bake_normals({"high": "High", "low": "Low", "size": 64, "output": str(output)})
        self.assertEqual((len(low.data.uv_layers), len(low.data.materials)), before)
        self.assertFalse(output.exists())

    def test_stepped_movie_rejected_before_render_setup(self):
        movie = Path(ops.WORKSPACE, "silent.mp4")
        self.a.render.resolution_x = 512
        with self.assertRaisesRegex(ops.OpError, "step=1"):
            render.op_render_animation({"video": str(movie), "start": 1, "end": 3, "step": 2, "width": 64})
        self.assertEqual(self.a.render.resolution_x, 512)
        self.assertFalse(movie.exists())

    def test_movie_reply_reports_configured_frame_rate(self):
        ops.op_set_camera({"location": [0, -3, 1], "target": [0, 0, 0]})
        args = {"start": 1, "end": 2, "engine": "cycles", "device": "cpu",
                "samples": 1, "width": 32, "height": 32}
        self.a.render.fps = 24
        self.a.render.fps_base = 1.0
        whole = render.op_render_animation({**args, "video": str(Path(ops.WORKSPACE, "whole.mp4"))})
        self.assertEqual((whole["fps"], whole.get("fps_base")), (24, 1.0))

        self.a.render.fps = 30
        self.a.render.fps_base = 1.001
        fractional_path = str(Path(ops.WORKSPACE, "fractional.mp4"))
        fractional = render.op_render_animation({**args, "video": fractional_path, "fps": 24})
        self.assertEqual(fractional["fps"], 24)
        self.assertAlmostEqual(fractional["fps_base"], 1.001, places=6)
        self.assertEqual(self.a.render.fps, 30)
        self.assertAlmostEqual(self.a.render.fps_base, 1.001, places=6)

    def test_grades(self):
        grade = {"effects": [{"effect": "exposure", "value": 1}]}
        render.op_compositor(grade)
        first = self.a.compositing_node_group
        with bpy.context.temp_override(scene=self.b):
            render.op_compositor({"effects": []})
            self.assertEqual(self.a.compositing_node_group, first)
            self.b.compositing_node_group = first
            render.op_compositor({"effects": [{"effect": "contrast"}]})
            self.assertEqual(self.a.compositing_node_group, first)
            self.assertNotEqual(self.b.compositing_node_group, first)
            render.op_compositor({"effects": []})
            self.assertEqual(list(bpy.data.node_groups), [first])
            self.b.compositing_node_group = first
            render.op_compositor({"effects": []})
            self.assertEqual(self.a.compositing_node_group, first)
        render.op_compositor({"effects": []})
        self.assertFalse(bpy.data.node_groups)
        manual = bpy.data.node_groups.new("Compositor (bgmcp)", "CompositorNodeTree")
        self.a.compositing_node_group = manual
        render.op_compositor(grade)
        self.assertIn(manual, list(bpy.data.node_groups))

    def test_lights(self):
        ops.op_add_light({"name": "Rig Practical", "kind": "point"})
        rig = render.op_light_rig({"preset": "outdoor"})
        self.assertEqual(rig["replaced"], [])
        light = self.a.objects[rig["lights"][0]]
        light.name = "Renamed"
        self.b.collection.objects.link(light)
        copy = light.copy()
        self.a.collection.objects.link(copy)
        with bpy.context.temp_override(scene=self.b):
            self.assertEqual(render.op_light_rig({"preset": "studio"})["replaced"], [])
        self.assertEqual(render.op_light_rig({"preset": "rim"})["replaced"], ["Renamed"])
        self.assertEqual(self.b.objects["Renamed"], light)
        self.assertEqual(self.a.objects[copy.name], copy)
        self.assertIn("Rig Practical", self.a.objects)

    def test_world(self):
        render.op_world_sky({"kind": "gradient", "strength": 3})
        self.b.world = w = self.a.world
        nodes, links = list(w.node_tree.nodes), list(w.node_tree.links)
        bad = Path(ops.WORKSPACE, "broken.png")
        old_images, old_worlds = len(bpy.data.images), len(bpy.data.worlds)
        bad.write_bytes(b"not an image")
        for args in ({}, {"image": str(bad)}, {"image": str(bad) + ".hdr"}):
            with self.assertRaises(ops.OpError):
                render.op_world_sky({"kind": "hdri", **args})
            self.assertEqual(self.a.world, w)
            self.assertEqual(list(w.node_tree.nodes), nodes)
            self.assertEqual(list(w.node_tree.links), links)
            self.assertEqual(w.node_tree.nodes["Background"].inputs["Strength"].default_value, 3)
            self.assertEqual((len(bpy.data.images), len(bpy.data.worlds)), (old_images, old_worlds))
        image = bpy.data.images.new("Valid", 4, 4)
        image.filepath_raw = str(bad)
        image.file_format = "PNG"
        image.save()
        render.op_world_sky({"kind": "hdri", "image": str(bad)})
        self.assertEqual(len(bpy.data.images), old_images + 2)
        bad.write_bytes(b"no longer an image")
        with self.assertRaises(ops.OpError):
            render.op_world_sky({"kind": "hdri", "image": str(bad)})
        render.op_world_sky({"kind": "color"})
        self.assertEqual(len(bpy.data.images), old_images + 1)
        self.assertNotEqual(self.a.world, w)
        self.assertEqual(list(self.b.world.node_tree.nodes), nodes)

    def test_mixed_stack(self):
        ops.op_add_primitive({"kind": "cube", "name": "Cube"})
        o = self.a.objects["Cube"]
        o.modifiers.new("Wave", "WAVE")
        bend = o.modifiers.new("Bend", "SIMPLE_DEFORM")
        bend.deform_method = "BEND"
        for f in (1, 3):
            bend.angle = f / 4
            bend.keyframe_insert("angle", frame=f)
        before = [positions(o, f) for f in range(1, 4)]
        with self.assertRaisesRegex(ops.OpError, "modifier stack"):
            vfx.op_sim_to_keys({"objects": ["Cube"], "frames": [1, 3]})
        self.assertEqual([positions(o, f) for f in range(1, 4)], before)
        self.assertEqual([tuple(k.co) for k in ops._fcurves(o.animation_data)[0].keyframe_points],
                         [(1, 0.25), (3, 0.75)])
        self.assertIsNone(o.data.shape_keys)

    def test_scoped_curves(self):
        ops.op_add_primitive({"kind": "cube", "name": "Wave"})
        o = self.a.objects["Wave"]
        old = o.modifiers.new("Bend", "SIMPLE_DEFORM")
        old.keyframe_insert("angle", frame=1)
        o.modifiers.remove(old)  # Unresolved animation still belongs to its original modifier.
        o.modifiers.new("Ripple", "WAVE").keyframe_insert("height", frame=1)
        other = o.copy()
        other.data = o.data.copy()
        self.a.collection.objects.link(other)
        with self.assertRaisesRegex(ops.OpError, "single-user"):
            vfx.op_sim_to_keys({"objects": ["Wave"], "frames": [1, 3]})
        self.assertEqual(len(ops._fcurves(other.animation_data)), 2)
        other.animation_data_clear()
        vfx.op_sim_to_keys({"objects": ["Wave"], "frames": [1, 3]})
        self.assertEqual([fc.data_path for fc in ops._fcurves(o.animation_data)], ['modifiers["Bend"].angle'])

    def test_ocean_limits(self):
        vfx.op_ocean({"object": "Sea", "resolution": 3, "frames": [1, 3]})
        o = self.a.objects["Sea"]
        m = o.modifiers[0]
        m.viewport_resolution = 7
        self.a.frame_set(8)
        with self.assertRaisesRegex(ops.OpError, "2000000"):
            vfx.op_sim_to_keys({"objects": ["Sea"], "frames": [1, 801]})
        # Same vertex count, different grid connectivity.
        def resize(scene):
            m.repeat_x, m.repeat_y = (2, 1) if scene.frame_current == 2 else (1, 2)
        bpy.app.handlers.frame_change_pre.append(resize)
        try:
            with self.assertRaisesRegex(ops.OpError, "topology"):
                vfx.op_sim_to_keys({"objects": ["Sea"], "frames": [1, 3]})
        finally:
            bpy.app.handlers.frame_change_pre.remove(resize)
        o.hide_viewport = True
        with self.assertRaisesRegex(ops.OpError, "evaluated"):
            vfx.op_sim_to_keys({"objects": ["Sea"], "frames": [1, 3]})
        self.assertEqual(self.a.frame_current, 8)
        self.assertEqual(len(o.data.vertices), 4)
        self.assertEqual(len(bpy.data.meshes), 1)
        self.assertIsNone(o.data.shape_keys)

    def test_ocean_playback(self):
        vfx.op_ocean({"object": "Sea", "resolution": 3, "frames": [1, 3]})
        o = self.a.objects["Sea"]
        o.keyframe_insert("location", frame=1)
        before = [positions(o, f) for f in range(1, 4)]
        self.assertNotEqual(before[0], before[2])
        vfx.op_sim_to_keys({"objects": ["Sea"], "frames": [1, 3]})
        self.assertFalse(o.modifiers)
        self.assertEqual({fc.data_path for fc in ops._fcurves(o.animation_data)}, {"location"})
        # Relative keys subtract and re-add a float32 basis. Compare every vertex within rounding error.
        for f, points in enumerate(before, 1):
            actual = positions(o, f)
            self.assertEqual(len(actual), len(points))
            self.assertLess(max((p - q).length for p, q in zip(points, actual)), 1e-6)
        path = str(Path(ops.WORKSPACE, "ocean.glb"))
        ops.op_export_gltf({"objects": ["Sea"], "output": path})
        bpy.ops.import_scene.gltf(filepath=path)
        imported = next(obj for obj in self.a.objects if obj.type == "MESH" and obj != o)
        for f, points in enumerate(before, 1):
            actual = positions(imported, f)
            self.assertEqual(len(actual), len(points))
            # glTF may reorder vertices. Match the mesh surface independent of index order.
            tree = KDTree(len(actual))
            for i, point in enumerate(actual):
                tree.insert(point, i)
            tree.balance()
            self.assertLess(max(tree.find(p)[2] for p in points), 1e-5)


if not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(SceneTests)).wasSuccessful():
    raise AssertionError("Scene isolation or playback regression")
