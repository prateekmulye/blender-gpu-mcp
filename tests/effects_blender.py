"""Clothes, contact marks, sound keys, picture scopes, VDB volumes and the live
compositor, each measured against something these tools did not make: the
body's own surface, a known shape pressed into the ground, a sound and pictures
built from formulas, and a grid written by OpenVDB itself.
Run with blender -b --factory-startup --python-exit-code 1 -P tests/effects_blender.py."""
# proof: in-blender
import math
import sys
import tempfile
import unittest
import wave
from pathlib import Path

import bpy
import mathutils
import numpy as np
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
from gpu_mcp_bridge import ops

WS = Path(tempfile.mkdtemp()).resolve()
ops.WORKSPACE = str(WS)


def call(tool, **args):
    return ops.OPS[tool](args)


def reset(frames=100, fps=24):
    call("reset_scene")
    sc = bpy.context.scene
    sc.frame_start, sc.frame_end, sc.render.fps = 1, frames, fps


def shown(name, frame=None):
    """World points, polygons and point attribute "marks" of an object as Blender shows it."""
    if frame is not None:
        bpy.context.scene.frame_set(frame)
    o = bpy.data.objects[name].evaluated_get(bpy.context.evaluated_depsgraph_get())
    me = o.to_mesh()
    co = np.array([(o.matrix_world @ v.co)[:] for v in me.vertices])
    polys = [tuple(p.vertices) for p in me.polygons]
    marks = np.array([d.value for d in me.attributes["marks"].data]) if "marks" in me.attributes else None
    o.to_mesh_clear()
    return co, polys, marks


