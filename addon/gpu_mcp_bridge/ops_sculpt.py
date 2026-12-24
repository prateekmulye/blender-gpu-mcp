"""Sculpting as fixed operations: remesh, brush strokes, procedural detail,
game low-poly and normal-map baking.

Blender's own sculpt brushes need an interactive viewport, so they cannot run
in background mode. The brushes here are a small vertex engine on numpy that
behaves the same headless and live: each stroke is sampled along its path and
moves the vertices inside the brush radius, weighted by a falloff curve.
Same rules as ops.py: named functions, bounded arguments, no eval or exec, and
every check runs before the scene changes.
"""

import heapq
import math
from collections import defaultdict

import bpy
import mathutils
import numpy as np
from mathutils.bvhtree import BVHTree

from .ops import OpError, _choice, _cycles_preferences, _int, _name, _num, _obj, _path, _scene, _select_only, _vec

BRUSHES = ("draw", "clay", "inflate", "smooth", "flatten", "pinch", "crease", "grab")
FALLOFFS = ("smooth", "sphere", "sharp", "linear", "constant")
TEXTURES = ("clouds", "voronoi", "noise", "marble", "stucci", "wood", "distorted_noise")
MAX_SCULPT_VERTS = 2_000_000
MAX_STROKES = 64
MAX_PATH = 256
MAX_SURFACE_EDGES = 4_000_000
MAX_SURFACE_LOOPS = 8_000_000
MAX_PATCH_EDGES = 200_000
NM_PER_METER = 1_000_000_000


def _mesh(name):
    o = _obj(name)
    if o.type != "MESH":
        raise OpError(f"{name} is not a mesh")
    return o


def _falloff(t, kind):
    t = np.clip(t, 0.0, 1.0)
    if kind == "constant":
        return np.ones_like(t)
    if kind == "linear":
        return 1.0 - t
    if kind == "sharp":
        return (1.0 - t) ** 2
    if kind == "sphere":
        return np.sqrt(np.maximum(0.0, 1.0 - t * t))
    return 1.0 - (3.0 * t * t - 2.0 * t * t * t)  # smoothstep


def _arrays(me):
    n = len(me.vertices)
    co = np.empty(n * 3, dtype=np.float64)
    me.vertices.foreach_get("co", co)
    nor = np.empty(n * 3, dtype=np.float64)
    me.vertex_normals.foreach_get("vector", nor)
    return co.reshape(n, 3), nor.reshape(n, 3)


def _neighbors(me):
    e = np.empty(len(me.edges) * 2, dtype=np.int64)
    me.edges.foreach_get("vertices", e)
    return e.reshape(-1, 2)


def _neighbor_mean(co, edges):
    acc = np.zeros_like(co)
    cnt = np.zeros(len(co))
    np.add.at(acc, edges[:, 0], co[edges[:, 1]])
    np.add.at(acc, edges[:, 1], co[edges[:, 0]])
    np.add.at(cnt, edges[:, 0], 1)
    np.add.at(cnt, edges[:, 1], 1)
    cnt[cnt == 0] = 1
    return acc / cnt[:, None]


def _resample(path, spacing):
    out = [path[0]]
    for a, b in zip(path, path[1:]):
        seg = b - a
        ln = float(np.linalg.norm(seg))
        steps = max(1, int(math.ceil(ln / spacing)))
        for i in range(1, steps + 1):
            out.append(a + seg * (i / steps))
    return out


