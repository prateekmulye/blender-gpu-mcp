"""Shapes drawn over the view: box, lasso, line and polygon masks, cuts and gradients,
and the sculpt filters that work on the whole mesh at once.

The shape's corners are world points. The object is put in front of the stored
view, pressed flat (see ops_brush.py), so the shape cuts straight through along
the direction of view, as it does in an orthographic view.
"""

import math

import bpy
import numpy as np
from mathutils import Vector

from . import ops_brush as ob
from .ops import OpError, _choice, _int, _name, _num, _obj, _vec

SHAPES = ("box", "lasso", "polygon", "line")
# action -> (mode, object type, shapes it can use)
ACTIONS = {
    "mask": ("SCULPT", "MESH", SHAPES),
    "unmask": ("SCULPT", "MESH", SHAPES),
    "mask_invert": ("SCULPT", "MESH", SHAPES),
    "hide": ("SCULPT", "MESH", SHAPES),
    "hide_outside": ("SCULPT", "MESH", SHAPES),
    "show": ("SCULPT", "MESH", SHAPES),
    "face_set": ("SCULPT", "MESH", SHAPES),
    "trim": ("SCULPT", "MESH", SHAPES),
    "add": ("SCULPT", "MESH", ("box", "lasso", "polygon")),
    "join": ("SCULPT", "MESH", ("box", "lasso", "polygon")),
    "flatten": ("SCULPT", "MESH", ("line",)),
    "weight_gradient": ("WEIGHT_PAINT", "MESH", ("line",)),
    "erase": ("PAINT_GREASE_PENCIL", "GREASEPENCIL", ("box", "lasso")),
    "trim_lines": ("PAINT_GREASE_PENCIL", "GREASEPENCIL", ("lasso",)),
    "carve_lines": ("PAINT_GREASE_PENCIL", "GREASEPENCIL", ("lasso",)),
    "texture_gradient": ("EDIT", "GREASEPENCIL", ("line",)),
}


def _call(name, **kw):
    cat, op = name.split(".")
    fn = getattr(getattr(bpy.ops, cat), op)
    if not fn.poll():
        raise OpError(f"{name} cannot run on this object")
    try:
        result = fn("EXEC_DEFAULT", **kw)
    except RuntimeError as e:
        raise OpError(f"{name} failed: {str(e).replace('Error: ', '').strip()[:300]}")
    if "FINISHED" not in result:
        raise OpError(f"Blender found nothing to do for {name}")


def _outline(shape, px):
    """The shape as the operator's own arguments."""
    if shape == "box":
        (ax, ay), (bx, by) = px
        return dict(xmin=round(min(ax, bx)), xmax=round(max(ax, bx)), ymin=round(min(ay, by)), ymax=round(max(ay, by)))
    if shape == "line":
        (ax, ay), (bx, by) = px
        if abs(ax - bx) + abs(ay - by) < 2:
            raise OpError("the line's two ends look like one point from this view; choose another view")
        return dict(xstart=round(ax), ystart=round(ay), xend=round(bx), yend=round(by))
    return dict(path=[{"name": "", "loc": p, "time": i * 0.01} for i, p in enumerate(px)])


def _shape_args(args, action):
    mode, kind, allowed = ACTIONS[action]
    shape = _choice(args, "shape", "line" if allowed == ("line",) else "box", allowed)
    pts = ob._points(args, "points", "brush_shape", 2)
    if shape in ("box", "line") and len(pts) != 2:
        raise OpError(f"a {shape} needs exactly 2 points" + (": two opposite corners" if shape == "box" else ": its ends"))
    if shape in ("lasso", "polygon") and len(pts) < 3:
        raise OpError(f"a {shape} needs at least 3 points")
    return mode, kind, shape, pts


