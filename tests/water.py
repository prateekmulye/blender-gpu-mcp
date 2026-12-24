"""Blender-side proof for rivers, erosion and dams in editable worlds. The ground
and the water are read from the scene, and a drop is followed over them with this
file's own steps, not with the tool's.

    "$BLENDER_PATH" -b --factory-startup --python-exit-code 1 --python tests/water.py -- [TestClass ...]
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
from gpu_mcp_bridge import ops
from gpu_mcp_bridge import ops_editable as E

TMP = tempfile.TemporaryDirectory()
ops.WORKSPACE = str(Path(TMP.name).resolve())
call = lambda op, **a: ops.OPS[op](a)
N, SIZE = 257, 200
LAND = {"seed": 4, "size": SIZE, "resolution": N, "ground": {"relief": 22, "feature_size": 80, "erosion": 0.7},
        "springs": [{"id": "river", "width": 3.5, "depth": 0.7}, {"id": "beck", "width": 2.2, "depth": 0.5}], "ponds": [{"id": "tarn", "at": [60, 40], "radius": 9}]}


def part(name):
    return E.entity("Vale", name)


def co(o):
    a = np.empty(len(o.data.vertices) * 3, np.float32)
    o.data.vertices.foreach_get("co", a)
    m = np.array(o.matrix_world)
    return a.reshape(-1, 3).astype(float) @ m[:3, :3].T + m[:3, 3]


def attr(o, name):
    a = o.data.attributes[name]
    size = {"FLOAT": 1, "FLOAT_COLOR": 4, "BYTE_COLOR": 4}[a.data_type]
    v = np.empty(len(a.data) * size, np.float32)
    a.data.foreach_get("value" if size == 1 else "color", v)
    return v.reshape(-1, size)


def print_of(o):
    h = hashlib.sha256(np.array(o.matrix_basis, np.float32).tobytes() + co(o).tobytes())
    for a in sorted(o.data.attributes, key=lambda a: a.name):
        if a.data_type in ("FLOAT", "FLOAT_COLOR", "BYTE_COLOR"):
            h.update(a.name.encode() + attr(o, a.name).tobytes())
    return h.hexdigest()


def everything():
    return {o.name: print_of(o) for o in bpy.data.objects if o.type == "MESH"}


def ground():
    return co(part("ground")).reshape(N, N, 3)


def middle(river):
    """Places down the middle of a river's ribbon that shows, from its mesh: x, y and water level."""
    o = part(river + ".water")
    _run, row, many = np.unique(attr(o, "run"), return_inverse=True, return_counts=True)
    c = co(o)
    c = np.stack([np.bincount(row.ravel(), c[:, k]) / many for k in range(3)], -1).astype(np.float32)
    return c[many == many.max()]  # whole rows: at its mouth a river stops at the edge of the other water


def read(grid, x, y):
    """Height of the ground mesh at any places."""
    g = grid[..., 2]
    u, v = ((np.asarray(q) - grid[0, 0, k]) / (grid[0, 1, 0] - grid[0, 0, 0]) for k, q in ((0, x), (1, y)))
    i, j = (np.clip(np.floor(q).astype(int), 0, N - 2) for q in (u, v))
    a, b = u - i, v - j
    return (g[j, i] * (1 - a) + g[j, i + 1] * a) * (1 - b) + (g[j + 1, i] * (1 - a) + g[j + 1, i + 1] * a) * b


def pond(grid):
    """Every ground point under the tarn's water."""
    w = co(part("tarn.water"))
    g = grid.reshape(-1, 3)
    return g[(np.hypot(*(g[:, :2] - w[0, :2]).T) < 12) & (g[:, 2] < w[0, 2])]