def _check_stroke(s, i, inv, bvh, snap):
    """Validate one stroke and turn its path into local-space samples."""
    if not isinstance(s, dict):
        raise OpError(f"strokes[{i}] must be an object")
    brush = _choice(s, "brush", "draw", BRUSHES)
    path = s.get("path")
    if not isinstance(path, list) or not 1 <= len(path) <= MAX_PATH:
        raise OpError(f"strokes[{i}].path needs 1..{MAX_PATH} points")
    pts = []
    for p in path:
        if not isinstance(p, (list, tuple)) or len(p) != 3:
            raise OpError(f"strokes[{i}].path points must be [x, y, z] in meters")
        v = inv @ mathutils.Vector([float(x) for x in p])
        if snap:
            hit = bvh.find_nearest(v)
            if hit[0] is not None:
                v = hit[0]
        pts.append(np.array(v[:], dtype=np.float64))
    radius = _num(s, "radius", 0.1, 0.001, 100)
    st = {
        "brush": brush,
        "radius": radius,
        "strength": _num(s, "strength", 0.5, 0, 1),
        "falloff": _choice(s, "falloff", "sharp" if brush == "crease" else "smooth", FALLOFFS),
        "sign": -1.0 if s.get("invert") else 1.0,
        "samples": _resample(pts, radius * _num(s, "spacing", 0.25, 0.05, 2)),
        "offset": np.array(_vec(s, "offset", [0, 0, 0], -100, 100)) if brush == "grab" else None,
    }
    if brush == "grab":
        st["offset"] = np.array((inv.to_3x3() @ mathutils.Vector(st["offset"]))[:])
        st["samples"] = st["samples"][:1]
    if len(st["samples"]) > 4096:
        raise OpError(f"strokes[{i}] is too long for its radius (over 4096 samples)")
    return st


def _dab(co, nor, edges, c, st):
    """One brush dab at local point c. Changes co in place."""
    r = st["radius"]
    d = np.linalg.norm(co - c, axis=1)
    idx = np.nonzero(d < r)[0]
    if len(idx) == 0:
        return 0
    w = _falloff(d[idx] / r, st["falloff"]) * st["strength"]
    n_area = nor[idx].mean(axis=0)
    ln = np.linalg.norm(n_area)
    n_area = n_area / ln if ln > 1e-12 else np.array([0.0, 0.0, 1.0])
    b, sign, h = st["brush"], st["sign"], r * 0.25
    v = co[idx]
    if b == "draw":
        v += n_area * (w * h * sign)[:, None]
    elif b == "inflate":
        v += nor[idx] * (w * h * sign)[:, None]
    elif b == "grab":
        v += st["offset"] * w[:, None]
    elif b == "smooth":
        mean = _neighbor_mean(co, edges)[idx]
        v += (mean - v) * w[:, None]
    elif b in ("flatten", "clay"):
        centre = (v * w[:, None]).sum(0) / max(w.sum(), 1e-12)
        if b == "clay":
            centre = centre + n_area * h * 0.5 * sign
        dist = (v - centre) @ n_area
        if b == "clay":  # clay only builds up toward its plane
            dist = np.minimum(dist, 0.0) if sign > 0 else np.maximum(dist, 0.0)
        v -= n_area * (dist * w)[:, None]
    elif b == "pinch":
        v += (c - v) * (w * 0.5)[:, None]
    elif b == "crease":
        v += n_area * (w * h * -sign)[:, None]
        v += (c - v) * (w * 0.3)[:, None]
    co[idx] = v
    return len(idx)


# ------------------------------------------------------------------ ops

