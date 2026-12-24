"""Blender-side proof for the water of editable worlds: how it bends light and mirrors, whether it is whole from pond to pond
and over a waterfall, and the rings on it. What is checked is read from renders and from the meshes in the scene.

    "$BLENDER_PATH" -b --factory-startup --python-exit-code 1 --python tests/water_looks.py -- [TestClass ...]
"""
# proof: in-blender
import hashlib
import math
import sys
import tempfile
import unittest
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
from gpu_mcp_bridge import ops, water_looks
from gpu_mcp_bridge import ops_editable as E

TMP = tempfile.TemporaryDirectory()
ops.WORKSPACE = str(Path(TMP.name).resolve())
call = lambda op, **a: ops.OPS[op](a)
BROOK = {"seed": 4, "size": 80, "resolution": 257, "ground": {"relief": 3, "feature_size": 60}, "streams": [{"id": "brook", "points": [[-38, 4], [-15, -3], [10, 3], [38, -2]], "width": 2.4, "depth": 0.5}]}
HILLS = {"seed": 4, "size": 120, "resolution": 257, "ground": {"relief": 22, "feature_size": 80, "erosion": 0.7}, "springs": [{"id": "river", "width": 4, "depth": 0.7}]}


def part(name):
    return E.entity("Vale", name)


def points(o, me=None):
    me = me or o.data
    a = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", a)
    m = np.array(o.matrix_world)
    return a.reshape(-1, 3).astype(float) @ m[:3, :3].T + m[:3, 3]


def attr(o, name):
    a = o.data.attributes[name].data
    v = np.empty(len(a), np.float32)
    a.foreach_get("value", v)
    return v


def print_of(o):
    return hashlib.sha256(np.array(o.matrix_basis, np.float32).tobytes() + points(o).tobytes()).hexdigest()


def everything():
    return {o.name: print_of(o) for o in bpy.data.objects if o.type == "MESH"}


def ground():
    n = math.isqrt(len(part("ground").data.vertices))
    return points(part("ground")).reshape(n, n, 3)


def read(g, x, y):
    """Height of the ground mesh at any places."""
    n, cell = len(g), g[0, 1, 0] - g[0, 0, 0]
    u, v = (np.asarray(x) - g[0, 0, 0]) / cell, (np.asarray(y) - g[0, 0, 1]) / cell
    i, j = (np.clip(np.floor(q).astype(int), 0, n - 2) for q in (u, v))
    a, b, z = u - i, v - j, g[..., 2]
    return (z[j, i] * (1 - a) + z[j, i + 1] * a) * (1 - b) + (z[j + 1, i] * (1 - a) + z[j + 1, i + 1] * a) * b


def rim(o):
    """The points on the open edge of a mesh."""
    count = {}
    for p in o.data.polygons:
        for k in p.edge_keys:
            count[k] = count.get(k, 0) + 1
    return np.array(sorted({v for k, n in count.items() if n == 1 for v in k}))