def drops(grid, waters):
    """Where a drop from every ground point ends when it always takes the steepest step down. waters: name -> places in it.
    Returns a number for each point (index into the names, -1 for the edge) and how many points hold their drop on dry land."""
    z = grid[..., 2]
    names = list(waters)
    mark = np.full(z.shape, -2)
    cell = grid[0, 1, 0] - grid[0, 0, 0]
    for n, name in enumerate(names):
        for x, y in waters[name][:, :2]:
            i, j = round((x - grid[0, 0, 0]) / cell), round((y - grid[0, 0, 1]) / cell)
            mark[np.clip([j, j + 1, j - 1, j, j], 0, N - 1), np.clip([i, i, i, i + 1, i - 1], 0, N - 1)] = n
    pad = np.pad(z, 1, constant_values=np.inf)
    best, to = np.zeros(z.shape), np.arange(N * N).reshape(N, N)
    for a in (-1, 0, 1):
        for b in (-1, 0, 1):
            if a or b:
                fall = (z - pad[1 + a:N + 1 + a, 1 + b:N + 1 + b]) / math.hypot(a, b)
                better = fall > best
                best[better], to[better] = fall[better], (np.arange(N * N).reshape(N, N) + a * N + b)[better]
    rim = np.ones(z.shape, bool)
    rim[1:-1, 1:-1] = False
    mark[rim & (best == 0) & (mark == -2)] = -1  # it runs off the edge here
    to = np.where(mark == -2, to, np.arange(N * N).reshape(N, N)).ravel()
    for _ in range(18):
        to = to[to]
    end = mark.ravel()[to].reshape(N, N)
    return end, int((end == -2).sum())


