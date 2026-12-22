"""Crowds as fixed operations: people, herds and flocks that avoid each other.

crowd_cast bakes the clips of a few characters into pose meshes. crowd_new works
out every path in numpy (crowd_math.py) and stores it on a hidden mesh; Geometry
Nodes then shows one instance per agent from the scene frame. Nothing is
simulated at playback, so any frame renders alone, on any machine, the same way.
crowd_promote turns chosen agents into full rigs for close shots. Same rules as
ops.py: bounded arguments, checks before changes, no eval or exec.
"""

import json
import math

import bpy
import mathutils
import mathutils.kdtree
import numpy as np
from mathutils.bvhtree import BVHTree

from . import crowd_math as cm
from . import motion_math as mm
from .ops import OpError, _choice, _int, _name, _num, _obj, _scene, _vec, progress
from .ops_creature import KEY as CREATURE
from .ops_human import op_gait_cycle
from .ops_motion import Body, _assign, _bag, _bones_of, _clip_for, _clip_name, _note, _sample, _skeleton, _write

CAST, CROWD = "bgmcp_cast", "bgmcp_crowd"
MAX_AGENTS, MAX_ROWS, MAX_POSES, MAX_PROMOTE = 5000, 3_000_000, 20_000, 24
KINDS = ("walk", "herd", "flock")
# speed in m/s for a 0.9 m leg, and style
PACES = ((0, "idle"), (0.45, "walk"), (0.85, "walk"), (1.35, "walk"), (1.85, "walk"), (2.7, "run"), (3.8, "run"))


def _fps():
    return _scene().render.fps / _scene().render.fps_base


def _load(idb, key):
    try:
        got = json.loads(idb.get(key, ""))
        return got if isinstance(got, dict) else None
    except (TypeError, ValueError):
        return None


def _list(args, key, most, required=False):
    v = args.get(key)
    if v is None and not required:
        return []
    if not isinstance(v, list) or not (1 if required else 0) <= len(v) <= most:
        raise OpError(f"{key} must be a list of {'1' if required else '0'} to {most} entries")
    return v


# ------------------------------------------------------------- cast

def _facing(rig, body=None):
    """The way a rig looks in its own rest pose, in world axes."""
    made = _load(rig, CREATURE)
    if made:
        f = np.array(rig.matrix_world.to_quaternion() @ mathutils.Vector(made["forward"]))
    else:
        f = body.forward
    f[2] = 0
    return mm.unit(f)


def _parts(rig):
    return [o for o in rig.children_recursive if o.type == "MESH" and not o.hide_render and len(o.data.polygons)]


def _plan_member(i, m):
    if not isinstance(m, dict):
        raise OpError(f"members[{i}] must be an object")
    o = _obj(_name(m, "object"))
    if o.name not in _scene().objects:
        raise OpError(f"{o.name} is not in this scene")
    weight = _num(m, "weight", 1.0, 0.001, 1000)
    names = _list(m, "clips", 12)
    if o.type == "MESH":
        if names:
            raise OpError(f"members[{i}]: {o.name} is a mesh; clips need its armature as the object")
        if not o.data.polygons:
            raise OpError(f"{o.name} has no faces")
        return {"rig": o, "parts": [o], "weight": weight, "clips": [], "body": None}
    if o.type != "ARMATURE":
        raise OpError(f"members[{i}]: {o.name} must be an armature with a skinned mesh, or a mesh")
    parts = _parts(o)
    if not parts:
        raise OpError(f"{o.name} has no visible mesh parented to it")
    made = _load(o, CREATURE)
    body = None if made else Body(o)
    if not names:
        names = [a.name for a in bpy.data.actions if made and _note(a).get("kind") == "creature" and a.name.startswith(o.name) and _fits(o, a)]
    for n in names:
        act, _, _ = _clip_for(o, n)
        note = _note(act)
        if not note.get("loop") or not note.get("in_place"):
            raise OpError(f"{n} must be a loop that stays on the spot; make one with clip_edit (loop and in_place)")
        if body and note.get("signature") and note["signature"] != body.signature():
            raise OpError(f"{n} was made for a rig with another rest pose or other proportions; use clip_retarget")
    return {"rig": o, "parts": parts, "weight": weight, "clips": list(names), "body": body}


def _fits(rig, act):
    try:
        _clip_for(rig, act.name)
        return True
    except OpError:
        return False


def _auto_gaits(rig, body):
    """A ladder from standing to running, so each agent has a gait for its pace."""
    out, k = [], math.sqrt(body.leg / 0.9)
    for speed, style in PACES:
        try:
            made = op_gait_cycle({"armature": rig.name, "style": style, "name": _clip_name({}, f"{rig.name[:36]}Crowd{style.title()}{round(speed * 100)}"),
                                  **({"speed": round(speed * k, 3)} if speed else {})})
        except OpError:
            continue  # too fast or slow for these legs at this frame rate
        out.append(made["clip"])
    if len(out) < 2:
        raise OpError(f"could not make walks for {rig.name}; give clips")
    return out


class _Held:
    """Remember a rig's pose, action and tracks, and put them back."""

    def __init__(self, rig):
        self.rig = rig
        self.ad = rig.animation_data
        self.had = self.ad is not None
        self.act = (self.ad.action, self.ad.action_slot) if self.had else (None, None)
        self.mute = [(t, t.mute) for t in self.ad.nla_tracks] if self.had else []
        self.basis = [(b, b.matrix_basis.copy()) for b in rig.pose.bones]
        self.at = rig.matrix_basis.copy()
        for t, _ in self.mute:
            t.mute = True

    def back(self):
        ad = self.rig.animation_data
        if ad:
            ad.action = self.act[0]
            if self.act[0] is not None and self.act[1] is not None:
                ad.action_slot = self.act[1]
            for t, m in self.mute:
                t.mute = m
        for b, m in self.basis:
            b.matrix_basis = m
        self.rig.matrix_basis = self.at


def _snap(parts, rig, turn, floor):
    """Evaluated vertices in meters, seen from the rig: x is forward, z up from the floor."""
    deps = bpy.context.evaluated_depsgraph_get()
    base = rig.evaluated_get(deps).matrix_world
    quat, at = np.array(base.to_quaternion().to_matrix()), np.array(base.translation)
    spin = turn.T @ np.array(rig.matrix_world.to_quaternion().to_matrix()) @ quat.T
    out = []
    for o in parts:
        ev = o.evaluated_get(deps)
        me = ev.to_mesh()
        co = np.empty(len(me.vertices) * 3, np.float32)
        me.vertices.foreach_get("co", co)
        w = np.array(ev.matrix_world)
        out.append((co.reshape(-1, 3) @ w[:3, :3].T + w[:3, 3] - at) @ spin.T - [0, 0, floor])
        ev.to_mesh_clear()
    return np.concatenate(out), (spin, at, base)


def _shell(name, parts):
    """One mesh with the faces, materials, UVs and smoothing of all the parts."""
    deps = bpy.context.evaluated_depsgraph_get()
    verts, loops, sizes, mats, smooth, uvs, slots = 0, [], [], [], [], [], []
    for o in parts:
        ev = o.evaluated_get(deps)
        me = ev.to_mesh()
        n = len(me.polygons)
        a, b, c = np.empty(len(me.loops), np.int32), np.empty(n, np.int32), np.empty(n, np.int32)
        s, uv = np.empty(n, bool), np.zeros(2 * len(me.loops), np.float32)
        me.loops.foreach_get("vertex_index", a)
        me.polygons.foreach_get("loop_total", b)
        me.polygons.foreach_get("material_index", c)
        me.polygons.foreach_get("use_smooth", s)
        if me.uv_layers.active:
            me.uv_layers.active.uv.foreach_get("vector", uv)
        own = [x.material for x in o.material_slots] or [None]
        for m in own:
            if m not in slots:
                slots.append(m)
        mats.append(np.array([slots.index(m) for m in own])[np.clip(c, 0, len(own) - 1)])
        loops.append(a + verts), sizes.append(b), smooth.append(s), uvs.append(uv)
        verts += len(me.vertices)
        ev.to_mesh_clear()
    me = bpy.data.meshes.new(name)
    me.vertices.add(verts)
    loops, sizes = np.concatenate(loops), np.concatenate(sizes)
    me.loops.add(len(loops))
    me.loops.foreach_set("vertex_index", loops)
    me.polygons.add(len(sizes))
    me.polygons.foreach_set("loop_start", np.concatenate([[0], np.cumsum(sizes)[:-1]]).astype(np.int32))
    for m in slots:
        me.materials.append(m)
    me.polygons.foreach_set("material_index", np.concatenate(mats).astype(np.int32))
    me.polygons.foreach_set("use_smooth", np.concatenate(smooth))
    uvs = np.concatenate(uvs)
    if uvs.any():
        me.uv_layers.new(name="UVMap").uv.foreach_set("vector", uvs)
    me.update(calc_edges=True)
    return me


def _pieces(me):
    """Which connected piece of a mesh every vertex belongs to."""
    e = np.empty(2 * len(me.edges), np.int32)
    me.edges.foreach_get("vertices", e)
    a, b = e.reshape(-1, 2).T
    own = np.arange(len(me.vertices))
    while True:
        low = np.minimum(own[a], own[b])
        new = own.copy()
        np.minimum.at(new, own[a], low)
        np.minimum.at(new, own[b], low)
        new = new[new]
        if np.array_equal(new, own):
            return own
        own = new


