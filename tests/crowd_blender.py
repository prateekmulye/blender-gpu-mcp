"""Crowd tools against what Blender itself shows.
Run with blender -b --factory-startup --python-exit-code 1 -P tests/crowd_blender.py.

crowd_new works everything out in numpy and reports on itself. These tests never
use those reports: they step Blender's own frame clock, read the instances and
meshes the viewport and the renderer get, and measure those."""
# proof: in-blender
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

import bpy
import numpy as np
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
from gpu_mcp_bridge import ops

DT = 1 / 24


def call(tool, **args):
    return ops.OPS[tool](args)


def reset(frames=120):
    call("reset_scene")
    bpy.context.scene.frame_end = frames
    bpy.context.scene.render.fps = 24


def box(name, at, size):
    bpy.ops.mesh.primitive_cube_add(size=1, location=at)
    o = bpy.context.object
    o.name, o.scale = name, size
    bpy.context.view_layer.update()
    return name


def points(me):
    co = np.empty(3 * len(me.vertices), np.float32)
    me.vertices.foreach_get("co", co)
    return co.reshape(-1, 3).astype(float)


_cache = {}


def seen(crowd, frame, meshes=False):
    """What Blender draws of a crowd: per agent its matrix and pose name, and with meshes its world vertices."""
    bpy.context.scene.frame_set(frame)
    deps = bpy.context.evaluated_depsgraph_get()
    M, pose, V = [], [], []
    for i in deps.object_instances:
        if i.is_instance and i.parent.original.name == crowd:
            m = np.array(i.matrix_world)
            M.append(m)
            pose.append(i.object.original.name)
            if meshes:
                if pose[-1] not in _cache:
                    _cache[pose[-1]] = points(i.object.original.data)
                V.append(_cache[pose[-1]] @ m[:3, :3].T + m[:3, 3])
    return (np.array(M), pose, V) if meshes else (np.array(M), pose)


def body(name, frame, sub=0.0):
    """World vertices of a normal skinned object, as evaluated."""
    bpy.context.scene.frame_set(frame, subframe=sub)
    o = bpy.data.objects[name].evaluated_get(bpy.context.evaluated_depsgraph_get())
    m = np.array(o.matrix_world)
    return points(o.data) @ m[:3, :3].T + m[:3, 3]


def state():
    """Enough of the file to notice any leftover or side effect."""
    keep = lambda o: (o.name, o.hide_render, o.hide_viewport, [round(x, 5) for r in o.matrix_world for x in r], len(o.modifiers),
                      o.animation_data.action.name if o.animation_data and o.animation_data.action else None)
    return {**{k: sorted(x.name for x in getattr(bpy.data, k)) for k in ("actions", "armatures", "collections", "materials", "meshes", "node_groups")},
            "objects": sorted(map(keep, bpy.data.objects)), "frame": (bpy.context.scene.frame_current, bpy.context.scene.frame_subframe)}


def pairs(P, reach):
    d = np.linalg.norm(P[:, None] - P[None], axis=-1)
    return [(int(a), int(b)) for a, b in zip(*np.nonzero(np.triu(d < reach, 1)))]


def deepest(crowd, frames, reach):
    """How many pairs of whole bodies cut into each other."""
    hits = checked = 0
    for f in frames:
        M, pose, V = seen(crowd, f, True)
        for a, b in pairs(M[:, :3, 3], reach):
            checked += 1
            trees = [BVHTree.FromPolygons(V[i].tolist(), [tuple(p.vertices) for p in bpy.data.objects[pose[i]].data.polygons]) for i in (a, b)]
            hits += bool(trees[0].overlap(trees[1]))
    return hits, checked


def planted_step(V0, V1):
    """How far the vertex that stands lowest moves over the floor until the next frame."""
    k = np.argmin(V0[:, 2])
    return float(np.linalg.norm((V1[k] - V0[k])[:2]))


def play(rig, clip):
    act = bpy.data.actions[clip]
    ad = rig.animation_data or rig.animation_data_create()
    ad.action = act
    ad.action_slot = act.slots[0]


