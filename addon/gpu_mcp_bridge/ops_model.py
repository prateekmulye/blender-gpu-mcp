"""Modeling: rule-based selection and batched edit-mesh steps, curves, text,
meshes from raw data, booleans, conversion and mesh health.

One mesh_edit call runs up to 64 steps in a single edit-mode session; each
step reports vertex/face counts so a step that silently did nothing shows.
The mesh is restored if any step fails. No eval or exec.
"""

import math
import random

import bmesh
import bpy
import mathutils

from .ops import OpError, _choice, _int, _name, _num, _obj, _scene, _vec, mesh_health

MAX_STEPS = 64
MAX_DATA_VERTS = 200_000
MAX_DATA_FACES = 200_000
MAX_POINTS = 4096


def _mesh(name):
    o = _obj(name)
    if o.type != "MESH":
        raise OpError(f"{name} is not a mesh")
    return o


def _ctx(o):
    return bpy.context.temp_override(active_object=o, object=o, edit_object=o,
                                     selected_objects=[o], selected_editable_objects=[o])


def _enter_edit(o):
    vl = bpy.context.view_layer
    if bpy.context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    for x in vl.objects:
        x.select_set(False)
    o.select_set(True)
    vl.objects.active = o
    bpy.ops.object.mode_set(mode="EDIT")


def _counts(o):
    bm = bmesh.from_edit_mesh(o.data)
    vert, edge, _face = bpy.context.tool_settings.mesh_select_mode
    seq = bm.verts if vert else bm.edges if edge else bm.faces
    return {"verts": len(bm.verts), "faces": len(bm.faces), "selected": sum(1 for x in seq if x.select)}


# ------------------------------------------------------------- selection by rule

def _select(o, rule, label):
    if not isinstance(rule, dict):
        raise OpError(f"{label} must be an object")
    bm = bmesh.from_edit_mesh(o.data)
    mw = o.matrix_world
    nmat = mw.to_3x3().inverted_safe().transposed()
    kind = rule.get("by", "all")
    mode = _choice(rule, "mode", "face", ("vert", "edge", "face"))
    extend = bool(rule.get("extend"))
    bpy.context.tool_settings.mesh_select_mode = (mode == "vert", mode == "edge", mode == "face")
    if not extend and kind != "invert":
        for seq in (bm.verts, bm.edges, bm.faces):
            for e in seq:
                e.select = False

    def pick_faces(pred):
        for f in bm.faces:
            if pred(f):
                f.select = True

    if kind == "all":
        for seq in (bm.verts, bm.edges, bm.faces):
            for e in seq:
                e.select = True
    elif kind == "none":
        pass
    elif kind == "invert":
        bpy.ops.mesh.select_all(action="INVERT")
    elif kind == "normal":
        d = mathutils.Vector(_vec(rule, "direction", [0, 0, 1], -1, 1))
        if d.length < 1e-6:
            raise OpError(f"{label}.direction must not be zero")
        d.normalize()
        cos = math.cos(math.radians(_num(rule, "angle_deg", 30, 0, 180)))
        pick_faces(lambda f: (nmat @ f.normal).normalized().dot(d) >= cos)
    elif kind == "region":
        lo = mathutils.Vector(_vec(rule, "min", None))
        hi = mathutils.Vector(_vec(rule, "max", None))
        inside = lambda p: all(lo[i] <= p[i] <= hi[i] for i in range(3))  # noqa: E731
        if mode == "face":
            pick_faces(lambda f: inside(mw @ f.calc_center_median()))
        else:
            for v in bm.verts:
                if inside(mw @ v.co):
                    v.select = True
            if mode == "edge":  # an edge counts when both of its ends are inside
                for e in bm.edges:
                    if inside(mw @ e.verts[0].co) and inside(mw @ e.verts[1].co):
                        e.select = True
    elif kind == "material":
        idx = _int(rule, "index", 0, 0, 32766)
        pick_faces(lambda f: f.material_index == idx)
    elif kind == "sharp":
        ang = math.radians(_num(rule, "angle_deg", 30, 0, 180))
        for e in bm.edges:
            if len(e.link_faces) == 2 and e.calc_face_angle(0) >= ang:
                e.select = True
    elif kind in ("boundary", "non_manifold"):
        for e in bm.edges:
            if (kind == "boundary" and e.is_boundary) or (kind == "non_manifold" and not e.is_manifold):
                e.select = True
    elif kind == "loose":
        for v in bm.verts:
            if not v.link_edges:
                v.select = True
    elif kind == "random":
        ratio = _num(rule, "ratio", 0.5, 0, 1)
        rng = random.Random(_int(rule, "seed", 0, 0, 2**31 - 1))
        if mode == "face":
            pick_faces(lambda f: rng.random() < ratio)
        else:
            for x in bm.edges if mode == "edge" else bm.verts:
                if rng.random() < ratio:
                    x.select = True
    elif kind == "indices":
        ids = rule.get("indices")
        seq = {"vert": bm.verts, "edge": bm.edges, "face": bm.faces}[mode]
        seq.ensure_lookup_table()
        if not isinstance(ids, list) or len(ids) > 100000:
            raise OpError(f"{label}.indices must be a list")
        for i in ids:
            if isinstance(i, bool) or not isinstance(i, int) or not 0 <= i < len(seq):
                raise OpError(f"{label}.indices: {i!r} is out of range (0 to {len(seq) - 1})")
            seq[i].select = True
    else:
        raise OpError(f"{label}.by must be all, none, invert, normal, region, material, sharp, boundary, "
                      "non_manifold, loose, random or indices")
    bm.select_flush_mode()
    bmesh.update_edit_mesh(o.data, loop_triangles=False, destructive=False)
    grow = _int(rule, "grow", 0, -32, 32)
    for _ in range(abs(grow)):
        with _ctx(o):
            (bpy.ops.mesh.select_more if grow > 0 else bpy.ops.mesh.select_less)()