class Looks(unittest.TestCase):
    """A striped bed one metre under a flat piece of the water, against the same bed dry."""

    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        sc = self.sc = bpy.context.scene
        sc.render.engine, sc.cycles.samples, sc.view_settings.view_transform = "CYCLES", 16, "Raw"
        sc.render.resolution_x, sc.render.resolution_y = 80, 200
        self.bed, self.top = self.plane("bed", -1), self.plane("water", 0)
        m = bpy.data.materials.new("stripe")
        nt = m.node_tree
        nt.nodes.clear()
        cut = nt.nodes.new("ShaderNodeMath")
        cut.operation, cut.inputs[1].default_value, cut.inputs[2].default_value = "COMPARE", 0, 0.1
        apart = nt.nodes.new("ShaderNodeSeparateXYZ")
        nt.links.new(nt.nodes.new("ShaderNodeNewGeometry").outputs["Position"], apart.inputs[0])
        nt.links.new(apart.outputs["Y"], cut.inputs[0])
        self.shine = nt.nodes.new("ShaderNodeEmission")
        nt.links.new(cut.outputs[0], self.shine.inputs["Strength"])
        nt.links.new(self.shine.outputs[0], nt.nodes.new("ShaderNodeOutputMaterial").inputs[0])
        self.bed.data.materials.append(m)
        self.water = bpy.data.materials.new("water")
        water_looks.clear_water(self.water)
        self.top.data.materials.append(self.water)
        self.top.data.attributes.new("depth", "FLOAT", "POINT").data.foreach_set("value", [1.0] * 4)
        self.water.node_tree.nodes["Ripple height"].outputs[0].default_value = 0
        sc.world = bpy.data.worlds.new("sky")
        cam = bpy.data.cameras.new("eye")
        cam.sensor_fit, cam.sensor_height, cam.lens = "VERTICAL", 18, 50
        self.eye = bpy.data.objects.new("eye", cam)
        sc.collection.objects.link(self.eye)
        sc.camera = self.eye

    def plane(self, name, z, s=20):
        me = bpy.data.meshes.new(name)
        me.from_pydata([(-s, -s, z), (s, -s, z), (s, s, z), (-s, s, z)], [], [(0, 1, 2, 3)])
        o = bpy.data.objects.new(name, me)
        self.sc.collection.objects.link(o)
        return o

    def look(self, angle, wet, sky=0.0):
        """The middle column of a picture taken at an angle from straight down, aimed at the water's surface at the origin."""
        self.sc.world.node_tree.nodes["Background"].inputs[0].default_value = (sky, sky, sky, 1)
        self.top.hide_render = not wet
        t = math.radians(angle)
        self.eye.location, self.eye.rotation_euler = (0, -6 * math.sin(t), 6 * math.cos(t)), (t, 0, 0)
        path = str(Path(TMP.name) / "look.exr")
        self.sc.render.filepath, self.sc.render.image_settings.file_format = path, "OPEN_EXR"
        bpy.ops.render.render(write_still=True)
        im = bpy.data.images.load(path)
        p = np.array(im.pixels[:]).reshape(200, 80, 4)[:, 40, 1]
        bpy.data.images.remove(im)
        return p

    def test_a_striped_bed_shifts_as_real_water_shifts_it(self):
        for angle in (20, 40, 55):
            seen = []
            for wet, index in ((False, 1.0), (True, 1.333)):
                p, t = self.look(angle, wet), math.radians(angle)
                v = ((p * np.arange(200)).sum() / p.sum() + 0.5 - 100) / 200 * 18 / 50
                d = np.array([v * math.cos(t) + math.sin(t), v * math.sin(t) - math.cos(t)])
                at = -6 * math.sin(t) - 6 * math.cos(t) / d[1] * d[0]  # where the line of sight to the stripe meets the surface
                want = -math.tan(math.asin(math.sin(math.atan2(d[0], -d[1])) / index))
                self.assertAlmostEqual(at, want, delta=0.006)
                seen.append(at)
            self.assertGreater(seen[1] - seen[0], 0.07)  # the bed looks nearer than it is

    def test_it_mirrors_more_at_a_low_angle(self):
        nt = self.bed.data.materials[0].node_tree
        nt.links.remove(self.shine.inputs["Strength"].links[0])
        self.shine.inputs["Strength"].default_value = 0
        self.water.node_tree.nodes["Murk"].outputs[0].default_value = 0
        got = []
        for angle in (0, 30, 60, 75, 85):
            a = math.cos(math.radians(angle))
            b = math.sqrt(1 - (math.sin(math.radians(angle)) / 1.333) ** 2)
            real = (((a - 1.333 * b) / (a + 1.333 * b)) ** 2 + ((b - 1.333 * a) / (b + 1.333 * a)) ** 2) / 2
            got.append(float(self.look(angle, True, 1.0)[100]))
            self.assertAlmostEqual(got[-1], real, delta=0.012)
        self.assertEqual(got, sorted(got))


