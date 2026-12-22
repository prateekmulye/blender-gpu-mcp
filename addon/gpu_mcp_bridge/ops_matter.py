"""Natural motion: tell objects what they are made of, give the scene one set of
forces, and simulate everything together into plain keys. Plus a gyroscope that
measures how any object moves.

The solver is matter_math.py (numpy), the values are matter_table.py. The scene's
forces are JSON in scene["bgmcp_forces"], which other toolsets may read; an
object's matter is JSON in object["bgmcp_matter"]. Same rules as ops.py: bounded
arguments, everything checked before the scene changes, no eval/exec.
"""

import hashlib
import json
import math
import time

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

from . import matter_math as mm
from . import ops
from .matter_table import MATERIALS, PLACES
from .ops import OpError, _choice, _int, _name, _num, _obj, _scene, _vec
from .ops_anim import _channelbag

NOTE, FORCES = "bgmcp_matter", "bgmcp_forces"
WIND = "bgmcp wind"
KINDS = ("solid", "sheet", "soft", "strand", "plant", "grains", "still")
SIDES = ("top", "bottom", "x", "-x", "y", "-y", "z", "-z")
MAX_SOLIDS, MAX_GRAINS, MAX_SHEET, MAX_POINTS = 400, 5000, 2500, 12000
MAX_STRANDS, MAX_PLANTS, MAX_FRAMES, MAX_SAMPLES = 3000, 20000, 1000, 8_000_000
G = 9.80665


def _note(o):
    return json.loads(o[NOTE]) if NOTE in o else None


def _write(o, note):
    o[NOTE] = json.dumps(note, separators=(",", ":"))


def _round(v, n=3):
    return [round(float(x), n) for x in v] if hasattr(v, "__len__") else round(float(v), n)


# ------------------------------------------------------------- forces

def read_forces(sc=None):
    """The scene's forces, or what plain Blender settings say if nobody set any."""
    sc = sc or _scene()
    if FORCES in sc:
        d = json.loads(sc[FORCES])
    else:
        g = list(sc.gravity) if sc.use_gravity else [0, 0, 0]
        d = {"v": 1, "gravity": [[sc.frame_start, g]], "air": 1.204, "wind": [0, 0, 0], "gust": 0, "gust_size": 5, "seed": 0,
             "spin": [0, 0, 0], "spin_at": [0, 0, 0], "water": None}
    if not d["water"]:
        for o in sc.objects:  # a body of water another toolset made
            if "bgmcp_water" in o:
                try:
                    w = json.loads(o["bgmcp_water"])
                    d["water"] = {"level": float(w["level"]), "density": float(w.get("density", 998))}
                except (ValueError, KeyError, TypeError):
                    continue
                break
    return d


def _fps():
    r = _scene().render
    return r.fps / r.fps_base


def _forces(d, start):
    fps = _fps()
    return mm.Forces(gravity=[((f - start) / fps, g) for f, g in d["gravity"]], air=d["air"], wind=d["wind"], gust=d["gust"],
                     gust_size=d["gust_size"], seed=d["seed"], spin=d["spin"], spin_at=d["spin_at"], water=d["water"])


def op_forces(args):
    sc = _scene()
    if args.get("clear"):
        had = FORCES in sc
        if had:
            del sc[FORCES]
        _gravity_keys(sc, [[sc.frame_start, [0, 0, -G]]])
        _wind_field([0, 0, 0], 0, 0)
        return {"cleared": had}
    d = read_forces(sc)
    if "place" in args:
        g, air = PLACES[_choice(args, "place", "earth", tuple(PLACES))]
        d["gravity"], d["air"] = [[sc.frame_start, [0, 0, -g]]], air
        if air == 0:
            d["wind"] = [0, 0, 0]
    if "gravity" in args and "gravity_keys" in args:
        raise OpError("give gravity or gravity_keys, not both")
    if "gravity" in args:
        d["gravity"] = [[sc.frame_start, _vec(args, "gravity", None, -1000, 1000)]]
    if "gravity_keys" in args:
        rows = args["gravity_keys"]
        if not isinstance(rows, list) or not 1 <= len(rows) <= 64 or not all(isinstance(r, dict) and set(r) == {"frame", "gravity"} for r in rows):
            raise OpError("gravity_keys must list 1 to 64 of {frame, gravity}")
        d["gravity"] = [[_int(r, "frame", None, 0, 1048574), _vec(r, "gravity", None, -1000, 1000)] for r in rows]
        if any(b[0] <= a[0] for a, b in zip(d["gravity"], d["gravity"][1:])):
            raise OpError("gravity_keys must go forward in time")
    d["air"] = _num(args, "air", d["air"], 0, 100)
    d["wind"] = _vec(args, "wind", d["wind"], -150, 150)
    d["gust"] = _num(args, "gust", d["gust"], 0, 1)
    d["gust_size"] = _num(args, "gust_size", d["gust_size"], 0.05, 1000)
    d["seed"] = _int(args, "seed", d["seed"], 0, 2**31 - 1)
    if "spin_rpm" in args:
        d["spin"] = [x * math.pi / 30 for x in _vec(args, "spin_rpm", None, -600, 600)]
    d["spin_at"] = _vec(args, "spin_at", d["spin_at"])
    if "water_level" in args:
        v = args["water_level"]
        d["water"] = None if v is None else {"level": _num(args, "water_level", 0, -1e4, 1e4), "density": 998}
    if "water_density" in args:
        if not d["water"]:
            raise OpError("water_density needs a water_level")
        d["water"]["density"] = _num(args, "water_density", 998, 1, 20000)
    if d["gust"] and not any(d["wind"]):
        raise OpError("gust is a share of the wind speed, so set wind too")
    if any(d["wind"]) and not d["air"]:
        raise OpError("there is no wind without air: raise air or pick another place")
    sc[FORCES] = json.dumps(d, separators=(",", ":"))
    _gravity_keys(sc, d["gravity"])
    _wind_field(d["wind"], d["gust"], d["seed"])
    out = {k: d[k] for k in ("air", "wind", "gust", "water")}
    out["gravity"] = d["gravity"][0][1] if len(d["gravity"]) == 1 else d["gravity"]
    if any(d["spin"]):
        out["spin_rpm"] = _round([x * 30 / math.pi for x in d["spin"]], 4)
        w2 = sum(x * x for x in d["spin"])
        out["one_g_at_radius_m"] = round(G / w2, 2)
    stale = [o.name for o in sc.objects if NOTE in o and _note(o).get("baked")]
    if stale:
        out["bake_again"] = stale[:32]
    return out


def _gravity_keys(sc, rows):
    cb = _channelbag(sc)
    if cb is not None:
        for fc in [fc for fc in cb.fcurves if fc.data_path == "gravity"]:
            cb.fcurves.remove(fc)
    sc.use_gravity = True
    sc.gravity = rows[0][1]
    if len(rows) > 1:
        for f, g in rows:
            sc.gravity = g
            sc.keyframe_insert("gravity", frame=f)
        for fc in _channelbag(sc).fcurves:
            if fc.data_path == "gravity":
                for k in fc.keyframe_points:
                    k.interpolation = "LINEAR"


def _wind_field(wind, gust, seed):
    """Blender's own cloth, particles and smoke feel the same wind through this."""
    o = bpy.data.objects.get(WIND)
    speed = math.sqrt(sum(x * x for x in wind))
    if not speed:
        if o is not None:
            bpy.data.objects.remove(o, do_unlink=True)
        return
    if o is None:
        with bpy.context.temp_override(active_object=None, selected_objects=[]):
            bpy.ops.object.effector_add(type="WIND")
        o = bpy.context.view_layer.objects.active
        o.name = WIND
        o.empty_display_type = "SINGLE_ARROW"
        o.location = (0, 0, 0)
    o.rotation_mode = "XYZ"
    o.rotation_euler = Vector(wind).to_track_quat("Z", "Y").to_euler()
    o.field.strength, o.field.flow, o.field.noise, o.field.seed = speed, 1.0, min(10, gust * speed), max(1, seed % 128)


# ------------------------------------------------------------- matter

NUMBERS = (("density", 0.1, 30000), ("friction", 0, 2), ("bounce", 0, 1), ("rolling", 0, 1), ("stiffness", 0.001, 1000),
           ("damping", 0, 1000), ("thickness", 0.00001, 10), ("grain_size", 0.0002, 10))


def op_matter(args):
    names = args.get("objects")
    if not isinstance(names, list) or not 1 <= len(names) <= 256:
        raise OpError("objects must list 1 to 256 object names")
    objs = [_obj(_name({"n": n}, "n")) for n in names]
    for o in objs:
        if o.type != "MESH" or not len(o.data.vertices):
            raise OpError(f"{o.name} is not a mesh with points")
        if o.get("bgmcp_grains"):
            raise OpError(f"{o.name} is a pile the solver made; change {o['bgmcp_grains']} instead")
    if args.get("remove"):
        n = 0
        for o in objs:
            if NOTE in o:
                _restore(o)
                del o[NOTE]
                n += 1
        return {"removed": n}
    mat = _choice(args, "material", None, tuple(MATERIALS))
    row = MATERIALS[mat]
    kind = _choice(args, "behaves", row["behaves"], KINDS)
    if kind in ("sheet",) and "weight" not in row and "thickness" not in args:
        raise OpError(f"{mat} has no usual thickness: give thickness in meters to use it as a sheet")
    if kind == "soft" and row["young"] <= 0:
        raise OpError(f"{mat} is a fabric, not a solid lump: use flesh, jelly, sponge or soft_rubber for soft things")
    if kind in ("strand", "plant") and row["young"] <= 0:
        raise OpError(f"{mat} cannot be a {kind}: use hair, rope, wire, cable, grass, stem or tree")
    note = {"v": 1, "material": mat, "behaves": kind}
    for key, lo, hi in NUMBERS:
        if key in args:
            note[key] = _num(args, key, None, lo, hi)
    if "velocity" in args:
        note["velocity"] = _vec(args, "velocity", None, -3000, 3000)
    if "spin_dps" in args:
        note["spin"] = [math.radians(x) for x in _vec(args, "spin_dps", None, -200000, 200000)]
    if "release" in args:
        if kind != "solid":
            raise OpError("release is for solids; hold is for the rest")
        note["release"] = _int(args, "release", None, 0, 1048574)
        if "velocity" in args or "spin_dps" in args:
            raise OpError("a released solid keeps the speed of its own animation: leave out velocity and spin_dps")
    if "hold" in args:
        h = args["hold"]
        if h != "none" and kind not in ("sheet", "soft", "strand"):
            raise OpError("hold is for sheets, soft things and strands; use pivot for solids")
        if h not in (*SIDES, "none", "root", "both_ends"):
            for o in objs:
                if not isinstance(h, str) or o.vertex_groups.get(h) is None:
                    raise OpError(f"hold must be one of {', '.join(SIDES)}, root, both_ends, none, or a vertex group of {o.name}")
        note["hold"] = h
    note["hold_depth"] = _num(args, "hold_depth", 0.03, 0.0001, 1)
    if "on" in args:
        on = _obj(_name(args, "on"))
        if on in objs:
            raise OpError("on must be another object")
        if kind not in ("sheet", "soft", "strand"):
            raise OpError("on says what a sheet, soft thing or strand is fixed to; use pivot for solids")
        note["on"] = on.name
        note.setdefault("hold", "root" if kind == "strand" else "top")
    if "pivot" in args:
        if kind != "solid":
            raise OpError("pivot is for solids; use hold for the rest")
        note["pivot"] = _vec(args, "pivot", None)
        if "pivot_to" in args:
            to = _obj(_name(args, "pivot_to"))
            if to in objs:
                raise OpError("pivot_to must be another object")
            note["pivot_to"] = to.name
    elif "pivot_to" in args:
        raise OpError("pivot_to needs a pivot point")
    note["detail"] = _int(args, "detail", {"strand": 10}.get(kind, 8), 3, 24)
    note["seed"] = _int(args, "seed", 0, 0, 2**31 - 1)
    if "grain_shape" in args:
        gs = _obj(_name(args, "grain_shape"))
        if gs.type != "MESH" or gs in objs:
            raise OpError("grain_shape must be another mesh")
        note["grain_shape"] = gs.name
    if "leaves" in args:
        note["leaves"] = bool(args["leaves"])
    for o in objs:
        _check(o, kind)
    look = args.get("look")
    for o in objs:
        if NOTE in o:
            _restore(o)
        _write(o, note)
    painted = [o for o in objs if (look is True or (look is None and not any(s.material for s in o.material_slots)))]
    if painted:
        _look(painted, mat, row["look"])
    out = {"objects": [o.name for o in objs], "material": mat, "behaves": kind, "organic": row["organic"],
           "looks_like": f"matter {mat}" if painted else None}
    out.update({k: row[k] for k in ("density", "friction", "bounce") if kind in ("solid", "grains") and k not in note})
    if kind == "solid":
        out["mass_kg"] = {o.name: float(f"{_solid(o, note)['mass']:.4g}") for o in objs[:32]}
    return out


