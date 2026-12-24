"""Camera solves checked against a camera we know: right when the shot allows it, refused when it does not.

A solver can report a tiny error and be wrong: if the camera hardly travels, any depth fits.
Points in space are projected through a known camera, given the jitter of a real tracker and
handed to Blender as tracks, so the answer is known exactly and nothing has to be rendered.
Run with blender -b --factory-startup --python-exit-code 1 -P tests/camera_solve.py."""
# proof: in-blender
import math
import sys
import tempfile
import unittest
from pathlib import Path

import bpy
import mathutils
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
from gpu_mcp_bridge import ops, ops_track as track, track_quality

W, H, FRAMES = 480, 270, 24
F_PX = 35 / 36 * W
LENS = {"focal_mm": 35, "sensor_mm": 36}


def camera(k, travel, turn, zoom):
    """Where the camera is, how it is turned and its lens in pixels, k from 0 to 1 through the shot. Looks along +z."""
    a = math.radians(turn) * k
    r = np.array([[math.cos(a), 0, -math.sin(a)], [0, 1, 0], [math.sin(a), 0, math.cos(a)]])
    return np.array(travel) * k, r, F_PX * zoom ** k


def projected(seed=1, travel=(0, 0, 0), turn=0, zoom=1, jitter=0.1, points=60):
    rnd = np.random.default_rng(seed)
    z = rnd.uniform(4, 12, points)
    at = rnd.uniform(-0.45, 0.45, (points, 2)) * [W, H] / F_PX * z[:, None]
    world = np.column_stack([at, z])
    obs = np.zeros((FRAMES, points, 2))
    for i in range(FRAMES):
        eye, r, f = camera(i / (FRAMES - 1), travel, turn, zoom)
        c = (world - eye) @ r.T
        obs[i] = c[:, :2] / c[:, 2:] * f
    obs += rnd.normal(0, jitter, obs.shape)
    return obs, (np.abs(obs) < [W / 2, H / 2]).all(2)


class Solve(unittest.TestCase):
    def setUp(self):
        ops.op_reset_scene({})
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.ws = Path(folder.name).resolve()
        ops.WORKSPACE = str(self.ws)
        img = bpy.data.images.new("blank", W, H)
        img.file_format = "PNG"
        for i in range(1, FRAMES + 1):
            img.save(filepath=str(self.ws / f"f_{i:04d}.png"))
        bpy.data.images.remove(img)

    def clip(self, obs, seen):
        track.op_clip_load({"path": str(self.ws / "f_0001.png"), "name": "Shot"})
        c = bpy.data.movieclips["Shot"]
        for i in range(obs.shape[1]):
            frames = np.flatnonzero(seen[:, i])
            if not len(frames):
                continue
            t = c.tracking.tracks.new(name=f"T{i}", frame=int(frames[0]) + 1)
            for f in frames:
                t.markers.insert_frame(int(f) + 1, co=tuple(obs[f, i] / [W, H] + 0.5))
        return c

    def refused(self, c, words, **extra):
        before = c.tracking.camera.focal_length
        with self.assertRaises(ops.OpError) as e:
            track.op_solve_camera({"clip": "Shot", **LENS, **extra})
        self.assertIn(words, str(e.exception))
        self.assertFalse(track._group(c, None).reconstruction.is_valid)
        return str(e.exception), before

    def test_a_travelling_camera_is_found(self):
        travel = np.array([2.0, 0.2, 0.5])
        for seed in (1, 2, 3):
            with self.subTest(seed=seed):
                ops.op_reset_scene({})
                c = self.clip(*projected(seed, travel=travel, turn=6))
                got = track.op_solve_camera({"clip": "Shot", **LENS, "overlay": str(self.ws / f"tracks{seed}.png")})
                self.assertEqual(got["cameras"], FRAMES)
                self.assertLess(got["solve_error_px"], 0.5)
                rec = track._group(c, None).reconstruction
                path = np.array([rec.cameras.find_frame(frame=f).matrix.translation for f in range(1, FRAMES + 1)])
                real = np.array([camera(i / (FRAMES - 1), travel, 6, 1)[0] for i in range(FRAMES)])
                # Shape of the path, whatever its scale and direction: share of the way travelled on each frame, and how straight.
                way = np.linalg.norm(path - path[0], axis=1) / np.linalg.norm(path[-1] - path[0])
                want = np.linalg.norm(real, axis=1) / np.linalg.norm(real[-1])
                worst = float(np.abs(way - want).max())
                print(f"seed {seed}: {got['solve_error_px']} px, the path is off by at most {worst:.1%} of the travel")
                self.assertLess(worst, 0.03)
                img = bpy.data.images.load(str(self.ws / f"tracks{seed}.png"))
                px = np.array(img.pixels[:]).reshape(-1, 4)
                green = int(((px[:, 1] > 0.8) & (px[:, 0] < 0.3)).sum())
                self.assertGreater(green, 500)

    def test_shots_without_depth_are_refused(self):
        for name, shot in {"still": {}, "turning": {"turn": 8}, "zooming": {"zoom": 1.4}, "3 cm of travel": {"travel": (0.03, 0, 0)},
                           "10 cm forward": {"travel": (0, 0, 0.1)}, "still, shaky tracks": {"jitter": 0.6}}.items():
            with self.subTest(name):
                ops.op_reset_scene({})
                c = self.clip(*projected(**shot))
                said, before = self.refused(c, "too little parallax")
                print(f"{name}: {said[:150]}")
                self.assertEqual(c.tracking.camera.focal_length, before)

    def test_a_tripod_shot_solves_as_a_turn(self):
        c = self.clip(*projected(turn=8))
        got = track.op_solve_camera({"clip": "Shot", **LENS, "tripod": True})
        cams = track._group(c, None).reconstruction.cameras
        a, b = (cams.find_frame(frame=f).matrix.to_quaternion() for f in (1, FRAMES))
        turned = math.degrees(a.rotation_difference(b).angle)
        print(f"tripod: turned {turned:.2f} of 8 degrees, {got['cameras']} cameras")
        self.assertAlmostEqual(turned, 8, delta=0.2)
        self.assertEqual(got["cameras"], FRAMES)

    def test_a_solve_of_a_few_frames_is_refused(self):
        obs, seen = projected(travel=(2, 0, 0), points=80)
        seen[10:, :40] = False  # half the points are lost after frame 10, the rest only appear then
        seen[:10, 40:] = False
        c = self.clip(obs, seen)
        said, _ = self.refused(c, f"of {FRAMES} tracked frames could be solved", keyframes=[1, 10])
        print(said[:160])

    def test_the_limit_holds_for_every_kind_of_shot(self):
        def clear(**shot):
            obs, seen = projected(**shot)
            got = track_quality.measure(obs, seen, F_PX, (W, H))
            return got["parallax_px"] / got["least_px"]
        flat = [clear(seed=s, turn=t, zoom=z, jitter=j) for s in (1, 2) for t, z in ((0, 1), (12, 1), (5, 1.3)) for j in (0.1, 0.4)]
        deep = [clear(seed=s, travel=t, jitter=j) for s in (1, 2) for t in ((0.3, 0, 0), (0, 0, 2), (2, 0, 0)) for j in (0.1, 0.4)]
        print(f"no depth: at most {max(flat):.2f} of the limit; with depth: at least {min(deep):.2f} times it")
        self.assertLess(max(flat), 1)
        self.assertGreater(min(deep), 1)


if __name__ == "__main__":
    unittest.main(argv=["camera_solve"])
