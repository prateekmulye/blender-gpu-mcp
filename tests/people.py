"""People on foot in an editable world.

# proof: in-blender
"""

import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
from gpu_mcp_bridge import people_build as B
from gpu_mcp_bridge import people_math as P
from gpu_mcp_bridge import people_steps as G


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


class Steps(unittest.TestCase):
    """Where the feet of a person are who goes a round."""

    @classmethod
    def setUpClass(cls):
        got = P.plan(CROSS, seed=3, count=10, speed=1.35, seconds=120, queues=[{"at": [8, -6], "to": [8, -14], "way": "east", "count": 5}])
        cls.hill = staticmethod(lambda xy: 0.08 * xy[:, 0] + 0.3 * np.sin(xy[:, 1] / 6))
        cls.tall = [1.0 + 0.05 * np.sin(k) for k in range(got["n"])]
        cls.at = got["at"]
        cls.all = [G.steps(q, 120.0, k, cls.hill, first=i % 2) for i, (q, k) in enumerate(zip(got["at"], cls.tall))]

    def test_a_foot_that_stands_stays_where_it_is(self):
        for r, k in zip(self.all, self.tall):
            for side in (0, 1):
                heel, ball = (G.sole(r, side, k, w) for w in ("heel", "ball"))
                down = r["down"][:, side]
                both = down[:-1] & down[1:]
                still = np.minimum(np.linalg.norm(np.diff(heel, axis=0), axis=1), np.linalg.norm(np.diff(ball, axis=0), axis=1))[both]
                self.assertLess(still.max(), 0.001)

    def test_one_foot_is_always_down_and_both_when_they_stand(self):
        for q, r in zip(self.at, self.all):
            self.assertTrue(r["down"].any(1).all())
            fast = np.linalg.norm(np.roll(q, -1, 0) - q, axis=1) * P.RATE
            calm = np.array([fast[np.arange(i - 8, i + 9) % len(fast)].max() < 0.02 for i in range(len(fast))])
            k = np.flatnonzero(calm) * G.RATE // P.RATE
            self.assertGreater(len(k), 0)
            self.assertTrue(r["down"][k].all())

    def test_legs_reach_their_feet_and_knees_never_snap_straight(self):
        for r, k in zip(self.all, self.tall):
            for side in (0, 1):
                far = np.linalg.norm(G.hip(r, side, k) - r["ankle"][:, side], axis=1) / ((G.THIGH + G.SHIN) * k)
                self.assertLess(far.max(), 0.9995)
                self.assertGreater(far.min(), 0.6)

    def test_feet_are_on_the_ground_or_above_it(self):
        for r, k in zip(self.all, self.tall):
            for side in (0, 1):
                for w in ("heel", "ball"):
                    p = G.sole(r, side, k, w)
                    self.assertGreater((p[:, 2] - self.hill(p[:, :2])).min(), -0.012)

    def test_toes_bend_and_never_go_into_the_ground(self):
        bent = 0
        for r, k in zip(self.all, self.tall):
            for side in (0, 1):
                ball, a = G.sole(r, side, k, "ball"), r["pitch"][:, side] + r["flex"][:, side]
                w = r["way"][:, side]
                tip = ball + 0.078 * k * np.column_stack([np.cos(w) * np.cos(a), np.sin(w) * np.cos(a), np.sin(a)])
                self.assertGreater((tip[:, 2] - self.hill(tip[:, :2])).min(), -0.012)
                bent = max(bent, r["flex"][:, side].max())
                self.assertGreaterEqual(r["flex"][:, side].min(), 0)
        self.assertTrue(0.5 < bent < 1.25, bent)

    def test_steps_are_as_long_and_as_quick_as_people_take_them(self):
        long, quick = [], []
        for r in self.all:
            for a, b in zip(r["lands"], r["lands"][1:]):
                far = np.hypot(*(np.array(b["at"][:2]) - a["at"][:2]))
                if a["side"] != b["side"] and far > 0.55 and b["t"] - a["t"] < 1:
                    long.append(far), quick.append(b["t"] - a["t"])
        self.assertGreater(len(long), 300)
        self.assertTrue(0.6 < np.median(long) < 0.8, np.median(long))
        self.assertTrue(0.45 < np.median(quick) < 0.62, np.median(quick))

    def test_nothing_jerks(self):
        for r, k in zip(self.all, self.tall):
            for side in (0, 1):
                self.assertLess(np.linalg.norm(np.diff(r["ankle"][:, side], axis=0), axis=1).max() * G.RATE, 6.0)
            self.assertLess(np.abs(np.diff(r["hips"])).max() * G.RATE, 0.75)
            self.assertLess(np.abs(np.diff(r["yaw"])).max() * G.RATE, 5.0)
            self.assertLess(np.abs(np.diff(r["pitch"], axis=0)).max() * G.RATE, 14.0)

    def test_the_round_closes(self):
        for r in self.all:
            np.testing.assert_allclose(r["ankle"][0], r["ankle"][-1], atol=1e-6)
            np.testing.assert_allclose(r["root"][0], r["root"][-1], atol=1e-6)
            turns = (r["yaw"][-1] - r["yaw"][0]) / (2 * np.pi)
            self.assertAlmostEqual(turns, round(turns), delta=1e-6)


class Figure(unittest.TestCase):
    """The one figure that everybody wears."""

    @classmethod
    def setUpClass(cls):
        cls.f = B.person()
        cls.co = cls.f["co"]

    def test_it_stands_on_the_ground_and_faces_the_right_way(self):
        plain = self.f["wear"][:, 0] == 0
        self.assertAlmostEqual(self.co[plain, 2].max(), 1.75, delta=0.01)
        self.assertAlmostEqual(self.co[:, 2].min(), 0.0, delta=0.002)
        foot = self.co[self.f["legs"][:, 2] > 0.5]
        self.assertLess(foot[:, 1].min(), -0.19)
        self.assertLess(foot[:, 1].max(), 0.09)

    def test_every_point_belongs_to_the_bones_beside_it(self):
        legs, arms, z = self.f["legs"], self.f["arms"], self.co[:, 2]
        total = legs.sum(1) + arms.sum(1)
        self.assertTrue(((total >= -1e-6) & (total <= 1 + 1e-6)).all())
        self.assertLess(z[legs[:, 1] > 0.5].max(), B.KNEE + 0.03)
        self.assertGreater(z[legs[:, 0] > 0.5].min(), B.KNEE - 0.03)
        self.assertLess(z[arms[:, 1] > 0.5].max(), B.ELBOW + 0.03)
        self.assertGreater(z[arms[:, 2] > 0.9].min(), 1.4)
        self.assertGreater(z[total < 1e-3].min(), 0.7)

    def test_its_skins_are_closed_and_face_out(self):
        f, first = self.f, np.r_[0, np.cumsum(self.f["sizes"])]
        edges = {}
        for a, b in zip(first, first[1:]):
            q = f["loops"][a:b].tolist()
            for u, v in zip(q, q[1:] + q[:1]):
                self.assertNotIn((u, v), edges)
                edges[u, v] = 1
        self.assertTrue(all((v, u) in edges for u, v in edges))
        self.assertLess((f["sizes"] - 2).sum(), 14000)
        self.assertTrue(np.isfinite(self.co).all())


def got_alike(got):
    """Pairs who are at the same place of the same step all the time."""
    s = got["steps"] % 1
    return sum(np.abs((s[i] - s[j] + 0.5) % 1 - 0.5).max() < 0.05 for i in range(len(s)) for j in range(i))


if __name__ == "__main__":
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    unittest.main(argv=["people", *argv], verbosity=2)
