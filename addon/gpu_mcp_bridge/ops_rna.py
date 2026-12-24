"""Generic, type-checked access to Blender's data (RNA) without raw Python.

This is how the server reaches all of Blender instead of a hand-picked slice:

* describe   - read any setting on an addressed target, list types, operators
* set_props  - write settings, all or nothing, checked against Blender's own
               type, range and enum metadata
* modifier   - add any of Blender's modifiers with settings, roll back on error
* constraint - add any object or bone constraint
* node_graph - build or edit shader, geometry, compositor and texture node
               graphs, built on a copy and swapped in only when it all works
* run_op     - run an allowlisted Blender operator

Only RNA properties are reachable (never Python attributes or functions), so
nothing here can run code. Properties that hold file paths, driver
expressions or scripts are refused, as are node types that read or write
files or run scripts, and operators that touch files, preferences, add-ons,
scripts or the window manager.
"""

import contextlib
import math

import bpy
import mathutils
import numpy as np

from . import points, seen
from .ops import TURNS_BY, OpError, _choice, _name, _obj, _pose_of, _respect_locks

# bpy.data collections an address may start from. No texts, libraries,
# screens, window managers, workspaces, sounds or cache files.
ROOTS = (
    "actions", "armatures", "brushes", "cameras", "collections", "curves", "fonts",
    "grease_pencils", "hair_curves", "images", "lattices", "lightprobes", "lights",
    "linestyles", "masks", "materials", "meshes", "metaballs", "movieclips",
    "node_groups", "objects", "palettes", "particles", "pointclouds", "scenes",
    "shape_keys", "speakers", "textures", "volumes", "worlds",
)
PATH_SUBTYPES = {"FILE_PATH", "DIR_PATH", "FILE_NAME", "BYTE_STRING"}
BLOCKED_PROPS = {"filepath", "filepath_raw", "directory", "filename", "files",
                 "expression", "script", "bytecode", "module", "use_module",
                 # Cycles custom (OSL) cameras carry compiled shader code
                 "custom_bytecode", "custom_bytecode_hash",
                 # point caches that would write next to the .blend instead of in memory
                 "use_disk_cache", "use_external", "use_library_path"}
BLOCKED_STRUCTS = {"Text", "ShaderNodeScript", "Preferences", "Library", "WindowManager"}
MAX_SEGMENTS = 16
MAX_STRING = 4096
MAX_ARRAY = 4096
MAX_LIST = 300
MAX_ROWS = 5000  # items of a list whose settings are read at once

TREE_BASES = {
    "ShaderNodeTree": "ShaderNode",
    "GeometryNodeTree": "GeometryNode",
    "CompositorNodeTree": "CompositorNode",
    "TextureNodeTree": "TextureNode",
}
TREE_KINDS = {"shader": "ShaderNodeTree", "geometry": "GeometryNodeTree",
              "compositor": "CompositorNodeTree", "texture": "TextureNodeTree"}
SHARED_NODES = ("NodeFrame", "NodeReroute", "NodeGroupInput", "NodeGroupOutput")
BLOCKED_NODES = {"ShaderNodeScript", "CompositorNodeOutputFile"}
BLOCKED_NODE_PREFIXES = ("GeometryNodeImport",)
MAX_NODES = 512
MAX_LINKS = 1024

OP_CATEGORIES = {
    "action", "anim", "armature", "boid", "camera", "clip", "cloth", "collection",
    "constraint", "curve", "curves", "dpaint", "fluid", "font", "geometry", "gpencil",
    "graph", "grease_pencil", "lattice", "marker", "mask", "material", "mball", "mesh",
    "nla", "node", "object", "paint", "paintcurve", "palette", "particle", "pointcloud",
    "pose", "poselib", "ptcache", "rigidbody", "scene", "sculpt", "sculpt_curves",
    "sequencer", "surface", "texture", "transform", "uv", "view3d", "world",
}
OP_DENY = {
    "node.add_node",          # its settings values are evaluated as Python
    "node.add_file", "node.add_mask", "node.add_movieclip",
    "anim.driver_button_add", "anim.driver_button_remove", "anim.driver_button_edit",
    "anim.copy_driver_button", "anim.paste_driver_button", "anim.drivers_editor_show",
    "anim.keying_set_export", "anim.update_animated_transform_constraints",
    "object.quick_liquid", "object.quick_smoke",  # write caches next to the file
    "sequencer.export_subtitles", "sequencer.rendersize",
    # read or write the system clipboard or a temp .blend outside the workspace
    "font.text_copy", "font.text_cut", "font.text_paste",
    "sequencer.text_edit_copy", "sequencer.text_edit_cut", "sequencer.text_edit_paste",
    "view3d.copybuffer", "view3d.pastebuffer", "poselib.copy_as_asset", "poselib.paste_asset",
    "pose.copy", "pose.paste", "node.clipboard_copy", "node.clipboard_paste",
    "object.copy_global_transform", "object.copy_relative_transform", "object.paste_transform",
    "anim.world_space_copy", "anim.world_space_paste",
    # bakes that write caches to disk (the vfx and render tools bake inside the workspace)
    "dpaint.bake", "object.ocean_bake", "object.multires_external_pack",
    "object.geometry_node_bake_single", "object.geometry_node_bake_pack_single",
    "object.geometry_node_bake_unpack_single", "object.simulation_nodes_cache_bake",
    "ptcache.bake", "ptcache.bake_all", "ptcache.bake_from_cache",
    "node.shader_script_update",
}
# Operator name parts that read or write files without a file-path setting:
# presets are Python files in the user's config folder, assets load other .blend
# files, collection exporters and importers use paths stored on the collection,
# and fluid bakes write caches.
OP_DENY_PARTS = ("preset_add", "asset", "exporter", "importer", "export_all", "bake_")
# Allowed despite matching OP_DENY_PARTS: they only touch data in memory.
OP_KEEP = {"action.bake_keys", "graph.bake_keys", "nla.bake", "anim.channels_bake",
           "rigidbody.bake_to_keyframes", "object.lineart_bake_strokes",
           "object.lightprobe_cache_bake", "object.lightprobe_cache_free",
           "grease_pencil.bake_grease_pencil_animation", "ptcache.free_bake",
           "ptcache.free_bake_all", "object.geometry_node_bake_delete_single",
           "node.bake_node_item_add", "node.bake_node_item_move", "node.bake_node_item_remove",
           "poselib.pose_asset_select_bones"}
OP_FILE_PROPS = {"filepath", "directory", "filename", "files", "relative_path", "filter_glob"}
MODES = ("OBJECT", "EDIT", "SCULPT", "POSE", "VERTEX_PAINT", "WEIGHT_PAINT", "TEXTURE_PAINT",
         "PARTICLE_EDIT", "PAINT_GREASE_PENCIL", "EDIT_GREASE_PENCIL", "SCULPT_GREASE_PENCIL",
         "WEIGHT_GREASE_PENCIL", "VERTEX_GREASE_PENCIL", "SCULPT_CURVES")
# Select everything or nothing in EDIT mode, by object type.
SELECT_ALL = {"MESH": "mesh", "CURVE": "curve", "SURFACE": "curve", "CURVES": "curves", "META": "mball", "LATTICE": "lattice",
              "ARMATURE": "armature", "GREASEPENCIL": "grease_pencil", "POINTCLOUD": "pointcloud", "FONT": None}
# The editor an operator belongs to. Blender keeps a window with editor areas
# even in the background, so these operators run without anything on screen.
EDITORS = {"action": "DOPESHEET_EDITOR", "marker": "DOPESHEET_EDITOR", "anim": "DOPESHEET_EDITOR", "graph": "GRAPH_EDITOR",
           "nla": "NLA_EDITOR", "sequencer": "SEQUENCE_EDITOR", "clip": "CLIP_EDITOR", "mask": "CLIP_EDITOR",
           "uv": "UV", "node": "NODE_EDITOR"}
