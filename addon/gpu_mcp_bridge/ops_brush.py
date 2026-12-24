"""Blender's own brushes and drawn shapes, with nothing on screen.

A brush stroke in Blender is a list of points on the screen. Without a window
the 3D view never draws, so Blender keeps the view it was saved with and
nothing can turn it (asking it to crashes: it needs a graphics context).
So the model comes to the view: a stand-in that shares the object's mesh,
drawing or hair is placed in front of the stored view, turned the way we want
to look at it, brushed there, and removed. The edits land in the shared data;
the object itself never moves. It works the same with a window open, where the
user's view stays as it is.

Two placements are used. Strokes that reach by distance get a stand-in of true
shape. Drawn shapes and pictures work by what lies behind each pixel, so their
stand-in is pressed flat along the line of sight, which makes a perspective
view cut straight, as an orthographic one does.

Same rules as ops.py: named functions, bounded arguments, no eval or exec.
"""

import contextlib
import math
import os

import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

from .ops import OpError, _choice, _int, _name, _num, _obj, _scene, _vec
from .ops_rna import _apply_props
from . import ops_brush_own as own

MAX_STROKES = 64
MAX_PATH = 512
MAX_DABS = 8192
MAX_VERTS = 2_000_000
FLAT = 0.001     # how thin the stand-in for drawn shapes is
DEPTH = 8.0      # metres in front of the view the stand-in sits

# mode here -> Blender's mode, object type, brush file, operator, where its paint settings are, what the brush calls its type
KINDS = {
    "sculpt": ("SCULPT", "MESH", "mesh_sculpt", "sculpt.brush_stroke", "sculpt", "sculpt_brush_type"),
    "image": ("TEXTURE_PAINT", "MESH", "mesh_texture", "paint.image_paint", "image_paint", "image_brush_type"),
    "vertex": ("VERTEX_PAINT", "MESH", "mesh_vertex", "paint.vertex_paint", "vertex_paint", "vertex_brush_type"),
    "weight": ("WEIGHT_PAINT", "MESH", "mesh_weight", "paint.weight_paint", "weight_paint", "weight_brush_type"),
    "hair": ("SCULPT_CURVES", "CURVES", "curve_sculpt", "sculpt_curves.brush_stroke", "curves_sculpt", "curves_sculpt_brush_type"),
    "gp_draw": ("PAINT_GREASE_PENCIL", "GREASEPENCIL", "gp_draw", "grease_pencil.brush_stroke", "gpencil_paint", "gpencil_brush_type"),
    "gp_sculpt": ("SCULPT_GREASE_PENCIL", "GREASEPENCIL", "gp_sculpt", "grease_pencil.sculpt_paint", "gpencil_sculpt_paint", "gpencil_sculpt_brush_type"),
    "gp_vertex": ("VERTEX_GREASE_PENCIL", "GREASEPENCIL", "gp_vertex", "grease_pencil.vertex_brush_stroke", "gpencil_vertex_paint", "gpencil_vertex_brush_type"),
    "gp_weight": ("WEIGHT_GREASE_PENCIL", "GREASEPENCIL", "gp_weight", "grease_pencil.weight_brush_stroke", "gpencil_weight_paint", "gpencil_weight_brush_type"),
}
DEFAULT_BRUSH = {"sculpt": "Draw", "image": "Paint Hard", "vertex": "Paint Hard", "weight": "Set Weight", "hair": "Comb",
                 "gp_draw": "Pencil", "gp_sculpt": "Grab", "gp_vertex": "Paint", "gp_weight": "Paint"}
VIEWS = {"front": (0, 1, 0), "back": (0, -1, 0), "left": (1, 0, 0), "right": (-1, 0, 0), "top": (0, 0, -1), "bottom": (0, 0, 1)}
# Sculpt brushes that take hold of the surface at the first point and move it along the path.
DRAGS = {"GRAB", "SNAKE_HOOK", "THUMB", "ELASTIC_DEFORM", "POSE", "BOUNDARY", "ROTATE", "NUDGE"}
CLOTH_DRAGS = {"GRAB", "SNAKE_HOOK", "DRAG"}
FALLOFF = {"SMOOTH": lambda p: 3 * p * p - 2 * p ** 3, "SMOOTHER": lambda p: p ** 3 * (p * (p * 6 - 15) + 10), "SHARP": lambda p: p * p,
           "ROOT": lambda p: math.sqrt(p), "SPHERE": lambda p: math.sqrt(max(0.0, 2 * p - p * p)), "LIN": lambda p: p, "POW4": lambda p: p ** 4,
           "INVSQUARE": lambda p: p * (2 - p), "CONSTANT": lambda p: 1.0}
# Sculpt brushes whose strength Blender does not weaken for overlapping dabs.
NO_OVERLAP = {"GRAB", "SNAKE_HOOK", "ROTATE", "ELASTIC_DEFORM", "POSE", "BOUNDARY", "CLOTH", "MASK", "DRAW_FACE_SETS", "SMOOTH", "LAYER",
              "DISPLACEMENT_ERASER", "DISPLACEMENT_SMEAR", "SIMPLIFY"}
HALF_OVERLAP = {"CLAY", "PLANE", "MULTIPLANE_SCRAPE"}
OWN = {"hair", "gp_sculpt", "gp_vertex", "gp_weight"}  # Blender runs these only under a mouse; see ops_brush_own.py
PAINTS_COLOR = {"PAINT", "SMEAR", "BLUR"}


# --------------------------------------------------------------- the view