class Garments(unittest.TestCase):
    def setUp(self):
        reset(60)
        call("biped_new", name="P", face=False)

    def torso(self):
        """The body without its hands and forearms, nothing hidden."""
        o = bpy.data.objects["PBody"]
        masks = [m for m in o.modifiers if m.type == "MASK"]
        for m in masks:
            m.show_viewport = False
        co, polys, _ = shown("PBody")
        for m in masks:
            m.show_viewport = True
        arm = {g.index for g in o.vertex_groups if g.name.split(".")[0].rstrip("123") in ("lower_arm", "hand", "thumb", "index", "middle", "ring", "pinky")}
        free = {v.index for v in o.data.vertices if sum(g.weight for g in v.groups if g.group in arm) > 0.5}
        return BVHTree.FromPolygons(co.tolist(), [p for p in polys if not free & set(p)])

    def torso_and_arms(self):
        masks = [m for m in bpy.data.objects["PBody"].modifiers if m.type == "MASK"]
        for m in masks:
            m.show_viewport = False
        got = self.tree("PBody")
        for m in masks:
            m.show_viewport = True
        return got

    def seen(self, outer, inner, low, high):
        """Look at the body from all round: the share of looks where the outer surface is met before the inner one."""
        mid = bpy.data.objects["P"].matrix_world @ bpy.data.objects["P"].pose.bones["spine"].head
        good = total = 0
        for z in np.linspace(low, high, 12):
            for a in np.linspace(0, math.tau, 72, endpoint=False):
                d = mathutils.Vector((math.cos(a), math.sin(a), 0))
                at = mathutils.Vector((mid.x, mid.y, z)) + d * 1.5
                skin, cloth = inner.ray_cast(at, -d)[3], outer.ray_cast(at, -d)[3]
                if skin is not None:
                    total += 1
                    good += cloth is not None and cloth < skin
        self.assertGreater(total, 300)
        return good / total

    def tree(self, name):
        co, polys, _ = shown(name)
        return BVHTree.FromPolygons(co.tolist(), polys)

    def test_skin_never_shows_through_clothes_while_walking(self):
        call("garment_new", body="PBody", kind="trousers")
        call("garment_new", body="PBody", kind="shirt", sleeves=0.9)
        self.assertEqual(self.seen(self.tree("P Shirt"), self.torso(), 1.0, 1.32), 1)
        clip = call("walk_path", armature="P", points=[[0, -3]])
        call("clip_use", armature="P", clip=clip["clip"])
        worst = 1.0
        for f in range(10, 60, 10):
            bpy.context.scene.frame_set(f)
            body = self.torso()
            worst = min(worst, self.seen(self.tree("P Shirt"), body, 1.02, 1.3), self.seen(self.tree("P Trousers"), body, 0.3, 0.75))
        self.assertGreater(worst, 0.99)  # even with the hidden skin switched back on

    def test_hems_are_clean_and_where_asked(self):
        call("garment_new", body="PBody", kind="trousers", length=0.5, name="Shorts")
        co, _, _ = shown("Shorts")
        me = bpy.data.objects["Shorts"].data
        count = {}
        for p in me.polygons:
            for k in p.edge_keys:
                count[k] = count.get(k, 0) + 1
        rim = {v for k, n in count.items() if n == 1 for v in k}
        z = np.array([me.vertices[v].co.z for v in rim])
        knee = bpy.data.objects["P"].data.bones["lower_leg.L"].head_local.z
        self.assertLess(float(np.abs(z[z < 0.8] - knee).max()), 0.02)  # half the leg ends at the knee, all round
        self.assertEqual(max(count.values()), 2)

    def test_a_cape_lies_on_the_back_of_a_dressed_body(self):
        for kind in ("trousers", "shirt"):
            call("garment_new", body="PBody", kind=kind)
        call("garment_new", body="PBody", kind="cape", cloth=True, detail=0.035)
        rig = bpy.data.objects["P"]
        rig.rotation_euler.x = math.radians(75)  # face down, so the cape rests on the back
        call("bake_physics", frames=[1, 40])
        bpy.context.scene.frame_set(40)
        shirt, (co, _, _) = self.tree("P Shirt"), shown("P Cape")
        fell = sum(shirt.ray_cast(mathutils.Vector(p), mathutils.Vector((0, 0, 1)))[0] is not None for p in co)
        self.assertLess(fell / len(co), 0.02)

    def test_shoulders_stay_smooth_when_the_arms_come_down(self):
        call("garment_new", body="PBody", kind="shirt")
        rig = bpy.data.objects["P"]
        for side, turn in (("L", 1), ("R", -1)):
            b = rig.pose.bones[f"upper_arm.{side}"]
            down = mathutils.Matrix.Rotation(turn * math.radians(75), 4, "Y")
            at = mathutils.Matrix.Translation(b.head)
            b.matrix = at @ down @ at.inverted() @ b.matrix
            bpy.context.view_layer.update()
            self.assertLess(b.tail.z, b.head.z - 0.15)
        near = self.torso_and_arms()
        co, _, _ = shown("P Shirt")
        out = [near.find_nearest(p)[3] for p in co.tolist()]
        self.assertLess(max(out), 0.03)  # meters from the fabric to the skin, everywhere

    def test_a_shirt_hem_hangs_level(self):
        call("garment_new", body="PBody", kind="shirt", length=0.08)
        co, _, _ = shown("P Shirt")
        J = bpy.data.objects["P"].data.bones
        hip, ankle = J["upper_leg.L"].head_local.z, J["foot.L"].head_local.z
        hem = hip - 0.08 * (hip - ankle)
        self.assertLess(abs(float(co[:, 2].min()) - hem), 0.004)

    def test_a_character_stored_lying_down_in_centimeters_gets_the_same_clothes(self):
        call("garment_new", body="PBody", kind="trousers", name="A")
        call("garment_new", body="PBody", kind="shirt", name="B")
        call("garment_new", body="PBody", kind="cape", name="C")
        upright = {n: shown(n)[0] for n in "ABC"}
        reset(60)
        call("biped_new", name="P", face=False)
        rig, body = bpy.data.objects["P"], bpy.data.objects["PBody"]
        store = mathutils.Matrix.Rotation(-math.pi / 2, 4, "X") @ mathutils.Matrix.Scale(100, 4)
        rig.data.transform(store)
        body.data.transform(store)
        rig.matrix_world = rig.matrix_world @ store.inverted()
        bpy.context.view_layer.update()
        self.assertAlmostEqual(float(np.ptp(shown("PBody")[0][:, 2])), 1.75, delta=0.2)
        for n, kind in (("A", "trousers"), ("B", "shirt"), ("C", "cape")):
            call("garment_new", body="PBody", kind=kind, name=n)
            near = mathutils.kdtree.KDTree(len(upright[n]))
            for i, v in enumerate(upright[n]):
                near.insert(v, i)
            near.balance()
            self.assertLess(max(near.find(v)[2] for v in shown(n)[0]), 0.002)

    def test_shirt_goes_over_trousers(self):
        call("garment_new", body="PBody", kind="trousers")
        call("garment_new", body="PBody", kind="shirt")
        self.assertGreater(self.seen(self.tree("P Shirt"), self.tree("P Trousers"), 0.92, 1.04), 0.995)

    def test_skirt_swings_and_keeps_its_length(self):
        call("garment_new", body="PBody", kind="skirt", cloth=True)
        clip = call("walk_path", armature="P", points=[[0, -4]])
        call("clip_use", armature="P", clip=clip["clip"])
        o = bpy.data.objects["P Skirt"]
        o.modifiers["Thickness"].show_viewport = False
        before = shown("P Skirt", 1)[0]
        call("bake_physics", frames=[1, 50])
        after = shown("P Skirt", 50)[0]
        self.assertTrue(np.isfinite(after).all())
        edges = np.array([e.vertices[:] for e in o.data.edges])
        length = [np.linalg.norm(c[edges[:, 0]] - c[edges[:, 1]], axis=1).sum() for c in (before, after)]
        self.assertLess(abs(length[1] / length[0] - 1), 0.06)  # fabric does not stretch
        waist = o.vertex_groups["Held"].index
        held = [v.index for v in o.data.vertices if any(g.group == waist and g.weight > 0.99 for g in v.groups)]
        hips = np.array(bpy.data.objects["P"].matrix_world @ bpy.data.objects["P"].pose.bones["hips"].head)
        self.assertLess(float(np.linalg.norm(after[held].mean(0) - hips)), 0.2)
        self.assertLess(float(hips[1]), -0.8)

    def test_refusals(self):
        call("add_primitive", kind="cube", name="Box")
        for bad in (dict(body="Box", kind="shirt"), dict(body="PBody", kind="shirt", cloth=True), dict(body="PBody", kind="hat")):
            with self.assertRaises(ops.OpError):
                call("garment_new", **bad)
        self.assertNotIn("P Shirt", bpy.data.objects)