# These crash Blender when no real window is drawn. Found by running every
# operator (tests/operator_sweep.py), not by guessing.
OP_CRASHES = {
    "mask.move_to_layer", "node.join_named", "paint.vertex_paint", "particle.brush_edit",
    "particle.select_linked_pick", "sequencer.effect_strip_add", "sequencer.mask_strip_add",
    "sequencer.movieclip_strip_add", "sequencer.scene_strip_add", "sequencer.scene_strip_add_new",
    "uv.select_circle", "uv.stitch", "view3d.object_mode_pie_or_toggle", "view3d.select",
    "view3d.select_box",
}


# ------------------------------------------------------------- addressing

def _segments(addr):
    if isinstance(addr, str):
        segs = [s for s in addr.split("/") if s != ""]
    elif isinstance(addr, list):
        segs = addr
    else:
        raise OpError("target must be a path like \"objects/Cube/modifiers/Bevel\"")
    if not segs or len(segs) > MAX_SEGMENTS:
        raise OpError(f"target must have 1 to {MAX_SEGMENTS} parts")
    for s in segs:
        if isinstance(s, bool) or not isinstance(s, (str, int)):
            raise OpError("target parts must be names or indexes")
        if isinstance(s, str) and (len(s) > 256 or "\x00" in s):
            raise OpError("target part is too long")
    return segs


def _struct_blocked(v):
    rna = getattr(v, "bl_rna", None)
    while rna is not None:
        if rna.identifier in BLOCKED_STRUCTS:
            return True
        rna = rna.base
    return False


def _resolve(addr, passed=None):
    """Walk an address over RNA properties only. Returns the value. passed: see _walk."""
    segs = _segments(addr)
    head = segs[0]
    if head == "scene":
        cur = bpy.context.scene
    elif head in ROOTS:
        cur = getattr(bpy.data, head)
    elif isinstance(head, str) and head in bpy.data.objects:  # "Ball" can only mean objects/Ball
        return _resolve(["objects", *segs], passed)
    else:
        raise OpError(f"target must start with scene or one of: {', '.join(ROOTS)}")
    return _walk(cur, segs[1:], "/".join(map(str, segs)), passed)


def _walk(cur, segs, label, passed=None):
    """Follow segs from cur. passed collects (list or group, segment, value) on the way."""
    for s in segs:
        came = cur
        if isinstance(cur, bpy.types.bpy_prop_collection):
            if isinstance(s, str) and s.lstrip("-").isdigit():
                try:
                    named = s in cur
                except TypeError:  # points, splines and other lists without names
                    named = False
                s = s if named else int(s)
            try:
                cur = cur[s]
            except (KeyError, IndexError, TypeError):
                raise OpError(f"{label}: nothing named {s!r}")
        else:
            rna = getattr(cur, "bl_rna", None)
            if rna is None or not isinstance(s, str) or s not in rna.properties or s == "rna_type":
                raise OpError(f"{label}: {s!r} is not a property here")
            if s in BLOCKED_PROPS:
                raise OpError(f"{s} cannot be reached through this tool")
            cur = getattr(cur, s)
            if cur is None:
                raise OpError(f"{label}: {s} is empty")
        if _struct_blocked(cur):
            raise OpError("that data type cannot be reached through this tool")
        if passed is not None:
            passed.append((came, s, cur))
    return cur


def _ref(v, fixed_type):
    if not (isinstance(v, dict) and set(v) == {"ref"}):
        raise OpError("pointer values must be {\"ref\": \"objects/Name\"} or null")
    target = _resolve(v["ref"])
    if fixed_type is not None and not isinstance(target, type(fixed_type)) and not _is_a(target, fixed_type):
        raise OpError(f"{v['ref']} is not a {fixed_type.identifier}")
    return target


def _is_a(value, rna_struct):
    rna = getattr(value, "bl_rna", None)
    while rna is not None:
        if rna.identifier == rna_struct.identifier:
            return True
        rna = rna.base
    return False


# ------------------------------------------------------------- reading

def _round(x):
    """Short, for an overview. A number that is not zero never reads as zero."""
    if isinstance(x, float):
        if not math.isfinite(x):
            return None
        return round(x, 4) if abs(x) >= 0.001 or x == 0 else float(f"{x:.3g}")
    return x


def _exact(x):
    """Every digit Blender keeps, for a setting that was asked for by name."""
    return points.exact(x) if isinstance(x, float) else x


def _plain(x):
    """The stored number itself, where the short form above would hide that it isn't the one asked for."""
    return x


def _flat(v, number=_round):
    out = []
    for x in v:
        if hasattr(x, "__len__") and not isinstance(x, str):
            out.append([number(y) for y in x])
        else:
            out.append(number(x))
    return out


def _value(owner, p, number=_round):
    v = getattr(owner, p.identifier, None)
    t = p.type
    if t in ("BOOLEAN", "INT", "FLOAT"):
        if getattr(p, "is_array", False) or (p.array_length or 0) > 0:
            return _flat(v, number)[:64] if v is not None else None
        return number(v)
    if t == "STRING":
        if getattr(p, "subtype", "") in PATH_SUBTYPES or p.identifier in BLOCKED_PROPS:
            return "(hidden)"
        return v if v is None or len(v) <= 200 else v[:200] + "..."
    if t == "ENUM":
        return sorted(v) if isinstance(v, set) else v
    if t == "POINTER":
        if v is None:
            return None
        if isinstance(v, bpy.types.ID):
            return {"ref": f"{_root_of(v)}/{v.name}"}
        return "{" + v.bl_rna.identifier + "}"
    if t == "COLLECTION":
        keys = [getattr(i, "name", None) or str(n) for n, i in enumerate(v)][:24]
        return {"n": len(v), "items": keys}
    return None


def _root_of(idblock):
    name = idblock.bl_rna.identifier
    table = {"Object": "objects", "Mesh": "meshes", "Material": "materials", "World": "worlds",
             "Camera": "cameras", "Image": "images", "Collection": "collections", "Scene": "scenes",
             "Action": "actions", "Armature": "armatures", "Curve": "curves", "Lattice": "lattices",
             "GreasePencil": "grease_pencils", "ParticleSettings": "particles", "MovieClip": "movieclips",
             "Mask": "masks", "Palette": "palettes", "Brush": "brushes", "Speaker": "speakers",
             "Volume": "volumes", "PointCloud": "pointclouds", "Curves": "hair_curves",
             "FreestyleLineStyle": "linestyles", "Key": "shape_keys", "MetaBall": "metaballs",
             "VectorFont": "fonts", "LightProbe": "lightprobes"}
    if name in table:
        return table[name]
    if isinstance(idblock, bpy.types.NodeTree):
        return "node_groups"
    if isinstance(idblock, bpy.types.Light):
        return "lights"
    if isinstance(idblock, bpy.types.Texture):
        return "textures"
    return name


def _schema(p):
    d = {"type": p.type.lower()}
    if p.is_readonly:
        d["readonly"] = True
    if p.type in ("INT", "FLOAT"):
        d["min"], d["max"] = _round(p.hard_min), _round(p.hard_max)
        if p.soft_min != p.hard_min or p.soft_max != p.hard_max:
            d["soft"] = [_round(p.soft_min), _round(p.soft_max)]
    if p.type in ("BOOLEAN", "INT", "FLOAT") and (p.array_length or 0) > 0:
        dims = [x for x in getattr(p, "array_dimensions", ()) if x]
        d["len"] = dims if len(dims) > 1 else p.array_length
    if p.type == "ENUM":
        items = [i.identifier for i in p.enum_items]
        d["enum"] = items if items else "(depends on context)"
        if p.is_enum_flag:
            d["flag"] = True
    if p.type == "POINTER" and p.fixed_type is not None:
        d["of"] = p.fixed_type.identifier
    sub = getattr(p, "subtype", "NONE")
    if sub not in ("NONE", "", None):
        d["subtype"] = sub.lower()
    unit = getattr(p, "unit", "NONE")
    if unit not in ("NONE", "", None):
        d["unit"] = unit.lower()
    if p.description:
        d["desc"] = p.description[:100]
    return d


def _props(owner):
    return [p for p in owner.bl_rna.properties if p.identifier != "rna_type"]