def _view():
    """An open 3D view and its drawing area, as overrides for an operator."""
    wm = bpy.context.window_manager
    for win in wm.windows:
        for area in sorted(win.screen.areas, key=lambda a: -a.width * a.height):
            if area.type != "VIEW_3D":
                continue
            region = next((r for r in area.regions if r.type == "WINDOW"), None)
            rv = area.spaces.active.region_3d
            if region is None or rv is None or region.width < 64 or region.height < 64:
                continue
            if abs(np.linalg.det(np.array(rv.perspective_matrix))) > 1e-9:
                return {"window": win, "screen": win.screen, "area": area, "region": region, "region_data": rv}
    raise OpError("brushes need a 3D view in Blender's window layout, and this file has none; with a window open, turn one area into a 3D Viewport")


def _pixel(view, p):
    """World point to pixels in the region."""
    r = view["region"]
    x, y, _, w = view["region_data"].perspective_matrix @ Vector((*p, 1.0))
    return (r.width / 2 * (1 + x / w), r.height / 2 * (1 + y / w))


def _placement(view, center, size, look, share=0.7, flat=1.0):
    """The move that brings world space in front of the view, looking along `look`.

    Returns (matrix, scale, metres per pixel at the stand-in)."""
    rv, region = view["region_data"], view["region"]
    full = np.array(rv.perspective_matrix)
    back = np.linalg.inv(full)

    def ray(sx, sy):
        a, b = (back @ np.array([sx, sy, z, 1.0]) for z in (0.0, 0.5))
        a, b = a[:3] / a[3], b[:3] / b[3]
        if np.abs(full[3, :3]).max() < 1e-9:  # orthographic
            return a
        wa, wb = full[3, :3] @ a + full[3, 3], full[3, :3] @ b + full[3, 3]
        return a + (b - a) * (DEPTH - wa) / (wb - wa)

    f = Vector(look).normalized()
    up = Vector((0, 0, 1)) if abs(f.z) < 0.99 else Vector((0, 1, 0))
    right = f.cross(up).normalized()
    to_view = np.array([right, right.cross(f), -f])
    from_view = np.array(rv.view_matrix)[:3, :3].T
    middle = ray(0, 0)
    per_pixel = float(np.linalg.norm(ray(2 / region.width, 0) - middle))
    scale = per_pixel * min(region.width, region.height) * share / max(size, 1e-6)
    m = np.eye(4)
    m[:3, :3] = from_view @ np.diag([scale, scale, scale * flat]) @ to_view
    m[:3, 3] = middle - m[:3, :3] @ np.array(center)
    return Matrix(m.tolist()), scale, per_pixel


class _Kept:
    """Settings changed for one call, put back afterwards."""

    def __init__(self):
        self.old = []

    def set(self, owner, **values):
        for k, v in values.items():
            old = getattr(owner, k)
            if hasattr(old, "__len__") and not isinstance(old, (str, set)) and not hasattr(old, "bl_rna"):
                old = tuple(old)
            self.old.append((owner, k, old))
            setattr(owner, k, v)

    def restore(self):
        for owner, k, v in reversed(self.old):
            try:
                setattr(owner, k, v)
            except (ReferenceError, TypeError, AttributeError, RuntimeError):
                pass  # the owner went away with the stand-in
        self.old.clear()


def _stand_in(o, move):
    """A copy of the object that shares its data, free of parents, constraints and keys."""
    t = o.copy()
    t.parent = None
    t.constraints.clear()
    t.animation_data_clear()
    t.hide_viewport = t.hide_select = False
    _scene().collection.objects.link(t)
    t.matrix_world = move @ o.matrix_world
    return t


@contextlib.contextmanager
def _at_the_view(o, mode, center, size, look, share=0.7, flat=1.0, along=()):
    """Put a stand-in for `o` in front of the view and enter `mode`.

    Yields (view, stand-in, move, scale, metres per pixel)."""
    view = _view()
    vl = bpy.context.view_layer
    if bpy.context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    selected, active = [x for x in vl.objects if x.select_get()], vl.objects.active
    move, scale, per_pixel = _placement(view, center, size, look, share, flat)
    made, surface = [], None
    try:
        t = _stand_in(o, move)
        made.append(t)
        for other in along:
            made.append(_stand_in(other, move))
        if o.type == "CURVES" and o.data.surface is not None:
            surface = o.data.surface
            made.append(_stand_in(surface, move))
            o.data.surface = made[-1]
        for x in vl.objects:
            x.select_set(False)
        t.select_set(True)
        vl.objects.active = t
        space = view["area"].spaces.active
        if space.local_view is not None:
            for x in made:
                x.local_view_set(space, True)
        vl.update()
        with bpy.context.temp_override(**view):
            bpy.ops.object.mode_set(mode=mode)
            # In the background there is no undo history until something makes
            # one, and strokes crash without it.
            bpy.ops.ed.undo_push(message="Brush")
            try:
                yield view, t, move, scale, per_pixel
            finally:
                if bpy.context.mode != "OBJECT":
                    bpy.ops.object.mode_set(mode="OBJECT")
    finally:
        if surface is not None:
            o.data.surface = surface
        for x in made:
            bpy.data.objects.remove(x)
        for x in selected:
            x.select_set(True)
        vl.objects.active = active
        if hasattr(o.data, "update"):
            o.data.update()
        o.data.update_tag()
        vl.update()


# --------------------------------------------------------------- arguments

def _points(s, key, label, lo=1):
    raw = s.get(key)
    if not isinstance(raw, list) or not lo <= len(raw) <= MAX_PATH:
        raise OpError(f"{label}.{key} needs {lo} to {MAX_PATH} points")
    out = []
    for p in raw:
        out.append(Vector(_vec({"point": p}, "point", None, -1e5, 1e5)))
    return out


