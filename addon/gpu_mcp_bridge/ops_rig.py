"""A control rig in one step, on any mapped biped.

The character's own skeleton is never renamed, moved or reparented. Control
bones are added beside it in the same armature, and each skeleton bone copies
its place from them through one constraint called "Controls". A single switch
turns those off, so clips made for the bare skeleton still play, and clips can
be copied onto the controls and back.

Two kinds of bones are added (custom property bgmcp_control):
- 2, names c_...: what an animator moves
- 1, names m_...: the mechanism, in a hidden bone collection
Every control bone's own X axis bends its joint in the direction the joint
closes. Root, body, hips, feet and targets use the character's axes instead:
x to its left, y backwards, z up.
"""

import json
import math

import bpy
import mathutils
import numpy as np

from . import motion_math as mm
from .motion_human import JOINT_LIMITS
from .ops import OpError, _choice, _int, _name, _num, _obj, _scene, _vec
from .ops_anim import _armature, _fcurves, _frame
from .ops_drive import drive, put_prop
from .ops_motion import CONTROL_KEY, FINGERS, MAP_KEY, SETTINGS, Body, _clip_for, _clip_name, _contacts, _curve, _ground, _new_action, _note, _pose, _roles, _slide_cm, _span, _turns, _write, controls_off

NOTE = "bgmcp_controls"
SPACES = ("root", "body", "chest", "head", "limb")
ARM = ("upper_arm", "lower_arm", "hand")
LEG = ("upper_leg", "lower_leg", "foot", "toe")
BLUE, RED, YELLOW, GREEN = "THEME04", "THEME01", "THEME09", "THEME03"
CURL = {1: 75, 2: 100, 3: 65}  # degrees at a closed fist
CURL_THUMB = {1: 25, 2: 40, 3: 60}
SPREAD = {"index": 14, "middle": 3, "ring": -9, "pinky": -18, "thumb": 20}
EYE_LIMIT = 35


# ------------------------------------------------------------- drawings for the controls

def _ring(n=32, r=1.0, plane="xz"):
    a = np.linspace(0, math.tau, n, endpoint=False)
    c, s, o = r * np.cos(a), r * np.sin(a), np.zeros(n)
    v = {"xz": (c, o, s), "xy": (c, s, o), "yz": (o, c, s)}[plane]
    return [tuple(map(float, p)) for p in zip(*v)], [(i, (i + 1) % n) for i in range(n)]


def _join(*parts):
    v, e = [], []
    for pv, pe in parts:
        e += [(a + len(v), b + len(v)) for a, b in pe]
        v += pv
    return v, e


def _box(x=1.0, y=1.0, z=1.0):
    v = [(sx * x, sy * y, sz * z) for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]
    return v, [(a, b) for a in range(8) for b in range(a + 1, 8) if bin(a ^ b).count("1") == 1]


