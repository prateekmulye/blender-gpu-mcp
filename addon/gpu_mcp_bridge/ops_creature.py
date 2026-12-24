"""Animals for herds and flocks: a rig, a simple skinned body and looping clips
in the same format ops_motion.py writes, so crowds can use them like any clip.
All face -Y. Same rules as ops.py: bounded arguments, checks before changes."""

import json
import math

import bpy
import numpy as np

from . import motion_math as mm
from .ops import OpError, _choice, _name, _num, _scene, _vec
from .ops_motion import _box, _note, _pill, _skeleton, _summary, _write

KEY = "bgmcp_creature"
KINDS = ("quadruped", "bird", "fish")
F, L, U = np.array([0, -1.0, 0]), np.array([1.0, 0, 0]), mm.UP  # forward, the animal's left, up
# touch-down time per foot as a share of the cycle; froude picks the speed: v2 / (g x hip height)
GAITS = {
    "walk": dict(froude=0.16, duty=0.64, at={"BL": 0.0, "FL": 0.25, "BR": 0.5, "FR": 0.75}, lift=0.07, bounce=0.008, pitch=1.0, nod=5),
    "trot": dict(froude=0.75, duty=0.42, at={"BL": 0.0, "FR": 0.0, "BR": 0.5, "FL": 0.5}, lift=0.12, bounce=0.02, pitch=0.5, nod=1),
    "gallop": dict(froude=4.0, duty=0.23, at={"BL": 0.0, "BR": 0.10, "FL": 0.42, "FR": 0.54}, lift=0.2, bounce=0.03, pitch=6.0, nod=7),
}


def _turned(axis, deg):
    return mm.axis_angle(axis, np.radians(deg))


def _natural_stride(speed, hip):
    """Stride length animals with this hip height use at a speed: Alexander's
    dynamic similarity rule, 2.3 Froude^0.3 hip heights."""
    return 2.3 * (speed * speed / (mm.GRAVITY * hip)) ** 0.3 * hip


def _wave(t, k=1, lag=0.0):
    return np.sin(2 * np.pi * (k * t - lag))


def _save(rig, sk, name, want, pos, note):
    rot, loc = sk.rest(len(next(iter(want.values()))))
    sk.solve(rot, loc, want, pos)
    act = _write(rig, sk, name, rot, loc, set(want), set(pos), {"kind": "creature", "loop": True, "in_place": True, **note})
    return _summary(act, _note(act), style=note["style"])


