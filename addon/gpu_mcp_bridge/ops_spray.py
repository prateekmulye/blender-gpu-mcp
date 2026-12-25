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


def _vapour(name):
    """White vapour inside a dome of radius 1: dense low in the middle, torn at its edge, thinned by the object's own `thick`."""
    m = bpy.data.materials.new(name)
    if not m.node_tree:
        m.use_nodes = True
    t = m.node_tree
    t.nodes.clear()

    def n(kind, ins=None, **kw):
        q = t.nodes.new(kind)
        for k, v in kw.items():
            setattr(q, k, v)
        for k, v in (ins or {}).items():
            if hasattr(v, "is_output"):
                t.links.new(v, q.inputs[k])
            else:
                q.inputs[k].default_value = v
        return q

    def f(op, a, b=0.0):
        return n("ShaderNodeMath", {0: a, 1: b}, operation=op).outputs[0]

    def prop(k):
        return n("ShaderNodeAttribute", attribute_type="OBJECT", attribute_name=k).outputs["Fac"]
    p = n("ShaderNodeTexCoord").outputs["Object"]
    far = n("ShaderNodeVectorMath", {0: p}, operation="LENGTH").outputs["Value"]
    torn = n("ShaderNodeTexNoise", {"Vector": p, "W": f("MULTIPLY", prop("age"), .35), "Scale": 2.6, "Detail": 6.0, "Roughness": .62, "Distortion": .4}, noise_dimensions="4D").outputs[0]
    low = n("ShaderNodeMapRange", {0: n("ShaderNodeSeparateXYZ", {0: p}).outputs[2], 1: 0.0, 2: .12, 3: 0.0, 4: 1.0}, interpolation_type="SMOOTHSTEP").outputs[0]
    # the noise eats into it from outside and never reaches the dome itself, or its round edge shows
    field = f("SUBTRACT", f("ADD", .62, f("MULTIPLY", f("SUBTRACT", torn, .5), 1.5)), far)
    edge = n("ShaderNodeMapRange", {0: far, 1: .98, 2: .7, 3: 0.0, 4: 1.0}, interpolation_type="SMOOTHSTEP").outputs[0]
    body = f("MULTIPLY", n("ShaderNodeMapRange", {0: field, 1: -.12, 2: .5, 3: 0.0, 4: 1.0}, interpolation_type="SMOOTHSTEP").outputs[0], f("MULTIPLY", edge, low))
    white = n("ShaderNodeVolumeScatter", {"Color": (.96, .98, 1, 1), "Density": f("MULTIPLY", body, prop("thick")), "Anisotropy": .25}).outputs[0]
    # light thrown on from drop to drop inside a cloud makes it white; a render that follows light only once leaves it grey
    own = n("ShaderNodeEmission", {0: (.84, .93, 1, 1), 1: f("MULTIPLY", f("MULTIPLY", body, prop("thick")), prop("light"))}).outputs[0]
    n("ShaderNodeOutputMaterial", {1: n("ShaderNodeAddShader", {0: white, 1: own}).outputs[0]})
    return m


def _hang(name, e, i, a, level, start, fps, amount, seconds, parent):
    """The vapour one hard splash leaves: it bursts up with the drops, then hangs, spreads, drifts and thins out."""
    hard, wide = _num(e, "hard", 1.0, .01, 50), _num(e, "width", .5, .001, 200)
    key = f"{name} Haze {i + 1}"
    k, rings = 32, 9
    up = np.linspace(0, math.pi / 2, rings)[:-1]
    P = [(math.cos(u) * math.cos(w), math.cos(u) * math.sin(w), math.sin(u)) for u in up for w in np.arange(k) * 2 * math.pi / k] + [(0, 0, 1)]
    top = len(P) - 1
    F = [(r * k + j, r * k + (j + 1) % k, (r + 1) * k + (j + 1) % k, (r + 1) * k + j) for r in range(rings - 2) for j in range(k)]
    F += [((rings - 2) * k + j, (rings - 2) * k + (j + 1) % k, top) for j in range(k)] + [tuple(range(k - 1, -1, -1))]
    me = bpy.data.meshes.new(key)
    me.from_pydata(P, [], F)
    me.materials.append(_vapour(key))
    ob = bpy.data.objects.new(key, me)
    for c in parent.users_collection:
        c.objects.link(ob)
    ob["bgmcp_spray_of"] = parent.name
    ob["age"], ob["thick"], ob["light"] = 0.0, 0.0, _num(e, "haze_light", 0.0, 0, 1000)
    frames = np.arange(start + int(round(a * fps)), start + int(math.ceil((a + seconds) * fps)) + 1)
    t = (frames - start) / fps - a
    u = np.clip(t / seconds, 0, 1)
    burst = 1 - np.exp(-np.maximum(t, 0) / .38)
    across = wide * (1.0 + 1.5 * burst + 1.3 * u)
    # its flat bottom stays above the waves: where they cut through it, their outline showed
    high = (.25 * hard ** .8 + .3 * wide) * 4.2 * (.08 + .92 * burst) * (1 - .45 * u)
    at = np.asarray(_vec(e, "at", None), float)
    thick = amount * 3.2 / wide * np.clip(t / .12, 0, 1) * (1 - u) ** 1.6
    from .ops_dragon import _key
    _key(ob, f"{key} Move", {("location", 0): at[0] + .25 * t, ("location", 1): at[1] + .1 * t, ("location", 2): np.full(len(t), level + .06 * wide),
                             ("scale", 0): across, ("scale", 1): across, ("scale", 2): high,
                             ('["age"]', 0): t, ('["thick"]', 0): thick}, frames)
    for hide, fr in ((True, frames[0] - 1), (False, frames[0]), (True, frames[-1])):
        ob.hide_render = ob.hide_viewport = hide
        ob.keyframe_insert("hide_render", frame=int(fr)); ob.keyframe_insert("hide_viewport", frame=int(fr))
    return {"haze": key, "frames": [int(frames[0]), int(frames[-1])]}


