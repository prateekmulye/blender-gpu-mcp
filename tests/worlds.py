"""Blender-side proof for the worlds toolset. Each test measures one claim the
docs make, from the finished scene and not from the tool's own reply.

    "$BLENDER_PATH" -b --factory-startup --python-exit-code 1 --python tests/worlds.py -- [TestClass ...]
"""
# proof: in-blender
import json
import math
import sys
import tempfile
import unittest
from collections import Counter, deque
from pathlib import Path

import bpy
import mathutils
import mathutils.kdtree
import numpy as np
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
from gpu_mcp_bridge import ops
from gpu_mcp_bridge import ops_worlds as W

TMP = tempfile.TemporaryDirectory()
ops.WORKSPACE = str(Path(TMP.name).resolve())


def heights(name):
    return W.Terrain(name).h


def world_mesh(o):
    """World-space vertices and triangles of an object's own mesh, split the way Blender draws them."""
    o.data.calc_loop_triangles()
    return [o.matrix_world @ v.co for v in o.data.vertices], [p.vertices[:] for p in o.data.loop_triangles]


def tree(o):
    return BVHTree.FromPolygons(*world_mesh(o))


def instances():
    """What Blender really draws: (source name, matrix) of every instance."""
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    return [(i.object.name, i.matrix_world.copy()) for i in dg.object_instances if i.is_instance]


def lower_neighbour(h):
    """For every cell, whether one of its eight neighbours is lower."""
    n = h.shape[0]
    pad = np.pad(h, 1, constant_values=np.inf)
    out = np.zeros(h.shape, bool)
    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            if dr or dc:
                out |= pad[1 + dr:n + 1 + dr, 1 + dc:n + 1 + dc] < h
    return out


def concavity(h):
    """Slope of log(channel slope) against log(upstream area): rivers give about -0.5 (Flint's law)."""
    out = W._outlets(h, None)
    _o, fill, parent = W._flood(h, out)
    rcv, dist = W._receivers(fill, parent)
    rcv[out] = -1
    area = W._accumulate(rcv)
    ok = (rcv >= 0) & (area > 12) & (area < h.size / 20)
    drop = (h.ravel() - h.ravel()[rcv])[ok] / dist[ok]
    bins = np.linspace(math.log(12), math.log(h.size / 20), 13)
    which = np.digitize(np.log(area[ok]), bins)
    x, y = [], []
    for b in range(1, 13):
        s = drop[(which == b) & (drop > 0)]
        if len(s) > 20:
            x.append((bins[b - 1] + bins[b]) / 2)
            y.append(math.log(np.median(s)))
    return np.polyfit(x, y, 1)[0]


class Base(unittest.TestCase):
    def setUp(self):
        ops.op_reset_scene({})
        bpy.context.scene.render.resolution_x, bpy.context.scene.render.resolution_y = 960, 540

    def refused(self, op, args, text):
        before = (set(bpy.data.objects.keys()), set(bpy.data.meshes.keys()), set(bpy.data.node_groups.keys()), set(bpy.data.collections.keys()))
        with self.assertRaisesRegex(ops.OpError, text):
            op(args)
        after = (set(bpy.data.objects.keys()), set(bpy.data.meshes.keys()), set(bpy.data.node_groups.keys()), set(bpy.data.collections.keys()))
        self.assertEqual(before, after, "a refused call changed the scene")

    def terrain(self, **kw):
        return W.op_terrain_new({"name": "Land", "preset": "hills", "size": 1000, "resolution": 257, "seed": 4, **kw})


class Terrain(Base):
    def test_every_preset_same_seed_same_world(self):
        for preset in W.PRESETS:
            with self.subTest(preset=preset):
                args = {"name": "Land", "preset": preset, "size": 800, "resolution": 129, "seed": 9, "replace": True}
                res = W.op_terrain_new(args)
                a = heights("Land").copy()
                W.op_terrain_new(args)
                self.assertTrue(np.array_equal(a, heights("Land")))
                self.assertTrue(np.isfinite(a).all())
                self.assertAlmostEqual(res["height_range"][1] - res["height_range"][0], 800 * W.PRESETS[preset]["relief"], places=2)
                if preset != "flat":
                    W.op_terrain_new({**args, "seed": 10})
                    self.assertGreater(np.abs(a - heights("Land")).max(), 0.01 * np.ptp(a))
        self.assertEqual(sum(o.type == "MESH" for o in bpy.data.objects), 1, "replace leaves nothing behind")


