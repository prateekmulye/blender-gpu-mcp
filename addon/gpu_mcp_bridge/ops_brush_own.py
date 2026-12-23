"""Hair brushes, and the sculpt, colour and weight brushes for drawings.

Blender runs these only under a real mouse, so brush_math.py makes the same
movements. The brush itself (size, strength, falloff, its own settings) is
still Blender's: it is read from the brush library, changed as asked, and
thrown away.
"""

import math

import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree
from mathutils.geometry import barycentric_transform

from . import brush_math as bm
from .ops import OpError, _int, _num, _scene, _vec
from .ops_rna import _apply_props

MAX_HAIR_POINTS = 2_000_000
MAX_ADDED = 20_000


def _reach(brush, look, radius, ball):
    fall = brush.curve_distance_falloff_preset
    if fall == "CUSTOM":
        c = brush.curve_distance_falloff
        c.initialize()
        fall = [c.evaluate(c.curves[0], i / 64) for i in range(65)]
    return bm.Reach(look, radius, fall, ball)


def _brush(path, name, group, args, s, label):
    """A throwaway copy of a library brush with the settings asked for."""
    with bpy.data.libraries.load(path, link=False, assets_only=True) as (_, want):
        want.brushes = [name]
    brush = want.brushes[0]
    try:
        if "strength" in s or "strength" in args:
            brush.strength = _num(s, "strength", args.get("strength", 0.5), 0, 10)
        for src in (args.get("settings"), s.get("settings")):
            if not src:
                continue
            if not isinstance(src, dict):
                raise OpError("settings must be an object of setting: value")
            inner = getattr(brush, group)
            mine = {k: v for k, v in src.items() if k not in brush.bl_rna.properties and inner is not None and k in inner.bl_rna.properties}
            rest = {k: v for k, v in src.items() if k not in mine}
            if rest:
                _apply_props(brush, rest, f"{label}.settings")
            if mine:
                _apply_props(inner, mine, f"{label}.settings")
    except Exception:
        bpy.data.brushes.remove(brush)
        raise
    return brush


def _mirrors(o, sym):
    """The object's own mirror planes, as world-space moves (the first leaves things alone)."""
    out = [Matrix.Identity(4)]
    m = o.matrix_world
    for axis in sym:
        flip = Matrix.Scale(-1, 4, Vector([axis == a for a in "xyz"]))
        out += [m @ flip @ m.inverted() @ x for x in out]
    return out


# ---------------------------------------------------------------- hair

class Skin:
    """The surface the hair grows on, in world space, with the UVs that hold each root."""

    def __init__(self, o):
        src = o.data.surface
        if src is None or src.type != "MESH":
            raise OpError(f"{o.name} is not on a surface: set its surface to the mesh it grows on, with a UV map")
        me = src.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
        me.calc_loop_triangles()
        n = len(me.vertices)
        co = np.empty(n * 3, np.float32)
        me.vertices.foreach_get("co", co)
        m = np.array(src.matrix_world)
        self.co = co.reshape(n, 3) @ m[:3, :3].T + m[:3, 3]
        t = len(me.loop_triangles)
        self.tri, loops = np.empty(t * 3, np.int32), np.empty(t * 3, np.int32)
        me.loop_triangles.foreach_get("vertices", self.tri)
        me.loop_triangles.foreach_get("loops", loops)
        self.tri = self.tri.reshape(t, 3)
        self.tree = BVHTree.FromPolygons(self.co.tolist(), self.tri.tolist())
        layer = me.uv_layers.get(o.data.surface_uv_map) or me.uv_layers.active
        self.uv = None
        if layer is not None:
            uv = np.empty(len(me.loops) * 2, np.float32)
            layer.uv.foreach_get("vector", uv)
            self.uv = uv.reshape(-1, 2)[loops].reshape(t, 3, 2)

    def nearest(self, p):
        """(points, normals, uvs) nearest to each world point."""
        near, normal, uv = np.empty((len(p), 3)), np.empty((len(p), 3)), np.zeros((len(p), 2))
        for i, x in enumerate(p):
            loc, nor, face, _ = self.tree.find_nearest(Vector(x))
            near[i], normal[i] = loc, nor
            if self.uv is not None:
                a, b, c = (Vector(v) for v in self.co[self.tri[face]])
                ua, ub, uc = (Vector((*v, 0)) for v in self.uv[face])
                uv[i] = barycentric_transform(loc, a, b, c, ua, ub, uc)[:2]
        return near, normal, uv


