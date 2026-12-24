"""Blender-side proof that counts and limits hold. Every count is compared with a plain
walk over what Blender draws, one copy at a time, which shares no code with the tools.

    "$BLENDER_PATH" -b --factory-startup --python-exit-code 1 --python tests/scale_blender.py -- [TestClass ...]
"""
# proof: in-blender
import json
import math
import sys
import tempfile
import tracemalloc
import unittest
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
from gpu_mcp_bridge import ops
from gpu_mcp_bridge import ops_check as C
from gpu_mcp_bridge import ops_worlds as W

TMP = tempfile.TemporaryDirectory()
ops.WORKSPACE = str(Path(TMP.name).resolve())
DRAWN = {"MESH", "CURVE", "FONT", "SURFACE", "META"}


def walk():
    """Copies, triangles and bounds of everything drawn, by visiting each copy."""
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    copies = tris = realized = 0
    lo, hi = Vector((1e30,) * 3), Vector((-1e30,) * 3)
    known = {}
    for i in dg.object_instances:
        o = i.object
        if o.type not in DRAWN or (not i.is_instance and (o.original.hide_render or (o.parent and o.parent.instance_type in ("VERTS", "FACES")))):
            continue
        if o.type != "MESH" and not i.is_instance:
            continue  # text and curves come again as a mesh, without a parent
        copy = i.is_instance and i.parent is not None
        key = o.data.as_pointer() if o.data else None
        if key not in known:
            me = o.to_mesh()
            known[key] = (sum(len(p.vertices) - 2 for p in me.polygons), [v.co.copy() for v in me.vertices]) if me else (0, [])
            o.to_mesh_clear()
        n, verts = known[key]
        if not verts:
            continue
        copies += copy
        if copy:
            tris += n
        else:
            realized += n
        for v in verts:
            p = i.matrix_world @ v
            lo, hi = Vector(map(min, lo, p)), Vector(map(max, hi, p))
    return copies, tris, realized, lo, hi


def group(name, build):
    nt = bpy.data.node_groups.new(name, "GeometryNodeTree")
    nt.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    nt.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    gin, gout = nt.nodes.new("NodeGroupInput"), nt.nodes.new("NodeGroupOutput")
    nt.links.new(build(nt, gin.outputs[0]), gout.inputs[0])
    return nt


def on_points(nt, points, thing, **values):
    n = nt.nodes.new("GeometryNodeInstanceOnPoints")
    nt.links.new(points, n.inputs["Points"])
    nt.links.new(thing, n.inputs["Instance"])
    for k, v in values.items():
        n.inputs[k].default_value = v
    return n.outputs[0]


def line(nt, count, step):
    n = nt.nodes.new("GeometryNodeMeshLine")
    n.inputs["Count"].default_value = count
    n.inputs["Offset"].default_value = step
    return n.outputs[0]


def ball(nt, r=0.2):
    n = nt.nodes.new("GeometryNodeMeshIcoSphere")
    n.inputs["Radius"].default_value = r
    n.inputs["Subdivisions"].default_value = 2
    return n.outputs[0]


class Base(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)

    def add(self, name, data, at=(0, 0, 0), col=None):
        o = bpy.data.objects.new(name, data)
        o.location = at
        (col or bpy.context.scene.collection).objects.link(o)
        return o

    def box(self, name="Box", s=1.0):
        me = bpy.data.meshes.new(name)
        v = [(x * s, y * s, z * s) for z in (0, 1) for y in (0, 1) for x in (0, 1)]
        me.from_pydata(v, [], [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)])
        return me

    def nodes(self, name, build, data=None, at=(0, 0, 0)):
        o = self.add(name, data or self.box(name))
        o.location = at
        o.modifiers.new("Copies", "NODES").node_group = group(name, build)
        return o

    def agrees(self):
        copies, tris, realized, lo, hi = walk()
        r = W.op_world_report({})
        self.assertEqual(r["instances"], copies, r)
        self.assertEqual(r["triangles_on_screen_side"], tris + realized)
        self.assertEqual(r["other_triangles"], realized)
        self.assertTrue(r["complete"], r.get("not_counted"))
        # Boxes around turned boxes may be larger than the shape, never smaller.
        for k in range(3):
            self.assertLessEqual(r["bounds"][0][k], lo[k] + 1e-4)
            self.assertGreaterEqual(r["bounds"][1][k], hi[k] - 1e-4)
        return r