class Erosion(Base):
    def test_no_spikes(self):
        # A cell far above all its neighbours is a solver artifact, not a mountain.
        for seed in (8, 21):
            self.terrain(preset="mountains", resolution=513, seed=seed, replace=True)
            h = heights("Land")
            ring = np.max([h[:-2, 1:-1], h[2:, 1:-1], h[1:-1, :-2], h[1:-1, 2:]], axis=0)
            self.assertLess((h[1:-1, 1:-1] - ring).max(), 0.02 * np.ptp(h))

    def test_eroded_land_drains(self):
        for preset in ("mountains", "badlands", "island"):
            with self.subTest(preset=preset):
                self.terrain(preset=preset, replace=True)
                t = W.Terrain("Land")
                stuck = ~lower_neighbour(t.h)
                stuck.ravel()[W._outlets(t.h, t.sea)] = False
                # Heights are stored as 32-bit floats, so filled lakes can tie; ties must still lead out.
                order, fill, _p = W._flood(t.h, W._outlets(t.h, t.sea))
                self.assertLess((fill - t.h).max(), np.ptp(t.h) * 1e-6)
                self.assertLess(stuck.mean(), 0.15)

    def test_valleys_follow_flints_law(self):
        n = 257
        raw = W._shape("mountains", W.PRESETS["mountains"], n, 3, 0.45, 0.75, 0.35, 8) * 100
        cut = W._fluvial(raw, 0.8, None)
        before, after = concavity(raw), concavity(cut)
        print(f"  slope-area exponent: noise {before:.2f}, eroded {after:.2f} (rivers: -0.4 to -0.6)")
        self.assertTrue(-0.65 < after < -0.35, after)
        self.assertGreater(abs(before + 0.5), abs(after + 0.5))

    def test_erosion_loses_no_soil(self):
        self.terrain(preset="mountains", erosion=0)
        h0 = heights("Land").copy()
        res = W.op_terrain_erode({"terrain": "Land", "rain": 1})
        cell2 = (1000 / 256) ** 2
        change = float((heights("Land") - h0).sum()) * cell2
        self.assertAlmostEqual(change / res["rain"]["carried_off_m3"], -1, places=2)
        self.assertLess(res["rain"]["balance_error"], 1e-9)
        self.assertGreater(res["rain"]["settled_m3"], 0)
        mass = heights("Land").sum()
        res = W.op_terrain_erode({"terrain": "Land", "talus_deg": 30})
        self.assertAlmostEqual(heights("Land").sum() / mass, 1, places=5)
        self.assertGreater(res["slides"]["steeper_before"], 0.05)
        h = heights("Land")
        limit = math.tan(math.radians(30)) * 1000 / 256
        steep = max((np.abs(np.diff(h, axis=a)) > limit * 1.03).mean() for a in (0, 1))
        self.assertLess(steep, 0.005)