def op_sculpt_prepare(args):
    o = _mesh(_name(args))
    method = _choice(args, "method", "voxel", ("voxel", "subdivide", "quadriflow"))
    before = len(o.data.vertices)
    voxel = _num(args, "voxel_size", 0.02, 0.001, 10)
    faces = _int(args, "faces", 5000, 100, 500000)
    levels = _int(args, "levels", 2, 1, 6)
    if method == "voxel":
        # A voxel remesh makes about one vertex per voxel face on the surface.
        scale = max(abs(x) for x in o.matrix_world.to_scale()) or 1.0
        area = sum(p.area for p in o.data.polygons) * scale * scale
        estimate = area / (voxel * voxel)
        if estimate > MAX_SCULPT_VERTS:
            raise OpError(f"voxel_size {voxel} would make about {int(estimate):,} vertices; "
                          f"the limit is {MAX_SCULPT_VERTS:,}. Try {math.sqrt(area / MAX_SCULPT_VERTS) * 1.2:.4f} or larger")
    elif method == "subdivide" and before * 4 ** levels > MAX_SCULPT_VERTS:
        raise OpError(f"{levels} subdivision levels would pass {MAX_SCULPT_VERTS:,} vertices")
    backup = o.data.copy()
    try:
        _select_only([o])
        if method == "voxel":
            o.data.remesh_voxel_size = voxel
            bpy.ops.object.voxel_remesh()
        elif method == "quadriflow":
            bpy.ops.object.quadriflow_remesh(target_faces=faces)
        else:
            m = o.modifiers.new("SculptSubdiv", "SUBSURF")
            m.levels = m.render_levels = levels
            bpy.ops.object.modifier_apply(modifier=m.name)
        if len(o.data.vertices) > MAX_SCULPT_VERTS:
            raise OpError(f"result has {len(o.data.vertices):,} vertices; the limit is {MAX_SCULPT_VERTS:,}")
        old_uv = method != "subdivide" and len(o.data.uv_layers) > 0
        if old_uv:  # stretched over the new faces: islands overlap along the old seams, so paint lands in two places
            while o.data.uv_layers:
                o.data.uv_layers.remove(o.data.uv_layers[0])
    except Exception:
        dense = o.data
        o.data = backup  # put the original mesh back
        if dense.users == 0:
            bpy.data.meshes.remove(dense)
        raise
    bpy.data.meshes.remove(backup)
    return {"name": o.name, "method": method, "vertices_before": before, "vertices": len(o.data.vertices),
            "faces": len(o.data.polygons), **({"note": "the old UV map no longer fits the new mesh and was removed; unwrap it again before texturing"} if old_uv else {})}


def op_sculpt_stroke(args):
    o = _mesh(_name(args))
    strokes = args.get("strokes")
    if not isinstance(strokes, list) or not 1 <= len(strokes) <= MAX_STROKES:
        raise OpError(f"strokes must be a list of 1..{MAX_STROKES}")
    me = o.data
    if len(me.vertices) > MAX_SCULPT_VERTS:
        raise OpError("mesh is too dense to sculpt here")
    if len(me.vertices) < 200:
        raise OpError(f"{o.name} has only {len(me.vertices)} vertices; run sculpt_prepare first")
    sym = args.get("symmetry", [])
    if not isinstance(sym, list) or any(a not in ("x", "y", "z") for a in sym):
        raise OpError("symmetry must be a list of x, y, z")
    inv = o.matrix_world.inverted()
    bvh = BVHTree.FromObject(o, bpy.context.evaluated_depsgraph_get())
    snap = bool(args.get("snap", True))
    checked = [_check_stroke(s, i, inv, bvh, snap) for i, s in enumerate(strokes)]
    co, nor = _arrays(me)
    edges = _neighbors(me)
    mirrors = [np.ones(3)]
    for a in sym:
        k = "xyz".index(a)
        mirrors += [m * np.where(np.arange(3) == k, -1.0, 1.0) for m in mirrors]
    touched = 0
    for st in checked:
        for i, c in enumerate(st["samples"]):
            for m in mirrors:
                st_m = st if st["offset"] is None else dict(st, offset=st["offset"] * m)
                touched += _dab(co, nor, edges, c * m, st_m)
            if i % 8 == 7:  # keep normals fresh on long strokes
                me.vertices.foreach_set("co", co.ravel())
                me.update()
                _, nor = _arrays(me)
        me.vertices.foreach_set("co", co.ravel())
        me.update()
        _, nor = _arrays(me)
    return {"name": o.name, "strokes": len(checked),
            "dabs": sum(len(s["samples"]) for s in checked) * len(mirrors), "vertex_moves": int(touched)}


