"""Drivers without formulas, custom properties and a pose library.

A driver here adds, averages or picks the smallest or largest of what it reads
and passes the result through a curve of [in, out] points. That covers what rigs
need (a slider that bends a finger, a door that opens as someone comes near) with
no Python: scripted drivers are never made. Poses are Blender's own pose assets,
so they also show up in Blender's asset shelf.
"""

import json
import math
import os
import re

import bpy
import mathutils
import numpy as np

from . import motion_math as mm
from .ops import OpError, _choice, _name, _num, _obj, _path, _scene
from .ops_anim import _armature, _frame
from .ops_rna import BLOCKED_PROPS, PATH_SUBTYPES, _resolve
from .outputs import staged

PROP_NAME = r"^[A-Za-z][A-Za-z0-9_ .\-]{0,62}$"
OURS = ("bgmcp_", "cycles", "rigify")
CHANNELS = ("LOC_X", "LOC_Y", "LOC_Z", "ROT_X", "ROT_Y", "ROT_Z", "SCALE_X", "SCALE_Y", "SCALE_Z", "SCALE_AVG")
COMBINE = {"average": "AVERAGE", "sum": "SUM", "min": "MIN", "max": "MAX"}
MAX_POINTS = 64
POSE_KEY = "bgmcp_pose"


def prop_path(owner, prop, label):
    """The data path of a setting or a custom property, and what it is."""
    if not hasattr(owner, "bl_rna") or isinstance(owner, bpy.types.bpy_prop_collection):
        raise OpError(f"{label} must be a single item")
    if not isinstance(prop, str) or not prop:
        raise OpError(f"{label} needs prop, the name of a setting or a custom property")
    rna = owner.bl_rna.properties.get(prop)
    if rna is not None and prop != "rna_type":
        if prop in BLOCKED_PROPS or getattr(rna, "subtype", "") in PATH_SUBTYPES:
            raise OpError(f"{prop} holds a file path or code and cannot be used here")
        if rna.type not in ("BOOLEAN", "INT", "FLOAT", "ENUM"):
            raise OpError(f"{prop} is not a number")
        tail = prop
    elif re.match(PROP_NAME, prop) and hasattr(owner, "keys") and prop in owner.keys():
        rna, tail = None, f'["{prop}"]'
        v = owner[prop]
        if isinstance(v, str) or not (isinstance(v, (int, float)) or hasattr(v, "__len__")):
            raise OpError(f"{prop} is not a number")
    else:
        raise OpError(f"{label} has no setting or custom property {prop!r}")
    try:
        base = owner.path_from_id() if not isinstance(owner, bpy.types.ID) else ""
    except (ValueError, AttributeError):
        raise OpError(f"{label} cannot be animated")
    return (base + tail if tail.startswith("[") else f"{base}.{tail}" if base else tail), rna, tail


def drive(idb, path, index, sources, combine="SUM", points=None, smooth=False):
    """Make a driver on idb. sources are (id, data path) pairs."""
    ad = idb.animation_data or idb.animation_data_create()
    old = ad.drivers.find(path, index=max(index, 0))
    if old is not None:
        ad.drivers.remove(old)
    fc = ad.drivers.new(path, index=max(index, 0))
    fc.driver.type = combine
    for i, src in enumerate(sources):
        v = fc.driver.variables.new()
        v.name = f"v{i + 1}"
        if callable(src):
            src(v)
        else:
            v.type = "SINGLE_PROP"
            v.targets[0].id_type = src[0].id_type
            v.targets[0].id = src[0]
            v.targets[0].data_path = src[1]
    shape(fc, points or [[0, 0], [1, 1]], smooth, points is None)
    return fc


def shape(fc, points, smooth, open_ended):
    for m in list(fc.modifiers):
        fc.modifiers.remove(m)
    fc.keyframe_points.clear()
    fc.keyframe_points.add(len(points))
    for k, (x, y) in zip(fc.keyframe_points, points):
        k.co = (x, y)
        k.interpolation = "BEZIER" if smooth else "LINEAR"
        k.handle_left_type = k.handle_right_type = "AUTO_CLAMPED"
    fc.extrapolation = "LINEAR" if open_ended else "CONSTANT"
    fc.update()