def _gait(rig, sk, name, style, fps):
    g, at = GAITS[style], sk.index
    hip = float(np.mean([sk.P0[at[f"upper.{leg}"]][2] for leg in g["at"]]))
    speed = math.sqrt(g["froude"] * mm.GRAVITY * hip)
    stride = _natural_stride(speed, hip)
    most = 0.95 * hip / g["duty"]  # as far as a leg can sweep while it carries weight
    stride = min(stride, most)
    N = max(8, int(round(stride / speed * fps)))
    speed = stride * fps / N
    t = np.arange(N + 1) / N
    mid = g["at"]["FL"] + g["duty"] / 2
    pitch = g["pitch"] * _wave(t, 1, mid - 0.25)
    body = _turned(L, pitch)
    want = {at["pelvis"]: body @ sk.R0[at["pelvis"]], at["chest"]: _turned(L, -0.5 * pitch) @ sk.R0[at["chest"]],
            at["neck"]: _turned(L, g["nod"] * _wave(t, 2 if style != "gallop" else 1, 0.1)) @ sk.R0[at["neck"]],
            at["head"]: _turned(L, 0.4 * g["nod"] * _wave(t, 2 if style != "gallop" else 1, 0.2)) @ sk.R0[at["head"]],
            at["tail"]: _turned(F, 9 * _wave(t)) @ _turned(L, np.full(N + 1, -25.0 if style == "gallop" else 0)) @ sk.R0[at["tail"]]}
    feet, down = {}, {}
    for leg, when in g["at"].items():
        p = (t - when) % 1.0
        on = p <= g["duty"] + 1e-9
        low, hoof = at[f"lower.{leg}"], at[f"hoof.{leg}"]
        tip = sk.tail[hoof]
        u = np.clip((p - g["duty"]) / (1 - g["duty"]), 0, 1)
        half = stride * g["duty"] / 2
        slope = -stride * (1 - g["duty"])  # leave and meet the ground at ground speed
        h1, h2 = 2 * u ** 3 - 3 * u ** 2 + 1, u ** 3 - 2 * u ** 2 + u
        back = h1 * -half + h2 * slope + (1 - h1) * half + (u ** 3 - u ** 2) * slope
        x = np.where(on, half - stride * p, back)
        lift = np.where(on, 0, g["lift"] * hip * np.sin(np.pi * u) ** 2)
        push = np.clip((p - 0.6 * g["duty"]) / (0.4 * g["duty"]), 0, 1) ** 2
        curl = np.where(on, 38 * push, 38 * (1 - u) ** 2 + 45 * np.sin(np.pi * u) ** 2)
        turn = _turned(L, curl)
        want[hoof] = turn @ sk.R0[hoof]
        feet[leg] = tip + np.outer(x, F) + np.outer(lift, U) + turn @ (sk.P0[hoof] - tip)
        down[leg] = [[int(a) + 1, int(b) + 1] for a, b in mm.runs(on)]
        want[low] = None
    root = sk.P0[at["pelvis"]]
    bob = g["bounce"] * hip * _wave(t, 1 if style == "gallop" else 2, mid)
    rot, loc = sk.rest(N + 1)
    fixed = {b: r for b, r in want.items() if r is not None}
    drop = 0.0
    for _ in range(6):  # carry the body as high as every planted leg allows
        pos = root + np.outer(bob - drop, U)
        R, P = sk.solve(rot.copy(), loc.copy(), fixed, {at["pelvis"]: pos})
        over = 0.0
        for leg in feet:
            up, low, hoof = (at[f"{b}.{leg}"] for b in ("upper", "lower", "hoof"))
            reach = 0.985 * (np.linalg.norm(sk.P0[low] - sk.P0[up]) + np.linalg.norm(sk.P0[hoof] - sk.P0[low]))
            on = (t - g["at"][leg]) % 1.0 <= g["duty"] + 1e-9
            flat = np.linalg.norm((feet[leg] - P[:, up])[:, :2], axis=-1)
            need = P[:, up, 2] - feet[leg][:, 2] - np.sqrt(np.maximum(reach ** 2 - flat ** 2, 0))
            over = max(over, float(need[on].max()))
        if over <= 1e-5:
            break
        drop += over
    for leg in feet:
        up, low, hoof = (at[f"{b}.{leg}"] for b in ("upper", "lower", "hoof"))
        a = P[:, up]
        la, lb = np.linalg.norm(sk.P0[low] - sk.P0[up]), np.linalg.norm(sk.P0[hoof] - sk.P0[low])
        bend = F if leg[0] == "F" else -F  # knees bend forward, hocks backward
        knee, ankle, _ = mm.two_bone(a, (a + feet[leg]) / 2 + bend * 0.2 * la, feet[leg], la, lb, bend)
        for b, d0, d1 in ((up, sk.P0[low] - sk.P0[up], knee - a), (low, sk.P0[hoof] - sk.P0[low], ankle - knee)):
            want[b] = mm.frame_from(d1, np.broadcast_to(L, d1.shape)) @ mm.frame_from(d0, L).T @ sk.R0[b]
    return _save(rig, sk, name, want, {at["pelvis"]: pos},
                 {"style": style, "cycle": N, "speed": speed, "travel": [stride, 0.0], "contacts": down})


