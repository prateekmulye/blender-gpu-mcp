"""The fluids toolset measured in real Blender, against optics and wave physics worked out here.

    blender -b --factory-startup --python-exit-code 1 -P tests/fluids_blender.py [-- TestName ...]
"""
# proof: in-blender
import hashlib
import json
import math
import os
import sys
import tempfile
import unittest
from pathlib import Path

import bpy
import bmesh
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
from gpu_mcp_bridge import ops, ops_fluids


def do(op, **args):
    return ops.OPS[op](args)


def box(name, dims=(1, 1, 1), at=(0, 0, 0)):
    do("add_primitive", kind="cube", name=name, size=1, location=list(at), scale=list(dims))
    do("transform", name=name, apply=True)
    return bpy.data.objects[name]


def emitter(name, size, at, color=(1, 1, 1), rot=(0, 0, 0)):
    do("add_primitive", kind="plane", name=name, size=size, location=list(at), rotation_deg=list(rot))
    m = bpy.data.materials.new(name)
    t = m.node_tree
    t.nodes.clear()
    e, o = t.nodes.new("ShaderNodeEmission"), t.nodes.new("ShaderNodeOutputMaterial")
    e.inputs[0].default_value = (*color, 1)
    t.links.new(e.outputs[0], o.inputs[0])
    bpy.data.objects[name].data.materials.append(m)
    return t, e


