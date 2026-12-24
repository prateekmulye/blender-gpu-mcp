"""Checks addon/gpu_mcp_bridge/crowd_math.py against answers worked out another way:
brute force over all pairs, a dense search over velocities, and geometry done by hand.
Run with blender -b --factory-startup --python-exit-code 1 -P tests/crowd_math.py."""
# proof: in-blender
import importlib.util
import math
import pathlib
import sys
import unittest

import bpy  # noqa: F401  mathutils only exists once Blender does
import numpy as np

path = pathlib.Path(__file__).resolve().parents[1] / "addon/gpu_mcp_bridge/crowd_math.py"
spec = importlib.util.spec_from_file_location("crowd_math", path)
cm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cm)
rng = np.random.default_rng(11)
DT = 1 / 24


def gaps(P, r):
    """Every pair, the slow way."""
    d = np.linalg.norm(P[:, None] - P[None], axis=-1) - r[:, None] - r[None]
    return d[~np.eye(len(P), dtype=bool)]


def group(rows, goals, r, near=1.0, ways=None, repeat=False):
    n = len(rows)
    q = np.arange(n) + 0.5
    slots = 2.6 * r * np.sqrt(q)[:, None] * np.stack([np.cos(q * 2.4), np.sin(q * 2.4)], -1)
    return {"rows": np.array(rows), "goals": [np.array(g, float) for g in goals], "slots": slots, "ways": ways or [None] * len(goals), "repeat": repeat, "near": near, "yaw": 0.0}


class Neighbours(unittest.TestCase):
    def test_nearest_others_match_a_full_search(self):
        for dim in (2, 3):
            P = rng.uniform(-5, 5, (120, dim))
            who, live = cm.neighbours(P, 7, 2.0)
            d = np.linalg.norm(P[:, None] - P[None], axis=-1)
            np.fill_diagonal(d, np.inf)
            np.testing.assert_allclose(np.linalg.norm(P[:, None] - P[who], axis=-1), np.sort(d, 1)[:, :7], atol=1e-5)
            np.testing.assert_array_equal(live, np.sort(d, 1)[:, :7] < 2.0)

    def test_tightest_gap_matches_all_pairs(self):
        P, r = rng.uniform(-6, 6, (150, 2)), np.full(150, 0.3)
        self.assertAlmostEqual(cm.tightest(P, r), gaps(P, r).min(), 5)
        self.assertEqual(cm.tightest(P[:1], r[:1]), np.inf)

    def test_pushing_apart_ends_overlap_even_from_the_same_spot(self):
        P, r = np.concatenate([rng.uniform(-1, 1, (30, 2)), np.zeros((2, 2))]), np.full(32, 0.15)
        for _ in range(40):
            who, live = cm.neighbours(P, 10, 1.0)
            P = cm.push_apart(P, r, who, live, 10)
        self.assertGreater(gaps(P, r).min(), -1e-3)