# ------------------------------------------------------------- edit steps

def _select_ring(o, label):
    """Grow each selected edge to its whole ring: across every quad to the opposite edge."""
    bm = bmesh.from_edit_mesh(o.data)
    todo = [e for e in bm.edges if e.select]
    ring = set(todo)
    while todo:
        e = todo.pop()
        for f in e.link_faces:
            if len(f.edges) == 4:
                other = next(x for x in f.edges if not set(x.verts) & set(e.verts))
                if other not in ring:
                    ring.add(other)
                    todo.append(other)
    if len(ring) < 2:
        raise OpError(f"{label}: select an edge the loop should cut across (mode edge); it has no four-sided face next to it")
    bpy.context.tool_settings.mesh_select_mode = (False, True, False)
    for seq in (bm.verts, bm.edges, bm.faces):
        for x in seq:
            x.select = False
    for e in ring:
        e.select = True
    bm.select_flush_mode()
    bmesh.update_edit_mesh(o.data, loop_triangles=False, destructive=False)


def _selected_verts(o):
    bm = bmesh.from_edit_mesh(o.data)
    return bm, [v for v in bm.verts if v.select]


def _transform(o, st, label):
    bm, vs = _selected_verts(o)
    if not vs:
        raise OpError(f"{label}: nothing selected")
    mw = o.matrix_world
    inv = mw.inverted_safe()
    pts = [mw @ v.co for v in vs]
    center = mathutils.Vector(_vec(st, "pivot", None)) if "pivot" in st else sum(pts, mathutils.Vector()) / len(pts)
    m = mathutils.Matrix.Identity(4)
    if "scale" in st:
        s = _vec(st, "scale", None, -100, 100)
        m = mathutils.Matrix.Diagonal((*s, 1)) @ m
    if "rotation_deg" in st:
        r = [math.radians(a) for a in _vec(st, "rotation_deg", None, -36000, 36000)]
        m = mathutils.Euler(r, "XYZ").to_matrix().to_4x4() @ m
    t = mathutils.Vector(_vec(st, "move", [0, 0, 0], -1e4, 1e4))
    full = mathutils.Matrix.Translation(center + t) @ m @ mathutils.Matrix.Translation(-center)
    for v, p in zip(vs, pts):
        v.co = inv @ (full @ p)
    bmesh.update_edit_mesh(o.data)