class Landforms(Base):
    def test_landforms(self):
        self.terrain(preset="plains")
        h0 = heights("Land").copy()
        W.op_terrain_shape({"terrain": "Land", "features": [
            {"kind": "hill", "points": [[-250, 250]], "radius": 120, "height": 60},
            {"kind": "flatten", "points": [[250, 250]], "radius": 60, "level": 20},
            {"kind": "crater", "points": [[-250, -250]], "radius": 80, "depth": 25}]})
        t = W.Terrain("Land")
        self.assertAlmostEqual(float(t.sample(-250, 250)) - float(t.sample(-250, 250, h0)), 60, delta=1)
        x, y = np.meshgrid(*t.axes())
        pad = t.h[np.hypot(x - 250, y - 250) <= 60]
        self.assertLess(np.ptp(pad), 1e-3)
        self.assertAlmostEqual(float(pad.mean()), 20, places=3)
        self.assertLess(float(t.sample(-250, -250)) - float(t.sample(-250, -250, h0)), -20)
        far = np.hypot(x, y) < 60
        self.assertTrue(np.array_equal(t.h[far], h0[far]))

    def test_river_never_runs_uphill(self):
        self.terrain()
        t = W.Terrain("Land")
        ends = sorted(([x, y] for x in (-420, 420) for y in (-420, 420)), key=lambda p: -float(t.sample(*p)))
        res = W.op_terrain_shape({"terrain": "Land", "features": [{"kind": "river", "points": [ends[0], [0, 0], ends[-1]], "width": 16, "depth": 4}]})
        water = bpy.data.objects[res["water"][0]]
        z = np.array([v.co.z for v in water.data.vertices])[::2]
        self.assertLessEqual(np.diff(z).max(), 0)
        t = W.Terrain("Land")
        mid = np.array([(water.data.vertices[i].co + water.data.vertices[i + 1].co)[:2] for i in range(0, len(water.data.vertices), 2)]) / 2
        self.assertGreater((z - t.sample(mid[:, 0], mid[:, 1])).min(), 0, "the bed is below the water everywhere")
        self.refused(W.op_terrain_shape, {"terrain": "Land", "features": [{"kind": "river", "points": [ends[-1], ends[0]]}]}, "source to mouth")

    def test_query_finds_places(self):
        self.terrain(preset="mountains", location=[500, -200, 30])
        t = W.Terrain("Land")
        res = W.op_terrain_query({"terrain": "Land", "find": 3, "radius": 40, "points": [[500, -200], [5000, 0]]})
        ground = tree(bpy.data.objects["Land"])
        hit = ground.ray_cast((500, -200, 5000), (0, 0, -1))
        self.assertAlmostEqual(res["points"][0]["at"][2], hit[0].z, delta=t.cell)
        self.assertTrue(res["points"][1]["outside"])
        spots = [s["unevenness"] for s in res["flat_spots"]]
        self.assertEqual(spots, sorted(spots))
        x, y = np.meshgrid(*t.axes())
        for s in res["flat_spots"]:
            here = np.hypot(x - s["at"][0], y - s["at"][1]) < 40
            self.assertLess(t.h[here].std(), np.ptp(t.h) * 0.1)

    def test_heightmap_round_trip(self):
        self.terrain(preset="mountains")
        h0 = heights("Land").copy()
        out = str(Path(ops.WORKSPACE) / "land.png")
        res = W.op_terrain_heightmap({"terrain": "Land", "output": out})
        self.assertEqual(res["bits"], 16)
        W.op_terrain_new({"name": "Back", "size": 1000, "resolution": 257, "heightmap": out, "height": res["white_is"] - res["black_is"]})
        err = np.abs(heights("Back") + res["black_is"] - h0).max()
        self.assertLess(err, np.ptp(h0) / 65535 * 1.1)

    def test_tiles_have_no_cracks(self):
        self.terrain(preset="mountains")
        res = W.op_terrain_tiles({"terrain": "Land", "tiles": 4, "lods": 3})
        for o in bpy.data.collections[res["collection"]].objects:
            o.hide_viewport = False  # hidden objects keep a stale matrix_world
        bpy.context.view_layer.update()
        get = lambda c, r, k: bpy.data.objects[f"Land x{c:02d} y{r:02d} LOD{k}"]

        def edge(o, axis, side):
            """Top-surface vertices on one border: {position along it: height}."""
            pts = [o.matrix_world @ v.co for v in o.data.vertices]
            end = side(p[axis] for p in pts)
            top = {}
            for p in pts:
                if abs(p[axis] - end) < 1e-3:
                    k = round(p[1 - axis], 2)
                    top[k] = max(top.get(k, -1e9), p.z)
            return top
        for k in range(3):
            self.assertEqual(len([o for o in bpy.data.collections[res["collection"]].objects if o["lod"] == k]), 16)
            for r in range(4):
                for c in range(3):
                    a, b = edge(get(c, r, k), 0, max), edge(get(c + 1, r, k), 0, min)
                    self.assertEqual(a.keys(), b.keys())
                    self.assertLess(max(abs(a[i] - b[i]) for i in a), 1e-3)
        # Neighbours at different levels gap by less than the skirt.
        coarse, fine = edge(get(0, 0, 2), 0, max), edge(get(1, 0, 0), 0, min)
        xs = sorted(coarse)
        gaps = [abs(np.interp(i, xs, [coarse[j] for j in xs]) - z) for i, z in fine.items()]
        self.assertGreater(max(gaps), 0.01)
        self.assertLess(max(gaps), res["skirt"])
        # The stated error is the real one.
        worst = 0
        t = W.Terrain("Land")
        low = BVHTree.FromPolygons(*self._joined([get(c, r, 2) for r in range(4) for c in range(4)]))
        x, y = np.meshgrid(*t.axes())
        for px, py, pz in zip(x.ravel()[::37], y.ravel()[::37], t.h.ravel()[::37]):
            hit = low.ray_cast((px * 0.9999, py * 0.9999, 5000), (0, 0, -1))
            if hit[0]:
                worst = max(worst, abs(hit[0].z - pz))
        self.assertLess(worst, res["levels"][2]["max_error"] * 1.35 + 0.1)
        self.assertLess(res["levels"][2]["triangles"], res["levels"][0]["triangles"] / 10)

    def _joined(self, objs):
        verts, faces = [], []
        for o in objs:
            v, f = world_mesh(o)
            faces += [tuple(i + len(verts) for i in p) for p in f]
            verts += v
        return verts, faces

    def test_refusals(self):
        self.terrain(resolution=129)
        self.refused(W.op_terrain_new, {"name": "Land"}, "already exists")
        self.refused(W.op_terrain_new, {"name": "X", "resolution": 300}, "resolution")
        self.refused(W.op_terrain_tiles, {"terrain": "Land", "tiles": 3}, "power of two")
        self.refused(W.op_terrain_shape, {"terrain": "Land", "features": [{"kind": "hill", "points": [[9000, 0]]}]}, "on the terrain")
        self.refused(W.op_terrain_shape, {"terrain": "Land", "features": [{"kind": "hill", "points": [[0, 0]], "width": 3}]}, "does not take width")
        self.refused(W.op_terrain_heightmap, {"terrain": "Land", "output": "/tmp/outside.png"}, "outside the workspace")
        ops.op_add_primitive({"kind": "cube", "name": "Cube"})
        self.refused(W.op_terrain_erode, {"terrain": "Cube", "rain": 1}, "not a terrain")
        bpy.data.objects["Land"].scale = (2, 1, 1)
        bpy.context.view_layer.update()
        self.refused(W.op_terrain_erode, {"terrain": "Land", "rain": 1}, "rotated or scaled")


