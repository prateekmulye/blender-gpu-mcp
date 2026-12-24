"""Destruction: break solids into pieces, bond the pieces so they hold a real
load and snap above it, crumble, hit or blast them, simulate, and throw debris
and dust where the simulation says something hit or tore.

A fracture group is a collection of pieces with a JSON note in
collection["bgmcp_destruct"]. Same rules as ops.py: bounded arguments,
everything checked before the scene changes, no eval/exec.
"""

import json
import math
import time

import bmesh
import bpy
import mathutils
import numpy as np
from mathutils.bvhtree import BVHTree

from . import fracture_math as fm
from . import ops
from .ops import OpError, _choice, _int, _name, _num, _obj, _scene, _vec
from .ops_anim import _channelbag
from .ops_vfx import _frames, _mesh, _names

NOTE = "bgmcp_destruct"
MAX_PIECES = 2000
MAX_SOURCE_VERTS = 200_000
MAX_BONDS = 12000
MAX_EVENTS = 1500
PATTERNS = ("chunks", "impact", "glass", "splinters", "bricks")
AXES = {"x": 0, "y": 1, "z": 2}
SIDES = ("x", "-x", "y", "-y", "z", "-z")
# density kg/m3, bond strength kPa, friction, bounce. Strengths sit below the real tensile values:
# rigid pieces cannot flex, so a blow spreads further through them than through the real thing.
MATERIALS = {
    "concrete": (2400, 600, 0.7, 0.05),
    "brick": (1900, 150, 0.7, 0.05),
    "plaster": (900, 60, 0.6, 0.02),
    "stone": (2700, 1200, 0.65, 0.05),
    "glass": (2500, 1500, 0.35, 0.1),
    "wood": (650, 1500, 0.5, 0.15),
    "ice": (917, 250, 0.05, 0.05),
    "dirt": (1500, 5, 0.8, 0.0),
}


# ------------------------------------------------------------- groups

def _note(col):
    return json.loads(col[NOTE])


def _write(col, note):
    col[NOTE] = json.dumps(note, separators=(",", ":"))


def _group(args, key="group"):
    n = _name(args, key)
    col = bpy.data.collections.get(n)
    if col is None or NOTE not in col:
        have = [c.name for c in bpy.data.collections if NOTE in c]
        raise OpError(f"no fracture group named {n!r} (fracture first); groups: {', '.join(have) or 'none'}")
    return col


def _pieces(col):
    return [o for o in col.objects if o.get("bgmcp_piece")]


def _bonds(col):
    return [e for c in col.children if c.get("bgmcp_bonds") for e in c.objects if e.rigid_body_constraint]


def _free(objs):
    """Delete bodies or joints. Going around the operator leaves them in the physics
    world, and Blender crashes on the next frame."""
    names = [o.name for o in objs]
    here = [o for o in objs if o.name in _scene().objects]
    if here:
        with bpy.context.temp_override(scene=_scene(), selected_objects=here):
            bpy.ops.object.delete(confirm=False)
    for n in names:  # never linked to the scene
        o = bpy.data.objects.get(n)
        if o is not None:
            bpy.data.objects.remove(o, do_unlink=True)


def _drop_objects(objs):
    """Delete objects with the meshes and actions only they used."""
    left = {}
    for o in objs:
        left[o.data if o.type == "MESH" else None] = left[o.get("bgmcp_proxy")] = bpy.data.meshes
        left[o.animation_data.action if o.animation_data else None] = bpy.data.actions
    left.pop(None, None)
    _free(objs)
    for x, kind in left.items():
        if x.users == 0:
            kind.remove(x)


def _drop_bonds(col):
    bonds = [c for c in col.children if c.get("bgmcp_bonds")]
    objs = [e for c in bonds for e in c.objects]
    _free(objs)
    for c in bonds:
        bpy.data.collections.remove(c)
    return len(objs)


def _drop_group(col):
    note = _note(col)
    _drop_bonds(col)
    _drop_objects(list(col.objects))
    bpy.data.collections.remove(col)
    src = bpy.data.objects.get(note["source"])
    if src is not None:
        _clear_keys(src, ("hide_viewport", "hide_render"))
        src.hide_viewport = src.hide_render = False
    return note


def _world():
    sc = _scene()
    if sc.rigidbody_world is None:
        with bpy.context.temp_override(scene=sc):
            bpy.ops.rigidbody.world_add()
    rbw = sc.rigidbody_world
    if rbw.collection is None:
        rbw.collection = bpy.data.collections.new("RigidBodyWorld")
    if rbw.constraints is None:
        rbw.constraints = bpy.data.collections.new("RigidBodyConstraints")
    return rbw


def _add_body(o, kind, mass, friction, bounce, shape="CONVEX_HULL"):
    rbw = _world()
    if o.name not in rbw.collection.objects:
        rbw.collection.objects.link(o)
    rb = o.rigid_body
    rb.type, rb.mass, rb.friction, rb.restitution = kind, max(0.001, mass), friction, bounce
    rb.collision_shape = shape
    rb.use_margin, rb.collision_margin = True, 0.0
    rb.linear_damping, rb.angular_damping = 0.02, 0.05
    return rb


def _clear_keys(o, paths):
    cb = _channelbag(o)
    if cb is not None:
        for fc in [fc for fc in cb.fcurves if fc.data_path in paths]:
            cb.fcurves.remove(fc)


def _key(o, path, pairs, interp="CONSTANT"):
    """Replace a property's keys with (frame, value) pairs."""
    _clear_keys(o, (path,))
    owner, attr = (o.rigid_body, path.split(".")[1]) if path.startswith("rigid_body.") else (o, path)
    for f, v in pairs:
        setattr(owner, attr, v)
        o.keyframe_insert(path, frame=f)
    for fc in _channelbag(o).fcurves:
        if fc.data_path == path:
            for k in fc.keyframe_points:
                k.interpolation = interp


# ------------------------------------------------------------- fracture

def _arrays(me):
    co = np.empty(len(me.vertices) * 3, dtype=np.float32)
    me.vertices.foreach_get("co", co)
    me.calc_loop_triangles()
    tri = np.empty(len(me.loop_triangles) * 3, dtype=np.int32)
    me.loop_triangles.foreach_get("vertices", tri)
    return co.reshape(-1, 3).astype(float), tri.reshape(-1, 3)


def _solid_source(o, thickness):
    """The object's evaluated mesh in world space, checked to be a closed solid."""
    dg = bpy.context.evaluated_depsgraph_get()
    ev = o.evaluated_get(dg)
    if len(ev.data.vertices) > MAX_SOURCE_VERTS:
        raise OpError(f"{o.name} has over {MAX_SOURCE_VERTS} vertices after modifiers; fracture a lighter copy")
    me = bpy.data.meshes.new_from_object(ev, preserve_all_data_layers=True, depsgraph=dg)
    try:
        me.transform(o.matrix_world)
        bm = bmesh.new()
        try:
            bm.from_mesh(me)
            rest = o.matrix_world.inverted_safe()
            layer = bm.verts.layers.float_vector.new("rest_position")
            if thickness:
                bmesh.ops.solidify(bm, geom=list(bm.faces), thickness=thickness)
            open_edges = sum(1 for e in bm.edges if not e.is_manifold)
            if not len(bm.faces) or open_edges:
                hint = "" if thickness else ", or pass thickness for an open sheet"
                raise OpError(f"{o.name} is not a closed solid ({open_edges} open or shared edges): close its holes first{hint}")
            if any(not e.is_contiguous for e in bm.edges):
                bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
            if bm.calc_volume(signed=True) < 0:
                bmesh.ops.reverse_faces(bm, faces=list(bm.faces))
            for v in bm.verts:
                v[layer] = rest @ v.co
            if bm.calc_volume(signed=True) < 1e-12:
                raise OpError(f"{o.name} encloses no volume")
            bm.to_mesh(me)
        finally:
            bm.free()
    except BaseException:
        bpy.data.meshes.remove(me)
        raise
    me = _one_solid(me, o.name)
    return me, fm.solid(*_arrays(me))[0]


def _crosses_itself(me):
    """Do faces that share no corner cut or cover each other?"""
    co, tri = _arrays(me)
    tree = BVHTree.FromPolygons([tuple(c) for c in co], [tuple(map(int, t)) for t in tri])
    pairs = np.array(tree.overlap(tree), dtype=np.int64).reshape(-1, 2)
    pairs = pairs[pairs[:, 0] < pairs[:, 1]]
    a, b = tri[pairs[:, 0]], tri[pairs[:, 1]]
    return bool((~(a[:, :, None] == b[:, None, :]).any(axis=(1, 2))).any()) if len(pairs) else False


def _one_solid(me, label):
    """Merge parts that pass through each other (joined objects, for example) into one skin."""
    if not _crosses_itself(me):
        return me
    co, _t = _arrays(me)
    lo, hi = co.min(axis=0), co.max(axis=0)
    pad = float(max(hi - lo)) + 1.0
    verts, polys, _tags = fm.polygons(fm.box_cell(lo - pad, hi + pad))
    around = bpy.data.meshes.new("bgmcp around")
    around.from_pydata(verts, [], polys)
    if me.materials:
        around.materials.append(me.materials[0])
    cutter = _Cutter(around)
    try:
        m = cutter.cell.modifiers[0]
        m.solver, m.use_self = "EXACT", True
        out = cutter.cut(me)
        cutter.cell.data = cutter.empty
    finally:
        cutter.close()
        bpy.data.meshes.remove(around)
    bpy.data.meshes.remove(me)
    bm = bmesh.new()
    bm.from_mesh(out)
    closed = len(bm.faces) and all(e.is_manifold for e in bm.edges)
    bm.free()
    if not closed or _crosses_itself(out):
        bpy.data.meshes.remove(out)
        raise OpError(f"{label} passes through itself and could not be merged into one solid; a sculpt remesh fixes that")
    return out