class Avoidance(unittest.TestCase):
    def test_velocity_is_the_closest_allowed_one(self):
        """Against a dense search over every velocity the agent could take."""
        a, s = np.meshgrid(np.linspace(0, 2 * np.pi, 361), np.linspace(0, 1, 101))
        checked = 0
        for _ in range(60):
            ang = rng.uniform(0, 2 * np.pi, (1, 5))
            D, Q = np.stack([np.cos(ang), np.sin(ang)], -1), rng.uniform(-0.8, 0.8, (1, 5, 2))
            top, want = np.array([1.5]), rng.uniform(-1.5, 1.5, (1, 2))
            v, fail = cm._best(D, Q, top, want)
            all_v = np.stack([1.5 * s * np.cos(a), 1.5 * s * np.sin(a)], -1).reshape(-1, 2)
            ok = np.all(cm.cross(D[0], Q[0] - all_v[:, None]) <= 1e-9, 1)
            if fail[0] < 5:
                self.assertLess(ok.sum(), 40)  # nothing, or a sliver between samples
                continue
            checked += 1
            self.assertTrue(np.all(cm.cross(D[0], Q[0] - v) <= 1e-6))
            self.assertLessEqual(np.linalg.norm(v), 1.5 + 1e-6)
            if ok.any():
                self.assertLess(np.linalg.norm(v[0] - want[0]), np.linalg.norm(all_v[ok] - want[0], axis=-1).min() + 1e-6)
        self.assertGreater(checked, 20)

    def test_two_walkers_head_on_pass_without_touching(self):
        P, r = np.array([[-5.0, 0], [5.0, 0]]), np.full(2, 0.3)
        out, _ = cm.walk(P, r, np.full(2, 1.3), np.full(2, 1.6), [group([0], [(5, 0)], 0.3), group([1], [(-5, 0)], 0.3)], 300, DT)
        self.assertGreater(min(gaps(p, r).min() for p in out), 0)
        self.assertLess(np.abs(out[-1] - [[5, 0], [-5, 0]]).max(), 0.6)
        self.assertLess(np.abs(out[..., 1]).max(), 1.5)  # a side step, not a detour

    def test_forty_swap_places_across_a_circle(self):
        """The classic test: everyone wants to cross the same middle."""
        n, r = 40, np.full(40, 0.3)
        a = np.arange(n) / n * 2 * np.pi
        P = 9 * np.stack([np.cos(a), np.sin(a)], -1)
        for seed in range(5):  # half of these ended in a ring that stood still for good before people learned to step back
            out, _ = cm.walk(P, r, np.full(n, 1.3), np.full(n, 1.8), [group([i], [-P[i]], 0.3) for i in range(n)], 900, DT, seed=seed)
            self.assertGreater(min(gaps(p, r).min() for p in out), 0)
            self.assertLess(np.linalg.norm(out[-1] + P, axis=-1).max(), 1.0, seed)

    def test_nobody_picks_up_speed_faster_than_legs_can(self):
        """People take about two steps to reach their pace; a frightened animal is quicker."""
        P, r = np.stack([np.arange(6) * 3.0, np.zeros(6)], -1), np.full(6, 0.3)
        far = [group([i], [(3.0 * i, 60)], 0.3) for i in range(6)]
        speed = lambda out: np.linalg.norm(np.diff(out, axis=0), axis=-1) / DT
        calm = speed(cm.walk(P, r, np.full(6, 1.3), np.full(6, 5.0), far, 96, DT)[0])
        self.assertLess(np.diff(calm, axis=0).max() / DT, 1.05)
        self.assertTrue(np.all((calm[12] < 0.65) & (calm[40] > 1.2)))
        wolf = np.zeros((96, 1, 2)) + [7.5, -2]
        fled = speed(cm.walk(P, r, np.full(6, 1.3), np.full(6, 5.0), far, 96, DT, threats=(wolf, [30.0]))[0])
        self.assertLess(np.diff(fled, axis=0).max() / DT, 6.3)
        self.assertGreater(fled[30].min(), 3)
        going = speed(cm.walk(P, r, np.full(6, 1.3), np.full(6, 5.0), far, 24, DT, under_way=True)[0])
        self.assertTrue(np.all(np.abs(going - 1.3) < 0.1))

    def test_nobody_enters_a_wall(self):
        r = np.full(30, 0.3)
        wall = np.array([[-1.0, -2], [1, -2], [1, 2], [-1, 2]])
        P = np.stack([np.repeat(np.arange(5) * 0.9 - 8, 6), np.tile(np.arange(6) * 0.9 - 2.2, 5)], -1)
        grid = cm.Grid((-14, -10), (14, 10), [wall], 0.34)
        way = grid.field(np.array([8.0, 0]))[1]
        out, _ = cm.walk(P, r, np.full(30, 1.3), np.full(30, 1.8), [group(range(30), [(8, 0)], 0.3, 2.5, [way])], 480, DT, [wall], grid)
        q = np.maximum(np.abs(out) - [1, 2], 0)  # distance to this box, by hand
        self.assertGreater((np.linalg.norm(q, axis=-1) - 0.3).min(), -1e-3)
        self.assertGreater(out[-1, :, 0].min(), 1.0)


