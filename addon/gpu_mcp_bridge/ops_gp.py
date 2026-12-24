"""Grease Pencil (v3, Blender 4.3+) 2D drawing and animation as fixed operations.

Same rules as ops.py: named functions, bounded arguments, no eval or exec.
Drawings live on a plane: "front" draws on local X/Z (seen from -Y, the
default sprite camera), "top" on local X/Y. 2D points [x, y] are placed on
that plane; 3D points [x, y, z] are local coordinates.
"""

import math

import bpy

from .ops import OpError, _choice, _int, _name, _num, _obj, _scene, _vec

PLANES = ("front", "top")
BLEND = ("REGULAR", "HARDLIGHT", "ADD", "SUBTRACT", "MULTIPLY", "DIVIDE")
SHAPES = ("line", "rect", "ellipse", "polygon", "arc")
GP_MODIFIERS = {
    "thickness": "GREASE_PENCIL_THICKNESS",
    "smooth": "GREASE_PENCIL_SMOOTH",
    "noise": "GREASE_PENCIL_NOISE",
    "build": "GREASE_PENCIL_BUILD",
    "outline": "GREASE_PENCIL_OUTLINE",
    "dash": "GREASE_PENCIL_DASH",
    "simplify": "GREASE_PENCIL_SIMPLIFY",
    "subdivide": "GREASE_PENCIL_SUBDIV",
    "tint": "GREASE_PENCIL_TINT",
    "offset": "GREASE_PENCIL_OFFSET",
    "array": "GREASE_PENCIL_ARRAY",
    "mirror": "GREASE_PENCIL_MIRROR",
    "line_art": "LINEART",
}
MAX_STROKES = 256
MAX_POINTS = 2048
MAX_TOTAL_POINTS = 65536


def _rgba(args, key, default):
    v = args.get(key, default)
    if not (isinstance(v, (list, tuple)) and len(v) in (3, 4)):
        raise OpError(f"{key} must be [r, g, b] or [r, g, b, a]")
    v = [float(x) for x in v]
    if any(not 0 <= x <= 1 for x in v):
        raise OpError(f"{key} values must be 0..1")
    return v if len(v) == 4 else v + [1.0]


def _gp(name):
    o = _obj(name)
    if o.type != "GREASEPENCIL":
        raise OpError(f"{name} is not a Grease Pencil object")
    return o


def _layer(gp, name, create=True):
    L = gp.layers.get(name)
    if L is None:
        if not create:
            raise OpError(f"no layer named {name!r}")
        L = gp.layers.new(name)
        L.use_lights = False  # flat 2D colors unless asked for
    return L


def _plane(o):
    return o.get("bgmcp_plane", "front")


def _to_local(p, plane):
    if not isinstance(p, (list, tuple)) or len(p) not in (2, 3):
        raise OpError("each point must be [x, y] or [x, y, z]")
    p = [float(x) for x in p]
    if any(not math.isfinite(x) or abs(x) > 1e4 for x in p):
        raise OpError("point coordinates must be finite and within 10 km")
    if len(p) == 3:
        return tuple(p)
    x, y = p
    return (x, 0.0, y) if plane == "front" else (x, y, 0.0)


def _shape_points(s):
    kind = _choice(s, "shape", "line", SHAPES)
    if kind == "line":
        pts = s.get("points")
        if not isinstance(pts, list) or len(pts) < 2:
            raise OpError("a line needs at least 2 points")
        return pts, bool(s.get("cyclic", False))
    cx, cy = _vec(s, "center", [0, 0], n=2)
    w, h = _vec(s, "size", [1, 1], 0.0001, 1e4, n=2)
    if kind == "rect":
        return [[cx - w / 2, cy - h / 2], [cx + w / 2, cy - h / 2],
                [cx + w / 2, cy + h / 2], [cx - w / 2, cy + h / 2]], True
    if kind == "polygon":
        n = _int(s, "sides", 6, 3, 256)
        a0, a1, closed = 90.0, 450.0, True
    elif kind == "arc":
        n = _int(s, "segments", 32, 2, MAX_POINTS - 1)
        a0 = _num(s, "start_deg", 0, -3600, 3600)
        a1 = _num(s, "end_deg", 180, -3600, 3600)
        closed = False
    else:  # ellipse
        n = _int(s, "segments", 48, 3, MAX_POINTS)
        a0, a1, closed = 0.0, 360.0, True
    count = n if closed else n + 1
    step = (a1 - a0) / n
    pts = []
    for i in range(count):
        a = math.radians(a0 + i * step)
        pts.append([cx + w / 2 * math.cos(a), cy + h / 2 * math.sin(a)])
    return pts, closed


