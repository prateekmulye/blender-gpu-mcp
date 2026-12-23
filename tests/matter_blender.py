"""Natural motion checked against textbook physics, inside Blender (the bpy module works too):

    blender -b --factory-startup --python-exit-code 1 -P tests/matter_blender.py -- [Class[.test] ...]

Every expected number comes from a formula or a published value written beside
it, never from an earlier run of the tool. Motion is read back from the baked
keys in the scene, not from the solver.
"""
# proof: in-blender
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import unittest

import bpy
import numpy as np
from mathutils import Matrix

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "addon"))
from gpu_mcp_bridge import ops  # noqa: E402

ops.WORKSPACE = tempfile.mkdtemp()
G, FPS = 9.80665, 24.0


def do(op, **args):
    return ops.OPS[op](args)


def mesh(kind, name, loc=(0, 0, 0), scale=(1, 1, 1), rot=(0, 0, 0), apply=True, **kw):
    getattr(bpy.ops.mesh, f"primitive_{kind}_add")(location=loc, rotation=[math.radians(a) for a in rot], **kw)
    o = bpy.context.object
    o.name = name
    if apply:
        o.data.transform(Matrix.Diagonal((*scale, 1)))
    else:
        o.scale = scale
    bpy.context.view_layer.update()
    return o


def box(name, loc=(0, 0, 0), size=(1, 1, 1), rot=(0, 0, 0), **kw):
    return mesh("cube", name, loc, size, rot, size=1, **kw)


def ball(name, loc, r, seg=48):
    return mesh("uv_sphere", name, loc, radius=r, segments=seg, ring_count=seg // 2)


def path(name, a, b):
    """World matrices on every frame, as Blender plays them."""
    sc, o, out = bpy.context.scene, bpy.data.objects[name], []
    for f in range(a, b + 1):
        sc.frame_set(f)
        out.append(np.array(o.evaluated_get(bpy.context.evaluated_depsgraph_get()).matrix_world))
    return np.array(out)


def points(name, f):
    """World points of a mesh on one frame, as Blender plays them."""
    bpy.context.scene.frame_set(f)
    o = bpy.data.objects[name].evaluated_get(bpy.context.evaluated_depsgraph_get())
    co = np.empty(len(o.data.vertices) * 3, np.float32)
    o.data.vertices.foreach_get("co", co)
    m = np.array(o.matrix_world)
    return co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]


def row(report, name):
    return next(r for r in report["objects"] if r["object"] == name)


def cross_zero(t, y):
    k = np.flatnonzero(np.sign(y[1:]) != np.sign(y[:-1]))
    return t[k] - y[k] * (t[k + 1] - t[k]) / (y[k + 1] - y[k])


class Base(unittest.TestCase):
    def setUp(self):
        do("reset_scene")
        bpy.context.scene.render.fps = int(FPS)

    def near(self, got, want, share, what=""):
        self.assertLessEqual(abs(got - want), share * abs(want), f"{what}: got {got:.5g}, physics says {want:.5g}")

    def floor(self, material="concrete", **kw):
        box("Floor", (0, 0, -0.5), (20, 20, 1))
        do("matter", objects=["Floor"], material=material, behaves="still", **kw)