class Marks(unittest.TestCase):
    def roll(self):
        """A ball of 20 cm radius that comes down, touches the ground and rolls 2 m along X."""
        reset(60)
        call("add_primitive", kind="plane", name="Floor", size=6)
        call("add_primitive", kind="uv_sphere", name="Ball", size=0.4, location=[-1, 0, 0.2])
        call("animate", target="objects/Ball", prop="location", keys=[[1, [-1, 0, 1]], [10, [-1, 0, 0.2]], [50, [1, 0, 0.2]], [60, [1, 0, 1]]], interpolation="LINEAR")

    def test_a_ball_leaves_a_groove_of_its_own_shape(self):
        self.roll()
        call("contact_marks", ground="Floor", touching=["Ball"], depth=0.06, rim=0, detail=0.015)
        co, _, _ = shown("Floor", 60)
        lane = (np.abs(co[:, 0]) < 0.6) & (np.abs(co[:, 1]) < 0.35)
        x = co[lane]
        # A ball of radius R rolled through a layer of depth d leaves a round groove.
        want = np.minimum(0.06, 0.2 - np.sqrt(np.maximum(0.2 ** 2 - x[:, 1] ** 2, 0)))
        self.assertGreater(int((want < 0.03).sum()), 200)
        self.assertLess(float(np.abs(x[:, 2] - want).mean()), 0.004)
        self.assertLess(float(np.abs(x[np.abs(x[:, 1]) < 0.02, 2]).max()), 0.004)
        # Away from the ball nothing changed.
        far = np.abs(co[:, 1]) > 0.5
        self.assertLess(float(np.abs(co[far, 2] - 0.06).max()), 1e-5)

    def test_marks_appear_when_touched_and_any_frame_shows_alone(self):
        self.roll()
        call("contact_marks", ground="Floor", touching=["Ball"], depth=0.05, rim=0, detail=0.02)

        def reach(f):
            co, _, m = shown("Floor", f)
            return float(co[m > 0.9][:, 0].max())
        jumped = reach(30)  # straight to the middle, without playing up to it
        self.assertLess(abs(jumped - (-1 + 2 * (30 - 10) / 40)), 0.2)
        self.assertGreater(reach(50), 0.95)
        self.assertEqual(reach(30), jumped)
        self.assertEqual(int((shown("Floor", 1)[2] > 0.01).sum()), 0)

    def test_wet_marks_dry_and_change_the_material(self):
        self.roll()
        call("set_material", name="Floor", base_color=[0.5, 0.5, 0.5, 1], roughness=0.9)
        told = call("contact_marks", ground="Floor", touching=["Ball"], look="wet", detail=0.02, stay_seconds=0.25, fade_seconds=0.5)
        self.assertEqual(len(told["materials"]), 1)
        co, _, m = shown("Floor", 40)
        self.assertLess(float(np.abs(co[:, 2]).max()), 1e-6)  # wet, not dented
        old = m[(np.abs(co[:, 1]) < 0.01) & (np.abs(co[:, 0] + 0.7) < 0.1)]
        new = m[(np.abs(co[:, 1]) < 0.01) & (np.abs(co[:, 0] - 0.4) < 0.05)]
        self.assertLess(float(old.max()), 0.05)
        self.assertGreater(float(new.max()), 0.95)

    def test_nothing_touching_is_an_error_and_changes_nothing(self):
        reset(10)
        call("add_primitive", kind="plane", name="Floor", size=6)
        call("add_primitive", kind="cube", name="High", size=1, location=[0, 0, 4])
        with self.assertRaises(ops.OpError) as e:
            call("contact_marks", ground="Floor", touching=["High"])
        self.assertIn("nothing touches", str(e.exception))
        self.assertEqual(len(bpy.data.objects["Floor"].data.vertices), 4)


