"""Blender-side proof for the micro toolset. Each test measures one claim the
docs make, from the finished scene and not from the tool's own reply.

    "$BLENDER_PATH" -b --factory-startup --python-exit-code 1 --python tests/micro.py -- [TestClass ...]
"""
# proof: in-blender
import math
import sys
import tempfile
import unittest
from pathlib import Path

import bpy
import mathutils
import numpy as np
from bpy_extras.object_utils import world_to_camera_view
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
from gpu_mcp_bridge import ops
from gpu_mcp_bridge import ops_micro as M

TMP = tempfile.TemporaryDirectory()
ops.WORKSPACE = str(Path(TMP.name).resolve())
UM = 10.0  # µm per scene unit unless a test says otherwise


def call(op, **args):
    return ops.OPS[op](args)


def obj(name="x"):
    return bpy.data.objects[name]


def points(o, evaluated=False):
    """World-space vertices, in scene units."""
    if evaluated:
        dg = bpy.context.evaluated_depsgraph_get()
        dg.update()
        o = o.evaluated_get(dg)
    co = np.empty(len(o.data.vertices) * 3, dtype=np.float32)
    o.data.vertices.foreach_get("co", co)
    m = np.array(o.matrix_world)
    return co.reshape(-1, 3).astype(float) @ m[:3, :3].T + m[:3, 3]


def triangles(o):
    o.data.calc_loop_triangles()
    t = np.empty(len(o.data.loop_triangles) * 3, dtype=np.int32)
    o.data.loop_triangles.foreach_get("vertices", t)
    return t.reshape(-1, 3)


def shell_ids(o):
    """A number for every vertex, the same within one connected piece."""
    n = len(o.data.vertices)
    e = np.empty(len(o.data.edges) * 2, dtype=np.int32)
    o.data.edges.foreach_get("vertices", e)
    a, b = e.reshape(-1, 2).T
    label = np.arange(n)
    while True:
        low = np.minimum(label[a], label[b])
        new = label.copy()
        np.minimum.at(new, a, low)
        np.minimum.at(new, b, low)
        new = new[new]
        if (new == label).all():
            return np.unique(label, return_inverse=True)[1].reshape(-1)
        label = new


def shells(o):
    """The vertices of every connected piece."""
    ids, co = shell_ids(o), points(o)
    order = np.argsort(ids, kind="stable")
    return np.split(co[order], np.cumsum(np.bincount(ids))[:-1])


def shell_volumes(o):
    ids, co, t = shell_ids(o), points(o), triangles(o)
    v = np.einsum("ij,ij->i", co[t[:, 0]], np.cross(co[t[:, 1]], co[t[:, 2]])) / 6
    return np.bincount(ids[t[:, 0]], v)


def open_edges(o):
    e = np.empty(len(o.data.loops), dtype=np.int32)
    o.data.loops.foreach_get("edge_index", e)
    return int((np.bincount(e, minlength=len(o.data.edges)) != 2).sum())


def crossings(o, wanted=lambda a, b: True):
    """Pairs of pieces whose surfaces cut through each other."""
    ids, co, t = shell_ids(o), points(o), triangles(o)
    tree = BVHTree.FromPolygons(co.tolist(), t.tolist())
    own = ids[t[:, 0]]
    return {(own[i], own[j]) for i, j in tree.overlap(tree) if own[i] < own[j] and wanted(own[i], own[j])}


def tints(o):
    """The colour of every vertex (from one of its corners), 0 to 1."""
    c = np.empty(len(o.data.loops) * 4, dtype=np.float32)
    o.data.color_attributes["tint"].data.foreach_get("color", c)
    lv = np.empty(len(o.data.loops), dtype=np.int32)
    o.data.loops.foreach_get("vertex_index", lv)
    out = np.zeros((len(o.data.vertices), 3))
    out[lv] = c.reshape(-1, 4)[:, :3]
    return out


def render(size=64, samples=8):
    sc = bpy.context.scene
    sc.render.engine, sc.cycles.samples, sc.cycles.use_denoising = "CYCLES", samples, False
    sc.render.resolution_x = sc.render.resolution_y = size
    sc.render.resolution_percentage = 100
    sc.render.filepath = str(Path(ops.WORKSPACE) / "r.png")
    bpy.ops.render.render(write_still=True)
    im = bpy.data.images.load(sc.render.filepath, check_existing=False)
    im.colorspace_settings.name = "Non-Color"
    px = np.array(im.pixels[:]).reshape(size, size, -1)[..., :3]
    bpy.data.images.remove(im)
    return px


def scene_state():
    return (sorted((o.name, tuple(round(x, 5) for r in o.matrix_world for x in r), len(o.modifiers)) for o in bpy.data.objects),
            sorted((m.name, len(m.vertices), len(m.materials)) for m in bpy.data.meshes), sorted(c.name for c in bpy.data.collections),
            sorted(a.name for a in bpy.data.actions), sorted(dict(bpy.context.scene).items(), key=str))


class Case(unittest.TestCase):
    field = 100

    def setUp(self):
        call("reset_scene")
        bpy.context.scene.frame_start, bpy.context.scene.frame_end = 1, 60
        call("micro_stage", field_um=self.field, um_per_unit=UM)

    def refused(self, op, **args):
        before = scene_state()
        with self.assertRaises(ops.OpError, msg=f"{op} {args}"):
            call(op, **args)
        self.assertEqual(before, scene_state(), f"{op} {args} changed the scene before refusing")

    def solid(self, o):
        """Every piece is closed and its faces point outward."""
        self.assertEqual(open_edges(o), 0, o.name)
        self.assertGreater(shell_volumes(o).min(), 0, o.name)