class Solids(Base):
    def test_weight_comes_from_size_and_material(self):
        ball("Iron", (0, 0, 1), 0.1, 96)
        box("Oak", (1, 0, 1), (0.2, 0.3, 0.4), apply=False)
        a = do("matter", objects=["Iron"], material="steel")["mass_kg"]["Iron"]
        b = do("matter", objects=["Oak"], material="wood", density=700)["mass_kg"]["Oak"]
        self.near(a, 7850 * 4 / 3 * math.pi * 0.1 ** 3, 0.01, "10 cm steel ball")
        self.near(b, 700 * 0.024, 0.001, "wooden box, scaled object")

    def test_fall_in_a_vacuum_and_on_the_moon(self):
        for place, g in (("vacuum", 0.0), ("moon", 1.62)):
            do("reset_scene")
            do("forces", place=place, **({"gravity": [0, 0, -G]} if place == "vacuum" else {}))
            g = g or G
            ball("A", (0, 0, 50), 0.1)
            do("matter", objects=["A"], material="cork", velocity=[2, 0, 3])
            do("matter_bake", frames=[1, 25])
            z = path("A", 25, 25)[0][:3, 3]
            self.near(50 + 3 - g / 2, z[2], 0.0005, place)
            self.near(z[0], 2, 0.001, "sideways speed is kept")

    def test_a_bounce_keeps_its_share_of_the_speed(self):
        self.floor("steel", bounce=0.7)
        do("forces", air=0)
        ball("A", (0, 0, 1.1), 0.1)
        do("matter", objects=["A"], material="steel", bounce=0.7)
        r = do("matter_bake", frames=[1, 40])
        z = path("A", 1, 40)[:, 2, 3] - 0.1
        self.near(max(z[14:]), 0.49, 0.02, "height after one bounce is bounce squared")
        self.assertIn(row(r, "A")["first_hit"][0], (12, 13))  # 0.4516 s = frame 11.8

    def test_slope_holds_or_slides_by_friction(self):
        do("forces", air=0)
        for deg, slides in ((25, False), (30, True)):
            do("reset_scene")
            do("forces", air=0)
            t = math.radians(deg)
            box("Ramp", (0, 0, 0), (8, 2, 0.2), (0, deg, 0))
            n, d = np.array([math.sin(t), 0, math.cos(t)]), np.array([math.cos(t), 0, -math.sin(t)])
            box("Box", tuple(n * 0.2 - d * 2), (0.2, 0.2, 0.2), (0, deg, 0))
            do("matter", objects=["Ramp"], material="wood", behaves="still", friction=0.5)
            do("matter", objects=["Box"], material="wood", friction=0.5)
            do("matter_bake", frames=[1, 25])
            p = path("Box", 1, 25)[:, :3, 3]
            moved = float((p[-1] - p[0]) @ d)
            if slides:  # a = g (sin - mu cos)
                self.near(moved, G * (math.sin(t) - 0.5 * math.cos(t)) / 2, 0.02, "slide in one second")
            else:
                self.assertLess(abs(moved), 1e-4, "tan 25 is under 0.5, so it holds")

    def test_ball_rolls_and_a_ring_rolls_slower(self):
        do("forces", air=0)
        t = math.radians(10)
        box("Ramp", (0, 0, 0), (12, 4, 0.2), (0, 10, 0))
        do("matter", objects=["Ramp"], material="rubber", behaves="still", rolling=0)
        n, d = np.array([math.sin(t), 0, math.cos(t)]), np.array([math.cos(t), 0, -math.sin(t)])
        ball("Ball", tuple(n * 0.3 - d * 4 + [0, 1, 0]), 0.2, 64)
        mesh("cylinder", "Can", tuple(n * 0.3 - d * 4 - [0, 1, 0]), rot=(90, 0, 0), radius=0.2, depth=0.3, vertices=128)
        do("matter", objects=["Ball", "Can"], material="wood", friction=0.8, rolling=0)
        do("matter_bake", frames=[1, 25])
        s = {n: float((path(n, 25, 25)[0][:3, 3] - path(n, 1, 1)[0][:3, 3]) @ d) for n in ("Ball", "Can")}
        self.near(s["Ball"], 5 / 7 * G * math.sin(t) / 2, 0.02, "solid ball: 5/7 g sin")
        self.near(s["Can"], 2 / 3 * G * math.sin(t) / 2, 0.02, "solid cylinder: 2/3 g sin")

    def test_pendulum_keeps_time(self):
        do("forces", air=0)
        box("Rod", (0.5 * math.sin(0.1), 0, -0.5 * math.cos(0.1)), (0.03, 0.03, 1), (0, -math.degrees(0.1), 0))
        do("matter", objects=["Rod"], material="steel", pivot=[0, 0, 0])
        do("matter_bake", frames=[1, 97])
        p = path("Rod", 1, 97)[:, :3, 3]
        t0 = cross_zero(np.arange(97) / FPS, p[:, 0])
        want = 2 * math.pi * math.sqrt(2 / (3 * G)) * (1 + 0.1 ** 2 / 16)
        self.near((t0[-1] - t0[0]) / (len(t0) - 1) * 2, want, 0.005, "swinging rod period")
        self.assertLess(abs(np.linalg.norm(p, axis=1) - 0.5).max(), 0.001, "it stays on its pivot")

    def test_a_chain_carries_a_heavy_weight_and_keeps_its_energy(self):
        do("forces", air=0)
        # Eight steel beads touching end to end, the last one 8 times as heavy, let go from 60 degrees.
        d, prev = np.array([math.sin(math.pi / 3), 0, -0.5]), None
        for k in range(8):
            name, r = f"L{k}", 0.05 if k < 7 else 0.1
            ball(name, d * 0.12 * (k + 1), r, 16)
            do("matter", objects=[name], material="steel", pivot=(d * 0.12 * k).tolist(), **({"pivot_to": prev} if prev else {}))
            prev = name
        rep = do("matter_bake", frames=[1, 49])
        m = np.array([row(rep, f"L{k}")["mass_kg"] for k in range(8)])
        p = np.stack([path(f"L{k}", 1, 49)[:, :3, 3] for k in range(8)], 1)
        links = np.linalg.norm(np.diff(np.concatenate([np.zeros((49, 1, 3)), p], 1), axis=1), axis=2)
        self.assertLess(abs(links - 0.12).max(), 0.002, "no link stretches")
        high = p[:, :, 2] @ m
        self.assertLess(high.max() - high[0], 0.01 * m.sum() * 0.96, "it never swings above where it started")
        # Hung this heavy it swings as one stick with beads would: length = sum(m r2) / sum(m r).
        r = 0.12 * np.arange(1, 9)
        l = (m @ r ** 2) / (m @ r)
        quarter = math.pi / 2 * math.sqrt(l / G) * (1 + math.radians(60) ** 2 / 16 + 11 * math.radians(60) ** 4 / 3072)
        self.near(cross_zero(np.arange(49) / FPS, p[:, 7, 0])[0], quarter, 0.02, "first pass through the bottom")

    def test_spinning_top_leans_round_and_a_thrown_book_flips(self):
        do("forces", air=0)
        # A fast wheel on one end of its axle: precession = m g l / (I w).
        mesh("cylinder", "Wheel", (0.2, 0, 0), rot=(0, 90, 0), radius=0.15, depth=0.03, vertices=96)
        do("matter", objects=["Wheel"], material="steel", pivot=[0, 0, 0], spin_dps=[math.degrees(300), 0, 0])
        do("matter_bake", frames=[1, 49])
        p = path("Wheel", 1, 49)[:, :3, 3]
        turn = np.unwrap(np.arctan2(p[:, 1], p[:, 0]))
        self.near(turn[-1] / 2, G * 0.2 / (0.15 ** 2 / 2 * 300), 0.03, "precession, rad/s")
        self.assertLess(abs(p[:, 2]).max(), 0.02, "the wheel does not fall")
        do("reset_scene")
        do("forces", place="orbit", air=0)
        box("Book", (0, 0, 0), (0.2, 0.3, 0.04))
        do("matter", objects=["Book"], material="paper", behaves="solid", spin_dps=[0.5, 0, 720])
        do("matter_bake", frames=[1, 60])
        up = path("Book", 1, 60)[:, :3, :3] @ [0, 0, 1]
        self.assertGreater(up[:, 2].min(), 0.95, "spin about the short axis is steady")
        do("matter", objects=["Book"], material="paper", behaves="solid", spin_dps=[720, 7, 0])
        do("matter_bake", frames=[1, 96])
        side = path("Book", 1, 96)[:, :3, :3] @ [1, 0, 0]
        self.assertGreater(side[:, 0].min(), -1.01)
        self.assertLess(side[:, 0].min(), -0.8, "spin about the middle axis turns over (Dzhanibekov)")

    def test_stack_stands_and_sleeps(self):
        self.floor()
        for k in range(5):
            box(f"B{k}", (0, 0, 0.1 + 0.2 * k), (0.2, 0.2, 0.2))
        do("matter", objects=[f"B{k}" for k in range(5)], material="brick")
        r = do("matter_bake", frames=[1, 48])
        for k in range(5):
            m = path(f"B{k}", 48, 48)[0]
            self.assertLess(np.linalg.norm(m[:3, 3] - [0, 0, 0.1 + 0.2 * k]), 0.001)
            self.assertTrue(row(r, f"B{k}")["at_rest"])

    def test_odd_shapes_rest_on_the_floor_not_in_it(self):
        self.floor()
        mesh("torus", "Ring", (0, 0, 0.6), rot=(60, 10, 0), major_radius=0.3, minor_radius=0.08)
        mesh("monkey", "Suzanne", (1.5, 0, 0.8), size=0.6)
        mesh("cone", "Cone", (-1.5, 0, 0.6), rot=(100, 0, 0), radius1=0.25, depth=0.5)
        mesh("cylinder", "Drum", (0, 1.5, 0.5), radius=0.12, depth=0.3)
        do("matter", objects=["Ring", "Suzanne", "Cone", "Drum"], material="plastic")
        r = do("matter_bake", frames=[1, 72])
        for n in ("Ring", "Suzanne", "Cone", "Drum"):
            low = points(n, 72)[:, 2].min()
            self.assertLess(abs(low), 0.012, f"{n} lowest point {low:.4f}")
        self.assertTrue(row(r, "Ring")["at_rest"])

    def test_release_follows_its_keys_then_flies(self):
        do("forces", air=0)
        box("Hand", (0, 0, 2), (0.1, 0.1, 0.1))
        o = bpy.data.objects["Hand"]
        for f, x in ((1, 0.0), (13, 1.0)):
            o.location.x = x
            o.keyframe_insert("location", frame=f)
        for fc in ops.ops_anim._channelbag(o).fcurves:
            for k in fc.keyframe_points:
                k.interpolation = "LINEAR"
        do("matter", objects=["Hand"], material="wood", release=13)
        do("matter_bake", frames=[1, 25])
        p = path("Hand", 1, 25)[:, :3, 3]
        self.near(p[6, 0], 0.5, 0.01, "still in the hand")
        self.near(p[24, 0], 2.0, 0.01, "keeps 2 m/s")
        self.near(2 - p[24, 2], G / 8, 0.02, "falls once let go")
        do("matter_bake", clear=True)
        self.assertAlmostEqual(path("Hand", 7, 7)[0][0, 3], 0.5, 4, "its own animation is back")

    def test_moving_floor_carries_and_parented_objects_land(self):
        box("Lift", (0, 0, 0), (2, 2, 0.2))
        o = bpy.data.objects["Lift"]
        for f, z in ((1, 0.0), (25, 1.0)):
            o.location.z = z
            o.keyframe_insert("location", frame=f)
        rig = bpy.data.objects.new("Rig", None)
        bpy.context.scene.collection.objects.link(rig)
        rig.location, rig.rotation_euler, rig.scale = (3, 1, 2), (0.3, 0.2, 1), (2, 2, 2)
        bpy.context.view_layer.update()
        c = box("Cargo", (0, 0, 0.2), (0.2, 0.2, 0.2))
        w = c.matrix_world.copy()
        c.parent = rig
        c.matrix_world = w
        do("matter", objects=["Lift"], material="steel", behaves="still")
        do("matter", objects=["Cargo"], material="wood")
        do("matter_bake", frames=[1, 49])
        self.assertLess(np.linalg.norm(path("Cargo", 49, 49)[0][:3, 3] - [0, 0, 1.2]), 0.01)