class World(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)

    def make(self, land, **more):
        return call("world_apply", world="Vale", change={**land, **more})

    def change(self, resolve=None, **change):
        p = call("world_plan", world="Vale", change=change, resolve=resolve or {})
        if p["conflicts"]:
            return p
        return call("world_apply", world="Vale", change=change, resolve=resolve or {}, plan=p["plan"])

    def back(self):
        call("world_apply", world="Vale", undo=True, plan=call("world_plan", world="Vale", undo=True)["plan"])


class Ponds(World):
    def test_a_brook_runs_through_a_long_pond_without_a_gap(self):
        self.make(BROOK)
        before = everything()
        self.change(ponds=[{"id": "pond", "at": [-2, -1], "radius": 6, "length": 20, "turn": 80, "depth": 1.6}])
        brook, pond, g = part("brook.water"), part("pond.water"), ground()
        b, p = points(brook), points(pond)
        level = p[0, 2]
        self.assertLess(np.ptp(p[:, 2]), 1e-5)
        shore = p[rim(pond)][:, :2]
        shore = shore[np.argsort(np.arctan2(*(shore - [-2, -1]).T))]
        a, e = shore, np.roll(shore, -1, 0) - shore
        ends = b[rim(brook)]
        ends = ends[np.abs(ends[:, 0]) < 36]
        t = [np.clip(((q[:2] - a) * e).sum(1) / (e * e).sum(1), 0, 1)[:, None] for q in ends]
        far = np.array([np.hypot(*(a + e * k - q[:2]).T).min() for q, k in zip(ends, t)])
        meet = ends[far < 0.02]
        self.assertGreater(len(meet), 20)  # both mouths, bank to bank
        self.assertLess(np.abs(meet[:, 2] - level).max(), 2e-4)
        self.assertTrue((meet[:, 0] < -2).any() and (meet[:, 0] > -2).any())
        run = attr(brook, "run")
        for a, c in zip(np.unique(run)[:-1], np.unique(run)[1:]):
            self.assertGreaterEqual(b[run == a, 2].min(), b[run == c, 2].max() - 1e-5)
        for name, w in (("brook", b), ("pond", p)):  # away from the edge no bed comes through
            inner = w[attr(part(name + ".water"), "depth") > 0.02]
            self.assertLess((read(g, inner[:, 0], inner[:, 1]) - inner[:, 2]).max(), 0)
        size = np.ptp(p[:, :2] @ [[math.cos(math.radians(80)), -math.sin(math.radians(80))], [math.sin(math.radians(80)), math.cos(math.radians(80))]], axis=0)
        self.assertAlmostEqual(size[0], 20 * 1.06, delta=2.5)
        self.assertAlmostEqual(size[1], 12 * 1.06, delta=1.5)
        self.assertTrue(call("water_check")["ok"])
        self.back()
        self.assertEqual(everything(), before)

    def test_a_large_lake_ends_straight_at_the_edge_of_the_ground(self):
        self.make(BROOK, streams=[{"id": "brook", "points": [[-3, 38], [2, 10], [0, -45]], "width": 2.4, "depth": 0.5}])
        self.change(ponds=[{"id": "lake", "at": [0, -30], "radius": 18, "length": 60, "turn": 90, "depth": 4, "coves": 0.8, "on": "brook", "fine": [0, -12], "bank": 6}])
        o, g = part("lake.water"), ground()
        c = points(o)
        cut = c[np.abs(c[:, 1] + 40) < 1e-4]
        self.assertGreaterEqual(c[:, 1].min(), -40 - 1e-4)
        self.assertGreater(len(cut), 40)
        self.assertGreater(np.ptp(cut[:, 0]), 25)
        e = np.array([k.vertices[:] for k in o.data.edges])
        long, mid = np.linalg.norm(c[e[:, 0]] - c[e[:, 1]], axis=1), c[e].mean(1)
        self.assertLess(long[np.hypot(mid[:, 0], mid[:, 1] + 12) < 8].max(), 0.2)
        self.assertLess(long.max(), 1.6)
        deep = c[attr(o, "depth") > 0.05]
        self.assertLess((read(g, deep[:, 0], deep[:, 1]) - deep[:, 2]).max(), 0)
        shore = c[rim(o)]
        shore = shore[(shore[:, 1] > -39.9) & ((np.abs(shore[:, 0]) > 5) | (shore[:, 1] < -20))]  # but not in the mouth of the brook
        self.assertGreater((read(g, shore[:, 0], shore[:, 1]) - shore[:, 2]).min(), -0.02)  # all round, the land comes up through it
        self.assertEqual(call("water_check")["rivers"][0]["ends_in"], "pond lake")

    def test_an_old_world_keeps_its_water_until_asked(self):
        self.make(BROOK, water={"look": 0}, ponds=[{"id": "tarn", "at": [0, 25], "radius": 5}])
        was = {k: print_of(part(k)) for k in ("brook.water", "tarn.water")}
        mats = {m.name for m in part("tarn.water").data.materials}
        self.change(hills=[{"id": "h", "at": [30, 30], "radius": 5, "height": 2}])
        self.assertEqual({k: print_of(part(k)) for k in was}, was)
        self.assertEqual({m.name for m in part("tarn.water").data.materials}, mats)
        p = call("world_plan", world="Vale", change={"water": {"look": 1}})
        self.assertTrue(any("newer look" in n for n in p["notes"]), p["notes"])
        self.change(water={"look": 1})
        self.assertNotEqual({m.name for m in part("tarn.water").data.materials}, mats)

    def test_the_same_world_described_again_keeps_its_water(self):
        land = {**BROOK, "ponds": [{"id": "tarn", "at": [0, 25], "radius": 5}]}
        for water in ({}, {"water": {"look": 0}}):
            with self.subTest(**water):
                bpy.ops.wm.read_factory_settings(use_empty=True)
                call("world_apply", world="Vale", change={**land, **water})
                p = call("world_plan", world="Vale", spec=land)
                self.assertEqual((p["create"], p["update"], p["remove"], p["conflicts"]), ([], {}, [], []))

    def test_no_water_stands_in_a_building_without_a_question(self):
        self.make(BROOK)
        call("building_make", world="Vale", id="mill", style="shed", at=[0, 14])
        before = everything()
        p = self.change(ponds=[{"id": "pond", "at": [-2, 6], "radius": 12, "depth": 1.6}])
        self.assertTrue([c for c in p.get("conflicts", []) if "mill" in c["id"]], p.get("conflicts"))
        self.assertEqual(everything(), before)


