"""Animation and rigging as fixed operations (Blender 5.x slotted actions).

Armatures from a bone list, automatic skin weights, posed bone keys, keys on
any typed setting, shape keys, NLA strips, baking constraints and IK to keys
for game export, and camera turntables. Same rules as ops.py: bounded
arguments, checks before changes, no eval or exec.
"""

import math

import bpy
import mathutils
from bpy_extras import anim_utils

from .ops import LOCKS, OpError, _locked, _name, _num, _obj, _scene, _vec
from .ops_rna import _BEYOND_SOFT, _convert, _resolve

MAX_BONES = 256
MAX_KEYS = 4096
INTERP = ("CONSTANT", "LINEAR", "BEZIER", "SINE", "QUAD", "CUBIC", "QUART", "QUINT",
          "EXPO", "CIRC", "BACK", "BOUNCE", "ELASTIC")
EASING = ("AUTO", "EASE_IN", "EASE_OUT", "EASE_IN_OUT")
FRAME_LIMIT = 1_048_574


def _frame(v, label):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or abs(v) > FRAME_LIMIT:
        raise OpError(f"{label} must be a frame number")
    return float(v)


def _armature(name):
    o = _obj(name)
    if o.type != "ARMATURE":
        raise OpError(f"{name} is not an armature")
    return o


def _channelbag(idb):
    ad = idb.animation_data
    if ad is None or ad.action is None:
        return None
    return anim_utils.action_get_channelbag_for_slot(ad.action, ad.action_slot)


def _fcurves(idb, data_path=None):
    cb = _channelbag(idb)
    if cb is None:
        return []
    return [f for f in cb.fcurves if data_path is None or f.data_path == data_path]


def _style(fcs, frames, interp, easing, cycle):
    """Style the keys at these frames. `frames` is a set for every curve given, or
    {data path: set} to touch only the curves that got new keys, each at its own frames."""
    for f in fcs:
        at = frames.get(f.data_path) if isinstance(frames, dict) else frames
        if isinstance(frames, dict) and at is None:
            continue  # motion this call did not key: its handles and loops are someone's work
        for k in f.keyframe_points:
            if at is None or any(abs(k.co.x - fr) < 1e-4 for fr in at):
                if interp:
                    k.interpolation = interp
                if easing:
                    k.easing = easing
        if cycle and not any(m.type == "CYCLES" for m in f.modifiers):
            f.modifiers.new("CYCLES")
        f.update()


def _check_style(args):
    interp = args.get("interpolation")
    if interp is not None and interp not in INTERP:
        raise OpError(f"interpolation must be one of: {', '.join(INTERP)}")
    easing = args.get("easing")
    if easing is not None and easing not in EASING:
        raise OpError(f"easing must be one of: {', '.join(EASING)}")
    return interp, easing, bool(args.get("cycle"))


# ------------------------------------------------------------- armatures