RATE = 22050


def sound(name, x):
    with wave.open(str(WS / name), "wb") as f:
        f.setnchannels(1), f.setsampwidth(2), f.setframerate(RATE)
        f.writeframes((np.clip(x, -1, 1) * 32000).astype("<i2").tobytes())
    return str(WS / name)


class Sound(unittest.TestCase):
    def drums(self):
        """Six seconds: a 60 Hz kick every half second (120 a minute) under a steady 5 kHz tone that is on from 2 s to 4 s."""
        t = np.arange(6 * RATE) / RATE
        kick = np.zeros(len(t))
        for b in np.arange(0.25, 6, 0.5):
            d = t - b
            kick += np.where(d >= 0, np.sin(2 * np.pi * 60 * d) * np.exp(-np.maximum(d, 0) * 18), 0)
        return sound("drums.wav", 0.6 * kick + 0.2 * np.sin(2 * np.pi * 5000 * t) * ((t > 2) & (t < 4)))

    def test_beats_and_tempo(self):
        reset(150)
        call("add_light", kind="point", name="Lamp", energy=10)
        got = call("sound_keys", audio=self.drums(), target="lights/Lamp", prop="energy", band="bass", follow="beats", low=10, high=500, markers=True)
        want = np.arange(0.25, 6, 0.5)
        self.assertEqual(got["beat_count"], len(want))
        self.assertLess(float(np.abs(np.array(got["beats"]) - want).max()), 0.03)  # seconds
        self.assertLess(abs(got["tempo_bpm"] - 120), 2)
        self.assertEqual(len(bpy.context.scene.timeline_markers), len(want))
        lamp = bpy.data.lights["Lamp"]
        sc = bpy.context.scene
        lit = []
        for f in range(1, 140):
            sc.frame_set(f)
            lit.append(lamp.energy)
        self.assertGreater(lit[6], 450)
        self.assertLess(lit[5], 60)

    def test_a_band_hears_only_itself(self):
        reset(150)
        call("add_primitive", kind="cube", name="Box")
        call("sound_keys", audio=self.drums(), target="objects/Box", prop="scale", index=2, band="treble", low=1, high=3, attack=0, release=0.05)
        sc, size = bpy.context.scene, []
        for f in range(1, 145):
            sc.frame_set(f)
            size.append(bpy.data.objects["Box"].scale.z)
        size, t = np.array(size), np.arange(144) / 24
        self.assertGreater(float(size[(t > 2.2) & (t < 3.8)].min()), 2.8)
        self.assertLess(float(size[(t < 1.8) | (t > 4.4)].max()), 1.1)  # the kicks do not move it

    def test_refusals(self):
        reset()
        call("add_light", kind="point", name="Lamp")
        with self.assertRaises(ops.OpError):
            call("sound_keys", audio=sound("quiet.wav", np.zeros(RATE)), target="lights/Lamp", prop="energy")
        self.assertIsNone(bpy.data.lights["Lamp"].animation_data)