def _faces(me):
    """Material and one vertex of every face."""
    mat, first, loops = np.empty(len(me.polygons), np.int32), np.empty(len(me.polygons), np.int32), np.empty(len(me.loops), np.int32)
    me.polygons.foreach_get("material_index", mat)
    me.polygons.foreach_get("loop_start", first)
    me.loops.foreach_get("vertex_index", loops)
    return mat, loops[first]


def _thin(me, co, most):
    """Collapse a shell to about `most` vertices. Every vertex that is left keeps
    following one original vertex of the same piece, so all poses share the lighter shape."""
    me.vertices.foreach_set("co", co.astype(np.float32).ravel())
    piece = _pieces(me)
    mat, at = _faces(me)
    kinds, tag = np.unique(np.stack([piece[at], mat], -1), axis=0, return_inverse=True)
    tagged = len(kinds) < 32767  # the thinning carries material numbers along: let them name the piece for a moment
    if tagged:
        me.polygons.foreach_set("material_index", tag.ravel().astype(np.int32))
    o = bpy.data.objects.new(me.name, me)
    _scene().collection.objects.link(o)
    try:
        d = o.modifiers.new("Thin", "DECIMATE")
        d.ratio = most / len(co)
        bpy.context.view_layer.update()
        new = bpy.data.meshes.new_from_object(o.evaluated_get(bpy.context.evaluated_depsgraph_get()))
    finally:
        bpy.data.objects.remove(o)
        bpy.data.meshes.remove(me)
    where, own = np.zeros(len(new.vertices), int), _pieces(new)
    if tagged:
        tag, at = _faces(new)
        new.polygons.foreach_set("material_index", kinds[tag, 1].astype(np.int32))
        where[own[at]] = kinds[tag, 0]
        where = where[own]
    else:
        piece = np.zeros(len(co), int)
    keep = np.zeros(len(new.vertices), int)
    for p in np.unique(where):
        rows = np.nonzero(piece == p)[0]
        tree = mathutils.kdtree.KDTree(len(rows))
        for i, v in zip(rows.tolist(), co[rows].tolist()):
            tree.insert(v, i)
        tree.balance()
        for i in np.nonzero(where == p)[0].tolist():
            keep[i] = tree.find(new.vertices[i].co)[1]
    return new, keep


def _planted(note, foot, frame):
    return any(a - 1e-6 <= frame <= b + 1e-6 for a, b in (note.get("contacts") or {}).get(foot, []))


def _feet(member):
    """Foot name to (bone, end of it that touches the ground)."""
    if member["body"]:
        b = member["body"]
        return {s: (b.roles[f"toe.{s}"], "head") if f"toe.{s}" in b.roles else (b.roles[f"foot.{s}"], "tail") for s in "LR"}
    made = _load(member["rig"], CREATURE) or {}
    return {k: (n, "tail") for k, n in made.get("feet", {}).items()}