def _pool(co, tri, rng, want):
    """Random points inside a closed mesh (ray parity along a skew direction)."""
    tree = BVHTree.FromPolygons([tuple(c) for c in co], [tuple(map(int, t)) for t in tri])
    lo, hi = co.min(axis=0), co.max(axis=0)
    ray = mathutils.Vector((0.3713, 0.2291, 0.8998)).normalized()
    found = []
    for _ in range(40):
        for p in rng.uniform(lo, hi, (max(64, want), 3)):
            n, q = 0, mathutils.Vector(p)
            while n < 64:
                hit = tree.ray_cast(q, ray)
                if hit[0] is None:
                    break
                n += 1
                q = hit[0] + ray * 1e-5
            if n % 2:
                found.append(p)
                if len(found) >= want:
                    return np.array(found)
    if len(found) < 4:  # thinner than the sampling: points on the surface do
        P, _n, _a = fm.samples(co, tri, float(max(hi - lo)) / 40)
        return P
    return np.array(found)


def _mesh_from(name, verts, polys, mat, uvname):
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], polys)
    me.materials.append(mat)
    a = me.attributes.new("bgmcp_inner", "INT", "FACE")
    a.data.foreach_set("value", [1] * len(polys))
    if uvname:  # 1 UV unit per meter, projected along each face's main axis
        uv = me.uv_layers.new(name=uvname)
        flat = []
        for p in me.polygons:
            k = max(range(3), key=lambda i: abs(p.normal[i]))
            u, v = [i for i in range(3) if i != k]
            for vi in p.vertices:
                flat += (verts[vi][u], verts[vi][v])
        uv.data.foreach_set("uv", flat)
    return me


class _Cutter:
    """Intersects a solid with many cells inside a private scene, so the user's
    scene is never re-evaluated while pieces are made."""

    def __init__(self, solid):
        self.scene = bpy.data.scenes.new("bgmcp fracture")
        self.solid = bpy.data.objects.new("bgmcp solid", solid)
        self.empty = bpy.data.meshes.new("bgmcp cell")
        self.cell = bpy.data.objects.new("bgmcp cell", self.empty)
        for o in (self.solid, self.cell):
            self.scene.collection.objects.link(o)
        m = self.cell.modifiers.new("cut", "BOOLEAN")
        m.operation, m.object, m.material_mode = "INTERSECT", self.solid, "TRANSFER"
        kinds = {i.identifier for i in m.bl_rna.properties["solver"].enum_items}
        m.solver = "MANIFOLD" if "MANIFOLD" in kinds else "EXACT"

    def cut(self, me):
        self.cell.data = me
        vl = self.scene.view_layers[0]
        vl.update()
        return bpy.data.meshes.new_from_object(self.cell.evaluated_get(vl.depsgraph), preserve_all_data_layers=True, depsgraph=vl.depsgraph)

    def close(self):
        bpy.data.objects.remove(self.cell)
        bpy.data.objects.remove(self.solid)
        bpy.data.meshes.remove(self.empty)
        bpy.data.scenes.remove(self.scene)


def _islands(me):
    """Split a mesh into its separate solids. A cavity (negative volume) stays with the solid around it."""
    bm = bmesh.new()
    bm.from_mesh(me)
    seen, parts = set(), []
    for f in bm.faces:
        if f in seen:
            continue
        stack, part = [f], []
        seen.add(f)
        while stack:
            x = stack.pop()
            part.append(x)
            for e in x.edges:
                for y in e.link_faces:
                    if y not in seen:
                        seen.add(y)
                        stack.append(y)
        parts.append(part)
    if len(parts) <= 1:
        bm.free()
        return [me]
    info = []
    for part in parts:
        vol = 0.0
        vs = {v for f in part for v in f.verts}
        for f in part:
            a = f.verts[0].co
            for i in range(1, len(f.verts) - 1):
                vol += a.dot(f.verts[i].co.cross(f.verts[i + 1].co)) / 6
        lo = [min(v.co[k] for v in vs) for k in range(3)]
        hi = [max(v.co[k] for v in vs) for k in range(3)]
        info.append([vol, lo, hi, [f.index for f in part]])
    bm.free()
    solids = [i for i in info if i[0] > 0]
    for hole in (i for i in info if i[0] <= 0):
        around = [s for s in solids if all(s[1][k] <= hole[1][k] and s[2][k] >= hole[2][k] for k in range(3))]
        if around:
            min(around, key=lambda s: s[0])[3].extend(hole[3])
    if len(solids) <= 1:
        return [me]
    out = []
    for s in solids:
        keep = set(s[3])
        c = me.copy()
        b = bmesh.new()
        b.from_mesh(c)
        b.faces.ensure_lookup_table()
        bmesh.ops.delete(b, geom=[f for f in b.faces if f.index not in keep], context="FACES")
        b.to_mesh(c)
        b.free()
        out.append(c)
    bpy.data.meshes.remove(me)
    return out


def _hull(me, name):
    """Convex outline of a mesh: the shape the physics engine collides with."""
    bm = bmesh.new()
    for v in me.vertices:
        bm.verts.new(v.co)
    r = bmesh.ops.convex_hull(bm, input=list(bm.verts), use_existing_faces=False)
    bmesh.ops.delete(bm, geom=list({g for g in r["geom_interior"] + r["geom_unused"] if isinstance(g, bmesh.types.BMVert)}), context="VERTS")
    if len(bm.verts) > 64:
        bmesh.ops.dissolve_limit(bm, angle_limit=math.radians(4), verts=list(bm.verts), edges=list(bm.edges))
    out = bpy.data.meshes.new(name)
    bm.to_mesh(out)
    bm.free()
    return out


def _warp(size, amount, seed):
    """A continuous push applied to every cut face, the same from both sides."""
    amp = amount * size * 0.22
    f1, f2 = 1.7 / size, 5.1 / size
    off = mathutils.Vector((seed % 97 * 1.37, seed % 89 * 2.11, seed % 83 * 0.73))
    one = mathutils.noise.noise  # noise_vector starts differently in every session, this does not
    sides = [mathutils.Vector(o) for o in ((9.3, -1.5, -7.9), (0.0, 0.0, 0.0), (6.3, 11.2, 3.4))]

    def noise(p):
        return mathutils.Vector([one(p + o) for o in sides])

    def warp(v):
        p = mathutils.Vector(v)
        return tuple(p + noise(p * f1 + off) * amp + noise(p * f2 + off) * (amp * 0.35))
    return warp


def _pair(parts, plain):
    """Each rough part with the smooth part it came from. A rough cut can also shave off crumbs, which have none."""
    size = {me: fm.solid(*_arrays(me)) for me in (*parts, *plain)}
    left, out = list(plain), []
    for me in sorted(parts, key=lambda m: -size[m][0]):
        v, c = size[me]
        near = [q for q in left if 0.5 < size[q][0] / max(v, 1e-18) < 2]
        best = min(near, key=lambda q: math.dist(size[q][1], c), default=None)
        if best is not None:
            left.remove(best)
        out.append((me, best))
    return out