def move(o, *keys):
    """Along x at a steady pace."""
    for f, x in keys:
        o.location.x = x
        o.keyframe_insert("location", frame=f)
    act = o.animation_data.action
    for c in act.layers[0].strips[0].channelbag(act.slots[0]).fcurves:
        for k in c.keyframe_points:
            k.interpolation = "LINEAR"


class Animals(unittest.TestCase):
    def test_hooves_hold_the_ground_in_every_gait(self):
        reset()
        made = call("creature_new", name="Deer", kind="quadruped", size=1.2)
        self.assertEqual([c["clip"] for c in made["clips"]], ["DeerGraze", "DeerWalk", "DeerTrot", "DeerGallop"])
        speeds = [c["speed_mps"] for c in made["clips"][1:]]
        self.assertTrue(1 < speeds[0] < speeds[1] < speeds[2], speeds)
        for clip in ("DeerWalk", "DeerTrot", "DeerGallop"):
            note = json.loads(bpy.data.actions[clip]["bgmcp_clip"])
            down, rig, at = note["contacts"], bpy.data.objects["Deer"], {}
            self.assertEqual(len(down), 4)
            play(rig, clip)
            for f in range(1, note["cycle"] + 2):
                bpy.context.scene.frame_set(f)
                for foot in down:  # the clip runs on the spot, so carry it along at its own speed
                    at[foot, f] = np.array(rig.matrix_world @ rig.pose.bones[f"hoof.{foot}"].tail) - [0, note["speed"] * (f - 1) * DT, 0]
            for foot, spans in down.items():
                for a, b in spans:
                    P = np.array([at[foot, f] for f in range(a, min(b, note["cycle"] + 1) + 1)])
                    self.assertLess(np.abs(P - P[0]).max(), 1e-4, (clip, foot))
            low = min(body("DeerBody", f)[:, 2].min() for f in range(1, 10))
            self.assertGreater(low, -0.01)

    def test_bird_and_fish_move_the_right_parts(self):
        reset()
        call("creature_new", name="Gull", kind="bird", size=1.0)
        call("creature_new", name="Cod", kind="fish", size=0.5, location=[3, 0, 0])
        for name, clip, axis in (("Gull", "GullFlap", 2), ("Cod", "CodSwim", 0)):
            play(bpy.data.objects[name], clip)
            cycle = json.loads(bpy.data.actions[clip]["bgmcp_clip"])["cycle"]
            V = np.array([body(f"{name}Body", f) for f in range(1, cycle + 2)])
            self.assertLess(np.abs(V[0] - V[-1]).max(), 1e-5)  # it loops
            sweep = np.ptp(V, axis=0)
            self.assertGreater(sweep[:, axis].max(), 0.1 * (1.0 if name == "Gull" else 0.5), name)
            self.assertEqual(int(np.argmax(sweep.max(0))), axis, name)  # wings beat up and down, tails side to side


