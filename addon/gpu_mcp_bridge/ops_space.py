"""True positions over any distance: the Blender side.

The server works out where every place is (src/space.rs, whole nanometers) and
this module carries it over. Each place is an Empty, its anchor, whose numbers
are what is left once the shot's origin has been taken off. What belongs to a
place hangs from its anchor and keeps its own small numbers and its own keys,
so an artist's work on it is never rewritten. The record travels in the .blend
as text this module does not interpret.

An anchor remembers what was written to it. A difference is somebody's hand:
it is reported to the server, which works it into the true position.
"""

import hashlib
import json
import math

import bpy
import mathutils
import numpy as np
from bpy_extras import anim_utils

from .ops import OpError, _locked, _obj, _scene

RECORD = "bgmcp_space"
ID = "bgmcp_place"
WROTE = "bgmcp_place_wrote"
KEYS = "bgmcp_place_keys"
PATHS = (("location", 3), ("rotation_quaternion", 4))
MAX_KEYS = 400_000
LISTED = 20
SEG, WIDEST = 256, math.radians(1.5)


# ---------------------------------------------------------------- reading

def _anchors(scene):
    """{id: anchor}, and the names of duplicates that somebody made of an anchor."""
    found, spare = {}, []
    for o in scene.objects:
        if o.type == "EMPTY" and isinstance(o.get(ID), str):
            found.setdefault(o[ID], []).append(o)
    out = {}
    for pid, objs in found.items():
        # The original is the one that things hang from, then the one whose name was not made by duplicating.
        objs.sort(key=lambda o: (-len(o.children), len(o.name), o.name))
        out[pid] = objs[0]
        spare += [o.name for o in objs[1:]]
    return out, sorted(spare)


def _now(o):
    """Location, quaternion and scale as Blender holds them."""
    if o.rotation_mode == "QUATERNION":
        q = o.rotation_quaternion
    elif o.rotation_mode == "AXIS_ANGLE":
        a = o.rotation_axis_angle
        q = mathutils.Quaternion(a[1:], a[0])
    else:
        q = o.rotation_euler.to_quaternion()
    return [*o.location, *q, *o.scale]


def _bag(o):
    ad = o.animation_data
    if ad is None or ad.action is None or ad.action_slot is None:
        return None
    return anim_utils.action_get_channelbag_for_slot(ad.action, ad.action_slot)


def _digest(o):
    """Of every key on the anchor; "" for none."""
    bag = _bag(o)
    if bag is None or not len(bag.fcurves):
        return ""
    h = hashlib.sha256()
    for fc in sorted(bag.fcurves, key=lambda f: (f.data_path, f.array_index)):
        n = len(fc.keyframe_points)
        co = np.empty(n * 2, np.float32)
        way = np.empty(n, np.int32)
        fc.keyframe_points.foreach_get("co", co)
        fc.keyframe_points.foreach_get("interpolation", way)
        h.update(f"{fc.data_path}{fc.array_index}{fc.mute}{len(fc.modifiers)}".encode() + co.tobytes() + way.tobytes())
    return h.hexdigest()[:24]


def _hand(o):
    """What somebody changed on an anchor since it was written."""
    if _digest(o) != o.get(KEYS, ""):
        return {"keys": True}
    if o.get(KEYS) or WROTE not in o:
        return {}  # keyed anchors follow their keys: a pose put on top of them does not last
    was, now = list(o[WROTE]), _now(o)
    out = {}
    if now[:3] != was[:3]:
        out["moved"] = [a - b for a, b in zip(now[:3], was[:3])]
    if min(max(abs(a - s * b) for a, b in zip(now[3:7], was[3:7])) for s in (1, -1)) > 1e-6:
        out["turned"] = now[3:7]
    if any(abs(a - b) > 1e-6 * max(1.0, abs(b)) for a, b in zip(now[7:], was[7:])):
        out["scaled"] = now[7:]
    return out


def _place_of(o):
    while o is not None:
        if isinstance(o.get(ID), str):
            return o[ID]
        o = o.parent
    return None


