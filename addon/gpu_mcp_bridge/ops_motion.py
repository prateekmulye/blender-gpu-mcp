"""Character motion as fixed operations: BVH and FBX motion capture, moving
clips between rigs, procedural walks and runs, foot locking, and clip edits.

A clip is an ordinary Blender action on whole frames with a short JSON note
(CLIP_KEY) that says how it loops, how fast it travels and when each foot is
down, so any later tool can reuse it without looking at the curves. Poses are
worked out in numpy (motion_math.py), not by stepping the scene. Same rules as
ops.py: bounded arguments, checks before changes, no eval or exec.
"""

import hashlib
import json
import math
import os
import re

import bpy
import mathutils
import numpy as np
from bpy_extras import anim_utils

from . import motion_math as mm
from .ops import OpError, _choice, _int, _name, _num, _path, _scene, _vec, progress
from .ops_anim import _armature

CLIP_KEY = "bgmcp_clip"
MAP_KEY = "bgmcp_rig_map"
MAX_FRAMES = 20_000
MAX_JOINTS = 512
MAX_BVH_BYTES = 256 << 20
CURVE = r'^pose\.bones\["(.+)"\]\.(location|rotation_quaternion|rotation_euler|rotation_axis_angle|scale)$'
LIMBS = ("shoulder", "upper_arm", "lower_arm", "hand", "upper_leg", "lower_leg", "foot", "toe")
FINGERS = ("thumb", "index", "middle", "ring", "pinky")
LEGS = [f"{part}.{side}" for side in "LR" for part in ("upper_leg", "lower_leg", "foot")]
ROLES = (["hips", "spine", "neck", "head"] + [f"{r}.{s}" for s in "LR" for r in LIMBS]
         + [f"{f}{i}.{s}" for s in "LR" for f in FINGERS for i in (1, 2, 3)])
NOISE = {"j", "bip", "bip01", "bip001", "bip1", "def", "org", "mch", "mixamorig", "character", "rig", "sk", "jnt", "joint", "bone", "b"}
WORDS = {
    "upper_leg": {"upleg", "upperleg", "thigh", "hip", "femur"},
    "lower_leg": {"leg", "lowerleg", "lowleg", "calf", "shin", "knee", "tibia"},
    "foot": {"foot", "ankle"},
    "toe": {"toe", "toes", "toebase", "ball"},
    "shoulder": {"shoulder", "clavicle", "collar", "scapula"},
    "upper_arm": {"arm", "upperarm", "uparm", "shldr", "humerus"},
    "lower_arm": {"forearm", "lowerarm", "lowarm", "elbow"},
    "hand": {"hand", "wrist"},
}


# ------------------------------------------------------------- rigs

def _tokens(name):
    s = name.rsplit(":", 1)[-1]
    s = re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", s)
    toks = [t for t in re.split(r"[^a-z]+", s.lower()) if t]
    side = None
    for t in toks:
        if t in ("l", "left"):
            side = "L"
        elif t in ("r", "right"):
            side = "R"
    return side, "".join(t for t in toks if t not in NOISE and t not in ("l", "left", "r", "right"))


def _ancestors(b):
    out = [b]
    while b.parent:
        b = b.parent
        out.append(b)
    return out


def _common(bones):
    paths = [_ancestors(b) for b in bones]
    return next((b for b in paths[0] if all(b in p for p in paths[1:])), None)


def _guess(rig):
    """Bone names per body part, from the names people and tools use (Mixamo,
    Rigify, Unreal, VRM, 3ds Max, CMU and SMPL style) and from the hierarchy."""
    bones = rig.data.bones
    named = {b.name: _tokens(b.name) for b in bones}
    by_depth = sorted(bones, key=lambda b: len(_ancestors(b)))
    keys = {k for _, k in named.values()}
    elbows, ankles = "elbow" in keys, "ankle" in keys
    roles = {}
    for part in LIMBS:
        words = set(WORDS[part])
        if elbows:  # joint-style names: the shoulder joint starts the upper arm
            words = {"shoulder": words - {"shoulder"}, "upper_arm": words | {"shoulder"}}.get(part, words)
        if ankles:  # and the foot joint is the ball of the foot
            words = {"foot": {"ankle"}, "toe": words | {"foot"}}.get(part, words)
        for side in "LR":
            hits = [b.name for b in by_depth if named[b.name][0] == side and named[b.name][1] in words]
            # CMU files put a stub called LHipJoint above LeftUpLeg: a thigh by any other name wins
            hit = next((n for n in hits if named[n][1] != "hip"), hits[0] if hits else None)
            if hit:
                roles[f"{part}.{side}"] = hit
    for side in "LR":
        for chain in (("upper_leg", "lower_leg", "foot", "toe"), ("upper_arm", "lower_arm", "hand")):
            for a, b in zip(chain, chain[1:]):  # drop names the hierarchy contradicts
                pa, pb = roles.get(f"{a}.{side}"), roles.get(f"{b}.{side}")
                if pa and pb and bones[pa] not in _ancestors(bones[pb])[1:]:
                    roles.pop(f"{b}.{side}")
        hand = roles.get(f"hand.{side}")
        if hand:
            for f in FINGERS:
                words = (f, "little") if f == "pinky" else (f,)
                got = [b.name for b in by_depth if hand in [a.name for a in _ancestors(b)[1:]]
                       and any(w in b.name.lower() for w in words)][:3]
                roles.update({f"{f}{i + 1}.{side}": n for i, n in enumerate(got)})
    pick = lambda words: next((b.name for b in by_depth if named[b.name][0] is None and named[b.name][1] in words), None)
    legs = [bones[roles[r]] for r in ("upper_leg.L", "upper_leg.R") if r in roles]
    arms = [bones[roles.get(f"shoulder.{s}") or roles[f"upper_arm.{s}"]] for s in "LR"
            if f"upper_arm.{s}" in roles]
    chest = _common([a.parent for a in arms if a.parent]) if len(arms) == 2 and all(a.parent for a in arms) else None
    hips = None
    if len(legs) == 2 and all(b.parent for b in legs):
        hips = _common([b.parent for b in legs] + ([chest] if chest else []))
    hips = hips.name if hips else pick({"hips", "hip", "pelvis"})
    if hips:
        roles["hips"] = hips
    head, neck = pick({"head"}), pick({"neck"})
    if chest and hips and chest.name != hips and bones[hips] in _ancestors(chest):
        path = [b.name for b in _ancestors(chest)]
        roles["spine"] = path[:path.index(hips)][::-1]
        if not head:  # Rigify calls the whole column spine.001, spine.002, ...
            above, b = [], chest
            while True:
                kids = [c for c in b.children if named[c.name][0] is None]
                if len(kids) != 1:
                    break
                b = kids[0]
                above.append(b.name)
            if above:
                head = above[-1]
                neck = above[0] if len(above) > 1 else neck
    elif hips:
        chain = [b.name for b in by_depth if named[b.name][0] is None
                 and named[b.name][1] in {"spine", "chest", "upperchest", "abdomen", "torso", "lowerback", "waist", "thorax"}]
        if chain:
            roles["spine"] = chain
    if neck:
        roles["neck"] = neck
    if head:
        roles["head"] = head
    return roles


def _roles(rig, need=()):
    roles = _guess(rig)
    try:
        saved = json.loads(rig.data.get(MAP_KEY, "{}"))
    except (TypeError, ValueError):
        saved = {}
    for k, v in saved.items():
        if v is None:
            roles.pop(k, None)
        elif all(n in rig.data.bones for n in (v if isinstance(v, list) else [v])):
            roles[k] = v
    missing = [r for r in need if r not in roles]
    if missing:
        raise OpError(f"{rig.name}: could not tell which bone is {', '.join(missing)}. Name them with rig_map.")
    return roles


def _skeleton(rig):
    bpy.context.view_layer.update()
    loc, quat, scl = rig.matrix_world.decompose()
    s = float(sum(scl) / 3)
    if s <= 0 or max(abs(c - s) for c in scl) > 1e-3 * abs(s):
        raise OpError(f"{rig.name} has uneven or negative scale; apply it first")
    turn = np.array(quat.to_matrix())
    order = []

    def walk(b):
        order.append(b)
        for c in b.children:
            walk(c)
    for b in rig.data.bones:
        if b.parent is None:
            walk(b)
    at = {b.name: i for i, b in enumerate(order)}
    rest = np.array([np.array(b.matrix_local.to_3x3()) for b in order])
    heads = np.array([b.head_local[:] for b in order])
    tails = np.array([b.tail_local[:] for b in order])
    skel = mm.Skeleton([b.name for b in order], [at[b.parent.name] if b.parent else -1 for b in order],
                       turn @ rest, heads @ turn.T * s, tails @ turn.T * s, s)
    skel.turn = turn
    skel.modes = [rig.pose.bones[n].rotation_mode for n in skel.names]
    return skel


