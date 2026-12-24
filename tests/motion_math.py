"""Checks motion_math.py and motion_human.py in addon/gpu_mcp_bridge against answers worked out another way. Needs numpy, not Blender.

    python3 tests/motion_math.py
"""
# proof: in-blender
import importlib
import pathlib
import sys
import types
import unittest

import numpy as np

# the package without its __init__, which needs Blender
package = types.ModuleType("motion")
package.__path__ = [str(pathlib.Path(__file__).resolve().parents[1] / "addon/gpu_mcp_bridge")]
sys.modules["motion"] = package
mm, mh = (importlib.import_module(f"motion.{n}") for n in ("motion_math", "motion_human"))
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


class People(unittest.TestCase):
    def test_strides_match_people(self):
        # Walking at 1.4 m/s with hips at 0.92 m, adults take strides of about 1.3 to 1.5 m.
        self.assertTrue(1.2 < mh.stride_length(1.4, False) < 1.55)
        self.assertFalse(mh.is_run(1.6, 0.92))
        self.assertTrue(mh.is_run(2.6, 0.92))
        # runners at 3.8 m/s hold the ground for 0.201 to 0.204 s, at 5.4 m/s for 0.168 s (PMC8048400)
        for v, held in ((3.8, 0.203), (5.4, 0.168)):
            self.assertAlmostEqual(float(mh.stance_share(v, True) * mh.stride_length(v, True) / v), held, delta=0.01)

    def test_balance_solves_its_own_equation(self):
        n, dt = 400, 1 / 200
        for loop in (True, False):
            t = np.arange(n) * dt
            k = 10 + np.sin(2 * np.pi * t / 2)
            target = np.stack([0.1 * np.sin(2 * np.pi * t / 2), 0.05 * np.cos(4 * np.pi * t / 2)], -1)
            x = mh.ride(k, target, np.array([0.3, -0.2]), dt, loop)
            left = mh.second(x, dt, loop) - (k[:, None] * (x - target) + [0.3, -0.2])
            self.assertLess(np.abs(left[2:-2]).max(), 1e-6)
            self.assertLess(np.abs(x).max(), 0.3)  # and never falls over

    def test_flight_is_free_fall_and_pushes_carry_the_body(self):
        for share in (0.5, 0.7):
            z, force = mh.bounce(share, 0.36, 400)
            self.assertAlmostEqual(force.mean(), 1, places=2)
            a = mh.second(z, 0.36 / 400, True)
            self.assertLess(np.abs(a[int(400 * share) + 8:-8] + 9.81).max(), 0.3)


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
    unittest.main(argv=["motion_math"])  # Blender leaves its own arguments in sys.argv
