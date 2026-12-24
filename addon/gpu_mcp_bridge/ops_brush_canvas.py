"""What brushes paint on and with: pictures and UDIM tiles, paint layers, brushes to choose from, and UVs."""

import math
import os

import bpy
import numpy as np

from . import brush_math as bm
from . import ops_brush as ob
from .ops import OpError, _choice, _int, _name, _num, _obj, _path, _vec
from .outputs import staged

CHANNELS = {"color": "Base Color", "roughness": "Roughness", "metallic": "Metallic", "alpha": "Alpha", "emission": "Emission Color"}
BLEND = ("mix", "multiply", "add", "overlay", "screen", "darken", "lighten", "soft_light", "difference", "color")
MAX_TILES = 100
MAX_PIXELS = 268_435_456  # 256 megapixels over all tiles


# ------------------------------------------------------------------ pictures

def _tile_numbers(args, o):
    t = args.get("tiles")
    if t is None:
        return None
    if t == "auto":
        if o is None or not o.data.uv_layers:
            raise OpError("tiles auto reads them off an object's UV map: give the object, with its UVs already laid out by udim_layout")
        uv = _uvs(o)
        cells = np.unique(np.floor(uv + [[-1e-6, -1e-6]] * (uv > 0)).astype(int), axis=0)
        if (cells < 0).any() or (cells[:, 0] > 9).any() or (cells[:, 1] > 99).any():
            raise OpError("some UVs lie outside the UDIM tiles (0 to 10 across, 0 to 100 up); run udim_layout first")
        nums = sorted(1001 + int(u) + 10 * int(v) for u, v in cells)
    else:
        nums = list(range(1001, 1001 + _int(args, "tiles", 1, 1, MAX_TILES)))
    if len(nums) > MAX_TILES:
        raise OpError(f"at most {MAX_TILES} tiles")
    return nums


def _new_image(name, w, h, color, tiles, deep, data):
    if name in bpy.data.images:
        raise OpError(f"a picture named {name!r} already exists; paint on it, or pick another name")
    if w * h * len(tiles or [1]) > MAX_PIXELS:
        raise OpError("that is over 256 megapixels in all; use a smaller size or fewer tiles")
    img = bpy.data.images.new(name, w, h, alpha=True, float_buffer=deep, is_data=data, tiled=bool(tiles))
    if tiles:
        with bpy.context.temp_override(edit_image=img):
            for n in tiles:
                if n != 1001:
                    bpy.ops.image.tile_add(number=n, count=1, fill=True, color=color, width=w, height=h, float=deep, alpha=True)
                else:
                    img.tiles.active = img.tiles[0]
                    bpy.ops.image.tile_fill(color=color, width=w, height=h, float=deep, alpha=True)
            if 1001 not in tiles:
                img.tiles.remove(img.tiles[0])
            img.tiles.active = img.tiles[0]
    else:
        img.generated_color = color
        img.pixels.foreach_set(np.tile(np.array(color, np.float32), w * h))
    ob._keep(img)
    return img


