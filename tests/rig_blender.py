"""Rigging tools against known answers in real Blender.
Run with blender -b --factory-startup --python-exit-code 1 -P tests/rig_blender.py [-- test names].

Everything is read from the bones Blender itself evaluates, never from the
numbers the tools worked out."""
# proof: in-blender
import json
import math
import random
import struct
import sys
import tempfile
import unittest
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Quaternion, Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
from gpu_mcp_bridge import ops
from gpu_mcp_bridge.motion_human import JOINT_LIMITS

SIDES = ("L", "R")
UP = Vector((0, 0, 1))


def call(tool, **args):
    return ops.OPS[tool](args)


def shown(o):
    bpy.context.view_layer.update()
    return o.evaluated_get(bpy.context.evaluated_depsgraph_get())


def at(frame):
    bpy.context.scene.frame_set(frame)


class Man:
    """A character and where its skeleton really is, in the world."""

    def __init__(self, name="Ann", odd=False, rig=True, **kw):
        call("biped_new", name=name, **kw)
        self.name, self.rig = name, bpy.data.objects[name]
        self.role = call("rig_map", armature=name)["map"]
        self.role.update({b.name: b.name for b in self.rig.data.bones if b.name[-3:-2].isdigit()})  # fingers
        if odd:
            self.rename()
        self.rest = {n: b.matrix_local.copy() for n, b in self.rig.data.bones.items()}
        if rig:
            self.built = call("control_rig", armature=name)

    def rename(self):
        """The same body the way Mixamo files arrive: other names, centimeters, Y up, bones rolled anyhow."""
        bpy.context.view_layer.objects.active = self.rig
        bpy.ops.object.mode_set(mode="EDIT")
        dice = random.Random(3)
        for b in self.rig.data.edit_bones:
            b.roll += dice.uniform(-3, 3)
        bpy.ops.object.mode_set(mode="OBJECT")
        for b in list(self.rig.data.bones):
            b.name = "mixamorig:" + b.name
        new = lambda v: [new(x) for x in v] if isinstance(v, list) else "mixamorig:" + v
        self.role = {k: new(v) for k, v in self.role.items()}
        self.rig.data.transform(Matrix.Rotation(-math.pi / 2, 4, "X") @ Matrix.Scale(100, 4))
        self.rig.scale, self.rig.rotation_euler, self.rig.location = (0.01,) * 3, (math.pi / 2, 0, 0.7), (2, -1, 0.3)
        self.rig.data.pop("bgmcp_rig_map", None)
        self.role = call("rig_map", armature=self.name, map={k: v for k, v in self.role.items() if not k[-3:-2].isdigit()})["map"] | {k: v for k, v in self.role.items() if k[-3:-2].isdigit()}

    def m(self, part):
        return self.rig.matrix_world @ shown(self.rig).pose.bones[self.role[part]].matrix

    def head(self, part):
        return self.m(part).translation

    def tail(self, part):
        return self.rig.matrix_world @ shown(self.rig).pose.bones[self.role[part]].tail

    def ways(self):
        turn = self.rig.matrix_world.to_3x3()
        left = (self.head("upper_leg.L") - self.head("upper_leg.R"))
        left = (left - left.dot(UP) * UP).normalized()
        return left, left.cross(UP), turn

    def keys(self, frame, **controls):
        return call("control_keys", armature=self.name, keys=[{"frame": frame, "controls": {k.replace("_L", ".L").replace("_R", ".R"): v for k, v in controls.items()}}])

    def bones(self):
        out = []
        for v in self.role.values():
            out += v if isinstance(v, list) else [v]
        return out

    def pose(self, frame=None):
        if frame is not None:
            at(frame)
        ev = shown(self.rig)
        return {n: self.rig.matrix_world @ ev.pose.bones[n].matrix for n in self.bones()}


def apart(a, b, names=None):
    """Largest distance in mm and turn in degrees between two poses."""
    names = names or a.keys()
    mm = max((a[n].translation - b[n].translation).length for n in names) * 1000
    turn = lambda x, y: math.degrees(x.to_3x3().normalized().to_quaternion().rotation_difference(y.to_3x3().normalized().to_quaternion()).angle)
    deg = max(min(t, 360 - t) for t in (turn(a[n], b[n]) for n in names))
    return mm, deg