class Body:
    """A skeleton plus the measurements gaits, retargeting and foot locks need."""

    def __init__(self, rig, need=tuple(LEGS) + ("hips",)):
        self.rig, self.roles = rig, _roles(rig, need)
        self.skel = sk = _skeleton(rig)
        self.at = {}
        for r, n in self.roles.items():
            if r == "spine":
                self.spine = [sk.index[x] for x in n]
            else:
                self.at[r] = sk.index[n]
        if "spine" not in self.roles:
            self.spine = []
        p = sk.P0
        if not all(r in self.at for r in LEGS):
            return
        left = p[self.at["upper_leg.L"]] - p[self.at["upper_leg.R"]]
        left[2] = 0
        if np.linalg.norm(left) < 1e-5:
            raise OpError(f"{rig.name}: left and right legs start at the same place, so its facing is unknown")
        self.left = mm.unit(left)
        self.forward = np.cross(self.left, mm.UP)
        self.axes = np.stack([self.forward, self.left, mm.UP], -1)
        seg = lambda a, b: float(np.linalg.norm(p[self.at[a]] - p[self.at[b]]))
        self.thigh = np.mean([seg(f"upper_leg.{s}", f"lower_leg.{s}") for s in "LR"])
        self.shin = np.mean([seg(f"lower_leg.{s}", f"foot.{s}") for s in "LR"])
        self.leg = self.thigh + self.shin
        if self.thigh < 1e-4 or self.shin < 1e-4:
            raise OpError(f"{rig.name}: a leg bone has no length")
        self.ball0 = {s: self.ball_rest(s) for s in "LR"}
        low = min(min(self.ball0[s][2], p[self.at[f"foot.{s}"]][2]) for s in "LR")
        self.floor = 0.0 if 0 <= low < 0.25 * self.leg else low
        self.warnings = []
        held = [n for n in self.roles.values() if isinstance(n, str) and any(not c.mute for c in rig.pose.bones[n].constraints)]
        if held:
            self.warnings.append(f"{len(held)} of these bones have constraints (for example {held[0]}), which can override keys")

    def ball_rest(self, side):
        toe = self.at.get(f"toe.{side}")
        return self.skel.P0[toe] if toe is not None else self.skel.tail[self.at[f"foot.{side}"]]

    def ball(self, R, P, side):
        """The ball of the foot over time."""
        foot = self.at[f"foot.{side}"]
        local = self.skel.R0[foot].T @ (self.ball0[side] - self.skel.P0[foot])
        return P[:, foot] + R[:, foot] @ local

    def signature(self):
        """Same bones, same rest pose and same proportions: clips can be shared as they are."""
        parts = []
        for i, n in enumerate(self.skel.names):
            if self.skel.parents[i] >= 0:
                parts.append((n, np.round(self.skel.Rl[i], 2).tolist(), np.round(self.skel.ol[i] / self.leg, 2).tolist()))
        text = json.dumps(sorted(parts)).replace("-0.0", "0.0")
        return hashlib.sha256(text.encode()).hexdigest()[:16]


def op_rig_map(args):
    rig = _armature(_name(args, "armature"))
    changes = args.get("map")
    if changes is not None:
        if not isinstance(changes, dict) or not 1 <= len(changes) <= len(ROLES):
            raise OpError("map must name body parts and bones")
        for k, v in changes.items():
            if k not in ROLES:
                raise OpError(f"map: {k!r} is not a body part; use hips, spine, neck, head, or upper_leg.L style names")
            names = v if isinstance(v, list) else [v]
            if (k == "spine") != isinstance(v, list) and v is not None:
                raise OpError("map: spine takes a list of bones from the hips up; every other part takes one bone")
            for n in names:
                if n is not None and n not in rig.data.bones:
                    raise OpError(f"map.{k}: {rig.name} has no bone {n!r}")
        try:
            saved = json.loads(rig.data.get(MAP_KEY, "{}"))
        except (TypeError, ValueError):
            saved = {}
        rig.data[MAP_KEY] = json.dumps({**saved, **changes})
    roles = _roles(rig)
    need = [r for r in LEGS + ["hips"] if r not in roles]
    out = {"armature": rig.name, "map": {k: v for k, v in roles.items() if k[:-3] not in FINGERS},
           "fingers": sum(k[:-3] in FINGERS for k in roles), "missing": [r for r in ROLES[:20] if r not in roles],
           "ready_for": [] if need else ["clip_retarget", "gait_cycle", "foot_lock"]}
    if not need:
        body = Body(rig)
        out.update(leg_m=round(body.leg, 3), faces=[round(float(x), 3) for x in body.forward[:2]])
        if body.warnings:
            out["warnings"] = body.warnings
    return out


# ------------------------------------------------------------- reading and writing clips

def _note(act):
    try:
        note = json.loads(act.get(CLIP_KEY, ""))
        return note if isinstance(note, dict) else {}
    except (TypeError, ValueError):
        return {}


def _bag(act):
    slot = next((s for s in act.slots if s.target_id_type in ("OBJECT", "UNSPECIFIED")), None)
    if slot is None:
        return None, None
    return slot, anim_utils.action_get_channelbag_for_slot(act, slot)


def _action(name):
    act = bpy.data.actions.get(name)
    if act is None:
        raise OpError(f"no clip named {name!r}")
    slot, bag = _bag(act)
    if bag is None or not any(re.match(CURVE, f.data_path) for f in bag.fcurves):
        raise OpError(f"{name} has no bone keys")
    return act, slot, bag


def _clip_for(rig, name):
    """A clip and its curves, checked to fit this rig bone for bone."""
    act, slot, bag = _action(name)
    bones = {bpy.utils.unescape_identifier(m.group(1)) for f in bag.fcurves if (m := re.match(CURVE, f.data_path))}
    lost = sorted(b for b in bones if b not in rig.data.bones)
    if lost:
        raise OpError(f"{name} moves bones {rig.name} does not have (for example {lost[0]}). Use clip_retarget.")
    return act, slot, bag


def _sample(rig, skel, bag, frames):
    """Bone rotations and offsets at the given (possibly fractional) frames,
    plus the object's own motion when the clip moves the object too."""
    F, B = len(frames), len(skel.names)
    rot, loc = skel.rest(F)
    chans, obj = {}, {}
    for f in bag.fcurves:
        m = re.match(CURVE, f.data_path)
        if m:
            chans.setdefault((bpy.utils.unescape_identifier(m.group(1)), m.group(2)), {})[f.array_index] = f
        elif f.data_path in ("location", "rotation_euler", "rotation_quaternion"):
            obj.setdefault(f.data_path, {})[f.array_index] = f

    def read(curves, default):
        out = np.tile(np.array(default, float), (F, 1))
        for i, f in curves.items():
            if i < len(default):
                out[:, i] = [f.evaluate(t) for t in frames]
        return out
    for b, n in enumerate(skel.names):
        if (n, "location") in chans:
            loc[:, b] = read(chans[n, "location"], (0, 0, 0))
        mode = skel.modes[b]
        quat, eul, ax = (chans.get((n, "rotation_" + k)) for k in ("quaternion", "euler", "axis_angle"))
        if quat and (mode == "QUATERNION" or not eul):
            rot[:, b] = mm.quat_to_mat(read(quat, (1, 0, 0, 0)))
        elif eul:
            rot[:, b] = mm.euler_to_mat(read(eul, (0, 0, 0)), mode if len(mode) == 3 else "XYZ")
        elif ax:
            a = read(ax, (0, 0, 1, 0))
            rot[:, b] = mm.axis_angle(a[:, 1:], a[:, 0])
    move = None
    if obj and rig.parent is None:
        turn = np.broadcast_to(skel.turn, (F, 3, 3))
        if "rotation_quaternion" in obj and rig.rotation_mode == "QUATERNION":
            turn = mm.quat_to_mat(read(obj["rotation_quaternion"], rig.rotation_quaternion[:]))
        elif "rotation_euler" in obj and len(rig.rotation_mode) == 3:
            turn = mm.euler_to_mat(read(obj["rotation_euler"], rig.rotation_euler[:]), rig.rotation_mode)
        at = read(obj["location"], rig.location[:]) if "location" in obj else np.tile(np.array(rig.location), (F, 1))
        move = (turn @ skel.turn.T, at - np.array(rig.location))
    return rot, loc, move


def _pose(rig, skel, bag, frames):
    rot, loc, move = _sample(rig, skel, bag, frames)
    R, P = skel.solve(rot, loc)
    if move is not None:
        turn, at = move
        R = turn[:, None] @ R
        P = np.einsum("fij,fbj->fbi", turn, P) + at[:, None]
    return rot, loc, R, P


def _span(act):
    a, b = act.frame_range
    a, b = float(a), float(b)
    if b - a > MAX_FRAMES:
        raise OpError(f"{act.name} is longer than {MAX_FRAMES} frames")
    return a, b


def _free(name):
    if name in bpy.data.actions:
        raise OpError(f"a clip or action named {name!r} already exists; give another name")
    return name


def _clip_name(args, default):
    given = _name(args, "name", required=False)
    if given:
        return _free(given)
    base, n = default[:58], 1
    while (base if n == 1 else f"{base}.{n}") in bpy.data.actions:
        n += 1
    return base if n == 1 else f"{base}.{n}"


def _curve(bag, path, index, group, frames, values):
    f = bag.fcurves.new(path, index=index, group_name=group)
    f.keyframe_points.add(len(frames))
    co = np.empty(2 * len(frames), np.float32)
    co[::2], co[1::2] = frames, values
    f.keyframe_points.foreach_set("co", co)
    linear = bpy.types.Keyframe.bl_rna.properties["interpolation"].enum_items["LINEAR"].value
    f.keyframe_points.foreach_set("interpolation", np.full(len(frames), linear, np.int32))
    f.update()
    return f


def _new_action(name, id_type, slot_name):
    act = bpy.data.actions.new(name)
    slot = act.slots.new(id_type, slot_name)
    act.layers.new("Layer").strips.new(type="KEYFRAME")
    return act, slot, anim_utils.action_ensure_channelbag_for_slot(act, slot)


def _write(rig, skel, name, rot, loc, bones, moved, note):
    """Save a pose per frame, from frame 1, as an action on the rig."""
    F = len(rot)
    frames = np.arange(1, F + 1)
    act, slot, bag = _new_action(name, "OBJECT", rig.name)
    for b in sorted(bones):
        n = skel.names[b]
        path = f'pose.bones["{bpy.utils.escape_identifier(n)}"].'
        mode = skel.modes[b]
        quat = mm.continuous(mm.mat_to_quat(rot[:, b]))
        if len(mode) == 3:
            values, last = np.empty((F, 3)), None
            for i, q in enumerate(quat):
                q = mathutils.Quaternion(q)
                last = q.to_euler(mode, last) if last is not None else q.to_euler(mode)
                values[i] = last[:]
            kind = "rotation_euler"
        elif mode == "AXIS_ANGLE":
            half = np.arccos(np.clip(quat[:, :1], -1, 1))
            values, kind = np.concatenate([2 * half, mm.unit(quat[:, 1:], np.array([0, 1.0, 0]))], -1), "rotation_axis_angle"
        else:
            values, kind = quat, "rotation_quaternion"
        for i in range(values.shape[1]):
            _curve(bag, path + kind, i, n, frames, values[:, i])
        if b in moved:
            for i in range(3):
                _curve(bag, path + "location", i, n, frames, loc[:, b, i])
    note = {"version": 1, "fps": _scene().render.fps / _scene().render.fps_base, "frames": F, **note}
    act[CLIP_KEY] = json.dumps(note)
    act.use_fake_user = True  # clips outlive the rig that first played them
    _assign(rig, act, slot)
    return act