def _cut_up(solid, plan, rng, label):
    """[(mesh in world space, proxy hull)] for a solid mesh and a pattern plan."""
    co, tri = _arrays(solid)
    lo, hi = co.min(axis=0), co.max(axis=0)
    ext = hi - lo
    n, pattern = plan["pieces"], plan["pattern"]
    stretch = np.ones(3)
    if pattern == "splinters":
        stretch[plan["grain"]] = 1 / plan["grain_ratio"]
    pad = float(max(ext)) * 0.15 + 0.01
    if pattern == "bricks":
        along = 0 if ext[0] >= ext[1] else 1
        cells = fm.bricks(lo, hi, along, *plan["brick"])
        size = min(plan["brick"])
    else:
        if pattern == "glass":
            thin = int(np.argmin(ext))
            u = [k for k in range(3) if k != thin]
            hits = plan["at"] or [list((lo + hi) / 2)]
            reach = [max(math.hypot(*(c[k] - h[k] for k in u)) for c in (lo, hi, [lo[0], hi[1], lo[2]], [hi[0], lo[1], hi[2]], [lo[0], lo[1], hi[2]], [hi[0], hi[1], lo[2]])) for h in hits]
            seeds = np.concatenate([fm.spokes(max(8, n // len(hits)), h, thin, r, rng) for h, r in zip(hits, reach)])
            seeds[:, thin] = (lo[thin] + hi[thin]) / 2
            seeds = seeds[np.all((seeds >= lo - 0.02 * ext) & (seeds <= hi + 0.02 * ext), axis=1)]
            if len(seeds) < 2:
                raise OpError("the glass pattern found no room for cracks; give at on the pane")
        else:
            pool = _pool(co, tri, rng, max(400, n * 12)) * stretch
            if pattern == "impact":
                hits = [np.array(h) * stretch for h in (plan["at"] or [list((lo + hi) / 2)])]
                seeds = fm.toward(pool, n, hits, plan["focus"] or float(np.linalg.norm(ext)) * 0.12, rng)
            else:
                seeds = fm.spread(pool, n, rng)
        slo, shi = lo * stretch - pad, hi * stretch + pad
        cells = fm.voronoi(seeds, slo, shi)
        vol = float(np.prod(np.maximum(ext * stretch, 1e-6)))
        size = min((vol / max(1, len(seeds))) ** (1 / 3), float(np.median(ext * stretch)))
        if pattern == "glass":
            size = min(size, float(min(ext)) * 2)
    rough = plan["roughness"]
    warp = _warp(size, rough, plan["seed"]) if rough else None
    levels = 0 if not rough else (3 if len(cells) <= 80 else 2)
    uvname = solid.uv_layers.active.name if solid.uv_layers.active else None
    back = 1 / stretch
    cutter, made = _Cutter(solid), []
    try:
        for i, cell in enumerate(cells):
            if not cell:
                continue
            versions = []
            for w in ((warp, None) if rough else (None,)):
                if w is not None:
                    verts, polys, _tags = fm.tessellate(cell, levels, w)
                else:
                    verts, polys, _tags = fm.polygons(cell)
                verts = [tuple(float(x) for x in np.multiply(v, back)) for v in verts] if pattern == "splinters" else verts
                cm = _mesh_from("bgmcp cell", verts, polys, plan["inner"], uvname)
                try:
                    r = cutter.cut(cm)
                finally:
                    cutter.cell.data = cutter.empty
                    bpy.data.meshes.remove(cm)
                if len(r.polygons) < 4:
                    bpy.data.meshes.remove(r)
                    versions.append([])
                else:
                    versions.append(_islands(r))
            parts = versions[0]
            plain = versions[1] if rough else []
            for me, smooth in _pair(parts, plain) if rough else [(me, me) for me in parts]:
                hull = _hull(smooth or me, f"{label} hull")
                if smooth is None:  # a rough outline bulges into its neighbours: pull it in, or they push each other apart
                    _v, c = fm.solid(*_arrays(me))
                    hull.transform(mathutils.Matrix.Translation(c) @ mathutils.Matrix.Scale(0.85, 4) @ mathutils.Matrix.Translation([-x for x in c]))
                made.append((me, hull))
            for me in plain:
                bpy.data.meshes.remove(me)
            if i % 50 == 49:
                ops.progress(f"cut {i + 1} of {len(cells)} pieces")
    except BaseException:
        for pair in made:
            for me in pair:
                bpy.data.meshes.remove(me)
        raise
    finally:
        cutter.close()
    return made


def _make_pieces(col, solid, total, plan, rng, label, start):
    made = _cut_up(solid, plan, rng, label)
    vols = []
    for me, _h in made:
        vols.append(fm.solid(*_arrays(me)))
    # Crumbs too thin for the physics engine are left out, and counted against the volume check.
    keep = [i for i, (v, _c) in enumerate(vols) if v > total * 1e-7]
    got = sum(vols[i][0] for i in keep)
    err = abs(got - total) / total
    if err > 0.01 or len(keep) < 2:
        for pair in made:
            for me in pair:
                bpy.data.meshes.remove(me)
        if len(keep) < 2:
            raise OpError("the pattern left fewer than two pieces; ask for more pieces or move at")
        raise OpError(f"the pieces add up to {got / total:.1%} of the solid, so the cut is not clean; "
                      "a sculpt remesh of the object usually fixes that")
    out = []
    for i, (me, hull) in enumerate(made):
        if i not in keep:
            bpy.data.meshes.remove(me)
            bpy.data.meshes.remove(hull)
            continue
        vol, com = vols[i]
        shift = mathutils.Matrix.Translation(-mathutils.Vector(com))
        me.transform(shift)
        hull.transform(shift)
        name = f"{label[:52]}.{start + len(out):04d}"
        me.name = name
        o = bpy.data.objects.new(name, me)
        o.location = com
        o["bgmcp_piece"] = True
        o["bgmcp_volume"] = float(vol)
        o["bgmcp_proxy"] = hull
        col.objects.link(o)
        density, _s, friction, bounce = MATERIALS[plan["material"]]
        _add_body(o, "ACTIVE", vol * plan["density"], friction, bounce)
        out.append(o)
    return out, err


def _pattern_plan(args, o):
    pattern = _choice(args, "pattern", "chunks", PATTERNS)
    material = _choice(args, "material", "concrete", tuple(MATERIALS))
    at = args.get("at", [])
    if not isinstance(at, list) or len(at) > 16:
        raise OpError("at must list up to 16 points")
    plan = {"pattern": pattern, "material": material, "pieces": _int(args, "pieces", 60, 2, MAX_PIECES),
            "at": [_vec({"at": p}, "at", None) for p in at],
            "focus": _num(args, "focus", 1, 0.001, 1000) if "focus" in args else None,
            "roughness": _num(args, "roughness", 0.0 if pattern in ("glass", "bricks") else 0.4, 0, 1),
            "grain": AXES[_choice(args, "grain", "z", tuple(AXES))], "grain_ratio": _num(args, "grain_ratio", 8, 1, 50),
            "brick": _vec(args, "brick_size", [0.22, 0.075], 0.005, 100, n=2),
            "density": _num(args, "density", MATERIALS[material][0], 0.1, 30000), "seed": _int(args, "seed", 0, 0, 2**31 - 1)}
    if at and pattern not in ("impact", "glass"):
        raise OpError(f"at only steers the impact and glass patterns, not {pattern}")
    inner = None
    if "inner_material" in args:
        n = _name(args, "inner_material")
        inner = bpy.data.materials.get(n)
        if inner is None:
            raise OpError(f"no material named {n!r}")
    color = _vec(args, "inner_color", None, 0, 1) if "inner_color" in args else None
    if inner and color:
        raise OpError("give inner_material or inner_color, not both")
    plan["inner"], plan["inner_color"] = inner, color
    return plan


def _flat_material(name, color, rough=0.9):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    m.diffuse_color = (*color, 1)
    b = next((n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if b:
        b.inputs["Base Color"].default_value = (*color, 1)
        b.inputs["Roughness"].default_value = rough
    return m


def _materials(o, plan, group):
    if not [s for s in o.material_slots if s.material]:
        surf = _flat_material(f"{group} surface"[:63], (0.6, 0.6, 0.6))
        solid_mats = [surf]
    else:
        solid_mats = None
    if plan["inner"] is None:
        if plan["inner_color"]:
            plan["inner"] = _flat_material(f"{group} inside"[:63], plan["inner_color"])
        else:
            plan["inner"] = solid_mats[0] if solid_mats else next(s.material for s in o.material_slots if s.material)
    return solid_mats


def _size_report(objs):
    v = sorted(o["bgmcp_volume"] for o in objs)
    side = [x ** (1 / 3) for x in v]
    return {"smallest_m": round(side[0], 4), "median_m": round(side[len(side) // 2], 4), "largest_m": round(side[-1], 4)}


def op_fracture(args):
    if args.get("remove"):
        col = _group(args)
        note = _drop_group(col)
        return {"removed": args["group"], "restored": note["source"] if note["source"] in bpy.data.objects else None}
    if "refine_at" in args:
        return _refine(args)
    o = _mesh(_name(args, "object"))
    if o.get("bgmcp_piece"):
        raise OpError(f"{o.name} is already a piece; to break pieces further use group with refine_at")
    if o.mode != "OBJECT":
        raise OpError(f"{o.name} must be in object mode")
    if any(abs(x) < 1e-9 for x in o.matrix_world.to_scale()):
        raise OpError(f"{o.name} is scaled flat")
    group = _name(args, "group", required=False) or f"{o.name} pieces"[:63]
    old = bpy.data.collections.get(group)
    if old is not None and not (args.get("replace") and NOTE in old):
        raise OpError(f"a collection named {group!r} exists" + ("; pass replace to fracture again" if NOTE in old else ""))
    if old is not None and _note(old)["source"] != o.name:
        raise OpError(f"{group!r} was made from {_note(old)['source']!r}; use another group name")
    plan = _pattern_plan(args, o)
    if plan["pattern"] == "bricks":
        d = [max(c[k] for c in o.bound_box) - min(c[k] for c in o.bound_box) for k in range(3)]
        w = [d[k] * abs(o.matrix_world.to_scale()[k]) for k in range(3)]
        guess = (max(w[0], w[1]) / plan["brick"][0] + 1) * (w[2] / plan["brick"][1] + 1)
        if guess > MAX_PIECES:
            raise OpError(f"about {int(guess)} bricks, more than {MAX_PIECES}: use a larger brick_size")
    thickness = _num(args, "thickness", 0, 0.0001, 100) if "thickness" in args else None
    was_hidden = o.hide_viewport
    o.hide_viewport = False  # a hidden source (fractured before) does not evaluate
    bpy.context.view_layer.update()
    t0 = time.monotonic()
    solid = col = None
    mats_before = set(bpy.data.materials)
    try:
        solid, total = _solid_source(o, thickness)
        extra = _materials(o, plan, group)
        if extra:
            solid.materials.clear()
            solid.materials.append(extra[0])
        rng = np.random.default_rng(plan["seed"])
        col = bpy.data.collections.new(group if old is None else "bgmcp new group")
        pieces, err = _make_pieces(col, solid, total, plan, rng, o.name, 0)
    except BaseException:
        if col is not None:
            bpy.data.collections.remove(col)
        for m in set(bpy.data.materials) - mats_before:
            bpy.data.materials.remove(m)
        o.hide_viewport = was_hidden
        raise
    finally:
        if solid is not None:
            bpy.data.meshes.remove(solid)
    if old is not None:
        _drop_group(old)
        col.name = group
        for i, p in enumerate(pieces):
            p.name = p.data.name = f"{o.name[:52]}.{i:04d}"
    _scene().collection.children.link(col)
    if o.rigid_body:
        for c in list(o.users_collection):
            if c == _scene().rigidbody_world.collection:
                c.objects.unlink(o)
    o.hide_viewport = o.hide_render = True
    _write(col, {"source": o.name, "material": plan["material"], "density": plan["density"], "pattern": plan["pattern"],
                 "volume": total, "inner": plan["inner"].name, "bond": None, "events": [], "colliders": [], "baked": None})
    return {"group": col.name, "pieces": len(pieces), "pattern": plan["pattern"], "piece_size": _size_report(pieces),
            "volume_error": round(err, 6), "mass_kg": round(sum(p.rigid_body.mass for p in pieces), 3),
            "original": f"{o.name} is hidden, not deleted", "seconds": round(time.monotonic() - t0, 2)}


def _refine(args):
    """Break the pieces near a point into smaller ones."""
    col = _group(args)
    if "object" in args:
        raise OpError("refine_at works on a group; leave object out")
    note = _note(col)
    if note["baked"]:
        raise OpError("this group is already keyed; fracture again with replace first")
    at = mathutils.Vector(_vec(args, "refine_at", None))
    radius = _num(args, "refine_radius", 0.5, 0.0001, 1000)
    a = dict(args)
    a.setdefault("pieces", 6)
    a.setdefault("material", note["material"])
    a.setdefault("density", note["density"])
    if "inner_color" not in a:
        a.setdefault("inner_material", note["inner"])
    if a.get("pattern", "chunks") not in ("chunks", "splinters"):
        raise OpError("refine_at takes the chunks or splinters pattern")
    plan = _pattern_plan(a, None)
    near = [p for p in _pieces(col) if (p.location - at).length <= radius]
    if not near:
        raise OpError("no pieces within refine_radius of refine_at")
    if len(_pieces(col)) + len(near) * plan["pieces"] > MAX_PIECES:
        raise OpError(f"{len(near)} pieces x {plan['pieces']} is over the limit of {MAX_PIECES}; shrink refine_radius or pieces")
    mats_before = set(bpy.data.materials)
    if plan["inner"] is None:
        plan["inner"] = _flat_material(f"{col.name} inside"[:63], plan["inner_color"])
    rng = np.random.default_rng(plan["seed"])
    tmp = bpy.data.collections.new("bgmcp refine")
    fresh = []
    label = near[0].name.rsplit(".", 1)[0]
    try:
        for i, p in enumerate(near):
            me = p.data.copy()
            me.transform(mathutils.Matrix.Translation(p.location))
            try:
                made, _e = _make_pieces(tmp, me, p["bgmcp_volume"], plan, rng, f"{p.name}r", 0)
            finally:
                bpy.data.meshes.remove(me)
            fresh += made
    except BaseException:
        _drop_objects(list(tmp.objects))
        bpy.data.collections.remove(tmp)
        for m in set(bpy.data.materials) - mats_before:
            bpy.data.materials.remove(m)
        raise
    unbonded = _drop_bonds(col)
    _drop_objects(near)
    for q in fresh:
        col.objects.link(q)
    bpy.data.collections.remove(tmp)
    start = 1 + max((int(p.name.rsplit(".", 1)[1]) for p in _pieces(col) if p.name.rsplit(".", 1)[-1].isdigit()), default=-1)
    for i, q in enumerate(fresh):
        q.name = q.data.name = f"{label[:52]}.{start + i:04d}"
    note["bond"] = None
    _write(col, note)
    out = {"group": col.name, "broken_further": len(near), "new_pieces": len(fresh), "pieces": len(_pieces(col)),
           "piece_size": _size_report(_pieces(col))}
    if unbonded:
        out["note"] = f"{unbonded} bonds were removed; run fracture_bond again"
    return out


# ------------------------------------------------------------- bonds

def _contacts(pieces, gap):
    """[(i, j, area m2, centre)] for pieces whose faces touch, measured on the geometry."""
    shapes, sizes = [], []
    for p in pieces:
        co, tri = _arrays(p.data)
        m = p.matrix_basis  # where it was built, even if the scene stands at a later frame
        co = co @ np.array(m.to_3x3()).T + np.array(m.translation)
        shapes.append((co, tri))
        sizes.append(p["bgmcp_volume"] ** (1 / 3) if "bgmcp_volume" in p else float(np.median(np.ptp(co, axis=0))))
    los = np.array([s[0].min(axis=0) for s in shapes])
    his = np.array([s[0].max(axis=0) for s in shapes])
    med = float(np.median(sizes))
    tol = gap if gap is not None else max(2e-5, med * 2e-3)
    trees = [BVHTree.FromPolygons([tuple(c) for c in co], [tuple(map(int, t)) for t in tri], epsilon=0.0) for co, tri in shapes]
    out = []
    for i, (co, tri) in enumerate(shapes):
        js = [j for j in np.nonzero(np.all((los <= his[i] + tol) & (his >= los[i] - tol), axis=1))[0] if j > i]
        if not js:
            continue
        P, N, A = fm.samples(co, tri, max(sizes[i] / 7, 1e-5))
        for j in js:
            s = np.nonzero(np.all((P >= los[j] - tol) & (P <= his[j] + tol), axis=1))[0]
            area, mid = 0.0, np.zeros(3)
            for k in s:
                loc, nor, _i, d = trees[j].find_nearest(P[k], tol * 1.01 + 1e-7)
                if loc is not None and nor[0] * N[k][0] + nor[1] * N[k][1] + nor[2] * N[k][2] < -0.7:
                    area += A[k]
                    mid += P[k] * A[k]
            if area > (med * 0.02) ** 2:
                out.append((i, int(j), float(area), mid / area))
        if i % 100 == 99:
            ops.progress(f"measured contacts of {i + 1} of {len(shapes)} pieces")
    return out


def _substep(sc):
    rbw = sc.rigidbody_world
    return rbw.time_scale / (sc.render.fps / sc.render.fps_base * rbw.substeps_per_frame)


def _set_thresholds(sc, bonds):
    """Blender's threshold is an impulse per physics step. Bonds store newtons, so it
    is worked out again whenever the frame rate or the substeps may have changed."""
    dt = _substep(sc)
    for e in bonds:
        e.rigid_body_constraint.breaking_threshold = e["bgmcp_newtons"] * dt


def op_fracture_bond(args):
    col = _group(args)
    note = _note(col)
    if note["baked"]:
        raise OpError("this group is already keyed; fracture again with replace first")
    if args.get("remove"):
        n = _drop_bonds(col)
        note["bond"] = None
        _write(col, note)
        return {"group": col.name, "bonds_removed": n}
    strength = _num(args, "strength_kpa", MATERIALS[note["material"]][1], 0.001, 1e7)
    vary = _num(args, "vary", 0.2, 0, 0.95)
    gap = _num(args, "gap", 0, 0, 1) if "gap" in args else None
    clusters = _int(args, "clusters", 0, 0, 500)
    boost = _num(args, "cluster_strength", 6, 1, 1000)
    sides = args.get("anchor", [])
    if not isinstance(sides, list) or any(s not in SIDES for s in sides):
        raise OpError(f"anchor must list sides from: {', '.join(SIDES)}")
    depth = _num(args, "anchor_depth", 0.01, 0, 1000)
    asleep = bool(args.get("asleep", bool(sides)))
    seed = _int(args, "seed", 0, 0, 2**31 - 1)
    pieces = _pieces(col)
    bpy.context.view_layer.update()
    found = _contacts(pieces, gap)
    if not found:
        raise OpError("no touching pieces found; raise gap if there is mortar or space between them")
    if len(found) > MAX_BONDS:
        raise OpError(f"{len(found)} contacts is over the limit of {MAX_BONDS} bonds; use fewer pieces")
    boxes = []
    for p in pieces:
        co = _arrays(p.data)[0] + np.array(p.location)
        boxes.append((co.min(axis=0), co.max(axis=0)))
    lo, hi = np.min([b[0] for b in boxes], axis=0), np.max([b[1] for b in boxes], axis=0)
    held = set()
    for s in sides:
        k = AXES[s[-1]]
        for i, (a, b) in enumerate(boxes):
            if (a[k] <= lo[k] + depth) if s[0] == "-" else (b[k] >= hi[k] - depth):
                held.add(i)
    rng = np.random.default_rng(seed)
    at = np.array([p.location for p in pieces])
    label = None
    if clusters >= 2:
        c = fm.spread(at, min(clusters, len(at)), rng)
        label = np.argmin(np.linalg.norm(at[:, None] - c[None], axis=2), axis=1)
    sc = _scene()
    rbw = _world()
    _drop_bonds(col)
    bc = bpy.data.collections.new(f"{col.name[:56]} bonds")
    bc["bgmcp_bonds"] = True
    col.children.link(bc)
    made = []
    for n, (i, j, area, mid) in enumerate(found):
        if i in held and j in held:
            continue  # both are fixed in place anyway
        e = bpy.data.objects.new(f"{col.name[:48]} bond {n:05d}", None)
        e.empty_display_size = 0.02
        e.location = mid
        bc.objects.link(e)
        rbw.constraints.objects.link(e)
        k = e.rigid_body_constraint
        k.type, k.object1, k.object2 = "FIXED", pieces[i], pieces[j]
        k.disable_collisions = True  # destruct_bake turns this off, with shapes that fit side by side
        k.use_breaking = True
        same = label is not None and label[i] == label[j]
        e["bgmcp_area"] = area
        e["bgmcp_newtons"] = strength * 1000 * area * (boost if same else 1) * (1 + vary * float(rng.uniform(-1, 1)))
        made.append((i, j, e))
    for i, p in enumerate(pieces):
        p.rigid_body.type = "PASSIVE" if i in held else "ACTIVE"
        p.rigid_body.use_deactivation = True
        p.rigid_body.use_start_deactivated = asleep and i not in held
    rbw.substeps_per_frame = max(rbw.substeps_per_frame, 20)
    rbw.solver_iterations = max(rbw.solver_iterations, 30)
    _set_thresholds(sc, [e for _i, _j, e in made])
    # Which pieces hang on to an anchor?
    reach, todo, links = set(held), list(held), {}
    for i, j, _e in made:
        links.setdefault(i, []).append(j)
        links.setdefault(j, []).append(i)
    while todo:
        for j in links.get(todo.pop(), []):
            if j not in reach:
                reach.add(j)
                todo.append(j)
    note["bond"] = {"strength_kpa": strength, "clusters": clusters, "anchored": len(held), "asleep": asleep}
    _write(col, note)
    newtons = sorted(e["bgmcp_newtons"] for _i, _j, e in made)
    out = {"group": col.name, "bonds": len(made), "contact_area_m2": round(sum(f[2] for f in found), 4), "strength_kpa": strength,
           "weakest_n": round(newtons[0], 2) if newtons else None, "median_n": round(newtons[len(newtons) // 2], 2) if newtons else None,
           "anchored": len(held), "asleep": asleep}
    if held and len(reach) < len(pieces):
        out["not_connected_to_an_anchor"] = len(pieces) - len(reach)
    return out


# ------------------------------------------------------------- crumble and strike

def _hold_until(p, start, frame):
    """Stay in place, then join the simulation at `frame`."""
    p.rigid_body.type = "ACTIVE"
    _key(p, "rigid_body.kinematic", [(min(start, frame - 1), True), (frame, False)])


def _wake(col):
    for p in _pieces(col):
        p.rigid_body.use_start_deactivated = False
    note = _note(col)
    if note["bond"]:
        note["bond"]["asleep"] = False
        _write(col, note)


def op_crumble(args):
    col = _group(args)
    if _note(col)["baked"]:
        raise OpError("this group is already keyed; fracture again with replace first")
    note = _note(col)
    kept = note.get("crumble", {})
    given = {k: v for k, v in args.items() if k != "group"}
    if "at" in given or "direction" in given:
        kept = {k: v for k, v in kept.items() if k not in ("at", "direction")}
    args = {**kept, **given}
    if ("at" in args) == ("direction" in args):
        raise OpError("give at (a point it spreads from) or direction (the way it travels), not both")
    at = mathutils.Vector(_vec(args, "at", None)) if "at" in args else None
    d = mathutils.Vector(_vec(args, "direction", None)) if "direction" in args else None
    if d is not None and d.length < 1e-6:
        raise OpError("direction must not be zero")
    sc = _scene()
    first = _int(args, "frame", sc.frame_start + 1, 1, 1048574)
    speed = _num(args, "speed", 1, 0.001, 1000)
    ragged = _num(args, "ragged", 0.3, 0, 1)
    share = _num(args, "share", 1, 0.01, 1)
    keep_bonds = bool(args.get("keep_bonds", False))
    rng = np.random.default_rng(_int(args, "seed", 0, 0, 2**31 - 1))
    pieces = _pieces(col)
    if at is not None:
        far = [(p.location - at).length for p in pieces]
    else:
        far = [p.location.dot(d.normalized()) for p in pieces]
    low = min(far)
    far = [x - low for x in far]
    med = float(np.median([p["bgmcp_volume"] ** (1 / 3) for p in pieces]))
    fps = sc.render.fps / sc.render.fps_base
    order = sorted(range(len(pieces)), key=lambda i: far[i])
    go = set(order[:max(1, int(round(share * len(pieces))))])
    _wake(col)
    dropped = 0
    if not keep_bonds:
        # A bond to a piece still held in place would carry its neighbour, so letting go removes it.
        going = {pieces[i] for i in go}
        loose = [e for e in _bonds(col) if going & {e.rigid_body_constraint.object1, e.rigid_body_constraint.object2}]
        _free(loose)
        dropped = len(loose)
    last = first
    for i, p in enumerate(pieces):
        if i in go:
            f = first + int(round(max(0.0, far[i] + ragged * med * 3 * float(rng.uniform(-1, 1))) / speed * fps))
            p["bgmcp_release"] = f
            _hold_until(p, sc.frame_start, f)
            last = max(last, f)
        else:
            _clear_keys(p, ("rigid_body.kinematic",))
            p.rigid_body.kinematic = False
            p.rigid_body.type = "PASSIVE"
    _write(col, {**note, "crumble": args})
    out = {"group": col.name, "crumbling": len(go), "staying": len(pieces) - len(go), "first_frame": first, "last_frame": last,
           "bonds_released": dropped}
    if set(kept) - set(given):
        out["kept"] = {k: v for k, v in kept.items() if k not in given}
    return out


def op_strike(args):
    kind = _choice(args, "kind", "projectile", ("projectile", "blast"))
    at = mathutils.Vector(_vec(args, "at", None))
    sc = _scene()
    frame = _int(args, "frame", sc.frame_start + 10, 1, 1048574)
    fps = sc.render.fps / sc.render.fps_base
    if kind == "blast":
        for k in ("object", "from", "mass", "name"):
            if k in args:
                raise OpError(f"a blast does not take {k}")
        col = _group(args)
        if _note(col)["baked"]:
            raise OpError("this group is already keyed; fracture again with replace first")
        speed = _num(args, "speed", 8, 0.01, 1000)
        radius = _num(args, "radius", 2, 0.001, 10000)
        spin = _num(args, "spin_deg", 200, 0, 5000)
        lift = _num(args, "lift", 0.2, 0, 5)
        if frame <= sc.frame_start:
            raise OpError(f"frame must be after the scene's first frame ({sc.frame_start})")
        rng = np.random.default_rng(_int(args, "seed", 0, 0, 2**31 - 1))
        hit = [p for p in _pieces(col) if (p.location - at).length < radius]
        if not hit:
            raise OpError("no pieces within radius of the blast")
        _wake(col)
        inside = set(hit)
        loose = [e for e in _bonds(col) if inside & {e.rigid_body_constraint.object1, e.rigid_body_constraint.object2}]
        _free(loose)
        gone = len(loose)
        fastest = 0.0
        for p in hit:
            away = p.location - at
            dist = away.length
            away = away / dist if dist > 1e-6 else mathutils.Vector((0, 0, 1))
            v = (away + mathutils.Vector((0, 0, lift))) * speed * (1 - dist / radius) * float(rng.uniform(0.85, 1.15))
            fastest = max(fastest, v.length)
            home, step = p.location.copy(), v / fps
            turn = [math.radians(spin) / fps * float(x) for x in rng.normal(0, 0.5, 3)]
            # Two frames on rails give the body its speed, then physics takes over.
            _hold_until(p, sc.frame_start, frame + 2)
            _key(p, "location", [(frame, home), (frame + 2, home + step * 2)], "LINEAR")
            _key(p, "rotation_euler", [(frame, (0, 0, 0)), (frame + 2, [2 * x for x in turn])], "LINEAR")
            p.location, p.rotation_euler = home, (0, 0, 0)
        return {"group": col.name, "kind": kind, "thrown": len(hit), "bonds_torn": gone, "fastest_m_s": round(fastest, 2), "frame": frame}
    for k in ("group", "spin_deg", "lift"):
        if k in args:
            raise OpError(f"a projectile does not take {k}")
    start = mathutils.Vector(_vec(args, "from", None)) if "from" in args else None
    if start is None:
        raise OpError("a projectile needs from (where it comes from)")
    way = at - start
    if way.length < 0.01:
        raise OpError("from and at are the same place")
    speed = _num(args, "speed", 15, 0.01, 1000)
    o = _mesh(_name(args, "object")) if "object" in args else None
    if o is not None and (o.parent or o.get("bgmcp_piece")):
        raise OpError(f"{o.name} cannot be a projectile (it has a parent or is a piece)")
    if o is not None and "radius" in args:
        raise OpError("radius is for a new ball; the object keeps its own size")
    radius = _num(args, "radius", 0.25, 0.001, 100)
    name = _name(args, "name", required=False) or "Projectile"
    if o is None and bpy.data.objects.get(name):
        raise OpError(f"an object named {name!r} exists; pass it as object to throw it")
    mass = _num(args, "mass", 1, 0.001, 1e7) if "mass" in args else None
    dirn = way.normalized()
    if o is None:
        me = bpy.data.meshes.new(name)
        bm = bmesh.new()
        bmesh.ops.create_icosphere(bm, subdivisions=4, radius=radius)
        for f in bm.faces:
            f.smooth = True
        bm.to_mesh(me)
        bm.free()
        o = bpy.data.objects.new(name, me)
        sc.collection.objects.link(o)
        lead, shape = radius, "SPHERE"
        mass = mass or 7800 * 4 / 3 * math.pi * radius ** 3
    else:
        mw = o.matrix_world.to_3x3()
        lead = max((mw @ mathutils.Vector(c)).dot(dirn) for c in o.bound_box)
        shape = "CONVEX_HULL"
        mass = mass or (o.rigid_body.mass if o.rigid_body else 10)
    # Free flight begins two frames before contact, so the hit itself is all physics.
    touch = at - dirn * lead
    release = frame - 2
    begin = release - max(2, int(round((touch - start).length / speed * fps)) - 2)
    per = dirn * (speed / fps)
    _add_body(o, "ACTIVE", mass, 0.5, 0.1, shape)
    _key(o, "rigid_body.kinematic", [(begin, True), (release, False)])
    _key(o, "location", [(begin, touch - per * (frame - begin)), (release, touch - per * 2)], "LINEAR")
    return {"projectile": o.name, "kind": kind, "mass_kg": round(mass, 2), "speed_m_s": speed, "energy_kj": round(mass * speed ** 2 / 2000, 3),
            "flight_starts": begin, "released": release, "hits_at": frame}


# ------------------------------------------------------------- simulate and record

def _simulate(sc, bodies, a, b):
    """World positions and rotation matrices of every body on every frame."""
    n = b - a + 1
    P, R = np.empty((n, len(bodies), 3)), np.empty((n, len(bodies), 3, 3))
    for f in range(a, b + 1):
        sc.frame_set(f)
        dg = bpy.context.evaluated_depsgraph_get()
        for i, o in enumerate(bodies):
            m = o.evaluated_get(dg).matrix_world
            P[f - a, i] = m.translation
            R[f - a, i] = m.to_quaternion().to_matrix()
        if (f - a) % 20 == 19:
            ops.progress(f"simulated frame {f} of {b}")
    return P, R


def _torn(bonds, index, P, R):
    """First frame each bond's two ends are visibly apart, or None."""
    out = []
    n = len(P)
    for e, size in bonds:
        k = e.rigid_body_constraint
        i, j = index.get(k.object1), index.get(k.object2)
        pin = np.array(e.location)

        def end(x):
            if x is None:
                return np.repeat(pin[None], n, axis=0)
            return P[:, x] + np.einsum("fab,b->fa", R[:, x], R[0, x].T @ (pin - P[0, x]))
        apart = np.linalg.norm(end(i) - end(j), axis=1) > max(0.003, size * 0.02)
        out.append(int(np.argmax(apart)) if apart.any() else None)
    return out


def _find_events(bodies, held, P, R, bonds, torn, g, fps, a, min_speed):
    """Hits (a body's speed changed by more than gravity can) and tears, strongest first."""
    ev = []
    dt = 1 / fps
    V = (P[1:] - P[:-1]) / dt
    J = V[1:] - V[:-1] - g * dt  # J[k]: change between frames a+k+1 and a+k+2
    S = np.linalg.norm(J, axis=2)
    for i, o in enumerate(bodies):
        proxy = o.get("bgmcp_proxy") or o.data
        co = None
        mass = o.rigid_body.mass
        runs = []
        for k in np.nonzero(S[:, i] > min_speed)[0]:
            if k + 1 <= held[i]:
                continue
            if runs and k == runs[-1][0] + 1:  # a hit between two frames shows half in each
                runs[-1] = (runs[-1][0], runs[-1][1] + J[k, i])
            else:
                runs.append((k, J[k, i]))
        for k, jump in runs:
            hard = float(np.linalg.norm(jump))
            if hard < min_speed:
                continue
            if co is None:
                co = np.empty(len(proxy.vertices) * 3)
                proxy.vertices.foreach_get("co", co)
                co = co.reshape(-1, 3) * np.array(o.scale)
            n = jump / hard
            # The contact lies between frames k+1 and k+2: take the pose that reached further.
            best = None
            for m in (k + 1, k + 2):
                w = co @ R[m, i].T + P[m, i]
                d = w @ n
                if best is None or d.min() < best[0]:
                    best = d.min(), w[d <= d.min() + 0.02 * max(1e-6, np.ptp(d))].mean(axis=0)
            p = best[1]
            ev.append({"f": int(a + k + 2), "k": "hit", "p": p, "n": n, "s": hard, "e": 0.5 * mass * hard ** 2})
    index = {o: i for i, o in enumerate(bodies)}
    for (e, _size), t in zip(bonds, torn):
        if t is None:
            continue
        c = e.rigid_body_constraint
        i, j = index.get(c.object1), index.get(c.object2)
        i = j if i is None else i
        if i is None:
            continue
        t = min(max(t, 0), len(V) - 1)
        va = V[t, i]
        vb = V[t, j] if j is not None else np.zeros(3)
        rel = va - vb
        s = float(np.linalg.norm(rel))
        p = P[t, i] + R[t, i] @ (R[0, i].T @ (np.array(e.location) - P[0, i]))
        # Opening a crack costs energy in proportion to its area.
        ev.append({"f": int(a + t), "k": "tear", "p": p, "n": rel / s if s > 1e-6 else np.array([0, 0, 1.0]), "s": s,
                   "e": float(e["bgmcp_area"] * 200 * (1 + s))})
    for i, o in enumerate(bodies):  # a crumbling piece tears off all round
        if o.get("bgmcp_release") and 0 < held[i] <= len(V):
            t = held[i] - 1
            v = V[t, i]
            s = float(np.linalg.norm(v))
            ev.append({"f": int(a + t), "k": "tear", "p": P[t, i], "n": v / s if s > 1e-6 else np.array([0, 0, -1.0]), "s": s,
                       "e": float(3 * o["bgmcp_volume"] ** (2 / 3) * 200 * (1 + s))})
    ev.sort(key=lambda x: -x["e"])
    return ev


def _write_motion(o, frames, P, Q):
    """Location and quaternion keys, without the keys a straight line makes needless."""
    _clear_keys(o, ("location", "rotation_euler", "rotation_quaternion", "rotation_axis_angle", "rigid_body.kinematic"))
    o.rotation_mode = "QUATERNION"
    Q = Q.copy()
    for k in range(1, len(Q)):
        if Q[k] @ Q[k - 1] < 0:
            Q[k] = -Q[k]
    o.location, o.rotation_quaternion = P[0], Q[0]
    both = np.concatenate([P, Q], axis=1)
    if np.max(np.abs(both - both[0])) < 1e-5:
        return 0
    same = np.max(np.abs(both[1:] - both[:-1]), axis=1) < 1e-5
    keep = np.ones(len(both), dtype=bool)
    keep[1:-1] = ~(same[:-1] & same[1:])
    fr = np.asarray(frames, dtype=float)[keep]
    o.keyframe_insert("location", frame=frames[0])
    o.keyframe_insert("rotation_quaternion", frame=frames[0])
    lin = bpy.types.Keyframe.bl_rna.properties["interpolation"].enum_items["LINEAR"].value
    for fc in _channelbag(o).fcurves:
        if fc.data_path not in ("location", "rotation_quaternion"):
            continue
        vals = (P if fc.data_path == "location" else Q)[keep, fc.array_index]
        kp = fc.keyframe_points
        kp.add(len(fr) - len(kp))
        kp.foreach_set("co", np.stack([fr, vals], axis=1).astype(np.float32).ravel())
        kp.foreach_set("interpolation", [lin] * len(fr))
        fc.update()
    return int(len(fr))


def op_destruct_bake(args):
    sc = _scene()
    groups = [c for c in bpy.data.collections if NOTE in c and c.name in {x.name for x in sc.collection.children_recursive}]
    groups = [c for c in groups if not _note(c)["baked"]]
    if not groups:
        raise OpError("nothing to bake: no fracture group left to simulate (fracture first)")
    a, b = _frames(args)
    if b - a < 2:
        raise OpError("bake at least 3 frames")
    write = bool(args.get("keys", True))
    swap = bool(args.get("swap_original", True))
    min_speed = _num(args, "min_hit_speed", 0.8, 0.05, 100)
    rbw = sc.rigidbody_world
    pieces = {p: c for c in groups for p in _pieces(c)}
    for p in pieces:
        if p.rigid_body is None:
            raise OpError(f"{p.name} lost its rigid body; fracture again with replace")
    bodies = [o for o in rbw.collection.objects if o.rigid_body and o.rigid_body.type == "ACTIVE" and o.name in sc.objects]
    others = [o for o in bodies if o not in pieces]
    for o in others:
        if o.parent:
            raise OpError(f"{o.name} has a parent; clear it before simulating")
    if len(bodies) * (b - a + 1) > 1_500_000:
        raise OpError("too many pieces x frames for one bake; shorten frames")
    if "substeps" in args:
        rbw.substeps_per_frame = _int(args, "substeps", 20, 1, 1000)
    if "solver_iterations" in args:
        rbw.solver_iterations = _int(args, "solver_iterations", 30, 1, 1000)
    bonds = [(e, min(x["bgmcp_volume"] for x in (e.rigid_body_constraint.object1, e.rigid_body_constraint.object2)) ** (1 / 3))
             for c in groups for e in _bonds(c) if e.rigid_body_constraint.object1 and e.rigid_body_constraint.object2]
    _set_thresholds(sc, [e for e, _s in bonds])
    fps = sc.render.fps / sc.render.fps_base
    t0 = time.monotonic()
    before = sc.frame_current
    real = {p: p.data for p in pieces}
    # Blender keeps things 4 cm above a mesh floor unless told otherwise, so shards would hover.
    thick = [o.rigid_body for o in rbw.collection.objects if o.rigid_body and o not in pieces and not o.rigid_body.use_margin]
    try:
        for rb in thick:
            rb.use_margin, rb.collision_margin = True, 0.002
        for e, _s in bonds:  # left on, a pair keeps ignoring each other after the bond snaps, and falls through
            e.rigid_body_constraint.disable_collisions = False
        for p in pieces:  # collide with the smooth outline: rough faces that interlock would push each other apart
            p.data = p["bgmcp_proxy"]
        with bpy.context.temp_override(scene=sc):
            bpy.ops.ptcache.free_bake_all()
        pc = rbw.point_cache
        pc.frame_start, pc.frame_end = a, a + 1  # a changed range throws the old result away
        sc.frame_set(a)
        pc.frame_start, pc.frame_end = a, b
        sc.frame_set(a)
        P, R = _simulate(sc, bodies, a, b)
    finally:
        for rb in thick:
            rb.use_margin, rb.collision_margin = False, 0.04
        for p, me in real.items():
            p.data = me
        for e, _s in bonds:
            e.rigid_body_constraint.disable_collisions = True
        sc.frame_set(before)
    index = {o: i for i, o in enumerate(bodies)}
    if not np.all(np.isfinite(P)):
        raise OpError("the simulation blew up (positions are not finite); raise substeps")
    torn = _torn(bonds, index, P, R)
    held = []
    for o in bodies:  # frame index up to which a body follows its own keys
        cb = _channelbag(o)
        fc = next((f for f in cb.fcurves if f.data_path == "rigid_body.kinematic"), None) if cb else None
        held.append(int(fc.keyframe_points[-1].co[0]) - a + 1 if fc else 0)
    g = np.array(sc.gravity) if sc.use_gravity else np.zeros(3)
    events = _find_events(bodies, held, P, R, bonds, torn, g, fps, a, min_speed)
    walls = [o.name for o in rbw.collection.objects if o.rigid_body and o.rigid_body.type == "PASSIVE" and o not in pieces and o.name in sc.objects]
    moved = np.linalg.norm(P - P[:1], axis=2)
    speed = np.linalg.norm(P[1:] - P[:-1], axis=2) * fps
    inp = [i for i, o in enumerate(bodies) if o in pieces]
    going = np.nonzero((moved[:, inp] > 0.002).any(axis=1))[0] if inp else []
    first = int(a + going[0]) if len(going) else None
    out = {"frames": [a, b], "pieces": len(pieces), "moved": int((moved[-1, inp] > 0.01).sum()) if inp else 0,
           "first_motion": first, "bonds": len(bonds), "bonds_torn": sum(t is not None for t in torn),
           "hits": sum(e["k"] == "hit" for e in events), "fastest_m_s": round(float(speed[:, inp].max()), 2) if inp else 0,
           "still_moving_at_end": int((speed[-1, inp] > 0.05).sum()) if inp else 0}
    if out["hits"]:
        out["strongest_hits"] = [{"frame": e["f"], "at": [round(float(x), 3) for x in e["p"]], "speed_m_s": round(e["s"], 2)} for e in events if e["k"] == "hit"][:5]
    if out["moved"] and first <= a + 3 and not any(held) and any((_note(c)["bond"] or {}).get("anchored") for c in groups):
        out["warning"] = "pieces move from the first frame: the bonds do not carry the load. Raise strength_kpa or anchor a side."
    for c in groups:
        note = _note(c)
        note["events"] = [[e["f"], e["k"], *[round(float(x), 4) for x in (*e["p"], *e["n"])], round(e["s"], 3), round(e["e"], 3)] for e in events[:MAX_EVENTS]]
        note["colliders"] = walls
        note["first_motion"] = first
        if write:
            note["baked"] = [a, b]
        _write(c, note)
    if write:
        frames = list(range(a, b + 1))
        keys = 0
        for i, o in enumerate(bodies):
            q = np.array([mathutils.Matrix(m).to_quaternion() for m in R[:, i]])
            keys += _write_motion(o, frames, P[:, i], q)
        for c in groups:
            _drop_bonds(c)
        done = [*bodies, *[p for p in pieces if p not in index]]
        with bpy.context.temp_override(scene=sc, active_object=done[0], object=done[0], selected_objects=done, selected_editable_objects=done):
            bpy.ops.rigidbody.objects_remove()
        for c in groups:
            src = bpy.data.objects.get(_note(c)["source"])
            if swap and first is not None and first - 1 > a and src is not None and not _note(c).get("swapped"):
                # The unbroken original stands in until the break, so no seams show early.
                f = first - 1
                for path in ("hide_viewport", "hide_render"):
                    _key(src, path, [(a, False), (f, True)])
                for p in _pieces(c):  # not hide_viewport: Blender stops moving what it hides there, and exports lose the motion
                    _key(p, "hide_render", [(a, True), (f, False)])
                out["original_swaps_out_at"] = f
        out["keys"] = keys
        sc.frame_start, sc.frame_end = min(sc.frame_start, a), max(sc.frame_end, b)
    sc.frame_set(a)
    out["seconds"] = round(time.monotonic() - t0, 2)
    return out


# ------------------------------------------------------------- debris and dust

LEGS = 4


def _nodes(tree):
    def new(kind, **props):
        n = tree.nodes.new(kind)
        for k, v in props.items():
            setattr(n, k, v)
        return n
    return new


def _attr(new, name, kind):
    n = new("GeometryNodeInputNamedAttribute", data_type=kind)
    n.inputs["Name"].default_value = name
    return next(s for s in n.outputs if s.name == "Attribute" and s.enabled)


def _in(n, name):
    return next(s for s in n.inputs if s.name == name and s.enabled)


class _Expr:
    """Tiny helper that wires math nodes for floats and vectors."""

    def __init__(self, tree):
        self.tree, self.new = tree, _nodes(tree)

    def _put(self, sock, v):
        if isinstance(v, bpy.types.NodeSocket):
            self.tree.links.new(v, sock)
        else:
            sock.default_value = v

    def f(self, op, *v):
        n = self.new("ShaderNodeMath", operation=op)
        for s, x in zip(n.inputs, v):
            self._put(s, x)
        return n.outputs[0]

    def v(self, op, *v):
        n = self.new("ShaderNodeVectorMath", operation=op)
        for s, x in zip(n.inputs, v):
            self._put(s, x)
        return n.outputs[0]

    def scale(self, a, k):
        n = self.new("ShaderNodeVectorMath", operation="SCALE")
        self._put(n.inputs[0], a)
        self._put(n.inputs["Scale"], k)
        return n.outputs[0]

    def pick(self, cond, a, b, kind):
        n = self.new("GeometryNodeSwitch", input_type=kind)
        self._put(_in(n, "Switch"), cond)
        self._put(_in(n, "False"), a)
        self._put(_in(n, "True"), b)
        return n.outputs[0]

    def less(self, a, b):
        n = self.new("FunctionNodeCompare", data_type="FLOAT", operation="LESS_THAN")
        self._put(_in(n, "A"), a)
        self._put(_in(n, "B"), b)
        return n.outputs[0]


def _tree(name):
    t = bpy.data.node_groups.new(name, "GeometryNodeTree")
    t.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    t.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    x = _Expr(t)
    return t, x, x.new("NodeGroupInput").outputs[0], x.new("NodeGroupOutput").inputs[0]


def _alive(x, geo, dead):
    n = x.new("GeometryNodeDeleteGeometry", domain="POINT")
    x.tree.links.new(geo, n.inputs["Geometry"])
    x.tree.links.new(dead, n.inputs["Selection"])
    return n.outputs[0]


def _chip_tree(name, chips, g):
    """Each point carries its own flights, so the motion is exact at any frame, needs no cache and can be scrubbed."""
    t, x, geo, out = _tree(name)
    now = x.new("GeometryNodeInputSceneTime").outputs["Seconds"]
    pos = gone = None
    for k in range(LEGS + 1):
        t0 = _attr(x.new, f"t{k}", "FLOAT")
        dt = x.f("SUBTRACT", now, t0)
        p = _attr(x.new, f"p{k}", "FLOAT_VECTOR")
        if k < LEGS:
            fall = x.scale(tuple(g), x.f("MULTIPLY", x.f("MULTIPLY", dt, dt), 0.5))
            p = x.v("ADD", x.v("ADD", p, x.scale(_attr(x.new, f"v{k}", "FLOAT_VECTOR"), dt)), fall)
        if k == 0:
            pos, gone, born = p, x.less(now, t0), t0
        else:
            pos = x.pick(x.less(now, t0), p, pos, "VECTOR")
    sp = x.new("GeometryNodeSetPosition")
    t.links.new(_alive(x, geo, gone), sp.inputs["Geometry"])
    t.links.new(pos, sp.inputs["Position"])
    ci = x.new("GeometryNodeCollectionInfo")
    ci.inputs["Collection"].default_value = chips
    ci.inputs["Separate Children"].default_value = True
    ci.inputs["Reset Children"].default_value = True
    rot = x.new("FunctionNodeAxisAngleToRotation")
    t.links.new(_attr(x.new, "axis", "FLOAT_VECTOR"), rot.inputs["Axis"])
    age = x.f("SUBTRACT", x.f("MINIMUM", now, _attr(x.new, f"t{LEGS}", "FLOAT")), born)
    t.links.new(x.f("MULTIPLY", age, _attr(x.new, "spin", "FLOAT")), rot.inputs["Angle"])
    inst = x.new("GeometryNodeInstanceOnPoints")
    t.links.new(sp.outputs[0], inst.inputs["Points"])
    t.links.new(ci.outputs[0], inst.inputs["Instance"])
    inst.inputs["Pick Instance"].default_value = True
    t.links.new(_attr(x.new, "pick", "INT"), inst.inputs["Instance Index"])
    t.links.new(rot.outputs[0], inst.inputs["Rotation"])
    t.links.new(_attr(x.new, "size", "FLOAT"), inst.inputs["Scale"])
    t.links.new(inst.outputs[0], out)
    return t


# Dust is three layers in one cloud: a dense core that goes first, then a thinner
# body, then a faint haze. (share of the life it lasts, density)
DUST_LAYERS = ((0.35, 1.0), (0.65, 0.35), (1.0, 0.12))
WISPS = 12  # small clouds per puff, each with its own path and life, so puffs fray instead of popping


def _dust_tree(name, mat, voxels):
    """Wisps slow down in the air, swell and shrink away one by one. Each layer is a
    single volume, because hundreds of overlapping volumes take minutes to render."""
    t, x, geo, out = _tree(name)
    now = x.new("GeometryNodeInputSceneTime").outputs["Seconds"]
    age = x.f("SUBTRACT", now, _attr(x.new, "t0", "FLOAT"))
    u = x.f("DIVIDE", age, _attr(x.new, "life", "FLOAT"))
    drag = 3.0
    go = x.f("DIVIDE", x.f("SUBTRACT", 1.0, x.f("EXPONENT", x.f("MULTIPLY", age, -drag))), drag)
    pos = x.v("ADD", x.v("ADD", _attr(x.new, "p0", "FLOAT_VECTOR"), x.scale(_attr(x.new, "v0", "FLOAT_VECTOR"), go)),
              x.scale(_attr(x.new, "drift", "FLOAT_VECTOR"), age))
    grow = x.f("ADD", 0.4, x.f("MULTIPLY", 1.6, x.f("SQRT", x.f("MAXIMUM", u, 0.0))))
    size = x.f("MULTIPLY", _attr(x.new, "size", "FLOAT"), grow)
    join = x.new("GeometryNodeJoinGeometry")
    for share, dense in DUST_LAYERS:
        left = x.f("SUBTRACT", 1.0, x.f("DIVIDE", u, share))
        pts = x.new("GeometryNodeMeshToPoints")
        t.links.new(_alive(x, geo, x.f("MAXIMUM", x.less(age, 0.0), x.less(left, 0.001))), pts.inputs["Mesh"])
        t.links.new(pos, pts.inputs["Position"])
        vol = x.new("GeometryNodePointsToVolume")
        t.links.new(pts.outputs[0], vol.inputs["Points"])
        _in(vol, "Density").default_value = dense
        _in(vol, "Voxel Amount").default_value = voxels
        t.links.new(x.f("MULTIPLY", size, x.f("POWER", x.f("MAXIMUM", left, 0.0), 0.5)), _in(vol, "Radius"))
        sm = x.new("GeometryNodeSetMaterial")
        t.links.new(vol.outputs[0], sm.inputs["Geometry"])
        sm.inputs["Material"].default_value = mat
        one = x.new("GeometryNodeGeometryToInstance")
        t.links.new(sm.outputs[0], one.inputs[0])
        t.links.new(one.outputs[0], join.inputs[0])
    t.links.new(join.outputs[0], out)
    return t


def _dust_material(name, color, density, puff):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    t = m.node_tree
    t.nodes.clear()
    x = _Expr(t)
    geo = x.new("ShaderNodeNewGeometry")
    noise = x.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 1.6 / puff  # breaks each puff up, whatever its size
    noise.inputs["Detail"].default_value = 5.0
    t.links.new(geo.outputs["Position"], noise.inputs["Vector"])
    fac = next(s for s in noise.outputs if s.type == "VALUE")
    puffy = x.f("MAXIMUM", x.f("SUBTRACT", x.f("MULTIPLY", fac, 6.0), 2.3), 0.0)
    at = x.new("ShaderNodeAttribute", attribute_type="GEOMETRY", attribute_name="density")
    vol = x.new("ShaderNodeVolumePrincipled")
    vol.inputs["Color"].default_value = (*color, 1)
    vol.inputs["Density Attribute"].default_value = ""
    t.links.new(x.f("MULTIPLY", puffy, x.f("MULTIPLY", at.outputs["Fac"], density)), vol.inputs["Density"])
    out = x.new("ShaderNodeOutputMaterial")
    t.links.new(vol.outputs[0], out.inputs["Volume"])
    return m


def _cloud(name, attrs):
    n = len(next(iter(attrs.values())))
    me = bpy.data.meshes.new(name)
    me.vertices.add(n)
    for k, v in attrs.items():
        v = np.asarray(v)
        kind, field = ("FLOAT_VECTOR", "vector") if v.ndim == 2 else ("INT", "value") if v.dtype.kind == "i" else ("FLOAT", "value")
        a = me.attributes.new(k, kind, "POINT")
        a.data.foreach_set(field, (v.astype(np.int32) if kind == "INT" else v.astype(np.float32)).ravel())
    first = attrs["p0"]
    me.vertices.foreach_set("co", np.asarray(first, dtype=np.float32).ravel())
    me.update()
    return bpy.data.objects.new(name, me)


def _rocks(col, name, mat, rng):
    out = []
    for i in range(5):
        me = bpy.data.meshes.new(f"{name} chip {i}")
        bm = bmesh.new()
        for p in rng.normal(size=(14, 3)):
            p = p / np.linalg.norm(p) * rng.uniform(0.35, 0.5) * np.array([1.0, 0.8, 0.6])
            bm.verts.new(p)
        r = bmesh.ops.convex_hull(bm, input=list(bm.verts))
        bmesh.ops.delete(bm, geom=list({g for g in r["geom_interior"] + r["geom_unused"] if isinstance(g, bmesh.types.BMVert)}), context="VERTS")
        bm.to_mesh(me)
        bm.free()
        me.materials.append(mat)
        o = bpy.data.objects.new(me.name, me)
        col.objects.link(o)
        out.append(o)
    return out


def op_impact_debris(args):
    col = _group(args)
    note = _note(col)
    name = _name(args, "name", required=False) or f"{col.name} debris"[:63]
    old = bpy.data.collections.get(name)
    if args.get("remove"):
        if old is None or not old.get("bgmcp_debris"):
            raise OpError(f"no debris named {name!r}")
        _drop_debris(old)
        return {"removed": name}
    if old is not None and not old.get("bgmcp_debris"):
        raise OpError(f"a collection named {name!r} exists")
    chips = _int(args, "chips", 1500, 0, 20000)
    dust = _int(args, "dust", 120, 0, 2000)
    if not chips and not dust:
        raise OpError("ask for chips, dust or both")
    floor = _num(args, "min_speed", 1.0, 0, 1000)
    pieces = _pieces(col)
    med = float(np.median([p["bgmcp_volume"] for p in pieces])) ** (1 / 3)
    big = _num(args, "chip_size", min(0.05, med * 0.25), 0.0005, 10)
    puff = _num(args, "dust_size", max(0.12, med * 1.8), 0.005, 100)
    dense = _num(args, "dust_density", 15, 0, 1000)
    life = _num(args, "dust_seconds", 2.5, 0.1, 120)
    wind = np.array(_vec(args, "wind", [0, 0, 0.05], -100, 100))
    spray = _num(args, "spray", 0.6, 0, 5)
    detail = _int(args, "dust_detail", 96, 16, 400)
    color = _vec(args, "dust_color", [0.8, 0.75, 0.68], 0, 1)
    rng = np.random.default_rng(_int(args, "seed", 0, 0, 2**31 - 1))
    colliders = _names(args, "colliders", required=False) if "colliders" in args else [bpy.data.objects[n] for n in note["colliders"] if n in bpy.data.objects]
    for o in colliders:
        if o.type != "MESH":
            raise OpError(f"{o.name} is not a mesh")
    ev = [e for e in note["events"] if e[1] == "tear" or e[8] >= floor]
    if not ev:
        raise OpError("no hits or tears recorded for this group" + (f" above {floor} m/s" if note["events"] else ": run destruct_bake first"))
    mat = bpy.data.materials.get(note["inner"])
    if old is not None:
        _drop_debris(old)
    sc = _scene()
    fps = sc.render.fps / sc.render.fps_base
    g = np.array(sc.gravity)
    E = np.array([e[9] for e in ev])
    p_ev = np.sqrt(E) / np.sqrt(E).sum()
    at, nrm = np.array([e[2:5] for e in ev]), np.array([e[5:8] for e in ev])
    spd, when = np.array([e[8] for e in ev]), np.array([e[0] for e in ev]) / fps
    dg = bpy.context.evaluated_depsgraph_get()
    vv, ff = [], []
    for o in colliders:
        e = o.evaluated_get(dg)
        base = len(vv)
        vv += [e.matrix_world @ v.co for v in e.data.vertices]
        ff += [[base + i for i in f.vertices] for f in e.data.polygons]
    tree = BVHTree.FromPolygons(vv, ff) if ff else None

    def cast(p, d, ln):
        h = tree.ray_cast(p, d, ln)
        return None if h[0] is None else (np.array(h[0]), np.array(h[1]))

    def launch(n, pace):
        i = rng.choice(len(ev), size=n, p=p_ev)
        d = rng.normal(size=(n, 3))
        d /= np.linalg.norm(d, axis=1, keepdims=True)
        flip = np.einsum("ij,ij->i", d, nrm[i]) < 0
        d[flip] *= -1  # away from whatever was hit
        v = d * (0.3 + np.minimum(spd[i], 40) * pace * rng.uniform(0.2, 1, n))[:, None]
        return i, v

    new = bpy.data.collections.new(name)
    new["bgmcp_debris"] = True
    sc.collection.children.link(new)
    parts = bpy.data.collections.new(f"{name[:56]} parts")
    parts["bgmcp_debris"] = True
    new.children.link(parts)
    parts.hide_render = parts.hide_viewport = True
    out = {"group": col.name, "debris": name, "from_hits": sum(e[1] == "hit" for e in ev), "from_tears": sum(e[1] == "tear" for e in ev)}
    if chips:
        _rocks(parts, name[:48], mat, rng)
        i, v = launch(chips, spray)
        p = at[i] + v / np.linalg.norm(v, axis=1, keepdims=True) * big * 0.5
        if tree is not None:  # never start under the floor
            for k in range(chips):
                h = tree.find_nearest(p[k], big * 2)
                if h[0] is not None:
                    n = np.array(h[1])
                    n = n if n @ nrm[i[k]] >= 0 else -n
                    p[k] += n * max(0.0, big * 0.3 - float((p[k] - np.array(h[0])) @ n))
        size = big * (0.12 + 0.88 * rng.uniform(0, 1, chips) ** 3)
        T = np.full((chips, LEGS + 1), 1e9)
        Ps, Vs = np.zeros((chips, LEGS + 1, 3)), np.zeros((chips, LEGS, 3))
        rest = 0
        for k in range(chips):
            legs, stop = ([(0.0, p[k], v[k])], None) if tree is None else fm.throw(p[k], v[k], g, cast, 1 / (fps * 2), 6.0, 0.3, 0.6, LEGS)
            for j, (t, q, w) in enumerate(legs):
                T[k, j], Ps[k, j], Vs[k, j] = when[i[k]] + t, q, w
            if stop:
                T[k, LEGS], Ps[k, LEGS] = when[i[k]] + stop[0], stop[1] + np.array([0, 0, size[k] * 0.2])
                rest += 1
        attrs = {"axis": rng.normal(size=(chips, 3)), "spin": rng.uniform(-25, 25, chips), "size": size, "pick": rng.integers(0, 5, chips)}
        for j in range(LEGS + 1):
            attrs[f"t{j}"], attrs[f"p{j}"] = T[:, j], Ps[:, j]
            if j < LEGS:
                attrs[f"v{j}"] = Vs[:, j]
        o = _cloud(f"{name[:56]} chips", attrs)
        new.objects.link(o)
        o.modifiers.new("Chips", "NODES").node_group = _chip_tree(o.name, parts, g)
        out.update(chips=chips, chips_come_to_rest=rest)
        if tree is None:
            out["note"] = "no colliders: chips fall forever. Add a passive rigid body floor before destruct_bake, or pass colliders."
    if dust:
        i, v = launch(dust, 0.35)
        v[:, 2] = np.abs(v[:, 2]) * 0.6
        i, v = np.repeat(i, WISPS), np.repeat(v, WISPS, axis=0)
        n = len(i)
        pace = np.linalg.norm(v, axis=1, keepdims=True)
        o = _cloud(f"{name[:56]} dust", {
            "p0": at[i] + rng.normal(0, puff * 0.3, (n, 3)), "v0": v + rng.normal(size=(n, 3)) * (pace * 0.35 + puff),
            "t0": when[i] + rng.uniform(0, 0.08, n), "life": life * rng.uniform(0.35, 1, n), "size": puff * rng.uniform(0.25, 0.6, n),
            "drift": wind + rng.normal(0, 0.05, (n, 3))})
        o.data.materials.append(_dust_material(f"{name[:56]} dust", color, dense, puff))
        new.objects.link(o)
        o.modifiers.new("Dust", "NODES").node_group = _dust_tree(o.name, o.data.materials[0], detail)
        out["dust"] = dust
        if sc.cycles.volume_bounces < 3:  # dust with no bounced light renders as dark smoke
            sc.cycles.volume_bounces = 3
            out["render_setting"] = "Cycles volume bounces set to 3, so dust looks lit rather than like smoke"
    out["frames"] = [min(e[0] for e in ev), max(e[0] for e in ev)]
    return out


def _drop_debris(col):
    trees = set()
    for c in [*col.children_recursive, col]:
        for o in list(c.objects):
            trees |= {m.node_group for m in o.modifiers if m.type == "NODES" and m.node_group}
            me = o.data
            mats = [m for m in me.materials if m and m.name.endswith(" dust")]
            bpy.data.objects.remove(o, do_unlink=True)
            if me.users == 0:
                bpy.data.meshes.remove(me)
            for m in mats:
                if m.users == 0:
                    bpy.data.materials.remove(m)
    for t in trees:
        if t.users == 0:
            bpy.data.node_groups.remove(t)
    for c in [*col.children_recursive, col]:
        bpy.data.collections.remove(c)


# ------------------------------------------------------------- report

def op_destruct_info(args):
    rows = []
    for c in bpy.data.collections:
        if NOTE not in c:
            continue
        note, ps, bonds = _note(c), _pieces(c), _bonds(c)
        row = {"group": c.name, "source": note["source"], "pattern": note["pattern"], "material": note["material"], "pieces": len(ps),
               "piece_size": _size_report(ps) if ps else None, "mass_kg": round(sum(p["bgmcp_volume"] for p in ps) * note["density"], 3),
               "keyed_frames": note["baked"], "events": len(note["events"])}
        if bonds:
            n = sorted(e["bgmcp_newtons"] for e in bonds)
            row["bonds"] = {"count": len(n), "weakest_n": round(n[0], 2), "median_n": round(n[len(n) // 2], 2), **(note["bond"] or {})}
        if note["events"]:
            top = max(note["events"], key=lambda e: e[9])
            row["strongest_event"] = {"frame": top[0], "kind": top[1], "at": top[2:5], "speed_m_s": top[8]}
        rows.append(row)
    return {"groups": rows, "debris": [c.name for c in bpy.data.collections if c.get("bgmcp_debris") and any(o.name.endswith((" chips", " dust")) for o in c.objects)]}


OPS = {
    "fracture": op_fracture,
    "fracture_bond": op_fracture_bond,
    "crumble": op_crumble,
    "strike": op_strike,
    "destruct_bake": op_destruct_bake,
    "impact_debris": op_impact_debris,
    "destruct_info": op_destruct_info,
}