# ------------------------------------------------------------- drivers

def _source(entry, where):
    """One thing to read: (setter for the variable, unit, (id, path) it reads, the object whose place it reads)."""
    if not isinstance(entry, dict):
        raise OpError(f"{where} must be an object")
    kinds = [k for k in ("target", "object", "distance", "angle") if k in entry]
    if len(kinds) != 1:
        raise OpError(f"{where} needs exactly one of target, object, distance or angle")
    kind = kinds[0]
    allowed = {"target": {"target", "prop", "index"}, "object": {"object", "bone", "channel", "space"}}.get(kind, {kind})
    if set(entry) - allowed:
        raise OpError(f"{where}: {', '.join(sorted(set(entry) - allowed))} does not go with {kind}")
    if kind == "target":
        owner = _resolve(entry["target"])
        path, rna, _ = prop_path(owner, entry.get("prop"), where)
        value = getattr(owner, entry["prop"]) if rna is not None else owner[entry["prop"]]
        size = len(value) if hasattr(value, "__len__") and not isinstance(value, (str, set)) else 0
        i = entry.get("index")
        if size:
            if isinstance(i, bool) or not isinstance(i, int) or not 0 <= i < size:
                raise OpError(f"{where}: {entry['prop']} has {size} parts; give index 0 to {size - 1}")
            path += f"[{i}]"
        elif i is not None:
            raise OpError(f"{where}: {entry['prop']} is one number, so leave index out")
        idb = owner.id_data

        def single(v):
            v.type = "SINGLE_PROP"
            v.targets[0].id_type = idb.id_type
            v.targets[0].id = idb
            v.targets[0].data_path = path
        return single, _unit(rna), (idb, path), None

    def spot(text, label):
        o, bone = _spot(text, label)

        def put(t):
            t.id = o
            if bone:
                t.bone_target = bone
        return o, put
    if kind == "object":
        o = _obj(_name(entry, "object"))
        bone = _name(entry, "bone", required=False)
        if bone is not None and (o.type != "ARMATURE" or bone not in o.pose.bones):
            raise OpError(f"{where}: {o.name} has no bone {bone!r}")
        channel = _choice(entry, "channel", None, CHANNELS)
        space = _choice(entry, "space", "local", ("local", "world"))

        def transform(v):
            v.type = "TRANSFORMS"
            t = v.targets[0]
            t.id = o
            t.bone_target = bone or ""
            t.transform_type = channel
            # for a bone, local is its turn from the rest pose; for an object Blender's
            # LOCAL_SPACE drops the object's own turn, so its channels are read instead
            t.transform_space = "WORLD_SPACE" if space == "world" else "LOCAL_SPACE" if bone else "TRANSFORM_SPACE"
        return transform, "degrees" if channel.startswith("ROT") else "meters" if channel.startswith("LOC") else "number", None, (o, bone)
    pair = entry[kind]
    if not isinstance(pair, list) or len(pair) != 2:
        raise OpError(f"{where}.{kind} takes two objects, or bones as \"Rig/bone\"")
    (a, pa), (b, pb) = spot(pair[0], f"{where}.{kind}"), spot(pair[1], f"{where}.{kind}")

    def between(v):
        v.type = "LOC_DIFF" if kind == "distance" else "ROTATION_DIFF"
        pa(v.targets[0])
        pb(v.targets[1])
    return between, "meters" if kind == "distance" else "degrees", None, None


def _spot(text, label):
    if not isinstance(text, str) or not 1 <= len(text) <= 128:
        raise OpError(f"{label} takes object names, or bones as \"Rig/bone\"")
    name, _, bone = text.partition("/")
    o = _obj(name)
    if bone and (o.type != "ARMATURE" or bone not in o.pose.bones):
        raise OpError(f"{label}: {name} has no bone {bone!r}")
    return o, bone


def _unit(rna):
    return "degrees" if rna is not None and getattr(rna, "unit", "NONE") == "ROTATION" else "meters" if rna is not None and getattr(rna, "unit", "NONE") == "LENGTH" else "number"