def _look(args, default=None):
    v = args.get("view")
    if v is None:
        return Vector(default) if default is not None else None
    if isinstance(v, str):
        if v not in VIEWS:
            raise OpError(f"view must be one of {', '.join(VIEWS)}, or [x, y, z]: the direction you look in")
        return Vector(VIEWS[v])
    d = Vector(_vec(args, "view", None, -1e4, 1e4))
    if d.length < 1e-6:
        raise OpError("view must point somewhere")
    return d.normalized()


def _brush_file(kind):
    for where in ("LOCAL", "SYSTEM"):
        root = bpy.utils.resource_path(where)
        path = os.path.join(root, "datafiles", "assets", "brushes", f"essentials_brushes-{KINDS[kind][2]}.blend") if root else ""
        if path and os.path.isfile(path):
            return path
    raise OpError("this Blender has no brush library")


_NAMES = {}


def _brush_names(kind):
    if kind not in _NAMES:
        with bpy.data.libraries.load(_brush_file(kind), assets_only=True) as (found, _):
            _NAMES[kind] = sorted(found.brushes)
    return _NAMES[kind]


def _brush_name(kind, asked):
    names = _brush_names(kind)
    if asked is None:
        return DEFAULT_BRUSH[kind]
    if not isinstance(asked, str):
        raise OpError("brush must be a name")

    def plain(s):
        return "".join(c for c in s.lower() if c.isalnum())
    for n in names:
        if plain(n) == plain(asked):
            return n
    raise OpError(f"no {kind} brush named {asked!r}. There are: {', '.join(n.strip() for n in names)}")


_FACTS = {}


def _facts(kind, name):
    """A brush's type, its cloth action and its spacing, read without leaving the brush in the file."""
    if (kind, name) not in _FACTS:
        had, libs = {b.as_pointer() for b in bpy.data.brushes}, {x.as_pointer() for x in bpy.data.libraries}
        with bpy.data.libraries.load(_brush_file(kind), link=True, assets_only=True) as (_, want):
            want.brushes = [name]
        b = want.brushes[0]
        btype = getattr(b, KINDS[kind][5])
        _FACTS[kind, name] = (btype, b.cloth_deform_type if btype == "CLOTH" else None, b.spacing)
        if b.as_pointer() not in had:
            bpy.data.brushes.remove(b)
        for x in list(bpy.data.libraries):
            if x.as_pointer() not in libs:
                bpy.data.libraries.remove(x)
    return _FACTS[kind, name]


def _activate(kind, name):
    bpy.ops.brush.asset_activate(asset_library_type="ESSENTIALS",
                                 relative_asset_identifier=f"brushes/essentials_brushes-{KINDS[kind][2]}.blend/Brush/{name}")
    paint = getattr(bpy.context.tool_settings, KINDS[kind][4])
    if paint.brush is None or paint.brush.name != name:
        raise OpError(f"Blender did not take up the brush {name!r}")
    return paint, paint.brush


def _activate_copy(kind, name):
    """A copy of the brush that belongs to this file. Blender ignores a texture given to a library brush."""
    with bpy.data.libraries.load(_brush_file(kind), link=False, assets_only=True) as (_, want):
        want.brushes = [name]
    brush = want.brushes[0]
    brush.name = "bgmcp_brush"
    if brush.asset_data is None:
        brush.asset_mark()
    bpy.ops.brush.asset_activate(asset_library_type="LOCAL", asset_library_identifier="", relative_asset_identifier=f"Brush/{brush.name}")
    paint = getattr(bpy.context.tool_settings, KINDS[kind][4])
    if paint.brush != brush:
        bpy.data.brushes.remove(brush)
        raise OpError(f"Blender did not take up the brush {name!r}")
    return paint, brush


def _kind(args, o):
    kind = args.get("mode")
    if kind is None:
        kind = {"MESH": "sculpt", "CURVES": "hair", "GREASEPENCIL": "gp_draw"}.get(o.type)
    if kind not in KINDS:
        raise OpError(f"mode must be one of: {', '.join(KINDS)}")
    if o.type != KINDS[kind][1]:
        need = {"MESH": "a mesh", "CURVES": "a hair object (Curves)", "GREASEPENCIL": "a Grease Pencil drawing"}[KINDS[kind][1]]
        raise OpError(f"{kind} brushes work on {need}; {o.name} is a {o.type}")
    return kind


def _group(o, args):
    """The vertex group to paint: the one named (made if missing), else the active one."""
    if args.get("group") is not None:
        name = _name(args, "group")
        o.vertex_groups.active = o.vertex_groups.get(name) or o.vertex_groups.new(name=name)
    elif o.vertex_groups.active is None:
        o.vertex_groups.new(name="Group")


def _image(name):
    img = bpy.data.images.get(name)
    if img is None:
        raise OpError(f"no picture named {name!r}. There are: {', '.join(i.name for i in bpy.data.images) or 'none'}")
    return img


# --------------------------------------------------------------- strokes

def _surface(o):
    """Nearest-point search on the object as it is seen, in world space."""
    src = o.data.surface if o.type == "CURVES" else o
    if src is None or src.type != "MESH":
        return None
    me = src.data if o.type == "MESH" else src.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
    if not len(me.polygons):
        return None
    m = src.matrix_world
    n = len(me.vertices)
    co = np.empty(n * 3, dtype=np.float32)
    me.vertices.foreach_get("co", co)
    mat = np.array(m)
    co = co.reshape(n, 3) @ mat[:3, :3].T + mat[:3, 3]
    me.calc_loop_triangles()
    tri = np.empty(len(me.loop_triangles) * 3, dtype=np.int32)
    me.loop_triangles.foreach_get("vertices", tri)
    return BVHTree.FromPolygons(co.tolist(), tri.reshape(-1, 3).tolist())


