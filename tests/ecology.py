"""Woods that change over the years, checked in Blender without a server.

    blender -b --factory-startup --python-exit-code 1 --python tests/ecology.py -- [TestCase]

What stands is read from the scene, not from what the tool says about it."""
# proof: in-blender

import sys
import tempfile
import time
import unittest
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
from gpu_mcp_bridge import ecology_math as Y
from gpu_mcp_bridge import ops
from gpu_mcp_bridge import ops_editable as E

TMP = tempfile.TemporaryDirectory()
ops.WORKSPACE = str(Path(TMP.name).resolve())
call = lambda op, **a: ops.OPS[op](a)
LAND = {"seed": 4, "size": 120, "resolution": 129, "ground": {"relief": 2.0, "feature_size": 50}, "streams": [{"id": "brook", "points": [[-30, 60], [-26, 0], [-30, -60]], "width": 4}],
        "layers": [{"id": "oaks", "kind": "oak", "density": 0.01, "spacing": 5}, {"id": "birches", "kind": "birch", "density": 0.03, "spacing": 3}, {"id": "shrubs", "kind": "bush", "density": 0.04, "spacing": 1.5}]}


def fresh(**wood):
    call("reset_scene")
    return call("world_apply", world="Vale", change={**LAND, **({"ecology": [{"id": "wood", **wood}]} if wood else {})})


def change(**c):
    return call("world_apply", world="Vale", change=c)


def year(n, **more):
    return change(ecology=[{"id": "wood", "year": n, **more}])


def stands(name):
    """{id: (x, y, size)} of a layer's plants as they are in the scene."""
    o = E.entity("Vale", name)
    me, n = o.data, len(o.data.vertices)
    co, ids, grow = np.empty(n * 3), np.empty(n, np.int32), np.empty(n)
    me.vertices.foreach_get("co", co)
    me.attributes["id"].data.foreach_get("value", ids)
    me.attributes["grow"].data.foreach_get("value", grow)
    return {i: (*p[:2], g) for i, p, g in zip(ids.tolist(), co.reshape(-1, 3).tolist(), grow.tolist())}


def told():
    return call("world_state", world="Vale")["ecology"][0]


def near(rows, at, r):
    return {k: v for k, v in rows.items() if np.hypot(v[0] - at[0], v[1] - at[1]) < r}


class Years(unittest.TestCase):
    def test_a_later_year_holds_the_same_trees_grown_older(self):
        fresh(year=30)
        was = stands("oaks")
        year(45)
        now = stands("oaks")
        same = [k for k in was if k in now and was[k][:2] == now[k][:2]]
        self.assertGreater(len(same), 0.6 * len(was))
        self.assertGreater(sum(now[k][2] > was[k][2] for k in same), 0.95 * len(same))

    def test_any_year_can_be_opened_first_and_going_back_gives_the_same_wood(self):
        fresh(year=25)
        first = {k: stands(k) for k in ("oaks", "birches", "shrubs")}
        year(80)
        self.assertNotEqual(stands("birches"), first["birches"])
        year(25)
        self.assertEqual({k: stands(k) for k in first}, first)

    def test_bare_land_fills_and_birches_come_before_oaks(self):
        fresh(year=0, start="bare")
        self.assertEqual([len(stands(k)) for k in ("oaks", "birches", "shrubs")], [0, 0, 0])
        year(40)
        early = len(stands("birches"))
        self.assertGreater(early, 100)
        rows = {r["year"]: r["stand"] for r in told()["years"]}
        half = {k: min(y for y, s in rows.items() if s[k] >= 0.5 * max(q[k] for q in rows.values())) for k in ("birches", "oaks")}
        self.assertLessEqual(half["birches"], 30, rows)
        self.assertGreater(early, 5 * len(stands("oaks")))

    def test_plants_keep_their_distance_in_every_year(self):
        fresh(year=0)
        for y in (0, 30, 90, 200):
            year(y)
            for name, gap in (("oaks", 5), ("birches", 3), ("shrubs", 1.5)):
                p = np.array([v[:2] for v in stands(name).values()])
                d = np.hypot(*(p[:, None] - p[None]).T) + np.eye(len(p)) * 99
                self.assertGreaterEqual(float(d.min()), gap * 0.999, (y, name))

    def test_no_tree_stands_in_the_water_and_the_count_is_what_stands(self):
        fresh(year=150)
        for x, y, _s in stands("birches").values():
            self.assertGreater(abs(x + 26 + 4 * (y / 60) ** 2), 1.5)  # the middle of the brook
        last = told()["years"][-1]
        self.assertEqual(last["stand"], {k: len(stands(k)) for k in ("oaks", "birches", "shrubs")})