def _assign(rig, act, slot):
    ad = rig.animation_data or rig.animation_data_create()
    ad.action = act
    ad.action_slot = slot


def _ground(note, body, F):
    """Where the ground has moved to, per frame, under a clip that walks on the spot."""
    if not note.get("in_place") or not note.get("travel") or F < 2:
        return np.zeros((F, 3))
    k = body.leg / note.get("leg", body.leg)
    step = body.axes[:, :2] @ np.array(note["travel"]) * k / max(note.get("cycle", F - 1), 1)
    return np.arange(F)[:, None] * step


def _contacts(body, R, P, ground, fps):
    return {s: mm.contacts(body.ball(R, P, s) + ground, fps, body.leg) for s in "LR"}


def _slide_cm(body, R, P, ground, spans):
    worst = [mm.slide(body.ball(R, P, s) + ground, spans.get(s, []))[0] for s in "LR"]
    return round(100 * max(worst), 2)


def _summary(act, about, **extra):
    fps = about["fps"]
    out = {"clip": act.name, "frames": [1, about["frames"]], "seconds": round((about["frames"] - 1) / fps, 3),
           "loop": bool(about.get("loop")), "in_place": bool(about.get("in_place"))}
    if about.get("speed") is not None:
        out["speed_mps"] = round(about["speed"], 3)
    return {**out, **extra}


# ------------------------------------------------------------- foot locking

def _lock(body, rot, loc, R, P, spans, ground, blend, level=True, loop=False):
    """Hold planted feet still with leg IK, lowering the hips when a leg would
    have to stretch. Returns the new pose and what it could not reach."""
    F = len(rot)
    period = F - 1
    sk, hips = body.skel, body.at["hips"]
    goals, need = {}, np.zeros(F)
    for s in "LR":
        ball = body.ball(R, P, s) + ground
        use = [r for r in spans.get(s, [])]
        if loop and use:  # treat the seam like any other frame: solve three laps, keep the middle
            lap = ball[-1] - ball[0]
            lap[2] = 0
            on = np.zeros(F, bool)
            for a, b in use:
                on[a:b + 1] = True
            on[0] = on[-1] = on[0] or on[-1]
            on3 = np.concatenate([on[:-1], on[:-1], on])
            tiled = np.concatenate([ball[:-1] - lap, ball[:-1], ball + lap])
            off = _offsets(body, s, tiled, mm.runs(on3), blend, level)[period:period + F]
        else:
            off = _offsets(body, s, ball, use, blend, level)
        goals[s] = P[:, body.at[f"foot.{s}"]] + off
        hip = P[:, body.at[f"upper_leg.{s}"]]
        flat = np.linalg.norm((goals[s] - hip)[:, :2], axis=-1)
        reach = 0.9985 * body.leg
        top = goals[s][:, 2] + np.sqrt(np.maximum(reach ** 2 - flat ** 2, 0))
        want = np.zeros(F, bool)
        for a, b in use:
            want[a:b + 1] = True
        need = np.maximum(need, np.where(want | (np.abs(off).sum(-1) > 1e-6), np.maximum(hip[:, 2] - top, 0), 0))
    if need.max() > 1e-6:
        need = np.minimum(need, 0.35 * body.leg)
        wide = np.concatenate([need[:-1], need[:-1], need]) if loop else need
        pad = np.pad(wide, 3, mode="edge")
        wide = np.max(np.lib.stride_tricks.sliding_window_view(pad, 7), -1)
        soft = np.maximum(mm.gaussian(wide, 1.5), np.concatenate([need[:-1], need[:-1], need]) if loop else need)
        need = soft[period:period + F] if loop else soft
    drop = need[:, None] * mm.UP
    want_rot, left = {}, 0.0
    for s in "LR":
        up, low, foot = (body.at[f"{r}.{s}"] for r in ("upper_leg", "lower_leg", "foot"))
        a, k, t = P[:, up] - drop, P[:, low] - drop, P[:, foot] - drop
        la = float(np.mean(np.linalg.norm(k - a, axis=-1)))
        lb = float(np.mean(np.linalg.norm(t - k, axis=-1)))
        fwd = R[:, hips] @ sk.R0[hips].T @ body.forward
        knee, ankle, miss = mm.two_bone(a, k, goals[s], la, lb, fwd)
        want_rot[up] = mm.align(k - a, knee - a) @ R[:, up]
        want_rot[low] = mm.align(t - k, ankle - knee) @ R[:, low]
        want_rot[foot] = R[:, foot]
        left = max(left, float(miss.max()))
    rot, loc = rot.copy(), loc.copy()
    R2, P2 = sk.solve(rot, loc, want_rot, {hips: P[:, hips] - drop})
    return rot, loc, R2, P2, {"hips_lowered_cm": round(100 * float(need.max()), 2), "out_of_reach_cm": round(100 * left, 2)}


def _offsets(body, side, ball, spans, blend, level):
    off = mm.lock_offsets(ball, spans, blend)
    if level and spans:
        z = np.zeros((len(ball), 3))
        z[:, 0] = ball[:, 2]
        flat = np.full(len(ball), np.nan)
        for a, b in spans:
            flat[a:b + 1] = body.ball0[side][2]
        lift = np.zeros(len(ball))
        on = np.isfinite(flat)
        lift[on] = flat[on] - ball[on, 2]
        k = np.arange(len(ball))
        near = np.interp(k, k[on], lift[on])
        gap = np.min(np.abs(k[:, None] - k[on][None]), -1)
        off[:, 2] = near * (1 - mm.smooth(gap / (blend + 1)))
    return off


def _bones_of(skel, bag):
    keyed, moved = set(), set()
    for f in bag.fcurves:
        m = re.match(CURVE, f.data_path)
        if m:
            b = skel.index.get(bpy.utils.unescape_identifier(m.group(1)))
            if b is not None:
                keyed.add(b)
                if m.group(2) == "location":
                    moved.add(b)
    return keyed, moved


def _spans_arg(args, F):
    given = args.get("contacts")
    if given is None:
        return None
    if not isinstance(given, dict) or not given or set(given) - {"L", "R"}:
        raise OpError("contacts takes L and R, each a list of [first, last] frames")
    out = {"L": [], "R": []}
    for s, rows in given.items():
        if not isinstance(rows, list) or len(rows) > 2000:
            raise OpError(f"contacts.{s} must be a list of [first, last] frames")
        last = 0
        for i, r in enumerate(rows):
            if (not isinstance(r, list) or len(r) != 2 or any(isinstance(x, bool) or not isinstance(x, int) for x in r)
                    or not last < r[0] <= r[1] <= F):
                raise OpError(f"contacts.{s}[{i}] must be [first, last] within 1 to {F}, in order, without overlaps")
            out[s].append([r[0] - 1, r[1] - 1])
            last = r[1]
    return out


def op_foot_lock(args):
    rig = _armature(_name(args, "armature"))
    act, _, bag = _clip_for(rig, _name(args, "clip"))
    body, note = Body(rig), _note(act)
    a, b = _span(act)
    frames = np.arange(int(round(a)), int(round(b)) + 1)
    F = len(frames)
    if F < 3:
        raise OpError(f"{act.name} is too short to have footsteps")
    fps = note.get("fps", _scene().render.fps / _scene().render.fps_base)
    spans = _spans_arg(args, F)
    blend = _int(args, "blend", max(2, int(round(fps * 0.15))), 0, 60)
    name = _clip_name(args, f"{act.name}Locked")
    rot, loc, R, P = _pose(rig, body.skel, bag, frames)
    ground = _ground(note, body, F)
    if spans is None:
        spans = _contacts(body, R, P, ground, fps)
    if not any(spans.values()):
        raise OpError("no planted feet found; give contacts as {\"L\": [[first, last], ...], \"R\": [...]}")
    if any(f.data_path == "location" for f in bag.fcurves):
        raise OpError(f"{act.name} also moves the armature object; run bake_anim or clip_retarget first")
    before = _slide_cm(body, R, P, ground, spans)
    rot, loc, R, P, info = _lock(body, rot, loc, R, P, spans, ground, blend,
                                 args.get("flat_ground", True) is not False, bool(note.get("loop")))
    keyed, moved = _bones_of(body.skel, bag)
    keyed |= {body.at[r] for r in LEGS} | {body.at["hips"]}
    note = {**note, "kind": note.get("kind", "action"), "leg": body.leg, "signature": body.signature(),
            "contacts": {s: [[x + 1, y + 1] for x, y in v] for s, v in spans.items()}}
    note.pop("frames", None), note.pop("fps", None)
    new = _write(rig, body.skel, name, rot, loc, keyed, moved | {body.at["hips"]}, note)
    out = _summary(new, _note(new), from_clip=act.name, planted={s: len(v) for s, v in spans.items()},
                   slide_cm={"before": before, "after": _slide_cm(body, R, P, ground, spans)}, **info)
    if info["out_of_reach_cm"] > 0.5:
        out["warning"] = "some footsteps are further than the leg can reach; shorten the stride or trim the clip"
    return out


# ------------------------------------------------------------- import