def _resample(points, pressure, step):
    """Even dabs along the path, as Blender's own spacing makes them."""
    if len(points) == 1:
        return [(points[0], pressure[0])]
    out, left = [(points[0], pressure[0])], step
    for (a, pa), (b, pb) in zip(zip(points, pressure), zip(points[1:], pressure[1:])):
        length = (b - a).length
        at = left
        while at < length:
            t = at / length
            out.append((a.lerp(b, t), pa + (pb - pa) * t))
            if len(out) > MAX_DABS:
                raise OpError(f"a stroke needs over {MAX_DABS} dabs; use a larger radius or a shorter path")
            at += step
        left = at - length
    if (out[-1][0] - points[-1]).length > step * 0.25:
        out.append((points[-1], pressure[-1]))
    return out


def _facing(normals, default=(0, -1, 0)):
    n = sum(normals, Vector())
    return n.normalized() if n.length > 1e-6 else Vector(default)


def _view_groups(dabs, normals, limit=0.7):
    """Split a stroke where the surface turns away from one view (about 45 degrees)."""
    groups, start = [], 0
    for i in range(1, len(dabs) + 1):
        if i < len(dabs):
            mean = _facing(normals[start:i + 1])
            if all(n.dot(mean) > limit for n in normals[start:i + 1]):
                continue
        groups.append((max(0, start - 1) if start else 0, i))  # one dab shared, so a smear carries on
        start = i
    return groups


def _bounds(points):
    lo = Vector([min(p[i] for p in points) for i in range(3)])
    hi = Vector([max(p[i] for p in points) for i in range(3)])
    return (lo + hi) / 2, (hi - lo).length


def _overlap(brush):
    """How much Blender weakens each dab because its neighbours cover the same spot.

    A stroke drawn by hand gets this from Blender; a stroke given as a list does not."""
    if not brush.use_space_attenuation or brush.spacing >= 100:
        return 1.0
    curve = brush.curve_distance_falloff
    curve.initialize()
    n, h = 100 // brush.spacing, brush.spacing / 50

    def fall(x):
        return FALLOFF[brush.curve_distance_falloff_preset](1 - x) if brush.curve_distance_falloff_preset in FALLOFF \
            else max(0.0, curve.evaluate(curve.curves[0], x))
    peak = max(sum(fall(x) for x in (abs(i / 10 - 1 + j * h) for j in range(n)) if x < 1) for i in range(10))
    return 1 / peak if peak > 0 else 1.0


def _run(op, view, dabs, t, radius_px, invert):
    inv = t.matrix_world.inverted()
    strokes = []
    for i, (p, pressure) in enumerate(dabs):
        px = _pixel(view, p)
        strokes.append({"name": "", "location": (inv @ p)[:], "mouse": px, "mouse_event": px, "pressure": pressure,
                        "size": radius_px * pressure if op == "paint.image_paint" else radius_px,
                        "x_tilt": 0.0, "y_tilt": 0.0, "time": i * 0.02, "is_start": i == 0})
    cat, name = op.split(".")
    fn = getattr(getattr(bpy.ops, cat), name)
    if not fn.poll():
        raise OpError(f"{op} cannot run on this object")
    result = fn("EXEC_DEFAULT", stroke=strokes, mode="INVERT" if invert else "NORMAL")
    if "FINISHED" not in result:
        raise OpError("Blender did not accept the stroke")


def _state(o, kind):
    """What the brush may change, by name, to tell the caller how much it did."""
    d = o.data

    def read(attribute, into):
        key, wide, t = {"FLOAT": ("value", 1, np.float32), "INT": ("value", 1, np.int32), "BOOLEAN": ("value", 1, bool), "FLOAT_VECTOR": ("vector", 3, np.float32),
                        "FLOAT_COLOR": ("color", 4, np.float32), "BYTE_COLOR": ("color", 4, np.float32), "FLOAT2": ("vector", 2, np.float32)}.get(attribute.data_type, (None, 0, None))
        if key:
            v = np.empty(len(attribute.data) * wide, t)
            attribute.data.foreach_get(key, v)
            out[into] = v
    out = {}
    if kind in ("sculpt", "vertex", "shape"):
        for name in ("position", ".sculpt_mask", ".sculpt_face_set", ".hide_vert"):
            if name in d.attributes:
                read(d.attributes[name], name)
        if d.color_attributes.active_color is not None:
            read(d.color_attributes.active_color, "color")
        if any(m.type == "MULTIRES" for m in o.modifiers):
            ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
            v = np.empty(len(ev.vertices) * 3, np.float32)
            ev.vertices.foreach_get("co", v)
            out["detail"] = v
    elif kind == "weight":
        g = o.vertex_groups.active
        w = np.zeros(len(d.vertices), np.float32)
        if g is not None:
            for v in d.vertices:
                for e in v.groups:
                    if e.group == g.index:
                        w[v.index] = e.weight
        out["weight"] = w
    elif kind == "hair":
        for name in ("position", ".selection"):
            if name in d.attributes:
                read(d.attributes[name], name)
    elif d.id_type == "GREASEPENCIL_V3":
        for layer in d.layers:
            f = layer.current_frame()
            for name in ("position", "radius", "opacity", "vertex_color", "fill_color", "uv_rotation", "uv_translation", "uv_scale") if f is not None else ():
                if name in f.drawing.attributes:
                    read(f.drawing.attributes[name], f"{layer.name}/{name}")
        if kind == "gp_weight":
            out.update({f"{k}/weight": v for k, v in own.line_weights(o, o.vertex_groups.active.name).items()})
    return out


