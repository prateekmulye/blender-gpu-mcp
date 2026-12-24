"""Drops of water thrown up where something meets the water, and water that runs off what leaves it.
Every drop's whole flight is worked out once, so any frame can be shown or rendered on its own."""

import math

import bpy
import numpy as np

from .ops import OpError, _int, _name, _num, _obj, _scene, _vec
from .ops_micro import _set_input
from .ops_shots import _Places

G = 9.81
MOST = 320_000
OFF_GROUND = .1       # m: a plant further from the ground than this hangs in the air or is buried


def _group():
    g = bpy.data.node_groups.get("Water Spray")
    if g:
        return g
    g = bpy.data.node_groups.new("Water Spray", "GeometryNodeTree")
    I = g.interface
    I.new_socket("Drops", in_out="INPUT", socket_type="NodeSocketGeometry")
    for n, v in (("Frames a second", 24.0), ("Water level", 0.0), ("Size", 1.0)):
        I.new_socket(n, in_out="INPUT", socket_type="NodeSocketFloat").default_value = v
    I.new_socket("Material", in_out="INPUT", socket_type="NodeSocketMaterial")
    I.new_socket("Drops", in_out="OUTPUT", socket_type="NodeSocketGeometry")

    def n(kind, ins=None, **kw):
        q = g.nodes.new(kind)
        for k, v in kw.items():
            setattr(q, k, v)
        for k, v in (ins or {}).items():
            if hasattr(v, "is_output"):
                g.links.new(v, q.inputs[k])
            else:
                q.inputs[k].default_value = v
        return q

    def m(op, a, b=0.0):
        return n("ShaderNodeMath", {0: a, 1: b}, operation=op).outputs[0]

    def v(op, a, b):
        return n("ShaderNodeVectorMath", {0: a, ("Scale" if op == "SCALE" else 1): b}, operation=op).outputs[0]

    def named(name, kind="FLOAT"):
        return n("GeometryNodeInputNamedAttribute", {"Name": name}, data_type=kind).outputs[0]
    i = n("NodeGroupInput").outputs
    frame = n("GeometryNodeInputSceneTime").outputs["Frame"]
    age = m("DIVIDE", m("SUBTRACT", frame, named("born")), i["Frames a second"])
    # small drops are slowed by the air, large ones hardly
    drag = named("drag")
    u = m("DIVIDE", m("SUBTRACT", 1.0, m("EXPONENT", m("MULTIPLY", m("MULTIPLY", age, drag), -1.0))), drag)
    fall = m("MULTIPLY", m("DIVIDE", m("SUBTRACT", age, u), drag), -G)
    speed = named("speed", "FLOAT_VECTOR")
    move = v("ADD", v("SCALE", speed, u), n("ShaderNodeCombineXYZ", {2: fall}).outputs[0])
    left = m("EXPONENT", m("MULTIPLY", m("MULTIPLY", age, drag), -1.0))
    now = v("ADD", v("SCALE", speed, left), n("ShaderNodeCombineXYZ", {2: m("MULTIPLY", m("DIVIDE", m("SUBTRACT", 1.0, left), drag), -G)}).outputs[0])
    kept = n("GeometryNodeStoreNamedAttribute", {"Geometry": i["Drops"], "Name": "going", "Value": now}, data_type="FLOAT_VECTOR", domain="POINT").outputs[0]
    put = n("GeometryNodeSetPosition", {"Geometry": kept, "Offset": move}).outputs[0]
    z = n("ShaderNodeSeparateXYZ", {0: n("GeometryNodeInputPosition").outputs[0]}).outputs[2]
    gone = n("FunctionNodeBooleanMath", {0: n("FunctionNodeCompare", {0: age, 1: 0.0}, operation="LESS_THAN").outputs[0],
                                         1: n("FunctionNodeCompare", {0: z, 1: i["Water level"]}, operation="LESS_THAN").outputs[0]}, operation="OR").outputs[0]
    left_ = n("GeometryNodeDeleteGeometry", {"Geometry": put, "Selection": gone}, domain="POINT").outputs[0]
    ball = n("GeometryNodeMeshIcoSphere", {"Radius": 1.0, "Subdivisions": 1}).outputs[0]
    ball = n("GeometryNodeSetShadeSmooth", {0: ball}).outputs[0]
    ball = n("GeometryNodeSetMaterial", {"Geometry": ball, "Material": i["Material"]}).outputs[0]
    going = named("going", "FLOAT_VECTOR")
    turn = n("FunctionNodeAlignRotationToVector", {"Vector": going}, axis="Z").outputs[0]
    size = m("MULTIPLY", named("size"), i["Size"])
    long_ = m("ADD", 1.0, m("MINIMUM", m("MULTIPLY", n("ShaderNodeVectorMath", {0: going}, operation="LENGTH").outputs["Value"], .12), 1.6))
    scale = v("SCALE", n("ShaderNodeCombineXYZ", {0: 1.0, 1: 1.0, 2: long_}).outputs[0], size)
    out = n("GeometryNodeInstanceOnPoints", {"Points": n("GeometryNodeMeshToPoints", {0: left_}).outputs[0], "Instance": ball, "Rotation": turn, "Scale": scale}).outputs[0]
    n("NodeGroupOutput", {0: out})
    return g