class Counts(Base):
    def test_a_ring_of_copies_from_any_node_group(self):
        self.nodes("Belt", lambda nt, g: on_points(nt, line(nt, 1000, (0.5, 0, 0)), ball(nt), Rotation=(0.3, 0.2, 0.1), Scale=(1, 2, 0.5)))
        r = self.agrees()
        self.assertEqual(r["instances"], 1000)
        self.assertEqual(r["triangles_stored"], 80)

    def test_copies_of_copies_multiply(self):
        def build(nt, g):
            inner = on_points(nt, line(nt, 7, (0, 1, 0)), ball(nt))
            mid = on_points(nt, line(nt, 5, (0, 0, 3)), inner, Rotation=(0.4, 0, 0))
            return on_points(nt, line(nt, 11, (9, 0, 0)), mid, Scale=(1, 1.5, 1))
        self.nodes("Nest", build).rotation_euler = (0.2, 0.5, 1)
        r = self.agrees()
        self.assertEqual(r["instances"], 7 * 5 * 11)
        self.assertEqual(r["other_instancers"][0]["nested_levels"], 3)

    def test_objects_and_collections_as_copies(self):
        col = bpy.data.collections.new("Kit")
        col.instance_offset = (1, 0, 0)
        a = self.add("A", self.box("A"), (0, 0, 2), col)
        self.add("B", self.box("B", 0.5), (3, 0, 0), col).rotation_euler = (0, 0, 0.7)
        hidden = self.add("Hidden", self.box("H"), (0, 5, 0), col)
        hidden.hide_render = hidden.hide_viewport = True

        def info(kind, socket, value):
            def build(nt, g):
                n = nt.nodes.new(kind)
                n.inputs[socket].default_value = value
                if "As Instance" in n.inputs:
                    n.inputs["As Instance"].default_value = True
                join = nt.nodes.new("GeometryNodeJoinGeometry")
                nt.links.new(on_points(nt, line(nt, 6, (4, 0, 0)), next(s for s in n.outputs if s.type == "GEOMETRY")), join.inputs[0])
                nt.links.new(g, join.inputs[0])  # and the object's own shape
                return join.outputs[0]
            return build
        self.nodes("Of object", info("GeometryNodeObjectInfo", "Object", a))
        self.nodes("Of collection", info("GeometryNodeCollectionInfo", "Collection", col), at=(0, 20, 0))
        for i in range(3):
            e = self.add(f"Set {i}", None, (0, -10 * i, 0))
            e.instance_type, e.instance_collection = "COLLECTION", col
        r = self.agrees()
        self.assertEqual(r["instances"], 6 + 12 + 6)
        self.assertEqual(r["other_triangles"], 24)

    def test_copies_on_a_parents_points(self):
        me = bpy.data.meshes.new("P")
        me.from_pydata([(i * 3, 0, 0) for i in range(9)], [], [])
        parent = self.add("Points", me)
        parent.instance_type = "VERTS"
        self.add("Child", self.box("Child"), (50, 0, 0)).parent = parent
        self.assertEqual(self.agrees()["instances"], 9)

    def test_plain_objects_modifiers_text_and_curves(self):
        o = self.add("Smooth", self.box())
        s = o.modifiers.new("s", "SUBSURF")
        s.levels = s.render_levels = 2
        self.add("Text", bpy.data.curves.new("T", "FONT"), (5, 0, 0)).data.body = "Orbit"
        c = bpy.data.curves.new("C", "CURVE")
        c.dimensions, c.bevel_depth = "3D", 0.1
        sp = c.splines.new("POLY")
        sp.points.add(3)
        for i, p in enumerate(sp.points):
            p.co = (i, i * i, 0, 1)
        self.add("Cable", c, (0, 9, 0))
        r = W.op_world_report({})
        _copies, tris, realized, _lo, _hi = walk()
        self.assertEqual(r["triangles_on_screen_side"], tris + realized)
        self.assertEqual(r["instances"], 0)

    def test_what_is_not_known_is_null_and_named(self):
        self.nodes("Belt", lambda nt, g: on_points(nt, line(nt, 50, (1, 0, 0)), ball(nt)))
        off = self.nodes("Off here", lambda nt, g: on_points(nt, line(nt, 70, (1, 0, 0)), ball(nt)))
        off.hide_viewport = True
        r = W.op_world_report({})
        self.assertIsNone(r["instances"])
        self.assertEqual(r["instances_counted"], 50)
        self.assertFalse(r["complete"])
        self.assertEqual([u["object"] for u in r["not_counted"]], ["Off here"])
        off.hide_viewport = False
        self.assertEqual(W.op_world_report({})["instances"], 120)
        # A particle system that shows fewer in the viewport than in the render.
        rock = self.add("Rock", self.box("R"), (0, 0, 90))
        p = self.add("Dust", self.box("D"), (0, 0, 50))
        p.modifiers.new("p", "PARTICLE_SYSTEM")
        s = p.particle_systems[0].settings
        s.count, s.frame_start, s.frame_end, s.lifetime, s.render_type, s.instance_object, s.display_percentage = 40, 1, 1, 100, "OBJECT", rock, 25
        bpy.context.scene.frame_set(3)
        r = W.op_world_report({})
        self.assertIsNone(r["instances"])
        self.assertIn("25%", r["not_counted"][0]["why"])
        s.display_percentage = 100
        bpy.context.scene.frame_set(4)
        self.agrees()

    def test_a_changed_layer_setting_is_read(self):
        """Blender 5.3 keeps modifier inputs in a new place; the report used to read the default instead."""
        self.add("Floor", W._build_mesh("Floor", [(0, 0, 0), (100, 0, 0), (100, 100, 0), (0, 100, 0)], [0, 1, 2, 3], [4]))
        self.add("Rock", self.box("Rock"), (0, 0, -50))
        ops.op_set_camera({"location": [0, 0, 5], "target": [50, 50, 0]})
        W.op_scatter({"name": "Rocks", "objects": ["Rock"], "surface": "Floor", "count": 400})
        o = bpy.data.objects["Rocks"]
        md = o.modifiers["World Scatter"]
        key = next(i.identifier for i in md.node_group.interface.items_tree if i.name == "Cull Distance")
        getattr(md.properties.inputs, key).value = 60
        o.update_tag()
        r = W.op_world_report({})
        self.assertEqual(r["instances_drawn"], walk()[0])
        self.assertLess(r["instances_drawn"], 400)
        self.assertTrue(r["complete"])

    def test_a_million_copies_are_counted_quickly(self):
        import time
        self.nodes("Belt", lambda nt, g: on_points(nt, line(nt, 1_000_000, (0.01, 0, 0)), ball(nt)))
        bpy.context.evaluated_depsgraph_get().update()
        t = time.time()
        r = W.op_world_report({})
        took = time.time() - t
        self.assertEqual((r["instances"], r["triangles_on_screen_side"], r["triangles_stored"]), (1_000_000, 80_000_000, 80))
        self.assertLess(took, 10)
        print(f"  counted 1,000,000 copies in {took:.2f} s")