def _reads(idb):
    """(id, path) pairs each driver of an ID reads, by what it drives."""
    ad = getattr(idb, "animation_data", None)
    for f in ad.drivers if ad else []:
        size = _array(idb, f.data_path)
        me = f"{f.data_path}[{f.array_index}]" if size else f.data_path
        yield me, f, [(t.id, t.data_path) for v in f.driver.variables if v.type == "SINGLE_PROP" for t in v.targets if t.id]


def _array(idb, path):
    try:
        v = idb.path_resolve(path)
    except ValueError:
        return False
    return hasattr(v, "__len__") and not isinstance(v, (str, set))


def _circle(goal, sources):
    """Would driving goal from sources make a loop through drivers that exist?"""
    seen, todo = set(), [s for s in sources if s]
    while todo:
        idb, path = todo.pop()
        key = (idb.as_pointer(), path)
        if key == (goal[0].as_pointer(), goal[1]):
            return True
        if key in seen:
            continue
        seen.add(key)
        todo += [r for me, _, reads in _reads(idb) if me == path for r in reads]
    return False


def _pairs(args, key):
    rows = args.get(key)
    if rows is None:
        return None
    if not isinstance(rows, list) or not 2 <= len(rows) <= MAX_POINTS:
        raise OpError(f"{key} must list 2 to {MAX_POINTS} [in, out] pairs")
    out = []
    for i, r in enumerate(rows):
        if not isinstance(r, list) or len(r) != 2 or any(isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or abs(x) > 1e6 for x in r):
            raise OpError(f"{key}[{i}] must be [in, out], two numbers")
        if out and r[0] <= out[-1][0]:
            raise OpError(f"{key}: the in values must rise")
        out.append([float(r[0]), float(r[1])])
    return out


def _sentence(f, idb):
    kinds = []
    for v in f.driver.variables:
        t = v.targets[0]
        if v.type == "SINGLE_PROP":
            kinds.append(f"{t.id.name if t.id else '?'}: {t.data_path}")
        else:
            kinds.append(f"{v.type.lower()} " + " and ".join(f"{t.id.name if t.id else '?'}{'/' + t.bone_target if t.bone_target else ''}" for t in v.targets)
                         + (f" {t.transform_type}" if v.type == "TRANSFORMS" else ""))
    return {"drives": f.data_path + (f"[{f.array_index}]" if _array(idb, f.data_path) else ""), "how": "formula" if f.driver.type == "SCRIPTED" else f.driver.type.lower(),
            "from": kinds, "works": bool(f.driver.is_valid)}