def _changed(before, after):
    """(largest change of any one number, whether points were added or taken away)."""
    most, count = 0.0, False
    for k in before.keys() | after.keys():
        a, b = before.get(k), after.get(k)
        if a is None or b is None:
            there = a if b is None else b
            a = b = np.full(len(there), {".sculpt_face_set": 1}.get(k, 0), np.float32)
            b = there
        if len(a) != len(b):
            count = True
        elif len(a):
            most = max(most, float(np.abs(a.astype(np.float32) - b.astype(np.float32)).max()))
    return most, count


def _keep(img):
    """Store a picture inside the scene file, so saving and crashes do not lose its paint."""
    first = np.empty(len(img.pixels), np.float32)
    img.pixels.foreach_get(first)
    img.pixels.foreach_set(first)  # pack skips a picture that Blender thinks is unchanged
    img.update()
    img.pack()


def _tiles(img):
    """Each tile's pixels by number: {1001: values}. A plain picture is one tile."""
    def read(x):
        a = np.empty(len(x.pixels), np.float32)
        x.pixels.foreach_get(a)
        return a
    if img.source != "TILED":
        return {1001: read(img)}
    # Python sees only the first tile of a picture, so read the others from the packed copy.
    _keep(img)
    out = {}
    for f in img.packed_files:
        data = f.packed_file.data
        one = bpy.data.images.new("tile", 8, 8, alpha=True)
        try:
            one.pack(data=data, data_len=len(data))
            one.source = "FILE"
            one.colorspace_settings.name = img.colorspace_settings.name
            out[f.tile_number] = read(one)
        finally:
            bpy.data.images.remove(one)
    return out


def _pixels(img):
    """All tiles in one row, to compare before and after."""
    t = _tiles(img)
    return np.concatenate([t[n] for n in sorted(t)])


def _canvas(args, o):
    """The picture an image stroke paints: named, or the active one of the object's material."""
    if args.get("image"):
        img = _image(_name(args, "image"))
    else:
        mat = o.active_material
        node = mat.node_tree.nodes.active if mat is not None and mat.node_tree is not None else None
        img = getattr(node, "image", None) if node is not None and node.bl_idname == "ShaderNodeTexImage" else None
        if img is None:
            raise OpError(f"{o.name} has no picture to paint; make one with paint_canvas first, or name one in image")
    if not o.data.uv_layers:
        raise OpError(f"{o.name} has no UV map, so a picture cannot sit on it; run uv_unwrap or paint_canvas first")
    return img


def _texture(brush, kept, spec, key):
    """A picture or pattern pressed into the brush: its colour (texture) or its shape (mask_texture)."""
    if spec is None:
        return None
    if not isinstance(spec, dict):
        raise OpError(f"{key} must be an object")
    kind = _choice(spec, "pattern", "image" if spec.get("image") else "clouds", ("image", "clouds", "voronoi", "wood", "marble", "magic", "stucci", "noise"))
    tex = bpy.data.textures.new("bgmcp_brush", kind.upper())
    if kind == "image":
        tex.image = _image(_name(spec, "image"))
    elif hasattr(tex, "noise_scale"):
        tex.noise_scale = _num(spec, "noise_scale", 0.25, 0.001, 100)
    kept.set(brush, **{key: tex})
    slot = brush.texture_slot if key == "texture" else brush.mask_texture_slot
    how = _choice(spec, "mapping", "tiled", ("brush", "tiled", "random", "stencil", "3d"))
    name = {"brush": "VIEW_PLANE", "tiled": "TILED", "random": "RANDOM", "stencil": "STENCIL", "3d": "3D"}[how]
    if key == "texture":
        kept.set(slot, map_mode=name)
    else:
        if name == "3D":
            raise OpError("mask_texture cannot use the 3d mapping")
        kept.set(slot, mask_map_mode=name)
    size = _num(spec, "scale", 1, 0.001, 1000)
    kept.set(slot, scale=(size, size, size), angle=math.radians(_num(spec, "angle_deg", 0, 0, 360)))
    return tex


def _set_brush(kind, paint, brush, kept, args, s, scale, per_pixel, label, o_scale):
    """Size, strength, colour and any other setting, for one stroke. Returns the radius in pixels."""
    for flag in ("size", "strength", "color", "weight"):
        kept.set(brush, **{f"use_unified_{flag}": False})
    radius = _num(s, "radius", args.get("radius", 0.1), 0.0001, 1000)
    px = radius * scale / per_pixel
    kept.set(brush, use_locked_size="VIEW", size=max(1, min(10000, round(2 * px))))
    # Sculpting measures in the object's own units, the rest in the world's.
    kept.set(brush, use_locked_size="SCENE", unprojected_size=2 * radius * (1 / o_scale if kind == "sculpt" else scale))
    if "strength" in s or "strength" in args:
        kept.set(brush, strength=_num(s, "strength", args.get("strength", 0.5), 0, 10))
    if "weight" in s or "weight" in args:
        kept.set(brush, weight=_num(s, "weight", args.get("weight", 1), 0, 1))
    color = s.get("color", args.get("color"))
    if color is not None:
        kept.set(brush, color=_vec({"color": color}, "color", None, 0, 1), color_type="COLOR")
    for src in (args.get("settings"), s.get("settings")):
        if src:
            if not isinstance(src, dict):
                raise OpError("settings must be an object of setting: value")
            flat = dict(src)
            group = {"hair": "curves_sculpt_settings"}.get(kind, "gpencil_settings" if kind.startswith("gp_") else None)
            inner = getattr(brush, group, None) if group else None
            mine = {k: flat.pop(k) for k in list(flat) if inner is not None and k not in brush.bl_rna.properties and k in inner.bl_rna.properties}
            for owner, values in ((brush, flat), (inner, mine)):
                if values:
                    for k in values:
                        if k in owner.bl_rna.properties and not owner.bl_rna.properties[k].is_readonly:
                            kept.set(owner, **{k: getattr(owner, k)})  # remembered, then changed below
                    _apply_props(owner, values, f"{label}.settings")
    return px


