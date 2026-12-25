"""Blender-side proof for the people on foot of an editable world. First the solver and the figure alone, then whole worlds,
measured on the people Blender would draw at a frame, after modifiers: whether two of them or a car touch, whether the foot
that carries them stays where it is, and what is left of an artist's work after a change.

    "$BLENDER_PATH" -b --factory-startup --python-exit-code 1 --python tests/people.py -- [TestClass ...]
"""
# proof: in-blender
import itertools
import sys
import tempfile
import unittest
from pathlib import Path

import bpy
import numpy as np
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
from gpu_mcp_bridge import ops
from gpu_mcp_bridge import ops_editable as E
from gpu_mcp_bridge import ops_people
from gpu_mcp_bridge import people_build as B
from gpu_mcp_bridge import people_math as P
from gpu_mcp_bridge import people_steps as G
from gpu_mcp_bridge import shapes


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

    def test_a_path_too_short_to_walk_on_takes_nobody(self):
        for long in (0.9, 1.1, 1.3, 4):
            got = P.plan([way("stub", [0, 0], [long, 0])], seed=5, count=3, speed=1.35, seconds=120)
            self.assertEqual(got["n"], 0)
        got = P.plan([way("stub", [0, 0], [1, 0]), CROSS[0]], seed=5, count=3, speed=1.35, seconds=120)
        self.assertEqual((got["n"], set(got["on"])), (3, {"east"}))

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

    def test_a_short_path_is_not_empty_because_all_stand_at_its_ends(self):
        for seed in range(3):
            got = P.plan([way("short", [-20, 0], [20, 0], half=1.0, bend=3)], seed=seed, count=30, speed=1.3, seconds=120)
            self.assertGreaterEqual(got["n"], 7)
            fast = np.linalg.norm(np.roll(got["at"], -1, 1) - got["at"], axis=-1) * P.RATE
            self.assertLess((fast < 0.1).mean(), 0.35)

    def test_too_many_are_told(self):
        got = P.plan([way("short", [0, 0], [12, 0], half=0.7)], seed=1, count=60, speed=1.35, seconds=60)
        self.assertLess(got["n"], 60)
        self.assertTrue(got["why"])
        self.assertGreater(nearest(got["at"]), 2 * P.BODY)

    def test_nobody_walks_on_the_heels_of_another(self):
        """Two of 26 on a narrow path once went 0.85 m one behind the other, hand to back."""
        got = P.plan([way("narrow", [-25, 0], [25, 0], half=0.8), way("cross", [0, -25], [3, 25])], seed=5, count=40, speed=1.3, seconds=60)
        at = got["at"]
        v = (np.roll(at, -1, 1) - np.roll(at, 1, 1)) * P.RATE / 2
        fast = np.linalg.norm(v, axis=-1)
        near = np.inf
        for i, j in itertools.permutations(range(len(at)), 2):
            if got["group"][i] == got["group"][j]:
                continue
            go = v[i] / np.maximum(fast[i], 1e-9)[:, None]
            d = at[j] - at[i]
            ahead, aside = (d * go).sum(-1), np.abs(d[:, 0] * go[:, 1] - d[:, 1] * go[:, 0])
            near = min(near, ahead[(fast[i] > 0.7) & (aside < 0.4) & (ahead > 0)].min(initial=np.inf))
        self.assertGreater(got["n"], 12)
        self.assertGreater(near, 0.95)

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
                self.assertLess(still.max(), 0.004)  # in a quick step the weight goes from heel to ball between two kept moments

    def test_one_foot_is_always_down_and_both_when_they_stand(self):
        stood = 0
        for q, r in zip(self.at, self.all):
            self.assertTrue((r["down"][:-1] & r["down"][1:]).any(1).all())  # also between two moments that are kept
            fast = np.linalg.norm(np.roll(q, -1, 0) - q, axis=1) * P.RATE
            calm = np.array([fast[np.arange(i - 8, i + 9) % len(fast)].max() < 0.02 for i in range(len(fast))])
            k = np.flatnonzero(calm) * G.RATE // P.RATE
            stood += len(k)
            self.assertTrue(r["down"][k].all())
        self.assertGreater(stood, 100)

    def test_a_gap_between_two_planks_does_not_let_a_foot_down(self):
        planks = lambda xy: np.where(xy[:, 0] % 0.2 < 0.012, -0.9, 0.5)
        for q in self.at[:6]:
            r = G.steps(q, 120.0, floor=planks)
            for side in (0, 1):
                down = r["down"][:, side]
                low = np.minimum(*(G.sole(r, side, 1.0, w)[down, 2] for w in ("heel", "ball")))
                self.assertGreater(low.min(), 0.488)

    def test_a_short_halt_at_the_end_of_the_round_is_no_hop(self):
        got = P.plan([way("a", [-40, -27], [38, 20], half=0.75), way("b", [-4, -38], [-8, 38], half=1.5)], seed=3, count=29, speed=1.35, seconds=60)
        for i, q in enumerate(got["at"]):
            r = G.steps(q, 60.0, first=i % 2)
            self.assertTrue((r["down"][:-1] & r["down"][1:]).any(1).all(), i)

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

    def test_nobody_puts_a_foot_on_the_edge_of_a_kerb(self):
        """A kerb 17 cm high and 14 cm wide with a road behind it, straight across and aslant: every print lies on one side of it, whole."""
        crossed = 0
        for (i, (q, k)), slant in itertools.product(enumerate(zip(self.at, self.tall)), (0.0, 1.0)):
            def floor(xy):
                x = np.abs((xy[:, 0] - 14) * np.cos(slant) + xy[:, 1] * np.sin(slant)) - 3.2
                return np.where(x > 0.14, 0.0, np.where(x > 0, 0.17, 0.07))
            r = G.steps(q, 120.0, k, floor, first=i % 2)
            for side in (0, 1):
                w = r["way"][:, side]
                fwd = np.column_stack([np.cos(w), np.sin(w)])
                flat = r["down"][:, side] & (np.abs(r["pitch"][:, side]) < 0.02)
                ball = G.sole(r, side, k, "ball")[flat, :2]
                under = np.array([floor(ball + fwd[flat] * d * k) for d in (-0.2, -0.13, -0.06, 0.0, 0.07)])
                self.assertLess(np.ptp(under, axis=0).max(initial=0), 0.01)
                crossed += (np.diff(under[0]) != 0).sum()
                far = np.linalg.norm(G.hip(r, side, k) - r["ankle"][:, side], axis=1) / ((G.THIGH + G.SHIN) * k)
                self.assertLess(far.max(), 0.9995)
        self.assertGreater(crossed, 20)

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