def op_armature_new(args):
    name = _name(args)
    if name in bpy.data.objects:
        raise OpError(f"an object named {name} already exists")
    bones = args.get("bones")
    if not isinstance(bones, list) or not 1 <= len(bones) <= MAX_BONES:
        raise OpError(f"bones must list 1 to {MAX_BONES} bones")
    seen, plan = set(), []
    for i, b in enumerate(bones):
        if not isinstance(b, dict):
            raise OpError(f"bones[{i}] must be an object")
        bn = _name(b, "name")
        if bn in seen:
            raise OpError(f"bones[{i}]: duplicate bone name {bn}")
        head = _vec(b, "head", None)
        tail = _vec(b, "tail", None)
        if (mathutils.Vector(head) - mathutils.Vector(tail)).length < 1e-4:
            raise OpError(f"bones[{i}]: head and tail must differ")
        parent = b.get("parent")
        if parent is not None and parent not in seen:
            raise OpError(f"bones[{i}]: parent {parent!r} must be listed earlier")
        roll = _num(b, "roll_deg", 0, -360, 360)
        plan.append((bn, head, tail, parent, bool(b.get("connect")), roll, b.get("deform", True) is not False))
        seen.add(bn)
    loc = _vec(args, "location", [0, 0, 0])
    arm = bpy.data.armatures.new(name)
    o = bpy.data.objects.new(name, arm)
    _scene().collection.objects.link(o)
    o.location = loc
    vl = bpy.context.view_layer
    prev = vl.objects.active
    try:
        if bpy.context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        vl.objects.active = o
        bpy.ops.object.mode_set(mode="EDIT")
        for bn, head, tail, parent, connect, roll, deform in plan:
            eb = arm.edit_bones.new(bn)
            eb.head, eb.tail, eb.roll, eb.use_deform = head, tail, math.radians(roll), deform
            if parent:
                eb.parent = arm.edit_bones[parent]
                eb.use_connect = connect
        bpy.ops.object.mode_set(mode="OBJECT")
    except Exception:
        if bpy.context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        bpy.data.objects.remove(o)
        bpy.data.armatures.remove(arm)
        raise
    finally:
        if prev is not None and prev.name in vl.objects:
            vl.objects.active = prev
    if args.get("show_in_front", True):
        o.show_in_front = True
    return {"name": o.name, "bones": [b.name for b in arm.bones]}


def op_rig_bind(args):
    rig = _armature(_name(args, "armature"))
    names = args.get("meshes")
    if not isinstance(names, list) or not 1 <= len(names) <= 64:
        raise OpError("meshes must list 1 to 64 mesh objects")
    meshes = [_obj(n) for n in names]
    for m in meshes:
        if m.type != "MESH":
            raise OpError(f"{m.name} is not a mesh")
        if any(md.type == "ARMATURE" for md in m.modifiers):
            raise OpError(f"{m.name} is already bound to an armature")
    kind = {"auto": "ARMATURE_AUTO", "envelope": "ARMATURE_ENVELOPE", "empty": "ARMATURE_NAME"}.get(args.get("weights", "auto"))
    if kind is None:
        raise OpError("weights must be auto, envelope or empty")
    vl = bpy.context.view_layer
    state = {m.name: (m.parent, m.matrix_world.copy(), {g.name for g in m.vertex_groups}) for m in meshes}
    try:
        for o in vl.objects:
            o.select_set(False)
        for m in meshes:
            m.select_set(True)
        rig.select_set(True)
        vl.objects.active = rig
        with bpy.context.temp_override(active_object=rig, object=rig, selected_objects=meshes + [rig],
                                       selected_editable_objects=meshes + [rig]):
            r = bpy.ops.object.parent_set(type=kind)
        if "FINISHED" not in r:
            raise OpError("binding failed")
    except (RuntimeError, OpError) as e:
        for m in meshes:
            parent, mw, groups = state[m.name]
            for md in [md for md in m.modifiers if md.type == "ARMATURE" and md.object == rig]:
                m.modifiers.remove(md)
            for g in [g for g in m.vertex_groups if g.name not in groups]:
                m.vertex_groups.remove(g)
            m.parent = parent
            m.matrix_world = mw
        raise OpError(f"could not bind: {str(e)[:300]}")
    report = {}
    for m in meshes:
        idx = {g.index: g.name for g in m.vertex_groups}
        counts = {b.name: 0 for b in rig.data.bones if b.use_deform}
        unweighted = 0
        for v in m.data.vertices:
            got = False
            for g in v.groups:
                if g.weight > 0.01 and idx.get(g.group) in counts:
                    counts[idx[g.group]] += 1
                    got = True
            unweighted += not got
        report[m.name] = {"weighted": counts, "unweighted_vertices": unweighted}
    out = {"armature": rig.name, "weights": args.get("weights", "auto"), "meshes": report}
    if kind == "ARMATURE_AUTO" and any(r["unweighted_vertices"] for r in report.values()):
        out["warning"] = "some vertices got no weight (bones may sit outside the mesh); they will not move"
    return out