# ------------------------------------------------------------- writing

_BEYOND_SOFT = [False]


def _convert(p, v, label):
    """Check a JSON value against an RNA property and convert it."""
    if p.is_readonly and p.type != "POINTER":
        raise OpError(f"{label} is read-only")
    if p.identifier in BLOCKED_PROPS or getattr(p, "subtype", "") in PATH_SUBTYPES:
        raise OpError(f"{label} holds a file path or code and cannot be set here")
    t = p.type
    if t == "COLLECTION":
        raise OpError(f"{label} is a list; address an item inside it instead")
    if t == "POINTER":
        if p.is_readonly:
            raise OpError(f"{label} is read-only; address it and set its properties instead")
        if v is None:
            if p.is_never_none:
                raise OpError(f"{label} cannot be empty")
            return None
        return _ref(v, p.fixed_type)
    if t == "ENUM":
        items = {i.identifier for i in p.enum_items}
        if p.is_enum_flag:
            if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
                raise OpError(f"{label} must be a list of names")
            bad = [x for x in v if items and x not in items]
            if bad:
                raise OpError(f"{label}: unknown {bad[0]!r}; options: {', '.join(sorted(items))}")
            return set(v)
        if not isinstance(v, str):
            raise OpError(f"{label} must be a name")
        if len(items) > 1 and v not in items:  # a list Blender makes while running shows one name here; setting it checks it
            raise OpError(f"{label} must be one of: {', '.join(sorted(items)[:60])}")
        return v
    if t == "STRING":
        if not isinstance(v, str) or len(v) > min(MAX_STRING, p.length_max or MAX_STRING) or "\x00" in v:
            raise OpError(f"{label} must be text up to {p.length_max or MAX_STRING} characters")
        return v
    n = p.array_length or 0
    if n:
        dims = [x for x in getattr(p, "array_dimensions", ()) if x]
        flat = v
        if len(dims) > 1:
            if not (isinstance(v, list) and len(v) == dims[0] and all(isinstance(r, list) and len(r) == dims[1] for r in v)):
                raise OpError(f"{label} must be a {dims[0]}x{dims[1]} list of lists")
            flat = [x for r in v for x in r]
        elif not isinstance(v, list) or len(v) != n:
            raise OpError(f"{label} must be a list of {n} values")
        if n > MAX_ARRAY:
            raise OpError(f"{label} is too large to set here")
        conv = [_scalar(p, x, label) for x in flat]
        if len(dims) > 1:
            rows = [conv[i * dims[1]:(i + 1) * dims[1]] for i in range(dims[0])]
            # Blender reads plain lists column by column; a Matrix keeps the rows that describe shows.
            return mathutils.Matrix(rows) if p.type == "FLOAT" and p.subtype == "MATRIX" else rows
        return conv
    return _scalar(p, v, label)


def _scalar(p, x, label):
    if p.type == "BOOLEAN":
        if not isinstance(x, bool):
            raise OpError(f"{label} must be true or false")
        return x
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        raise OpError(f"{label} must be a number")
    if p.type == "INT":
        if not isinstance(x, int) and not (isinstance(x, float) and x.is_integer()):
            raise OpError(f"{label} must be a whole number")
        x = int(x)
    else:
        x = float(x)
        if not math.isfinite(x):
            raise OpError(f"{label} must be finite")
    if x < p.hard_min or x > p.hard_max:
        raise OpError(f"{label} must be between {_round(p.hard_min)} and {_round(p.hard_max)}")
    # Counts, levels and segments beyond Blender's soft range can exhaust memory.
    if p.type == "INT" and not _BEYOND_SOFT[0] and (x < p.soft_min or x > p.soft_max):
        raise OpError(f"{label} must be between {p.soft_min} and {p.soft_max} "
                      "(Blender's normal range; pass beyond_soft true to go further)")
    return x


def _snapshot(owner, key):
    v = getattr(owner, key)
    if isinstance(v, mathutils.Matrix):
        return v.copy()
    if hasattr(v, "__len__") and not isinstance(v, (str, set, bpy.types.ID)) and not hasattr(v, "bl_rna"):
        try:
            return [list(r) if hasattr(r, "__len__") else r for r in v]
        except TypeError:
            return v
    return v


def _nearby(owner, k):
    """Where a setting that isn't on owner is instead: in a block inside it, or on the objects that wear it."""
    def has(v):
        return v is not None and not _struct_blocked(v) and k in getattr(v, "bl_rna", bpy.types.Object.bl_rna).properties and k not in BLOCKED_PROPS
    inside = [p.identifier for p in owner.bl_rna.properties if p.type == "POINTER" and p.identifier not in ("rna_type", "id_data", "original", "parent") and p.identifier not in BLOCKED_PROPS
              and has(getattr(owner, p.identifier, None))]
    if inside:
        return f"it is in {', '.join(inside[:6])}: write {' or '.join(f'{q}.{k}' for q in inside[:6])}"
    if isinstance(owner, bpy.types.ID) and not isinstance(owner, bpy.types.Object) and k in bpy.types.Object.bl_rna.properties:
        on = [o.name for o in bpy.data.objects if o.data == owner][:4]
        if on:
            return f"it is on the object: {', '.join('objects/' + n for n in on)}"
    return None


def _turns(target, props, label):
    """Refuse a rotation Blender would store and ignore: a thing turns by one kind of numbers, and rotation_mode says which."""
    mode = props.get("rotation_mode", getattr(target, "rotation_mode", None))
    if mode is None or not isinstance(target, (bpy.types.Object, bpy.types.PoseBone)):
        return
    live = TURNS_BY.get(mode, "rotation_euler") if isinstance(mode, str) else ""
    for pre in ("", "delta_"):
        idle = [k for k in (f"{pre}rotation_euler", f"{pre}rotation_quaternion", f"{pre}rotation_axis_angle") if k in props and k != pre + live]
        if idle and pre + live not in props:
            other = "transform with rotation_deg, which turns it whatever its mode is, or " if isinstance(target, bpy.types.Object) and not pre else ""
            way = f"set_props with {pre + live}" if pre + live in target.bl_rna.properties else "rotation_mode XYZ first"
            raise OpError(f"{label}: Blender ignores {idle[0]} here, because rotation_mode is {mode}. Use {other}{way}. Nothing was changed")


def _apply_props(owner, props, label):
    """Validate every value first, then set in order; undo on any failure."""
    if not isinstance(props, dict):
        raise OpError("props must be an object of setting: value")
    if len(props) > 128:
        raise OpError("set at most 128 properties per call")
    rna = owner.bl_rna.properties
    plan = []
    _turns(owner, props, label)
    for k, v in sorted(props.items(), key=lambda q: q[0] != "rotation_mode"):  # a new mode works out the numbers of a rotation again
        if k not in rna or k == "rna_type":
            close = [p.identifier for p in owner.bl_rna.properties if k.lower() in p.identifier.lower()][:8]
            near = _nearby(owner, k)
            hint = f"; {near}" if near else f"; did you mean {', '.join(close)}" if close else "; use describe to list them"
            raise OpError(f"{label}: no setting named {k!r}{hint}")
        plan.append((k, _convert(rna[k], v, f"{label}.{k}")))
    done = []
    try:
        for k, v in plan:
            old = _snapshot(owner, k)
            setattr(owner, k, v)
            done.append((k, old))
    except (TypeError, ValueError, AttributeError, RuntimeError) as e:
        for k, old in reversed(done):
            try:
                setattr(owner, k, old)
            except Exception:  # noqa: BLE001 - best effort restore
                pass
        raise OpError(f"{label}: {e}")
    return [k for k, _ in plan]


# ------------------------------------------------------------- describe