def diffuse(name, color):
    do("set_material", name=name, base_color=[*color, 1], roughness=1)
    n = next(n for n in bpy.data.objects[name].data.materials[0].node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    n.inputs["Specular IOR Level"].default_value = 0
    return n


def shot(at, rot, width, res=(16, 16), samples=256, world=0.0):
    """Linear light values seen by an orthographic camera."""
    sc = bpy.context.scene
    cam = bpy.data.objects.new("Eye", bpy.data.cameras.new("Eye"))
    sc.collection.objects.link(cam)
    cam.data.type, cam.data.ortho_scale, cam.data.clip_end = "ORTHO", width, 1000
    cam.location, cam.rotation_euler = at, [math.radians(a) for a in rot]
    sc.camera = cam
    w = sc.world or bpy.data.worlds.new("World")
    sc.world = w
    bg = next((n for n in w.node_tree.nodes if n.type == "BACKGROUND"), None)
    if bg is None:
        bg = w.node_tree.nodes.new("ShaderNodeBackground")
        w.node_tree.links.new(bg.outputs[0], w.node_tree.nodes.new("ShaderNodeOutputWorld").inputs[0])
    bg.inputs[0].default_value, bg.inputs[1].default_value = (1, 1, 1, 1), world
    r = sc.render
    r.engine, r.resolution_x, r.resolution_y, r.resolution_percentage = "CYCLES", *res, 100
    sc.cycles.samples, sc.cycles.use_denoising, sc.cycles.use_adaptive_sampling, sc.cycles.seed = samples, False, False, 1
    r.image_settings.file_format, r.image_settings.color_depth = "OPEN_EXR", "32"
    path = os.path.join(ops.WORKSPACE, "shot.exr")
    r.filepath = path
    bpy.ops.render.render(write_still=True)
    img = bpy.data.images.load(path, check_existing=False)
    a = np.empty(res[0] * res[1] * 4, np.float32)
    img.pixels.foreach_get(a)
    bpy.data.images.remove(img)
    bpy.data.objects.remove(cam)
    return a.reshape(res[1], res[0], 4)[:, :, :3]


def fresnel(n, deg):
    c = math.cos(math.radians(deg))
    t = math.sqrt(1 - (math.sin(math.radians(deg)) / n) ** 2)
    return (((c - n * t) / (c + n * t)) ** 2 + ((n * c - t) / (n * c + t)) ** 2) / 2


def tilted(deg, far=20):
    """Camera place and turn that looks at the origin, deg away from straight down."""
    a = math.radians(deg)
    return (0, -far * math.sin(a), far * math.cos(a)), (deg, 0, 0)


def coords(name, frame):
    sc = bpy.context.scene
    sc.frame_set(frame)
    e = bpy.data.objects[name].evaluated_get(bpy.context.evaluated_depsgraph_get())
    a = np.empty(len(e.data.vertices) * 3, np.float32)
    e.data.vertices.foreach_get("co", a)
    return a.reshape(-1, 3)


def heights(name, frame, cells):
    n = [c + 1 for c in cells]
    return coords(name, frame)[: n[0] * n[1], 2].reshape(n).astype(float)


def volume(name, frame):
    bpy.context.scene.frame_set(frame)
    bm = bmesh.new()
    bm.from_object(bpy.data.objects[name], bpy.context.evaluated_depsgraph_get())
    v = bm.calc_volume(signed=True)
    closed = all(e.is_manifold for e in bm.edges)
    bm.free()
    return v, closed


def state():
    """Everything a refused call could have left behind."""
    return {k: sorted((x.name, x.users) for x in getattr(bpy.data, k)) for k in ("objects", "meshes", "materials", "actions")}


class Base(unittest.TestCase):
    def setUp(self):
        ops.op_reset_scene({})
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        ops.WORKSPACE = d.name

    def refuse(self, text, op, **args):
        before = state()
        with self.assertRaisesRegex(ops.OpError, text):
            do(op, **args)
        self.assertEqual(state(), before, "a refused call changed the scene")


class Optics(Base):
    def test_mirror_share_of_clear_substances(self):
        # Nearly black inside, so only the light reflected by the surface comes back.
        for sub, n in (("water", 1.333), ("glass", 1.517), ("diamond", 2.417)):
            ops.op_reset_scene({})
            box("Block", (60, 60, 5), (0, 0, -2.5))
            do("optic_material", objects=["Block"], substance=sub, tint=[0, 0, 0], tint_depth=0.001)
            for deg in (0, 45, 60, 75):
                got = shot(*tilted(deg), 0.5, world=1.0).mean()
                self.assertAlmostEqual(got, fresnel(n, deg), delta=0.006)

    def test_mirror_share_of_metals(self):
        for sub, (n, k) in ops_fluids.METALS.items():
            ops.op_reset_scene({})
            box("Block", (9, 9, 1), (0, 0, -0.5))
            told = do("optic_material", objects=["Block"], substance=sub)["reflects_head_on"]
            got = shot(*tilted(0), 0.5, world=1.0, samples=16).mean((0, 1))
            for c in range(3):
                m = complex(n[c], k[c])
                want = abs((m - 1) / (m + 1)) ** 2
                self.assertAlmostEqual(got[c], want, delta=0.006)
                self.assertAlmostEqual(told[c], want, delta=0.001)

    def test_mirror_angle(self):
        # A spot of light is seen in the mirror where the angles in and out are equal.
        box("Block", (30, 30, 1), (0, 0, -0.5))
        do("optic_material", objects=["Block"], substance="silver")
        emitter("Lamp", 0.2, (0, 6, 4), rot=(180, 0, 0))
        for deg in (30, 50):
            a = shot(*tilted(deg, 12), 12, res=(4, 1200), samples=16)[:, 0, 1]
            row = float((a * np.arange(1200)).sum() / a.sum())
            up = (row + 0.5) / 1200 * 12 - 6  # height in the picture
            y = up / math.cos(math.radians(deg))  # where on the mirror
            self.assertAlmostEqual(math.degrees(math.atan2(6 - y, 4)), deg, delta=0.15)

    def test_bending_angle(self):
        # Seen through a slab, an edge below moves by d (tan a - tan b), sin a = n sin b.
        for sub, n in (("water", 1.333), ("glass", 1.517)):
            for deg in (30, 60):
                ops.op_reset_scene({})
                box("Slab", (40, 40, 2), (0, 0, -1))
                do("optic_material", objects=["Slab"], substance=sub, tint=[1, 1, 1])
                emitter("Floor", 20, (0, 10, -2.001))
                a = shot(*tilted(deg), 8, res=(4, 1600), samples=16)[:, 0, 1]
                row = np.argmax(a > a.max() / 2)
                y = ((row + 0.5) / 1600 * 8 - 4) / math.cos(math.radians(deg))
                bent = math.degrees(math.atan2(-y, 2))
                want = math.degrees(math.asin(math.sin(math.radians(deg)) / n))
                self.assertAlmostEqual(bent, want, delta=0.2)

    def test_depth_color(self):
        for depth in (1.0, 5.0):
            ops.op_reset_scene({})
            box("Pool", (40, 40, depth), (0, 0, -depth / 2))
            do("optic_material", objects=["Pool"], substance="water")
            emitter("Floor", 80, (0, 0, -depth - 0.01))
            got = shot(*tilted(0), 0.5, samples=64).mean((0, 1))
            r = fresnel(1.333, 0)
            for c, per_m in enumerate((0.292, 0.0448, 0.0101)):  # Pope and Fry 1997
                left = math.exp(-per_m * depth)
                self.assertAlmostEqual(got[c], (1 - r) ** 2 * left / (1 - (r * left) ** 2), delta=0.012)

    def test_open_meshes_and_wrong_options_are_refused(self):
        do("add_primitive", kind="plane", name="Sheet", size=1)
        self.refuse("not a closed solid", "optic_material", objects=["Sheet"], substance="water")
        self.refuse("clear substances", "optic_material", objects=["Sheet"], substance="gold", tint=[1, 0, 0])
        self.refuse("needs a tint", "optic_material", objects=["Sheet"], substance="water", tint_depth=1)


class Wet(Base):
    def test_wet_color(self):
        # What leaves a wet rough surface: the film's own mirror share, plus the light that
        # goes in, bounces between surface and film, and gets out (Lekner and Dorf 1988).
        for c in (0.1, 0.3, 0.6):
            ops.op_reset_scene({})
            do("add_primitive", kind="plane", name="Ground", size=9)
            diffuse("Ground", (c, c, c))
            dry = shot(*tilted(0), 0.5, world=1.0).mean()
            do("wet_surface", objects=["Ground"])
            wet = shot(*tilted(0), 0.5, world=1.0).mean()
            p = 1 - (1 - 0.066) / 1.333 ** 2
            want = 0.02 + 0.98 * c * (1 - p) / (1 - p * c)
            self.assertAlmostEqual(dry, c, delta=0.01)
            self.assertAlmostEqual(wet, want, delta=0.03)
            self.assertLess(wet, dry)

    def test_puddle_share(self):
        do("add_primitive", kind="plane", name="Ground", size=200)
        diffuse("Ground", (0, 0, 0))
        for share in (0.1, 0.35, 0.7):
            do("wet_surface", objects=["Ground"], wetness=0, puddles=share, puddle_size=1, seed=3)
            a = shot((0, 0, 20), (0, 0, 0), 190, res=(700, 700), samples=1, world=1.0)[:, :, 1]
            self.assertAlmostEqual(float((a > 0.01).mean()), share, delta=0.02)
        do("wet_surface", objects=["Ground"], wetness=0, puddles=0)
        self.assertLess(shot((0, 0, 20), (0, 0, 0), 190, samples=1, world=1.0).max(), 1e-4)

    def test_dries_out_and_comes_back(self):
        do("add_primitive", kind="cube", name="Stone", size=2)
        diffuse("Stone", (0.4, 0.3, 0.2))
        dry = bpy.data.objects["Stone"].data.materials[0]
        do("wet_surface", objects=["Stone"], wetness=1, wetness_end=0, frames=[1, 11])
        t = bpy.data.objects["Stone"].data.materials[0].node_tree
        seen = []
        for f in (1, 6, 11):
            bpy.context.scene.frame_set(f)
            seen.append(shot((0, 0, 20), (0, 0, 0), 0.5, world=1.0).mean())
        self.assertAlmostEqual(seen[2], 0.3, delta=0.01)
        self.assertTrue(seen[0] < seen[1] < seen[2], seen)
        self.assertIn("Wetness", t.nodes)
        do("wet_surface", objects=["Stone"], wetness=0.5)  # again: still built from the dry one
        self.assertEqual(sum("wet" in m.name for m in bpy.data.materials), 1)
        do("wet_surface", objects=["Stone"], remove=True)
        self.assertEqual(bpy.data.objects["Stone"].data.materials[0], dry)
        self.assertFalse([m for m in bpy.data.materials if "wet" in m.name])
        self.refuse("none of these", "wet_surface", objects=["Stone"], remove=True)
        self.refuse("frames together", "wet_surface", objects=["Stone"], puddles_end=1)


class Caustics(Base):
    def scene(self):
        do("add_primitive", kind="uv_sphere", name="Ball", size=1, segments=128, location=[0, 0, 0.75])
        bpy.data.objects["Ball"].data.shade_smooth()
        do("optic_material", objects=["Ball"], substance="crystal")
        do("add_primitive", kind="plane", name="Floor", size=20)
        diffuse("Floor", (0.8, 0.8, 0.8))
        lamp = bpy.data.lights.new("Lamp", "POINT")
        lamp.energy, lamp.shadow_soft_size = 4 * math.pi * 100 ** 2, 0.5  # as strong as a sun of 1 W/m2
        o = bpy.data.objects.new("Lamp", lamp)
        o.location = (0, 0, 100)
        bpy.context.scene.collection.objects.link(o)
        bpy.context.scene.objects["Ball"].visible_camera = False

    def light(self, samples):
        """Light on the floor in the ball's shadow, as a share of the light the ball catches."""
        a = shot((0, 0, 20), (0, 0, 0), 2, res=(120, 120), samples=samples)[:, :, 1]
        open_light = 0.8 / math.pi
        x = (np.arange(120) + 0.5) / 60 - 1
        near = np.hypot(*np.meshgrid(x, x)) < 0.5
        return float(a[near].sum() / open_light * (2 / 120) ** 2 / (math.pi * 0.25)), a

    def test_focused_light_adds_up(self):
        self.scene()
        sc = bpy.context.scene
        sc.cycles.caustics_refractive = sc.cycles.caustics_reflective = False
        off, _ = self.light(32)
        self.assertLess(off, 0.02)
        do("caustics", through=["Ball"], onto=["Floor"])
        fast, a = self.light(256)
        # Light through a ball: enters and leaves at the same angle, so (1 - R)^2, averaged over its disc.
        r = (np.arange(4000) + 0.5) / 4000
        want = float(np.average([(1 - fresnel(1.62, math.degrees(math.asin(s)))) ** 2 for s in r], weights=r))
        self.assertAlmostEqual(fast, want, delta=0.06)
        self.assertGreater(a.max() / (0.8 / math.pi), 10)  # a bright spot, not an even glow
        do("caustics", through=["Ball"], onto=["Floor"], remove=True)
        sc.cycles.caustics_refractive = False
        self.assertLess(self.light(32)[0], 0.02)
        do("caustics", through=["Ball"], onto=["Floor"], method="full")
        # Plain path tracing finds the lamp by chance, so a wider one: with 0.5 m the answer moved by 0.09 from seed to seed.
        bpy.data.lights["Lamp"].shadow_soft_size = 3
        full, _ = self.light(2000)
        self.assertAlmostEqual(full, want, delta=0.08)

    def test_refusals(self):
        do("add_primitive", kind="cube", name="Brick", size=1)
        do("add_primitive", kind="plane", name="Floor", size=20)
        self.refuse("no light", "caustics", through=["Brick"], onto=["Floor"])
        do("add_light", name="Sun", kind="sun")
        self.refuse("cannot use the sun", "caustics", through=["Brick"], onto=["Floor"])
        self.refuse("gets sun lights wrong", "caustics", through=["Brick"], onto=["Floor"], lights=["Sun"])
        do("add_light", name="Lamp", kind="point")
        self.refuse("does not go through", "caustics", through=["Brick"], onto=["Floor"])
        self.refuse("both through and onto", "caustics", through=["Brick"], onto=["Brick"])


class Fog(Base):
    def through(self, dist, **fog):
        """Share of light left after dist meters of fog that only absorbs."""
        ops.op_reset_scene({})
        do("fog", size=[400, dist, 60], color=[0, 0, 0], **fog)
        emitter("Wall", 900, (0, dist, 0), rot=(90, 0, 0))
        return shot((0, -dist, 5), (90, 0, 0), 0.5, samples=256)[:, :, 1]

    def test_visibility(self):
        for vis in (30, 300):
            for part in (0.25, 1.0):
                got = self.through(vis * part, visibility_m=vis).mean()
                self.assertAlmostEqual(got, 0.02 ** part, delta=0.012)

    def test_ground_layer(self):
        got = self.through(20, visibility_m=40, ground_layer_m=5).mean()  # camera at one layer height
        self.assertAlmostEqual(got, 0.02 ** (0.5 / math.e), delta=0.02)

    def test_patches_keep_the_average(self):
        do("fog", visibility_m=40, size=[200, 2, 200], color=[0, 0, 0], patchy=1, patch_size=4)
        emitter("Wall", 900, (0, 20, 0), rot=(90, 0, 0))
        a = shot((0, -50, 100), (90, 0, 0), 180, res=(64, 64), samples=512)[:, :, 1]
        depth = -np.log(np.maximum(a, 1e-4))
        self.assertAlmostEqual(depth.mean() / (3.912 / 40 * 10 / 5), 1, delta=0.06)
        self.assertGreater(depth.std() / depth.mean(), 0.15)

    def test_drift_and_scene_wind(self):
        bpy.context.scene["bgmcp_forces"] = json.dumps({"wind": [2, 0, 0]})
        do("set_timeline", frame_start=1, frame_end=49, fps=24)
        do("fog", visibility_m=20, size=[40, 4, 40], color=[0, 0, 0], patchy=1, patch_size=3)
        emitter("Wall", 900, (0, 20, 0), rot=(90, 0, 0))
        see = []
        for f in (1, 25):  # one second: two meters
            bpy.context.scene.frame_set(f)
            see.append(shot((0, -9, 20), (90, 0, 0), 32, res=(64, 64), samples=256)[:, :, 1])
        still = np.corrcoef(see[0].ravel(), see[1].ravel())[0, 1]
        moved = np.corrcoef(see[0][:, :-4].ravel(), see[1][:, 4:].ravel())[0, 1]  # 4 pixels are 2 m
        self.assertGreater(moved, 0.9)
        self.assertLess(still, 0.7)

    def test_ground_shows_through_the_bottom(self):
        do("add_primitive", kind="plane", name="Ground", size=60)
        diffuse("Ground", (0.5, 0.5, 0.5))
        do("fog", visibility_m=500, size=[20, 20, 5], color=[0, 0, 0])
        got = shot((0, 0, 20), (0, 0, 0), 5, world=1.0).mean()
        self.assertAlmostEqual(got, 0.5 * 0.02 ** (5 / 500) * 0.95, delta=0.03)

    def test_does_not_take_over_objects(self):
        box("Fog")
        self.refuse("is not fog", "fog", visibility_m=10)


class Water(Base):
    def ball(self, z0=1.0, z1=-0.5, a=1, b=25, size=0.5):
        do("add_primitive", kind="uv_sphere", name="Ball", size=size, segments=64, location=[0, 0, z0])
        do("keyframe", name="Ball", frame=a, location=[0, 0, z0])
        do("keyframe", name="Ball", frame=b, location=[0, 0, z1])

    def test_level_rises_by_what_goes_in(self):
        self.ball()
        r = do("water_surface", size=[3, 2], depth=1, frames=[1, 40], resolution=96, bodies=["Ball"])
        start, closed = volume("Water", 1)
        self.assertTrue(closed)
        self.assertAlmostEqual(start, 3.01 * 2.01 * 1.005, delta=1e-4)  # it reaches 5 mm into walls and floor
        ball = volume("Ball", 1)[0]
        for f in (30, 40):
            h = heights("Water", f, (96, 64))
            mean = (h[1:, 1:] + h[1:, :-1] + h[:-1, 1:] + h[:-1, :-1]).mean() / 4
            self.assertAlmostEqual(mean * 6 / ball, 1, delta=0.01)
        self.assertAlmostEqual(r["level_change"], ball / 6, delta=0.0002)

    def test_rebuilt_water_keeps_what_was_not_mentioned(self):
        self.ball()
        box("Crate", (0.3, 0.3, 0.3), (1, 0, 0.1))
        do("water_surface", size=[3, 2], depth=0.8, frames=[1, 5], resolution=32, bodies=["Ball"], floats=[{"object": "Crate", "density": 500}])
        bpy.data.objects["Water"].location.x = 0.25  # by hand
        r = do("water_surface", calm=1)
        self.assertEqual(r["kept"], ["bodies", "depth", "floats", "frames", "location", "resolution", "size"])
        self.assertIn("Crate", r["floats"])
        self.assertEqual(tuple(bpy.data.objects["Water"].location), (0.25, 0, 0))
        r = do("water_surface", floats=[])
        self.assertFalse(r.get("floats"))
        self.assertIsNone(bpy.data.objects["Crate"].animation_data)

    def test_waves_travel_at_the_right_speed(self):
        # Free waves after a splash: every pattern of the tank must swing at
        # w^2 = (g k + s k^3 / rho) tanh(k h), and at the Moon's pull on the Moon.
        for g in (9.81, 1.62):
            for depth in (0.1, 2.0):
                ops.op_reset_scene({})
                self.ball(b=7, z0=0.6, z1=0.1)
                sc = bpy.context.scene
                sc.gravity = (0, 0, -g)
                # The ball dips in and out, then everything is free.
                do("keyframe", name="Ball", frame=13, location=[0, 0, 0.6])
                do("water_surface", size=[4, 4], depth=depth, frames=[1, 96], resolution=64, bodies=["Ball"], calm=0)
                h = [heights("Water", f, (64, 64)) for f in range(20, 97)]
                x = np.arange(65) / 64
                w = np.ones(65)
                w[[0, -1]] = 0.5
                for m in (2, 4, 6, 8):
                    c = np.cos(math.pi * m * x) * w
                    s = np.array([c @ q @ w for q in h])
                    k = math.pi * m / 4
                    want = math.sqrt((g * k + 0.0728 / 998 * k ** 3) * math.tanh(k * depth))
                    # x(t+1) + x(t-1) = 2 cos(w dt) x(t) for a pure swing
                    got = math.acos(np.clip((s[1:-1] @ (s[2:] + s[:-2])) / (2 * s[1:-1] @ s[1:-1]), -1, 1)) * sc.render.fps
                    self.assertAlmostEqual(got / want, 1, delta=0.01)

    def test_waves_too_steep_to_stand_break(self):
        self.ball(z0=0.0, z1=0.0)
        do("keyframe", name="Ball", frame=1, location=[-1.4, 0, 0])
        do("keyframe", name="Ball", frame=25, location=[1.4, 0, 0])  # 2.8 m/s through the surface
        r = do("water_surface", size=[4, 3], depth=1, frames=[1, 48], resolution=128, bodies=["Ball"])
        self.assertIn("broke", r["warnings"][0])
        self.assertLess(r["steepest"], 0.8)
        v = [volume("Water", f)[0] for f in (1, 12, 25, 48)]
        self.assertLess(max(v) - min(v), 0.01 * volume("Ball", 1)[0])

    def test_repeats_exactly(self):
        prints = []
        for _ in range(2):
            ops.op_reset_scene({})
            self.ball()
            do("water_surface", size=[3, 2], frames=[1, 30], resolution=64, bodies=["Ball"], wind_wave_height=0.03, seed=4)
            p = Path(ops.WORKSPACE, ".bgmcp-cache", "water_Water.pc2")
            prints.append(hashlib.sha256(p.read_bytes()).hexdigest())
        self.assertEqual(*prints)
        do("water_surface", size=[3, 2], frames=[1, 30], resolution=64, bodies=["Ball"], wind_wave_height=0.03, seed=5)
        self.assertNotEqual(prints[0], hashlib.sha256(p.read_bytes()).hexdigest())

    def test_floating_depth_and_bob(self):
        for density in (200, 600, 900):
            ops.op_reset_scene({})
            side = 0.4
            draft = side * density / 998
            box("Crate", (side, side, side), (0, 0, side / 2 - draft + 0.06))  # let go 6 cm too high
            do("water_surface", size=[8, 8], depth=3, frames=[1, 240], resolution=128, edges="open",
               floats=[{"object": "Crate", "density": density}])
            z = []
            for f in range(1, 241):
                bpy.context.scene.frame_set(f)
                z.append(bpy.data.objects["Crate"].matrix_world.translation.z)
            z = np.array(z) - (side / 2 - draft)
            self.assertAlmostEqual(z[-24:].mean(), 0, delta=0.004)
            self.assertLess(np.abs(z[-24:]).max(), 0.015)
            # Bobbing: mass plus half the water moved, on a spring of density g area.
            under = density / 998
            want = 2 * math.pi * math.sqrt(draft * (1 + 0.5 * under / under) / 9.81)
            cross = np.nonzero((z[:-1] > 0) & (z[1:] <= 0))[0]
            t = [i + z[i] / (z[i] - z[i + 1]) for i in cross[:2]]
            self.assertAlmostEqual((t[1] - t[0]) / 24 / want, 1, delta=0.12)

    def test_wind_waves(self):
        do("water_surface", size=[40, 40], depth=20, frames=[1, 48], resolution=256, wind_wave_height=0.2, wind_wave_length=4)
        h = np.array([heights("Water", f, (256, 256)) for f in (1, 24, 48)])
        self.assertAlmostEqual(4 * h.std() / 0.2, 1, delta=0.12)

    def test_characters_and_moving_meshes(self):
        # A mesh changed by a modifier is read as it looks on each frame.
        o = box("Leg", (0.3, 0.3, 1), (0, 0, 0.6))
        m = o.modifiers.new("Grow", "DISPLACE")
        m.direction, m.mid_level = "Z", 0
        m.strength = 0
        m.keyframe_insert("strength", frame=1)
        m.strength = -0.4
        m.keyframe_insert("strength", frame=20)
        r = do("water_surface", size=[2, 2], frames=[1, 30], resolution=64, bodies=["Leg"])
        self.assertAlmostEqual(r["level_change"], 0.3 * 0.3 * 0.3 / 4, delta=2e-4)

    def test_keys_match_cache(self):
        self.ball()
        do("water_surface", name="A", size=[3, 2], frames=[1, 20], resolution=32, bodies=["Ball"])
        do("water_surface", name="B", size=[3, 2], frames=[1, 20], resolution=32, bodies=["Ball"], store="keys")
        for f in (1, 9, 20):
            self.assertLess(np.abs(coords("A", f) - coords("B", f)).max(), 1e-5)

    def test_rebuild_and_remove_leave_nothing(self):
        self.ball()
        crate = box("Crate", (0.3, 0.3, 0.3), (1, 0, 0.2))
        clean = state()
        args = dict(size=[4, 3], frames=[1, 12], resolution=48, bodies=["Ball"], floats=[{"object": "Crate", "density": 500}])
        do("water_surface", **args)
        do("water_surface", **args)
        self.assertEqual(len([o for o in bpy.data.objects if "Water" in o.name]), 1)
        do("water_surface", remove=True)
        self.assertEqual(state(), clean)
        self.assertAlmostEqual(crate.matrix_world.translation.z, 0.2, places=5)
        self.assertEqual(os.listdir(os.path.join(ops.WORKSPACE, ".bgmcp-cache")), [])

    def test_refusals(self):
        do("add_primitive", kind="plane", name="Sheet", size=1)
        self.ball()
        self.refuse("size is required", "water_surface")
        self.refuse("not a closed solid", "water_surface", size=[2, 2], bodies=["Sheet"])
        self.refuse("already moves it", "water_surface", size=[2, 2], floats=[{"object": "Ball", "density": 500}])
        self.refuse("break above", "water_surface", size=[9, 9], wind_wave_height=1, wind_wave_length=2)
        self.refuse("too many cells", "water_surface", size=[2, 2], frames=[1, 2000], resolution=384)
        self.refuse("is not water", "water_surface", name="Ball", size=[2, 2])
        self.refuse("no water named", "water_surface", remove=True)


if __name__ == "__main__":
    names = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    suite = unittest.defaultTestLoader.loadTestsFromNames(names, sys.modules[__name__]) if names else unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    ok = unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()
    sys.stdout.flush()
    print("FLUIDS OK" if ok else "FLUIDS FAIL")
    if not ok:
        sys.exit(1)