def _leg_points():
    f = B._Figure()
    B._leg(f, 1)
    first = np.r_[0, np.cumsum([len(q) for q in f.faces])]
    loops, slot = np.array([i for q in f.faces for i in q]), np.concatenate(f.slot)
    return len(np.unique(np.concatenate([loops[a:b] for a, b, s in zip(first, first[1:], slot) if s == B.LEGS])))


LEG = _leg_points()
TMP = tempfile.TemporaryDirectory()
ops.WORKSPACE = str(Path(TMP.name).resolve())
call = lambda op, **a: ops.OPS[op](a)
WALK, LANE = {"id": "walk", "from": [-32, -3], "to": [32, 5], "kind": "trail", "width": 3}, {"id": "lane", "from": [4, -32], "to": [-4, 32], "kind": "trail", "width": 2.6}
LAND = {"seed": 4, "size": 72, "resolution": 257, "ground": {"relief": 1.2, "feature_size": 50}, "routes": [WALK, LANE]}
FOLK = {"id": "folk", "count": 9, "round": 60}
QUEUE = {"at": [14, -3], "to": [14, -12], "count": 4}


def fresh(**change):
    call("reset_scene")
    bpy.context.scene.render.fps = 24
    return call("world_apply", world="Vale", change={**LAND, **change})


def change(**c):
    return call("world_apply", world="Vale", change=c)


def state(name="folk"):
    return {r["id"]: r for r in call("world_state", world="Vale")["people"]}[name]