def _read_bvh(path):
    """Check a BVH file and measure it before Blender's importer sees it."""
    if os.path.getsize(path) > MAX_BVH_BYTES:
        raise OpError("the BVH file is larger than 256 MB")
    joints, channels, depth, stack, points = 0, 0, 0, [], []
    with open(path, encoding="utf-8", errors="replace") as f:
        first = f.readline().split()
        if not first or first[0].upper() != "HIERARCHY":
            raise OpError("not a BVH file: it does not start with HIERARCHY")
        for line in f:
            t = line.split()
            if not t:
                continue
            key = t[0].upper()
            if key in ("ROOT", "JOINT"):
                joints += 1
                if joints > MAX_JOINTS:
                    raise OpError(f"the BVH skeleton has more than {MAX_JOINTS} joints")
            elif key == "OFFSET":
                try:
                    o = np.array([float(x) for x in t[1:4]])
                except ValueError:
                    raise OpError("the BVH file has an OFFSET that is not three numbers")
                if o.shape != (3,) or not np.isfinite(o).all() or not stack:
                    raise OpError("the BVH file has an OFFSET that is not three numbers")
                stack[-1] = (stack[-2] if len(stack) > 1 else 0) + o
                points.append(stack[-1])
            elif key == "CHANNELS":
                if len(t) < 2 or not t[1].isdigit() or int(t[1]) != len(t) - 2:
                    raise OpError("the BVH file has a broken CHANNELS line")
                channels += int(t[1])
            elif key == "{":
                stack.append(np.zeros(3))
            elif key == "}":
                if not stack:
                    raise OpError("the BVH skeleton has unmatched braces")
                stack.pop()
            elif key == "MOTION":
                break
        else:
            raise OpError("the BVH file has no MOTION section")
        if stack or not joints:
            raise OpError("the BVH skeleton is incomplete")
        frames, dt, rows = None, None, 0
        for line in f:
            t = line.split()
            if not t:
                continue
            if t[0].lower() == "frames:":
                frames = int(t[1]) if len(t) > 1 and t[1].isdigit() else None
            elif [x.lower() for x in t[:2]] == ["frame", "time:"] and len(t) > 2:
                try:
                    dt = float(t[2])
                except ValueError:
                    pass
            else:
                rows += 1
                if len(t) != channels:
                    raise OpError(f"motion line {rows} has {len(t)} numbers; the skeleton needs {channels}")
        if not frames or not dt or not math.isfinite(dt) or dt <= 0:
            raise OpError("the BVH file does not give Frames and Frame Time")
        if rows != frames:
            raise OpError(f"the BVH file promises {frames} frames and has {rows}")
        if frames < 2:
            raise OpError("the BVH file has only one frame")
    return {"joints": joints, "frames": frames, "fps": 1 / dt, "points": np.array(points)}


def _scale_for(height):
    """Meters per unit for a skeleton this tall, from the units mocap comes in."""
    for s, unit in ((1.0, "meters"), (0.01, "centimeters"), (0.0254, "inches"), (0.3048, "feet"), (0.001, "millimeters")):
        if 1.0 <= height * s <= 2.3:
            return s, unit
    return 1.7 / height, "unknown units, scaled to 1.7 m tall"


def _snapshot():
    return {k: set(getattr(bpy.data, k)) for k in ("objects", "actions", "armatures", "meshes", "materials", "images", "collections")}


def _undo(before):
    for k, old in before.items():
        for x in [x for x in getattr(bpy.data, k) if x not in old]:
            getattr(bpy.data, k).remove(x)


def op_motion_import(args):
    path = _path(args, "path", (".bvh", ".fbx"), must_exist=True)
    onto = _name(args, "onto", required=False)
    target = _armature(onto) if onto else None
    if target:
        Body(target)
    up = _choice(args, "up", "auto", ("auto", "Y", "Z"))
    scale = _num(args, "scale", 1.0, 1e-5, 1e4) if "scale" in args else None
    stem = re.sub(r"[/\\]", "_", os.path.splitext(os.path.basename(path))[0]).lstrip(".") or "Motion"
    name = _clip_name(args, stem)
    before, said = _snapshot(), None
    scene = _scene()
    keep = (scene.frame_start, scene.frame_end, scene.render.fps, scene.render.fps_base, scene.frame_current)
    active = bpy.context.view_layer.objects.active
    try:
        if path.lower().endswith(".bvh"):
            info = _read_bvh(path)
            if up == "auto":  # people are taller than they are deep
                up = "YZ"[int(np.argmax(np.ptp(info["points"][:, 1:], axis=0)))]
            axis = info["points"][:, "XYZ".index(up)]
            height = float(axis.max() - axis.min())
            if height <= 0:
                raise OpError(f"the BVH skeleton has no height along {up}; try up = {'Z' if up == 'Y' else 'Y'}")
            if scale is None:
                scale, said = _scale_for(height)
            progress(f"reading {info['frames']} frames of motion capture")
            bpy.ops.import_anim.bvh(filepath=path, target="ARMATURE", global_scale=scale, frame_start=1,
                                    use_fps_scale=True, update_scene_fps=False, update_scene_duration=False,
                                    rotate_mode="QUATERNION", axis_forward="-Z" if up == "Y" else "Y", axis_up=up)
            source_fps = info["fps"]
        else:
            bpy.ops.import_scene.fbx(filepath=path, use_anim=True, ignore_leaf_bones=False,
                                     global_scale=scale or 1.0, use_custom_props=False)
            source_fps = None
        rigs = [o for o in bpy.data.objects if o not in before["objects"] and o.type == "ARMATURE"]
        if not rigs:
            raise OpError("the file has no skeleton")
        rig = next((o for o in rigs if o.animation_data and o.animation_data.action), None)
        if rig is None:
            raise OpError("the file has a skeleton but no animation")
        scene.frame_start, scene.frame_end, scene.render.fps, scene.render.fps_base = keep[:4]
        raw = rig.animation_data.action
        _, bag = _bag(raw)
        a, b = _span(raw)
        F = int(math.floor(b - a + 1e-3)) + 1
        if F < 2:
            raise OpError("the animation is shorter than two frames of this scene")
        skel = _skeleton(rig)
        rot, loc, _ = _sample(rig, skel, bag, a + np.arange(F))
        curves = [(f.data_path, f.array_index, [f.evaluate(a + i) for i in range(F)]) for f in bag.fcurves
                  if f.data_path in ("location", "rotation_euler", "rotation_quaternion")]
        keyed, moved = _bones_of(skel, bag)
        if not keyed:
            raise OpError("the file has a skeleton but no bone animation")
        note = {"kind": "mocap", "source": os.path.basename(path)}
        clip = _write(rig, skel, name, rot, loc, keyed, moved, note)
        for p, i, v in curves:
            _curve(_bag(clip)[1], p, i, "Object", np.arange(1, F + 1), v)
        for act in [x for x in bpy.data.actions if x not in before["actions"] and x != clip]:
            bpy.data.actions.remove(act)
        out = _summary(clip, _note(clip), armature=rig.name, bones=len(skel.names),
                       others=sorted(o.name for o in bpy.data.objects if o not in before["objects"] and o != rig))
        if source_fps:
            out.update(source_fps=round(source_fps, 3), up=up)
        if said:
            out["units"] = said
        span = np.concatenate([skel.P0, skel.tail])[:, 2]
        out["height_m"] = round(float(span.max() - span.min()), 3)
        try:
            body = Body(rig)
        except OpError as e:
            if target:
                raise
            out["note"] = str(e)
        else:
            _, _, R, P = _pose(rig, skel, _bag(clip)[1], np.arange(1, F + 1))
            spans = _contacts(body, R, P, np.zeros((F, 3)), _note(clip)["fps"])
            _annotate(clip, body, R, P, spans)
            out["planted"] = {s: len(v) for s, v in spans.items()}
            out["speed_mps"] = round(_note(clip)["speed"], 3)
        if target:
            clip.name = f"{name[:52]}.source"
            out = {**out, "clip": clip.name}
            moved_on = _retarget(rig, clip, target, name, {})
            if args.get("keep_source"):
                moved_on["source"] = out
            else:
                moved_on.update({k: out[k] for k in ("source_fps", "units", "up") if k in out})
                _undo({**before, "actions": before["actions"] | {bpy.data.actions[name]}})
            out = moved_on
    except (OpError, RuntimeError) as e:
        _undo(before)
        raise e if isinstance(e, OpError) else OpError(f"could not import: {str(e)[:300]}")
    except Exception as e:  # noqa: BLE001 - a damaged file can fail anywhere inside the importer
        _undo(before)
        raise OpError(f"could not read the file ({type(e).__name__}: {str(e)[:200]})")
    finally:
        scene.frame_start, scene.frame_end, scene.render.fps, scene.render.fps_base = keep[:4]
        scene.frame_set(keep[4])
        if active is not None and active.name in bpy.context.view_layer.objects:
            bpy.context.view_layer.objects.active = active
    return out


def _annotate(clip, body, R, P, spans):
    """Fill in the parts of the note that need the body: speed, contacts, size."""
    note = _note(clip)
    hips = P[:, body.at["hips"]]
    along = np.linalg.norm(hips[-1, :2] - hips[0, :2]) / max(len(hips) - 1, 1) * note["fps"]
    note.update(speed=float(along), leg=body.leg, signature=body.signature(), start=1,
                contacts={s: [[x + 1, y + 1] for x, y in v] for s, v in spans.items()})
    clip[CLIP_KEY] = json.dumps(note)


# ------------------------------------------------------------- retargeting

def _aim(body, role):
    """The next joint down the limb, which is where the bone really points."""
    part, _, side = role.partition(".")
    nxt = {"upper_arm": "lower_arm", "lower_arm": "hand", "upper_leg": "lower_leg", "lower_leg": "foot"}.get(part)
    return body.at.get(f"{nxt}.{side}") if nxt else None


