"""Where a character looks: eyes that jump first, a head that follows, blinks,
and a face that is never quite still.

Works on top of whatever the body is doing. The head and eyes get their own NLA
track, so a walk keeps playing underneath. Numbers come from measurements:
  eye jumps    21 ms + 2.2 ms per degree, about 300 deg/s at 10 degrees (the
               "main sequence" of saccades)
  head         adds little below about 20 degrees, starts 25 to 40 ms after the
               eyes, and leaves them within 35 degrees of straight ahead
               (PMC2605952)
  blinks       about 17 a minute at rest, 26 in talk, 4 to 5 while reading
               (PMC8500445), and most large shifts of gaze come with one
Same rules as ops.py: bounded arguments, no eval or exec.
"""

import json
import math
import re

import bpy
import numpy as np

from . import motion_human as mh
from . import motion_math as mm
from .ops import OpError, _int, _name, _num, _obj, _scene, _vec
from .ops_anim import _armature
from .ops_face import _face, _find, _put
from .ops_motion import CLIP_KEY, SETTINGS, _curve, _free, _new_action, _note, _roles, _turns

TRACK = "Look"
REACH = 105.0  # how far round people look without turning the body, in degrees
EYE_MOST, HEAD_YAW, HEAD_UP, HEAD_DOWN = 35.0, 70.0, 45.0, 50.0  # degrees


def _eyes(rig):
    """The two eye bones, by name."""
    out = {}
    for b in rig.data.bones:
        words = [w for w in re.split(r"[^a-z]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", b.name).lower()) if w]
        words = [w for w in words if w not in ("mixamorig", "def", "org", "bone", "j", "bip", "cc", "base")]
        text = "".join(words)
        for side, names in (("L", ("eyel", "leye", "eyeleft", "lefteye")), ("R", ("eyer", "reye", "eyeright", "righteye"))):
            if text in names:
                out.setdefault(side, b.name)
    return out if len(out) == 2 else {}


def _head_mesh(rig):
    """The mesh on this rig that has face controls."""
    best = None
    for o in rig.children_recursive:
        if o.type == "MESH" and o.data.shape_keys and (best is None or len(_find(o)) > len(_find(best))):
            best = o
    return best if best is not None and _find(best) else None


def _targets(args, start):
    rows = args.get("targets")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 500:
        raise OpError("targets must list 1 to 500 places to look, each with a frame and at, object or ahead")
    out = []
    for i, r in enumerate(rows):
        if not isinstance(r, dict) or set(r) - {"frame", "at", "object", "bone", "ahead", "head"}:
            raise OpError(f"targets[{i}] takes frame, at, object, bone, ahead and head")
        kinds = [k for k in ("at", "object", "ahead") if r.get(k) not in (None, False)]
        if len(kinds) != 1:
            raise OpError(f"targets[{i}] needs exactly one of at, object or ahead")
        frame = _int(r, "frame", start if i == 0 else None, -100_000, 1_000_000)
        what = ("ahead", None)
        if kinds[0] == "at":
            what = ("at", np.array(_vec(r, "at", None)))
        elif kinds[0] == "object":
            o = _obj(_name(r, "object"))
            bone = _name(r, "bone", required=False)
            if bone and (o.type != "ARMATURE" or bone not in o.pose.bones):
                raise OpError(f"{o.name} has no bone {bone!r}")
            what = ("object", (o, bone))
        out.append((frame, what, _num(r, "head", 1.0, 0, 1)))
    if any(b[0] <= a[0] for a, b in zip(out, out[1:])):
        raise OpError("target frames must go up")
    return out


def _angles(d, front, side):
    """Direction to yaw (to the character's left) and pitch (up), in degrees."""
    flat = np.hypot(d @ front, d @ side)
    return np.stack([np.degrees(np.arctan2(d @ side, d @ front)), np.degrees(np.arctan2(d[..., 2], flat))], -1)


def _beyond(x, free, share):
    return np.sign(x) * np.maximum(np.abs(x) - free, 0) * share