def _material_index(o, name):
    if not name:
        return 0
    for i, m in enumerate(o.data.materials):
        if m and m.name == name:
            return i
    raise OpError(f"{o.name} has no material {name!r}; add it with gp_material first")


# ------------------------------------------------------------------ ops

def op_gp_new(args):
    name = _name(args)
    if name in bpy.data.objects:
        raise OpError(f"an object named {name!r} already exists")
    plane = _choice(args, "plane", "front", PLANES)
    gp = bpy.data.grease_pencils.new(name)
    o = bpy.data.objects.new(name, gp)
    _scene().collection.objects.link(o)
    o["bgmcp_plane"] = plane
    o.location = _vec(args, "location", [0, 0, 0])
    o.rotation_euler = [math.radians(a) for a in _vec(args, "rotation_deg", [0, 0, 0], -36000, 36000)]
    layer = _name(args, "layer", required=False) or "Ink"
    gp.layers.new(layer).use_lights = bool(args.get("lit", False))
    m = bpy.data.materials.new(f"{name}_ink")
    bpy.data.materials.create_gpencil_data(m)
    m.grease_pencil.color = _rgba(args, "color", [0.02, 0.02, 0.02, 1])
    m.grease_pencil.show_fill = False
    m.grease_pencil.fill_color = (0, 0, 0, 0)  # line only; add fills with gp_material
    gp.materials.append(m)
    return {"name": o.name, "plane": plane, "layer": layer, "material": m.name}


def op_gp_material(args):
    o = _gp(_name(args, "object"))
    mname = _name(args, "material")
    m = bpy.data.materials.get(mname)
    if m is None:
        m = bpy.data.materials.new(mname)
    new = m.grease_pencil is None
    if new:
        bpy.data.materials.create_gpencil_data(m)
    g = m.grease_pencil
    g.color = _rgba(args, "color", list(g.color))
    g.show_stroke = bool(args.get("stroke", True if new else g.show_stroke))
    g.show_fill = bool(args.get("fill", "fill_color" in args or g.show_fill))
    if "fill_color" in args:
        g.fill_color = _rgba(args, "fill_color", [1, 1, 1, 1])
    if m.name not in [x.name for x in o.data.materials if x]:
        o.data.materials.append(m)
    return {"material": m.name, "index": _material_index(o, m.name),
            "stroke": g.show_stroke, "fill": g.show_fill}


def op_gp_layer(args):
    o = _gp(_name(args, "object"))
    L = _layer(o.data, _name(args, "layer"))
    if "opacity" in args:
        L.opacity = _num(args, "opacity", 1, 0, 1)
    if "blend_mode" in args:
        L.blend_mode = _choice(args, "blend_mode", "REGULAR", BLEND)
    if "hide" in args:
        L.hide = bool(args["hide"])
    if "use_lights" in args:
        L.use_lights = bool(args["use_lights"])
    if "tint_color" in args:
        L.tint_color = _rgba(args, "tint_color", [1, 1, 1])[:3]
    if "tint_factor" in args or ("tint_color" in args and L.tint_factor == 0):
        # A new color on a layer already tinted keeps its strength.
        L.tint_factor = _num(args, "tint_factor", 1, 0, 1)
    if "offset" in args:
        L.translation = _vec(args, "offset", [0, 0, 0])
    if "order" in args:
        top = _choice(args, "order", "top", ("top", "bottom"))
        gp = o.data
        if top == "top":
            gp.layers.move_top(L)
        else:
            gp.layers.move_bottom(L)
    return {"layer": L.name, "opacity": round(L.opacity, 4), "blend_mode": L.blend_mode,
            "hide": L.hide, "layers": [x.name for x in o.data.layers]}