class Casts(unittest.TestCase):
    def test_pose_copies_are_the_character_as_blender_shows_it(self):
        """With no thinning, every copy equals the evaluated mesh, only turned to face +X."""
        reset()
        call("biped_new", name="Ann", height=1.7)
        call("gait_cycle", armature="Ann", style="walk", name="Walk")
        bpy.context.scene.frame_set(7, subframe=0.25)
        before = state()
        call("crowd_cast", name="One", members=[{"object": "Ann", "clips": ["Walk"]}], poses=16, max_vertices=100000)
        after = state()
        self.assertEqual(before["objects"], [o for o in after["objects"] if not o[0].startswith("One.")])
        self.assertEqual((before["frame"], before["actions"], before["materials"]), (after["frame"], after["actions"], after["materials"]))
        copies = sorted(bpy.data.collections["One"].objects, key=lambda o: o.name)
        cycle = json.loads(bpy.data.actions["Walk"]["bgmcp_clip"])["cycle"]
        call("clip_use", armature="Ann", clip="Walk", start=1, repeat=2, travel=False)
        parts = [o.name for o in bpy.data.objects["Ann"].children_recursive if o.type == "MESH"]
        shift = []
        for k in (0, 5, 11):
            f = (k + 0.5) / 16 * cycle  # a pose stands for the middle of its share of the cycle
            V = np.concatenate([body(n, 1 + int(f), f % 1) for n in parts])
            V = np.stack([-V[:, 1], V[:, 0], V[:, 2]], -1)  # from facing -Y to facing +X
            C = points(copies[k].data)
            self.assertEqual(len(C), len(V))
            shift.append(C.mean(0) - V.mean(0))
            self.assertLess(np.abs(V + shift[-1] - C).max(), 1e-5)
        self.assertLess(np.ptp(shift, axis=0).max(), 1e-5)  # one shift for all: the body still sways as it should

    def test_thinned_copies_stay_close_to_the_body(self):
        reset()
        call("biped_new", name="Ann", height=1.7)
        got = call("crowd_cast", name="Thin", members=[{"object": "Ann"}], poses=8, max_vertices=1500)
        full = call("crowd_cast", name="Full", members=[{"object": "Ann"}], poses=8, max_vertices=100000)
        self.assertLess(got["members"][0]["vertices"], 1700)
        self.assertGreater(full["members"][0]["vertices"], 2 * got["members"][0]["vertices"])
        thin, full = (sorted(bpy.data.collections[n].objects, key=lambda o: o.name) for n in ("Thin", "Full"))
        for k in range(0, len(thin), 5):
            fine = full[k].data
            tree = BVHTree.FromPolygons(points(fine).tolist(), [tuple(p.vertices) for p in fine.polygons])
            V = points(thin[k].data)
            self.assertLess(max(tree.find_nearest(v)[3] for v in V.tolist()), 0.01)
            # the faces too: a face from the thigh to the hand would be a flap between them
            self.assertLess(max(tree.find_nearest(V[list(p.vertices)].mean(0))[3] for p in thin[k].data.polygons), 0.02, k)