def _drop_look():
    m = bpy.data.materials.get("Water Drops")
    if m:
        return m
    m = bpy.data.materials.new("Water Drops")
    if hasattr(m, "use_nodes") and not m.node_tree:
        m.use_nodes = True
    p = next(q for q in m.node_tree.nodes if q.type == "BSDF_PRINCIPLED")
    p.inputs["Base Color"].default_value = (.93, .97, 1, 1)
    p.inputs["Roughness"].default_value = .04
    p.inputs["IOR"].default_value = 1.33
    p.inputs["Transmission Weight"].default_value = .35     # torn water is full of air: whiter than glass
    m.diffuse_color = (.85, .93, 1, 1)
    return m


def op_water_spray(args):
    scene = _scene()
    fps = scene.render.fps / scene.render.fps_base
    start = _int(args, "frame_start", scene.frame_start, -100000, 1000000)
    name = _name({"name": args.get("name") or "Spray"}, "name")
    old = bpy.data.objects.get(name)
    if old and not (args.get("replace") and old.get("bgmcp_spray")):
        raise OpError(f"an object named {name} already exists" + ("" if args.get("replace") else "; replace makes this spray again"))
    level = _num(args, "water_level", 0.0, -1e4, 1e4)
    events = args.get("splashes") or []
    if not events:
        raise OpError("give at least one splash")
    rng = np.random.default_rng(_int(args, "seed", 1, 0, 2147483647))
    span = [(float(e["t"]), float(e["t"]) + _num(e, "seconds", 0.0, 0, 600)) for e in events]
    f0 = int(math.floor(min(a for a, _ in span) * fps)) - 3
    count = int(math.ceil(max(b for _, b in span) * fps)) + 4 - f0
    follow = _Places(scene, start + f0, count, fps)
    for e in events:
        if e.get("object"):
            follow.want(e)
    follow.read()
    tt = (np.arange(count) + f0) / fps
    P, V, B, S, made = [], [], [], [], []
    for e, (a, b) in zip(events, span):
        hard, wide = _num(e, "hard", 1.0, .01, 50), _num(e, "width", .5, .001, 200)
        n = _int(e, "drops", int(min(20000, 2600 * hard * max(1.0, (b - a) * 1.5))), 1, 50000)
        t = a + (b - a) * rng.random(n) + (.07 * rng.random(n) if b == a else 0)
        if e.get("object"):
            q = follow.get(e, 0)
            at = np.stack([np.interp(t, tt, q[:, j]) for j in range(3)], 1) + np.asarray(_vec(e, "offset", (0, 0, 0)), float)
            drift = np.stack([np.interp(t, tt, np.gradient(q[:, j], 1 / fps)) for j in range(3)], 1)
        else:
            at = np.tile(np.asarray(_vec(e, "at", None), float), (n, 1)); drift = np.zeros((n, 3))
        near = e.get("only_below")                          # wakes and drips stop once it is high above the water
        ang, r = 2 * np.pi * rng.random(n), np.sqrt(rng.random(n))
        ring = np.stack([np.cos(ang), np.sin(ang), 0 * ang], 1)
        kind = e.get("kind", "splash")
        if kind == "drip":                                  # falls off: carried by what it fell from
            p = at + rng.normal(size=(n, 3)) * wide * .5
            v = drift * _num(e, "carry", .75, 0, 1) + rng.normal(size=(n, 3)) * .35 * hard
        else:                                               # a crown: steep and fast near the edge, lower outside
            rim = wide * (.55 + .5 * r)
            p = at + ring * rim[:, None]; p[:, 2] = level + .01
            up = 3.4 * hard ** .5 * (.25 + .75 * rng.random(n) ** 1.6)
            out = up * (.22 + .38 * rng.random(n))
            clump = 1 + .45 * np.sin(ang * 5 + 3 * rng.random()) * rng.random(n)     # fingers, not an even ring
            v = ring * out[:, None] + np.array([0, 0, 1.0]) * (up * clump)[:, None] + drift * [.35, .35, 0]
        size = _num(e, "drop_size", .0075, .0005, 5) * np.exp(rng.normal(size=n) * .55) * (1 if kind == "drip" else hard ** .3)
        keep = np.ones(n, bool) if near is None else at[:, 2] < level + float(near)
        P.append(p[keep]); V.append(v[keep]); B.append((t * fps + start)[keep]); S.append(size[keep])
        made.append({"t": round(a, 2), "drops": int(keep.sum())})
    P, V, B, S = np.concatenate(P), np.concatenate(V), np.concatenate(B), np.concatenate(S)
    if len(P) > MOST:
        raise OpError(f"{len(P)} drops are too many; at most {MOST}")
    if not len(P):
        raise OpError("no drops: nothing was near the water at those times")
    me = bpy.data.meshes.new(name)
    me.from_pydata(P.tolist(), [], [])
    for k, x, kind in (("born", B, "FLOAT"), ("size", S, "FLOAT"), ("drag", np.clip(.008 / S, .15, 6), "FLOAT"), ("speed", V, "FLOAT_VECTOR")):
        me.attributes.new(k, kind, "POINT").data.foreach_set("vector" if kind == "FLOAT_VECTOR" else "value", x.astype("f").ravel())
    mat = _drop_look()
    if old:
        ob, was = old, old.data
        ob.data = me
        if not was.users:
            bpy.data.meshes.remove(was)
        for m in [m for m in ob.modifiers if m.name == "Water Spray"]:
            ob.modifiers.remove(m)
    else:
        ob = bpy.data.objects.new(name, me)
        scene.collection.objects.link(ob)
    ob["bgmcp_spray"] = True
    me.materials.append(mat)
    mod = ob.modifiers.new("Water Spray", "NODES")
    mod.node_group = _group()
    ids = {s.name: s.identifier for s in mod.node_group.interface.items_tree if s.in_out == "INPUT"}
    for k, x in (("Frames a second", float(fps)), ("Water level", level - .02), ("Material", mat)):
        _set_input(mod, ids[k], x)
    bpy.context.view_layer.update()
    return {"spray": name, "drops": len(P), "splashes": made, "frames": [int(B.min()), int(B.max()) + int(2.5 * fps)]}