class Falls(World):
    def fall(self, at_least):
        """The waterfall as it stands: it leaves the river above, clears the rock and reaches the river below."""
        g, c, r = ground(), points(part("force.water")), points(part("river.water"))
        run, down = attr(part("force.water"), "run"), attr(part("river.water"), "run")
        lip = c[run == 0]
        high = np.where(r[:, 2] > lip[:, 2].max() - 0.05, 0, 1e3)  # the river above, not the one below it
        near = np.array([(np.hypot(*(r[:, :2] - q[:2]).T) + high).argmin() for q in lip])
        self.assertLess(np.hypot(*(r[near, :2] - lip[:, :2]).T).max(), 0.35)
        above = r[near, 2].max()
        self.assertLess(np.abs(lip[:, 2] - above).max(), 0.03)
        below = r[down > down[near].max() + 0.01, 2].max()
        self.assertLess(c[:, 2].min(), below)
        self.assertGreater(above - below, at_least)
        self.assertGreater((c[:, 2] - read(g, c[:, 0], c[:, 1]))[c[:, 2] > below].min(), 0)
        z = c[:, 2]
        self.assertTrue(all(z[a] >= z[b] - 1e-5 for p in part("force.water").data.polygons for a, b in [(p.vertices[0], p.vertices[1])]))
        white = attr(part("river.water"), "foam")
        at = c[z < below + 0.05][:, :2].mean(0)
        self.assertGreater(white[np.hypot(*(r[:, :2] - at).T) < 1].max(), 0.75)
        self.assertLess(white[(down < down[near].min() - 6)].max(initial=0), 0.81)
        return above - below

    def test_it_joins_the_river_above_and_below(self):
        for resolution in (257, 513):
            for seed, height in ((4, 4), (8, 1.5)):
                with self.subTest(resolution=resolution, seed=seed):
                    bpy.ops.wm.read_factory_settings(use_empty=True)
                    self.make(HILLS, seed=seed, resolution=resolution)
                    before, was = everything(), ground()
                    self.assertFalse(self.change(falls=[{"id": "force", "height": height}]).get("conflicts"))
                    self.assertAlmostEqual(self.fall(height - 0.05), height, delta=0.05)
                    self.assertLess((ground() - was)[..., 2].max(), 0.6)  # it digs; only small hollows are filled
                    r = call("water_check")
                    self.assertTrue(r["ok"], r["problems"])
                    self.assertAlmostEqual(r["falls"][0]["height_m"], height, delta=0.02)
                    self.back()
                    self.assertEqual(everything(), before)

    def test_it_can_be_cut_exactly_where_the_river_has_a_point(self):
        self.make(HILLS, seed=4)
        r = points(part("river.water"))
        run = attr(part("river.water"), "run")
        rows = np.unique(run)
        for at in rows[[len(rows) // 3, len(rows) // 2, len(rows) // 2 + 1]]:
            self.change(falls=[{"id": "force", "at": r[run == at][:, :2].mean(0).tolist(), "height": 2}])
            got = call("water_check")
            self.assertTrue(got["ok"], got["problems"])
            self.assertAlmostEqual(got["falls"][0]["height_m"], 2, delta=0.05)
            self.back()

    def test_one_that_is_too_high_is_asked_about(self):
        self.make(HILLS)
        before = everything()
        c = self.change(falls=[{"id": "force", "height": 40}])["conflicts"][0]
        self.assertEqual((c["kind"], everything()), ("too_high", before))
        self.assertFalse(self.change(**c["instead"]).get("conflicts"))
        self.fall(c["tallest_m"] - 0.05)

    def test_hand_edits_survive_it(self):
        self.make(HILLS)
        g = part("ground")
        co = points(g)
        r = points(part("river.water"))
        at = r[len(r) // 4, :2]
        k = int(np.hypot(*(co[:, :2] - at - (3, 0)).T).argmin())
        g.data.vertices[k].co.z += 0.9
        z = g.data.vertices[k].co.z
        self.change(falls=[{"id": "force", "height": 2}])
        n = part("ground").data
        mine = np.empty(len(n.vertices), np.float32)
        n.attributes["mine_z"].data.foreach_get("value", mine)
        self.assertAlmostEqual(float(mine[k]), 0.9, places=4)
        w = part("force.water")
        for v in w.data.vertices[:40]:
            v.co.x += 0.1
        shape = print_of(w)
        self.change(layers=[{"id": "reeds", "kind": "reed", "density": 0.05}])
        self.assertEqual(print_of(part("force.water")), shape)
        p = self.change(falls=[{"id": "force", "height": 3}])
        self.assertIn("force.water:shape", [q["id"] for q in p["conflicts"]])
        self.assertFalse(np.isnan(z))

    def test_mist_is_only_air(self):
        self.make(HILLS, falls=[{"id": "force", "height": 3}])
        m = part("force.mist").data.materials[0]
        out = next(n for n in m.node_tree.nodes if n.type == "OUTPUT_MATERIAL")
        self.assertTrue(out.inputs["Volume"].links and not out.inputs["Surface"].links)
        self.change(falls=[{"id": "force", "mist": 0}])
        self.assertNotIn("force.mist", [p["id"] for p in call("world_state", world="Vale")["parts"]])


class Rings(World):
    def setUp(self):
        super().setUp()
        self.sc = bpy.context.scene
        self.sc.frame_end = 90
        self.make(BROOK, streams=[], ponds=[{"id": "tarn", "at": [0, 0], "radius": 12, "depth": 1.5, "ragged": 0}])
        self.level = points(part("tarn.water"))[0, 2]

    def heights(self, frame):
        self.sc.frame_set(frame)
        o = part("tarn.water").evaluated_get(bpy.context.evaluated_depsgraph_get())
        co = points(o, o.to_mesh())
        o.to_mesh_clear()
        return co

    def test_rings_start_with_the_touch_and_spread(self):
        flat = self.heights(1)[:, 2]
        self.change(rings=[{"id": "drip", "drops": [[2, 1, 20, 1]]}])
        np.testing.assert_allclose(self.heights(19)[:, 2], flat, atol=1e-6)
        last = 0
        for frame in (35, 60, 80):
            co = self.heights(frame)
            up = np.abs(co[:, 2] - self.level)
            r = np.hypot(co[:, 0] - 2, co[:, 1] - 1)
            front = r[up > 0.1 * up.max()].max()
            self.assertGreater(up.max(), 0.003)
            self.assertGreater(front, last + 0.3)
            last = front
            for a in range(4) if frame > 35 else ():  # as high one way as the other: it is a ring
                near = (np.abs(r - r[up.argmax()]) < 0.3) & (np.floor((np.arctan2(co[:, 1] - 1, co[:, 0] - 2) + math.pi) / (math.pi / 2)) == a)
                self.assertGreater(up[near].max(), 0.7 * up.max())
        a = self.heights(60)
        self.heights(85)
        np.testing.assert_array_equal(self.heights(60), a)  # no frame needs the ones before it

    def test_a_moving_object_is_watched_and_left_as_it_was(self):
        bpy.ops.mesh.primitive_uv_sphere_add(radius=0.3)
        fish = bpy.context.object
        fish.name = "Fish"
        for frame, x, up in ((1, -4, -0.8), (20, -2, 1.2), (40, 1, -0.8)):
            fish.location = (x, 0, self.level + up)
            fish.keyframe_insert("location", frame=frame)
        self.sc.frame_set(12)
        fish.location = (7, 7, 7)
        self.change(rings=[{"id": "leap", "object": "Fish"}])
        self.assertEqual((tuple(fish.location), self.sc.frame_current, len(fish.modifiers)), ((7, 7, 7), 12, 0))
        o = part("leap.touches")
        when, where = attr(o, "frame"), points(o)
        # Its own path says where it leaves the water and where it comes back.
        path = {}
        for f in range(1, 41):
            self.sc.frame_set(f)
            path[f] = np.array(fish.matrix_world.translation)
        over = [f for f in path if abs(path[f][2] - self.level) < 0.3 + 1e-3]
        self.assertTrue(min(over) - 1 <= when.min() and when.max() <= max(over) + 1)
        self.assertTrue((when < 20).any() and (when > 20).any())
        for f, q in zip(when, where):
            self.assertLess(np.hypot(*(path[int(f)][:2] - q[:2])), 0.45)

    def test_the_artists_choice_about_rings_stands(self):
        self.change(rings=[{"id": "drip", "drops": [[2, 1, 20, 1]]}])
        w = part("tarn.water")
        w.modifiers.new("Mine", "WAVE")
        w.modifiers.remove(w.modifiers["Rings on water"])
        self.change(rings=[{"id": "more", "drops": [[0, 0, 5]]}])
        self.assertEqual([m.name for m in part("tarn.water").modifiers], ["Mine"])
        self.back()
        self.back()
        self.assertEqual([m.name for m in part("tarn.water").modifiers], ["Mine"])
        p = call("world_plan", world="Vale", change={"rings": [{"id": "dry", "drops": [[30, 30, 5]]}]})
        self.assertTrue(any("not on water" in n for n in p["notes"]), p["notes"])


if __name__ == "__main__":
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    unittest.main(argv=["water_looks", *args], verbosity=1)
