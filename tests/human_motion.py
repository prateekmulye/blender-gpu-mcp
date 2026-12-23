"""Does generated movement follow the measurements of people and the laws of motion?
Run with blender -b --factory-startup --python-exit-code 1 -P tests/human_motion.py.
 Everything is measured by human_reference.py from
evaluated bones, which shares no code with the add-on's motion engine.
Published numbers are cited where they are used."""
# proof: in-blender
import math
import os
import sys
import unittest

import bpy
from mathutils import Matrix
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", "addon"), HERE]
import human_reference as hr  # noqa: E402
from gpu_mcp_bridge import motion_human as mh  # noqa: E402
from gpu_mcp_bridge import ops  # noqa: E402

FPS = 60


def rms(a, b):
    return float(np.sqrt(np.mean((np.asarray(a) - b) ** 2)))


class Human(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.scene = bpy.context.scene
        self.scene.render.fps, self.scene.render.fps_base = FPS, 1
        self.call("biped_new", name="Ann", height=1.75)
        self.rig = bpy.data.objects["Ann"]

    def call(self, op, **a):
        return ops.OPS[op](a)

    def refuse(self, pattern, op, **a):
        with self.assertRaisesRegex(ops.OpError, pattern):
            ops.OPS[op](a)

    def gait(self, style="walk", speed=1.35, **a):
        c = self.call("gait_cycle", armature="Ann", style=style, speed=speed, **a)
        return c, hr.report(self.rig, c["cycle_frames"], speed, FPS)

    def moves(self, clip):
        P, T, R = hr.record(self.rig, range(1, clip["frames"][1] + 1))
        com = hr.center(P, T)
        return P, T, R, com, hr.wrap2(com, 1 / FPS, False) / hr.G + (0, 0, 1)

    def test_leg_joints_follow_measured_people(self):
        # curves: Moissenet 2019 (54 walkers, own error 3 to 6 degrees), peaks: Fukuchi 2017 (28 runners)
        far = []
        for style, speed, most in (("walk", 1.0, (5, 9, 6.5)), ("walk", 1.35, (5, 8, 6)), ("walk", 1.8, (5, 9, 6)),
                                   ("run", 2.5, (7, 9, 8)), ("run", 3.5, (6, 8, 8)), ("run", 4.5, (6, 8, 8))):
            c, m = self.gait(style, speed)
            want, at = mh.leg_angles(mh.rate(speed, mh.LEG), style == "run"), np.arange(c["cycle_frames"]) / c["cycle_frames"]
            for j, tol in zip(("hip", "knee", "ankle"), most):
                with self.subTest(style=style, speed=speed, joint=j):
                    far.append(rms(m[f"{j}.L"], np.interp(at, np.arange(201) / 200, np.append(want[j], want[j][0]))))
                    self.assertLess(far[-1], tol)
        self.assertLess(max(far), 9)

    def test_the_ground_pushes_as_hard_as_it_does_under_people(self):
        # force plates: 1.0 to 1.5 body weights at 1 to 3 m/s of walking, 2.0 to 2.9 at 1.5 to 6 m/s of running (PubMed 2782094)
        for speed in (1.0, 1.35):
            _, m = self.gait("walk", speed)
            self.assertGreater(m["force"][:, 2].min(), 0.5)
            self.assertTrue(1.05 < m["force"][:, 2].max() < 1.6, m["force"][:, 2].max())
        for speed in (2.5, 3.5, 4.5):
            _, m = self.gait("run", speed)
            f = m["force"][:, 2]
            self.assertGreater(f.min(), -0.08)  # the ground never pulls
            self.assertGreater((f < 0.1).mean(), 0.1)  # both feet are off the ground for a while
            self.assertTrue(2.0 < f.max() < 3.1, f.max())
            self.assertAlmostEqual(f.mean(), 1, places=2)

    def test_no_part_of_the_skin_goes_into_the_floor(self):
        """Toes used to scrape 3 cm deep right after they left the ground."""
        for style, speed in (("walk", 0.45), ("walk", 1.35), ("walk", 1.8), ("run", 2.7), ("sneak", 0.7), ("tired", 0.8)):
            c = self.call("gait_cycle", armature="Ann", style=style, speed=speed)
            low = []
            for f in range(1, c["cycle_frames"] + 1):
                self.scene.frame_set(f)
                o = bpy.data.objects["AnnBody"].evaluated_get(bpy.context.evaluated_depsgraph_get())
                co = np.empty(3 * len(o.data.vertices), np.float32)
                o.data.vertices.foreach_get("co", co)
                m = np.array(o.matrix_world)
                low.append((co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3])[:, 2].min())
            with self.subTest(style=style, speed=speed):
                self.assertGreater(min(low), -0.012)

    def test_weight_rides_over_the_planted_foot(self):
        for style in ("walk", "sneak", "tired"):
            c, m = self.gait(style, 1.0)
            n = c["cycle_frames"]
            alone = np.arange(int(0.18 * n), int(0.42 * n))  # only the left foot is down
            foot, toe = m["P"]["foot.L"][alone], m["T"]["toe.L"][alone]
            press = m["pressure"][alone]
            with self.subTest(style=style):
                self.assertGreater((foot[:, 1] + 0.09 - press[:, 1]).min(), 0)  # ahead of the heel
                self.assertGreater((press[:, 1] - toe[:, 1] + 0.05).min(), 0)  # behind the toes
                self.assertLess(np.abs(press[:, 0] - foot[:, 0]).max(), 0.08)
            self.assertTrue(0.01 < np.ptp(m["com"][:, 0]) < 0.07)  # people sway 2 to 5 cm

    def test_upper_body_counters_the_legs(self):
        c, m = self.gait("walk", 1.35)
        n = c["cycle_frames"]
        for s in "LR":
            self.assertLess(np.corrcoef(m[f"shoulder.{s}"], m[f"hip.{s}"])[0, 1], -0.8)
            self.assertTrue(16 < np.ptp(m[f"shoulder.{s}"]) < 40)  # 24.5 +- 8.5 degrees at 1.27 m/s (PMC6935151)
            self.assertTrue(15 < np.ptp(m[f"elbow.{s}"]) < 38)  # 28.1 +- 9.1
        pelvis, chest = hr.yaw(m["R"]["hips"]), hr.yaw(m["R"]["chest"])
        self.assertLess(np.corrcoef(pelvis, chest)[0, 1], -0.5)
        self.assertTrue(8 < np.ptp(chest - pelvis) < 20)  # 11.9 at 1.0 m/s, 15.3 at 1.4 (PMC5844821)
        self.assertLess(np.ptp(hr.yaw(m["R"]["head"])), 3)  # the head stays calm
        lag = np.argmax(m["elbow.L"]) - np.argmax(m["shoulder.L"])
        self.assertTrue(0 <= lag % n <= 0.12 * n)  # the forearm follows the upper arm

    def test_hands_are_loose_and_fingers_move(self):
        _, m = self.gait("walk", 1.35)
        bend = lambda n: np.degrees(np.arccos(np.clip((np.einsum("fij,fik->fjk", m["R"]["hand.L"], m["R"][n]).trace(axis1=1, axis2=2) - 1) / 2, -1, 1)))
        for f in ("index", "middle", "ring", "pinky"):
            curl = bend(f"{f}3.L")
            self.assertTrue(30 < curl.mean() < 100, curl.mean())
            self.assertGreater(np.ptp(curl), 0.5)
        self.assertGreater(bend("pinky2.L").mean(), bend("index2.L").mean())

    def test_every_style_obeys_the_same_rules(self):
        for style, speed in (("walk", 0.7), ("run", 3.0), ("sneak", 0.7), ("march", 1.3), ("tired", 0.8)):
            c, m = self.gait(style, speed)
            with self.subTest(style=style):
                self.assertLessEqual(c["slide_cm"], 0.05)
                self.assertGreater(min(m["knee.L"].min(), m["knee.R"].min()), -0.5)
                self.assertGreater(m["force"][:, 2].min(), -0.1)
                self.assertLess(m["force"][:, 2].max(), 3.2)
        self.refuse("nobody walks faster", "gait_cycle", armature="Ann", style="walk", speed=6)

    def test_loads_and_pushes_lean_the_body_the_right_way(self):
        def lean(**a):
            _, m = self.gait("walk", 1.35, **a)
            return hr.tip(m["R"]["chest"]).mean(), hr.roll(m["R"]["chest"]).mean(), m["com"][:, 0].mean(), -m["com"][:, 1].mean() + (m["P"]["foot.L"][:, 1] + m["P"]["foot.R"][:, 1]).mean() / 2
        plain = lean()
        self.assertGreater(lean(carry={"kg": 20, "where": "back"})[0], plain[0] + 5)
        self.assertLess(lean(carry={"kg": 15, "where": "front"})[0], plain[0] - 3)
        self.assertGreater(lean(carry={"kg": 12, "where": "left_hand"})[1], 4)  # left side up: away from the load
        self.assertLess(lean(carry={"kg": 12, "where": "right_hand"})[1], -4)
        # a steady push of 10% of body weight is balanced by a lean of 0.1 of the height of the mass, about 9 cm
        self.assertTrue(0.05 < -lean(push={"left": 0.1})[2] < 0.13)
        self.assertTrue(0.03 < plain[3] - lean(push={"forward": 0.1})[3] < 0.13)
        self.refuse("60%", "gait_cycle", armature="Ann", carry={"kg": 300})

    def test_a_walk_starts_turns_and_stops(self):
        c = self.call("walk_path", armature="Ann", points=[[0, -3], [3, -3]])
        self.assertLessEqual(c["slide_cm"], 0.05)
        P, _, R, com, force = self.moves(c)
        lift = min(np.argmax(P[f"foot.{s}"][:, 2] > P[f"foot.{s}"][0, 2] + 0.01) for s in "LR")
        self.assertTrue(0.02 < com[0, 1] - com[lift, 1] < 0.15)  # the weight goes first, then the foot
        self.assertGreater(force[:, 2].min(), 0.0)
        self.assertLess(force[:, 2].max(), 2.0)
        np.testing.assert_allclose(com[-1, :2], [3, -3], atol=0.05)
        ankles = P["foot.L"][-1] - P["foot.R"][-1]
        self.assertTrue(0.06 < np.linalg.norm(ankles) < 0.2)  # side by side
        self.assertLess(np.linalg.norm(com[-1] - com[-10]), 0.01)
        # it turns left: the mass leans to the inside, and the head turns before the hips
        yaw = np.unwrap(np.radians(hr.yaw(R["hips"])))
        self.assertAlmostEqual(math.degrees(yaw[-1] - yaw[0]), 90, delta=6)
        head = np.unwrap(np.radians(hr.yaw(R["head"])))
        half = math.pi / 4
        self.assertTrue(4 <= np.argmax(yaw > half) - np.argmax(head > half) <= 40)
        mid = np.argmax(yaw > half)
        near = slice(mid - 25, mid + 25)
        feet = (P["foot.L"] + P["foot.R"]) / 2
        inside = np.stack([np.cos(yaw), np.sin(yaw)], -1)
        self.assertGreater(np.sum((com - feet)[near, :2] * inside[near], -1).mean(), 0.01)

    def test_a_run_along_a_path_leaves_the_ground(self):
        c = self.call("walk_path", armature="Ann", points=[[0, -12]], style="run", speed=3.5)
        _, _, _, com, force = self.moves(c)
        self.assertGreater(force[:, 2].min(), -0.2)
        self.assertGreater((force[:, 2] < 0.15).sum(), 10)
        self.assertGreater(c["top_speed_mps"], 3.2)
        np.testing.assert_allclose(com[-1, :2], [0, -12], atol=0.06)

    def test_a_route_can_begin_behind_the_character(self):
        c = self.call("walk_path", armature="Ann", points=[[0, 2.5]])
        P, _, R, com, _ = self.moves(c)
        self.assertLessEqual(c["slide_cm"], 0.05)
        np.testing.assert_allclose(com[-1, :2], [0, 2.5], atol=0.06)
        self.assertGreater(min(hr.angles(P, _, R, s)["knee"].min() for s in "LR"), -0.5)
        self.refuse("points", "walk_path", armature="Ann", points=[])
        self.refuse("already is", "walk_path", armature="Ann", points=[[0, 0]])

    def test_a_route_is_in_world_meters_whatever_the_rig_is(self):
        def y_up():  # as Mixamo and FBX files come in
            self.rig.data.transform(Matrix.Rotation(-math.pi / 2, 4, "X"))
            self.rig.rotation_euler = (math.pi / 2, 0, 0)

        for kind, change in (("turned", lambda: setattr(self.rig, "rotation_euler", (0, 0, 2.0))), ("Y up", y_up),
                             ("small", lambda: setattr(self.rig, "scale", (0.4,) * 3)), ("moved", lambda: setattr(self.rig, "location", (1, 2, 0)))):
            with self.subTest(kind):
                self.setUp()
                change()
                bpy.context.view_layer.update()
                x, y = self.rig.location[:2]
                c = self.call("walk_path", armature="Ann", points=[[x + 1.5, y - 2]])
                P, *_ = self.moves(c)
                legs = (P["upper_leg.L"] + P["upper_leg.R"]) / 2
                np.testing.assert_allclose(legs[0, :2], [x, y], atol=0.06)
                np.testing.assert_allclose(legs[-1, :2], [x + 1.5, y - 2], atol=0.06)
                self.assertAlmostEqual(c["route_m"], 2.5, delta=0.02)
                self.assertLessEqual(c["slide_cm"], 0.05)
                self.assertLess(P["foot.L"][:, 2].min(), 0.12)

    def test_ankles_stay_in_the_range_a_loaded_ankle_has(self):
        # 38 degrees is the most the joint limits of the rigging tools allow a loaded ankle (estimate); a gait stays short of it
        for style, speed in (("walk", 1.35), ("walk", 1.8), ("sneak", 0.7), ("tired", 0.8), ("march", 1.3), ("run", 3.0)):
            with self.subTest(style=style, speed=speed):
                _, m = self.gait(style, speed)
                self.assertLess(max(m[f"ankle.{s}"].max() for s in "LR"), 36)

    def look(self, frames):
        rows = []
        for f in frames:
            self.scene.frame_set(int(f))
            ev = self.rig.evaluated_get(bpy.context.evaluated_depsgraph_get())
            mw = ev.matrix_world
            e = {s: ev.pose.bones[f"eye.{s}"] for s in "LR"}
            line = np.mean([np.array((mw.to_3x3() @ (b.tail - b.head)).normalized()) for b in e.values()], axis=0)
            rest = self.rig.data.bones["head"].matrix_local.to_3x3()
            head = np.array(mw.to_3x3() @ ev.pose.bones["head"].matrix.to_3x3() @ rest.inverted())[:, 1] * -1
            rows.append((np.mean([np.array(mw @ b.head) for b in e.values()], axis=0), line / np.linalg.norm(line), head))
        return [np.array(x) for x in zip(*rows)]

    def test_eyes_jump_first_and_the_head_follows(self):
        self.scene.frame_end = 240
        self.call("gait_cycle", armature="Ann", style="idle", name="Stand")
        before = hr.record(self.rig, range(1, 200, 20))[0]
        spots = {80: np.array([2.4, -2.0, 1.7]), 160: np.array([-0.5, -3.0, 0.4])}
        out = self.call("look_at", armature="Ann", targets=[{"ahead": True}] + [{"frame": f, "at": list(map(float, p))} for f, p in spots.items()], liveliness=0)
        self.assertEqual(out["eyes"], "bones")
        eye, line, head = self.look(range(1, 241))
        turn = lambda v: np.degrees(np.arctan2(v[:, 0], -v[:, 1]))
        off = lambda a, b: np.degrees(np.arccos(np.clip(np.sum(a * b, -1), -1, 1)))
        for f, p in spots.items():
            aim = p - eye[f + 25:f + 75]
            self.assertLess(off(line[f + 25:f + 75], aim / np.linalg.norm(aim, axis=1)[:, None]).max(), 1.0)
        i = 79  # frame 80
        size = turn(line)[i + 40] - turn(line)[i - 1]
        there = np.argmax(turn(line)[i:] - turn(line)[i - 1] > 0.9 * size)
        self.assertTrue(3 <= there <= 10, there)  # 40 to 50 degrees take about 0.12 s (main sequence of saccades)
        slow = np.argmax(turn(head)[i:] - turn(head)[i - 1] > 0.5 * (turn(head)[i + 60] - turn(head)[i - 1]))
        self.assertGreater(slow, there)  # the head is still on its way
        self.assertGreater(turn(head)[i + 60], 15)
        self.assertLess(off(line, head).max(), 36)  # eyes never roll further than people's
        after = hr.record(self.rig, range(1, 200, 20))[0]
        for b in ("hips", "foot.L", "hand.R"):
            np.testing.assert_allclose(before[b], after[b], atol=1e-5)  # the body goes on as it was
        tracks = [t.name for t in self.rig.animation_data.nla_tracks]
        self.call("look_at", armature="Ann", targets=[{"ahead": True}])
        self.assertEqual([t.name for t in self.rig.animation_data.nla_tracks], tracks)  # replaced, not piled up

    def test_a_held_look_survives_a_walk_and_blinks_come_at_a_human_rate(self):
        self.scene.frame_end = 3600
        self.call("gait_cycle", armature="Ann", style="walk", name="W")
        self.call("clip_use", armature="Ann", clip="W", until=3600, travel=False)
        out = self.call("look_at", armature="Ann", targets=[{"at": [0.5, -4, 1.5]}])
        self.assertTrue(10 <= out["blinks"] <= 26, out["blinks"])  # one minute; people average 17 (PMC8500445)
        eye, line, head = self.look(range(200, 400, 3))
        aim = np.array([0.5, -4, 1.5]) - eye
        off = np.degrees(np.arccos(np.clip(np.sum(line * aim / np.linalg.norm(aim, axis=1)[:, None], -1), -1, 1)))
        self.assertLess(np.median(off), 1.5)
        lid = next(o for o in self.rig.children if o.data.shape_keys).data.shape_keys
        shut = []
        for f in range(1, 1200):
            self.scene.frame_set(f)
            shut.append(lid.evaluated_get(bpy.context.evaluated_depsgraph_get()).key_blocks["blink.L"].value)
        shut = np.array(shut)
        self.assertGreater(shut.max(), 0.95)
        runs = np.diff(np.flatnonzero(np.diff((shut > 0.5).astype(int))))[::2] / FPS
        self.assertTrue(((runs > 0.05) & (runs < 0.35)).all(), runs)  # a blink lasts 0.1 to 0.3 s

    def test_a_look_follows_moving_things_and_refuses_the_impossible(self):
        self.scene.frame_end = 120
        ball = bpy.data.objects.new("Ball", None)
        self.scene.collection.objects.link(ball)
        for f, x in ((1, -1.5), (120, 1.5)):
            ball.location = (x, -2.5, 1.6)
            ball.keyframe_insert("location", frame=f)
        self.call("look_at", armature="Ann", targets=[{"object": "Ball"}], liveliness=0)
        eye, line, _ = self.look([20, 60, 110])
        for f, e, d in zip((20, 60, 110), eye, line):
            self.scene.frame_set(f)
            aim = np.array(ball.matrix_world.translation) - e
            self.assertLess(math.degrees(math.acos(min(float(d @ aim) / np.linalg.norm(aim), 1))), 1)
        self.refuse("turn the character", "look_at", armature="Ann", targets=[{"at": [0, 3, 1.6]}])
        self.refuse("exactly one", "look_at", armature="Ann", targets=[{"frame": 1}])


if __name__ == "__main__":
    result = unittest.main(argv=[sys.argv[0]], exit=False).result
    sys.exit(not result.wasSuccessful())