def op_driver(args):
    action = _choice(args, "action", "add", ("add", "remove", "list"))
    owner = _resolve(args.get("target", ""))
    if action == "list":
        idb = getattr(owner, "id_data", None)
        if idb is None:
            raise OpError("target must be a single item")
        rows = [_sentence(f, idb) for _, f, _ in _reads(idb)]
        return {"target": args["target"], "drivers": rows[:200], "total": len(rows)}
    path, rna, tail = prop_path(owner, args.get("prop"), "target")
    idb = owner.id_data
    if getattr(idb, "library", None) is not None:
        raise OpError("that data is linked from another file and cannot be changed here")
    value = idb.path_resolve(path)
    size = len(value) if hasattr(value, "__len__") and not isinstance(value, (str, set)) else 0
    index = args.get("index")
    if size and (isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < size):
        raise OpError(f"{args['prop']} has {size} parts; give index 0 to {size - 1}")
    if not size and index is not None:
        raise OpError(f"{args['prop']} is one number, so leave index out")
    ad = idb.animation_data
    old = ad.drivers.find(path, index=index or 0) if ad else None
    if action == "remove":
        if old is None:
            raise OpError(f"{args['prop']} has no driver")
        ad.drivers.remove(old)
        return {"target": args["target"], "prop": args["prop"], "removed": True}
    if rna is not None and (not rna.is_animatable or rna.is_readonly):
        raise OpError(f"{args['prop']} cannot be driven")
    rows = args.get("from")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 16:
        raise OpError("from must list 1 to 16 things to read")
    if old is not None and args.get("replace") is not True:
        raise OpError(f"{args['prop']} already has a driver; pass replace true to swap it")
    got = [_source(r, f"from[{i}]") for i, r in enumerate(rows)]
    units = {g[1] for g in got}
    points = _pairs(args, "map")
    if len(units) > 1:
        raise OpError(f"from mixes {' and '.join(sorted(units))}; use one unit per driver")
    goal = (idb, f"{path}[{index}]" if size else path)
    if _circle(goal, [g[2] for g in got]):
        raise OpError("that would make a circle: the setting would end up driving itself")
    if tail in ("location", "rotation_euler", "rotation_quaternion", "scale", "delta_location", "delta_rotation_euler"):
        me = (idb, owner.name if isinstance(owner, bpy.types.PoseBone) else None)
        if any(g[3] and (g[3][0], g[3][1]) == me for g in got):
            raise OpError("that would make a circle: the object would be moved by its own movement")
    into, out_unit = next(iter(units)), _unit(rna)
    if points:
        turn = [math.radians(1) if u == "degrees" else 1.0 for u in (into, out_unit)]
        points = [[x * turn[0], y * turn[1]] for x, y in points]
    fc = drive(idb, path, index or 0, [g[0] for g in got], COMBINE[_choice(args, "combine", "average", tuple(COMBINE))],
               points, _choice(args, "between", "straight", ("straight", "smooth")) == "smooth")
    idb.update_tag()
    bpy.context.view_layer.update()
    if not fc.driver.is_valid:
        idb.animation_data.drivers.remove(fc)
        raise OpError("Blender could not work out that driver; nothing was changed")
    ev = idb.evaluated_get(bpy.context.evaluated_depsgraph_get())
    now = ev.path_resolve(path)
    now = float(now[index] if size else now) if not isinstance(now, str) else now
    out = {"target": args["target"], "prop": args["prop"], "reads_in": into, "gives": out_unit, "now": round(math.degrees(now) if out_unit == "degrees" else now, 4) if not isinstance(now, str) else now}
    if size:
        out["index"] = index
    if idb.animation_data.action and any(f.data_path == path and f.array_index == (index or 0) for f in _curves(idb)):
        out["warning"] = "this setting also has keys; the driver wins"
    return out


def _curves(idb):
    from .ops_anim import _fcurves
    return _fcurves(idb)


# ------------------------------------------------------------- custom properties

KINDS = ("number", "whole", "yes_no", "text", "color", "vector", "choice")


def _custom(owner):
    out = []
    rna = owner.bl_rna.properties
    for k in owner.keys():
        if k.startswith(("_",) + OURS) or k in rna:
            continue
        v = owner[k]
        if isinstance(v, bpy.types.ID) or hasattr(v, "keys"):
            continue
        row = {"name": k, "value": list(v)[:32] if hasattr(v, "__len__") and not isinstance(v, str) else v}
        try:
            ui = owner.id_properties_ui(k).as_dict()
        except TypeError:
            ui = {}
        for a, b in (("min", "min"), ("max", "max"), ("description", "description")):
            if ui.get(a) not in (None, "") and not (isinstance(ui[a], (int, float)) and abs(ui[a]) > 1e9):
                row[b] = ui[a]
        if ui.get("items"):
            row["options"] = [i[1] for i in ui["items"]]
        out.append(row)
    return out