def op_plants_clear(args):
    """Take away the loose points of one plant mesh that stand under water or under another surface.
    With a ground, what counts is whether the ground at that place is under the surface: plants an
    artist pasted keep their height when a lake is dug below them, and would hang over the water."""
    ob, over = _obj(args.get("plants")), _obj(args.get("under"))
    ground = _obj(args["ground"]) if args.get("ground") else None
    if any(o.type != "MESH" for o in (ob, over, ground) if o):
        raise OpError("plants, under and ground must be meshes")
    if args.get("settle") and not ground:
        raise OpError("settle needs ground: what the plants are set down on")
    if len(ob.data.edges) or len(ob.data.polygons):
        raise OpError(f"{ob.name} is a shape, not a layer of plants; nothing was changed")
    if ob.data.users > 1:
        raise OpError(f"{ob.name} shares its plants with another object, which would lose them too; make it a real copy first")
    import bmesh
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    bpy.context.view_layer.update()
    deps = bpy.context.evaluated_depsgraph_get()

    def tree_of(o):
        e = o.evaluated_get(deps)
        shape = e.to_mesh()
        bm = bmesh.new(); bm.from_mesh(shape); bm.transform(o.matrix_world)
        tree = BVHTree.FromBMesh(bm); bm.free(); e.to_mesh_clear()
        return tree

    roof, soil = tree_of(over), tree_of(ground) if ground else None
    M = ob.matrix_world
    up, down, hi = Vector((0, 0, 1)), Vector((0, 0, -1)), 1e5
    gone, no_ground, loose = [], 0, []
    for q in ob.data.vertices:
        c = M @ q.co
        if soil:
            stood = c
            c = soil.ray_cast(Vector((c.x, c.y, hi)), down)[0]
            if c is None:
                no_ground += 1
                continue
            if abs(stood.z - c.z) > OFF_GROUND and not roof.ray_cast(c + up * 1e-3, up)[0]:
                loose.append((q.index, c))
        if roof.ray_cast(c + up * 1e-3, up)[0]:
            gone.append(q.index)
    total = len(ob.data.vertices)
    if args.get("settle") and not args.get("only_count"):
        back = M.inverted()
        for i, c in loose:
            ob.data.vertices[i].co = back @ c
        ob.data.update()
    if gone and not args.get("only_count"):
        bm = bmesh.new(); bm.from_mesh(ob.data); bm.verts.ensure_lookup_table()
        bmesh.ops.delete(bm, geom=[bm.verts[i] for i in gone], context="VERTS")
        bm.to_mesh(ob.data); bm.free(); ob.data.update()
    return {"plants": ob.name, "cleared" if not args.get("only_count") else "would_clear": len(gone), "left": total - len(gone),
            **({("would_settle" if args.get("only_count") else "settled") if args.get("settle") else "off_the_ground": len(loose)} if soil else {}),
            **({"note": f"{no_ground} plants stand beside {ground.name} and stay"} if no_ground else {})}


OPS = {"water_spray": op_water_spray, "plants_clear": op_plants_clear}