def _graze(rig, sk, name, fps):
    N, at = int(round(5 * fps)), sk.index
    t = np.arange(N + 1) / N
    still = np.zeros(N + 1)
    want = {at["pelvis"]: _turned(L, still) @ sk.R0[at["pelvis"]], at["chest"]: _turned(L, still) @ sk.R0[at["chest"]],
            at["neck"]: _turned(U, 7 * _wave(t)) @ _turned(L, 117 + 3 * _wave(t, 3)) @ sk.R0[at["neck"]],
            at["head"]: _turned(U, 7 * _wave(t)) @ _turned(L, 52 + 5 * _wave(t, 5)) @ sk.R0[at["head"]],
            at["tail"]: _turned(F, 14 * _wave(t, 3)) @ sk.R0[at["tail"]]}
    for b, n in enumerate(sk.names):
        want.setdefault(b, np.tile(sk.R0[b], (N + 1, 1, 1)))
    return _save(rig, sk, name, want, {at["pelvis"]: np.tile(sk.P0[at["pelvis"]], (N + 1, 1))}, {"style": "idle", "cycle": N, "speed": 0.0, "travel": [0.0, 0.0],
                                           "contacts": {leg: [[1, N + 1]] for leg in ("BL", "BR", "FL", "FR")}})


def _wings(rig, sk, name, style, size, fps):
    """size: wingspan. Small birds beat faster (about span to the -0.6)."""
    at = sk.index
    N = max(8, int(round(fps / (3.0 * size ** -0.6)))) if style == "flap" else int(round(1.5 * fps))
    t = np.arange(N + 1) / N
    inner, outer = (6 + 34 * _wave(t), 4 + 42 * _wave(t, 1, 0.13)) if style == "flap" else (7 + 1.5 * _wave(t), 5 + 2 * _wave(t, 1, 0.1))
    want = {at["body"]: _turned(L, np.full(N + 1, -3.0 if style == "flap" else 1)) @ sk.R0[at["body"]],
            at["tail"]: _turned(L, 4 * _wave(t, 1, 0.3)) @ sk.R0[at["tail"]]}
    for s, sign in (("L", 1), ("R", -1)):
        twist = _turned(L, (10 if style == "flap" else 0) * np.cos(2 * np.pi * t))
        want[at[f"wing1.{s}"]] = _turned(F, sign * inner) @ twist @ sk.R0[at[f"wing1.{s}"]]
        want[at[f"wing2.{s}"]] = _turned(F, sign * outer) @ twist @ sk.R0[at[f"wing2.{s}"]]
    lift = (0.03 if style == "flap" else 0.004) * size * _wave(t, 1, 0.5)
    speed = 9.0 * math.sqrt(size)
    return _save(rig, sk, name, want, {at["body"]: sk.P0[at["body"]] + np.outer(lift, U)},
                 {"style": style, "cycle": N, "speed": speed, "drive": "time"})


def _swim(rig, sk, name, size, fps):
    """One tail beat carries a fish about 0.65 body lengths, at any speed."""
    N, at = 24, sk.index
    t = np.arange(N + 1) / N
    want = {}
    for i, (n, swing) in enumerate((("body", 3), ("tail1", 9), ("tail2", 17), ("fin", 27))):
        want[at[n]] = _turned(U, swing * _wave(t, 1, 0.11 * i)) @ sk.R0[at[n]]
    side = 0.012 * size * _wave(t, 1, 0.45)
    return _save(rig, sk, name, want, {at["body"]: sk.P0[at["body"]] + np.outer(side, L)},
                 {"style": "swim", "cycle": N, "speed": 1.5 * size, "travel": [0.65 * size, 0.0], "drive": "swim"})


def _blade(verts, faces, groups, name, corners, thick):
    """A thin panel through four corners, for wings and fins."""
    a = np.array(corners, float)
    n = mm.unit(np.cross(a[1] - a[0], a[3] - a[0])) * thick / 2
    base = len(verts)
    verts.extend(list(a + n) + list(a - n))
    for f in ((0, 1, 2, 3), (7, 6, 5, 4)) + tuple((i, i + 4, (i + 1) % 4 + 4, (i + 1) % 4) for i in range(4)):
        faces.append(tuple(base + i for i in f))
    groups.setdefault(name, []).extend(range(base, base + 8))