def drawn(frame, name="folk.ways"):
    """Everybody at a frame, as points and the triangles between them: {person: (points, triangles, which kind of surface)}."""
    bpy.context.scene.frame_set(int(frame), subframe=float(frame) % 1)
    me = E.entity("Vale", name).evaluated_get(bpy.context.evaluated_depsgraph_get()).to_mesh()
    me.calc_loop_triangles()
    co, who = np.empty(len(me.vertices) * 3), np.empty(len(me.vertices), np.int32)
    tri, mat = np.empty(len(me.loop_triangles) * 3, np.int32), np.empty(len(me.loop_triangles), np.int32)
    me.vertices.foreach_get("co", co)
    me.attributes["who"].data.foreach_get("value", who)
    me.loop_triangles.foreach_get("vertices", tri)
    me.loop_triangles.foreach_get("material_index", mat)
    co, tri, out = co.reshape(-1, 3), tri.reshape(-1, 3), {}
    for w in np.unique(who):
        k = np.flatnonzero(who == w)
        t = who[tri[:, 0]] == w
        out[int(w)] = (co[k], np.searchsorted(k, tri[t]), mat[t])
    return out


def touching(some, more=None):
    trees = lambda q: {k: (v[0].mean(0), BVHTree.FromPolygons(v[0].tolist(), v[1].tolist())) for k, v in q.items()}
    a = trees(some)
    b = a if more is None else trees(more)
    return [(i, j) for i, (m, s) in a.items() for j, (n, t) in b.items() if (more is not None or i < j) and np.linalg.norm(m - n) < 6 and s.overlap(t)]


def shoes(one):
    """The points of the left and the right shoe of somebody, by how they stand together."""
    co, tri, mat = one
    k = np.unique(tri[mat == B.SHOE])
    n = len(k) // 2
    return co[k[:n]], co[k[n:]]


def floor_tree():
    co, tri = [], []
    for o in bpy.data.objects:
        if str(o.get(E.TAG, "")).endswith((".surface", ".deck", "/ground")):
            v, t = shapes.tris(o)
            tri.append(np.asarray(t) + sum(len(c) for c in co))
            co.append(v)
    return BVHTree.FromPolygons(np.vstack(co).tolist(), np.vstack(tri).tolist())


def feet_hold(case, frames):
    """At every frame everybody has a point of a shoe on the ground that stays there, and no shoe is in the ground."""
    tree = floor_tree()
    for f in frames:
        a, b = drawn(f), drawn(f + 1)
        for k in a:
            best = np.inf
            for p, q in zip(shoes(a[k]), shoes(b[k])):
                low = np.flatnonzero(p[:, 2] < p[:, 2].min() + 0.07)
                high = np.array([p[i, 2] - tree.ray_cast((p[i, 0], p[i, 1], p[i, 2] + 0.6), (0, 0, -1))[0].z for i in low])
                case.assertGreater(high.min(), -0.03, (f, k))
                move = np.linalg.norm(q[low] - p[low], axis=1)[np.abs(high) < 0.025]
                best = min(best, move.min(initial=np.inf))
            case.assertLess(best, 0.004, (f, k))