STEP_KEYS = {
    "select": {"by", "mode", "extend", "grow", "direction", "angle_deg", "min", "max", "index", "ratio", "seed", "indices"},
    "extrude": {"distance", "offset", "individual"}, "inset": {"thickness", "depth", "individual"},
    "bevel": {"offset", "segments", "profile", "affect"}, "subdivide": {"cuts", "smoothness"}, "loop_cut": {"cuts"},
    "spin": {"angle_deg", "steps", "axis", "center", "duplicate"},
    "bisect": {"point", "normal", "clear_above", "clear_below", "fill"}, "merge": {"distance", "at"},
    "dissolve": {"what", "angle_deg"}, "delete": {"what"}, "bridge": {"cuts", "twist"}, "fill": {"grid"},
    "triangulate": set(), "quads": set(), "poke": {"offset"}, "solidify": {"thickness"}, "normals": {"how"},
    "smooth": {"factor", "repeat"}, "mark": {"what", "clear"}, "duplicate": {"offset"},
    "transform": {"move", "rotation_deg", "scale", "pivot"}, "material": {"index"}, "separate": {"name"},
}


def _step(o, st, i, separated):
    if not isinstance(st, dict):
        raise OpError(f"steps[{i}] must be an object")
    label = f"steps[{i}]"
    op = st.get("op")
    if op in STEP_KEYS:
        extra = set(st) - STEP_KEYS[op] - {"op"}
        if extra:
            raise OpError(f"{label} ({op}) does not take {', '.join(sorted(extra))}; it takes {', '.join(sorted(STEP_KEYS[op])) or 'nothing'}")
    with _ctx(o):
        if op == "select":
            _select(o, st, label)
        elif op == "extrude":
            if "offset" in st:
                v = _vec(st, "offset", None, -1e4, 1e4)
                bpy.ops.mesh.extrude_region_move(TRANSFORM_OT_translate={"value": o.matrix_world.to_3x3().inverted_safe() @ mathutils.Vector(v)})
            elif st.get("individual"):
                bpy.ops.mesh.extrude_faces_move(TRANSFORM_OT_shrink_fatten={"value": _num(st, "distance", 0.1, -1e3, 1e3)})
            else:
                bpy.ops.mesh.extrude_region_shrink_fatten(TRANSFORM_OT_shrink_fatten={"value": _num(st, "distance", 0.1, -1e3, 1e3)})
        elif op == "inset":
            bpy.ops.mesh.inset(thickness=_num(st, "thickness", 0.05, 0, 1e3), depth=_num(st, "depth", 0, -1e3, 1e3),
                               use_individual=bool(st.get("individual")))
        elif op == "bevel":
            bpy.ops.mesh.bevel(offset=_num(st, "offset", 0.02, 0, 1e3), segments=_int(st, "segments", 2, 1, 64),
                               profile=_num(st, "profile", 0.5, 0, 1),
                               affect="VERTICES" if st.get("affect") == "vertices" else "EDGES")
        elif op == "subdivide":
            bpy.ops.mesh.subdivide(number_cuts=_int(st, "cuts", 1, 1, 32), smoothness=_num(st, "smoothness", 0, 0, 1))
        elif op == "loop_cut":
            cuts = _int(st, "cuts", 1, 1, 32)
            _select_ring(o, label)
            bpy.ops.mesh.subdivide_edgering(number_cuts=cuts)
        elif op == "spin":
            bpy.ops.mesh.spin(steps=_int(st, "steps", 8, 1, 256), angle=math.radians(_num(st, "angle_deg", 360, -3600, 3600)),
                              center=_vec(st, "center", [0, 0, 0]), axis=_vec(st, "axis", [0, 0, 1], -1, 1),
                              dupli=bool(st.get("duplicate")))
        elif op == "bisect":
            no = _vec(st, "normal", [0, 0, 1], -1, 1)
            if mathutils.Vector(no).length < 1e-6:
                raise OpError(f"{label}.normal must not be zero")
            bpy.ops.mesh.bisect(plane_co=_vec(st, "point", [0, 0, 0]), plane_no=no, use_fill=bool(st.get("fill")),
                                clear_inner=bool(st.get("clear_below")), clear_outer=bool(st.get("clear_above")))
        elif op == "merge":
            if st.get("at") in ("center", "first", "last", "collapse"):
                bpy.ops.mesh.merge(type={"center": "CENTER", "first": "FIRST", "last": "LAST", "collapse": "COLLAPSE"}[st["at"]])
            else:
                bpy.ops.mesh.remove_doubles(threshold=_num(st, "distance", 0.0001, 0, 10))
        elif op == "dissolve":
            what = _choice(st, "what", "limited", ("verts", "edges", "faces", "limited"))
            if what == "limited":
                bpy.ops.mesh.dissolve_limited(angle_limit=math.radians(_num(st, "angle_deg", 5, 0, 180)))
            else:
                getattr(bpy.ops.mesh, f"dissolve_{what}")()
        elif op == "delete":
            what = _choice(st, "what", "faces", ("verts", "edges", "faces", "only_faces", "only_edges_faces"))
            bpy.ops.mesh.delete(type={"verts": "VERT", "edges": "EDGE", "faces": "FACE", "only_faces": "ONLY_FACE",
                                      "only_edges_faces": "EDGE_FACE"}[what])
        elif op == "bridge":
            bpy.ops.mesh.bridge_edge_loops(number_cuts=_int(st, "cuts", 0, 0, 64), twist_offset=_int(st, "twist", 0, -64, 64))
        elif op == "fill":
            if st.get("grid"):
                bpy.ops.mesh.fill_grid()
            else:
                bpy.ops.mesh.fill(use_beauty=True)
        elif op == "triangulate":
            bpy.ops.mesh.quads_convert_to_tris()
        elif op == "quads":
            bpy.ops.mesh.tris_convert_to_quads()
        elif op == "poke":
            bpy.ops.mesh.poke(offset=_num(st, "offset", 0, -1e3, 1e3))
        elif op == "solidify":
            bpy.ops.mesh.solidify(thickness=_num(st, "thickness", 0.05, -1e3, 1e3))
        elif op == "normals":
            how = _choice(st, "how", "outside", ("outside", "inside", "flip"))
            if how == "flip":
                bpy.ops.mesh.flip_normals()
            else:
                bpy.ops.mesh.normals_make_consistent(inside=how == "inside")
        elif op == "smooth":
            bpy.ops.mesh.vertices_smooth(factor=_num(st, "factor", 0.5, 0, 1), repeat=_int(st, "repeat", 1, 1, 100))
        elif op == "mark":
            what = _choice(st, "what", "seam", ("seam", "sharp"))
            clear = bool(st.get("clear"))
            (bpy.ops.mesh.mark_seam if what == "seam" else bpy.ops.mesh.mark_sharp)(clear=clear)
        elif op == "duplicate":
            v = _vec(st, "offset", [0, 0, 0], -1e4, 1e4)
            bpy.ops.mesh.duplicate_move(TRANSFORM_OT_translate={"value": o.matrix_world.to_3x3().inverted_safe() @ mathutils.Vector(v)})
        elif op == "transform":
            _transform(o, st, label)
        elif op == "material":
            idx = _int(st, "index", 0, 0, max(len(o.material_slots) - 1, 0))
            o.active_material_index = idx
            bpy.ops.object.material_slot_assign()
        elif op == "separate":
            name = _name(st, "name") if st.get("name") else None
            before = set(bpy.data.objects)
            try:
                bpy.ops.mesh.separate(type="SELECTED")
            finally:
                new = [x for x in bpy.data.objects if x not in before and x.type == "MESH"]
                separated.extend(new)
            if new and name:
                new[0].name = name
            return {"step": i, "op": op, "new_objects": [x.name for x in new], **_counts(o)}
        else:
            raise OpError(f"{label}.op must be select, extrude, inset, bevel, subdivide, loop_cut, spin, bisect, merge, "
                          "dissolve, delete, bridge, fill, triangulate, quads, poke, solidify, normals, smooth, mark, "
                          "duplicate, transform, material or separate")
    return {"step": i, "op": op, **_counts(o)}