def _simulated(o):
    kinds = {"CLOTH", "SOFT_BODY", "FLUID", "DYNAMIC_PAINT", "PARTICLE_SYSTEM"}
    if o.rigid_body or any(m.type in kinds for m in o.modifiers):
        return True
    return any(m.type == "NODES" and m.node_group and any(n.bl_idname == "GeometryNodeSimulationOutput" for n in m.node_group.nodes) for m in o.modifiers)


def _world_textures(scene):
    """Materials whose look depends on where Blender's origin is."""
    out = []
    used = {s.material for o in scene.objects for s in o.material_slots if s.material}
    for m in sorted(used, key=lambda m: m.name):
        trees, seen = [m.node_tree] if m.node_tree else [], set()
        while trees:
            t = trees.pop()
            if t is None or t.name in seen:
                continue
            seen.add(t.name)
            for n in t.nodes:
                hit = (n.bl_idname == "ShaderNodeNewGeometry" and n.outputs["Position"].is_linked) or (n.bl_idname == "ShaderNodeObjectInfo" and n.outputs["Location"].is_linked)
                if hit:
                    out.append(m.name)
                    trees = []
                    break
                if n.bl_idname == "ShaderNodeGroup":
                    trees.append(n.node_tree)
    return sorted(set(out))


def _cameras(scene):
    out = []
    r = scene.render
    for o in scene.objects:
        if o.type != "CAMERA":
            continue
        w = r.resolution_x * r.resolution_percentage / 100
        px = o.data.angle / max(w, 1) if o.data.type != "ORTHO" else 0.0
        out.append({"name": o.name, "place": _place_of(o), "px": px, "clip_end": o.data.clip_end, "clip_start": o.data.clip_start,
                    "active": o == scene.camera, "at": list(o.matrix_world.translation)})
    return out[:16]


def op_space_read(args):
    scene = _scene()
    text = scene.get(RECORD)
    anchors, spare = _anchors(scene)
    rows, holds = {}, {}
    for o in scene.objects:
        if o.parent is not None and o.parent.get(ID) is not None and o.get(ID) is None:
            holds.setdefault(o.parent.name, []).append(o)
    coarse = []
    for pid, a in anchors.items():
        kids = holds.get(a.name, [])
        rows[pid] = {"object": a.name, "holds": len(kids), "names": sorted(k.name for k in kids)[:LISTED], "in_blender": _now(a)[:3], **_hand(a)}
        coarse += [k.name for k in kids if "bgmcp_drop" not in k and max(abs(v) for v in k.location) > 4096]
    loose = [o.name for o in scene.objects if o.parent is None and o.get(ID) is None and not o.hide_render
             and not (o.type == "LIGHT" and o.data.type == "SUN") and o.type != "CAMERA"]
    r = scene.render
    return {"record": text if isinstance(text, str) else None, "anchors": rows, "duplicates": spare[:LISTED], "loose": loose[:LISTED], "loose_count": len(loose),
            "coarse": sorted(coarse)[:LISTED], "simulated": sorted(o.name for o in scene.objects if _simulated(o))[:LISTED], "world_textures": _world_textures(scene)[:LISTED],
            "cameras": _cameras(scene), "fps": r.fps / r.fps_base, "frame": scene.frame_current_final, "start": scene.frame_start, "end": scene.frame_end,
            "unit": scene.unit_settings.scale_length, "blur": bool(r.use_motion_blur), "shutter": r.motion_blur_shutter, "shutter_position": r.motion_blur_position}


# ---------------------------------------------------------------- writing

def _clear_keys(o):
    ad = o.animation_data
    if ad and ad.action:
        act = ad.action
        ad.action = None
        if act.users == 0 and act.get(RECORD):
            bpy.data.actions.remove(act)