def _hair_read(o):
    d = o.data
    if len(d.points) > MAX_HAIR_POINTS:
        raise OpError(f"{o.name} has over {MAX_HAIR_POINTS:,} hair points")
    kinds = d.attributes.get("curve_type")
    if kinds is not None and any(x.value == 2 for x in kinds.data):
        raise OpError(f"{o.name} has Bezier curves; hair brushes need Catmull-Rom, poly or NURBS ones")
    v = np.empty(len(d.points) * 3, np.float32)
    d.points.foreach_get("position", v)
    m = np.array(o.matrix_world)
    n = np.array([c.points_length for c in d.curves], int) if len(d.curves) else np.zeros(0, int)
    return v.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3], n


def _hair_write(o, points):
    m = np.linalg.inv(np.array(o.matrix_world))
    o.data.points.foreach_set("position", (points @ m[:3, :3].T + m[:3, 3]).astype(np.float32).ravel())


def _hair_chosen(o, n):
    """The selection as a weight per point: brushes leave unselected hair alone."""
    a = o.data.attributes.get(".selection")
    if a is None:
        return None
    s = np.empty(len(a.data), np.float32 if a.data_type == "FLOAT" else bool)
    a.data.foreach_get("value", s)
    s = s.astype(float)
    return np.repeat(s, n) if a.domain == "CURVE" else s


def _roots(o, uv, first=0):
    a = o.data.attributes.get("surface_uv_coordinate")
    if a is None:
        a = o.data.attributes.new("surface_uv_coordinate", "FLOAT2", "CURVE")
    old = np.empty(len(a.data) * 2, np.float32)
    a.data.foreach_get("vector", old)
    old[first * 2:] = uv.astype(np.float32).ravel()
    a.data.foreach_set("vector", old)


def _grow(o, skin, roots, normals, uv, brush, near):
    """New hairs at the given roots."""
    s = brush.curves_sculpt_settings
    d, first = o.data, len(o.data.curves)
    k = s.points_per_curve
    size = sum(o.matrix_world.to_scale()) / 3
    length = np.full(len(roots), s.curve_length * size)
    new = roots[:, None] + normals[:, None] * (length[:, None] * np.linspace(0, 1, k)[None])[..., None]
    old, n = near
    if len(n) and (s.use_length_interpolate or s.use_shape_interpolate):
        P = bm.pack(old, n)
        who = bm.nearest(P[:, 0], roots, 5)
        w = 1 / np.maximum(np.linalg.norm(P[who, 0] - roots[:, None], axis=2), 1e-6)
        w /= w.sum(1, keepdims=True)
        full = bm.lengths(P).sum(1)
        if s.use_length_interpolate:
            length = (full[who] * w).sum(1)
        if s.use_shape_interpolate:
            even = bm.resample(P, n, np.linspace(0, 1, k)[None] * full[:, None])
            shape = (even - even[:, :1]) / np.maximum(full, 1e-9)[:, None, None]
            new = roots[:, None] + (shape[who] * w[..., None, None]).sum(1) * length[:, None, None]
        else:
            new = roots[:, None] + normals[:, None] * (length[:, None] * np.linspace(0, 1, k)[None])[..., None]
    d.add_curves([k] * len(roots))
    d.set_types(type="CATMULL_ROM", indices=list(range(first, first + len(roots))))
    _hair_write(o, np.concatenate([old, new.reshape(-1, 3)]))
    r = d.attributes.get("radius")
    if r is None:
        r = d.attributes.new("radius", "FLOAT", "POINT")
        r.data.foreach_set("value", np.full(len(r.data), s.curve_radius, np.float32))
    else:
        v = np.empty(len(r.data), np.float32)
        r.data.foreach_get("value", v)
        v[len(old):] = s.curve_radius
        r.data.foreach_set("value", v)
    a = d.attributes.get(".selection")
    if a is not None:
        v = np.empty(len(a.data), np.float32 if a.data_type == "FLOAT" else bool)
        a.data.foreach_get("value", v)
        v[(first if a.domain == "CURVE" else len(old)):] = 1
        a.data.foreach_set("value", v)
    _roots(o, uv, first)


