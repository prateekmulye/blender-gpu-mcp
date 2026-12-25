"""People on foot in an editable world.

# proof: in-blender
"""

import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
from gpu_mcp_bridge import people_math as P


def way(ident, a, b, half=1.2, bend=0.0):
    t = np.linspace(0, 1, 121)[:, None]
    line = np.array(a, float) * (1 - t) + np.array(b, float) * t
    line[:, 1] += bend * np.sin(t[:, 0] * np.pi)
    return {"id": ident, "line": line, "half": half}


CROSS = [way("east", [-30, 0], [30, 0]), way("north", [0, -30], [4, 30], bend=2)]


def nearest(at):
    """How near two people ever come, middle to middle, looked at between the kept moments too."""
    fine = np.concatenate([at, (at + np.roll(at, -1, 1)) / 2], 1)
    d = np.linalg.norm(fine[:, None] - fine[None], axis=-1)
    d[np.arange(len(at)), np.arange(len(at))] = np.inf
    return d.min()


class Solve(unittest.TestCase):
    def test_two_crossing_paths_and_a_queue_never_touch_and_never_stick(self):
        got = P.plan(CROSS, seed=3, count=12, speed=1.35, seconds=120, queues=[{"at": [8, -6], "to": [8, -14], "way": "east", "count": 6}])
        self.assertEqual(got["n"] - got["queued"], 12)
        self.assertGreater(got["queued"], 6)
        self.assertGreater(nearest(got["at"]), 2 * P.BODY)
        self.assertAlmostEqual(got["near"], nearest(got["at"]), delta=0.02)
        for k in range(got["n"]):  # nobody is stuck: each comes far and is back where the round began
            self.assertGreater(np.linalg.norm(got["at"][k] - got["at"][k][:1], axis=-1).max(), 5)
            self.assertLess(np.linalg.norm(got["at"][k][0] - got["at"][k][-1]), 0.4)

    def test_nobody_jumps_or_runs(self):
        got = P.plan(CROSS, seed=5, count=20, speed=1.35, seconds=120)
        fast = np.linalg.norm(np.roll(got["at"], -1, 1) - got["at"], axis=-1) * P.RATE
        self.assertLess(fast.max(), 1.35 * 1.35)

    def test_they_stay_on_their_path(self):
        got = P.plan(CROSS, seed=5, count=20, speed=1.35, seconds=120)
        for k in range(got["n"]):
            line = next(w["line"] for w in CROSS if w["id"] == got["on"][k])
            d = np.linalg.norm(got["at"][k][:, None] - line[None], axis=-1).min(1)
            self.assertLess(d.max(), 1.2)

    def test_friends_walk_together(self):
        broad = [{**w, "half": 1.8} for w in CROSS]  # on a narrow one two pairs could not pass each other
        got = P.plan(broad, seed=2, count=20, speed=1.35, seconds=120, together=0.6)
        groups = [np.flatnonzero(got["group"] == g) for g in np.unique(got["group"])]
        pairs = [g for g in groups if len(g) > 1]
        self.assertGreater(len(pairs), 2)
        for g in pairs:
            d = np.linalg.norm(got["at"][g[0]] - got["at"][g[1]], axis=-1)
            self.assertLess(d.max(), 1.6)

    def test_a_queue_moves_up_one_by_one(self):
        got = P.plan(CROSS, seed=3, count=0, speed=1.35, seconds=120, queues=[{"at": [8, -6], "to": [8, -14], "way": "east", "count": 6}])
        d = np.linalg.norm(got["at"] - [8, -6], axis=-1)
        served = (d < 0.3).sum(0)
        self.assertEqual(served.max(), 1)  # never two at the front
        self.assertGreater((served == 1).mean(), 0.5)
        standing = (np.linalg.norm(np.roll(got["at"], -1, 1) - got["at"], axis=-1) * P.RATE < 0.05) & (np.abs(got["at"][..., 0] - 8) < 0.3)
        self.assertGreaterEqual(standing.sum(0).max(), 5)
        self.assertTrue(((d < 0.3).any(1)).all(), "everybody gets his turn")

    def test_they_wait_for_the_cars(self):
        t = np.arange(120 * P.RATE) / P.RATE
        cars = [np.stack([np.stack([np.full_like(t, 10.0), (t * 8 + 40 * k) % 160 - 80], -1), np.stack([0 * t, 0 * t + 1], -1)], 1) for k in range(3)]
        got = P.plan(CROSS[:1], seed=1, count=12, speed=1.35, seconds=120, cars=cars, car=(4.3, 2.0), kerbs={"east": [(37.0, 43.0)]})
        self.assertGreaterEqual(got["n"], 8)
        crossed = 0
        for q in got["at"]:
            crossed += (q[:, 0] > 13).any() and (q[:, 0] < 7).any()
            for c in cars:
                r = np.abs(q - c[:, 0])
                self.assertFalse(((r[:, 0] < 1.0 + P.BODY) & (r[:, 1] < 2.15 + P.BODY)).any())
        self.assertGreater(crossed, 1)

    def test_too_many_are_told(self):
        got = P.plan([way("short", [0, 0], [12, 0], half=0.7)], seed=1, count=60, speed=1.35, seconds=60)
        self.assertLess(got["n"], 60)
        self.assertTrue(got["why"])
        self.assertGreater(nearest(got["at"]), 2 * P.BODY)

    def test_the_same_request_gives_the_same_people_and_no_two_walk_alike(self):
        a, b = (P.plan(CROSS, seed=9, count=16, speed=1.35, seconds=120) for _ in range(2))
        np.testing.assert_array_equal(a["at"], b["at"])
        self.assertEqual(got_alike(a), 0)


def got_alike(got):
    """Pairs who are at the same place of the same step all the time."""
    s = got["steps"] % 1
    return sum(np.abs((s[i] - s[j] + 0.5) % 1 - 0.5).max() < 0.05 for i in range(len(s)) for j in range(i))


if __name__ == "__main__":
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    unittest.main(argv=["people", *argv], verbosity=2)