class Forces(Base):
    def test_falling_ball_reaches_terminal_speed(self):
        ball("A", (0, 0, 200), 0.11)
        do("matter", objects=["A"], material="foam")
        m = do("matter_info")["objects"][0]
        self.assertEqual(m["material"], "foam")
        mass = do("matter", objects=["A"], material="foam")["mass_kg"]["A"]
        do("matter_bake", frames=[1, 121])
        z = path("A", 1, 121)[:, 2, 3]
        rho, vol = 1.204, 4 / 3 * math.pi * 0.11 ** 3
        want = math.sqrt(2 * (mass - rho * vol) * G / (rho * 0.47 * math.pi * 0.11 ** 2))  # smooth sphere, Cd 0.47
        self.near((z[108] - z[120]) * 2, want, 0.15, "terminal speed")

    def test_things_float_at_the_level_archimedes_says(self):
        do("forces", water_level=0)
        box("Ice", (0, 0, 0.0), (0.4, 0.4, 0.2))
        box("Steel", (2, 0, -0.2), (0.2, 0.2, 0.2))
        do("matter", objects=["Ice"], material="ice")
        do("matter", objects=["Steel"], material="steel")
        do("matter_bake", frames=[1, 144])
        rho = 917
        self.assertAlmostEqual(path("Ice", 120, 144)[:, 2, 3].mean(), 0.1 - 0.2 * rho / 998, delta=0.006)
        self.assertLess(path("Steel", 60, 60)[0][2, 3], -5)

    def test_spinning_station_makes_weight_and_curves_a_throw(self):
        # 10 m from the axis at 9.457 rpm the floor pushes back with 1 g.
        w = math.sqrt(G / 10)
        r = do("forces", place="orbit", air=0, spin_rpm=[0, w * 30 / math.pi, 0], spin_at=[0, 0, 10])
        self.near(r["one_g_at_radius_m"], 10, 0.001)
        ball("A", (0, 0, 2), 0.05)
        do("matter", objects=["A"], material="steel")
        do("matter_bake", frames=[1, 13])
        p = path("A", 13, 13)[0][:3, 3]
        # Seen from outside it flies straight: start (0, -8) from the axis with the station's speed there.
        t, ang = 0.5, w * 0.5
        x, z = -8 * w * t, -8.0
        c, s = math.cos(ang), math.sin(ang)
        want = np.array([x * c - z * s, 10 + x * s + z * c])
        got = np.array([p[0], p[2]])
        self.assertLess(np.linalg.norm(got - want), 0.02, f"{got} {want}")

    def test_changing_gravity(self):
        do("forces", air=0, gravity_keys=[{"frame": 1, "gravity": [0, 0, 0]}, {"frame": 24, "gravity": [0, 0, 0]}, {"frame": 25, "gravity": [0, 0, -G]}])
        ball("A", (0, 0, 5), 0.1)
        do("matter", objects=["A"], material="steel")
        do("matter_bake", frames=[1, 49])
        z = path("A", 1, 49)[:, 2, 3]
        self.assertAlmostEqual(z[22], 5, 4)
        self.near(5 - z[48], G / 2, 0.06, "falls for the second second")

    def test_blender_itself_gets_the_same_forces(self):
        do("forces", place="mars", wind=[3, 4, 0], gust=0.2)
        sc = bpy.context.scene
        self.assertAlmostEqual(sc.gravity[2], -3.72, 3)
        bpy.context.view_layer.update()
        f = bpy.data.objects["bgmcp wind"]
        self.assertAlmostEqual(f.field.strength, 5, 4)
        self.assertLess(np.linalg.norm(np.array(f.matrix_world.to_3x3() @ __import__("mathutils").Vector((0, 0, 1))) - [0.6, 0.8, 0]), 1e-3)
        do("forces", clear=True)
        self.assertIsNone(bpy.data.objects.get("bgmcp wind"))
        self.assertAlmostEqual(sc.gravity[2], -G, 4)