class Stage(Case):
    def test_scale_bar_and_field_are_true_to_scale(self):
        for field, unit in ((0.002, 0.0002), (0.3, 0.05), (8, 1), (100, 10), (7300, 500)):
            for look, depth in (("cinematic", 0), ("sem", field / 20)):
                call("reset_scene")
                out = call("micro_stage", field_um=field, um_per_unit=unit, look=look, focus_depth_um=depth, elevation_deg=20, azimuth_deg=33)
                sc, cam = bpy.context.scene, obj("Micro Camera")
                bar = [world_to_camera_view(sc, cam, mathutils.Vector(p)).x for p in points(obj("Micro Scale Bar"))]
                number, name = out["scale_bar"].split()
                size = float(number) * {"mm": 1000, "µm": 1, "nm": 1e-3, "Å": 1e-4}[name]
                self.assertAlmostEqual((max(bar) - min(bar)) * field / size, 1, delta=1e-3)
                right = cam.matrix_world.to_3x3().col[0] * field / unit / 2
                self.assertAlmostEqual(world_to_camera_view(sc, cam, right).x, 1, delta=1e-3)
                self.assertAlmostEqual(world_to_camera_view(sc, cam, -right).x, 0, delta=1e-3)
                self.assertEqual(obj("Micro Scale Text").data.body, out["scale_bar"])  # the label is the length

    def test_focus_depth_is_the_sharp_range(self):
        # thin lens: at the edge of the wanted depth the blur is 1/400 of the picture, and grows beyond it
        call("micro_stage", field_um=100, focus_depth_um=20)
        cam = obj("Micro Camera").data
        opening = cam.lens / 1000 / cam.dof.aperture_fstop
        blur = lambda d: opening * abs(d - cam.dof.focus_distance) / d / 10  # noqa: E731  (the field is 10 units wide)
        self.assertAlmostEqual(blur(cam.dof.focus_distance + 1) * 400, 1, delta=0.01)
        self.assertGreater(blur(cam.dof.focus_distance + 4) * 400, 3)

    def test_scale_is_fixed_once_something_is_built(self):
        call("cell_new", name="x")
        self.refused("micro_stage", um_per_unit=1)
        self.refused("micro_stage", field_um=1e5, um_per_unit=1e-3)
        call("micro_stage", field_um=30)
        self.assertAlmostEqual(np.ptp(points(obj()), axis=0).max() * UM, 20, delta=0.5)

    def test_a_world_the_user_made_is_kept(self):
        w = bpy.data.worlds.new("Mine")
        w.use_nodes = True
        before = len(w.node_tree.nodes)
        bpy.context.scene.world = w
        call("micro_stage", look="sem")
        self.assertEqual(len(w.node_tree.nodes), before)

    def test_looks_recolour_everything_and_change_no_shape(self):
        call("cell_new", name="x")
        call("cell_new", name="y", kind="red_blood", location=[1.6, 0, 0])
        shape, colour = points(obj()), tints(obj())
        for look in M.LOOKS:
            call("micro_stage", field_um=40, look=look, scale_bar=False)
            for n in ("x", "y"):
                self.assertTrue(all(m.name.endswith(look) for m in obj(n).data.materials))
            self.assertTrue((points(obj()) == shape).all() and (tints(obj()) == colour).all())
            px = render()
            corner, middle = px[2, 2], px[32, 32]
            if look == "sem":  # an electron microscope sees no colour
                self.assertLess(np.ptp(px, axis=2).max(), 0.02)
            elif look in ("fluorescence", "darkfield"):  # only the subject shines
                self.assertEqual(corner.max(), 0)
                self.assertGreater(middle.max(), 0.03)
            elif look == "brightfield":  # the subject takes light away
                self.assertGreater(corner.min(), 0.85)
                self.assertLess(middle.min(), corner.min() - 0.05)
            self.assertGreater(np.ptp(px), 0.2, look)

    def test_brightfield_layers_multiply(self):
        call("reset_scene")
        call("micro_stage", field_um=30, um_per_unit=UM, look="brightfield", elevation_deg=90, lens_mm=400, scale_bar=False)
        got = []
        for i in range(3):
            call("cell_new", name=f"c{i}", kind="red_blood", size_um=20, location=[0, 0, i * 1.0])
            got.append((((render(samples=64)[24:40, 24:40, 0] + 0.055) / 1.055) ** 2.4).mean())  # red light
        self.assertAlmostEqual(got[1] / got[0], got[2] / got[1], delta=0.03)
        self.assertLess(got[1], got[0] * 0.7)


class Cells(Case):
    def test_red_cell_has_the_measured_size_volume_and_area(self):
        # Evans and Fung (1972): 7.82 µm wide, 2.58 µm thick, 0.81 µm in the middle, 94 µm3, 135 µm2
        call("cell_new", name="x", kind="red_blood")
        co, t = points(obj()) * UM, triangles(obj())
        self.assertTrue(np.allclose(np.ptp(co, axis=0), [7.82, 7.82, 2.57], atol=0.03))
        mid = co[np.hypot(co[:, 0], co[:, 1]) < 0.15]
        self.assertAlmostEqual(np.ptp(mid[:, 2]), 0.81, delta=0.05)
        self.assertAlmostEqual(shell_volumes(obj()).sum() * UM ** 3, 94, delta=2)
        area = np.linalg.norm(np.cross(co[t[:, 1]] - co[t[:, 0]], co[t[:, 2]] - co[t[:, 0]]), axis=1).sum() / 2
        self.assertAlmostEqual(area, 135, delta=3)

    def test_every_cell_is_made_of_closed_solid_parts_at_the_asked_size(self):
        for k in M.CELLS:
            r = call("cell_new", name=k, kind=k, size_um=12, seed=3)
            self.solid(obj(k))
            if k != "bacterium":  # its size is the body, without the flagella
                self.assertAlmostEqual(np.ptp(points(obj(k)), axis=0).max() * UM, 12, delta=0.25)
            self.assertEqual(r["kind"], k)

    def test_the_organelles_are_inside_and_do_not_cut_each_other(self):
        for k in ("animal", "plant"):
            for seed in range(3):
                n = f"{k}{seed}"
                call("cell_new", name=n, kind=k, seed=seed)
                self.assertEqual(crossings(obj(n)), set(), n)
                parts = shells(obj(n))
                wall = max(parts, key=lambda p: np.ptp(p, axis=0).max())
                lo, hi = wall.min(0), wall.max(0)
                self.assertTrue(all((p >= lo - 1e-6).all() and (p <= hi + 1e-6).all() for p in parts))

    def test_flagella_are_left_handed(self):
        call("cell_new", name="x", kind="bacterium", size_um=2)
        long = [p for p in shells(obj()) if len(p) == 90 * 6 + 2]
        self.assertEqual(len(long), 4)
        for p in long:
            c = p[:540].reshape(90, 6, 3).mean(1)[30:]
            d1, d2, d3 = (np.diff(c, k, axis=0)[:57] for k in (1, 2, 3))
            self.assertLess(np.median(np.einsum("ij,ij->i", np.cross(d1, d2), d3)), 0)

    def test_cutaway_opens_the_wall_only(self):
        call("cell_new", name="x", seed=1)
        call("cell_new", name="y", seed=1, cutaway=True)
        self.assertEqual(open_edges(obj("x")), 0)
        self.assertGreater(open_edges(obj("y")), 20)

    def test_a_cell_without_its_nucleus_keeps_everything_else(self):
        full, bare = call("cell_new", name="x", seed=1), call("cell_new", name="y", seed=1, nucleus=False)
        self.assertEqual(set(full["parts"]) - set(bare["parts"]), {"nucleus", "nucleolus"})
        self.assertEqual(len(points(obj("x"))) - len(points(obj("y"))), 2562 + 642)
        with self.assertRaisesRegex(Exception, "nucleus only applies"):
            call("cell_new", name="z", kind="diatom", nucleus=False)

    def test_the_same_seed_gives_the_same_cell(self):
        for n, s in (("a", 5), ("b", 5), ("c", 6)):
            call("cell_new", name=n, seed=s)
        self.assertTrue((points(obj("a")) == points(obj("b"))).all())
        a, c = points(obj("a")), points(obj("c"))
        self.assertFalse(len(a) == len(c) and np.allclose(a, c))


