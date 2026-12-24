"""Blender-side proof for the space toolset: the ground of a planet, what a stale write does, copies of a marker,
and moves that Blender's numbers cannot hold. Distances are worked out here in double precision, on their own.

    "$BLENDER_PATH" -b --factory-startup --python-exit-code 1 --python tests/space_blender.py -- [TestClass ...]
"""
# proof: in-blender
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
from gpu_mcp_bridge import ops
from gpu_mcp_bridge import ops_space as S

TMP = tempfile.TemporaryDirectory()
ops.WORKSPACE = str(Path(TMP.name).resolve())
R = 6371e3


def cube(name, at=(0, 0, 0)):
    me = bpy.data.meshes.new(name)
    v = [(a, b, c) for c in (-.5, .5) for a, b in ((-.5, -.5), (.5, -.5), (.5, .5), (-.5, .5))]
    me.from_pydata(v, [], [(3, 2, 1, 0), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)])
    o = bpy.data.objects.new(name, me)
    o.location = at
    bpy.context.scene.collection.objects.link(o)
    return o


def row(pid, at=(0, 0, 0), turn=(1, 0, 0, 0), scale=(1, 1, 1), **more):
    return {"id": pid, "at": list(at), "turn": list(turn), "scale": list(scale), **more}


class Base(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.rev = 0

    def write(self, *rows, expected=None, **more):
        got = S.op_space_write({"expected": self.rev if expected is None else expected, "record": json.dumps({"revision": self.rev + 1}), "places": list(rows), **more})
        self.rev += 1
        return got

    def refused(self, word, call, *a, **k):
        with self.assertRaises(ops.OpError) as e:
            call(*a, **k)
        self.assertIn(word, str(e.exception))


class Ground(Base):
    def ball(self, **more):
        self.write(row("Port"))
        S.op_space_mesh({"shape": "ball", "into": "Port", "name": "Ground", "radius": R, "near": 5.0, "turn": np.eye(3).tolist(), "drop": 0.0, **more})
        o = bpy.data.objects["Ground"]
        co = np.empty(len(o.data.vertices) * 3, np.float32)
        o.data.vertices.foreach_get("co", co)
        return o, co.reshape(-1, 3).astype(float)

    def test_the_ground_is_true_where_people_stand(self):
        _, co = self.ball()
        # Distance to the true sphere, written so that nothing large is subtracted: |p|^2 + 2Rz = 0 on it.
        off = np.abs((co ** 2).sum(1) + 2 * R * co[:, 2]) / (2 * R)
        away = np.linalg.norm(co, axis=1)
        near = float(off[away < 1000].max())
        print("   ground within 1 km is off by", near, "m; anywhere", off.max())
        self.assertLess(near, 1e-5)
        self.assertLess(float(off.max()), 1.0)
        # The same planet made around its own middle is off by decimeters right underfoot.
        plain = np.float32(co + [0, 0, R]).astype(float) - [0, 0, R]
        self.assertGreater(float(np.abs(plain[away < 1000, 2] - co[away < 1000, 2]).max()), 0.05)

    def test_flat_faces_stay_close_to_the_round_ground(self):
        o, co = self.ball()
        mids = np.array([co[list(p.vertices)].mean(0) for p in o.data.polygons])
        sink = np.abs((mids ** 2).sum(1) + 2 * R * mids[:, 2]) / (2 * R)
        away = np.linalg.norm(mids, axis=1)
        self.assertLess(float(sink[away < 1000].max()), 0.002)

    def test_a_ball_is_closed_and_faces_out(self):
        import bmesh
        o, _ = self.ball()
        bm = bmesh.new()
        bm.from_mesh(o.data)
        self.assertTrue(all(e.is_manifold for e in bm.edges))
        bm.free()
        c = np.array([0, 0, -R])
        self.assertTrue(all(np.dot(p.normal, np.array(p.center) - c) > 0 for p in o.data.polygons))

    def test_making_it_again_keeps_the_artists_material_and_place(self):
        o, _ = self.ball()
        o.data.materials.append(bpy.data.materials.new("Sea"))
        o.location.x = 7
        S.op_space_mesh({"shape": "ball", "into": "Port", "name": "Ground", "radius": R * 2, "near": 5.0, "turn": np.eye(3).tolist(), "drop": -3.0})
        self.assertEqual((o.data.materials[0].name, o.location.x, o.location.z), ("Sea", 7, -3))
        o.data.vertices[5].co.z += 1  # somebody sculpts
        self.refused("changed by hand", S.op_space_mesh, {"shape": "ball", "into": "Port", "name": "Ground", "radius": R, "near": 5.0, "turn": np.eye(3).tolist()})


class Writing(Base):
    def test_a_stale_write_changes_nothing(self):
        cube("Ship")
        self.write(row("Port", (1, 2, 3)), hang=["Ship"], into="Port")
        self.refused("changed while", self.write, row("Port", (9, 9, 9)), expected=0)
        self.assertEqual(tuple(bpy.data.objects["Port"].location), (1, 2, 3))

    def test_one_wrong_name_and_nothing_happens(self):
        cube("Ship")
        self.refused("no object", self.write, row("Port"), hang=["Ship", "Shp"], into="Port")
        self.assertIsNone(bpy.data.objects["Ship"].parent)
        self.assertNotIn("Port", bpy.data.objects)
        self.assertNotIn(S.RECORD, bpy.context.scene)

    def test_stay_keeps_a_thing_where_it_is_seen(self):
        o = cube("Ship", (4, 5, 6))
        o.rotation_euler = (0.3, 0.2, 0.1)
        bpy.context.view_layer.update()
        was = o.matrix_world.copy()
        self.write(row("Port", (10, 0, 0), (math.cos(.4), 0, 0, math.sin(.4))), hang=["Ship"], into="Port", stay=True)
        self.assertLess(max(abs(a - b) for p, q in zip(was, o.matrix_world) for a, b in zip(p, q)), 2e-6)
        k = cube("Keyed")
        k.keyframe_insert("location", frame=1)
        self.refused("animated", self.write, hang=["Keyed"], into="Port", stay=True)
        child = cube("Mast")
        child.parent = o
        self.refused("hangs from Ship", self.write, hang=["Mast"], into="Port")

    def test_a_copy_of_a_marker_is_not_taken_for_it(self):
        cube("Ship")
        self.write(row("Port", (1, 0, 0)), hang=["Ship"], into="Port")
        a = bpy.data.objects["Port"]
        b = a.copy()
        bpy.context.scene.collection.objects.link(b)
        a.name = "Zz harbor"
        got = S.op_space_read({})
        self.assertEqual((got["anchors"]["Port"]["object"], got["duplicates"]), ("Zz harbor", [b.name]))

    def test_a_hand_is_told_from_rounding(self):
        self.write(row("Port", (0.1, 123456.789, 1e11), (0.9, 0.1, 0.3, 0.3)))
        self.assertEqual(set(S.op_space_read({})["anchors"]["Port"]) & {"moved", "turned", "scaled", "keys"}, set())
        bpy.data.objects["Port"].location.x += 0.01
        got = S.op_space_read({})["anchors"]["Port"]
        self.assertAlmostEqual(got["moved"][0], 0.01, places=6)
        self.assertEqual(got["moved"][1:], [0, 0])

    def test_what_moves_with_the_origin_is_named(self):
        m = bpy.data.materials.new("World stripes")
        m.use_nodes = True
        t = m.node_tree
        t.links.new(t.nodes.new("ShaderNodeNewGeometry").outputs["Position"], next(n for n in t.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled").inputs["Base Color"])
        o = cube("Wall")
        o.data.materials.append(m)
        c = cube("Flag")
        c.modifiers.new("Cloth", "CLOTH")
        got = S.op_space_read({})
        self.assertEqual((got["world_textures"], got["simulated"], got["loose_count"]), (["World stripes"], ["Flag"], 2))


class FarMoves(Base):
    """transform, without the space toolset."""

    def move(self, far, by):
        o = cube("Mark", (far, 0, 0))
        bpy.context.view_layer.update()
        return o, lambda: ops.op_transform({"name": o.name, "move_by": [by, 0, 0]})

    def test_a_lost_millimeter_is_refused(self):
        o, go = self.move(1e6, 0.001)
        self.refused("space_place", go)
        self.assertEqual(o.location.x, 1e6)

    def test_a_bent_millimeter_is_measured(self):
        o, go = self.move(8192, 0.001)
        self.assertEqual(go()["moved_by_measured"][0], 0.0009765625)

    def test_near_the_origin_nothing_is_said(self):
        o, go = self.move(100, 0.001)
        self.assertNotIn("moved_by_measured", go())


if __name__ == "__main__":
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    r = unittest.main(argv=["space_blender", *argv], exit=False, verbosity=2).result
    sys.exit(0 if r.wasSuccessful() else 1)