class RoadsAndCities(Base):
    def check_road(self, name, grade):
        road, land = bpy.data.objects[name], tree(bpy.data.objects["Land"])
        rows = np.array([(road.matrix_world @ v.co)[:] for v in road.data.vertices]).reshape(-1, 4, 3)
        mid = (rows[:, 1] + rows[:, 2]) / 2
        run = np.hypot(*np.diff(mid[:, :2], axis=0).T)
        self.assertLess((np.abs(np.diff(mid[:, 2])) / run).max() * 100, grade + 0.1)
        clear = []
        for row in rows:
            for f in (0.02, 0.25, 0.5, 0.75, 0.98):
                p = row[1] + (row[2] - row[1]) * f
                hit = land.ray_cast((p[0], p[1], 5000), (0, 0, -1))
                clear.append(p[2] - hit[0].z)
        self.assertGreater(min(clear), 0, "the ground pokes through the road")
        for side in (0, 3):  # the sides reach into the ground, so no light shows under the road
            for p in rows[:, side]:
                hit = land.ray_cast((p[0], p[1], 5000), (0, 0, -1))
                self.assertLess(p[2], hit[0].z)

    def test_roads_keep_their_grade_and_sit_on_the_ground(self):
        self.terrain(preset="mountains", size=1500, seed=6)
        for name, args in {"Straight": dict(points=[[-600, -500], [0, -350], [600, -550]], max_grade=12),
                           "Routed": dict(points=[[-650, 600], [650, 100]], max_grade=9, route=True, width=10)}.items():
            with self.subTest(road=name):
                W.op_road_new({"name": name, "terrain": "Land", **args})
                self.check_road(name, args["max_grade"])

    def test_route_moves_less_ground(self):
        moved = {}
        for route in (False, True):
            self.setUp()
            self.terrain(preset="mountains", size=1500, seed=6)
            r = W.op_road_new({"name": "R", "terrain": "Land", "points": [[-650, 600], [650, 100]], "max_grade": 9, "route": route})
            moved[route] = r["cut_m3"] + r["fill_m3"]
        print(f"  earth moved: straight {moved[False]:.0f} m3, routed {moved[True]:.0f} m3")
        self.assertLess(moved[True], moved[False] * 0.5)

    def footprints(self):
        """Ground outline of every building, from the finished mesh."""
        me = bpy.data.objects["Town Buildings"].data
        ids = np.empty(len(me.polygons), dtype=np.int32)
        me.attributes["building"].data.foreach_get("value", ids)
        low = min(v.co.z for v in me.vertices)
        out = {}
        for p, b in zip(me.polygons, ids):
            pts = [me.vertices[i].co for i in p.vertices]
            if len(pts) == 4 and pts[0].z == pts[1].z and abs(pts[0].z - low) < 1e-3:
                out.setdefault(int(b), []).append(pts[0][:2])
        return out

    @staticmethod
    def apart(a, b):
        """Gap between two convex outlines along their best separating side (negative: overlap)."""
        best = -1e9
        for p in (a, b):
            for i in range(len(p)):
                e = np.subtract(p[i], p[i - 1])
                n = np.array([-e[1], e[0]]) / max(np.hypot(*e), 1e-9)
                x, y = np.dot(a, n), np.dot(b, n)
                best = max(best, x.min() - y.max(), y.min() - x.max())
        return best

    def test_city_plans(self):
        for layout, style in (("grid", "downtown"), ("organic", "oldtown"), ("radial", "suburb"), ("organic", "megacity"), ("grid", "industrial")):
            with self.subTest(layout=layout, style=style):
                self.setUp()
                self.terrain(size=1500, seed=2)
                res = W.op_city_new({"name": "Town", "terrain": "Land", "style": style, "layout": layout, "size": [800, 700],
                                     "center": [60, -40], "rotation_deg": 17, "seed": 5})
                feet = self.footprints()
                self.assertEqual(len(feet), res["buildings"])
                self.assertGreater(len(feet), 20)
                blocks = [[v.co[:2] for v in map(bpy.data.objects["Town Blocks"].data.vertices.__getitem__, p.vertices)]
                          for p in bpy.data.objects["Town Blocks"].data.polygons if p.normal.z > 0.5]
                self.assertEqual(len(blocks), res["blocks"])
                street = W.CITY_STYLES[style]["street"]
                mids = np.array([np.mean(b, 0) for b in blocks])
                for i, b in enumerate(blocks):
                    for j in np.flatnonzero(np.hypot(*(mids - mids[i]).T) < 400):
                        if j > i:
                            self.assertGreater(self.apart(b, blocks[j]), street * 0.93, "blocks leave room for the street")
                polys = list(feet.values())
                mids2 = np.array([np.mean(p, 0) for p in polys])
                size = max(np.hypot(*(np.array(p) - m).T).max() for p, m in zip(polys, mids2))
                for i, p in enumerate(polys):
                    for j in np.flatnonzero(np.hypot(*(mids2 - mids2[i]).T) < 2 * size):
                        if j > i:
                            self.assertGreater(self.apart(p, polys[j]), -1e-3, "two buildings overlap")
                    home = blocks[int(np.argmin([self.outside(b, p) for b in blocks]))]
                    self.assertLess(self.outside(home, p), 1e-3, "a building stands in the street")
                self.assertEqual(self.street_pieces(blocks), 1, "every street can be reached from every other")
                land = tree(bpy.data.objects["Land"])
                for p in polys[::7]:
                    for x, y in p:
                        self.assertLess(abs(land.ray_cast((x, y, 5000), (0, 0, -1))[0].z - res["street_level"]), 0.01)
                self.assertTrue(res["gates"])

    @staticmethod
    def outside(block, pts):
        """How far points stick out of a convex counter-clockwise outline."""
        worst = -1e9
        for i in range(len(block)):
            a, b = np.array(block[i - 1]), np.array(block[i])
            e = (b - a) / max(np.hypot(*(b - a)), 1e-9)
            worst = max(worst, max(e[1] * (p[0] - a[0]) - e[0] * (p[1] - a[1]) for p in pts))
        return worst

    def street_pieces(self, blocks):
        streets = bpy.data.objects["Town Streets"].data
        outer = [streets.vertices[i].co[:2] for i in streets.polygons[0].vertices]
        step = 3.0
        lo, hi = np.min(outer, 0), np.max(outer, 0)
        x, y = np.meshgrid(np.arange(lo[0], hi[0], step), np.arange(lo[1], hi[1], step))

        def inside(poly):
            ok = np.ones(x.shape, bool)
            for i in range(len(poly)):
                a, b = poly[i - 1], poly[i]
                ok &= (b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0]) >= 0
            return ok
        free = inside(outer)
        for b in blocks:
            free &= ~inside(b)
        pieces = 0
        left = free.copy()
        while left.any():
            pieces += 1
            r, c = map(int, np.argwhere(left)[0])
            todo = deque([(r, c)])
            left[r, c] = False
            size = 0
            while todo:
                r, c = todo.popleft()
                size += 1
                for q in ((r + 1, c), (r - 1, c), (r, c + 1), (r, c - 1)):
                    if 0 <= q[0] < left.shape[0] and 0 <= q[1] < left.shape[1] and left[q]:
                        left[q] = False
                        todo.append(q)
            if size < 4:  # raster crumbs in the corners
                pieces -= 1
        return pieces

    def test_city_then_road(self):
        self.terrain(size=2000, seed=2)
        res = W.op_city_new({"name": "Town", "terrain": "Land", "size": [600, 600], "layout": "organic"})
        h0 = heights("Land").copy()
        gate = res["gates"][0]
        r = W.op_road_new({"name": "Road", "terrain": "Land", "points": [gate[:2], [-850, -850]], "route": True})
        self.assertNotIn("warning", r)
        self.assertTrue(r["joins_existing"])
        self.check_road("Road", 8)
        t = W.Terrain("Land")
        x, y = np.meshgrid(*t.axes())
        town = (np.abs(x) <= 300) & (np.abs(y) <= 300)
        self.assertTrue(np.array_equal(h0[town], t.h[town]), "the road left the city's ground alone")
        self.refused(W.op_road_new, {"name": "Bad", "terrain": "Land", "points": [[-900, 0], [900, 10]]}, "runs into a block")
        self.refused(W.op_city_new, {"name": "Two", "terrain": "Land", "size": [500, 500]}, "already on this ground")
        self.refused(W.op_city_new, {"name": "Big", "size": [10000, 10000], "style": "oldtown"}, "over the limit")
        # Later erosion leaves both alone.
        before = t.h[t.locked()].copy()
        W.op_terrain_erode({"terrain": "Land", "rain": 0.5, "talus_deg": 25})
        self.assertTrue(np.array_equal(W.Terrain("Land").h[t.locked()], before))