def op_brush_shape(args):
    action = _choice(args, "action", None, tuple(ACTIONS))
    mode, kind, shape, pts = _shape_args(args, action)
    o = _obj(_name(args, "object"))
    if o.type != kind:
        raise OpError(f"{action} works on {'a mesh' if kind == 'MESH' else 'a Grease Pencil drawing'}; {o.name} is a {o.type}")
    if o.library is not None or o.data.library is not None:
        raise OpError(f"{o.name} is linked from another file and cannot be edited")
    if kind == "MESH" and len(o.data.vertices) > ob.MAX_VERTS:
        raise OpError(f"{o.name} has over {ob.MAX_VERTS:,} vertices, which is too dense to cut here")
    if action in ("trim", "add", "join") and any(m.type == "MULTIRES" for m in o.modifiers):
        raise OpError(f"{action} changes the mesh's points, which a MULTIRES modifier does not allow")
    sym = args.get("symmetry", [])
    if not isinstance(sym, list) or any(a not in ("x", "y", "z") for a in sym):
        raise OpError("symmetry must be a list of x, y, z")
    front = bool(args.get("front_only", False))
    value = _num(args, "value", 1, 0, 1)
    solver = _choice(args, "solver", "exact", ("exact", "manifold", "float"))
    side = _vec(args, "side", None, -1e5, 1e5) if args.get("side") is not None else None
    look = ob._look(args)
    if look is None:
        look = ob._drawing_look(o) if kind == "GREASEPENCIL" else Vector((0, 1, 0))
    if action == "weight_gradient":
        ob._group(o, args)
        radial = bool(args.get("radial", False))
        weights = [_num(args, "from_weight", 1, 0, 1), _num(args, "to_weight", 0, 0, 1)]
    state = "weight" if action == "weight_gradient" else "drawing" if kind == "GREASEPENCIL" else "shape"
    before = ob._state(o, state)
    if action in ("trim_lines", "carve_lines", "erase", "texture_gradient"):
        before["count"] = _line_count(o)
    backup = o.data.copy()
    try:
        box = [o.matrix_world @ Vector(c) for c in o.bound_box]
        center, size = ob._bounds(box + pts)
        flat = ob.FLAT if kind == "MESH" else 1.0
        if shape == "line" and kind == "MESH" and action not in ("trim", "weight_gradient"):
            # A line's cut is a plane through the eye. Put the line in the middle of the view and
            # that plane runs straight along it, with the object in its true shape.
            mid = (pts[0] + pts[1]) / 2
            center, size, flat = mid, 2 * max((p - mid).length for p in box + pts), 1.0
        with ob._at_the_view(o, mode, center, max(size, 1e-4), look, 0.8, flat) as (view, t, move, scale, per_pixel):
            kept = ob._Kept()
            try:
                if kind == "MESH":
                    kept.set(o.data, use_mirror_x="x" in sym, use_mirror_y="y" in sym, use_mirror_z="z" in sym)
                px = [ob._pixel(view, move @ p) for p in pts]
                out = _outline(shape, px)
                if shape == "line" and action not in ("weight_gradient", "texture_gradient"):
                    out["use_limit_to_segment"] = bool(args.get("within_ends", False))
                    if side is not None:
                        # The operators take what lies to the right of the line, going from its start to its end.
                        (ax, ay), (bx, by) = px
                        sx, sy = ob._pixel(view, move @ Vector(side))
                        cross = (bx - ax) * (sy - ay) - (by - ay) * (sx - ax)
                        if abs(cross) < 1e-6:
                            raise OpError("side lies on the line itself; give a point to one side of it")
                        out["flip"] = cross > 0
                name = {"box": "box", "lasso": "lasso", "polygon": "polyline", "line": "line"}[shape]
                if action in ("mask", "unmask", "mask_invert"):
                    _call(f"paint.mask_{name}_gesture", use_front_faces_only=front, mode="INVERT" if action == "mask_invert" else "VALUE",
                          value=0.0 if action == "unmask" else value, **out)
                elif action in ("hide", "hide_outside", "show"):
                    _call("paint.hide_show" + ("" if shape == "box" else f"_{name}_gesture"), use_front_faces_only=front,
                          action="SHOW" if action == "show" else "HIDE", area="OUTSIDE" if action == "hide_outside" else "Inside", **out)
                elif action == "face_set":
                    _call(f"sculpt.face_set_{name}_gesture", use_front_faces_only=front, **out)
                elif action in ("trim", "add", "join"):
                    _call(f"sculpt.trim_{name}_gesture", trim_mode={"trim": "DIFFERENCE", "add": "UNION", "join": "JOIN"}[action],
                          trim_solver=solver.upper(), trim_orientation="VIEW", trim_extrude_mode="FIXED", location=tuple(round(c) for c in px[0]), **out)
                elif action == "flatten":
                    _call("sculpt.project_line_gesture", use_front_faces_only=front, **out)
                elif action == "weight_gradient":
                    _gradient(o, view, t, pts, radial, weights, kept, out)
                elif action == "erase":
                    _call(f"grease_pencil.erase_{shape}", **out)
                elif action == "trim_lines":
                    _call("grease_pencil.stroke_trim", **out)
                elif action == "carve_lines":
                    _call("grease_pencil.stroke_carver", **out)
                else:
                    bpy.ops.grease_pencil.select_all(action="SELECT")
                    _call("grease_pencil.texture_gradient", **out)
            finally:
                kept.restore()
    except Exception:
        old, was = o.data, o.data.name
        o.data = backup
        backup = None
        ob._drop(old)
        o.data.name = was
        raise
    finally:
        if backup is not None:
            ob._drop(backup)
    after = ob._state(o, state)
    if "count" in before:
        after["count"] = _line_count(o)
    if action == "flatten" and not any(m.type == "MULTIRES" for m in o.modifiers):
        v = np.empty(len(o.data.vertices) * 3, np.float32)
        o.data.vertices.foreach_get("co", v)
        o.data.vertices.foreach_set("co", v)  # Blender's operator leaves the old bounds in place
    most, count = ob._changed(before, after)
    out = {"object": o.name, "action": action, "shape": shape, **ob._report(o, most, count)}
    if kind == "MESH" and action not in ("trim", "add", "join", "flatten"):
        name = {"mask": ".sculpt_mask", "unmask": ".sculpt_mask", "mask_invert": ".sculpt_mask", "face_set": ".sculpt_face_set"}.get(action, ".hide_vert")
        if state == "shape" and name in after:
            v = after[name]
            out["reached"] = int((v != before.get(name, np.full(len(v), 1 if name == ".sculpt_face_set" else 0))).sum())
            out["of"] = len(v)
    if kind == "GREASEPENCIL":
        out["strokes"] = int(after["count"][0])
    if not count and most == 0:
        out["warning"] = "nothing changed: check that the shape covers the object as seen from this view, and that no mask protects it"
    return out


