"""UV editing: unwrap (smart, angle based, conformal, minimum stretch, cube,
cylinder, sphere, lightmap), seams from sharp edges, packing, texel density,
UV health numbers and a checker preview material. No eval or exec.
"""

import math

import bmesh
import bpy

from .ops import OpError, _choice, _int, _name, _num, _obj

METHODS = ("smart", "angle_based", "conformal", "minimum_stretch", "cube", "cylinder", "sphere", "lightmap")
CHECKER = "UV Checker"
PREV_KEY = "bgmcp_uv_checker_prev"
MAX_UV_TRIANGLES = 50_000
MAX_UV_PAIRS = 1_000_000


def _meshes(args):
    names = args.get("objects")
    if not isinstance(names, list) or not 1 <= len(names) <= 64:
        raise OpError("objects must list 1 to 64 meshes")
    objs = [_obj(n) for n in names]
    for o in objs:
        if o.type != "MESH":
            raise OpError(f"{o.name} is not a mesh")
    return objs


def _edit(objs):
    vl = bpy.context.view_layer
    if bpy.context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    for x in vl.objects:
        x.select_set(False)
    for o in objs:
        o.select_set(True)
    vl.objects.active = objs[0]
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")


def _ctx(objs):
    return bpy.context.temp_override(active_object=objs[0], object=objs[0], edit_object=objs[0],
                                     selected_objects=objs, selected_editable_objects=objs, objects_in_mode=objs)