def _check(o, kind):
    if any(abs(x) > 1e-9 for x in (*o.delta_location, *o.delta_rotation_euler)) or any(abs(x - 1) > 1e-9 for x in o.delta_scale):
        raise OpError(f"{o.name} has delta transforms; apply them first")
    m = o.matrix_world
    _loc, rot, sc = m.decompose()
    if (Matrix.LocRotScale(m.translation, rot, sc) - m).to_3x3().median_scale > 1e-4 or min(abs(x) for x in sc) < 1e-9:
        raise OpError(f"{o.name} is sheared or flattened by its scale; apply the scale first")
    if kind in ("sheet", "soft", "strand", "plant"):
        baked = (_note(o) or {}).get("baked")
        if o.data.shape_keys and not baked:
            raise OpError(f"{o.name} already has shape keys; use a copy without them")
        if o.data.users > 1:
            raise OpError(f"{o.name} shares its mesh with another object; make it single-user first")
        if kind == "sheet":
            if len(o.data.vertices) > MAX_SHEET:
                raise OpError(f"{o.name} has {len(o.data.vertices)} points; a sheet takes up to {MAX_SHEET} "
                              "(simulate it coarse and add a subdivision modifier after)")
            if not len(o.data.polygons):
                raise OpError(f"{o.name} has no faces")
            if len(o.data.polygons) < 8:
                raise OpError(f"{o.name} has only {len(o.data.polygons)} faces, so it cannot fold: subdivide it (30 x 30 is a good start)")


def _look(objs, mat, layer):
    name = f"matter {mat}"
    m = bpy.data.materials.get(name)
    if m is None:
        ops.OPS["surface_material"]({"objects": [objs[0].name], "material": name, "layers": [layer]})
        m = bpy.data.materials[name]
    for o in objs:
        if o.material_slots:
            o.material_slots[0].link = "DATA" if o.data.users == 1 else o.material_slots[0].link
            o.material_slots[0].material = m
        else:
            o.data.materials.append(m)


def _of(note, key, default=None):
    return note.get(key, MATERIALS[note["material"]].get(key, default))


# ------------------------------------------------------------- undoing a bake

def _drop_curves(idb, paths):
    cb = _channelbag(idb)
    if cb is not None:
        for fc in [fc for fc in cb.fcurves if fc.data_path in paths]:
            cb.fcurves.remove(fc)


def _restore(o):
    """Put an object back to how it was before it was baked."""
    note = _note(o)
    b = note.pop("baked", None)
    if not b:
        return False
    if b["as"] == "keys":
        act = o.animation_data.action if o.animation_data else None
        if act is not None and act.get("bgmcp_matter"):
            o.animation_data.action = None
            if act.users == 0:
                bpy.data.actions.remove(act)
        old = bpy.data.actions.get(b["action"]) if b.get("action") else None
        if old is not None:
            o.animation_data_create()
            o.animation_data.action = old
            old.use_fake_user = b["fake"]
        o.rotation_mode = b["mode"]
        o.location, o.scale = b["loc"], b["scale"]
        if b["mode"] == "QUATERNION":
            o.rotation_quaternion = b["rot"]
        elif b["mode"] == "AXIS_ANGLE":
            o.rotation_axis_angle = b["rot"]
        else:
            o.rotation_euler = b["rot"]
    elif b["as"] == "shapes":
        key = o.data.shape_keys
        if key is not None:
            act = key.animation_data.action if key.animation_data else None
            o.shape_key_clear()
            if act is not None and act.users == 0:
                bpy.data.actions.remove(act)
        for n in b.get("muted", []):
            m = o.modifiers.get(n)
            if m:
                m.show_viewport = m.show_render = True
    else:
        pile = bpy.data.objects.get(b["pile"])
        if pile is not None and pile.get("bgmcp_grains"):
            me = pile.data
            acts = [me.shape_keys.animation_data.action] if me.shape_keys and me.shape_keys.animation_data else []
            groups = [m.node_group for m in pile.modifiers if m.type == "NODES" and m.node_group]
            bpy.data.objects.remove(pile, do_unlink=True)
            bpy.data.meshes.remove(me)
            for x, kind in [(a, bpy.data.actions) for a in acts if a] + [(g, bpy.data.node_groups) for g in groups]:
                if x.users == 0:
                    kind.remove(x)
        o.hide_render, o.hide_viewport = b["hidden"]
    _write(o, note)
    return True


# ------------------------------------------------------------- shapes from meshes

def _tris(me):
    me.calc_loop_triangles()
    tri = np.empty(len(me.loop_triangles) * 3, np.int32)
    me.loop_triangles.foreach_get("vertices", tri)
    return _ordered(tri.reshape(-1, 3).astype(int))


def _ordered(t):
    """Triangles in an order of our own: the same mesh can list its faces differently in another session."""
    t = np.take_along_axis(t, (t.argmin(1)[:, None] + np.arange(3)) % 3, 1)
    return t[np.lexsort(t.T[::-1])]


def _recut(me):
    """The same triangles with every four-sided face cut along its other diagonal."""
    if not any(len(p.vertices) == 4 for p in me.polygons):
        return None
    out = [tuple(t.vertices) for t in me.loop_triangles]
    done = set()
    for k, t in enumerate(me.loop_triangles):
        q = me.polygons[t.polygon_index].vertices
        if len(q) == 4 and t.polygon_index not in done:
            done.add(t.polygon_index)
            a, b, c, d = q
            cut = {a, c} <= set(out[k]) and {a, c} <= set(out[k + 1])
            out[k], out[k + 1] = ((a, b, d), (b, c, d)) if cut else ((a, b, c), (a, c, d))
    return _ordered(np.array(out))


def _points(me):
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", co)
    return co.reshape(-1, 3).astype(float)


def _frame(m):
    """Location, rotation matrix and scale of a world matrix."""
    loc, rot, sc = m.decompose()
    return np.array(loc), np.array(rot.to_matrix()), np.array(sc)


def _surface(o):
    """Points and triangles after modifiers, in meters, turned like the object at rotation zero."""
    ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
    me = ev.to_mesh()
    try:
        co, tri = _points(me), _tris(me)
    finally:
        ev.to_mesh_clear()
    sc = _frame(o.matrix_world)[2]
    if np.prod(sc) < 0:
        tri = tri[:, ::-1]
    return co * sc, tri


def _open_edges(tri):
    e = np.sort(np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]]), 1)
    _, n = np.unique(e, axis=0, return_counts=True)
    return int((n != 2).sum())


def _thicken(co, tri, t):
    bm = bmesh.new()
    try:
        vs = [bm.verts.new(c) for c in co.tolist()]
        for f in tri.tolist():
            try:
                bm.faces.new([vs[i] for i in f])
            except ValueError:
                continue  # the same face twice
        bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
        bmesh.ops.solidify(bm, geom=list(bm.faces), thickness=t)
        bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
        bm.verts.index_update()
        c = np.array([v.co for v in bm.verts])
        t3 = np.array([[l.vert.index for l in f] for f in bm.calc_loop_triangles()])
    finally:
        bm.free()
    c, t3 = _settle(c, t3)
    return c - (c.max(0) + c.min(0)) / 2 + (co.max(0) + co.min(0)) / 2, t3


def _hull(co):
    bm = bmesh.new()
    try:
        for c in co.tolist():
            bm.verts.new(c)
        r = bmesh.ops.convex_hull(bm, input=list(bm.verts))
        drop = sorted({v for v in (*r["geom_interior"], *r["geom_unused"]) if isinstance(v, bmesh.types.BMVert)}, key=lambda v: v.index)
        bmesh.ops.delete(bm, geom=drop, context="VERTS")
        bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
        bm.verts.index_update()
        p = np.array([v.co for v in bm.verts]).reshape(-1, 3)
        t = np.array([[v.index for v in f.verts] for f in bm.faces if len(f.verts) == 3], int).reshape(-1, 3)
    finally:
        bm.free()
    return _settle(p, t)


def _settle(p, t):
    """Blender lists new points and faces in an order that changes from run to run; ours must not."""
    order = np.lexsort(p.T[::-1])
    return p[order], _ordered(np.argsort(order)[t])


def _planes(p, t):
    n = np.cross(p[t[:, 1]] - p[t[:, 0]], p[t[:, 2]] - p[t[:, 0]])
    area = np.linalg.norm(n, axis=1)
    keep = area > 1e-9 * area.max()
    n, t, area = n[keep] / area[keep][:, None], t[keep], area[keep]
    if ((p[t[:, 0]] - p.mean(0)) * n).sum() < 0:
        n = -n
    N = []
    left = np.ones(len(n), bool)
    for k in np.argsort(-np.round(area / area.max(), 5), kind="stable"):  # one plane for each flat side
        if left[k]:
            same = left & (n @ n[k] > 0.99985)
            left &= ~same
            N.append(mm.unit((n[same] * area[same][:, None]).sum(0)))
    N = np.round(np.array(N), 9)
    N = N[np.lexsort(N.T[::-1])]
    return N, (p @ N.T).max(0)


def _distance_grid(co, tri, cells, sheet=False):
    """Signed distance to a mesh on a grid."""
    lo, hi = co.min(0), co.max(0)
    cell = float((hi - lo).max()) / cells
    lo, hi = lo - 2 * cell, hi + 2 * cell
    shape = np.ceil((hi - lo) / cell).astype(int) + 1
    tree = BVHTree.FromPolygons(co.tolist(), tri.tolist())
    near, ray = tree.find_nearest, tree.ray_cast
    ax = [lo[i] + cell * np.arange(shape[i]) for i in range(3)]
    g = np.empty(shape, np.float32)
    up = Vector((0.0123, 0.0071, 1)).normalized()
    for i, x in enumerate(ax[0].tolist()):
        for j, y in enumerate(ax[1].tolist()):
            for k, z in enumerate(ax[2].tolist()):
                p = Vector((x, y, z))
                q, n, _f, d = near(p)
                s = (p - q).dot(n)
                if not sheet and abs(s) < 0.7 * d:  # near a sharp edge one face cannot tell in from out
                    c, at = 0, p
                    while c < 64:
                        h = ray(at, up)
                        if h[0] is None:
                            break
                        c, at = c + 1, h[0] + up * (cell * 1e-3)
                    s = -1 if c % 2 else 1
                g[i, j, k] = d if s >= 0 else -d
    return g.astype(float), lo, cell