def _plan(kind, h):
    """Bones (name, head, tail, parent) and body parts for one animal, in meters."""
    bones, verts, faces, groups = [], [], [], {}

    def bone(n, a, b, parent, *pills):
        bones.append({"name": n, "head": [x * h for x in a], "tail": [x * h for x in b], "parent": parent})
        for p0, p1, r in pills:
            _pill(verts, faces, groups, n, np.array(p0) * h, np.array(p1) * h, np.array(r) * h, around=10, along=4)
    if kind == "quadruped":
        bone("pelvis", (0, 0.42, 0.88), (0, 0.05, 0.89), None, ((0, 0.40, 0.84), (0, 0.02, 0.85), (0.15, 0.17)))
        bone("chest", (0, 0.05, 0.89), (0, -0.4, 0.9), "pelvis", ((0, 0.05, 0.85), (0, -0.34, 0.84), (0.15, 0.19)))
        bone("neck", (0, -0.4, 0.93), (0, -0.74, 1.36), "chest", ((0, -0.38, 0.92), (0, -0.72, 1.34), (0.07, 0.105)))
        bone("head", (0, -0.74, 1.36), (0, -1.02, 1.24), "neck", ((0, -0.74, 1.37), (0, -0.98, 1.25), (0.06, 0.075)),
             ((0.05, -0.70, 1.41), (0.1, -0.66, 1.52), (0.02, 0.03)), ((-0.05, -0.70, 1.41), (-0.1, -0.66, 1.52), (0.02, 0.03)))
        bone("tail", (0, 0.52, 0.9), (0, 0.62, 0.55), "pelvis", ((0, 0.53, 0.88), (0, 0.61, 0.58), (0.025, 0.03)))
        for s, x in (("L", 0.12), ("R", -0.12)):
            for end, parent, a, b, c, d, r in (("F", "chest", (x, -0.33, 0.80), (x, -0.35, 0.42), (x, -0.34, 0.075), (x, -0.40, 0.0), 0.06),
                                               ("B", "pelvis", (x, 0.36, 0.82), (x, 0.44, 0.45), (x, 0.38, 0.075), (x, 0.32, 0.0), 0.075)):
                bone(f"upper.{end}{s}", a, b, parent, (a, b, (r, r * 1.35)))
                bone(f"lower.{end}{s}", b, c, f"upper.{end}{s}", (b, c, (0.03, 0.034)))
                bone(f"hoof.{end}{s}", c, d, f"lower.{end}{s}")
                _box(verts, faces, groups, f"hoof.{end}{s}", ((x - 0.034) * h, (d[1] - 0.005) * h, 0), ((x + 0.034) * h, (c[1] + 0.03) * h, 0.085 * h), 0.45)
    elif kind == "bird":  # h is the wingspan
        bone("body", (0, 0.16, 0), (0, -0.16, 0), None, ((0, 0.12, 0), (0, -0.1, 0), (0.05, 0.05)), ((0, -0.13, 0.015), (0, -0.2, 0.02), (0.032, 0.032)),
             ((0, -0.21, 0.015), (0, -0.25, 0.01), (0.009, 0.009)))
        bone("tail", (0, 0.16, 0), (0, 0.3, 0), "body")
        _blade(verts, faces, groups, "tail", np.array([(-0.025, 0.13, 0), (0.025, 0.13, 0), (0.06, 0.31, 0), (-0.06, 0.31, 0)]) * h, 0.006 * h)
        for s, x in (("L", 1), ("R", -1)):
            bone(f"wing1.{s}", (0.03 * x, -0.03, 0.02), (0.23 * x, -0.06, 0.02), "body")
            bone(f"wing2.{s}", (0.23 * x, -0.06, 0.02), (0.5 * x, 0.03, 0.02), f"wing1.{s}")
            _blade(verts, faces, groups, f"wing1.{s}", np.array([(0.02 * x, -0.09, 0.02), (0.23 * x, -0.11, 0.02), (0.23 * x, 0.06, 0.02), (0.02 * x, 0.09, 0.02)])[::x] * h, 0.012 * h)
            _blade(verts, faces, groups, f"wing2.{s}", np.array([(0.23 * x, -0.11, 0.02), (0.5 * x, 0.02, 0.02), (0.49 * x, 0.05, 0.02), (0.23 * x, 0.06, 0.02)])[::x] * h, 0.008 * h)
    else:  # fish: h is the body length
        bone("body", (0, 0, 0), (0, -0.42, 0), None, ((0, 0.02, 0), (0, -0.36, 0), (0.075, 0.12)))
        bone("tail1", (0, 0, 0), (0, 0.2, 0), "body", ((0, -0.03, 0), (0, 0.2, 0), (0.058, 0.09)))
        bone("tail2", (0, 0.2, 0), (0, 0.36, 0), "tail1", ((0, 0.18, 0), (0, 0.36, 0), (0.03, 0.045)))
        bone("fin", (0, 0.36, 0), (0, 0.56, 0), "tail2")
        for z in (1, -1):
            _blade(verts, faces, groups, "fin", np.array([(0, 0.35, 0), (0, 0.40, 0), (0, 0.57, 0.13 * z), (0, 0.50, 0.14 * z)])[::z] * h, 0.008 * h)
        _blade(verts, faces, groups, "body", np.array([(0, -0.2, 0.09), (0, 0.02, 0.09), (0, 0.05, 0.17), (0, -0.04, 0.18)]) * h, 0.008 * h)
    return bones, verts, faces, groups