def _type_list(kind, filt):
    if kind == "modifier":
        items = [i.identifier for i in bpy.types.Modifier.bl_rna.properties["type"].enum_items]
    elif kind == "constraint":
        items = [i.identifier for i in bpy.types.Constraint.bl_rna.properties["type"].enum_items]
    elif kind == "strip_modifier":
        items = [i.identifier for i in bpy.types.StripModifier.bl_rna.properties["type"].enum_items]
    elif kind in ("shader_node", "geometry_node", "compositor_node", "texture_node", "function_node"):
        base = {"shader_node": "ShaderNode", "geometry_node": "GeometryNode", "compositor_node": "CompositorNode",
                "texture_node": "TextureNode", "function_node": "FunctionNode"}[kind]
        items = [n for n in dir(bpy.types) if n.startswith(base) and n != base and _node_ok(n)]
    elif kind == "socket":
        items = [n for n in dir(bpy.types) if n.startswith("NodeSocket") and not n.startswith("NodeSocketInterface")
                 and n != "NodeSocket" and n != "NodeSocketStringFilePath"]
    elif kind == "operators":
        items = sorted(OP_CATEGORIES)
    elif kind.startswith("operators:"):
        cat = kind.split(":", 1)[1]
        if cat not in OP_CATEGORIES:
            raise OpError(f"unknown operator category; one of: {', '.join(sorted(OP_CATEGORIES))}")
        items = [f"{cat}.{n}" for n in dir(getattr(bpy.ops, cat)) if _op_allowed(f"{cat}.{n}")[0]]
    elif kind == "roots":
        items = ["scene", *ROOTS]
    else:
        raise OpError("types must be modifier, constraint, strip_modifier, shader_node, geometry_node, "
                      "compositor_node, texture_node, function_node, socket, roots, operators or operators:<category>")
    if filt:
        f = filt.lower()
        items = [i for i in items if f in i.lower()]
    return items


def _columns(label, items, want):
    """The same settings of every item in a list, such as the position of each vertex."""
    if not isinstance(want, list) or len(want) > 16:
        raise OpError("props of a whole list takes up to 16 setting names")
    rows = list(items[:MAX_ROWS])
    out = {"target": label, "n": len(items), "values": {}}
    for name in want:
        col = []
        for x in rows:
            p = next((p for p in _props(x) if p.identifier == name), None) if not col or type(x) is not kind else p
            kind = type(x)
            if p is None:
                raise OpError(f"no setting named {name!r} on {x.bl_rna.identifier}")
            col.append(_value(x, p, _exact))
        out["values"][name] = col
    if len(items) > MAX_ROWS:
        out["note"] = f"first {MAX_ROWS} of {len(items)}"
    return out


def op_describe(args):
    if "types" in args:
        kind = args["types"]
        if not isinstance(kind, str):
            raise OpError("types must be a string")
        items = _type_list(kind, args.get("filter"))
        return {"types": kind, "n": len(items), "items": items[:MAX_LIST]}
    if "op" in args:
        op_id = args["op"]
        ok, why = _op_allowed(op_id)
        if not ok:
            raise OpError(why)
        fn = _op_fn(op_id)
        rna = fn.get_rna_type()
        return {"op": op_id, "desc": (rna.description or "")[:200],
                "props": {p.identifier: _schema(p) for p in rna.properties if p.identifier != "rna_type"}}
    if "node" in args:
        t = args["node"]
        if not isinstance(t, str) or not _node_ok(t) or not hasattr(bpy.types, t):
            raise OpError(f"unknown or blocked node type {t!r}")
        tree = bpy.data.node_groups.new(".bgmcp-describe", _tree_for_node(t))
        try:
            n = tree.nodes.new(t)
            own = {p.identifier: _schema(p) for p in _props(n) if p.identifier not in _NODE_BASE_PROPS}
            sock = lambda s: {"name": s.name, "type": s.bl_idname.replace("NodeSocket", ""),  # noqa: E731
                              **({"default": _value(s, s.bl_rna.properties["default_value"])}
                                 if "default_value" in s.bl_rna.properties else {})}
            return {"node": t, "props": own, "inputs": [sock(s) for s in n.inputs if s.enabled],
                    "outputs": [sock(s) for s in n.outputs if s.enabled]}
        finally:
            bpy.data.node_groups.remove(tree)
    passed = []
    target = _resolve(args.get("target", ""), passed)
    seen.remember(args["target"], passed)
    if isinstance(target, bpy.types.bpy_prop_collection):
        want = args.get("props")
        if want:
            return _columns(args["target"], target, want)
        items = [getattr(i, "name", None) or str(n) for n, i in enumerate(target)]
        return {"target": args["target"], "n": len(items), "items": items[:MAX_LIST]}
    if not hasattr(target, "bl_rna"):
        return {"target": args["target"], "value": _exact(target) if not hasattr(target, "__len__") else _flat(target, _exact)}
    want = args.get("props")
    if want is not None and (not isinstance(want, list) or len(want) > 128):
        raise OpError("props must be a list of up to 128 setting names")
    props = _props(target)
    if want:
        names = {p.identifier for p in props}
        missing = [w for w in want if w not in names]
        if missing:
            raise OpError(f"no setting named {missing[0]!r} on {target.bl_rna.identifier}")
        props = [p for p in props if p.identifier in want]
    out = {"target": args["target"], "type": target.bl_rna.identifier}
    if args.get("detail") or want:
        out["props"] = {p.identifier: {**_schema(p), "value": _value(target, p, _exact)} for p in props[:MAX_LIST]}
    else:
        vals, nested = {}, []
        for p in props[:MAX_LIST]:
            if p.is_readonly and p.type not in ("POINTER", "COLLECTION"):
                continue
            if p.type == "POINTER" and p.is_readonly:
                nested.append(p.identifier)
            elif p.type == "COLLECTION":
                coll = getattr(target, p.identifier)
                nested.append(f"{p.identifier}[{len(coll)}]")
            else:
                vals[p.identifier] = _value(target, p)
        out["values"] = vals
        if nested:
            out["nested"] = nested
    return out


_NODE_BASE_PROPS = {p.identifier for p in bpy.types.Node.bl_rna.properties}


# ------------------------------------------------------------- set_props

FINE = 1e-6  # a difference below this is how 32-bit numbers write decimals, not a lost change
_ASKED = {}  # what was asked for and stored last, so that asking for the same again is not an error


def _numbers(v):
    """A flat list of floats, or None when the value isn't made of them."""
    if isinstance(v, bool) or isinstance(v, (str, set)) or v is None:
        return None
    if isinstance(v, (int, float)):
        return [float(v)]
    try:
        flat = [y for x in v for y in (x if hasattr(x, "__len__") and not isinstance(x, str) else [x])]
    except TypeError:
        return None
    return [float(x) for x in flat] if all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in flat) else None


def _expected(target, want, label):
    """The caller's own condition: these settings must still have these values."""
    if not isinstance(want, dict) or len(want) > 128:
        raise OpError("expect must be an object of setting: value")
    for k, v in want.items():
        p = target.bl_rna.properties.get(k)
        if p is None or k == "rna_type":
            raise OpError(f"{label}: no setting named {k!r} to expect")
        now = _value(target, p, _exact)
        a, b = _numbers(v), _numbers(now)
        same = len(a) == len(b) and all(abs(x - y) <= FINE * max(1.0, abs(y)) for x, y in zip(a, b)) if a is not None and b is not None else v == now
        if not same:
            raise OpError(f"{label}.{k} is {now}, not {v} as expected, so it was changed since. Nothing was changed. Read it again with describe")


def _keyed(target, names):
    """Settings that keys or a driver will put back at the next frame."""
    idb = target.id_data if hasattr(target, "id_data") else None
    a = getattr(idb, "animation_data", None)
    if a is None:
        return []
    from .ops_anim import _fcurves
    paths = {f.data_path for f in _fcurves(idb)} | {d.data_path for d in a.drivers}
    out = []
    for k in names if paths else ():
        try:
            if target.path_from_id(k) in paths:
                out.append(k)
        except (ValueError, AttributeError):
            pass
    return out


