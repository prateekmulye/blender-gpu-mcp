"""Blender-side proof for caves and tunnels in editable worlds. Everything is measured on the meshes Blender would draw,
after modifiers: whether the ground and the rock share every edge, which way the rock faces, how far it is from floor to
roof, and whether one can walk in without a step.

    "$BLENDER_PATH" -b --factory-startup --python-exit-code 1 --python tests/caves.py -- [TestClass ...]
"""
# proof: in-blender
import hashlib
import math
import sys
import tempfile
import time
import unittest
from pathlib import Path

import bpy
import numpy as np
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
from gpu_mcp_bridge import ops
from gpu_mcp_bridge import ops_editable as E

TMP = tempfile.TemporaryDirectory()
ops.WORKSPACE = str(Path(TMP.name).resolve())
call = lambda op, **a: ops.OPS[op](a)
LAND = {"seed": 4, "size": 120, "resolution": 257, "ground": {"relief": 2, "feature_size": 45}, "hills": [{"id": "hill", "at": [0, 0], "radius": 42, "height": 20}]}
CAVE = {"id": "den", "from": [-34, 3], "to": [-4, 0], "width": 5, "height": 3.2}
TUNNEL = {"id": "bore", "from": [-34, 4], "to": [33, -9], "width": 6, "height": 4.2, "through": True}


def fresh(**change):
    call("reset_scene")
    return call("world_apply", world="Vale", change={**LAND, **change})


def change(**c):
    return call("world_apply", world="Vale", change=c)


def plan(**c):
    return call("world_plan", world="Vale", change=c)


def state(name):
    return {r["id"]: r for r in call("world_state", world="Vale")["caves"]}[name]


def drawn(o):
    ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
    me = ev.to_mesh()
    m = np.array(o.matrix_world)
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    polys = [tuple(p.vertices) for p in me.polygons]
    ev.to_mesh_clear()
    return co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3], polys


def ground():
    return E.entity("Vale", "ground")


def rock(name="den"):
    return E.entity("Vale", f"{name}.rock")


def open_edges(*objects):
    """Edges with a face on only one side once points in the same place are one point, leaving out the rim of the map."""
    where, count, near = [], {}, None
    for o in objects:  # the ground first; a point of the rock within a tenth of a millimetre of one of its points is that point
        co, polys = drawn(o)
        to = []
        for p in co.tolist():
            _at, i, gap = near.find(p) if near else (None, 0, 1)
            to.append(i if gap < 1e-4 else len(where))
            if gap >= 1e-4:
                where.append(p)
        for p in polys:
            q = [to[i] for i in p]
            for a, b in zip(q, q[1:] + q[:1]):
                if a != b:
                    count[(min(a, b), max(a, b))] = count.get((min(a, b), max(a, b)), 0) + 1
        near = KDTree(len(where))
        for i, p in enumerate(where):
            near.insert(p, i)
        near.balance()
    half = LAND["size"] / 2 - 1e-3
    out = [(where[a], where[b]) for (a, b), n in count.items() if n != 2]
    return [e for e in out if not all(max(abs(p[0]), abs(p[1])) >= half for p in e)]


def tree(*objects):
    co, polys, n = [], [], 0
    for o in objects:
        c, p = drawn(o)
        co += c.tolist()
        polys += [[i + n for i in q] for q in p]
        n += len(c)
    return BVHTree.FromPolygons(co, polys)


def walk(name, t, step=0.1):
    """Along the way the tool says, from three metres outside its mouth. Foot and roof are measured, not taken from it."""
    way = np.array(state(name)["way"], float)
    d = way[0] - way[1]
    way = np.vstack([way[0] + d / np.linalg.norm(d) * 3, way])
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(way, axis=0), axis=1))]
    at = np.arange(0, s[-1] - 0.5, step)  # not into the wall at the back
    out = []
    for q in np.column_stack([np.interp(at, s, way[:, k]) for k in range(3)]):
        foot = t.ray_cast((q[0], q[1], q[2] + 1.0), (0, 0, -1))
        roof = t.ray_cast((q[0], q[1], q[2] + 1.0), (0, 0, 1))
        out.append((q, foot, roof))
    return at, out


