"""Blender-side proof for plans to scale, panoramas, fisheye pictures and pictures for two eyes.

Small glowing balls stand at known places. Where each is in the finished picture is measured from its pixels, and has to
be where the reply says and where plain geometry puts it.

    "$BLENDER_PATH" -b --factory-startup --python-exit-code 1 --python tests/views.py -- [TestClass ...]
"""
# proof: in-blender
import json
import math
import os
import re
import struct
import sys
import tempfile
import unittest
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
from gpu_mcp_bridge import ops

TMP = tempfile.TemporaryDirectory()
ops.WORKSPACE = str(Path(TMP.name).resolve())
WS = Path(ops.WORKSPACE)
call = lambda op, **a: ops.OPS[op](a)
COLORS = [(1, 0, 0), (0, 1, 0), (0, 0, 1), (1, 1, 0), (0, 1, 1), (1, 0, 1)]


def shine(name, color, strength=1.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    n = m.node_tree.nodes
    n.clear()
    e, out = n.new("ShaderNodeEmission"), n.new("ShaderNodeOutputMaterial")
    e.inputs[0].default_value, e.inputs[1].default_value = (*color, 1), strength
    m.node_tree.links.new(e.outputs[0], out.inputs[0])
    return m


def balls(places, size=0.02):
    """A ball at every place, as large as size times its distance from the camera at 0."""
    out = []
    for k, p in enumerate(places):
        bpy.ops.mesh.primitive_uv_sphere_add(radius=size if size > 0.05 else size * float(np.linalg.norm(p)), location=p, segments=32, ring_count=16)
        o = bpy.context.object
        o.name = f"Ball {k}"
        o.data.materials.append(shine(o.name, COLORS[k]))
        out.append(o)
    return out


def empty():
    call("reset_scene")
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    s = bpy.context.scene
    s.world = bpy.data.worlds.new("Dark")
    s.world.use_nodes = True
    s.world.node_tree.nodes["Background"].inputs[1].default_value = 0
    s.view_settings.view_transform = "Standard"


def camera(at=(0, 0, 0), turn=(math.pi / 2, 0, 0), lens=36.0):
    c = bpy.data.cameras.new("Cam")
    c.lens = lens
    o = bpy.data.objects.new("Cam", c)
    o.location, o.rotation_euler = at, turn
    bpy.context.scene.collection.objects.link(o)
    bpy.context.scene.camera = o
    bpy.context.view_layer.update()
    return o


def picture(name="out.png"):
    im = bpy.data.images.load(str(WS / name), check_existing=False)
    im.colorspace_settings.name = "Non-Color"
    w, h = im.size
    a = np.array(im.pixels[:], np.float32).reshape(h, w, -1)[::-1]
    bpy.data.images.remove(im)
    return a


def found(a, k):
    """The middle of ball k in a picture, in pixels from its upper left corner."""
    c = np.array(COLORS[k], float)
    near = np.where(c > 0, a[..., :3], 1 - a[..., :3]).min(2)
    w = np.where(near > 0.5, near, 0)
    y, x = np.nonzero(w)
    if not len(x):
        return None
    return np.array([np.average(x + 0.5, weights=w[y, x]), np.average(y + 0.5, weights=w[y, x])])


def shot(kind, **a):
    if "record" in a:
        a["record"] = str(WS / a["record"])
    return call("view_render", output=str(WS / "out.png"), kind=kind, **{"samples": 8, "denoise": False, "device": "cpu", **a})


class Case(unittest.TestCase):
    def setUp(self):
        empty()

    def agree(self, got, count, most=0.5, eye=None, picture_=None):
        """Every ball is where the reply says."""
        a = picture() if picture_ is None else picture_
        for k in range(count):
            p = got["points"][k]
            p = p[eye] if eye else p["views"][0] if "views" in p else p
            real = found(a, k)
            self.assertIsNotNone(real, k)
            off = np.abs(real - p["px"]).max()
            self.assertLess(off, most, (k, real, p))


class Plan(Case):
    def test_a_length_can_be_measured_in_the_picture(self):
        balls([(0, 0, 0), (7.3, 0, 1), (0, 4.1, 5)], 0.1)
        got = shot("plan", **{"from": ["top"]}, px_per_m=80, points=["Ball 0", "Ball 1", "Ball 2"])
        a = picture()
        p = [found(a, k) for k in range(3)]
        self.assertLess(abs((p[1] - p[0])[0] / 80 - 7.3), 0.002)
        self.assertLess(abs((p[0] - p[2])[1] / 80 - 4.1), 0.002)
        self.agree(got, 3, 0.2)

    def test_a_drawing_to_scale_prints_at_its_scale(self):
        balls([(0, 0, 0), (5, 0, 0)], 0.1)
        got = shot("plan", **{"from": ["top"]}, scale=50, dpi=300)
        a = picture()
        px = (found(a, 1) - found(a, 0))[0]
        self.assertLess(abs(px / 300 * 25.4 - 100.0), 0.05)  # 5 m at 1:50 are 100 mm on paper
        raw = (WS / "out.png").read_bytes()
        i = raw.index(b"pHYs")
        self.assertEqual(struct.unpack(">IIB", raw[i + 4:i + 13]), (11811, 11811, 1))
        self.assertAlmostEqual(got["px_per_m"], 300 / 0.0254 / 50, 6)

    def test_views_of_all_sides_stand_in_line(self):
        balls([(1, 2, 0.5), (4, -1, 2.5), (-2, 0.5, 1)], 0.1)
        got = shot("plan", **{"from": ["top", "front", "right", "left", "back", "bottom"]}, px_per_m=40, points=[f"Ball {k}" for k in range(3)])
        a = picture()
        at = {}
        for v in got["views"]:
            x, y, w, h = v["rect"]
            at[v["name"]] = [found(a[y:y + h, x:x + w], k) + (x, y) for k in range(3)]
            for k in range(3):
                q = next(q for q in got["points"][k]["views"] if q["view"] == v["name"])
                self.assertLess(np.abs(at[v["name"]][k] - q["px"]).max(), 0.2)
        for k in range(3):
            self.assertLess(abs(at["top"][k][0] - at["front"][k][0]), 0.2)
            self.assertLess(abs(at["right"][k][1] - at["front"][k][1]), 0.2)
            self.assertLess(abs(at["left"][k][1] - at["front"][k][1]), 0.2)
        d = [40 * (b - a_) for a_, b in zip((1, 2, 0.5), (4, -1, 2.5))]
        for name, x, y in (("top", d[0], -d[1]), ("bottom", d[0], d[1]), ("front", d[0], -d[2]), ("back", -d[0], -d[2]), ("right", d[1], -d[2]), ("left", -d[1], -d[2])):
            np.testing.assert_allclose(at[name][1] - at[name][0], (x, y), rtol=0, atol=0.25, err_msg=name)

    def test_a_cut_shows_the_inside_of_a_closed_house(self):
        bpy.ops.mesh.primitive_cube_add(size=4, location=(0, 0, 2))
        m = bpy.data.materials.new("Wall")
        bpy.context.object.data.materials.append(m)
        ball, = balls([(1, 0.5, 1)], 0.2)
        ball.data.materials[0] = bpy.data.materials.new("Plain")
        ball.data.materials[0].diffuse_color = (1, 0, 0, 1)
        ball.data.materials[0].use_nodes = True
        ball.data.materials[0].node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (1, 0, 0, 1)
        whole = shot("plan", **{"from": ["top"]}, px_per_m=40, points=["Ball 0"])
        self.assertNotIn("cut_away", whole["points"][0]["views"][0])
        red = lambda a: (a[..., 0] > 2 * a[..., 1] + 0.1).sum()
        self.assertEqual(red(picture()), 0)
        got = shot("plan", **{"from": ["top"]}, px_per_m=40, cut=1.6, points=["Ball 0", [0, 0, 3]])
        a = picture()
        self.assertGreater(red(a), 0.6 * math.pi * 8 ** 2)
        x, y = (int(v) for v in got["points"][0]["views"][0]["px"])
        self.assertGreater(a[y, x, 0], 0.4)  # lit, though the roof still stands
        self.assertTrue(got["points"][1]["views"][0]["cut_away"])

    def test_what_stands_before_the_box_is_left_out(self):
        balls([(0, 0, 1), (0, -6, 1), (0, 6, 3)], 0.5)
        got = shot("plan", **{"from": ["front"]}, center=[0, 0, 2], size=[4, 4, 4], width=200, points=["Ball 0", "Ball 1", "Ball 2"])
        a = picture()
        self.assertIsNone(found(a, 1))
        for k in (0, 2):  # what is behind the box still shows
            self.assertLess(np.abs(found(a, k) - got["points"][k]["views"][0]["px"]).max(), 0.5)
        self.assertEqual([bool(p["views"][0].get("cut_away")) for p in got["points"]], [False, True, False])

    def test_the_paper_is_white_or_clear(self):
        balls([(0, 0, 0), (3, 3, 0)], 0.1)
        shot("plan", **{"from": ["top"]}, width=200)
        self.assertEqual(picture()[2, 2, :3].tolist(), [1, 1, 1])
        shot("plan", **{"from": ["top"]}, width=200, transparent=True)
        self.assertEqual(picture()[2, 2, 3], 0)

    def test_too_large_a_sheet_is_refused_with_a_scale_that_fits(self):
        balls([(0, 0, 0), (300, 0, 0)], 0.1)
        with self.assertRaisesRegex(ops.OpError, r"scale 1:\d+") as no:
            shot("plan", scale=50)
        fits = int(re.search(r"scale 1:(\d+)", str(no.exception))[1])
        got = shot("plan", scale=fits, points=["Ball 0", "Ball 1"], samples=1)
        px = [p["views"][0]["px"] for p in got["points"]]
        self.assertAlmostEqual((px[1][0] - px[0][0]) / 300 * 0.0254 * fits, 300, 1)

    def test_a_very_small_drawing_gets_paper_around_it(self):
        balls([(0, 0, 0)], 0.6)
        got = shot("plan", **{"from": ["top", "front"]}, center=[0, 0, 0], size=[2, 2, 2], px_per_m=4, points=["Ball 0"], samples=64)
        self.assertEqual(got["px_per_m"], 4)
        a = picture()
        for v, p in zip(got["views"], got["points"][0]["views"]):
            x, y, w, h = v["rect"]
            self.assertEqual((w, h), (16, 16))
            self.assertLess(np.abs(found(a[y:y + h, x:x + w], 0) + (x, y) - p["px"]).max(), 0.5)

    def test_a_compositor_that_cuts_out_does_not_empty_the_other_views(self):
        balls([(0, 0, 0)], 0.5)
        s = bpy.context.scene
        g = bpy.data.node_groups.new("Cut", "CompositorNodeTree")
        g["bgmcp_alpha_out"] = True
        s.compositing_node_group, s.render.use_compositing = g, True
        got = shot("plan", **{"from": ["top", "front", "left"]}, center=[0, 0, 0], size=[2, 2, 2], width=300, light="scene")
        a = picture()
        for v in got["views"]:
            x, y, w, h = v["rect"]
            self.assertIsNotNone(found(a[y:y + h, x:x + w], 0), v["name"])
            self.assertLess(a[y + 2, x + 2, :3].max(), 0.1, v["name"])  # the dark of the scene, not paper

    def test_a_picture_and_its_record_come_together_or_not_at_all(self):
        balls([(0, 0, 0)], 0.5)
        ask = {"from": ["top"], "record": "out.json"}
        shot("plan", **ask, width=100)
        was = [(WS / n).read_bytes() for n in ("out.png", "out.json")]
        real = os.replace

        def full(a, b):
            if str(b).endswith("out.json"):
                raise OSError(28, "No space left on device")
            real(a, b)
        os.replace = full
        try:
            self.assertRaises(OSError, shot, "plan", **ask, width=200)
        finally:
            os.replace = real
        self.assertEqual([(WS / n).read_bytes() for n in ("out.png", "out.json")], was)
        self.assertEqual([p.name for p in WS.iterdir() if p.name.startswith(".bgmcp-")], [])

    def test_a_small_copy_to_look_at(self):
        balls([(0, 0, 0)], 0.5)
        got = shot("plan", width=800, preview=str(WS / "small.png"), preview_size=200)
        self.assertEqual(max(picture(Path(got["preview"]).name).shape), 200)


ROUND = [(0, 10, 0), (6, 8, 2), (9, -4, 3), (-1, -10, -2), (-7, 1, 6), (1, 2, -9)]


class Panorama(Case):
    def test_every_direction_is_where_it_should_be(self):
        balls(ROUND)
        camera()
        got = shot("panorama", width=1000, points=[f"Ball {k}" for k in range(6)])
        self.agree(got, 5, 0.4)
        for k, p in enumerate(ROUND):
            lon, lat = math.atan2(p[0], p[1]), math.atan2(p[2], math.hypot(p[0], p[1]))
            np.testing.assert_allclose(got["points"][k]["px"], [500 + lon / math.tau * 1000, 250 - lat / math.pi * 500], rtol=0, atol=0.01)

    def test_the_two_sides_meet(self):
        camera()
        w = bpy.context.scene.world.node_tree
        w.nodes["Background"].inputs[1].default_value = 1
        s = w.nodes.new("ShaderNodeTexNoise")
        c = w.nodes.new("ShaderNodeTexCoord")
        w.links.new(c.outputs["Generated"], s.inputs["Vector"])
        w.links.new(s.outputs["Color"], w.nodes["Background"].inputs[0])
        got = shot("panorama", width=512)
        a = picture()[..., :3] * 255
        self.assertAlmostEqual(got["seam"]["step"], float(np.abs(a[:, 0] - a[:, -1]).mean()), 1)
        self.assertLess(got["seam"]["step"], 1.5 * got["seam"]["usual"] + 0.2)

    def test_it_is_level_though_the_camera_looks_down(self):
        balls(ROUND[:3])
        camera(turn=(math.radians(60), math.radians(10), math.radians(-20)))
        got = shot("panorama", width=800, points=["Ball 0", "Ball 1", "Ball 2"])
        self.agree(got, 3)
        self.assertAlmostEqual(got["points"][0]["px"][1], 200, 1)  # as high as the camera, so on the horizon
        got = shot("panorama", width=800, level=False, points=["Ball 0", "Ball 1", "Ball 2"])
        self.agree(got, 3)
        self.assertGreater(abs(got["points"][0]["px"][1] - 200), 40)

    def test_a_part_of_the_round_view(self):
        balls(ROUND[:3])
        camera()
        got = shot("panorama", width=900, longitude=[-30, 120], latitude=[-20, 40], points=["Ball 0", "Ball 1", "Ball 2"])
        self.assertEqual(got["size"], [900, 360])
        self.agree(got, 3)
        self.assertNotIn("seam", got)

    def test_without_a_camera_from_a_place(self):
        for o, p in zip(balls(ROUND[:3]), ROUND):
            o.location = np.add(p, (5, -3, 2))
        got = shot("panorama", width=800, at=[5, -3, 2], look_at="Ball 1", points=["Ball 0", "Ball 1", "Ball 2"])
        self.agree(got, 3)
        self.assertAlmostEqual(got["points"][1]["px"][0], 400, 2)
        self.assertIsNone(bpy.context.scene.camera)


class Fisheye(Case):
    def test_both_lenses(self):
        balls(ROUND[:3] + [(-7, 1, 6)])
        camera()
        for lens in ("equidistant", "equisolid"):
            for fov in (180, 230):
                got = shot("fisheye", width=600, lens=lens, fov_deg=fov, points=[f"Ball {k}" for k in range(4)])
                a = picture()
                for k in range(4):
                    p = got["points"][k]
                    if p["inside"]:
                        self.assertLess(np.abs(found(a, k) - p["px"]).max(), 0.6, (lens, fov, k))
                self.assertEqual([p["inside"] for p in got["points"]], [True, True, fov == 230, True])
                off = math.acos(ROUND[1][1] / np.linalg.norm(ROUND[1]))
                r = off / math.radians(fov / 2) if lens == "equidistant" else math.sin(off / 2) / math.sin(math.radians(fov / 4))
                self.assertAlmostEqual(math.dist(got["points"][1]["px"], (300, 300)), 300 * r, 1)


NEAR = [(0, 5, 0), (0.8, 2.5, 0.4), (-3, 12, 1)]


class Stereo(Case):
    def test_the_shift_between_the_eyes_is_that_of_the_known_distance(self):
        balls(NEAR)
        camera()
        for how in ("offaxis", "parallel", "toe"):
            got = shot("stereo", width=800, height=400, eyes=how, eye_distance=0.2, screen_distance=5, points=[f"Ball {k}" for k in range(3)])
            self.assertEqual(got["size"], [1600, 400])
            a = picture()
            for eye, part, x in (("left", a[:, :800], 0), ("right", a[:, 800:], 800)):
                for k in range(3):
                    p = got["points"][k][eye]
                    self.assertLess(np.abs(found(part, k) + (x, 0) - p["px"]).max(), 0.5, (how, eye, k))
            if how != "toe":
                for k, (_x, y, _z) in enumerate(NEAR):
                    shift = 0.2 * 800 * ((1 / 5 if how == "offaxis" else 0) - 1 / y)
                    self.assertAlmostEqual(got["points"][k]["shift_px"], shift, 2)

    def test_a_lens_fitted_to_the_height(self):
        """Blender takes the wrong side of the sensor here, which puts the screen at another distance."""
        balls(NEAR)
        cam = camera(lens=30)
        for fit, w, h in (("VERTICAL", 700, 300), ("VERTICAL", 300, 500), ("HORIZONTAL", 300, 500), ("AUTO", 300, 500)):
            cam.data.sensor_fit = fit
            got = shot("stereo", width=w, height=h, eye_distance=0.5, screen_distance=5, points=["Ball 0"])
            a = picture()
            self.assertAlmostEqual(got["points"][0]["shift_px"], 0, 2)
            for eye, x in (("left", 0), ("right", w)):
                self.assertLess(np.abs(found(a[:, x:x + w], 0) + (x, 0) - got["points"][0][eye]["px"]).max(), 0.5, (fit, w, h, eye))

    def test_the_camera_stands_in_the_middle_of_the_eyes(self):
        balls(NEAR)
        camera()
        got = shot("stereo", width=400, height=200, eyes="parallel", eye_distance=0.2, points=["Ball 0"])
        self.assertAlmostEqual(200 - got["points"][0]["left"]["px"][0], got["points"][0]["right"]["px"][0] - 400 - 200, 3)
        self.assertEqual([v["offset_m"] for v in got["views"]], [-0.1, 0.1])

    def test_the_screen_is_where_the_camera_looks_unless_said(self):
        balls(NEAR[:1], 0.5)
        camera()
        got = shot("stereo", width=400, height=200)
        self.assertAlmostEqual(got["screen_distance"], 4.5, 2)
        self.assertEqual(got["eye_distance"], 0.065)

    def test_layouts(self):
        balls(NEAR[:1])
        camera()
        side = shot("stereo", width=400, height=200, eyes="parallel", eye_distance=0.4)
        a = picture()
        left, right = a[:, :400, :3], a[:, 400:, :3]
        over = shot("stereo", width=400, height=200, eyes="parallel", eye_distance=0.4, layout="top_bottom")
        b = picture()[..., :3]
        np.testing.assert_array_equal(b, np.vstack([left, right]))
        shot("stereo", width=400, height=200, eyes="parallel", eye_distance=0.4, layout="cross_eyed")
        np.testing.assert_array_equal(picture()[..., :3], np.hstack([right, left]))
        shot("stereo", width=400, height=200, eyes="parallel", eye_distance=0.4, layout="anaglyph")
        np.testing.assert_array_equal(picture()[..., :3], np.dstack([left[..., 0], right[..., 1:]]))
        self.assertEqual((side["size"], over["size"]), ([800, 200], [400, 400]))

    def test_eyes_that_would_have_to_turn_apart_are_told(self):
        balls(NEAR)
        camera()
        got = shot("stereo", width=400, height=200, eye_distance=0.3, screen_distance=2)
        self.assertAlmostEqual(got["far_shift_percent"], 15.0, 3)
        self.assertIn("eye_distance", got["note"])

    def test_a_round_view_for_two_eyes_is_right_on_all_sides(self):
        balls(ROUND[:5])
        camera()
        for how in ("parallel", "offaxis"):
            got = shot("stereo_panorama", width=1200, eyes=how, eye_distance=0.5, screen_distance=5, points=[f"Ball {k}" for k in range(5)])
            self.assertEqual(got["size"], [1200, 1200])
            a = picture()
            for eye, part, y in (("left", a[:600], 0), ("right", a[600:], 600)):
                for k in range(5):
                    p = got["points"][k][eye]
                    self.assertLess(np.abs(found(part, k) + (0, y) - p["px"]).max(), 0.6, (how, eye, k))
            if how == "parallel":
                for k in range(5):
                    self.assertLess(got["points"][k]["shift_px"], -3)  # nearer than the horizon on every side, also behind


class Refused(Case):
    def test_what_an_engine_cannot_do_is_said(self):
        balls(NEAR)
        camera()
        self.assertRaisesRegex(ops.OpError, "both eyes.*cycles", shot, "stereo_panorama", engine="eevee")
        for kind in ("panorama", "fisheye"):
            with self.assertRaisesRegex(ops.OpError, "workbench"):
                shot(kind, engine="workbench")
        bpy.data.cameras["Cam"].type = "PANO"
        with self.assertRaisesRegex(ops.OpError, "panoramic"):
            shot("stereo")

    def test_settings_of_another_kind_are_not_passed_over(self):
        balls(NEAR)
        camera()
        for kind, a in (("plan", {"eye_distance": 0.1}), ("panorama", {"scale": 50}), ("fisheye", {"longitude": [0, 90]}), ("stereo", {"cut": 1})):
            with self.assertRaisesRegex(ops.OpError, next(iter(a))):
                shot(kind, **a)
        with self.assertRaisesRegex(ops.OpError, "one view"):
            shot("plan", **{"from": ["top", "front"]}, cut=1)
        with self.assertRaisesRegex(ops.OpError, "wrong place|Nobody"):
            shot("panorama", points=["Nobody"])
        self.assertFalse((WS / "out.png").exists() and (WS / "out.png").stat().st_size == 0)


class Untouched(Case):
    @staticmethod
    def state():
        s = bpy.context.scene
        r = s.render
        keys = [k for k in r.bl_rna.properties.keys() if isinstance(getattr(r, k), (bool, int, float, str))]
        return ({k: getattr(r, k) for k in keys}, r.image_settings.file_format, r.image_settings.views_format, [(v.name, v.use, v.file_suffix) for v in r.views], s.camera and s.camera.name,
                s.world.name, s.cycles.samples, s.frame_current, [(m.name, m.frame, m.camera and m.camera.name) for m in s.timeline_markers],
                sorted((o.name, o.hide_render, *[round(v, 6) for q in o.matrix_world for v in q]) for o in bpy.data.objects), sorted(c.name for c in bpy.data.cameras),
                sorted(x.name for x in bpy.data.lights), sorted(x.name for x in bpy.data.worlds), sorted(x.name for x in bpy.data.images if x.type != "RENDER_RESULT"), [(c.type, c.lens, c.shift_x, c.stereo.interocular_distance, c.dof.use_dof) for c in bpy.data.cameras])

    def test_nothing_in_the_scene_changes(self):
        balls(NEAR)
        cam = camera()
        cam.data.dof.use_dof = True
        s = bpy.context.scene
        bpy.ops.object.light_add(type="SUN")
        m = s.timeline_markers.new("cut", frame=s.frame_current)
        m.camera = cam
        s.render.use_border = s.render.use_motion_blur = True
        s.render.resolution_x, s.render.resolution_y = 333, 111
        was = self.state()
        for kind, a in (("plan", {"from": ["top", "front"], "width": 200}), ("panorama", {"width": 200}), ("fisheye", {"width": 100}), ("stereo", {"width": 100}), ("stereo_panorama", {"width": 200})):
            got = shot(kind, **a)
            self.assertEqual(self.state(), was, kind)
            self.assertGreater(picture()[..., :3].max(), 0.5)
        self.assertNotIn("scene_changed", got)

    def test_a_camera_that_hangs_from_something_and_moves(self):
        balls(NEAR)
        cam = camera()
        mount = bpy.data.objects.new("Mount", None)
        bpy.context.scene.collection.objects.link(mount)
        mount.scale = (2, 2, 2)
        mount.location = (0.5, -1, 0.2)
        cam.parent = mount
        cam.data.keyframe_insert("lens", frame=1)
        cam.data.lens = 24
        cam.data.keyframe_insert("lens", frame=11)
        bpy.context.scene.frame_set(6)
        got = shot("stereo", width=600, height=300, eye_distance=0.2, screen_distance=5, points=[f"Ball {k}" for k in range(3)])
        a = picture()
        for k in range(3):
            self.assertLess(np.abs(found(a[:, :600], k) - got["points"][k]["left"]["px"]).max(), 0.6)

    def test_the_kind_of_round_lens_an_artist_chose_stays(self):
        cam = camera()
        call("camera_lens", type="panoramic")
        self.assertEqual(cam.data.panorama_type, "EQUIRECTANGULAR")
        cam.data.panorama_type = "FISHEYE_EQUIDISTANT"
        call("camera_lens", type="panoramic", clip=[0.1, 50])
        self.assertEqual(cam.data.panorama_type, "FISHEYE_EQUIDISTANT")

    def test_the_record_is_enough_to_find_a_place_again(self):
        balls(NEAR)
        camera()
        shot("fisheye", width=300, record="out.json", points=["Ball 1"])
        rec = json.loads((WS / "out.json").read_text())
        v = rec["views"][0]
        m = np.array(v["camera_to_world"])
        x, y, z = np.linalg.inv(m)[:3] @ (*NEAR[1], 1)
        off, turn = math.atan2(math.hypot(x, y), -z), math.atan2(y, x)
        r = v["lens"]["pixels_per_radian"] * off
        np.testing.assert_allclose(rec["points"][0]["px"], [150 + r * math.cos(turn), 150 - r * math.sin(turn)], rtol=0, atol=0.01)
        self.assertEqual((rec["kind"], rec["file"], v["lens"]["projection"]), ("fisheye", "out.png", "equidistant fisheye"))


if __name__ == "__main__":
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    unittest.main(argv=["views", *argv], verbosity=1)