def _stored(target, keys, asked, before, label):
    """Compare what Blender kept with what was asked. Returns (what changed, what is off), or raises when nothing happened."""
    changed, off, still = {}, {}, []
    for k in keys:
        p = target.bl_rna.properties[k]
        now, plain = _value(target, p, _exact), _value(target, p, _plain)
        if now != before[k] and p.type != "COLLECTION":
            changed[k] = [before[k], now]
        a, b, c = _numbers(asked[k]), _numbers(before[k]), _numbers(plain)
        if p.type != "FLOAT" or a is None or b is None or c is None or not len(a) == len(b) == len(c):
            continue
        gap = max((abs(x - y) for x, y in zip(a, c)), default=0)
        move = max((abs(x - y) for x, y in zip(a, b)), default=0)
        if gap > FINE and gap > 0.01 * move:
            off[k] = {"asked": asked[k], "stored": plain, "off_by": float(f"{gap:.3g}")}
            if now == before[k] and _ASKED.get((label, k)) != (a, c):
                still.append((k, now))
        _ASKED[(label, k)] = (a, c)
        if len(_ASKED) > 4096:
            _ASKED.clear()
    if still and not changed:
        k, now = still[0]
        for q, _now in still:
            _ASKED.pop((label, q), None)
        raise OpError(f"{label}.{k} stays {now}: the change asked for is smaller than the steps Blender can store at a number this large, "
                      "so nothing would happen. Move the shape's own points instead (exact_plan), or bring the scene closer to its origin")
    return changed, off


def _shape(target):
    """(points, index) when target is a point of a curve, mesh or lattice."""
    data = getattr(target, "id_data", None)
    if data is None or not points.supported(data) or not hasattr(target, "path_from_id"):
        return None
    try:
        m = points.tail(target.path_from_id().replace("[", "/").replace("]", "").replace(".", "/"))
    except ValueError:
        return None
    spot = points.read(m[0], data) if m else None
    if spot is None:
        return None
    pts = points.Points(data)
    return pts, pts.index(*spot[:2])


def _seen_from_the_world(pts, i, before):
    """Whether a point's move survives the trip to world space, where the picture is made."""
    move = pts.co[i].astype(float) - before
    out = []
    for o in bpy.context.view_layer.objects:
        if o is None or o.data != pts.data or not move.any():
            continue
        m = np.array(o.matrix_world, float)
        at, by = m[:3, :3] @ pts.co[i].astype(float) + m[:3, 3], m[:3, :3] @ move
        step = float(np.spacing(np.float32(np.abs(at).max())))
        if step > 0.2 * np.abs(by).max():
            out.append(f"{o.name} stands so far from the world's origin that Blender draws it in steps of {step * 1000:.3g} mm. The move of "
                       f"{np.linalg.norm(by) * 1000:.3g} mm is stored in the shape and will not be seen right. Bring the scene closer to its origin")
    return out


def _parted(target, given, what):
    """{path inside target: {setting: value}}. data.energy is the setting energy in the block data."""
    if not isinstance(given, dict) or len(given) > 128:
        raise OpError(f"{what} must be an object of up to 128 settings: value")
    out = {}
    for k, v in given.items():
        way, last = ("", k) if k in target.bl_rna.properties or "." not in k else k.rsplit(".", 1)
        out.setdefault(way, {})[last] = v
    return out


def op_set_props(args):
    _BEYOND_SOFT[0] = bool(args.get("beyond_soft"))
    passed, addr = [], args.get("target", "")
    target = _resolve(addr, passed)
    if not hasattr(target, "bl_rna") or isinstance(target, bpy.types.bpy_prop_collection):
        raise OpError("target must be a single item, not a list or a plain value")
    seen.check(addr, passed)
    parts = _parted(target, args.get("props"), "props")
    expect = _parted(target, args["expect"], "expect") if args.get("expect") is not None else {}
    groups = []
    for way in dict.fromkeys([*expect, *parts]):
        came, item, label = list(passed), target, "/".join(map(str, _segments(addr)))
        if way:
            item = _walk(target, way.split("."), f"{label}/{way.replace('.', '/')}", came)
            label = f"{label}/{way.replace('.', '/')}"
            if not hasattr(item, "bl_rna") or isinstance(item, bpy.types.bpy_prop_collection):
                raise OpError(f"{label} is a list or a plain value, so it has no settings of its own")
            seen.check(label, came)
        if way in expect:
            _expected(item, expect[way], label)
        if way in parts:
            groups.append((way, item, label, parts[way]))
    out, backs, notes = {"target": addr, "set": [], "changed": {}}, [], []
    try:
        for way, item, label, props in groups:
            got = _set_here(item, props, label, backs)
            pre = way + "." if way else ""
            out["set"] += [pre + k for k in got["set"]]
            for part in ("changed", "not_exact"):
                if got.get(part):
                    out.setdefault(part, {}).update({pre + k: v for k, v in got[part].items()})
            if got.get("also"):
                out["also"] = got["also"]
            notes += got["notes"]
            if way and isinstance(item, bpy.types.ID) and not item.is_embedded_data and item.users > 1:
                worn = [o.name for o in bpy.data.objects if o.data == item and o != target]
                if worn:
                    notes.append(f"{item.name} is shared, so this changes {', '.join(worn[:6])} too")
    except OpError:
        for item, k, v in reversed(backs):
            try:
                setattr(item, k, v)
            except (AttributeError, TypeError, ValueError, RuntimeError):
                pass
        raise
    if notes:
        out["notes"] = notes
    if "name" in out["set"]:
        seen.forget(addr)
    else:
        seen.remember(addr, passed)
    return out


def _set_here(target, props, label, backs):
    """Set the settings of one item. backs collects what was there, for the caller to put back when a later item fails."""
    was = _pose_of(target) if isinstance(target, bpy.types.Object) else None
    known = [k for k in props if k in target.bl_rna.properties]
    before = {k: _value(target, target.bl_rna.properties[k], _exact) for k in known}
    keep = {k: _snapshot(target, k) for k in known}
    spot = _shape(target)
    hands = points.handles(spot[0].data) if spot and spot[0].kind == "curve" else None
    done = _apply_props(target, props, label)
    if was:
        _respect_locks(target, was)
    backs += [(target, k, keep[k]) for k in done]
    changed, off = _stored(target, done, props, before, label)
    out = {"set": done, "changed": changed, "notes": []}
    if off:
        out["not_exact"] = off
    if spot:
        now = points.Points(spot[0].data)
        if hands is not None:
            others = points.recalculated(hands, points.handles(now.data))
            if others:
                out["also"] = {"handles_placed_again": [now.address(i) for i in others[:12]]}
        out["notes"] += _seen_from_the_world(now, spot[1], spot[0].co[spot[1]].astype(float))
    keyed = _keyed(target, done)
    if keyed:
        out["notes"].append(f"{', '.join(keyed)} has keys or a driver, which put it back at the next frame. Change those with edit_keys or keyframe")
    return out


# ------------------------------------------------------------- modifiers and constraints

def _idents(struct, prop):
    return [i.identifier for i in struct.bl_rna.properties[prop].enum_items]


def _node_inputs(m, inputs):
    """Set Geometry Nodes modifier inputs by socket name (Blender 5.x typed inputs)."""
    if not inputs:
        return []
    if m.type != "NODES" or m.node_group is None:
        raise OpError("inputs only apply to a NODES modifier with a node_group")
    if not isinstance(inputs, dict) or len(inputs) > 64:
        raise OpError("inputs must be an object of up to 64 socket: value")
    by_name = {i.name: i.identifier for i in m.node_group.interface.items_tree
               if getattr(i, "item_type", "") == "SOCKET" and i.in_out == "INPUT"}
    holder = m.properties.inputs
    done = []
    for k, v in inputs.items():
        ident = by_name.get(k)
        if ident is None or ident not in holder.bl_rna.properties:
            raise OpError(f"node group has no input {k!r}; inputs: {', '.join(by_name)}")
        item = getattr(holder, ident)
        if isinstance(v, dict) and set(v) == {"attribute"}:
            _apply_props(item, {"type": "ATTRIBUTE", "attribute_name": v["attribute"]}, f"inputs.{k}")
        elif "value" in item.bl_rna.properties:
            _apply_props(item, {"value": v}, f"inputs.{k}")
        else:
            raise OpError(f"input {k!r} takes no value (geometry comes from the object)")
        done.append(k)
    return done