def _micro_mesh(args, *, editing):
    o = _mesh(_name(args))
    me = o.data
    if o.name not in bpy.context.view_layer.objects:
        raise OpError("mesh must be in the current view layer")
    if o.mode != "OBJECT" or me.is_editmode or o.modifiers or me.shape_keys:
        raise OpError("base surface requires Object Mode with no modifiers or shape keys")
    if editing and (o.library or me.library or o.override_library or me.override_library
                    or not o.is_editable or not me.is_editable
                    or me.users - int(me.use_fake_user) != 1):
        raise OpError("micro edit requires a local, editable, single-user mesh")
    n = len(me.vertices)
    if not 1 <= n <= MAX_SCULPT_VERTS or not me.polygons:
        raise OpError("base surface requires faces and at most 2 million vertices")
    if len(me.edges) > MAX_SURFACE_EDGES or len(me.loops) > MAX_SURFACE_LOOPS:
        raise OpError("base surface exceeds the edge or face-corner budget")
    # Evaluate pending parenting/transform updates before reading the world matrix.
    depsgraph = bpy.context.evaluated_depsgraph_get()
    world = np.array(o.evaluated_get(depsgraph).matrix_world, dtype=np.float64)
    co = np.empty((n, 3), dtype=np.float32)
    me.vertices.foreach_get("co", co.ravel())
    if not np.isfinite(co).all() or not np.isfinite(world).all():
        raise OpError("base surface has non-finite coordinates or transform")
    return o, co.astype(np.float64), world[:3, :3], world[:3, 3]


def _surface_members(loops, prop, size):
    indices = np.empty(len(loops), dtype=np.int32)
    loops.foreach_get(prop, indices)
    if np.any(indices < 0) or np.any(indices >= size):
        raise OpError("base surface contains invalid face corners")
    members = np.zeros(size, dtype=bool)
    members[indices] = True
    return members


def op_sculpt_probe(args):
    point = _vec(args, "world_point", None)
    radius = _num(args, "max_distance", None, 0.000001, 10)
    o, co, linear, origin = _micro_mesh(args, editing=False)
    vertices = _surface_members(o.data.loops, "vertex_index", len(co))
    relative = co @ linear.T + (origin - point)
    distance = np.linalg.norm(relative, axis=1)
    distance[~vertices] = np.inf
    seed = int(np.argmin(distance))
    if distance[seed] > radius:
        raise OpError("no base-surface vertex within max_distance")
    anchor = co[seed] @ linear.T + origin
    if np.any(np.abs(anchor) > 10_000):
        raise OpError("seed position falls outside the expected_seed_world coordinate range")
    return {"name": o.name, "backend": "CPU", "seed_vertex": seed,
            "seed_world_nm": [round(float(x) * NM_PER_METER) for x in anchor],
            "distance_nm": round(float(distance[seed]) * NM_PER_METER)}


def _patch_distances(me, co, linear, seed, radius):
    # Straight-line distance is a lower bound on every path along edges.
    nearby = np.linalg.norm((co - co[seed]) @ linear.T, axis=1) < radius
    edges = _neighbors(me)
    if np.any(edges < 0) or np.any(edges >= len(co)):
        raise OpError("base surface contains invalid edges")
    surface = _surface_members(me.loops, "edge_index", len(edges))
    edges = edges[surface & nearby[edges[:, 0]] & nearby[edges[:, 1]]]
    if len(edges) > MAX_PATCH_EDGES:
        raise OpError("patch exceeds the edge budget; use a smaller radius")
    # ponytail: build a graph for candidate edges only; cache topology if repeated
    # edits on dense meshes need it and geometry invalidation is available.
    graph = defaultdict(list)
    lengths = np.linalg.norm((co[edges[:, 1]] - co[edges[:, 0]]) @ linear.T, axis=1)
    for (a, b), length in zip(edges.tolist(), lengths.tolist()):
        graph[a].append((b, length))
        graph[b].append((a, length))

    distances = {seed: 0.0}
    frontier = [(0.0, seed)]
    while frontier:
        distance, vertex = heapq.heappop(frontier)
        if distance != distances[vertex]:
            continue
        for other, length in graph.get(vertex, ()):
            candidate = distance + length
            if candidate < distances.get(other, radius):
                distances[other] = candidate
                heapq.heappush(frontier, (candidate, other))
    return distances


