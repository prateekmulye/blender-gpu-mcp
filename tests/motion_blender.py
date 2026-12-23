"""Motion tools against known answers in real Blender.
Run with blender -b --factory-startup --python-exit-code 1 -P tests/motion_blender.py.

The tools work poses out in numpy. These tests never trust that: they step
Blender's own frame clock and read the evaluated bones, and the motion capture
files are written here with their own forward kinematics."""
# proof: in-blender
import math
import shutil
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
from gpu_mcp_bridge import ops

LEGS = ("upper_leg", "lower_leg", "foot", "toe")
# A Mixamo-style skeleton in centimeters, Y up, facing +Z: joint, parent, offset
JOINTS = [("Hips", None, (0, 96, 0)), ("Spine", 0, (0, 11, 0)), ("Spine1", 1, (0, 14, 0)), ("Neck", 2, (0, 24, 0)), ("Head", 3, (0, 10, 2))]
for _side, _x in (("Left", 1), ("Right", -1)):
    _n = len(JOINTS)
    JOINTS += [(f"{_side}Shoulder", 2, (3 * _x, 20, 0)), (f"{_side}Arm", _n, (14 * _x, 0, 0)), (f"{_side}ForeArm", _n + 1, (28 * _x, 0, 0)),
               (f"{_side}Hand", _n + 2, (26 * _x, 0, 0)), (f"{_side}UpLeg", 0, (9.5 * _x, -3, 0)), (f"{_side}Leg", _n + 4, (0, -43, 0.5)),
               (f"{_side}Foot", _n + 5, (0, -42, -1)), (f"{_side}ToeBase", _n + 6, (0, -7, 13))]
NAMES = [j[0] for j in JOINTS]


def rot(axis, a):
    c, s = math.cos(a), math.sin(a)
    return np.array({"X": [[1, 0, 0], [0, c, -s], [0, s, c]], "Y": [[c, 0, s], [0, 1, 0], [-s, 0, c]], "Z": [[c, -s, 0], [s, c, 0], [0, 0, 1]]}[axis])


def write_bvh(path, root, angles, dt):
    """angles: frames x joints x 3 degrees, in the order Z X Y."""
    lines, kids = ["HIERARCHY"], {i: [k for k, j in enumerate(JOINTS) if j[1] == i] for i in range(len(JOINTS))}
    order = []

    def walk(i, pad):
        order.append(i)
        n, p, o = JOINTS[i]
        lines.extend([f"{pad}{'ROOT' if p is None else 'JOINT'} {n}", pad + "{", f"{pad}\tOFFSET {o[0]} {o[1]} {o[2]}" if p is not None else f"{pad}\tOFFSET 0 0 0",
                      pad + ("\tCHANNELS 6 Xposition Yposition Zposition " if p is None else "\tCHANNELS 3 ") + "Zrotation Xrotation Yrotation"])
        for k in kids[i]:
            walk(k, pad + "\t")
        if not kids[i]:
            lines.extend([pad + "\tEnd Site", pad + "\t{", f"{pad}\t\tOFFSET 0 {8 if n == 'Head' else 0} {5 if 'Toe' in n else 0}", pad + "\t}"])
        lines.append(pad + "}")
    walk(0, "")
    lines += ["MOTION", f"Frames: {len(root)}", f"Frame Time: {dt:.7f}"]
    for r, a in zip(root, angles):
        lines.append(" ".join(f"{v:.6f}" for v in list(r) + [x for i in order for x in a[i]]))
    Path(path).write_text("\n".join(lines) + "\n")


def joints_of(root, angles):
    """This file's own forward kinematics, in Blender's axes and meters."""
    out = np.empty((len(root), len(JOINTS), 3))
    for f in range(len(root)):
        R, P = [], []
        for i, (_, p, o) in enumerate(JOINTS):
            z, x, y = np.radians(angles[f][i])
            local = rot("Z", z) @ rot("X", x) @ rot("Y", y)
            R.append(local if p is None else R[p] @ local)
            P.append(np.array(root[f], float) if p is None else P[p] + R[p] @ np.array(o, float))
        out[f] = P
    return np.stack([out[..., 0], -out[..., 2], out[..., 1]], -1) * 0.01


def heads(rig, names, frames):
    """Where Blender itself puts these bones."""
    out, sc = [], bpy.context.scene
    for f in frames:
        sc.frame_set(int(math.floor(f)), subframe=f - math.floor(f))
        ev = rig.evaluated_get(bpy.context.evaluated_depsgraph_get())
        out.append([(ev.matrix_world @ ev.pose.bones[n].head)[:] for n in names])
    return np.array(out)


def slide(rig, toes, spans, first=1, carry=(0, 0, 0)):
    """The furthest any planted ball of the foot strays from where it landed, in meters."""
    worst = 0
    for s, rows in spans.items():
        for a, b in rows:
            p = heads(rig, [toes[s]], range(first + a - 1, first + b))[:, 0]
            p = p + np.arange(len(p))[:, None] * np.array(carry)
            worst = max(worst, np.linalg.norm((p - p[0])[:, :2], axis=-1).max())
    return worst


def angle(u, v):
    u, v = u / np.linalg.norm(u, axis=-1, keepdims=True), v / np.linalg.norm(v, axis=-1, keepdims=True)
    return np.degrees(np.arctan2(np.linalg.norm(np.cross(u, v), axis=-1), (u * v).sum(-1)))