class Street(unittest.TestCase):
    """Two streams of people cross between obstacles."""

    @classmethod
    def setUpClass(cls):
        _cache.clear()
        reset(240)
        call("biped_new", name="Ann", height=1.66, location=[60, 0, 0])
        call("biped_new", name="Bob", height=1.85, build=1.2, location=[63, 0, 0])
        call("crowd_cast", name="People", members=[{"object": "Ann"}, {"object": "Bob", "weight": 2}])
        cls.walls = {box("Kiosk", (0, 0, 1), (2.4, 2.4, 2)): ((0, 0), (1.2, 1.2)), box("Bench", (2.5, 5, 0.3), (3, 1, 0.6)): ((2.5, 5), (1.5, 0.5))}
        box("Bridge", (0, 0, 6), (6, 30, 0.5))
        cls.args = dict(name="Street", cast="People", kind="walk", obstacles=["Kiosk", "Bench", "Bridge"], frames=240, seed=3, groups=[
            {"count": 35, "start": {"center": [-10, 0, 0], "size": [7, 12, 0]}, "route": [[11, 0, 0]]},
            {"count": 35, "start": {"center": [10, 0, 0], "size": [7, 12, 0]}, "route": [[-11, 0, 0]]}])
        cls.out = call("crowd_new", **cls.args)
        cls.seen = [seen("Street", f) for f in range(1, 241)]
        cls.P = np.array([m[:, :3, 3] for m, _ in cls.seen])

    def test_everyone_is_drawn_on_every_frame(self):
        self.assertEqual(self.P.shape, (240, 70, 3))
        self.assertEqual(self.out["warnings"], ["overhead, so ignored as obstacles: Bridge"])

    def test_bodies_never_cut_into_each_other(self):
        hits, checked = deepest("Street", range(1, 241, 6), 1.5)
        self.assertGreater(checked, 200)  # they do come close
        self.assertEqual(hits, 0)

    def test_nobody_walks_through_the_obstacles(self):
        for f in range(1, 241, 8):
            for V in seen("Street", f, True)[2]:
                for (cx, cy), (hx, hy) in self.walls.values():
                    inside = (np.abs(V[:, 0] - cx) < hx - 0.005) & (np.abs(V[:, 1] - cy) < hy - 0.005)
                    self.assertFalse(inside.any(), f)

    def test_the_streams_get_past_each_other(self):
        moved = self.P[-1, :, 0] - self.P[0, :, 0]
        forward = np.concatenate([moved[:35], -moved[35:]])
        self.assertGreater(forward.min(), 2)  # a few are held up at the kiosk
        far = [forward]
        for seed in (1, 2, 4):  # one crowd's luck moves the median by half a meter, so four count together
            call("crowd_new", **{**self.args, "name": "Luck", "seed": seed, "replace": seed > 1})
            moved = seen("Luck", 240)[0][:, 0, 3] - seen("Luck", 1)[0][:, 0, 3]
            far.append(np.concatenate([moved[:35], -moved[35:]]))
        self.assertGreater(np.median(far), 8)

    def test_feet_stand_on_the_floor_and_hardly_slide(self):
        low, slide, travel = [], [], []
        for f in range(20, 220, 10):
            a, b = (seen("Street", g, True) for g in (f, f + 1))
            for i in range(70):
                low.append(a[2][i][:, 2].min())
                step = np.linalg.norm(b[0][i, :2, 3] - a[0][i, :2, 3])
                if step > 0.03:
                    slide.append(planted_step(a[2][i], b[2][i]))
                    travel.append(step)
        self.assertLess(np.abs(low).max(), 0.035)
        self.assertLess(np.percentile(np.abs(low), 90), 0.006)
        self.assertGreater(len(slide), 800)
        self.assertLess(np.median(slide), 0.012)  # one of 64 poses is 2 cm of a step; the body moves about 5 cm
        self.assertGreater(np.median(travel), 0.045)

    def test_the_street_is_already_busy_on_the_first_frame(self):
        speed = np.linalg.norm(np.diff(self.P[:6, :, :2], axis=0), axis=-1) / DT
        self.assertGreater(np.median(speed[0]), 1.0)
        self.assertGreater(len(set(self.seen[0][1])), 45)

    def test_soles_stay_on_the_floor_while_the_gait_changes(self):
        """Every baked pose, the in-between ones too: standing and walking never sink in or float."""
        cast = json.loads(bpy.data.collections["People"]["bgmcp_cast"])
        copies = sorted(bpy.data.collections["People"].objects, key=lambda o: o.name)
        for m in cast["members"]:
            low = np.array([points(o.data)[:, 2].min() for o in copies[m["first"]:m["first"] + m["poses"]]])
            n, steps = len(m["clips"]) * cast["K"], (m["poses"] - len(m["clips"]) * cast["K"]) // len(m["mixes"])
            for k, (a, b, *_) in enumerate(m["mixes"]):
                if max(m["clips"][a]["speed"], m["clips"][b]["speed"]) < 2:
                    self.assertLess(np.abs(low[n + k * steps:n + (k + 1) * steps]).max(), 0.012, (a, b))

    def test_nobody_jumps_or_snaps(self):
        worst = 0
        for f in range(1, 240, 3):
            a, b = (seen("Street", g, True)[2] for g in (f, f + 1))
            worst = max(worst, max(np.linalg.norm(y - x, axis=-1).max() for x, y in zip(a, b)))
        self.assertLess(worst, 0.40)  # the swinging foot of a brisk walk does 0.3 m in a frame
        speed = np.linalg.norm(np.diff(self.P, axis=0), axis=-1) / DT
        self.assertLess(speed.max(), 2.4)

    def test_people_go_after_a_leader(self):
        lead = bpy.data.objects[box("Guide", (0, 40, 1), (0.3, 0.3, 0.3))]
        move(lead, (1, 0), (200, 9))
        call("crowd_new", name="Tour", cast="People", follow="Guide", frames=200, groups=[{"count": 12, "start": {"center": [-4, 40, 0], "radius": 3}}])
        P = seen("Tour", 200)[0][:, :3, 3]
        self.assertLess(np.linalg.norm(P[:, :2] - [9, 40], axis=-1).max(), 6)

    def test_no_two_walk_in_step(self):
        """One moment shows many different poses."""
        poses = [len(set(p)) for _, p in self.seen[24:200]]
        self.assertGreater(min(poses), 45)  # of 70 people

    def test_any_frame_renders_alone(self):
        M, pose = seen("Street", 200)
        np.testing.assert_array_equal(M, self.seen[199][0])
        self.assertEqual(pose, self.seen[199][1])
        with tempfile.TemporaryDirectory() as d:
            bpy.ops.wm.save_as_mainfile(filepath=f"{d}/crowd.blend", copy=True)
            with bpy.data.libraries.load(f"{d}/crowd.blend") as (src, dst):
                self.assertIn("Street", src.objects)

    def test_seed_decides_the_crowd(self):
        for name, seed, same in (("Again", 3, True), ("Other", 4, False)):
            call("crowd_new", **{**self.args, "name": name, "seed": seed})
            M, pose = seen(name, 150)
            self.assertEqual(np.array_equal(M, self.seen[149][0]) and pose == self.seen[149][1], same)
            before = state()
            call("crowd_new", **{**self.args, "name": name, "seed": seed, "replace": True})
            self.assertEqual({k: v for k, v in state().items() if k != "objects"}, {k: v for k, v in before.items() if k != "objects"})  # no leftovers

    def test_close_up_characters_take_over_exactly(self):
        ids = [3, 40, 50]
        call("crowd_new", **{**self.args, "name": "Extras"})
        was = {f: seen("Extras", f, True)[2] for f in range(30, 230, 9)}
        out = call("crowd_promote", crowd="Extras", agents=ids)
        self.assertEqual([p["agent"] for p in out["promoted"]], ids)
        self.assertEqual(len(seen("Extras", 100)[0]), 67)
        for i in ids:
            meshes = [o.name for o in bpy.data.objects[f"Extras{i}"].children_recursive if o.type == "MESH"]
            feet, off = [], []
            for f, V in was.items():
                X = np.concatenate([body(n, f) for n in meshes])
                off.append(np.linalg.norm((X.max(0) + X.min(0) - V[i].max(0) - V[i].min(0)) / 2))
                feet.append(X[:, 2].min())
            self.assertLess(max(off), 0.06, i)
            self.assertLess(np.abs(feet).max(), 0.035, i)
            slip = []
            for f in range(30, 230):
                a, b = (np.concatenate([body(n, g) for n in meshes]) for g in (f, f + 1))
                slip.append(planted_step(a, b))
            self.assertLess(np.median(slip), 0.0002, i)  # the body turns over the foot, the foot stays put

    def test_refusals_change_nothing(self):
        call("gait_cycle", armature="Ann", style="walk", in_place=False, name="Going")
        call("creature_new", name="Cow", kind="quadruped", location=[70, 0, 0])
        g = {"count": 5, "start": {"radius": 5}}
        new = lambda **k: ("crowd_new", {"name": "X", "cast": "People", "groups": [g], "frames": 5, **k})
        one = lambda **k: new(groups=[{**g, **k}])
        bad = [("creature_new", {"name": "Cow", "kind": "bird"}), ("creature_new", {"name": "Y", "kind": "dragon"}), ("creature_new", {"name": "Y", "kind": "fish", "size": 0}),
               ("crowd_cast", {"name": "X", "members": []}), ("crowd_cast", {"name": "People", "members": [{"object": "Ann"}]}), ("crowd_cast", {"name": "X", "members": [{"object": "AnnBody", "clips": ["Going"]}]}),
               ("crowd_cast", {"name": "X", "members": [{"object": "Ann", "clips": ["Going"]}]}), ("crowd_cast", {"name": "X", "members": [{"object": "Cow", "clips": ["Going"]}]}),
               ("crowd_cast", {"name": "X", "members": [{"object": "Ann"}, {"object": "Ann"}]}),
               ("crowd_cast", {"name": "X", "members": [{"object": "Ann"}], "colors": [{"material": "Nope", "choices": [[1, 0, 0, 1], [0, 1, 0, 1]]}]}),
               new(cast="Nobody"), new(name="Street"), new(name="Ann", replace=True), new(size_range=[2, 1]), new(tune={"cohesion": 2}), new(bounds={"radius": 5}), new(follow="Nope"), new(ground="Ann"),
               new(kind="herd", tune={"separation": 2}), new(follow="Kiosk", groups=[{**g, "route": [[1, 9, 0]]}]), new(groups=[{**g, "count": 4000}], frames=5000), one(count=500), one(start={"radius": 3, "size": [1, 1, 1]}),
               new(groups=[{**g, "count": 40}] * 3), new(obstacles=["Kiosk"], groups=[{**g, "start": {"center": [8, 0, 0], "radius": 3}, "route": [[0, 0, 0]]}]),
               ("crowd_info", {"crowd": "Ann"}), ("crowd_info", {"crowd": "Street", "near": {}}), ("crowd_promote", {"crowd": "Street"}), ("crowd_promote", {"crowd": "Street", "agents": [70]}),
               ("crowd_promote", {"crowd": "Street", "agents": [1, 1]}), ("crowd_promote", {"crowd": "Street", "near": {"point": [0, 0, 0], "count": 50}})]
        before = state()
        for tool, args in bad:
            with self.assertRaises(ops.OpError, msg=(tool, args)):
                call(tool, **args)
            self.assertEqual(state(), before, (tool, args))