def _way(v):
    """A direction in the world in words: up, -Y, or "-Y and up" when it is halfway."""
    parts = sorted(zip(map(abs, v), v, "XYZ"), reverse=True)
    words = [{"Z": "up" if x > 0 else "down"}.get(axis, f"{'+' if x > 0 else '-'}{axis}") for size, x, axis in parts if size > 0.45]
    return " and ".join(words[:2])


def _turning(rig, bones):
    """Which way a bone's tip goes for a turn of more than 0 degrees, from the rest pose: {what happens: [bones]}."""
    out, world = {}, rig.matrix_world.to_3x3()
    for name in bones:
        rest = (world @ rig.data.bones[name].matrix_local.to_3x3()).normalized()
        text = f"X moves the tip to {_way(rest.col[2])}, Z to {_way(-rest.col[0])}, Y twists"
        out.setdefault(text, []).append(name)
    return out


def op_pose_keys(args):
    rig = _armature(_name(args, "armature"))
    if rig.library is not None or (rig.override_library and rig.override_library.is_system_override):
        raise OpError("pose_keys requires an editable local armature")
    ad = rig.animation_data
    action = ad.action if ad else None
    linked = action is not None and action.library is not None
    if linked and not args.get("copy_linked_action"):
        raise OpError("active action is linked; set copy_linked_action to make a local copy")
    action_name = _name(args, "action", required=False)
    keys = args.get("keys")
    if not isinstance(keys, list) or not 1 <= len(keys) <= 512:
        raise OpError("keys must list 1 to 512 poses")
    interp, easing, cycle = _check_style(args)
    plan = []
    total = 0
    for i, k in enumerate(keys):
        if not isinstance(k, dict) or not isinstance(k.get("bones"), dict):
            raise OpError(f"keys[{i}] needs frame and bones")
        fr = _frame(k.get("frame"), f"keys[{i}].frame")
        for bn, t in k["bones"].items():
            if bn not in rig.pose.bones:
                have = [b.name for b in rig.pose.bones]
                raise OpError(f"keys[{i}]: no bone named {bn!r}. {rig.name} has {', '.join(have[:60])}{f' and {len(have) - 60} more' if len(have) > 60 else ''}")
            if not isinstance(t, dict) or not t or set(t) - {"rotation_deg", "location", "scale"}:
                raise OpError(f"keys[{i}].{bn} takes rotation_deg, location and/or scale")
            rot = _vec(t, "rotation_deg", None, -36000, 36000) if "rotation_deg" in t else None
            loc = _vec(t, "location", None, -1e4, 1e4) if "location" in t else None
            scl = _vec(t, "scale", None, -1e3, 1e3) if "scale" in t else None
            plan.append((fr, bn, rot, loc, scl))
            total += 1
    if total > MAX_KEYS:
        raise OpError(f"at most {MAX_KEYS} bone keys per call")
    if linked:
        slot = getattr(ad, "action_slot", None)
        local = action.copy()
        try:
            ad.action = local
            if ad.action != local:
                raise OpError("Blender refused the copied action")
            if slot is not None:
                ad.action_slot = next(s for s in local.slots if s.identifier == slot.identifier)
        except (AttributeError, RuntimeError, StopIteration, TypeError) as exc:
            if ad.action == local:
                ad.action = action
                if slot is not None:
                    ad.action_slot = slot
            bpy.data.actions.remove(local)
            raise OpError("could not assign a local copy of the active action") from exc
    before = {f.data_path for f in _fcurves(rig)}
    fresh = [bn for bn in dict.fromkeys(bn for _, bn, rot, _, _ in plan if rot is not None)
             if rig.pose.bones[bn].path_from_id("rotation_euler") not in before]
    frames, keyed = set(), {}
    for fr, bn, rot, loc, scl in plan:
        pb = rig.pose.bones[bn]
        for prop, given in (("rotation_euler", rot), ("location", loc), ("scale", scl)):
            if given is not None:
                keyed.setdefault(pb.path_from_id(prop), set()).add(fr)
        if rot is not None:
            pb.rotation_mode = "XYZ"
            pb.rotation_euler = [math.radians(a) for a in rot]
            pb.keyframe_insert("rotation_euler", frame=fr)
        if loc is not None:
            pb.location = loc
            pb.keyframe_insert("location", frame=fr)
        if scl is not None:
            pb.scale = scl
            pb.keyframe_insert("scale", frame=fr)
        frames.add(fr)
    _style(_fcurves(rig), keyed, interp, easing, cycle)
    if action_name:
        rig.animation_data.action.name = action_name
    act = rig.animation_data.action
    out = {"armature": rig.name, "action": act.name, "keys": total,
           "frames": [min(frames), max(frames)], "channels": len(_fcurves(rig))}
    if fresh:  # said once, when a bone gets its first turn
        out["positive_turns"] = _turning(rig, fresh[:24])
    return out


