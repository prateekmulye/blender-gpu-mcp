"""The destruct toolset measured in real Blender, against geometry and physics worked out here.

    blender -b --factory-startup --python-exit-code 1 -P tests/destruct_blender.py [-- TestName ...]
"""
# proof: in-blender
import math
import sys
import tempfile
import unittest
from pathlib import Path

import bpy
import bmesh
import numpy as np
from mathutils import Matrix, Vector, noise
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
from gpu_mcp_bridge import ops

RAY = Vector((0.31, 0.47, 0.83)).normalized()


def do(op, **args):
    return ops.OPS[op](args)


def box(name, dims=(1, 1, 1), at=(0, 0, 0)):
    do("add_primitive", kind="cube", name=name, size=1, location=list(at), scale=list(dims))
    return bpy.data.objects[name]


def floor(z=0.0):
    do("add_primitive", kind="plane", name="Floor", size=60, location=[0, 0, z])
    do("rigid_body", objects=["Floor"], type="passive", shape="mesh")


def pieces(group):
    return [o for o in bpy.data.collections[group].objects if o.get("bgmcp_piece")]


def world_bm(o):
    bm = bmesh.new()
    bm.from_mesh(o.data)
    bm.transform(o.matrix_world if o.matrix_world != Matrix() else Matrix.Translation(o.location))
    return bm


def volume(o):
    bm = world_bm(o)
    try:
        return bm.calc_volume(signed=True), all(e.is_manifold for e in bm.edges)
    finally:
        bm.free()


def inside(tree, p):
    n, q = 0, Vector(p)
    while True:
        h = tree.ray_cast(q, RAY)
        if h[0] is None:
            return n % 2 == 1
        n, q = n + 1, h[0] + RAY * 1e-6


def at_frame(f, objs):
    bpy.context.scene.frame_set(f)
    dg = bpy.context.evaluated_depsgraph_get()
    return [o.evaluated_get(dg).matrix_world.copy() for o in objs]


def state():
    """Everything a refused call could have left behind."""
    return {k: sorted((x.name, x.users) for x in getattr(bpy.data, k)) for k in ("objects", "meshes", "materials", "collections", "scenes", "node_groups", "actions")} \
        | {"hidden": sorted(o.name for o in bpy.data.objects if o.hide_viewport or o.hide_render)}


class Base(unittest.TestCase):
    def setUp(self):
        ops.op_reset_scene({})
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        ops.WORKSPACE = d.name
        self.dir = d.name

    def refuse(self, text, op, **args):
        before = state()
        with self.assertRaisesRegex(ops.OpError, text):
            do(op, **args)
        self.assertEqual(state(), before, "a refused call changed the scene")

    def smash(self):
        floor()
        box("Wall", (2, 0.2, 1.6), (0, 0, 0.8))
        do("fracture", object="Wall", pieces=60, pattern="impact", at=[[0, 0, 0.9]])
        do("fracture_bond", group="Wall pieces", anchor=["-z"])
        do("strike", at=[0, -0.1, 0.9], **{"from": [0, -6, 1.2]}, speed=14, frame=20)