class World(unittest.TestCase):
    """Two paths that cross, and a queue beside one of them."""

    @classmethod
    def setUpClass(cls):
        cls.made = fresh(people=[{**FOLK, "queue": QUEUE}])

    def test_the_numbers_are_told(self):
        got = state()
        self.assertEqual(got["asked"], 13)
        self.assertGreaterEqual(got["count"], 13)
        self.assertGreater(got["closest_m"], 0.55)
        self.assertEqual((got["never_move"], got["same_steps"], got["round_s"]), (0, 0, 60))

    def test_no_two_people_touch_in_the_whole_round(self):
        for f in range(1, 1441, 16):
            self.assertEqual(touching(drawn(f)), [], f)

    def test_the_foot_that_carries_stays_where_it_is(self):
        feet_hold(self, range(5, 1440, 61))

    def test_knees_bend_forward_only(self):
        """The trousers at the knee are ahead of the line from hip to ankle, seen the way the body goes."""
        bent, o = 0, E.entity("Vale", "folk.ways")
        faces = ops_people._read(o)["faces"]
        for f in range(1, 1441, 90):
            for who, (co, tri, mat) in drawn(f).items():
                way = faces[who, round(f / 1440 * (faces.shape[1] - 1)), :2]
                k = np.unique(tri[mat == B.LEGS])
                seat = len(k) - 2 * LEG
                for leg in (co[k[seat:seat + LEG]], co[k[seat + LEG:]]):
                    rings = leg.reshape(-1, 14, 3).mean(1)[2:]  # from where it hangs in the hip
                    line = rings[-1] - rings[0]
                    at = np.linalg.norm(rings - rings[0], axis=1)
                    j = int(np.abs(at - 0.47 * at[-1]).argmin())
                    off = rings[j] - rings[0] - line * ((rings[j] - rings[0]) @ line) / (line @ line)
                    self.assertGreater(off[:2] @ way, -0.02)
                    bent = max(bent, off[:2] @ way)
        self.assertGreater(bent, 0.08)

    def test_a_frame_opened_alone_is_the_same_and_the_round_closes(self):
        rows = {f: drawn(f) for f in range(300, 312)}
        for f in (307, 301):
            drawn(1000)
            for k, v in drawn(f).items():
                np.testing.assert_array_equal(v[0], rows[f][k][0])
        a, b = drawn(100), drawn(1540)
        for k in a:
            np.testing.assert_allclose(a[k][0], b[k][0], atol=5e-3)

    def test_they_do_not_all_look_alike(self):
        self.assertGreater(len({len(v[0]) for v in drawn(1).values()}), 3)  # hair, bags and phones
        self.assertGreater(np.ptp([np.ptp(v[0][:, 2]) for v in drawn(1).values()]), 0.08)