def _set_keys(o, keys):
    """keys: frames, at (flat), turn (flat), hold: indexes of keys that hold until the next one."""
    n = len(keys["frames"])
    _clear_keys(o)
    act = bpy.data.actions.new(f"{o.name} (space)")
    act[RECORD] = True
    slot = act.slots.new("OBJECT", o.name)
    ad = o.animation_data_create()
    ad.action = act
    ad.action_slot = slot
    bag = anim_utils.action_ensure_channelbag_for_slot(act, slot)
    enum = bpy.types.Keyframe.bl_rna.properties["interpolation"].enum_items
    way = np.full(n, enum["LINEAR"].value, np.int32)
    way[keys["hold"]] = enum["CONSTANT"].value
    frames = np.asarray(keys["frames"], np.float32)
    for (path, size), flat in zip(PATHS, (keys["at"], keys["turn"])):
        values = np.asarray(flat, np.float64).reshape(n, size)
        for i in range(size):
            fc = bag.fcurves.new(path, index=i)
            fc.keyframe_points.add(n)
            co = np.empty(n * 2, np.float32)
            co[0::2], co[1::2] = frames, values[:, i]
            fc.keyframe_points.foreach_set("co", co)
            fc.keyframe_points.foreach_set("interpolation", way)
            fc.update()


def _write_anchor(o, row):
    o.rotation_mode = "QUATERNION"
    if row.get("keys"):
        _set_keys(o, row["keys"])
    else:
        _clear_keys(o)
    o.location, o.rotation_quaternion, o.scale = row["at"], row["turn"], row["scale"]
    o[WROTE], o[KEYS] = _now(o), _digest(o)


def _may_hang(name, anchors, staying):
    o = _obj(name)
    if o.get(ID) is not None:
        raise OpError(f"{name} marks a place itself; use in to put one place inside another")
    if o.library or (o.data and o.library):
        raise OpError(f"{name} is linked from another file; put its collection instance in the place instead")
    if o.parent is not None and o.parent.get(ID) is None:
        raise OpError(f"{name} hangs from {o.parent.name}; give that one, and {name} comes along")
    if staying:
        if _locked(o):
            raise OpError(f"{name} is locked ({', '.join(_locked(o))}), so its numbers can't be changed to keep it where it is")
        if o.animation_data and (o.animation_data.action or o.animation_data.nla_tracks or o.animation_data.drivers):
            raise OpError(f"{name} is animated; its keys would have to be rewritten to keep it where it is. Leave stay out: it keeps its own numbers inside the place")
    return o


def op_space_write(args):
    """All of it or nothing: every check comes before the first change."""
    scene = _scene()
    old = scene.get(RECORD)
    have = json.loads(old)["revision"] if isinstance(old, str) else 0
    if have != args["expected"]:
        raise OpError("the scene's record of places changed while this was being worked out; call again")
    anchors, _ = _anchors(scene)
    total = sum(len(r["keys"]["frames"]) * 7 for r in args["places"] if r.get("keys"))
    if total > MAX_KEYS:
        raise OpError(f"this shot needs {total} keys, more than {MAX_KEYS}; shorten the frame range")
    staying = bool(args.get("stay"))
    hang = [(_may_hang(n, anchors, staying), args["into"]) for n in args.get("hang", ())]
    cam = args.get("camera")
    was_at = None
    if cam:
        o = bpy.data.objects.get(cam)
        if o is None:
            data = bpy.data.cameras.new(cam)
            data.clip_end = max(data.clip_end, args.get("clip_end", 0))
            o = bpy.data.objects.new(cam, data)
            scene.collection.objects.link(o)
            if scene.camera is None:
                scene.camera = o
        else:
            o = _may_hang(cam, anchors, True)
            if o.type != "CAMERA":
                raise OpError(f"{cam} is not a camera")
            if any(abs(v) > 1e-9 for v in (*o.location, *o.rotation_euler)) or o.rotation_mode == "QUATERNION":
                was_at = [round(v, 4) for v in o.location]
            o.rotation_mode = "XYZ"
            o.location, o.rotation_euler = (0, 0, 0), (0, 0, 0)
        hang.append((o, args["into"]))
    seen = {o: o.matrix_world.copy() for o, _ in hang} if staying else {}
    for pid in args.get("remove", ()):
        a = anchors.pop(pid, None)
        if a is not None:
            if a.children:
                raise OpError(f"place {pid} still holds {', '.join(c.name for c in a.children[:5])}")
            _clear_keys(a)
            bpy.data.objects.remove(a)
    for row in args["places"]:
        a = anchors.get(row["id"])
        if a is None:
            a = bpy.data.objects.new(row["id"], None)
            a.empty_display_type = "ARROWS"
            a[ID] = row["id"]
            scene.collection.objects.link(a)
            anchors[row["id"]] = a
        _write_anchor(a, row)
    scene[RECORD] = args["record"]
    for o, pid in hang:
        a = anchors[pid]
        o.parent, o.parent_type = a, "OBJECT"
        o.matrix_parent_inverse.identity()
    bpy.context.view_layer.update()
    for o, m in seen.items():
        if o.name != cam:
            o.matrix_world = m
    out = {"places": {}}
    if seen:
        bpy.context.view_layer.update()
        out["shifted_m"] = max((o.matrix_world.translation - m.translation).length for o, m in seen.items())
    for pid, a in anchors.items():
        out["places"][pid] = {"object": a.name, "in_blender": [float(v) for v in a.matrix_world.translation]}
    if was_at:
        out["camera_was_at"] = was_at
    return out