class Fracture(Base):
    def check_solid(self, group, total):
        got = 0
        for p in pieces(group):
            v, closed = volume(p)
            self.assertTrue(closed, f"{p.name} is not closed")
            self.assertGreater(v, 0)
            got += v
        self.assertLess(abs(got - total) / total, 1e-3)

    def test_every_pattern_keeps_the_volume_and_closes_every_piece(self):
        for pattern in ("chunks", "impact", "glass", "splinters", "bricks"):
            for rough in (0, 0.8):
                n = f"{pattern}{rough}"
                box(n, (1.2, 0.2, 0.9))
                do("fracture", object=n, pattern=pattern, pieces=40, roughness=rough)
                self.check_solid(f"{n} pieces", 1.2 * 0.2 * 0.9)

    def test_curved_hollow_turned_and_scaled_solids(self):
        do("add_primitive", kind="torus", name="Ring", size=1)
        ring = volume(bpy.data.objects["Ring"])[0]
        do("fracture", object="Ring", pieces=30)
        self.check_solid("Ring pieces", ring)
        # A shell with a small cavity: cells that swallow the whole cavity must keep it.
        me = bpy.data.meshes.new("Hollow")
        bm = bmesh.new()
        bmesh.ops.create_icosphere(bm, subdivisions=3, radius=1)
        r = bmesh.ops.create_icosphere(bm, subdivisions=2, radius=0.12)
        bmesh.ops.reverse_faces(bm, faces=list({f for v in r["verts"] for f in v.link_faces}))
        bmesh.ops.translate(bm, verts=r["verts"], vec=(0.4, 0.1, 0))
        want = bm.calc_volume(signed=True)
        bm.to_mesh(me)
        bm.free()
        o = bpy.data.objects.new("Hollow", me)
        bpy.context.collection.objects.link(o)
        do("fracture", object="Hollow", pieces=3, roughness=0)
        self.check_solid("Hollow pieces", want)
        # Turned, mirrored and unevenly scaled.
        b = box("Odd", (1, 1, 1))
        b.scale, b.rotation_euler, b.location = (-2, 0.5, 1), (0.4, 0.7, 1.1), (3, 2, 1)
        do("fracture", object="Odd", pieces=25)
        self.check_solid("Odd pieces", 1.0)
        c = np.mean([np.array(p.location) * p["bgmcp_volume"] for p in pieces("Odd pieces")], axis=0) * len(pieces("Odd pieces"))
        self.assertLess(np.linalg.norm(c - np.array((3, 2, 1))), 2e-3)

    def test_rough_pieces_fit_with_no_gap_and_no_overlap(self):
        box("Block")
        do("fracture", object="Block", pieces=30, roughness=0.8)
        trees = []
        for p in pieces("Block pieces"):
            bm = world_bm(p)
            trees.append(BVHTree.FromBMesh(bm))
            bm.free()
        pts = np.random.default_rng(1).uniform(-0.499, 0.499, (3000, 3))
        owners = [sum(inside(t, p) for t in trees) for p in pts]
        self.assertGreaterEqual(owners.count(1), 2997)  # a point can fall within rounding of a face

    def test_the_same_seed_breaks_the_same_way_in_a_new_session(self):
        box("Block")

        def shape(state):
            noise.seed_set(state)  # Blender starts every session with a different one
            do("fracture", object="Block", pieces=12, roughness=0.8, seed=3, replace=True)
            return np.concatenate([[(p.matrix_basis @ v.co)[:] for v in p.data.vertices] for p in sorted(pieces("Block pieces"), key=lambda p: p.name)])
        self.assertEqual(np.abs(shape(5) - shape(6)).max(), 0)

    def test_joined_parts_that_overlap_become_one_solid(self):
        box("A")
        box("B", (1, 1, 1), (0.4, 0.3, 0.2))
        do("set_material", name="A", base_color=[1, 0, 0, 1])
        do("join", names=["A", "B"], into="A")
        do("fracture", object="A", pieces=20, roughness=0.3)
        self.check_solid("A pieces", 2 - 0.6 * 0.7 * 0.8)
        self.assertIn("rest_position", pieces("A pieces")[0].data.attributes)

    def test_outside_keeps_its_look_and_the_break_gets_the_inside_color(self):
        o = box("Painted")
        do("set_material", name="Painted", base_color=[1, 0, 0, 1])
        red = o.data.materials[0]
        for lo in o.data.loops:  # UV = position, so any drift shows
            c = o.data.vertices[lo.vertex_index].co
            o.data.uv_layers.active.data[lo.index].uv = (c.x + 2 * c.y, c.z)
        do("fracture", object="Painted", pieces=20, inner_color=[0, 1, 0])
        seen = {"in": 0, "out": 0}
        for p in pieces("Painted pieces"):
            me = p.data
            for f in me.polygons:
                if f.area < 1e-5:
                    continue
                on_skin = any(all(abs(abs((me.vertices[v].co + p.location)[k]) - 0.5) < 1e-4 for v in f.vertices) for k in range(3))
                self.assertEqual(me.materials[f.material_index] == red, on_skin)
                seen["out" if on_skin else "in"] += 1
                if on_skin:
                    for li in f.loop_indices:
                        c = me.vertices[me.loops[li].vertex_index].co + p.location
                        uv = me.uv_layers.active.data[li].uv
                        self.assertLess(abs(uv.x - (c.x + 2 * c.y)) + abs(uv.y - c.z), 1e-3)
        self.assertGreater(min(seen.values()), 40)

    def test_patterns_do_what_they_are_named_for(self):
        box("I", (2, 0.2, 2))
        do("fracture", object="I", pattern="impact", pieces=120, at=[[-0.6, 0, 0.5]], focus=0.25)
        d = [((p.location - Vector((-0.6, 0, 0.5))).length, p["bgmcp_volume"]) for p in pieces("I pieces")]
        near, far = [v for r, v in d if r < 0.3], [v for r, v in d if r > 0.9]
        self.assertGreater(np.median(far) / np.median(near), 5)
        # Glass cracks run straight through the pane, outward from the hit and around it.
        box("G", (2, 0.02, 2))
        do("fracture", object="G", pattern="glass", pieces=90, at=[[0.2, 0, 0.1]])
        along = []
        for p in pieces("G pieces"):
            for f in p.data.polygons:
                mid = p.location + f.center
                if max(abs(mid.x), abs(mid.z)) < 0.99 and abs(f.normal.y) < 0.9:
                    self.assertLess(abs(f.normal.y), 1e-3)
                    r = Vector((mid.x - 0.2, 0, mid.z - 0.1)).normalized()
                    along.append(abs(r.dot(f.normal)))
        share = np.mean([a < 0.35 or a > 0.94 for a in along])  # 45% if the cracks ran at random
        self.assertGreater(share, 0.65)
        box("W", (0.3, 0.3, 2))
        do("fracture", object="W", pattern="splinters", grain="z", pieces=40, roughness=0)
        ratio = [p.dimensions.z / max(p.dimensions.x, p.dimensions.y) for p in pieces("W pieces")]
        self.assertGreater(np.median(ratio), 4)
        box("B", (1.1, 0.1, 0.75))
        do("fracture", object="B", pattern="bricks", brick_size=[0.22, 0.075])
        bpy.context.view_layer.update()
        size = sorted(tuple(round(x, 3) for x in p.dimensions) for p in pieces("B pieces"))
        self.assertEqual((size.count((0.22, 0.1, 0.075)), size.count((0.11, 0.1, 0.075)), len(size)), (45, 10, 55))

    def test_mass_seed_replace_refine_and_remove(self):
        o = box("Block")
        shape = lambda: sorted(tuple(round(x, 5) for x in p.location) for p in pieces("Block pieces"))
        do("fracture", object="Block", pieces=20, material="stone", seed=3)
        self.assertAlmostEqual(sum(p.rigid_body.mass for p in pieces("Block pieces")) / 2700, 1, 3)
        first = shape()
        self.assertTrue(o.hide_render and o.hide_viewport)
        do("fracture", object="Block", pieces=20, material="stone", seed=3, replace=True)
        self.assertEqual(shape(), first)
        do("fracture", object="Block", pieces=20, material="stone", seed=4, replace=True)
        self.assertNotEqual(shape(), first)
        r = do("fracture", group="Block pieces", refine_at=[0.5, 0.5, 0.5], refine_radius=0.4, pieces=5)
        self.assertEqual(r["pieces"], 20 - r["broken_further"] + r["new_pieces"])
        self.check_solid("Block pieces", 1.0)
        do("fracture", group="Block pieces", remove=True)
        self.assertEqual([x.name for x in bpy.data.objects], ["Block"])
        self.assertFalse(o.hide_render or o.hide_viewport)
        self.assertEqual(len(bpy.data.meshes), 1)

    def test_open_sheet_needs_thickness(self):
        do("add_primitive", kind="plane", name="Pane", size=2)
        self.refuse("not a closed solid", "fracture", object="Pane")
        do("fracture", object="Pane", pattern="glass", thickness=0.01)
        self.check_solid("Pane pieces", 0.04)

    def test_bad_input_is_refused_and_changes_nothing(self):
        box("Block")
        do("add_primitive", kind="monkey", name="Head", size=1)  # eyes are separate open shells
        self.refuse("not a closed solid", "fracture", object="Head")
        self.refuse("only steers", "fracture", object="Block", pattern="chunks", at=[[0, 0, 0]])
        self.refuse("no material", "fracture", object="Block", inner_material="Nope")
        self.refuse("larger brick_size", "fracture", object="Block", pattern="bricks", brick_size=[0.01, 0.01])
        self.refuse("no fracture group", "fracture_bond", group="Block pieces")
        self.refuse("nothing to bake", "destruct_bake", frames=[1, 10])
        do("fracture", object="Block", pieces=8)
        self.refuse("pass replace", "fracture", object="Block")
        self.refuse("already a piece", "fracture", object=pieces("Block pieces")[0].name)
        self.refuse("not both", "crumble", group="Block pieces", at=[0, 0, 0], direction=[0, 0, 1])
        self.refuse("needs from", "strike", at=[0, 0, 0])
        self.refuse("no pieces within radius", "strike", kind="blast", group="Block pieces", at=[50, 0, 0])
        self.refuse("destruct_bake first", "impact_debris", group="Block pieces")