def op_creature_new(args):
    kind = _choice(args, "kind", None, KINDS)
    name = _name(args)
    size = _num(args, "size", {"quadruped": 1.0, "bird": 0.7, "fish": 0.3}[kind], 0.02, 20)
    loc = _vec(args, "location", [0, 0, 0])
    color = _vec(args, "color", {"quadruped": [0.32, 0.18, 0.09, 1], "bird": [0.1, 0.1, 0.12, 1], "fish": [0.25, 0.42, 0.55, 1]}[kind], 0, 1, 4)
    styles = {"quadruped": ("Graze", "Walk", "Trot", "Gallop"), "bird": ("Flap", "Glide"), "fish": ("Swim",)}[kind]
    for n in (name, f"{name}Body"):
        if n in bpy.data.objects:
            raise OpError(f"an object named {n} already exists")
    for s in styles:
        if f"{name}{s}" in bpy.data.actions:
            raise OpError(f"a clip or action named {name}{s} already exists; give the animal another name")
    from .ops_anim import op_armature_new
    from .ops_face import paint
    bones, verts, faces, groups = _plan(kind, size)
    rig = bpy.data.objects[op_armature_new({"name": name, "bones": bones, "location": loc})["name"]]
    me = bpy.data.meshes.new(f"{name}Body")
    me.from_pydata([tuple(v) for v in verts], [], faces)
    me.materials.append(paint(f"{name}Coat", color))
    me.shade_smooth()
    ob = bpy.data.objects.new(f"{name}Body", me)
    _scene().collection.objects.link(ob)
    for n, idx in groups.items():
        ob.vertex_groups.new(name=n).add(idx, 1.0, "REPLACE")
    ob.parent = rig
    ob.modifiers.new("Armature", "ARMATURE").object = rig
    rig[KEY] = json.dumps({"kind": kind, "forward": [0, -1, 0], "feet": {f"{a}{b}": f"hoof.{a}{b}" for a in "BF" for b in "LR"} if kind == "quadruped" else {}})
    fps = _scene().render.fps / _scene().render.fps_base
    sk = _skeleton(rig)
    clips = []
    for s in styles:
        n = f"{name}{s}"
        if s == "Graze":
            clips.append(_graze(rig, sk, n, fps))
        elif s in ("Flap", "Glide"):
            clips.append(_wings(rig, sk, n, s.lower(), size, fps))
        elif s == "Swim":
            clips.append(_swim(rig, sk, n, size, fps))
        else:
            clips.append(_gait(rig, sk, n, s.lower(), fps))
    bpy.context.view_layer.update()
    return {"armature": rig.name, "mesh": ob.name, "kind": kind, "size_m": size, "clips": clips, "note": "use it in crowd_cast"}


OPS = {"creature_new": op_creature_new}