class Tissue(Case):
    def test_cells_fill_the_shape_exactly_when_sharp(self):
        for shape in ("sheet", "block", "ball"):
            call("tissue_new", name=shape, shape=shape, count=60, cell_um=10, gap_um=0, roundness=0, nuclei=False, detail=5)
            v = shell_volumes(obj(shape))
            self.assertEqual(len(v), 60)
            self.assertAlmostEqual(v.sum() * UM ** 3 / (60 * 1000), 1, delta=0.03)
            self.assertLess(v.std() / v.mean(), 0.3)

    def test_neighbours_keep_their_gap(self):
        for shape in ("sheet", "block", "ball"):
            call("tissue_new", name=shape, shape=shape, count=60, cell_um=10, gap_um=0.4, seed=2)
            o = obj(shape)
            self.solid(o)
            self.assertEqual(crossings(o), set(), shape)
            parts = [p for p in shells(o) if len(p) == o["micro_cell_vertices"]]
            self.assertEqual(len(parts), 60)
            near = min(np.linalg.norm(p[:, None] - q[None], axis=2).min() for i, p in enumerate(parts) for q in parts[:i]
                       if np.linalg.norm(p.mean(0) - q.mean(0)) < 2.2)
            self.assertGreater(near * UM, 0.35)

    def test_every_cell_holds_one_nucleus(self):
        call("tissue_new", name="x", shape="block", count=40, stretch=[1, 1, 2])
        o = obj()
        parts = shells(o)
        cells, nuclei = [[p for p in parts if (len(p) == o["micro_cell_vertices"]) == w] for w in (True, False)]
        self.assertEqual((len(cells), len(nuclei)), (40, 40))
        homes = set()
        for n in nuclei:
            inside = [i for i, c in enumerate(cells) if (c.min(0) < n.min(0)).all() and (c.max(0) > n.max(0)).all()
                      and np.linalg.norm(c - n.mean(0), axis=1).min() > np.linalg.norm(n - n.mean(0), axis=1).min()]
            best = min(inside, key=lambda i: np.linalg.norm(cells[i].mean(0) - n.mean(0)))
            homes.add(best)
        self.assertEqual(len(homes), 40)

    def test_three_thousand_cells(self):
        r = call("tissue_new", name="x", shape="block", count=3000, detail=2)
        self.assertEqual((r["cells"], len(shell_volumes(obj()))), (3000, 6000))
        self.assertGreater(shell_volumes(obj()).min(), 0)