class Herd(unittest.TestCase):
    """Deer on hills flee from a wolf."""

    @classmethod
    def setUpClass(cls):
        _cache.clear()
        reset(200)
        call("creature_new", name="Deer", kind="quadruped", location=[200, 0, 0])
        call("crowd_cast", name="Deers", members=[{"object": "Deer"}])
        n = 90
        xs = np.linspace(-45, 45, n)
        cls.height = staticmethod(lambda x, y: 1.6 * np.sin(x / 9) * np.cos(y / 11) + np.where(y > 14, 3.0 * (y - 14), 0))  # hills and a steep bank
        X, Y = np.meshgrid(xs, xs, indexing="ij")
        me = bpy.data.meshes.new("Hills")
        me.from_pydata(np.stack([X, Y, cls.height(X, Y)], -1).reshape(-1, 3).tolist(), [], [(i * n + j, (i + 1) * n + j, (i + 1) * n + j + 1, i * n + j + 1) for i in range(n - 1) for j in range(n - 1)])
        bpy.context.scene.collection.objects.link(bpy.data.objects.new("Hills", me))
        wolf = bpy.data.objects[box("Wolf", (-60, 0, 1), (1.5, 0.5, 0.8))]
        move(wolf, (1, -48), (200, -7))  # 5 m/s
        cls.wolf = wolf
        cls.args = dict(cast="Deers", kind="herd", ground="Hills", frames=200, seed=2, groups=[{"count": 60, "start": {"center": [-12, 0, 0], "radius": 11}}])
        call("crowd_new", name="Calm", **cls.args)
        call("crowd_new", name="Chased", threats=[{"object": "Wolf", "radius": 14}], **cls.args)
        cls.calm, cls.fled = (np.array([seen(n, f)[0] for f in range(1, 201)]) for n in ("Calm", "Chased"))
        cls.at = []
        for f in range(1, 201):
            bpy.context.scene.frame_set(f)
            cls.at.append(wolf.evaluated_get(bpy.context.evaluated_depsgraph_get()).matrix_world.translation[:2])
        cls.at = np.array(cls.at)

    def test_the_herd_runs_from_the_threat_and_only_then(self):
        near = lambda M: np.linalg.norm(M[:, :, :2, 3] - self.at[:, None], axis=-1).min()
        self.assertGreater(near(self.fled), 3)
        self.assertLess(near(self.calm), 2)
        speed = lambda M: np.linalg.norm(np.diff(M[..., :3, 3], axis=0), axis=-1) / DT
        self.assertGreater(np.median(speed(self.fled)[90:140]), 3 * np.median(speed(self.calm)[90:140]))
        self.assertLess(speed(self.fled)[:12].mean(), 1.0)
        clips = json.loads(bpy.data.collections["Deers"]["bgmcp_cast"])["members"][0]["clips"]
        fast = [c["clip"] for c in clips if c["speed"] > 2.5]
        self.assertTrue(set(call("crowd_info", crowd="Chased")["clip_share"]) & set(fast))
        self.assertFalse(set(call("crowd_info", crowd="Calm")["clip_share"]) & set(fast))

    def test_hooves_follow_the_hills(self):
        gap = []
        for f in range(1, 201, 20):
            for V in seen("Chased", f, True)[2]:
                gap.append((V[:, 2] - self.height(V[:, 0], V[:, 1])).min())
        self.assertGreater(np.percentile(gap, 2), -0.12)
        self.assertLess(np.percentile(gap, 98), 0.2)  # a gallop leaves the ground
        self.assertLess(abs(np.median(gap)), 0.04)

    def test_nobody_climbs_the_steep_bank(self):
        self.assertLess(self.fled[..., 1, 3].max(), 14.6)

    def test_bodies_never_cut_into_each_other(self):
        hits, checked = deepest("Chased", range(1, 201, 10), 2.8)
        self.assertGreater(checked, 100)
        self.assertEqual(hits, 0)

    def test_a_herd_follows_a_leader(self):
        lead = bpy.data.objects[box("Lead", (-12, 0, 1), (0.3, 0.3, 0.3))]
        move(lead, (1, -12), (200, 18))
        call("crowd_new", name="Led", follow="Lead", **self.args)
        P = np.array([seen("Led", f)[0][:, :2, 3].mean(0) for f in (1, 200)])
        self.assertGreater(P[1, 0] - P[0, 0], 15)


