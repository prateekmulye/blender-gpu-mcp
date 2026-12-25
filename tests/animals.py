"""Blender-side proof for the animals of an editable world. Everything is measured on the meshes Blender would draw at a
frame, after modifiers: whether every fish is under water and off the bed, how near two bodies come, whether tails beat on
their own, whether a bird's feet hold still from touching down to leaving, and whether a frame looks the same opened alone.

    "$BLENDER_PATH" -b --factory-startup --python-exit-code 1 --python tests/animals.py -- [TestClass ...]
"""
# proof: in-blender
import math
import sys
import tempfile
import unittest
from pathlib import Path

import bpy
import numpy as np
from mathutils.kdtree import KDTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
from gpu_mcp_bridge import ops
from gpu_mcp_bridge import ops_editable as E

TMP = tempfile.TemporaryDirectory()
ops.WORKSPACE = str(Path(TMP.name).resolve())
call = lambda op, **a: ops.OPS[op](a)
LAND = {"seed": 4, "size": 60, "resolution": 257, "ground": {"relief": 1.0, "feature_size": 40}, "ponds": [{"id": "pond", "at": [0, 0], "radius": 9, "depth": 1.6}]}
KOI = {"id": "koi", "kind": "fish", "count": 8, "size": 0.6}
BRIDGE = {"id": "bridge", "from": [-13, 4], "to": [13, 4], "width": 1.8}
BIRDS = {"id": "birds", "kind": "bird", "count": 3, "size": 0.5}


def fresh(**change):
    call("reset_scene")
    bpy.context.scene.render.fps = 24
    return call("world_apply", world="Vale", change={**LAND, **change})


def change(**c):
    return call("world_apply", world="Vale", change=c)


def plan(**c):
    return call("world_plan", world="Vale", change=c)


def planned(**ask):
    return call("world_apply", world="Vale", **ask, plan=call("world_plan", world="Vale", **ask)["plan"])


def state(name):
    return {r["id"]: r for r in call("world_state", world="Vale")["animals"]}[name]


def ways(name):
    return E.entity("Vale", name + ".ways")


def drawn(name, frame):
    """Points of each animal of a group at a frame: [animal, point, xyz]."""
    s = bpy.context.scene
    s.frame_set(int(frame), subframe=float(frame) % 1)
    o = ways(name)
    ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
    me = ev.to_mesh()
    m = np.array(o.matrix_world)
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    who = np.empty(len(me.vertices), np.int32)
    me.attributes["who"].data.foreach_get("value", who)
    ev.to_mesh_clear()
    n = int(who.max()) + 1 if len(who) else 0
    return (co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3])[np.argsort(who, kind="stable")].reshape(n, -1, 3)


def body(name):
    return E.entity("Vale", name + ".body").data


def level_and_bed(at):
    spec = E._book(E._root("Vale"))["spec"]
    land = E._land_now(E.entity("Vale", "ground"), spec)
    return E.M.land(spec, at[:, 0], at[:, 1])["top"], land.at(land.z, at[:, 0], at[:, 1])


def gap(a, b):
    t = KDTree(len(a))
    for i, p in enumerate(a):
        t.insert(p, i)
    t.balance()
    return min(t.find(p)[2] for p in b)


def soles(name):
    """Points of the body that touch what a bird stands on."""
    me = body(name)
    v = np.empty(len(me.vertices) * 3, np.float32)
    me.attributes["folded"].data.foreach_get("vector", v)
    v = v.reshape(-1, 3)
    return np.flatnonzero(v[:, 2] < 0.004 * 1.0)