# ------------------------------------------------------------- keys on any setting

def op_animate(args):
    _BEYOND_SOFT[0] = bool(args.get("beyond_soft"))
    owner = _resolve(args.get("target", ""))
    if not hasattr(owner, "bl_rna") or isinstance(owner, bpy.types.bpy_prop_collection):
        raise OpError("target must be a single item")
    prop = args.get("prop")
    if isinstance(prop, str) and prop not in owner.bl_rna.properties and hasattr(owner, "keys") and prop in owner.keys():
        return _animate_custom(owner, prop, args)
    if not isinstance(prop, str) or prop not in owner.bl_rna.properties:
        raise OpError(f"{args.get('target')} has no setting {prop!r}")
    p = owner.bl_rna.properties[prop]
    if not p.is_animatable or p.type not in ("BOOLEAN", "INT", "FLOAT", "ENUM"):
        raise OpError(f"{prop} cannot be animated")
    keys = args.get("keys")
    if not isinstance(keys, list) or not 1 <= len(keys) <= MAX_KEYS:
        raise OpError(f"keys must list 1 to {MAX_KEYS} [frame, value] pairs")
    index = args.get("index")
    n = p.array_length or 0
    if index is not None and (isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < max(n, 1)):
        raise OpError(f"index must be 0 to {max(n, 1) - 1}")
    interp, easing, cycle = _check_style(args)
    plan = []
    for i, k in enumerate(keys):
        if not isinstance(k, list) or len(k) != 2:
            raise OpError(f"keys[{i}] must be [frame, value]")
        fr = _frame(k[0], f"keys[{i}][0]")
        if index is not None and n:
            v = _convert_one(p, k[1], f"keys[{i}][1]")
        else:
            v = _convert(p, k[1], f"keys[{i}][1]")
        plan.append((fr, v))
    try:
        path = owner.path_from_id(prop)
        idb = owner.id_data
    except (ValueError, AttributeError):
        raise OpError("that setting cannot hold keyframes")
    if idb is None:
        raise OpError("that setting cannot hold keyframes")
    old = getattr(owner, prop)
    old = list(old) if n else old
    lock = dict(LOCKS).get(prop) if isinstance(owner, bpy.types.Object) else None
    if lock and any(on and (index is None or index == i) and abs((v if index is not None else v[i]) - old[i]) > 1e-5
                    for _, v in plan for i, on in enumerate(getattr(owner, lock))):
        raise OpError(f"{owner.name} has {', '.join(_locked(owner))} locked in Blender, usually so that nobody moves it by accident. Nothing was changed. "
                      "Ask before unlocking it with set_props")
    for fr, v in plan:
        if index is not None and n:
            cur = list(getattr(owner, prop))
            cur[index] = v
            setattr(owner, prop, cur)
        else:
            setattr(owner, prop, v)
        owner.keyframe_insert(prop, frame=fr, index=-1 if index is None else index)
    fcs = _fcurves(idb, path)
    if index is not None:
        fcs = [f for f in fcs if f.array_index == index]
    _style(fcs, {fr for fr, _ in plan}, interp, easing, cycle)
    return {"target": args["target"], "prop": prop, "path": path, "keys": len(plan),
            "frames": [min(f for f, _ in plan), max(f for f, _ in plan)], "curves": len(fcs)}