def hair_stroke(args, o, btype, brush, dabs, reach, radius, invert, sym, rng):
    s = brush.curves_sculpt_settings
    size = sum(o.matrix_world.to_scale()) / 3
    shortest = s.minimum_length * size
    skin = Skin(o) if btype in ("ADD", "DENSITY", "SLIDE", "PUFF") or (o.data.surface is not None and o.data.use_sculpt_collision) else None
    collide = skin is not None and o.data.use_sculpt_collision and btype in ("COMB", "PUFF", "SMOOTH", "PINCH")
    for move in _mirrors(o, sym):
        path = [(np.array(move @ p), pr) for p, pr in dabs]
        look = np.array(move.to_3x3() @ Vector(reach.f))
        turned = bm.Reach(look, radius, "SMOOTH", reach.ball)
        turned.fall = reach.fall
        _hair_side(o, btype, brush, s, path, turned, radius, invert, skin, collide, shortest, size, rng)


def _hair_side(o, btype, brush, s, path, reach, radius, invert, skin, collide, shortest, size, rng):
    X, n = _hair_read(o)
    k = brush.strength
    if btype in ("ADD", "DENSITY"):
        return _hair_sow(o, btype, brush, s, path, reach, radius, invert, skin, size, rng)
    if not len(n):
        raise OpError(f"{o.name} has no hair yet; use the Add or Density brush first")
    chosen = _hair_chosen(o, n)
    if btype == "SELECTION_PAINT":
        v = chosen if chosen is not None else np.zeros(len(X))
        for p, pr in path:
            v = bm.mix(v, 0.0 if invert else 1.0, reach(X, p) * k * pr)
        a = o.data.attributes.get(".selection")
        if a is not None and (a.domain != "POINT" or a.data_type != "FLOAT"):
            o.data.attributes.remove(a)
            a = None
        if a is None:
            a = o.data.attributes.new(".selection", "FLOAT", "POINT")
        a.data.foreach_set("value", v.astype(np.float32))
        return None
    P = bm.pack(X, n)
    sel = bm.pack(chosen, n) if chosen is not None else np.ones(P.shape[:2])
    steps = list(zip([path[0]] + path[:-1], path))
    if btype == "DELETE":
        gone = np.zeros(len(n), bool)
        for (a, _), (b, _) in steps:
            gone |= bm.hair_touched(P, n, reach, a, b)
        gone &= sel[:, 0] > 0
        if gone.any():
            o.data.remove_curves(indices=np.flatnonzero(gone).tolist())
        return None
    if btype == "CUT":
        size0, on = n, sel[:, 0] > 0
        for (a, _), (b, _) in steps:
            Q, m = bm.hair_cut(P, n, reach, a, b, shortest)
            P, n = np.where(on[:, None, None], Q, P), np.where(on, m, n)
        if (n != size0).any():
            o.data.resize_curves(sizes=n.tolist())
        _hair_write(o, bm.unpack(P, n))
        return None
    seg0 = bm.lengths(P)
    if btype == "PUFF":
        normals = skin.nearest(P[:, 0])[1]
    if btype == "COMB":
        c = s.curve_parameter_falloff
        c.initialize()
        share = np.arange(P.shape[1])[None] / np.maximum(n - 1, 1)[:, None]
        table = np.array([c.evaluate(c.curves[0], i / 64) for i in range(65)])
        along = np.interp(np.minimum(share, 1), np.linspace(0, 1, 65), table)
    if btype == "SLIDE":
        hold = reach(P[:, 0], path[0][0]) * k * sel[:, 0]
        on = np.flatnonzero(hold > 0)
        if len(on):
            last = path[-1][0] - path[0][0]
            _, was, _ = skin.nearest(P[on, 0])
            near, normal, uv = skin.nearest(P[on, 0] + hold[on, None] * last)
            for j, i in enumerate(on):
                turn = np.array(Vector(was[j]).rotation_difference(Vector(normal[j])).to_matrix())
                P[i] = near[j] + (P[i] - P[i, 0]) @ turn.T
            keep = o.data.attributes.get("surface_uv_coordinate")
            all_uv = np.zeros(len(n) * 2, np.float32)
            if keep is not None:
                keep.data.foreach_get("vector", all_uv)
            else:
                all_uv = skin.nearest(P[:, 0])[2].astype(np.float32).ravel()
            all_uv = all_uv.reshape(-1, 2)
            all_uv[on] = uv
            _roots(o, all_uv)
        _hair_write(o, bm.unpack(P, n))
        return None
    for (a, _), (b, pr) in steps:
        w = k * pr
        if btype == "COMB":
            P = bm.hair_comb(P, n, sel, reach, a, b, w, along)
        elif btype == "PINCH":
            P = bm.hair_pinch(P, n, sel, reach, a, b, -w if invert else w)
        elif btype == "SMOOTH":
            P = bm.hair_smooth(P, n, sel, reach, a, b, w)
        elif btype == "PUFF":
            P = bm.hair_puff(P, n, sel, reach, a, b, w, normals)
        elif btype == "SNAKE_HOOK":
            P = bm.hair_pull(P, n, sel, reach, a, b, w)
        elif btype == "GROW_SHRINK":
            P = bm.hair_grow(P, n, sel, reach, a, b, -w if invert else w, shortest, s.use_uniform_scale)
        else:
            raise OpError(f"the {btype} hair brush is not supported")
        if collide:
            P = bm.keep_out(P, bm.lengths(P) if btype == "SMOOTH" else seg0, lambda p: skin.nearest(p)[:2],
                            o.data.surface_collision_distance * size)
    _hair_write(o, bm.unpack(P, n))
    return None


