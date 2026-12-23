"""Pouring liquids and gases measured in real Blender, against fluid mechanics worked out here.

    blender -b --factory-startup --python-exit-code 1 -P tests/fluidsim_blender.py [-- TestName ...]
Liquid tests run anywhere. Gas needs the Blender app, and says so when skipped.
"""
# proof: in-blender
import hashlib
import math
import os
import sys
import tempfile
import unittest
from pathlib import Path

import bpy
import bmesh
import mathutils
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
from gpu_mcp_bridge import liquid_math, ops, ops_fluidsim

G = 9.81


def do(op, **args):
    return ops.OPS[op](args)


def lattice(size, h, where=None):
    x = np.stack(np.meshgrid(*[np.arange(h / 4, s, h / 2) for s in size], indexing="ij"), -1).reshape(-1, 3)
    return x if where is None else x[where(x)]


def run(liquid, seconds, each=None, fps=24):
    for f in range(round(seconds * fps)):
        n = liquid.pace(1 / fps)
        for _ in range(n):
            liquid.step(1 / fps / n)
        if each:
            each((f + 1) / fps)


def cup(name="Cup", r=0.3, high=0.6, thick=0.012, n=48, rim=None, floor=None):
    """A cup with walls thinner than a cell."""
    rim, floor = rim or r, floor or thick
    ring = [(r, 0), (rim, high), (rim - thick, high), (r - thick, floor)]
    v = [(q * math.cos(2 * math.pi * i / n), q * math.sin(2 * math.pi * i / n), z) for q, z in ring for i in range(n)] + [(0, 0, 0), (0, 0, floor)]
    f = [(k * n + i, k * n + (i + 1) % n, (k + 1) * n + (i + 1) % n, (k + 1) * n + i) for k in range(3) for i in range(n)]
    f += [(4 * n, (i + 1) % n, i) for i in range(n)] + [(3 * n + i, 3 * n + (i + 1) % n, 4 * n + 1) for i in range(n)]
    me = bpy.data.meshes.new(name)
    me.from_pydata(v, [], f)
    b = bmesh.new()
    b.from_mesh(me)
    bmesh.ops.recalc_face_normals(b, faces=b.faces)
    b.to_mesh(me)
    b.free()
    o = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(o)
    return o


def particles(name="Liquid"):
    """[frame][particle] positions from the cache file."""
    b = Path(bpy.data.objects[name].modifiers["Particles"].filepath).read_bytes()
    n, k = np.frombuffer(b, "<i4", 1, 16)[0], np.frombuffer(b, "<i4", 1, 28)[0]
    return np.frombuffer(b, "<f4", offset=32).reshape(k, n, 3)


def state():
    d = bpy.data
    return {k: sorted(x.name for x in getattr(d, k)) for k in ("objects", "meshes", "materials", "collections", "node_groups", "actions")}


class Base(unittest.TestCase):
    def setUp(self):
        do("reset_scene")
        ops.WORKSPACE = tempfile.mkdtemp()

    def refuse(self, why, op, **args):
        with self.assertRaises(ops.OpError) as e:
            do(op, **args)
        self.assertIn(why, str(e.exception))