class Remembered(unittest.TestCase):
    def test_a_plan_that_opened_a_new_year_can_be_applied(self):
        fresh(year=20)
        ask = {"world": "Vale", "change": {"ecology": [{"id": "wood", "year": 47}]}}
        call("world_apply", **ask, plan=call("world_plan", **ask)["plan"])
        self.assertEqual(told()["years"][-1]["year"], 47)

    def test_the_years_told_are_those_of_the_year_that_is_open(self):
        fresh(year=21)
        was = told()["years"]
        year(48)
        year(21)
        self.assertEqual(told()["years"], was)


class Clearing(unittest.TestCase):
    AT, R = [30, 10], 18

    def test_a_cleared_patch_is_bare_and_grows_back(self):
        fresh(year=30, clear=[{"year": 30, "at": self.AT, "radius": self.R}])
        self.assertEqual([len(near(stands(k), self.AT, self.R - 0.01)) for k in ("oaks", "birches", "shrubs")], [0, 0, 0])
        year(29)
        before = len(near(stands("birches"), self.AT, self.R))
        self.assertGreater(before, 8)
        year(70)
        self.assertGreater(len(near(stands("birches"), self.AT, self.R)), 0.6 * before)

    def test_far_from_the_clearing_nothing_changes(self):
        fresh(year=33)
        far = lambda: {k: {i: v for i, v in stands(k).items() if np.hypot(v[0] + 45, v[1] + 45) < 14} for k in ("oaks", "birches", "shrubs")}
        was = far()
        self.assertGreater(sum(map(len, was.values())), 15)
        year(33, clear=[{"year": 30, "at": [45, 45], "radius": 14}])
        self.assertEqual(far(), was)

    def test_never_more_than_the_most(self):
        fresh(year=60, most=300)
        rows = told()["years"]
        self.assertLessEqual(max(sum(r["stand"].values()) for r in rows[1:]), max(300, sum(rows[0]["stand"].values())))
        year(60, start="bare")
        self.assertLessEqual(max(sum(r["stand"].values()) for r in told()["years"]), 300)


class Yours(unittest.TestCase):
    def test_a_tree_moved_by_hand_stays_there_and_grows_on(self):
        fresh(year=20)
        year(45)
        left = set(stands("oaks"))
        year(20)
        o = E.entity("Vale", "oaks")
        ids = stands("oaks")
        for k in (min(set(ids) & left, key=lambda i: ids[i][2]), min(set(ids) - left, key=lambda i: ids[i][2])):
            with self.subTest(dies=k not in left):
                self._moved(o, k)
                year(20)

    def _moved(self, o, k):
        n = [i for i in range(len(o.data.vertices)) if o.data.attributes["id"].data[i].value == k][0]
        o.data.vertices[n].co.x += 2.5
        o.data.update()
        spot = stands("oaks")[k]
        year(45)
        now = stands("oaks")[k]  # whether or not the model would have let it die
        self.assertLess(np.hypot(now[0] - spot[0], now[1] - spot[1]), 1e-4)
        self.assertGreater(now[2], spot[2] * 1.05)

    def test_a_moved_tree_has_the_same_age_whatever_years_were_opened_between(self):
        got = []
        for between in ((), (45,), (45, 30, 50)):
            fresh(year=20, seeds=0)
            o, ids = E.entity("Vale", "oaks"), stands("oaks")
            k = min(ids, key=lambda i: ids[i][2])
            n = [i for i in range(len(o.data.vertices)) if o.data.attributes["id"].data[i].value == k][0]
            at = ids[k][:2]
            o.data.vertices[n].co.x += 2.5
            o.data.update()
            for y in (*between, 60):
                year(y, seeds=0, clear=[{"year": 25, "at": list(at), "radius": 0.5}])
            got.append(stands("oaks")[k][2])
        np.testing.assert_allclose(got, got[0], rtol=1e-5)

    def test_a_tree_taken_out_by_hand_does_not_come_back(self):
        import bmesh
        fresh(year=20)
        o = E.entity("Vale", "birches")
        k = sorted(stands("birches"))[:5]
        bm = bmesh.new()
        bm.from_mesh(o.data)
        tag = bm.verts.layers.int["id"]
        bmesh.ops.delete(bm, geom=[v for v in bm.verts if v[tag] in k], context="VERTS")
        bm.to_mesh(o.data)
        bm.free()
        for y in (30, 60):
            year(y)
            self.assertFalse(set(k) & set(stands("birches")))

    def test_undo_gives_the_wood_back(self):
        fresh(year=20)
        was = stands("birches")
        year(90)
        plan = call("world_plan", world="Vale", undo=True)["plan"]
        call("world_apply", world="Vale", undo=True, plan=plan)
        self.assertEqual(stands("birches"), was)

    def test_what_is_not_in_the_wood_is_left_alone(self):
        call("reset_scene")
        call("world_apply", world="Vale", change={**LAND, "layers": [*LAND["layers"], {"id": "turf", "kind": "grass", "density": 1, "spacing": 0.6}]})
        turf = stands("turf")
        got = change(ecology=[{"id": "wood", "layers": ["birches"], "year": 60}])
        self.assertEqual(stands("turf"), turf)
        self.assertNotIn("turf", str(got["update"]))