def op_modifier(args):
    _BEYOND_SOFT[0] = bool(args.get("beyond_soft"))
    o = _obj(_name(args, "object"))
    kind = args.get("type")
    allowed = _idents(bpy.types.Modifier, "type")
    if kind not in allowed:
        raise OpError(f"type must be a Blender modifier type such as BEVEL, NODES, BOOLEAN; "
                      f"describe {{\"types\":\"modifier\"}} lists all {len(allowed)}")
    label = args.get("name") or kind.title()
    if not isinstance(label, str) or not 1 <= len(label) <= 63:
        raise OpError("name must be 1 to 63 characters")
    try:
        m = o.modifiers.new(label, kind)
    except (TypeError, RuntimeError) as e:
        raise OpError(f"{kind} cannot go on a {o.type} object: {e}")
    if m is None:
        raise OpError(f"{kind} cannot go on a {o.type} object")
    try:
        props = dict(args.get("props") or {})
        group = props.pop("node_group", None)
        if group is not None:
            _apply_props(m, {"node_group": group}, m.name)
        set_ = _apply_props(m, props, m.name) if props else []
        ins = _node_inputs(m, args.get("inputs"))
        if "index" in args:
            idx = args["index"]
            if isinstance(idx, bool) or not isinstance(idx, int) or not 0 <= idx < len(o.modifiers):
                raise OpError(f"index must be 0 to {len(o.modifiers) - 1}")
            o.modifiers.move(len(o.modifiers) - 1, idx)
        applied = False
        if args.get("apply"):
            with bpy.context.temp_override(object=o, active_object=o, selected_objects=[o]):
                bpy.ops.object.modifier_apply(modifier=m.name)
            applied = True
    except Exception:
        if m.name in o.modifiers:
            o.modifiers.remove(o.modifiers[m.name])
        raise
    return {"object": o.name, "modifier": None if applied else m.name, "type": kind,
            "set": set_ + ins, "applied": applied}


def op_constraint(args):
    _BEYOND_SOFT[0] = bool(args.get("beyond_soft"))
    o = _obj(_name(args, "object"))
    owner = o
    bone = args.get("bone")
    if bone is not None:
        if o.type != "ARMATURE" or o.pose is None or bone not in o.pose.bones:
            raise OpError(f"{o.name} has no pose bone named {bone!r}")
        owner = o.pose.bones[bone]
    kind = args.get("type")
    allowed = _idents(bpy.types.Constraint, "type")
    if kind not in allowed:
        raise OpError(f"type must be a constraint type such as COPY_LOCATION, TRACK_TO, CHILD_OF, IK; "
                      f"describe {{\"types\":\"constraint\"}} lists all {len(allowed)}")
    c = owner.constraints.new(kind)
    try:
        if args.get("name"):
            c.name = _name(args, "name")
        set_ = _apply_props(c, args.get("props") or {}, c.name)
    except Exception:
        owner.constraints.remove(c)
        raise
    aim = getattr(c, "target", None)
    if aim is not None:
        bpy.context.view_layer.update()  # a path is only measured once something asks and it is then
        aim.update_tag()  # refreshed; without this, Follow Path does nothing
    return {"object": o.name, "bone": bone, "constraint": c.name, "set": set_}


# ------------------------------------------------------------- node graphs

def _node_ok(t):
    return t not in BLOCKED_NODES and not t.startswith(BLOCKED_NODE_PREFIXES)


def _tree_for_node(t):
    cls = getattr(bpy.types, t)
    for tree, base in TREE_BASES.items():
        if issubclass(cls, getattr(bpy.types, base)):
            return tree
    if issubclass(cls, bpy.types.FunctionNode):
        return "GeometryNodeTree"
    return "GeometryNodeTree"


def _node_type_fits(t, tree):
    if not isinstance(t, str) or not hasattr(bpy.types, t) or not _node_ok(t):
        return False
    cls = getattr(bpy.types, t)
    if not issubclass(cls, bpy.types.Node):
        return False
    return True


def _file_sockets(node):
    return any(s.bl_idname == "NodeSocketStringFilePath" for s in list(node.inputs) + list(node.outputs))


def _socket(node, key, outputs, label):
    socks = node.outputs if outputs else node.inputs
    if isinstance(key, int) and not isinstance(key, bool):
        if not 0 <= key < len(socks):
            raise OpError(f"{label}: {node.name} has {len(socks)} {'outputs' if outputs else 'inputs'}")
        return socks[key]
    if not isinstance(key, str):
        raise OpError(f"{label}: socket must be a name or index")
    matches = [s for s in socks if (s.name == key or s.identifier == key)]
    enabled = [s for s in matches if s.enabled]
    pick = (enabled or matches)
    if not pick:
        names = [s.name for s in socks if s.enabled]
        raise OpError(f"{label}: {node.name} has no {'output' if outputs else 'input'} {key!r}; has: {', '.join(names)}")
    return pick[0]


def _set_socket(sock, v, label):
    if "default_value" not in sock.bl_rna.properties:
        raise OpError(f"{label} takes no value; link into it instead")
    p = sock.bl_rna.properties["default_value"]
    try:
        sock.default_value = _convert(p, v, label)
    except (TypeError, ValueError) as e:
        raise OpError(f"{label}: {e}")


def _tree_target(args):
    """Return (owner_id, tree, kind) for the address, creating groups when asked."""
    addr = args.get("tree")
    if addr == "compositor":
        sc = bpy.context.scene
        if sc.compositing_node_group is None:
            sc.compositing_node_group = bpy.data.node_groups.new("Compositor", "CompositorNodeTree")
        g = sc.compositing_node_group
        return g, g
    segs = _segments(addr)
    if len(segs) != 2 or segs[0] not in ("materials", "worlds", "node_groups", "lights", "linestyles"):
        raise OpError("tree must be compositor, materials/<name>, worlds/<name>, lights/<name> or node_groups/<name>")
    coll = getattr(bpy.data, segs[0])
    name = segs[1]
    item = coll.get(name)
    create = args.get("create")
    args["_created"] = item is None
    if item is None:
        if segs[0] == "node_groups" and create in TREE_KINDS:
            item = coll.new(name, TREE_KINDS[create])
        elif segs[0] == "materials" and create in (True, "shader"):
            item = coll.new(name)
        elif segs[0] == "worlds" and create in (True, "shader"):
            item = coll.new(name)
        else:
            raise OpError(f"no {segs[0][:-1]} named {name!r} (set create to make one)")
    if segs[0] == "node_groups":
        return item, item
    if getattr(item, "node_tree", None) is None and hasattr(item, "use_nodes"):
        item.use_nodes = True
    if getattr(item, "node_tree", None) is None:
        raise OpError(f"{name} has no node tree")
    return item, item.node_tree


def _layout(tree, new_names):
    """Place nodes without a location in columns by link depth."""
    depth = {n.name: 0 for n in tree.nodes}
    for _ in range(len(tree.nodes)):
        changed = False
        for lk in tree.links:
            a, b = lk.from_node.name, lk.to_node.name
            if depth[b] < depth[a] + 1:
                depth[b] = depth[a] + 1
                changed = True
        if not changed:
            break
    rows = {}
    for name in new_names:
        d = depth.get(name, 0)
        r = rows.get(d, 0)
        rows[d] = r + 1
        tree.nodes[name].location = (d * 260.0, -r * 220.0)