class Flock(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _cache.clear()
        reset(200)
        call("creature_new", name="Gull", kind="bird", size=1.0, location=[0, 300, 0])
        call("crowd_cast", name="Gulls", members=[{"object": "Gull"}])
        box("Tower", (0, 0, 10), (6, 6, 40))
        cls.args = dict(cast="Gulls", kind="flock", frames=200, seed=1)
        call("crowd_new", name="Birds", obstacles=["Tower"], groups=[{"count": 250, "start": {"center": [-38, 0, 14], "radius": 11}, "route": [[0, 0, 14], [50, 0, 14]]}], **cls.args)
        cls.M = np.array([seen("Birds", f)[0] for f in range(1, 201)])

    def test_birds_never_cut_into_each_other_or_the_tower(self):
        hits, checked = deepest("Birds", range(1, 201, 12), 1.9)
        self.assertGreater(checked, 100)
        self.assertEqual(hits, 0)
        for f in range(1, 201, 6):
            for V in seen("Birds", f, True)[2]:
                self.assertFalse(np.any(np.all(np.abs(V - [0, 0, 10]) < [2.99, 2.99, 19.99], -1)), f)

    def test_the_flock_passes_the_tower_together(self):
        P = self.M[..., :3, 3]
        self.assertGreater(P[-1, :, 0].min(), 5)
        V = np.diff(P, axis=0)
        way = V / np.linalg.norm(V, axis=-1, keepdims=True)
        self.assertGreater(np.linalg.norm(way[40].mean(0)), 0.85)

    def test_birds_point_where_they_fly_and_lean_into_turns(self):
        P, nose = self.M[..., :3, 3], self.M[..., :3, 0] / np.linalg.norm(self.M[..., :3, 0], axis=-1, keepdims=True)
        v = P[2:] - P[:-2]
        v = v / np.linalg.norm(v, axis=-1, keepdims=True)
        self.assertGreater(np.percentile(np.sum(v * nose[1:-1], -1), 5), math.cos(math.radians(12)))
        yaw = np.unwrap(np.arctan2(v[..., 1], v[..., 0]), axis=0)
        rate = (yaw[4:] - yaw[:-4])
        left = self.M[3:-3, :, 2, 1]  # how high the left wing is held
        hard = np.abs(rate) > np.percentile(np.abs(rate), 90)
        self.assertGreater(np.mean(np.sign(left[hard]) == -np.sign(rate[hard])), 0.95)

    def test_bounds_hold_the_flock(self):
        call("crowd_new", name="Kept", bounds={"center": [0, 80, 20], "size": [50, 50, 24]}, groups=[{"count": 60, "start": {"center": [0, 80, 20], "radius": 7}}], **self.args)
        P = np.array([seen("Kept", f)[0][:, :3, 3] for f in range(1, 201, 5)])
        self.assertLess((np.abs(P - [0, 80, 20]) - [25, 25, 12]).max(), 1.5)

    def test_a_shoal_scatters_from_a_shark(self):
        call("creature_new", name="Fish", kind="fish", size=0.3, location=[0, 320, 0])
        call("crowd_cast", name="Shoal", members=[{"object": "Fish"}])
        shark = bpy.data.objects[box("Shark", (-12, 0, -20), (1, 0.4, 0.4))]
        move(shark, (1, -6), (120, 1))
        args = dict(cast="Shoal", kind="flock", frames=120, seed=1, groups=[{"count": 150, "start": {"center": [0, 0, -20], "radius": 2.2}}])
        near = {}
        for name, extra in (("Easy", {}), ("Hunted", {"threats": [{"object": "Shark", "radius": 3}]})):
            call("crowd_new", name=name, bounds={"center": [0, 0, -20], "radius": 9}, **args, **extra)
            d = []
            for f in range(1, 121, 2):
                P = seen(name, f)[0][:, :3, 3]
                d.append(np.linalg.norm(P - np.array(shark.evaluated_get(bpy.context.evaluated_depsgraph_get()).matrix_world.translation), axis=-1).min())
            near[name] = min(d)
        self.assertGreater(near["Hunted"], 0.5)
        self.assertLess(near["Easy"], near["Hunted"])


class Scale(unittest.TestCase):
    def test_five_thousand_people_keep_apart(self):
        _cache.clear()
        reset(24)
        call("biped_new", name="Ann", height=1.7, location=[300, 0, 0])
        call("crowd_cast", name="P", members=[{"object": "Ann"}], poses=16)
        call("crowd_new", name="March", cast="P", frames=24, groups=[{"count": 2500, "start": {"center": [s * 45, 0, 0], "size": [80, 110, 0]}, "route": [[-s * 120, 0, 0]]} for s in (-1, 1)])
        for f in (1, 12, 24):
            P = seen("March", f)[0][:, :3, 3]
            self.assertEqual(len(P), 5000)
            tree = KDTree(5000)
            for i, p in enumerate(P):
                tree.insert(p, i)
            tree.balance()
            self.assertGreater(min(tree.find_n(p, 2)[1][2] for p in P), 0.8)  # meters between middles


class Colors(unittest.TestCase):
    def test_colors_vary_and_stay_when_a_close_up_takes_over(self):
        """Rendered: six people in a row, before and after all six become full characters."""
        reset(10)
        call("biped_new", name="Ann", height=1.7, location=[40, 0, 0])
        call("crowd_cast", name="C", members=[{"object": "Ann"}], poses=16, colors=[{"material": "AnnTop", "choices": [[0.9, 0.02, 0.02, 1], [0.02, 0.9, 0.02, 1], [0.02, 0.02, 0.9, 1]]}])
        call("crowd_new", name="Row", cast="C", frames=10, seed=5, size_range=[1, 1], groups=[{"count": 1, "start": {"center": [1.3 * x, 0, 0], "radius": 0.1}, "facing_deg": -90} for x in range(6)])
        sc = bpy.context.scene
        cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
        cam.data.type, cam.data.ortho_scale = "ORTHO", 7.8
        cam.location, cam.rotation_euler = (3.25, -10, 1.15), (math.pi / 2, 0, 0)
        sc.collection.objects.link(cam)
        sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN"))
        sun.data.energy, sun.rotation_euler = 4, (1.2, 0, 0)
        sc.collection.objects.link(sun)
        sc.camera, sc.render.engine, sc.cycles.samples = cam, "CYCLES", 16
        sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = 180, 60, 100
        sc.view_settings.view_transform = "Standard"

        def chests():
            with tempfile.TemporaryDirectory() as d:
                sc.render.filepath = f"{d}/a.png"
                sc.frame_set(5)
                bpy.ops.render.render(write_still=True)
                im = bpy.data.images.load(f"{d}/a.png")
                px = np.array(im.pixels[:]).reshape(60, 180, 4)[..., :3]
                bpy.data.images.remove(im)
            return np.array([px[30:38, 15 + 30 * i - 2:15 + 30 * i + 3].mean((0, 1)) for i in range(6)])
        crowd = chests()
        self.assertGreater(crowd.max(1).min(), 0.4)
        picks = np.argmax(crowd, 1)
        self.assertGreater(len(set(picks)), 1)  # not all the same
        call("crowd_promote", crowd="Row", agents=list(range(6)))
        self.assertEqual(len(seen("Row", 5)[0]), 0)
        full = chests()
        np.testing.assert_array_equal(np.argmax(full, 1), picks)
        self.assertLess(np.abs(full - crowd).max(), 0.12)


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]] + [a for a in sys.argv[1:] if a[:1].isupper()])