def _cross(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _separated(tri, other):
    # Counterclockwise triangles. A shared edge or point has no overlapping area.
    return any(all(_cross(tri[i - 1], tri[i], p) <= 0 for p in other) for i in range(3))


def _measure_uv(triangles, uv, scale):
    def point(loop):
        x, y = loop[uv].uv
        return int(x * scale), int(y * scale)

    area2, boxes = 0, []
    check = len(triangles) <= MAX_UV_TRIANGLES
    for loops in triangles:
        tri = [point(loop) for loop in loops]
        signed = _cross(*tri)
        area2 += abs(signed)
        if check and signed:
            if signed < 0:
                tri.reverse()
            xs, ys = zip(*tri)
            boxes.append((min(xs), max(xs), min(ys), max(ys), tri))
    area = area2 / (2 * scale * scale)
    # ponytail: bounded sweep. Use a spatial index if larger unwraps need a verdict.
    if not check:
        return area, None, "triangle_limit"
    boxes.sort()
    remaining = MAX_UV_PAIRS
    for i, (_, right, bottom, top, tri) in enumerate(boxes):
        for j in range(i + 1, len(boxes)):
            left, _, low, high, other = boxes[j]
            if left >= right:
                break
            if not remaining:
                return area, None, "pair_limit"
            remaining -= 1
            if low < top and high > bottom and not _separated(tri, other) and not _separated(other, tri):
                return area, True, None
    return area, False, None


def _stats(o, size):
    """Summed UV area, overlap, islands, out-of-bounds share and texel density (px per meter)."""
    me = o.data
    if not me.uv_layers.active:
        return {"object": o.name, "uv": None}
    if me.is_editmode:
        bm = bmesh.from_edit_mesh(me).copy()
        bm.verts.index_update()
        bm.faces.index_update()
    else:
        bm = bmesh.new()
        bm.from_mesh(me)
    try:
        uv = bm.loops.layers.uv.active
        triangles = bm.calc_loop_triangles()
        bm.transform(o.matrix_world)
        world = 0.0
        scale = 1
        oob = total = 0
        parent = {}

        def find(a):
            while parent.setdefault(a, a) != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a

        for f in bm.faces:
            world += f.calc_area()
            for lp in f.loops:
                p = lp[uv].uv
                if not (math.isfinite(p.x) and math.isfinite(p.y)):
                    raise OpError(f"{o.name} has non-finite UV coordinates")
                # Binary float denominators are powers of two. The largest makes all orientation tests exact.
                scale = max(scale, p.x.as_integer_ratio()[1], p.y.as_integer_ratio()[1])
                total += 1
                if not (-1e-4 <= p.x <= 1.0001 and -1e-4 <= p.y <= 1.0001):
                    oob += 1
                # Faces sharing a vertex with the same UV belong to one island.
                key = (lp.vert.index, round(p.x, 5), round(p.y, 5))
                parent.setdefault(("f", f.index), ("f", f.index))
                a1, b1 = find(("f", f.index)), find(key)
                if a1 != b1:
                    parent[a1] = b1
        islands = len({find(("f", f.index)) for f in bm.faces})
        uv_area, overlap, reason = _measure_uv(triangles, uv, scale)
    finally:
        bm.free()
    density = math.sqrt(uv_area / world) * size if world > 0 else 0
    return {"object": o.name, "layer": me.uv_layers.active.name, "islands": islands,
            "coverage": round(uv_area, 4), "coverage_method": "summed_triangle_area_estimate",
            "overlapping": overlap, "overlap_reason": reason, "out_of_bounds": round(oob / total, 4) if total else 0,
            "texel_density_px_per_m": round(density, 1), "at_texture_px": size}


def op_uv_unwrap(args):
    objs = _meshes(args)
    method = _choice(args, "method", "smart", METHODS)
    margin = _num(args, "margin", 0.01, 0, 0.5)
    angle = _num(args, "angle_deg", 66, 1, 89)
    seams = args.get("seams_from_sharp")
    if seams is not None:
        seams = _num(args, "seams_from_sharp", 30, 1, 180)
    layer = args.get("layer")
    if layer is not None:
        layer = _name(args, "layer")
    size = _int(args, "texture_size", 1024, 16, 16384)
    density = args.get("texel_density")
    if density is not None:
        density = _num(args, "texel_density", 512, 1, 100000)
    backups = {o.name: o.data.copy() for o in objs if o.data.users == 1}
    try:
        for o in objs:
            if layer:
                lay = o.data.uv_layers.get(layer) or o.data.uv_layers.new(name=layer)
                if lay is None:
                    raise OpError(f"{o.name} already has the maximum number of UV maps")
                o.data.uv_layers.active = lay
            elif not o.data.uv_layers:
                o.data.uv_layers.new(name="UVMap")
        _edit(objs)
        with _ctx(objs):
            if seams is not None:
                bpy.ops.mesh.select_all(action="DESELECT")
                bpy.ops.mesh.edges_select_sharp(sharpness=math.radians(seams))
                bpy.ops.mesh.mark_seam(clear=False)
                bpy.ops.mesh.select_all(action="SELECT")
            if method == "smart":
                bpy.ops.uv.smart_project(angle_limit=math.radians(angle), island_margin=margin)
            elif method in ("angle_based", "conformal", "minimum_stretch"):
                bpy.ops.uv.unwrap(method=method.upper(), margin=margin)
            elif method == "cube":
                bpy.ops.uv.cube_project(cube_size=_num(args, "cube_size", 1, 0.001, 1000))
            elif method in ("cylinder", "sphere"):
                getattr(bpy.ops.uv, f"{method}_project")(direction="ALIGN_TO_OBJECT")
            else:
                bpy.ops.uv.lightmap_pack(PREF_MARGIN_DIV=max(margin, 0.001) * 10)
            if method in ("cube", "cylinder", "sphere") or args.get("pack", method != "lightmap"):
                bpy.ops.uv.average_islands_scale()
                bpy.ops.uv.pack_islands(margin=margin, rotate=bool(args.get("rotate", True)))
        bpy.ops.object.mode_set(mode="OBJECT")
        if density is not None:
            for o in objs:
                st = _stats(o, size)
                if st.get("texel_density_px_per_m"):
                    f = density / st["texel_density_px_per_m"]
                    for d in o.data.uv_layers.active.data:
                        d.uv = d.uv * f
    except Exception as e:
        if bpy.context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        for name, data in backups.items():
            o = bpy.data.objects[name]
            old, old_name = o.data, o.data.name
            o.data = data
            if old.users == 0:
                bpy.data.meshes.remove(old)
                data.name = old_name
        backups.clear()
        if isinstance(e, OpError):
            raise
        raise OpError(f"unwrap failed: {str(e)[:300]}")
    finally:
        for d in backups.values():
            if d.users == 0:
                bpy.data.meshes.remove(d)
    out = {"method": method, "objects": [_stats(o, size) for o in objs]}
    if density is not None:
        out["note"] = "scaled to the texel density; islands may now extend past the 0-1 square (tiling textures)"
    return out


def op_uv_info(args):
    o = _obj(_name(args, "object"))
    if o.type != "MESH":
        raise OpError(f"{o.name} is not a mesh")
    size = _int(args, "texture_size", 1024, 16, 16384)
    st = _stats(o, size)
    st["layers"] = [u.name for u in o.data.uv_layers]
    return st


def op_uv_checker(args):
    objs = _meshes(args)
    on = args.get("on", True) is not False
    if on:
        mat = bpy.data.materials.get(CHECKER)
        if mat is None:
            img = bpy.data.images.get(CHECKER) or bpy.data.images.new(CHECKER, 1024, 1024)
            img.generated_type = "COLOR_GRID"
            mat = bpy.data.materials.new(CHECKER)
            if getattr(mat, "node_tree", None) is None:
                mat.use_nodes = True
            nt = mat.node_tree
            bsdf = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
            tex = nt.nodes.new("ShaderNodeTexImage")
            tex.image = img
            nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
        for o in objs:
            if PREV_KEY not in o:
                o[PREV_KEY] = ";".join(s.material.name if s.material else "" for s in o.material_slots)
            if not o.material_slots:
                o.data.materials.append(mat)
            for s in o.material_slots:
                s.material = mat
    else:
        for o in objs:
            prev = o.get(PREV_KEY)
            if prev is None:
                continue
            names = prev.split(";") if prev else []
            for s, n in zip(o.material_slots, names):
                s.material = bpy.data.materials.get(n) if n else None
            if not names:
                o.data.materials.clear()
            del o[PREV_KEY]
    return {"objects": [o.name for o in objs], "checker": on}


OPS = {
    "uv_unwrap": op_uv_unwrap,
    "uv_info": op_uv_info,
    "uv_checker": op_uv_checker,
}