# ---------------------------------------------------------------- round bodies

def _rings(radius, near):
    """Angles from the point underfoot to the far side: close together here, never more than WIDEST apart."""
    out = [near / radius]
    while out[-1] < math.pi - WIDEST:
        out.append(out[-1] + min(out[-1] * 0.12, WIDEST))
    return out[:-1] + [math.pi]


def _ball(name, radius, near, turn):
    """A sphere whose own zero is a point on its surface, +Z up there.

    Points near that zero are small numbers, so single precision keeps them to
    a fraction of a millimeter where people stand, on a planet of any size.
    turn: rows that take these axes to the body's own, for longitude and latitude.
    """
    ang = _rings(radius, near)
    k = len(ang) - 1  # the last ring is one point
    a = np.asarray(ang[:-1])[:, None]
    b = np.arange(SEG)[None, :] * (2 * math.pi / SEG)
    co = np.stack([radius * np.sin(a) * np.cos(b), radius * np.sin(a) * np.sin(b), -2 * radius * np.sin(a / 2) ** 2 * np.ones_like(b)], -1).reshape(-1, 3)
    co = np.concatenate([[[0, 0, 0]], co, [[0, 0, -2 * radius]]])
    out = co + [0, 0, radius]
    out /= np.linalg.norm(out, axis=1)[:, None]
    ring = lambda i: 1 + i * SEG + np.arange(SEG)
    nxt = np.roll(np.arange(SEG), -1)
    first, last = ring(0), ring(k - 1)
    tris = np.concatenate([np.stack([np.zeros(SEG, int), first, first[nxt]], 1), np.stack([np.full(SEG, len(co) - 1), last[nxt], last], 1)])
    quads = np.concatenate([np.stack([ring(i), ring(i + 1), ring(i + 1)[nxt], ring(i)[nxt]], 1) for i in range(k - 1)])
    loops = np.concatenate([tris.ravel(), quads.ravel()]).astype(np.int32)
    sizes = np.concatenate([np.full(len(tris), 3), np.full(len(quads), 4)])
    me = bpy.data.meshes.new(name)
    me.vertices.add(len(co))
    me.vertices.foreach_set("co", co.astype(np.float32).ravel())
    me.loops.add(len(loops))
    me.loops.foreach_set("vertex_index", loops)
    me.polygons.add(len(sizes))
    me.polygons.foreach_set("loop_start", np.concatenate([[0], np.cumsum(sizes)[:-1]]).astype(np.int32))
    me.update(calc_edges=True)
    # Longitude and latitude, as maps of planets are drawn, in the body's own axes.
    own = out @ np.asarray(turn, float).T
    u = (np.arctan2(own[:, 1], own[:, 0]) / (2 * math.pi) + 0.5)[loops]
    v = (np.arcsin(np.clip(own[:, 2], -1, 1)) / math.pi + 0.5)[loops]
    start = np.concatenate([[0], np.cumsum(sizes)[:-1]])
    low = np.repeat(np.minimum.reduceat(u, start), sizes)
    high = np.repeat(np.maximum.reduceat(u, start), sizes)
    u = np.where((high - low > 0.5) & (u < 0.5), u + 1, u)  # faces across the date line
    uv = me.uv_layers.new(name="LongitudeLatitude")
    uv.data.foreach_set("uv", np.stack([u, v], 1).astype(np.float32).ravel())
    me.shade_smooth()
    me.normals_split_custom_set_from_vertices(out.astype(np.float32))
    return me