class Scatter(Base):
    def setUp(self):
        super().setUp()
        W.op_prop_new({"name": "Pine", "kind": "pine", "lods": 3})
        W.op_prop_new({"name": "Rock", "kind": "rock", "lods": 2})
        for n in ("Pine", "Rock"):
            W._hide(bpy.data.objects[n])
        ops.op_set_camera({"location": [0, -400, 200], "target": [0, 0, 0], "lens_mm": 35})
        bpy.context.view_layer.update()

    def points(self, name):
        return np.array([v.co[:] for v in bpy.data.objects[name].data.vertices])

    def test_rules_hold_for_every_instance(self):
        self.terrain(preset="mountains", size=1200, seed=5)
        W.op_road_new({"name": "Road", "terrain": "Land", "points": [[-500, 0], [500, 60]], "route": True})
        lo, hi = 20, 200
        res = W.op_scatter({"name": "Woods", "surface": "Land", "objects": ["Pine", "Rock"], "weights": [3, 1], "density": 0.05, "min_distance": 5,
                            "slope": [5, 32], "height": [lo, hi], "avoid": [{"object": "Road", "distance": 12}], "clump": {"size": 120, "cover": 0.6}})
        for rule in ("slope", "height", "avoid", "clump", "min_distance"):
            self.assertGreater(res["dropped"][rule], 0, rule)
        p = self.points("Woods")
        self.assertEqual(len(p), res["instances"])
        kd = mathutils.kdtree.KDTree(len(p))
        for i, q in enumerate(p):
            kd.insert((q[0], q[1], 0), i)
        kd.balance()
        nearest = min(kd.find_n((q[0], q[1], 0), 2)[1][2] for q in p)
        self.assertGreater(nearest, 5 - 1e-2)
        land = tree(bpy.data.objects["Land"])
        v, f = world_mesh(bpy.data.objects["Road"])
        road = BVHTree.FromPolygons([(q.x, q.y, 0) for q in v], f)
        for q in p:
            dist = land.find_nearest(q)[3]
            self.assertLess(dist, 0.01, "an instance floats")
            self.assertIsNone(road.find_nearest((q[0], q[1], 0), 11.9)[0])
        self.assertTrue((p[:, 2] >= lo - 1e-3).all() and (p[:, 2] <= hi + 1e-3).all())
        share = res["per_object"]["Pine"] / res["instances"]
        self.assertAlmostEqual(share, 0.75, delta=0.04)

    def test_slope_rule_exactly(self):
        self.terrain(preset="mountains", size=1200, seed=5)
        W.op_scatter({"name": "S", "surface": "Land", "objects": ["Rock"], "count": 4000, "slope": [30, 45]})
        land = tree(bpy.data.objects["Land"])
        bad = 0
        for q in self.points("S"):
            hit = land.ray_cast((q[0], q[1], 5000), (0, 0, -1))
            bad += not 29.9 <= math.degrees(hit[1].angle((0, 0, 1))) <= 45.1
        self.assertLess(bad / 4000, 0.01)  # points on a shared edge may read the other triangle

    def test_packing_leaves_no_holes(self):
        ops.op_add_primitive({"kind": "plane", "name": "Field", "size": 100})
        W.op_scatter({"name": "Dots", "surface": "Field", "objects": ["Rock"], "min_distance": 2})
        p = self.points("Dots")
        per = len(p) / 100 ** 2 * 4  # points per d squared; random packing saturates near 0.70
        print(f"  packing {per:.2f} of a possible 0.70")
        self.assertGreater(per, 0.57)

    def test_count_repeat_and_masks(self):
        self.terrain(preset="hills")
        args = {"name": "A", "surface": "Land", "objects": ["Rock"], "count": 1234, "mask": {"name": "flow", "min": 0.35}, "seed": 3}
        W.op_scatter(args)
        a = self.points("A")
        self.assertEqual(len(a), 1234)
        W.op_scatter({**args, "replace": True})
        self.assertTrue(np.array_equal(a, self.points("A")))
        t = W.Terrain("Land")
        flow = t.mask("flow")
        i, j = ((a[:, 0] - t.x0) / t.cell).astype(int), ((a[:, 1] - t.y0) / t.cell).astype(int)
        best = np.max([flow[j, i], flow[j + 1, i], flow[j, i + 1], flow[j + 1, i + 1]], axis=0)
        self.assertGreater(best.min(), 0.35)
        self.refused(W.op_scatter, {**args, "name": "B", "mask": {"name": "nope"}}, "no point mask")
        self.assertEqual(len([g for g in bpy.data.node_groups if g.name.startswith("A")]), 1)

    def stones(self, name):
        """{place on the map: everything about the stone there}"""
        me = bpy.data.objects[name].data
        a = me.attributes
        return {tuple(np.round(v.co[:2], 4)): (round(v.co[2], 4), a["variant"].data[i].value, round(a["grow"].data[i].value, 5), tuple(round(x, 5) for x in a["turn"].data[i].value))
                for i, v in enumerate(me.vertices)}

    def test_a_changed_rule_leaves_the_other_stones_alone(self):
        self.terrain(preset="mountains", size=1200, seed=5)
        args = {"name": "S", "surface": "Land", "objects": ["Rock", "Pine"], "count": 441, "seed": 3, "tilt_deg": 12, "align": 0.5}
        W.op_scatter(args)
        old = self.stones("S")
        heights = sorted(v[0] for v in old.values())
        water = heights[len(heights) // 5]
        W.op_scatter({**args, "height": [water, 1e4], "replace": True})
        new = self.stones("S")
        fit = {k: v for k, v in old.items() if v[0] > water + 1e-3}
        kept = sum(new.get(k) == v for k, v in fit.items())
        print(f"  water raised: {kept} of {len(fit)} stones above it are the same, {len(new)} stones in all")
        self.assertEqual(kept, len(fit))
        self.assertEqual(len(new), 441)
        W.op_scatter({**args, "count": 600, "replace": True})
        more = self.stones("S")
        self.assertEqual(sum(more.get(k) == v for k, v in old.items()), 441)
        W.op_scatter({**args, "count": 200, "replace": True})
        fewer = self.stones("S")
        self.assertEqual(sum(old.get(k) == v for k, v in fewer.items()), 200)
        ops.op_add_primitive({"kind": "cube", "name": "Hut", "size": 60, "location": [0, 0, 0]})
        W.op_scatter({**args, "avoid": [{"object": "Hut", "distance": 100}], "replace": True})
        hut = self.stones("S")
        far = {k: v for k, v in old.items() if math.hypot(max(abs(k[0]) - 30, 0), max(abs(k[1]) - 30, 0)) > 100.1}
        self.assertLess(len(far), 441)
        self.assertEqual(sum(hut.get(k) == v for k, v in far.items()), len(far))
        # With a smallest distance a stone that goes makes room, so only its neighbours may change.
        args.pop("count")
        W.op_scatter({**args, "min_distance": 25, "replace": True})
        old = self.stones("S")
        W.op_scatter({**args, "min_distance": 25, "height": [water, 1e4], "replace": True})
        new = self.stones("S")
        fit = {k: v for k, v in old.items() if v[0] > water + 1e-3}
        share = sum(new.get(k) == v for k, v in fit.items()) / len(fit)
        print(f"  with a smallest distance: {share:.1%} of {len(fit)} are the same")
        self.assertGreater(share, 0.9)

    def test_along_a_line(self):
        W.op_prop_new({"name": "Lamp", "kind": "lamp", "lods": 0})
        self.terrain()
        W.op_road_new({"name": "Road", "terrain": "Land", "points": [[-400, 0], [0, 80], [400, 0]]})
        W.op_scatter({"name": "Lamps", "along": "Road", "objects": ["Lamp"], "spacing": 25, "offset": 5, "both_sides": True, "scale": [1, 1]})
        p = self.points("Lamps")
        left = p[:len(p) // 2]
        gap = np.linalg.norm(np.diff(left, axis=0), axis=1)
        self.assertTrue((np.abs(gap - 25) < 2.5).all(), gap)
        # A lamp's arm (local +x) reaches over the road.
        road = tree(bpy.data.objects["Road"])
        for name, m in instances():
            here = m.translation
            arm = m @ mathutils.Vector((1.5, 0, 0))
            self.assertLess(road.find_nearest(arm)[3], road.find_nearest(here)[3])

    def test_stands_on_the_ground_and_leans(self):
        self.terrain(preset="mountains", size=1200, seed=5)
        ops.op_add_primitive({"kind": "cube", "name": "Box", "size": 2})  # origin at its center
        W.op_scatter({"name": "Up", "surface": "Land", "objects": ["Box"], "count": 300, "scale": [1, 2]})
        for (_n, m), q in zip(instances(), self.points("Up")):
            bottom = min((m @ mathutils.Vector((x, y, z))).z for x in (-1, 1) for y in (-1, 1) for z in (-1, 1))
            self.assertAlmostEqual(bottom, q[2], delta=1e-2)
        W.op_scatter({"name": "Up", "surface": "Land", "objects": ["Box"], "count": 300, "align": 1, "replace": True})
        land = tree(bpy.data.objects["Land"])
        off = [math.degrees((m.to_3x3() @ mathutils.Vector((0, 0, 1))).angle(land.find_nearest(q)[1])) for (_n, m), q in zip(instances(), self.points("Up"))]
        self.assertLess(np.median(off), 0.5)

    def test_lod_follows_the_live_camera(self):
        self.terrain(size=3000)
        W.op_scatter({"name": "Woods", "surface": "Land", "objects": ["Pine", "Rock"], "density": 0.002, "lod_pixels": 3, "cull_distance": 2500})
        cam = bpy.context.scene.camera
        seen = []
        for at in ((0, -400, 200), (0, 0, 60), (1400, 1400, 900)):
            cam.location = at
            bpy.context.view_layer.update()
            rep = W.op_world_report({})["layers"][0]
            real = Counter(n.rsplit(".", 1)[1] for n, _m in instances())
            self.assertEqual([real.get(str(k), 0) for k in range(4)], rep["by_lod"], "the report matches what Blender draws")
            self.assertEqual(sum(real.values()), rep["drawn"])
            seen.append(tuple(rep["by_lod"]))
        self.assertEqual(len(set(seen)), 3, "detail moves with the camera")
        # The camera's keys drive it too, frame by frame.
        cam.location = (0, 0, 60)
        cam.keyframe_insert("location", frame=1)
        cam.location = (1400, 1400, 900)
        cam.keyframe_insert("location", frame=20)
        for frame, want in ((1, seen[1]), (20, seen[2])):
            bpy.context.scene.frame_set(frame)
            real = Counter(n.rsplit(".", 1)[1] for n, _m in instances())
            self.assertEqual(tuple(real.get(str(k), 0) for k in range(4)), want)

    def test_camera_cull_never_drops_what_is_in_view(self):
        self.terrain(size=3000)
        args = {"name": "Woods", "surface": "Land", "objects": ["Rock"], "density": 0.003, "scale": [1, 1]}
        W.op_scatter(args)
        cam, sc = bpy.context.scene.camera, bpy.context.scene
        everything = {tuple(round(x, 2) for x in m.translation) for _n, m in instances()}
        W.op_scatter({**args, "camera_cull": True, "replace": True})
        kept = {tuple(round(x, 2) for x in m.translation) for _n, m in instances()}
        self.assertTrue(kept < everything)
        proj = cam.calc_matrix_camera(bpy.context.evaluated_depsgraph_get(), x=960, y=540) @ cam.matrix_world.inverted()
        for p in everything - kept:
            q = proj @ mathutils.Vector((*p, 1))
            self.assertFalse(q.w > 0 and abs(q.x) <= q.w * 1.02 and abs(q.y) <= q.w * 1.02, "a visible instance was dropped")
        self.assertLess(len(kept), len(everything) * 0.8)

    def test_to_objects_matches_instances(self):
        self.terrain()
        W.op_scatter({"name": "Few", "surface": "Land", "objects": ["Rock", "Pine"], "count": 200, "align": 0.6, "tilt_deg": 8, "lods": False})
        real = sorted((tuple(round(x, 2) for x in m.translation), m) for _n, m in instances())
        res = W.op_scatter_to_objects({"layer": "Few"})
        self.assertEqual(res["meshes"], 2)
        bpy.context.view_layer.update()
        made = sorted((tuple(round(x, 2) for x in o.matrix_world.translation), o.matrix_world.copy()) for o in bpy.data.collections[res["collection"]].objects)
        self.assertEqual(len(made), 200)
        for (_a, m), (_b, w) in zip(real, made):
            self.assertLess(max(abs(m[i][j] - w[i][j]) for i in range(3) for j in range(4)), 1e-2)

    def test_survives_save_and_load(self):
        self.terrain()
        W.op_scatter({"name": "Woods", "surface": "Land", "objects": ["Pine"], "count": 500})
        before = Counter(n for n, _m in instances())
        path = str(Path(ops.WORKSPACE) / "world.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        self.assertEqual(Counter(n for n, _m in instances()), before)
        self.assertEqual(W.op_world_report({})["instances"], 500)
        self.assertEqual(W.Terrain("Land").n, 257)

    def test_refusals(self):
        self.terrain()
        base = {"name": "S", "surface": "Land", "objects": ["Rock"]}
        self.refused(W.op_scatter, base, "density")
        self.refused(W.op_scatter, {**base, "density": 1000}, "candidate points")
        self.refused(W.op_scatter, {**base, "count": 100, "height": [9000, 9999]}, "no point passed")
        self.refused(W.op_scatter, {**base, "density": 0.01, "max": 10}, "over max")
        self.refused(W.op_scatter, {**base, "along": "Land"}, "not both")
        self.refused(W.op_scatter, {**base, "name": "Land", "count": 5, "replace": True}, "not a scatter layer")


class LevelOfDetail(Base):
    def test_switch_distance_hides_the_switch(self):
        """At the distance where a level takes over, its outline differs from the full model by at most a pixel."""
        sc = bpy.context.scene
        ops.op_set_camera({"location": [0, -10, 1], "target": [0, 0, 1], "lens_mm": 50})
        W.op_prop_new({"name": "Rock", "kind": "rock", "height": 2, "lods": 0})
        rock = bpy.data.objects["Rock"]
        res = W.op_lod_make({"object": "Rock", "ratios": [0.3, 0.08]})
        tris = [lv["triangles"] for lv in res["levels"]]
        self.assertTrue(tris[0] * 0.35 > tris[1] > tris[2], tris)
        sc.render.engine = "CYCLES"
        sc.cycles.samples = 1
        sc.cycles.use_denoising = False
        sc.cycles.pixel_filter_type = "BOX"
        sc.cycles.filter_width = 0.01
        sc.render.film_transparent = True

        def outline(o):
            for q in bpy.data.objects:
                if q.type == "MESH":
                    q.hide_render = q != o
            sc.render.filepath = str(Path(ops.WORKSPACE) / "o.png")
            bpy.ops.render.render(write_still=True)
            img = bpy.data.images.load(sc.render.filepath)
            px = np.array(img.pixels[:]).reshape(540, 960, 4)[..., 3] > 0.5
            bpy.data.images.remove(img)
            return px

        def grow(a):
            out = a.copy()
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    out |= np.roll(a, (dy, dx), (0, 1))
            return out
        for lv in res["levels"][1:]:
            sc.camera.location = (0, -lv["one_pixel_beyond"], 1)
            bpy.context.view_layer.update()
            full, low = outline(rock), outline(bpy.data.objects[lv["object"]])
            self.assertGreater(full.sum(), 30)
            stray = (low & ~grow(full)) | (full & ~grow(low))
            print(f"  LOD{lv['lod']}: {lv['triangles']} of {tris[0]} triangles from {lv['one_pixel_beyond']:.0f} m, {int((full != low).sum())} of {int(full.sum())} pixels differ")
            self.assertEqual(int(stray.sum()), 0)

    def test_errors_grow_and_are_not_understated(self):
        for kind in ("rock", "lamp"):
            W.op_prop_new({"name": kind, "kind": kind, "lods": 3})
            full = tree(bpy.data.objects[kind])
            for lod in json.loads(bpy.data.objects[kind]["bgmcp_lods"]):
                o = bpy.data.objects[lod["object"]]
                worst = max(full.find_nearest(v.co)[3] for v in o.data.vertices)
                self.assertGreaterEqual(lod["error"] * 1.02 + 1e-4, worst)

    def test_refusals(self):
        ops.op_add_primitive({"kind": "plane", "name": "P"})
        self.refused(W.op_lod_make, {"object": "P"}, "nothing to simplify")
        ops.op_add_primitive({"kind": "monkey", "name": "M"})
        self.refused(W.op_lod_make, {"object": "M", "ratios": [0.1, 0.5]}, "falling")


class MassiveScale(Base):
    def test_a_million_instances(self):
        import time
        W.op_prop_new({"name": "Pine", "kind": "pine", "lods": 3})
        W._hide(bpy.data.objects["Pine"])
        self.terrain(size=8000, resolution=513, preset="hills")
        ops.op_set_camera({"location": [0, -3000, 700], "target": [0, 0, 100], "lens_mm": 35})
        t0 = time.time()
        W.op_scatter({"name": "Forest", "surface": "Land", "objects": ["Pine"], "count": 1_000_000, "lod_pixels": 2})
        t1 = time.time()
        dg = bpy.context.evaluated_depsgraph_get()
        dg.update()
        real = Counter(i.object.name for i in dg.object_instances if i.is_instance)
        rep = W.op_world_report({})
        self.assertEqual(sum(real.values()), 1_000_000)
        self.assertEqual([real.get(f"Forest.00.{k}", 0) for k in range(4)], rep["layers"][0]["by_lod"])
        self.assertLess(rep["triangles_stored"], 1_000_000)
        self.assertLess(rep["triangles_on_screen_side"], rep["triangles_without_lod"] / 10)
        print(f"  1,000,000 trees placed in {t1 - t0:.1f} s: {rep['triangles_without_lod']:,} triangles at full detail, "
              f"{rep['triangles_on_screen_side']:,} with level of detail, {rep['triangles_stored']:,} stored")

    def test_the_largest_sizes(self):
        W.op_prop_new({"name": "Pine", "kind": "pine", "lods": 3})
        self.terrain(size=16000, resolution=513, preset="hills")
        res = W.op_scatter({"name": "Taiga", "surface": "Land", "objects": ["Pine"], "count": 5_000_000, "max": 5_000_000})
        self.assertEqual(res["instances"], 5_000_000)
        self.assertEqual(sum(W.op_world_report({})["layers"][0]["by_lod"]), 5_000_000)
        city = W.op_city_new({"name": "Sprawl", "style": "suburb", "size": [10000, 6000], "lot_area": 750})
        self.assertGreater(city["buildings"], 50_000)


args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
classes = [Terrain, Erosion, Landforms, RoadsAndCities, Scatter, LevelOfDetail, MassiveScale]
suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(c) for c in classes if not args or c.__name__ in args)
if not suite.countTestCases():
    raise SystemExit(f"no such test class; pick from {[c.__name__ for c in classes]}")
if not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful():
    raise AssertionError("worlds regressions")