class Soft(Base):
    def test_cloth_hangs_drapes_and_hardly_stretches(self):
        self.floor()
        ball("Ball", (0, 0, 0.4), 0.3).data.shade_smooth()
        do("matter", objects=["Ball"], material="marble", behaves="still")
        c = mesh("grid", "Cloth", (0, 0, 0.75), size=1.2, x_subdivisions=24, y_subdivisions=24)
        do("matter", objects=["Cloth"], material="cotton")
        r = do("matter_bake", frames=[1, 48])
        p = points("Cloth", 48)
        self.assertGreater(np.linalg.norm(p - [0, 0, 0.4], axis=1).min(), 0.29, "never inside the ball")
        self.assertGreater(p[:, 2].min(), -0.002, "never under the floor")
        self.assertLess(p[:, 2].min(), 0.25, "the corners hang down")
        self.assertLess(row(r, "Cloth")["stretched"], 0.04)
        self.near(row(r, "Cloth")["mass_kg"], 1.44 * 0.15, 0.01, "150 g/m2 cotton")
        do("matter_bake", clear=True)
        self.assertIsNone(c.data.shape_keys)

    def test_a_flag_flies_without_stretching(self):
        do("forces", wind=[7, 1.5, 0], gust=0.45, gust_size=3)
        mesh("cylinder", "Pole", (0, 0, 0), radius=0.02, depth=1.2)
        do("matter", objects=["Pole"], material="steel", behaves="still")
        f = mesh("grid", "Flag", (0.43, 0, 0), (0.8, 0.5, 1), (90, 0, 0), size=1, x_subdivisions=24, y_subdivisions=15)
        do("matter", objects=["Flag"], material="silk", hold="-x", on="Pole", hold_depth=0.02)
        do("matter_bake", frames=[1, 36])
        ij = np.array([e.vertices[:] for e in f.data.edges])
        long = [np.linalg.norm(p[ij[:, 0]] - p[ij[:, 1]], axis=1) for p in (points("Flag", k) for k in range(1, 37))]
        self.assertLess(max(np.percentile(q / long[0], 99) for q in long) - 1, 0.06, "silk hardly stretches while it flaps")
        tip = np.array([points("Flag", k)[:, 0].max() for k in range(12, 37)])
        self.assertGreater(tip.min(), 0.35, "the wind holds it out")
        self.assertGreater(np.ptp(tip), 0.005, "and it keeps flapping")

    def test_sheets_droop_by_their_bending_stiffness(self):
        # A strip clamped at one end: droop = m g L^4 / 8 B while it is small.
        for mat, L in (("paper", 0.06), ("leather", 0.04)):
            do("reset_scene")
            c = mesh("grid", "Strip", (L / 2, 0, 0), (L, 0.03, 1), size=1, x_subdivisions=16, y_subdivisions=8 if mat == "paper" else 12)
            g = c.vertex_groups.new(name="clamp")
            g.add([v.index for v in c.data.vertices if v.co.x < -L / 2 + L / 16 + 1e-6], 1, "REPLACE")
            do("forces", air=0)
            do("matter", objects=["Strip"], material=mat, hold="clamp")
            do("matter_bake", frames=[1, 60])
            m = ops.ops_matter.MATERIALS[mat]
            free = L * 15 / 16
            want = m["weight"] * G * free ** 4 / 8 / m["bend"]
            p = np.mean([points("Strip", f) for f in range(40, 61)], 0)
            self.near(-p[:, 2].min(), want, 0.1, f"{mat} droop")

    def test_soft_block_squashes_under_its_weight_and_keeps_its_volume(self):
        self.floor(friction=0)
        box("Jelly", (0, 0, 0.102), (0.2, 0.2, 0.2))
        b = bpy.data.objects["Jelly"]
        bpy.context.view_layer.objects.active = b
        b.modifiers.new("s", "SUBSURF").subdivision_type = "SIMPLE"
        b.modifiers["s"].levels = 3
        bpy.ops.object.modifier_apply(modifier="s")
        do("matter", objects=["Jelly"], material="jelly", friction=0, detail=6, stiffness=4)
        do("matter_bake", frames=[1, 60])
        m = ops.ops_matter.MATERIALS["jelly"]
        p = np.mean([points("Jelly", f) for f in range(45, 61)], 0)
        top = p[:, 2].max()
        want = m["density"] * G * 0.2 ** 2 / 2 / (4 * m["young"])  # rho g h2 / 2E, free to slip
        self.near(0.2 - top, want, 0.2, "squash")
        import bmesh
        bm = bmesh.new()
        bm.from_mesh(b.data)
        for v, q in zip(bm.verts, p):
            v.co = q
        self.near(abs(bm.calc_volume()), 0.008, 0.03, "volume")
        bm.free()

    def test_hair_keeps_its_length_follows_the_head_and_blows_back(self):
        ball("Head", (0, 0, 0), 0.1)
        import bmesh
        me = bpy.data.meshes.new("Hair")
        bm = bmesh.new()
        for k in range(24):
            a = k * math.tau / 24
            d = np.array([math.cos(a) * 0.5, math.sin(a) * 0.5, 0.86])
            prev = None
            for j in range(9):
                q = d * 0.1 + d * 0.15 * j / 8
                v = [bm.verts.new(q + s) for s in ((0.0004, 0, 0), (-0.0002, 0.00035, 0), (-0.0002, -0.00035, 0))]
                if prev:
                    for i in range(3):
                        bm.faces.new((prev[i], prev[(i + 1) % 3], v[(i + 1) % 3], v[i]))
                prev = v
        bm.to_mesh(me)
        o = bpy.data.objects.new("Hair", me)
        bpy.context.scene.collection.objects.link(o)
        h = bpy.data.objects["Head"]
        for f, x in ((1, 0), (24, 0), (36, 0.5), (60, 0.5)):
            h.location.x = x
            h.keyframe_insert("location", frame=f)
        do("matter", objects=["Head"], material="flesh", behaves="still")
        r = do("matter", objects=["Hair"], material="hair", on="Head", detail=8)
        self.assertEqual(r["behaves"], "strand")
        r = do("matter_bake", frames=[1, 60])
        self.assertEqual(row(r, "Hair")["strands"], 24)
        a, z = points("Hair", 1), points("Hair", 60)
        root = np.arange(24) * 27
        self.assertLess(np.linalg.norm(z[root] - a[root] - [0.5, 0, 0], axis=1).max(), 0.002, "roots stay on the head")
        for q in (points("Hair", 30), z):
            c = q.reshape(24, 9, 3, 3).mean(2)
            le = np.linalg.norm(np.diff(c, axis=1), axis=2).sum(1)
            self.assertLess(abs(le / 0.1492 - 1).max(), 0.02, "hair does not stretch")
        self.assertLess(z.reshape(24, 27, 3)[:, -1, 2].mean(), a.reshape(24, 27, 3)[:, -1, 2].mean() - 0.02, "it falls")

    def test_plants_sway_at_their_own_rate_and_bend_down_wind(self):
        import bmesh
        me = bpy.data.meshes.new("Grass")
        bm = bmesh.new()
        for k in range(100):
            x, y = (k % 10) * 0.05, (k // 10) * 0.05
            v = [bm.verts.new((x + s * w, y, z)) for z, w in ((0, 0.002), (0.1, 0.0018), (0.2, 0.0012), (0.3, 0.0003)) for s in (-1, 1)]
            for i in range(3):
                bm.faces.new((v[2 * i], v[2 * i + 1], v[2 * i + 3], v[2 * i + 2]))
        bm.to_mesh(me)
        o = bpy.data.objects.new("Grass", me)
        bpy.context.scene.collection.objects.link(o)
        do("forces", wind=[0, 4, 0], gust=0.3)
        do("matter", objects=["Grass"], material="grass")
        r = row(do("matter_bake", frames=[1, 72]), "Grass")
        self.assertEqual((r["parts"], r["leaves"]), (100, 0))
        self.assertTrue(0.5 < r["sways_hz"] < 12, r)
        a, z = points("Grass", 1), points("Grass", 72)
        tip, foot = a[:, 2] > 0.29, a[:, 2] < 0.001
        self.assertGreater((z - a)[tip, 1].mean(), 0.01, "tips lean down wind")
        self.assertLess((z - a)[tip, 1].mean(), 0.25, "but are not flattened by a breeze")
        self.assertLess(np.linalg.norm((z - a)[foot], axis=1).max(), 1e-4, "feet stay in the ground")
        spread = np.std([points("Grass", f)[tip, 1] for f in range(30, 72, 3)], 0).mean()
        self.assertGreater(spread, 0.0005, "and they keep moving in gusts")


class Grains(Base):
    def test_sand_heap_rests_at_a_natural_slope(self):
        box("Bin", (0, 0, -0.5), (6, 6, 1))
        mesh("cylinder", "Disc", (0, 0, 0.15), radius=0.12, depth=0.3)
        mesh("cylinder", "Heap", (0, 0, 0.361), radius=0.12, depth=0.12)
        do("matter", objects=["Bin"], material="concrete", behaves="still")
        do("matter", objects=["Disc"], material="sand", behaves="still")
        do("matter", objects=["Heap"], material="sand", grain_size=0.02)
        r = row(do("matter_bake", frames=[1, 36]), "Heap")
        bpy.data.objects[r["pile"]].modifiers[0].show_viewport = False  # the points, not the pebbles drawn on them
        x = points(r["pile"], 36)
        self.assertEqual(r["grains"], len(bpy.data.meshes[bpy.data.objects[r["pile"]].data.name].vertices))
        top = x[x[:, 2] > 0.3]
        d = np.hypot(top[:, 0], top[:, 1])
        b = np.linspace(0, 0.12, 7)
        ring = [(u, v) for u, v in zip(b, b[1:]) if ((d >= u) & (d < v)).any()]  # the middle ring can lie between grains
        h = [np.sort(top[(d >= u) & (d < v), 2])[-3:].mean() for u, v in ring]
        slope = math.degrees(math.atan(-np.polyfit([(u + v) / 2 for u, v in ring], h, 1)[0]))
        self.assertTrue(22 < slope < 38, f"dry sand rests at about 30 to 35 degrees; this heap at {slope:.1f}")
        self.assertGreater(x[:, 2].min(), 0.005, "no grain sinks into the floor")
        do("matter_bake", clear=True)
        self.assertIsNone(bpy.data.objects.get(r["pile"]))
        self.assertFalse(bpy.data.objects["Heap"].hide_render)


class Promises(Base):
    def scene(self):
        self.floor()
        box("Box", (0, 0, 0.8), (0.2, 0.3, 0.1), (20, 30, 10))
        mesh("monkey", "Suzanne", (0.1, 0, 1.4), size=0.4)
        do("matter", objects=["Box", "Suzanne"], material="wood")
        do("forces", wind=[3, 0, 0], gust=0.4, seed=7)

    def test_same_scene_same_motion_and_a_way_back(self):
        self.scene()
        start = path("Box", 1, 1)[0]
        a = do("matter_bake", frames=[1, 30])["fingerprint"]
        b = do("matter_bake", frames=[1, 30], keys=False)["fingerprint"]
        self.assertEqual(a, b)
        do("reset_scene")
        self.scene()
        self.assertEqual(a, do("matter_bake", frames=[1, 30])["fingerprint"])
        do("forces", wind=[3, 0, 0], gust=0.4, seed=8)
        self.assertNotEqual(a, do("matter_bake", frames=[1, 30])["fingerprint"])
        # A new Blender, started from nothing, gives the same motion too.
        with_blender = [bpy.app.binary_path, "-b", "--factory-startup", "-P"] if os.path.exists(bpy.app.binary_path) else [sys.executable]
        out = [subprocess.run([*with_blender, os.path.abspath(__file__), "--", "--fingerprint"], capture_output=True, text=True).stdout for _ in range(2)]
        prints = [re.search(r"FINGERPRINT (\w+)", t).group(1) for t in out]
        self.assertEqual(prints[0], prints[1])
        self.assertIn("Box", do("matter_bake", clear=True)["back_to_start"])
        self.assertTrue(np.array_equal(path("Box", 1, 1)[0], start))
        self.assertIsNone(bpy.data.objects["Box"].animation_data and bpy.data.objects["Box"].animation_data.action)

    def everything(self):
        self.scene()
        ball("Iron", (-1, 0, 0.6), 0.15)
        do("matter", objects=["Iron"], material="steel")
        ball("Blob", (1, 0, 0.5), 0.15, 24)
        do("matter", objects=["Blob"], material="jelly", detail=5)
        mesh("cylinder", "Heap", (2, 0, 0.16), radius=0.15, depth=0.3)
        do("matter", objects=["Heap"], material="gravel", grain_size=0.05)
        mesh("grid", "Cloth", (0, 0, 1.8), size=0.8, x_subdivisions=16, y_subdivisions=16)
        do("matter", objects=["Cloth"], material="cotton")
        return do("matter_bake", frames=[1, 24], keys=False)["fingerprint"]

    def test_it_says_what_is_wrong(self):
        self.floor()
        box("A", (0, 0, 0.3), (0.2, 0.2, 0.2))
        box("B", (0.1, 0, 0.3), (0.2, 0.2, 0.2))
        do("matter", objects=["A", "B"], material="wood")
        w = " ".join(do("matter_bake", frames=[1, 4], keys=False)["warnings"])
        self.assertIn("inside", w)
        for args, says in ((dict(objects=["A"], material="wood", behaves="sheet"), "thickness"),
                           (dict(objects=["A"], material="cotton"), "cannot fold"),
                           (dict(objects=["A"], material="cotton", behaves="soft"), "fabric"),
                           (dict(objects=["A"], material="wood", hold="top"), "pivot"),
                           (dict(objects=["A"], material="wood", release=5, velocity=[1, 0, 0]), "own animation"),
                           (dict(objects=["Nope"], material="wood"), "Nope")):
            with self.assertRaises(ops.OpError) as e:
                do("matter", **args)
            self.assertIn(says, str(e.exception))
        self.assertEqual(json.loads(bpy.data.objects["A"]["bgmcp_matter"])["material"], "wood", "a refused call changes nothing")

    def test_look_comes_with_the_material_but_never_replaces_yours(self):
        box("A")
        box("B", (2, 0, 0))
        m = bpy.data.materials.new("Mine")
        bpy.data.objects["B"].data.materials.append(m)
        do("matter", objects=["A", "B"], material="steel")
        self.assertEqual(bpy.data.objects["A"].active_material.name, "matter steel")
        self.assertEqual(bpy.data.objects["B"].active_material.name, "Mine")

    def test_every_material_can_be_used(self):
        from gpu_mcp_bridge.matter_table import MATERIALS
        for i, (n, r) in enumerate(MATERIALS.items()):
            with self.subTest(material=n):
                mesh("grid", n, (i, 0, 0), size=0.3, x_subdivisions=4, y_subdivisions=4) if r["behaves"] == "sheet" else ball(n, (i, 0, 0), 0.1, 12)
                self.assertEqual(do("matter", objects=[n], material=n)["looks_like"], f"matter {n}")


class Gyroscope(Base):
    def test_it_reads_what_an_object_feels(self):
        o = box("Cab", (0, 0, 0), (1, 1, 1))
        # A 5 m circle at 7 m/s: v2/r = 9.8, so 1 g sideways, 1.41 g in all, and it leans 45 degrees to be comfortable.
        w = 7.0 / 5
        for f in range(1, 73):
            a = w * (f - 1) / FPS
            o.location = (5 * math.cos(a), 5 * math.sin(a), 0)
            o.rotation_euler = (0, 0, a)
            o.keyframe_insert("location", frame=f)
            o.keyframe_insert("rotation_euler", frame=f)
        r = do("gyroscope", object="Cab", frames=[1, 72], make="felt")
        self.near(r["felt_g"]["average"], math.hypot(1, 9.8 / G), 0.01, "felt weight")
        self.near(r["felt_down_vs_own_down_deg"]["average"], 45, 0.02, "lean")
        self.near(r["top_spin_dps"][1], math.degrees(w), 0.01, "turn rate")
        up = path("Cab felt", 36, 36)[0][:3, 2]
        a = w * 35 / FPS
        self.assertLess(np.linalg.norm(up - np.array([-math.cos(a), -math.sin(a), 1]) / math.sqrt(2)), 0.03)
        r = do("gyroscope", object="Cab", frames=[1, 72], make="level")
        self.assertLess(np.linalg.norm(path("Cab level", 50, 50)[0][:3, 2] - [0, 0, 1]), 1e-5)

    def test_it_knows_a_real_jump_from_a_floaty_one(self):
        o = box("Hero", (0, 0, 0), (0.4, 0.4, 1))
        for g, verdict in ((G, "like a real thing"), (4.0, "floats")):
            o.animation_data_clear()
            T = 0.5
            for f in range(1, 40):
                t = min(max((f - 10) / FPS, 0), T)
                o.location.z = g * t * (T - t) / 2
                o.keyframe_insert("location", frame=f)
            r = do("gyroscope", object="Hero", frames=[1, 39], airborne=[10, 22])["airborne"]
            self.near(r["falls_at"], g, 0.02)
            self.assertIn(verdict, r["verdict"])
            r = do("gyroscope", object="Hero", frames=[1, 39])["airborne"]
            self.near(r["falls_at"], g, 0.05, "it finds the jump by itself")


if __name__ == "__main__":
    names = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:] if "bpy" in os.path.basename(sys.executable) or not bpy.app.binary_path else []
    if names == ["--fingerprint"]:
        scene = Promises()
        scene.setUp()
        print("FINGERPRINT", scene.everything())
        raise SystemExit(0)
    suite = unittest.defaultTestLoader.loadTestsFromNames(names, sys.modules[__name__]) if names else unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    ok = unittest.TextTestRunner(verbosity=1).run(suite).wasSuccessful()
    if not ok:
        raise SystemExit(1)