def folded(name="den"):
    """Faces of the rock's floor that lie upside down: there one part of the passage has been pushed through another."""
    way = np.array(state(name)["way"], float)
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(way, axis=0), axis=1))]
    at = np.linspace(0, s[-1], 400)
    way = np.column_stack([np.interp(at, s, way[:, k]) for k in range(3)])
    co, polys = drawn(rock(name))
    n = 0
    for p in polys:
        q = co[list(p)]
        mid = q.mean(0)
        near = way[np.hypot(*(way[:, :2] - mid[:2]).T).argmin()]
        up = sum(np.cross(q[i] - q[0], q[i + 1] - q[0]) for i in range(1, len(q) - 1))
        n += abs(mid[2] - near[2]) < 0.1 and up[2] < -0.8 * np.linalg.norm(up)  # the foot of a wall may lean over
    return n


def digest(o):
    me = o.data
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", co)
    names = sorted(a.name for a in me.attributes if not a.name.startswith("."))
    return hashlib.sha256(co.tobytes() + repr((names, len(me.polygons), [m.type for m in o.modifiers])).encode()).hexdigest()


class Cave(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fresh(caves=[CAVE])
        cls.tree = tree(ground(), rock())
        cls.at, cls.steps = walk("den", cls.tree)

    def test_ground_and_rock_share_every_edge(self):
        torn = open_edges(ground(), rock())
        self.assertEqual(len(torn), 0, torn[:4])

    def test_there_is_a_hole_without_the_rock(self):
        self.assertGreater(len(open_edges(ground())), 8)

    def test_one_can_walk_in_without_a_step(self):
        z = np.array([f[0].z for _q, f, _r in self.steps])
        self.assertLess(float(np.abs(np.diff(z)).max()), 0.12)

    def test_the_roof_is_as_high_as_asked(self):
        inside = [(r[0].z - f[0].z) for q, f, r in self.steps if r[0] is not None]
        self.assertGreater(len(inside), 100)
        self.assertGreaterEqual(min(inside[:-30]), CAVE["height"] - 0.02)

    def test_it_is_as_wide_as_asked(self):
        way = np.array(state("den")["way"])
        for k in range(2, len(way) - 3):
            d = way[k + 1] - way[k - 1]
            side = np.array([-d[1], d[0], 0]) / np.hypot(d[0], d[1])
            eye = way[k] + [0, 0, 0.5]
            got = [self.tree.ray_cast(eye, side * g)[3] for g in (1, -1)]
            self.assertGreaterEqual(sum(got), CAVE["width"] - 0.02)

    def test_the_rock_faces_the_one_who_stands_in_it(self):
        away = 0
        for q, f, r in self.steps[60:-10]:
            for turn in np.linspace(0, 2 * math.pi, 12, endpoint=False):
                ray = np.array([math.cos(turn), math.sin(turn) * 0.7, math.sin(turn)])
                hit = self.tree.ray_cast((q[0], q[1], q[2] + 1.2), ray)
                away += hit[0] is not None and hit[1].dot(ray.tolist()) > 0
        self.assertEqual(away, 0)

    def test_daylight_only_comes_from_the_mouth(self):
        q = self.steps[len(self.steps) * 2 // 3][0]
        out = sum(self.tree.ray_cast((q[0], q[1], q[2] + 1.2), (math.cos(a) * math.cos(b), math.sin(a) * math.cos(b), math.sin(b)))[0] is None
                  for a in np.linspace(0, 2 * math.pi, 24, endpoint=False) for b in np.linspace(-1.4, 1.4, 9))
        self.assertLessEqual(out, 3)

    def test_state_says_what_was_measured(self):
        got = state("den")
        self.assertGreater(got["rock_above_m"], 0.5)
        self.assertEqual(len(got["mouths"]), 1)
        self.assertLess(call("world_state", world="Vale")["description"]["caves"][0]["to"][0], 0)


class Tunnel(unittest.TestCase):
    def test_it_goes_right_through(self):
        fresh(caves=[TUNNEL])
        t = tree(ground(), rock("bore"))
        torn = open_edges(ground(), rock("bore"))
        self.assertEqual(len(torn), 0, torn[:4])
        self.assertEqual(len(state("bore")["mouths"]), 2)
        at, steps = walk("bore", t)
        z = np.array([f[0].z for _q, f, _r in steps])
        self.assertLess(float(np.abs(np.diff(z)).max()), 0.12)
        inside = [r[0].z - f[0].z for _q, f, r in steps if r[0] is not None]
        self.assertGreaterEqual(min(inside), TUNNEL["height"] - 0.02)
        for q, _f, _r in steps:
            self.assertIsNone(t.ray_cast((q[0], q[1], q[2] + 1.0), (steps[-1][0] - q) / max(np.linalg.norm(steps[-1][0] - q), 1e-9), max(np.linalg.norm(steps[-1][0] - q) - 0.1, 0))[0] if np.linalg.norm(steps[-1][0] - q) > 0.2 else None)

    def test_every_direction_and_grid_is_whole(self):
        for k, turn in enumerate((17, 45, 90, 143, 200, 290)):
            a = math.radians(turn)
            fresh(resolution=(129, 257, 513)[k % 3], caves=[{"id": "den", "from": [34 * math.cos(a), 34 * math.sin(a)], "to": [3 * math.cos(a), 3 * math.sin(a)], "width": 5, "height": 3}])
            self.assertEqual(len(open_edges(ground(), rock())), 0, turn)
            self.assertEqual(folded(), 0, "at the mouth")

    def test_a_bend_and_a_chamber(self):
        fresh(caves=[{**CAVE, "from": [-34, 3], "via": [[-18, 2]], "to": [-6, 12], "room": 11}])
        self.assertEqual(len(open_edges(ground(), rock())), 0)
        t = tree(ground(), rock())
        way = np.array(state("den")["way"])
        eye = way[-1] + (way[-2] - way[-1]) / np.linalg.norm(way[-2] - way[-1]) * 5.5 + [0, 0, 1]
        wide = [t.ray_cast(eye, (math.cos(a), math.sin(a), 0))[3] or 99 for a in np.linspace(0, math.pi, 7)]
        self.assertGreater(sorted(wide)[3], 4.5)


class Turns(unittest.TestCase):
    def test_a_sharp_turn_is_rounded_and_never_folds_the_rock(self):
        for name, c, land in (("back over itself", {"via": [[0, 3]], "to": [-6, -10]}, {}),
                              ("wide and rough", {"via": [[2, 4]], "to": [-8, -14], "width": 6.6, "height": 5, "rough": 1}, {"hills": [{"id": "hill", "at": [0, 0], "radius": 42, "height": 28}]}),
                              ("into a chamber", {"via": [[4, 7]], "to": [-6, -9], "room": 10}, {"hills": [{"id": "hill", "at": [0, 0], "radius": 42, "height": 28}]})):
            with self.subTest(name):
                got = fresh(**land, caves=[{**CAVE, **c}])
                high = c.get("height", CAVE["height"])
                self.assertEqual(len(open_edges(ground(), rock())), 0)
                self.assertEqual(folded(), 0)
                at, steps = walk("den", tree(ground(), rock()))
                foot = np.array([f[0].z for _q, f, _r in steps])
                self.assertLess(np.abs(np.diff(foot)).max(), 0.15)
                inside = [r[0].z - f[0].z for t, (_q, f, r) in zip(at, steps) if 4 < t < at[-1] - 3]
                self.assertGreater(min(inside), 0.8 * high)
                self.assertTrue(any("den" in n and "turn" in n for n in got["notes"]), got["notes"])

    def test_a_turn_with_no_room_is_asked_about(self):
        fresh()
        was = digest(ground())
        for c in ({"via": [[-2, 3]], "to": [-16, 6]}, {"via": [[2, 3], [2, -4]], "to": [-18, 0]}, {"via": [[0, 3]], "to": [-14, 9], "room": 9}):
            got = plan(caves=[{**CAVE, **c}])
            self.assertEqual([c["kind"] for c in got["conflicts"]], ["sharp_turn"], got["conflicts"])
            self.assertIn("at", got["conflicts"][0])
        self.assertEqual(digest(ground()), was)


class Yours(unittest.TestCase):
    def test_sculpting_stays_and_the_rim_follows_it(self):
        fresh(caves=[CAVE])
        o = ground()
        co = np.empty(len(o.data.vertices) * 3, np.float32)
        o.data.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        mouth = np.array(state("den")["mouths"][0]["at"])
        lift = 0.6 * np.exp(-((co[:, :2] - mouth[:2] - [2, 0]) ** 2).sum(1) / 4)
        co[:, 2] += lift
        o.data.vertices.foreach_set("co", co.ravel())
        o.data.update()
        change(light={"elevation": 30})
        now = np.empty(len(o.data.vertices) * 3, np.float32)
        o.data.vertices.foreach_get("co", now)
        self.assertLess(float(np.abs(now.reshape(-1, 3) - co).max()), 1e-4)
        torn = open_edges(ground(), rock())
        self.assertEqual(len(torn), 0, torn[:4])

    def test_the_rock_follows_a_rim_pulled_sideways(self):
        fresh(caves=[CAVE])
        o = ground()
        co = np.empty(len(o.data.vertices) * 3, np.float32)
        o.data.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        mouth = np.array(state("den")["mouths"][0]["at"])
        co[:, 1] += 0.2 * np.exp(-((co[:, :2] - mouth[:2]) ** 2).sum(1) / 9)
        o.data.vertices.foreach_set("co", co.ravel())
        o.data.update()
        change(light={"elevation": 30})
        torn = open_edges(ground(), rock())
        self.assertEqual(len(torn), 0, torn[:4])

    def pull(self, by):
        o = ground()
        co = np.empty(len(o.data.vertices) * 3, np.float32)
        o.data.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        by(co)
        o.data.vertices.foreach_set("co", co.ravel())
        o.data.update()

    def torn_at_the_mouth(self):
        at = np.array(state("den")["mouths"][0]["at"])[:2]
        return [e for e in open_edges(ground(), rock()) if math.dist(e[0][:2], at) < 12]

    def test_a_rim_nobody_touched_stays_where_most_of_the_ground_was_pulled(self):
        fresh(caves=[CAVE])

        def most(co):
            co[co[:, 0] > -22, 1] += 0.2
        self.pull(most)
        change(light={"elevation": 30})
        torn = self.torn_at_the_mouth()
        self.assertEqual(len(torn), 0, torn[:4])

    def test_a_ground_moved_to_a_new_middle_forgets_the_pull(self):
        for middle in ([0, 5], [5, 0]):
            fresh(caves=[CAVE])
            mouth = np.array(state("den")["mouths"][0]["at"])

            def near(co):
                co[:, 1] += 0.2 * np.exp(-((co[:, :2] - mouth[:2]) ** 2).sum(1) / 9)
            self.pull(near)
            got = plan(center=middle)
            keep = {"choices": {c["id"]: "replace" for c in got["conflicts"]}} if got["conflicts"] else {}
            call("world_apply", world="Vale", change={"center": middle}, **keep)
            torn = self.torn_at_the_mouth()
            self.assertEqual(len(torn), 0, (middle, torn[:4]))

    def test_a_mark_of_the_artist_is_never_written_over(self):
        fresh()
        ground().data.attributes.new("bgmcp_cave_open", "BOOLEAN", "FACE").data[7].value = True
        was = digest(ground())
        with self.assertRaisesRegex(ops.OpError, "bgmcp_cave_open"):
            change(caves=[CAVE])
        self.assertEqual(digest(ground()), was)
        self.assertTrue(ground().data.attributes["bgmcp_cave_open"].data[7].value)

    def test_a_mark_of_the_artist_on_the_rock_is_asked_about(self):
        fresh(caves=[CAVE])
        rock().data.attributes.new("bgmcp_cave_open", "BOOLEAN", "FACE").data[7].value = True
        got = plan(caves=[{**CAVE, "width": 7}])
        self.assertIn("bgmcp_cave_open", str(got["conflicts"]))

    def test_a_mark_of_the_artist_is_left_alone(self):
        for name in ("cave_open", "bgmcp_cave_open"):
            fresh()
            me = ground().data
            me.attributes.new(name, "BOOLEAN", "FACE").data[7].value = True
            change(light={"elevation": 30})
            self.assertTrue(ground().data.attributes[name].data[7].value)

    def test_taking_it_out_leaves_the_ground_as_it_was(self):
        fresh()
        was = digest(ground())
        change(caves=[CAVE])
        self.assertNotEqual(digest(ground()), was)
        change(caves=[{"id": "den", "remove": True}])
        self.assertEqual(digest(ground()), was)
        self.assertFalse([g for g in bpy.data.node_groups if "openings" in g.name])

    def test_undo_and_redo(self):
        fresh()
        was = digest(ground())
        change(caves=[CAVE])
        then = digest(ground())
        for want, how in ((was, {"undo": True}), (then, {"redo": True})):
            p = call("world_plan", world="Vale", **how)
            call("world_apply", world="Vale", plan=p["plan"], **how)
            self.assertEqual(digest(ground()), want)
        self.assertEqual(len(open_edges(ground(), rock())), 0)

    def test_a_carved_cave_keeps_its_carving(self):
        fresh(caves=[CAVE])
        me = rock().data
        me.vertices[len(me.vertices) // 2].co.z += 0.4
        me.update()
        at = me.vertices[len(me.vertices) // 2].co.copy()
        change(light={"elevation": 30})
        self.assertLess((rock().data.vertices[len(me.vertices) // 2].co - at).length, 1e-6)
        self.assertTrue(plan(caves=[{"id": "den", "width": 6}])["conflicts"])

    def test_the_ground_is_not_opened_when_it_was_asked_to_be_left_alone(self):
        fresh(caves=[CAVE])
        was = digest(ground())
        higher = {"world": "Vale", "change": {"caves": [{"id": "den", "height": 4.4}]}}
        self.assertIn("openings", call("world_plan", **higher)["update"].get("ground", []))
        with self.assertRaisesRegex(ops.OpError, "leave alone"):
            call("world_apply", **higher, leave=["ground"])
        self.assertEqual(digest(ground()), was)
        ground().data["bgmcp_cave_opened"] = "other mouths"  # as if only the openings were to change
        with self.assertRaisesRegex(ops.OpError, "openings.*leave alone"):
            call("world_apply", world="Vale", change={"light": {"elevation": 30}}, leave=["ground"])
        self.assertEqual(plan(light={"elevation": 30})["update"]["ground"], ["openings"])

    def test_an_opening_shut_by_hand_stays_shut(self):
        fresh(caves=[CAVE])
        o = ground()
        o.modifiers.remove(o.modifiers["Cave mouths"])
        for group in [g for g in bpy.data.node_groups if "openings" in g.name]:
            got = change(light={"elevation": 30})
            self.assertNotIn("Cave mouths", o.modifiers)
            self.assertIn("Cave mouths", " ".join(got["notes"]))
            bpy.data.node_groups.remove(group)  # as after saving and opening the file
        change(light={"elevation": 40})
        self.assertNotIn("Cave mouths", o.modifiers)
        call("world_own", world="Vale", action="reset", id="ground")
        self.assertIn("Cave mouths", ground().modifiers)
        self.assertEqual(len(open_edges(ground(), rock())), 0)

    def test_a_cave_made_again_after_its_mouth_was_shut_is_open(self):
        fresh(caves=[CAVE])
        o = ground()
        o.modifiers.remove(o.modifiers["Cave mouths"])
        o.data.attributes.remove(o.data.attributes["bgmcp_cave_open"])
        for group in [g for g in bpy.data.node_groups if "openings" in g.name]:
            bpy.data.node_groups.remove(group)
        change(caves=[{"id": "den", "remove": True}])
        self.assertNotIn("bgmcp_cave_opened", ground().data)
        change(caves=[CAVE])
        self.assertIn("Cave mouths", ground().modifiers)
        self.assertEqual(len(open_edges(ground(), rock())), 0)

    def test_keeping_a_carved_rock_says_that_its_mouth_no_longer_fits(self):
        fresh(caves=[CAVE])
        me = rock().data
        me.vertices[len(me.vertices) // 2].co.z += 0.4
        me.update()
        say, = [c["say"] for c in plan(caves=[{"id": "den", "height": 4.4}])["conflicts"] if c["id"] == "den.rock:shape"]
        self.assertIn("will not meet the ground", say)
        fresh(caves=[CAVE])
        got = call("world_plan", world="Vale", change={"caves": [{"id": "den", "height": 4.4}]}, leave=["den.rock"])
        self.assertIn("will not meet the ground", " ".join(got["notes"]))

    def test_a_look_at_a_world_without_it_changes_nothing(self):
        fresh(caves=[CAVE])
        o = ground()
        o.modifiers.new("Mine", "DISPLACE")
        o.modifiers.move(0, 1)
        o.modifiers["Cave mouths"].show_viewport = False
        kept = lambda: [(m.name, m.type, m.show_viewport) for m in o.modifiers]
        was = kept()
        p = E._work({"world": "Vale", "change": {"caves": [{"id": "den", "remove": True}]}})
        E._commit(p, "option", lambda: None)
        self.assertEqual(kept(), was)

    def test_shift_moves_its_turns_too(self):
        fresh(caves=[{**CAVE, "via": [[-16, 5]]}])
        ask = {"world": "Vale", "change": {"caves": [{"id": "den", "shift": [0, 2]}]}}
        call("world_apply", **ask, plan=call("world_plan", **ask)["plan"])
        got, = call("world_state", world="Vale")["description"]["caves"]
        self.assertEqual((got["from"], got["via"], got["to"]), ([-34, 5], [[-16, 7]], [-4, 2]))

    def test_the_hill_moves_and_the_cave_goes_with_it(self):
        fresh(caves=[CAVE])
        change(hills=[{"id": "hill", "height": 24}])
        self.assertEqual(len(open_edges(ground(), rock())), 0)


class Refused(unittest.TestCase):
    def test_too_little_rock_above(self):
        fresh()
        got = plan(caves=[{"id": "den", "from": [-34, 3], "to": [50, 3], "width": 5, "height": 3}])["conflicts"]
        self.assertEqual([c["kind"] for c in got], ["thin_roof"])
        self.assertIn("at", got[0])

    def test_no_hillside_to_enter(self):
        fresh(hills=[], ground={"relief": 0.2})
        self.assertEqual([c["kind"] for c in plan(caves=[CAVE])["conflicts"]], ["no_hillside"])

    def test_a_mouth_in_the_water(self):
        fresh(ponds=[{"id": "tarn", "at": [-36, 3], "radius": 5}])
        self.assertEqual([c["kind"] for c in plan(caves=[CAVE])["conflicts"]], ["mouth_in_water"])

    def test_a_tunnel_too_steep_to_walk(self):
        fresh(ground={"relief": 0}, hills=[{"id": "a", "at": [0, 0], "radius": 22, "height": 45}, {"id": "b", "at": [36, 0], "radius": 26, "height": 45}])
        got = plan(caves=[{"id": "bore", "from": [-18, 0], "to": [26, 0], "width": 3, "height": 2.4, "through": True}])["conflicts"]
        self.assertEqual([c["kind"] for c in got], ["too_steep"], got)

    def test_a_house_where_the_way_in_would_be_dug(self):
        fresh(buildings=[{"id": "hut", "at": [-34, 3]}])
        got = plan(caves=[CAVE])["conflicts"]
        self.assertEqual([c["kind"] for c in got], ["building_in_way"])
        self.assertIn("hut", got[0]["what"] if "what" in got[0] else str(got[0]))

    def test_a_short_bent_cave_with_a_wide_room_is_asked_about(self):
        fresh()
        got = plan(caves=[{"id": "den", "from": [-34, 3], "via": [[-29, 6]], "to": [-24, 1], "width": 4, "height": 3, "room": 60}])["conflicts"]
        self.assertEqual([c["id"] for c in got], ["cave:den"])  # one question, and no error

    def test_two_caves_that_meet(self):
        fresh(caves=[TUNNEL])
        got = plan(caves=[{"id": "den", "from": [3, -36], "to": [-1, 20], "width": 5, "height": 3}])["conflicts"]
        self.assertEqual([c["kind"] for c in got], ["caves_meet"])

    def test_a_ground_too_coarse_for_it(self):
        with self.assertRaisesRegex(ops.OpError, "resolution"):
            fresh(resolution=129, size=1000, caves=[{**CAVE, "width": 4}])

    def test_leaving_it_undug_is_a_choice(self):
        fresh(hills=[], ground={"relief": 0.2})
        was = digest(ground())
        call("world_apply", world="Vale", change={"caves": [CAVE]}, resolve={"cave:den": "allow"}, plan=call("world_plan", world="Vale", change={"caves": [CAVE]}, resolve={"cave:den": "allow"})["plan"])
        self.assertEqual(digest(ground()), was)
        self.assertIsNone(state("den")["way"])


class Around(unittest.TestCase):
    def test_plants_keep_out_of_the_mouth(self):
        fresh(caves=[CAVE], layers=[{"id": "trees", "kind": "bush", "density": 0.5, "spacing": 0.8}])
        o = E.entity("Vale", "trees")
        co = np.empty(len(o.data.vertices) * 3)
        o.data.vertices.foreach_get("co", co)
        m = np.array(o.matrix_world)
        co = co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]
        self.assertGreater(len(co), 200)
        way = np.array(state("den")["way"])
        d = (way[1] - way[0])[:2] / np.linalg.norm((way[1] - way[0])[:2])
        rel = co[:, :2] - way[0][:2]
        ahead = (rel @ d > -6) & (rel @ d < 0.3)
        self.assertGreater(float(np.abs(rel[ahead] @ [-d[1], d[0]]).min()), CAVE["width"] / 2)

    def test_plants_grow_on_the_hill_right_above_the_mouth(self):
        fresh(caves=[CAVE], layers=[{"id": "turf", "kind": "grass", "density": 8, "spacing": 0.25}])
        o = E.entity("Vale", "turf")
        co = np.empty(len(o.data.vertices) * 3)
        o.data.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3) + np.array(o.matrix_world.translation)
        way = np.array(state("den")["way"])
        d = (way[1] - way[0])[:2] / np.linalg.norm((way[1] - way[0])[:2])
        rel = co[:, :2] - way[0][:2]
        on, off = rel @ d, np.abs(rel @ [-d[1], d[0]])
        self.assertGreater(int(((on > 0.8) & (on < 2.8) & (off < 2)).sum()), 20)

    def test_a_road_or_a_path_runs_up_to_the_mouth(self):
        for kind in ("trail", "gravel"):
            fresh(caves=[CAVE])
            x, y, z = state("den")["way"][0]
            above = state("den")["rock_above_m"]
            change(routes=[{"id": "lane", "kind": kind, "from": [x - 18, y], "to": [x - 1, y], "grade": 0.2}])
            self.assertEqual(state("den")["rock_above_m"], above, kind)  # the hill over the mouth was not dug away for it
            self.assertEqual(open_edges(ground(), rock()), [], kind)
            _at, seen = walk("den", tree(*(o for o in bpy.data.objects if o.type == "MESH" and o.name.startswith(("Vale", "lane", "den")) or o in (ground(), rock()))))
            feet = [f[0][2] for _q, f, _r in seen if f[0]]
            self.assertEqual(len(feet), len(seen), kind)
            self.assertLess(float(np.abs(np.diff(feet)).max()), 0.2, kind)  # no step on the way in

    def test_a_gravel_road_fades_into_the_earth_before_the_mouth(self):
        fresh(caves=[CAVE])
        x, y, _z = state("den")["way"][0]
        lane = {"id": "lane", "kind": "gravel", "width": 2.6, "from": [x - 1, y], "to": [x - 18, y], "grade": 0.2}
        change(routes=[lane])

        def shown(back):
            """How much of the road's width lies above the earth, so far back from its end."""
            road, land = tree(E.entity("Vale", "lane.surface")), tree(ground())
            out = []
            for v in np.linspace(-1.2, 1.2, 49):
                a, b = (t.ray_cast((x - 1 - back, y + v, 50), (0, 0, -1))[0] for t in (road, land))
                out.append(a is not None and a.z > b.z)
            return np.array(out)
        rows = np.array([shown(q) for q in np.arange(0.05, 6, 0.1)])
        self.assertEqual(rows[:2].sum(), 0)  # nothing of it stands out at its very end
        self.assertGreater(rows[-10:].mean(), 0.97)  # and some metres back it is a whole road
        first = rows.argmax(0) * 0.1
        self.assertGreater(float(np.ptp(first)), 0.4)  # with no straight edge between the two
        change(routes=[{"id": "lane", "kind": "paved"}])
        self.assertGreater(shown(0.05).mean(), 0.9)  # paving ends where it ends

    def test_a_road_with_a_bridge_near_the_mouth_fades_on_the_ground_it_has(self):
        from gpu_mcp_bridge import ops_routes, route_math as R
        x = np.arange(0, 40.5, 0.5)
        q = {"r": {"id": "lane", "kind": "gravel"}, "line": np.column_stack([x, 0 * x]), "s": x, "z": 0 * x, "half": 2.25, "sink": 0.03, "spans": [], "bridges": []}
        was = R._stretches
        try:
            for piece, end, land in (((74, 80), 1, 37.0), ((0, 6), 0, 3.0)):  # 3 m of ground between the bridge and the end of the road
                R._stretches = lambda q: [piece]
                got = ops_routes.surface(q, [], 1, (), (end == 0, end == 1))
                co = (got["co"] + got["at"])[np.unique(got["loops"])]
                top = co[np.abs(co[:, 1]) < 2.2]
                self.assertLess(top[np.abs(top[:, 0] - 40 * end) < 0.05, 2].max(initial=-1), 0)  # under the earth at its end
                self.assertGreaterEqual(top[np.abs(top[:, 0] - land) < 0.05, 2].min(), 0)  # and whole where the bridge begins
        finally:
            R._stretches = was

    def test_people_and_cars_stand_on_the_earth_where_the_gravel_fades(self):
        fresh(caves=[CAVE])
        x, y, _z = state("den")["way"][0]
        change(routes=[{"id": "lane", "kind": "gravel", "width": 4.5, "from": [x - 1, y], "to": [x - 32, y], "grade": 0.2}])
        for kind, more, deep in (("people", {"count": 5}, 0.035), ("traffic", {"count": 2, "speed": 5}, 0.045)):
            change(**{kind: [{"id": "them", "on": ["lane"], "round": 60, **more}]})
            road, land = tree(E.entity("Vale", "lane.surface")), tree(ground())
            low, near = [], 0
            for f in range(1, 1440, 6):
                bpy.context.scene.frame_set(f)
                co, _p = drawn(E.entity("Vale", "them.ways"))
                co, n = np.unique(co.round(4), axis=0, return_counts=True)
                co = co[n < 50]  # one that is not there yet is drawn with no size
                co = co[(np.abs(co[:, 0] - (x - 5)) < 4) & (np.abs(co[:, 1] - y) < 3)]
                for q in co[co[:, 2] < co[:, 2].min(initial=9) + 0.02]:
                    hit = [t.ray_cast((q[0], q[1], 50), (0, 0, -1))[0] for t in (road, land)]
                    top = max(h.z for h in hit if h is not None)
                    low.append(q[2] - top)
                    near += hit[0] is not None and hit[0].z < hit[1].z
            self.assertGreater(near, 5, kind)  # some did stand where the gravel is under the earth
            self.assertGreater(min(low), -deep, kind)
            change(**{kind: [{"id": "them", "remove": True}]})

    def test_a_road_that_would_cut_the_mouth_away_is_asked_about(self):
        fresh(caves=[CAVE])
        x, y, _z = state("den")["way"][0]
        got = plan(routes=[{"id": "lane", "kind": "gravel", "from": [x + 0.5, y - 14], "to": [x + 0.5, y + 14]}])["conflicts"]
        self.assertTrue(got)

    def test_the_finest_ground_stays_quick_and_light(self):
        fresh(resolution=1025)
        t = time.perf_counter()
        change(caves=[TUNNEL])
        self.assertLess(time.perf_counter() - t, 20)
        self.assertLess(len(rock("bore").data.polygons), 60000)
        self.assertEqual(len(open_edges(ground(), rock("bore"))), 0)


if __name__ == "__main__":
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    unittest.main(argv=["caves", *argv], verbosity=2)