def op_mesh_edit(args):
    o = _mesh(_name(args, "object"))
    steps = args.get("steps")
    if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_STEPS:
        raise OpError(f"steps must list 1 to {MAX_STEPS} steps")
    if o.mode == "EDIT":
        o.update_from_editmode()
    vl = bpy.context.view_layer
    active, selected = vl.objects.active, {x for x in vl.objects if x.select_get()}
    material = o.active_material_index
    select_mode = bpy.context.tool_settings.mesh_select_mode[:]
    fake = o.data.use_fake_user
    actions = set(bpy.data.actions)
    backup = bmesh.new()
    backup.from_mesh(o.data)
    separated = []
    results = []
    try:
        _enter_edit(o)
        for i, st in enumerate(steps):
            try:
                results.append(_step(o, st, i, separated))
            except RuntimeError as e:
                raise OpError(f"steps[{i}] ({st.get('op')}): {str(e).replace('Error: ', '').strip()[:300]}")
        bpy.ops.object.mode_set(mode="OBJECT")
    except Exception:
        if o.mode == "EDIT":
            bpy.ops.object.mode_set(mode="OBJECT")
        for obj in separated:
            mesh = obj.data
            bpy.data.objects.remove(obj, do_unlink=True)
            if mesh.users == int(mesh.use_fake_user):
                bpy.data.meshes.remove(mesh)
        for action in set(bpy.data.actions) - actions:
            if not action.users:
                bpy.data.actions.remove(action)
        # Restore in place so linked meshes and drivers retain their mesh and Key IDs.
        backup.to_mesh(o.data)
        o.data.use_fake_user = fake
        o.active_material_index = material
        bpy.context.tool_settings.mesh_select_mode = select_mode
        for obj in vl.objects:
            obj.select_set(obj in selected)
        vl.objects.active = active
        raise
    finally:
        backup.free()
    me = o.data
    compact = [f"{r['step']} {r['op']}: {r['verts']}v {r['faces']}f" + (f" sel {r['selected']}" if r["op"] == "select" else "")
               + (f" new {r['new_objects']}" if r.get("new_objects") else "") for r in results]
    return {"object": o.name, "verts": len(me.vertices), "faces": len(me.polygons), "steps": compact}


