"""Camera shots for a film: each shot has its own camera on a smooth path of its own, or one that
rides along with something that moves, looks at one or more moving things, and cuts in on time."""

import bpy
import numpy as np
from mathutils import Vector

from . import dragon_motion as dm
from .ops import OpError, _int, _name, _num, _obj, _scene, _vec
from .ops_dragon import _key

PAD = 12     # frames kept before and after each cut, for motion blur and a later trim


class _Places:
    """Where the followed things are, frame by frame. Read once for all shots."""

    def __init__(self, scene, first, count, fps):
        self.scene, self.first, self.count, self.fps, self.at = scene, first, count, fps, {}

    def want(self, spec):
        o = _obj(spec.get("object"))
        bone = spec.get("bone") or ""
        if bone and (o.type != "ARMATURE" or bone not in o.pose.bones):
            raise OpError(f"{o.name} has no bone named {bone}")
        self.at.setdefault((o.name, bone), np.zeros((self.count, 3)))

    def read(self):
        if not self.at:
            return
        scene, now = self.scene, self.scene.frame_current
        seen = {n for n, _ in self.at}
        # skins and scenery are not needed to know where a bone is
        heavy = [o for o in scene.objects if o.type in {"MESH", "CURVES", "VOLUME"} and not o.hide_viewport and o.name not in seen]
        try:
            for o in heavy:
                o.hide_viewport = True
            for i in range(self.count):
                scene.frame_set(self.first + i)
                for (n, bone), out in self.at.items():
                    o = bpy.data.objects[n]
                    out[i] = o.matrix_world @ o.pose.bones[bone].head if bone else o.matrix_world.translation
        finally:
            for o in heavy:
                o.hide_viewport = False
            scene.frame_set(now)

    def get(self, spec, soft):
        p = self.at[(spec["object"], spec.get("bone") or "")]
        return dm.blur(p, soft, self.fps) if soft > 0 else p


def _through(t, keys, what):
    if not keys:
        raise OpError(f"{what} needs at least one point: {{t, at}}")
    keys = sorted(keys, key=lambda k: k["t"])
    tk, pk = [float(k["t"]) for k in keys], [_vec(k, "at", None) for k in keys]
    if len(keys) == 1:
        return np.tile(np.asarray(pk[0], float), (len(t), 1))
    if min(np.diff(tk)) < 1e-3:
        raise OpError(f"{what} has two points at the same time")
    return dm.spline(np.clip(t, tk[0], tk[-1]), tk, np.array(pk, float))


def _eye(shot, t, places):
    path = _through(t, shot.get("path"), f"the path of {shot['name']}")
    ride = shot.get("ride")
    if not ride:
        return path
    base = places.get(ride, _num(ride, "soft", .5, 0, 10))
    if ride.get("toward"):  # x is its left, -y is ahead, z is up
        tail = places.get({"object": ride["object"], "bone": ride["toward"]}, .8)
        way = places.get(ride, .8) - tail
        a = np.unwrap(np.arctan2(way[:, 0], -way[:, 1]))
        c, s = np.cos(a), np.sin(a)
        path = np.stack([path[:, 0] * c - path[:, 1] * s, path[:, 0] * s + path[:, 1] * c, path[:, 2]], 1)
    return base + path


def _aim(shot, t, places):
    def one(k):
        total, weight = np.zeros((len(t), 3)), 0.0
        for q in k["at"]:
            w = _num(q, "share", 1.0, 0, 1000)
            p = np.asarray(_vec(q, "offset", (0, 0, 0)), float)
            p = places.get(q, _num(q, "soft", .4, 0, 10)) + p if q.get("object") else np.tile(np.asarray(_vec(q, "point", None), float), (len(t), 1)) + p
            total += w * p; weight += w
        if weight <= 0:
            raise OpError(f"{shot['name']} looks at nothing; give shares above 0")
        return total / weight
    look = shot.get("look")
    if not look:
        raise OpError(f"{shot['name']} needs look: what it looks at")
    return dm.track(t, [(float(k.get("t", 0)), _num(k, "take", 1.0, 0, 600), k) for k in look], one)