class Road(unittest.TestCase):
    """A trail across a road with cars."""

    @classmethod
    def setUpClass(cls):
        cls.made = fresh(routes=[{"id": "road", "from": [-33, 0], "to": [33, 2], "kind": "paved", "width": 6.5}, LANE], traffic=[{"id": "cars", "count": 5, "round": 60}], people=[FOLK])

    def test_nobody_is_run_over(self):
        got = state()
        self.assertGreater(got["count"], 4)
        crossed = set()
        for f in range(1, 1441, 8):
            folk, cars = drawn(f), {k: v for k, v in drawn(f, "cars.ways").items() if np.ptp(v[0], axis=0).max() > 0.5}
            self.assertEqual(touching(folk, cars), [], f)
            crossed |= {k for k, v in folk.items() if abs(v[0][:, 1].mean() - 1) < 1.5}
        self.assertGreaterEqual(len(crossed), 2)  # and they do cross

    def test_the_foot_that_carries_stays_also_on_the_road(self):
        feet_hold(self, range(5, 1440, 97))

    def test_they_do_not_walk_among_the_cars(self):
        with self.assertRaisesRegex(ops.OpError, "cars drive on road"):
            change(people=[{"id": "folk", "on": ["road"]}])

    def test_their_round_must_fit_that_of_the_cars(self):
        with self.assertRaisesRegex(ops.OpError, "multiple of 60"):
            change(people=[{"id": "folk", "round": 90}])


    def test_a_round_of_the_cars_with_half_seconds_fits_too(self):
        cars = {"id": "cars", "count": 5, "round": 60.5}
        fresh(routes=[{"id": "road", "from": [-33, 0], "to": [33, 2], "kind": "paved", "width": 6.5}, LANE], traffic=[cars], people=[{"id": "folk", "count": 9}])
        self.assertEqual(state()["round_s"], 121)
        with self.assertRaisesRegex(ops.OpError, "multiple of 60.5"):
            change(people=[{"id": "folk", "round": 120}])
        for f in range(1 + 121 * 24, 1 + 242 * 24, 24):  # their second round
            folk, driven = drawn(f), {k: v for k, v in drawn(f, "cars.ways").items() if np.ptp(v[0], axis=0).max() > 0.5}
            self.assertEqual(touching(folk, driven), [], f)

    def test_the_same_cars_are_not_planned_round_twice(self):
        """Cars read back from the scene are the cars that were made, so the walks round them are known already."""
        fresh(routes=[{"id": "road", "from": [-33, 0], "to": [33, 2], "kind": "paved", "width": 6.5}, LANE], traffic=[{"id": "cars", "count": 5, "round": 60}], people=[{"id": "folk", "count": 6}])
        known = set(E.MADE)
        change(light={"elevation": 25})
        self.assertEqual([k for k in set(E.MADE) - known if "asked" in E.MADE[k]], [])

    def test_a_change_of_light_later_leaves_who_waits_for_cars_alone(self):
        fresh(routes=[{"id": "road", "from": [-33, 0], "to": [33, 2], "kind": "paved", "width": 6.5}, LANE], traffic=[{"id": "cars", "count": 5, "round": 60.5}], people=[{"id": "folk", "count": 9}])
        E.MADE.clear()  # as after opening the file again
        got = call("world_plan", world="Vale", change={"light": {"elevation": 25}})
        self.assertNotIn("folk", str([got["create"], got["update"], got["remove"]]))
        self.assertNotIn("cars", str(got["update"]))
        self.assertEqual(got["conflicts"], [])

    def test_cars_changed_by_hand_are_looked_at_again(self):
        fresh(routes=[{"id": "road", "from": [-33, 0], "to": [33, 2], "kind": "paved", "width": 6.5}, LANE], traffic=[{"id": "cars", "count": 5, "round": 60}], people=[FOLK])
        PLANNED, real = [], ops_people._cars
        try:
            ops_people._cars = lambda *a: PLANNED.append(real(*a)) or PLANNED[-1]
            ask = {"world": "Vale", "change": {"people": [{"id": "folk", "count": 5}]}}
            call("world_plan", **ask)
            call("world_plan", **ask)
            table = E.entity("Vale", "cars.ways").data.attributes["drives"].data
            for v in table:
                v.vector[0] += 3
            call("world_plan", **ask)
        finally:
            ops_people._cars = real
        keys = [cars["key"] for cars, _, _ in PLANNED]
        self.assertEqual(keys[0], keys[1])
        self.assertNotEqual(keys[1], keys[2])

    def test_cars_that_stay_as_the_artist_made_them_are_the_ones_looked_out_for(self):
        """Another number of cars was asked for, the artist kept their own, and people crossed as if the new ones drove there."""
        fresh(routes=[{"id": "road", "from": [-33, 0], "to": [33, 2], "kind": "paved", "width": 6.5}, LANE], traffic=[{"id": "cars", "count": 5, "round": 60}], people=[FOLK])
        o = E.entity("Vale", "cars.ways")
        for v in o.data.vertices:
            v.co.y += 0.4
        o.data.update()
        mine, seen, real = ops_people._read_cars(o), [], ops_people._cars
        ask = {"world": "Vale", "change": {"traffic": [{"id": "cars", "count": 3}]}}
        try:
            ops_people._cars = lambda *a: seen.append(real(*a)) or seen[-1]
            call("world_plan", **ask, resolve={"cars.ways:shape": "keep"})
            call("world_plan", **ask, leave=["cars.ways"])
            call("world_plan", **ask, resolve={"cars.ways:shape": "take"})
        finally:
            ops_people._cars = real
        kept, left, new = (cars["tables"][0][1]["co"] for cars, _, _ in seen)
        np.testing.assert_array_equal(kept, mine["co"])
        np.testing.assert_array_equal(left, mine["co"])
        self.assertNotEqual(new.shape, mine["co"].shape)


class Bridge(unittest.TestCase):
    def test_feet_stand_on_the_bridge(self):
        fresh(routes=[WALK], streams=[{"id": "brook", "points": [[-12, 36], [-11, 0], [-12, -36]], "width": 5}], people=[{**FOLK, "count": 6}])
        self.assertTrue({r["id"]: r for r in call("world_state", world="Vale")["routes"]}["walk"]["bridges"])
        self.assertEqual(state()["count"], 6)
        feet_hold(self, range(5, 1440, 47))