# ------------------------------------------------------------- new geometry

def _place(o, args):
    o.location = _vec(args, "location", [0, 0, 0])
    o.rotation_euler = [math.radians(a) for a in _vec(args, "rotation_deg", [0, 0, 0], -3600, 3600)]
    _scene().collection.objects.link(o)


def op_mesh_from_data(args):
    name = _name(args)
    if name in bpy.data.objects:
        raise OpError(f"an object named {name} already exists")
    verts = args.get("vertices")
    faces = args.get("faces") or []
    edges = args.get("edges") or []
    if not isinstance(verts, list) or not 1 <= len(verts) <= MAX_DATA_VERTS:
        raise OpError(f"vertices must list 1 to {MAX_DATA_VERTS} points")
    for i, v in enumerate(verts):
        if not (isinstance(v, list) and len(v) == 3 and all(isinstance(x, (int, float)) and not isinstance(x, bool)
                                                            and math.isfinite(x) and abs(x) <= 1e5 for x in v)):
            raise OpError(f"vertices[{i}] must be [x, y, z] within 100 km")
    n = len(verts)
    if not isinstance(faces, list) or len(faces) > MAX_DATA_FACES or not isinstance(edges, list) or len(edges) > MAX_DATA_FACES:
        raise OpError("too many faces or edges")
    for i, f in enumerate(faces):
        if not (isinstance(f, list) and 3 <= len(f) <= 1024 and all(isinstance(x, int) and not isinstance(x, bool) and 0 <= x < n for x in f)
                and len(set(f)) == len(f)):
            raise OpError(f"faces[{i}] must list 3+ distinct vertex indices below {n}")
    for i, e in enumerate(edges):
        if not (isinstance(e, list) and len(e) == 2 and all(isinstance(x, int) and not isinstance(x, bool) and 0 <= x < n for x in e) and e[0] != e[1]):
            raise OpError(f"edges[{i}] must be two different vertex indices below {n}")
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, edges, faces)
    bad = me.validate(clean_customdata=False)
    me.update()
    if args.get("smooth"):
        me.shade_smooth()
    o = bpy.data.objects.new(name, me)
    _place(o, args)
    return {"name": o.name, "verts": len(me.vertices), "faces": len(me.polygons), "repaired": bool(bad)}