class Ways(unittest.TestCase):
    def test_outline_is_the_convex_hull(self):
        P = rng.normal(size=(200, 2))
        H = cm.hull(P)
        a, b = H, np.roll(H, -1, 0)
        side = (b - a)[:, None, 0] * (P[None] - a[:, None])[..., 1] - (b - a)[:, None, 1] * (P[None] - a[:, None])[..., 0]
        self.assertGreater(side.min(), -1e-4)
        self.assertIsNone(cm.hull(np.array([[0, 0], [1, 1], [2, 2.0]])))

    def test_wall_distance_matches_a_box_by_hand(self):
        box = np.array([[-2.0, -1], [2, -1], [2, 1], [-2, 1]])
        P = rng.uniform(-5, 5, (400, 2))
        d, n = cm.wall_distance(P, box)
        q = np.abs(P) - [2, 1]
        np.testing.assert_allclose(d, np.linalg.norm(np.maximum(q, 0), axis=-1) + np.minimum(q.max(1), 0), atol=1e-9)
        out = d > 0.01
        np.testing.assert_allclose(cm.wall_distance(P[out] - n[out] * d[out, None], box)[0], 0, atol=1e-6)

    def test_way_around_a_wall_is_the_shortest(self):
        """A straight wall: the shortest way bends once at its end."""
        wall = np.array([[-0.2, -6.0], [0.2, -6], [0.2, 3], [-0.2, 3]])
        grid = cm.Grid((-10, -10), (10, 10), [wall], 0.3)
        T, _ = grid.field(np.array([5.0, 0]))
        for start in ((-5.0, 0.0), (-5.0, 2.0), (-3.0, -1.0)):
            got = T[grid.at(np.array([start]))][0]
            corner = [math.dist(start, (-0.5, 3.0)) + 1.0 + math.dist((0.5, 3.0), (5, 0)), math.dist(start, (-0.5, -6.0)) + 1.0 + math.dist((0.5, -6), (5, 0))]
            self.assertAlmostEqual(got / min(corner), 1, delta=0.08)
        self.assertAlmostEqual(T[grid.at(np.array([[8.0, 4.0]]))][0] / 5, 1, delta=0.08)

    def test_a_closed_room_cannot_be_reached(self):
        ring = [np.array(b, float) for b in ([[-3, -3], [3, -3], [3, -2.5], [-3, -2.5]], [[-3, 2.5], [3, 2.5], [3, 3], [-3, 3]], [[-3, -3], [-2.5, -3], [-2.5, 3], [-3, 3]], [[2.5, -3], [3, -3], [3, 3], [2.5, 3]])]
        grid = cm.Grid((-8, -8), (8, 8), ring, 0.3)
        T, _ = grid.field(np.array([0.0, 0]))
        self.assertTrue(np.isinf(T[grid.at(np.array([[6.0, 6.0]]))][0]))
        self.assertTrue(np.isfinite(T[grid.at(np.array([[1.5, 1.5]]))][0]))


class Paths(unittest.TestCase):
    def test_settling_separates_without_moving_the_rest(self):
        X = np.array([[[0, 0], [0.4, 0], [5, 5]]], float).repeat(3, 0)
        out = cm.settle(X.copy(), np.full(3, 0.3))
        self.assertGreater(min(gaps(p, np.full(3, 0.3)).min() for p in out), 0)
        np.testing.assert_array_equal(out[:, 2], X[:, 2])

    def test_smoothing_keeps_ends_and_straight_lines(self):
        line = np.linspace([0.0, 1], [4, 9], 50)[:, None]
        np.testing.assert_allclose(cm.smooth_time(line, 3), line, atol=1e-9)
        X = np.cumsum(rng.normal(size=(60, 4, 2)), 0)
        np.testing.assert_allclose(cm.smooth_time(X, 3)[[0, -1]], X[[0, -1]], atol=1e-9)

    def test_nobody_spins_faster_than_the_limit(self):
        P = np.array([[[0.05 * min(f, 60), 0.05 * max(0, f - 60)]] for f in range(120)])
        yaw = cm.headings(P, DT, 0.2, 0.1, 2.0, np.array([np.nan]))
        self.assertLessEqual(np.abs(np.diff(yaw[:, 0])).max(), 2.0 * DT + 1e-9)
        self.assertAlmostEqual(yaw[0, 0], 0, 3)
        self.assertAlmostEqual(yaw[-1, 0], math.pi / 2, 3)