class Friends(unittest.TestCase):
    """Everybody walks in twos and threes, on wide paths."""

    @classmethod
    def setUpClass(cls):
        fresh(routes=[{**WALK, "width": 5}, {**LANE, "width": 5}], people=[{**FOLK, "count": 26, "together": 1}])
        cls.got = ops_people._read(E.entity("Vale", "folk.ways"))

    def test_no_two_friends_step_in_time(self):
        self.assertGreater(state()["count"], 15)
        self.assertEqual(state()["same_steps"], 0)
        s = np.arange(480) / 480 * 2 * np.pi
        at = np.array([np.column_stack([20 * np.cos(s), (12 + 0.8 * k) * np.sin(s)]) for k in range(4)])  # four abreast on the same clock
        rows = ops_people._feet(at, [0, 0, 0, 0], ["walk"] * 4, {"walk": lambda xy: np.zeros(len(xy))}, 1.0, 60.0, 5)
        ahead = [ops_people._stride(np.diff(r["ankle"], axis=1)[:, 0], np.cos(r["yaw"]), np.sin(r["yaw"]), tall) for r, tall, *_more in rows]
        self.assertGreater(min(np.abs(ahead[i] - ahead[j]).max() for i in range(4) for j in range(i)), 0.05)

    def test_who_is_with_friends_leaves_the_phone_in_the_pocket(self):
        """One who held it out stood behind a friend and had the hand in the friend's backpack."""
        kin, mate = self.got["own"][:, 0, 0], np.abs(self.got["own"][..., 2]).max(1) > 0
        self.assertGreater(mate.sum(), 10)
        self.assertFalse((np.floor(kin * 11.9 % 1 * 4) == 1)[mate].any())