def _band(name, inner, outer):
    """A flat ring. Its UV runs from the inner edge (0) to the outer (1)."""
    r = np.linspace(inner, outer, 9)
    n = SEG * 2
    b = np.arange(n) * (2 * math.pi / n)
    co = np.stack([np.outer(r, np.cos(b)), np.outer(r, np.sin(b)), np.zeros((len(r), n))], -1).reshape(-1, 3)
    i = np.arange(n)
    j = np.roll(i, -1)
    faces = np.concatenate([np.stack([q * n + i, (q + 1) * n + i, (q + 1) * n + j, q * n + j], 1) for q in range(len(r) - 1)])
    me = bpy.data.meshes.new(name)
    me.from_pydata(co.tolist(), [], faces.tolist())
    uv = me.uv_layers.new(name="AcrossRing")
    row = faces // n
    turn = np.stack([i, i, i + 1, i + 1], 1)
    uv.data.foreach_set("uv", np.stack([row.ravel() / (len(r) - 1), np.tile(turn, (len(r) - 1, 1)).ravel() / n], 1).astype(np.float32).ravel())
    me.shade_smooth()
    return me


def op_space_mesh(args):
    """Give a place its ball or ring. One made earlier is replaced: its materials and everything set on the object stay."""
    scene = _scene()
    anchors, _ = _anchors(scene)
    a = anchors.get(args["into"])
    if a is None:
        raise OpError(f"place {args['into']} has no marker in this scene")
    name = args["name"]
    o = bpy.data.objects.get(name)
    if o is not None and (o.type != "MESH" or o.data.get(RECORD) is None):
        raise OpError(f"{name} exists and was not made by space_body; choose another name")
    if o is not None and o.data.get(RECORD) != _shape(o.data):
        raise OpError(f"the mesh of {name} was changed by hand since it was made; rename it to keep it, or delete it, and call again")
    made = o is None
    if args["shape"] == "ball":
        me = _ball(name, args["radius"], args["near"], args["turn"])
    else:
        me = _band(name, args["inner"], args["outer"])
    me[RECORD] = _shape(me)
    if made:
        o = bpy.data.objects.new(name, me)
        scene.collection.objects.link(o)
    else:
        for m in o.data.materials:
            me.materials.append(m)
        was, o.data = o.data, me
        if was.users == 0:
            bpy.data.meshes.remove(was)
    o.parent, o.parent_type = a, "OBJECT"
    o.matrix_parent_inverse.identity()
    # From the place down to the ground, or up from the middle. Whatever an artist added stays added.
    o.location.z += args.get("drop", 0.0) - o.get("bgmcp_drop", 0.0)
    o["bgmcp_drop"] = args.get("drop", 0.0)
    bpy.context.view_layer.update()
    return {"object": o.name, "made": made, "faces": len(o.data.polygons)}


def _shape(me):
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", co)
    return hashlib.sha256(co.tobytes()).hexdigest()[:24]


OPS = {"space_read": op_space_read, "space_write": op_space_write, "space_mesh": op_space_mesh}