def _hair_sow(o, btype, brush, s, path, reach, radius, invert, skin, size, rng):
    X, n = _hair_read(o)
    roots = [Vector(x) for x in X[np.cumsum(n) - n]] if len(n) else []
    gap = (s.minimum_distance * size or radius * 0.2) if btype == "DENSITY" else 0.0
    mode = s.density_mode
    if btype == "DENSITY" and (mode == "REMOVE" or invert or mode == "AUTO") and roots:
        # Thin out: keep a hair only if no kept one stands closer than the gap.
        kept, gone, cells = [], [], {}
        near = np.min([reach.distance(np.array(roots), p) for p, _ in path], axis=0) < radius
        for i in np.flatnonzero(near):
            r = roots[i]
            cell = tuple(int(math.floor(c / gap)) for c in r)
            close = (roots[j] for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1)
                     for j in cells.get((cell[0] + dx, cell[1] + dy, cell[2] + dz), ()))
            if any((r - q).length < gap for q in close):
                gone.append(int(i))
            else:
                cells.setdefault(cell, []).append(i)
        if gone:
            o.data.remove_curves(indices=gone)
            X, n = _hair_read(o)
            roots = [Vector(x) for x in X[np.cumsum(n) - n]]
        if mode == "REMOVE" or invert:
            return
    grid = {}

    def cell_of(p):
        return tuple(int(math.floor(c / gap)) for c in p)
    if gap:
        for r in roots:
            grid.setdefault(cell_of(r), []).append(r)
    new = []
    for p, _ in path:
        _, normal, _ = skin.nearest([p])
        a = np.array(Vector(normal[0]).orthogonal().normalized())
        b = np.cross(normal[0], a)
        tries = s.density_add_attempts if btype == "DENSITY" else s.add_amount
        for u, v in rng.uniform(0, 1, (tries, 2)):
            at = p + radius * math.sqrt(u) * (math.cos(2 * math.pi * v) * a + math.sin(2 * math.pi * v) * b)
            loc = skin.tree.find_nearest(Vector(at))[0]
            if (loc - Vector(p)).length > radius * 1.0001:
                continue
            if gap:
                c = cell_of(loc)
                if any((loc - q).length < gap for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1)
                       for q in grid.get((c[0] + dx, c[1] + dy, c[2] + dz), ())):
                    continue
                grid.setdefault(c, []).append(loc)
            new.append(loc)
            if len(new) > MAX_ADDED:
                raise OpError(f"that would add over {MAX_ADDED:,} hairs in one stroke; use a larger minimum_distance or a shorter path")
    if new:
        near, normal, uv = skin.nearest(new)
        _grow(o, skin, near, normal, uv, brush, (X, n))