def _landed(P, V, k, level):
    """Seconds until each drop is back in the water. A drop's height only curves down, so it crosses the water once."""
    lo, hi = np.zeros(len(P)), np.full(len(P), 1.0)

    def z(t):
        u = (1 - np.exp(-t * k)) / k
        return P[:, 2] + V[:, 2] * u - G * (t - u) / k - level
    for _ in range(12):
        hi = np.where(z(hi) > 0, hi * 2, hi)
    for _ in range(24):
        mid = (lo + hi) / 2
        above = z(mid) > 0
        lo, hi = np.where(above, mid, lo), np.where(above, hi, mid)
    return hi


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
    for e in events:
        if e.get("haze") and (e.get("object") or e.get("seconds") or e.get("kind") == "drip"):
            raise OpError("haze needs a single splash with at: it hangs where something hard hit the water")
    seed = _int(args, "seed", 1, 0, 2147483647)
    rng, cap = np.random.default_rng(seed), np.random.default_rng([seed, 1])
    span = [(float(e["t"]), float(e["t"]) + _num(e, "seconds", 0.0, 0, 600)) for e in events]
    f0 = int(math.floor(min(a for a, _ in span) * fps)) - 3
    count = int(math.ceil(max(b for _, b in span) * fps)) + 4 - f0
    follow = _Places(scene, start + f0, count, fps)
    for e in events:
        if e.get("object"):
            follow.want(e)
    follow.read()
    tt = (np.arange(count) + f0) / fps
    P, V, B, S, D, made = [], [], [], [], [], []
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
        drag = np.clip(.008 / size, .15, 6)
        if e.get("largest") is not None:                    # its own dice, so that all other drops stay as they are;
                                                            # a drop made smaller still flies with the water it was torn from
            most = _num(e, "largest", 1, .0005, 5)
            size = np.where(size > most, most * (.45 + .55 * cap.random(n)), size)
        keep = np.ones(n, bool) if near is None else at[:, 2] < level + float(near)
        P.append(p[keep]); V.append(v[keep]); B.append((t * fps + start)[keep]); S.append(size[keep]); D.append(drag[keep])
        made.append({"t": round(a, 2), "drops": int(keep.sum()), "drop_mm": [round(float(x) * 1000, 1) for x in (np.median(size), size.max())]})
    P, V, B, S, D = (np.concatenate(x) for x in (P, V, B, S, D))
    if len(P) > MOST:
        raise OpError(f"{len(P)} drops are too many; at most {MOST}")
    if not len(P):
        raise OpError("no drops: nothing was near the water at those times")
    me = bpy.data.meshes.new(name)
    me.from_pydata(P.tolist(), [], [])
    for k, x, kind in (("born", B, "FLOAT"), ("size", S, "FLOAT"), ("drag", D, "FLOAT"), ("speed", V, "FLOAT_VECTOR")):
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
    for o in [o for o in bpy.data.objects if o.get("bgmcp_spray_of") == name]:      # vapour of the spray it replaces
        was, mats = o.data, list(o.data.materials)
        act = o.animation_data and o.animation_data.action
        bpy.data.objects.remove(o)
        for store, x in [(bpy.data.meshes, was), (bpy.data.actions, act)] + [(bpy.data.materials, q) for q in mats]:
            if x and not x.users:
                store.remove(x)
    for i, (e, (a, _)) in enumerate(zip(events, span)):
        if e.get("haze"):
            made[i].update(_hang(name, e, i, a, level, start, fps, _num(e, "haze", 0, 0, 20), _num(e, "haze_seconds", 5, .2, 600), ob))
    bpy.context.view_layer.update()
    last = B + _landed(P, V, D, level - .02) * fps
    return {"spray": name, "drops": len(P), "splashes": made, "frames": [int(math.ceil(B.min())), int(last.max())]}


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