def _wanted(row, i):
    where = f"set[{i}]"
    if not isinstance(row, dict) or "name" not in row:
        raise OpError(f"{where} needs a name")
    name = row["name"]
    if not isinstance(name, str) or not re.match(PROP_NAME, name) or name.startswith(OURS):
        raise OpError(f"{where}: a name starts with a letter and uses letters, digits, spaces, dots, - and _")
    v = row.get("value")
    given = row.get("kind")
    if given is not None and given not in KINDS:
        raise OpError(f"{where}: kind must be one of: {', '.join(KINDS)}")
    kind = given or ("choice" if "options" in row else "yes_no" if isinstance(v, bool) else "whole" if isinstance(v, int) else "number" if isinstance(v, float)
                     else "text" if isinstance(v, str) else "vector" if isinstance(v, list) else None)
    number = lambda x: not isinstance(x, bool) and isinstance(x, (int, float)) and math.isfinite(x) and abs(x) <= 1e9
    ui = {}
    if kind == "choice":
        opts = row.get("options")
        if not isinstance(opts, list) or not 2 <= len(opts) <= 64 or any(not isinstance(x, str) or not 1 <= len(x) <= 63 for x in opts) or len(set(opts)) != len(opts):
            raise OpError(f"{where}: options must list 2 to 64 different names")
        if v not in opts:
            raise OpError(f"{where}: value must be one of: {', '.join(opts)}")
        ui["items"] = [(f"O{n}", o, "", n) for n, o in enumerate(opts)]
        v = opts.index(v)
    elif kind == "yes_no" and isinstance(v, bool):
        pass
    elif kind == "whole" and number(v) and v == int(v):
        v = int(v)
    elif kind == "number" and number(v):
        v = float(v)
    elif kind == "text" and isinstance(v, str) and len(v) <= 4096:
        pass
    elif kind in ("vector", "color") and isinstance(v, list) and all(number(x) for x in v) and (len(v) in (3, 4) if kind == "color" else 2 <= len(v) <= 32):
        v = [float(x) for x in v]
        if kind == "color":
            ui.update(subtype="COLOR", min=0.0, max=1.0)
    else:
        raise OpError(f"{where}: value does not fit {kind or 'any kind: use a number, true or false, text or a list of numbers'}")
    for a in ("min", "max"):
        if a in row:
            if kind not in ("number", "whole", "vector") or not number(row[a]):
                raise OpError(f"{where}: {a} is a number and goes with numbers only")
            ui[a] = int(row[a]) if kind == "whole" else float(row[a])
    if "min" in ui and "max" in ui and ui["min"] >= ui["max"]:
        raise OpError(f"{where}: min must be below max")
    for x in v if isinstance(v, list) else [v] if kind in ("number", "whole") else []:
        if not ui.get("min", -math.inf) <= x <= ui.get("max", math.inf):
            raise OpError(f"{where}: value is outside min and max")
    if "description" in row:
        if not isinstance(row["description"], str) or len(row["description"]) > 200:
            raise OpError(f"{where}: description must be text of at most 200 characters")
        ui["description"] = row["description"]
    if kind != "yes_no" and kind != "choice" or kind == "choice":
        ui["default"] = v
    return name, v, ui


def put_prop(owner, name, v, ui):
    owner[name] = v
    if ui:
        owner.id_properties_ui(name).update(**ui)
    if hasattr(owner, "property_overridable_library_set"):
        owner.property_overridable_library_set(f'["{name}"]', True)


def op_custom_props(args):
    owner = _resolve(args.get("target", ""))
    if not hasattr(owner, "bl_rna") or not hasattr(owner, "id_properties_ui") or isinstance(owner, bpy.types.bpy_prop_collection):
        raise OpError("that item cannot hold custom properties; use an object, bone, mesh, material, collection, scene or other data")
    if getattr(owner.id_data, "library", None) is not None:
        raise OpError("that data is linked from another file and cannot be changed here")
    rows, gone = args.get("set", []), args.get("remove", [])
    if not isinstance(rows, list) or len(rows) > 64 or not isinstance(gone, list) or len(gone) > 64:
        raise OpError("set and remove take lists of up to 64")
    plan = [_wanted(r, i) for i, r in enumerate(rows)]
    mine = {r["name"] for r in _custom(owner)}
    for n in gone:
        if n not in mine:
            raise OpError(f"no custom property {n!r}; there are: {', '.join(sorted(mine)) or 'none'}")
    for name, _, _ in plan:
        if name in owner.bl_rna.properties:
            raise OpError(f"{name} is one of Blender's own settings; use set_props or pick another name")
    if plan or gone:
        try:
            owner.update_tag()
        except AttributeError:
            owner.id_data.update_tag()
    for n in gone:
        del owner[n]
    for name, v, ui in plan:
        if name in owner.keys():
            del owner[name]  # a new kind of value needs a fresh start
        put_prop(owner, name, v, ui)
    return {"target": args["target"], "properties": _custom(owner)}