def op_brush_stroke(args):
    o = _obj(_name(args, "object"))
    kind = _kind(args, o)
    mode, _, _, op, _, _ = KINDS[kind]
    strokes = args.get("strokes")
    if not isinstance(strokes, list) or not 1 <= len(strokes) <= MAX_STROKES or not all(isinstance(s, dict) for s in strokes):
        raise OpError(f"strokes must be a list of 1 to {MAX_STROKES} objects")
    sym = args.get("symmetry", [])
    if not isinstance(sym, list) or any(a not in ("x", "y", "z") for a in sym):
        raise OpError("symmetry must be a list of x, y, z")
    if sym and o.type != "MESH" and kind != "hair":
        raise OpError("symmetry works on meshes and hair")
    if o.type == "MESH" and len(o.data.vertices) > MAX_VERTS:
        raise OpError(f"{o.name} has over {MAX_VERTS:,} vertices, which is too dense to brush here")
    if o.library is not None or o.data.library is not None:
        raise OpError(f"{o.name} is linked from another file and cannot be edited")
    look = _look(args)
    snap = args.get("snap", True) is not False
    onto = [_obj(n) for n in args.get("onto") or []]
    # Everything is checked before anything changes: there is no undo in the background.
    plans = []
    for i, s in enumerate(strokes):
        label = f"strokes[{i}]"
        pts = _points(s, "path", label)
        press = s.get("pressure", 1.0)
        if isinstance(press, list):
            if len(press) != len(pts):
                raise OpError(f"{label}.pressure needs one number per path point")
            press = [_num({"pressure": x}, "pressure", 1, 0, 1) for x in press]
        else:
            press = [_num(s, "pressure", 1, 0, 1)] * len(pts)
        radius = _num(s, "radius", args.get("radius", 0.1), 0.0001, 1000)
        plans.append((s, label, _brush_name(kind, s.get("brush", args.get("brush"))), pts, press, radius))
    canvas = stencil = None
    if kind == "image":
        canvas = _canvas(args, o)
        if args.get("stencil"):
            stencil = _image(_name(args, "stencil"))
    if kind in ("weight", "gp_weight"):
        _group(o, args)
    if kind == "vertex" and o.data.color_attributes.active_color is None:
        o.data.color_attributes.new("Color", "FLOAT_COLOR", "POINT")
        o.data.color_attributes.active_color_index = 0
    backup = o.data.copy() if o.data.users == 1 else None
    target = stencil if stencil is not None and all(_facts(kind, p[2])[0] == "MASK" for p in plans) else canvas
    before = _pixels(target) if canvas else _state(o, kind)
    dabs_done, used = 0, []
    try:
        for s, label, name, pts, press, radius in plans:
            dabs_done += _one_stroke(args, o, kind, mode, op, s, label, name, pts, press, radius,
                                     look, snap, sym, onto, canvas, stencil)
            used.append(name.strip())
    except Exception as e:
        if backup is not None:
            old, was = o.data, o.data.name
            o.data = backup
            backup = None
            _drop(old)
            o.data.name = was
        if isinstance(e, OpError):
            raise
        raise OpError(f"the stroke failed: {str(e).replace('Error: ', '').strip()[:300]}")
    finally:
        if backup is not None:
            _drop(backup)
    out = {"object": o.name, "mode": kind, "brushes": sorted(set(used)), "strokes": len(plans), "dabs": dabs_done}
    if canvas:
        after = _pixels(target)
        diff = np.abs(after - before).reshape(-1, 4).max(axis=1)
        for img in {canvas, stencil} - {None}:
            _keep(img)
        out["image"] = target.name
        out["pixels_changed"] = int((diff > 1e-4).sum())
        moved = out["pixels_changed"]
    else:
        most, count = _changed(before, _state(o, kind))
        moved = count or most > 0
        out.update(_report(o, most, count))
    vary = sorted({p[2].strip() for p in plans if kind == "sculpt" and (_facts(kind, p[2])[0] in ("CLOTH", "SNAKE_HOOK", "SIMPLIFY") or "Cloth" in p[2])})
    if vary:
        # Same input, same thread count, and Blender's own solver still differs from run to run.
        out["note"] = f"Blender works out {', '.join(vary)} slightly differently each time; save a checkpoint when you like the result"
    if not moved:
        out["warning"] = "nothing changed: check that the path touches the object, and that radius, strength and colour differ from what is there"
    return out