def _principled(o):
    mat = o.active_material
    if mat is None:
        mat = bpy.data.materials.new(f"{o.name}_paint")
        if o.material_slots:
            o.material_slots[o.active_material_index].material = mat
        else:
            o.data.materials.append(mat)
    if mat.library is not None:
        raise OpError(f"{mat.name} is linked from another file and cannot be edited")
    tree = mat.node_tree
    node = next((n for n in tree.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled"), None)
    if node is None:
        raise OpError(f"{mat.name} has no Principled shader to paint into; give {o.name} a new material first")
    return mat, tree, node


def _texture_node(tree, img, x, y):
    node = tree.nodes.new("ShaderNodeTexImage")
    node.image, node.location, node.label = img, (x, y), img.name
    for n in tree.nodes:
        n.select = False
    node.select, tree.nodes.active = True, node
    return node


def op_paint_canvas(args):
    action = _choice(args, "action", "new", ("new", "layer", "picture", "save"))
    if action == "save":
        img = ob._image(_name(args, "image"))
        path = _path(args, "output", (".png", ".exr"))
        kind = "PNG" if path.lower().endswith(".png") else "OPEN_EXR"
        was = img.file_format
        try:
            img.file_format = kind
            stem, ext = os.path.splitext(path)
            with staged(path) as part:
                img.save(filepath=f"{os.path.splitext(part)[0]}.<UDIM>{ext}" if img.source == "TILED" else part, save_copy=True)
        finally:
            img.file_format = was
        files = [f"{stem}.{t.number}{ext}" for t in img.tiles] if img.source == "TILED" else [path]
        if not all(os.path.isfile(f) for f in files):
            raise OpError("Blender did not write every picture")
        return {"image": img.name, "files": files}
    name = _name(args, "image")
    o = _obj(_name(args, "object")) if args.get("object") is not None else None
    if o is None and action != "picture":
        raise OpError("object is needed: the mesh to paint")
    if o is not None and o.type != "MESH":
        raise OpError(f"only meshes hold painted pictures; {o.name} is a {o.type}")
    w = _int(args, "width", 1024, 16, 16384)
    h = _int(args, "height", w, 16, 16384)
    channel = _choice(args, "channel", "color", tuple(CHANNELS))
    data = channel in ("roughness", "metallic", "alpha")
    deep = bool(args.get("float", False))
    if action == "picture":
        rgba = [*_vec(args, "color", [0, 0, 0], 0, 1), 1.0]
        img = _new_image(name, w, h, rgba, _tile_numbers(args, o), deep, True)
        img.use_fake_user = True
        return {"image": img.name, "size": [w, h], "tiles": [t.number for t in img.tiles] if img.source == "TILED" else None}
    if o.data.library is not None:
        raise OpError(f"{o.name} is linked from another file and cannot be edited")
    made_uv = False
    if not o.data.uv_layers:
        from .ops_uv import op_uv_unwrap
        op_uv_unwrap({"objects": [o.name], "method": "smart"})
        made_uv = True
    mat, tree, shader = _principled(o)
    into = shader.inputs[CHANNELS[channel]]
    x, y = shader.location.x, shader.location.y - 320 * list(CHANNELS).index(channel)
    if action == "new":
        start = list(into.default_value)[:3] if hasattr(into.default_value, "__len__") else [into.default_value] * 3
        rgba = [*_vec(args, "color", start, 0, 1), 1.0]
        img = _new_image(name, w, h, rgba, _tile_numbers(args, o), deep, data)
        node = _texture_node(tree, img, x - 700, y)
        tree.links.new(node.outputs["Color"], into)
        if channel == "emission":
            shader.inputs["Emission Strength"].default_value = max(1.0, shader.inputs["Emission Strength"].default_value)
    else:
        if not into.is_linked:
            raise OpError(f"{o.name} has nothing painted under a {channel} layer yet: make the base with action new first")
        under = into.links[0].from_socket
        base = next((n.image for n in tree.nodes if n.bl_idname == "ShaderNodeTexImage" and n.image is not None and n.outputs["Color"].is_linked), None)
        tiles = _tile_numbers(args, o)
        if base is not None and "width" not in args:
            w, h = base.size
        if base is not None and base.source == "TILED" and tiles is None:
            tiles = [t.number for t in base.tiles]
        blend = _choice(args, "blend", "mix", BLEND)
        opacity = _num(args, "opacity", 1, 0, 1)
        count = sum(1 for n in tree.nodes if n.get("bgmcp_layer") == channel)
        img = _new_image(name, w, h, [0, 0, 0, 0], tiles, deep, data)
        node = _texture_node(tree, img, x - 700 + 40 * count, y - 300 * (count + 1))
        amount = tree.nodes.new("ShaderNodeMath")
        amount.operation, amount.location, amount.label = "MULTIPLY", (x - 400, y - 300 * (count + 1)), f"{name} opacity"
        amount.inputs[1].default_value = opacity
        mix = tree.nodes.new("ShaderNodeMix")
        mix.data_type, mix.blend_type, mix.clamp_result, mix.location = "RGBA", blend.upper(), True, (x - 220, y - 300 * count)
        mix.label, mix["bgmcp_layer"] = name, channel
        socket = {s.identifier: s for s in mix.inputs}
        tree.links.new(node.outputs["Alpha"], amount.inputs[0])
        tree.links.new(amount.outputs[0], socket["Factor_Float"])
        tree.links.new(under, socket["A_Color"])
        tree.links.new(node.outputs["Color"], socket["B_Color"])
        tree.links.new(next(s for s in mix.outputs if s.identifier == "Result_Color"), into)
        tree.nodes.active = node
    out = {"object": o.name, "image": img.name, "size": [w, h], "channel": channel, "material": mat.name,
           "tiles": [t.number for t in img.tiles] if img.source == "TILED" else None}
    if made_uv:
        out["note"] = f"{o.name} had no UV map, so it was unwrapped"
    return out


# ------------------------------------------------------------------ UVs

def _uvs(o):
    layer = o.data.uv_layers.active
    v = np.empty(len(o.data.loops) * 2, np.float32)
    layer.uv.foreach_get("vector", v)
    return v.reshape(-1, 2).astype(float)


def _put_uvs(o, uv):
    o.data.uv_layers.active.uv.foreach_set("vector", uv.astype(np.float32).ravel())
    o.data.update()


def _islands(o, uv):
    """Island number of each face: faces joined by an edge whose UVs meet are one island."""
    me = o.data
    nl, nf = len(me.loops), len(me.polygons)
    vert, start, total = np.empty(nl, np.int32), np.empty(nf, np.int32), np.empty(nf, np.int32)
    me.loops.foreach_get("vertex_index", vert)
    me.polygons.foreach_get("loop_start", start)
    me.polygons.foreach_get("loop_total", total)
    face = np.repeat(np.arange(nf), total)
    key = np.rint(uv * 1e5).astype(np.int64)
    following = np.arange(nl) + 1
    following[start + total - 1] = start
    a = np.column_stack([vert, key])
    ends = np.stack([a, a[following]], 1)
    flip = vert > vert[following]
    ends[flip] = ends[flip][:, ::-1]
    _, edge = np.unique(ends.reshape(nl, -1), axis=0, return_inverse=True)
    order = np.argsort(edge.ravel(), kind="stable")
    e, f = edge.ravel()[order], face[order]
    pair = np.flatnonzero(e[1:] == e[:-1])
    root = np.arange(nf)
    links = np.column_stack([f[pair], f[pair + 1]])
    while True:  # each face takes the lowest number among its neighbours until nothing changes
        low = np.minimum(root[links[:, 0]], root[links[:, 1]]) if len(links) else np.empty(0, int)
        new = root.copy()
        np.minimum.at(new, links[:, 0], low)
        np.minimum.at(new, links[:, 1], low)
        new = np.minimum(new, new[new])
        if (new == root).all():
            break
        root = new
    return np.unique(root, return_inverse=True)[1].ravel(), face, start, total


def _pack(objs, part, margin, rotate):
    """Pack the chosen faces of each object into the 0 to 1 square, all to one scale."""
    vl = bpy.context.view_layer
    was, active = [x for x in vl.objects if x.select_get()], vl.objects.active
    for x in vl.objects:
        x.select_set(False)
    for o in objs:
        o.select_set(True)
        me = o.data
        me.vertices.foreach_set("select", np.zeros(len(me.vertices), bool))
        me.edges.foreach_set("select", np.zeros(len(me.edges), bool))
        me.polygons.foreach_set("select", part[o.name])
        me.update()
    vl.objects.active = objs[0]
    try:
        bpy.ops.object.mode_set(mode="EDIT")
        with bpy.context.temp_override(active_object=objs[0], object=objs[0], edit_object=objs[0], selected_objects=objs, objects_in_mode=objs):
            bpy.ops.uv.select_all(action="SELECT")
            bpy.ops.uv.average_islands_scale()
            bpy.ops.uv.pack_islands(udim_source="CLOSEST_UDIM", margin=margin, rotate=rotate, scale=True)
    finally:
        if bpy.context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        for x in vl.objects:
            x.select_set(False)
        for x in was:
            x.select_set(True)
        vl.objects.active = active


def op_udim_layout(args):
    from .ops_uv import _meshes
    objs = _meshes(args)
    tiles = _int(args, "tiles", 2, 1, MAX_TILES)
    by = _choice(args, "by", "area", ("area", "material", "object"))
    margin = _num(args, "margin", 0.005, 0, 0.2)
    if bpy.context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    for o in objs:
        if not o.data.uv_layers:
            raise OpError(f"{o.name} has no UV map; run uv_unwrap first")
        if not len(o.data.polygons):
            raise OpError(f"{o.name} has no faces")
    held, islands = {}, []
    for k, o in enumerate(objs):
        uv = _uvs(o)
        group, face, start, total = _islands(o, uv)
        area = np.empty(len(o.data.polygons), np.float32)
        o.data.polygons.foreach_get("area", area)
        area = area * abs(o.matrix_world.determinant()) ** (2 / 3)
        slot = np.empty(len(area), np.int32)
        o.data.polygons.foreach_get("material_index", slot)
        held[o.name] = (uv, group, face, np.zeros(len(area), int))
        n = int(group.max()) + 1
        size = np.bincount(group, area, n)
        for i in range(n):
            islands.append((float(size[i]), o.name, i, k if by == "object" else int(slot[group == i][0])))
    fill, count = np.zeros(tiles), 0
    keys = sorted({i[3] for i in islands})
    if by != "area" and len(keys) > tiles:
        raise OpError(f"there are {len(keys)} {by}s, more than {tiles} tiles; raise tiles")
    if by == "area" and len(islands) < tiles:
        raise OpError(f"there are only {len(islands)} islands, so some of the {tiles} tiles would stay empty; use fewer tiles, or cut more seams")
    for size, name, i, key in sorted(islands, key=lambda x: (-x[0], x[1], x[2])):
        t = int(fill.argmin()) if by == "area" else keys.index(key)
        fill[t] += size
        held[name][3][held[name][1] == i] = t
        count += 1
    done = {o.name: held[o.name][0].copy() for o in objs}
    used = sorted({int(t) for v in held.values() for t in np.unique(v[3])})
    try:
        for t in used:
            part = {o.name: held[o.name][3] == t for o in objs}
            mine = [o for o in objs if part[o.name].any()]
            for o in mine:  # start inside the first square, so that is where they are packed
                uv = held[o.name][0].copy()
                on = part[o.name][held[o.name][2]]
                lo, hi = uv[on].min(0), uv[on].max(0)
                uv[on] = (uv[on] - lo) / max(float((hi - lo).max()), 1e-9) * 0.98 + 0.01
                _put_uvs(o, uv)
            _pack(mine, part, margin, bool(args.get("rotate", True)))
            for o in mine:
                on = part[o.name][held[o.name][2]]
                done[o.name][on] = _uvs(o)[on] + [t % 10, t // 10]
    except Exception:
        for o in objs:
            _put_uvs(o, held[o.name][0])
        raise
    for o in objs:
        _put_uvs(o, done[o.name])
    report = []
    for t in used:
        area = 0.0
        for o in objs:
            face_uv = done[o.name]
            on = np.flatnonzero(held[o.name][3] == t)
            area += _uv_area(o, face_uv, on)
        report.append({"tile": 1001 + t, "islands": sum(1 for o in objs for i in np.unique(held[o.name][1][held[o.name][3] == t])), "filled": round(area, 3)})
    return {"objects": [o.name for o in objs], "islands": count, "tiles": report}


def _uv_area(o, uv, faces):
    me = o.data
    nf = len(me.polygons)
    start, total = np.empty(nf, np.int32), np.empty(nf, np.int32)
    me.polygons.foreach_get("loop_start", start)
    me.polygons.foreach_get("loop_total", total)
    following = np.arange(len(me.loops)) + 1
    following[start + total - 1] = start
    cross = uv[:, 0] * uv[following, 1] - uv[following, 0] * uv[:, 1]
    return float(np.abs(np.add.reduceat(cross, start)[faces]).sum() / 2)


def op_uv_brush(args):
    """Grab, pinch, relax and tear UVs along a path in the UV square."""
    o = _obj(_name(args, "object"))
    if o.type != "MESH" or not o.data.uv_layers:
        raise OpError(f"{o.name} has no UV map to push around; run uv_unwrap first")
    if o.data.library is not None:
        raise OpError(f"{o.name} is linked from another file and cannot be edited")
    act = _choice(args, "brush", None, ("grab", "pinch", "relax", "rip"))
    raw = args.get("path")
    if not isinstance(raw, list) or not 1 <= len(raw) <= ob.MAX_PATH:
        raise OpError(f"path needs 1 to {ob.MAX_PATH} points [u, v]")
    path = np.array([[_num({"u": c}, "u", None, -100, 100) for c in p] if isinstance(p, list) and len(p) == 2 else [math.nan] * 2 for p in raw])
    if np.isnan(path).any():
        raise OpError("every point of path is [u, v]")
    if act in ("grab", "rip") and len(path) < 2:
        raise OpError(f"{act} needs at least 2 points")
    radius = _num(args, "radius", 0.1, 0.0001, 10)
    k = _num(args, "strength", 1 if act == "grab" else 0.5, 0, 1)
    uv = _uvs(o)
    X = np.column_stack([uv, np.zeros(len(uv))])
    P = np.column_stack([path, np.zeros(len(path))])
    reach = bm.Reach((0, 0, 1), radius)
    dabs = [np.array(p) for p, _ in ob._resample([ob.Vector(p) for p in P], [1.0] * len(P), radius * 0.2)]
    group, face, start, total = _islands(o, uv)
    if act == "grab":
        X = X + (reach(X, dabs[0]) * k)[:, None] * (dabs[-1] - dabs[0])
    elif act == "pinch":
        for b in dabs:
            X = X + (reach(X, b) * k * 0.1)[:, None] * (b - X) * (-1 if args.get("invert") else 1)
    elif act == "relax":
        X = _relax(o, X, group, face, start, total, reach, dabs, k)
    else:
        gap = _num(args, "gap", 0.01, 0.0001, 1)
        middle = np.add.reduceat(X, start) / total[:, None]
        move, best = np.zeros((len(X), 3)), np.full(len(X), np.inf)
        mid = middle[face]
        for a, b in zip(P, P[1:]):
            d = b - a
            n = np.array([-d[1], d[0], 0]) / max(np.linalg.norm(d), 1e-12)
            side = np.sign((mid - a) @ n)
            far = reach.distance(X, a, b)
            on = (far < np.minimum(radius, best)) & (reach.distance(mid, a, b) < 4 * radius)
            move[on], best[on] = (side[:, None] * n * gap / 2)[on], far[on]
        X = X + move
    new = X[:, :2]
    _put_uvs(o, new)
    moved = np.linalg.norm(new - uv, axis=1)
    out = {"object": o.name, "brush": act, "corners_moved": int((moved > 1e-7).sum()), "largest_move": round(float(moved.max()), 5),
           "islands_before": int(group.max()) + 1, "islands": int(_islands(o, new)[0].max()) + 1}
    if not out["corners_moved"]:
        out["warning"] = "nothing moved: check that the path crosses the UVs (uv_info shows where they are)"
    return out


def _relax(o, X, group, face, start, total, reach, dabs, k):
    """Even out UVs inside each island; its outline stays put."""
    vert = np.empty(len(X), np.int32)
    o.data.loops.foreach_get("vertex_index", vert)
    key = np.column_stack([vert, np.rint(X[:, :2] * 1e5).astype(np.int64)])
    _, at = np.unique(key, axis=0, return_inverse=True)
    at = at.ravel()
    n = at.max() + 1
    p = np.zeros((n, 3))
    p[at] = X
    following = np.arange(len(X)) + 1
    following[start + total - 1] = start
    e = np.sort(np.column_stack([at, at[following]]), axis=1)
    e, uses = np.unique(e, axis=0, return_counts=True)
    fixed = np.zeros(n, bool)
    fixed[e[uses == 1].ravel()] = True
    deg = np.bincount(e.ravel(), minlength=n)
    for b in dabs:
        total_p = np.zeros((n, 3))
        np.add.at(total_p, e[:, 0], p[e[:, 1]])
        np.add.at(total_p, e[:, 1], p[e[:, 0]])
        w = np.where(fixed, 0, reach(p, b) * k)
        p = p + (total_p / np.maximum(deg, 1)[:, None] - p) * w[:, None]
    return p[at]


# ------------------------------------------------------------------ choosing a brush

def op_brush_info(args):
    if args.get("mode") is None:
        return {"modes": {k: [n.strip() for n in ob._brush_names(k)] for k in ob.KINDS}}
    kind = _choice(args, "mode", None, tuple(ob.KINDS))
    if args.get("brush") is None:
        return {"mode": kind, "brushes": [{"name": n.strip(), "type": ob._facts(kind, n)[0].lower()} for n in ob._brush_names(kind)]}
    from .ops_brush_own import _brush
    name = ob._brush_name(kind, args["brush"])
    group = "curves_sculpt_settings" if kind == "hair" else "gpencil_settings"
    b = _brush(ob._brush_file(kind), name, group, {}, {}, "brush")
    try:
        rows = {}
        for owner in (b, getattr(b, group) if kind == "hair" or kind.startswith("gp_") else None):
            if owner is None:
                continue
            for p in owner.bl_rna.properties:
                if p.is_readonly or p.type in ("POINTER", "COLLECTION", "STRING") or p.identifier.startswith(("use_unified", "bl_", "use_fake", "use_extra", "tag")):
                    continue
                v = getattr(owner, p.identifier)
                if p.type == "ENUM":
                    rows[p.identifier] = {"value": sorted(v) if p.is_enum_flag else v, "choices": [e.identifier for e in p.enum_items][:40]}
                elif getattr(p, "is_array", False):
                    rows[p.identifier] = {"value": [round(float(x), 4) for x in v]}
                elif p.type == "FLOAT":
                    rows[p.identifier] = {"value": round(v, 4), "range": [round(p.soft_min, 4), round(p.soft_max, 4)]}
                elif p.type == "INT":
                    rows[p.identifier] = {"value": v, "range": [p.soft_min, p.soft_max]}
                else:
                    rows[p.identifier] = {"value": v}
        word = args.get("find")
        if word:
            rows = {k: v for k, v in rows.items() if str(word).lower().strip("*") in k}
        return {"mode": kind, "brush": name.strip(), "type": ob._facts(kind, name)[0].lower(), "strength": round(b.strength, 3), "settings": rows}
    finally:
        bpy.data.brushes.remove(b)


OPS = {
    "paint_canvas": op_paint_canvas,
    "udim_layout": op_udim_layout,
    "uv_brush": op_uv_brush,
    "brush_info": op_brush_info,
}