# ------------------------------------------------------------- pose library

def _pose_action(name):
    act = bpy.data.actions.get(name)
    if act is None or POSE_KEY not in act:
        have = [a.name for a in bpy.data.actions if POSE_KEY in a]
        raise OpError(f"no pose named {name!r}. Saved poses: {', '.join(have[:30]) or 'none'}")
    return act, json.loads(act[POSE_KEY])


def _basis(pb):
    loc, rot, scl = pb.matrix_basis.decompose()
    return list(loc), list(rot), list(scl)


def _read_props(pb):
    return {r["name"]: r["value"] for r in _custom(pb) if isinstance(r["value"], (int, float)) and not isinstance(r["value"], bool)}


def _turn(pb, q):
    """Set a rotation in the channels this bone uses. Returns the channel's name."""
    if pb.rotation_mode == "QUATERNION":
        if q.dot(pb.rotation_quaternion) < 0:
            q = -q
        pb.rotation_quaternion = q
        return "rotation_quaternion"
    if pb.rotation_mode == "AXIS_ANGLE":
        axis, angle = q.to_axis_angle()
        pb.rotation_axis_angle = (angle, *axis)
        return "rotation_axis_angle"
    pb.rotation_euler = q.to_euler(pb.rotation_mode, pb.rotation_euler)
    return "rotation_euler"


def _leg(rig):
    """A size to scale moves by: leg length, or the skeleton's height without legs."""
    b = rig.data.bones
    try:
        from .ops_motion import Body
        body = Body(rig)
        return body.leg / body.skel.scale
    except OpError:
        z = [p for x in b for p in (x.head_local.length, x.tail_local.length)]
        return max(z) or 1.0


def _sides(rig):
    """The character's left, in armature space."""
    try:
        from .ops_motion import Body
        body = Body(rig)
        return body.skel.turn.T @ body.left
    except OpError:
        return np.array([1.0, 0, 0])


def _chosen(rig, given):
    from .ops_motion import CONTROL_KEY, SETTINGS
    if given is not None:
        if not isinstance(given, list) or not 1 <= len(given) <= 512:
            raise OpError("bones must list 1 to 512 bones")
        for n in given:
            if n not in rig.pose.bones:
                raise OpError(f"{rig.name} has no bone {n!r}")
        return given
    knobs = rig.pose.bones.get(SETTINGS)
    if knobs is not None and knobs.get("controls"):
        return [b.name for b in rig.data.bones if b.get(CONTROL_KEY) == 2 and b.name not in ("c_root", SETTINGS)] + [SETTINGS]
    return [b.name for b in rig.data.bones if CONTROL_KEY not in b]


def _store(name, rig_name, note, text):
    """A pose as an action with one key per channel, marked as a Blender pose asset."""
    from .ops_motion import _new_action
    act, _, bag = _new_action(name, "OBJECT", rig_name)
    for n, row in note["bones"].items():
        base = f'pose.bones["{bpy.utils.escape_identifier(n)}"].'
        for ch, vals in (("location", row["location"]), (row["channel"], row["value"]), ("scale", row["scale"])):
            for i, v in enumerate(vals):
                f = bag.fcurves.new(base + ch, index=i, group_name=n)
                f.keyframe_points.insert(1, v)
        for k, v in row.get("props", {}).items():
            bag.fcurves.new(f'{base[:-1]}["{k}"]', group_name=n).keyframe_points.insert(1, v)
    act[POSE_KEY] = json.dumps(note)
    act.use_fake_user = True
    act.asset_mark()
    act.asset_data.description = text
    act.asset_data.tags.new("pose", skip_if_exists=True)
    return act