# ---------------------------------------------------------------- drawings

def drawings(o, layer=None):
    """(layer, drawing, layer-to-world) for what is drawn now on layers that can be edited."""
    if layer is not None:
        found = [x for x in o.data.layers if x.name == layer]
        if not found:
            raise OpError(f"{o.name} has no layer {layer!r}. There are: {', '.join(x.name for x in o.data.layers)}")
    else:
        found = [x for x in o.data.layers if not x.hide and not x.lock]
    out = []
    for x in found:
        f = x.current_frame()
        if f is not None and len(f.drawing.strokes):
            out.append((x, f.drawing, o.matrix_world @ x.matrix_local))
    if not out:
        raise OpError(f"{o.name} has nothing drawn at this frame on a layer that is shown and unlocked")
    return out


def _get(d, name, kind, wide, default):
    a = d.attributes.get(name)
    points = sum(len(s.points) for s in d.strokes)
    if a is None:
        return np.tile(np.asarray(default, float), (points, 1)) if wide > 1 else np.full(points, float(default))
    v = np.empty(len(a.data) * wide, np.float32)
    a.data.foreach_get(kind, v)
    return v.reshape(-1, wide).astype(float) if wide > 1 else v.astype(float)


def _put(d, name, kind, data_type, v, domain="POINT"):
    a = d.attributes.get(name) or d.attributes.new(name, data_type, domain)
    a.data.foreach_set(kind, v.astype(np.float32).ravel())


def line_weights(o, group):
    """Weights of one group for every shown layer, read by letting a modifier move the points by them."""
    m = o.modifiers.new("bgmcp_read", "GREASE_PENCIL_OFFSET")
    try:
        while o.modifiers[0] != m:
            o.modifiers.move(len(o.modifiers) - 1, 0)
        others = [(x, x.show_viewport) for x in o.modifiers if x != m]
        for x, _ in others:
            x.show_viewport = False
        m.vertex_group_name, m.location = group, (0, 0, 1)
        dg = bpy.context.evaluated_depsgraph_get()
        dg.update()
        seen = o.evaluated_get(dg).data
        out = {}
        for layer in o.data.layers:
            f, e = layer.current_frame(), seen.layers.get(layer.name)
            g = e.current_frame() if e is not None else None
            if f is None or g is None:
                continue
            a = _get(f.drawing, "position", "vector", 3, (0, 0, 0))
            b = _get(g.drawing, "position", "vector", 3, (0, 0, 0))
            if len(a) == len(b):
                out[layer.name] = np.clip((b - a)[:, 2], 0, 1)
        for x, shown in others:
            x.show_viewport = shown
        return out
    finally:
        o.modifiers.remove(m)