def mannequin(name, scale=0.01, heading=140):
    """An A-pose target with Unreal-style names, arbitrary bone rolls and other
    proportions, sized in centimeters under a 0.01 object scale."""
    pts = {"pelvis": ((0, 0, 80), (0, 0, 90), None), "spine_01": ((0, 0, 90), (0, 1, 105), "pelvis"), "spine_02": ((0, 1, 105), (0, 1, 120), "spine_01"),
           "spine_03": ((0, 1, 120), (0, 0, 138), "spine_02"), "neck_01": ((0, 0, 138), (0, -1, 147), "spine_03"), "head": ((0, -1, 147), (0, -1, 168), "neck_01")}
    for s, x in (("l", 1), ("r", -1)):
        a, d = np.array((17.0 * x, 0, 135)), np.array((math.sin(math.radians(45)) * x, 0, -math.cos(math.radians(45))))
        pts.update({f"clavicle_{s}": ((2 * x, 0, 134), tuple(a), "spine_03"), f"upperarm_{s}": (tuple(a), tuple(a + d * 25), f"clavicle_{s}"),
                    f"lowerarm_{s}": (tuple(a + d * 25), tuple(a + d * 47), f"upperarm_{s}"), f"hand_{s}": (tuple(a + d * 47), tuple(a + d * 60), f"lowerarm_{s}"),
                    f"thigh_{s}": ((9 * x, 0, 78), (11 * x, -1, 43), "pelvis"), f"calf_{s}": ((11 * x, -1, 43), (12 * x, 1, 9), f"thigh_{s}"),
                    f"foot_{s}": ((12 * x, 1, 9), (13 * x, -13, 2), f"calf_{s}"), f"ball_{s}": ((13 * x, -13, 2), (13 * x, -20, 2), f"foot_{s}")})
    arm = bpy.data.armatures.new(name)
    rig = bpy.data.objects.new(name, arm)
    bpy.context.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    rng = np.random.default_rng(4)
    for n, (h, t, p) in pts.items():
        b = arm.edit_bones.new(n)
        b.head, b.tail, b.roll = h, t, float(rng.uniform(-3, 3))
        if p:
            b.parent = arm.edit_bones[p]
    bpy.ops.object.mode_set(mode="OBJECT")
    rig.scale = (scale,) * 3
    rig.rotation_euler.z = math.radians(heading)
    rig.location = (3, -2, 0)
    for i, b in enumerate(rig.pose.bones):
        b.rotation_mode = ("QUATERNION", "XYZ", "ZXY")[i % 3]
    bpy.context.view_layer.update()
    return rig


def tone(f1, f2, f3=2450, pitch=115, seconds=0.35, rate=22050):
    """A vowel with known resonances, from Rosenberg's 1971 pulse for the vocal folds."""
    n = int(rate * seconds)
    p = np.arange(n) * pitch / rate % 1
    x = np.where(p < 0.4, 0.5 - 0.5 * np.cos(np.pi * p / 0.4), np.where(p < 0.56, np.cos(np.pi / 2 * (p - 0.4) / 0.16), 0))
    x = np.diff(x, prepend=0)
    for f, bw in ((f1, 70), (f2, 90), (f3, 130), (3450, 200), (4450, 250)):
        r = math.exp(-math.pi * bw / rate)
        a, b, y1, y2 = 2 * r * math.cos(2 * math.pi * f / rate), -r * r, 0.0, 0.0
        for i in range(n):
            y1, y2 = x[i] + a * y1 + b * y2, y1
            x[i] = y1
    fade = np.minimum(1, np.minimum(np.arange(n), np.arange(n)[::-1]) / (0.02 * rate))
    return x / np.abs(x).max() * 0.7 * fade


def save_wav(path, x, rate=22050):
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1), f.setsampwidth(2), f.setframerate(rate)
        f.writeframes((np.clip(x, -1, 1) * 32000).astype("<i2").tobytes())