def _save_pose(args, rig):
    name = _name(args, "name")
    old = bpy.data.actions.get(name)
    if old is not None and not (POSE_KEY in old and args.get("replace") is True):
        raise OpError(f"{name} already exists; pass replace true to save over a pose" if POSE_KEY in old else f"an action named {name} already exists")
    text = args.get("description", "")
    if not isinstance(text, str) or len(text) > 200:
        raise OpError("description must be text of at most 200 characters")
    if "frame" in args:
        _scene().frame_set(int(_frame(args["frame"], "frame")))
    bones = {}
    for n in _chosen(rig, args.get("bones")):
        pb = rig.pose.bones[n]
        loc, rot, scl = _basis(pb)
        ch = {"QUATERNION": "rotation_quaternion", "AXIS_ANGLE": "rotation_axis_angle"}.get(pb.rotation_mode, "rotation_euler")
        bones[n] = {"location": loc, "rotation": rot, "scale": scl, "channel": ch, "value": list(getattr(pb, ch)), "props": _read_props(pb)}
    if old is not None:
        bpy.data.actions.remove(old)
    act = _store(name, rig.name, {"version": 1, "size": _leg(rig), "bones": bones}, text)
    return {"pose": act.name, "bones": len(bones), "description": text}


def _mirrored(rig, note):
    """The same pose with left and right swapped, whatever way the bones are rolled."""
    left = mm.unit(_sides(rig))
    s = np.eye(3) - 2 * np.outer(left, left)
    out = {}
    for n, row in note["bones"].items():
        m = bpy.utils.flip_name(n)
        if m not in rig.data.bones or n not in rig.data.bones:
            continue
        ra, rb = (np.array(rig.data.bones[x].matrix_local.to_3x3()) for x in (n, m))
        q = np.array(mathutils.Quaternion(row["rotation"]).to_matrix())
        turn = rb.T @ s @ (ra @ q @ ra.T) @ s @ rb
        out[m] = {**row, "location": list(rb.T @ s @ ra @ np.array(row["location"])), "rotation": list(mathutils.Matrix(turn.tolist()).to_quaternion())}
    for n, row in out.items():  # switches named after a side swap too
        props = row.get("props", {})
        flip = lambda k: bpy.utils.flip_name(k) if bpy.utils.flip_name(k) in props else k
        out[n] = {**row, "props": {flip(k): -v if k in ("twist_upper", "twist_lower") else v for k, v in props.items()}}
    return {**note, "bones": out}


def _apply_pose(args, rig):
    act, note = _pose_action(_name(args, "name"))
    amount = _num(args, "amount", 1.0, 0, 1)
    if args.get("mirror") is True:
        note = _mirrored(rig, note)
    only = args.get("bones")
    if only is not None:
        only = set(_chosen(rig, only))
    use = {n: r for n, r in note["bones"].items() if n in rig.pose.bones and (only is None or n in only)}
    if not use:
        raise OpError(f"{act.name} has no bones that {rig.name} has; poses fit rigs with the same bone names")
    from .ops_motion import CONTROL_KEY, SETTINGS
    knobs = rig.pose.bones.get(SETTINGS)
    if knobs is not None:
        mine = any(CONTROL_KEY in rig.data.bones[n] for n in use)
        if mine != bool(knobs.get("controls")):
            raise OpError(f"{act.name} is a pose for the {'controls' if mine else 'skeleton'}; switch with rig_switch controls {'true' if mine else 'false'} first")
    frame = args.get("frame")
    if frame is not None:
        frame = int(_frame(frame, "frame"))
        _scene().frame_set(frame)
        if knobs is not None and knobs.get("controls"):
            from .ops_rig import control_action
            control_action(rig)
    k = _leg(rig) / note.get("size", 1.0)
    keyed = 0
    for n, row in use.items():
        pb = rig.pose.bones[n]
        loc, rot, scl = pb.matrix_basis.decompose()
        pb.location = loc.lerp(mathutils.Vector(row["location"]) * k, amount)
        pb.scale = scl.lerp(mathutils.Vector(row["scale"]), amount)
        goal = mathutils.Quaternion(row["rotation"])
        channel = _turn(pb, rot.slerp(goal if goal.dot(rot) >= 0 else -goal, amount))
        props = [p for p in row.get("props", {}) if p in pb.keys() and p != "controls"]
        for p in props:
            v = pb[p] + (row["props"][p] - pb[p]) * amount
            pb[p] = int(round(v)) if isinstance(pb[p], int) else float(v)
        if frame is not None:
            for ch in ("location", channel, "scale", *(f'["{p}"]' for p in props)):
                pb.keyframe_insert(ch, frame=frame, group=n)
                keyed += 1
    rig.update_tag()
    bpy.context.view_layer.update()
    out = {"pose": act.name, "armature": rig.name, "bones": len(use), "amount": amount}
    if len(use) < len(note["bones"]) and only is None:
        out["left_out"] = [n for n in note["bones"] if n not in use][:20]
    if frame is not None:
        out["keyed_at"] = frame
    elif rig.animation_data and rig.animation_data.action:
        out["note"] = "not keyed: the pose is lost when the frame changes. Pass frame to key it."
    return out