def _shape(co, tri, volume, moves, axes):
    """The solver's shape for a closed mesh whose origin is its centre of mass and whose
    principal axes are the world's."""
    hp, ht = _hull(co)
    r = np.linalg.norm(hp, axis=1)
    hv = mm.mass_properties(hp, ht)[0]
    solid = abs(volume) / max(abs(hv), 1e-30)
    if solid > 0.94 and len(hp) >= 40 and r.min() > 0.97 * r.max() and abs(volume) > 0.9 * 4 / 3 * math.pi * r.max() ** 3:
        return mm.Shape("sphere", np.empty((0, 3)), float((3 * abs(volume) / 4 / math.pi) ** (1 / 3)))
    if solid > 0.96:
        for a in range(3):
            q = np.delete(hp, a, 1)
            rad = np.linalg.norm(q, axis=1)
            half = (hp[:, a].max() - hp[:, a].min()) / 2
            rim = rad > 0.985 * rad.max()
            if rim.sum() >= 24 and abs(hv) > 0.955 * math.pi * rad.max() ** 2 * 2 * half and abs(hp[:, a].max() - half) < 0.02 * half + 1e-9:
                return mm.Shape("cylinder", np.empty((0, 3)), float(rad.max()), half=float(half), axis=a)
        if len(hp) > 60:
            hp, ht = _hull(hp[mm.farthest(hp, 60)])
        N, D = _planes(hp, ht)
        pts = [hp]
        if len(hp) <= 24:  # crossed edges touch between corners
            nf = np.cross(hp[ht[:, 1]] - hp[ht[:, 0]], hp[ht[:, 2]] - hp[ht[:, 0]])
            nf /= np.maximum(np.linalg.norm(nf, axis=1), 1e-30)[:, None]
            ed = {}
            for f, t in enumerate(ht.tolist()):
                for a, b in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0])):
                    ed.setdefault((min(a, b), max(a, b)), []).append(f)
            for (a, b), fs in ed.items():
                if len(fs) == 2 and float(nf[fs[0]] @ nf[fs[1]]) < 0.999:
                    pts.append(hp[a] + (hp[b] - hp[a]) * np.linspace(0, 1, 9)[1:-1, None])
        return mm.Shape("convex", np.concatenate(pts)[:500], planes=(N, D))
    g, lo, cell = _distance_grid(co, tri, 36 if moves else 72)
    v = np.unique(tri)
    pts = co[v]
    mid = (co[tri[:, 0]] + co[tri[:, 1]] + co[tri[:, 2]]) / 3
    pts = np.concatenate([pts[mm.farthest(pts, 160)], mid[mm.farthest(mid, 80)]])
    return mm.Shape("sdf", pts, grid=g, origin=lo, cell=cell)


def _solid(o, note, moves=True):
    """Mass, inertia, frame and surface of one object as a rigid thing."""
    co, tri = _surface(o)
    if not len(tri):
        raise OpError(f"{o.name} has no faces")
    ext = co.max(0) - co.min(0)
    if _open_edges(tri):
        co, tri = _thicken(co, tri, _of(note, "thickness", None) or max(ext) * 0.01)
        if _open_edges(tri):
            raise OpError(f"{o.name} is not a closed solid or a clean sheet: check it with mesh_health and close its holes")
    vol, center, inertia = mm.mass_properties(co, tri)
    if vol < 0:
        tri, vol, inertia = tri[:, ::-1], -vol, -inertia
    if vol < 1e-15:
        raise OpError(f"{o.name} encloses no volume")
    ev, ax = np.linalg.eigh(inertia)
    ax = ax * np.where(ax[abs(ax).argmax(0), range(3)] < 0, -1, 1)
    if np.linalg.det(ax) < 0:
        ax[:, 2] = -ax[:, 2]
    if ev[2] - ev[0] < 1e-6 * ev[2]:
        ax = np.eye(3)
        ev = np.diag(inertia)
    body = (co - center) @ ax
    rho = _of(note, "density")
    e = np.sort(body.max(0) - body.min(0))
    out = dict(mass=rho * vol, inertia=np.maximum(ev, 1e-30) * rho, center=center, axes=ax, volume=vol)
    if moves is None:
        return out
    out["shape"] = _shape(body, tri, vol, moves, ax)
    a, b, c = body[tri[:, 0]], body[tri[:, 1]], body[tri[:, 2]]
    n = np.cross(b - a, c - a)
    area = np.linalg.norm(n, axis=1) / 2
    ok = area > 1e-14
    a, b, c, n, area = a[ok], b[ok], c[ok], n[ok] / (2 * area[ok])[:, None], area[ok]
    count = np.clip(np.round(area / area.sum() * 240), 1, 60).astype(int) if len(area) <= 240 else np.ones(len(area), int)
    row = np.repeat(np.arange(len(area)), count)
    k = np.arange(len(row)) - np.repeat(np.cumsum(count) - count, count)
    u, v = np.modf((k + 0.5) * 0.7548776662)[0], np.modf((k + 0.5) * 0.5698402910)[0]  # evenly spread, not random
    one = count[row] == 1
    u, v = np.where(one, 1 / 3, u), np.where(one, 1 / 3, v)
    fold = u + v > 1
    u, v = np.where(fold, 1 - u, u), np.where(fold, 1 - v, v)
    pts, nor, ar = a[row] + (b - a)[row] * u[:, None] + (c - a)[row] * v[:, None], n[row], (area / count)[row]
    if len(ar) > 600:
        pick = np.linspace(0, len(ar) - 1, 600).astype(int)
        pts, nor, ar = pts[pick], nor[pick], ar[pick] * ar.sum() / ar[pick].sum()
    out["panels"] = (pts, nor, ar)
    out["thin"] = float(np.clip(1 - 2 * e[0] / max(e[1], 1e-12), 0, 1))
    k = 8
    lo, hi = body.min(0), body.max(0)
    q = (np.stack(np.meshgrid(*[np.arange(k)] * 3, indexing="ij"), -1).reshape(-1, 3) + 0.5) / k * (hi - lo) + lo
    q = q[out["shape"].distance(q, 0.0)[0] < 0]
    if len(q) < 8:
        q = np.zeros((1, 3))
    q = q - q.mean(0)  # so that a floating thing has its weight and its lift in the same place when under water
    out["float"] = (q, np.full(len(q), vol / len(q)), float((hi - lo).max() / k))
    return out


def _still(o, note):
    """A thing that does not give way: each loose part becomes its own shape."""
    co, tri = _surface(o)
    if not len(tri):
        raise OpError(f"{o.name} has no faces")
    flat = False
    parts = []
    lab = _islands(len(co), np.concatenate([tri[:, :2], tri[:, 1:]]))
    ids = np.unique(lab[tri[:, 0]])
    if len(ids) > 200:
        raise OpError(f"{o.name} has {len(ids)} loose parts; still things take up to 200 (join or remesh it)")
    R = _frame(o.matrix_world)[1]
    for k in ids:
        t = tri[lab[tri[:, 0]] == k]
        used, inv = np.unique(t, return_inverse=True)
        c, t = co[used], inv.reshape(-1, 3)
        if _open_edges(t):
            n = np.cross(c[t[:, 1]] - c[t[:, 0]], c[t[:, 2]] - c[t[:, 0]])
            mean = n.sum(0) / max(np.linalg.norm(n.sum(0)), 1e-30)
            if (R @ mean)[2] < -0.3:  # a floor drawn upside down still holds things up
                t, mean = t[:, ::-1], -mean
            off = (c - c.mean(0)) @ mean
            if abs(off).max() < 1e-4 * np.ptp(c, 0).max():  # a flat floor or wall: solid behind its face
                deep = max(0.2, 0.05 * float(np.ptp(c, 0).max()))
                hp, ht = _hull(np.concatenate([c, c - mean * deep]))
                mid = hp.mean(0)
                parts.append((mm.Shape("convex", hp - mid, planes=_planes(hp - mid, ht)), mid))
                continue
            flat = True
            mid = (c.max(0) + c.min(0)) / 2
            g, lo, cell = _distance_grid(c - mid, t, 72, sheet=True)
            g = np.maximum(g, -4 * cell)
            parts.append((mm.Shape("sdf", (c - mid)[mm.farthest(c, 200)], grid=g, origin=lo, cell=cell), mid))
            continue
        vol, center, _i = mm.mass_properties(c, t)
        if vol < 0:
            t = t[:, ::-1]
        s = _shape(c - center, t, abs(vol), False, None)
        parts.append((s, center))
    return parts, flat


def _islands(n, ij):
    lab = np.arange(n)
    while True:
        a, b = lab[ij[:, 0]], lab[ij[:, 1]]
        m = np.minimum(a, b)
        new = lab.copy()
        np.minimum.at(new, a, m)
        np.minimum.at(new, b, m)
        new = new[new]
        if (new == lab).all():
            return lab
        lab = new


# ------------------------------------------------------------- building soft things, strands, plants, grains

def _held(o, note, world, default):
    """Which points are held still (or carried by `on` or by the object's own animation)."""
    h = note.get("hold", default)
    n = len(world)
    if h in ("none", None):
        return np.zeros(n, bool)
    vg = o.vertex_groups.get(h)
    if vg is not None:
        i = vg.index
        return np.array([any(g.group == i and g.weight >= 0.5 for g in v.groups) for v in o.data.vertices])
    if h in ("root", "both_ends"):
        h = "top"
    h = {"top": "z", "bottom": "-z"}.get(h, h)
    v = world[:, "xyz".index(h[-1])] * (-1 if h[0] == "-" else 1)
    return v >= v.max() - max(note["hold_depth"] * np.ptp(v), 1e-6)