def _line_count(o):
    ds = [x.current_frame() for x in o.data.layers]
    return np.array([sum(len(f.drawing.strokes) for f in ds if f), sum(len(s.points) for f in ds if f for s in f.drawing.strokes)], np.float32)


def _gradient(o, view, t, pts, radial, weights, kept, out):
    """Blender's gradient runs from the brush's weight to none, so stretch it to the two weights asked for."""
    paint, brush = ob._activate("weight", "Set Weight")
    for flag in ("size", "strength", "color", "weight"):
        kept.set(brush, **{f"use_unified_{flag}": False})
    kept.set(brush, weight=1.0, strength=1.0, blend="MIX", curve_distance_falloff_preset="LIN")
    g = o.vertex_groups.active
    g.add(list(range(len(o.data.vertices))), 0.0, "REPLACE")
    _call("paint.weight_gradient", type="RADIAL" if radial else "LINEAR", **out)
    share = ob._state(o, "weight")["weight"]
    new = weights[1] + (weights[0] - weights[1]) * share
    for w in np.unique(new):
        g.add(np.flatnonzero(new == w).tolist(), float(w), "REPLACE")


# ------------------------------------------------------------------ filters

COLOR = ("fill", "hue", "saturation", "value", "brightness", "contrast", "smooth", "red", "green", "blue")


def op_sculpt_filter(args):
    o = _obj(_name(args, "object"))
    if o.type != "MESH":
        raise OpError(f"sculpt filters work on a mesh; {o.name} is a {o.type}")
    if len(o.data.vertices) > ob.MAX_VERTS:
        raise OpError(f"{o.name} has over {ob.MAX_VERTS:,} vertices, which is too dense to filter here")
    kind = _choice(args, "filter", None, ("color", "mask_by_color"))
    act = _choice(args, "type", "fill", COLOR) if kind == "color" else None
    look = ob._look(args, (0, 1, 0))
    if o.data.color_attributes.active_color is None:
        raise OpError(f"{o.name} has no vertex colours; paint some first, or add a colour attribute")
    strength = _num(args, "strength", 1, -10, 10)
    steps = _int(args, "steps", 1, 1, 100)
    point = Vector(_vec(args, "at", None, -1e5, 1e5)) if args.get("at") is not None else None
    if kind == "mask_by_color" and point is None:
        raise OpError("mask_by_color needs at: a world point on the colour to mask")
    before = ob._state(o, "shape")
    box = [o.matrix_world @ Vector(c) for c in o.bound_box]
    center, size = ob._bounds(box)
    if point is not None:
        tree = ob._surface(o)
        spot, normal = tree.find_nearest(point)[:2]
        look = -normal if args.get("view") is None else look
        center, size = spot, max(size, 1e-4)
    with ob._at_the_view(o, "SCULPT", center, max(size, 1e-4), look, 0.7) as (view, t, move, scale, per_pixel):
        ob._activate("sculpt", "Draw")  # filters read the tool's settings and stop without a brush
        px = ob._pixel(view, move @ (spot if point is not None else center))
        at = tuple(round(c) for c in px)
        if kind == "mask_by_color":
            _call("sculpt.mask_by_color", location=at, threshold=_num(args, "threshold", 0.35, 0, 1), contiguous=bool(args.get("contiguous", False)),
                  invert=bool(args.get("invert", False)), preserve_previous_mask=bool(args.get("keep_mask", False)))
        else:
            fill = tuple(_vec(args, "color", [1, 1, 1], 0, 1))
            _call("sculpt.color_filter", start_mouse=at, type=act.upper(), strength=strength, iteration_count=steps, fill_color=fill)
    most, count = ob._changed(before, ob._state(o, "shape"))
    out = {"object": o.name, "filter": kind, **({"type": act} if act else {}), **ob._report(o, most, count)}
    if most == 0 and not count:
        out["warning"] = "nothing changed: check the mask (masked parts are left alone) and the strength"
    return out


OPS = {
    "brush_shape": op_brush_shape,
    "sculpt_filter": op_sculpt_filter,
}