def _build(tree, args):
    nodes = args.get("nodes") or []
    links = args.get("links") or []
    if len(nodes) > MAX_NODES or len(links) > MAX_LINKS:
        raise OpError(f"at most {MAX_NODES} nodes and {MAX_LINKS} links per call")
    if args.get("clear"):
        tree.nodes.clear()
    for name in args.get("remove") or []:
        if name not in tree.nodes:
            raise OpError(f"remove: no node named {name!r}")
        tree.nodes.remove(tree.nodes[name])
    is_group = tree.users == 0 or tree.bl_idname in ("GeometryNodeTree", "CompositorNodeTree") \
        or getattr(tree, "is_embedded_data", False) is False
    for i, item in enumerate(args.get("interface") or []):
        if not is_group or not hasattr(tree, "interface"):
            raise OpError("interface only applies to node groups")
        nm = item.get("name")
        io = item.get("in_out", "INPUT")
        st = item.get("socket_type", "NodeSocketFloat")
        if not isinstance(nm, str) or not 1 <= len(nm) <= 63 or io not in ("INPUT", "OUTPUT") \
                or st not in _type_list("socket", None):
            raise OpError(f"interface[{i}] needs name, in_out INPUT/OUTPUT and a socket_type from describe types socket")
        sock = tree.interface.new_socket(nm, in_out=io, socket_type=st)
        extra = {k: v for k, v in item.items() if k not in ("name", "in_out", "socket_type")}
        if extra:
            _apply_props(sock, extra, f"interface.{nm}")
    created = []
    placed = set()
    for i, spec in enumerate(nodes):
        if not isinstance(spec, dict):
            raise OpError(f"nodes[{i}] must be an object")
        nm = spec.get("name")
        t = spec.get("type")
        label = f"nodes[{i}]"
        if nm is not None and (not isinstance(nm, str) or not 1 <= len(nm) <= 63):
            raise OpError(f"{label}.name must be 1 to 63 characters")
        if t is None:
            if nm not in tree.nodes:
                raise OpError(f"{label}: no node named {nm!r}; give a type to create one")
            node = tree.nodes[nm]
        else:
            if not _node_type_fits(t, tree):
                raise OpError(f"{label}: {t!r} is not a node type allowed in a {tree.bl_idname} "
                              f"(describe {{\"types\":\"...node\"}} lists them)")
            if nm is not None and nm in tree.nodes:
                raise OpError(f"{label}: a node named {nm!r} already exists (omit type to edit it)")
            try:
                node = tree.nodes.new(t)
            except RuntimeError:
                raise OpError(f"{label}: {t} cannot be used in a {tree.bl_idname}")
            if _file_sockets(node):
                tree.nodes.remove(node)
                raise OpError(f"{label}: {t} reads or writes files and is not allowed")
            if nm:
                node.name = nm
            created.append(node.name)
        if "label" in spec:
            node.label = str(spec["label"])[:63]
        if "location" in spec:
            loc = spec["location"]
            if not (isinstance(loc, list) and len(loc) == 2 and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in loc)):
                raise OpError(f"{label}.location must be [x, y]")
            node.location = loc
            placed.add(node.name)
        if "parent" in spec:
            par = spec["parent"]
            if par not in tree.nodes:
                raise OpError(f"{label}.parent: no node named {par!r}")
            node.parent = tree.nodes[par]
        if spec.get("props"):
            props = dict(spec["props"])
            _apply_props(node, props, f"{node.name}")
        for k, v in (spec.get("inputs") or {}).items():
            key = int(k) if isinstance(k, str) and k.isdigit() else k
            s = _socket(node, key, False, f"{label}.inputs")
            _set_socket(s, v, f"{node.name}.{s.name}")
        for k, v in (spec.get("outputs") or {}).items():
            key = int(k) if isinstance(k, str) and k.isdigit() else k
            s = _socket(node, key, True, f"{label}.outputs")
            _set_socket(s, v, f"{node.name}.{s.name}")
    for i, lk in enumerate(args.get("unlink") or []):
        nm, key = (lk.get("to") or [None, None])[:2] if isinstance(lk, dict) else (None, None)
        if nm not in tree.nodes:
            raise OpError(f"unlink[{i}]: no node named {nm!r}")
        s = _socket(tree.nodes[nm], key, False, f"unlink[{i}]")
        for l2 in list(s.links):
            tree.links.remove(l2)
    made = 0
    for i, lk in enumerate(links):
        if not isinstance(lk, dict) or not isinstance(lk.get("from"), list) or not isinstance(lk.get("to"), list) \
                or len(lk["from"]) != 2 or len(lk["to"]) != 2:
            raise OpError(f"links[{i}] must be {{\"from\": [node, output], \"to\": [node, input]}}")
        (fn, fs), (tn, ts) = lk["from"], lk["to"]
        for n in (fn, tn):
            if n not in tree.nodes:
                raise OpError(f"links[{i}]: no node named {n!r}")
        a = _socket(tree.nodes[fn], fs, True, f"links[{i}].from")
        b = _socket(tree.nodes[tn], ts, False, f"links[{i}].to")
        tree.links.new(a, b)
        made += 1
    _layout(tree, [n for n in created if n not in placed])
    return created, made


def op_node_graph(args):
    _BEYOND_SOFT[0] = bool(args.get("beyond_soft"))
    owner, tree = _tree_target(args)
    if isinstance(owner, bpy.types.NodeTree):
        work = owner.copy()
        work_tree = work
    else:
        work = owner.copy()
        work_tree = work.node_tree
    try:
        created, made = _build(work_tree, args)
        bad = [n.name for n in work_tree.nodes if not _node_ok(n.bl_idname) or _file_sockets(n)]
        if bad:
            raise OpError(f"graph contains nodes that are not allowed: {', '.join(bad)}")
    except Exception:
        _remove_id(work)
        if args.get("_created"):
            _remove_id(owner)
        raise
    name = owner.name
    owner.user_remap(work)
    _remove_id(owner)
    work.name = name
    final_tree = work if isinstance(work, bpy.types.NodeTree) else work.node_tree
    if args.get("tree") == "compositor":
        bpy.context.scene.compositing_node_group = work
    warnings = []
    for n in final_tree.nodes:
        for s in n.inputs:
            for lk in s.links:
                if not lk.is_valid:
                    warnings.append(f"{lk.from_node.name}.{lk.from_socket.name} -> {n.name}.{s.name} is not a valid link")
    return {"tree": args.get("tree"), "nodes": len(final_tree.nodes), "links": len(final_tree.links),
            "created": created, "linked": made, **({"warnings": warnings[:20]} if warnings else {})}


def _remove_id(idb):
    for coll in (bpy.data.node_groups, bpy.data.materials, bpy.data.worlds, bpy.data.lights, bpy.data.linestyles):
        for item in coll:
            if item == idb:
                coll.remove(item)
                return


# ------------------------------------------------------------- operators

def _op_fn(op_id):
    cat, name = op_id.split(".", 1)
    return getattr(getattr(bpy.ops, cat), name)


def _op_allowed(op_id):
    if not isinstance(op_id, str) or op_id.count(".") != 1:
        return False, "op must look like category.name, for example mesh.bevel"
    cat, name = op_id.split(".")
    if cat not in OP_CATEGORIES:
        return False, f"{cat} operators are not allowed (files, scripts, preferences, UI and window operators are off)"
    denied_part = any(part in name for part in OP_DENY_PARTS) and op_id not in OP_KEEP
    if op_id in OP_DENY or name.startswith("_") or denied_part \
            or (cat == "fluid" and name.startswith("bake")):
        return False, f"{op_id} is not allowed"
    mod = getattr(bpy.ops, cat, None)
    if mod is None or name not in dir(mod):
        return False, f"no operator {op_id}"
    try:
        rna = getattr(mod, name).get_rna_type()
    except (KeyError, AttributeError, RuntimeError):
        return False, f"no operator {op_id}"
    for p in rna.properties:
        if p.identifier in OP_FILE_PROPS or getattr(p, "subtype", "") in PATH_SUBTYPES:
            return False, f"{op_id} works with files; use the export, import or save tools instead"
    return True, ""