class Base(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.context.scene.render.fps = 24
        self.dir = tempfile.TemporaryDirectory(prefix="bgmcp-rig-")
        ops.WORKSPACE = self.dir.name
        self.addCleanup(self.dir.cleanup)

    def refused(self, tool, **args):
        with self.assertRaises(ops.OpError, msg=f"{tool} {args}") as e:
            call(tool, **args)
        return str(e.exception)


class ControlRig(Base):
    def test_build_and_remove(self):
        for odd in (False, True):
            with self.subTest(odd=odd):
                self.setUp()
                man = Man(odd=odd, rig=False)
                groups = [(c.name, c.is_visible) for c in man.rig.data.collections_all]
                before = man.pose()
                built = call("control_rig", armature="Ann")
                self.assertEqual(built["limbs"], ["arm.L", "leg.L", "arm.R", "leg.R"])
                moved = apart(before, man.pose())
                print(f"control rig: {built['bones_added']} bones, rest pose moved {moved[0]:.4f} mm")
                self.assertLess(moved[0], 0.05)
                self.assertLess(moved[1], 0.02)
                self.assertIn("already has a control rig", self.refused("control_rig", armature="Ann"))
                call("control_rig", armature="Ann", remove=True)
                self.assertEqual(list(man.rig.data.bones.keys()), list(man.rest))
                self.assertLess(max(abs(x) for n, m in man.rest.items() for row in (man.rig.data.bones[n].matrix_local - m) for x in row), 1e-3 if odd else 1e-6)
                self.assertEqual([(c.name, c.is_visible) for c in man.rig.data.collections_all], groups)
                self.assertFalse(man.rig.animation_data and len(man.rig.animation_data.drivers))
                self.assertFalse(any(len(pb.constraints) for pb in man.rig.pose.bones))

    def test_hands_and_feet_arrive(self):
        for odd in (False, True):
            with self.subTest(odd=odd):
                self.setUp()
                man = Man(odd=odd)
                left, front, _ = man.ways()
                leg = man.head("upper_leg.L").z - man.head("foot.L").z
                misses = []
                for s, out in zip(SIDES, (left, -left)):
                    step = man.head(f"foot.{s}") + 0.3 * leg * front + 0.25 * leg * UP
                    man.keys(10, **{f"foot_{s}": {"at": list(step)}})
                    at(10)
                    misses.append((man.head(f"foot.{s}") - step).length)
                    knee = man.head(f"lower_leg.{s}") - (man.head(f"upper_leg.{s}") + man.head(f"foot.{s}")) / 2
                    self.assertGreater(knee.dot(front), 0.1 * leg, "knees bend forward")
                    man.keys(10, **{f"foot_{s}": {"move": [0, 0, 0]}})
                    top = man.head(f"upper_arm.{s}")
                    for frame, way in ((10, (0, 0.5, 0)), (20, (-0.15, 0.28, 0.2)), (30, (0.05, 0.1, -0.5)), (40, (-0.35, 0.35, 0))):
                        goal = top + leg * (way[0] * out + way[1] * front + way[2] * UP)
                        r = man.keys(frame, **{f"hand_{s}": {"at": list(goal)}})
                        self.assertNotIn("stopped_by_joint_limits", r)
                        at(frame)
                        misses.append((man.head(f"hand.{s}") - goal).length)
                        elbow = man.head(f"lower_arm.{s}") - (top + man.head(f"hand.{s}")) / 2
                        self.assertGreater(-elbow.dot(front) - elbow.dot(UP), 0, "elbows point down or back")
                        wrist = (man.head(f"hand.{s}") - man.head(f"lower_arm.{s}")).angle(man.tail(f"hand.{s}") - man.head(f"hand.{s}"))
                        self.assertLess(math.degrees(wrist), 15, "the hand stays in line with the forearm")
                print(f"hands and feet arrive within {1000 * max(misses):.3f} mm")
                self.assertLess(max(misses), 5e-4)
                far = man.head("upper_arm.L") + 3 * leg * left
                self.assertEqual(man.keys(50, hand_L={"at": list(far)})["out_of_reach"][0]["limb"], "arm.L")

    def test_crouch_keeps_feet(self):
        man = Man()
        feet = {s: man.head(f"foot.{s}").copy() for s in SIDES}
        hips = man.head("hips").z
        man.keys(1, body={"move": [0, 0, 0]})
        man.keys(20, body={"move": [0.05, -0.05, -0.25]})
        slide = 0
        for f in range(1, 21):
            at(f)
            slide = max(slide, *((man.head(f"foot.{s}") - feet[s]).length for s in SIDES))
        self.assertAlmostEqual(hips - man.head("hips").z, 0.25, 4)
        self.assertLess(slide, 5e-4)

    def test_foot_roll(self):
        man = Man()
        for s in SIDES:
            tip, ball, ankle = man.tail(f"toe.{s}").copy(), man.head(f"toe.{s}").copy(), man.head(f"foot.{s}").copy()
            out = man.ways()[0] * (1 if s == "L" else -1)
            foot = lambda **v: man.keys(1, **{f"foot_{s}": {"set": v}})
            foot(roll=40)
            self.assertLess((man.head(f"toe.{s}") - ball).length, 5e-4, "the ball stays down")
            self.assertGreater(man.head(f"foot.{s}").z - ankle.z, 0.05)
            foot(roll=80)
            self.assertLess((man.tail(f"toe.{s}") - tip).length, 0.02, "the tip stays down")
            self.assertGreater(man.head(f"toe.{s}").z - ball.z, 0.02)
            foot(roll=-20)
            self.assertGreater(man.tail(f"toe.{s}").z - tip.z, 0.05)
            foot(roll=0, bank=25)
            self.assertGreater((man.head(f"foot.{s}") - ankle).dot(out), 0.02)
            foot(bank=0)

    def test_fingers(self):
        man = Man()
        for s in SIDES:
            wrist = lambda: man.head(f"hand.{s}")
            local = lambda f: man.m(f"hand.{s}").inverted() @ man.tail(f"{f}3.{s}")
            open_ = {f: local(f) for f in ("index", "middle", "ring", "pinky", "thumb")}
            reach = (man.tail(f"middle3.{s}") - wrist()).length
            hub = lambda **v: man.keys(1, **{f"fingers_{s}": {"set": v}})
            hub(fist=1)
            self.assertLess((man.tail(f"middle3.{s}") - wrist()).length, 0.55 * reach)
            down = man.m(f"hand.{s}").to_3x3() @ (local("middle") - open_["middle"])
            self.assertLess(down.normalized().z, 0, "fingers close towards the palm, which faces down")
            hub(fist=0, spread=1)
            wide = lambda a, b, d: (d[a] - d[b]).length
            fan = {f: local(f) for f in open_}
            self.assertGreater(wide("index", "pinky", fan), 1.4 * wide("index", "pinky", open_))
            self.assertGreater(wide("thumb", "index", fan), wide("thumb", "index", open_))
            hub(spread=0, index=0.9)
            self.assertLess((local("ring") - open_["ring"]).length, 1e-5)
            self.assertGreater((local("index") - open_["index"]).length, 0.02)

    def test_limits_hold(self):
        man = Man()
        r = man.keys(1, **{"lower_leg_L": {"turn_deg": [-60, 0, 0]}, "lower_arm_R": {"turn_deg": [220, 0, 0]}, "head": {"turn_deg": [0, 170, 0]}})
        self.assertEqual({x["control"] for x in r["stopped_by_joint_limits"]}, {"lower_leg.L", "lower_arm.R", "head"})
        at(1)
        bend = lambda a, b, c: math.degrees((man.head(b) - man.head(a)).angle(man.head(c) - man.head(b)))
        self.assertLess(bend("upper_leg.L", "lower_leg.L", "foot.L"), -JOINT_LIMITS["lower_leg"][0][0] + 1)
        self.assertLess(bend("upper_arm.R", "lower_arm.R", "hand.R"), JOINT_LIMITS["lower_arm"][0][1] + 1)
        call("rig_switch", armature="Ann", limits=False)
        self.assertGreater(bend("upper_leg.L", "lower_leg.L", "foot.L"), 55)
        self.assertEqual(call("rig_info", armature="Ann")["beyond_joint_limits"], [])
        # a placed hand cannot be twisted off its wrist either
        call("rig_switch", armature="Ann", limits=True)
        r = man.keys(5, hand_L={"at": list(man.head("upper_arm.L") + Vector((0.1, -0.4, 0))), "turn_deg": [0, 0, 170]})
        self.assertIn("hand.L", {x["control"] for x in r["stopped_by_joint_limits"]})
        wrist = (man.head("hand.L") - man.head("lower_arm.L")).angle(man.tail("hand.L") - man.head("hand.L"))
        self.assertLess(math.degrees(wrist), JOINT_LIMITS["hand"][0][1] + 5)

    def test_eyes_and_stretch(self):
        man = Man()
        spot = Vector((1.2, -3, 1.2))
        man.keys(1, look={"at": list(spot)}, head={"turn_deg": [0, 15, 5]})
        for s in SIDES:
            m = man.rig.matrix_world @ shown(man.rig).pose.bones[f"eye.{s}"].matrix
            off = math.degrees(m.to_3x3().col[1].angle(spot - m.translation))
            self.assertLess(off, 1)
        goal = man.head("upper_arm.L") + Vector((0.8, 0, 0))
        man.keys(2, hand_L={"at": list(goal)}, settings={"set": {"arm_stretch.L": 1}})
        at(2)
        self.assertLess((man.head("hand.L") - goal).length, 1e-3)

    def test_refusals_change_nothing(self):
        man = Man()
        state = lambda: (len(bpy.data.actions), man.rig.animation_data.action, [round(x, 6) for pb in man.rig.pose.bones for x in (*pb.location, *pb.rotation_euler)])
        before = state()
        for keys in ([{"frame": 1, "controls": {"nose": {"at": [0, 0, 0]}}}], [{"frame": 1, "controls": {"spine1": {"at": [0, 0, 0]}}}], [{"frame": 1, "controls": {"elbow.L": {"turn_deg": [0, 0, 0]}}}],
                     [{"frame": 1, "controls": {"foot.L": {"set": {"roll": 500}}}}], [{"frame": 1, "controls": {"foot.L": {"set": {"wings": 1}}}}], [{"frame": 1, "controls": {"hand.L": {"at": [0, 0, 1], "move": [0, 0, 1]}}}],
                     [{"frame": 1, "controls": {"hand.L": {"space": "moon"}}}], [{"frame": 5, "controls": {"body": {"move": [0, 0, 0]}}}, {"frame": 1, "controls": {"body": {"move": [0, 0, 0]}}}], []):
            self.refused("control_keys", armature="Ann", keys=keys)
        self.refused("rig_switch", armature="Ann")
        self.refused("rig_switch", armature="Ann", limbs=["arm.L"])
        self.refused("rig_switch", armature="Ann", limbs=["tail"], to="ik")
        self.refused("rig_switch", armature="Ann", control="spine1", space="head")
        self.refused("rig_transfer", armature="Ann", to="controls", clip="Nope")
        self.refused("rig_transfer", armature="Ann", to="clip", legs="ik")
        self.assertEqual(state(), before)
        call("armature_new", name="Stick", bones=[{"name": "A", "head": [0, 0, 0], "tail": [0, 0, 1]}])
        self.refused("control_rig", armature="Stick")
        self.assertEqual(len(bpy.data.objects["Stick"].data.bones), 1)


class Moving(Base):
    def test_clips_both_ways(self):
        for odd in (False, True):
            with self.subTest(odd=odd):
                self.setUp()
                man = Man(odd=odd)
                left, front, _ = man.ways()
                spot = man.rig.location
                go = lambda *p: [[spot.x + a * front.x + b * left.x, spot.y + a * front.y + b * left.y] for a, b in p]
                call("gait_cycle", armature="Ann", name="Run", style="run")
                clips = {"Run": (("fk", "ik"), ("ik", "fk"))}
                if not odd:
                    call("walk_path", armature="Ann", name="Path", points=go((2, 0), (3, 1.5)))
                    clips["Path"] = (("ik", "ik"),)
                for clip, ways in clips.items():
                    call("rig_switch", armature="Ann", controls=False)
                    man.rig.animation_data.action = bpy.data.actions[clip]
                    man.rig.animation_data.action_slot = bpy.data.actions[clip].slots[0]
                    n = call("motion_info", clip=clip)["frames"][1]
                    frames = range(1, n + 1, max(1, n // 12))
                    want = {f: man.pose(f) for f in frames}
                    for arms, legs in ways:
                        r = call("rig_transfer", armature="Ann", to="controls", clip=clip, arms=arms, legs=legs, name=f"{clip}_{arms}{legs}")
                        gaps = [apart(want[f], man.pose(f)) for f in frames]
                        mm, deg = (max(g[i] for g in gaps) for i in (0, 1))
                        print(f"{clip} on the controls, arms {arms} legs {legs}: within {mm:.2f} mm, {deg:.2f} degrees")
                        self.assertNotIn("stopped_by_joint_limits", r)
                        self.assertLess(mm, 1)
                        self.assertLess(deg, 0.5)
                    back = call("rig_transfer", armature="Ann", to="clip", name=f"{clip}Back")
                    self.assertEqual(back["loop"], clip == "Run")
                    self.assertLess(back["slide_cm"], 0.1)
                    gaps = [apart(want[f], man.pose(f)) for f in frames]
                    self.assertLess(max(g[0] for g in gaps), 1)

    def test_controls_play_on_another_body(self):
        man = Man()
        man.keys(1, hand_L={"at": [0.35, -0.4, 1.5]})
        man.keys(20, hand_L={"at": [0.2, -0.45, 1.2]}, body={"move": [0, 0, -0.1]})
        call("rig_transfer", armature="Ann", to="clip", name="Reach")
        other = Man("Bo", rig=False, height=1.4, location=[2, 0, 0])
        r = call("clip_use", armature="Bo", clip="Reach", start=1)
        at(20)
        k = (other.head("upper_leg.L").z - other.head("foot.L").z)
        self.assertGreater(k, 0.3)
        turn = lambda m: (m.head("hand.L") - m.head("lower_arm.L")).normalized()
        self.assertLess(math.degrees(turn(man).angle(turn(other))), 1)
        self.assertTrue(r)

    def test_edit_a_walk(self):
        """Copied onto the controls with few keys, a walk is still that walk, and one hand can be changed."""
        man = Man()
        call("gait_cycle", armature="Ann", name="Walk", style="walk")
        full = call("rig_transfer", armature="Ann", to="controls", clip="Walk", name="Full")
        few = call("rig_transfer", armature="Ann", to="controls", clip="Walk", name="Few", simplify_mm=2)
        print(f"walk with {few['keys']} keys instead of {full['keys']}: within {few['largest_difference']['mm']} mm")
        self.assertLess(few["keys"], full["keys"] / 2)
        self.assertLess(few["largest_difference"]["mm"], 10)
        # more on top of the walk: head turned all the way through, one hand raised from the middle on
        call("rig_transfer", armature="Ann", to="controls", clip="Walk", name="Mine", arms="ik")
        before = {f: man.pose(f) for f in range(1, 26, 4)}
        call("control_keys", armature="Ann", on_top=True, keys=[{"frame": 9, "controls": {"head": {"turn_deg": [0, 25, 0]}, "hand.R": {"move": [0, 0, 0]}}}, {"frame": 17, "controls": {"head": {"turn_deg": [0, 25, 0]}, "hand.R": {"move": [0, 0, -0.1]}}}])
        legs = [man.role[f"{x}.{s}"] for x in ("upper_leg", "lower_leg", "foot", "toe") for s in SIDES]
        for f, was in before.items():
            now = man.pose(f)
            self.assertLess(apart(was, now, legs)[0], 1e-3, "the legs keep walking")
            self.assertAlmostEqual(apart(was, now, [man.role["head"]])[1], 25, delta=0.1)
            shift = (now[man.role["hand.R"]].translation - was[man.role["hand.R"]].translation).length
            self.assertAlmostEqual(shift, 0 if f <= 9 else 0.1 if f >= 17 else 0.05, delta=1e-3)
        self.refused("control_keys", armature="Ann", on_top=True, keys=[{"frame": 1, "controls": {"settings": {"set": {"head_free": 1}}}}])

    def test_switching_does_not_jump(self):
        man = Man()
        call("gait_cycle", armature="Ann", name="Run", style="run")
        call("rig_transfer", armature="Ann", to="controls", clip="Run")
        worst = 0
        for limb in ("arm.L", "leg.L", "arm.R", "leg.R"):
            for frame, to in ((4, "ik"), (7, "fk"), (11, "ik"), (14, "fk")):
                before = man.pose(frame)
                r = call("rig_switch", armature="Ann", limbs=[limb], to=to, frame=frame)
                gap = apart(before, man.pose(frame))
                self.assertNotIn("warning", r)
                worst = max(worst, gap[0])
                self.assertLess(gap[1], 0.5)
        print(f"IK and FK switches move the body by at most {worst:.3f} mm")
        self.assertLess(worst, 0.5)

    def test_spaces(self):
        man = Man()
        man.keys(1, hand_L={"at": [0.3, -0.4, 1.3]})
        for i, space in enumerate(("chest", "head", "body", "root")):
            f = 10 * (i + 1)
            before = man.pose(f)
            call("rig_switch", armature="Ann", control="hand.L", space=space, frame=f)
            self.assertLess(apart(before, man.pose(f))[0], 0.1)
        call("rig_switch", armature="Ann", control="hand.L", space="chest", frame=60)
        man.keys(60, body={"turn_deg": [0, 0, 0]})
        a = man.m("spine" if isinstance(man.role["spine"], str) else "neck").inverted() @ man.m("hand.L")
        man.keys(70, body={"turn_deg": [0, 0, 40]})
        at(70)
        b = man.m("neck").inverted() @ man.m("hand.L")
        self.assertLess((a.translation - b.translation).length, 5e-4, "the hand rides along with the chest")

    def test_clips_still_work(self):
        """The skeleton under the controls plays plain clips exactly as without them."""
        seen = []
        for rigged in (False, True):
            self.setUp()
            man = Man(rig=rigged)
            call("gait_cycle", armature="Ann", name="Walk", style="walk")
            if rigged:
                man.keys(1, body={"move": [0, 0, -0.2]})
            r = call("clip_use", armature="Ann", clip="Walk", start=1)
            self.assertEqual("controls" in r, rigged)
            seen.append(man.pose(8))
        self.assertLess(apart(*seen)[0], 0.01)
        call("rig_switch", armature="Ann", controls=True)
        self.assertIn("control", self.refused("look_at", armature="Ann", start=1, end=40, targets=[{"frame": 1, "at": [0, -3, 1.5]}]))

    def test_export_leaves_controls_out(self):
        man = Man()
        man.keys(1, hand_L={"at": [0.3, -0.4, 1.3]})
        man.keys(12, hand_L={"at": [0.3, -0.2, 1.5]})
        bpy.ops.mesh.primitive_cube_add(size=0.2)
        bpy.context.object.name = "Crate"
        call("custom_props", target="objects/Crate", set=[{"name": "health", "value": 80, "min": 0, "max": 100}, {"name": "kind", "value": "loot"}])
        call("export_gltf", output=f"{ops.WORKSPACE}/man.glb")
        raw = (Path(ops.WORKSPACE) / "man.glb").read_bytes()
        doc = json.loads(raw[20:20 + struct.unpack("<I", raw[12:16])[0]])
        nodes = {n["name"]: n for n in doc["nodes"]}
        self.assertFalse([n for n in nodes if n.startswith(("c_", "m_"))])
        self.assertEqual(nodes["Crate"]["extras"], {"health": 80, "kind": "loot"})
        moved = {doc["nodes"][c["target"]["node"]]["name"] for a in doc["animations"] for c in a["channels"]}
        self.assertIn(man.role["lower_arm.L"], moved)


class Drivers(Base):
    def cube(self, name, **kw):
        bpy.ops.mesh.primitive_cube_add()
        o = bpy.context.object
        o.name = name
        for k, v in kw.items():
            setattr(o, k, v)
        return o

    def test_drivers(self):
        door, hero = self.cube("Door"), self.cube("Hero", location=(5, 0, 0))
        call("custom_props", target="objects/Door", set=[{"name": "open", "value": 0.0, "min": 0, "max": 1}])
        call("driver", target="objects/Door", prop="rotation_euler", index=2, **{"from": [{"target": "objects/Door", "prop": "open"}], "map": [[0, 0], [1, 90]]})
        call("animate", target="objects/Door", prop="open", keys=[[1, 0], [21, 1]], interpolation="LINEAR")
        for f, deg in ((1, 0), (11, 45), (21, 90)):
            at(f)
            self.assertAlmostEqual(math.degrees(shown(door).rotation_euler.z), deg, 3)
        call("driver", target="objects/Door", prop="scale", index=0, **{"from": [{"distance": ["Door", "Hero"]}], "map": [[1, 3], [5, 1]]})
        for x, want in ((5, 1), (3, 2), (1, 3), (0.2, 3), (9, 1)):
            hero.location.x = x
            self.assertAlmostEqual(shown(door).scale.x, want, 4)
        call("driver", target="objects/Door", prop="location", index=2, **{"from": [{"object": "Hero", "channel": "ROT_Z"}], "map": [[0, 0], [90, 2]]})
        hero.rotation_euler.z = math.radians(45)
        self.assertAlmostEqual(shown(door).location.z, 1, 4)
        # several at once
        a, b, goal = self.cube("A", location=(1, 0, 0)), self.cube("B", location=(4, 0, 0)), self.cube("Goal")
        for how, want in (("average", 2.5), ("sum", 5), ("min", 1), ("max", 4)):
            call("driver", target="objects/Goal", prop="location", index=0, combine=how, replace=True, **{"from": [{"object": n, "channel": "LOC_X"} for n in "AB"]})
            self.assertAlmostEqual(shown(goal).location.x, want, 4)
        self.assertEqual({d["how"] for d in call("driver", action="list", target="objects/Door")["drivers"]}, {"average"})
        self.assertFalse(any(f.driver.type == "SCRIPTED" for o in bpy.data.objects if o.animation_data for f in o.animation_data.drivers))
        call("driver", action="remove", target="objects/Door", prop="scale", index=0)
        self.assertEqual(call("driver", action="list", target="objects/Door")["total"], 2)

    def test_driver_refusals(self):
        self.cube("Door"), self.cube("Hero")
        call("custom_props", target="objects/Door", set=[{"name": "open", "value": 0.0}])
        read = {"from": [{"target": "objects/Door", "prop": "open"}]}
        call("driver", target="objects/Door", prop="location", index=0, **read)
        for args, word in (({"prop": "location", "index": 0, **read}, "already has a driver"), ({"prop": "open", "from": [{"target": "objects/Door", "prop": "location", "index": 0}]}, "circle"),
                           ({"prop": "open", **read}, "circle"), ({"prop": "location", "index": 1, "from": [{"object": "Door", "channel": "LOC_X"}]}, "circle"), ({"prop": "name", **read}, "not a number"),
                           ({"prop": "location", **read}, "3 parts"), ({"prop": "wings", **read}, "no setting"), ({"prop": "scale", "index": 0, "from": []}, "1 to 16"),
                           ({"prop": "scale", "index": 0, "from": [{"object": "Hero", "channel": "LOC_X"}, {"object": "Hero", "channel": "ROT_X"}]}, "mixes"),
                           ({"prop": "scale", "index": 0, "from": [{"object": "Hero"}]}, "channel"), ({"prop": "scale", "index": 0, "map": [[1, 0], [1, 2]], **read}, "rise")):
            self.assertIn(word, self.refused("driver", target="objects/Door", **args))
        self.assertEqual(call("driver", action="list", target="objects/Door")["total"], 1)

    def test_custom_props(self):
        o = self.cube("Crate")
        rows = call("custom_props", target="objects/Crate", set=[
            {"name": "health", "value": 80, "min": 0, "max": 100, "description": "hit points"}, {"name": "weight", "value": 2.5}, {"name": "locked", "value": True},
            {"name": "label", "value": "loot"}, {"name": "tint", "value": [1, 0.5, 0], "kind": "color"}, {"name": "state", "value": "open", "options": ["shut", "open"]}])["properties"]
        got = {r["name"]: r for r in rows}
        self.assertEqual((o["health"], o["weight"], o["locked"], o["label"], list(o["tint"]), o["state"]), (80, 2.5, True, "loot", [1, 0.5, 0], 1))
        self.assertEqual((got["health"]["min"], got["health"]["max"], got["health"]["description"]), (0, 100, "hit points"))
        path = str(Path(ops.WORKSPACE) / "x.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        self.assertEqual({r["name"]: r for r in call("custom_props", target="objects/Crate")["properties"]}, got, "kept in the file")
        for row in ({"name": "location", "value": 1}, {"name": "bgmcp_x", "value": 1}, {"name": "health", "value": 300, "max": 100}, {"name": "a\"]", "value": 1}, {"name": "x", "value": {"a": 1}},
                    {"name": "x", "value": "z", "options": ["a", "b"]}, {"name": "x", "value": float("nan")}):
            self.refused("custom_props", target="objects/Crate", set=[row])
        call("custom_props", target="objects/Crate", remove=["label"])
        self.assertNotIn("label", bpy.data.objects["Crate"])


class Poses(Base):
    def test_save_apply_mirror(self):
        for controls in (True, False):
            with self.subTest(controls=controls):
                self.setUp()
                man = Man(rig=controls)
                if controls:
                    man.keys(1, hand_L={"at": [0.3, -0.35, 1.55]}, fingers_L={"set": {"fist": 0.8}}, body={"move": [0.05, 0, -0.1]}, head={"turn_deg": [10, 20, 5]}, foot_R={"move": [-0.1, -0.1, 0]})
                else:
                    dice = random.Random(5)
                    for n in man.bones():
                        man.rig.pose.bones[n].rotation_mode = "QUATERNION"
                        man.rig.pose.bones[n].rotation_quaternion = Quaternion([dice.uniform(-1, 1) for _ in range(3)], 0.5)
                    man.rig.pose.bones[man.role["hips"]].location = (0.1, 0.05, -0.03)
                want = man.pose()
                call("pose_library", action="save", armature="Ann", name="Wave", description="one hand up")
                self.assertTrue(bpy.data.actions["Wave"].asset_data, "it is a Blender pose asset")
                call("pose_library", action="apply", armature="Ann", name="Wave", mirror=True, frame=30)
                got = man.pose(30)
                worst = 0
                for part, bone in man.role.items():
                    for i, n in enumerate(bone if isinstance(bone, list) else [bone]):
                        twin = man.role[part[:-1] + {"L": "R", "R": "L"}[part[-1]]] if part[-2:] in (".L", ".R") else bone
                        twin = twin[i] if isinstance(twin, list) else twin
                        a, b = want[n].translation, got[twin].translation
                        worst = max(worst, (Vector((-a.x, a.y, a.z)) - b).length * 1000)
                print(f"mirrored pose, {'controls' if controls else 'bones'}: joints within {worst:.3f} mm of a true mirror image")
                self.assertLess(worst, 0.5, "left and right swap exactly")
                call("pose_library", action="apply", armature="Ann", name="Wave", frame=40)
                self.assertLess(apart(want, man.pose(40))[0], 0.05)

    def test_amount_parts_and_sizes(self):
        man = Man(rig=False)
        arm = man.rig.pose.bones[man.role["upper_arm.L"]]
        arm.rotation_mode = "QUATERNION"
        arm.rotation_quaternion = Quaternion((1, 0, 0), math.radians(60))
        leg = man.rig.pose.bones[man.role["upper_leg.L"]]
        leg.rotation_mode = "QUATERNION"
        leg.rotation_quaternion = Quaternion((1, 0, 0), math.radians(40))
        man.rig.pose.bones[man.role["hips"]].location = (0, -0.2, 0)
        call("pose_library", action="save", armature="Ann", name="Low")
        for pb in man.rig.pose.bones:
            pb.matrix_basis = Matrix()
        call("pose_library", action="apply", armature="Ann", name="Low", amount=0.5, bones=[arm.name])
        self.assertAlmostEqual(math.degrees(arm.rotation_quaternion.angle), 30, 3)
        self.assertAlmostEqual(leg.rotation_quaternion.angle, 0, 5)
        out = call("pose_library", action="export", export_to=f"{ops.WORKSPACE}/poses.json")
        self.assertTrue(Path(out["output"]).exists())
        call("pose_library", action="delete", name="Low")
        self.assertEqual(call("pose_library", action="list")["total"], 0)
        call("pose_library", action="import", import_from=f"{ops.WORKSPACE}/poses.json")
        big = Man("Big", rig=False, height=3.5)
        call("pose_library", action="apply", armature="Big", name="Low")
        self.assertAlmostEqual(big.rig.pose.bones[big.role["hips"]].location.length, 0.4, 3)
        self.assertIn("no pose named", self.refused("pose_library", action="apply", armature="Big", name="Nope"))
        self.assertIn("already exists", self.refused("pose_library", action="save", armature="Big", name="Low"))
        (Path(ops.WORKSPACE) / "bad.json").write_text('{"format": "blender-gpu-mcp poses", "poses": {"X": {"note": {"size": 1, "bones": {"a": {}}}}}}')
        self.assertIn("not a pose file", self.refused("pose_library", action="import", import_from=f"{ops.WORKSPACE}/bad.json"))


class Rigify(Base):
    def test_rigify(self):
        bpy.ops.mesh.primitive_uv_sphere_add(radius=0.5, location=(3, 1, 0.8))
        before = {k: len(getattr(bpy.data, k)) for k in ("objects", "scenes", "armatures")}
        self.refused("rigify_rig", name="Sphere", kind="human")
        self.refused("rigify_rig", name="X", kind="human", meshes=["Nope"])
        for kind, parts in (("human", ("hand_ik.L", "foot_ik.R", "torso", "head")), ("horse", ("torso", "head"))):
            r = call("rigify_rig", name=f"R{kind}", kind=kind, height=1.5, location=[1, 2, 0])
            rig = bpy.data.objects[f"R{kind}"]
            for n in parts:
                self.assertIn(n, rig.pose.bones)
            deform = [b for b in rig.data.bones if b.use_deform]
            tall = max((rig.matrix_world @ p).z for b in deform for p in (b.head_local, b.tail_local))
            print(f"Rigify {kind}: {r['bones']} bones, {tall:.2f} m tall")
            self.assertAlmostEqual(tall, 1.5, delta=0.12)
        rig = bpy.data.objects["Rhuman"]
        hand = rig.pose.bones["hand_ik.L"]
        was = shown(rig).pose.bones["DEF-hand.L"].matrix.translation.copy()
        hand.location = (0, 0, 0.1)
        self.assertGreater((shown(rig).pose.bones["DEF-hand.L"].matrix.translation - was).length, 0.05, "the hand follows its control")
        self.assertEqual({k: len(getattr(bpy.data, k)) for k in ("scenes",)}, {"scenes": before["scenes"]})
        self.assertFalse(any(o.name.startswith("metarig") for o in bpy.data.objects))


if __name__ == "__main__":
    picked = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    unittest.main(argv=[sys.argv[0], *picked])