def _animate_custom(owner, prop, args):
    """Key a custom property, such as a rig slider, inside its own limits."""
    from .ops_drive import prop_path
    path, _, tail = prop_path(owner, prop, "target")
    old = owner[prop]
    if hasattr(old, "__len__"):
        raise OpError(f"{prop} is a list; only single numbers can be keyed")
    ui = owner.id_properties_ui(prop).as_dict() if not isinstance(old, bool) else {}
    keys = args.get("keys")
    if not isinstance(keys, list) or not 1 <= len(keys) <= MAX_KEYS:
        raise OpError(f"keys must list 1 to {MAX_KEYS} [frame, value] pairs")
    interp, easing, cycle = _check_style(args)
    plan = []
    for i, k in enumerate(keys):
        if not isinstance(k, list) or len(k) != 2:
            raise OpError(f"keys[{i}] must be [frame, value]")
        v = k[1]
        if isinstance(old, bool) != isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or (isinstance(old, int) and v != int(v)):
            raise OpError(f"keys[{i}][1] does not fit {prop}, which is {type(old).__name__}")
        if not ui.get("min", -math.inf) <= v <= ui.get("max", math.inf):
            raise OpError(f"keys[{i}][1] must be between {ui['min']} and {ui['max']}")
        plan.append((_frame(k[0], f"keys[{i}][0]"), type(old)(v)))
    for fr, v in plan:
        owner[prop] = v
        owner.keyframe_insert(tail, frame=fr)
    fcs = _fcurves(owner.id_data, path)
    _style(fcs, {fr for fr, _ in plan}, interp, easing, cycle)
    return {"target": args["target"], "prop": prop, "path": path, "keys": len(plan),
            "frames": [min(f for f, _ in plan), max(f for f, _ in plan)], "curves": len(fcs)}


def _convert_one(p, v, label):
    from .ops_rna import _scalar
    if p.type == "BOOLEAN":
        if not isinstance(v, bool):
            raise OpError(f"{label} must be true or false")
        return v
    return _scalar(p, v, label)


# ------------------------------------------------------------- shape keys

def op_shape_key(args):
    o = _obj(_name(args, "object"))
    if o.type != "MESH":
        raise OpError("shape keys here need a mesh")
    key_name = _name(args, "name")
    offset = mathutils.Vector(_vec(args, "offset", [0, 0, 0], -100, 100))
    scale = _num(args, "scale", 1.0, 0.0, 100.0)
    region = args.get("region")
    group = args.get("vertex_group")
    if region is not None:
        lo = mathutils.Vector(_vec(region, "min", None))
        hi = mathutils.Vector(_vec(region, "max", None))
        if any(lo[i] > hi[i] for i in range(3)):
            raise OpError("region min must be below max on every axis")
    if group is not None and group not in o.vertex_groups:
        raise OpError(f"{o.name} has no vertex group {group!r}")
    soft = _num(args, "falloff", 0.0, 0.0, 100.0)
    value = _num(args, "value", 0.0, 0.0, 1.0)
    sk = o.data.shape_keys
    if sk is not None and key_name in sk.key_blocks:
        raise OpError(f"{o.name} already has a shape key {key_name!r}")
    mw = o.matrix_world
    inv = mw.inverted_safe()
    gi = o.vertex_groups[group].index if group is not None else None
    basis = sk.reference_key.data if sk else o.data.vertices
    center = None
    moved = 0
    pts = []
    for i, v in enumerate(o.data.vertices):
        w = 1.0
        if gi is not None:
            w = next((g.weight for g in v.groups if g.group == gi), 0.0)
        if region is not None:
            p = mw @ basis[i].co
            d = max(max(lo[a] - p[a], 0, p[a] - hi[a]) for a in range(3))
            if d > 0:
                w *= max(0.0, 1 - d / soft) if soft > 0 else 0.0
        if w > 0:
            pts.append((i, w))
    if not pts:
        raise OpError("no vertices are inside the region or vertex group")
    if sk is None:
        o.shape_key_add(name="Basis", from_mix=False)
    kb = o.shape_key_add(name=key_name, from_mix=False)
    if scale != 1.0:
        center = sum((mw @ basis[i].co for i, _ in pts), mathutils.Vector()) / len(pts)
    for i, w in pts:
        p = mw @ basis[i].co
        target = p + offset
        if center is not None:
            target = center + (p - center) * scale + offset
        kb.data[i].co = inv @ p.lerp(target, w)
        moved += 1
    kb.value = value
    return {"object": o.name, "shape_key": kb.name, "moved_vertices": moved,
            "keys": [b.name for b in o.data.shape_keys.key_blocks],
            "animate_with": {"target": f"shape_keys/{o.data.shape_keys.name}/key_blocks/{kb.name}", "prop": "value"}}