def _report(o, most, count):
    if o.type == "MESH":
        o.data.update()
    o.update_tag()
    bpy.context.view_layer.update()  # so bounds read right after are the new ones
    if count:
        n = len(o.data.vertices) if o.type == "MESH" else len(o.data.curves) if o.type == "CURVES" else None
        return {"changed": True, "points_changed_in_number": True, **({"vertices" if o.type == "MESH" else "hairs": n} if n is not None else {})}
    return {"changed": most > 0, "largest_change": round(most, 5)}


def _drop(data):
    coll = {"MESH": bpy.data.meshes, "CURVES": bpy.data.hair_curves, "GREASEPENCIL_V3": bpy.data.grease_pencils}[data.id_type]
    if data.users == 0:
        coll.remove(data)


def _silhouette(o, was, start):
    """Keep only the points on the side the pull goes to.

    Blender's own rule reads the surface under a hovering mouse. With no mouse that is
    blank and the brush moves nothing, or a few points by chance, so it is applied here
    to what the plain grab moved. Pushing inwards moves the far side of the outline."""
    n = len(o.data.vertices)
    now, facing = np.empty(n * 3, np.float32), np.empty(n * 3, np.float32)
    o.data.vertices.foreach_get("co", now)
    move = now.reshape(-1, 3) - was[0]
    size = np.linalg.norm(move, axis=1)
    if not size.max() > 0:
        return
    way = move / np.maximum(size, 1e-12)[:, None]
    near = int(np.argmin(np.linalg.norm(was[0] - np.array(start), axis=1)))
    sign = -1.0 if float(way[near] @ was[1][near]) < -0.05 else 1.0
    move *= np.maximum((way * was[1]).sum(axis=1) * sign, 0)[:, None]
    o.data.vertices.foreach_set("co", (was[0] + move).ravel().astype(np.float32))
    o.data.update()


def _one_stroke(args, o, kind, mode, op, s, label, name, pts, press, radius, look, snap, sym, onto, canvas, stencil):
    tree = _surface(o)
    kept = _Kept()
    invert = bool(s.get("invert", False))
    # The brush's own type decides how the path is read, so look it up first.
    btype, cloth, spacing = _facts(kind, name)
    if kind == "sculpt":
        _needs(o, btype, name.strip())
    drags = kind == "sculpt" and (btype in DRAGS or cloth in CLOTH_DRAGS) or btype == "SLIDE"
    bends = btype == "BOUNDARY" or "Boundary" in name
    spacing = max(0.02, spacing / 100)
    normals = []
    if tree is not None:
        if snap:
            first = tree.find_nearest(pts[0])[0]
            if bends and o.type == "MESH":  # a point right on an open edge is easily missed, so start a little inside
                spot, _, face, _ = tree.find_nearest(pts[0])
                o.data.calc_loop_triangles()
                corners = [o.matrix_world @ o.data.vertices[v].co for v in o.data.loop_triangles[face].vertices]
                first = spot.lerp(sum(corners, Vector()) / 3, 0.3)
            if drags:  # the path is a movement: keep its shape, start it on the surface
                pts = [p + (first - pts[0]) for p in pts]
            elif kind != "hair" or btype in ("ADD", "DENSITY"):
                pts = [tree.find_nearest(p)[0] for p in pts]
        dabs = _resample(pts, press, max(2 * radius * spacing, 1e-6))
        if snap and not drags and kind != "hair":
            dabs = [(tree.find_nearest(p)[0], pr) for p, pr in dabs]
        normals = [tree.find_nearest(p)[1] for p, _ in dabs]
    else:
        dabs = _resample(pts, press, max(2 * radius * spacing, 1e-6))
    if kind == "gp_draw" and btype in ("ERASE", "TINT") and len(dabs) == 1:
        p, pr = dabs[0]
        dabs.append((p + _drawing_look(o).orthogonal().normalized() * radius * 0.02, pr))  # Blender passes over the first dab of these
    if len(dabs) > MAX_DABS:
        raise OpError(f"{label} needs over {MAX_DABS} dabs; use a larger radius or a shorter path")
    if look is not None:
        looks = [(0, len(dabs), look)]
    elif kind == "image" and normals:
        looks = [(a, b, -_facing(normals[a:b])) for a, b in _view_groups(dabs, normals)]
    else:
        d = -_facing(normals) if normals else None
        path = pts[-1] - pts[0]
        if o.type == "GREASEPENCIL":
            d = _drawing_look(o)
        elif (drags or kind == "hair") and path.length > 1e-9:
            # A drag only moves across the view, so look at it from the side.
            along = path.normalized()
            d = d or Vector((0, 1, 0))
            facing = d
            d = d - along * d.dot(along)
            if d.length < 0.2:
                d = along.orthogonal()
            if bends:  # these find their edge by looking at the surface, so keep it in sight
                d = (d.normalized() + facing).normalized()
        looks = [(0, len(dabs), (d or Vector((0, 1, 0))).normalized())]
    if kind in OWN:
        own.stroke(args, o, kind, btype, name, _brush_file(kind), s, label, dabs, radius, looks[0][2], sym)
        return len(dabs)
    box = [o.matrix_world @ Vector(c) for c in o.bound_box]
    done = 0
    outline = None
    if kind == "sculpt" and btype == "GRAB":
        n = len(o.data.vertices)
        outline = np.empty(n * 3, np.float32), np.empty(n * 3, np.float32)
        o.data.vertices.foreach_get("co", outline[0])
        o.data.vertices.foreach_get("normal", outline[1])
        outline = [x.reshape(-1, 3) for x in outline]
        o_start = o.matrix_world.inverted() @ dabs[0][0]
    for a, b, d in looks:
        part = dabs[a:b]
        center, size = _bounds([p for p, _ in part])
        if kind == "image":
            size, flat, share = size + 2.5 * radius, FLAT, 0.8
        else:
            center, whole = _bounds(box + [p for p, _ in part])
            size, flat, share = max(whole, size + 2 * radius), 1.0, 0.6
        with _at_the_view(o, mode, center, size, d, share, flat, onto) as (view, t, move, scale, per_pixel):
            tex, mine = [], None
            try:
                if any(s.get(key, args.get(key)) for key in ("texture", "mask_texture")):
                    paint, brush = _activate_copy(kind, name)
                    mine = brush
                else:
                    paint, brush = _activate(kind, name)
                o_scale = sum(o.matrix_world.to_scale()) / 3
                px = _set_brush(kind, paint, brush, kept, args, s, scale, per_pixel, label, o_scale)
                for key in ("texture", "mask_texture"):
                    made = _texture(brush, kept, s.get(key, args.get(key)), key)
                    if made:
                        tex.append(made)
                if o.type == "MESH":
                    kept.set(o.data, use_mirror_x="x" in sym, use_mirror_y="y" in sym, use_mirror_z="z" in sym)
                _prepare(args, o, t, kind, btype, paint, brush, kept, move, canvas, stencil, s, part)
                if cloth and brush.cloth_simulation_area_type == "LOCAL":
                    kept.set(brush, cloth_simulation_area_type="DYNAMIC")  # LOCAL finds no area without a mouse
                if kind == "sculpt" and btype not in NO_OVERLAP:
                    less = _overlap(brush)
                    if btype in HALF_OVERLAP:
                        less = (1 + less) / 2
                    kept.set(brush, strength=brush.strength * math.sqrt(less))  # Blender squares it
                    if btype in ("CREASE", "BLOB"):  # their pull inwards leaves the strength out
                        kept.set(brush, crease_pinch_factor=brush.crease_pinch_factor * math.sqrt(less))
                if outline and not brush.use_grab_silhouette:
                    outline = None
                elif outline:
                    kept.set(brush, use_grab_silhouette=False)
                _run(op, view, [(move @ p, pr) for p, pr in part], t, px, invert)
            finally:
                kept.restore()
                if mine is not None:
                    _activate(kind, name)
                    bpy.data.brushes.remove(mine)
                for x in tex:
                    bpy.data.textures.remove(x)
        done += len(part)
    if outline:
        _silhouette(o, outline, o_start)
    return done