class Limits(Base):
    def setUp(self):
        super().setUp()
        self.add("Floor", W._build_mesh("Floor", [(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)], [0, 1, 2, 3], [4]))
        self.add("Rock", self.box("Rock", 0.1), (0, 0, -5))
        bpy.context.view_layer.update()

    def everything(self):
        return sorted((o.name, len(o.data.vertices) if o.type == "MESH" else 0, tuple(map(tuple, o.matrix_world))) for o in bpy.data.objects), \
            sorted(m.name for m in bpy.data.meshes), sorted(n.name for n in bpy.data.node_groups), sorted(c.name for c in bpy.data.collections)

    def refused(self, args, text):
        before = self.everything()
        with self.assertRaises(ops.OpError) as e:
            W.op_scatter({"objects": ["Rock"], "surface": "Floor", **args})
        self.assertIn(text, str(e.exception))
        self.assertEqual(self.everything(), before, "a refused call left something behind")

    def test_max_holds_against_count(self):
        for count in (2, 3):
            self.assertEqual(W.op_scatter({"name": f"L{count}", "objects": ["Rock"], "surface": "Floor", "count": count, "max": 3})["instances"], count)
        self.refused({"name": "Over", "count": 4, "max": 3}, "over max 3")
        self.refused({"name": "L3", "count": 5, "max": 3, "replace": True}, "nothing was made")
        self.assertEqual(len(bpy.data.objects["L3"].data.vertices), 3)
        self.assertEqual(W.op_scatter({"name": "Free", "objects": ["Rock"], "surface": "Floor", "count": 5})["instances"], 5)

    def test_max_holds_against_density_and_spacing(self):
        self.refused({"name": "D", "density": 1, "max": 99}, "over max 99")
        self.assertEqual(W.op_scatter({"name": "D", "objects": ["Rock"], "surface": "Floor", "density": 1, "max": 100})["instances"], 100)
        self.refused({"name": "D", "density": 1, "max": 99, "replace": True, "slope": [0, 10]}, "over max 99")
        self.refused({"name": "G", "min_distance": 1, "max": 5}, "over max 5")

    def test_too_much_for_the_memory_is_refused_first(self):
        real = W._memory
        W._memory = lambda: 1e9
        try:
            tracemalloc.start()
            self.refused({"name": "Big", "count": 4_000_000}, "GB")
            peak = tracemalloc.get_traced_memory()[1]
            tracemalloc.stop()
        finally:
            W._memory = real
        self.assertLess(peak, 20e6, "refused before the points were allocated")

    def test_the_memory_estimate_is_not_too_low(self):
        rows = {}
        for label, rules in (("plain", {}), ("rules", {"slope": [0, 20], "clump": {"size": 3}}), ("spaced", {"min_distance": 0.004})):
            tracemalloc.start()
            W.op_scatter({"name": "M", "objects": ["Rock"], "surface": "Floor", "density": 5000, "seed": 3, "replace": True, **rules})
            rows[label] = tracemalloc.get_traced_memory()[1] / 500_000
            tracemalloc.stop()
        print("  peak bytes per candidate:", {k: round(v) for k, v in rows.items()})
        self.assertLess(max(rows["plain"], rows["rules"]), W.BYTES_PER_TRY)
        self.assertLess(rows["spaced"], W.BYTES_PER_SPACED_TRY)
        self.assertGreater(rows["plain"], W.BYTES_PER_TRY / 2)


