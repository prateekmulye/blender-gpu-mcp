"""Checks addon/gpu_mcp_bridge/motion_math.py against answers worked out another way. Needs numpy, not Blender.

    python3 tests/motion_math.py
"""
import importlib.util
import pathlib
import unittest

import numpy as np

path = pathlib.Path(__file__).resolve().parents[1] / "addon/gpu_mcp_bridge/motion_math.py"
spec = importlib.util.spec_from_file_location("motion_math", path)
mm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mm)
rng = np.random.default_rng(7)
RATE = 22050


def turns(n):
    return mm.quat_to_mat(rng.normal(size=(n, 4)))


def vowel(f1, f2, f3=2600, pitch=120, seconds=0.5):
    """A buzz through five resonators: a vowel whose formants are known exactly."""
    n = int(RATE * seconds)
    phase = np.cumsum(np.full(n, pitch / RATE)) % 1
    x = np.where(phase < 0.4, 0.5 - 0.5 * np.cos(np.pi * phase / 0.4), np.where(phase < 0.56, np.cos(np.pi / 2 * (phase - 0.4) / 0.16), 0))
    x = np.diff(x, prepend=0)  # Rosenberg's 1971 pulse for the vocal folds
    for f, bw in ((f1, 70), (f2, 90), (f3, 130), (3500 * f3 / 2500, 200), (4500 * f3 / 2500, 250)):
        r = np.exp(-np.pi * bw / RATE)
        a1, a2 = 2 * r * np.cos(2 * np.pi * f / RATE), -r * r
        y = np.zeros(n)
        for i in range(n):
            y[i] = x[i] + a1 * y[i - 1] + a2 * y[i - 2] if i > 1 else x[i]
        x = y
    return x / np.abs(x).max()


class Rotations(unittest.TestCase):
    def test_quaternions_go_there_and_back(self):
        m = turns(500)
        np.testing.assert_allclose(mm.quat_to_mat(mm.mat_to_quat(m)), m, atol=1e-9)
        np.testing.assert_allclose(m @ np.swapaxes(m, 1, 2), np.broadcast_to(np.eye(3), m.shape), atol=1e-9)

    def test_align_points_one_way_at_the_other(self):
        u, v = rng.normal(size=(200, 3)), rng.normal(size=(200, 3))
        v[:3] = -u[:3]  # opposite directions have no single shortest turn; any is fine
        got = np.einsum("nij,nj->ni", mm.align(u, v), mm.unit(u))
        np.testing.assert_allclose(got, mm.unit(v), atol=1e-7)

    def test_slerp_moves_at_an_even_rate(self):
        a, b = turns(50), turns(50)
        whole = mm.rotation_angle(np.swapaxes(a, 1, 2) @ b)
        third = mm.rotation_angle(np.swapaxes(a, 1, 2) @ mm.slerp(a, b, np.full(50, 1 / 3)))
        np.testing.assert_allclose(third, whole / 3, atol=1e-5)

    def test_continuous_never_jumps(self):
        q = mm.mat_to_quat(mm.axis_angle([0, 0, 1], np.linspace(0, 12, 200)))
        self.assertLess(np.abs(np.diff(mm.continuous(q), axis=0)).max(), 0.05)


class Legs(unittest.TestCase):
    def test_leg_reaches_and_keeps_its_length(self):
        hip = rng.normal(size=(300, 3)) * 0.1 + [0, 0, 1]
        goal = hip + mm.unit(rng.normal(size=(300, 3)) - [0, 0, 2]) * rng.uniform(0.2, 0.84, (300, 1))
        knee, ankle, miss = mm.two_bone(hip, hip + [0, -0.1, -0.4], goal, 0.45, 0.4, np.array([0, -1.0, 0]))
        np.testing.assert_allclose(ankle, goal, atol=1e-9)
        np.testing.assert_allclose(np.linalg.norm(knee - hip, axis=1), 0.45, atol=1e-9)
        np.testing.assert_allclose(np.linalg.norm(ankle - knee, axis=1), 0.40, atol=1e-9)
        self.assertEqual(miss.max(), 0)

    def test_leg_says_how_far_short_it_falls(self):
        hip = np.array([[0, 0, 1.0]])
        _, _, miss = mm.two_bone(hip, hip - [0, 0, 0.4], np.array([[0, -1.0, 0.0]]), 0.45, 0.4, np.array([0, -1.0, 0]))
        self.assertAlmostEqual(miss[0], 2 ** 0.5 - 0.85, places=6)

    def test_planted_sole_does_not_move_or_sink(self):
        for name, st in mm.STYLES.items():
            stride, ankle, ball, up, heel = 1.2, 0.08, 0.14, 0.02, 0.05
            st = {**st, "lift_m": st["lift"] * 0.85}
            p = np.linspace(0, 1, 2001)[:-1]
            x, z, pitch, toe = mm.foot_path(p, stride, st, ankle, ball, up, heel)
            c, s = np.cos(pitch), np.sin(pitch)
            ball_x, ball_z = x + c * ball + s * (ankle - up), z + s * ball - c * (ankle - up)
            heel_x, heel_z = x - c * heel + s * ankle, z - s * heel - c * ankle
            stance = p <= st["duty"]
            rolled = stance & (p >= 0.16 * st["duty"])
            with self.subTest(style=name):
                self.assertLess(np.ptp(ball_x[rolled]), 1e-9)
                self.assertLess(np.abs(ball_z[rolled] - up).max(), 1e-9)
                self.assertLess(np.ptp(heel_x[stance & (pitch > 0)]), 1e-9)
                self.assertGreater(min(heel_z.min(), (ball_z - up).min()), -1e-6)
                self.assertLess(np.abs(np.diff(x)).max(), 0.01)  # and nothing jumps
                self.assertAlmostEqual(x[-1] - stride, x[0], places=2)

    def test_contacts_finds_known_steps(self):
        fps, t = 60, np.arange(240)
        ball = np.zeros((240, 3))
        plan = [(0, 80), (120, 180)]
        for f in t:  # still, then a hop forward, twice
            ball[f] = ball[f - 1] if f else 0
            up = not any(a <= f <= b for a, b in plan)
            ball[f, 1] += 0.02 * up
            ball[f, 2] = 0.12 if up else 0.02
        noisy = ball + rng.normal(size=ball.shape) * 0.0005
        got = mm.contacts(noisy, fps, 0.85)
        for (a, b), (x, y) in zip(plan, got, strict=True):
            self.assertLessEqual(max(abs(a - x), abs(b - y)), 2)

    def test_lock_offsets_hold_still_and_fade(self):
        ball = np.stack([np.linspace(0, 0.3, 60), np.zeros(60), np.zeros(60)], -1)
        off = mm.lock_offsets(ball, [[10, 25], [40, 50]], 4)
        held = ball + off
        self.assertLess(max(np.ptp(held[10:26, 0]), np.ptp(held[40:51, 0])), 1e-12)
        self.assertEqual(np.abs(off[31:35]).max(), 0)
        self.assertLess(np.abs(np.diff(off[:, 0])).max(), 0.04)

    def test_strides_match_people(self):
        # Walking at 1.4 m/s with hips at 0.92 m, adults take strides of about 1.3 to 1.5 m.
        self.assertTrue(1.2 < mm.natural_stride(1.4, 0.92) < 1.55)
        self.assertFalse(mm.is_run(1.6, 0.92))
        self.assertTrue(mm.is_run(2.6, 0.92))