def op_sculpt_micro_edit(args):
    expected = _vec(args, "expected_seed_world", None)
    tolerance = _num(args, "seed_tolerance", None, 0.000000001, 1)
    radius = _num(args, "radius", None, 0.000001, 10)
    offset = _vec(args, "offset", None, -1, 1)
    dry_run = args.get("dry_run", False)
    if not isinstance(dry_run, bool):
        raise OpError("dry_run must be a boolean")
    o, co, linear, origin = _micro_mesh(args, editing=True)
    me = o.data
    seed = _int(args, "seed_vertex", None, 0, len(co) - 1)
    if not _surface_members(me.loops, "vertex_index", len(co))[seed]:
        raise OpError("seed vertex must belong to a face")
    if np.linalg.norm(co[seed] @ linear.T + (origin - expected)) > tolerance:
        raise OpError("seed position is stale; run sculpt_probe again")
    try:
        local_offset = np.linalg.solve(linear, offset)
    except np.linalg.LinAlgError as e:
        raise OpError("world transform is singular") from e
    if not np.isfinite(local_offset).all():
        raise OpError("world transform cannot represent the requested offset")

    distances = _patch_distances(me, co, linear, seed, radius)
    selected = np.fromiter(distances.keys(), dtype=np.int64)
    weights = _falloff(np.fromiter(distances.values(), dtype=np.float64) / radius, "smooth")
    original = co[selected]
    with np.errstate(over="ignore", invalid="ignore"):
        stored = (original + weights[:, None] * local_offset).astype(np.float32)
    if not np.isfinite(stored).all():
        raise OpError("offset cannot be stored as finite mesh coordinates")
    world_delta = (stored - original) @ linear.T
    desired = weights[:, None] * offset
    displacement = np.linalg.norm(world_delta, axis=1)
    # Keep rounding at Blender's storage precision from causing large off-axis moves.
    error = np.linalg.norm(world_delta - desired, axis=1)
    if np.any(error > max(1e-9, float(np.linalg.norm(offset)) * 0.01)):
        raise OpError("mesh coordinate precision cannot represent the requested offset")
    moved = np.any(stored != original, axis=1)
    if np.any(moved) and not dry_run:
        edits = list(zip(selected[moved].tolist(), stored[moved].tolist(), original[moved].tolist()))
        try:
            for index, position, _ in edits:
                me.vertices[index].co = position
            me.update()
        except Exception:
            for index, _, position in edits:
                me.vertices[index].co = position
            me.update()
            raise
    return {"name": o.name, "backend": "CPU", "dry_run": dry_run,
            "vertex_moves": int(np.count_nonzero(moved)),
            "max_displacement_nm": round(float(displacement.max()) * NM_PER_METER)}


def op_sculpt_detail(args):
    o = _mesh(_name(args))
    kind = _choice(args, "texture", "clouds", TEXTURES)
    strength = _num(args, "strength", 0.05, -10, 10)
    scale = _num(args, "scale", 0.25, 0.001, 100)
    apply = bool(args.get("apply", True))
    tex = bpy.data.textures.new(f"{o.name}_{kind}", kind.upper())
    if hasattr(tex, "noise_scale"):
        tex.noise_scale = scale
    m = o.modifiers.new(f"Detail_{kind}", "DISPLACE")
    m.texture = tex
    m.strength = strength
    m.mid_level = 0.5
    m.texture_coords = "LOCAL"
    if apply:
        _select_only([o])
        bpy.ops.object.modifier_apply(modifier=m.name)
    return {"name": o.name, "texture": kind, "applied": apply}