def _follow(goal, dt, start, quick=11.0):
    """A head on a neck: it speeds up and slows down smoothly toward a goal, without overshoot."""
    x, v, out = start.copy(), np.zeros_like(start), np.empty_like(goal)
    decay = math.exp(-quick * dt)
    for i, g in enumerate(goal):
        e = x - g
        c = v + quick * e
        x, v = g + (e + c * dt) * decay, (v - quick * c * dt) * decay
        out[i] = x
    return out


def _blinks(t, moves, per_minute, rng):
    """Eyelids over time: quick shut, slower open."""
    at = []
    if per_minute > 0:
        mean, now = 60 / per_minute, t[0] + rng.uniform(0.2, 0.9) * 60 / per_minute
        while now < t[-1]:
            at.append(now)
            now += max(rng.gamma(2.5, mean / 2.5), 0.45)
        for when, size in moves:  # a large shift of gaze usually brings a blink, in place of the next one
            if size > 25 and rng.uniform() < min((size - 15) / 30, 0.95):
                at = [b for b in at if abs(b - when) > 0.8] + [when]
    shut = np.zeros(len(t))
    for b in at:
        u = t - b
        shut = np.maximum(shut, np.where(u < 0.09, mm.smooth(u / 0.08), 1 - mm.smooth((u - 0.11) / 0.18)))
    return shut, sorted(at)


def _drift(t, rng, slow):
    """Slow, never repeating wander between about -1 and 1."""
    return sum(math.sqrt(1 / k) * np.sin(2 * np.pi * (t * k / slow + rng.uniform())) for k in (1, 1.7, 2.9)) / 1.7