# ------------------------------------------------------------- NLA and baking

def op_nla_strip(args):
    o = _obj(_name(args, "object"))
    act_name = _name(args, "action")
    act = bpy.data.actions.get(act_name)
    if act is None:
        raise OpError(f"no action named {act_name!r}")
    start = _frame(args.get("start", act.frame_range[0]), "start")
    repeat = _num(args, "repeat", 1.0, 0.1, 1000)
    scale = _num(args, "scale", 1.0, 0.01, 100)
    blend = args.get("blend", "REPLACE")
    if blend not in ("REPLACE", "COMBINE", "ADD", "SUBTRACT", "MULTIPLY"):
        raise OpError("blend must be REPLACE, COMBINE, ADD, SUBTRACT or MULTIPLY")
    extra = args.get("extrapolation", "HOLD_FORWARD")
    if extra not in ("HOLD", "HOLD_FORWARD", "NOTHING"):
        raise OpError("extrapolation must be HOLD, HOLD_FORWARD or NOTHING")
    track_name = args.get("track")
    ad = o.animation_data or o.animation_data_create()
    track = ad.nla_tracks.get(track_name) if track_name else None
    made_track = track is None
    if track is None:
        track = ad.nla_tracks.new()
        if track_name:
            track.name = _name(args, "track")
    try:
        st = track.strips.new(act.name, int(start), act)
        st.scale, st.repeat, st.blend_type, st.extrapolation = scale, repeat, blend, extra
    except RuntimeError as e:
        if made_track:
            ad.nla_tracks.remove(track)
        raise OpError(f"could not add the strip: {e} (strips on one track cannot overlap)")
    if args.get("clear_active", True) and ad.action == act:
        ad.action = None
    return {"object": o.name, "track": track.name, "strip": st.name,
            "frames": [st.frame_start, st.frame_end], "tracks": [t.name for t in ad.nla_tracks]}


def op_bake_anim(args):
    o = _obj(_name(args, "object"))
    start = int(_frame(args.get("start", _scene().frame_start), "start"))
    end = int(_frame(args.get("end", _scene().frame_end), "end"))
    if end < start or end - start > 20000:
        raise OpError("end must be after start, at most 20000 frames")
    step = int(_num(args, "step", 1, 1, 100))
    types = {"POSE"} if o.type == "ARMATURE" else {"OBJECT"}
    if args.get("object_too") and o.type == "ARMATURE":
        types.add("OBJECT")
    vl = bpy.context.view_layer
    prev = vl.objects.active
    vl.objects.active = o
    try:
        with bpy.context.temp_override(active_object=o, object=o, selected_objects=[o], selected_editable_objects=[o]):
            r = bpy.ops.nla.bake(frame_start=start, frame_end=end, step=step, only_selected=False,
                                 visual_keying=True, clear_constraints=bool(args.get("clear_constraints", True)),
                                 use_current_action=False, clean_curves=bool(args.get("clean", True)), bake_types=types)
    except RuntimeError as e:
        raise OpError(f"bake failed: {str(e)[:300]}")
    finally:
        if prev is not None and prev.name in vl.objects:
            vl.objects.active = prev
    if "FINISHED" not in r:
        raise OpError("bake did nothing")
    act = o.animation_data.action
    if args.get("action"):
        act.name = _name(args, "action")
    return {"object": o.name, "action": act.name, "frames": [start, end], "channels": len(_fcurves(o))}