class Flight(unittest.TestCase):
    def test_box_distance_matches_the_turned_box_by_hand(self):
        a = 0.7
        A = np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]])
        P = rng.uniform(-5, 5, (300, 3))
        d, _ = next(cm.Boxes([(np.array([1.0, 0, 0]), A, np.array([2.0, 1, 3]))]).near(P, np.zeros(300)))
        q = np.abs((P - [1, 0, 0]) @ A) - [2, 1, 3]
        np.testing.assert_allclose(d, np.linalg.norm(np.maximum(q, 0), axis=-1) + np.minimum(q.max(1), 0), atol=1e-9)

    def test_flock_flies_together_keeps_apart_and_misses_a_tower(self):
        n = 150
        r = np.full(n, 0.35)
        P = rng.normal(size=(n, 3))
        P = P / np.linalg.norm(P, axis=1, keepdims=True) * 8 * rng.uniform(0, 1, (n, 1)) ** (1 / 3) + [-40, 0, 0]
        tower = [(np.zeros(3), np.eye(3), np.array([3.0, 3, 30]))]
        g = {"rows": np.arange(n), "goals": [np.array([60.0, 0, 0])], "slots": None, "ways": [None], "repeat": False, "near": 11.0, "yaw": 0.0}
        out, _ = cm.fly(P, r, np.full(n, 9.0), [g], 220, DT, cm.Boxes(tower))
        self.assertGreater(min(gaps(p, r).min() for p in out[1:]), -0.02)
        q = np.maximum(np.abs(out) - [3, 3, 30], 0)
        self.assertGreater((np.linalg.norm(q, axis=-1) - 0.35).min(), -1e-3)
        V = np.diff(out, axis=0)
        heading = V / np.linalg.norm(V, axis=-1, keepdims=True)
        self.assertGreater(np.linalg.norm(heading[60].mean(0)), 0.9)  # order: 1 is all the same way
        self.assertGreater(out[-1, :, 0].mean(), 15)


class Steps(unittest.TestCase):
    def test_steps_cover_exactly_the_ground_walked(self):
        """However the pace changes, the cycles walked times their length is the way covered."""
        walk = {"speed": 1.2, "travel": 1.4, "seconds": 1.17, "drive": "travel", "style": "walk"}
        moved = np.abs(np.sin(np.arange(400) / 40))[:, None].repeat(5, 1) * 0.05
        moved[0] = 0
        size = np.linspace(0.8, 1.2, 5)
        clip, phase = cm.play([walk], 64, moved, DT, size, {}, [], np.random.default_rng(1))
        turned = np.sum(np.diff(phase, axis=0) % 1.0, 0)
        np.testing.assert_allclose(turned * 1.4 * size, moved[1:].sum(0), rtol=1e-9)
        self.assertGreater(np.ptp(phase[0]), 0.3)

    def test_gait_changes_one_step_at_a_time(self):
        gaits = [{"speed": s, "travel": t, "seconds": 1, "drive": "time" if not s else "travel", "style": n} for s, t, n in ((0, 0, "idle"), (1.3, 1.4, "walk"), (3, 2.2, "run"))]
        mixes = [[0, 1, 0.0, 0.2, 0], [1, 2, 0.1, 0.3, 0.3], [2, 1, 0.4, 0.6, 0.3]]
        pace = np.interp(np.arange(480), [0, 60, 90, 240, 280, 480], [0, 0, 3.2, 3.2, 0, 0])[:, None].repeat(12, 1)
        clip, _ = cm.play(gaits, 64, pace * DT, DT, np.ones(12), {}, mixes, np.random.default_rng(2))
        for i in range(12):
            seq = [int(c) for c, before in zip(clip[1:, i], clip[:-1, i]) if c != before]
            self.assertEqual(seq, [-1, 1, -2, 2, -3, 1, -1, 0], i)


if __name__ == "__main__":
    result = unittest.main(argv=["crowd_math"], exit=False).result
    if not result.wasSuccessful():
        sys.exit(1)