def op_curve_new(args):
    name = _name(args)
    if name in bpy.data.objects:
        raise OpError(f"an object named {name} already exists")
    pts = args.get("points")
    if not isinstance(pts, list) or not 2 <= len(pts) <= MAX_POINTS:
        raise OpError(f"points must list 2 to {MAX_POINTS} points")
    pts = [_vec({"p": p}, "p", None) for p in pts]
    kind = _choice(args, "kind", "bezier", ("bezier", "poly", "nurbs"))
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions = "3D"
    cu.resolution_u = _int(args, "resolution", 12, 1, 64)
    cu.bevel_depth = _num(args, "bevel_depth", 0, 0, 100)
    cu.bevel_resolution = _int(args, "bevel_resolution", 4, 0, 32)
    cu.extrude = _num(args, "extrude", 0, 0, 100)
    cu.use_fill_caps = bool(args.get("caps", True))
    sp = cu.splines.new(kind.upper())
    if kind == "bezier":
        sp.bezier_points.add(len(pts) - 1)
        for bp, p in zip(sp.bezier_points, pts):
            bp.co = p
            bp.handle_left_type = bp.handle_right_type = "AUTO"
    else:
        sp.points.add(len(pts) - 1)
        for cp, p in zip(sp.points, pts):
            cp.co = (*p, 1.0)
        if kind == "nurbs":
            sp.use_endpoint_u = True
            sp.order_u = min(4, len(pts))
    sp.use_cyclic_u = bool(args.get("cyclic"))
    o = bpy.data.objects.new(name, cu)
    _place(o, args)
    return {"name": o.name, "points": len(pts), "kind": kind}


def op_text_new(args):
    name = _name(args)
    if name in bpy.data.objects:
        raise OpError(f"an object named {name} already exists")
    body = args.get("text")
    if not isinstance(body, str) or not 1 <= len(body) <= 1024 or "\x00" in body:
        raise OpError("text must be 1 to 1024 characters")
    cu = bpy.data.curves.new(name, "FONT")
    cu.body = body
    cu.size = _num(args, "size", 1, 0.001, 1000)
    cu.extrude = _num(args, "extrude", 0, 0, 100)
    cu.bevel_depth = _num(args, "bevel_depth", 0, 0, 100)
    cu.align_x = _choice(args, "align", "CENTER", ("LEFT", "CENTER", "RIGHT", "JUSTIFY", "FLUSH"))
    cu.align_y = _choice(args, "align_y", "CENTER", ("TOP", "TOP_BASELINE", "CENTER", "BOTTOM_BASELINE", "BOTTOM"))
    cu.space_line = _num(args, "line_spacing", 1, 0, 10)
    o = bpy.data.objects.new(name, cu)
    _place(o, args)
    return {"name": o.name, "characters": len(body)}


def op_convert(args):
    o = _obj(_name(args, "object"))
    to = _choice(args, "to", "mesh", ("mesh", "curve"))
    if to == "mesh" and o.type not in ("CURVE", "FONT", "SURFACE", "META", "MESH"):
        raise OpError(f"{o.type} objects cannot become meshes here")
    if to == "curve" and o.type not in ("MESH", "FONT"):
        raise OpError("only meshes and text become curves")
    vl = bpy.context.view_layer
    for x in vl.objects:
        x.select_set(False)
    o.select_set(True)
    vl.objects.active = o
    with bpy.context.temp_override(active_object=o, object=o, selected_objects=[o], selected_editable_objects=[o]):
        bpy.ops.object.convert(target=to.upper(), keep_original=bool(args.get("keep_original")))
    new = vl.objects.active
    out = {"name": new.name, "type": new.type}
    if new.type == "MESH":
        out.update(verts=len(new.data.vertices), faces=len(new.data.polygons))
    return out