class Refuses(unittest.TestCase):
    def test_what_it_says_when_it_cannot(self):
        fresh()
        for row, word in (({"layers": ["nope"]}, "oaks, birches, shrubs"), ({"year": -1}, "0 to 500"), ({"year": 2.5}, "whole"), ({"start": "x"}, "bare"),
                          ({"clear": [{"year": 3}]}, "year, at and radius"), ({"water": 1}, "seeds")):
            with self.assertRaises(ops.OpError) as e:
                change(ecology=[{"id": "wood", **row}])
            self.assertIn(word, str(e.exception))
        with self.assertRaises(ops.OpError) as e:
            change(layers=[{"id": "turf", "kind": "grass", "density": 1, "spacing": 0.5}], ecology=[{"id": "wood", "layers": ["turf"]}])
        self.assertIn("only trees and bushes", str(e.exception))
        with self.assertRaises(ops.OpError) as e:
            change(ecology=[{"id": "a", "layers": ["oaks"]}, {"id": "b"}])
        self.assertIn("both hold oaks", str(e.exception))

    def test_a_layer_that_keeps_under_trees_has_no_years_of_its_own(self):
        shade = {"id": "shade", "kind": "bush", "density": 0.2, "spacing": 1.2, "under": "oaks"}
        call("reset_scene")
        call("world_apply", world="Vale", change={**LAND, "layers": [*LAND["layers"], shade], "ecology": [{"id": "wood", "year": 60}]})
        self.assertEqual(told()["layers"], ["oaks", "birches", "shrubs"])
        oaks = np.array([v[:2] for v in stands("oaks").values()])
        far = max(np.hypot(*(oaks - v[:2]).T).min() for v in stands("shade").values())
        self.assertLess(far, 9)
        with self.assertRaisesRegex(ops.OpError, "under"):
            change(ecology=[{"id": "wood", "layers": ["oaks", "shade"]}])

    def test_too_many_neighbours_are_refused_before_they_fill_the_memory(self):
        import resource
        call("reset_scene")
        most = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        with self.assertRaisesRegex(ops.OpError, "too close together"):
            call("world_apply", world="Vale", change={"seed": 4, "size": 4, "resolution": 129, "ground": {"relief": 0}, "layers": [{"id": "oaks", "kind": "oak", "density": 0.01, "spacing": 0.04, "scale": [1, 1]}], "ecology": [{"id": "wood", "start": "bare", "year": 0}]})
        self.assertLess(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - most, 1_500_000)

    def test_a_layer_taken_away_later_is_no_reason_to_refuse(self):
        fresh(year=20, layers=["oaks", "birches"])
        change(layers=[{"id": "oaks", "remove": True}])
        year(30)
        self.assertEqual(told()["layers"], ["birches"])

    def test_it_says_so_when_nothing_is_left_standing(self):
        fresh(year=10)
        got = year(400, start="bare", seeds=0)
        self.assertTrue(any("nothing stands" in n and "seeds" in n for n in got["notes"]), got["notes"])

    def test_it_says_what_it_takes_for_granted(self):
        fresh(year=20)
        self.assertTrue(any("not checked against measured woods" in q for q in told()["assumes"]))

    def test_five_hundred_years_of_a_big_wood_take_seconds(self):
        t = time.perf_counter()
        fresh(year=500)
        self.assertLess(time.perf_counter() - t, 60)


if __name__ == "__main__":
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    unittest.main(argv=["ecology", *argv], verbosity=2)
