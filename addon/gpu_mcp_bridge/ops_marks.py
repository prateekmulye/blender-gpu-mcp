"""Marks that moving things leave on a surface: footprints and tyre tracks in
snow, sand or mud, wet trails and paint.

How it works. Every frame the surface is measured against the real shape of
whatever touches it, straight up from each point of the ground. Each point
keeps three numbers: when it was first touched, when it was pressed deepest
and how deep that is. A small node setup turns those numbers and the frame
into the surface, so nothing is cached: any frame renders alone and shows the
same marks, and the marks can be redrawn by calling the tool again.

A soft layer (depth) lies on top of the ground, the way snow does, so
characters keep their feet where the animation put them and sink into it.
"""

import json
import math

import bmesh
import bpy
import numpy as np
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

from .ops import OpError, _choice, _int, _name, _num, _obj, _scene, _vec, progress
from .ops_vfx import _frames

MOD = "Marks"
KEY = "bgmcp_marks"
MAX_VERTS = 1_500_000
LOOKS = {"dent": None, "wet": dict(rough=0.08, dark=0.45), "paint": dict(rough=0.35)}


def _surface(o, dg):
    """World points and triangles of an object as it is shown."""
    e = o.evaluated_get(dg)
    me = e.to_mesh()
    try:
        co = np.empty(len(me.vertices) * 3)
        me.vertices.foreach_get("co", co)
        me.calc_loop_triangles()
        tri = np.empty(len(me.loop_triangles) * 3, np.int32)
        me.loop_triangles.foreach_get("vertices", tri)
    finally:
        e.to_mesh_clear()
    w = np.array(o.evaluated_get(dg).matrix_world)
    return co.reshape(-1, 3) @ w[:3, :3].T + w[:3, 3], tri.reshape(-1, 3)


def _read(o):
    """World points and normals of the ground's own vertices."""
    me = o.data
    co, no = np.empty(len(me.vertices) * 3), np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    me.vertices.foreach_get("normal", no)
    w = np.array(o.matrix_world)
    n = no.reshape(-1, 3) @ np.linalg.inv(w[:3, :3])
    return co.reshape(-1, 3) @ w[:3, :3].T + w[:3, 3], n / np.maximum(np.linalg.norm(n, axis=1), 1e-9)[:, None]


def _refine(o, near, reach, detail):
    """Split the ground's long edges close to the contacts, and only there."""
    tree = KDTree(len(near))
    for i, p in enumerate(near):
        tree.insert(p, i)
    tree.balance()
    w = o.matrix_world
    bm = bmesh.new()
    bm.from_mesh(o.data)
    for _ in range(16):
        cut = []
        for e in bm.edges:
            a, b = w @ e.verts[0].co, w @ e.verts[1].co
            long = (a - b).length
            if long > detail and tree.find((a + b) / 2)[2] < reach + long:
                cut.append(e)
        if not cut:
            break
        if len(bm.verts) + 2 * len(cut) > MAX_VERTS:
            bm.free()
            raise OpError(f"that detail needs over {MAX_VERTS} points; use a larger detail or fewer frames")
        bmesh.ops.subdivide_edges(bm, edges=cut, cuts=1, use_grid_fill=True)
        bmesh.ops.triangulate(bm, faces=[f for f in bm.faces if len(f.verts) > 4])
    bm.to_mesh(o.data)
    bm.free()
    o.data.update()