class Bonds(Base):
    def test_bond_area_is_the_real_contact_area(self):
        box("B", (1.1, 0.1, 0.75))
        do("fracture", object="B", pattern="bricks", brick_size=[0.22, 0.075], material="brick")
        r = do("fracture_bond", group="B pieces")
        # 9 bed joints right across, 4 upright joints in 5 rows and 5 in the other 5.
        self.assertLess(abs(r["contact_area_m2"] / (9 * 1.1 * 0.1 + 45 * 0.1 * 0.075) - 1), 0.02)
        box("C")
        do("fracture", object="C", pieces=40, roughness=0)
        cut = 0
        for p in pieces("C pieces"):
            inner = p.data.attributes["bgmcp_inner"].data
            cut += sum(f.area for f in p.data.polygons if inner[f.index].value)
        r = do("fracture_bond", group="C pieces")
        self.assertLess(abs(r["contact_area_m2"] / (cut / 2) - 1), 0.05)

    def hang(self, share, fps, substeps):
        """A block hung from another by one bond with `share` of the strength its weight needs."""
        ops.op_reset_scene({})
        bpy.context.scene.render.fps = fps
        box("Post", (0.2, 0.2, 1))
        do("fracture", object="Post", pattern="bricks", brick_size=[1, 0.5], density=1000)
        # weight of the lower half: 0.02 m3 x 1000 x 9.81 N over 0.04 m2
        need = 0.02 * 1000 * 9.81 / 0.04 / 1000
        r = do("fracture_bond", group="Post pieces", strength_kpa=need * share, vary=0, anchor=["z"], asleep=False)
        self.assertEqual((r["bonds"], r["anchored"]), (1, 1))
        return do("destruct_bake", frames=[1, fps], keys=False, substeps=substeps)["bonds_torn"]

    def test_a_bond_carries_its_load_and_snaps_above_it(self):
        for fps, sub in ((24, 20), (24, 60), (60, 10), (25, 7)):
            self.assertEqual((self.hang(1.15, fps, sub), self.hang(0.85, fps, sub)), (0, 1), f"{fps} fps, {sub} substeps")

    def test_a_bonded_wall_stands_and_an_unbonded_one_falls(self):
        floor()
        box("Wall", (2, 0.2, 1.6), (0, 0, 0.8))
        for seed in (0, 8, 5):  # 0 and 8 shave crumbs off a piece, which once left it with an outline that pushed its neighbours
            do("fracture", object="Wall", pieces=60, material="concrete", seed=seed, replace=True)
            r = do("fracture_bond", group="Wall pieces", anchor=["-z"], asleep=False)
            self.assertNotIn("not_connected_to_an_anchor", r)
            still = do("destruct_bake", frames=[1, 48], keys=False)
            self.assertEqual((still["moved"], still["bonds_torn"]), (0, 0), seed)
        do("fracture_bond", group="Wall pieces", strength_kpa=0.01, anchor=["-z"], asleep=False)
        weak = do("destruct_bake", frames=[1, 48], keys=False)
        self.assertGreater(weak["moved"], 20)
        self.assertIn("do not carry the load", weak["warning"])

    def test_torn_pieces_still_collide(self):
        box("Post", (0.4, 0.4, 1), (0, 0, 0.5))
        do("fracture", object="Post", pattern="bricks", brick_size=[1, 0.5])
        do("fracture_bond", group="Post pieces", anchor=["-z"], strength_kpa=0.001, asleep=False)
        do("destruct_bake", frames=[1, 60])
        top = max(pieces("Post pieces"), key=lambda p: p.location.z)
        self.assertLess(abs(at_frame(60, [top])[0].translation.z - 0.75), 0.02)  # else it falls through the lower half

    def test_clusters_break_into_clumps(self):
        def lumps(**kw):
            ops.op_reset_scene({})
            floor()
            box("Slab", (1.5, 1.5, 0.3), (0, 0, 2.5))
            do("fracture", object="Slab", pieces=70, roughness=0)
            do("fracture_bond", group="Slab pieces", strength_kpa=60, vary=0, **kw)
            r = do("destruct_bake", frames=[1, 36], keys=False)
            return r["bonds"] - r["bonds_torn"], r["bonds_torn"]
        plain, clumped = lumps(), lumps(clusters=6, cluster_strength=50)
        self.assertGreater(clumped[1], 5)
        self.assertGreater(clumped[0], plain[0] * 1.3)