class Water(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)

    def make(self, **more):
        return call("world_apply", world="Vale", change={**LAND, **more})

    def change(self, resolve=None, **change):
        p = call("world_plan", world="Vale", change=change, resolve=resolve or {})
        if p["conflicts"]:
            return p
        return call("world_apply", world="Vale", change=change, resolve=resolve or {}, plan=p["plan"])

    def test_a_ridge_divides_two_catchments(self):
        self.make()
        g = ground()
        end, stuck = drops(g, {"river": middle("river"), "beck": middle("beck"), "tarn": pond(g)})
        self.assertEqual(stuck, 0)
        a, b = middle("river"), middle("beck")
        lines = 0
        for s in np.linspace(0.3, 0.9, 7):
            p, q = a[int(s * len(a))][:2], b[int(s * len(b))][:2]
            t = np.linspace(0, 1, 400)[:, None]
            xy = p + (q - p) * t
            i, j = (np.round((xy[:, k] - g[0, 0, k]) / (SIZE / (N - 1))).astype(int) for k in (0, 1))
            got = end[j, i]
            self.assertEqual((got[0], got[-1]), (0, 1))
            z = read(g, *xy.T)
            leaves, enters = np.flatnonzero(got == 0)[-1], np.flatnonzero(got == 1)[0]
            # Where the water parts, the land is higher than both rivers.
            self.assertGreater(z[min(leaves, enters):max(leaves, enters) + 1].max(), max(a[int(s * len(a))][2], b[int(s * len(b))][2]) + 1)
            lines += 1
            say = call("water_check", world="Vale", **{"from": [xy[n].tolist() for n in (8, -8)]})["water_from"]
            self.assertEqual([w["through"][0] for w in say], ["river", "beck"])
        self.assertEqual(lines, 7)
        self.assertGreater((end == 0).sum(), 4000)
        self.assertGreater((end == 1).sum(), 4000)

    def test_rivers_only_fall_and_no_hollow_holds_water(self):
        for seed in (1, 3, 5, 8):
            with self.subTest(seed):
                bpy.ops.wm.read_factory_settings(use_empty=True)
                ids = ["a", "b", "c"]
                self.make(seed=seed, springs=[{"id": i, "width": 3, "depth": 0.6} for i in ids])
                g = ground()
                rivers = {i: middle(i) for i in ids}
                for i, c in rivers.items():
                    step = np.hypot(*np.diff(c[:, :2], axis=0).T)
                    fall = -np.diff(c[:, 2])
                    self.assertGreaterEqual(fall.min(), 0, i)
                    self.assertLess((fall / step).max(), 1, i)  # no step steeper than 45 degrees
                    self.assertLess((read(g, c[2:-2, 0], c[2:-2, 1]) - c[2:-2, 2]).max(), 0, i)  # the bed is under the water
                _end, stuck = drops(g, {**rivers, "tarn": pond(g)})
                self.assertEqual(stuck, 0)
                r = call("water_check")
                self.assertTrue(r["ok"], r["problems"])
                self.assertEqual(r["unexplained_sinks"], 0)

    def test_hollows_are_named_until_erosion_drains_them(self):
        self.make(ground={"relief": 22, "feature_size": 80})
        _end, stuck = drops(ground(), {"river": middle("river"), "beck": middle("beck"), "tarn": pond(ground())})
        self.assertGreater(stuck, 100)
        r = call("water_check")
        self.assertFalse(r["ok"])
        self.assertGreater(r["unexplained_sinks"], 5)
        self.change(ground={"erosion": 0.5})
        self.assertEqual(call("water_check")["unexplained_sinks"], 0)

    def test_a_dam_changes_only_its_own_catchment(self):
        plants = [{"id": "pines", "kind": "pine", "density": 0.02, "spacing": 3, "shore": [1, 500]}]
        self.make(layers=plants)
        was, before = ground(), everything()
        look, wet, trees = attr(part("ground"), "made_c"), attr(part("ground"), "shore").ravel(), co(part("pines"))
        r = self.change(dams=[{"id": "dam", "height": 5}])
        self.assertIn("dam.lake", r["create"])
        now = ground()
        np.testing.assert_array_equal(now, was)  # it moves no ground at all
        # The catchment by this file's own steps: every point whose drop comes to the wall, or to the river above it.
        wall = co(part("dam.wall"))
        lake = co(part("dam.lake"))
        r = call("water_check")
        self.assertTrue(r["ok"], r["problems"])
        end, _ = drops(was, {"lake": np.vstack([lake, wall]), "river": middle("river"), "beck": middle("beck"), "tarn": pond(was)})
        own = (end == 0).ravel()
        changed = (attr(part("ground"), "shore").ravel() != wet) | (attr(part("ground"), "made_c") != look).any(1)
        self.assertGreater(changed.sum(), 1000)
        wide = np.pad(own.reshape(N, N), 1)
        near = sum(wide[1 + a:N + 1 + a, 1 + b:N + 1 + b].astype(int) for a in (-1, 0, 1) for b in (-1, 0, 1)) > 0  # one point of doubt along the ridge
        self.assertEqual(int((changed & ~near.ravel()).sum()), 0)
        for name, h in everything().items():
            if name in before and not any(k in name for k in ("ground", "river", "pines")):
                self.assertEqual(h, before[name], name)
        left = {tuple(t) for t in trees.tolist()} - {tuple(t) for t in co(part("pines")).tolist()}
        self.assertTrue(left)
        cell = SIZE / (N - 1)
        for x, y, _z in left:  # only trees that would stand in the lake or in the wall go
            self.assertTrue(near[round((y + SIZE / 2) / cell), round((x + SIZE / 2) / cell)], (x, y))

    def test_a_higher_dam_and_the_way_back(self):
        self.make(dams=[{"id": "dam", "height": 3}])
        first = everything()
        area = call("water_check")["dams"][0]
        self.change(dams=[{"id": "dam", "height": 5}])
        more = call("water_check")["dams"][0]
        self.assertGreater(more["lake_m2"], area["lake_m2"])
        self.assertAlmostEqual(more["crest"] - area["crest"], 2, places=3)
        p = call("world_plan", world="Vale", undo=True)
        call("world_apply", world="Vale", undo=True, plan=p["plan"])
        self.assertEqual(everything(), first)

    def test_the_lake_is_closed_and_full(self):
        self.make(dams=[{"id": "dam", "height": 5}])
        g, lake, wall = ground(), co(part("dam.lake")), co(part("dam.wall"))
        level = lake[:, 2].max()
        self.assertEqual(np.ptp(lake[:, 2]), 0)
        self.assertLess(level, wall[:, 2].max())
        # Along the rim of the lake's mesh the ground, or the wall, is higher than the water.
        o = part("dam.lake")
        count = {}
        for p in o.data.polygons:
            for k in p.edge_keys:
                count[k] = count.get(k, 0) + 1
        rim = sorted({v for k, n in count.items() if n == 1 for v in k})
        q = lake[rim]
        low = q[read(g, q[:, 0], q[:, 1]) < level]
        self.assertGreater(len(low), 2)
        top = wall[wall[:, 2] > level - 0.3][:, :2]
        for x, y, _z in low:
            self.assertLess(np.hypot(*(top - (x, y)).T).min(), 1.2, (x, y))

    def test_a_dam_that_is_too_high_is_asked_about(self):
        self.make()
        before = everything()
        p = self.change(dams=[{"id": "dam", "height": 60}])
        c = p["conflicts"][0]
        self.assertEqual((c["kind"], everything()), ("lake_runs_out", before))
        fits = self.change(**c["instead"])
        self.assertFalse(fits.get("conflicts"), fits.get("conflicts"))
        self.assertTrue(call("water_check")["ok"])
        with self.assertRaisesRegex(ops.OpError, "needs a river"):
            call("world_apply", world="Dry", change={"seed": 1, "size": 60, "ground": {"relief": 3}, "dams": [{"id": "d"}]})
        p = call("world_plan", world="Vale", change={"dams": [{"id": "far", "at": [-60, -60]}]})
        self.assertEqual(p["conflicts"][0]["kind"], "no_river")

    def test_hand_edits_to_bed_bank_and_water_survive(self):
        self.make()
        c = middle("river")
        at = c[len(c) // 2, :2].tolist()
        self.change(dams=[{"id": "dam", "height": 3, "at": at}])
        o = part("ground")
        g = ground()
        c = middle("beck")
        n = len(c) // 2
        way = c[n + 3, :2] - c[n - 3, :2]
        side = np.array([-way[1], way[0]]) / np.hypot(*way)
        cell = SIZE / (N - 1)
        mine = {}
        for name, at, up in (("bed", c[n, :2], -0.6), ("bank", c[n, :2] + side * 4, 0.7)):
            i, j = (round((at[k] - g[0, 0, k]) / cell) for k in (0, 1))
            k = j * N + i
            o.data.vertices[k].co.z += up
            mine[name] = (k, o.data.vertices[k].co.z)
        w = part("beck.water")
        for v in w.data.vertices[21:28]:
            v.co.z += 0.05
        shape = co(w)
        lake = part("dam.lake")
        lake.data.materials[0].diffuse_color = (1, 0, 0, 1)
        self.assertFalse(self.change(dams=[{"id": "dam", "height": 5}]).get("conflicts"))
        for name, (k, z) in mine.items():
            self.assertEqual(part("ground").data.vertices[k].co.z, z, name)
        np.testing.assert_array_equal(co(part("beck.water")), shape)
        self.assertEqual(tuple(part("dam.lake").data.materials[0].diffuse_color), (1, 0, 0, 1))
        # A change to that very river asks first, and keep leaves the water as it was shaped.
        p = self.change(springs=[{"id": "beck", "width": 4}])
        self.assertEqual([q["id"] for q in p["conflicts"]], ["beck.water:shape"])
        self.assertFalse(self.change(resolve={"beck.water:shape": "keep"}, springs=[{"id": "beck", "width": 4}]).get("conflicts"))
        np.testing.assert_array_equal(co(part("beck.water")), shape)
        k, _z = mine["bank"]
        d = np.empty(N * N, np.float32)
        part("ground").data.attributes["mine_z"].data.foreach_get("value", d)
        self.assertAlmostEqual(float(d[k]), 0.7, places=5)

    def test_faults_made_by_hand_are_found(self):
        self.make(dams=[{"id": "dam", "height": 5}])
        w = part("beck.water")
        for v in w.data.vertices[70:140]:
            v.co.z += 1.5
        g = part("ground")
        i = int(np.hypot(*(co(g)[:, :2] - (-20, -50)).T).argmin())
        for a in range(-3, 4):
            for b in range(-3, 4):
                g.data.vertices[i + a * N + b].co.z -= 2.5
        r = call("water_check")
        kinds = {(p["kind"], p["about"]) for p in r["problems"]}
        self.assertIn(("runs uphill", "beck"), kinds)
        self.assertIn("sculpted by hand", {s["because"] for s in r["sinks"]})
        self.assertEqual(r["unexplained_sinks"], 0)

    def test_new_rivers_leave_the_old_ones_alone(self):
        self.make()
        was = {k: print_of(part(k)) for k in ("river.water", "beck.water", "tarn.water")}
        self.change(springs=[{"id": "third", "width": 2}])
        self.assertEqual({k: print_of(part(k)) for k in was}, was)
        self.assertTrue(call("water_check")["ok"])

    def test_a_building_is_not_drowned_without_a_question(self):
        self.make()
        p = call("world_plan", world="Vale", change={"dams": [{"id": "dam", "height": 5}]})
        self.assertFalse(p["conflicts"])
        self.change(dams=[{"id": "dam", "height": 5}])
        lake = co(part("dam.lake"))
        at = lake[np.hypot(*(lake[:, :2] - lake[:, :2].mean(0)).T).argmin(), :2].round(1).tolist()
        self.change(dams=[{"id": "dam", "remove": True}])
        call("building_make", world="Vale", id="mill", style="shed", at=at)
        before = everything()
        p = self.change(dams=[{"id": "dam", "height": 5}])
        self.assertIn("water:mill", [c["id"] for c in p.get("conflicts", [])])
        self.assertEqual(everything(), before)


if __name__ == "__main__":
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    unittest.main(argv=["water", *args], verbosity=1)