def op_sculpt_lowpoly(args):
    src = _mesh(_name(args))
    into = _name(args, "into")
    if into in bpy.data.objects:
        raise OpError(f"an object named {into!r} already exists")
    target = _int(args, "triangles", 5000, 12, 1_000_000)
    deps = bpy.context.evaluated_depsgraph_get()
    data = bpy.data.meshes.new_from_object(src.evaluated_get(deps))  # modifiers baked in
    data.name = into
    data.calc_loop_triangles()
    tris = len(data.loop_triangles)
    low = bpy.data.objects.new(into, data)
    low.matrix_world = src.matrix_world
    _scene().collection.objects.link(low)
    _select_only([low])
    if tris > target:
        dm = low.modifiers.new("Decimate", "DECIMATE")
        dm.ratio = max(0.0001, target / tris)
        bpy.ops.object.modifier_apply(modifier=dm.name)
    # UVs carried through remesh and decimate are distorted; bake_normals
    # makes a clean unwrap for a mesh without UVs.
    while low.data.uv_layers:
        low.data.uv_layers.remove(low.data.uv_layers[0])
    low.data.calc_loop_triangles()
    return {"name": low.name, "source_triangles": tris, "triangles": len(low.data.loop_triangles),
            "uvs": "none (bake_normals will unwrap)"}


def op_bake_normals(args):
    high = _mesh(_name(args, "high"))
    low = _mesh(_name(args, "low"))
    if high == low:
        raise OpError("high and low must be different objects")
    out = _path(args, "output", (".png",))
    size = _int(args, "size", 1024, 64, 4096)
    if size & (size - 1):
        raise OpError("size must be a power of two (64..4096)")
    extrusion = _num(args, "cage_extrusion", 0.02, 0, 10)
    _cycles_preferences()
    scene = _scene()
    # UVs for the low-poly mesh
    _select_only([low])
    if not low.data.uv_layers:
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.uv.smart_project(angle_limit=math.radians(66), island_margin=0.02)
        bpy.ops.object.mode_set(mode="OBJECT")
    img = bpy.data.images.new(f"{low.name}_normal", size, size, alpha=False, float_buffer=False)
    img.colorspace_settings.name = "Non-Color"
    mat = low.active_material
    if mat is None:
        mat = bpy.data.materials.new(f"{low.name}_mat")
        low.data.materials.append(mat)
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf is None:
        bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = img
    nt.nodes.active = tex
    # bake: selected (high) to active (low)
    prev_engine = scene.render.engine
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 1
    bpy.ops.object.select_all(action="DESELECT")
    high.select_set(True)
    low.select_set(True)
    bpy.context.view_layer.objects.active = low
    try:
        bpy.ops.object.bake(type="NORMAL", use_selected_to_active=True, cage_extrusion=extrusion,
                            normal_space="TANGENT", margin=4)
    except Exception as e:
        nt.nodes.remove(tex)
        bpy.data.images.remove(img)
        raise OpError(f"bake failed: {str(e).splitlines()[0]}")
    finally:
        scene.render.engine = prev_engine
    img.filepath_raw = out
    img.file_format = "PNG"
    img.save()
    nm = nt.nodes.new("ShaderNodeNormalMap")
    nt.links.new(tex.outputs["Color"], nm.inputs["Color"])
    nt.links.new(nm.outputs["Normal"], bsdf.inputs["Normal"])
    return {"output": out, "size": size, "low": low.name, "high": high.name, "material": mat.name}


OPS = {
    "sculpt_prepare": op_sculpt_prepare,
    "sculpt_stroke": op_sculpt_stroke,
    "sculpt_probe": op_sculpt_probe,
    "sculpt_micro_edit": op_sculpt_micro_edit,
    "sculpt_detail": op_sculpt_detail,
    "sculpt_lowpoly": op_sculpt_lowpoly,
    "bake_normals": op_bake_normals,
}