class Motion(Base):
    def test_a_crumble_front_moves_at_its_speed(self):
        box("Tower", (0.4, 0.4, 4), (0, 0, 10))
        do("fracture", object="Tower", pieces=60, roughness=0)
        r = do("crumble", group="Tower pieces", direction=[0, 0, 1], frame=5, speed=2, ragged=0)
        do("destruct_bake", frames=[1, 60])
        ps = pieces("Tower pieces")
        start = [p.location.z for p in ps]
        low = min(start)
        first = {}
        for f in range(1, 61):
            for i, m in enumerate(at_frame(f, ps)):
                if i not in first and start[i] - m.translation.z > 1e-3:
                    first[i] = f
        self.assertEqual(len(first), len(ps))
        for i, f in first.items():
            due = 5 + (start[i] - low) / 2 * 24
            self.assertLess(abs(f - due), 1.6)
        self.assertGreater(r["last_frame"], 45)

    def test_share_leaves_the_rest_standing(self):
        box("Tower", (0.4, 0.4, 4), (0, 0, 10))
        do("fracture", object="Tower", pieces=40, roughness=0)
        do("crumble", group="Tower pieces", direction=[0, 0, 1], frame=3, speed=20, share=0.25)
        self.assertEqual(do("destruct_bake", frames=[1, 40])["moved"], 10)

    def test_a_projectile_arrives_on_time_at_its_speed(self):
        for speed in (6, 30):
            ops.op_reset_scene({})
            box("Block", (1, 1, 1))
            do("fracture", object="Block", pieces=10)
            do("fracture_bond", group="Block pieces", anchor=["x"])
            do("strike", at=[-0.5, 0, 0], **{"from": [-9, 0, 0]}, speed=speed, radius=0.2, frame=30)
            do("destruct_bake", frames=[1, 40], keys=False)
            r = do("destruct_bake", frames=[1, 40])
            ball = bpy.data.objects["Projectile"]
            x = {f: at_frame(f, [ball])[0].translation.x for f in (26, 27, 28, 29, 30)}
            self.assertLess(abs((x[28] - x[27]) * 24 / speed - 1), 0.01)
            self.assertLess(abs((x[29] - x[28]) * 24 / speed - 1), 0.03)  # free flight, after the keys let go
            self.assertLess(abs(x[30] + 0.7), 0.06)
            self.assertIn(r["first_motion"], (30, 31))

    def test_a_blast_throws_at_the_speed_asked(self):
        bpy.context.scene.gravity = (0, 0, 0)
        box("Block")
        do("fracture", object="Block", pieces=30, roughness=0)
        do("fracture_bond", group="Block pieces")
        do("strike", kind="blast", group="Block pieces", at=[0, 0, 0], speed=10, radius=4, lift=0, frame=8)
        do("destruct_bake", frames=[1, 20])
        ps = pieces("Block pieces")
        home = [p.location.copy() for p in ps]
        a, b, c = at_frame(8, ps), at_frame(12, ps), at_frame(13, ps)
        for h, m8, m12, m13 in zip(home, a, b, c):
            self.assertLess((m8.translation - h).length, 1e-4)
            v = (m13.translation - m12.translation) * 24
            want = 10 * (1 - h.length / 4)
            self.assertTrue(0.8 * want < v.length < 1.2 * want, (v.length, want))
            self.assertGreater(v.normalized().dot(h.normalized()), 0.98)

    def test_free_fall_hits_the_floor_when_it_should(self):
        floor()
        o = box("Block", (0.4, 0.4, 0.4), (0, 0, 5))
        do("fracture", object="Block", pattern="bricks", brick_size=[1, 0.2])
        do("fracture_bond", group="Block pieces", strength_kpa=1e6)
        r = do("destruct_bake", frames=[1, 60])
        due = 1 + math.sqrt(2 * 4.8 / 9.81) * 24
        self.assertTrue(-0.5 < r["strongest_hits"][0]["frame"] - due < 1.6)
        self.assertLess(abs(r["strongest_hits"][0]["at"][2]), 0.25)
        self.assertLess(abs(r["strongest_hits"][0]["speed_m_s"] / math.sqrt(2 * 9.81 * 4.8) - 1), 0.15)
        z = sorted(m.translation.z for m in at_frame(60, pieces("Block pieces")))
        self.assertLess(abs(z[0] - 0.1), 0.01)
        self.assertLess(abs(z[1] - 0.3), 0.015)
        self.assertTrue(o.hide_render)

    def test_keys_replay_the_simulation_and_the_physics_is_gone(self):
        self.smash()
        ps = pieces("Wall pieces")
        a = do("destruct_bake", frames=[1, 60], keys=False)
        b = do("destruct_bake", frames=[1, 60], keys=False)
        self.assertEqual({k: v for k, v in a.items() if k != "seconds"}, {k: v for k, v in b.items() if k != "seconds"})
        r = do("destruct_bake", frames=[1, 60])
        self.assertEqual((r["moved"], r["bonds_torn"], r["hits"]), (a["moved"], a["bonds_torn"], a["hits"]))
        self.assertTrue(all(p.rigid_body is None for p in ps))
        self.assertFalse([o for o in bpy.data.objects if o.rigid_body_constraint])
        self.assertGreater(r["moved"], 15)
        # Straight to a late frame, then again after playing from the start: no cache behind it.
        late = at_frame(60, ps)
        for f in range(1, 61, 7):
            at_frame(f, ps)
        for m, n in zip(late, at_frame(60, ps)):
            self.assertEqual(m, n)
        low = min((m @ v.co).z for m, p in zip(late, ps) for v in p.data.vertices)
        self.assertGreater(low, -0.03)
        # The untouched original shows until the break, then the pieces do.
        wall = bpy.data.objects["Wall"]
        f = r["original_swaps_out_at"]
        self.assertTrue(f <= r["first_motion"] <= 21)
        for frame, whole in ((1, True), (f - 1, True), (f, False), (60, False)):
            bpy.context.scene.frame_set(frame)
            self.assertEqual((not wall.hide_render, not ps[0].hide_render), (whole, not whole), frame)
        out = str(Path(self.dir, "again.blend"))
        do("save_blend", output=out)
        bpy.ops.wm.open_mainfile(filepath=out)
        for m, n in zip(late, at_frame(60, pieces("Wall pieces"))):
            self.assertLess((m.translation - n.translation).length, 1e-5)
        self.assertEqual(do("destruct_info")["groups"][0]["keyed_frames"], [1, 60])
        self.refuse("already keyed", "crumble", group="Wall pieces", at=[0, 0, 0])


    def test_playing_the_scene_after_any_change_does_not_crash(self):
        """Blender dies (not an exception) when a body or joint is deleted behind the physics world's back."""
        def play():
            for f in (1, 2, 3, 15, 22, 1, 2):
                bpy.context.scene.frame_set(f)
        self.smash()
        trial = {"frames": [1, 24], "keys": False}
        do("destruct_bake", **trial)
        do("fracture_bond", group="Wall pieces", strength_kpa=100)  # bonded again
        play()
        do("destruct_bake", **trial)
        do("fracture_bond", group="Wall pieces", remove=True)
        play()
        do("destruct_bake", **trial)
        do("fracture", group="Wall pieces", refine_at=[0, 0, 0.9], refine_radius=0.3)
        play()
        do("fracture_bond", group="Wall pieces")
        do("destruct_bake", **trial)
        bpy.context.scene.frame_set(20)  # looked at the end, then changed something: the pieces still count from where they were built
        self.assertGreater(do("crumble", group="Wall pieces", direction=[0, 0, -1], share=0.5)["bonds_released"], 5)
        play()
        do("fracture", object="Wall", pieces=20, replace=True)
        play()
        do("fracture_bond", group="Wall pieces")
        do("destruct_bake", **trial)
        do("strike", kind="blast", group="Wall pieces", at=[0, 0.3, 0.8], radius=1, frame=10)
        play()
        do("fracture_bond", group="Wall pieces")
        do("destruct_bake", **trial)
        do("fracture", group="Wall pieces", remove=True)
        play()
        do("fracture", object="Wall", pieces=20)
        do("fracture_bond", group="Wall pieces")
        do("destruct_bake", frames=[1, 24])
        play()
        ps = pieces("Wall pieces")
        end = at_frame(24, ps)
        start = at_frame(1, ps)  # hidden behind the original, and still where they belong
        self.assertGreater(max((a.translation - b.translation).length for a, b in zip(start, end)), 0.3)


    def test_links_and_bodies_cut_from_a_played_chain(self):
        """The hardest case for the crash above: removing them directly killed Blender in 7 runs of 8."""
        from gpu_mcp_bridge import ops_destruct
        for i in range(12):
            box(f"P{i}", (0.8, 0.8, 0.8), (i, 0, 6))
        do("rigid_body", objects=["P0"], type="passive")
        do("rigid_body", objects=[f"P{i}" for i in range(1, 12)], type="active")
        for i in range(11):
            do("rigid_connect", a=f"P{i}", b=f"P{i + 1}", type="hinge", name=f"J{i}")
        for f in range(1, 15):
            at_frame(f, [])
        for cut in (["J0"], ["J4", "J2"], ["P8", "P3"]):
            ops_destruct._free([bpy.data.objects[n] for n in cut])
            for f in (15, 16, 17, 18, 19, 1, 2, 3):
                at_frame(f, [])
        for f in range(1, 30):
            z = at_frame(f, [bpy.data.objects["P5"]])[0].translation.z
        self.assertTrue(-2 < z < 3, z)  # cut loose, it falls 6.7 m in 28 frames