def _op_props(op_id, props):
    if not props:
        return {}
    if not isinstance(props, dict) or len(props) > 64:
        raise OpError("props must be an object of up to 64 settings")
    rna = _op_fn(op_id).get_rna_type()
    out = {}
    for k, v in props.items():
        if k not in rna.properties or k == "rna_type":
            raise OpError(f"{op_id} has no setting {k!r}; describe {{\"op\":\"{op_id}\"}} lists them")
        p = rna.properties[k]
        if p.type == "POINTER" and p.fixed_type is not None and p.fixed_type.identifier.count("_OT_") == 1:
            if not isinstance(v, dict) or len(v) > 32:
                raise OpError(f"{op_id}.{k} must be an object of that step's settings")
            sub = {}
            for k2, v2 in v.items():
                if k2 not in p.fixed_type.properties or k2 == "rna_type":
                    raise OpError(f"{op_id}.{k} has no setting {k2!r}")
                p2 = p.fixed_type.properties[k2]
                if p2.type in ("POINTER", "COLLECTION"):
                    raise OpError(f"{op_id}.{k}.{k2} cannot be set here")
                sub[k2] = _convert(p2, v2, f"{op_id}.{k}.{k2}")
            out[k] = sub
            continue
        if p.type == "POINTER" or p.type == "COLLECTION":
            raise OpError(f"{op_id}.{k} cannot be set here")
        out[k] = _convert(p, v, f"{op_id}.{k}")
    return out


@contextlib.contextmanager
def _editor(op_id, data, active, kind=None):
    """Context overrides that put an operator inside its editor, showing data."""
    wm = bpy.context.window_manager
    win = wm.windows[0] if wm.windows else None
    if win is None or not win.screen.areas:
        yield None
        return
    area = max(win.screen.areas, key=lambda a: a.width * a.height)
    before = area.ui_type
    if kind is None and isinstance(data, bpy.types.Mask | bpy.types.MovieClip):
        kind = "CLIP_EDITOR"  # moving a mask or a marker is done where it is shown
    kind = kind or EDITORS.get(op_id.split(".")[0], "VIEW_3D")
    scene = bpy.context.scene
    masking = op_id.startswith("mask.") or isinstance(data, bpy.types.Mask)
    if kind == "CLIP_EDITOR" and masking and not len(bpy.data.movieclips):
        kind = "IMAGE_EDITOR"  # the clip editor shows no mask without footage
    try:
        if isinstance(data, bpy.types.ShaderNodeTree | bpy.types.CompositorNodeTree | bpy.types.GeometryNodeTree | bpy.types.TextureNodeTree):
            area.ui_type = data.bl_idname
        elif kind == "NODE_EDITOR":
            area.ui_type = "ShaderNodeTree"
        elif kind == "UV":
            area.ui_type = "UV"
        else:
            area.type = kind
        space = area.spaces.active
        if kind == "NODE_EDITOR":
            space.pin = True
            mat = active.active_material if active is not None else None
            space.node_tree = data if data is not None else (mat.node_tree if mat else None)
        elif kind == "CLIP_EDITOR":
            clips, masks = bpy.data.movieclips, bpy.data.masks
            space.clip = data if isinstance(data, bpy.types.MovieClip) else (clips[0] if len(clips) else None)
            space.mode = "MASK" if masking else "TRACKING"
            if space.mode == "MASK":
                space.mask = data if isinstance(data, bpy.types.Mask) else (masks[0] if len(masks) else None)
        elif kind == "IMAGE_EDITOR":
            space.mode = "MASK"
            space.mask = data if isinstance(data, bpy.types.Mask) else (bpy.data.masks[0] if len(bpy.data.masks) else None)
        elif kind == "UV" and isinstance(data, bpy.types.Image):
            space.image = data
        elif kind == "SEQUENCE_EDITOR":
            win.workspace.sequencer_scene = scene
        elif kind == "DOPESHEET_EDITOR" and active is not None and active.type == "GREASEPENCIL":
            space.mode = "GPENCIL"
        region = next((r for r in area.regions if r.type == "WINDOW"), None)
        yield {"window": win, "screen": win.screen, "area": area, "region": region}
    finally:
        area.ui_type = before


def op_run_op(args):
    _BEYOND_SOFT[0] = bool(args.get("beyond_soft"))
    op_id = args.get("op")
    ok, why = _op_allowed(op_id)
    if not ok:
        raise OpError(why)
    if op_id in OP_CRASHES:
        raise OpError(f"{op_id} only works with Blender's window open; it is off here because it crashes without one")
    data = _resolve(args["data"]) if args.get("data") else None
    kind = _choice(args, "editor", None, tuple(sorted({*EDITORS.values(), "VIEW_3D"}))) if args.get("editor") else None
    props = _op_props(op_id, args.get("props"))
    names = args.get("objects") or []
    if not isinstance(names, list) or len(names) > 256:
        raise OpError("objects must be a list of up to 256 names")
    objs = [_obj(n) for n in names]
    active = objs[0] if objs else bpy.context.view_layer.objects.active
    mode = args.get("mode", "OBJECT")
    if mode not in MODES:
        raise OpError(f"mode must be one of: {', '.join(MODES)}")
    if mode == "EDIT_GREASE_PENCIL":
        mode = "EDIT"  # Blender reports the first name but only takes the second
    if mode != "OBJECT" and active is None:
        raise OpError(f"{mode} mode needs an object; list it in objects")
    sel = args.get("select")
    if sel not in (None, "all", "none"):
        raise OpError("select must be all or none")
    vl, scene = bpy.context.view_layer, bpy.context.scene
    # Back up mesh data so a failed edit leaves meshes untouched.
    backups = {}
    for o in objs:
        if o.type == "MESH" and o.data.users == 1:
            backups[o.name] = o.data.copy()
    prev_sel = {o.name for o in vl.objects if o.select_get()}
    prev_active = vl.objects.active.name if vl.objects.active else ""
    active_name = active.name if active is not None else ""
    try:
        if objs:
            for o in vl.objects:
                o.select_set(False)
            for o in objs:
                o.select_set(True)
            vl.objects.active = active
        if bpy.context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        if mode != "OBJECT":
            bpy.ops.object.mode_set(mode=mode)
            if sel and mode == "EDIT" and SELECT_ALL.get(active.type):
                getattr(bpy.ops, SELECT_ALL[active.type]).select_all(action="SELECT" if sel == "all" else "DESELECT")
            # In the background there is no undo history until something makes
            # one, and sculpt and paint operators crash without it.
            bpy.ops.ed.undo_push(message="run_op")
        fn = _op_fn(op_id)
        # No made-up context: the selection above is real, so a step that makes
        # new objects (duplicate and move) hands them to the next step.
        result = fn("EXEC_DEFAULT", **props) if data is None and kind is None and fn.poll() else None
        if result is None:
            with _editor(op_id, data, active, kind) as editor, bpy.context.temp_override(**(editor or {})):
                if not fn.poll():
                    raise OpError(f"{op_id} cannot run here (wrong mode, object type or selection)")
                result = fn("EXEC_DEFAULT", **props)
        if bpy.context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        if "FINISHED" not in result:
            raise OpError(f"{op_id} did nothing ({', '.join(sorted(result))})")
    except (RuntimeError, TypeError, ValueError, OpError) as e:
        if bpy.context.mode != "OBJECT":
            try:
                bpy.ops.object.mode_set(mode="OBJECT")
            except RuntimeError:
                pass
        for name, data in backups.items():
            o = bpy.data.objects.get(name)
            if o is not None and o.type == "MESH":
                old, was = o.data, o.data.name  # the name is gone once the mesh is
                o.data = data
                if old.users == 0:
                    bpy.data.meshes.remove(old)
                data.name = was
        backups.clear()
        msg = str(e).replace("Error: ", "").strip()
        raise OpError(msg if isinstance(e, OpError) else f"{op_id} failed: {msg[:400]}")
    finally:
        for d in backups.values():
            if d.users == 0:
                bpy.data.meshes.remove(d)
        # The operator may have deleted objects or moved to a new scene.
        if bpy.context.scene == scene:
            for o in vl.objects:
                o.select_set(o.name in prev_sel)
            if prev_active in vl.objects:
                vl.objects.active = vl.objects[prev_active]
    out = {"op": op_id, "result": "FINISHED"}
    if active_name in bpy.data.objects and active.type == "MESH":
        me = active.data
        out["mesh"] = {"object": active.name, "verts": len(me.vertices), "faces": len(me.polygons)}
    return out


OPS = {
    "describe": op_describe,
    "set_props": op_set_props,
    "modifier": op_modifier,
    "constraint": op_constraint,
    "node_graph": op_node_graph,
    "run_op": op_run_op,
}