def picture(name, rgb):
    h, w = rgb.shape[:2]
    img = bpy.data.images.new("t", w, h)
    img.pixels.foreach_set(np.dstack([rgb, np.ones((h, w))]).astype(np.float32).ravel())
    img.filepath_raw, img.file_format = str(WS / name), "PNG"
    img.save()
    bpy.data.images.remove(img)
    return str(WS / name)


class Scopes(unittest.TestCase):
    def test_a_grey_ramp_reads_as_what_it_is(self):
        ramp = np.repeat(np.repeat(np.linspace(0, 1, 256)[None, :, None], 64, 0), 3, 2)
        s = call("picture_scopes", picture=picture("ramp.png", ramp), output=str(WS / "scopes.png"))
        self.assertLess(abs(s["luma"]["mean"] - 0.5), 0.003)
        self.assertLess(max(abs(v - 1 / 16) for v in s["histogram_16"]), 0.005)
        self.assertLess(s["saturation"]["highest"], 0.002)
        self.assertEqual(s["neutral_cast"], [0, 0, 0])
        # In the drawn waveform a ramp is a diagonal line.
        img = bpy.data.images.load(str(WS / "scopes.png"))
        w, h = img.size
        px = np.array(img.pixels[:]).reshape(h, w, 4)[h - 8 - 256:h - 8, 8:8 + 384, 1]
        bpy.data.images.remove(img)
        line = px.argmax(0) / 255
        self.assertLess(float(np.abs(line - np.linspace(0, 1, 384))[8:-8].mean()), 0.02)

    def test_colours_land_at_their_broadcast_angles(self):
        for rgb, angle in (((1, 0, 0), 102.9), ((0, 1, 0), 229.7), ((0, 0, 1), 354.8)):  # Rec. 709 vectorscope
            s = call("picture_scopes", picture=picture("flat.png", np.ones((32, 32, 3)) * np.array(rgb) * 0.8))
            self.assertLess(abs(s["hue_angle_deg"] - angle), 1.0)

    def test_faults_are_named(self):
        x = np.full((64, 64, 3), 0.5)
        x[:10] = 1
        self.assertTrue(any("white" in n for n in call("picture_scopes", picture=picture("hot.png", x))["notes"]))
        x = np.random.default_rng(1).uniform(0.2, 0.8, (64, 64, 1)) * np.array([1.08, 1, 0.92])
        self.assertTrue(any("lean red" in n for n in call("picture_scopes", picture=picture("warm.png", x))["notes"]))