class Debris(Base):
    def instances(self, o, frame):
        bpy.context.scene.frame_set(frame)
        dg = bpy.context.evaluated_depsgraph_get()
        return np.array([i.matrix_world.translation[:] for i in dg.object_instances if i.is_instance and i.parent and i.parent.original == o and i.object.type == "MESH"])

    def test_chips_and_dust_follow_the_impacts(self):
        self.smash()
        r = do("destruct_bake", frames=[1, 70])
        d = do("impact_debris", group="Wall pieces", chips=600, dust=40, dust_seconds=1)
        self.assertEqual(d["chips_come_to_rest"], 600)
        chips = bpy.data.objects["Wall pieces debris chips"]
        self.assertEqual(len(self.instances(chips, r["first_motion"] - 3)), 0)  # nothing before the hit
        self.assertEqual(len(self.instances(chips, 220)), 600)
        rest = self.instances(chips, 220)
        self.assertGreater(rest[:, 2].min(), -0.001)
        self.assertLess(rest[:, 2].max(), 0.05)
        self.assertLess(np.abs(rest - self.instances(chips, 260)).max(), 1e-5)
        for f in range(18, 80, 6):
            p = self.instances(chips, f)
            if len(p):
                self.assertGreater(p[:, 2].min(), -0.02)
        # The first flight of each chip is a real parabola from its birth.
        att = {k: np.array([x.vector[:] if hasattr(x, "vector") else x.value for x in chips.data.attributes[k].data]) for k in ("t0", "t1", "p0", "v0")}
        f = r["first_motion"] + 4
        t = f / 24
        alive = att["t0"] <= t
        first = (att["t1"] > t)[alive]
        dt = (t - att["t0"][alive])[:, None]
        want = att["p0"][alive] + att["v0"][alive] * dt + np.array([0, 0, -9.81]) * dt ** 2 / 2
        got = self.instances(chips, f)
        self.assertGreater(first.sum(), 30)
        self.assertLess(np.abs(got - want)[first].max(), 1e-3)
        # Every chip starts at the time and place of a recorded event.
        import json
        ev = np.array([[e[0] / 24, *e[2:5]] for e in json.loads(bpy.data.collections["Wall pieces"]["bgmcp_destruct"])["events"]])
        born = np.concatenate([att["t0"][:, None], att["p0"]], axis=1)
        near = np.array([np.min(np.where(np.abs(ev[:, 0] - b[0]) < 1e-3, np.linalg.norm(ev[:, 1:] - b[1:], axis=1), 9)) for b in born])
        self.assertLess(near.max(), 0.15)
        before = len(bpy.data.objects)
        do("impact_debris", group="Wall pieces", chips=600, dust=40)
        self.assertEqual(len(bpy.data.objects), before)
        do("impact_debris", group="Wall pieces", remove=True)
        self.assertFalse([o for o in bpy.data.objects if "debris" in o.name] or list(bpy.data.node_groups))

    def test_dust_shows_in_a_render_and_clears(self):
        self.smash()
        r = do("destruct_bake", frames=[1, 40])
        do("impact_debris", group="Wall pieces", chips=0, dust=60, dust_seconds=1)
        dust = bpy.data.objects["Wall pieces debris dust"]
        do("set_camera", location=[2, -5, 1.4], target=[0, 0, 0.7], lens_mm=35)
        do("add_light", kind="sun", name="Sun", energy=3)
        sc = bpy.context.scene
        sc.render.engine, sc.cycles.samples, sc.cycles.seed = "CYCLES", 4, 1
        sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = 96, 54, 100
        path = str(Path(self.dir, "d.png"))
        sc.render.filepath = path

        def shot(frame, on):
            sc.frame_set(frame)
            dust.hide_render = not on
            bpy.ops.render.render(write_still=True)
            im = bpy.data.images.load(path, check_existing=False)
            px = np.array(im.pixels[:])
            bpy.data.images.remove(im)
            return px
        change = {f: float(np.abs(shot(f, True) - shot(f, False)).mean()) for f in (5, r["first_motion"] + 8, 200)}
        self.assertGreater(change[r["first_motion"] + 8], 0.005)
        self.assertLess(max(change[5], change[200]), 1e-4)


if __name__ == "__main__":
    names = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    here = sys.modules["__main__"]
    load = unittest.defaultTestLoader
    suite = load.loadTestsFromNames(names, here) if names else load.loadTestsFromModule(here)
    if not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful():
        sys.exit(1)