class Solver(unittest.TestCase):
    def test_free_fall(self):
        q = liquid_math.Liquid((20, 20, 60), 0.02)
        q.add(lattice(q.size, 0.02, lambda x: ((x - [0.2, 0.2, 1.05]) ** 2).sum(1) < 0.09 ** 2), 0)
        start = q.x[:, 2].mean()

        def check(t):
            self.assertAlmostEqual(start - q.x[:, 2].mean(), G * t * t / 2, delta=0.002)
        run(q, 0.4, check)

    def test_still_water_stays_still(self):
        q = liquid_math.Liquid((20, 20, 20), 0.02)
        q.add(lattice((0.4, 0.4, 0.2), 0.02), 0)
        run(q, 2)
        self.assertLess(np.abs(q.v).max(), 1e-3)
        self.assertAlmostEqual(q.x[:, 2].mean(), 0.1, delta=1e-3)

    def test_slosh_period(self):
        # The first mode of a tank: w^2 = g k tanh(k d), k = pi / length.
        long, deep, h = 1.0, 0.4, 0.025
        q = liquid_math.Liquid((40, 4, 28), h)
        q.add(lattice((long, 0.1, 0.7), h, lambda x: x[:, 2] < deep + 0.03 * np.cos(math.pi * x[:, 0] / long)), 0)
        track = []
        run(q, 3.2, lambda t: track.append((t, q.x[:, 0].mean() - long / 2)), fps=48)
        t, x = np.array(track).T
        k = np.nonzero(np.diff(np.sign(x)))[0]
        cross = t[k] - x[k] * (t[k + 1] - t[k]) / (x[k + 1] - x[k])
        period = 2 * np.diff(cross).mean()
        kay = math.pi / long
        want = 2 * math.pi / math.sqrt(G * kay * math.tanh(kay * deep))
        print(f"slosh period {period:.4f} s, theory {want:.4f}")
        self.assertAlmostEqual(period / want, 1, delta=0.03)

    def test_viscosity_slows_shear_by_the_law(self):
        # Flow along a square duct whose four walls hold it dies as exp(-2 nu (pi / width)^2 t).
        nu, h, n = 0.05, 0.02, 24
        q = liquid_math.Liquid((n, n, 60), h, viscosity=nu)
        width = n * h
        s = np.sin(math.pi * (np.arange(n) + 0.5) / n)
        u = [np.zeros(f) for f in q.faces]
        u[2] += (s[:, None] * s[None, :])[:, :, None]
        known = [np.ones(f, bool) for f in q.faces]
        before = u[2][n // 2, n // 2, 40]
        for _ in range(40):
            q._thicken(u, known, 0.005)
        got = u[2][n // 2, n // 2, 40] / before
        want = math.exp(-2 * nu * (math.pi / width) ** 2 * 0.2)
        print(f"flow left after 0.2 s: {got:.4f}, theory {want:.4f}")
        self.assertAlmostEqual(got, want, delta=0.01)

    def test_a_splash_never_gains_energy(self):
        q = liquid_math.Liquid((32, 8, 48), 0.025)
        q.add(lattice((0.3, 0.2, 0.5), 0.025), 0)
        full = [G * q.x[:, 2].sum()]
        run(q, 1.5, lambda t: full.append((G * q.x[:, 2] + 0.5 * (q.v ** 2).sum(1)).sum()))
        self.assertLess(max(full) / full[0], 1.01)
        self.assertEqual(len(q.x) + q.left, q.born)


class Liquid(Base):
    def test_every_liter_is_accounted_for(self):
        r = do("liquid_sim", size=[0.5, 0.5, 0.8], resolution=32, frames=[1, 60],
               pours=[{"at": [0, 0, 0.65], "radius": 0.05, "speed": 1.5, "frames": [1, 30]}])
        for m in r["measured"]:
            self.assertAlmostEqual(m["liters_in_box"] + m["liters_left_box"], m["liters_put_in"], delta=0.005)
        end = r["measured"][-1]
        self.assertAlmostEqual(end["liters_put_in"], math.pi * 0.05 ** 2 * 1.5 * 30 / 24 * 1000, delta=0.002)
        print("shown / poured", [round(m["liters_shown"] / m["liters_put_in"], 3) for m in r["measured"][1:]])
        # The drawn skin closes small gaps between drops, so it is rougher while it splashes.
        for m in r["measured"][1:4]:
            self.assertAlmostEqual(m["liters_shown"] / m["liters_put_in"], 1, delta=0.2)
        for m in r["measured"][4:]:
            self.assertAlmostEqual(m["liters_shown"] / m["liters_put_in"], 1, delta=0.05)

    def test_thin_cup_holds_what_is_poured(self):
        cup()
        r = do("liquid_sim", size=[0.8, 0.8, 1], resolution=32, frames=[1, 48], solids=["Cup"],
               pours=[{"at": [0, 0, 0.45], "radius": 0.05, "speed": 1, "frames": [1, 30]}])
        x = particles()[-1]
        inside = np.hypot(x[:, 0], x[:, 1]) < 0.3
        self.assertGreater(inside.mean(), 0.995)
        self.assertEqual(r["measured"][-1]["liters_left_box"], 0)

    def test_a_long_pour_never_bursts(self):
        # Nothing may move faster than water that fell the whole height, however long drops rest on thin walls.
        cup(r=0.3, rim=0.36, high=0.9, thick=0.015, floor=0.03, n=64)
        do("liquid_sim", size=[0.8, 0.8, 1.5], resolution=56, frames=[1, 60], solids=["Cup"],
           pours=[{"at": [-0.12, 0, 1.4], "direction": [0.15, 0, -1], "radius": 0.045, "speed": 1.6}])
        fastest = np.linalg.norm(np.diff(particles(), axis=0), axis=2).max() * 24
        limit = math.sqrt(1.6 ** 2 + 2 * G * 1.4)
        print(f"fastest {fastest:.2f} m/s, a full fall gives {limit:.2f}")
        self.assertLess(fastest, 1.1 * limit)

    def test_sinking_ball_raises_the_level(self):
        do("add_primitive", kind="cube", name="Fill", size=0.6, location=[0, 0, 0.15], scale=[1, 1, 0.5])
        do("add_primitive", kind="uv_sphere", name="Ball", size=0.3, location=[0, 0, 0.6])
        for f, z in ((1, 0.6), (12, 0.2), (48, 0.2)):
            do("keyframe", name="Ball", frame=f, location=[0, 0, z])
        do("liquid_sim", size=[0.6, 0.6, 0.9], resolution=24, frames=[1, 48], fill=["Fill"], solids=["Ball"])
        # Water and ball together fill the box to level H; the water's mean height follows from that.
        ball = ops_fluidsim._mesh_volume(bpy.data.objects["Ball"].data)
        water = 0.6 * 0.6 * 0.3
        high = (water + ball) / 0.36
        want = (0.36 * high ** 2 / 2 - ball * 0.2) / water
        got = [particles()[f - 1][:, 2].mean() for f in (24, 36, 48)]
        print(f"mean height {[round(float(g) * 1000, 1) for g in got]} mm, Archimedes {want * 1000:.1f}, before {particles()[0][:, 2].mean() * 1000:.1f}")
        for g in got:
            self.assertAlmostEqual(g, want, delta=0.001)
        self.assertGreater(np.linalg.norm(particles()[-1] - [0, 0, 0.2], axis=1).min(), 0.145)

    def test_honey_spreads_slower_than_water(self):
        do("add_primitive", kind="cube", name="Fill", size=0.06, location=[0, 0, 0.03])
        wide = {}
        for kind in ("water", "honey"):
            do("liquid_sim", name=kind, size=[0.24, 0.24, 0.1], resolution=40, frames=[1, 8], fill=["Fill"], liquid=kind)
            x = particles(kind)[-1]
            wide[kind] = np.percentile(np.hypot(x[:, 0], x[:, 1]), 95)
        self.assertGreater(wide["water"], 1.5 * wide["honey"])

    def test_open_box_lets_it_run_off(self):
        do("add_primitive", kind="cube", name="Fill", size=0.4, location=[0, 0, 0.2])
        r = do("liquid_sim", size=[0.6, 0.6, 0.6], resolution=24, frames=[1, 36], fill=["Fill"], walls="open")
        end = r["measured"][-1]
        self.assertGreater(end["liters_left_box"], 0.6 * end["liters_put_in"])
        self.assertAlmostEqual(end["liters_left_box"] + end["liters_in_box"], r["measured"][0]["liters_in_box"], delta=0.01)

    def wave(self, **kw):
        """A block of water that falls and runs into a post."""
        do("add_primitive", kind="cube", name="Dam", size=1, scale=[0.5, 0.7, 0.8], location=[-0.7, 0, 0.42])
        do("add_primitive", kind="cube", name="Post", size=0.3, location=[0.3, 0, 0.15])
        return do("liquid_sim", size=[2, 0.8, 1.4], resolution=40, frames=[1, 24], fill=["Dam"], solids=["Post"], **kw)

    def test_a_crash_turns_white_and_each_kind_is_where_it_belongs(self):
        r = self.wave(foam=0.5)
        for kind in ("spray", "foam", "bubbles"):
            self.assertGreater(max(m[kind] for m in r["measured"]), 50, kind)
        self.assertEqual([r["measured"][0][k] for k in ("spray", "foam", "bubbles")], [0, 0, 0])  # clear before it moves
        o = bpy.data.objects["Liquid Foam"]
        born, gone = (np.array([v.value for v in o.data.attributes[k].data]) for k in ("born", "gone"))
        at = particles("Liquid Foam")[19]
        seen = (born <= 20) & (gone > 20)
        water = particles()[19]
        tree = mathutils.kdtree.KDTree(len(water))
        for i, p in enumerate(water):
            tree.insert(p, i)
        tree.balance()
        around = np.array([len(tree.find_range(p, 1.5 * r["cell_m"])) for p in at[seen]])
        high = at[seen][:, 2]
        self.assertGreater(high[around < 10].mean(), high[around > 90].mean())  # what flies is above what is under water
        half = r["cell_m"] * 0.5
        inside = (np.abs(at[seen][:, :2] - [0.3, 0]) < 0.15 - half).all(1) & (at[seen][:, 2] < 0.3 - half)
        self.assertEqual(int(inside.sum()), 0)  # none inside the post

    def test_calm_water_stays_clear(self):
        do("add_primitive", kind="cube", name="Pool", size=1, scale=[1, 1, 0.4], location=[0, 0, 0.2])
        r = do("liquid_sim", size=[1, 1, 0.8], resolution=20, frames=[1, 20], fill=["Pool"], foam=1)
        self.assertEqual(r["foam"]["most_at_once"], 0)

    def test_foam_never_changes_the_water(self):
        seen = []
        for foam in (0, 1, 1):
            self.setUp()
            self.wave(foam=foam)
            seen.append([hashlib.sha256(particles(n).tobytes()).hexdigest() for n in ("Liquid", "Liquid Foam") if n in bpy.data.objects])
        self.assertEqual(seen[0][0], seen[1][0])
        self.assertEqual(seen[1], seen[2])

    def test_repeats_exactly(self):
        cup()
        seen = set()
        for _ in range(2):
            do("liquid_sim", size=[0.8, 0.8, 1], resolution=28, frames=[1, 20], solids=["Cup"], pours=[{"at": [0.1, 0, 0.9], "radius": 0.05, "speed": 2}])
            seen.add(hashlib.sha256(particles().tobytes()).hexdigest())
        self.assertEqual(len(seen), 1)

    def test_remove_leaves_nothing(self):
        cup()
        do("add_primitive", kind="cube", name="Fill", size=0.2, location=[0, 0, 0.2])
        clean = state()
        args = dict(size=[0.8, 0.8, 1], resolution=24, frames=[1, 12], solids=["Cup"], fill=["Fill"], foam=1)
        do("liquid_sim", **args)
        self.assertTrue(bpy.data.objects["Fill"].hide_render)
        do("liquid_sim", **args)
        self.assertEqual(sorted(o.name for o in bpy.data.objects if "Liquid" in o.name), ["Liquid", "Liquid Foam"])
        do("liquid_sim", remove=True)
        self.assertEqual(state(), clean)
        self.assertFalse(bpy.data.objects["Fill"].hide_render)
        self.assertEqual(os.listdir(os.path.join(ops.WORKSPACE, ".bgmcp-cache")), [])

    def test_refusals(self):
        do("add_primitive", kind="plane", name="Sheet", size=1)
        do("add_primitive", kind="cube", name="Far", size=0.2, location=[9, 0, 0])
        pour = {"at": [0, 0, 1], "radius": 0.2}
        self.refuse("give fill", "liquid_sim")
        self.refuse("not a closed solid", "liquid_sim", fill=["Sheet"])
        self.refuse("outside the box", "liquid_sim", fill=["Far"])
        self.refuse("at least one cell", "liquid_sim", pours=[{**pour, "radius": 0.01}])
        self.refuse("inside the box", "liquid_sim", pours=[{**pour, "at": [0, 0, 5]}])
        self.refuse("direction is zero", "liquid_sim", pours=[{**pour, "direction": [0, 0, 0]}])
        self.refuse("lower resolution", "liquid_sim", resolution=256, pours=[{**pour, "speed": 40}])
        self.refuse("no liquid named", "liquid_sim", remove=True)
        self.refuse("not a liquid", "liquid_sim", name="Sheet", pours=[pour])
        self.assertFalse([o for o in bpy.data.objects if "bgmcp_fluidsim" in o])


@unittest.skipUnless(bpy.app.binary_path, "gas needs the Blender app, not the bpy module")
class Gas(Base):
    BOX = dict(size=[1.2, 1.2, 2.4], resolution=48, at=[0, 0, 0.25], radius=0.12, frames=[1, 30])

    def puff(self, **more):
        r = do("gas_sim", **{**self.BOX, **more})
        return r, r["measured"][-1]

    def test_hotter_smoke_rises_faster(self):
        tops = [self.puff(name=f"G{i}", heat=h)[1]["gas_center"][2] for i, h in enumerate((0, 1, 3))]
        print("center height by heat 0, 1, 3:", tops)
        self.assertLess(tops[0] + 0.1, tops[1])
        self.assertLess(tops[1] + 0.1, tops[2])

    def test_wind_carries_it(self):
        _, calm = self.puff()
        _, blown = self.puff(name="W", wind=[1.5, 0, 0])
        self.assertAlmostEqual(calm["gas_center"][0], 0, delta=0.03)
        self.assertGreater(blown["gas_center"][0], 0.1)
        self.assertAlmostEqual(blown["gas_center"][1], 0, delta=0.05)

    def test_a_ceiling_stops_it(self):
        do("add_primitive", kind="cube", name="Slab", size=1, location=[0, 0, 0.9], scale=[1.2, 1.2, 0.2])
        _, free = self.puff(name="Free", heat=3)
        _, held = self.puff(name="Held", heat=3, solids=["Slab"])
        self.assertGreater(free["gas_top"], 1.3)
        self.assertLess(held["gas_top"], 0.9)

    def test_fire_burns_out_above_its_source(self):
        r, end = self.puff(kind="fire", frames=[1, 40])
        self.assertGreater(end["flame_top"], 0.6)
        self.assertLess(end["flame_top"], end["gas_top"])

    def test_explosion_bursts_then_leaves_smoke(self):
        r, end = self.puff(kind="explosion", frames=[1, 40])
        self.assertTrue(any("flame_top" in m for m in r["measured"][:3]))
        self.assertNotIn("flame_top", end)
        self.assertIn("gas_top", end)

    def test_repeats_exactly(self):
        seen = set()
        for _ in range(2):
            self.puff(frames=[1, 16], kind="fire")
            bpy.context.scene.frame_set(16)
            seen.add(tuple(hashlib.sha256(ops_fluidsim._grid(bpy.data.objects["Gas"], k).tobytes()).hexdigest() for k in ("density_grid", "flame_grid")))
        self.assertEqual(len(seen), 1)

    def test_remove_gives_borrowed_objects_back(self):
        do("add_primitive", kind="uv_sphere", name="Coal", size=0.25, location=[0, 0, 0.3])
        do("add_primitive", kind="cube", name="Slab", size=0.3, location=[0, 0, 1])
        clean = state()
        args = dict(size=[1.2, 1.2, 2], resolution=32, frames=[1, 6], sources=["Coal"], solids=["Slab"], wind=[1, 0, 0])
        r = do("gas_sim", **args)
        self.assertIn("gas_top", r["measured"][-1])
        do("gas_sim", **args)
        do("gas_sim", remove=True)
        self.assertEqual(state(), clean)
        self.assertFalse([m for o in bpy.data.objects for m in o.modifiers])


class GasRefusals(Base):
    def test_refusals(self):
        do("add_primitive", kind="cube", name="Coal", size=0.3)
        self.refuse("either sources", "gas_sim")
        self.refuse("not both", "gas_sim", at=[0, 0, 1], sources=["Coal"])
        self.refuse("inside the box", "gas_sim", at=[0, 0, 9])
        self.refuse("1.5 cells", "gas_sim", at=[0, 0, 1], radius=0.01)
        self.refuse("listed as a solid", "gas_sim", sources=["Coal"], solids=["Coal"])
        if not bpy.app.binary_path:
            self.refuse("needs the Blender app", "gas_sim", at=[0, 0, 1])
        self.assertFalse([o for o in bpy.data.objects if "bgmcp_fluidsim" in o])


if __name__ == "__main__":
    names = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    here = sys.modules[__name__]
    suite = unittest.defaultTestLoader.loadTestsFromNames(names, here) if names else unittest.defaultTestLoader.loadTestsFromModule(here)
    ok = unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()
    sys.stdout.flush()
    print("FLUIDSIM OK" if ok else "FLUIDSIM FAIL")
    if not ok:
        sys.exit(1)