def _retarget(rig, act, target, name, args):
    src, dst = Body(rig), Body(target)
    _, bag = _bag(act)
    note = _note(act)
    a, b = _span(act)
    frames = np.arange(int(round(a)), int(round(b)) + 1)
    F = len(frames)
    if F < 2:
        raise OpError(f"{act.name} has only one frame")
    fps = note.get("fps", _scene().render.fps / _scene().render.fps_base)
    _, _, R, P = _pose(rig, src.skel, bag, frames)
    R0, P0 = src.skel.R0, src.skel.P0
    ref = args.get("reference_frame")
    if ref is not None:
        if isinstance(ref, bool) or not isinstance(ref, int) or not frames[0] <= ref <= frames[-1]:
            raise OpError(f"reference_frame must be a frame of the clip ({frames[0]} to {frames[-1]})")
        R0, P0 = R[ref - frames[0]], P[ref - frames[0]]
        left = P0[src.at["upper_leg.L"]] - P0[src.at["upper_leg.R"]]
        left[2] = 0
        fwd = np.cross(mm.unit(left), mm.UP)
    else:
        fwd = src.forward
    turn = mm.axis_angle(mm.UP, np.array(math.atan2(dst.forward[1], dst.forward[0]) - math.atan2(fwd[1], fwd[0])))
    delta = turn @ R @ np.swapaxes(R0, -1, -2) @ turn.T  # how far each source bone has turned, seen from the target
    want, fix, used = {}, {}, []
    for role, t in dst.at.items():
        s = src.at.get(role)
        if s is None:
            continue
        s_aim, t_aim = _aim(src, role), _aim(dst, role)
        if s_aim is not None and t_aim is not None:
            fix[role] = mm.align(dst.skel.P0[t_aim] - dst.skel.P0[t], turn @ (P0[s_aim] - P0[s]))
        elif role[:-2] == "hand" or role[:-3] in FINGERS:
            fix[role] = fix.get(f"lower_arm.{role[-1]}", np.eye(3))
        else:
            fix[role] = np.eye(3)
        want[t] = delta[:, s] @ fix[role] @ dst.skel.R0[t]
        used.append(role)
    if dst.spine and src.spine:
        chain = [src.at["hips"]] + src.spine
        for i, t in enumerate(dst.spine):
            x = (i + 1) / len(dst.spine) * len(src.spine)
            lo = min(int(x), len(src.spine) - 1)
            want[t] = mm.slerp(delta[:, chain[lo]], delta[:, chain[lo + 1]], np.full(F, x - lo)) @ dst.skel.R0[t]
        used.append("spine")
    ratio = dst.leg / src.leg
    hip_s, hip_t = P[:, src.at["hips"]], dst.at["hips"]
    ankles = np.stack([P[:, src.at[f"foot.{s}"], 2] for s in "LR"])
    ground = float(np.percentile(ankles.min(0), 5))
    rest_ankle = np.mean([dst.skel.P0[dst.at[f"foot.{s}"]][2] for s in "LR"])
    pos = np.empty((F, 3))
    moved = (hip_s - hip_s[0]) @ turn.T * ratio
    pos[:, :2] = dst.skel.P0[hip_t][:2] + moved[:, :2]
    # hip joints, not the hips bone, sit a leg length above the ankles
    s_leg = np.mean([P0[src.at[f"upper_leg.{s}"]][2] for s in "LR"]) - P0[src.at["hips"]][2]
    t_leg = np.mean([dst.skel.P0[dst.at[f"upper_leg.{s}"]][2] for s in "LR"]) - dst.skel.P0[hip_t][2]
    pos[:, 2] = rest_ankle + (hip_s[:, 2] + s_leg - ground) * ratio - t_leg
    rot, loc = dst.skel.rest(F)
    R2, P2 = dst.skel.solve(rot, loc, want, {hip_t: pos})
    out_note = {k: note[k] for k in ("loop", "in_place", "cycle", "travel") if k in note}
    if note.get("travel"):
        out_note["travel"] = [x * dst.leg / note.get("leg", src.leg) for x in note["travel"]]
    out_note.update(kind="retarget", source=note.get("source", act.name), leg=dst.leg, fps=fps)
    src_ground = _ground(note, src, F)
    spans = _contacts(src, R, P, src_ground, fps)
    ground2 = _ground(out_note, dst, F)
    info = {"slide_cm": {"before": _slide_cm(dst, R2, P2, ground2, spans)}}
    if args.get("foot_lock", True) is not False and any(spans.values()):
        rot, loc, R2, P2, more = _lock(dst, rot, loc, R2, P2, spans, ground2, max(2, int(round(fps * 0.15))),
                                       True, bool(note.get("loop")))
        info["slide_cm"]["after"] = _slide_cm(dst, R2, P2, ground2, spans)
        info.update(more)
    clip = _write(target, dst.skel, name, rot, loc, set(want), {hip_t}, out_note)
    _annotate(clip, dst, R2, P2, spans)
    if out_note.get("travel"):
        n = _note(clip)
        n["speed"] = float(np.hypot(*n["travel"]) * fps / n["cycle"])
        clip[CLIP_KEY] = json.dumps(n)
    errs = []
    for role in ("upper_arm.L", "lower_arm.L", "upper_arm.R", "lower_arm.R"):
        if role in used and _aim(src, role) is not None and _aim(dst, role) is not None:
            u = (P[:, _aim(src, role)] - P[:, src.at[role]]) @ turn.T
            v = P2[:, _aim(dst, role)] - P2[:, dst.at[role]]
            errs.append(float(mm.angle_between(u, v).max()))
    out = _summary(clip, _note(clip), armature=target.name, matched=len(used),
                   not_matched=sorted(r for r in src.at if r not in dst.at and r[:-3] not in FINGERS),
                   size_ratio=round(ratio, 3), planted={s: len(v) for s, v in spans.items()}, **info)
    if errs:
        out["arm_direction_error_deg"] = round(max(errs), 2)
    said = list(dst.warnings)
    if not any(spans.values()):
        said.append("no planted feet found, so nothing was locked; if the feet should stand still, run foot_lock with contacts")
    if said:
        out["warnings"] = said
    return out


def op_clip_retarget(args):
    rig, target = _armature(_name(args, "source")), _armature(_name(args, "target"))
    if rig == target:
        raise OpError("source and target are the same armature")
    act, _, _ = _clip_for(rig, _name(args, "clip"))
    name = _clip_name(args, f"{act.name}.{target.name}")
    return _retarget(rig, act, target, name, args)


# ------------------------------------------------------------- procedural gaits

TUNE = {"arm_swing_deg": ("arms", 0, 90), "elbow_deg": ("elbow", 0, 140), "lean_deg": ("lean", -20, 45),
        "bounce": ("bounce", -0.15, 0.15), "sway": ("sway", 0, 0.15), "step_width": ("width", 0, 0.5),
        "knee_lift": ("lift", 0, 0.6), "crouch": ("crouch", 0, 0.35), "hip_yaw_deg": ("hip_yaw", 0, 25)}


def _turned(axis, deg):
    return mm.axis_angle(axis, np.radians(deg))