class MotionTests(unittest.TestCase):
    def setUp(self):
        self.call("reset_scene")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        ops.WORKSPACE = folder.name
        self.dir = Path(folder.name)
        self.scene = bpy.context.scene

    def call(self, tool, **args):
        return ops.OPS[tool](args)

    def refuse(self, pattern, tool, **args):
        def state():
            return sorted(o.name for o in bpy.data.objects), sorted(a.name for a in bpy.data.actions), self.scene.render.fps, self.scene.frame_end
        before = state()
        with self.assertRaisesRegex(ops.OpError, pattern):
            self.call(tool, **args)
        self.assertEqual(state(), before, "a refused call changed the scene")

    def capture(self, path, seconds=2.0, fps=120):
        n = int(seconds * fps) + 1
        t = np.arange(n) / fps
        root = np.stack([3 * np.sin(2 * t), 93 + 2 * np.cos(9 * t), 110 * t], -1)
        rng = np.random.default_rng(7)
        size, pace, start = rng.uniform(4, 38, (len(JOINTS), 3)), rng.uniform(1, 7, (len(JOINTS), 3)), rng.uniform(0, 6, (len(JOINTS), 3))
        size[0] = (6, 8, 25)
        turns = size * np.sin(t[:, None, None] * pace + start)
        write_bvh(path, root, turns, 1 / fps)
        return joints_of(root, turns)

    # ---- import

    def test_bvh_joints_land_where_the_file_says(self):
        truth = self.capture(self.dir / "take.bvh")
        self.scene.render.fps = 24
        got = self.call("motion_import", path=str(self.dir / "take.bvh"))
        self.assertEqual((got["frames"], round(got["source_fps"]), got["units"]), ([1, 49], 120, "centimeters"))
        seen = heads(bpy.data.objects[got["armature"]], NAMES, range(1, 50))
        self.assertLess(np.abs(seen - truth[::5]).max(), 2e-3)  # every fifth of 120 per second
        self.assertEqual((self.scene.render.fps, self.scene.frame_end), (24, 250))

    def test_bvh_units_and_up_axis(self):
        self.capture(self.dir / "cm.bvh", 0.5)
        got = self.call("motion_import", path=str(self.dir / "cm.bvh"), scale=0.02, name="Big")
        rig = bpy.data.objects[got["armature"]]
        length = (rig.data.bones["LeftForeArm"].head_local - rig.data.bones["LeftArm"].head_local).length * rig.scale[0]
        self.assertAlmostEqual(length, 0.56, places=4)
        # the same person written Z up: swap axes in the text, so x y z becomes x -z y
        text = (self.dir / "cm.bvh").read_text().splitlines()
        cut = text.index("MOTION")
        out = []
        for line in text[:cut]:
            w = line.split()
            if w[0] == "OFFSET":
                line = f"OFFSET {w[1]} {-float(w[3])} {w[2]}"
            out.append(line.replace("Yrotation", "Q").replace("Zrotation", "Yrotation").replace("Q", "Zrotation"))
        for line in text[cut:]:
            w = line.split()
            if len(w) > 10:
                w[1], w[2] = str(-float(w[2])), w[1]
                w[3::3] = [str(-float(v)) for v in w[3::3]]  # turning about old Z is turning about minus new Y
                line = " ".join(w)
            out.append(line)
        (self.dir / "z.bvh").write_text("\n".join(out) + "\n")
        a = self.call("motion_import", path=str(self.dir / "cm.bvh"), name="A")
        b = self.call("motion_import", path=str(self.dir / "z.bvh"), name="B")
        p, q = (heads(bpy.data.objects[r["armature"]], NAMES, range(1, a["frames"][1] + 1)) for r in (a, b))
        self.assertLess(np.abs(p - q).max(), 1e-4)
        c = self.call("motion_import", path=str(self.dir / "z.bvh"), name="C", up="Z")
        self.assertEqual((a["up"], b["up"], c["up"]), ("Y", "Z", "Z"))

    def test_damaged_bvh_files_are_refused(self):
        self.capture(self.dir / "ok.bvh", 0.2)
        good = (self.dir / "ok.bvh").read_text()
        for name, text, why in (
                ("empty", "", "HIERARCHY"), ("prose", "hello\nthere\n", "HIERARCHY"), ("cut", good[:900], "no MOTION|incomplete"),
                ("short_row", good.rsplit(" ", 1)[0] + "\n", "numbers"), ("frames", good.replace("Frames: 25", "Frames: 99"), "promises 99"),
                ("time", good.replace("Frame Time: 0.0083333", "Frame Time: 0"), "Frame Time"), ("offset", good.replace("OFFSET 0 11 0", "OFFSET 0 x 0"), "OFFSET"),
                ("nan", good.replace("OFFSET 0 11 0", "OFFSET 0 nan 0"), "OFFSET"), ("no_motion", good.split("MOTION")[0], "no MOTION"),
                ("text_row", good.rsplit(" ", 1)[0] + " abc\n", "could not|number")):
            with self.subTest(name):
                (self.dir / f"{name}.bvh").write_text(text)
                self.refuse(why, "motion_import", path=str(self.dir / f"{name}.bvh"))
        (self.dir / "junk.fbx").write_bytes(b"not an fbx file at all" * 50)
        self.refuse("could not", "motion_import", path=str(self.dir / "junk.fbx"))
        self.refuse("", "motion_import", path=str(self.dir / "missing.bvh"))

    def test_fbx_round_trip(self):
        self.call("biped_new", name="Ann", face=False)
        clip = self.call("gait_cycle", armature="Ann", style="walk", in_place=False)
        rig = bpy.data.objects["Ann"]
        n = clip["frames"][1]
        bones = [b.name for b in rig.data.bones]
        truth = heads(rig, bones, range(1, n + 1))
        self.scene.frame_start, self.scene.frame_end = 1, n
        bpy.ops.object.select_all(action="DESELECT")
        rig.select_set(True)
        bpy.context.view_layer.objects.active = rig
        bpy.ops.export_scene.fbx(filepath=str(self.dir / "walk.fbx"), use_selection=True, object_types={"ARMATURE"}, bake_anim=True,
                                 bake_anim_use_nla_strips=False, bake_anim_use_all_actions=False, bake_anim_simplify_factor=0, add_leaf_bones=False)
        got = self.call("motion_import", path=str(self.dir / "walk.fbx"), name="Back")
        seen = heads(bpy.data.objects[got["armature"]], bones, range(1, n + 1))
        self.assertLess(np.abs(seen - truth).max(), 1e-3)
        self.assertAlmostEqual(got["speed_mps"], clip["speed_mps"], delta=0.02)
        onto = self.call("motion_import", path=str(self.dir / "walk.fbx"), name="OnAnn", onto="Ann")
        self.assertEqual(onto["armature"], "Ann")
        self.assertEqual(sum(o.type == "ARMATURE" for o in bpy.data.objects), 2)

    # ---- retarget

    def test_retarget_keeps_limb_directions_on_a_different_rig(self):
        self.capture(self.dir / "take.bvh")
        got = self.call("motion_import", path=str(self.dir / "take.bvh"), name="Take")
        src, dst = bpy.data.objects[got["armature"]], mannequin("Manny")
        r = self.call("clip_retarget", source=src.name, target="Manny", clip="Take", name="OnManny", foot_lock=False)
        turn = np.array(Matrix.Rotation(math.radians(140), 3, "Z"))
        frames = range(1, got["frames"][1] + 1)
        self.assertEqual(r["not_matched"], [])
        for a, b, c, d in (("Arm", "ForeArm", "upperarm", "lowerarm"), ("ForeArm", "Hand", "lowerarm", "hand"), ("UpLeg", "Leg", "thigh", "calf"), ("Leg", "Foot", "calf", "foot")):
            for side, s in (("Left", "l"), ("Right", "r")):
                p, q = heads(src, [side + a, side + b], frames), heads(dst, [f"{c}_{s}", f"{d}_{s}"], frames)
                self.assertLess(angle((p[:, 1] - p[:, 0]) @ turn.T, q[:, 1] - q[:, 0]).max(), 0.3, (side, a))
        p, q = heads(src, ["Hips"], frames)[:, 0], heads(dst, ["pelvis"], frames)[:, 0]
        go = (p[-1] - p[0]) @ turn.T * r["size_ratio"]
        self.assertLess(np.linalg.norm((q[-1] - q[0] - go)[:2]), 0.01)

    def test_mocap_footsteps_survive_import_and_retarget(self):
        """A walk whose footsteps are known, written as motion capture, onto a rig of other proportions."""
        self.call("biped_new", name="Ann", face=False)
        walk = self.call("gait_cycle", armature="Ann", style="walk", in_place=False)
        ann = bpy.data.objects["Ann"]
        known = self.call("motion_info", clip=walk["clip"])["contacts"]
        n = walk["frames"][1]
        bpy.ops.object.select_all(action="DESELECT")
        ann.select_set(True)
        bpy.context.view_layer.objects.active = ann
        bpy.ops.export_anim.bvh(filepath=str(self.dir / "walk.bvh"), frame_start=1, frame_end=n, root_transform_only=True, global_scale=100)
        mannequin("Manny")
        r = self.call("motion_import", path=str(self.dir / "walk.bvh"), name="Steps", onto="Manny")
        self.assertEqual(sorted(o.name for o in bpy.data.objects if o.type == "ARMATURE"), ["Ann", "Manny"])
        found = self.call("motion_info", clip="Steps")["contacts"]
        # every frame the foot was truly planted, less one at each end, is found, and no frame in mid-swing is
        for s in "LR":
            truth, seen = np.zeros(n + 2, bool), np.zeros(n + 2, bool)
            for a, b in known[s]:
                truth[a:b + 1] = True
            for a, b in found[s]:
                seen[a:b + 1] = True
            self.assertLessEqual((truth != seen).sum(), 6, (s, known, found))
        self.assertLess(slide(bpy.data.objects["Manny"], {"L": "ball_l", "R": "ball_r"}, found), 2e-3)
        self.assertLessEqual(r["slide_cm"]["after"], r["slide_cm"]["before"])

    def test_rig_map_reads_and_corrects_names(self):
        rig = mannequin("Manny")
        got = self.call("rig_map", armature="Manny")
        self.assertEqual(got["map"]["upper_leg.L"], "thigh_l")
        self.assertEqual(got["map"]["spine"], ["spine_01", "spine_02", "spine_03"])
        self.assertEqual(got["missing"], [])
        for old, new in (("thigh_l", "Bone7"), ("thigh_r", "Bone8"), ("calf_l", "Bone9"), ("pelvis", "Root")):
            rig.data.bones[old].name = new
        self.refuse("rig_map", "gait_cycle", armature="Manny")
        self.refuse("no bone", "rig_map", armature="Manny", map={"upper_leg.L": "Nope"})
        self.refuse("not a body part", "rig_map", armature="Manny", map={"tail": "Bone7"})
        self.call("rig_map", armature="Manny", map={"upper_leg.L": "Bone7", "upper_leg.R": "Bone8", "lower_leg.L": "Bone9", "hips": "Root"})
        self.call("gait_cycle", armature="Manny")

    def test_common_naming_styles(self):
        want = ["hips", "spine", "head", "upper_leg.L", "lower_leg.L", "foot.L", "toe.L", "upper_arm.R", "lower_arm.R", "hand.R", "shoulder.R"]
        styles = {
            "mixamo": ["mixamorig:Hips", ["mixamorig:Spine", "mixamorig:Spine1", "mixamorig:Spine2"], "mixamorig:Head", "mixamorig:{S}UpLeg", "mixamorig:{S}Leg", "mixamorig:{S}Foot", "mixamorig:{S}ToeBase", "mixamorig:{S}Shoulder", "mixamorig:{S}Arm", "mixamorig:{S}ForeArm", "mixamorig:{S}Hand"],
            "max": ["Bip001 Pelvis", ["Bip001 Spine", "Bip001 Spine1"], "Bip001 Head", "Bip001 {s} Thigh", "Bip001 {s} Calf", "Bip001 {s} Foot", "Bip001 {s} Toe0", "Bip001 {s} Clavicle", "Bip001 {s} UpperArm", "Bip001 {s} Forearm", "Bip001 {s} Hand"],
            "vrm": ["J_Bip_C_Hips", ["J_Bip_C_Spine", "J_Bip_C_Chest", "J_Bip_C_UpperChest"], "J_Bip_C_Head", "J_Bip_{s}_UpperLeg", "J_Bip_{s}_LowerLeg", "J_Bip_{s}_Foot", "J_Bip_{s}_ToeBase", "J_Bip_{s}_Shoulder", "J_Bip_{s}_UpperArm", "J_Bip_{s}_LowerArm", "J_Bip_{s}_Hand"],
            "smpl": ["pelvis", ["spine1", "spine2", "spine3"], "head", "{side}_hip", "{side}_knee", "{side}_ankle", "{side}_foot", "{side}_collar", "{side}_shoulder", "{side}_elbow", "{side}_wrist"],
            "rigify": ["spine", ["spine.001", "spine.002", "spine.003"], "spine.006", "thigh.{s}", "shin.{s}", "foot.{s}", "toe.{s}", "shoulder.{s}", "upper_arm.{s}", "forearm.{s}", "hand.{s}"],
        }
        for style, (hips, spine, head, *limbs) in styles.items():
            with self.subTest(style):
                side = lambda n, s: n.format(S={"L": "Left", "R": "Right"}[s], s=s, side={"L": "left", "R": "right"}[s])
                rig = mannequin(f"Rig{style}")
                bones = rig.data.bones
                old = [f"spine_0{i + 1}" for i in range(3)]
                if len(spine) == 2:  # this style has one spine bone fewer
                    bpy.context.view_layer.objects.active = rig
                    bpy.ops.object.mode_set(mode="EDIT")
                    eb = rig.data.edit_bones
                    for c in list(eb["spine_03"].children):
                        c.parent = eb["spine_02"]
                    eb.remove(eb["spine_03"])
                    bpy.ops.object.mode_set(mode="OBJECT")
                    bones = rig.data.bones
                for a, b in [("pelvis", hips), ("head", head), ("neck_01", "spine.004" if style == "rigify" else "neck")] + list(zip(old, spine)):
                    bones[a].name = "tmp_" + b
                for a, b in zip(("thigh", "calf", "foot", "ball", "clavicle", "upperarm", "lowerarm", "hand"), limbs):
                    for s in "LR":
                        bones[f"{a}_{s.lower()}"].name = "tmp_" + side(b, s)
                for b in bones:
                    b.name = b.name.removeprefix("tmp_")
                got = self.call("rig_map", armature=rig.name)["map"]
                truth = [hips, spine, head] + [side(limbs[i], "L") for i in range(4)] + [side(limbs[i], "R") for i in (5, 6, 7, 4)]
                self.assertEqual({k: got.get(k) for k in want}, dict(zip(want, truth)))

    def test_cmu_files_with_stub_joints(self):
        """CMU's skeletons are in inches-like units with zero-length stubs, two neck joints and doubled hands."""
        global JOINTS, NAMES
        old = JOINTS, NAMES
        self.addCleanup(lambda: globals().update(JOINTS=old[0], NAMES=old[1]))
        k = 1 / 2.54
        J = [("Hips", None, (0, 0, 0)), ("LowerBack", 0, (0, 0, 0)), ("Spine", 1, (0, 11, 0)), ("Spine1", 2, (0, 12, 0)), ("Neck", 3, (0, 0, 0)),
             ("Neck1", 4, (0, 25, 0)), ("Head", 5, (0, 9, 1))]
        for side, x in (("Left", 1), ("Right", -1)):
            n = len(J)
            J += [(f"{side[0]}HipJoint", 0, (0, 0, 0)), (f"{side}UpLeg", n, (9 * x, -5, 0)), (f"{side}Leg", n + 1, (6 * x, -40, 0)), (f"{side}Foot", n + 2, (6 * x, -41, 0)),
                  (f"{side}ToeBase", n + 3, (0, -6, 13)), (f"{side}Shoulder", 3, (0, 0, 0)), (f"{side}Arm", n + 5, (17 * x, 22, 0)), (f"{side}ForeArm", n + 6, (28 * x, 0, 0)),
                  (f"{side}Hand", n + 7, (19 * x, 0, 0)), (f"{side}FingerBase", n + 8, (0, 0, 0)), (f"{side}HandIndex1", n + 9, (6 * x, 0, 0)), (f"{side[0]}Thumb", n + 8, (0, 0, 0))]
        JOINTS = [(n, p, tuple(v * k for v in o)) for n, p, o in J]
        NAMES = [j[0] for j in JOINTS]
        t = np.arange(121) / 120
        root = np.stack([0 * t, 92 * k + 0 * t, 100 * k * t], -1)
        turns = np.zeros((len(t), len(J), 3))
        for i, n in enumerate(NAMES):
            if n.endswith("UpLeg"):
                turns[:, i, 1] = 25 * np.sin(6 * t + (np.pi if n[0] == "R" else 0))
        write_bvh(self.dir / "cmu.bvh", root, turns, 1 / 120)
        got = self.call("motion_import", path=str(self.dir / "cmu.bvh"), name="Cmu")
        self.assertEqual(got["units"], "inches")
        src = bpy.data.objects[got["armature"]]
        roles = self.call("rig_map", armature=src.name)["map"]
        self.assertEqual((roles["hips"], roles["upper_leg.L"], roles["lower_leg.R"], roles["upper_arm.L"], roles["hand.R"], roles["head"]),
                         ("Hips", "LeftUpLeg", "RightLeg", "LeftArm", "RightHand", "Head"))
        self.assertLess(np.abs(heads(src, NAMES, range(1, 26)) - joints_of(root, turns)[::5] * 2.54).max(), 2e-3)
        dst = mannequin("Manny", heading=0)
        self.call("clip_retarget", source=src.name, target="Manny", clip="Cmu", name="CmuOn", foot_lock=False)
        p, q = heads(src, ["LeftUpLeg", "LeftLeg"], range(1, 26)), heads(dst, ["thigh_l", "calf_l"], range(1, 26))
        self.assertLess(angle(p[:, 1] - p[:, 0], q[:, 1] - q[:, 0]).max(), 0.3)

    # ---- gaits and foot lock

    def test_gaits_plant_their_feet_and_loop(self):
        self.call("biped_new", name="Ann", face=False)
        mannequin("Manny")
        for rig, toes in (("Ann", {"L": "toe.L", "R": "toe.R"}), ("Manny", {"L": "ball_l", "R": "ball_r"})):
            o = bpy.data.objects[rig]
            forward = np.array((o.matrix_world.to_quaternion() @ Vector((0, -1, 0)))[:])
            floor = heads(o, toes.values(), [1])[0][:, 2].min() if not o.animation_data else None
            for style in ("walk", "run", "sneak", "march", "tired"):
                with self.subTest(f"{rig} {style}"):
                    c = self.call("gait_cycle", armature=rig, style=style)
                    info = self.call("motion_info", clip=c["clip"], armature=rig)
                    step = forward * c["speed_mps"] / self.scene.render.fps
                    spans = info["contacts"]
                    self.assertGreaterEqual(sum(b - a + 1 for s in spans.values() for a, b in s), 4)
                    self.assertLess(slide(o, toes, spans, carry=step), 1e-3)
                    n = c["frames"][1]
                    names = [b.name for b in o.data.bones]
                    p = heads(o, names, (1, n))
                    self.assertLess(np.abs(p[0] - p[1]).max(), 1e-4)
                    low = heads(o, list(toes.values()), range(1, n + 1))[..., 2].min()
                    if floor is not None:
                        self.assertLess(abs(low - floor), 5e-3)
        self.refuse("", "gait_cycle", armature="Ann", style="walk", speed=6)

    def test_knees_only_bend_forward(self):
        self.call("biped_new", name="Ann")
        rig = bpy.data.objects["Ann"]
        for style in ("walk", "run", "sneak", "march", "tired", "idle"):
            self.call("gait_cycle", armature="Ann", style=style, name=style)
            rig.animation_data_create().action = bpy.data.actions[style]
            rig.animation_data.action_slot = bpy.data.actions[style].slots[0]
            for f in range(1, int(bpy.data.actions[style].frame_range[1]) + 1):
                bpy.context.scene.frame_set(f)
                for side in "LR":
                    hip, knee, ankle = (np.array(rig.pose.bones[f"{b}.{side}"].head) for b in ("upper_leg", "lower_leg", "foot"))
                    t = np.dot(knee - hip, ankle - hip) / np.dot(ankle - hip, ankle - hip)
                    self.assertLess((knee - hip - t * (ankle - hip))[1], 1e-3, (style, f, side))  # it faces -Y

    def test_foot_lock_takes_out_added_slide(self):
        self.call("biped_new", name="Ann", face=False)
        walk = self.call("gait_cycle", armature="Ann", style="walk", in_place=False)
        ann, act = bpy.data.objects["Ann"], bpy.data.actions[walk["clip"]]
        n = walk["frames"][1]
        spans = self.call("motion_info", clip=act.name)["contacts"]
        toes = {"L": "toe.L", "R": "toe.R"}
        bag = act.layers[0].strips[0].channelbags[0]
        hips = [f for f in bag.fcurves if f.data_path == 'pose.bones["hips"].location']
        for i, f in enumerate(hips):  # shake the whole body: 2 cm of skating, as cheap capture has
            for k in f.keyframe_points:
                k.co.y += 0.02 * math.sin(k.co.x / 3 + i)
            f.update()
        dirty = slide(ann, toes, spans)
        self.assertGreater(dirty, 0.01)
        r = self.call("foot_lock", armature="Ann", clip=act.name, contacts=spans, name="Clean")
        self.assertLess(slide(ann, toes, spans), 1e-3)
        self.assertGreater(r["slide_cm"]["before"], 1)
        self.assertLess(r["slide_cm"]["after"], 0.1)
        auto = self.call("foot_lock", armature="Ann", clip=act.name, name="Auto")
        self.assertLess(auto["slide_cm"]["after"], 0.1)
        self.refuse("contacts.L", "foot_lock", armature="Ann", clip=act.name, contacts={"L": [[5, 2]]})
        self.refuse("contacts.L", "foot_lock", armature="Ann", clip=act.name, contacts={"L": [[1, n + 40]]})

    # ---- edits and playback

    def test_loop_auto_finds_the_step_cycle(self):
        self.call("biped_new", name="Ann", face=False)
        cycle = self.call("gait_cycle", armature="Ann", style="walk")
        N = cycle["frames"][1] - 1
        src = bpy.data.actions[cycle["clip"]].layers[0].strips[0].channelbags[0]
        ann = bpy.data.objects["Ann"]
        rng = np.random.default_rng(1)
        rows = {(f.data_path, f.array_index): [f.evaluate(1 + (i % N)) for i in range(int(3.4 * N))] for f in src.fcurves}
        act = bpy.data.actions.new("Long")
        slot = act.slots.new("OBJECT", "Ann")
        act.layers.new("L").strips.new(type="KEYFRAME")
        bag = act.layers[0].strips[0].channelbag(slot, ensure=True)
        for (path, i), v in rows.items():
            f = bag.fcurves.new(path, index=i)
            for k, x in enumerate(v):
                f.keyframe_points.insert(k + 1, x + rng.normal(0, 0.002))
        got = self.call("clip_edit", armature="Ann", clip="Long", loop="auto", in_place=True, name="Loop")
        span = got["found"]["to"] - got["found"]["from"]
        self.assertLess(min(abs(span - N * k) for k in (1, 2, 3)), 2, (span, N))
        p = heads(ann, [b.name for b in ann.data.bones], (1, got["frames"][1]))
        self.assertLess(np.abs(p[0] - p[1]).max(), 1e-4)
        whole = self.call("clip_edit", armature="Ann", clip="Long", loop="blend", trim=[1, 40], name="Blend")
        p = heads(ann, [b.name for b in ann.data.bones], (1, whole["frames"][1]))
        self.assertLess(np.abs(p[0] - p[1])[..., 2].max(), 1e-4)

    def test_mirror_swaps_sides(self):
        self.call("biped_new", name="Ann", face=False)
        c = self.call("gait_cycle", armature="Ann", style="march")
        ann, n = bpy.data.objects["Ann"], c["frames"][1]
        left, right = [b.name for b in ann.data.bones if b.name.endswith(".L")], [b.name for b in ann.data.bones if b.name.endswith(".R")]
        a = heads(ann, left, range(1, n + 1))
        self.call("clip_edit", armature="Ann", clip=c["clip"], mirror=True, name="Flip")
        b = heads(ann, right, range(1, n + 1))
        self.assertLess(np.abs(a * (-1, 1, 1) - b).max(), 1e-3)

    def test_clip_use_walks_without_skating(self):
        self.call("biped_new", name="Ann", face=False, heading_deg=30, location=[1, 2, 0])
        self.call("biped_new", name="Big", height=2.4, face=False)
        ann = bpy.data.objects["Ann"]
        walk = self.call("gait_cycle", armature="Ann", style="walk", name="W")
        N, toes = walk["frames"][1] - 1, {"L": "toe.L", "R": "toe.R"}
        spans = self.call("motion_info", clip="W")["contacts"]
        r = self.call("clip_use", armature="Ann", clip="W", start=11, repeat=3, phase=0.25)
        lead = 0.25 * N
        # feet stay put through the seams while the rig itself moves
        for s, rows in spans.items():
            for lap in range(1, 3):
                for a, b in rows:
                    f = [11 - lead + lap * N + x - 1 for x in range(a, b + 1)]
                    if f[0] >= 11 and f[-1] <= 11 + 3 * N:
                        p = heads(ann, [toes[s]], f)[:, 0]
                        self.assertLess(np.linalg.norm((p - p[0])[:, :2], axis=-1).max(), 1e-3)
        a, b = heads(ann, ["hips"], (11, 11 + 3 * N))[:, 0]
        seconds = 3 * N / self.scene.render.fps
        self.assertAlmostEqual(np.linalg.norm((b - a)[:2]) / seconds, walk["speed_mps"], delta=0.05)
        self.assertAlmostEqual(r["travel_m"], walk["speed_mps"] * seconds, delta=0.01)
        # the same clip on a bigger copy of the same skeleton covers more ground in the same time
        big = self.call("clip_use", armature="Big", clip="W", until=1 + 2 * N, start=1)
        self.assertAlmostEqual(big["travel_m"] / 2, r["travel_m"] / 3 * 2.4 / 1.75, delta=0.01)
        self.refuse("repeat or until", "clip_use", armature="Big", clip="W", repeat=2, until=90)
        mannequin("Manny")
        self.refuse("clip_retarget", "clip_use", armature="Manny", clip="W")
        self.call("gait_cycle", armature="Ann", style="walk", in_place=False, name="Go")
        self.refuse("in_place", "clip_use", armature="Ann", clip="Go", repeat=3)

    # ---- face

    def mouth_gap(self, head, frame):
        self.scene.frame_set(int(frame))
        return head.data.shape_keys.key_blocks["jaw_open"].value

    def test_lip_sync_follows_known_sounds(self):
        self.call("biped_new", name="Ann")
        head, fps = bpy.data.objects["AnnHead"], self.scene.render.fps
        rest = np.zeros(int(22050 * 0.4))
        said = [("I", 270, 2290, 3010), ("aa", 730, 1090, 2440), ("U", 300, 870, 2240), ("E", 530, 1840, 2480), ("O", 570, 840, 2410)]
        save_wav(self.dir / "vowels.wav", np.concatenate([rest] + [x for _, *f in said for x in (tone(*f), rest)]))
        r = self.call("lip_sync", object="AnnHead", audio=str(self.dir / "vowels.wav"), start=1)
        keys, got = head.data.shape_keys.key_blocks, {}
        for i, (v, *_) in enumerate(said):
            self.scene.frame_set(int(round(1 + (0.4 + i * 0.75 + 0.17) * fps)))
            got[v] = {c: keys[c].value for c in ("jaw_open", "mouth_wide", "mouth_narrow")}
            self.scene.frame_set(int(round(1 + (0.2 + i * 0.75) * fps)))
            self.assertLess(keys["jaw_open"].value, 0.05, "the mouth should close between sounds")
        self.assertEqual(max(got, key=lambda v: got[v]["jaw_open"]), "aa", got)
        self.assertGreater(got["aa"]["jaw_open"], 0.4)
        for v in "IE":
            self.assertGreater(got[v]["mouth_wide"], got[v]["mouth_narrow"] + 0.15, got)
        for v in "UO":
            self.assertGreater(got[v]["mouth_narrow"], got[v]["mouth_wide"] + 0.15, got)
        self.assertEqual(self.scene.sequence_editor.strips[r["sound"]["strip"]].type, "SOUND")
        save_wav(self.dir / "quiet.wav", np.zeros(22050))
        self.refuse("silent", "lip_sync", object="AnnHead", audio=str(self.dir / "quiet.wav"))
        (self.dir / "bad.wav").write_bytes(b"RIFF nothing")
        self.refuse("audio", "lip_sync", object="AnnHead", audio=str(self.dir / "bad.wav"))

    def test_cues_drive_lips_and_a_jaw_bone(self):
        self.call("biped_new", name="Ann")
        rig = mannequin("Manny", heading=0)
        bpy.context.view_layer.objects.active = rig
        bpy.ops.object.mode_set(mode="EDIT")
        b = rig.data.edit_bones.new("jaw")
        b.head, b.tail, b.parent, b.roll = (0, 0, 152), (0, -9, 149), rig.data.edit_bones["head"], 0.7
        bpy.ops.object.mode_set(mode="OBJECT")
        tip = lambda f: (self.scene.frame_set(f), (rig.matrix_world @ rig.pose.bones["jaw"].tail)[2])[1]
        rest = tip(1)
        fps = self.scene.render.fps
        self.call("lip_sync", object="AnnHead", armature="Manny", jaw_bone="jaw", cues=[[0, "sil"], [0.5, "aa"], [1.0, "PP"], [1.5, "sil"]], jaw_open_deg=20, start=1, smoothing=0)
        keys = bpy.data.objects["AnnHead"].data.shape_keys.key_blocks
        wide, shut = int(1 + 0.75 * fps), int(1 + 1.25 * fps)
        self.assertLess(tip(wide), rest - 0.015)
        self.assertAlmostEqual(tip(shut), rest, delta=2e-3)
        self.scene.frame_set(wide)
        self.assertGreater(keys["jaw_open"].value, 0.7)
        self.scene.frame_set(shut)
        self.assertGreater(keys["lips_press"].value, 0.8)
        self.refuse("rising", "lip_sync", object="AnnHead", cues=[[1, "aa"], [0.5, "sil"]])
        self.refuse("shape must be", "lip_sync", object="AnnHead", cues=[[1, "zz"]])

    def test_controls_move_the_right_part_of_the_face(self):
        self.call("biped_new", name="Ann", height=1.75)
        head = bpy.data.objects["AnnHead"]
        keys = head.data.shape_keys.key_blocks
        base = np.array([k.co[:] for k in keys[0].data])
        moves = {k.name: np.array([p.co[:] for p in k.data]) - base for k in keys[1:]}
        eyes = base[np.linalg.norm(moves["blink.L"], axis=1) > 1e-4]
        mouth = base[np.linalg.norm(moves["smile"], axis=1) > 1e-3]
        self.assertGreater(eyes[:, 0].min(), 0)  # the character's left is +X
        self.assertGreater(eyes[:, 2].mean(), mouth[:, 2].mean())
        self.assertLess(moves["jaw_open"][:, 2].min(), -0.01)
        self.assertGreater(moves["smile"][:, 2].max(), 0.001)
        self.assertGreater(moves["brow_up"][:, 2].max(), 0.001)

    def test_existing_shape_keys_are_found_or_mapped(self):
        self.call("add_primitive", kind="uv_sphere", name="Face")
        o = bpy.data.objects["Face"]
        o.shape_key_add(name="Basis")
        for n in ("jawOpen", "eyeBlinkLeft", "eyeBlinkRight", "mouthSmileLeft", "mouthSmileRight", "OddName"):
            o.shape_key_add(name=n)
        self.call("face_setup", object="Face", map={"mouth_narrow": ["OddName"]})
        self.call("face_keys", object="Face", keys=[{"frame": 1, "expression": "neutral"}, {"frame": 10, "controls": {"jaw_open": 1, "smile": 0.5, "mouth_narrow": 0.25, "blink": 1}}])
        self.scene.frame_set(10)
        got = {k.name: round(k.value, 3) for k in o.data.shape_keys.key_blocks[1:]}
        self.assertEqual(got, {"jawOpen": 1, "eyeBlinkLeft": 1, "eyeBlinkRight": 1, "mouthSmileLeft": 0.5, "mouthSmileRight": 0.5, "OddName": 0.25})
        self.refuse("map.smile", "face_setup", object="Face", map={"smile": ["Nope"]})

    def test_blinks_are_short_and_repeatable(self):
        self.call("biped_new", name="Ann")
        keys = bpy.data.objects["AnnHead"].data.shape_keys.key_blocks
        r = self.call("face_keys", object="AnnHead", blinks={"start": 1, "end": 720, "seed": 3})
        shut = []
        for f in range(1, 721):
            self.scene.frame_set(f)
            shut.append(keys["blink.L"].value)
        self.assertGreater(r["blinks"], 4)
        self.assertLess(np.mean(np.array(shut) > 0.5), 0.1)
        self.assertGreater(max(shut), 0.6)

    @unittest.skipUnless(shutil.which("espeak-ng"), "espeak-ng is not installed")
    def test_words_from_a_speech_synthesizer(self):
        """Real words in four voices, none of them used to tune the analysis."""
        from gpu_mcp_bridge import motion_math as mm
        words = [("aa", "palm"), ("aa", "hot"), ("aa", "car"), ("I", "team"), ("I", "green"), ("I", "peace"), ("U", "blue"), ("U", "tooth"),
                 ("U", "cool"), ("E", "head"), ("E", "pet"), ("E", "men"), ("O", "ball"), ("O", "caught"), ("O", "lawn")]
        right = total = 0
        for voice in ("en-us", "en-us+f3", "en-us+m3", "en-us+f2"):
            path = self.dir / "say.wav"
            subprocess.run(["espeak-ng", "-v", voice, "-w", path, "-s", "130", "-g", "20", ". ".join(w for _, w in words)], check=True)
            with wave.open(str(path)) as f:
                rate, x = f.getframerate(), np.frombuffer(f.readframes(f.getnframes()), "<i2") / 32768
            loud, w = mm.speech(x, rate)
            spans = []
            for a, b in (s for s in mm.runs(loud > 0.12) if s[1] - s[0] > 8):
                if spans and a - spans[-1][1] < 18:
                    spans[-1][1] = b
                else:
                    spans.append([a, b])
            self.assertEqual(len(spans), len(words))
            for (v, _), (a, b) in zip(words, spans):
                tally = {k: float((w[k][a:b + 1] * loud[a:b + 1]).sum()) for k in mm.VOWELS}
                right, total = right + (max(tally, key=tally.get) == v), total + 1
        print(f"lip sync: {right} of {total} spoken words get their main mouth shape")
        self.assertGreaterEqual(right / total, 0.8)


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]])