def op_look_at(args):
    rig = _armature(_name(args, "armature"))
    roles = _roles(rig, ("head",))
    pb = rig.pose.bones
    head, neck = roles["head"], roles.get("neck")
    eyes = _eyes(rig)
    mesh = _name(args, "face", required=False)
    mesh = _face(mesh) if mesh else _head_mesh(rig)
    keys = _find(mesh) if mesh else {}
    looks = all(f"look_{k}" in keys for k in ("left", "right", "up", "down"))
    scene = _scene()
    start = _int(args, "start", scene.frame_start, -100_000, 1_000_000)
    end = _int(args, "end", scene.frame_end, -100_000, 1_000_000)
    if not 2 <= end - start <= 20_000:
        raise OpError("end must be 2 to 20000 frames after start")
    targets = _targets(args, start)
    if targets[0][0] > end or targets[-1][0] < start:
        raise OpError(f"no target falls between frames {start} and {end}")
    life = _num(args, "liveliness", 1.0, 0, 2)
    rate = _num(args, "blinks_per_minute", 17.0, 0, 60)
    rng = np.random.default_rng(_int(args, "seed", 1, 0, 1_000_000))
    fps = scene.render.fps / scene.render.fps_base

    knobs = rig.pose.bones.get(SETTINGS)
    if knobs is not None and knobs.get("controls"):
        raise OpError(f"{rig.name} is moved by its control rig, which would hide this. Key its look control with control_keys, or turn the controls into a clip with rig_transfer first.")

    # the body as it moves without this layer
    ad = rig.animation_data or rig.animation_data_create()
    if ad.action is not None:  # an action on the bones themselves would hide the new track
        act, slot = ad.action, ad.action_slot
        ad.action = None
        tr = ad.nla_tracks.new()
        tr.name = "Motion"
        strip = tr.strips.new(act.name, int(act.frame_range[0]), act)
        strip.action_slot, strip.use_auto_blend = slot, False
        strip.extrapolation = "HOLD"
    for tr in [t for t in ad.nla_tracks if t.name == TRACK]:
        for s in [s for s in tr.strips if s.action and _note(s.action).get("kind") == "look" and s.frame_start < end and s.frame_end > start]:
            tr.strips.remove(s)
        if not tr.strips:
            ad.nla_tracks.remove(tr)
    chain = [head]
    while neck and chain[-1] != neck and pb[chain[-1]].parent:
        chain.append(pb[chain[-1]].parent.name)
    if neck and chain[-1] != neck:
        chain, neck = [head], None
    base = pb[chain[-1]].parent.name if pb[chain[-1]].parent else None
    names = [n for n in [base, *reversed(chain), *eyes.values()] if n]
    F = end - start + 1
    pose, at_world, world, goal_at = {n: np.empty((F, 3, 3)) for n in names}, np.empty((F, 3)), np.empty((F, 3, 3)), {}
    rest = {n: np.array(rig.data.bones[n].matrix_local.to_3x3()) for n in names}
    moving = {i: w[1] for i, (_, w, _) in enumerate(targets) if w[0] == "object"}
    for i in moving:
        goal_at[i] = np.empty((F, 3))
    middle = (np.mean([np.array(rig.data.bones[n].head_local) for n in eyes.values()], axis=0) if eyes
              else np.array(rig.data.bones[head].head_local) * 0.4 + np.array(rig.data.bones[head].tail_local) * 0.6)
    spot = rest[head].T @ (middle - np.array(rig.data.bones[head].head_local))
    here = scene.frame_current
    try:
        for f in range(F):
            scene.frame_set(start + f)
            ev = rig.evaluated_get(bpy.context.evaluated_depsgraph_get())
            m = ev.matrix_world.to_3x3().normalized()
            world[f] = np.array(m)
            for n in names:
                pose[n][f] = np.array(ev.pose.bones[n].matrix.to_3x3().normalized())
            p = np.array(ev.pose.bones[head].matrix.translation) + pose[head][f] @ spot
            at_world[f] = np.array(ev.matrix_world.to_3x3()) @ p + np.array(ev.matrix_world.translation)
            for i, (o, bone) in moving.items():
                oe = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
                goal_at[i][f] = (oe.matrix_world @ oe.pose.bones[bone].matrix).translation if bone else oe.matrix_world.translation
    finally:
        scene.frame_set(here)

    # everything below in the frame of the trunk: front, side and up in the world
    body_role = roles.get("upper_leg.L"), roles.get("upper_leg.R")
    if all(body_role):
        left = np.array(rig.data.bones[body_role[0]].head_local) - np.array(rig.data.bones[body_role[1]].head_local)
    else:
        left = np.array([1.0, 0, 0])
    left = mm.unit(left * [1, 1, 0])
    trunk = pose[base] @ rest[base].T if base else np.tile(np.eye(3), (F, 1, 1))
    side = world @ trunk @ left
    dt = 1 / fps
    side = mh.soften(side * [1, 1, 0], 0.12 / dt, False)
    side = mm.unit(side)
    front = np.cross(side, mm.UP)
    want = np.zeros((F, 2))
    lead, let_go = np.zeros(F, int), []
    for i, (frame, (kind, what), _) in enumerate(targets):
        a = max(frame - start, 0) if i else 0
        lead[a:] = i
        if kind == "ahead":
            want[a:] = 0
            continue
        spot_at = what if kind == "at" else goal_at[i]
        d = spot_at - at_world
        near = np.linalg.norm(d, axis=1)
        if near[a:].min() < 1e-4:
            raise OpError(f"targets[{i}] is inside the head")
        stop = min(targets[i + 1][0] - start, F) if i + 1 < len(targets) else F
        if a >= stop:
            continue
        turn = np.stack([_angles(d[f], front[f], side[f]) for f in range(F)])
        if abs(turn[a, 0]) > REACH:
            raise OpError(f"targets[{i}] is {abs(turn[a, 0]):.0f} degrees round from the chest at frame {start + a}; people reach about {REACH:.0f} without turning the body, so turn the character first")
        gone = np.flatnonzero(np.abs(turn[a:stop, 0]) > REACH)
        if len(gone):  # walked past it: the eyes let go and look ahead again
            turn[a + gone[0]:] = 0
            let_go.append(int(start + a + gone[0]))
        want[a:] = turn[a:]
    begins = targets[0][0] - start
    if begins > 0:
        want[:begins] = 0

    # head: takes over what lies beyond the comfortable range of the eyes, a moment later
    share = np.array([targets[i][2] for i in lead])[:, None]
    aim = np.stack([np.clip(_beyond(want[:, 0], 12, 0.88), -HEAD_YAW, HEAD_YAW), np.clip(_beyond(want[:, 1], 8, 0.65), -HEAD_DOWN, HEAD_UP)], -1) * share
    late = max(int(round(0.033 / dt)), 1)
    t = np.arange(F) * dt
    aim = np.concatenate([np.repeat(aim[:1], late, 0), aim])[:F]
    fine = 4
    turned = _follow(np.repeat(aim, fine, 0), dt / fine, aim[0])[fine - 1::fine]
    turned = turned + life * np.stack([0.9 * _drift(t, rng, 7.0), 0.7 * _drift(t, rng, 5.0)], -1)
    tilt = -0.10 * turned[:, 0] + life * 0.7 * _drift(t, rng, 9.0)

    # eyes: jump to a new target, then hold it while the head catches up
    gaze, moves = want.copy(), []
    jumps = [max(fr - start, 0) for fr, _, _ in targets[(0 if begins > 0 else 1):] if fr - start < F]
    jumps = sorted(set(jumps + [f - start for f in let_go]))
    for f in jumps:
        old = gaze[f - 1].copy() if f else want[0]
        size = float(np.linalg.norm(want[f] - old))
        span = 0.021 + 0.0022 * size
        k = np.arange(f, min(f + int(math.ceil(span / dt)) + 1, F))
        u = np.clip((k - f + 0.5) * dt / span, 0, 1)
        gaze[k] = old + (want[k] - old) * mm.smooth(u)[:, None]
        moves.append((f * dt, size))
    if life > 0:  # small jumps while a look is held
        tick = 0.0
        while tick < t[-1]:
            tick += rng.uniform(0.35, 1.3)
            k = int(tick / dt)
            if k < F:
                stop = min([j for j in jumps if j > k] + [F])
                if not any(j <= k < j + 0.3 / dt for j in jumps):
                    gaze[k:stop] += rng.normal(0, 0.45 * life, 2) - 0.6 * (gaze[k] - want[k])
    eye = gaze - turned
    size = np.linalg.norm(eye, axis=1)
    eye = eye * (np.minimum(size, EYE_MOST) / np.maximum(size, 1e-9))[:, None]
    miss = np.linalg.norm(gaze - turned - eye, axis=1)

    # the new head, neck and eye rotations, in armature space
    back = np.swapaxes(world, -1, -2)
    rot = lambda axis, deg: mm.axis_angle(axis, np.radians(deg))
    stance = np.stack([front, side, np.broadcast_to(mm.UP, front.shape)], -1)  # rest frame to world
    still = np.stack([np.cross(left, mm.UP), left, mm.UP], -1)
    face = rot(mm.UP, turned[:, 0]) @ stance @ rot(np.array([0, 1.0, 0]), -turned[:, 1]) @ rot(np.array([1.0, 0, 0]), tilt) @ still.T
    edge = np.minimum(np.arange(F) + 1, F - np.arange(F)) * dt
    fade = np.where(np.arange(F) < F / 2, 1.0 if start <= scene.frame_start else mm.smooth(edge / 0.3), 1.0 if end >= scene.frame_end else mm.smooth(edge / 0.3))
    new = {}
    head_goal = back @ face @ rest[head]
    new[head] = mm.slerp(pose[head], head_goal, fade)
    if neck:
        delta = new[head] @ np.swapaxes(pose[head], -1, -2)
        half = mm.slerp(np.tile(np.eye(3), (F, 1, 1)), delta, np.full(F, 0.45))
        for n in chain[1:]:
            new[n] = half @ pose[n]
    for n in eyes.values():
        g = turned + eye
        line = rot(mm.UP, g[:, 0]) @ stance @ rot(np.array([0, 1.0, 0]), -g[:, 1]) @ still.T
        new[n] = mm.slerp(new[head] @ rest[head].T @ rest[n], back @ line @ rest[n], fade)
    whole = {**pose, **new}

    act_name = _free(_name(args, "name")) if args.get("name") else None
    if act_name is None:
        stem, k = f"{rig.name[:50]}Look", 1
        while (stem if k == 1 else f"{stem}.{k}") in bpy.data.actions:
            k += 1
        act_name = stem if k == 1 else f"{stem}.{k}"
    act, slot, bag = _new_action(act_name, "OBJECT", rig.name)
    frames = np.arange(1, F + 1)
    for n in new:
        parent = pb[n].parent
        local = rest[n] if parent is None else np.array((parent.bone.matrix_local.inverted() @ pb[n].bone.matrix_local).to_3x3())
        up = whole[parent.name] if parent and parent.name in whole else None
        if parent and up is None:
            raise OpError(f"{n} hangs from {parent.name}, which is not part of the head; use rig_map")
        basis = local.T @ np.swapaxes(up, -1, -2) @ whole[n] if parent else local.T @ whole[n]
        values, kind = _turns(pb[n].rotation_mode, basis)
        for i in range(values.shape[1]):
            _curve(bag, f'pose.bones["{bpy.utils.escape_identifier(n)}"].{kind}', i, n, frames, values[:, i])
    act[CLIP_KEY] = json.dumps({"version": 1, "kind": "look", "fps": fps, "frames": F})
    act.use_fake_user = True
    tr = ad.nla_tracks.new()
    tr.name = TRACK
    strip = tr.strips.new(act.name, start, act)
    strip.action_slot, strip.use_auto_blend, strip.extrapolation = slot, False, "NOTHING"

    # lids, blinks, and small movements of the face
    out_keys, blinks = [], []
    if keys:
        shut, blinks = _blinks(t, moves, rate, rng)
        up = eye[:, 1]
        sk = mesh.data.shape_keys
        driven = {d.data_path for d in sk.animation_data.drivers} if sk.animation_data else set()
        driven = {c for c, ns in keys.items() if any(f'key_blocks["{n}"].value' in driven for n in ns)}
        lids = {} if any(c.startswith(("blink", "eye_wide")) for c in driven) else {"down": np.clip(-up / 60, 0, 0.55), "up": np.clip(up / 45, 0, 0.6)}
        tracks = {}
        for s in "LR":
            low = lids.get("down", 0)
            tracks[f"blink.{s}"] = low + (1 - low) * shut
            if lids:
                tracks[f"eye_wide.{s}"] = lids["up"] * (1 - shut)
        if looks and not eyes:
            tracks.update(look_left=np.clip(eye[:, 0] / 30, 0, 1), look_right=np.clip(-eye[:, 0] / 30, 0, 1),
                          look_up=np.clip(eye[:, 1] / 25, 0, 1), look_down=np.clip(-eye[:, 1] / 30, 0, 1))
        if life > 0 and args.get("face_motion", True) is not False:
            tracks["brow_up"] = np.clip(0.05 * life * (1 + _drift(t, rng, 4.3)) + np.clip(want[:, 1] / 120, 0, 0.25), 0, 1)
            tracks["smile"] = np.clip(0.05 * life * (1 + _drift(t, rng, 6.1)), 0, 1)
            tracks["lips_press"] = np.clip(0.10 * life * (_drift(t, rng, 3.7) - 0.45), 0, 1)
        tracks = {c: v for c, v in tracks.items() if c in keys and c not in driven}
        if tracks:
            _, _, out_keys = _put(mesh, tracks, np.arange(start, end + 1), None, over=(start, end))
    out = {"armature": rig.name, "clip": act.name, "track": TRACK, "frames": [start, end], "targets": len(targets), "eyes": "bones" if eyes else "face keys" if looks else "none",
           "bones": list(new), "face": mesh.name if mesh else None, "face_keys": out_keys, "blinks": len(blinks) if keys else 0,
           "largest_turn_deg": round(float(np.abs(want[:, 0]).max()), 1), "off_target_deg": round(float(np.median(miss)), 2)}
    if let_go:
        out["let_go_at"] = let_go
    if not eyes and not looks:
        out["note"] = "no eye bones or look controls were found, so the head alone follows; name eye bones eye.L and eye.R or map look_left, look_right, look_up and look_down with face_setup"
    return out


OPS = {"look_at": op_look_at}