def op_gait_cycle(args):
    rig = _armature(_name(args, "armature"))
    body = Body(rig)
    fps = _scene().render.fps / _scene().render.fps_base
    style = _choice(args, "style", "auto", ("auto", "idle") + tuple(mm.STYLES))
    L = body.leg
    hip = float(np.mean([body.skel.P0[body.at[f"upper_leg.{s}"]][2] for s in "LR"])) - body.floor
    speed = _num(args, "speed", {"idle": 0.0, "run": 3.4 * math.sqrt(L / 0.9), "sneak": 0.7, "tired": 0.8}.get(style, 1.35)
                 * (1 if style in ("run", "idle") else math.sqrt(L / 0.9)), 0, 15)
    if style == "auto":
        style = "idle" if speed == 0 else "run" if mm.is_run(speed, hip) else "walk"
    if style != "idle" and speed < 0.05 * math.sqrt(L):
        raise OpError("speed is too slow to walk; use style idle to stand")
    st = dict(mm.STYLES.get(style, mm.STYLES["walk"]))
    tune = args.get("tune", {})
    if not isinstance(tune, dict) or set(tune) - set(TUNE):
        raise OpError(f"tune takes {', '.join(TUNE)}")
    for k in tune:
        key, lo, hi = TUNE[k]
        st[key] = _num(tune, k, 0, lo, hi)
    in_place = args.get("in_place", True) is not False
    name = _clip_name(args, f"{rig.name}{style.title()}")
    if style == "idle":
        return _idle(args, rig, body, name, fps)
    stride = _num(args, "stride", mm.natural_stride(speed, hip) * st["stride"], 0.02, 20)
    N = int(round(stride / speed * fps))
    if N < 6:
        raise OpError(f"that is {N} frames per cycle at {fps:g} fps; slow down, lengthen the stride or raise the frame rate (6 at least)")
    if N > 600:
        raise OpError("that is over 600 frames per cycle; speed up or shorten the stride")
    stride = speed * N / fps  # whole frames, so the loop closes and the speed is exact
    st["lift_m"] = st["lift"] * L
    f, l, u = body.forward, body.left, mm.UP
    sk = body.skel
    t = np.arange(N + 1) / N
    mid = st["duty"] / 2
    wave = lambda x, k=1: np.cos(2 * np.pi * k * (t - x))
    pelvis = _turned(u, -st["hip_yaw"] * wave(0)) @ _turned(l, np.full(N + 1, st["lean"] * 0.3)) @ _turned(f, st["hip_roll"] * wave(mid))
    chest = _turned(u, st["chest_yaw"] * wave(0)) @ _turned(l, np.full(N + 1, float(st["lean"])))
    want = {body.at["hips"]: pelvis @ sk.R0[body.at["hips"]]}
    for i, b in enumerate(body.spine):
        want[b] = mm.slerp(pelvis, chest, np.full(N + 1, (i + 1) / len(body.spine))) @ sk.R0[b]
    top = chest if body.spine else pelvis
    calm = _turned(l, np.full(N + 1, st["lean"] * 0.25))
    for r, k in (("neck", 0.5), ("head", 1.0)):
        if r in body.at:
            want[body.at[r]] = mm.slerp(top, calm, np.full(N + 1, k)) @ sk.R0[body.at[r]]
    for s, sign in (("L", -1), ("R", 1)):
        if f"upper_arm.{s}" not in body.at:
            continue
        swing = sign * st["arms"] * wave(0)
        _arm(body, want, s, 4 + swing, st["elbow"] + st["elbow_swing"] * sign * wave(0), chest, st["elbow"] > 40)
    # legs: put the feet where the hips can ride highest and still reach every planted foot
    hips = body.at["hips"]
    joints = {s: sk.P0[body.at[f"upper_leg.{s}"]] - sk.P0[hips] for s in "LR"}
    center = (sk.P0[body.at["upper_leg.L"]] + sk.P0[body.at["upper_leg.R"]]) / 2
    drift = np.outer(st["sway"] * L * wave(mid), l) + np.outer(st["bounce"] * L * wave(mid, 2), u)
    best = None
    for ahead in np.linspace(0.2, 0.6, 17):
        feet, turns, tops, far = {}, {}, [], 0.0
        for s, shift in (("L", 0.0), ("R", 0.5)):
            p = (t + shift) % 1.0
            ankle, ball = sk.P0[body.at[f"foot.{s}"]], body.ball0[s]
            reach = max(float((ball - ankle) @ f), 0.05 * L)
            x, z, pitch, toe = mm.foot_path(p, stride, {**st, "ahead": ahead}, ankle[2] - body.floor, reach,
                                            float(ball[2]) - body.floor, 0.35 * reach)
            side = (1 if s == "L" else -1) * st["width"] * L / 2
            feet[s] = np.outer(x - stride * p, f) + side * l + np.outer(z + body.floor, u)
            turns[s] = pitch, toe
            down = p <= st["duty"] + 1e-9
            off = np.einsum("fij,j->fi", pelvis, joints[s]) - (center - sk.P0[hips]) + drift
            flat = np.linalg.norm((feet[s] - off)[:, :2], axis=-1)
            far = max(far, flat[down].max())
            tops.append((feet[s][:, 2] + np.sqrt(np.maximum((0.995 * L) ** 2 - flat ** 2, 0)) - off[:, 2])[down].min())
        if best is None or min(tops) > best[0]:
            best = float(min(tops)), feet, turns, far
    height, feet, turns, far = best
    if far > 0.97 * L:
        raise OpError(f"a {stride:.2f} m stride is too long for {L:.2f} m legs; lower the speed or the stride")
    height = min(height, float(center[2])) - st["crouch"] * L
    if height - body.floor < 0.45 * L:
        raise OpError(f"a {stride:.2f} m stride needs a squat this deep to reach; lower the speed or the stride")
    for s, (pitch, toe) in turns.items():
        want[body.at[f"foot.{s}"]] = _turned(l, -np.degrees(pitch)) @ sk.R0[body.at[f"foot.{s}"]]
        if f"toe.{s}" in body.at:
            want[body.at[f"toe.{s}"]] = _turned(l, -np.degrees(toe)) @ sk.R0[body.at[f"toe.{s}"]]
    pos = (sk.P0[hips] - center) + drift + height * u
    home = center * np.array([1, 1, 0])
    for s in "LR":
        up, low, foot = (body.at[f"{r}.{s}"] for r in ("upper_leg", "lower_leg", "foot"))
        a = pos + np.einsum("fij,j->fi", pelvis, joints[s])
        knee, ankle, _ = mm.two_bone(a, (a + feet[s]) / 2 + f * 1e-3, feet[s], body.thigh, body.shin, f)
        for b, d0, d1 in ((up, sk.P0[low] - sk.P0[up], knee - a), (low, sk.P0[foot] - sk.P0[low], ankle - knee)):
            want[b] = mm.frame_from(d1, np.broadcast_to(l, d1.shape)) @ mm.frame_from(d0, l).T @ sk.R0[b]
    rot, loc = sk.rest(N + 1)
    travel = np.outer(t * stride, f)
    R, P = sk.solve(rot, loc, want, {hips: pos + home + (0 if in_place else travel)})
    note = {"kind": "gait", "style": style, "loop": True, "in_place": in_place, "cycle": N, "leg": L, "speed": speed,
            "travel": [stride, 0.0], "signature": body.signature()}
    ground = _ground(note, body, N + 1)
    down = {}
    for s, shift in (("L", 0.0), ("R", 0.5)):
        p = (t + shift) % 1.0
        down[s] = [r for r in mm.runs((p >= 0.16 * st["duty"] - 1e-9) & (p <= st["duty"] + 1e-9))]
    note["contacts"] = {s: [[a + 1, b + 1] for a, b in v] for s, v in down.items()}
    act = _write(rig, sk, name, rot, loc, set(want), {hips}, note)
    return _summary(act, _note(act), armature=rig.name, style=style, cycle_frames=N, stride_m=round(stride, 3),
                    steps_per_minute=round(120 * fps / N, 1), planted_share=st["duty"],
                    slide_cm=_slide_cm(body, R, P, ground, down), note="play and repeat it with clip_use")


def _arm(body, want, s, swing, bend, chest, tuck):
    """Hang an arm from whatever rest pose it has, then swing it about the shoulders."""
    sk, f, l = body.skel, body.forward, body.left
    out = l if s == "L" else -l
    up, low, hand = (body.at.get(f"{r}.{s}") for r in ("upper_arm", "lower_arm", "hand"))
    hang = mm.unit(-mm.UP + 0.14 * out)
    aim = lambda a, b: (sk.P0[b] if b is not None else sk.tail[a]) - sk.P0[a]
    lead = mm.slerp(np.eye(3), chest, np.full(len(chest), 0.6))
    d = lead @ _turned(l, -swing) @ mm.align(aim(up, low), hang)
    want[up] = d @ sk.R0[up]
    if low is not None:
        inward = mm.unit(-mm.UP - (0.28 if tuck else 0.02) * out)
        d = lead @ _turned(l, -(swing + bend)) @ mm.align(aim(low, hand), inward)
        want[low] = d @ sk.R0[low]
        if hand is not None:
            want[hand] = d @ sk.R0[hand]
    if f"shoulder.{s}" in body.at:
        b = body.at[f"shoulder.{s}"]
        want[b] = (chest if body.spine else np.broadcast_to(np.eye(3), chest.shape)) @ sk.R0[b]


def _idle(args, rig, body, name, fps):
    """Standing: slow breathing and a weight shift, feet planted, loops."""
    N = int(round(_num(args, "seconds", 4.0, 1.0, 30.0) * fps))
    sk, f, l, u, L = body.skel, body.forward, body.left, mm.UP, body.leg
    t = np.arange(N + 1) / N
    sway, breath = np.sin(2 * np.pi * t), np.sin(2 * np.pi * t * max(1, round(N / fps / 4)) - 0.6)
    pelvis = _turned(f, 1.2 * sway) @ _turned(u, 1.5 * sway)
    chest = _turned(f, -0.8 * sway) @ _turned(l, 1.0 - 1.4 * breath)
    hips = body.at["hips"]
    want = {hips: pelvis @ sk.R0[hips]}
    for i, b in enumerate(body.spine):
        want[b] = mm.slerp(pelvis, chest, np.full(N + 1, (i + 1) / len(body.spine))) @ sk.R0[b]
    for r in ("neck", "head"):
        if r in body.at:
            want[body.at[r]] = _turned(u, 2.5 * np.sin(2 * np.pi * t + 1)) @ sk.R0[body.at[r]]
    for s in "LR":
        if f"upper_arm.{s}" in body.at:
            _arm(body, want, s, 2 + 1.5 * breath, np.full(N + 1, 14.0), chest, False)
    pos = sk.P0[hips] + np.outer(0.018 * L * sway, l) - (0.012 * L + 0.003 * L * (1 - breath))[:, None] * u
    for s in "LR":
        up, low, foot = (body.at[f"{r}.{s}"] for r in ("upper_leg", "lower_leg", "foot"))
        a = pos + np.einsum("fij,j->fi", pelvis, sk.P0[up] - sk.P0[hips])
        knee, ankle, _ = mm.two_bone(a, (a + sk.P0[foot]) / 2 + f * 1e-3, np.tile(sk.P0[foot], (N + 1, 1)), body.thigh, body.shin, f)
        for b, d0, d1 in ((up, sk.P0[low] - sk.P0[up], knee - a), (low, sk.P0[foot] - sk.P0[low], ankle - knee)):
            want[b] = mm.frame_from(d1, np.broadcast_to(l, d1.shape)) @ mm.frame_from(d0, l).T @ sk.R0[b]
        want[foot] = np.broadcast_to(sk.R0[foot], (N + 1, 3, 3))
    rot, loc = sk.rest(N + 1)
    R, P = sk.solve(rot, loc, want, {hips: pos})
    down = {s: [[0, N]] for s in "LR"}
    note = {"kind": "gait", "style": "idle", "loop": True, "in_place": True, "cycle": N, "leg": L, "speed": 0.0, "travel": [0.0, 0.0],
            "signature": body.signature(), "contacts": {s: [[1, N + 1]] for s in "LR"}}
    act = _write(rig, sk, name, rot, loc, set(want), {hips}, note)
    return _summary(act, _note(act), armature=rig.name, style="idle", cycle_frames=N,
                    slide_cm=_slide_cm(body, R, P, np.zeros((N + 1, 3)), down), note="play and repeat it with clip_use")


# ------------------------------------------------------------- clip edits

def _heading(body, R):
    h = R[:, body.at["hips"]] @ body.skel.R0[body.at["hips"]].T @ body.forward
    h[:, 2] = 0
    return mm.unit(h, body.forward)


def _mirror(body, R, P):
    """Swap left and right through the plane down the middle of the body."""
    sk = body.skel
    pair = list(range(len(sk.names)))
    for r, b in body.at.items():
        if r[-2:] in (".L", ".R"):
            other = body.at.get(r[:-1] + ("R" if r[-1] == "L" else "L"))
            if other is not None:
                pair[b] = other
    for i, n in enumerate(sk.names):
        if pair[i] == i:
            pair[i] = sk.index.get(bpy.utils.flip_name(n), i)
    M = np.eye(3) - 2 * np.outer(body.left, body.left)
    delta = R @ np.swapaxes(sk.R0, -1, -2)
    want = {b: M @ delta[:, pair[b]] @ M @ sk.R0[b] for b in range(len(pair))}
    hips = body.at["hips"]
    pos = sk.P0[hips] + (P[:, hips] - sk.P0[hips]) @ M
    return want, {hips: pos}