class Artist(unittest.TestCase):
    def test_a_moved_path_takes_the_people_along(self):
        fresh(routes=[WALK], people=[FOLK])
        change(routes=[{"id": "walk", "to": [30, 22]}])
        self.assertGreater(max(v[0][:, 1].max() for f in range(1, 1441, 160) for v in drawn(f).values()), 12)
        feet_hold(self, range(5, 1440, 283))

    def test_what_does_not_concern_them_leaves_them_alone(self):
        fresh(people=[FOLK])
        a = drawn(300)
        change(season="autumn")
        b = drawn(300)
        for k in a:
            np.testing.assert_array_equal(a[k][0], b[k][0])

    def test_a_change_of_light_later_asks_nothing_about_them(self):
        fresh(people=[FOLK])
        change(routes=[{"id": "walk", "from": [-32, 0], "to": [32, 8]}])
        for undone in (False, True):
            if undone:
                call("world_apply", world="Vale", undo=True, plan=call("world_plan", world="Vale", undo=True)["plan"])
            E.MADE.clear()  # as after opening the file again
            got = call("world_plan", world="Vale", change={"light": {"elevation": 25}})
            self.assertNotIn("folk", str([got["create"], got["update"], got["remove"]]))
            self.assertEqual(got["conflicts"], [])

    def test_a_figure_reshaped_by_hand_is_worn_by_all_and_kept(self):
        fresh(people=[FOLK])
        high = max(np.ptp(v[0][:, 2]) for v in drawn(300).values())
        me = E.entity("Vale", "folk.body").data
        for v in me.vertices:
            if v.co.z > 1.68:
                v.co.z += 0.3  # tall hats
        me.update()
        change(people=[{"id": "folk", "speed": 1.1}])
        self.assertGreater(max(np.ptp(v[0][:, 2]) for v in drawn(300).values()), high + 0.2)

    def test_a_way_bent_by_hand_is_kept(self):
        fresh(people=[FOLK])
        o = E.entity("Vale", "folk.ways")
        o.data.vertices[3].co.z += 0.5
        o.data.update()
        was = [np.array([v.vector[:] for v in o.data.attributes[k].data]) for k in ops_people.TABLE]
        ask = {"world": "Vale", "change": {"people": [{"id": "folk", "speed": 1.0}]}, "resolve": {"folk.ways:shape": "keep"}}
        call("world_apply", **ask, plan=call("world_plan", **ask)["plan"])
        me = E.entity("Vale", "folk.ways").data
        for x, k in zip(was, ops_people.TABLE):
            np.testing.assert_array_equal(x, np.array([v.vector[:] for v in me.attributes[k].data]))

    def test_two_lists_share_a_path_and_never_meet(self):
        fresh(routes=[WALK], people=[{**FOLK, "count": 5}, {"id": "kids", "count": 5, "height": 1.2, "round": 60}])
        self.assertEqual((state()["count"], state("kids")["count"]), (5, 5))
        for f in range(1, 1441, 24):
            self.assertEqual(touching(drawn(f), drawn(f, "kids.ways")), [], f)
        with self.assertRaisesRegex(ops.OpError, "same round"):
            change(people=[{"id": "kids", "round": 90}])

    def test_the_second_list_keeps_clear_of_ways_the_artist_moved(self):
        fresh(routes=[WALK], people=[{**FOLK, "count": 4}, {"id": "kids", "count": 4, "height": 1.2, "round": 60}])
        o = E.entity("Vale", "folk.ways")
        for v in o.data.vertices:
            v.co.y += 0.5
        o.data.update()
        mine, seen, real = ops_people._read(o)["co"][..., :2], [], ops_people._walk
        try:
            ops_people._walk = lambda *a: seen.append(a[-1]) or real(*a)
            call("world_plan", world="Vale", change={"people": [{"id": "kids", "count": 5}]})
            call("world_plan", world="Vale", change={"people": [{"id": "folk", "count": 3}, {"id": "kids", "count": 6}]}, resolve={"folk.ways:shape": "keep"})
        finally:
            ops_people._walk = real
        for taken in (t for t in seen if t is not None):
            self.assertEqual(len(taken), 4)
            step = np.linspace(0, taken.shape[1], mine.shape[1])[:-1:12].round().astype(int)
            self.assertLess(np.abs(taken[:, step] - mine[:, :-1:12]).max(), 0.12)
        self.assertEqual(len([t for t in seen if t is not None]), 2)

    def test_a_list_kept_as_the_artist_moved_it_still_gives_the_round(self):
        """Its new path had no room for anybody, so its round was forgotten, though its people walk on."""
        fresh(routes=[WALK, {"id": "stub", "from": [-20, 20], "to": [-18.7, 20], "width": 0.6}], people=[{**FOLK, "count": 4, "on": [WALK["id"]]}])
        o = E.entity("Vale", "folk.ways")
        for v in o.data.vertices:
            v.co.y += 0.5
        o.data.update()
        with self.assertRaisesRegex(ops.OpError, "same round"):
            call("world_plan", world="Vale", change={"people": [{"id": "folk", "on": ["stub"]}, {"id": "kids", "count": 2, "height": 1.2, "round": 90, "on": [WALK["id"]]}]}, resolve={"folk.ways:shape": "keep"})

    def test_who_has_no_room_is_told(self):
        got = fresh(people=[{**FOLK, "count": 80}])
        n = state()["count"]
        self.assertLess(n, 80)
        self.assertIn(f"{n} of 80", " ".join(got["notes"]))

    def test_a_queue_without_room_is_named_by_the_place_that_was_given(self):
        got = fresh(people=[{**FOLK, "queue": {"at": [25, 25], "to": [28, 25], "count": 30}}])
        self.assertIn("the queue at [25, 25] finds", " ".join(got["notes"]))

    def test_wrong_wishes_are_refused_in_words(self):
        fresh(people=[FOLK])
        for wish, word in (({"on": ["nowhere"]}, "no route"), ({"count": 0}, "nobody"), ({"queue": {"at": [500, 0], "to": [501, 0]}}, "outside the ground"), ({"queue": {"at": [1, 2]}}, "queue takes"), ({"height": 0}, "height"), ({"count": 150, "round": 600}, "too much")):
            with self.assertRaisesRegex(ops.OpError, word):
                change(people=[{"id": "folk", **wish}])

    def test_removed_people_leave_nothing(self):
        fresh(people=[FOLK])
        change(people=[{"id": "folk", "remove": True}])
        self.assertIsNone(E.entity("Vale", "folk.ways"))
        self.assertFalse([c.name for c in bpy.data.collections if "folk" in c.name])


def got_alike(got):
    """Pairs who are at the same place of the same step all the time."""
    s = got["steps"] % 1
    return sum(np.abs((s[i] - s[j] + 0.5) % 1 - 0.5).max() < 0.05 for i in range(len(s)) for j in range(i))


if __name__ == "__main__":
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    unittest.main(argv=["people", *argv], verbosity=2)