class Loops(unittest.TestCase):
    def test_finds_the_period(self):
        t = np.arange(150)
        feat = np.stack([np.sin(2 * np.pi * t / 37), np.cos(2 * np.pi * t / 37), np.sin(4 * np.pi * t / 37)] * 3, -1)
        feat[:, 0] += np.exp(-t / 10)  # a start-up that should be avoided
        a, b, off = mm.find_loop(feat, 20, 60)
        self.assertEqual(b - a, 37)
        self.assertGreater(a, 40)


class Speech(unittest.TestCase):
    def test_envelope_peaks_at_the_known_resonances(self):
        for f1, f2 in ((730, 1250), (300, 2250)):
            x = mm.resample(vowel(f1, f2), RATE, 11025)
            e = mm.envelope(x[2000:2330], 11025)
            peaks = [mm.BANDS[i] for i in range(1, len(e) - 1) if e[i] > e[i - 1] and e[i] >= e[i + 1]]
            for f in (f1, f2):
                self.assertLess(min(abs(p - f) / f for p in peaks), 0.13, (f, peaks))

    def test_vowels_get_their_own_mouth_shape(self):
        for size in (1.0, 1.17):  # a longer and a shorter vocal tract, each saying every vowel
            rest = np.zeros(4000)
            said = [np.concatenate([vowel(a * size, b * size, c * size, 120 * size ** 3), rest]) for _, a, b, c in mm.HEARD]
            loud, w = mm.speech(np.concatenate([rest] + said), RATE)
            wrong = []
            for i, (v, *f) in enumerate(mm.HEARD):
                mid = int((4000 + i * len(said[0]) + RATE * 0.25) / RATE * 100)
                got = {k: float(w[k][mid - 8:mid + 8].mean()) for k in mm.VOWELS}
                if max(got, key=got.get) != v:
                    wrong.append((v, f, got))
            # the "uh" of "cup" (640, 1190) sits in the middle of the others and may go either way
            self.assertFalse([w for w in wrong if w[1][0] != 640], (size, wrong))

    def test_silence_hiss_and_closed_lips(self):
        a = vowel(730, 1090, 2440, seconds=0.3)
        gap = np.zeros(int(RATE * 0.08))
        hiss = np.diff(rng.normal(size=int(RATE * 0.25)), prepend=0) * 0.3
        rest = np.zeros(int(RATE * 0.4))
        tail = [vowel(*f, seconds=0.3) for _, *f in mm.HEARD[:7:3]]  # one vowel alone can't tell a voice's size
        x = np.concatenate([rest, a, gap, a, hiss, rest] + tail)
        loud, w = mm.speech(x, RATE)
        at = lambda s, k: float(w[k][int(s * 100) - 1:int(s * 100) + 2].mean())
        self.assertGreater(at(0.2, "sil"), 0.95)
        self.assertGreater(at(0.4 + 0.15, "aa"), 0.7)
        self.assertGreater(at(0.4 + 0.3 + 0.04, "PP"), 0.9)
        self.assertGreater(at(1.08 + 0.12, "SS"), 0.7)
        self.assertGreater(at(1.6, "sil"), 0.95)
        self.assertLess(at(0.74, "aa") + at(1.6, "aa"), 0.05)

    def test_silent_input(self):
        loud, w = mm.speech(np.zeros(RATE), RATE)
        self.assertEqual(loud.max(), 0)
        self.assertEqual(w["sil"].min(), 1)

    def test_thinned_keys_stay_close(self):
        t = np.arange(400.0)
        v = 0.5 + 0.5 * np.sin(t / 9)
        k = mm.thin(t, v, 0.01)
        self.assertLess(len(k), 150)
        self.assertLessEqual(np.abs(np.interp(t, t[k], v[k]) - v).max(), 0.01 + 1e-12)


if __name__ == "__main__":
    unittest.main()