def _drawing_look(o):
    """Look at a drawing square on: from the front or the top, as gp_new made it."""
    flat = (0, 1, 0) if o.get("bgmcp_plane", "front") == "front" else (0, 0, -1)
    return (o.matrix_world.to_3x3() @ Vector(flat)).normalized()


def _needs(o, btype, name):
    """Refuse what would crash Blender or silently do nothing."""
    multires = next((m for m in o.modifiers if m.type == "MULTIRES"), None)
    if btype in ("DISPLACEMENT_ERASER", "DISPLACEMENT_SMEAR") and (multires is None or multires.total_levels < 1):
        raise OpError(f"{name} works on multires detail: add a MULTIRES modifier and subdivide it first")
    if name == "Grab Silhouette" and (multires is not None or o.data.shape_keys):
        raise OpError("Grab Silhouette works on a plain mesh here, not on multires detail or shape keys; use Grab")
    if multires is not None and btype == "SIMPLIFY":
        raise OpError(f"{name} changes the mesh's points, which a MULTIRES modifier does not allow")
    if btype == "BOUNDARY":
        faces = np.zeros(len(o.data.edges), np.int32)
        loops = np.empty(len(o.data.loops), np.int32)
        o.data.loops.foreach_get("edge_index", loops)
        np.add.at(faces, loops, 1)
        if not (faces == 1).any():
            raise OpError(f"{name} bends an open edge, and {o.name} has none (it is closed)")


def _prepare(args, o, t, kind, btype, paint, brush, kept, move, canvas, stencil, s, part):
    """What single brushes need before they do anything."""
    ts, scene = bpy.context.tool_settings, _scene()
    if kind == "sculpt" and btype in PAINTS_COLOR and o.data.color_attributes.active_color is None:
        o.data.color_attributes.new("Color", "FLOAT_COLOR", "POINT")
        o.data.color_attributes.active_color_index = 0
    if kind == "sculpt" and btype == "SIMPLIFY" and not t.use_dynamic_topology_sculpting:
        kept.set(ts.sculpt, detail_type_method="CONSTANT", constant_detail_resolution=_num(args, "detail", 20, 0.1, 5000))
        bpy.ops.sculpt.dynamic_topology_toggle()
    if kind == "image":
        kept.set(paint, mode="IMAGE", canvas=canvas)
        if stencil is not None:
            kept.set(paint, use_stencil_layer=True, stencil_image=stencil, invert_stencil=bool(args.get("invert_stencil", False)))
        elif btype == "MASK":
            raise OpError("the Mask brush paints a stencil: name the picture to paint it in with stencil")
        if btype == "CLONE":
            if "clone_from" not in s:
                raise OpError("the Clone brush needs clone_from: the world point to copy from")
            kept.set(scene.cursor, location=move @ Vector(_vec(s, "clone_from", None)))
    if o.type == "GREASEPENCIL":
        kept.set(ts, gpencil_stroke_placement_view3d="CURSOR")
        kept.set(scene.cursor, location=move @ part[0][0])
        kept.set(ts.gpencil_sculpt, lock_axis="VIEW")


# ------------------------------------------------------------------ ops

OPS = {
    "brush_stroke": op_brush_stroke,
}
