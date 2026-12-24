"""Blender-side assertions for mesh and curve data that MCP doesn't expose.

    "$BLENDER_PATH" -b --factory-startup --python-exit-code 1 --python tests/model_integrity.py
"""
import sys
import unittest
from pathlib import Path

import bpy  # first: outside the Blender app, bmesh only exists once bpy is loaded
import bmesh

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
from gpu_mcp_bridge import ops, ops_anim, ops_model, ops_uv


class ModelIntegrity(unittest.TestCase):
    def setUp(self):
        ops.op_reset_scene({})
        ops.op_add_primitive({"kind": "cube", "name": "Box"})
        self.box = bpy.data.objects["Box"]

    def edit(self, *steps):
        return ops_model.op_mesh_edit({"object": "Box", "steps": list(steps)})

    def test_selection(self):
        for mode, attr, count, index in (("face", "polygons", 6, 2), ("edge", "edges", 12, 10), ("vert", "vertices", 8, 7)):
            with self.subTest(mode=mode):
                select = dict(op="select", by="indices", mode=mode, indices=[index])
                invert = dict(op="select", by="invert", mode=mode)
                for steps, expected in (([select], {index}), ([select, invert], set(range(count)) - {index}),
                                        ([select, invert, invert], {index})):
                    self.edit(*steps)
                    self.assertEqual({x.index for x in getattr(self.box.data, attr) if x.select}, expected)
                with self.assertRaisesRegex(ops.OpError, f"out of range .*0 to {count - 1}"):
                    self.edit(dict(select, indices=[count]))

    def test_rollback(self):
        self.box.data.use_fake_user = True
        key = ops_anim.op_shape_key({"object": "Box", "name": "Up", "offset": [0, 0, 1]})
        linked = self.box.copy()
        bpy.context.scene.collection.objects.link(linked)
        bpy.context.view_layer.objects.active = linked
        linked.select_set(True)
        self.box.select_set(False)
        before = set(bpy.data.objects), set(bpy.data.meshes.keys())
        faces = [f.vertices[:] for f in self.box.data.polygons]
        face = dict(op="select", by="indices", indices=[0])
        # Only the active object is supplied, without a window's selected_objects field.
        with bpy.context.temp_override(window=None, area=None, region=None, active_object=self.box, object=self.box):
            with self.assertRaisesRegex(ops.OpError, r"steps\[4\].indices"):
                self.edit(face, dict(op="separate", name="Panel"), face, dict(op="separate"), dict(face, indices=[99]))
        self.assertEqual((set(bpy.data.objects), set(bpy.data.meshes.keys())), before)
        self.assertEqual(self.box.mode, "OBJECT")
        self.assertEqual(self.box.data, linked.data)
        self.assertTrue(self.box.data.use_fake_user)
        self.assertEqual(key["animate_with"]["target"], f"shape_keys/{self.box.data.shape_keys.name}/key_blocks/Up")
        self.assertEqual(bpy.context.view_layer.objects.active, linked)
        self.assertEqual(bpy.context.selected_objects, [linked])
        self.assertEqual([f.vertices[:] for f in linked.data.polygons], faces)
        self.edit(face, dict(op="separate", name="Panel"))
        self.assertEqual(len(bpy.data.objects["Panel"].data.polygons), 1)

    def test_driver_rollback(self):
        ops_anim.op_shape_key({"object": "Box", "name": "Up", "offset": [0, 0, 1]})
        linked = self.box.copy()
        bpy.context.scene.collection.objects.link(linked)
        key = self.box.data.shape_keys
        driver = linked.driver_add("location", 0).driver
        var = driver.variables.new()
        var.name = driver.expression = "lift"
        var.type = "SINGLE_PROP"
        target = var.targets[0]
        target.id_type, target.id = "KEY", key
        target.data_path = 'key_blocks["Up"].value'
        with self.assertRaisesRegex(ops.OpError, "out of range"):
            self.edit(dict(op="select"), dict(op="transform", move=[0, 0, 2]), dict(op="select", by="indices", indices=[99]))
        self.assertEqual(target.id, self.box.data.shape_keys)
        self.assertEqual(self.box.data.shape_keys, key)
        self.assertEqual(key.key_blocks["Up"].data[0].co.z, 0.5)
        key.key_blocks["Up"].value = 0.75
        bpy.context.view_layer.update()
        self.assertAlmostEqual(linked.location.x, 0.75, places=5)

    def test_action_rollback(self):
        self.box.keyframe_insert("location", frame=1)
        ops_anim.op_shape_key({"object": "Box", "name": "Up", "offset": [0, 0, 1]})
        self.box.data.shape_keys.key_blocks["Up"].keyframe_insert("value", frame=1)
        bpy.data.actions.new("Existing unused action")
        before = {action: action.users for action in bpy.data.actions}
        for _ in range(2):
            with self.assertRaisesRegex(ops.OpError, "out of range"):
                self.edit(dict(op="select", by="indices", indices=[0]), dict(op="separate"),
                          dict(op="select", by="indices", indices=[99]))
            self.assertEqual({action: action.users for action in bpy.data.actions}, before)

    def test_animation(self):
        keys = dict(target="objects/Box", prop="location", keys=[[1, 0], [11, 10]])
        ops_anim.op_animate(dict(keys, index=0, interpolation="LINEAR"))
        ops_anim.op_animate(dict(keys, index=1, interpolation="CONSTANT", cycle=True))
        curves = {f.array_index: f for f in ops._fcurves(self.box.animation_data)}
        self.assertEqual([k.interpolation for k in curves[0].keyframe_points], ["LINEAR", "LINEAR"])
        self.assertFalse(curves[0].modifiers)
        self.assertEqual(curves[1].modifiers[0].type, "CYCLES")
        bpy.context.scene.frame_set(6)
        self.assertEqual(self.box.location[:], (5, 0, 0))

    def test_shape_key(self):
        empty = dict(object="Box", name="Empty", region={"min": [20] * 3, "max": [30] * 3})
        with self.assertRaisesRegex(ops.OpError, "no vertices"):
            ops_anim.op_shape_key(empty)
        self.assertIsNone(self.box.data.shape_keys)
        moved = ops_anim.op_shape_key(dict(object="Box", name="Up", offset=[0, 0, 1]))
        self.assertEqual(moved["moved_vertices"], 8)
        with self.assertRaisesRegex(ops.OpError, "no vertices"):
            ops_anim.op_shape_key(empty)
        keys = self.box.data.shape_keys.key_blocks
        self.assertEqual(keys.keys(), ["Basis", "Up"])
        self.assertEqual(keys["Up"].data[0].co.z - keys["Basis"].data[0].co.z, 1)

    def test_uv_overlap(self):
        ops_model.op_mesh_from_data({"name": "UV", "faces": [[0, 1, 2], [3, 4, 5]],
                                     "vertices": [[0, 0, 0], [1, 0, 0], [0, 1, 0], [2, 0, 0], [3, 0, 0], [2, 1, 0]]})
        uv = bpy.data.objects["UV"].data.uv_layers.new().uv
        first = [(0, 0), (0.5, 0), (0, 0.5)]
        for second, overlaps in [(first, True), (first[::-1], True), ([(0.5, 0), (0.5, 0.5), (0, 0.5)], False),
                                 ([(0.75, 0), (1, 0), (1, 0.25)], False), ([(1, 1), (3, 1), (1, 3)], False),
                                 ([(0.49999997, 0), (1, 0), (1, 0.5)], True), ([(0.1, 0.1)] * 3, False)]:
            with self.subTest(second=second):
                for i, point in enumerate(first + second):
                    uv[i].vector = point
                info = ops_uv.op_uv_info({"object": "UV"})
                self.assertIs(info["overlapping"], overlaps)
                self.assertIsNone(info["overlap_reason"])
                self.assertEqual(info["coverage_method"], "summed_triangle_area_estimate")
                if second == first:
                    self.assertEqual(info["coverage"], 0.25)
        for i, point in enumerate(first + first):
            uv[i].vector = point
        obj = bpy.data.objects["UV"]
        ops_model._enter_edit(obj)
        try:
            self.assertIs(ops_uv.op_uv_info({"object": "UV"})["overlapping"], True)
            bm = bmesh.from_edit_mesh(obj.data)
            bm.faces.ensure_lookup_table()
            for lp, point in zip(bm.faces[1].loops, [(0.5, 0), (0.5, 0.5), (0, 0.5)]):
                lp[bm.loops.layers.uv.active].uv = point
            bmesh.update_edit_mesh(obj.data)
            self.assertIs(ops_uv.op_uv_info({"object": "UV"})["overlapping"], False)
            self.assertEqual(obj.mode, "EDIT")
        finally:
            bpy.ops.object.mode_set(mode="OBJECT")

    def test_uv_work_limit(self):
        for cuts, reason in [(9, "pair_limit"), (15, "triangle_limit")]:
            with self.subTest(reason=reason):
                ops.op_add_primitive({"kind": "plane", "name": reason})
                ops_model.op_mesh_edit({"object": reason, "steps": [{"op": "select"}, {"op": "subdivide", "cuts": cuts},
                                                                    {"op": "subdivide", "cuts": 9}]})
                info = ops_uv.op_uv_info({"object": reason})
                self.assertIsNone(info["overlapping"])
                self.assertEqual(info["overlap_reason"], reason)
                self.assertEqual(info["coverage"], 1.0)


    def test_delete_then_select(self):
        # Removing an object left a stale view-layer entry; the next tool that changed
        # the selection failed with "'NoneType' object has no attribute 'select_set'".
        ops.op_add_primitive({"kind": "cube", "name": "Gone"})
        ops.op_delete({"name": "Gone"})
        ops.op_transform({"name": "Box", "scale": [2, 1, 1], "apply": True})
        self.assertEqual(tuple(self.box.scale), (1.0, 1.0, 1.0))

    def _table(self, clean):
        ops.op_add_primitive({"kind": "cube", "name": "Top", "location": [0, 0, 0.94], "scale": [2.4, 1.4, 0.12]})
        for i, (x, y) in enumerate([(1.04, 0.54), (-1.04, 0.54), (1.04, -0.54), (-1.04, -0.54)]):
            ops.op_add_primitive({"kind": "cube", "name": f"Leg{i}", "location": [x, y, 0.44], "scale": [0.12, 0.12, 0.88]})
            out = ops_model.op_boolean({"object": "Top", "cutter": f"Leg{i}", "operation": "union", "clean": clean})
            ops.op_delete({"name": f"Leg{i}"})
        return out, ops_model.op_mesh_info({"object": "Top"})

    def test_boolean_slivers(self):
        # Legs touching the top leave coincident vertices that triangulate into zero-area
        # slivers: Blender called the mesh watertight, the exported GLB was not.
        out, info = self._table(clean=False)
        self.assertGreater(info["degenerate_triangles"], 0)
        self.assertFalse(info["watertight"])
        self.assertIn("warnings", out)
        ops.op_reset_scene({})
        out, info = self._table(clean=True)
        self.assertGreater(out["cleaned"], 0)
        self.assertTrue(out["watertight"])
        self.assertNotIn("warnings", out)
        self.assertEqual(info["degenerate_triangles"], 0)
        self.assertTrue(info["watertight"] and info["normals_outward"])

    def test_tiny_part_beside_a_huge_one(self):
        # Honest small triangles were judged by the size of the whole mesh and called zero-area.
        ops.op_reset_scene({})
        for name, x, side in (("Huge", 0, 1000), ("Tiny", 600, 0.001)):
            ops.op_add_primitive({"kind": "cube", "name": name, "location": [x, 0, 0], "scale": [side] * 3})
            ops.op_transform({"name": name, "apply": True})
        ops.op_join({"names": ["Huge", "Tiny"], "into": "Both"})
        info = ops_model.op_mesh_info({"object": "Both"})
        self.assertEqual(info["triangles"], 24)
        self.assertEqual(info["degenerate_triangles"], 0)
        self.assertTrue(info["watertight"])

    def test_inward_normals_warn(self):
        self.edit(dict(op="select", by="all", mode="face"), dict(op="normals", how="inside"))
        info = ops_model.op_mesh_info({"object": "Box"})
        self.assertFalse(info["normals_outward"])
        self.assertTrue(any("inward" in w for w in info["warnings"]))

if not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(ModelIntegrity)).wasSuccessful():
    raise AssertionError("Blender model integrity regressions")