def op_clip_edit(args):
    rig = _armature(_name(args, "armature"))
    act, _, bag = _clip_for(rig, _name(args, "clip"))
    body, note = Body(rig), _note(act)
    sk, hips = body.skel, body.at["hips"]
    if any(f.data_path in ("location", "rotation_euler", "rotation_quaternion") for f in bag.fcurves):
        raise OpError(f"{act.name} also moves the armature object; use clip_retarget first")
    a, b = _span(act)
    a, b = int(round(a)), int(round(b))
    trim = args.get("trim")
    if trim is not None:
        if (not isinstance(trim, list) or len(trim) != 2 or any(isinstance(x, bool) or not isinstance(x, int) for x in trim)
                or not a <= trim[0] < trim[1] <= b):
            raise OpError(f"trim must be [first, last] within {a} to {b}")
    rate = _num(args, "speed", 1.0, 0.1, 10)
    loop = args.get("loop")
    if loop is not None and loop not in ("auto", "blend"):
        raise OpError("loop must be auto (find the best cycle) or blend (use the whole range)")
    mirror, still = args.get("mirror", False) is True, args.get("in_place")
    if trim is None and rate == 1.0 and loop is None and not mirror and still is None:
        raise OpError("nothing to change: give trim, speed, mirror, loop or in_place")
    name = _clip_name(args, f"{act.name}Edit")
    fps = note.get("fps", _scene().render.fps / _scene().render.fps_base)
    lo, hi = trim or (a, b)
    F = int(math.floor((hi - lo) / rate + 1e-6)) + 1
    if not 3 <= F <= MAX_FRAMES:
        raise OpError(f"the result would be {F} frames; it must be 3 to {MAX_FRAMES}")
    rot, loc, R, P = _pose(rig, sk, bag, lo + np.arange(F) * rate)
    whole = lo == a and hi == b
    was_loop = bool(note.get("loop")) and whole
    P = P + _ground(note, body, b - a + 1)[-1] / max(b - a, 1) * (np.arange(F) * rate)[:, None, None].reshape(F, 1, 1) \
        if note.get("in_place") and note.get("travel") else P
    out = {}
    if mirror:
        want, pos = _mirror(body, R, P)
        rot, loc = sk.rest(F)
        R, P = sk.solve(rot, loc, want, pos)
    if loop:
        blend = _int(args, "blend", max(2, int(round(fps * 0.2))), 1, 240)
        if loop == "auto":
            least = _int(args, "min_frames", max(6, int(round(fps * 0.5))), 4, MAX_FRAMES)
            if F > 3000:
                raise OpError("loop auto searches at most 3000 frames; trim first")
            feat = mm.pose_features(P[:, sorted(set(body.at.values()))], sorted(set(body.at.values())).index(hips), _heading(body, R))
            hit = mm.find_loop(feat, least, max(least, F - 1 - blend))
            if hit is None:
                raise OpError(f"no loop of at least {least} frames fits; shorten min_frames or blend")
            first, last, off = hit
            last = min(last + blend, F - 1)
            out["found"] = {"from": lo + first * rate, "to": lo + (last - blend) * rate, "mismatch_cm": round(100 * off, 2)}
        else:
            first, last = 0, F - 1
        rot, loc, R, P = (x[first:last + 1] for x in (rot, loc, R, P))
        F = last - first + 1
        if F - blend < 3:
            raise OpError("blend is as long as the clip")
        seam = float(mm.rotation_angle(np.swapaxes(R[0], -1, -2) @ R[F - blend])[sorted(body.at.values())].max())
        out["seam_deg_before"] = round(seam, 1)
        rot, loc = _close(body, rot, loc, R, P, blend)
        R, P = sk.solve(rot, loc)
        F = len(rot)
        was_loop = True
    path = P[:, hips, :2]
    total = path[-1] - path[0]
    place = bool(note.get("in_place")) if still is None else bool(still)
    travel = [float(total @ body.forward[:2]), float(total @ body.left[:2])]
    if place:
        base = (np.arange(F) / (F - 1))[:, None] * total
        pos = P[:, hips].copy()
        pos[:, :2] -= base
        R, P = sk.solve(rot, loc, None, {hips: pos})
    else:
        R, P = sk.solve(rot, loc, None, {hips: P[:, hips].copy()})
    keyed, moved = _bones_of(sk, bag)
    if mirror:
        keyed |= set(body.at.values())
    new = {"kind": note.get("kind", "action"), "source": note.get("source", act.name), "style": note.get("style"), "loop": was_loop,
           "in_place": place, "cycle": F - 1, "travel": travel, "leg": body.leg, "signature": body.signature(),
           "speed": float(np.hypot(*travel) * fps / (F - 1))}
    ground = _ground(new, body, F)
    spans = _contacts(body, R, P, ground, fps)
    new["contacts"] = {s: [[x + 1, y + 1] for x, y in v] for s, v in spans.items()}
    clip = _write(rig, sk, name, rot, loc, keyed, moved | {hips}, new)
    return _summary(clip, _note(clip), from_clip=act.name, slide_cm=_slide_cm(body, R, P, ground, spans),
                    planted={s: len(v) for s, v in spans.items()}, **out)


def _close(body, rot, loc, R, P, blend):
    """Cross-fade the end of a clip into its start so the last frame is the first
    one again. The root keeps its average travel and heading stays as it was."""
    sk, hips, F = body.skel, body.at["hips"], len(rot)
    n = F - blend
    k = np.arange(blend) / blend
    w = mm.smooth(k)
    shift = P[n, hips] - P[0, hips]
    shift[2] = 0
    out_r, out_l = rot[:n].copy(), loc[:n].copy()
    pos = P[:n, hips].copy()
    out_r[:blend] = mm.slerp(rot[n:n + blend], rot[:blend], np.repeat(w[:, None], rot.shape[1], 1))
    out_l[:blend] = loc[n:n + blend] + (loc[:blend] - loc[n:n + blend]) * w[:, None, None]
    pos[:blend] = (P[n:n + blend, hips] - shift) * (1 - w)[:, None] + pos[:blend] * w[:, None]
    out_r = np.concatenate([out_r, out_r[:1]])
    out_l = np.concatenate([out_l, out_l[:1]])
    pos = np.concatenate([pos, pos[:1] + shift])
    sk.solve(out_r, out_l, None, {hips: pos})
    return out_r, out_l


# ------------------------------------------------------------- playing clips

def op_clip_use(args):
    rig = _armature(_name(args, "armature"))
    act, slot, _ = _clip_for(rig, _name(args, "clip"))
    note = _note(act)
    if not note:
        raise OpError(f"{act.name} is a plain action; place it with nla_strip, or run foot_lock or clip_edit on it to make a clip")
    body = Body(rig)
    if note.get("signature") and note["signature"] != body.signature():
        raise OpError(f"{act.name} was made for a rig with another rest pose or other proportions; use clip_retarget")
    start = _int(args, "start", _scene().frame_start, -100_000, 1_000_000)
    speed = _num(args, "speed", 1.0, 0.1, 10)
    fade = _int(args, "blend_in", 0, 0, 240)
    length = max(note.get("cycle", note["frames"] - 1), 1) / speed
    if "repeat" in args and "until" in args:
        raise OpError("give repeat or until, not both")
    repeat = _num(args, "repeat", 1.0, 0.1, 1000)
    if "until" in args:
        repeat = (_int(args, "until", 0, -100_000, 1_000_000) - start) / length
        if not 0 < repeat <= 1000:
            raise OpError("until must be after start, at most 1000 repeats later")
    if repeat != 1 and not note.get("loop"):
        raise OpError(f"{act.name} does not loop; make a loop with clip_edit first")
    if repeat != 1 and not note.get("in_place"):
        raise OpError(f"{act.name} moves its own hips forward and would jump back at every repeat; use clip_edit with in_place true")
    phase = _num(args, "phase", 0.0, 0.0, 1.0)
    if phase and not note.get("loop"):
        raise OpError("phase needs a looping clip")
    travel = args.get("travel", bool(note.get("in_place") and note.get("speed"))) is True
    if travel and not note.get("in_place"):
        raise OpError(f"{act.name} already carries its own travel; leave travel out")
    if travel and rig.parent is not None:
        raise OpError(f"{rig.name} has a parent; move the parent instead, or set travel to false")
    end = start + repeat * length
    lead = phase * length  # begin early so the cycle is already part way through at start
    ad = rig.animation_data or rig.animation_data_create()
    base = _name(args, "track", required=False) or "Motion"

    def place(track_name, action, sl, first, last, rep, scale):
        for t in ad.nla_tracks:
            if t.name == track_name and all(s.frame_end <= first + 1e-3 or s.frame_start >= last - 1e-3 for s in t.strips):
                track = t
                break
        else:
            track = ad.nla_tracks.new()
            track.name = track_name
        s = track.strips.new(action.name, int(math.floor(first)), action)
        s.action_slot = sl
        s.scale, s.repeat = scale, rep
        s.frame_start_ui = first
        s.extrapolation = "HOLD_FORWARD"
        return track, s
    if fade > repeat * length:
        raise OpError("blend_in is longer than the clip plays")
    if ad.action is not None and _note(ad.action):
        ad.action = None  # the clip now plays from the track instead
    track, strip = place(base, act, slot, start - lead, end, repeat + phase, 1 / speed)
    strip.use_auto_blend = False
    strip.blend_in = fade
    out = {"armature": rig.name, "clip": act.name, "track": track.name, "frames": [start, round(end, 2)],
           "repeats": round(repeat, 3), "phase": phase}
    if travel:
        k = body.leg / note["leg"]
        step = body.axes[:, :2] @ np.array(note["travel"]) * k * repeat
        here = np.array(_place_at(rig, start))
        move, mslot, bag = _new_action(f"{rig.name[:40]}Travel{start}", "OBJECT", rig.name)
        for i in range(3):
            _curve(bag, "location", i, "Object", np.array([start, end]), [here[i], here[i] + step[i]])
        track, s = place(f"{base}Travel", move, mslot, start, end, 1.0, 1.0)
        out.update(travel_m=round(float(np.linalg.norm(step)), 3), ends_at=[round(float(x), 3) for x in here + step])
    if _scene().frame_end < end:
        out["note"] = f"the scene ends at frame {_scene().frame_end}; extend it with set_timeline"
    return out