class Fish(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.made = fresh(animals=[KOI])
        cls.frames = [drawn("koi", f) for f in range(1, 97)]

    def test_there_are_as_many_as_asked(self):
        self.assertEqual(len(self.frames[0]), 8)

    def test_every_point_stays_in_the_water_for_96_frames(self):
        co = np.concatenate([f.reshape(-1, 3) for f in self.frames])
        top, bed = level_and_bed(co)
        self.assertGreater((top - co[:, 2]).min(), 0.0)
        self.assertGreater((co[:, 2] - bed).min(), 0.0)

    def test_no_two_touch_fins_and_all(self):
        for f in self.frames[::16]:
            for i in range(len(f)):
                for j in range(i):
                    self.assertGreater(gap(f[i], f[j]), 0.02)

    def test_tails_beat_on_their_own(self):
        me = body("koi")
        v = np.array([p.co for p in me.vertices])
        tail, mid = v[:, 1].argmax(), np.abs(v[:, 1]) < 0.05 * np.ptp(v[:, 1])
        head = v[:, 1].argmin()
        beat = []
        for f in self.frames:
            c, h, t = f[:, mid].mean(1), f[:, head], f[:, tail]
            way = (h - c)[:, :2]
            way /= np.linalg.norm(way, axis=1)[:, None]
            off = (t - c)[:, :2]
            beat.append(off[:, 0] * -way[:, 1] + off[:, 1] * way[:, 0])
        beat = np.array(beat)
        beat -= beat.mean(0)
        self.assertGreater(np.ptp(beat, axis=0).min(), 0.04)
        r = np.corrcoef(beat.T)
        self.assertLess(np.abs(r[np.triu_indices(8, 1)]).mean(), 0.7)

    def test_they_swim_head_first_and_do_not_jump(self):
        me = body("koi")
        head = min(range(len(me.vertices)), key=lambda i: me.vertices[i].co.y)
        a = np.array([f[:, head] for f in self.frames])
        c = np.array([f.mean(1) for f in self.frames])
        step = np.diff(c, axis=0)
        self.assertLess(np.linalg.norm(step, axis=2).max(), 0.12)
        self.assertGreater(np.linalg.norm(step, axis=2).sum(0).min(), 0.3)
        self.assertGreater((step * (a - c)[:-1]).sum(2).mean(0).min(), 0)

    def test_the_body_keeps_its_length(self):
        me = body("koi")
        v = np.array([p.co for p in me.vertices])
        i, j = v[:, 1].argmin(), np.abs(v[:, 1] - np.median(v[:, 1])).argmin()
        d = np.array([np.linalg.norm(f[:, i] - f[:, j], axis=1) for f in self.frames])
        self.assertLess((d.max(0) / d.min(0)).max(), 1.12)

    def test_the_surface_faces_out(self):
        o = ways("koi")
        ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
        me = ev.to_mesh()
        co = np.empty(len(me.vertices) * 3)
        me.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        me.calc_loop_triangles()
        t = np.array([q.vertices for q in me.loop_triangles])
        self.assertGreater(np.einsum("ij,ij->i", co[t[:, 0]], np.cross(co[t[:, 1]], co[t[:, 2]])).sum(), 0)
        ev.to_mesh_clear()


class Birds(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fresh(bridges=[BRIDGE], animals=[{**BIRDS, "on": ["bridge"]}])
        cls.frames = np.array([drawn("birds", f) for f in range(0, 1441)])

    def test_feet_hold_still_from_touching_down_to_leaving(self):
        feet = self.frames[:, :, soles("birds")]
        self.assertGreater(feet.shape[2], 2)
        for i in range(feet.shape[1]):
            f = feet[:, i]
            home = f[self.standing(i)][0]
            near = np.linalg.norm(f - home, axis=2).max(1)
            on = near < 0.003
            self.assertGreater(on.sum(), 24 * 6)
            touch = (f[..., 2].min(1) < home[:, 2].min() + 0.002) & (np.linalg.norm((f - home).mean(1)[:, :2], axis=1) < 0.4)
            self.assertLess(near[touch].max(), 0.012)  # wherever the feet are at the height of the rail they are at their place

    def standing(self, i):
        c = self.frames[:, i].mean(1)
        step = np.r_[1, np.linalg.norm(np.diff(c, axis=0), axis=1)]
        return np.flatnonzero(step < 0.0005)

    def test_they_stand_on_the_rail(self):
        rails = [E.entity("Vale", "bridge.rail_left"), E.entity("Vale", "bridge.rail_right")]
        for i in range(3):
            f = self.frames[self.standing(i)[0], i][soles("birds")].mean(0)
            best = 9
            for r in rails:
                ok, at, _n, _k = r.closest_point_on_mesh(r.matrix_world.inverted() @ E.mathutils.Vector(f))
                best = min(best, (r.matrix_world @ at - E.mathutils.Vector(f)).length)
            self.assertLess(best, 0.012)

    def test_they_fly_clear_of_ground_and_water_and_come_back(self):
        c = self.frames.mean(2)
        top, bed = level_and_bed(c.reshape(-1, 3))
        over = c.reshape(-1, 3)[:, 2] - np.maximum(top, bed)
        self.assertGreater(over.min(), 0.2)
        self.assertGreater(np.ptp(c, axis=0)[:, :2].max(1).min(), 8)
        np.testing.assert_allclose(self.frames[0], self.frames[1440], atol=2e-3)

    def test_wings_beat_in_the_air_and_are_folded_on_the_rail(self):
        for i in range(3):
            wide = np.linalg.norm(np.ptp(self.frames[:, i], axis=1)[:, :2], axis=1)
            still = self.standing(i)
            self.assertLess(wide[still].min(), 0.6 * wide.max())

    def test_they_keep_apart(self):
        c = self.frames.mean(2)
        for i in range(3):
            for j in range(i):
                self.assertGreater(np.linalg.norm(c[:, i] - c[:, j], axis=1).min(), 0.25)

    def test_they_turn_no_faster_than_a_bird_can(self):
        me = body("birds")
        y = np.array([p.co.y for p in me.vertices])
        way = (self.frames[:, :, y.argmin()] - self.frames[:, :, y.argmax()])[..., :2]
        a = np.unwrap(np.arctan2(way[..., 1], way[..., 0]), axis=0)
        self.assertLess(np.abs(np.diff(a, axis=0)).max(), math.radians(20))


class AnyFrame(unittest.TestCase):
    def test_a_frame_opened_alone_is_the_same_as_in_a_row(self):
        fresh(bridges=[BRIDGE], animals=[KOI, {**BIRDS, "on": ["bridge"]}])
        rows = {f: (drawn("koi", f), drawn("birds", f)) for f in range(1, 97)}
        for f in (96, 3, 57, 58, 12):
            for a, b in zip(rows[f], (drawn("koi", f), drawn("birds", f))):
                np.testing.assert_array_equal(a, b)
        path = str(Path(ops.WORKSPACE) / "a.blend")
        bpy.context.scene.frame_set(57)
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        np.testing.assert_array_equal(rows[57][0], drawn("koi", 57))

    def test_another_frame_rate_only_changes_which_moments_are_seen(self):
        fresh(animals=[KOI])
        a = drawn("koi", 48)
        bpy.context.scene.render.fps = 48
        np.testing.assert_allclose(a, drawn("koi", 96), atol=1e-5)


class Artist(unittest.TestCase):
    def test_what_does_not_concern_them_leaves_them_alone(self):
        fresh(animals=[KOI], bridges=[BRIDGE])
        a = drawn("koi", 30)
        change(hills=[{"id": "far", "at": [24, 24], "radius": 5, "height": 2}])
        np.testing.assert_array_equal(a, drawn("koi", 30))

    def test_one_more_leaves_the_others_where_they_swim(self):
        fresh(animals=[KOI])
        a = drawn("koi", 30)
        change(animals=[{"id": "koi", "count": 9}])
        b = drawn("koi", 30)
        self.assertEqual(len(b), 9)
        np.testing.assert_allclose(a, b[:8], atol=1e-5)

    def test_a_moved_pond_takes_them_along(self):
        fresh(animals=[KOI])
        planned(change={"ponds": [{"id": "pond", "shift": [6, 0]}]})
        co = drawn("koi", 30).reshape(-1, 3)
        top, bed = level_and_bed(co)
        self.assertGreater((top - co[:, 2]).min(), 0)
        self.assertGreater((co[:, 2] - bed).min(), 0)

    def test_fish_whose_pond_is_taken_away_do_not_move_elsewhere_without_a_word(self):
        far = {"id": "far", "at": [20, 20], "radius": 7, "depth": 1.6}
        for koi, asks in (({**KOI, "at": [0, 0]}, True), (KOI, False)):
            fresh(animals=[koi], ponds=[*LAND["ponds"], far])
            self.assertLess(np.abs(drawn("koi", 30).mean((0, 1))[:2]).max(), 9)
            gone = {"ponds": [{"id": "pond", "remove": True}]}
            got = plan(**gone)
            told = str(got["conflicts"] if asks else got["notes"])
            self.assertIn("koi", told)
            self.assertIn("other water", told)
            self.assertEqual([c["choices"] for c in got["conflicts"] if "koi" in c["id"]], [["allow"]] if asks else [])
            answer = {"resolve": {c["id"]: "allow" for c in got["conflicts"]}} if asks else {}
            planned(change=gone, **answer)
            self.assertGreater(drawn("koi", 30).mean((0, 1))[:2].min(), 9)
            later = plan(light={"elevation": 30})
            self.assertEqual((later["conflicts"], "other water" in str(later["notes"])), ([], False))  # once is enough
            planned(undo=True)
            self.assertLess(np.abs(drawn("koi", 30).mean((0, 1))[:2]).max(), 9)

    def test_fish_asked_for_where_there_is_no_water_say_where_they_went(self):
        fresh()
        got = plan(animals=[{**KOI, "at": [24, -24]}])
        self.assertIn("no water for koi at [24, -24]", " ".join(got["notes"]))
        self.assertNotIn("no water", " ".join(plan(animals=[{**KOI, "at": [9, 0]}])["notes"]))  # on the shore is near enough

    def test_a_way_bent_by_hand_is_followed_and_kept(self):
        fresh(animals=[KOI])
        o = ways("koi")
        before = drawn("koi", 30)
        for v in o.data.vertices:
            v.co.z -= 0.05
        o.data.update()
        np.testing.assert_allclose(drawn("koi", 30)[..., 2], before[..., 2] - 0.05, atol=1e-4)
        change(season="autumn")
        np.testing.assert_allclose(drawn("koi", 30)[..., 2], before[..., 2] - 0.05, atol=1e-4)
        got = plan(animals=[{"id": "koi", "speed": 0.8}])
        self.assertTrue([c for c in got["conflicts"] if "koi.ways" in c["id"]])

    def test_another_speed_alone_is_seen(self):
        fresh(animals=[{**KOI, "count": 1, "speed": 0.3}])
        way = np.array([v.co[:] for v in ways("koi").data.vertices])
        change(animals=[{"id": "koi", "speed": 0.5}])
        np.testing.assert_array_equal(way, [v.co[:] for v in ways("koi").data.vertices])  # the same way, so only its times are new
        a = drawn("koi", 30)
        fresh(animals=[{**KOI, "count": 1, "speed": 0.5}])
        np.testing.assert_allclose(a, drawn("koi", 30), atol=1e-5)

    def test_what_you_added_to_their_ways_is_asked_about(self):
        fresh(animals=[{**KOI, "count": 1}])
        ways("koi").data.attributes.new("mine", "FLOAT", "POINT")
        self.assertIn("mine", str(plan(seed=5)["conflicts"]))

    def test_a_repainted_bird_grows_in_both_its_shapes(self):
        fresh(animals=[BIRDS], bridges=[BRIDGE])
        folded = lambda: np.array([v.vector[:] for v in body("birds").attributes["folded"].data])
        was = folded()
        for c in body("birds").attributes["tint"].data:
            c.color = (1, 0, 0, 1)
        change(animals=[{"id": "birds", "size": 0.75}])
        np.testing.assert_allclose(folded(), was * 1.5, atol=1e-4)
        np.testing.assert_allclose(body("birds").attributes["tint"].data[0].color[:], (1, 0, 0, 1), atol=0.01)

    def test_the_same_pond_elsewhere_has_its_fish_there(self):
        flat = lambda x: {"ground": {"relief": 0}, "center": [x, 0], "ponds": [{"id": "pond", "at": [x, 0], "radius": 9, "depth": 1.6, "ragged": 0}], "animals": [KOI]}
        for x in (0, 100):
            fresh(**flat(x))
            self.assertLess(np.abs(drawn("koi", 30).mean((0, 1))[:2] - (x, 0)).max(), 9)

    def test_the_cost_counts_what_is_drawn(self):
        fresh()
        got = plan(animals=[KOI])["cost"]
        change(animals=[KOI])
        fish = int(ways("koi")["bgmcp_herd"])
        self.assertGreaterEqual(got["triangles_after"] - got["triangles_before"], fish)
        again = plan(animals=[{"id": "koi", "speed": 0.8}])["cost"]
        self.assertEqual(again["triangles_after"], again["triangles_before"])

    def test_a_reshaped_body_is_worn_by_all(self):
        fresh(animals=[KOI])
        a = drawn("koi", 30)
        for v in body("koi").vertices:
            v.co.z *= 1.3
        body("koi").update()
        b = drawn("koi", 30)
        self.assertGreater(np.ptp(b[..., 2], axis=1).min(), np.ptp(a[..., 2], axis=1).min() * 1.05)

    def test_removed_animals_leave_nothing_and_undo_brings_them_back(self):
        fresh(animals=[KOI])
        a = drawn("koi", 30)
        change(animals=[{"id": "koi", "remove": True}])
        self.assertIsNone(ways("koi"))
        self.assertIsNone(E.entity("Vale", "koi.body"))
        self.assertFalse([c.name for c in bpy.data.collections if "koi" in c.name])
        planned(undo=True)
        np.testing.assert_allclose(a, drawn("koi", 30), atol=1e-6)

    def test_fish_ask_also_when_the_other_water_is_near(self):
        near = {"id": "near", "at": [3.5, 0], "radius": 2.6, "depth": 1.6}
        fresh(animals=[{**KOI, "at": [-1, 0], "count": 3, "size": 0.5}], ponds=[{"id": "pond", "at": [-3, 0], "radius": 2.6, "depth": 1.6}, near])
        self.assertLess(drawn("koi", 30)[..., 0].max(), 0)
        got = plan(ponds=[{"id": "pond", "remove": True}])
        self.assertEqual([c["choices"] for c in got["conflicts"] if "koi" in c["id"]], [["allow"]])
        got = plan(ponds=[{"id": "pond", "remove": True}], animals=[{"id": "koi", "at": [3.5, 0]}])  # who names the other water has answered
        self.assertEqual([c for c in got["conflicts"] if "koi" in c["id"]], [])

    def test_a_rail_bent_with_a_shape_key_is_where_they_stand(self):
        fresh(bridges=[BRIDGE], animals=[{**BIRDS, "on": ["bridge"]}])
        rails = [E.entity("Vale", f"bridge.rail_{k}") for k in ("left", "right")]
        high = max(q[2] for q in state("birds")["perches"])
        for o in rails:
            o.shape_key_add(name="Basis")
            key = o.shape_key_add(name="Up")
            for q in key.data:
                q.co.z += 0.5
            key.value = 1
        change(animals=[{"id": "birds", "count": 2}])
        self.assertGreater(min(q[2] for q in state("birds")["perches"]), high + 0.3)

    def test_a_perch_that_moves_takes_them_along(self):
        fresh()
        bpy.ops.mesh.primitive_cube_add(size=1, location=(14, -14, 1.5))
        post = bpy.context.object
        post.name, post.scale = "Post", (0.3, 0.3, 3)
        bpy.context.view_layer.update()
        change(animals=[{**BIRDS, "count": 1, "on": ["Post"]}])
        self.assertLess(np.linalg.norm(np.array(state("birds")["perches"][0][:2]) - (14, -14)), 0.3)
        post.location.x -= 3
        bpy.context.view_layer.update()
        change(season="autumn")
        self.assertLess(np.linalg.norm(np.array(state("birds")["perches"][0][:2]) - (11, -14)), 0.3)
        bpy.data.objects.remove(post)
        got = change(season="summer")
        self.assertIn("Post", " ".join(got["notes"]))
        self.assertEqual(len(drawn("birds", 10)), 1)

    def test_awake_only_between_two_moments(self):
        fresh(bridges=[BRIDGE], animals=[{**BIRDS, "on": ["bridge"], "round": 20, "rest": 4, "awake": [2, 23]}, {**KOI, "round": 20, "awake": [2, 23]}])
        for name in ("birds", "koi"):
            a, b = drawn(name, 1), drawn(name, 47)
            np.testing.assert_allclose(a, b, atol=1e-4)
            self.assertGreater(np.abs(drawn(name, 240) - a).max(), 0.5)
            np.testing.assert_allclose(drawn(name, 24 * 23), drawn(name, 24 * 40), atol=1e-4)

    def test_a_flock_stays_together(self):
        fresh(bridges=[BRIDGE], animals=[{**BIRDS, "count": 5, "on": ["bridge"], "together": True}])
        far = []
        for f in range(0, 1440, 12):
            c = drawn("birds", f).mean(1)
            far.append(np.linalg.norm(c - c.mean(0), axis=1).max())
        self.assertLess(np.median(far), 4)
        self.assertLess(max(far), 9)


class Refuses(unittest.TestCase):
    def test_no_water_is_a_question_before_anything_changes(self):
        call("reset_scene")
        call("world_apply", world="Vale", change={k: v for k, v in LAND.items() if k != "ponds"})
        n = len(bpy.data.objects)
        with self.assertRaisesRegex(ops.OpError, "water"):
            change(animals=[KOI])
        self.assertEqual(n, len(bpy.data.objects))

    def test_a_pond_too_small_says_how_many_fit(self):
        got = fresh(ponds=[{"id": "pond", "at": [0, 0], "radius": 3.5, "depth": 1.2}], animals=[{**KOI, "count": 60}])
        n = state("koi")["count"]
        self.assertGreater(n, 1)
        self.assertLess(n, 60)
        self.assertIn(f"{n} of 60", " ".join(got["notes"]))

    def test_water_taken_by_others_is_named_as_the_reason(self):
        pond = [{"id": "pond", "at": [0, 0], "radius": 4, "depth": 0.7}]
        fresh(ponds=pond, animals=[{**KOI, "count": 20}])
        got = plan(animals=[{"id": "carp", "kind": "fish", "size": 0.6, "count": 2, "round": 90}])
        said = " ".join(c["say"] for c in got["conflicts"])
        self.assertIn("koi", said)
        self.assertIn("round", said)

    def test_a_wrong_perch_and_wrong_values_are_named(self):
        fresh()
        for bad, say in (({"on": ["Nothing"]}, "Nothing"), ({"kind": "dragonfly"}, "fish"), ({"awake": [5, 2]}, "awake"), ({"awake": [0, 5]}, "round"), ({"wings": 3}, "wings")):
            with self.assertRaisesRegex(ops.OpError, say):
                change(animals=[{**BIRDS, **bad}])


if __name__ == "__main__":
    names = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    here = sys.modules[__name__]
    load = unittest.defaultTestLoader
    suite = unittest.TestSuite(load.loadTestsFromTestCase(getattr(here, n)) for n in names) if names else load.loadTestsFromModule(here)
    got = unittest.TextTestRunner(verbosity=2).run(suite)
    sys.exit(not got.wasSuccessful())