def drawing_stroke(args, o, kind, btype, brush, s, dabs, reach, invert, rng, layer):
    parts = drawings(o, layer)
    color = _vec({"color": s.get("color", args.get("color", list(brush.color)))}, "color", None, 0, 1)
    goal = _num(s, "weight", args.get("weight", brush.weight), 0, 1)
    group = o.vertex_groups.active.name if kind == "gp_weight" else None
    weights = line_weights(o, group) if group else {}
    k = brush.strength
    path = [(np.array(p), pr) for p, pr in dabs]
    steps = list(zip([path[0]] + path[:-1], path))
    for L, d, m in parts:
        mat = np.array(m)
        local = _get(d, "position", "vector", 3, (0, 0, 0))
        X = local @ mat[:3, :3].T + mat[:3, 3]
        sizes = np.array([len(x.points) for x in d.strokes])
        line = np.repeat(np.arange(len(sizes)), sizes)
        if kind == "gp_sculpt":
            if btype == "CLONE":
                _clone(d, s, X, line, sizes, path, reach, mat)
                continue
            if btype in ("THICKNESS", "STRENGTH"):
                name = "radius" if btype == "THICKNESS" else "opacity"
                v = _get(d, name, "value", 1, 0.01 if btype == "THICKNESS" else 1.0)
                step = 0.0015 if btype == "THICKNESS" else 0.19
                for p, pr in path:
                    v = v + reach(X, p) * k * pr * step * (-1 if invert else 1)
                _put(d, name, "value", "FLOAT", np.clip(v, 0, None if btype == "THICKNESS" else 1))
                continue
            if btype == "GRAB":
                X = X + bm.line_hold(X, reach, path[0][0], k * path[0][1])[:, None] * reach.flat(path[-1][0] - path[0][0])
            for (a, _), (b, pr) in steps:
                w = k * pr
                if btype == "PUSH":
                    X = bm.line_push(X, reach, a, b, w)
                elif btype == "PINCH":
                    X = bm.line_pinch(X, reach, b, w) if not invert else 2 * X - bm.line_pinch(X, reach, b, w)
                elif btype == "TWIST":
                    X = bm.line_twist(X, reach, b, -w if invert else w)
                elif btype == "RANDOMIZE":
                    X = bm.line_shake(X, reach, a, b, w, rng)
                elif btype == "SMOOTH":
                    X = bm.blur_line(X, line, np.clip(reach(X, b) * w, 0, 1))
                elif btype != "GRAB":
                    raise OpError(f"the {btype} brush is not supported")
            back = np.linalg.inv(mat)
            _put(d, "position", "vector", "FLOAT_VECTOR", X @ back[:3, :3].T + back[:3, 3])
            d.tag_positions_changed()
        elif kind == "gp_vertex":
            v = _get(d, "vertex_color", "color", 4, (0, 0, 0, 0))
            for (a, _), (b, pr) in steps:
                w = np.clip(reach(X, b) * k * pr, 0, 1)
                if btype == "DRAW":
                    v = bm.paint_color(v, color, w)
                elif btype == "REPLACE":
                    on = (w > 0) & (v[:, 3] > 0)
                    v[on, :3] = color
                elif btype in ("BLUR", "AVERAGE"):
                    mean = bm.middle(v, w)
                    v = v if mean is None else bm.mix(v, mean, w)
                elif btype == "SMEAR":
                    v = bm.smear(X, v, w, b - a)
                else:
                    raise OpError(f"the {btype} brush is not supported")
            _put(d, "vertex_color", "color", "FLOAT_COLOR", v)
        else:
            v = weights.get(L.name, np.zeros(len(X)))
            old = v
            for (a, _), (b, pr) in steps:
                w = np.clip(reach(X, b) * k * pr, 0, 1)
                if btype == "WEIGHT":
                    v = bm.mix(v, 1 - goal if invert else goal, w)
                elif btype == "BLUR":
                    v = bm.blur_near(X, v, w)
                elif btype == "AVERAGE":
                    mean = v[w > 0].mean() if (w > 0).any() else 0
                    v = bm.mix(v, mean, w)
                elif btype == "SMEAR":
                    v = bm.smear(X, v, w, b - a)
                else:
                    raise OpError(f"the {btype} brush is not supported")
            on = np.flatnonzero(np.abs(v - old) > 1e-6)
            if len(on):
                d.set_vertex_weights(group, on.tolist(), v[on].tolist(), assign_mode="REPLACE")
    o.data.update_tag()