def op_gp_draw(args):
    o = _gp(_name(args, "object"))
    lname = _name(args, "layer", required=False)
    if not lname:
        lname = o.data.layers[0].name if len(o.data.layers) else "Ink"
    frame_no = _int(args, "frame", _scene().frame_current, -100000, 100000)
    strokes = args.get("strokes")
    if not isinstance(strokes, list) or not 1 <= len(strokes) <= MAX_STROKES:
        raise OpError(f"strokes must be a list of 1..{MAX_STROKES}")
    plane = _plane(o)
    built = []
    total = 0
    for i, s in enumerate(strokes):
        if not isinstance(s, dict):
            raise OpError(f"strokes[{i}] must be an object")
        pts, closed = _shape_points(s)
        if len(pts) > MAX_POINTS:
            raise OpError(f"strokes[{i}] has more than {MAX_POINTS} points")
        total += len(pts)
        radii = s.get("radii")
        if radii is not None and (not isinstance(radii, list) or len(radii) != len(pts)):
            raise OpError(f"strokes[{i}].radii must have one value per point")
        # Resolve everything that can fail before the drawing is touched, so a
        # rejected call leaves no half-made strokes behind.
        s = dict(s)
        s["_mat"] = _material_index(o, s.get("material"))
        s["_radius"] = _num(s, "radius", 0.02, 0.0005, 5)
        s["_opacity"] = _num(s, "opacity", 1, 0, 1)
        if "fill_color" in s:
            s["_fill_color"] = _rgba(s, "fill_color", [1, 1, 1, 1])
        if radii is not None:
            radii = [max(0.0005, min(5.0, float(x))) for x in radii]
        built.append((s, [_to_local(p, plane) for p in pts], closed, radii))
    if total > MAX_TOTAL_POINTS:
        raise OpError(f"at most {MAX_TOTAL_POINTS} points per call")
    L = _layer(o.data, lname)
    frame = next((f for f in L.frames if f.frame_number == frame_no), None)
    if frame is None:
        frame = L.frames.new(frame_no)
    d = frame.drawing
    if args.get("replace") and len(d.strokes):
        d.remove_strokes()
    start = len(d.strokes)
    next_fill = 1 + max((st.fill_id for st in d.strokes), default=0)
    d.add_strokes([len(p) for _, p, _, _ in built])
    for k, (s, pts, closed, radii) in enumerate(built):
        st = d.strokes[start + k]
        for j, p in enumerate(pts):
            pt = st.points[j]
            pt.position = p
            pt.radius = s["_radius"] if radii is None else radii[j]
            pt.opacity = s["_opacity"]
        st.cyclic = bool(s.get("cyclic", closed))
        st.material_index = s["_mat"]
        mat = o.data.materials[st.material_index] if len(o.data.materials) else None
        wants_fill = bool(mat and mat.grease_pencil and mat.grease_pencil.show_fill)
        if s.get("fill", wants_fill and st.cyclic):
            # Blender 5.x only fills strokes that belong to a fill group.
            st.fill_id = next_fill
            next_fill += 1
        if "_fill_color" in s:
            st.fill_color = s["_fill_color"]
            st.fill_opacity = 1.0
    d.tag_positions_changed()
    return {"object": o.name, "layer": L.name, "frame": frame_no,
            "added": len(built), "points": total, "strokes_in_frame": len(d.strokes)}


def op_gp_frames(args):
    o = _gp(_name(args, "object"))
    L = _layer(o.data, _name(args, "layer"), create=False)
    action = _choice(args, "action", "copy", ("copy", "move", "delete", "clear"))
    f = _int(args, "frame", 1, -100000, 100000)
    numbers = {x.frame_number for x in L.frames}
    if f not in numbers:
        raise OpError(f"layer {L.name!r} has no frame {f}; frames: {sorted(numbers)[:50]}")
    if action in ("copy", "move"):
        to = _int(args, "to", f + 1, -100000, 100000)
        if to in numbers:
            L.frames.remove(to)
        if action == "copy":
            L.frames.copy(f, to)
        else:
            L.frames.move(f, to)
    elif action == "delete":
        L.frames.remove(f)
    else:
        d = next(x for x in L.frames if x.frame_number == f).drawing
        if len(d.strokes):
            d.remove_strokes()
    return {"layer": L.name, "frames": sorted(x.frame_number for x in L.frames)}