def op_boolean(args):
    o = _mesh(_name(args, "object"))
    cutter = _mesh(_name(args, "cutter"))
    if cutter == o:
        raise OpError("cutter must be another object")
    kind = _choice(args, "operation", "difference", ("difference", "union", "intersect"))
    solver = _choice(args, "solver", "exact", ("exact", "float", "manifold"))
    m = o.modifiers.new(f"Bool {cutter.name}"[:63], "BOOLEAN")
    try:
        m.operation = kind.upper()
        m.object = cutter
        ids = {i.identifier for i in m.bl_rna.properties["solver"].enum_items}
        if solver.upper() not in ids:
            raise OpError(f"solver must be one of: {', '.join(sorted(i.lower() for i in ids))}")
        m.solver = solver.upper()
        before = len(o.data.polygons)
        if args.get("apply", True):
            with bpy.context.temp_override(active_object=o, object=o, selected_objects=[o]):
                bpy.ops.object.modifier_apply(modifier=m.name)
    except Exception:
        if m.name in o.modifiers:
            o.modifiers.remove(m)
        raise
    if args.get("hide_cutter", True):
        cutter.hide_render = True
        cutter.hide_set(True)
        cutter.display_type = "WIRE"
    out = {"object": o.name, "operation": kind, "applied": bool(args.get("apply", True)),
           "faces": [before, len(o.data.polygons)]}
    if out["applied"]:
        if args.get("clean", True):
            out["cleaned"] = _clean_boolean(o.data)
            out["faces"][1] = len(o.data.polygons)
        health = mesh_health(o.data)
        out["watertight"] = health["watertight"]
        if health["warnings"]:
            out["warnings"] = health["warnings"]
    return out


def _clean_boolean(me):
    """Merge coincident vertices and dissolve zero-area pieces a boolean can leave behind.

    Only removes geometry within 1e-6 of other geometry (in object units), so the shape does
    not change; without it such slivers break watertightness once the mesh is triangulated.
    """
    bm = bmesh.new()
    bm.from_mesh(me)
    try:
        v0 = len(bm.verts)
        bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=1e-6)
        bmesh.ops.dissolve_degenerate(bm, dist=1e-6, edges=bm.edges[:])
        removed = v0 - len(bm.verts)
        if removed:
            bm.to_mesh(me)
            me.update()
    finally:
        bm.free()
    return removed


def _tri_report(me):
    h = mesh_health(me)
    # Overrides mesh_info's polygon-level watertight: engines see triangles.
    out = {"watertight": h["watertight"], "degenerate_triangles": h["degenerate_triangles"]}
    if h["warnings"]:
        out["warnings"] = h["warnings"]
    return out


def op_mesh_info(args):
    o = _mesh(_name(args, "object"))
    bm = bmesh.new()
    bm.from_mesh(o.data)
    try:
        non_manifold = sum(1 for e in bm.edges if not e.is_manifold)
        boundary = sum(1 for e in bm.edges if e.is_boundary)
        loose = sum(1 for v in bm.verts if not v.link_edges)
        ngons = sum(1 for f in bm.faces if len(f.verts) > 4)
        tris = sum(len(f.verts) - 2 for f in bm.faces)
        zero = sum(1 for f in bm.faces if f.calc_area() < 1e-10)
        seams = sum(1 for e in bm.edges if e.seam)
        sharp = sum(1 for e in bm.edges if not e.smooth)
        vol = bm.calc_volume(signed=True) if non_manifold == 0 else None
    finally:
        bm.free()
    me = o.data
    bb = [o.matrix_world @ mathutils.Vector(c) for c in o.bound_box]
    return {"object": o.name, "verts": len(me.vertices), "edges": len(me.edges), "faces": len(me.polygons),
            "triangles": tris, "ngons": ngons, "non_manifold_edges": non_manifold, "boundary_edges": boundary,
            "loose_verts": loose, "zero_area_faces": zero, "watertight": non_manifold == 0,
            "normals_outward": None if vol is None else vol > 0, "seams": seams, "sharp_edges": sharp,
            "uv_layers": [u.name for u in me.uv_layers], "materials": [s.material.name if s.material else None for s in o.material_slots],
            **_tri_report(me),
            "bounds_min": [round(min(p[i] for p in bb), 4) for i in range(3)],
            "bounds_max": [round(max(p[i] for p in bb), 4) for i in range(3)]}