def _match(A, B):
    """For every pose of clip A the nearest pose of clip B, judged by where the
    body is and where it is about to be; and the largest jump a vertex makes."""
    K = len(A)
    ahead = max(1, K // 12)
    fa, fb = (np.concatenate([X, np.roll(X, -ahead, 0)], 1).reshape(K, -1) for X in (A, B))
    d = (fa ** 2).sum(1)[:, None] + (fb ** 2).sum(1)[None] - 2 * fa @ fb.T
    to = np.argmin(d, 1)
    return to, np.linalg.norm(A - B[to], axis=-1).max(1)


def _mixes(clips, K, poses):
    """Which changes of gait to bake: between neighbours in speed, both ways.
    Standing blends into the slowest walk from 8 steps; moving gaits
    from 6, so that nobody waits long for a start or skips to one."""
    out = []
    order = [c for c in sorted(range(len(clips)), key=lambda c: clips[c]["speed"]) if clips[c]["drive"] == "travel" or clips[c]["speed"] == 0]
    X = {c: np.array(poses[c * K:c * K + K])[:, ::max(1, len(poses[0]) // 200)] for c in order}
    for a, b in zip(order, order[1:]):
        if clips[a]["speed"] == 0 and clips[b]["speed"] > 0:
            for m in range(8):
                j = int((m + 0.5) * K / 8)
                i = int(np.argmin(np.linalg.norm(X[a] - X[b][j], axis=-1).mean(1)))
                out.append([a, b, (i + 0.5) / K, (j + 0.5) / K, 0.0])
        elif clips[a]["speed"] > 0:
            for u, v in ((a, b), (b, a)):
                to, _ = _match(X[u], X[v])
                for m in range(6):
                    i = int((m + 0.5) * K / 6)
                    out.append([u, v, (i + 0.5) / K, (int(to[i]) + 0.5) / K, 0.45])
    return out


def _bake(member, K, index, coll, name, most):
    """Pose meshes for one member. Returns its record for the cast."""
    rig, parts, sc = member["rig"], member["parts"], _scene()
    body = member["body"]
    if rig.type == "MESH":
        face = np.array(rig.matrix_world.to_quaternion() @ mathutils.Vector((0, -1, 0)))
        face[2] = 0
        face = mm.unit(face) if np.linalg.norm(face) > 0.1 else np.array([0, -1.0, 0])
    else:
        face = _facing(rig, body)
    turn = np.stack([face, np.cross(mm.UP, face), mm.UP], -1)
    floor = body.floor if body else 0.0
    feet, poses, clips, mixes = _feet(member) if rig.type == "ARMATURE" else {}, [], [], []

    def shoot():
        co, (spin, at, base) = _snap(parts, rig, turn, floor)
        if poses and len(co) != len(poses[0]):
            raise OpError(f"{rig.name}: its mesh changes its vertex count while it moves (a decimate or remesh modifier?); apply that first")
        poses.append(co.astype(np.float32))
        if rig.type != "ARMATURE":
            return []
        ev = rig.evaluated_get(bpy.context.evaluated_depsgraph_get())
        return [(np.array(base @ getattr(ev.pose.bones[b], end)) - at) @ spin.T - [0, 0, floor] for b, end in feet.values()]
    shell, apart = _shell(f"{name}Shell", parts), None
    try:
        if not member["clips"]:
            if rig.type == "MESH":
                low = _snap(parts, rig, turn, 0)[0][:, 2].min()
                floor = float(low) if member.get("ground") else 0.0
            shoot()
        elif len(shell.vertices) > most:
            # thin it in its rest pose: with arms hanging down, a hand and the thigh beside it would get mixed up
            rig.animation_data_create().action = None
            for bone in rig.pose.bones:
                bone.matrix_basis.identity()
            bpy.context.view_layer.update()
            apart = _snap(parts, rig, turn, floor)[0]
        held = {}
        for c, n in enumerate(member["clips"]):
            act = bpy.data.actions[n]
            note, slot = _note(act), _bag(act)[0]
            _assign(rig, act, slot)
            cycle = note.get("cycle", note["frames"] - 1)
            k = body.leg / note.get("leg", body.leg) if body else 1.0
            where, down = [], []
            for i in range(K):
                frame = 1 + cycle * (i + 0.5) / K
                sc.frame_set(int(frame), subframe=frame - int(frame))
                where.append([[round(float(x), 4) for x in p] for p in shoot()])
                down.append([int(_planted(note, f, frame)) for f in feet])
                held[c, i] = [b.matrix_basis.copy() for b in rig.evaluated_get(bpy.context.evaluated_depsgraph_get()).pose.bones]
            clips.append({"clip": n, "style": note.get("style", ""), "speed": float(note.get("speed") or 0) * math.sqrt(k), "seconds": cycle / note.get("fps", _fps()),
                          "travel": float((note.get("travel") or [0])[0]) * k, "drive": note.get("drive", "travel" if note.get("speed") else "time"),
                          "cycle": cycle, "feet": where, "down": down})
            progress(f"{rig.name}: {c + 1} of {len(member['clips'])} clips baked")
        mixes = _mixes(clips, K, poses)
        if mixes:
            rig.animation_data.action = None
        for a, b, pa, pb, span in mixes:
            for step in range(cm.STEPS):
                t = (step + 0.5) / cm.STEPS
                x, y = (held[c, int((p + span * t) * K) % K] for c, p in ((a, pa), (b, pb)))
                for bone, u, v in zip(rig.pose.bones, x, y):
                    bone.matrix_basis = u.lerp(v, float(mm.smooth(t)))
                bpy.context.view_layer.update()
                shoot()
                # turning joints half way does not keep a sole on the floor: put the body as high as its two halves are
                low = [float(poses[c * K + int((p + span * t) * K) % K][:, 2].min()) for c, p in ((a, pa), (b, pb))]
                poses[-1][:, 2] += low[0] + (low[1] - low[0]) * float(mm.smooth(t)) - poses[-1][:, 2].min()
    except Exception:
        bpy.data.meshes.remove(shell)
        raise
    P = np.array(poses)
    if P.shape[1] > most:
        shell, keep = _thin(shell, P[0] if apart is None else apart, most)
        P = P[:, keep]
    mid = (P[..., :2].min((0, 1)) + P[..., :2].max((0, 1))) / 2 if clips else (P[0, :, :2].min(0) + P[0, :, :2].max(0)) / 2
    P[..., :2] -= mid
    for c in clips:
        c["feet"] = [[[round(float(p[0] - mid[0]), 4), round(float(p[1] - mid[1]), 4), p[2]] for p in f] for f in c["feet"]]
    for i, c in enumerate(clips):
        c["radius"] = float(np.linalg.norm(P[i * K:i * K + K, :, :2], axis=-1).max())
    first = index
    for i, co in enumerate(P):
        me = shell.copy() if i else shell
        me.name = f"{name}.{first + i:05d}"
        me.vertices.foreach_set("co", co.ravel())
        me.update()
        coll.objects.link(bpy.data.objects.new(me.name, me))
    return {"object": rig.name, "armature": rig.type == "ARMATURE", "weight": member["weight"], "first": first, "poses": len(P), "clips": clips, "mixes": mixes,
            "feet": list(feet), "radius": float(np.linalg.norm(P[..., :2], axis=-1).max()), "reach": float(np.linalg.norm(P, axis=-1).max()),
            "height": float(P[..., 2].max()), "length": float(np.ptp(P[..., 0])), "shift": [float(x) for x in mid], "floor": floor,
            "face": face.tolist(), "vertices": P.shape[1]}


def _shuffle(i):
    return 1.0 + 13.75 * i  # exact in single precision, so _dress finds the same color


def _dress(objects, colors, tint):
    """Give a full character the colors its agent had in the crowd."""
    for i, r in enumerate(colors):
        n = len(r["choices"])
        k = min(int(float(np.float32(tint) * np.float32(_shuffle(i))) % 1.0 * n), n - 1)
        for o in objects:
            for s in o.material_slots:
                if s.material and s.material.name == r["material"]:
                    name = f"{r['material'][:50]}.Pick{k}"
                    m = bpy.data.materials.get(name)
                    if m is None:
                        m = s.material.copy()
                        m.name = name
                        bsdf = next(x for x in m.node_tree.nodes if x.type == "BSDF_PRINCIPLED")
                        for link in list(bsdf.inputs["Base Color"].links):
                            m.node_tree.links.remove(link)
                        bsdf.inputs["Base Color"].default_value = m.diffuse_color = r["choices"][k]
                    s.link = "OBJECT"
                    s.material = m


def _recolor(rows, coll):
    """Copies of materials whose base color is picked per agent from a list."""
    swap = {}
    for i, r in enumerate(rows):
        old, colors = bpy.data.materials[r["material"]], r["choices"]
        m = swap[old] = old.copy()
        m.name = f"{old.name[:50]}.Crowd"
        nt = m.node_tree
        bsdf = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
        at, add, mul, ramp = (nt.nodes.new(t) for t in ("ShaderNodeAttribute", "ShaderNodeMath", "ShaderNodeMath", "ShaderNodeValToRGB"))
        at.attribute_type, at.attribute_name = "INSTANCER", "crowd_tint"
        mul.operation, add.operation = "MULTIPLY", "FRACT"  # another shuffle for every material
        mul.inputs[1].default_value = _shuffle(i)
        ramp.color_ramp.interpolation = "CONSTANT"
        el = ramp.color_ramp.elements
        el[0].position, el[0].color = 0, colors[0]
        el[1].position, el[1].color = 1 / len(colors), colors[1]
        for k, c in enumerate(colors[2:], 2):
            el.new(k / len(colors)).color = c
        nt.links.new(at.outputs["Fac"], mul.inputs[0])
        nt.links.new(mul.outputs[0], add.inputs[0])
        nt.links.new(add.outputs[0], ramp.inputs[0])
        nt.links.new(ramp.outputs[0], bsdf.inputs["Base Color"])
    for o in coll.objects:
        for k, m in enumerate(o.data.materials):
            if m in swap:
                o.data.materials[k] = swap[m]


def op_crowd_cast(args):
    name = _name(args)
    if len(name) > 50:
        raise OpError("name must be at most 50 characters")
    if name in bpy.data.collections:
        raise OpError(f"a collection named {name} already exists")
    K = _int(args, "poses", 64, 8, 256)
    most = _int(args, "max_vertices", 2500, 100, 100_000)
    members = [_plan_member(i, m) for i, m in enumerate(_list(args, "members", 16, True))]
    if len({m["rig"].name for m in members}) != len(members):
        raise OpError("each member must be a different object")
    colors = _list(args, "colors", 16)
    used = {s.material for m in members for p in m["parts"] for s in p.material_slots}
    for i, r in enumerate(colors):
        if not isinstance(r, dict):
            raise OpError(f"colors[{i}] must be an object")
        mat = bpy.data.materials.get(_name(r, "material"))
        if mat is None or mat not in used:
            raise OpError(f"colors[{i}]: no member uses a material named {r['material']!r}")
        if not mat.use_nodes or not any(n.type == "BSDF_PRINCIPLED" for n in mat.node_tree.nodes):
            raise OpError(f"colors[{i}]: {mat.name} has no Principled BSDF to color")
        if not isinstance(r.get("choices"), list) or not 2 <= len(r["choices"]) <= 16:
            raise OpError(f"colors[{i}].choices must list 2 to 16 colors")
        r["choices"] = [_vec({"c": c}, "c", None, 0, 1, 4) for c in r["choices"]]
    total = sum((len(m["clips"]) or (len(PACES) if m["body"] else 1)) * K * 2 for m in members)
    if total > MAX_POSES:
        raise OpError(f"that is about {total} poses, over {MAX_POSES}; use fewer members, clips or poses")
    sc = _scene()
    was, sub = sc.frame_current, sc.frame_subframe
    coll = bpy.data.collections.new(name)
    holds, before = [], set(bpy.data.actions)
    try:
        for m in members:
            if m["rig"].type == "ARMATURE":
                holds.append(_Held(m["rig"]))
                if not m["clips"]:
                    if not m["body"]:
                        raise OpError(f"{m['rig'].name} has no clips; name them in clips")
                    m["clips"] = _auto_gaits(m["rig"], m["body"])
        rows, index = [], 0
        for m in members:
            rows.append(_bake(m, K, index, coll, name, most))
            index += rows[-1]["poses"]
        _recolor(colors, coll)
    except Exception:
        for o in list(coll.objects):
            bpy.data.meshes.remove(o.data)
        bpy.data.collections.remove(coll)
        for h in holds:
            h.back()
        for a in set(bpy.data.actions) - before:
            bpy.data.actions.remove(a)
        sc.frame_set(was, subframe=sub)
        raise
    for h in holds:
        h.back()
    sc.frame_set(was, subframe=sub)
    coll[CAST] = json.dumps({"version": 1, "K": K, "members": rows, "colors": colors})
    coll.use_fake_user = True
    return {"cast": name, "poses": index, "members": [
        {"object": r["object"], "clips": [{"clip": c["clip"], "speed_mps": round(c["speed"], 2)} for c in sorted(r["clips"], key=lambda c: c["speed"])],
         "radius_m": round(r["radius"], 3), "length_m": round(r["length"], 3), "height_m": round(r["height"], 3), "vertices": r["vertices"], "stands_still": any(c["speed"] == 0 for c in r["clips"])} for r in rows],
        "note": "the originals stay in the scene; hide or move them. Next: crowd_new"}


# ------------------------------------------------------------- the display

def _nodes(name, base, paths, coll, start, frames, count):
    nt = bpy.data.node_groups.new(name, "GeometryNodeTree")
    nt.is_modifier = True
    nt.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    nt.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    link = nt.links.new

    def node(kind, *inputs, **props):
        n = nt.nodes.new(kind)
        n.location = (180 * (len(nt.nodes) % 9), -220 * (len(nt.nodes) // 9))
        for k, v in props.items():
            setattr(n, k, v)
        free = [s for s in n.inputs if s.enabled]
        for s, v in zip(free, inputs):
            if isinstance(v, bpy.types.NodeSocket):
                link(v, s)
            elif v is not None:
                s.default_value = v
        return n

    def math_(op, *a):
        return node("ShaderNodeMath", *a, operation=op).outputs[0]
    src = node("NodeGroupInput").outputs[0]
    t = math_("MINIMUM", math_("MAXIMUM", math_("SUBTRACT", node("GeometryNodeInputSceneTime").outputs["Frame"], float(start)), 0.0), float(frames - 1))
    low = math_("FLOOR", t)
    high = math_("MINIMUM", math_("ADD", low, 1.0), float(frames - 1))
    near = math_("ROUND", t)
    index = node("GeometryNodeInputIndex").outputs[0]
    table = node("GeometryNodeObjectInfo", paths, transform_space="ORIGINAL").outputs["Geometry"]

    def row(f):
        return math_("ADD", math_("MULTIPLY", f, float(count)), index)

    def attr(n, kind):
        return next(s for s in node("GeometryNodeInputNamedAttribute", n, data_type=kind).outputs if s.enabled)

    def sample(value, at, kind):
        n = nt.nodes.new("GeometryNodeSampleIndex")
        n.data_type, n.domain = kind, "POINT"
        link(table, n.inputs["Geometry"])
        link(value, next(s for s in n.inputs if s.name == "Value" and s.enabled))
        link(at, n.inputs["Index"])
        return next(s for s in n.outputs if s.enabled)

    def between(value):
        m = nt.nodes.new("ShaderNodeMix")
        m.data_type, m.clamp_factor = "VECTOR", False
        a, b = (sample(value, row(f), "FLOAT_VECTOR") for f in (low, high))
        link(math_("SUBTRACT", t, low), m.inputs["Factor"])
        ins = [s for s in m.inputs if s.enabled and s.name in "AB"]
        link(a, ins[0]), link(b, ins[1])
        return next(s for s in m.outputs if s.enabled)
    place = nt.nodes.new("GeometryNodeSetPosition")
    link(src, place.inputs["Geometry"])
    link(between(node("GeometryNodeInputPosition").outputs[0]), place.inputs["Position"])
    turn = node("FunctionNodeEulerToRotation", between(attr("turn", "FLOAT_VECTOR"))).outputs[0]
    pose = sample(attr("pose", "INT"), row(near), "INT")
    cast = nt.nodes.new("GeometryNodeCollectionInfo")
    cast.inputs["Collection"].default_value = coll
    cast.inputs["Separate Children"].default_value = True
    cast.inputs["Reset Children"].default_value = True
    put = nt.nodes.new("GeometryNodeInstanceOnPoints")
    link(place.outputs[0], put.inputs["Points"])
    link(attr("shown", "BOOLEAN"), put.inputs["Selection"])
    link(cast.outputs[0], put.inputs["Instance"])
    put.inputs["Pick Instance"].default_value = True
    link(pose, put.inputs["Instance Index"])
    link(turn, put.inputs["Rotation"])
    link(attr("size", "FLOAT"), put.inputs["Scale"])
    tint = nt.nodes.new("GeometryNodeStoreNamedAttribute")
    tint.data_type, tint.domain = "FLOAT", "INSTANCE"
    tint.inputs["Name"].default_value = "crowd_tint"
    link(put.outputs[0], tint.inputs["Geometry"])
    link(attr("tint", "FLOAT"), next(s for s in tint.inputs if s.name == "Value" and s.enabled))
    out = node("NodeGroupOutput")
    link(tint.outputs[0], out.inputs[0])
    mod = base.modifiers.new("Crowd", "NODES")
    mod.node_group = nt
    return mod


def _table(name, P, **more):
    me = bpy.data.meshes.new(name)
    me.vertices.add(len(P))
    me.vertices.foreach_set("co", np.asarray(P, np.float32).ravel())
    for k, v in more.items():
        v = np.asarray(v)
        kind, field = (("FLOAT_VECTOR", "vector") if v.ndim == 2 else ("BOOLEAN", "value") if v.dtype == bool else ("INT", "value") if v.dtype.kind == "i" else ("FLOAT", "value"))
        a = me.attributes.new(k, kind, "POINT")
        a.data.foreach_set(field, v.astype({"INT": np.int32, "BOOLEAN": bool}.get(kind, np.float32)).ravel())
    return me


def _column(me, name, kind=np.float32, wide=1):
    out = np.empty(len(me.vertices) * wide, kind)
    if name == "position":
        me.vertices.foreach_get("co", out)
    else:
        me.attributes[name].data.foreach_get("vector" if wide == 3 else "value", out)
    return out.reshape(-1, wide) if wide > 1 else out


class Crowd:
    """Everything a crowd stores, back as arrays."""

    def __init__(self, name):
        self.base = _obj(name)
        self.about = _load(self.base, CROWD)
        if self.about is None or self.base.modifiers.get("Crowd") is None:
            raise OpError(f"{name} is not a crowd made by crowd_new")
        self.cast = bpy.data.collections.get(self.about["cast"])
        got = _load(self.cast, CAST) if self.cast else None
        table = bpy.data.objects.get(self.about["paths"])
        if got is None or table is None:
            raise OpError(f"{name} has lost its cast or its paths; make it again")
        self.K, self.members, self.colors = got["K"], got["members"], got["colors"]
        self.N, self.F, self.dt = self.about["agents"], self.about["frames"], 1 / self.about["fps"]
        shape = (self.F, self.N)
        me = table.data
        self.P = _column(me, "position", wide=3).reshape(*shape, 3).astype(float)
        self.turn = _column(me, "turn", wide=3).reshape(*shape, 3).astype(float)
        self.pose = _column(me, "pose", np.int32).reshape(shape)
        self.clip = _column(me, "clip", np.int32).reshape(shape)
        self.phase = _column(me, "phase").reshape(shape)
        b = self.base.data
        self.size, self.member, self.shown = _column(b, "size").astype(float), _column(b, "member", np.int32), _column(b, "shown", bool)
        self.tint = _column(b, "tint")
        self.r = _column(b, "radius").astype(float)


# ------------------------------------------------------------- the setting

class Ground:
    def __init__(self, name):
        o = _obj(name)
        if o.type != "MESH":
            raise OpError(f"{name} must be a mesh")
        ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
        me = ev.to_mesh()
        if not me.polygons:
            raise OpError(f"{name} has no faces")
        m = ev.matrix_world
        co = [m @ v.co for v in me.vertices]
        self.tree = BVHTree.FromPolygons(co, [tuple(p.vertices) for p in me.polygons])
        pts = np.array(co)
        self.lo, self.hi = pts.min(0), pts.max(0)
        self.name = name
        ev.to_mesh_clear()

    def height(self, P):
        """Height and upward slope under each x, y; nan where there is no ground."""
        z, up = np.full(len(P), np.nan), np.ones(len(P))
        down, top = mathutils.Vector((0, 0, -1)), float(self.hi[2]) + 1
        for i, (x, y) in enumerate(np.asarray(P)[:, :2].tolist()):
            hit, n, _, _ = self.tree.ray_cast((x, y, top), down)
            if hit is not None:
                z[i], up[i] = hit.z, abs(n.z)
        return z, up


def _solid(o):
    """World vertices of an obstacle."""
    if o.type not in ("MESH", "CURVE", "SURFACE", "FONT", "META"):
        raise OpError(f"obstacle {o.name} has no surface")
    ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
    m = np.array(ev.matrix_world)
    if o.type == "MESH":
        me = ev.to_mesh()
        co = np.empty(3 * len(me.vertices), np.float32)
        me.vertices.foreach_get("co", co)
        ev.to_mesh_clear()
        co = co.reshape(-1, 3)
    else:
        co = np.array([c[:] for c in ev.bound_box])
    return co @ m[:3, :3].T + m[:3, 3]


def _track(objects, start, F):
    """Where moving objects are on every frame, from Blender itself."""
    sc = _scene()
    was, sub = sc.frame_current, sc.frame_subframe
    out = np.empty((F, len(objects), 3))
    try:
        for f in range(F):
            sc.frame_set(start + f)
            deps = bpy.context.evaluated_depsgraph_get()
            out[f] = [o.evaluated_get(deps).matrix_world.translation[:] for o in objects]
    finally:
        sc.frame_set(was, subframe=sub)
    return out


def _spots(rng, area, count, r, flat, free):
    """Well spread starting places inside a disc, ball or box, at least 2r apart."""
    c, half, round_ = area
    dims = 2 if flat else 3
    space = np.prod(2 * half[:dims]) * ((math.pi / 4 if flat else math.pi / 6) if round_ else 1)
    gap = max(2.12 * r, 0.93 * (space / count) ** (1 / dims))
    best = 0
    while True:
        n = np.ceil(half[:dims] / gap).astype(int)
        if np.prod(2 * n + 1) > 4_000_000:
            raise OpError("the start area is far too large for the size of an agent")
        g = np.stack(np.meshgrid(*(np.arange(-k, k + 1) for k in n), indexing="ij"), -1).reshape(-1, dims).astype(float)
        g[:, 0] += 0.5 * (g[:, 1] % 2)  # every other row shifted, as people stand
        g = g * gap + rng.uniform(-0.5, 0.5, g.shape) * (gap - 2.1 * r)
        ok = (np.sum((g / np.maximum(half[:dims], 1e-6)) ** 2, 1) <= 1) if round_ else np.all(np.abs(g) <= half[:dims] + 1e-6, 1)
        g = g[ok] + c[:dims]
        g = g[free(g)] if len(g) else g
        best = max(best, len(g))
        if len(g) >= count:
            pick = np.sort(rng.choice(len(g), count, False))
            return g[pick]
        if gap <= 2.12 * r + 1e-9:
            raise OpError(f"the start area holds about {best} agents {2 * r:.2f} m wide, not {count}; make it larger, or lower count, size or spacing")
        gap = max(2.12 * r, gap * 0.93)


def _area(v, key, kind, flat):
    if not isinstance(v, dict):
        raise OpError(f"{key} must be an object")
    c = np.array(_vec(v, "center", [0, 0, 0]))
    if ("radius" in v) == ("size" in v):
        raise OpError(f"{key} takes either radius or size")
    if "radius" in v:
        return c, np.full(3, _num(v, "radius", None, 0.01, 5000)), True
    return c, np.array(_vec(v, "size", None, 0.0, 10000)) / 2 + (0 if flat else 1e-6), False


def _match_tables(member, coll, K):
    objs = [o.data for o in sorted(coll.objects, key=lambda o: o.name)[member["first"]:member["first"] + len(member["clips"]) * K]]
    step = max(1, member["vertices"] // 150)
    X = np.array([_column(m, "position", wide=3)[::step] for m in objs]).reshape(len(member["clips"]), K, -1, 3)
    n = len(X)
    return {(a, b): _match(X[a], X[b]) for a in range(n) for b in range(n) if a != b}


def op_crowd_new(args):
    name, kind = _name(args), _choice(args, "kind", "walk", KINDS)
    if len(name) > 45:
        raise OpError("name must be at most 45 characters")
    replace = args.get("replace") is True
    old = bpy.data.objects.get(name)
    if old is not None and not (replace and _load(old, CROWD)):
        raise OpError(f"an object named {name} already exists" + ("" if _load(old, CROWD) is None else "; pass replace true to make this crowd again"))
    coll = bpy.data.collections.get(_name(args, "cast"))
    cast = _load(coll, CAST) if coll else None
    if cast is None:
        raise OpError(f"no cast named {args['cast']!r}; make one with crowd_cast")
    members, K, flat = cast["members"], cast["K"], kind != "flock"
    sc, fps = _scene(), _fps()
    dt = 1 / fps
    start = _int(args, "start", sc.frame_start, -100_000, 1_000_000)
    F = _int(args, "frames", max(2, min(sc.frame_end - start + 1, 5000)), 2, 5000)
    seed = _int(args, "seed", 1, 0, 2 ** 31 - 1)
    rng = np.random.default_rng(seed)
    spacing = _num(args, "spacing", 1.0, 0.4, 10)
    small, large = _vec(args, "size_range", [0.92, 1.08], 0.05, 20, 2)
    if small > large:
        raise OpError("size_range must be [smallest, largest]")
    groups = _list(args, "groups", 16, True)
    tune = args.get("tune", {})
    if not isinstance(tune, dict) or set(tune) - {"cohesion", "alignment", "separation"}:
        raise OpError("tune takes cohesion, alignment and separation")
    if kind == "walk" and tune:
        raise OpError("tune is for herds and flocks")
    if kind == "herd" and "separation" in tune:
        raise OpError("herds keep apart by spacing; separation is for flocks")
    tune = {k: _num(tune, k, 1, 0, 5) for k in tune}

    counts = []
    for i, g in enumerate(groups):
        if not isinstance(g, dict):
            raise OpError(f"groups[{i}] must be an object")
        counts.append(_int(g, "count", None, 1, MAX_AGENTS))
    N = sum(counts)
    if N > MAX_AGENTS or N * F > MAX_ROWS:
        raise OpError(f"{N} agents over {F} frames is too much; the limits are {MAX_AGENTS} agents and {MAX_ROWS} agents x frames")
    weights = np.array([m["weight"] for m in members])
    member = rng.choice(len(members), N, p=weights / weights.sum())
    size = rng.uniform(small, large, N)

    # the setting
    ground = Ground(_name(args, "ground")) if args.get("ground") is not None else None
    obstacles = [_obj(_name({"obstacle": n}, "obstacle")) for n in _list(args, "obstacles", 64)]
    threats = _list(args, "threats", 8)
    scare = []
    for i, t in enumerate(threats):
        if not isinstance(t, dict):
            raise OpError(f"threats[{i}] must be an object")
        scare.append((_obj(_name(t, "object")), _num(t, "radius", 8 * max(m["reach"] for m in members), 0.05, 5000)))
    leader = _obj(_name(args, "follow")) if args.get("follow") is not None else None
    areas, plans = [], []
    for i, g in enumerate(groups):
        areas.append(_area(g.get("start"), f"groups[{i}].start", kind, flat))
        route = [np.array(_vec({"p": p}, "p", None)) for p in _list(g, "route", 32)]
        if leader is not None and route:
            raise OpError("give follow or a route, not both")
        plans.append((route, g.get("repeat") is True, _num(g, "speed", 0, 0.01, 60) if "speed" in g else None,
                      math.radians(_num(g, "facing_deg", 0, -360, 360)) if "facing_deg" in g else None))
    calm = [min((c["speed"] for c in m["clips"] if c["speed"] > (0.9 if kind == "walk" else 0)), default=1.35 if kind == "walk" else 1.0) for m in members]
    fast = [max((c["speed"] for c in m["clips"]), default=2.0) or 2.0 for m in members]
    speed = np.array(calm)[member] * np.sqrt(size) * rng.uniform(0.88, 1.12, N)
    top = np.array(fast)[member] * np.sqrt(size)
    pace = np.concatenate([np.full(n, p[2] or np.nan) for n, p in zip(counts, plans)])
    speed = np.where(np.isnan(pace), speed, pace * rng.uniform(0.9, 1.1, N))
    top = np.maximum(top, speed)
    # room for the widest step an agent can take at the pace it may reach
    r = np.empty(N)
    for i, m in enumerate(member):
        most = (top[i] if scare or leader else 1.45 * speed[i]) / math.sqrt(size[i])
        r[i] = members[m]["reach"] if not flat else max((c["radius"] for c in members[m]["clips"] if c["speed"] <= most), default=members[m]["radius"])
    r = r * size * spacing
    base_z = float(np.mean([a[0][2] for a in areas]))
    walls, boxes, skipped = [], [], []
    tall = max(m["height"] for m in members) * large
    for o in obstacles:
        co = _solid(o)
        if flat:
            low = co[co[:, 2] < (float(ground.hi[2]) if ground else base_z) + tall]
            poly = cm.hull(co[:, :2]) if len(low) else None
            if poly is None:
                skipped.append(o.name)
            else:
                walls.append(poly)
        else:
            quat = np.array(o.matrix_world.to_quaternion().to_matrix())
            q = co @ quat
            boxes.append((quat @ ((q.min(0) + q.max(0)) / 2), quat, np.ptp(q, axis=0) / 2))
    bounds = None
    if args.get("bounds") is not None:
        if flat:
            raise OpError("bounds are for flocks; walls and ground hold the others")
        c, half, _ = _area(args["bounds"], "bounds", kind, False)
        bounds = c, np.maximum(half, 1e-3)

    # way finding
    clear = float(r.max()) * 1.12
    grid = None
    if flat and (walls or ground):
        pts = np.concatenate([a[0][None, :2] + s * a[1][None, :2] for a in areas for s in (-1, 1)] + [p[None, :2] for pl in plans for p in pl[0]] + [w for w in walls])
        lo, hi = pts.min(0) - 4 - 6 * clear, pts.max(0) + 4 + 6 * clear
        if ground:
            lo, hi = np.maximum(lo, ground.lo[:2]), np.minimum(hi, ground.hi[:2])
            if np.any(hi - lo < clear):
                raise OpError(f"the crowd does not stand on {ground.name}")
        grid = cm.Grid(lo, hi, walls, clear)
        if ground:  # the edge of the walkable ground holds everyone like a wall, wherever they run
            far = float(top.max()) * F * dt + 2 * clear
            fine = cm.Grid(np.maximum(lo - far, ground.lo[:2] - 4 * clear), np.minimum(hi + far, ground.hi[:2] + 4 * clear), [], clear, 400)
            z, up = ground.height(fine.points)
            fine.blocked |= (~np.isfinite(z) | (up < math.cos(math.radians(_num(args, "max_slope_deg", 40, 1, 89))))).reshape(fine.shape)
            edge = cm.Edge(fine)
            grid.blocked |= (edge.distance(grid.points)[0] < 0.8 * clear).reshape(grid.shape)
            walls.append(edge)

    def free(P):
        ok = np.ones(len(P), bool)
        if flat:
            for w in walls:
                ok &= cm.wall_distance(P, w)[0] > clear
            if grid is not None and ground:
                ok &= ~grid.blocked[grid.at(P)] & np.all((P >= grid.lo) & (P <= grid.points.max(0)), 1)
        else:
            for d, _ in cm.Boxes(boxes).near(P, np.full(len(P), 1.1 * float(r.max()))):
                ok &= d > 0
        return ok
    routes, P0, first = [], [], 0
    lost = []
    for i, (n, (route, repeat, _, _)) in enumerate(zip(counts, plans)):
        rows = np.arange(first, first + n)
        first += n
        P0.append(_spots(rng, areas[i], n, float(r[rows].max()), flat, free))
        dims = 2 if flat else 3
        gr = float(r[rows].max())
        if flat:
            q = np.arange(n * 3) + 0.5
            slots = 1.2 * gr * np.sqrt(4 / math.pi * q * 1.1)[:, None] * np.stack([np.cos(q * 2.39996), np.sin(q * 2.39996)], -1)
            if route:
                ok = free(slots + route[-1][:2])
                if not ok.any():
                    raise OpError(f"groups[{i}]: the last route point is inside an obstacle or off the ground")
                slots = slots[ok][:n] if ok.sum() >= n else slots[:n]
            else:
                slots = slots[:n]
            near = max(1.2 * float(np.linalg.norm(slots, axis=-1).max()) + 2 * gr, 1.0)
        else:
            slots, near = None, max(6 * gr * n ** (1 / 3), 4 * gr)
        ways = []
        for k, p in enumerate(route):
            if grid is None:
                ways.append(None)
                continue
            if grid.blocked[tuple(x[0] for x in grid.at(p[None, :2]))]:
                raise OpError(f"groups[{i}].route[{k}] is inside an obstacle, too close to one, or off the ground")
            T, way = grid.field(p[:2])
            here = P0[-1] if k == 0 else route[k - 1][None, :2]
            T0 = T[grid.at(here)]
            if not np.isfinite(T0).any():
                raise OpError(f"groups[{i}].route[{k}] cannot be reached: something closes the way")
            if k == 0 and not np.isfinite(T0).all():
                lost.append(int((~np.isfinite(T0)).sum()))
            ways.append(way)
        routes.append({"rows": rows, "goals": [p[:dims].copy() for p in route], "slots": slots, "ways": ways, "repeat": repeat, "near": near,
                       "yaw": plans[i][3] or 0.0})
    P0 = np.concatenate(P0)
    who, live = cm.neighbours(P0, 8, 2.5 * float(r.max()))
    P0 = cm.push_apart(P0, r * 1.05, who, live, 60)
    if cm.tightest(P0, r) < -0.02 * float(r.max()):
        raise OpError("the groups start on top of each other; move their start areas apart")

    def tick(f):
        if f % 48 == 0:
            progress(f"{name}: {f} of {F} frames")
    moving = None
    if scare or leader:
        seen = _track([o for o, _ in scare] + ([leader] if leader else []), start, F)
        if scare:
            moving = seen[:, :len(scare), :2 if flat else 3], [d for _, d in scare]
        if leader:
            follow = seen[:, -1]
            for g in routes:
                if flat:
                    g.update(goals=[follow[0, :2].copy()], ways=[None], track=follow[:, :2], repeat=True)
    herd = {"cohesion": 0.5 * tune.get("cohesion", 1), "alignment": tune.get("alignment", 1)} if kind == "herd" else None

    # move
    if flat:
        path, fear = cm.walk(P0, r, speed, top, routes, F, dt, walls, grid, moving, herd, seed, tick, kind == "walk" and leader is None)
        path = cm.settle(cm.smooth_time(path, 0.12 / dt), r, walls)
        yaw0 = np.concatenate([np.full(len(g["rows"]), np.nan if p[3] is None else p[3]) for g, p in zip(routes, plans)])
        loose = np.isnan(yaw0)
        yaw0[loose] = rng.uniform(-math.pi, math.pi, loose.sum())
        yaw = cm.headings(path, dt, 0.18 * speed, 0.16 if kind == "walk" else 0.3, math.radians(270 if kind == "walk" else 150), yaw0)
        z, off = np.full((F, N), base_z), 0
        pitch = np.zeros((F, N))
        if ground:
            h, _ = ground.height(path.reshape(-1, 2))
            h = h.reshape(F, N)
            off = int((~np.isfinite(h)).any(0).sum())
            for f in range(F):
                h[f] = np.where(np.isfinite(h[f]), h[f], h[f - 1] if f else np.nanmean(h[0]) if np.isfinite(h[0]).any() else base_z)
            z = h
            long = np.array([m["length"] > 1.2 * m["height"] or len(m["feet"]) > 2 for m in members])[member]
            if long.any():  # four legs lie along the slope; people stay upright
                reach = np.array([0.3 * m["length"] for m in members])[member] * size
                step = np.stack([np.cos(yaw), np.sin(yaw)], -1) * reach[:, None]
                a, b = (ground.height((path + s * step).reshape(-1, 2))[0].reshape(F, N) for s in (1, -1))
                tilt = np.arctan2(np.nan_to_num(a, nan=0) - np.nan_to_num(b, nan=0), 2 * reach) * (np.isfinite(a) & np.isfinite(b))
                pitch = cm.smooth_time(np.where(long, tilt, 0), 0.1 / dt)
                z = np.where(long & np.isfinite(a) & np.isfinite(b), (np.nan_to_num(a) + np.nan_to_num(b)) / 2, z)
        P = np.concatenate([path, z[..., None]], -1)
        roll = np.zeros((F, N))
        climb = None
    else:
        floor = None
        if ground:
            def floor(Q):
                return np.nan_to_num(ground.height(Q)[0], nan=-1e9)
        P, fear = cm.fly(P0, r, speed, routes, F, dt, cm.Boxes(boxes) if boxes else None, bounds, floor, moving, follow if leader else None, tune, seed, tick)
        solid = cm.Boxes(boxes)
        P = cm.settle(cm.smooth_time(P, 0.08 / dt), r, solid=(lambda Q: solid.push(Q, r * 1.001)))
        yaw = cm.headings(P, dt, 0.05 * speed, 0.08, 12.0, np.full(N, np.nan))
        v = np.gradient(P, dt, axis=0)
        level = np.linalg.norm(v[..., :2], axis=-1)
        pitch = np.clip(np.arctan2(v[..., 2], np.maximum(level, 0.2 * speed)), -0.9, 0.9)
        climb = v[..., 2]
        rate = cm.smooth_time(np.gradient(yaw, dt, axis=0), 0.15 / dt)
        fish = np.array([any(c["style"] == "swim" for c in m["clips"]) for m in members])[member]
        roll = -np.clip(np.arctan(level * rate / 9.81), -1.1, 1.1) * np.where(fish, 0.3, 1)
        off = 0

    # act
    ahead = np.zeros((F, N))
    if flat:
        d = np.diff(P[..., :2], axis=0)
        ahead[1:] = np.maximum(d[..., 0] * np.cos(yaw[1:]) + d[..., 1] * np.sin(yaw[1:]), 0)
        rise = np.diff(P[..., 2], axis=0)
        ahead[1:] = np.hypot(ahead[1:], np.where(ahead[1:] > 0, rise, 0))
    else:
        ahead[1:] = np.linalg.norm(np.diff(P, axis=0), axis=-1)
    clip, phase, pose = np.zeros((F, N), int), np.zeros((F, N)), np.zeros((F, N), int)
    for m, rec in enumerate(members):
        on = np.nonzero(member == m)[0]
        if not len(on):
            continue
        if not rec["clips"]:
            pose[:, on] = rec["first"]
            continue
        c, p = cm.play(rec["clips"], K, ahead[:, on], dt, size[on], _match_tables(rec, coll, K), rec["mixes"], rng, climb[:, on] if climb is not None else None)
        clip[:, on], phase[:, on] = c, p
        side = -1 - c
        mixed = len(rec["clips"]) * K + side * cm.STEPS + np.clip((p * cm.STEPS).astype(int), 0, cm.STEPS - 1)
        pose[:, on] = rec["first"] + np.where(c >= 0, c * K + (p * K).astype(int) % K, mixed)

    # save
    if old is not None:
        _remove(old)
    arrived = None
    if flat and any(g["goals"] and not g["repeat"] for g in routes):
        done = np.concatenate([np.linalg.norm(P[-1, g["rows"], :2] - g["goals"][-1], axis=-1) < g["near"] for g in routes if g["goals"] and not g["repeat"]])
        arrived = round(float(done.mean()), 3)
    base = bpy.data.objects.new(name, _table(name, P[0], size=size, tint=rng.uniform(0, 1, N), member=member, shown=np.ones(N, bool), radius=r))
    paths = bpy.data.objects.new(f"{name}Paths", _table(f"{name}Paths", P.reshape(-1, 3), turn=np.stack([roll, -pitch, yaw], -1).reshape(-1, 3),
                                                       pose=pose.ravel(), clip=clip.ravel(), phase=phase.ravel()))
    sc.collection.objects.link(base)
    base[CROWD] = json.dumps({"version": 1, "cast": coll.name, "paths": paths.name, "kind": kind, "agents": N, "frames": F, "start": start, "fps": fps, "seed": seed,
                              "groups": counts, "ground": ground.name if ground else None, "ground_z": base_z, "obstacles": [o.name for o in obstacles if o.name not in skipped],
                              "arrived": arrived, "alarmed": round(float((fear.max(0) > 0.3).mean()), 3)})
    _nodes(f"{name}Crowd", base, paths, coll, start, F, N)
    bpy.context.view_layer.update()
    out = {"crowd": name, "agents": N, "frames": [start, start + F - 1], **_measure(Crowd(name))}
    warn = []
    if out.get("closest_gap_cm", 0) < -1:
        warn.append("some agents touch; give them more room, a wider passage or fewer agents")
    if lost:
        warn.append(f"{sum(lost)} agents start where they cannot reach the route")
    if off:
        warn.append(f"{off} agents leave the ground mesh and keep their last height")
    if skipped:
        warn.append(f"overhead, so ignored as obstacles: {', '.join(skipped)}")
    if flat and any(m["clips"] and not any(c["speed"] == 0 for c in m["clips"]) for m in members):
        warn.append("a member has no standing clip, so it freezes in mid-step when it stops")
    if fps != 24 and any(abs(c["seconds"] * fps - c["cycle"]) > 0.6 for m in members for c in m["clips"] if c["drive"] == "time"):
        warn.append("the cast was baked at another frame rate; timing is kept")
    if start + F - 1 < sc.frame_end or start > sc.frame_start:
        warn.append("outside its frames the crowd holds still")
    if warn:
        out["warnings"] = warn
    return out


def _remove(base):
    about = _load(base, CROWD)
    mod = base.modifiers.get("Crowd")
    tree = mod.node_group if mod else None
    paths = bpy.data.objects.get(about["paths"])
    bpy.data.meshes.remove(base.data)
    if tree and not tree.users:
        bpy.data.node_groups.remove(tree)
    if paths:
        bpy.data.meshes.remove(paths.data)


# ------------------------------------------------------------- measuring

def _steps(c, limit=300):
    """How far planted feet drift while they are down, in cm per footstep."""
    out = []
    pick = np.unique(np.linspace(0, c.N - 1, min(c.N, limit)).astype(int))
    for i in pick:
        m = c.members[c.member[i]]
        if not m["feet"] or not m["clips"]:
            continue
        cl, k = c.clip[:, i], (c.phase[:, i] * c.K).astype(int) % c.K
        feet = np.array([x["feet"] for x in m["clips"]])
        down = np.array([x["down"] for x in m["clips"]], bool)
        real = cl >= 0
        at = feet[np.maximum(cl, 0), k][..., :2] * c.size[i]
        on = down[np.maximum(cl, 0), k] & real[:, None]
        yaw = c.turn[:, i, 2][:, None]
        w = cm.turned(yaw, at) + c.P[:, i, None, :2]
        moving = np.array([x["speed"] > 0 for x in m["clips"]])[np.maximum(cl, 0)]
        for foot in range(on.shape[1]):
            for a, b in mm.runs(on[:, foot] & moving):
                if b > a and np.all(cl[a:b + 1] == cl[a]):
                    out.append(100 * np.linalg.norm(w[a:b + 1, foot] - w[a, foot], axis=-1).max())
    return np.array(out)


def _measure(c):
    flat = c.about["kind"] != "flock"
    dims = 2 if flat else 3
    gaps = np.array([cm.tightest(c.P[f, :, :dims], c.r) for f in range(c.F)])
    v = np.linalg.norm(np.diff(c.P[..., :dims], axis=0), axis=-1) / c.dt
    out = {"kind": c.about["kind"], "speed_mps": {"mean": round(float(v.mean()), 2), "fastest": round(float(v.max()), 2)}}
    if c.N > 1:
        out["closest_gap_cm"] = round(100 * float(gaps.min()), 2)
        out["frames_with_contact"] = int((gaps < -1e-3).sum())
    if c.about["arrived"] is not None:
        out["arrived_share"] = c.about["arrived"]
    if c.about["alarmed"]:
        out["alarmed_share"] = c.about["alarmed"]
    used = {}
    for m, rec in enumerate(c.members):
        on = c.clip[:, c.member == m]
        for k, x in enumerate(rec["clips"]):
            n = int((on == k).sum())
            if n:
                used[x["clip"]] = round(n / c.clip.size, 3)
        if rec["mixes"] and (on < 0).any():
            used["changing gait"] = round(used.get("changing gait", 0) + float((on < 0).sum()) / c.clip.size, 3)
    if used:
        out["clip_share"] = used
    slide = _steps(c)
    if len(slide):
        out["foot_slide_cm"] = {"median": round(float(np.median(slide)), 2), "95_percent_under": round(float(np.percentile(slide, 95)), 2), "footsteps": len(slide)}
    return out


def op_crowd_info(args):
    name = _name(args, "crowd", required=False)
    if name is None:
        crowds = [{"crowd": o.name, **{k: a[k] for k in ("kind", "cast", "agents", "frames", "start")}} for o in _scene().objects if (a := _load(o, CROWD))]
        casts = [{"cast": c.name, "members": [m["object"] for m in a["members"]]} for c in bpy.data.collections if (a := _load(c, CAST))]
        return {"crowds": crowds, "casts": casts}
    c = Crowd(name)
    out = {"crowd": name, "agents": c.N, "frames": [c.about["start"], c.about["start"] + c.F - 1], "promoted": np.nonzero(~c.shown)[0].tolist()[:100], **_measure(c)}
    near = args.get("near")
    if near is not None:
        out["near"] = _near(c, near)
    return out


def _near(c, near):
    if not isinstance(near, dict) or ("object" in near) == ("point" in near):
        raise OpError("near takes a point or an object")
    frame = _int(near, "frame", _scene().frame_current, -100_000, 1_000_000)
    n = _int(near, "count", 5, 1, 100)
    p = _track([_obj(_name(near, "object"))], frame, 1)[0, 0] if "object" in near else np.array(_vec(near, "point", None))
    f = int(np.clip(frame - c.about["start"], 0, c.F - 1))
    d = np.linalg.norm(c.P[f] - p, axis=-1)
    d[~c.shown] = np.inf
    return [{"agent": int(i), "distance_m": round(float(d[i]), 2), "at": [round(float(x), 2) for x in c.P[f, i]], "member": c.members[c.member[i]]["object"]}
            for i in np.argsort(d)[:n] if np.isfinite(d[i])]


# ------------------------------------------------------------- close-ups

def _plant(sk, legs, R, P, down, height, blend, forward):
    """Pin every planted foot to the ground with leg IK. legs: per foot the upper,
    lower and foot bone, the contact point in the foot's rest axes, its rest
    height, and which way the joint bends. Returns bone goals, how far the hips drop, and the
    frames each foot is held."""
    F = len(P)
    yaw = np.unwrap(np.arctan2(forward[:, 1], forward[:, 0]))
    goals, held, feet, need, size = {}, {}, {}, np.zeros(F), min(np.linalg.norm(sk.P0[leg[1]] - sk.P0[leg[0]]) + np.linalg.norm(sk.P0[leg[2]] - sk.P0[leg[1]]) for leg in legs.values())
    for k, (up, low, foot, tip, rest, _) in legs.items():
        ball = P[:, foot] + R[:, foot] @ tip
        spans = []
        for a, b in mm.runs(down[k]):
            while a < b:  # when the body leaves a standing foot behind or turns away from it, take a small step
                far = (np.linalg.norm(ball[a:b + 1, :2] - ball[a, :2], axis=-1) > 0.12 * size) | (np.abs(yaw[a:b + 1] - yaw[a]) > 0.4)
                cut = a + int(np.argmax(far)) - 1 if far.any() else b
                spans.append((a, max(cut, a)))
                if not far.any():
                    break
                a = max(cut, a) + blend + 2
        held[k] = spans
        off = mm.lock_offsets(ball, spans, blend) if spans else np.zeros((F, 3))
        at = ball + off
        lift = height(at[:, :2]) + rest - ball[:, 2]
        on = np.zeros(F, bool)
        for a, b in spans:
            on[a:b + 1] = True
        if on.any():
            t = np.arange(F)
            gap = np.abs(t[:, None] - t[on][None]).min(1)
            w = 1 - mm.smooth(gap / (blend + 1))
            off[:, 2] = np.where(on, lift, np.maximum(np.interp(t, t[on], lift[on]) * w, lift + 0.0))
        # the body turns over a standing foot; the foot itself does not swivel
        still = mm.lock_offsets(np.stack([yaw, 0 * yaw, 0 * yaw], -1), spans, blend)[:, 0] if spans else np.zeros(F)
        feet[k] = mm.axis_angle(mm.UP, np.clip(still, -0.6, 0.6)) @ R[:, foot]
        goals[k] = ball + off - feet[k] @ tip
        flat = np.linalg.norm((goals[k] - P[:, up])[:, :2], axis=-1)
        need = np.maximum(need, np.where(on, P[:, up, 2] - goals[k][:, 2] - np.sqrt(np.maximum((0.998 * size) ** 2 - flat ** 2, 0)), 0))
    need = np.clip(need, 0, 0.3 * size)
    pad = np.max(np.lib.stride_tricks.sliding_window_view(np.pad(need, 3, mode="edge"), 7), -1)
    drop = np.maximum(mm.gaussian(pad, 1.5), need)[:, None] * mm.UP
    want = {}
    for k, (up, low, foot, tip, rest, sign) in legs.items():
        a, j, t = P[:, up] - drop, P[:, low] - drop, P[:, foot] - drop
        la, lb = np.linalg.norm(sk.P0[low] - sk.P0[up]), np.linalg.norm(sk.P0[foot] - sk.P0[low])
        knee, ankle, _ = mm.two_bone(a, j, goals[k], la, lb, forward * sign)
        want[up] = mm.align(j - a, knee - a) @ R[:, up]
        want[low] = mm.align(t - j, ankle - knee) @ R[:, low]
        want[foot] = feet[k]
    return want, drop, held


def _performance(c, i, rig, sk, m, body):
    """One agent's bone rotations over the shot, blended smoothly between clips."""
    cl, ph = c.clip[:, i], c.phase[:, i].astype(float)
    A, pa, B, pb, w = cl.copy(), ph.copy(), cl.copy(), ph.copy(), np.zeros(c.F)
    for k, (a, b, x, y, span) in enumerate(m["mixes"]):
        on = cl == -1 - k
        A[on], pa[on], B[on], pb[on], w[on] = a, (x + span * ph[on]) % 1, b, (y + span * ph[on]) % 1, mm.smooth(ph[on])
    for f in np.nonzero((np.diff(cl) != 0) & (cl[1:] >= 0) & (cl[:-1] >= 0))[0] + 1:
        rate = (ph[f - 1] - ph[f - 2]) % 1.0 if f > 1 and cl[f - 2] == cl[f - 1] else 0
        for g in range(f, min(f + 5, c.F)):  # let the old clip run on under the new one
            if cl[g] != cl[f]:
                break
            A[g], pa[g], B[g], pb[g], w[g] = cl[f - 1], (ph[f - 1] + rate * (g - f + 1)) % 1, cl[g], ph[g], (g - f + 1) / 6
    keyed, moved = set(), set()
    out = []
    planted = {k: np.zeros(c.F, bool) for k in m["feet"]}
    for clip, phase, share in ((A, pa, w < 0.5), (B, pb, w >= 0.5)):
        rot, loc = sk.rest(c.F)
        for k in np.unique(clip):
            rows = np.nonzero(clip == k)[0]
            act = bpy.data.actions[m["clips"][k]["clip"]]
            bag, note = _bag(act)[1], _note(act)
            frames = 1 + phase[rows] * m["clips"][k]["cycle"]
            rot[rows], loc[rows], _ = _sample(rig, sk, bag, frames)
            a, b = _bones_of(sk, bag)
            keyed |= a
            moved |= b
            for foot in planted:
                planted[foot][rows] |= share[rows] & np.array([_planted(note, foot, x) for x in frames])
        out.append((rot, loc))
    s = w[:, None]
    rot = mm.slerp(out[0][0], out[1][0], np.broadcast_to(s, out[0][0].shape[:2]))
    loc = out[0][1] * (1 - s[..., None]) + out[1][1] * s[..., None]
    return rot, loc, keyed, moved, planted


def op_crowd_promote(args):
    c = Crowd(_name(args, "crowd"))
    if ("agents" in args) == ("near" in args):
        raise OpError("give agents or near")
    if "agents" in args:
        ids = _list(args, "agents", MAX_PROMOTE, True)
        if any(isinstance(i, bool) or not isinstance(i, int) or not 0 <= i < c.N for i in ids) or len(set(ids)) != len(ids):
            raise OpError(f"agents must be different numbers from 0 to {c.N - 1}")
    else:
        ids = [x["agent"] for x in _near(c, args["near"])]
        if not 1 <= len(ids) <= MAX_PROMOTE:
            raise OpError(f"near must pick 1 to {MAX_PROMOTE} agents")
    if gone := [i for i in ids if not c.shown[i]]:
        raise OpError(f"agent {gone[0]} is already a full character")
    prefix = _name(args, "prefix", required=False) or c.base.name[:40]
    plan = []
    for i in ids:
        m = c.members[c.member[i]]
        src = bpy.data.objects.get(m["object"])
        if not m["armature"] or src is None:
            raise OpError(f"agent {i} is a {m['object']}, which " + ("no longer exists" if src is None else "has no rig to animate"))
        if dead := [x["clip"] for x in m["clips"] if x["clip"] not in bpy.data.actions]:
            raise OpError(f"the clip {dead[0]} was deleted; make the cast again")
        if f"{prefix}{i}" in bpy.data.objects:
            raise OpError(f"an object named {prefix}{i} already exists; give another prefix")
        plan.append((i, m, src))
    ground = Ground(c.about["ground"]) if c.about["ground"] else None
    coll = bpy.data.collections.new(f"{prefix}Heroes")
    _scene().collection.children.link(coll)
    made = []
    flat = c.about["kind"] != "flock"
    for i, m, src in plan:
        rig = src.copy()
        rig.name = f"{prefix}{i}"
        rig["bgmcp_agent"] = i
        if rig.animation_data:
            rig.animation_data_clear()
        coll.objects.link(rig)
        rig.parent = None
        rig.matrix_world = src.matrix_world
        rig.hide_render = False
        rig.scale = [x * c.size[i] for x in rig.scale]
        pairs = {src: rig}
        for o in src.children_recursive:
            d = o.copy()
            pairs[o] = d
            coll.objects.link(d)
        for o, d in pairs.items():
            if o is not src:
                d.parent = pairs[o.parent]
                d.matrix_parent_inverse = o.matrix_parent_inverse
                d.hide_render = False
                d.hide_set(False)
                for mod in d.modifiers:
                    if getattr(mod, "object", None) in pairs:
                        mod.object = pairs[mod.object]
        _dress([d for o, d in pairs.items() if d.type == "MESH"], c.colors, c.tint[i])
        for b in rig.pose.bones:
            b.matrix_basis = mathutils.Matrix()
        bpy.context.view_layer.update()
        body = None if _load(src, CREATURE) else Body(rig)
        sk = body.skel if body else _skeleton(rig)
        rot, loc, keyed, moved, planted = _performance(c, i, rig, sk, m, body)
        R, P = sk.solve(rot.copy(), loc.copy())
        # from standing on the spot to travelling with the agent
        face = np.array(m["face"])
        rest = np.stack([face, np.cross(mm.UP, face), mm.UP], -1)
        roll, tip, yaw = (c.turn[:, i, k] for k in range(3))
        turn = mm.axis_angle(np.array([0, 0, 1.0]), yaw) @ mm.axis_angle(np.array([0, 1.0, 0]), tip) @ mm.axis_angle(np.array([1.0, 0, 0]), roll)
        shift = np.array([*m["shift"], m["floor"]]) * [c.size[i], c.size[i], 1]
        if body:
            shift[2] = body.floor
        root = c.P[:, i] - turn @ shift
        turn = turn @ rest.T
        home = root[0].copy()
        rig.location = home
        R = turn[:, None] @ R
        P = np.einsum("fij,fbj->fbi", turn, P) + (root - home)[:, None]
        roots = [b for b, p in enumerate(sk.parents) if p < 0]
        want, drop = {b: R[:, b] for b in roots}, np.zeros((c.F, 3))
        slide, held = None, {}
        if flat and m["feet"]:
            if body:
                legs = {s: (body.at[f"upper_leg.{s}"], body.at[f"lower_leg.{s}"], body.at[f"foot.{s}"],
                            sk.R0[body.at[f"foot.{s}"]].T @ (body.ball0[s] - sk.P0[body.at[f"foot.{s}"]]), float(body.ball0[s][2] - body.floor), 1) for s in "LR"}
            else:
                legs = {}
                for k in m["feet"]:
                    u, low, h = (sk.index[f"{x}.{k}"] for x in ("upper", "lower", "hoof"))
                    legs[k] = (u, low, h, sk.R0[h].T @ (sk.tail[h] - sk.P0[h]), float(sk.tail[h][2]), 1 if k[0] == "F" else -1)

            def height(xy):
                if ground is None:
                    return np.full(len(xy), c.about["ground_z"] - home[2])
                z = ground.height(xy + home[:2])[0]
                return np.where(np.isfinite(z), z, c.P[:, i, 2]) - home[2]
            blend = max(2, int(round(0.12 / c.dt)))
            pins, drop, held = _plant(sk, legs, R, P, planted, height, blend, turn @ face)
            want.update(pins)
            keyed |= set(pins)
        rot, loc = rot.copy(), loc.copy()
        R2, P2 = sk.solve(rot, loc, want, {b: P[:, b] - drop for b in roots})
        if flat and m["feet"]:
            slide = 0.0
            for k, (u, low, h, tipv, _, _) in legs.items():
                ball = P2[:, h] + R2[:, h] @ tipv
                for a, b in held[k]:
                    slide = max(slide, 100 * float(np.linalg.norm(ball[a:b + 1, :2] - ball[a, :2], axis=-1).max()))
        note = {"kind": "crowd", "loop": False, "in_place": False, **({"leg": body.leg, "signature": body.signature()} if body else {}),
                "contacts": {k: [[a + 1, b + 1] for a, b in v] for k, v in held.items()}}
        act = _write(rig, sk, _clip_name({}, f"{prefix}{i}Path"), rot, loc, keyed | set(roots), moved | set(roots), note)
        ad = rig.animation_data
        slot = ad.action_slot
        ad.action = None
        track = ad.nla_tracks.new()
        track.name = "Crowd"
        strip = track.strips.new(act.name, c.about["start"], act)
        strip.action_slot = slot
        strip.extrapolation = "HOLD"
        made.append({"agent": i, "armature": rig.name, "meshes": [d.name for d in pairs.values() if d.type == "MESH"], "clip": act.name, **({"foot_slide_cm": round(slide, 2)} if slide is not None else {})})
        c.shown[i] = False
        progress(f"{len(made)} of {len(plan)} agents are full characters")
    c.base.data.attributes["shown"].data.foreach_set("value", c.shown)
    c.base.data.update()
    bpy.context.view_layer.update()
    return {"crowd": c.base.name, "promoted": made, "collection": coll.name, "note": "same path and timing as before, now with bones: pose them, or export them with export_model"}


OPS = {"crowd_cast": op_crowd_cast, "crowd_new": op_crowd_new, "crowd_info": op_crowd_info, "crowd_promote": op_crowd_promote}