def op_camera_shots(args):
    scene = _scene()
    fps = scene.render.fps / scene.render.fps_base
    start = _int(args, "frame_start", scene.frame_start, -100000, 1000000)
    shots = args.get("shots") or []
    if not shots:
        raise OpError("give at least one shot")
    names = [_name(s, "name") for s in shots]
    if len(set(names)) < len(names):
        raise OpError("each shot needs its own name")
    replace = bool(args.get("replace"))
    for n in names:
        o = bpy.data.objects.get(n)
        if o and not (replace and o.type == "CAMERA" and o.get("bgmcp_shot")):
            raise OpError(f"an object named {n} already exists" + ("" if replace else "; replace changes a shot made here before"))
    cuts = [(_num(s, "from_t", 0, 0, 36000), _num(s, "to_t", None, 0, 36000)) for s in shots]
    for n, (a, b) in zip(names, cuts):
        if b - a < 1 / fps:
            raise OpError(f"{n} ends before it starts")
    first = min(a for a, _ in cuts); last = max(b for _, b in cuts)
    lead = 3.0                                             # room for the soft averages
    f0 = int(round(first * fps)) - int(lead * fps)
    count = int(round(last * fps)) + int(lead * fps) - f0 + 1
    t = (np.arange(count) + f0) / fps
    places = _Places(scene, start + f0, count, fps)
    for s in shots:
        if s.get("ride"):
            places.want(s["ride"])
            if s["ride"].get("toward"):
                places.want({"object": s["ride"]["object"], "bone": s["ride"]["toward"]})
        for k in s.get("look") or []:
            for q in k["at"]:
                if q.get("object"):
                    places.want(q)
    places.read()
    group = args.get("collection") or "Cameras"
    col = bpy.data.collections.get(group)
    if col is None:
        col = bpy.data.collections.new(group); scene.collection.children.link(col)
    made = []
    for s, n, (a, b) in zip(shots, names, cuts):
        eye, look = _eye(s, t, places), _aim(s, t, places)
        if s.get("hold_from") is not None:                 # the camera stops turning; what it saw goes on
            i = int(np.clip(round(float(s["hold_from"]) * fps) - f0, 0, count - 1))
            look[i:] = look[i] - eye[i] + eye[i:]
        far = np.linalg.norm(look - eye, axis=1)
        for q in s.get("shake") or []:
            u = np.clip((t - float(q["from_t"])) / max(float(q["to_t"]) - float(q["from_t"]), 1e-3), 0, 1) ** 2 * _num(q, "size", 1.0, 0, 100)
            w = np.stack([np.sin(t * 37) + .6 * np.sin(t * 61 + 1), np.sin(t * 43 + 2) + .6 * np.sin(t * 71), np.sin(t * 31 + 1)], 1) * u[:, None]
            eye = eye + .25 * w; look = look + .006 * w * far[:, None]
        o = bpy.data.objects.get(n)
        if o is None:
            o = bpy.data.objects.new(n, bpy.data.cameras.new(n)); col.objects.link(o)
        o["bgmcp_shot"] = True
        cam = o.data
        cam.lens = _num(s, "lens", 35, 1, 1000)
        cam.clip_start, cam.clip_end = _num(s, "nearest", .05, 1e-4, 100), _num(s, "farthest", 20000, 1, 1e7)
        o.rotation_mode = "QUATERNION"
        i0 = max(0, int(round(a * fps)) - f0 - PAD); i1 = min(count, int(round(b * fps)) - f0 + PAD)
        if float(np.linalg.norm(look - eye, axis=1)[i0:i1].min()) < 1e-4:
            raise OpError(f"{n} looks at the place it stands on")
        turn = []
        for i in range(i0, i1):
            q = Vector(look[i] - eye[i]).to_track_quat("-Z", "Y")
            if turn and q.dot(turn[-1]) < 0:
                q.negate()
            turn.append(q)
        R = np.array([q[:] for q in turn])
        _key(o, f"{n} Move", {**{("location", j): eye[i0:i1, j] for j in range(3)}, **{("rotation_quaternion", j): R[:, j] for j in range(4)}},
             np.arange(i0, i1) + f0 + start)
        cut = start + int(round(a * fps))
        for m in [m for m in scene.timeline_markers if m.camera == o or (m.frame == cut and m.camera)]:
            scene.timeline_markers.remove(m)
        m = scene.timeline_markers.new(n, frame=cut); m.camera = o
        step = np.degrees([2 * np.arccos(min(1, abs(p.dot(q)))) for p, q in zip(turn, turn[1:])])
        made.append({"camera": n, "frames": [cut, start + int(round(b * fps)) - 1], "fastest_turn_deg_s": round(float(step.max() * fps), 1),
                     "fastest_move_m_s": round(float(np.linalg.norm(np.diff(eye[i0:i1], axis=0), axis=1).max() * fps), 1)})
    end = start + int(round(last * fps)) - 1
    if scene.frame_end < end:
        scene.frame_end = end
    ordered = sorted((m for m in scene.timeline_markers if m.camera), key=lambda m: m.frame)
    now = [m for m in ordered if m.frame <= scene.frame_current]
    if ordered:
        scene.camera = (now or ordered)[-1 if now else 0].camera
    return {"shots": made, "frame_end": scene.frame_end}


OPS = {"camera_shots": op_camera_shots}