MAX_PRECISE_VERTS = 1_000_000
MAX_PRECISE_LOOPS = 6_000_000


def _precise_part(item):
    name = _name(item)
    co = item.get("co")
    idx = item.get("idx")
    sizes = item.get("sizes")
    if not (isinstance(co, list) and isinstance(idx, list) and isinstance(sizes, list)):
        raise OpError(f"{name}: co, idx and sizes must be lists")
    if len(co) % 3 or not 3 <= len(co) // 3 <= MAX_PRECISE_VERTS or len(idx) > MAX_PRECISE_LOOPS:
        raise OpError(f"{name}: mesh is empty or too large")
    if not all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and abs(x) <= 1e5 for x in co):
        raise OpError(f"{name}: coordinates must be finite and within 100 km")
    n = len(co) // 3
    if idx and not (all(isinstance(x, int) and not isinstance(x, bool) for x in idx) and min(idx) >= 0 and max(idx) < n):
        raise OpError(f"{name}: face indices out of range")
    if not all(isinstance(k, int) and not isinstance(k, bool) and 3 <= k <= 4096 for k in sizes) or sum(sizes) != len(idx):
        raise OpError(f"{name}: face sizes must be 3 or more and add up to the index count")
    faces, at = [], 0
    for k in sizes:
        faces.append(idx[at:at + k])
        at += k
    verts = [co[i:i + 3] for i in range(0, len(co), 3)]
    return name, verts, faces


def op_precise_place(args):
    """Put meshes built by the server's precision kernel into the scene, replacing same-named objects."""
    items = args.get("parts")
    if not isinstance(items, list) or not 1 <= len(items) <= 256:
        raise OpError("parts must list 1 to 256 meshes")
    parsed = [_precise_part(it) for it in items]  # validate everything before changing the scene
    coll = _scene().collection
    cname = args.get("collection")
    if cname is not None:
        cname = _name({"name": cname})
        coll = bpy.data.collections.get(cname)
        if coll is None:
            coll = bpy.data.collections.new(cname)
            _scene().collection.children.link(coll)
    out = []
    for name, verts, faces in parsed:
        old = bpy.data.objects.get(name)
        keep = None
        if old is not None:
            if old.type != "MESH":
                raise OpError(f"{name} exists and is not a mesh")
            keep = ([m for m in old.data.materials], list(old.users_collection))
            old_me = old.data
            bpy.data.objects.remove(old, do_unlink=True)
            if old_me.users == 0:
                bpy.data.meshes.remove(old_me)
        me = bpy.data.meshes.new(name)
        me.from_pydata(verts, [], faces)
        repaired = me.validate(clean_customdata=False)
        me.update()
        o = bpy.data.objects.new(name, me)
        if keep:
            for m in keep[0]:
                me.materials.append(m)
            for c in keep[1] or [coll]:
                c.objects.link(o)
        else:
            coll.objects.link(o)
        h = mesh_health(me)
        r = {"name": o.name, "verts": len(me.vertices), "faces": len(me.polygons), "watertight": h["watertight"]}
        if repaired:
            r["repaired"] = True
        if h.get("warnings"):
            r["warnings"] = h["warnings"]
        out.append(r)
    bpy.context.view_layer.update()
    return {"placed": out}


OPS = {
    "precise_place": op_precise_place,
    "mesh_edit": op_mesh_edit,
    "mesh_from_data": op_mesh_from_data,
    "curve_new": op_curve_new,
    "text_new": op_text_new,
    "convert": op_convert,
    "boolean": op_boolean,
    "mesh_info": op_mesh_info,
}