def op_turntable(args):
    target = _obj(_name(args, "target"))
    cam_name = args.get("camera")
    cam = _obj(cam_name) if cam_name else _scene().camera
    if cam is None or cam.type != "CAMERA":
        raise OpError("needs a camera (set_camera first, or name one)")
    start = int(_frame(args.get("start", 1), "start"))
    frames = int(_num(args, "frames", 120, 2, 20000))
    turns = _num(args, "turns", 1.0, -100, 100)
    pivot_name = f"{target.name}Turntable"
    if pivot_name in bpy.data.objects:
        raise OpError(f"{pivot_name} already exists")
    # Transforms set earlier in this session (set_camera, transform) are only in
    # matrix_world after a depsgraph update.
    bpy.context.view_layer.update()
    piv = bpy.data.objects.new(pivot_name, None)
    _scene().collection.objects.link(piv)
    piv.location = target.matrix_world.translation
    bpy.context.view_layer.update()
    mw = cam.matrix_world.copy()
    cam.parent = piv
    cam.matrix_parent_inverse = piv.matrix_world.inverted()
    cam.matrix_world = mw
    bpy.context.view_layer.update()
    piv.rotation_euler = (0, 0, 0)
    piv.keyframe_insert("rotation_euler", index=2, frame=start)
    piv.rotation_euler = (0, 0, math.tau * turns)
    piv.keyframe_insert("rotation_euler", index=2, frame=start + frames)
    _style(_fcurves(piv), None, "LINEAR", None, bool(args.get("loop", True)))
    sc = _scene()
    sc.frame_start, sc.frame_end = start, start + frames - 1
    return {"pivot": piv.name, "camera": cam.name, "frames": [start, start + frames - 1], "turns": turns}


def op_anim_info(args):
    out = {"frame_range": [_scene().frame_start, _scene().frame_end], "fps": _scene().render.fps,
           "actions": [{"name": a.name, "frames": [round(a.frame_range[0], 2), round(a.frame_range[1], 2)],
                        "users": a.users} for a in bpy.data.actions][:100]}
    name = args.get("object")
    if name:
        o = _obj(name)
        ad = o.animation_data
        d = {"name": o.name, "action": ad.action.name if ad and ad.action else None,
             "channels": len(_fcurves(o)),
             "nla": [{"track": t.name, "strips": [[s.name, s.frame_start, s.frame_end] for s in t.strips]}
                     for t in (ad.nla_tracks if ad else [])]}
        keys = {}
        for owner, idb in (("", o), ("data.", o.data), ("shape keys: ", getattr(o.data, "shape_keys", None))):
            for f in _fcurves(idb) if idb else ():
                keys.setdefault(owner + f.data_path, set()).update(round(k.co[0], 3) for k in f.keyframe_points)
        if keys:
            d["keys"] = {path: sorted(at)[:60] for path, at in sorted(keys.items())[:60]}
            if len(keys) > 60:
                d["more_keyed_settings"] = len(keys) - 60
        if o.type == "ARMATURE":
            d["bones"] = [{"name": b.name, "parent": b.parent.name if b.parent else None} for b in o.data.bones][:MAX_BONES]
        if o.type == "MESH" and o.data.shape_keys:
            d["shape_keys"] = {b.name: round(b.value, 3) for b in o.data.shape_keys.key_blocks}
            d["shape_key_channels"] = len(_fcurves(o.data.shape_keys))
        d["constraints"] = [c.name for c in o.constraints]
        out["object"] = d
    return out


OPS = {
    "armature_new": op_armature_new,
    "rig_bind": op_rig_bind,
    "pose_keys": op_pose_keys,
    "animate": op_animate,
    "shape_key": op_shape_key,
    "nla_strip": op_nla_strip,
    "bake_anim": op_bake_anim,
    "turntable": op_turntable,
    "anim_info": op_anim_info,
}