class Volumes(unittest.TestCase):
    def test_sequence_plays_and_renders(self):
        import openvdb
        reset(20)
        (WS / "smoke").mkdir(exist_ok=True)
        for i in range(1, 6):  # a ball of smoke, 2 m wide, that rises 0.5 m a frame
            g = openvdb.createLevelSetSphere(radius=1.0, center=(0, 0, 0.5 * i), voxelSize=0.1)
            fog = openvdb.FloatGrid()
            fog.transform = g.transform
            a = np.zeros((60, 60, 90), np.float32)
            k = (np.stack(np.meshgrid(*(np.arange(n) for n in a.shape), indexing="ij"), -1) - 30) * 0.1
            a[np.linalg.norm(k - [0, 0, 0.5 * i], axis=-1) < 1] = 1
            fog.copyFromArray(a, ijk=(-30, -30, -30))
            fog.name = "density"
            heat = fog.deepCopy()
            heat.name = "flame"
            openvdb.write(str(WS / "smoke" / f"puff_{i:04d}.vdb"), grids=[fog, heat])
        told = call("vdb_import", path=str(WS / "smoke" / "puff_0003.vdb"), name="Puff", look="fire", start=5)
        self.assertEqual(told["sequence"], [5, 9])
        self.assertEqual(set(told["grids"]), {"density", "flame"})
        call("set_camera", location=[0, -9, 1.5], target=[0, 0, 1.5], lens_mm=35)
        call("set_world", color=[0, 0, 0], strength=0)
        middle = []
        for f in (5, 7, 9):
            bpy.context.scene.frame_set(f)
            out = str(WS / f"puff{f}.png")
            call("render", output=out, engine="cycles", samples=8, width=96, height=96)
            img = bpy.data.images.load(out)
            px = np.array(img.pixels[:]).reshape(96, 96, 4)
            bpy.data.images.remove(img)
            lit = np.argwhere(px[..., 0] > 0.1)
            middle.append(1.5 + (lit[:, 0].mean() - 47.5) / 96 * 9 * 36 / 35)
            self.assertLess(float(px[:4, :4, :3].max()), 0.05)
        self.assertLess(max(abs(m - w) for m, w in zip(middle, (0.5, 1.5, 2.5))), 0.12)  # meters: the glow is where the file puts it

    def test_a_broken_file_is_refused(self):
        reset()
        (WS / "bad.vdb").write_bytes(b"not a volume")
        with self.assertRaises(ops.OpError):
            call("vdb_import", path=str(WS / "bad.vdb"))
        self.assertEqual(len(bpy.data.volumes), 0)


class Live(unittest.TestCase):
    def test_live_compositor_reaches_every_view(self):
        reset()

        def modes():
            return {s.shading.use_compositor for w in bpy.data.screens for a in w.areas for s in a.spaces if s.type == "VIEW_3D"}
        told = call("compositor", effects=[{"effect": "glare", "type": "bloom"}], live=True)
        self.assertGreater(told["live_views"], 0)
        self.assertEqual(modes(), {"ALWAYS"})
        call("compositor", effects=[])
        self.assertEqual(modes(), {"DISABLED"})

    def test_effects_see_every_render_layer_in_its_place(self):
        """A red card in front of a green one, each on its own layer, must look as if rendered together."""
        reset()
        for name, y, x, color in (("Red", 0, -0.5, (1, 0, 0, 1)), ("Green", 2, 0.5, (0, 1, 0, 1))):
            call("add_primitive", kind="plane", name=name, size=2, location=[x, y, 0], rotation_deg=[90, 0, 0])
            call("set_material", name=name, material=name, base_color=[0, 0, 0, 1], emission_color=list(color), emission_strength=1)
        call("world_sky", kind="color", color=[0, 0, 1], strength=1)
        call("set_camera", location=[0, -8, 0], target=[0, 0, 0], lens_mm=50)
        size = dict(width=96, height=54, engine="cycles", samples=1, device="cpu", denoise=False)

        def look(path):
            call("render", output=str(WS / path), **size)
            i = bpy.data.images.load(str(WS / path), check_existing=False)
            a = np.array(i.pixels[:]).reshape(54, 96, 4)[..., :3]
            bpy.data.images.remove(i)
            return a
        one = look("one.png")
        call("view_layers", collections=[{"name": "A", "objects": ["Green"]}, {"name": "B", "objects": ["Red"]}], layers=[{"name": "back", "include": ["A"]}, {"name": "front", "include": ["B"]}])
        told = call("compositor", effects=[{"effect": "exposure", "value": 0}])
        self.assertEqual(told["layers"], ["back", "front"])
        self.assertLess(np.abs(look("two.png") - one).mean(), 0.01)


names = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
result = unittest.main(argv=["effects", *names], exit=False, verbosity=2).result
sys.exit(not result.wasSuccessful())