SHAPES = {
    "ring": lambda: _ring(),
    "ball": lambda: _join(_ring(24), _ring(24, plane="xy"), _ring(24, plane="yz")),
    "box": lambda: _box(),
    "plate": lambda: _box(1, 1, 0.12),
    "root": lambda: _join(_ring(48, plane="xy"), ([(-0.16, -1.0, 0), (0, -1.28, 0), (0.16, -1.0, 0)], [(0, 1), (1, 2)])),
    "square": lambda: ([(-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0)], [(0, 1), (1, 2), (2, 3), (3, 0)]),
    "diamond": lambda: ([(1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)], [(a, b) for a in range(6) for b in range(a + 1, 6) if a // 2 != b // 2]),
    "look": lambda: _join(([(-2.1, 0, -0.9), (2.1, 0, -0.9), (2.1, 0, 0.9), (-2.1, 0, 0.9)], [(0, 1), (1, 2), (2, 3), (3, 0)])),
    "arc": lambda: ([(math.sin(a), 0.0, math.cos(a)) for a in np.linspace(-1.1, 1.1, 14).tolist()] + [(-0.6, 0, 0.25), (0.6, 0, 0.25)], [(i, i + 1) for i in range(13)] + [(0, 14), (13, 15)]),
    "gear": lambda: _join(_ring(24, 0.55), ([(r * math.cos(k * math.tau / 8), 0.0, r * math.sin(k * math.tau / 8)) for k in range(8) for r in (0.7, 1.0)], [(2 * k, 2 * k + 1) for k in range(8)])),
}


def _shape(kind):
    name = f"RigShape_{kind}"
    o = bpy.data.objects.get(name)
    if o is None or o.type != "MESH" or "bgmcp_shape" not in o:
        me = bpy.data.meshes.new(name)
        v, e = SHAPES[kind]()
        me.from_pydata(v, e, [])
        o = bpy.data.objects.new(name, me)  # in no scene, so it never renders or exports
        o["bgmcp_shape"] = 1
    return o


# ------------------------------------------------------------- planning

def _frame_of(y, z):
    """Axes for a bone along y whose Z leans towards z. Columns are X, Y, Z."""
    y = mm.unit(np.asarray(y, float))
    z = np.asarray(z, float)
    z = z - (z @ y) * y
    if np.linalg.norm(z) < 1e-6:
        z = np.cross(y, [1.0, 0.3, 0.2])
    z = mm.unit(z)
    return np.stack([np.cross(y, z), y, z], -1)


class Plan:
    """The bones to add, worked out from the rest pose before anything changes."""

    def __init__(self, rig, roles):
        self.rig, self.roles, self.bones, self.order = rig, roles, {}, []
        body = Body(rig)
        turn, s = body.skel.turn, body.skel.scale
        self.up, self.left = turn.T @ mm.UP, turn.T @ body.left
        self.fwd = np.cross(self.left, self.up)
        self.char = np.stack([self.left, -self.fwd, self.up], -1)
        self.leg, self.floor = body.leg / s, body.floor / s
        self.data = rig.data.bones
        self.defs = {}    # skeleton bone -> the bone it copies
        self.spec = {}    # control -> how to draw, group and limit it
        self.limbs = {}
        self.notes = []

    def head(self, n):
        return np.array(self.data[n].head_local)

    def tail(self, n):
        return np.array(self.data[n].tail_local)

    def add(self, n, at, axes, long, parent=None, **spec):
        self.bones[n] = {"at": np.asarray(at, float), "axes": axes, "size": float(max(long, 1e-3 * self.leg)), "parent": parent}
        self.order.append(n)
        if n.startswith("c_"):
            self.spec[n] = spec
        return n

    def copies(self, skeleton_bone, parent):
        """A bone with the skeleton bone's own rest pose, carried by parent."""
        b = self.data[skeleton_bone]
        m = f"m_def{len(self.defs)}"
        self.add(m, b.head_local, np.array(b.matrix_local.to_3x3()), b.length, parent)
        self.defs[skeleton_bone] = m
        return m


def _flex(root, mid, end, fallback):
    """Which way a hinge closes: away from where the joint already points."""
    line = mm.unit(end - root)
    out = (mid - root) - ((mid - root) @ line) * line
    bend = float(mm.angle_between(mid - root, end - mid))
    clear = bend > 0.3 and mm.unit(-out) @ fallback > 0.5
    return (-out if clear else fallback), bend


def _plan(rig, roles, face):
    p = Plan(rig, roles)
    L, char = p.leg, p.char
    hips = p.head(roles["hips"])
    ground = hips + (p.floor - hips @ p.up) * p.up
    p.add("c_root", ground, char, 0.3 * L, None, shape="root", size=0.42 * L, color=YELLOW, group="Body", label="root")
    p.add("c_body", hips, char, 0.25 * L, "c_root", shape="square", size=0.3 * L, color=YELLOW, group="Body", label="body", space="body")
    p.add("c_hips", hips, char, 0.18 * L, "c_body", shape="ring", flat=True, size=0.2 * L, color=GREEN, group="Body", label="hips")
    p.copies(roles["hips"], "c_hips")
    chest, spine = "c_hips", roles.get("spine", [])
    if spine:
        base = p.head(spine[0])
        p.add("m_spine_ref", base, char, 0.05 * L, "c_body")
        p.add("m_spine_base", base, char, 0.05 * L, "c_hips")
        top = p.head(spine[-1])
        p.add("c_bend", top + 0.0 * p.fwd, char, 0.15 * L, "c_body", shape="box", size=0.06 * L, offset=(0, 0.34 * L, 0.05 * L), color=YELLOW, group="Body", label="bend", still=True)
        up = "m_spine_base"
        for i, n in enumerate(spine):
            m = p.add(f"m_spine{i + 1}", p.head(n), char, 0.05 * L, up)
            c = p.add(f"c_spine{i + 1}", p.head(n), _frame_of(p.tail(n) - p.head(n), p.fwd), p.data[n].length, m, shape="ring", size=0.21 * L, mid=0.5, color=GREEN, group="Body",
                      label=f"spine{i + 1}", limit=("spine", len(spine)), order="YXZ")
            p.copies(n, c)
            up = c
        chest = up
    head_on, top = chest, None
    pair = sum(r in roles for r in ("neck", "head"))
    if "neck" in roles:
        n = roles["neck"]
        head_on = p.add("c_neck", p.head(n), _frame_of(p.tail(n) - p.head(n), p.fwd), p.data[n].length, chest, shape="ring", size=0.1 * L, mid=0.5, color=GREEN, group="Body", label="neck", limit=("neck", pair), order="XZY")
        p.copies(n, head_on)
    if "head" in roles:
        n = roles["head"]
        axes = _frame_of(p.up, p.fwd)
        p.add("m_head_ref", p.head(n), axes, 0.05 * L, "c_root")
        p.add("m_head", p.head(n), axes, 0.05 * L, head_on)
        top = p.add("c_head", p.head(n), axes, max(p.data[n].length, 0.1 * L), "m_head", shape="ring", size=0.17 * L, mid=0.55, color=YELLOW, group="Body", label="head", limit=("neck", pair), order="XZY")
        p.copies(n, top)
    for s in "LR":
        side = p.left if s == "L" else -p.left
        color = BLUE if s == "L" else RED
        sh = chest
        if f"shoulder.{s}" in roles and all(f"{a}.{s}" in roles for a in ARM):
            n = roles[f"shoulder.{s}"]
            sh = p.add(f"c_shoulder.{s}", p.head(n), _frame_of(p.tail(n) - p.head(n), p.up), p.data[n].length, chest, shape="arc", size=0.12 * L, mid=1.0, color=color, group="Arms", label=f"shoulder.{s}", limit=("shoulder", 1), order="YXZ")
            p.copies(n, sh)
        if all(f"{a}.{s}" in roles for a in ARM):
            _limb(p, "arm", s, side, color, sh)
        elif f"upper_arm.{s}" in roles:
            p.notes.append(f"arm.{s} was left out: rig_map does not know its lower arm or hand")
        _limb(p, "leg", s, side, color, "c_hips")
    if face and top:
        _face_bones(p, top)
    at = p.head(roles["head"]) if top else hips
    p.add(SETTINGS, at + 0.4 * L * p.left + 0.2 * L * p.up, char, 0.08 * L, "c_root", shape="gear", size=0.05 * L, color=GREEN, group="Settings", label="settings", still=True)
    return p


def _limb(p, kind, s, side, color, parent):
    L, char, roles = p.leg, p.char, p.roles
    arm = kind == "arm"
    parts = [x for x in (ARM if arm else LEG) if f"{x}.{s}" in roles]
    a, b, c = (p.head(roles[f"{x}.{s}"]) for x in parts[:3])
    group = "Arms" if arm else "Legs"
    close, bend = _flex(a, b, c, p.fwd if arm else -p.fwd)
    hinge = mm.unit(np.cross(c - a, close))
    axes = {parts[0]: _frame_of(b - a, close if arm else -close), parts[1]: _frame_of(c - b, np.cross(hinge, c - b))}
    ik_axes = [_frame_of(b - a, np.cross(hinge, b - a)), axes[parts[1]]]
    end = roles[f"{parts[2]}.{s}"]
    if arm:
        axes["hand"] = _frame_of(p.tail(end) - c, _palm(p, s, side))
    else:
        axes["foot"] = _frame_of(p.tail(end) - c, p.up)
        if "toe" in parts:
            t = roles[f"toe.{s}"]
            axes["toe"] = _frame_of(p.tail(t) - p.head(t), p.up)
    size = {x: p.data[roles[f"{x}.{s}"]].length for x in parts}
    # follow the body or keep pointing the same way
    p.add(f"m_{kind}_ref.{s}", a, char, 0.05 * L, "c_root")
    p.add(f"m_{kind}.{s}", a, char, 0.05 * L, parent)
    up, straight = f"m_{kind}.{s}", {parts[1]: bend}
    for x in parts:
        r = {"upper_arm": 0.1, "lower_arm": 0.08, "hand": 0.08, "upper_leg": 0.15, "lower_leg": 0.11, "foot": 0.1, "toe": 0.07}[x] * L
        up = p.add(f"c_{x}_fk.{s}", p.head(roles[f"{x}.{s}"]), axes[x], size[x], up, shape="ring", size=r, mid=0.45, color=color, group=f"{group} FK", label=f"{x}.{s}",
                   limit=(x, 1) if x in JOINT_LIMITS else None, straight=straight.get(x, 0), order="YZX" if x in parts[1:2] else "YXZ")
        p.add(f"m_{x}_mix.{s}", p.head(roles[f"{x}.{s}"]), axes[x], size[x])
        p.copies(roles[f"{x}.{s}"], f"m_{x}_mix.{s}")
    # inverse kinematics
    p.add(f"m_{parts[0]}_ik.{s}", a, ik_axes[0], np.linalg.norm(b - a), parent)
    p.add(f"m_{parts[1]}_ik.{s}", b, ik_axes[1], np.linalg.norm(c - b), f"m_{parts[0]}_ik.{s}")
    p.add(f"m_{parts[0]}_tw.{s}", a, axes[parts[0]], size[parts[0]], f"m_{parts[0]}_ik.{s}")
    p.add(f"m_{parts[1]}_tw.{s}", b, axes[parts[1]], size[parts[1]], f"m_{parts[1]}_ik.{s}")
    grip = f"{parts[2]}_ik.{s}"
    p.add(f"m_in_{grip}", c, axes["hand"] if arm else char, 0.05 * L)
    control = p.add(f"c_{grip}", c, axes["hand"] if arm else char, 0.12 * L, f"m_in_{grip}", shape="box" if arm else "plate", color=color, group=f"{group} IK", label=f"{parts[2]}.{s}", space="root", order="XYZ",
                    size=(0.055 * L, 0.07 * L, 0.025 * L) if arm else (0.075 * L, 0.17 * L, 0.075 * L), mid=0.3 if arm else 0,
                    offset=(0, 0, 0) if arm else tuple(char.T @ ((p.floor + 0.01 * L - c @ p.up) * p.up + 0.07 * L * p.fwd)))
    goal = control
    if not arm:
        ball = p.head(roles[f"toe.{s}"]) if "toe" in parts else p.tail(end)
        tip = p.tail(roles[f"toe.{s}"]) if "toe" in parts else ball + 0.12 * L * p.fwd
        low = lambda x: x + (p.floor - x @ p.up) * p.up
        wide = 0.05 * L
        spots = {"heel": low(c) - 0.06 * L * p.fwd, "tip": low(tip), "in": low(ball) - wide * side, "out": low(ball) + wide * side}
        for k, at in spots.items():
            goal = p.add(f"m_{k}.{s}", at, char, 0.05 * L, goal)
        if "toe" in parts:
            p.add(f"c_toe_ik.{s}", ball, axes["toe"], size["toe"], goal, shape="ring", size=0.055 * L, mid=0.5, color=color, group="Legs IK", label=f"toe.{s}", limit=("toe", 1), order="YXZ")
        goal = p.add(f"m_ball.{s}", ball, char, 0.05 * L, goal)
        goal = p.add(f"c_heel.{s}", ball, char, 0.06 * L, goal, shape="arc", size=0.09 * L, color=color, group="Legs IK", label=f"heel.{s}", offset=(0, 0.2 * L, 0))
    p.add(f"m_{parts[2]}_goal.{s}", c, axes[parts[2]], 0.05 * L, goal)
    last = p.add(f"m_{parts[2]}_end.{s}", c, axes[parts[2]], size[parts[2]], f"m_{parts[1]}_tw.{s}")
    if "toe" in parts:
        p.add(f"m_toe_end.{s}", p.head(roles[f"toe.{s}"]), axes["toe"], size["toe"], last)
    pole = "elbow" if arm else "knee"
    far = b - mm.unit(close - (close @ mm.unit(c - a)) * mm.unit(c - a)) * 0.6 * (np.linalg.norm(b - a) + np.linalg.norm(c - b))
    p.add(f"m_in_{pole}.{s}", far, char, 0.05 * L)
    p.add(f"c_{pole}.{s}", far, char, 0.05 * L, f"m_in_{pole}.{s}", shape="diamond", size=0.035 * L, color=color, group=f"{group} IK", label=f"{pole}.{s}", space="root" if arm else "limb")
    p.limbs[f"{kind}.{s}"] = {"parts": parts, "pole": f"c_{pole}.{s}", "control": control, "bend": bend, "kind": kind, "side": s}
    if arm:
        _hand(p, s, side, color)


def _palm(p, s, side):
    """Which way the palm faces, from how the fingers lie."""
    at = {f: p.head(p.roles[f"{f}1.{s}"]) for f in ("index", "middle", "ring", "pinky") if f"{f}1.{s}" in p.roles}
    hand = p.roles[f"hand.{s}"]
    out = p.tail(hand) - p.head(hand)
    if len(at) >= 2:
        across = list(at.values())[-1] - list(at.values())[0]
        n = np.cross(across, out) if s == "L" else np.cross(out, across)
        if np.linalg.norm(n) > 1e-9:
            return mm.unit(n)
    # no fingers: the palm faces down with the arm out, and to the body with it hanging
    down = abs(mm.unit(out) @ p.up) > 0.85
    return -side if down else -p.up


def _hand(p, s, side, color):
    L, roles = p.leg, p.roles
    if not any(f"{f}1.{s}" in roles for f in FINGERS):
        return
    hand = roles[f"hand.{s}"]
    palm = _palm(p, s, side)
    p.add(f"c_fingers.{s}", p.tail(hand), _frame_of(p.tail(hand) - p.head(hand), palm), 0.05 * L, f"m_hand_mix.{s}", shape="square", size=0.035 * L, offset=(0, 0, -0.09 * L), color=color, group="Fingers", label=f"fingers.{s}", still=True)
    mid = p.head(roles.get(f"middle1.{s}") or roles.get(f"index1.{s}") or hand) + 0.05 * L * palm
    for f in FINGERS:
        up = f"m_hand_mix.{s}"
        for i in (1, 2, 3):
            n = roles.get(f"{f}{i}.{s}")
            if n is None:
                break
            y = p.tail(n) - p.head(n)
            axes = _frame_of(y, palm if f != "thumb" else mid - p.tail(n))
            up = p.add(f"m_{f}{i}.{s}", p.head(n), axes, 0.3 * p.data[n].length, up)
            up = p.add(f"c_{f}{i}.{s}", p.head(n), axes, p.data[n].length, up, shape="ring", size=0.014 * L, mid=0.5, color=color, group="Fingers", label=f"{f}{i}.{s}", limit=((f if f == "thumb" else "finger") + str(i), 1), order="YXZ")
            p.copies(n, up)


def _face_bones(p, head):
    from .ops_gaze import _eyes
    L = p.leg
    eyes = {s: n for s, n in _eyes(p.rig).items() if CONTROL_KEY not in p.data[n]}
    if eyes:
        axes = _frame_of(p.fwd, p.up)
        at = {s: p.head(n) for s, n in eyes.items()}
        far = 1.2 * L
        mid = (at["L"] + at["R"]) / 2 + far * p.fwd
        p.add("m_in_look", mid, p.char, 0.05 * L)
        p.add("c_look", mid, p.char, 0.05 * L, "m_in_look", shape="look", size=0.05 * L, color=YELLOW, group="Face", label="look", space="root")
        for s, n in eyes.items():
            p.add(f"c_look.{s}", at[s] + far * p.fwd, p.char, 0.03 * L, "c_look", shape="ring", size=0.03 * L, color=BLUE if s == "L" else RED, group="Face", label=f"look.{s}")
            p.add(f"m_eye.{s}", at[s], axes, 0.05 * L, head)
            p.copies(n, f"m_eye.{s}")
    jaw = next((b.name for b in p.data if CONTROL_KEY not in b and b.name.lower().replace("mixamorig:", "").strip("_.") in ("jaw", "jawbone", "lowerjaw", "def-jaw", "jaw_master")), None)
    if jaw and jaw not in p.defs:
        c = p.add("c_jaw", p.head(jaw), _frame_of(p.tail(jaw) - p.head(jaw), -p.up), p.data[jaw].length, head, shape="arc", size=0.06 * L, mid=1.0, color=YELLOW, group="Face", label="jaw")
        p.copies(jaw, c)


# ------------------------------------------------------------- building

def _in_edit(rig, fn):
    vl = bpy.context.view_layer
    prev = vl.objects.active
    if rig.name not in vl.objects or rig.hide_get() or rig.hide_viewport:
        raise OpError(f"{rig.name} is hidden or not in this view layer; show it first")
    if bpy.context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    vl.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    try:
        fn(rig.data.edit_bones)
    finally:
        bpy.ops.object.mode_set(mode="OBJECT")
        if prev is not None and prev.name in vl.objects:
            vl.objects.active = prev


def _knob(rig, bone, name, value, lo, hi, text, whole=False, items=None):
    ui = {"description": text, "default": int(value) if whole else float(value)}
    if items:
        ui["items"] = [(x.upper(), x, "", i) for i, x in enumerate(items)]
    else:
        ui.update(min=lo, max=hi, soft_min=lo, soft_max=hi)
    put_prop(rig.pose.bones[bone], name, int(value) if whole else float(value), ui)


def _at(bone, prop):
    return f'pose.bones["{bone}"]["{prop}"]'


def _copy(pb, kind, name, target, bone, **props):
    c = pb.constraints.new(kind)
    c.name = name
    c.target, c.subtarget = target, bone
    for k, v in props.items():
        setattr(c, k, v)
    return c


def _build(rig, p, limits):
    def make(ebs):
        for n in p.order:
            d = p.bones[n]
            eb = ebs.new(n)
            if eb.name != n:
                raise OpError(f"{rig.name} already has a bone called {n}")
            eb.head = d["at"]
            eb.tail = d["at"] + d["axes"][:, 1] * d["size"]
            eb.align_roll(mathutils.Vector(d["axes"][:, 2]))
            eb.use_deform = False
            if d["parent"]:
                eb.parent = ebs[d["parent"]]
            eb.inherit_scale = "NONE" if "_end." in n else "FULL"
    _in_edit(rig, make)
    arm, pose = rig.data, rig.pose.bones
    groups = {}
    for n in ("Body", "Arms", "Arms IK", "Arms FK", "Legs IK", "Legs FK", "Fingers", "Face", "Settings", "Mechanism"):
        c = arm.collections.new(n)
        c["bgmcp_group"] = 1
        groups[n] = c
    groups["Mechanism"].is_visible = False
    skeleton = arm.collections.new("Skeleton")
    skeleton["bgmcp_group"] = 1
    skeleton.is_visible = False
    for c in arm.collections_all:  # tuck the skeleton away, and remember to bring it back
        if "bgmcp_group" not in c and c.is_visible:
            c.is_visible = False
            c["bgmcp_hidden"] = 1
    for b in arm.bones:
        if b.name not in p.bones:
            skeleton.assign(b)
            continue
        b[CONTROL_KEY] = 2 if b.name in p.spec else 1
        for c in list(b.collections):
            c.unassign(b)
        groups[p.spec[b.name]["group"] if b.name in p.spec else "Mechanism"].assign(b)
    for name in [n for n, c in groups.items() if not len(c.bones)]:
        arm.collections.remove(groups.pop(name))
    for n in p.order:
        pb = pose[n]
        spec = p.spec.get(n)
        if spec is None:
            pb.rotation_mode = "XYZ" if n.startswith(("m_heel", "m_tip", "m_in.", "m_out", "m_ball", "m_upper", "m_lower")) or any(n.startswith(f"m_{f}") for f in FINGERS) else "QUATERNION"
            continue
        pb.rotation_mode = spec.get("order", "XYZ")
        pb.custom_shape = _shape(spec["shape"])
        pb.use_custom_shape_bone_size = False
        size = spec["size"]
        pb.custom_shape_scale_xyz = size if isinstance(size, tuple) else (size,) * 3
        if spec.get("flat"):
            pb.custom_shape_rotation_euler = (math.pi / 2, 0, 0)
        pb.custom_shape_translation = spec.get("offset") or (0, spec.get("mid", 0) * p.bones[n]["size"], 0)
        pb.color.palette = spec["color"]
        if spec["label"].startswith(("root", "body", "hips", "hand", "foot", "elbow", "knee", "look", "bend", "settings", "fingers", "heel", "jaw")) is False:
            pb.lock_location = (True,) * 3
        if spec.get("still"):
            pb.lock_location = (True,) * 3
        pb.lock_scale = (n != "c_root",) * 3
        if n in (SETTINGS,) or n.startswith("c_fingers"):
            pb.lock_rotation = (True,) * 3
        if n.startswith(("c_elbow", "c_knee", "c_look")):
            pb.lock_rotation = (True,) * 3
    knobs = lambda n, v, t: _knob(rig, SETTINGS, n, v, 0, 1, t)
    knobs("controls", 1, "1: the controls move the body. 0: clips on the skeleton do")
    knobs("limits", 1 if limits else 0, "1: joints stop where human joints stop")
    if "c_head" in p.bones:
        knobs("head_free", 0, "0: the head turns with the neck. 1: it keeps facing the same way")
        _loosen(rig, "m_head", "m_head_ref", "head_free")
    if "c_bend" in p.bones:
        spine = [n for n in p.order if n.startswith("m_spine") and n[7:].isdigit()]
        _copy(pose["m_spine_base"], "COPY_ROTATION", "Level", rig, "m_spine_ref")
        for n in spine:
            _copy(pose[n], "COPY_ROTATION", "Bend", rig, "c_bend", influence=1 / len(spine), target_space="LOCAL", owner_space="LOCAL")
    for limb, d in p.limbs.items():
        _wire_limb(rig, p, limb, d, knobs)
    for n, spec in p.spec.items():
        if spec.get("space") and n != "c_body":
            _spaces(rig, p, n, spec["space"])
        if spec.get("limit"):
            _limit(rig, n, spec)
    for s in "LR":
        if f"c_fingers.{s}" in p.bones:
            _wire_fingers(rig, p, s)
        if f"m_eye.{s}" in p.bones:
            pb = pose[f"m_eye.{s}"]
            _copy(pb, "DAMPED_TRACK", "Look", rig, f"c_look.{s}", track_axis="TRACK_Y")
            c = pb.constraints.new("LIMIT_ROTATION")
            c.name, c.owner_space = "Limits", "LOCAL"
            a = math.radians(EYE_LIMIT)
            c.use_limit_x = c.use_limit_z = True
            c.min_x = c.min_z = -a
            c.max_x = c.max_z = a
    for bone, m in p.defs.items():
        pb = pose[bone]
        _copy(pb, "COPY_TRANSFORMS", "Controls", rig, m)
        drive(rig, f'{pb.path_from_id()}.constraints["Controls"].influence', -1, [(rig, _at(SETTINGS, "controls"))])


def _loosen(rig, bone, ref, knob):
    pb = rig.pose.bones[bone]
    _copy(pb, "COPY_ROTATION", "Free", rig, ref)
    drive(rig, f'{pb.path_from_id()}.constraints["Free"].influence', -1, [(rig, _at(SETTINGS, knob))])


def _spaces(rig, p, control, default):
    holder = "m_in_" + control[2:]
    spine = [n for n in p.order if n.startswith("c_spine")]
    where = {"root": "c_root", "body": "c_body", "chest": spine[-1] if spine else "c_hips"}
    if "c_head" in p.bones:
        where["head"] = "c_head"
    limb = next((d for d in p.limbs.values() if d["pole"] == control), None)
    if limb:
        where["limb"] = limb["control"]
    names = [s for s in SPACES if s in where]
    _knob(rig, control, "space", names.index(default), 0, 0, "What this follows", whole=True, items=names)
    con = rig.pose.bones[holder].constraints.new("ARMATURE")
    con.name = "Space"
    for i, s in enumerate(names):
        t = con.targets.new()
        t.target, t.subtarget = rig, where[s]
        drive(rig, f'{rig.pose.bones[holder].path_from_id()}.constraints["Space"].targets[{i}].weight', -1, [(rig, _at(control, "space"))],
              points=[[i - 1, 0], [i, 1], [i + 1, 0]])


def _limit(rig, n, spec):
    part, share = spec["limit"]
    c = rig.pose.bones[n].constraints.new("LIMIT_ROTATION")
    c.name, c.owner_space, c.use_transform_limit = "Limits", "LOCAL", True
    c.euler_order = rig.pose.bones[n].rotation_mode
    for axis, (lo, hi), rest in zip("xyz", JOINT_LIMITS[part], (spec.get("straight", 0), 0, 0)):
        setattr(c, f"use_limit_{axis}", True)
        setattr(c, f"min_{axis}", math.radians(lo / share - rest))
        setattr(c, f"max_{axis}", math.radians(hi / share - rest))
    drive(rig, f'{rig.pose.bones[n].path_from_id()}.constraints["Limits"].influence', -1, [(rig, _at(SETTINGS, "limits"))])


def _wire_limb(rig, p, limb, d, knobs):
    pose, s, kind, parts = rig.pose.bones, d["side"], d["kind"], d["parts"]
    knobs(f"{kind}_ik.{s}", 1 if kind == "leg" else 0, f"0: rotate the {kind} joint by joint. 1: place the {parts[2]} and the {kind} follows")
    knobs(f"{kind}_free.{s}", 0, f"1: the {kind} keeps its direction when the body turns (joint by joint only)")
    knobs(f"{kind}_stretch.{s}", 0, f"1: the {kind} lengthens to reach what is too far")
    _loosen(rig, f"m_{kind}.{s}", f"m_{kind}_ref.{s}", f"{kind}_free.{s}")
    up, low = pose[f"m_{parts[0]}_ik.{s}"], pose[f"m_{parts[1]}_ik.{s}"]
    con = _copy(low, "IK", "Reach", rig, f"m_{parts[2]}_goal.{s}", chain_count=2, iterations=500)
    con.pole_target, con.pole_subtarget = rig, d["pole"]
    b0, b1, pl = up.bone, low.bone, rig.data.bones[d["pole"]].head_local
    normal = (b1.tail_local - b0.head_local).cross(pl - b0.head_local)
    axis = normal.cross(b0.tail_local - b0.head_local)
    side = b0.matrix_local.to_3x3().col[0]  # Bone.x_axis is relative to the parent
    ang = side.angle(axis)
    if side.cross(axis).angle(b0.tail_local - b0.head_local) < 1:
        ang = -ang
    con.pole_angle = ang
    con.use_stretch = False
    drive(rig, f'{low.path_from_id()}.constraints["Reach"].use_stretch', -1, [(rig, _at(SETTINGS, f"{kind}_stretch.{s}"))])
    up.ik_stretch = low.ik_stretch = 0.1
    low.lock_ik_y = low.lock_ik_z = True
    low.use_ik_limit_x = True
    lo, hi = JOINT_LIMITS[parts[1]][0]
    low.ik_min_x, low.ik_max_x = math.radians(min(-d["bend"], -0.01)), math.radians(hi - d["bend"])
    low.rotation_euler[0] = math.radians(12)  # tells the solver which way the joint bends
    for pb in (up, low):
        pb.rotation_mode = "XYZ"
    for x, name in ((parts[0], "twist_upper"), (parts[1], "twist_lower")):
        _knob(rig, d["pole"], name, 0, -180, 180, "Degrees to turn this part of the limb about its own length")
        drive(rig, f'pose.bones["m_{x}_tw.{s}"].rotation_euler', 1, [(rig, _at(d["pole"], name))], points=[[-360, -math.tau], [360, math.tau]])
    _copy(pose[f"m_{parts[2]}_end.{s}"], "COPY_ROTATION", "Turn", rig, f"m_{parts[2]}_goal.{s}")
    pose[f"m_{parts[2]}_end.{s}"].rotation_mode = "YXZ"
    _limit(rig, f"m_{parts[2]}_end.{s}", {"limit": (parts[2], 1)})
    ends = {parts[0]: f"m_{parts[0]}_tw.{s}", parts[1]: f"m_{parts[1]}_tw.{s}", parts[2]: f"m_{parts[2]}_end.{s}"}
    if "toe" in parts:
        _copy(pose[f"m_toe_end.{s}"], "COPY_ROTATION", "Turn", rig, f"c_toe_ik.{s}")
        ends["toe"] = f"m_toe_end.{s}"
    for x in parts:
        pb = pose[f"m_{x}_mix.{s}"]
        _copy(pb, "COPY_TRANSFORMS", "FK", rig, f"c_{x}_fk.{s}")
        _copy(pb, "COPY_TRANSFORMS", "IK", rig, ends[x])
        drive(rig, f'{pb.path_from_id()}.constraints["IK"].influence', -1, [(rig, _at(SETTINGS, f"{kind}_ik.{s}"))])
    if kind == "leg":
        foot = d["control"]
        _knob(rig, foot, "roll", 0, -60, 90, "Degrees. Below 0: back on the heel. 0 to 45: up on the ball. Above: up on the toe tip")
        _knob(rig, foot, "bank", 0, -60, 60, "Degrees. Above 0: onto the outer edge. Below: onto the inner edge")
        r, deg = (rig, _at(foot, "roll")), math.radians
        turn = lambda bone, axis, src, pts: drive(rig, f'pose.bones["{bone}.{s}"].rotation_euler', axis, [src], points=[[x, deg(y)] for x, y in pts])
        turn("m_heel", 0, r, [[-90, -90], [0, 0]])
        turn("m_ball", 0, r, [[0, 0], [45, 45], [90, 25]])
        turn("m_tip", 0, r, [[45, 0], [90, 50]])
        k = 1 if s == "L" else -1  # leaning to the outside is a turn about the way the foot points
        b = (rig, _at(foot, "bank"))
        turn("m_out", 1, b, [[0, 0], [90, 90 * k]])
        turn("m_in", 1, b, [[-90, -90 * k], [0, 0]])


def _wire_fingers(rig, p, s):
    hub = f"c_fingers.{s}"
    here = [f for f in FINGERS if f"m_{f}1.{s}" in p.bones]
    _knob(rig, hub, "fist", 0, -0.3, 1, "Closes the whole hand")
    _knob(rig, hub, "spread", 0, -1, 1, "Fans the fingers out")
    for f in here:
        _knob(rig, hub, f, 0, -0.3, 1, f"Curls the {f}")
        for i in (1, 2, 3):
            m = f"m_{f}{i}.{s}"
            if m not in p.bones:
                break
            full = math.radians((CURL_THUMB if f == "thumb" else CURL)[i])
            drive(rig, f'pose.bones["{m}"].rotation_euler', 0, [(rig, _at(hub, "fist")), (rig, _at(hub, f))], points=[[-0.3, -0.3 * full], [1, full]])
        # +Z turns a finger towards the thumb on one hand and away on the other
        to_thumb = p.bones[f"m_{f}1.{s}"]["axes"][:, 0] @ p.fwd
        k = -math.copysign(1.0, to_thumb) if abs(to_thumb) > 0.2 else (1 if s == "L" else -1)
        drive(rig, f'pose.bones["m_{f}1.{s}"].rotation_euler', 2, [(rig, _at(hub, "spread"))], points=[[-1, -k * math.radians(SPREAD[f])], [1, k * math.radians(SPREAD[f])]])


def _strip(rig):
    """Take the control rig off again. The skeleton is as it was."""
    arm = rig.data
    mine = {b.name for b in arm.bones if CONTROL_KEY in b}
    for pb in rig.pose.bones:
        for c in [c for c in pb.constraints if c.name == "Controls" and getattr(c, "target", None) == rig]:
            pb.constraints.remove(c)
    if rig.animation_data:
        for f in list(rig.animation_data.drivers):
            q = f.data_path.split('"')
            if len(q) > 1 and (q[1] in mine or '.constraints["Controls"]' in f.data_path):
                rig.animation_data.drivers.remove(f)
        act = rig.animation_data.action
        if act is not None and NOTE in act:
            rig.animation_data.action = None
    if mine:
        _in_edit(rig, lambda ebs: [ebs.remove(ebs[n]) for n in mine if n in ebs])
    for c in list(arm.collections_all):
        if "bgmcp_group" in c:
            arm.collections.remove(c)
        elif "bgmcp_hidden" in c:
            c.is_visible = True
            del c["bgmcp_hidden"]
    rig.data.pop(NOTE, None)
    return len(mine)


def rig_note(rig):
    try:
        note = json.loads(rig.data.get(NOTE, ""))
    except (TypeError, ValueError):
        note = None
    if not note or SETTINGS not in rig.pose.bones:
        raise OpError(f"{rig.name} has no control rig; build one with control_rig")
    return note


def op_control_rig(args):
    rig = _armature(_name(args, "armature"))
    if rig.library or rig.data.library:
        raise OpError(f"{rig.name} is linked from another file and cannot be changed here")
    if rig.data.users > 1:
        raise OpError(f"{rig.name} shares its skeleton with another object; make it single-user first")
    has = SETTINGS in rig.data.bones
    if args.get("remove") is True:
        if not has:
            raise OpError(f"{rig.name} has no control rig")
        return {"armature": rig.name, "removed_bones": _strip(rig)}
    if has:
        raise OpError(f"{rig.name} already has a control rig; pass remove true first to build it again")
    roles = _roles(rig, tuple(f"{x}.{s}" for s in "LR" for x in LEG[:3]) + ("hips",))
    for r, n in roles.items():
        for x in n if isinstance(n, list) else [n]:
            for c in rig.pose.bones[x].constraints:
                if not c.mute:
                    raise OpError(f"{x} already has a constraint ({c.name}). This looks like a rig with controls; remove or mute its constraints first.")
    p = _plan(rig, roles, args.get("face", True) is not False)
    clash = [n for n in p.bones if n in rig.data.bones]
    if clash:
        raise OpError(f"{rig.name} already has a bone called {clash[0]}")
    ad = rig.animation_data
    playing = bool(ad and (ad.action or any(not t.mute for t in ad.nla_tracks)))
    try:
        _build(rig, p, args.get("limits", True) is not False)
        rig.data[MAP_KEY] = json.dumps(roles)
        rig.data[NOTE] = json.dumps({"version": 1, "limbs": p.limbs, "defs": p.defs, "leg": p.leg, "names": {v["label"]: n for n, v in p.spec.items() if not n.endswith(("_fk.L", "_fk.R"))},
                                     "fk": {v["label"]: n for n, v in p.spec.items() if n.endswith(("_fk.L", "_fk.R"))}, "bones": sorted(p.bones)})
        bpy.context.view_layer.update()
        off = _rest_error(rig, p)
        if off[0] > 1e-3 * p.leg or off[1] > 0.3:
            raise OpError(f"the controls would move the rest pose by {off[0]:.4f} and {off[1]:.2f} degrees at {off[2]}; nothing was changed")
        if playing:
            rig.pose.bones[SETTINGS]["controls"] = 0.0
            rig.update_tag()
    except Exception:
        _strip(rig)
        raise
    out = {"armature": rig.name, "controls": list(json.loads(rig.data[NOTE])["names"]), "joint_controls": list(json.loads(rig.data[NOTE])["fk"]), "limbs": list(p.limbs),
           "bones_added": len(p.bones), "rest_moved_mm": round(1000 * off[0] * Body(rig).skel.scale, 3), "limits": args.get("limits", True) is not False}
    if playing:
        out["note"] = "the rig already plays a clip, so the controls are off. rig_transfer copies the clip onto them."
    if p.notes:
        out["left_out"] = p.notes
    return out


def _rest_error(rig, p):
    """How far the controls at rest move the skeleton: distance, degrees, and where."""
    ev = rig.evaluated_get(bpy.context.evaluated_depsgraph_get())
    worst = [0.0, 0.0, ""]
    ad = rig.animation_data
    for n in p.defs:
        m, r = np.array(ev.pose.bones[n].matrix), np.array(rig.data.bones[n].matrix_local)
        d = float(np.linalg.norm(m[:3, 3] - r[:3, 3]))
        a = float(mm.rotation_angle(m[:3, :3].T @ r[:3, :3]))
        if d > worst[0] or a > worst[1]:
            worst[2] = n
        worst[0], worst[1] = max(worst[0], d), max(worst[1], a)
    return worst


# ------------------------------------------------------------- working out where controls go

def _mat(R, P):
    m = np.zeros((*np.shape(R)[:-2], 4, 4))
    m[..., :3, :3], m[..., :3, 3], m[..., 3, 3] = R, P, 1
    return m


class Solver:
    """Control poses that reproduce a skeleton pose. Everything is in armature
    space; D maps skeleton bones to 4x4 poses over frames."""

    def __init__(self, rig, note):
        self.rig, self.note = rig, note
        self.bones = rig.data.bones
        self.rest = {n: np.array(self.bones[n].matrix_local) for n in [*note["bones"], *note["defs"]]}
        self.inv = {n: np.linalg.inv(m) for n, m in self.rest.items()}
        self.roles = _roles(rig)
        self.names = {**note["names"], **{f"fk {k}": v for k, v in note["fk"].items()}}

    def carried(self, D, bone, control):
        """Where a control sits if it is fixed to a skeleton bone."""
        return D @ self.inv[bone] @ self.rest[control]

    def limb(self, D, limb, twist=True):
        """IK controls for one limb: poses, and values for its sliders."""
        d = self.note["limbs"][limb]
        s, parts = d["side"], d["parts"]
        bone = {x: self.roles[f"{x}.{s}"] for x in parts}
        a, b, c = (D[bone[x]][:, :3, 3] for x in parts[:3])
        C, props = {}, {}
        if d["kind"] == "arm":
            C[d["control"]] = self.carried(D[bone["hand"]], bone["hand"], d["control"])
        else:
            lead = "toe" if "toe" in parts else "foot"
            foot = self.carried(D[bone[lead]], bone[lead], d["control"])
            C[d["control"]] = foot
            C[f"c_heel.{s}"] = self.carried(D[bone["foot"]], bone["foot"], f"c_heel.{s}")
            if lead == "toe":
                C[f"c_toe_ik.{s}"] = self.carried(D[bone["toe"]], bone["toe"], f"c_toe_ik.{s}")
            props[d["control"]] = {"roll": np.zeros(len(a)), "bank": np.zeros(len(a))}
        line = mm.unit(c - a)
        out = (b - a) - np.sum((b - a) * line, -1, keepdims=True) * line
        up = [f"m_{parts[0]}_ik.{s}", f"m_{parts[1]}_ik.{s}"]
        held = self.carried(D[bone[parts[0]]], bone[parts[0]], up[0])[:, :3, :3]
        guess = -held[..., 2] - np.sum(-held[..., 2] * line, -1, keepdims=True) * line
        bend = mm.angle_between(b - a, c - b)
        w = mm.smooth((bend - 0.5) / 2)[:, None]
        # a knee that bends the other way than its hinge says is measurement noise in a straight leg
        w = np.where(np.sum(out * guess, -1, keepdims=True) < 0, mm.smooth((bend[:, None] - 12) / 10), w)
        aim = mm.unit(w * mm.unit(out, mm.unit(guess)) + (1 - w) * mm.unit(guess))
        far = 0.6 * (np.linalg.norm(b - a, axis=-1) + np.linalg.norm(c - b, axis=-1))[:, None]
        R = np.broadcast_to(self.rest[d["pole"]][:3, :3], (len(a), 3, 3))
        C[d["pole"]] = _mat(R, b + aim * far)
        turns = {}
        for x, m, y in ((parts[0], up[0], b - a), (parts[1], up[1], c - b)):
            y = mm.unit(y)
            z = mm.unit(-(aim - np.sum(aim * y, -1, keepdims=True) * y))
            solved = np.stack([np.cross(y, z), y, z], -1)
            want = self.carried(D[bone[x]], bone[x], m)[:, :3, :3]
            rel = np.swapaxes(solved, -1, -2) @ want
            turns[x] = np.degrees(np.unwrap(np.arctan2(rel[:, 0, 2] - rel[:, 2, 0], rel[:, 0, 0] + rel[:, 2, 2])))
        props[d["pole"]] = {k: np.clip(turns[x], -360, 360) if twist else np.zeros(len(a)) for k, x in (("twist_upper", parts[0]), ("twist_lower", parts[1]))}
        return C, props

    def joints(self, D, limb):
        d = self.note["limbs"][limb]
        return {f"c_{x}_fk.{d['side']}": self.carried(D[self.roles[f"{x}.{d['side']}"]], self.roles[f"{x}.{d['side']}"], f"c_{x}_fk.{d['side']}") for x in d["parts"]}

    def whole(self, D):
        """Every control, for a whole pose."""
        r, C, props = self.roles, {}, {}
        F = len(D[r["hips"]])
        C["c_root"] = np.broadcast_to(self.rest["c_root"], (F, 4, 4))
        hips = self.carried(D[r["hips"]], r["hips"], "c_hips")
        char = self.rest["c_body"][:3, :3]
        local = np.einsum("ji,fjk,kl->fil", char, hips[:, :3, :3], np.eye(3))
        yaw = np.arctan2(local[:, 1, 0], local[:, 0, 0])
        yaw = np.where(np.hypot(local[:, 1, 0], local[:, 0, 0]) > 0.2, yaw, 0.0)
        C["c_body"] = _mat(char @ mm.axis_angle(np.tile([0.0, 0, 1], (F, 1)), np.unwrap(yaw)), hips[:, :3, 3])
        C["c_hips"] = hips
        spine = r.get("spine", [])
        for i, n in enumerate(spine):
            C[f"c_spine{i + 1}"] = self.carried(D[n], n, f"c_spine{i + 1}")
        if spine:
            C["c_bend"] = C["c_body"] @ self.inv["c_body"] @ self.rest["c_bend"]
        one = {"c_neck": r.get("neck"), "c_head": r.get("head"), **{f"c_shoulder.{s}": r.get(f"shoulder.{s}") for s in "LR"},
               **{f"c_{f}{i}.{s}": r.get(f"{f}{i}.{s}") for s in "LR" for f in FINGERS for i in (1, 2, 3)}}
        for c, n in one.items():
            if n and c in self.rest:
                C[c] = self.carried(D[n], n, c)
        for limb in self.note["limbs"]:
            C.update(self.joints(D, limb))
            more, knobs = self.limb(D, limb)
            C.update(more)
            props.update(knobs)
        for s in "LR":
            if f"c_fingers.{s}" in self.rest:
                props[f"c_fingers.{s}"] = {k: np.zeros(F) for k in ("fist", "spread", *(f for f in FINGERS if f"c_{f}1.{s}" in self.rest))}
        if "c_look" in self.rest:
            from .ops_gaze import _eyes
            spots = {}
            for s, n in _eyes(self.rig).items():
                eye = self.carried(D[n], n, f"m_eye.{s}")
                far = np.linalg.norm(self.rest[f"c_look.{s}"][:3, 3] - self.rest[f"m_eye.{s}"][:3, 3])
                spots[s] = eye[:, :3, 3] + eye[:, :3, 1] * far
            still = np.broadcast_to(self.rest["c_look"][:3, :3], (F, 3, 3))
            C["c_look"] = _mat(still, (spots["L"] + spots["R"]) / 2)
            for s in "LR":
                C[f"c_look.{s}"] = _mat(still, spots[s])
        if "c_jaw" in self.rest:
            n = next(b for b, m in self.note["defs"].items() if self.bones[m].parent.name == "c_jaw")
            C["c_jaw"] = self.carried(D[n], n, "c_jaw")
        return C, props

    def held(self, C, n):
        """The pose of a bone that only follows its parent, with every slider at its default."""
        if n in C:
            return C[n]
        if n.endswith("_mix.L") or n.endswith("_mix.R"):  # shows whichever way the limb is driven
            return self.held(C, f"c_{n[2:-6]}_fk{n[-2:]}")
        if n.startswith("m_in_"):
            return C["c_root"] @ self.inv["c_root"] @ self.rest[n]
        parent = self.bones[n].parent.name
        out = self.held(C, parent) @ self.inv[parent] @ self.rest[n]
        if n == "m_spine_base":
            out = out.copy()
            out[:, :3, :3] = (C["c_body"] @ self.inv["c_body"] @ self.rest[n])[:, :3, :3]
        return out

    def basis(self, C):
        """Each control's own channels: rotation matrices and offsets."""
        out = {}
        for n, m in C.items():
            parent = self.bones[n].parent
            base = self.held(C, parent.name) @ self.inv[parent.name] @ self.rest[n] if parent else np.broadcast_to(self.rest[n], m.shape)
            rel = np.linalg.inv(base) @ m
            out[n] = (rel[:, :3, :3], rel[:, :3, 3])
        return out


def _now(rig, names):
    ev = rig.evaluated_get(bpy.context.evaluated_depsgraph_get())
    out = {}
    for n in names:
        m = np.array(ev.pose.bones[n].matrix)
        m[:3, :3] = _clean(m[:3, :3])
        out[n] = m[None]
    return out


def _clean(R):
    """The nearest pure rotation, so stretched limbs do not leak scale into controls."""
    u, _, v = np.linalg.svd(R)
    return u @ np.diag([1, 1, np.linalg.det(u @ v)]) @ v


def _gap(rig, D, names):
    """Largest difference between a wanted and the present pose, in mm and degrees."""
    got = _now(rig, names)
    s = Body(rig).skel.scale
    mmm = max(float(np.linalg.norm(got[n][0, :3, 3] - D[n][0, :3, 3])) for n in names) * s * 1000
    deg = max(float(mm.rotation_angle(got[n][0, :3, :3].T @ D[n][0, :3, :3])) for n in names)
    return round(mmm, 3), round(deg, 3)


# ------------------------------------------------------------- the controls' own action

def control_action(rig):
    """The action that holds the controls' keys. Never writes into a clip."""
    ad = rig.animation_data or rig.animation_data_create()
    if ad.action is not None and NOTE in ad.action:
        return ad.action
    mine = next((a for a in bpy.data.actions if NOTE in a and a.get(NOTE) == rig.name), None)
    if mine is None:
        act, slot, _ = _new_action(f"{rig.name[:50]}Controls", "OBJECT", rig.name)
        act[NOTE] = rig.name
        act.use_fake_user = True
    else:
        act, slot = mine, mine.slots[0]
    if ad.action is not None:
        ad.action.use_fake_user = True
    ad.action, ad.action_slot = act, slot
    return act


def _on(rig):
    if not rig.pose.bones[SETTINGS]["controls"]:
        rig.pose.bones[SETTINGS]["controls"] = 1.0
        rig.update_tag()
        return True
    return False


def _keyed(rig, path):
    return any(f.data_path == path for f in _fcurves(rig))


def _set(rig, bone, prop, value, frame=None):
    pb = rig.pose.bones[bone]
    pb[prop] = int(round(value)) if isinstance(pb[prop], int) else float(value)
    if frame is not None:
        pb.keyframe_insert(f'["{prop}"]', frame=frame, group=bone)
        if prop == "space" or isinstance(pb[prop], int):
            for f in _fcurves(rig):
                if f.data_path == _at(bone, prop):
                    for k in f.keyframe_points:
                        k.interpolation = "CONSTANT"


def _place(rig, bone, matrix):
    """Put a control at an armature-space pose. Its parent must be up to date."""
    pb = rig.pose.bones[bone]
    was = pb.rotation_euler.copy()
    pb.matrix = mathutils.Matrix(np.asarray(matrix).tolist())
    pb.scale = (1, 1, 1)
    if len(pb.rotation_mode) == 3:
        pb.rotation_euler = pb.matrix_basis.to_3x3().to_euler(pb.rotation_mode, was)
    bpy.context.view_layer.update()


def _key_place(rig, bone, frame, what=("location", "rotation_euler")):
    for ch in what:
        rig.pose.bones[bone].keyframe_insert(ch, frame=frame, group=bone)


# ------------------------------------------------------------- posing with plain words

def _control(note, name):
    for table in (note["names"], note["fk"]):
        if name in table:
            return table[name]
    raise OpError(f"no control named {name!r}. There are: {', '.join([*note['names'], *note['fk']])}")


PART_KEYS = {"at", "object", "move", "turn_deg", "set", "space"}


def _check_keys(rig, note, rows):
    plan, total = [], 0
    if not isinstance(rows, list) or not 1 <= len(rows) <= 512:
        raise OpError("keys must list 1 to 512 poses")
    last = -math.inf
    for i, row in enumerate(rows):
        if not isinstance(row, dict) or not isinstance(row.get("controls"), dict) or not row["controls"]:
            raise OpError(f"keys[{i}] needs frame and controls")
        fr = int(_frame(row.get("frame"), f"keys[{i}].frame"))
        if fr <= last:
            raise OpError("keys must be in frame order, one entry per frame")
        last = fr
        steps = []
        for name, want in row["controls"].items():
            where = f"keys[{i}].{name}"
            bone = _control(note, name)
            pb = rig.pose.bones[bone]
            if not isinstance(want, dict) or not want or set(want) - PART_KEYS:
                raise OpError(f"{where} takes at, object, move, turn_deg, space and set")
            if sum(k in want for k in ("at", "object", "move")) > 1:
                raise OpError(f"{where}: use one of at, object or move")
            fixed = [k for k in ("at", "object", "move") if k in want and all(pb.lock_location)]
            if fixed:
                raise OpError(f"{where} can only turn; use turn_deg")
            if "turn_deg" in want and all(pb.lock_rotation):
                raise OpError(f"{where} does not turn")
            step = {"bone": bone, "name": name}
            if "at" in want:
                step["at"] = _vec(want, "at", None)
            if "object" in want:
                step["object"] = _obj(_name(want, "object"))
            if "move" in want:
                step["move"] = _vec(want, "move", None)
            if "turn_deg" in want:
                step["turn"] = _vec(want, "turn_deg", None, -3600, 3600)
            if "space" in want:
                if "space" not in pb.keys():
                    raise OpError(f"{where} has no space to choose")
                names = _space_names(pb)
                if want["space"] not in names:
                    raise OpError(f"{where}: space must be one of: {', '.join(names)}")
                step["space"] = names.index(want["space"])
            if "set" in want:
                sliders = _sliders(pb)
                if not isinstance(want["set"], dict) or not want["set"]:
                    raise OpError(f"{where}.set takes slider names and numbers")
                for k, v in want["set"].items():
                    if k not in sliders:
                        raise OpError(f"{where}: no slider {k!r}. There are: {', '.join(sliders) or 'none'}")
                    lo, hi = sliders[k]
                    if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
                        raise OpError(f"{where}.{k} must be between {lo} and {hi}")
                step["set"] = want["set"]
            steps.append(step)
            total += 1
        plan.append((fr, steps))
    if total > 4096:
        raise OpError("at most 4096 control keys per call")
    return plan, total


def _space_names(pb):
    return [i[1] for i in pb.id_properties_ui("space").as_dict()["items"]]


def _sliders(pb):
    out = {}
    for k in pb.keys():
        if k == "space" or k.startswith(("_", "bgmcp_")) or not isinstance(pb[k], (int, float)):
            continue
        ui = pb.id_properties_ui(k).as_dict()
        out[k] = (ui["min"], ui["max"])
    return out


def _natural_arm(rig, d, frame, pole, hand):
    """Elbow down and a little out, forearm turned with the hand, hand in line with the forearm."""
    s, pb = d["side"], rig.pose.bones
    rest = lambda n: np.array(rig.data.bones[n].matrix_local)
    now = lambda n: _now(rig, [n])[n][0]
    upper, lower = f"m_upper_arm_ik.{s}", f"m_lower_arm_ik.{s}"
    if pole:
        a, c = now(upper)[:3, 3], now(f"m_hand_goal.{s}")[:3, 3]
        base = rig.data.bones[f"m_arm.{s}"].parent
        base = (base.parent if base.name == f"c_shoulder.{s}" else base).name
        turned = now(base)[:3, :3] @ rest(base)[:3, :3].T @ rest("c_body")[:3, :3]  # left, back, up of the chest
        out = turned[:, 0] * (1 if s == "L" else -1)
        line = mm.unit(c - a)
        want = -turned[:, 2] + 0.35 * out + 0.45 * turned[:, 1] + 0.6 * max(0.0, float(line @ -turned[:, 2])) * turned[:, 1]
        want = want - (want @ line) * line
        size = rig.data.bones[f"c_upper_arm_fk.{s}"].length + rig.data.bones[f"c_lower_arm_fk.{s}"].length
        at = rest(d["pole"])
        at[:3, 3] = (a + c) / 2 + mm.unit(want) * 0.8 * size
        _place(rig, d["pole"], at)
        _key_place(rig, d["pole"], frame, ("location",))
    if hand:
        spot = _now(rig, [d["control"]])[d["control"]][0]
        straight = now(lower) @ np.linalg.inv(rest(lower)) @ rest(d["control"])
        straight[:3, 3] = spot[:3, 3]
        _place(rig, d["control"], straight)
        _key_place(rig, d["control"], frame)
    if pole:
        # a forearm turns along its whole length, so it takes half of what the hand turns
        rel = (now(lower) @ np.linalg.inv(rest(lower)))[:3, :3].T @ (now(f"m_hand_goal.{s}") @ np.linalg.inv(rest(f"m_hand_goal.{s}")))[:3, :3]
        axes = rest(lower)[:3, :3]
        rel = axes.T @ rel @ axes
        turn = math.degrees(math.atan2(rel[0, 2] - rel[2, 0], rel[0, 0] + rel[2, 2]))
        _set(rig, d["pole"], "twist_lower", max(-90.0, min(90.0, 0.6 * turn)), frame)
        rig.update_tag()
        bpy.context.view_layer.update()


def _shift(rig, plan, interp):
    """Lay changes over motion that is there: each key says how far to move, turn or
    slide from what the control does now, and the change is held outside the keys."""
    scene, asks = _scene(), {}
    for fr, steps in plan:
        for st in steps:
            asks.setdefault(st["bone"], []).append((fr, st))
    for bone in sorted(asks, key=lambda b: _rank(rig, b)):  # the trunk first: limbs may ride on it
        pb, change = rig.pose.bones[bone], {}
        base = pb.path_from_id()
        for fr, st in asks[bone]:
            scene.frame_set(fr)
            if "move" in st:
                delta = np.array(st["move"]) / Body(rig).skel.scale
            elif "at" in st or "object" in st:
                goal = st["at"] if "at" in st else st["object"].evaluated_get(bpy.context.evaluated_depsgraph_get()).matrix_world.translation
                m, was, turned = pb.matrix.copy(), pb.location.copy(), pb.rotation_euler.copy()
                m.translation = rig.matrix_world.inverted() @ mathutils.Vector(goal)
                pb.matrix = m
                delta = np.array(pb.location - was)
                pb.scale, pb.rotation_euler = (1, 1, 1), turned
            else:
                delta = None
            if delta is not None:
                for i in range(3):
                    change.setdefault((f"{base}.location", i), []).append((fr, float(delta[i])))
            for i in range(3) if "turn" in st else ():
                change.setdefault((f"{base}.rotation_euler", i), []).append((fr, math.radians(st["turn"][i])))
            for k, v in st.get("set", {}).items():
                change.setdefault((_at(bone, k), 0), []).append((fr, float(v) - float(pb[k])))
        curves = {(f.data_path, f.array_index): f for f in _fcurves(rig)}
        for (path, i), rows in change.items():
            f = curves[path, i]
            t, v = (np.array(x, float) for x in zip(*rows))
            if len(f.keyframe_points) == 1 and len(rows) > 1:  # a still channel needs keys where it starts to move
                still = f.keyframe_points[0].co.y
                for x in t:
                    f.keyframe_points.insert(x, still, options={"FAST"})
                f.update()
            for k in f.keyframe_points:
                j = int(np.searchsorted(t, k.co.x))
                if j == 0 or j == len(t):
                    d = v[0] if j == 0 else v[-1]
                else:
                    u = (k.co.x - t[j - 1]) / (t[j] - t[j - 1])
                    u = {"BEZIER": u * u * (3 - 2 * u), "LINEAR": u, "CONSTANT": float(u >= 1)}[interp]
                    d = v[j - 1] + (v[j] - v[j - 1]) * u
                k.co.y += d
                k.handle_left.y += d
                k.handle_right.y += d
            f.update()
        rig.update_tag()


def _depth(rig, bone):
    n, b = 0, rig.data.bones[bone]
    while b.parent:
        n, b = n + 1, b.parent
    return n


FIRST = ("c_root", "c_body", "c_hips", "c_bend", "c_spine", "c_neck", "c_head", "c_shoulder")


def _rank(rig, bone):
    """The trunk before the limbs, since limbs can follow the trunk."""
    return (next((i for i, n in enumerate(FIRST) if bone.startswith(n)), len(FIRST) + (bone.startswith(("c_elbow", "c_knee")))), _depth(rig, bone))


def op_control_keys(args):
    rig = _armature(_name(args, "armature"))
    note = rig_note(rig)
    plan, total = _check_keys(rig, note, args.get("keys"))
    interp = {"smooth": "BEZIER", "linear": "LINEAR", "hold": "CONSTANT"}[_choice(args, "easing", "smooth", ("smooth", "linear", "hold"))]
    on_top = args.get("on_top", False)
    if not isinstance(on_top, bool):
        raise OpError("on_top must be true or false")
    if on_top:
        ad = rig.animation_data
        if not (ad and ad.action and NOTE in ad.action):
            raise OpError("on_top changes motion on the controls, and there is none; copy a clip onto them with rig_transfer first")
        moving = {f.data_path for f in _fcurves(rig)}
        for _, steps in plan:
            for st in steps:
                base = rig.pose.bones[st["bone"]].path_from_id()
                need = [f"{base}.location"] * any(k in st for k in ("at", "object", "move")) + [f"{base}.rotation_euler"] * ("turn" in st) + [_at(st["bone"], k) for k in st.get("set", {})]
                if "space" in st:
                    raise OpError(f"{st['name']}: space does not go with on_top; use rig_switch")
                for n in need:
                    if n not in moving:
                        raise OpError(f"{st['name']} has no motion there to change; leave on_top out to key it")
    act = control_action(rig)
    said = []
    if _on(rig):
        said.append("the controls were off and are on now")
    knobs = rig.pose.bones[SETTINGS]
    # a limb that is given a place needs its limb set to follow the hand or foot
    for limb, d in note["limbs"].items():
        k = f"{d['kind']}_ik.{d['side']}"
        ik = {d["control"], d["pole"], f"c_heel.{d['side']}", f"c_toe_ik.{d['side']}"} if d["kind"] == "leg" else {d["control"], d["pole"]}
        touched = {st["bone"] for _, steps in plan for st in steps}
        fk = {f"c_{x}_fk.{d['side']}" for x in d["parts"]}
        switched = any("set" in st and k in st["set"] for _, steps in plan for st in steps)
        if not _keyed(rig, _at(SETTINGS, k)) and not switched:
            if touched & ik and not touched & fk and knobs[k] < 1:
                _set(rig, SETTINGS, k, 1)
                said.append(f"{limb} now follows its {d['parts'][2]} (IK)")
            elif touched & fk and not touched & ik and knobs[k] > 0:
                _set(rig, SETTINGS, k, 0)
                said.append(f"{limb} now turns joint by joint (FK)")
    # arms that are only told where the hand goes get a natural elbow and wrist
    try:
        auto = set(json.loads(act.get("bgmcp_auto", "[]")))
    except (TypeError, ValueError):
        auto = set()
    for limb, d in note["limbs"].items():
        if d["kind"] != "arm":
            continue
        for bone, ch in ((d["pole"], "location"), (d["control"], "rotation_euler")):
            asked = any(st["bone"] == bone and (bone == d["pole"] or "turn" in st) for _, steps in plan for st in steps)
            if asked:
                auto.discard(bone)
            elif not _keyed(rig, f'pose.bones["{bone}"].{ch}'):
                auto.add(bone)
    if not on_top:
        act["bgmcp_auto"] = json.dumps(sorted(auto))
    scene = _scene()
    here = scene.frame_current
    short, stopped, frames = [], [], set()
    body = Body(rig)
    try:
        if on_top:
            _shift(rig, plan, interp)
            frames = {fr for fr, _ in plan}
        for fr, steps in plan if not on_top else ():
            scene.frame_set(fr)
            for st in sorted(steps, key=lambda s: _rank(rig, s["bone"])):
                pb, bone = rig.pose.bones[st["bone"]], st["bone"]
                if "space" in st:
                    _set(rig, bone, "space", st["space"], fr)
                for k, v in st.get("set", {}).items():
                    _set(rig, bone, k, v, fr)
                rig.update_tag()
                bpy.context.view_layer.update()
                done = []
                if "move" in st:
                    pb.location = np.array(st["move"]) / body.skel.scale
                    done.append("location")
                elif "at" in st or "object" in st:
                    at = st["at"] if "at" in st else st["object"].evaluated_get(bpy.context.evaluated_depsgraph_get()).matrix_world.translation
                    m = pb.matrix.copy()
                    m.translation = rig.matrix_world.inverted() @ mathutils.Vector(at)
                    turned = pb.rotation_euler.copy()
                    pb.matrix = m
                    pb.scale, pb.rotation_euler = (1, 1, 1), turned
                    st["goal"] = at
                    done.append("location")
                if "turn" in st:
                    pb.rotation_euler = [math.radians(a) for a in st["turn"]]
                    done.append("rotation_euler")
                _key_place(rig, bone, fr, done)
                frames.add(fr)
                bpy.context.view_layer.update()
            for d in note["limbs"].values():
                if d["kind"] == "arm" and {d["pole"], d["control"]} & auto and any(st["bone"] == d["control"] and set(st) & {"at", "object", "move"} for st in steps):
                    _natural_arm(rig, d, fr, d["pole"] in auto, d["control"] in auto)
        for f in _fcurves(rig) if not on_top else ():
            if any(f.data_path.endswith(x) for x in ("location", "rotation_euler", '"]')) and not f.data_path.endswith('["space"]'):
                for k in f.keyframe_points:
                    if int(round(k.co.x)) in frames:
                        k.interpolation = interp
                f.update()
        for fr, steps in plan:
            scene.frame_set(fr)
            ev = rig.evaluated_get(bpy.context.evaluated_depsgraph_get())
            for limb, d in note["limbs"].items():
                if not any(st["bone"] in (d["control"], "c_body", "c_hips", "c_root") for st in steps) or ev.pose.bones[SETTINGS][f"{d['kind']}_ik.{d['side']}"] < 0.999:
                    continue
                a = ev.pose.bones[f"m_{d['parts'][2]}_end.{d['side']}"].matrix.translation
                b = ev.pose.bones[f"m_{d['parts'][2]}_goal.{d['side']}"].matrix.translation
                gap = (a - b).length * body.skel.scale
                if gap > 0.002:
                    short.append({"limb": limb, "frame": fr, "short_by_cm": round(100 * gap, 1)})
            stopped += [{"frame": fr, **row} for row in _strained(rig, note, ev, {st["bone"] for st in steps})]
    finally:
        scene.frame_set(here)
    out = {"armature": rig.name, "action": act.name, "keys": total, "frames": [min(frames), max(frames)] if frames else []}
    if said:
        out["changed"] = said
    if short:
        out["out_of_reach"] = short[:20]
    if stopped:
        out["stopped_by_joint_limits"] = stopped[:20]
    return out


def _strained(rig, note, ev, only=None):
    """Joint controls that ask for more than the joint can do."""
    rows = []
    for table in (note["names"], note["fk"]):
        for label, bone in table.items():
            if only is not None and bone not in only:
                continue
            pb = ev.pose.bones[bone]
            c = pb.constraints.get("Limits")
            if c is None or c.influence < 0.5:
                continue
            asked = pb.matrix_basis.to_3x3().to_euler(c.euler_order)
            over = max(max(asked[i] - getattr(c, f"max_{a}"), getattr(c, f"min_{a}") - asked[i]) for i, a in enumerate("xyz"))
            if math.degrees(over) > 0.5:
                rows.append({"control": label, "over_by_deg": round(math.degrees(over), 1)})
    for d in note["limbs"].values():  # a wrist or ankle turned further than it goes
        s, x = d["side"], d["parts"][2]
        label = f"{x}.{s}"
        if ev.pose.bones[SETTINGS]["limits"] < 0.5 or ev.pose.bones[SETTINGS][f"{d['kind']}_ik.{s}"] < 0.5 or (only is not None and d["control"] not in only):
            continue
        a, b = (np.array(ev.pose.bones[f"m_{x}_{k}.{s}"].matrix)[:3, :3] for k in ("goal", "end"))
        over = float(mm.rotation_angle(_clean(a).T @ _clean(b)))
        if over > 0.5:
            rows.append({"control": label, "over_by_deg": round(over, 1)})
    return rows


# ------------------------------------------------------------- switching without a jump

def op_rig_switch(args):
    rig = _armature(_name(args, "armature"))
    note = rig_note(rig)
    asks = [k for k in ("controls", "limbs", "control", "limits") if k in args]
    if not asks:
        raise OpError("say what to switch: controls, limits, limbs with to, or control with space")
    for k in ("controls", "limits"):
        if k in args and not isinstance(args[k], bool):
            raise OpError(f"{k} must be true or false")
    limbs = args.get("limbs", [])
    if not isinstance(limbs, list) or any(x not in note["limbs"] for x in limbs):
        raise OpError(f"limbs must list some of: {', '.join(note['limbs'])}")
    if bool(limbs) != ("to" in args):
        raise OpError("limbs and to go together")
    to = _choice(args, "to", "ik", ("ik", "fk"))
    if ("control" in args) != ("space" in args):
        raise OpError("control and space go together")
    bone = _control(note, args["control"]) if "control" in args else None
    if bone:
        pb = rig.pose.bones[bone]
        if "space" not in pb.keys():
            raise OpError(f"{args['control']} has no space to choose")
        names = _space_names(pb)
        if args["space"] not in names:
            raise OpError(f"space must be one of: {', '.join(names)}")
    key = args.get("key", True) is not False
    out = {"armature": rig.name}
    knobs = rig.pose.bones[SETTINGS]
    if "limits" in args:
        _set(rig, SETTINGS, "limits", args["limits"])
        out["limits"] = args["limits"]
    if "controls" in args:
        if args["controls"]:
            control_action(rig)
            _on(rig)
        else:
            controls_off(rig)
        out["controls"] = args["controls"]
    if not limbs and not bone:
        rig.update_tag()
        return out
    scene = _scene()
    frame = _int(args, "frame", scene.frame_current, -1_000_000, 1_000_000)
    if not knobs["controls"]:
        raise OpError("the controls are off, so there is nothing to match; pass controls true first")
    control_action(rig)
    scene.frame_set(frame)
    sol = Solver(rig, note)
    bones = list(note["defs"])
    before = _now(rig, bones)
    for limb in limbs:
        d = note["limbs"][limb]
        k = f"{d['kind']}_ik.{d['side']}"
        if key and not _keyed(rig, _at(SETTINGS, k)):
            _set(rig, SETTINGS, k, knobs[k], frame - 1)
        if to == "fk":
            goal, props = sol.joints(before, limb), {}
        else:
            goal, props = sol.limb(before, limb)
        if key:  # hold the pose the frame before, or the new keys would bend what came earlier
            for n in goal:
                if not _keyed(rig, f'pose.bones["{n}"].location'):
                    _key_place(rig, n, frame - 1)
        for n, row in props.items():
            for q, v in row.items():
                _set(rig, n, q, v[0], frame if key else None)
        _set(rig, SETTINGS, k, 1 if to == "ik" else 0, frame if key else None)
        rig.update_tag()
        bpy.context.view_layer.update()
        for n in sorted(goal, key=lambda n: _depth(rig, n)):
            _place(rig, n, goal[n][0])
            if key:
                _key_place(rig, n, frame)
        if key:
            for f in _fcurves(rig):
                if f.data_path == _at(SETTINGS, k):
                    for q in f.keyframe_points:
                        q.interpolation = "CONSTANT"
        out.setdefault("limbs", {})[limb] = to
    if bone:
        pb = rig.pose.bones[bone]
        was = np.array(pb.matrix)
        if key and not _keyed(rig, _at(bone, "space")):
            _set(rig, bone, "space", pb["space"], frame - 1)
            _key_place(rig, bone, frame - 1)
        _set(rig, bone, "space", names.index(args["space"]), frame if key else None)
        rig.update_tag()
        bpy.context.view_layer.update()
        _place(rig, bone, was)
        if key:
            _key_place(rig, bone, frame)
        out[args["control"]] = args["space"]
    rig.update_tag()
    bpy.context.view_layer.update()
    if key:
        scene.frame_set(frame)
    gap = _gap(rig, before, bones)
    out.update(frame=frame, keyed=key, body_moved_mm=gap[0], body_turned_deg=gap[1])
    if gap[0] > 5 or gap[1] > 2:
        out["warning"] = "the body moved in the switch: a joint limit or a stretched limb stands in the way"
    return out


# ------------------------------------------------------------- clips to controls and back

def _watch(rig, bones, start, end):
    """The skeleton as the scene shows it, frame by frame, in armature space."""
    scene = _scene()
    here = scene.frame_current
    D = {n: np.zeros((end - start + 1, 4, 4)) for n in bones}
    try:
        for f in range(start, end + 1):
            scene.frame_set(f)
            for n, m in _now(rig, bones).items():
                D[n][f - start] = m[0]
    finally:
        scene.frame_set(here)
    return D


def _to_controls(args, rig, note):
    sol = Solver(rig, note)
    bones = list(note["defs"])
    clip = _name(args, "clip", required=False)
    start = _int(args, "start", 1 if clip else _scene().frame_start, -1_000_000, 1_000_000)
    source = {}
    if clip:
        act, _, bag = _clip_for(rig, clip)
        a, b = _span(act)
        frames = np.arange(int(round(a)), int(round(b)) + 1)
        body = Body(rig)
        _, _, R, P = _pose(rig, body.skel, bag, frames)
        sk = body.skel
        D = {n: _mat(sk.turn.T @ R[:, sk.index[n]], P[:, sk.index[n]] @ sk.turn / sk.scale) for n in bones}
        source = {**_note(act), "clip": act.name}
    else:
        end = _int(args, "end", _scene().frame_end, -1_000_000, 1_000_000)
        if not 1 <= end - start <= 20_000:
            raise OpError("end must be 1 to 20000 frames after start")
        if rig.pose.bones[SETTINGS]["controls"]:
            raise OpError("the controls already move this rig; name a clip to copy onto them")
        D = _watch(rig, bones, start, end)
    F = len(next(iter(D.values())))
    tol = _num(args, "simplify_mm", 0, 0, 50) / 1000 / Body(rig).skel.scale
    name = _clip_name(args, f"{rig.name[:40]}Controls" if not clip else f"{clip[:50]}Controls")
    C, props = sol.whole(D)
    chans = sol.basis(C)
    act, slot, bag = _new_action(name, "OBJECT", rig.name)
    act[NOTE] = rig.name
    act["bgmcp_from"] = json.dumps({**source, "start": start, "frames": F})
    act.use_fake_user = True
    t = np.arange(start, start + F)
    keys = 0

    def put(path, i, group, values, slack):
        nonlocal keys
        use = np.array(mm.thin(t, values, slack)) if slack > 0 else np.arange(F)
        if np.ptp(values) < 1e-7:
            use = np.array([0])
        keys += len(use)
        _curve(bag, path, i, group, t[use], values[use])
    for n, (rot, loc) in chans.items():
        base = f'pose.bones["{n}"].'
        values, kind = _turns(rig.pose.bones[n].rotation_mode, rot)
        for i in range(values.shape[1]):
            put(base + kind, i, n, values[:, i], tol / note["leg"])
        for i in range(3):
            put(base + "location", i, n, loc[:, i], tol / 2)
    for n, row in props.items():
        for k, v in row.items():
            put(_at(n, k), 0, n, v, math.degrees(tol / note["leg"]))
    ad = rig.animation_data or rig.animation_data_create()
    if ad.action is not None:
        ad.action.use_fake_user = True
    limb_ik = {l: _choice(args, "arms" if d["kind"] == "arm" else "legs", "fk" if d["kind"] == "arm" else "ik", ("ik", "fk")) for l, d in note["limbs"].items()}
    knobs = rig.pose.bones[SETTINGS]
    was_limits = knobs["limits"]
    ad.action, ad.action_slot = act, slot
    for k in list(knobs.keys()):
        if k.endswith((".L", ".R")) or k == "head_free":
            knobs[k] = 0.0
    for l, w in limb_ik.items():
        knobs[f"{l[:-2]}_ik{l[-2:]}"] = 1.0 if w == "ik" else 0.0
    for n in rig.pose.bones:
        if "space" in n.keys() and rig.data.bones[n.name].get(CONTROL_KEY) == 2:
            n["space"] = 0
    knobs["controls"] = 1.0
    if args.get("limits") is False:
        knobs["limits"] = was_limits = 0.0
    rig.update_tag()
    scene, here = _scene(), _scene().frame_current
    worst, over = [0.0, 0.0], {}
    try:
        for i in range(0, F, max(1, F // 60)):
            scene.frame_set(start + i)
            gap = _gap(rig, {n: m[i:i + 1] for n, m in D.items()}, bones)
            worst = [max(a, b) for a, b in zip(worst, gap)]
            for row in _strained(rig, note, rig.evaluated_get(bpy.context.evaluated_depsgraph_get())):
                over[row["control"]] = max(over.get(row["control"], 0), row["over_by_deg"])
    finally:
        scene.frame_set(here)
    out = {"armature": rig.name, "action": act.name, "frames": [start, start + F - 1], "keys": keys, "arms": limb_ik.get("arm.L", limb_ik.get("arm.R")), "legs": limb_ik["leg.L"],
           "largest_difference": {"mm": round(worst[0], 2), "deg": round(worst[1], 2)}}
    if over:
        out["stopped_by_joint_limits"] = over
        out["note"] = "the clip bends these joints further than people can. Pass limits false to copy it exactly."
    return out


def _to_clip(args, rig, note):
    ad = rig.animation_data
    if not rig.pose.bones[SETTINGS]["controls"]:
        raise OpError("the controls are off, so the skeleton already plays clips")
    act = ad.action if ad and ad.action and NOTE in ad.action else None
    a, b = (int(round(x)) for x in act.frame_range) if act else (_scene().frame_start, _scene().frame_end)
    start, end = _int(args, "start", a, -1_000_000, 1_000_000), _int(args, "end", b, -1_000_000, 1_000_000)
    if not 1 <= end - start <= 20_000:
        raise OpError("end must be 1 to 20000 frames after start")
    name = _clip_name(args, f"{rig.name[:50]}Clip")
    D = _watch(rig, list(note["defs"]), start, end)
    body = Body(rig)
    sk = body.skel
    F = end - start + 1
    rot, loc = sk.rest(F)
    R = {sk.index[n]: sk.turn @ m[:, :3, :3] for n, m in D.items()}
    P = {sk.index[n]: (m[:, :3, 3] @ sk.turn.T) * sk.scale for n, m in D.items()}
    hips = body.at["hips"]
    moved = {b: P[b] for b in R if b == hips or _slides(sk, R, P, b)}
    Rw, Pw = sk.solve(rot, loc, R, moved)
    try:
        src = json.loads(act.get("bgmcp_from", "{}")) if act else {}
    except (TypeError, ValueError):
        src = {}
    same = src.get("frames") == F and src.get("start") == start
    fps = _scene().render.fps / _scene().render.fps_base
    info = {k: v for k, v in src.items() if k in ("kind", "loop", "in_place", "travel", "cycle", "speed", "style", "source")} if same else {}
    seam = max(float(mm.rotation_angle(Rw[0, b].T @ Rw[-1, b])) for b in R)
    lost = bool(info.get("loop")) and seam > 1
    if lost:
        info["loop"] = False
    ground = _ground({**info, "leg": body.leg}, body, F)
    spans = _contacts(body, Rw, Pw, ground, fps)
    if same and isinstance(src.get("contacts"), dict):  # the clip's own footsteps, if the feet still hold them
        known = {s: [[a - 1, b - 1] for a, b in v] for s, v in src["contacts"].items()}
        if _slide_cm(body, Rw, Pw, ground, known) <= _slide_cm(body, Rw, Pw, ground, spans):
            spans = known
    info = {"kind": "action", **info, "leg": body.leg, "signature": body.signature(), "contacts": {s: [[x + 1, y + 1] for x, y in v] for s, v in spans.items()}}
    new = _write(rig, sk, name, rot, loc, set(R), set(moved), info)
    out = {"armature": rig.name, "clip": new.name, "frames": [1, F], "loop": bool(info.get("loop")), "in_place": bool(info.get("in_place")), "slide_cm": _slide_cm(body, Rw, Pw, ground, spans),
           "controls": "off: the skeleton now plays the clip", "controls_action": act.name if act else None}
    if lost:
        out["warning"] = f"the first and last frame no longer match ({seam:.1f} degrees), so this clip does not loop; close it with clip_edit"
    return out


def _slides(sk, R, P, b):
    """Has this bone left its place on its parent (a stretched limb)?"""
    a = sk.parents[b]
    if a not in R:
        return False
    at = P[a] + np.einsum("fij,j->fi", R[a], sk.ol[b])
    return float(np.linalg.norm(at - P[b], axis=-1).max()) > 5e-4 * np.linalg.norm(sk.P0[b] - sk.P0[0] + 1e-9) + 1e-4 * sk.scale


def op_rig_transfer(args):
    rig = _armature(_name(args, "armature"))
    note = rig_note(rig)
    if _choice(args, "to", None, ("controls", "clip")) == "controls":
        return _to_controls(args, rig, note)
    extra = sorted(set(args) & {"clip", "simplify_mm", "arms", "legs", "limits"})
    if extra:
        raise OpError(f"{', '.join(extra)} goes with to controls")
    return _to_clip(args, rig, note)


# ------------------------------------------------------------- reading

def op_rig_info(args):
    rig = _armature(_name(args, "armature"))
    note = rig_note(rig)
    knobs = rig.pose.bones[SETTINGS]
    ev = rig.evaluated_get(bpy.context.evaluated_depsgraph_get())
    rows = []
    for label, bone in note["names"].items():
        pb = rig.pose.bones[bone]
        row = {"control": label, "bone": bone, "does": [w for w, locked in (("move", all(pb.lock_location)), ("turn", all(pb.lock_rotation))) if not locked],
               "at": [round(x, 3) for x in rig.matrix_world @ ev.pose.bones[bone].matrix.translation]}
        if "space" in pb.keys():
            row["space"] = _space_names(pb)[int(pb["space"])]
        sliders = _sliders(pb)
        if sliders and bone != SETTINGS:
            row["sliders"] = {k: [round(float(pb[k]), 3), *v] for k, v in sliders.items()}
        rows.append(row)
    ad = rig.animation_data
    return {"armature": rig.name, "controls_on": bool(knobs["controls"]), "action": ad.action.name if ad and ad.action else None,
            "settings": {k: round(float(knobs[k]), 3) for k in _sliders(knobs)}, "limbs": {l: "ik" if knobs[f"{l[:-2]}_ik{l[-2:]}"] > 0.5 else "fk" for l in note["limbs"]},
            "controls": rows, "joint_controls": note["fk"], "beyond_joint_limits": _strained(rig, note, ev), "drivers": len(ad.drivers) if ad else 0}


# ------------------------------------------------------------- Rigify

KINDS = {"human": "armature_human_metarig_add", "basic_human": "armature_basic_human_metarig_add", "basic_quadruped": "armature_basic_quadruped_metarig_add",
         "horse": "armature_horse_metarig_add", "cat": "armature_cat_metarig_add", "wolf": "armature_wolf_metarig_add", "bird": "armature_bird_metarig_add", "shark": "armature_shark_metarig_add"}


def op_rigify_rig(args):
    import addon_utils
    name = _name(args)
    if name in bpy.data.objects:
        raise OpError(f"an object named {name} already exists")
    kind = _choice(args, "kind", "human", tuple(KINDS))
    size = _num(args, "height", 0, 0.01, 1000) if "height" in args else None
    names = args.get("meshes", [])
    if not isinstance(names, list) or len(names) > 64:
        raise OpError("meshes must list up to 64 mesh objects")
    meshes = [_obj(n) for n in names]
    for m in meshes:
        if m.type != "MESH":
            raise OpError(f"{m.name} is not a mesh")
        if any(md.type == "ARMATURE" for md in m.modifiers):
            raise OpError(f"{m.name} is already bound to an armature")
    corners = [m.matrix_world @ mathutils.Vector(c) for m in meshes for c in m.bound_box]
    spot = _vec(args, "location", [0, 0, 0])
    if corners:
        lo, hi = ([f(c[i] for c in corners) for i in range(3)] for f in (min, max))
        size = size or hi[2] - lo[2]
        if "location" not in args:
            spot = [(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]]
    if bpy.context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    ours = not addon_utils.check("rigify")[1]
    if ours and addon_utils.enable("rigify", default_set=True) is None:
        raise OpError("this Blender has no Rigify add-on")
    before = {k: set(getattr(bpy.data, k)) for k in ("objects", "armatures", "texts", "collections", "meshes", "scenes")}
    home, window = _scene(), bpy.context.window
    try:
        # built in an empty scene of its own: Rigify slows down a lot beside other characters
        window.scene = bpy.data.scenes.new("RigifyWork")
        getattr(bpy.ops.object, KINDS[kind])()
        meta = bpy.context.object
        meta.location = (0, 0, 0)
        zs = [z for b in meta.data.bones for z in (b.head_local.z, b.tail_local.z)]
        tall = max(zs) - min(min(zs), 0)
        if size:
            k = size / tall
            meta.scale = (k,) * 3
            bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        else:
            size = tall
        bpy.context.view_layer.objects.active = meta
        try:
            r = bpy.ops.pose.rigify_generate()
        except RuntimeError as e:
            raise OpError(f"Rigify could not build the rig: {str(e)[:200]}")
        rig = next((o for o in bpy.data.objects if o not in before["objects"] and o.type == "ARMATURE" and o != meta), None)
        if "FINISHED" not in r or rig is None:
            raise OpError("Rigify could not build the rig")
        old = meta.data
        bpy.data.objects.remove(meta)
        work, window.scene = window.scene, home
        home.collection.objects.link(rig)
        bpy.data.scenes.remove(work)
        for c in [c for c in bpy.data.collections if c not in before["collections"]]:
            bpy.data.collections.remove(c)  # its drawings stay, held by the bones they belong to
        bpy.data.armatures.remove(old)
        rig.name = rig.data.name = name
        rig.location = spot
        rig.rotation_euler[2] = math.radians(_num(args, "heading_deg", 0, -360, 360))
        rig.show_in_front = True
        bpy.context.view_layer.update()
        report = None
        if meshes:
            from .ops_anim import op_rig_bind
            report = op_rig_bind({"armature": name, "meshes": names, "weights": "auto"})
    except Exception:
        window.scene = home
        for k in ("scenes", "objects", "texts", "collections", "armatures", "meshes"):
            coll = getattr(bpy.data, k)
            for x in [x for x in coll if x not in before[k]]:
                coll.remove(x)
        raise
    finally:
        if ours:
            addon_utils.disable("rigify", default_set=True)
    bones = rig.data.bones
    out = {"armature": rig.name, "kind": kind, "height_m": round(size, 3), "bones": len(bones), "moves_the_mesh": sum(b.use_deform for b in bones),
           "collections": [c.name for c in rig.data.collections_all if c.name not in ("ORG", "MCH", "DEF")],
           "controls": [b.name for b in bones if not b.name.startswith(("ORG-", "MCH-", "DEF-")) and "tweak" not in b.name][:150],
           "sliders": {b.name: [k for k in b.keys() if isinstance(b[k], (int, float))] for b in rig.pose.bones if any(isinstance(b[k], (int, float)) for k in b.keys()) and "tweak" not in b.name},
           "note": "IK_FK is 0 for IK and 1 for FK. Pose with pose_keys; key sliders with animate."}
    if report:
        out["meshes"] = report["meshes"]
        if "warning" in report:
            out["warning"] = report["warning"]
    return out


OPS = {"control_rig": op_control_rig, "control_keys": op_control_keys, "rig_switch": op_rig_switch, "rig_transfer": op_rig_transfer, "rig_info": op_rig_info, "rigify_rig": op_rigify_rig}