class SceneCheck(Base):
    def test_left_out_objects_are_named(self):
        me = self.box("Small", 0.1)
        for i in range(230):
            self.add(f"Bolt {i:03d}", me, (i % 20, i // 20, 0))
        ops.op_set_camera({"location": [10, -20, 20], "target": [10, 5, 0]})
        r = C.op_scene_check({"picture": False})
        self.assertEqual(len(r["objects"]), 200)
        self.assertEqual(r["not_measured"], 30)
        self.assertEqual(len(r["left_out"]), 10)
        self.assertAlmostEqual(r["measured_share"], 200 / 230, places=3)
        self.assertTrue(any("30 of 230" in w for w in r["warnings"]), r["warnings"])

    def test_copies_are_seen(self):
        self.nodes("Belt", lambda nt, g: on_points(nt, line(nt, 1000, (0.01, 0, 0)), ball(nt)))
        ops.op_set_camera({"location": [5, -20, 5], "target": [5, 0, 0]})
        r = C.op_scene_check({"picture": False})
        self.assertEqual(r["copies"], [{"made_by": "Belt", "instances": 1000, "checked": 160, "in_frame": 1.0}])
        self.assertFalse(any("nothing to see" in w or "no object is in the frame" in w for w in r["warnings"]), r["warnings"])
        self.assertNotIn("not_measured", r)

    def test_a_render_only_object_is_not_forgotten(self):
        self.add("Seen", self.box())
        self.add("Render only", self.box("R")).hide_viewport = True
        ops.op_set_camera({"location": [5, -5, 5], "target": [0, 0, 0]})
        r = C.op_scene_check({"picture": False})
        self.assertEqual([x["name"] for x in r["left_out"]], ["Render only"])


args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
suite = unittest.defaultTestLoader.loadTestsFromNames(args, sys.modules[__name__]) if args else unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
result = unittest.TextTestRunner(verbosity=2).run(suite)
if not result.wasSuccessful():
    raise SystemExit(1)