def op_gp_modifier(args):
    o = _gp(_name(args, "object"))
    kind = _choice(args, "kind", "thickness", tuple(GP_MODIFIERS))
    m = o.modifiers.new(name=kind, type=GP_MODIFIERS[kind])
    try:
        _setup_gp_modifier(o, m, kind, args)
    except Exception:
        o.modifiers.remove(m)  # a rejected call leaves nothing behind
        raise
    return {"object": o.name, "modifier": m.name, "type": m.type}


def _setup_gp_modifier(o, m, kind, args):
    if kind == "thickness":
        m.thickness_factor = _num(args, "factor", 2, 0, 100)
        m.use_weight_factor = False
    elif kind == "smooth":
        m.factor = _num(args, "factor", 0.5, 0, 1)
        m.step = _int(args, "steps", 1, 1, 10)
    elif kind == "noise":
        m.factor = _num(args, "factor", 0.5, 0, 10)
        m.noise_scale = _num(args, "scale", 0.5, 0, 100)
        m.seed = _int(args, "seed", 1, 0, 100000)
    elif kind == "build":
        m.mode = _choice(args, "mode", "SEQUENTIAL", ("SEQUENTIAL", "CONCURRENT", "ADDITIVE"))
        m.transition = _choice(args, "transition", "GROW", ("GROW", "SHRINK", "FADE"))
        m.length = _num(args, "length", 50, 1, 10000)
        m.start_delay = _num(args, "delay", 0, 0, 10000)
    elif kind == "outline":
        m.thickness = _int(args, "width", 2, 1, 1000)
        m.subdivision = _int(args, "subdivisions", 3, 0, 10)
    elif kind == "dash":
        seg = m.segments.add() if len(m.segments) == 0 else m.segments[0]
        seg.dash = _int(args, "dash", 4, 1, 1000)
        seg.gap = _int(args, "gap", 2, 0, 1000)
    elif kind == "simplify":
        m.mode = "ADAPTIVE"
        m.factor = _num(args, "factor", 0.01, 0, 100)
    elif kind == "subdivide":
        m.level = _int(args, "levels", 1, 1, 5)
    elif kind == "tint":
        m.color = _rgba(args, "color", [1, 0.5, 0, 1])[:3]
        m.factor = _num(args, "factor", 0.5, 0, 1)
    elif kind == "offset":
        m.location = _vec(args, "location", [0, 0, 0])
        m.rotation = [math.radians(a) for a in _vec(args, "rotation_deg", [0, 0, 0], -3600, 3600)]
        m.scale = _vec(args, "scale_xyz", [1, 1, 1], -100, 100)
    elif kind == "array":
        m.count = _int(args, "count", 3, 1, 256)
        m.use_relative_offset = True
        m.relative_offset = _vec(args, "offset", [1, 0, 0], -100, 100)
    elif kind == "mirror":
        axis = _choice(args, "axis", "x", ("x", "y", "z"))
        m.use_axis_x, m.use_axis_y, m.use_axis_z = (axis == "x", axis == "y", axis == "z")
    elif kind == "line_art":
        src = args.get("source")
        if src:
            m.source_type = "OBJECT"
            m.source_object = _obj(_name(args, "source"))
        else:
            m.source_type = "SCENE"
        if len(o.data.materials) == 0:
            raise OpError("add a material with gp_material first")
        L = _layer(o.data, _name(args, "layer", required=False) or "LineArt")
        m.target_layer = L.name
        m.target_material = o.data.materials[0]
        m.radius = _num(args, "radius", 0.01, 0.0005, 1)


def op_gp_info(args):
    o = _gp(_name(args, "object"))
    layers = []
    for L in o.data.layers:
        frames = []
        for f in L.frames:
            d = f.drawing
            frames.append({"frame": f.frame_number, "strokes": len(d.strokes),
                           "points": sum(len(s.points) for s in d.strokes)})
        layers.append({"name": L.name, "opacity": round(L.opacity, 4), "hide": L.hide,
                       "blend_mode": L.blend_mode, "frames": frames[:256]})
    return {"name": o.name, "plane": _plane(o),
            "materials": [m.name for m in o.data.materials if m],
            "modifiers": [m.name for m in o.modifiers], "layers": layers}


OPS = {
    "gp_new": op_gp_new,
    "gp_material": op_gp_material,
    "gp_layer": op_gp_layer,
    "gp_draw": op_gp_draw,
    "gp_frames": op_gp_frames,
    "gp_modifier": op_gp_modifier,
    "gp_info": op_gp_info,
}