def _place_at(rig, frame):
    """Where the rig stands at a frame, following travel that is already laid out."""
    best = None
    for t in rig.animation_data.nla_tracks:
        for s in t.strips:
            if s.action and s.name.startswith(f"{rig.name[:40]}Travel") and s.frame_start < frame:
                if best is None or s.frame_start > best.frame_start:
                    best = s
    if best is None:
        return rig.location[:]
    _, bag = _bag(best.action)
    at = min(frame, best.frame_end) - best.frame_start + best.action_frame_start
    return [bag.fcurves.find("location", index=i).evaluate(at) for i in range(3)]


def op_motion_info(args):
    name = _name(args, "clip", required=False)
    if name is None:
        rows = []
        for act in bpy.data.actions:
            note = _note(act)
            if note:
                rows.append(_summary(act, note, kind=note.get("kind"), rig=note.get("signature")))
        return {"clips": rows[:200], "total": len(rows)}
    act, _, bag = _action(name)
    note = _note(act)
    if note:
        out = _summary(act, note, kind=note.get("kind"), contacts=note.get("contacts"), source=note.get("source"),
                       travel_m=note.get("travel"), rig=note.get("signature"))
    else:
        a, b = _span(act)
        out = {"clip": act.name, "frames": [a, b], "kind": "action"}
    rig_name = _name(args, "armature", required=False)
    if rig_name:
        rig = _armature(rig_name)
        _clip_for(rig, name)
        body = Body(rig)
        a, b = _span(act)
        frames = np.arange(int(round(a)), int(round(b)) + 1)
        _, _, R, P = _pose(rig, body.skel, bag, frames)
        ground = _ground(note, body, len(frames))
        fps = note.get("fps", _scene().render.fps / _scene().render.fps_base)
        spans = _contacts(body, R, P, ground, fps)
        low = min(float(body.ball(R, P, s)[:, 2].min() - body.ball0[s][2]) for s in "LR")
        out["measured"] = {"fits": not note.get("signature") or note["signature"] == body.signature(),
                           "planted": {s: [[x + 1, y + 1] for x, y in v][:100] for s, v in spans.items()},
                           "slide_cm": _slide_cm(body, R, P, ground, spans),
                           "lowest_foot_cm": round(100 * low, 2)}
        if note.get("loop"):
            out["measured"]["seam_deg"] = round(float(mm.rotation_angle(np.swapaxes(R[0], -1, -2) @ R[-1]).max()), 3)
    return out


# ------------------------------------------------------------- a character to start from

def op_biped_new(args):
    name = _name(args)
    if name in bpy.data.objects:
        raise OpError(f"an object named {name} already exists")
    h = _num(args, "height", 1.75, 0.2, 20)
    build = _num(args, "build", 1.0, 0.5, 2.0)
    loc = _vec(args, "location", [0, 0, 0])
    heading = _num(args, "heading_deg", 0, -360, 360)
    body = args.get("body", True) is not False
    if body and f"{name}Body" in bpy.data.objects:
        raise OpError(f"an object named {name}Body already exists")
    face = body and args.get("face", True) is not False
    if face and f"{name}Head" in bpy.data.objects:
        raise OpError(f"an object named {name}Head already exists")
    from .ops_anim import op_armature_new
    bones, shapes = [], []

    def bone(n, a, b, parent, r=None):
        bones.append({"name": n, "head": [x * h for x in a], "tail": [x * h for x in b], "parent": parent})
        if r:
            shapes.append((n, np.array(a) * h, np.array(b) * h, np.array(r) * h * build))
    bone("hips", (0, 0, 0.53), (0, 0, 0.585), None, (0.095, 0.065))
    bone("spine", (0, 0, 0.585), (0, 0.003, 0.68), "hips", (0.085, 0.058))
    bone("chest", (0, 0.003, 0.68), (0, 0.006, 0.815), "spine", (0.105, 0.066))
    bone("neck", (0, 0.006, 0.825), (0, -0.002, 0.875), "chest", (0.029, 0.028))
    bone("head", (0, -0.002, 0.875), (0, -0.005, 1.0), "neck", None if face else (0.047, 0.056))
    for s, x in (("L", 1), ("R", -1)):
        bone(f"shoulder.{s}", (0.015 * x, 0, 0.805), (0.1 * x, 0.006, 0.815), "chest", (0.034, 0.034))
        bone(f"upper_arm.{s}", (0.105 * x, 0.006, 0.812), (0.265 * x, 0.012, 0.812), f"shoulder.{s}", (0.03, 0.03))
        bone(f"lower_arm.{s}", (0.265 * x, 0.012, 0.812), (0.415 * x, 0.004, 0.812), f"upper_arm.{s}", (0.024, 0.024))
        bone(f"hand.{s}", (0.415 * x, 0.004, 0.812), (0.51 * x, 0.0, 0.81), f"lower_arm.{s}", (0.026, 0.013))
        bone(f"upper_leg.{s}", (0.055 * x, 0, 0.525), (0.055 * x, -0.006, 0.285), "hips", (0.048, 0.05))
        bone(f"lower_leg.{s}", (0.055 * x, -0.006, 0.285), (0.055 * x, 0.008, 0.045), f"upper_leg.{s}", (0.034, 0.036))
        bone(f"foot.{s}", (0.055 * x, 0.008, 0.045), (0.058 * x, -0.075, 0.012), f"lower_leg.{s}")
        bone(f"toe.{s}", (0.058 * x, -0.075, 0.012), (0.06 * x, -0.112, 0.012), f"foot.{s}")
    made = op_armature_new({"name": name, "bones": bones, "location": loc})
    rig = bpy.data.objects[made["name"]]
    rig.rotation_euler = (0, 0, math.radians(heading))
    out = {"armature": rig.name, "bones": len(bones), "height_m": h}
    if body:
        verts, faces, groups = [], [], {}
        for n, a, b, r in shapes:
            _pill(verts, faces, groups, n, a, b, r)
        for s, x in (("L", 1), ("R", -1)):
            w = 0.026 * h * build
            _box(verts, faces, groups, f"foot.{s}", ((0.057 * x) * h - w, -0.075 * h, 0), ((0.057 * x) * h + w, 0.035 * h, 0.05 * h), 0.5)
            _box(verts, faces, groups, f"toe.{s}", ((0.057 * x) * h - w, -0.115 * h, 0), ((0.057 * x) * h + w, -0.075 * h, 0.026 * h), 1.0)
        from .ops_face import build_head, paint
        me = bpy.data.meshes.new(f"{name}Body")
        me.from_pydata([tuple(v) for v in verts], [], faces)
        looks = [("Skin", (0.62, 0.37, 0.25, 1), ("neck", "head", "hand")), ("Top", (0.07, 0.2, 0.36, 1), ("chest", "spine", "shoulder", "upper_arm", "lower_arm")),
                 ("Bottom", (0.06, 0.06, 0.08, 1), ("hips", "upper_leg", "lower_leg")), ("Shoes", (0.5, 0.48, 0.44, 1), ("foot", "toe"))]
        part = np.zeros(len(verts), np.int32)
        for i, (label, color, parts) in enumerate(looks):
            me.materials.append(paint(f"{name}{label}", color))
            for n, idx in groups.items():
                if n.split(".")[0] in parts:
                    part[idx] = i
        me.polygons.foreach_set("material_index", [int(part[f[0]]) for f in faces])
        me.shade_smooth()
        ob = bpy.data.objects.new(f"{name}Body", me)
        _scene().collection.objects.link(ob)
        for n, idx in groups.items():
            ob.vertex_groups.new(name=n).add(idx, 1.0, "REPLACE")
        ob.parent = rig
        ob.modifiers.new("Armature", "ARMATURE").object = rig
        out["mesh"] = ob.name
        if face:
            head = build_head(f"{name}Head", h, build, me.materials[0])
            head.vertex_groups.new(name="head").add(range(len(head.data.vertices)), 1.0, "REPLACE")
            head.parent = rig
            head.modifiers.new("Armature", "ARMATURE").object = rig
            out["face"] = head.name
    bpy.context.view_layer.update()
    return out


def _pill(verts, faces, groups, name, a, b, r, around=14, along=7):
    """A capsule-like blob from a to b with an oval cross-section."""
    d = b - a
    n = np.linalg.norm(d)
    y = d / n
    x = mm.unit(np.cross(y, [0, 1.0, 0]) if abs(y[1]) < 0.9 else np.cross(y, [0, 0, 1.0]))
    z = np.cross(x, y)
    base, cap = len(verts), min(r) * 0.75
    rings = 2 * along
    for i in range(rings + 1):
        t = i / rings
        ang = math.pi * t
        k = math.sin(ang) ** 0.55 if 0 < t < 1 else 0.02
        s = -cap + (n + 2 * cap) * (0.5 - 0.5 * math.cos(ang))
        for j in range(around):
            q = 2 * math.pi * j / around
            verts.append(a + y * s + x * r[0] * k * math.cos(q) + z * r[1] * k * math.sin(q))
    for i in range(rings):
        for j in range(around):
            p, q = base + i * around + j, base + i * around + (j + 1) % around
            faces.append((p, p + around, q + around, q))
    faces.append(tuple(base + j for j in range(around)))
    faces.append(tuple(base + rings * around + j for j in reversed(range(around))))
    groups.setdefault(name, []).extend(range(base, len(verts)))


def _box(verts, faces, groups, name, lo, hi, front):
    base = len(verts)
    for x in (lo[0], hi[0]):
        for y in (lo[1], hi[1]):
            top = lo[2] + (hi[2] - lo[2]) * (front if y == lo[1] else 1)
            verts.extend([np.array([x, y, lo[2]]), np.array([x, y, top])])
    for f in ((0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)):
        faces.append(tuple(base + i for i in f))
    groups.setdefault(name, []).extend(range(base, len(verts)))


OPS = {
    "biped_new": op_biped_new,
    "rig_map": op_rig_map,
    "motion_import": op_motion_import,
    "clip_retarget": op_clip_retarget,
    "gait_cycle": op_gait_cycle,
    "foot_lock": op_foot_lock,
    "clip_edit": op_clip_edit,
    "clip_use": op_clip_use,
    "motion_info": op_motion_info,
}