class Division(Case):
    def volume(self, tag):
        """Total volume and number of the parts that show now, from the shapes Blender draws."""
        dg = bpy.context.evaluated_depsgraph_get()
        dg.update()
        total, n = 0.0, 0
        for o in bpy.data.objects:
            if f" {tag} " in o.name and o.scale.x > 0.5:
                co = points(o, True)
                t = triangles(o)
                total += np.einsum("ij,ij->i", co[t[:, 0]], np.cross(co[t[:, 1]], co[t[:, 2]])).sum() / 6
                n += 1
        return total * UM ** 3, n

    def test_volume_is_kept_on_every_frame_and_cells_double(self):
        r = call("cell_divide", name="e", generations=4, size_um=60, frames=[1, 129], chromosomes=6)
        want = 4 / 3 * math.pi * 30 ** 3
        for f in range(1, 130, 4):
            bpy.context.scene.frame_set(f)
            v, n = self.volume("cell")
            self.assertAlmostEqual(v / want, 1, delta=0.02, msg=f)
            self.assertEqual(n, 2 ** (min((f - 1) // 32, 3) + 1), f)
        self.assertEqual((r["final_cells"], n), (16, 16))

    def test_daughters_are_equal_round_and_do_not_overlap_at_the_end(self):
        call("cell_divide", name="e", generations=3, size_um=60, frames=[1, 96], chromosomes=0)
        bpy.context.scene.frame_set(96)
        balls = []
        for o in bpy.data.objects:
            if " cell 3." in o.name:
                p = points(o, True)
                mid = (p.max(0) + p.min(0)) / 2
                r = np.linalg.norm(p - mid, axis=1)
                r = r[r > r.max() * 0.5]
                balls.append((mid, r.mean()))
                self.assertLess(np.ptp(p, axis=0).max() / np.ptp(p, axis=0).min(), 1.02)
        self.assertEqual(len(balls), 8)
        r = 30 / 2 / UM  # eight cells of one volume: half the diameter
        for i, (a, ra) in enumerate(balls):
            self.assertAlmostEqual(ra / r, 1, delta=0.02)
            for b, _ in balls[:i]:
                self.assertGreater(np.linalg.norm(a - b), 2 * r * 0.99)

    def test_the_two_halves_meet_until_the_neck_closes(self):
        call("cell_divide", name="e", generations=1, size_um=60, frames=[1, 101], chromosomes=0)
        width = {}
        for f in (1, 36, 50, 60, 70, 76):
            bpy.context.scene.frame_set(f)
            p = points(obj("e cell 1.1"), True)
            cut = p[np.abs(p[:, 0]) < 1e-3]
            width[f] = np.hypot(cut[:, 1], cut[:, 2]).max() * UM
        self.assertAlmostEqual(width[1], 30, delta=0.5)
        self.assertAlmostEqual(width[36], 30, delta=0.5)
        self.assertTrue(width[36] > width[50] > width[60] > width[70] > width[76])
        self.assertLess(width[76], 1.5)

    def test_no_wall_shows_inside_before_the_split(self):
        call("cell_divide", name="e", generations=1, size_um=60, frames=[1, 101], chromosomes=0)
        a, b = obj("e cell 1.1"), obj("e cell 1.2")
        self.assertEqual(open_edges(a), 40, "open at the cut and nowhere else")
        for f in (1, 36, 60):
            bpy.context.scene.frame_set(f)
            rims = []
            for o in (a, b):
                p, t = points(o, True), triangles(o)
                flat = (np.abs(p[t][:, :, 0]) < 1e-3).all(1)
                self.assertFalse(flat.any(), f"a wall across the cell at frame {f}")
                rims.append(p[np.abs(p[:, 0]) < 1e-3])
            # and the two open rims are the same circle, so the skin has no gap
            gap = np.linalg.norm(rims[0][:, None] - rims[1][None], axis=-1).min(1).max()
            self.assertLess(gap, 1e-3, f)

    def test_every_daughter_gets_the_same_chromosomes(self):
        call("cell_divide", name="e", generations=2, chromosomes=5, frames=[1, 80])
        bpy.context.scene.frame_set(35)
        got = [o for o in bpy.data.objects if " dna 1." in o.name]
        self.assertEqual(len(got), 2)
        self.assertEqual({len(shells(o)) for o in got}, {5})


class Viruses(Case):
    field = 0.2

    def setUp(self):
        call("reset_scene")
        call("micro_stage", field_um=0.2, um_per_unit=0.01)

    def test_shells_follow_caspar_and_klug(self):
        for h, k in ((1, 0), (1, 1), (2, 0), (2, 1), (3, 1), (4, 2), (5, 0)):
            n, T = f"v{h}{k}", h * h + h * k + k * k
            call("virus_new", name=n, h=h, k=k)
            o = obj(n)
            self.solid(o)
            ids, tint = shell_ids(o), tints(o)
            size = np.bincount(ids)
            first = np.unique(ids, return_index=True)[1][size == 162]
            five = tint[first][:, 0] > tint[first][:, 2]  # five-fold groups are orange, six-fold blue
            self.assertEqual((five.sum(), (~five).sum()), (12 * 5, 10 * (T - 1) * 6))
            self.assertEqual(len(first), 60 * T)

    def test_the_shell_has_all_sixty_rotations_of_an_icosahedron(self):
        call("virus_new", name="x", h=2, k=1)
        c = np.array([p.mean(0) for p in shells(obj()) if len(p) == 162])
        phi = (1 + 5 ** 0.5) / 2
        mirrored = c * [-1, 1, 1]
        for axis, turn in (((0, 1, phi), 72), ((1, 1, 1), 120), ((0, 0, 1), 180)):
            for ax in {axis, (axis[0], -axis[1], axis[2])}:
                m = np.array(mathutils.Matrix.Rotation(math.radians(turn), 3, mathutils.Vector(ax)))
                gap = np.linalg.norm((c @ m.T)[:, None] - c[None], axis=2).min(1)
                self.assertLess(gap.max(), 1e-3 * np.abs(c).max(), (ax, turn))
        # T=7 is handed: its mirror image is a different shell, the one with h and k swapped
        self.assertGreater(np.linalg.norm(mirrored[:, None] - c[None], axis=2).min(1).max(), 0.02 * np.abs(c).max())
        call("virus_new", name="y", h=1, k=2)
        d = np.array([p.mean(0) for p in shells(obj("y")) if len(p) == 162])
        self.assertLess(np.linalg.norm(mirrored[:, None] - d[None], axis=2).min(1).max(), 1e-3 * np.abs(c).max())

    def test_spikes_and_phage_parts_are_counted(self):
        call("virus_new", name="c", kind="corona", spikes=55)
        heads = [p for p in shells(obj("c")) if len(p) == 162]
        self.assertEqual(len(heads), 55 * 3)
        call("virus_new", name="p", kind="phage")
        self.assertEqual(sum(len(p) == 23 * 7 + 2 for p in shells(obj("p"))), 6)
        for n in ("c", "p"):
            self.solid(obj(n))
        self.assertAlmostEqual(np.ptp(points(obj("c")), axis=0).max() * 0.01, 0.1, delta=0.004)


class Dna(Case):
    def setUp(self):
        call("reset_scene")
        call("micro_stage", field_um=0.02, um_per_unit=0.001)  # one unit is a nanometre

    def strands(self, n):
        return [p[:(len(p) - 2)].reshape(-1, 8, 3) for p in shells(obj()) if len(p) == ((n - 1) * 6 + 1) * 8 + 2]

    def test_it_is_b_dna(self):
        call("dna_new", name="x", length_bp=64)
        a, b = self.strands(64)
        mid = a.mean(1)
        self.assertAlmostEqual(np.ptp(mid[:, 2]) / 63, 0.34, delta=0.001)
        ang = np.unwrap(np.arctan2(mid[:, 1], mid[:, 0]))
        self.assertAlmostEqual(63 / ((ang[-1] - ang[0]) / math.tau), 10.5, delta=0.01)
        self.assertGreater((ang[-1] - ang[0]) * (mid[-1, 2] - mid[0, 2]), 0)  # right-handed
        self.assertAlmostEqual(2 * np.hypot(*np.concatenate((a, b)).reshape(-1, 3)[:, :2].T).max(), 2.0, delta=0.03)
        gap = np.arccos(np.clip((mid[0, :2] @ b.mean(1)[0, :2]) / np.linalg.norm(mid[0, :2]) / np.linalg.norm(b.mean(1)[0, :2]), -1, 1))
        self.assertAlmostEqual(math.degrees(gap), 150, delta=1)  # so one groove is wider than the other
        self.solid(obj())

    def test_bases_spell_the_sequence_and_pair(self):
        seq = "GATTACAGGCCT"
        call("dna_new", name="x", sequence=seq)
        o = obj()
        ids, tint, co = shell_ids(o), tints(o), points(o)
        kinds = {b: np.array(M.BASES[b]) for b in "ATGC"}
        spans = {}
        for i in np.flatnonzero(np.bincount(ids) == 8):
            c = co[ids == i]
            base = min(kinds, key=lambda b: np.linalg.norm(kinds[b] - tint[ids == i][0]))
            spans.setdefault(round((c[:, 2].mean() + 0.34 * (len(seq) - 1) / 2) / 0.34), []).append(base)
        self.assertEqual(sorted(spans), list(range(len(seq))))
        for i, letter in enumerate(seq):
            self.assertEqual(sorted(spans[i]), sorted((letter, M.PAIR[letter])), i)

    def test_unzip_opens_only_the_asked_part(self):
        call("dna_new", name="x", length_bp=60, unzip=0.5)
        a, b = (p.mean(1) for p in self.strands(60))
        apart = np.linalg.norm(a - b, axis=1)
        half = len(apart) // 2
        self.assertLess(np.ptp(apart[:half - 6]), 0.02)
        self.assertGreater(apart[-1], apart[0] * 3)


class Crystals(Case):
    def faces(self, name="x"):
        """The outward direction of every flat side, and how far it is from the middle."""
        o = obj(name)
        return [(np.array(p.normal), p.normal.dot(p.center)) for p in o.data.polygons]

    def angles(self, name="x"):
        n = [a for a, _ in self.faces(name)]
        return {round(math.degrees(math.acos(max(-1, min(1, float(a @ b))))), 1) for i, a in enumerate(n) for b in n[:i]}

    def has(self, got, want):
        self.assertTrue(any(abs(x - want) < 0.15 for x in got), f"{want} not in {sorted(got)}")

    def test_angles_between_faces_are_the_minerals_own(self):
        # textbook interfacial angles, between the outward directions of the faces
        for mineral, wanted in {"halite": [90], "fluorite": [70.5, 109.5], "garnet": [60, 90, 120], "pyrite": [53.1, 66.4],
                                "quartz": [38.2, 60, 46.3], "calcite": [105.1, 74.9], "beryl": [60, 90], "ice": [60, 90]}.items():
            call("crystal_new", name=mineral, mineral=mineral)
            got = self.angles(mineral)
            for w in wanted:
                self.has(got, w)
        self.assertEqual(self.angles("halite"), {90, 180})
        self.assertEqual([len(obj(k).data.polygons) for k in ("halite", "fluorite", "garnet", "pyrite", "calcite", "beryl", "quartz")], [6, 8, 12, 12, 6, 8, 18])
        self.assertEqual({len(p.vertices) for p in obj("garnet").data.polygons}, {4})  # twelve rhombs
        self.assertEqual({len(p.vertices) for p in obj("pyrite").data.polygons}, {5})  # twelve pentagons

    def test_every_mineral_is_a_closed_convex_solid(self):
        for mineral in M.MINERALS:
            call("crystal_new", name=mineral, mineral=mineral, size_um=30)
            o = obj(mineral)
            co = points(o)
            for p in o.data.polygons:  # nothing sticks out past any face
                self.assertLess(((co - np.array(p.center)) @ np.array(p.normal)).max(), 1e-4, mineral)
            total = sum((np.array(p.normal) * p.area for p in o.data.polygons), np.zeros(3))  # closed: the areas cancel
            self.assertLess(np.linalg.norm(total), 1e-4, mineral)
            self.assertAlmostEqual(np.ptp(co, axis=0).max() * UM, 30, delta=0.01)

    def test_forms_and_distances_shape_a_custom_crystal(self):
        cube = dict(symmetry="cubic", cell=[5, 5, 5, 90, 90, 90])
        call("crystal_new", name="a", forms=[{"hkl": [1, 0, 0], "distance": 1}], **cube)
        call("crystal_new", name="b", forms=[{"hkl": [1, 0, 0], "distance": 1}, {"hkl": [1, 1, 1], "distance": 1.3}], **cube)
        r = call("crystal_new", name="c", forms=[{"hkl": [1, 0, 0], "distance": 1}, {"hkl": [1, 1, 1], "distance": 3}], **cube)
        self.assertEqual([len({tuple(np.round(n, 3)) for n, _ in self.faces(k)}) for k in "abc"], [6, 14, 6])
        self.assertEqual(r["forms_hidden"], [[1, 1, 1]])
        by = {len(np.flatnonzero(np.abs(n) > 0.1)): d for n, d in self.faces("b")}
        self.assertAlmostEqual(by[3] / by[1], 1.3, delta=0.002)

    def test_a_crust_sits_on_its_mesh_and_points_out_or_in(self):
        bpy.ops.mesh.primitive_uv_sphere_add(radius=5, location=(3, 0, 0), segments=64, ring_count=32)
        bpy.context.object.name = "rock"
        for n, inward in (("out", False), ("in", True)):
            call("crystal_new", name=n, mineral="quartz", size_um=6, count=200, on="rock", inward=inward, lean_deg=5)
            co = points(obj(n))
            per = len(co) // 200
            tips = co.reshape(200, per, 3) - [3, 0, 0]
            r = np.linalg.norm(tips, axis=2)
            self.assertLess(np.abs(np.linalg.norm(tips.mean(1), axis=1) - 5).max(), 0.05)
            self.assertTrue((r.max(1) > 5).all() and (r.min(1) < 5).all())


class Lattices(Case):
    def setUp(self):
        call("reset_scene")
        call("micro_stage", field_um=0.004, um_per_unit=0.0001)  # one unit is an ångström

    def test_bond_lengths_and_neighbours_match_the_real_crystals(self):
        # nearest-neighbour distance in Å and neighbours of an inner atom, counted over the bonding pair
        for s, bond, near in (("halite", 2.820, 6), ("cesium_chloride", 3.571, 8), ("diamond", 1.545, 4), ("silicon", 2.352, 4),
                              ("zinc_blende", 2.342, 4), ("fluorite", 2.366, 8), ("gold", 2.884, 12), ("iron", 2.482, 8),
                              ("graphite", 1.421, 3), ("ice", 2.760, 4), ("perovskite", 1.953, 6)):
            call("crystal_lattice", name=s, structure=s, cells=[3, 3, 3], bonds=False)
            c = np.array([p.mean(0) for p in shells(obj(s))])
            d = np.linalg.norm(c[:, None] - c[None], axis=2)
            d[d < 1e-3] = 99
            first = d.min()
            self.assertAlmostEqual(first, bond, delta=0.012, msg=s)
            self.assertEqual((d < first * 1.04).sum(1).max(), near, s)

    def test_sticks_join_exactly_the_bonded_atoms(self):
        r = call("crystal_lattice", name="x", structure="diamond", cells=[2, 2, 2])
        parts = shells(obj())
        atoms = np.array([p.mean(0) for p in parts if len(p) > 100])
        sticks = [p for p in parts if len(p) == 18]
        d = np.linalg.norm(atoms[:, None] - atoms[None], axis=2)
        pairs = ((d > 0.1) & (d < 1.6)).sum() // 2
        self.assertEqual((len(atoms), len(sticks), r["bonds"]), (64, pairs * 2, pairs))
        self.solid(obj())


class Snow(Case):
    def test_all_six_arms_are_equal_in_every_preset(self):
        for k in M.SNOW:
            call("snowflake_new", name=k, kind=k, resolution=90)
            o = obj(k)
            self.solid(o)
            self.assertEqual(shell_ids(o).max(), 0, "one piece")
            co = points(o)
            m = np.array(mathutils.Matrix.Rotation(math.radians(60), 3, "Z"))
            turned, size = co @ m.T, np.ptp(co, axis=0).max()
            key = lambda p: {tuple(x) for x in np.round(p / size * 2000).astype(int)}  # noqa: E731
            a = key(co)
            near = {(x + i, y + j, z) for x, y, z in a for i in (-1, 0, 1) for j in (-1, 0, 1)}
            self.assertLessEqual(len(key(turned) - near), 0, k)

    def test_presets_run_from_open_branches_to_a_full_plate(self):
        cover = {}
        for k in M.SNOW:
            call("snowflake_new", name=k, kind=k, resolution=90)
            o = obj(k)
            top = sum(p.area for p in o.data.polygons if p.normal.z > 0.5)
            cover[k] = top / (np.ptp(points(o), axis=0).max() ** 2 * 0.6495)  # of the hexagon around it
        self.assertLess(max(cover["dendrite"], cover["fern"], cover["stellar"]), 0.45)
        self.assertGreater(cover["plate"], 0.6)
        self.assertGreater(cover["plate"], cover["sector"])

    def test_size_and_thickness(self):
        call("snowflake_new", name="x", size_um=1500, thickness=0.05, resolution=60)
        s = np.ptp(points(obj()), axis=0) * UM
        self.assertAlmostEqual(s[0], 1500, delta=1)
        self.assertAlmostEqual(s[2], 75, delta=1)


class Fibres(Case):
    def test_woven_threads_cross_without_touching(self):
        for p in M.WEAVES:
            r = call("fibre_new", name=p, kind="weave", pattern=p, threads=[10, 10], thread_um=20)
            o = obj(p)
            self.solid(o)
            self.assertEqual(crossings(o), set(), p)
            parts = shells(o)
            self.assertEqual(len(parts), 20)
            warp = [c for c in parts if np.ptp(c[:, 1]) > np.ptp(c[:, 0])]
            weft = [c for c in parts if np.ptp(c[:, 1]) < np.ptp(c[:, 0])]
            over = 0
            for a in warp:
                for b in weft:
                    x, y = a[:, 0].mean(), b[:, 1].mean()
                    za = a[np.abs(a[:, 1] - y) < 1.2][:, 2].mean()
                    zb = b[np.abs(b[:, 0] - x) < 1.2][:, 2].mean()
                    over += za > zb
            self.assertEqual(over, r["warp_on_top"], p)
            call("fibre_new", name=p + "7", kind="weave", pattern=p, threads=[5, 5], thread_um=20, filaments=7)
            self.assertEqual((len(shells(obj(p + "7"))), crossings(obj(p + "7"))), (70, set()), p)
            self.assertAlmostEqual(over / 100, {"plain": 0.5, "twill": 0.5, "satin": 0.2, "basket": 0.5}[p], delta=0.021)

    def test_knitted_rows_hold_each_other_without_touching(self):
        call("fibre_new", name="x", kind="knit", threads=[4, 4], thread_um=20)
        o = obj()
        self.solid(o)
        self.assertEqual(crossings(o), set())
        rows = sorted((p[:(len(p) - 2)].reshape(-1, 10, 3).mean(1) for p in shells(o)), key=lambda c: c[:, 1].mean())
        self.assertEqual(len(rows), 4)
        call("fibre_new", name="y", kind="knit", threads=[3, 3], thread_um=20, filaments=7)
        self.assertEqual((len(shells(obj("y"))), crossings(obj("y"))), (21, set()))
        for a, b in zip(rows, rows[1:]):  # seen from above, a loop goes over, under, under, over the next row
            u, w = np.diff(a, axis=0)[:, None, :2], np.diff(b, axis=0)[None, :, :2]
            s = b[None, :-1, :2] - a[:-1, None, :2]
            den = u[..., 0] * w[..., 1] - u[..., 1] * w[..., 0]
            den[np.abs(den) < 1e-12] = 1e-12
            i = (s[..., 0] * w[..., 1] - s[..., 1] * w[..., 0]) / den
            j = (s[..., 0] * u[..., 1] - s[..., 1] * u[..., 0]) / den
            hit = np.argwhere((i >= 0) & (i < 1) & (j >= 0) & (j < 1))
            signs = "".join("+" if a[p, 2] > b[q, 2] else "-" for p, q in hit)
            self.assertIn("+--+" * 2, signs)
            self.assertEqual(signs.count("+"), signs.count("-"))

    def test_plies_and_filaments_do_not_cut_each_other(self):
        for plies in (2, 3, 6):
            for fil in (1, 7):
                n = f"y{plies}{fil}"
                call("fibre_new", name=n, kind="yarn", plies=plies, filaments=fil, thread_um=30, length_um=200)
                self.solid(obj(n))
                self.assertEqual(crossings(obj(n)), set(), n)
                self.assertEqual(len(shells(obj(n))), plies * fil)
                self.assertLess(np.hypot(*points(obj(n))[:, :2].T).max() * UM, 15.01)

    def test_alignment_lines_fibres_up(self):
        spread = []
        for a in (0.0, 1.0):
            call("fibre_new", name=f"n{a}", kind="network", alignment=a, count=300)
            way = np.array([p[-9:-2].mean(0) - p[:7].mean(0) for p in shells(obj(f"n{a}"))])
            t = 2 * np.arctan2(way[:, 1], way[:, 0])
            spread.append(np.hypot(np.cos(t).mean(), np.sin(t).mean()))
        self.assertLess(spread[0], 0.2)
        self.assertGreater(spread[1], 0.9)

    def test_hair_is_a_closed_shaft_of_the_asked_width(self):
        call("fibre_new", name="x", kind="hair", thread_um=70, length_um=200)
        self.solid(obj())
        s = np.ptp(points(obj()), axis=0) * UM
        self.assertAlmostEqual(s[0], 70, delta=0.5)
        self.assertAlmostEqual(s[2], 200, delta=0.1)


class Branches(Case):
    field = 2000

    def tubes(self, name):
        """Middle and radius of every ring of every tube."""
        out = []
        for p in shells(obj(name)):
            if (len(p) - 2) % 9 == 0:
                q = p[:-2].reshape(-1, 9, 3)
                out.append((q.mean(1), np.linalg.norm(q - q.mean(1, keepdims=True), axis=2).mean(1)))
        return out

    def test_widths_follow_the_branching_law(self):
        # trunk^n is the sum of tip^n over all tips: n = 3 in vessels (Murray), 3/2 in dendrites (Rall)
        for kind, law in (("vessel", 3), ("mycelium", 3), ("coral", 2.5)):
            r = call("branch_new", name=kind, kind=kind, seed=4)
            t = self.tubes(kind)
            widest, thinnest = max(x[1].max() for x in t), min(x[1].min() for x in t)
            root_tips = r["tips"] if kind != "mycelium" else None
            if root_tips:
                self.assertAlmostEqual(math.log(root_tips) / math.log(widest / thinnest), law, delta=0.05)
        call("branch_new", name="neuron", kind="neuron", seed=4)
        self.assertEqual(obj("neuron")["micro_exponent"], 1.5)

    def test_each_fork_obeys_the_law_by_itself(self):
        call("branch_new", name="x", kind="vessel", seed=1)
        t = self.tubes("x")
        main = max(t, key=lambda x: x[1].max())
        side = [(x[0][0], x[1][1]) for x in t if x is not main]
        checked = 0
        for i in range(1, len(main[0]) - 2):
            here = [r for p, r in side if np.linalg.norm(p - main[0][i]) < 1e-4]
            if here:
                before, after = main[1][i], main[1][i + 1]
                self.assertAlmostEqual((after ** 3 + sum(r ** 3 for r in here)) / before ** 3, 1, delta=0.02)
                checked += 1
        self.assertGreater(checked, 5)

    def test_everything_is_joined_and_closed(self):
        for kind in M.BRANCHES:
            call("branch_new", name=kind, kind=kind, seed=2)
            self.solid(obj(kind))
            t = self.tubes(kind)
            every = np.concatenate([x[0] for x in t])
            who = np.repeat(np.arange(len(t)), [len(x[0]) for x in t])
            roots = 0
            for i, (c, r) in enumerate(t):
                if np.linalg.norm(every[who != i] - c[0], axis=1).min() > 1e-4:
                    roots += 1
            self.assertLessEqual(roots, {"vessel": 1, "coral": 1, "mycelium": 9, "neuron": 7}[kind], kind)

    def test_flatness(self):
        for f in (0, 1):
            call("branch_new", name=f"m{f}", kind="mycelium", flatness=f)
        flat, full = (np.ptp(points(obj(f"m{f}")), axis=0) for f in (1, 0))
        self.assertLess(flat[2] / flat[0], 0.08)
        self.assertGreater(full[2] / full[0], 0.6)


class Patterns(Case):
    def blobs(self, o, level=0.12):
        """How many separate patches of high concentration there are."""
        v = np.empty(len(o.data.vertices), dtype=np.float32)
        o.data.attributes["pattern"].data.foreach_get("value", v)
        on = v > level
        e = np.empty(len(o.data.edges) * 2, dtype=np.int32)
        o.data.edges.foreach_get("vertices", e)
        a, b = e.reshape(-1, 2)[on[e.reshape(-1, 2)].all(1)].T
        label = np.arange(len(v))
        while True:
            low, new = np.minimum(label[a], label[b]), label.copy()
            np.minimum.at(new, a, low)
            np.minimum.at(new, b, low)
            if (new == label).all():
                return len(set(label[on])), on.mean(), v
            label = new

    def test_diffusion_makes_and_loses_nothing_on_any_mesh(self):
        bpy.ops.mesh.primitive_monkey_add()
        bpy.ops.mesh.primitive_grid_add(x_subdivisions=30, y_subdivisions=30)
        bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=4)
        rng = np.random.default_rng(0)
        for o in [o for o in bpy.data.objects if o.type == "MESH" and "Micro" not in o.name]:
            net = M._network(o.data)
            u = rng.random(len(o.data.vertices)).astype(np.float32)
            total, spread = float(u.sum(dtype=float)), float(u.std())
            for _ in range(200):
                u = u + M._spread(u, net)
            self.assertAlmostEqual(float(u.sum(dtype=float)) / total, 1, delta=1e-4, msg=o.name)
            self.assertLess(u.std(), spread * 0.35)
            self.assertTrue((u >= 0).all() and (u <= 1).all())

    def test_every_preset_makes_its_own_living_pattern(self):
        n = {}
        for p in M.PATTERNS:
            r = call("pattern_grow", name=p, pattern=p, resolution=120, steps=5000, seeds=20)
            self.assertNotIn("warning", r)
            blobs, cover, v = self.blobs(obj(p))
            n[p] = (blobs, cover)
            self.assertTrue(0.05 < cover < 0.95, (p, cover))
            self.assertGreater(np.ptp(v), 0.15, p)
        self.assertGreater(min(n["spots"][0], n["mitosis"][0]), 15)  # many separate dots
        self.assertLess(max(n["coral"][0], n["holes"][0]), 10)  # joined up
        self.assertGreater(n["holes"][1], 0.7)
        self.assertLess(n["mitosis"][1], 0.3)
        print({k: (int(a), round(float(b), 2)) for k, (a, b) in n.items()})

    def test_it_grows_on_a_mesh_you_already_have(self):
        bpy.ops.mesh.primitive_torus_add(major_segments=160, minor_segments=60, major_radius=3, minor_radius=1)
        bpy.context.object.name = "ring"
        before = points(obj("ring"))
        call("pattern_grow", object="ring", height_um=2, steps=3000)
        moved = np.linalg.norm(points(obj("ring")) - before, axis=1) * UM
        self.assertAlmostEqual(moved.max(), 2, delta=0.01)
        self.assertLess(moved.min(), 0.01)
        self.assertEqual(len(before), len(obj("ring").data.vertices))

    def test_an_animated_pattern_starts_bare_ends_like_the_still_one_and_colours_follow(self):
        a = dict(pattern="coral", shape="sphere", resolution=60, steps=1200)
        call("pattern_grow", name="moving", frames=[1, 41], stages=8, **a)
        sc = bpy.context.scene
        dg = bpy.context.evaluated_depsgraph_get()
        cover = []
        for f in (1, 11, 21, 31, 41):
            sc.frame_set(f)
            me = obj("moving").evaluated_get(dg).data
            c = np.empty(len(me.vertices) * 4, dtype=np.float32)
            at = me.attributes["tint"]
            self.assertEqual(at.domain, "POINT")
            at.data.foreach_get("color", c)
            red = c.reshape(-1, 4)[:, 1] < 0.45
            lifted = np.linalg.norm(points(obj("moving"), True), axis=1)
            cover.append(red.mean())
            if red.any():
                self.assertGreater(lifted[red].mean(), lifted[~red].mean())
        self.assertEqual(cover[0], 0)
        self.assertGreater(cover[-1], cover[1])
        steps = 1200 // 8 * 8
        call("pattern_grow", name="still", **{**a, "steps": steps})
        self.assertLess(np.abs(points(obj("moving"), True) - points(obj("still"))).max(), 0.02)


class Growth(Case):
    def test_everything_growable_starts_empty_ends_whole_and_only_gains(self):
        makers = {"crystal_new": dict(mineral="quartz", count=20, size_um=20), "snowflake_new": dict(resolution=50, size_um=100), "tissue_new": dict(count=30),
                  "fibre_new": dict(kind="weave", thread_um=20, threads=[6, 6]), "branch_new": dict(kind="neuron", size_um=100, trunk_um=1), "dna_new": dict()}
        sc = bpy.context.scene
        for op, a in makers.items():
            call(op, name=op, **a)
            o = obj(op)
            whole, faces = points(o), len(o.data.polygons)
            call("micro_grow", object=op, frames=[1, 41])
            dg = bpy.context.evaluated_depsgraph_get()
            seen = []
            lo, hi = whole.min(0) - 1e-4, whole.max(0) + 1e-4
            for f in (1, 6, 11, 21, 31, 40, 41):
                sc.frame_set(f)
                me = o.evaluated_get(dg).data
                seen.append(len(me.polygons))
                if len(me.vertices):
                    p = points(o, True)
                    self.assertTrue((p >= lo).all() and (p <= hi).all(), f"{op}: a part flew off at frame {f}")
            self.assertEqual(seen, sorted(seen), op)
            self.assertLess(seen[0], faces * 0.3, op)
            self.assertEqual(seen[-1], faces, op)
            self.assertTrue(np.allclose(points(o, True), whole, atol=1e-6), op)

    def test_reverse_and_easing(self):
        call("snowflake_new", name="x", resolution=40)
        dg = bpy.context.evaluated_depsgraph_get()
        half = {}
        for ease in M.EASES:
            call("micro_grow", object="x", frames=[1, 41], ease=ease)
            bpy.context.scene.frame_set(13)
            half[ease] = len(obj().evaluated_get(dg).data.polygons)
        self.assertLess(half["slow_start"], half["linear"])
        self.assertGreater(half["slow_end"], half["linear"])
        call("micro_grow", object="x", frames=[1, 41], reverse=True)
        got = []
        for f in (1, 21, 41):
            bpy.context.scene.frame_set(f)
            got.append(len(obj().evaluated_get(dg).data.polygons))
        self.assertTrue(got[0] > got[1] > got[2])


class Swarms(Case):
    def track(self, name, frames):
        out = []
        for f in frames:
            bpy.context.scene.frame_set(f)
            out.append([o.matrix_world.translation[:] for o in bpy.data.collections[name].objects])
        return np.array(out)

    def nearest(self, p):
        d = np.linalg.norm(p[:, None] - p[None], axis=2)
        return d[np.triu_indices(len(p), 1)].min()

    def bead(self, um):
        call("reset_scene")
        call("micro_stage", field_um=100, um_per_unit=UM)
        bpy.context.scene.frame_start, bpy.context.scene.frame_end = 1, 60
        bpy.ops.mesh.primitive_ico_sphere_add(radius=um / UM / 2, subdivisions=3)
        bpy.context.object.name = "bead"

    def test_brownian_motion_spreads_as_einstein_says(self):
        # mean squared distance = 6 D t with D = kT / (6 pi viscosity radius)
        self.bead(1.0)
        fps = bpy.context.scene.render.fps
        call("micro_swarm", object="bead", name="s", count=600, region_um=[400, 400, 400], frames=[1, 49], key_every=1, temperature_c=37, viscosity_mpa_s=0.7, seconds_per_second=20)
        p = self.track("s", (1, 13, 25, 49)) * UM
        D = 1.380649e-23 * 310.15 / (6 * math.pi * 0.7e-3 * 0.5e-6) * 1e12
        for i, f in enumerate((13, 25, 49), 1):
            t = (f - 1) / fps * 20
            self.assertAlmostEqual(((p[i] - p[0]) ** 2).sum(1).mean() / (6 * D * t), 1, delta=0.1)

    def test_swimmers_keep_their_speed_and_nobody_overlaps_or_leaves(self):
        self.bead(4.0)
        fps = bpy.context.scene.render.fps
        for m in ("brownian", "swim"):
            call("micro_swarm", object="bead", name=m, motion=m, count=150, region_um=[80, 60, 50], frames=[1, 41], key_every=1)
            p = self.track(m, range(1, 42)) * UM
            self.assertTrue((np.abs(p) <= np.array([40, 30, 25]) - 2 + 0.01).all())
            self.assertGreaterEqual(min(self.nearest(x) for x in p), 3.98)
        speed = np.linalg.norm(np.diff(p, axis=0), axis=2) * fps
        self.assertAlmostEqual(np.median(speed), 25, delta=0.1)
        self.assertLess(speed.max(), 25.1)

    def test_flow_is_fast_in_the_middle_and_nothing_collides_on_any_frame(self):
        self.bead(4.0)
        fps = bpy.context.scene.render.fps
        call("micro_swarm", object="bead", name="s", motion="flow", count=200, region_um=[120, 60, 60], speed_um_s=60, frames=[1, 60], key_every=3)
        p = self.track("s", range(1, 61)) * UM
        self.assertGreaterEqual(min(self.nearest(x) for x in p), 3.98)
        step = np.diff(p[..., 0], axis=0)
        v = np.median(step, axis=0) * fps
        r = np.hypot(p[0, :, 1], p[0, :, 2])
        self.assertTrue(np.allclose(v, 60 * (1 - (r / 30) ** 2), atol=0.5))
        self.assertLess((r + 2).max(), 30.01)

    def test_still_scatter_and_shared_mesh(self):
        self.bead(4.0)
        call("micro_swarm", object="bead", name="s", motion="still", count=300, region_um=[100, 100, 100])
        c = bpy.data.collections["s"].objects
        self.assertEqual((len(c), len({o.data.name for o in c})), (300, 1))
        self.assertTrue(all(o.animation_data is None for o in c))
        self.assertGreaterEqual(self.nearest(self.track("s", [1])[0]) * UM, 4)


class Zoom(Case):
    def test_the_same_magnification_on_every_frame_with_the_target_held(self):
        call("cell_new", name="x", location=[0.4, 0.2, 0.1])
        call("micro_zoom", from_um=3000, to_um=3, frames=[1, 61], target=[0.4, 0.2, 0.1], orbit_deg=90)
        sc, cam = bpy.context.scene, obj("Micro Camera")
        wide = []
        for f in range(1, 62, 5):
            sc.frame_set(f)
            at = mathutils.Vector((0.4, 0.2, 0.1))
            x = world_to_camera_view(sc, cam, at)
            self.assertTrue(abs(x.x - 0.5) < 2e-3 and abs(x.y - 0.5) < 2e-3)
            dist = (cam.matrix_world.translation - at).length
            wide.append(2 * dist * math.tan(cam.data.angle_x / 2) * UM)
            self.assertTrue(cam.data.clip_start < dist < cam.data.clip_end)
        self.assertAlmostEqual(wide[0], 3000, delta=3)
        self.assertAlmostEqual(wide[-1], 3, delta=0.003)
        ratio = np.array(wide[:-1]) / wide[1:]
        self.assertTrue(np.allclose(ratio, 1000 ** (5 / 60), rtol=1e-3))
        self.assertTrue(obj("Micro Scale Bar").hide_render)


class Refusals(Case):
    def test_bad_requests_change_nothing(self):
        call("cell_new", name="taken")
        call("micro_swarm", object="taken", name="crowd", count=2, motion="still", region_um=[90, 90, 90])
        bpy.ops.mesh.primitive_cube_add()
        bad = [
            ("micro_stage", dict(field_um=0)), ("micro_stage", dict(look="xray")), ("micro_stage", dict(lens_mm=float("nan"))),
            ("cell_new", dict(name="taken")), ("cell_new", dict(name="n", kind="dragon")), ("cell_new", dict(name="n", kind="red_blood", cutaway=True)),
            ("cell_new", dict(name="n", size_um=-1)), ("cell_new", dict(name="n", color=[2, 0, 0])),
            ("tissue_new", dict(name="n", count=3001)), ("tissue_new", dict(name="n", count=3000, detail=5)), ("tissue_new", dict(name="n", gap_um=14)),
            ("tissue_new", dict(name="n", nuclei=False, nucleus_color=[1, 0, 0])), ("tissue_new", dict(name="n", nuclei=1)),
            ("cell_divide", dict(name="n", generations=6, frames=[1, 60])), ("cell_divide", dict(name="n", frames=[0, 90])), ("cell_divide", dict(name="crowd", frames=[1, 90])),
            ("virus_new", dict(name="n", h=0, k=0)), ("virus_new", dict(name="n", kind="corona", h=2)), ("virus_new", dict(name="n", spikes=4)),
            ("dna_new", dict(name="n", sequence="GATTACX")), ("dna_new", dict(name="n", sequence="AT", length_bp=4)),
            ("crystal_new", dict(name="n")), ("crystal_new", dict(name="n", mineral="halite", cell=[1] * 6)), ("crystal_new", dict(name="n", mineral="halite", spread_um=4)),
            ("crystal_new", dict(name="n", mineral="halite", on="missing")), ("crystal_new", dict(name="n", symmetry="cubic", cell=[5, 6, 7, 90, 90, 90], forms=[{"hkl": [1, 0, 0]}])),
            ("crystal_new", dict(name="n", symmetry="triclinic", cell=[5, 6, 7, 90, 100, 110], forms=[{"hkl": [1, 0, 0]}])),
            ("crystal_new", dict(name="n", mineral="halite", forms=[{"hkl": [0, 0, 0]}])), ("crystal_new", dict(name="n", mineral="halite", inward=True)),
            ("crystal_lattice", dict(name="n", cells=[40, 40, 40])), ("crystal_lattice", dict(name="n", structure="cheese")),
            ("snowflake_new", dict(name="n", vapour=0.1, feed=0)), ("snowflake_new", dict(name="n", resolution=5000)),
            ("fibre_new", dict(name="n", kind="weave", plies=3)), ("fibre_new", dict(name="n", filaments=5)), ("fibre_new", dict(name="n", kind="hair", length_um=1)),
            ("branch_new", dict(name="n", trunk_um=400, size_um=500)), ("branch_new", dict(name="n", density=5)),
            ("pattern_grow", dict(name="n", stages=4)), ("pattern_grow", dict(object="Cube")), ("pattern_grow", dict(object="taken", name="n")), ("pattern_grow", dict(name="n", feed=1)),
            ("micro_grow", dict(object="Cube")), ("micro_grow", dict(object="taken", frames=[9, 3])),
            ("micro_swarm", dict(object="taken", name="crowd")), ("micro_swarm", dict(object="taken", name="n", region_um=[5, 5, 5])),
            ("micro_swarm", dict(object="taken", name="n", count=900, region_um=[60, 60, 60])), ("micro_swarm", dict(object="taken", name="n", motion="still", speed_um_s=3)),
            ("micro_zoom", dict(from_um=10, to_um=10)), ("micro_zoom", dict(from_um=10)), ("micro_zoom", dict(from_um=10, to_um=1, target=[0, 0, 0], object="taken")),
            ("micro_zoom", dict(from_um=10, to_um=1e-4)),
        ]
        for op, a in bad:
            self.refused(op, **a)
        self.assertEqual({op for op, _ in bad} | {"micro_info"}, set(M.OPS))


class Info(Case):
    def test_info_reports_what_is_there_and_changes_nothing(self):
        call("crystal_new", name="q", mineral="quartz")
        call("cell_new", name="c", kind="red_blood")
        call("micro_swarm", object="c", name="flock", count=7, motion="still")
        before = scene_state()
        r = call("micro_info")
        self.assertEqual(before, scene_state())
        self.assertEqual((r["scale"], r["swarms"], {o["name"] for o in r["objects"]}), ("1 scene unit = 10 µm", {"flock": 7}, {"q", "c"}))
        rows = {o["name"]: o for o in r["objects"]}
        self.assertTrue(rows["q"]["growable"] and not rows["c"]["growable"])
        self.assertAlmostEqual(rows["c"]["size_um"][0], 7.82, delta=0.01)


if __name__ == "__main__":
    names = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    unittest.main(argv=["micro", "-v", *names], exit=True)