def _tree():
    """Node group: moves the surface and writes "marks", 0 where untouched to 1 where marked."""
    t = bpy.data.node_groups.get("Contact Marks")
    if t is not None:
        return t
    t = bpy.data.node_groups.new("Contact Marks", "GeometryNodeTree")
    t.is_modifier = True
    t.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    for name, low, high in (("Layer", 0, 10), ("Fade Start", 0, 1e6), ("Fade Frames", 0, 1e6)):
        s = t.interface.new_socket(name, in_out="INPUT", socket_type="NodeSocketFloat")
        s.min_value, s.max_value = low, high
    t.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    N, L = t.nodes, t.links
    gi, go = N.new("NodeGroupInput"), N.new("NodeGroupOutput")

    def attr(name):
        n = N.new("GeometryNodeInputNamedAttribute")
        n.data_type = "FLOAT"
        n.inputs["Name"].default_value = name
        return next(s for s in n.outputs if s.enabled and s.name == "Attribute")

    def math_(op, a, b=None, clamp=False):
        n = N.new("ShaderNodeMath")
        n.operation, n.use_clamp = op, clamp
        for s, v in zip(n.inputs, (a, b)):
            if isinstance(v, (int, float)):
                s.default_value = v
            elif v is not None:
                L.new(v, s)
        return n.outputs[0]

    now = N.new("GeometryNodeInputSceneTime").outputs["Frame"]
    first, last = attr("mark_first"), attr("mark_last")
    age = math_("SUBTRACT", now, first)
    grow = math_("DIVIDE", math_("ADD", age, 1), math_("ADD", math_("SUBTRACT", last, first), 1), True)
    old = math_("DIVIDE", math_("SUBTRACT", math_("SUBTRACT", now, last), gi.outputs["Fade Start"]), math_("MAXIMUM", gi.outputs["Fade Frames"], 1e-3), True)
    stays = math_("SUBTRACT", 1, math_("MULTIPLY", old, math_("GREATER_THAN", gi.outputs["Fade Frames"], 0)))
    much = math_("MULTIPLY", grow, stays)
    lift = math_("ADD", gi.outputs["Layer"], math_("MULTIPLY", much, attr("mark_move")))
    nor = N.new("ShaderNodeVectorMath")
    nor.operation = "SCALE"
    L.new(N.new("GeometryNodeInputNormal").outputs[0], nor.inputs[0])
    L.new(lift, nor.inputs["Scale"])
    put = N.new("GeometryNodeSetPosition")
    L.new(nor.outputs[0], put.inputs["Offset"])
    save = N.new("GeometryNodeStoreNamedAttribute")
    save.data_type, save.domain = "FLOAT", "POINT"
    save.inputs["Name"].default_value = "marks"
    L.new(math_("MULTIPLY", much, attr("mark_amount")), next(s for s in save.inputs if s.enabled and s.name == "Value"))
    L.new(gi.outputs["Geometry"], save.inputs["Geometry"])
    L.new(save.outputs[0], put.inputs["Geometry"])
    L.new(put.outputs[0], go.inputs[0])
    for i, n in enumerate(N):
        n.location = (i % 6 * 200, -(i // 6) * 220)
    return t


def _paint(o, look, color):
    """Let every material of the ground show the marks."""
    if not o.data.materials:
        o.data.materials.append(bpy.data.materials.new(f"{o.name} Ground"))
    done = []
    for slot in o.material_slots:
        m = slot.material
        if m is None:
            m = slot.material = bpy.data.materials.new(f"{o.name} Ground")
        if m.users > 1:  # the same look elsewhere must stay as it is
            m = slot.material = m.copy()
        nt = m.node_tree
        for n in [n for n in nt.nodes if n.name.startswith("Marks ")]:  # an earlier call
            keep = n.inputs[6].links[0].from_socket if n.name == "Marks Color" and n.inputs[6].links else None
            out = [l.to_socket for l in n.outputs[2].links] if n.name == "Marks Color" else []
            nt.nodes.remove(n)
            for s in out:
                if keep:
                    nt.links.new(keep, s)
        b = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
        if b is None:
            continue
        a = nt.nodes.new("ShaderNodeAttribute")
        a.name, a.attribute_name = "Marks Read", "marks"
        a.location = (b.location.x - 500, b.location.y - 300)

        def blend(socket, value, kind, name):
            n = nt.nodes.new("ShaderNodeMix")
            n.name, n.data_type = name, kind
            fac, lo, hi, out = (0, 6, 7, 2) if kind == "RGBA" else (0, 2, 3, 0)
            n.location = (b.location.x - 220, b.location.y - (0 if kind == "RGBA" else 240))
            nt.links.new(a.outputs["Fac"], n.inputs[fac])
            if socket.links:
                nt.links.new(socket.links[0].from_socket, n.inputs[lo])
            else:
                n.inputs[lo].default_value = socket.default_value
            if value is None:  # the wet version of what is there
                n.blend_type = "MULTIPLY"
                n.inputs[hi].default_value = (LOOKS["wet"]["dark"],) * 3 + (1,)
            else:
                n.inputs[hi].default_value = value
            nt.links.new(n.outputs[out], socket)
        blend(b.inputs["Base Color"], (*color, 1) if look == "paint" else None, "RGBA", "Marks Color")
        blend(b.inputs["Roughness"], LOOKS[look]["rough"], "FLOAT", "Marks Rough")
        done.append(m.name)
    return done


def op_contact_marks(args):
    ground = _obj(_name(args, "ground"))
    if ground.type != "MESH":
        raise OpError(f"{ground.name} is not a mesh")
    if args.get("remove"):
        m = ground.modifiers.get(MOD)
        if m:
            ground.modifiers.remove(m)
        for a in ("mark_first", "mark_last", "mark_move", "mark_amount"):
            if a in ground.data.attributes:
                ground.data.attributes.remove(ground.data.attributes[a])
        ground.pop(KEY, None)
        return {"removed": bool(m)}
    names = args.get("touching")
    if not isinstance(names, list) or not 1 <= len(names) <= 256:
        raise OpError("touching must list 1 to 256 objects or collections")
    things = []
    for n in names:
        if isinstance(n, str) and n not in bpy.data.objects and n in bpy.data.collections:
            things += [o for o in bpy.data.collections[n].all_objects if o.type == "MESH"]
        else:
            things.append(_obj(n))
    things = [o for o in dict.fromkeys(things) if o != ground]
    if not things or any(o.type != "MESH" for o in things):
        raise OpError("touching must name meshes other than the ground (for a character, its body mesh)")
    look = _choice(args, "look", "dent", tuple(LOOKS))
    depth = _num(args, "depth", 0.05 if look == "dent" else 0, 0, 5)
    if look == "dent" and depth == 0:
        raise OpError("a dent needs a depth above 0")
    if ground.data.shape_keys or any(m.type not in ("NODES",) or m.name != MOD for m in ground.modifiers):
        raise OpError(f"{ground.name} has modifiers or shape keys; apply them first (mesh_apply or a plain copy)")
    rim = _num(args, "rim", 0.25 if look == "dent" else 0, 0, 1)
    detail = _num(args, "detail", 0.012, 0.001, 5)
    touch = _num(args, "reach", 0.004, 0, 1)
    color = _vec(args, "color", [0.5, 0.02, 0.02], 0, 1)
    stay = _num(args, "stay_seconds", 0, 0, 1e5) if "stay_seconds" in args else None
    fade = _num(args, "fade_seconds", 1.0, 0.01, 1e5)
    a, b = _frames(args)
    steps = _int(args, "steps", 4, 1, 32)
    sc = _scene()
    back = sc.frame_current
    scale = ground.matrix_world.to_scale()
    if min(scale) <= 0 or max(scale) - min(scale) > 1e-3 * max(scale):
        raise OpError(f"{ground.name} has uneven scale; apply it first")
    if ground.data.users > 1:
        ground.data = ground.data.copy()
    bpy.context.view_layer.update()
    P, _n = _read(ground)
    low, high = P.min(0) - 0.5, P.max(0) + 0.5
    level = depth + touch
    # Pass one: where things come close to the ground. The surface under each point is found by a ray straight down.
    me = ground.data
    me.calc_loop_triangles()
    tri = np.empty(len(me.loop_triangles) * 3, np.int32)
    me.loop_triangles.foreach_get("vertices", tri)
    floor = BVHTree.FromPolygons(P.tolist(), tri.reshape(-1, 3).tolist())
    cell, near, shapes = max(detail * 2, 0.02), {}, {}
    try:
        for i in range((b - a) * steps + 1):
            f = a + i / steps  # a fast foot moves further than its own length in one frame
            if i % (20 * steps) == 0:
                progress(f"finding contacts: frame {f:.0f} of {b}")
            sc.frame_set(int(f), subframe=f - int(f))
            dg = bpy.context.evaluated_depsgraph_get()
            for o in things:
                co, tr = _surface(o, dg)
                if not len(tr) or (co.min(0) > high).any() or (co.max(0) < low).any():
                    continue
                # Points of the thing and the middles of its faces, thinned to one per cell.
                pts = np.concatenate([co, co[tr].mean(1)])
                _k, pick = np.unique(np.floor(pts / cell).astype(np.int64), axis=0, return_index=True)
                hits = []
                for p in pts[pick]:
                    at, _no, _i, far = floor.find_nearest(p.tolist(), level + cell)
                    if at is not None:
                        near[tuple((np.array(at) / cell).astype(int))] = at
                        hits.append(p)
                if hits:
                    hits = np.array(hits)
                    shapes.setdefault(f, []).append((o, hits.min(0) - 4 * cell, hits.max(0) + 4 * cell))
        if not near:
            raise OpError(f"nothing touches {ground.name} between frames {a} and {b}: the closest point must come within {level:.3f} m of it")
        _refine(ground, list(near.values()), 1.5 * cell + rim * depth, detail)
        # Pass two: how high above every ground point the lowest part of each thing passes.
        P, N = _read(ground)
        n = len(P)
        best, first, last = np.full(n, np.inf), np.full(n, 1e6), np.full(n, 1e6)
        start = max(0.3, depth * 2)
        for f, rows in shapes.items():
            progress(f"pressing the marks: frame {f:.0f} of {b}")
            sc.frame_set(int(f), subframe=f - int(f))
            dg = bpy.context.evaluated_depsgraph_get()
            for o, lo, hi in rows:
                under = np.nonzero(((P > lo - [0, 0, level]) & (P < hi + [0, 0, level])).all(1))[0]
                if not len(under):
                    continue
                co, tr = _surface(o, dg)
                body = BVHTree.FromPolygons(co.tolist(), tr.tolist())
                for i in under:
                    at = P[i] - N[i] * start
                    hit = body.ray_cast(at.tolist(), N[i].tolist(), start + level)
                    if hit[0] is None:
                        continue
                    h = hit[3] - start
                    if h < level:
                        first[i] = min(first[i], f)
                        if h < best[i] - 1e-5:
                            best[i], last[i] = h, f
    finally:
        sc.frame_set(back)
    hit = np.isfinite(best)
    if not hit.any():
        raise OpError(f"the ground is too coarse for these contacts; use a smaller detail than {detail:g}")
    amount = hit.astype(float)
    move = np.where(hit, np.clip(np.minimum(best, depth), -0.5 * max(depth, 0.02), depth) - depth, 0.0) if depth else np.zeros(n)
    # Soft edges: a few passes over the neighbours, and a rim where the pushed-out material goes.
    ed = np.empty(len(ground.data.edges) * 2, np.int32)
    ground.data.edges.foreach_get("vertices", ed)
    ed = ed.reshape(-1, 2)
    many = np.maximum(np.bincount(ed.ravel(), minlength=n), 1)

    def spread(x):
        return (np.bincount(ed[:, 0], x[ed[:, 1]], n) + np.bincount(ed[:, 1], x[ed[:, 0]], n)) / many
    if depth and rim:
        wide = -move
        for _ in range(max(2, int(0.35 * depth / detail) + 2)):
            wide = 0.4 * wide + 0.6 * spread(wide)
        move = np.where(hit, move, np.minimum(wide * rim * 1.6, rim * depth))
    for _ in range(2 if depth else 0):  # walls slump a little
        move = 0.5 * move + 0.5 * spread(move)
    amount = np.maximum(amount, np.where(hit, 1, spread(amount)))
    # Points beside a mark move with their earliest neighbour.
    for _ in range(max(2, int(0.35 * depth / detail) + 3)):
        for t in (first, last):
            m = t.copy()
            np.minimum.at(m, ed[:, 0], t[ed[:, 1]])
            np.minimum.at(m, ed[:, 1], t[ed[:, 0]])
            t[~hit] = m[~hit]
    for key, values in (("mark_first", first), ("mark_last", np.maximum(first, last)), ("mark_move", move / scale[0]), ("mark_amount", amount)):
        if key in ground.data.attributes:
            ground.data.attributes.remove(ground.data.attributes[key])
        ground.data.attributes.new(key, "FLOAT", "POINT").data.foreach_set("value", values.astype(np.float32))
    mod = ground.modifiers.get(MOD) or ground.modifiers.new(MOD, "NODES")
    mod.node_group = _tree()
    fps = sc.render.fps / sc.render.fps_base
    ids = {s.name: s.identifier for s in mod.node_group.interface.items_tree if s.in_out == "INPUT"}
    for key, v in (("Layer", depth / scale[0]), ("Fade Start", (stay or 0) * fps), ("Fade Frames", fade * fps if stay is not None else 0.0)):
        getattr(mod.properties.inputs, ids[key]).value = float(v)
    painted = _paint(ground, look, color) if LOOKS[look] else []
    if depth:
        ground.data.polygons.foreach_set("use_smooth", np.ones(len(ground.data.polygons), bool))
    ground[KEY] = json.dumps({"look": look, "depth": depth, "touching": [o.name for o in things], "frames": [a, b]})
    ground.update_tag()
    bpy.context.view_layer.update()
    area = float(np.count_nonzero(hit)) / n
    return {"ground": ground.name, "look": look, "points": n, "marked_points": int(hit.sum()), "marked_share": round(area, 4),
            "frames_touched": [math.floor(first[hit].min()), math.ceil(last[hit].max())], "deepest_m": round(float(-move.min()), 4), "materials": painted,
            "attribute": "marks (0 to 1), for your own materials"}


OPS = {"contact_marks": op_contact_marks}