def _cage(co, tri, cells):
    """Tetrahedra filling a closed mesh. Returns (nodes, tets, per point: tet and its four weights)."""
    ext = np.ptp(co, 0)
    s = float(ext.max()) / cells
    lo = (co.max(0) + co.min(0)) / 2 - np.ceil(ext / s) * s / 2
    dim = np.maximum(np.ceil(ext / s - 1e-6).astype(int), 1)
    tree = BVHTree.FromPolygons(co.tolist(), tri.tolist())
    up = Vector((0.0123, 0.0071, 1)).normalized()

    def inside(p):
        n, at = 0, Vector(p)
        while n < 64:
            h = tree.ray_cast(at, up)
            if h[0] is None:
                break
            n, at = n + 1, h[0] + up * (s * 1e-4)
        return n % 2 == 1

    full = np.zeros(dim, bool)
    for i in np.ndindex(*dim):
        c = lo + (np.array(i) + 0.5) * s
        full[i] = inside(c) or sum(inside(c + s * 0.3 * np.array(d)) for d in ((1, 1, 1), (-1, -1, 1), (1, -1, -1), (-1, 1, -1))) >= 2
    if not full.any():
        raise OpError("it is too thin to fill: raise detail, or let it behave as a sheet")
    cube = np.argwhere(full)
    nd = dim + 1
    code = lambda q: (q[..., 0] * nd[1] + q[..., 1]) * nd[2] + q[..., 2]  # noqa: E731
    corner = np.array([[b >> 2 & 1, b >> 1 & 1, b & 1] for b in range(8)])
    c = code(cube[:, None] + corner)
    odd = cube.sum(1) % 2 == 1
    split = (np.array([[0, 4, 2, 1], [6, 2, 4, 7], [5, 4, 7, 1], [3, 2, 1, 7], [4, 2, 1, 7]]),
             np.array([[4, 0, 5, 6], [2, 0, 6, 3], [1, 0, 3, 5], [7, 3, 6, 5], [0, 3, 5, 6]]))
    tets = np.concatenate([c[~odd][:, split[0]].reshape(-1, 4), c[odd][:, split[1]].reshape(-1, 4)])
    used, inv = np.unique(tets, return_inverse=True)
    tets = inv.reshape(-1, 4)
    grid = np.stack([used // (nd[1] * nd[2]), used // nd[2] % nd[1], used % nd[2]], 1)
    x = lo + grid * s
    vol = lambda x: np.linalg.det(np.stack([x[tets[:, k]] - x[tets[:, 0]] for k in (1, 2, 3)], -1)) / 6  # noqa: E731
    v0 = vol(x)
    tets[v0 < 0] = tets[v0 < 0][:, [0, 2, 1, 3]]
    v0 = abs(v0)
    # Pull the outer nodes onto the real surface, as far as no tetrahedron gets squashed.
    f = np.sort(np.concatenate([tets[:, k] for k in ([1, 2, 3], [0, 2, 3], [0, 1, 3], [0, 1, 2])]), 1)
    uf, cnt = np.unique(f, axis=0, return_counts=True)
    rim = np.unique(uf[cnt == 1])
    move = np.zeros_like(x)
    for i in rim.tolist():
        q = tree.find_nearest(Vector(x[i]))[0]
        d = np.array(q) - x[i]
        le = np.linalg.norm(d)
        move[i] = d * min(1, 0.7 * s / max(le, 1e-30))
    for _ in range(20):
        bad = vol(x + move) < 0.15 * v0
        if not bad.any():
            break
        move[np.unique(tets[bad])] *= 0.6
    else:
        move[:] = 0
    x = x + move
    # Each point of the visible mesh rides in its nearest tetrahedron.
    mid = x[tets].mean(1)
    inv = np.linalg.inv(np.stack([x[tets[:, k]] - x[tets[:, 0]] for k in (1, 2, 3)], -1))
    home, weight = np.empty(len(co), int), np.empty((len(co), 4))
    for a in range(0, len(co), 512):
        p = co[a:a + 512]
        d = np.linalg.norm(p[:, None] - mid[None], axis=2)
        near = np.argsort(d, axis=1, kind="stable")[:, :24]
        b = np.einsum("pkij,pkj->pki", inv[near], p[:, None] - x[tets[near, 0]])
        w = np.concatenate([1 - b.sum(2, keepdims=True), b], 2)
        best = w.min(2).argmax(1)
        home[a:a + 512] = near[np.arange(len(p)), best]
        weight[a:a + 512] = w[np.arange(len(p)), best]
    # Faces of the outside, for wind and water.
    out = uf[cnt == 1]
    return x, tets, home, weight, out, s


def _lines(co, edges, lab, toward, n):
    """Centre lines of tube- or ribbon-like islands: (points (S, n, 3), row, place along of each vertex)."""
    count = len(co)
    order = np.argsort(lab, kind="stable")
    ids, first = np.unique(lab[order], return_index=True)
    row = np.searchsorted(ids, lab)
    near = np.full(len(ids), np.inf)
    np.minimum.at(near, row, toward)
    size = np.maximum.reduceat(toward[order], first) - near
    seed = toward <= near[row] + np.maximum(0.02 * size[row], 1e-9)
    dist = np.where(seed, 0.0, np.inf)
    le = np.linalg.norm(co[edges[:, 0]] - co[edges[:, 1]], axis=1)
    i, j = edges.T
    for _ in range(count):  # how far along the surface each point is from the root end
        new = dist.copy()
        np.minimum.at(new, j, dist[i] + le)
        np.minimum.at(new, i, dist[j] + le)
        same = (new == dist).all()
        dist = new
        if same:
            break
    far = np.zeros(len(ids))
    np.maximum.at(far, row, dist)
    s = dist / np.maximum(far[row], 1e-30)
    pts = np.empty((len(ids), n, 3))
    last = np.r_[first[1:], len(order)]
    for r in range(len(ids)):
        v = order[first[r]:last[r]]
        o2 = v[np.argsort(s[v], kind="stable")]
        sv, cv = s[o2], co[o2]
        lev, inv = np.unique(np.round(sv, 3), return_inverse=True)  # rings of a tube share a level
        c = np.stack([np.bincount(inv, cv[:, k]) for k in range(3)], 1) / np.bincount(inv)[:, None]
        cut = np.r_[0, np.cumsum(np.linalg.norm(np.diff(c, axis=0), axis=1))]
        if len(c) < 2 or cut[-1] < 1e-12:
            raise OpError("one of its parts has no length: strands and plants need long, thin parts")
        t = np.linspace(0, cut[-1], n)
        pts[r] = np.stack([np.interp(t, cut, c[:, k]) for k in range(3)], 1)
        s[o2] = np.interp(np.round(sv, 3), lev, cut / cut[-1])
    return pts, row, s


def _edges_of(me):
    e = np.empty(len(me.edges) * 2, np.int32)
    me.edges.foreach_get("vertices", e)
    e = np.sort(e.reshape(-1, 2).astype(int), 1)
    e = e[np.lexsort(e.T[::-1])]
    if not len(e):
        raise OpError("it has no edges")
    return e


def _plant(o, note, world):
    """Bending beams from the loose parts of a plant."""
    me = o.data
    lab = _islands(len(world), _edges_of(me))
    ids, row, count = np.unique(lab, return_inverse=True, return_counts=True)
    n = len(ids)
    if n > MAX_PLANTS:
        raise OpError(f"{o.name} has {n} loose parts; plants take up to {MAX_PLANTS}")
    low, high = np.full(n, np.inf), np.full(n, -np.inf)
    np.minimum.at(low, row, world[:, 2])
    np.maximum.at(high, row, world[:, 2])
    tall = high - low
    leaf = np.zeros(n, bool)
    if note.get("leaves", True) and n > 1:
        big = tall > 0.5 * tall.max()
        leaf = ~big & (low > low.min() + 0.08 * tall.max())
        if not big.any():
            leaf[:] = False
    root = np.flatnonzero(~leaf)
    base = np.empty((n, 3))
    parent = np.full(n, -1)
    if leaf.any():
        wood = np.flatnonzero(~leaf[row])
        tree = mm_tree(world[wood])
    order = np.argsort(row, kind="stable")
    first = np.cumsum(count) - count
    axis, length, wide, thin = np.empty((n, 3)), np.empty(n), np.empty(n), np.empty(n)
    for k in range(n):
        v = order[first[k]:first[k] + count[k]]
        c = world[v]
        if leaf[k]:
            hit = [tree.find(Vector(p)) for p in (c if len(c) <= 24 else c[mm.farthest(c, 24)])]
            b = min(range(len(hit)), key=lambda i: hit[i][2])
            at = wood[hit[b][1]]
            parent[k] = row[at]
            d = np.linalg.norm(c - world[at], axis=1)
            base[k] = c[d <= d.min() + 0.05 * np.ptp(d)].mean(0)
        else:
            base[k] = c[c[:, 2] <= low[k] + 0.03 * tall[k] + 1e-9].mean(0)
        d = np.linalg.norm(c - base[k], axis=1)
        tip = c[d >= d.max() - 0.03 * np.ptp(d) - 1e-9].mean(0)
        a = tip - base[k]
        length[k] = max(np.linalg.norm(a), 1e-6)
        axis[k] = a / length[k]
        z = (c - base[k]) @ axis[k]
        stem = c[z < 0.35 * length[k]] if not leaf[k] and count[k] > 40 else c  # above that a trunk is mostly branches
        q = stem - base[k] - np.outer((stem - base[k]) @ axis[k], axis[k])
        q = q - q.mean(0)
        ev = np.sort(np.linalg.eigvalsh(q.T @ q / len(q)))[1:]
        wide[k], thin[k] = np.sqrt(np.maximum(ev[::-1], 0)) * 2
    t = _of(note, "thickness", 0.0005)
    rho, E = _of(note, "density"), _of(note, "young") * note.get("stiffness", 1)
    wide = np.maximum(wide * 1.4, t)
    thin = thin * 1.4
    flat = thin < 0.35 * wide  # a blade or leaf: its own thickness, creased so it stands
    thin = np.where(flat, np.maximum(thin, t), thin)
    area = np.where(flat, wide * thin, math.pi / 4 * wide * thin)
    inertia = np.where(flat, wide * thin ** 3 / 12, math.pi / 64 * wide * thin ** 3)
    line = rho * area
    extra_a, extra_m = np.zeros(n), np.zeros(n)
    if leaf.any():
        kid = np.flatnonzero(leaf)
        np.add.at(extra_a, parent[kid], 0.25 * wide[kid] * length[kid])  # leaves shade one another and fold back
        np.add.at(extra_m, parent[kid], line[kid] * length[kid])
    P = mm.Plants(base, axis, length, wide, E * inertia, line, _of(note, "damping"), parent, extra_a, extra_m)
    along = np.einsum("ij,ij->i", world - base[row], axis[row]) / length[row]
    off = world - base[row] - axis[row] * (along * length[row])[:, None]
    along = np.where(along < 0, 0, along)
    return P, row, along, off, {"parts": n, "rooted": len(root), "leaves": int(leaf.sum()), "sways_hz": _round([np.median(P.hz()[root])], 2)[0]}


def mm_tree(p):
    from mathutils.kdtree import KDTree
    t = KDTree(len(p))
    for i, c in enumerate(p.tolist()):
        t.insert(c, i)
    t.balance()
    return t


def _pile(o, note):
    """Places for grains inside a mesh."""
    co, tri = _surface(o)
    loc, R, _s = _frame(o.matrix_world)
    if _open_edges(tri):
        raise OpError(f"{o.name} must be a closed mesh to be filled with grains")
    vol = abs(mm.mass_properties(co, tri)[0])
    d = note.get("grain_size") or (vol * 0.55 / 800 * 6 / math.pi) ** (1 / 3)
    rng = np.random.Generator(np.random.PCG64(note["seed"]))
    a = d * 1.06
    lo, hi = co.min(0), co.max(0)
    if np.prod((hi - lo) / a) > 40 * MAX_GRAINS:
        raise OpError(f"grain_size {d:g} m would need far more than {MAX_GRAINS} grains in {o.name}: use bigger grains or a smaller heap")
    n = np.floor((hi - lo - d) / (a * np.array([1, math.sqrt(3) / 2, math.sqrt(2 / 3)]))).astype(int) + 1
    if (n < 1).any():
        raise OpError(f"{o.name} is thinner than one grain of {d:g} m")
    i, j, k = (q.ravel() for q in np.meshgrid(*[np.arange(m) for m in n], indexing="ij"))
    p = np.stack([i + ((j + k) % 2) / 2, (j + (k % 2) / 3) * math.sqrt(3) / 2, k * math.sqrt(2 / 3)], 1) * a + lo + d / 2
    p += rng.uniform(-0.02, 0.02, p.shape) * d
    tree = BVHTree.FromPolygons(co.tolist(), tri.tolist())
    keep = []
    for q in p.tolist():
        q = Vector(q)
        s, nor, _f, dist = tree.find_nearest(q)
        keep.append(dist >= d * 0.49 and (q - s).dot(nor) < 0)
    p = p[np.array(keep, bool)]
    if not len(p):
        raise OpError(f"no grain of {d:g} m fits inside {o.name}")
    if len(p) > MAX_GRAINS:
        raise OpError(f"{o.name} would hold {len(p)} grains of {d:g} m; the limit is {MAX_GRAINS}, so use grain_size {d * (len(p) / MAX_GRAINS) ** (1 / 3) * 1.05:.3g} or more")
    return p @ R.T + loc, d


# ------------------------------------------------------------- the bake

def _moving(o):
    """Does anything move this object?"""
    while o is not None:
        if o.animation_data and (o.animation_data.action or o.animation_data.drivers or o.animation_data.nla_tracks) or o.constraints or o.parent_type == "BONE":
            return True
        if o.parent and o.parent.type == "ARMATURE" and o.parent_type == "OBJECT" and any(m.type == "ARMATURE" for m in o.modifiers):
            return True
        o = o.parent
    return False


def _carried(o):
    return _moving(o) or any(m.type == "ARMATURE" and m.object for m in o.modifiers)


class _Bare:
    """Only the armatures of an object act for a while: gives its own points, posed, one for one."""

    def __init__(self, objs):
        self.off = [(m, m.show_viewport) for o in objs for m in o.modifiers if m.type != "ARMATURE"]

    def __enter__(self):
        for m, _ in self.off:
            m.show_viewport = False
        bpy.context.view_layer.update()

    def __exit__(self, *_):
        for m, v in self.off:
            m.show_viewport = v
        bpy.context.view_layer.update()


def _posed(o):
    ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
    m = np.array(ev.matrix_world)
    return _points(ev.data) @ m[:3, :3].T + m[:3, 3]


def _quat(R):
    return mm.matrix_quat(R)


def op_matter_bake(args):
    sc = _scene()
    if args.get("clear"):
        mine = [o for o in sc.objects if NOTE in o]  # listed first: undoing a pile deletes objects
        back = [o.name for o in mine if _restore(o)]
        return {"back_to_start": back}
    a, b = _vec(args, "frames", [sc.frame_start, sc.frame_end], 0, 1048574, n=2)
    a, b = int(a), int(b)
    if not 1 <= b - a <= MAX_FRAMES:
        raise OpError(f"frames must be [first, last] with at most {MAX_FRAMES} frames between")
    keys = args.get("keys", True) is not False
    quality = _num(args, "quality", 1, 0.25, 4)
    budget = _num(args, "max_seconds", 1500, 5, 3400)
    if bpy.context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    objs = [o for o in sc.objects if NOTE in o]
    if not any(_note(o)["behaves"] != "still" for o in objs):
        raise OpError("nothing here is made of anything yet: use matter first")
    for o in objs:
        _restore(o)
        _check(o, _note(o)["behaves"])
    was = sc.frame_current, sc.frame_subframe
    try:
        sc.frame_set(a)
        bpy.context.view_layer.update()
        job = _Job(sc, objs, a, b, quality)
        with _Bare([p["o"] for p in job.soft if p["carried"]]):
            job.sample()
        sc.frame_set(a)
        t0 = time.monotonic()
        job.run(budget)
        report = job.report()
        report["seconds"] = round(time.monotonic() - t0, 1)
        if keys:
            job.write()
    finally:
        sc.frame_set(was[0], subframe=was[1])
    if keys:
        sc.frame_set(a)
    report["keyed"] = keys
    return report


class _Job:
    def __init__(self, sc, objs, a, b, quality):
        self.sc, self.a, self.b = sc, a, b
        self.fps = _fps()
        self.steps = max(4, math.ceil(480 * quality / self.fps - 1e-9))
        self.d = read_forces(sc)
        self.s = mm.Solver(_forces(self.d, a), hz=self.fps * self.steps)
        self.solids, self.stills, self.soft, self.plants, self.piles = [], [], [], [], []
        self.warn = []
        self.of = {}  # solver id -> object name
        floats = set()
        for o in sc.objects:
            if "bgmcp_water" in o:
                try:
                    f = json.loads(o["bgmcp_water"]).get("floats") or []
                    floats |= {x if isinstance(x, str) else x.get("object") for x in f}
                except (ValueError, AttributeError, TypeError):
                    pass
        rows = [(o, _note(o)) for o in objs]
        for o in sc.objects:  # fixed bodies of the vfx toolset hold things up too
            if NOTE not in o and o.type == "MESH" and o.rigid_body and o.rigid_body.type == "PASSIVE" and not o.hide_viewport:
                rows.append((o, {"material": "concrete", "behaves": "still", "friction": o.rigid_body.friction}))
        n = sum(1 for _, k in rows if k["behaves"] == "solid")
        if n > MAX_SOLIDS:
            raise OpError(f"{n} solids; one bake takes up to {MAX_SOLIDS} (use grains for heaps, or bond pieces with the destruct toolset)")
        for o, note in rows:
            k = note["behaves"]
            if o.name in floats:
                self.warn.append(f"{o.name} is already moved by the water tool, so it is left alone")
                continue
            if o.hide_viewport:
                self.warn.append(f"{o.name} is hidden, so it is left out")
                continue
            getattr(self, {"solid": "_solid", "still": "_still", "grains": "_grains", "plant": "_plant"}.get(k, "_points"))(o, note)
        pts = sum(len(p["im"]) for p in self.s.parts)
        if pts > MAX_POINTS:
            raise OpError(f"{pts} soft points; one bake takes up to {MAX_POINTS}: lower detail or use fewer sheets")
        load = sum(len(p["world"]) for p in self.soft) + sum(len(p["world"]) for p in self.plants) + sum(p["n"] for p in self.piles)
        if load * (b - a + 1) > MAX_SAMPLES:
            raise OpError(f"{load} points over {b - a + 1} frames is more than {MAX_SAMPLES} samples: shorten the frames or lighten the meshes")
        self._joints()
        self.s.finish()
        if not self.s.solids and self.s.np == 0 and not self.plants:
            raise OpError("nothing to simulate")

    def _surf(self, note):
        m = MATERIALS[note["material"]]
        return dict(mu=note.get("friction", m["friction"]), bounce=note.get("bounce", m["bounce"]), hard=max(m["young"], 1e5) if m["young"] else 1e5)

    def _solid(self, o, note):
        p = _solid(o, note)
        loc, R, _sc = _frame(o.matrix_world)
        x, Rb = loc + R @ p["center"], R @ p["axes"]
        light = p["mass"] / p["volume"] < 50 or self.d["water"]
        kin = "release" in note
        i = self.s.add_solid(p["shape"], x, Rb, p["mass"], p["inertia"], note.get("velocity", (0, 0, 0)), note.get("spin", (0, 0, 0)),
                             rolling=_of(note, "rolling") * p["shape"].bound, panels=p["panels"], thin=p["thin"],
                             volume=p["float"] if light else None, **self._surf(note))
        self.of[i] = o.name
        self.solids.append(dict(o=o, note=note, i=i, center=p["center"], axes=p["axes"], mass=p["mass"], x=[], q=[], path=None, moves=kin))
        if not kin and _moving(o):
            self.warn.append(f"{o.name} has its own animation, which is replaced from frame {self.a}; use release to let it finish first")

    def _still(self, o, note):
        parts, grid = _still(o, note)
        loc, R, _sc = _frame(o.matrix_world)
        surf = self._surf(note)
        ids = []
        for shape, mid in parts:
            i = self.s.add_solid(shape, loc + R @ mid, R, 1, (1, 1, 1), moves=False, **surf)
            self.of[i] = o.name
            ids.append((i, mid))
        self.stills.append(dict(o=o, parts=ids, moves=_moving(o), path=None))
        if grid:
            self.warn.append(f"{o.name} is an uneven surface, felt with a detail of {max(self.s.solids[i]['shape'].cell for i, _ in ids):.2g} m")

    def _grains(self, o, note):
        x, d = _pile(o, note)
        r = d / 2
        m = _of(note, "density") * 4 / 3 * math.pi * r ** 3
        shape = mm.Shape("sphere", np.empty((0, 3)), r)
        surf = self._surf(note)
        first = len(self.s.solids)
        v = note.get("velocity", (0, 0, 0))
        for p in x:
            self.of[self.s.add_solid(shape, p, np.eye(3), m, [0.4 * m * r * r] * 3, v, rolling=_of(note, "rolling") * r, grain=True, **surf)] = o.name
        self.piles.append(dict(o=o, note=note, first=first, n=len(x), size=d, x=[], q=[]))
        if sum(p["n"] for p in self.piles) > MAX_GRAINS:
            raise OpError(f"more than {MAX_GRAINS} grains in all: use bigger grains")
        self.s.iterations = 40

    def _plant(self, o, note):
        world = _posed_plain(o)
        P, row, along, off, info = _plant(o, note, world)
        self.s.plants.append(P)
        if _moving(o):
            self.warn.append(f"{o.name} moves on its own; a plant only sways from where it stands")
        self.plants.append(dict(o=o, note=note, P=P, row=row, along=along, off=off, world=world, info=info, out=[]))

    def _points(self, o, note):
        kind = note["behaves"]
        world = _posed_plain(o)
        me = o.data
        s = self.s
        surf = self._surf(note)
        carried = _carried(o) or "on" in note
        damp = _of(note, "damping")
        v = note.get("velocity", (0, 0, 0))
        p = dict(o=o, note=note, kind=kind, world=world, carried=_carried(o), on=bpy.data.objects.get(note["on"]) if "on" in note else None,
                 out=[], path=None)
        if "on" in note and p["on"] is None:
            raise OpError(f"{o.name} is fixed to {note['on']}, which is gone")
        if kind == "sheet":
            tri = _tris(me)
            lab = np.zeros(len(world), bool)
            lab[tri] = True
            if not lab.all():
                raise OpError(f"{o.name} has loose points; delete them first")
            held = _held(o, note, world, "none")
            row = MATERIALS[note["material"]]
            t = _of(note, "thickness", 0.001)
            k = note.get("stiffness", 1)
            if "weight" in row:
                scale = t / row["thickness"]
                w, B, S = row["weight"] * scale * note.get("density", row["density"]) / row["density"], row["bend"] * scale ** 3 * k, row["stretch"] * scale * k
            else:
                E = row["young"] * k
                w, B, S = _of(note, "density") * t, E * t ** 3 / 12 / (1 - row["poisson"] ** 2), min(E * t, 1e5)
            area = np.linalg.norm(np.cross(world[tri[:, 1]] - world[tri[:, 0]], world[tri[:, 2]] - world[tri[:, 0]]), axis=1) / 2
            if (area < 1e-14).any():
                raise OpError(f"{o.name} has faces without area; clean it with mesh_health")
            mass = np.bincount(tri.ravel(), np.repeat(area / 3, 3)) * w
            step = float(np.median(np.linalg.norm(world[tri[:, 0]] - world[tri[:, 1]], axis=1)))
            side = np.stack([np.linalg.norm(world[tri[:, k]] - world[tri[:, k - 1]], axis=1) for k in range(3)], 1)
            if np.median(side.max(1) / side.min(1)) > 2.2:
                self.warn.append(f"{o.name} has long thin faces, so it bends more easily than {note['material']} should: near-square faces are best")
            first = s.add_points(world, mass, held, # The cloth between its points is a chord of what it lies on, so it keeps that much off.
                                 radius=max(t / 2, 0.07 * step), spread=max(t / 2, 0.35 * step), damping=damp, v=v, **surf)
            s.add_sheet(first, world, tri, B, S, _recut(me), row.get("shear", 1.0))
            s.add_air(first + tri, True)
            p.update(first=first, n=len(world), held=np.flatnonzero(held), rest=world, mass=mass.sum())
        elif kind == "soft":
            loc, R, sc = _frame(o.matrix_world)
            tri = _tris(me)
            if not len(tri) or _open_edges(tri):
                raise OpError(f"{o.name} must be a closed mesh to be soft all through; let an open one behave as a sheet")
            if np.linalg.det(np.array(o.matrix_world)[:3, :3]) < 0:
                tri = tri[:, ::-1]
            try:
                x, tets, home, weight, skin, cell = _cage(world, tri, note["detail"])
            except OpError as e:
                raise OpError(f"{o.name}: {e}") from None
            vol = np.linalg.det(np.stack([x[tets[:, k]] - x[tets[:, 0]] for k in (1, 2, 3)], -1)) / 6
            full = abs(mm.mass_properties(world, tri)[0])
            mass = np.bincount(tets.ravel(), np.repeat(vol / 4, 4), len(x)) * _of(note, "density") * mm.steady(full / vol.sum(), 1)
            grip = _held(o, note, world, "none")
            held = np.zeros(len(x), bool)
            lead = np.zeros(len(x), int)
            if grip.any():
                t = mm_tree(world[grip])
                gi = np.flatnonzero(grip)
                for i, q in enumerate(x.tolist()):
                    _c, k, d = t.find(q)
                    held[i], lead[i] = d < 0.75 * cell, gi[k]
                if not held.any():
                    raise OpError(f"{o.name}: the held part is smaller than one cell; raise detail or hold_depth")
            row = MATERIALS[note["material"]]
            first = s.add_points(x, mass, held, spread=0.3 * cell, damping=damp, v=v, **surf)
            s.add_tets(first + tets, _pad(x, first), row["young"] * note.get("stiffness", 1), row["poisson"])
            a, b, c = skin.T
            mid = x[tets].mean((0, 1))
            n = np.cross(x[b] - x[a], x[c] - x[a])
            flip = np.einsum("ij,ij->i", n, (x[a] + x[b] + x[c]) / 3 - mid) < 0
            skin = np.where(flip[:, None], skin[:, ::-1], skin)
            s.add_air(first + skin, False)
            p.update(first=first, n=len(x), held=np.flatnonzero(held), lead=lead[held], rest=x, tets=tets[home], weight=weight, mass=mass.sum())
        else:
            ed = _edges_of(me)
            lab = _islands(len(world), ed)
            if len(np.unique(lab)) > MAX_STRANDS:
                raise OpError(f"{o.name} has over {MAX_STRANDS} strands")
            hold = note.get("hold", "root")
            if p["on"] is not None and p["on"].type == "MESH":
                on = p["on"].evaluated_get(bpy.context.evaluated_depsgraph_get())
                back = on.matrix_world.inverted()
                m3 = on.matrix_world
                toward = np.array([(m3 @ q[1] - Vector(c)).length if (q := on.closest_point_on_mesh(back @ Vector(c)))[0] else 0 for c in world.tolist()])
            elif hold in SIDES and hold not in ("top", "bottom"):
                toward = world[:, "xyz".index(hold[-1])] * (1 if hold[0] == "-" else -1)
            elif hold not in ("root", "both_ends", "none", "top", "bottom"):
                g = _held(o, note, world, "none")
                if not g.any():
                    raise OpError(f"{o.name}: vertex group {hold!r} is empty")
                t = mm_tree(world[g])
                toward = np.array([t.find(c)[2] for c in world.tolist()])
            else:
                toward = world[:, 2] if hold == "bottom" else -world[:, 2]
            n = note["detail"] + 1
            try:
                pts, row_of, along = _lines(world, ed, lab, toward - toward.min(), n)
            except OpError as e:
                raise OpError(f"{o.name}: {e}") from None
            S = len(pts)
            le = np.linalg.norm(np.diff(pts, axis=1), axis=2)
            u = np.clip(along * (n - 1), 0, n - 1 - 1e-9)
            seg = u.astype(int)
            on_line = pts[row_of, seg] + (pts[row_of, seg + 1] - pts[row_of, seg]) * (u - seg)[:, None]
            off = world - on_line
            E = _of(note, "young") * note.get("stiffness", 1)
            dia = MATERIALS[note["material"]].get("diameter")
            if "thickness" in note:
                dia = note["thickness"]
            if dia is None:
                dia = np.maximum(2 * np.sqrt(np.bincount(row_of, (off ** 2).sum(1)) / np.bincount(row_of)), 2e-4)
            dia = np.broadcast_to(dia, S).astype(float)
            line = _of(note, "density") * math.pi / 4 * dia ** 2
            mass = np.zeros((S, n))
            mass[:, :-1] += le * line[:, None] / 2
            mass[:, 1:] += le * line[:, None] / 2
            held = np.zeros((S, n), bool)
            if hold != "none":
                held[:, :2] = True
            if hold == "both_ends":
                held[:, 0], held[:, 1], held[:, -1] = True, False, True
            x = pts.reshape(-1, 3)
            first = s.add_points(x, mass.ravel(), held.ravel(), radius=max(0.0005, float(np.median(dia)) / 2), damping=damp, v=v, **surf)
            rid = s.add_rods(first + np.arange(S * n).reshape(S, n), pts, E * math.pi / 64 * dia ** 4, diameter=dia)
            near = mm_tree(world)
            lead = np.array([near.find(q)[1] for q in x[held.ravel()].tolist()], int)
            p.update(first=first, n=S * n, held=np.flatnonzero(held.ravel()), lead=lead, rest=x, S=S, pts=pts, row=row_of, seg=seg, frac=u - seg,
                     off=off, rod=rid, mass=mass.sum(), strands=S)
        p["moves"] = bool(len(p["held"])) and carried
        self.soft.append(p)

    def _joints(self):
        by = {p["o"].name: p["i"] for p in self.solids}
        still = {p["o"].name: p["parts"][0][0] for p in self.stills}
        for p in self.solids:
            n = p["note"]
            if "pivot" in n:
                to = n.get("pivot_to")
                j = by.get(to, still.get(to))
                if to and j is None:
                    raise OpError(f"{p['o'].name} hangs on {to}, which is not a solid or a still thing")
                self.s.add_joint(("solid", p["i"]), ("solid", j) if to else None, n["pivot"])

    # Where animated things are on every frame, before anything is simulated.
    def sample(self):
        still = [p for p in self.stills if p["moves"]]
        free = [p for p in self.solids if p["moves"]]
        soft = [p for p in self.soft if p["moves"]]
        on = {p["on"].name: p["on"] for p in soft if p["on"] is not None}
        parents = {}
        for p in self.solids:
            if p["o"].parent:
                parents[p["o"].name] = p["o"]
        shown = [p for p in (*self.soft, *self.plants) if _moving(p["o"])]
        for q in (*still, *free, *soft):
            q["path"] = []
        for q in shown:
            q["world_m"] = []
        self.parent_m = {n: [] for n in parents}
        if not (still or free or soft or parents or shown):
            return
        m0 = {}
        for f in range(self.a, self.b + 1):
            self.sc.frame_set(f)
            dg = bpy.context.evaluated_depsgraph_get()
            mw = lambda o: o.evaluated_get(dg).matrix_world.copy()  # noqa: E731
            for q in (*still, *free):
                loc, R, _s = _frame(mw(q["o"]))
                q["path"].append((loc, R))
            for n, o in on.items():
                m0.setdefault(n, np.array(mw(o)))
            for q in soft:
                w = _posed(q["o"]) if q["carried"] else q["world"]
                turn = np.eye(3)
                if q["on"] is not None and not q["carried"]:
                    m = np.array(mw(q["on"])) @ np.linalg.inv(m0[q["on"].name])
                    w = w @ m[:3, :3].T + m[:3, 3]
                    turn = _frame(Matrix(m))[1]
                elif q["carried"]:
                    turn = _frame(mw(q["o"]))[1] @ _frame(q["o"].matrix_world if not q["path"] else q["path0"])[1].T if q["path"] else np.eye(3)
                if not q["path"]:
                    q["path0"] = mw(q["o"])
                q["path"].append((w, turn))
            for q in shown:
                q["world_m"].append(np.array(mw(q["o"])))
            for n, o in parents.items():
                pm = o.parent.evaluated_get(dg)
                self.parent_m[n].append(np.array(mw(o)) @ np.linalg.inv(np.array(o.matrix_basis)) if o.parent_type != "OBJECT" else np.array(pm.matrix_world) @ np.array(o.matrix_parent_inverse))

    def _pin(self, q, k):
        w, _t = q["path"][k]
        h = q["held"]
        if "lead" in q:  # inner points keep their place beside the surface point they follow
            return q["rest"][h] + (w[q["lead"]] - q["path"][0][0][q["lead"]])
        return w[h]

    def _pins(self, k):
        s = self.s
        ids, a, b = [], [], []
        for q in self.soft:
            if q["moves"]:
                ids.append(q["held"] + q["first"] + s.ns)
                if q["kind"] == "strand" and not q["carried"]:  # moves as one with what it sits on
                    def at(j, q=q):
                        T, p0 = q["path"][j][1], q["path"][0][0]
                        return (q["rest"][q["held"]] - p0[0]) @ T.T + q["path"][j][0][0]
                    a.append(at(k)), b.append(at(k + 1))
                else:
                    a.append(self._pin(q, k)), b.append(self._pin(q, k + 1))
                if "rod" in q:
                    s.rods[q["rod"]]["root"][:] = q["path"][k + 1][1]
        if ids:
            s.target = (np.concatenate(ids), np.concatenate(a), np.concatenate(b), k / self.fps, (k + 1) / self.fps)

    def _keep(self):
        s = self.s
        for p in self.solids:
            p["x"].append(s.x[p["i"]].copy())
            p["q"].append(s.q[p["i"]].copy())
        for p in self.piles:
            p["x"].append(s.x[p["first"]:p["first"] + p["n"]].astype(np.float32))
            p["q"].append(s.q[p["first"]:p["first"] + p["n"]].astype(np.float32))
        for p in self.soft:
            p["out"].append(self._skin(p, s.x[s.ns + p["first"]:s.ns + p["first"] + p["n"]]).astype(np.float32))
        for p in self.plants:
            p["out"].append(p["P"].pose(p["row"], p["along"], p["off"]).astype(np.float32))

    def _skin(self, p, x):
        if p["kind"] == "sheet":
            return x
        if p["kind"] == "soft":
            return np.einsum("pk,pki->pi", p["weight"], x[p["tets"]])
        y = x.reshape(p["S"], -1, 3)
        T = mm.strand_frames(self.s.rods[p["rod"]]["root"], p["pts"], y)
        r, i, u = p["row"], p["seg"], p["frac"][:, None]
        last = T.shape[1] - 1
        # Halfway along a piece it turns like that piece; towards a joint it blends with the next.
        j = np.clip(np.where(u[:, 0] < 0.5, i - 1, i + 1), 0, last)
        k = abs(u - 0.5)
        off = mm.mul(T[r, i], p["off"]) * (1 - k) + mm.mul(T[r, j], p["off"]) * k
        return y[r, i] * (1 - u) + y[r, i + 1] * u + off

    def run(self, budget):
        s, n = self.s, self.b - self.a
        t0 = time.monotonic()
        self._overlap()
        for p in self.solids:
            if p["moves"]:
                self._carry(p, 0)
        self._keep()
        self.free_at = {}
        self.top = np.zeros(s.ns)
        e = 1.0 / self.fps
        for k in range(n):
            for p in self.stills:
                if p["moves"]:
                    (l0, R0), (l1, R1) = p["path"][k], p["path"][k + 1]
                    for i, mid in p["parts"]:
                        s.drive(i, l0 + R0 @ mid, _quat(R0), l1 + R1 @ mid, _quat(R1), e)
            for p in self.solids:
                if p["moves"]:
                    if self.a + k >= p["note"]["release"]:
                        s.release(p["i"])
                        p["moves"] = False
                    else:
                        self._carry(p, k)
            self._pins(k)
            try:
                s.advance(self.steps)
            except FloatingPointError:
                raise OpError(f"the motion blew up at frame {self.a + k + 1}: raise quality, or check for things that start inside each other") from None
            self.top = np.maximum(self.top, mm.norm(s.v[:s.ns]))
            self._keep()
            used = time.monotonic() - t0
            if used > budget:
                raise OpError(f"stopped after {used:.0f} s at frame {self.a + k + 1} of {self.b}: no keys were written. "
                              "Shorten frames, lower detail or grain count, or raise max_seconds")
            if k % 5 == 4:
                ops.progress(f"moved to frame {self.a + k + 1} of {self.b}")

    def _carry(self, p, k):
        (l0, R0), (l1, R1) = p["path"][k], p["path"][min(k + 1, len(p["path"]) - 1)]
        i = p["i"]
        self.s.im[i], self.s.ii[i] = 0, 0
        self.s.may_rest[i] = False
        f = lambda loc, R: (loc + R @ p["center"], _quat(R @ p["axes"]))  # noqa: E731
        self.s.drive(i, *f(l0, R0), *f(l1, R1), 1 / self.fps)

    def _overlap(self):
        """Things that start inside each other get pushed out, which looks like a pop."""
        s = self.s
        s._pairs()
        C = s._touch(s.h)
        if C is None:
            return
        a, b, gap = C[0], C[1], C[5]
        bad = {}
        for k in np.flatnonzero(gap < -0.002):
            if a[k] < s.ns and b[k] < s.ns:
                pair = tuple(sorted((self.of[int(a[k])], self.of[int(b[k])])))
                if pair[0] != pair[1]:
                    bad[pair] = min(bad.get(pair, 0), float(gap[k]))
        for (x, y), g in sorted(bad.items(), key=lambda q: q[1])[:6]:
            self.warn.append(f"{x} starts {-g * 1000:.0f} mm inside {y} and will be pushed out: move it first")

    def report(self):
        s = self.s
        rows = []
        first = {}
        for t, a, b, speed, _p in s.hits:
            for i in (a, b):
                n = self.of.get(i)
                if n and n not in first:
                    first[n] = [int(self.a + math.ceil(t * self.fps)), round(speed, 2)]
        for p in self.solids:
            x = np.array(p["x"])
            i = p["i"]
            r = {"object": p["o"].name, "mass_kg": float(f"{p['mass']:.4g}"), "moved_m": _round(np.linalg.norm(x[-1] - x[0])), "top_speed": _round(self.top[i], 2),
                 "at_rest": bool(s.asleep[i] or (np.linalg.norm(s.v[i]) < 0.01 and np.linalg.norm(s.w[i]) < 0.05))}
            if p["o"].name in first:
                r["first_hit"] = first[p["o"].name]
            rows.append(r)
        for p in (*self.soft, *self.plants):
            d = np.array([np.abs(q - p["out"][0]).max() for q in p["out"]])
            r = {"object": p["o"].name, "behaves": p["note"]["behaves"], "moved_m": _round(max(np.linalg.norm(q - p["out"][0], axis=1).max() for q in p["out"][:: max(1, len(p["out"]) // 24)]))}
            if "mass" in p:
                r["mass_kg"] = float(f"{p['mass']:.4g}")
            if "strands" in p:
                r["strands"] = p["strands"]
            r.update(p.get("info", {}))
            if len(d) > 4:
                r["at_rest"] = bool(np.abs(p["out"][-1] - p["out"][-3]).max() * self.fps / 2 < 0.01)
            if p.get("kind") == "sheet":
                e = p["o"].data.edges
                ij = np.empty(len(e) * 2, np.int32)
                e.foreach_get("vertices", ij)
                i, j = ij.reshape(-1, 2).T
                le = lambda q: np.linalg.norm(q[i] - q[j], axis=1)  # noqa: E731
                r["stretched"] = _round(float(np.percentile(le(p["out"][-1]) / np.maximum(le(p["out"][0]), 1e-12), 99)) - 1)
                if r["stretched"] > 0.05:
                    self.warn.append(f"{p['o'].name} is stretched by {100 * r['stretched']:.0f}%: raise quality to 2")
            rows.append(r)
        for p in self.piles:
            x = p["x"][-1]
            v = np.linalg.norm(s.v[p["first"]:p["first"] + p["n"]], axis=1)
            rows.append({"object": p["o"].name, "grains": p["n"], "grain_size_m": _round(p["size"], 4), "pile": f"{p['o'].name} grains"[:63],
                         "spread_m": _round(np.ptp(x[:, :2], 0)), "height_m": _round(np.ptp(x[:, 2]) + p["size"]), "still_moving": int((v > 0.02).sum())})
        h = hashlib.sha256()
        for p in (*self.solids, *self.piles):
            h.update(np.array(p["x"], np.float32).tobytes())
        for p in (*self.soft, *self.plants):
            h.update(np.array(p["out"], np.float32).tobytes())
        low = [p["o"].name for p in self.solids if p["x"][-1][2] < p["x"][0][2] - 50]
        if low:
            self.warn.append(f"{', '.join(low[:5])} fell far away: is there a still floor under it?")
        out = {"frames": [self.a, self.b], "objects": rows[:64], "steps_per_second": round(self.fps * self.steps), "fingerprint": h.hexdigest()[:16]}
        if len(rows) > 64:
            out["more_objects"] = len(rows) - 64
        if self.warn:
            out["warnings"] = self.warn[:12]
        return out

    # -- results into the scene

    def write(self):
        n = self.b - self.a + 1
        fr = np.arange(self.a, self.b + 1, dtype=np.float32)
        for p in self.solids:
            o, note = p["o"], p["note"]
            Rb = mm.quat_matrix(np.array(p["q"]))
            R = np.einsum("nij,kj->nik", Rb, p["axes"])
            loc = np.array(p["x"]) - np.einsum("nij,j->ni", R, p["center"])
            if o.name in self.parent_m:
                P = np.array(self.parent_m[o.name])
                sc = np.array(o.matrix_world.to_scale())
                M = np.broadcast_to(np.eye(4), (n, 4, 4)).copy()
                M[:, :3, :3], M[:, :3, 3] = R * sc, loc
                M = np.linalg.inv(P) @ M
                loc = M[:, :3, 3]
                R = M[:, :3, :3] / np.linalg.norm(M[:, :3, :3], axis=1, keepdims=True)
            q = np.array([_quat(r) for r in R])
            for k in range(1, n):
                if q[k] @ q[k - 1] < 0:
                    q[k] = -q[k]
            old = o.animation_data.action if o.animation_data else None
            note["baked"] = {"as": "keys", "mode": o.rotation_mode, "loc": list(o.location), "scale": list(o.scale),
                             "rot": list({"QUATERNION": o.rotation_quaternion, "AXIS_ANGLE": o.rotation_axis_angle}.get(o.rotation_mode, o.rotation_euler)),
                             "action": old.name if old else None, "fake": bool(old and old.use_fake_user)}
            if old:
                old.use_fake_user = True
                o.animation_data.action = None
            o.rotation_mode = "QUATERNION"
            o.location, o.rotation_quaternion = loc[0], q[0]
            act = bpy.data.actions.new(f"{o.name} matter"[:63])
            act["bgmcp_matter"] = True
            o.animation_data_create().action = act
            for path in ("location", "rotation_quaternion"):
                o.keyframe_insert(path, frame=self.a)
            for fc in _channelbag(o).fcurves:
                v = (loc if fc.data_path == "location" else q)[:, fc.array_index]
                _fill(fc, fr, v)
            _write(o, note)
        for p in self.soft:
            self._shapes(p["o"], p["note"], p["out"], p.get("world_m"))
        for p in self.plants:
            self._shapes(p["o"], p["note"], p["out"], p.get("world_m"))
        for p in self.piles:
            self._pile(p, fr)

    def _shapes(self, o, note, out, moving):
        muted = [m for m in o.modifiers if m.type == "ARMATURE" and m.show_viewport]
        for m in muted:
            m.show_viewport = m.show_render = False
        note["baked"] = {"as": "shapes", "muted": [m.name for m in muted]}
        inv = [np.linalg.inv(m) for m in moving] if moving else [np.linalg.inv(np.array(o.matrix_world))] * len(out)
        o.shape_key_add(name="Basis", from_mix=False)
        for k, (w, m) in enumerate(zip(out, inv)):
            f = self.a + k
            key = o.shape_key_add(name=f"f{f:04d}", from_mix=False)
            key.data.foreach_set("co", (w @ m[:3, :3].T + m[:3, 3]).astype(np.float32).ravel())
            key.value = 1.0 if k == 0 else 0.0
            key.keyframe_insert("value", frame=f)
        keys = o.data.shape_keys
        keys.use_relative = True
        for fc in _channelbag(keys).fcurves:
            f = int(round(fc.keyframe_points[0].co.x))
            x = [g for g in (f - 1, f, f + 1) if self.a <= g <= self.b]
            _fill(fc, np.array(x, np.float32), np.array([float(g == f) for g in x]))
        _write(o, note)

    def _pile(self, p, fr):
        o, note = p["o"], p["note"]
        name = f"{o.name} grains"[:63]
        me = bpy.data.meshes.new(name)
        me.from_pydata(p["x"][0].tolist(), [], [])
        pile = bpy.data.objects.new(name, me)
        (o.users_collection[0] if o.users_collection else self.sc.collection).objects.link(pile)
        pile["bgmcp_grains"] = o.name
        rng = np.random.Generator(np.random.PCG64(note["seed"] + 1))
        size = me.attributes.new("grain_size", "FLOAT", "POINT")
        size.data.foreach_set("value", (p["size"] * rng.uniform(0.85, 1.05, p["n"])).astype(np.float32))
        pile.shape_key_add(name="Basis", from_mix=False)
        for k, w in enumerate(p["x"]):
            key = pile.shape_key_add(name=f"f{self.a + k:04d}", from_mix=False)
            key.data.foreach_set("co", w.ravel())
            key.value = 1.0 if k == 0 else 0.0
            key.keyframe_insert("value", frame=self.a + k)
        for fc in _channelbag(me.shape_keys).fcurves:
            f = int(round(fc.keyframe_points[0].co.x))
            x = [g for g in (f - 1, f, f + 1) if self.a <= g <= self.b]
            _fill(fc, np.array(x, np.float32), np.array([float(g == f) for g in x]))
        shape = bpy.data.objects.get(note.get("grain_shape", ""))
        mat = next((s.material for s in o.material_slots if s.material), None)
        _instancer(pile, shape, mat, note["seed"], note["material"] in ("gravel", "soil"))
        if mat:
            me.materials.append(mat)
        note["baked"] = {"as": "grains", "pile": pile.name, "hidden": [o.hide_render, o.hide_viewport]}
        o.hide_render = o.hide_viewport = True
        _write(o, note)


def _pad(x, first):
    return np.concatenate([np.zeros((first, 3)), x])


def _posed_plain(o):
    """A mesh's own points in the world, posed by its armature only."""
    with _Bare([o]):
        w = _posed(o)
    return w


def _fill(fc, frames, values):
    pts = fc.keyframe_points
    if len(frames) > len(pts):
        pts.add(len(frames) - len(pts))
    pts.foreach_set("co", np.stack([frames, values], 1).astype(np.float32).ravel())
    pts.foreach_set("interpolation", np.full(len(frames), 1, np.int32))  # linear
    fc.update()


def _instancer(pile, shape, mat, seed, rough):
    """Draw a grain on every point, each turned its own way."""
    ng = bpy.data.node_groups.new(pile.name, "GeometryNodeTree")
    ng.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    ng.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    N, L = ng.nodes.new, ng.links.new
    gi, go, iop, att, rnd = N("NodeGroupInput"), N("NodeGroupOutput"), N("GeometryNodeInstanceOnPoints"), N("GeometryNodeInputNamedAttribute"), N("FunctionNodeRandomValue")
    att.data_type = "FLOAT"
    att.inputs["Name"].default_value = "grain_size"
    rnd.data_type = "FLOAT_VECTOR"
    rnd.inputs[1].default_value = (math.tau, math.tau, math.tau)
    rnd.inputs["Seed"].default_value = seed % 10000
    L(gi.outputs[0], iop.inputs["Points"])
    L(rnd.outputs[0], iop.inputs["Rotation"])
    scale = next(s for s in att.outputs if s.enabled)
    if shape is not None:
        info = N("GeometryNodeObjectInfo")
        info.inputs["Object"].default_value = shape
        L(info.outputs["Geometry"], iop.inputs["Instance"])
        k = N("ShaderNodeMath")
        k.operation = "DIVIDE"
        k.inputs[1].default_value = max(max(shape.dimensions), 1e-9)
        L(scale, k.inputs[0])
        scale = k.outputs[0]
    else:
        ico = N("GeometryNodeMeshIcoSphere")
        ico.inputs["Radius"].default_value = 0.5
        ico.inputs["Subdivisions"].default_value = 2 if rough else 3
        geo = ico.outputs["Mesh"]
        if rough:
            noise, sub, sp = N("ShaderNodeTexNoise"), N("ShaderNodeVectorMath"), N("GeometryNodeSetPosition")
            noise.inputs["Scale"].default_value = 2.2
            sub.operation = "SUBTRACT"
            sub.inputs[1].default_value = (0.5, 0.5, 0.5)
            L(noise.outputs["Color"], sub.inputs[0])
            mul = N("ShaderNodeVectorMath")
            mul.operation = "SCALE"
            mul.inputs["Scale"].default_value = 0.5
            L(sub.outputs[0], mul.inputs[0])
            L(geo, sp.inputs["Geometry"])
            L(mul.outputs[0], sp.inputs["Offset"])
            geo = sp.outputs[0]
        else:
            sm = N("GeometryNodeSetShadeSmooth")
            L(geo, sm.inputs[0])
            geo = sm.outputs[0]
        if mat:
            st = N("GeometryNodeSetMaterial")
            st.inputs["Material"].default_value = mat
            L(geo, st.inputs["Geometry"])
            geo = st.outputs[0]
        L(geo, iop.inputs["Instance"])
    L(scale, iop.inputs["Scale"])
    L(iop.outputs[0], go.inputs[0])
    m = pile.modifiers.new("Grains", "NODES")
    m.node_group = ng


# ------------------------------------------------------------- gyroscope

def op_gyroscope(args):
    o = _obj(_name(args, "object"))
    bone = _name(args, "bone", required=False)
    if bone and (o.type != "ARMATURE" or bone not in o.pose.bones):
        raise OpError(f"{o.name} has no bone {bone!r}")
    sc = _scene()
    a, b = (int(x) for x in _vec(args, "frames", [sc.frame_start, sc.frame_end], 0, 1048574, n=2))
    if not 6 <= b - a <= 5000:
        raise OpError("frames must be [first, last], 6 to 5000 frames apart")
    make = _choice(args, "make", "nothing", ("nothing", "level", "felt"))
    fly = None
    if "airborne" in args:
        fly = [int(x) for x in _vec(args, "airborne", None, 0, 1048574, n=2)]
        if not (a <= fly[0] and fly[0] + 3 <= fly[1] <= b):
            raise OpError("airborne must be [first, last] inside frames, at least 3 frames apart")
    center = Vector()
    if o.type == "MESH" and len(o.data.polygons) and not bone:
        note = _note(o)
        try:
            center = Vector(_solid(o, note or {"material": "wood"}, None)["center"]) / 1
            center = Vector(c / s for c, s in zip(center, o.matrix_world.to_scale()))
        except OpError:
            center = Vector(sum(c[i] for c in o.bound_box) / 8 for i in range(3))
    d = read_forces(sc)
    F = _forces(d, a)
    fps = _fps()
    was = sc.frame_current, sc.frame_subframe
    x, q = [], []
    try:
        for f in range(a, b + 1):
            sc.frame_set(f)
            e = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
            m = e.matrix_world @ e.pose.bones[bone].matrix if bone else e.matrix_world
            x.append(m @ center)
            q.append(m.to_quaternion())
    finally:
        sc.frame_set(was[0], subframe=was[1])
    x = np.array(x)
    q = np.array(q)
    n = len(x)
    v = np.gradient(x, axis=0) * fps
    acc = np.zeros_like(x)
    acc[1:-1] = (x[2:] - 2 * x[1:-1] + x[:-2]) * fps ** 2
    acc[0], acc[-1] = acc[1], acc[-2]
    dq = mm.quat_mul(q[1:], q[:-1] * np.array([1, -1, -1, -1]))
    dq[dq[:, 0] < 0] *= -1
    ang = 2 * np.arctan2(mm.norm(dq[:, 1:]), dq[:, 0])
    spin = np.concatenate([mm.unit(dq[:, 1:]) * ang[:, None] * fps, np.zeros((1, 3))])
    spin[-1] = spin[-2]
    pull = np.array([F.accel(x[k:k + 1], v[k:k + 1], k / fps)[0] for k in range(n)])
    felt = pull - acc  # what a scale, a drink or a stomach on board would feel
    load = mm.norm(felt) / G
    R = mm.quat_matrix(q / mm.norm(q)[:, None])
    down = mm.tmul(R, mm.unit(felt, (0, 0, -1)))
    lean = np.degrees(np.arccos(np.clip(-down[:, 2], -1, 1)))
    at = lambda s: [int(a + np.argmax(s)), round(float(np.max(s)), 2)]  # noqa: E731
    out = {"object": o.name + (f" / {bone}" if bone else ""), "frames": [a, b], "top_speed_mps": at(mm.norm(v)),
           "felt_g": {"most": at(load), "least": [int(a + np.argmin(load)), round(float(load.min()), 2)], "average": _round(load.mean(), 2)},
           "top_spin_dps": at(np.degrees(mm.norm(spin))), "felt_down_vs_own_down_deg": {"most": at(lean), "average": _round(lean.mean(), 1)}}
    g0 = np.linalg.norm(pull.mean(0))
    if fly:
        i, j = fly[0] - a, fly[1] - a
        out["airborne"] = _flight(x[i:j + 1], pull[i:j + 1].mean(0), fps, fly)
    elif g0 > 0.01:
        # Longest stretch where it falls freely: speed changes along gravity, steadily.
        ok = (acc @ (pull.mean(0) / g0) > 0.15 * g0) & (mm.norm(acc - np.outer(acc @ pull.mean(0) / g0 ** 2, pull.mean(0))) < 0.35 * g0)
        jerk = np.r_[0, mm.norm(np.diff(acc, axis=0))]
        ok &= jerk < 0.35 * g0
        best, run = (0, 0), 0
        for k in range(n):
            run = run + 1 if ok[k] else 0
            if run > best[0]:
                best = (run, k)
        if best[0] >= 5:
            i, j = best[1] - best[0] + 1, best[1]
            out["airborne"] = _flight(x[i:j + 1], pull[i:j + 1].mean(0), fps, [a + i, a + j])
    if make != "nothing":
        name = f"{o.name} {make}"[:63]
        e = bpy.data.objects.get(name)
        if e is None:
            e = bpy.data.objects.new(name, None)
            e.empty_display_type = "CIRCLE" if make == "level" else "SINGLE_ARROW"
            e.empty_display_size = max(0.1, max(o.dimensions) * 0.6)
            sc.collection.objects.link(e)
        elif not e.get("bgmcp_gyro"):
            raise OpError(f"an object named {name!r} exists")
        e["bgmcp_gyro"] = o.name
        up = np.tile([0.0, 0, 1], (n, 1)) if make == "level" else -mm.unit(felt, (0, 0, -1))
        if make == "felt":  # smooth over a sixth of a second: a drink does not follow every tremor
            w = max(1, int(round(fps / 12)))
            k = np.exp(-0.5 * (np.arange(-2 * w, 2 * w + 1) / w) ** 2)
            pad = np.concatenate([np.repeat(up[:1], 2 * w, 0), up, np.repeat(up[-1:], 2 * w, 0)])
            up = mm.unit(np.stack([np.convolve(pad[:, c], k / k.sum(), "valid") for c in range(3)], 1))
        fwd = R[:, :, 1]
        fwd = mm.unit(fwd - up * mm.dot(fwd, up)[:, None], (0, 1, 0))
        rot = np.stack([mm.cross(fwd, up), fwd, up], -1)
        qq = np.array([mm.matrix_quat(r) for r in rot])
        for k in range(1, n):
            if qq[k] @ qq[k - 1] < 0:
                qq[k] = -qq[k]
        if e.animation_data:
            e.animation_data_clear()
        e.rotation_mode = "QUATERNION"
        e["felt_g"] = 1.0
        for path in ("location", "rotation_quaternion", '["felt_g"]'):
            e.keyframe_insert(path, frame=a)
        fr = np.arange(a, b + 1, dtype=np.float32)
        for fc in _channelbag(e).fcurves:
            _fill(fc, fr, {"location": x, "rotation_quaternion": qq}[fc.data_path][:, fc.array_index] if fc.data_path != '["felt_g"]' else load)
        out["made"] = e.name
    return out


def _flight(x, g, fps, frames):
    """Fit free fall to a stretch of motion and say how far off it is."""
    n = len(x)
    t = np.arange(n) / fps
    A = np.stack([np.ones(n), t, t * t / 2], 1)
    c, *_ = np.linalg.lstsq(A, x, rcond=None)
    g0 = np.linalg.norm(g)
    if g0 < 1e-6:
        return {"frames": frames, "note": "there is no gravity here, so anything drifting straight is right"}
    fall = float(c[2] @ g / g0)
    off = float(np.sqrt(((A @ c - x) ** 2).sum(1).mean()))
    out = {"frames": frames, "falls_at": _round(fall, 2), "gravity_here": _round(g0, 2), "off_the_curve_m": _round(off, 4)}
    if fall <= 0.02 * g0:
        out["verdict"] = "it does not fall at all"
    elif 0.85 < fall / g0 < 1.15:
        out["verdict"] = "falls like a real thing"
    else:
        s = math.sqrt(fall / g0)
        out["verdict"] = f"{'floats' if s < 1 else 'drops'}: looks right if this stretch takes {max(1, round((n - 1) * s))} frames instead of {n - 1}"
    return out


# ------------------------------------------------------------- info

def op_matter_info(args):
    if "material" in args:
        m = _choice(args, "material", None, tuple(MATERIALS))
        r = {k: v for k, v in MATERIALS[m].items() if k != "look" and v not in (0, None)}
        return {"material": m, **r, "units": "density kg/m3, young Pa, weight kg/m2, bend N m, stretch N/m, thickness and diameter m"}
    if args.get("library"):
        out = {}
        for n, r in MATERIALS.items():
            out.setdefault(r["behaves"], []).append(n)
        return {"materials": out, "organic": [n for n, r in MATERIALS.items() if r["organic"]], "places": list(PLACES)}
    sc = _scene()
    rows = []
    for o in sc.objects:
        n = _note(o)
        if n:
            rows.append({"object": o.name, "baked": bool(n.get("baked")), **{k: v for k, v in n.items() if k not in ("v", "baked", "seed", "hold_depth", "detail")}})
    return {"objects": rows[:200], "count": len(rows), "forces": read_forces(sc), "forces_set": FORCES in sc}


OPS = {"forces": op_forces, "matter": op_matter, "matter_bake": op_matter_bake, "gyroscope": op_gyroscope, "matter_info": op_matter_info}