def _clone(d, s, X, line, sizes, path, reach, mat):
    """Stamp a copy of the strokes near clone_from at each end of the path."""
    if "clone_from" not in s:
        raise OpError("the Clone brush needs clone_from: the world point to copy strokes from")
    src = np.array(_vec(s, "clone_from", None))
    take = np.unique(line[reach.distance(X, src) < reach.r])
    if not len(take):
        raise OpError("there are no strokes within the brush's radius of clone_from")
    spots = [path[0][0]] if len(path) == 1 else [p for p, _ in path[:: max(1, round(2 * reach.r / max(np.linalg.norm(path[1][0] - path[0][0]), 1e-9)))]]
    back = np.linalg.inv(mat)
    start = np.cumsum(sizes) - sizes
    keep = [(a.name, a.domain, a.data_type) for a in d.attributes]
    first_line, first_point = len(sizes), len(X)
    d.add_strokes([int(sizes[i]) for _ in spots for i in take])
    lines = np.tile(take, len(spots))
    points = np.concatenate([np.arange(start[i], start[i] + sizes[i]) for i in lines])
    for name, domain, kind in keep:
        key, wide, t = {"FLOAT": ("value", 1, np.float32), "INT": ("value", 1, np.int32), "INT8": ("value", 1, np.int32), "BOOLEAN": ("value", 1, bool),
                        "FLOAT_VECTOR": ("vector", 3, np.float32), "FLOAT_COLOR": ("color", 4, np.float32), "FLOAT2": ("vector", 2, np.float32)}.get(kind, (None, 0, None))
        a = d.attributes.get(name)
        if key is None or a is None:
            continue
        v = np.empty(len(a.data) * wide, t)
        a.data.foreach_get(key, v)
        v = v.reshape(-1, wide)
        if name == "position":
            shift = np.repeat(np.array([p - src for p in spots]), sum(int(sizes[i]) for i in take), axis=0)
            v[first_point:] = (X[points] + reach.flat(shift)) @ back[:3, :3].T + back[:3, 3]
        else:
            v[(first_line if domain == "CURVE" else first_point):] = v[lines if domain == "CURVE" else points]
        a.data.foreach_set(key, v.ravel())
    d.tag_positions_changed()


def stroke(args, o, kind, btype, name, path, s, label, dabs, radius, look, sym):
    group = "curves_sculpt_settings" if kind == "hair" else "gpencil_settings"
    brush = _brush(path, name, group, args, s, label)
    rng = np.random.default_rng(_int(args, "seed", 0, 0, 2 ** 31 - 1))
    try:
        invert = bool(s.get("invert", False))
        reach = _reach(brush, look, radius, kind == "hair" and brush.falloff_shape == "SPHERE")
        if kind == "hair":
            hair_stroke(args, o, btype, brush, dabs, reach, radius, invert, sym, rng)
        else:
            drawing_stroke(args, o, kind, btype, brush, s, dabs, reach, invert, rng, args.get("layer"))
        o.data.update_tag()
        _scene().view_layers.update()
    finally:
        bpy.data.brushes.remove(brush)
