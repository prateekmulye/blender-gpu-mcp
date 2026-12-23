"""Unit tests for the surface toolset's array math. Needs numpy only.

    python3 tests/surface_math.py
"""
# proof: in-blender
import importlib.util
import pathlib
import unittest

import numpy as np

path = pathlib.Path(__file__).resolve().parent.parent / "addon/gpu_mcp_bridge/surface_math.py"
spec = importlib.util.spec_from_file_location("surface_math", path)
sm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sm)
rng = np.random.default_rng(7)


def grain(n=256, r=2):
    a = sm.blur(rng.random((n, n, 3)).astype(np.float32), r)
    return np.clip((a - a.mean()) * 4 + 0.5, 0, 1)


class SurfaceMath(unittest.TestCase):
    def test_transfer_round_trip(self):
        x = np.linspace(0, 1, 1001, dtype=np.float32)
        self.assertLess(np.abs(sm.to_srgb(sm.to_linear(x)) - x).max(), 1e-4)

    def test_tile_removes_the_seam_and_keeps_contrast(self):
        img = grain() * np.linspace(0.4, 1, 256, dtype=np.float32)[None, :, None]
        out = sm.make_tileable(img, 0.25)
        self.assertGreater(sm.seam_ratio(img), 2)
        self.assertLess(sm.seam_ratio(out), 1.3)
        flat = grain()
        tiled = sm.make_tileable(flat, 0.25)
        k = tiled.shape[0] // 3
        self.assertGreater(tiled[:k].std() / flat.std(), 0.9)  # a plain cross-fade loses contrast in the faded band

    def test_flatten_light(self):
        img = np.full((128, 128, 3), 0.5, np.float32) * np.linspace(0.3, 1, 128, dtype=np.float32)[:, None, None]
        out = sm.flatten_light(img, 1.0)
        self.assertLess(out[32:96].std(), img[32:96].std() * 0.35)

    def test_normal_direction_and_slope(self):
        n = 64
        texel = 0.01
        x = np.arange(n) * texel
        h = np.tile(0.01 * np.sin(2 * np.pi * x / (n * texel)), (n, 1)).astype(np.float32)
        nm = sm.normal_from_height(h, texel) * 2 - 1
        slope = 0.01 * 2 * np.pi / (n * texel)
        self.assertAlmostEqual(float(-nm[0, 0, 0] / nm[0, 0, 2]), slope, delta=slope * 0.01)
        self.assertLess(np.abs(nm[..., 1]).max(), 1e-6)

    def test_shrink(self):
        m = np.zeros((40, 40), bool)
        m[10:30, 10:30] = True
        self.assertEqual(int(sm.shrink(m, 3).sum()), 14 * 14)
        self.assertEqual(int(sm.shrink(np.ones((20, 20), bool), 2).sum()), 16 * 16)

    def test_match_colors_recovers_exposure(self):
        base = rng.random((4000, 3)) * 0.4 + 0.1
        gains = np.array([[1.0, 1, 1], [1.5, 1.4, 1.2], [0.7, 0.8, 0.9]])
        w = np.zeros((3, 4000))
        w[0, :2400] = w[1, 1600:4000] = 1
        w[2, :800] = w[2, 3200:] = 1
        views = [base * g for g in gains]
        before = sm.disagreement(views, w)
        k = sm.match_colors(views, w)
        after = sm.disagreement([v * x for v, x in zip(views, k)], w)
        self.assertGreater(before, 0.05)
        self.assertLess(after, before * 0.05)

    def test_match_colors_holds_back_when_designs_differ(self):
        a, b = rng.random((4000, 3)) * 0.8 + 0.02, (rng.random((4000, 3)) * 0.8 + 0.02) * 0.3
        w = [np.ones(4000), np.ones(4000)]
        k = sm.match_colors([a, b], w)
        self.assertLess(np.abs(np.log(k)).max(), 0.3 * np.log(1 / 0.3))
        same = sm.match_colors([a, a * 0.5], w)
        self.assertTrue(np.allclose(same[1] / same[0], 2, rtol=0.01), same)

    def test_match_colors_without_overlap_changes_nothing(self):
        w = [np.array([1.0] * 50 + [0] * 50), np.array([0.0] * 50 + [1] * 50)]
        k = sm.match_colors([np.full((100, 3), 0.2), np.full((100, 3), 0.8)], w)
        self.assertTrue((k == 1).all())

    def test_two_band_blend_keeps_detail_of_misaligned_views(self):
        img = grain(256, 1)
        a, b = img, np.roll(img, 3, 1)
        ramp = np.tile(np.linspace(0.6, 0.8, 256, dtype=np.float32), (256, 1))
        wa, wb = ramp.ravel(), ramp[:, ::-1].ravel()
        lows = [sm.blur(v, 8).reshape(-1, 3) for v in (a, b)]
        highs = [v.reshape(-1, 3) - lo for v, lo in zip((a, b), lows)]
        out = sm.blend(lows, highs, [wa, wb], 6).reshape(256, 256, 3)
        plain = (a * ramp[..., None] + b * ramp[:, ::-1, None]) / (ramp + ramp[:, ::-1])[..., None]

        def detail(v):
            return float((v - sm.blur(v, 8)).std())
        self.assertGreater(detail(out), detail(a) * 0.9)
        self.assertLess(detail(plain), detail(a) * 0.85)

    def test_projection_and_occlusion(self):
        # A camera at z=4 looking down at a plate at z=0 with a smaller plate at z=1 above it.
        intr = {"fx": 200.0, "fy": 200.0, "cx": 64.0, "cy": 64.0}
        cv = np.array([[1, 0, 0, 0], [0, -1, 0, 0], [0, 0, -1, 4], [0, 0, 0, 1]], float)
        view = {"world_to_cv": cv, "intr": intr, "eye": np.array([0, 0, 4.0]), "radius": 1.5}
        depth = np.full((128, 128), 4.0, np.float32)
        depth[44:84, 44:84] = 3.0  # +-0.3 at z=1
        ok = sm.shrink(sm.solid(depth, 200, 1.5), 1)
        pts = np.array([[0, 0, 0], [0, 0, 1], [0.8, 0, 0], [0.8, 0, 0], [0, 0.8, 0]], float)
        nor = np.array([[0, 0, 1], [0, 0, 1], [0, 0, 1], [0, 0, -1], [0, 0, 1]], float)
        x, y, w = sm.view_weight(pts, nor, view, depth, ok, 80)
        self.assertEqual([bool(v) for v in w > 0], [False, True, True, False, True])
        self.assertAlmostEqual(float(x[2]), 64 + 200 * 0.8 / 4, places=4)
        self.assertAlmostEqual(float(y[4]), 64 + 200 * 0.8 / 4, places=4)  # +y is up, rows start at the bottom

    def test_overlap_share(self):
        quad = np.array([[[0, 0], [1, 0], [1, 1]], [[0, 0], [1, 1], [0, 1]]], np.float32) * 0.4
        self.assertEqual(sm.overlap_share(quad), 0)
        self.assertEqual(sm.overlap_share(np.concatenate([quad, quad + 0.5])), 0)
        self.assertEqual(sm.overlap_share(np.concatenate([quad, quad[:, ::-1]])), 1)
        half = sm.overlap_share(np.concatenate([quad, quad + np.array([0.2, 0], np.float32)]))
        self.assertAlmostEqual(half, 0.5, delta=0.05)

    def test_pad_islands(self):
        img = np.zeros((64, 64, 3), np.float32)
        mask = np.zeros((64, 64), bool)
        mask[20:40, 20:40] = True
        img[mask] = (0.2, 0.5, 0.9)
        out = sm.pad_islands(img, mask)
        self.assertLess(np.abs(out - np.array([0.2, 0.5, 0.9])).max(), 1e-5)

    def test_bilinear_centres(self):
        img = np.arange(12, dtype=np.float32).reshape(3, 4)
        self.assertEqual(float(sm.bilinear(img, np.array([2.5]), np.array([1.5]))[0]), 6.0)
        self.assertEqual(float(sm.bilinear(img, np.array([3.0]), np.array([1.5]))[0]), 6.5)


if __name__ == "__main__":
    unittest.main(argv=["surface_math"])  # Blender puts its own arguments in sys.argv