def _pose_file(path):
    if os.path.getsize(path) > 16 << 20:
        raise OpError("the pose file is larger than 16 MB")
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        rows = doc["poses"]
        assert doc["format"] == "blender-gpu-mcp poses" and isinstance(rows, dict) and 1 <= len(rows) <= 1000
        good = lambda v, n: isinstance(v, list) and len(v) == n and all(isinstance(x, (int, float)) and math.isfinite(x) and abs(x) < 1e6 for x in v)
        for name, p in rows.items():
            _name({"name": name})
            note = p["note"]
            assert isinstance(note["size"], (int, float)) and 0 < note["size"] < 1e6 and isinstance(p.get("description", ""), str) and 1 <= len(note["bones"]) <= 1024
            for b, r in note["bones"].items():
                _name({"name": b})
                assert good(r["location"], 3) and good(r["rotation"], 4) and good(r["scale"], 3)
                assert good(r["value"], {"rotation_euler": 3, "rotation_quaternion": 4, "rotation_axis_angle": 4}[r["channel"]])
                assert isinstance(r["props"], dict) and all(re.match(PROP_NAME, k) and good([v], 1) for k, v in r["props"].items())
    except (KeyError, TypeError, ValueError, AssertionError, AttributeError):
        raise OpError("that is not a pose file written by this tool")
    return rows


def op_pose_library(args):
    action = _choice(args, "action", None, ("save", "apply", "list", "delete", "export", "import"))
    if action in ("save", "apply"):
        rig = _armature(_name(args, "armature"))
        return _save_pose(args, rig) if action == "save" else _apply_pose(args, rig)
    saved = [a for a in bpy.data.actions if POSE_KEY in a]
    if action == "delete":
        act, _ = _pose_action(_name(args, "name"))
        name = act.name
        bpy.data.actions.remove(act)
        return {"deleted": name, "left": len(saved) - 1}
    if action == "export":
        if not saved:
            raise OpError("there are no poses to export")
        path = _path(args, "export_to", (".json",))
        with staged(path) as part, open(part, "w", encoding="utf-8") as f:
            json.dump({"format": "blender-gpu-mcp poses", "poses": {a.name: {"description": a.asset_data.description if a.asset_data else "", "note": json.loads(a[POSE_KEY])} for a in saved}}, f)
        return {"output": path, "poses": [a.name for a in saved]}
    if action == "import":
        rows = _pose_file(_path(args, "import_from", (".json",), must_exist=True))
        taken = [n for n in rows if n in bpy.data.actions]
        if taken:
            raise OpError(f"these names are taken: {', '.join(taken[:10])}")
        for name, p in rows.items():
            _store(name, "Pose", p["note"], p.get("description", "")[:200])
        return {"poses": list(rows)}
    return {"poses": [{"name": a.name, "description": a.asset_data.description if a.asset_data else "", "bones": len(json.loads(a[POSE_KEY])["bones"])} for a in saved][:300], "total": len(saved)}


OPS = {"driver": op_driver, "custom_props": op_custom_props, "pose_library": op_pose_library}
