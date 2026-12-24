"""Steep limestone mountains with mist around a scene: every mountain is an object that can be moved, turned and scaled."""

import json
import math

import bpy
import numpy as np
from mathutils import Matrix, Vector, noise

from .ops import OpError, _int, _name, _num, _obj, _scene, _vec
from .ops_dragon import _Nodes
from .ops_micro import _set_input

KEY = "bgmcp_mountains"
SHAPES = 7


def smooth(x, a, b):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def _fbm(P, octaves=5, ridged=False):
    if ridged:
        return np.array([noise.ridged_multi_fractal(p, 0.9, 2.1, octaves, 1.0, 2.0) for p in P.tolist()])
    return np.array([noise.fractal(p, 0.9, 2.05, octaves) for p in P.tolist()])


# ---------------------------------------------------------------- one mountain, 1 high

def _tower(rng, width, lean, steep, top, around, up, seed):
    """A limestone tower: near vertical walls, a rounded wooded head and a skirt of fallen rock."""
    a = np.linspace(0, 2 * np.pi, around, endpoint=False)
    v = np.concatenate([np.linspace(-.10, .10, max(6, up // 6), endpoint=False), np.linspace(.10, .985, up), 1 - .015 * np.linspace(.8, 0, 6) ** 2])
    n = len(v)
    A, V = np.meshgrid(a, v)
    h = np.clip(V, 0, 1)
    r = width * np.power(np.clip(1 - np.power(h, steep), 0, 1), top)
    r += width * (.42 * np.exp(-h / .07) + .22 * np.exp(-h / .22))
    r += width * .5 * np.clip(-V, 0, 1) * 3
    # an uneven outline, buttresses that run up the wall, ledges that run around it
    dx, dy = np.cos(A), np.sin(A)
    P = np.stack([dx * .9, dy * .9, V * .9], 2).reshape(-1, 3) + seed
    wall = np.clip(1.15 - h ** 6, 0, 1)
    big = _fbm(P * 1.1, 3).reshape(A.shape)
    flute = _fbm(np.stack([dx * 3.4, dy * 3.4, V * 1.1], 2).reshape(-1, 3) + seed * 2, 5, True).reshape(A.shape)
    ledge = _fbm(np.stack([dx * 1.3, dy * 1.3, V * 9.0], 2).reshape(-1, 3) - seed, 4).reshape(A.shape)
    fine = _fbm(np.stack([dx * 9, dy * 9, V * 11.0], 2).reshape(-1, 3) + seed * 3, 4).reshape(A.shape)
    r = r * (1 + .42 * big) + width * wall * (.15 * (flute - 1.1) + .10 * ledge + .055 * fine)
    r = np.maximum(r, 0)
    r[-1] = 0
    z = V + .02 * fine * wall + .05 * big * smooth(h, .5, 1)
    x = r * dx + lean[0] * h ** 1.5
    y = r * dy + lean[1] * h ** 1.5
    co = np.stack([x, y, z], 2).reshape(-1, 3)
    i = (np.arange(n - 1)[:, None] * around + np.arange(around)[None]).ravel()
    j = (np.arange(n - 1)[:, None] * around + (np.arange(around)[None] + 1) % around).ravel()
    return co, np.stack([i, j, j + around, i + around], 1)


def _mountain(name, seed, detail):
    """Two to four towers grown together; the first is the tallest."""
    rng = np.random.default_rng(seed)
    parts, base = [], 0
    count = int(rng.integers(2, 5))
    for k in range(count):
        tall = 1.0 if k == 0 else float(rng.uniform(.42, .86))
        wide = float(rng.uniform(.15, .24)) * (1.0 if k == 0 else 1.1)
        ang = rng.uniform(0, 2 * math.pi)
        off = 0 if k == 0 else float(rng.uniform(.16, .36))
        co, f = _tower(rng, wide / tall, rng.uniform(-.09, .09, 2), float(rng.uniform(2.6, 5.5)), float(rng.uniform(.45, .75)),
                       int(170 * detail), int(120 * detail), rng.uniform(-50, 50, 3))
        parts.append((co * tall + np.array([math.cos(ang) * off, math.sin(ang) * off, 0]), f + base))
        base += len(co)
    co, f = np.concatenate([p[0] for p in parts]), np.concatenate([p[1] for p in parts])
    me = bpy.data.meshes.new(name)
    me.vertices.add(len(co)); me.vertices.foreach_set("co", co.astype("f").ravel())
    me.loops.add(f.size); me.loops.foreach_set("vertex_index", f.astype("i").ravel())
    me.polygons.add(len(f)); me.polygons.foreach_set("loop_start", np.arange(0, f.size, 4, dtype="i"))
    me.polygons.foreach_set("use_smooth", np.ones(len(f), bool))
    me.update(calc_edges=True); me.validate()
    return me


# ---------------------------------------------------------------- looks

def _haze(scene):
    """One shared group: how much air stands between the camera and a point, and its color. Its sliders are in every material it sits in."""
    g = bpy.data.node_groups.get("Mountain Mist")
    if g:
        return g
    g = bpy.data.node_groups.new("Mountain Mist", "ShaderNodeTree")
    I = g.interface
    I.new_socket("Shader", in_out="INPUT", socket_type="NodeSocketShader")
    for n, v, hi in (("Clear distance", 900.0, 1e5), ("Mist height", 26.0, 1e4), ("Mist", 1.0, 10.0), ("Level", 0.0, 1e4), ("Clear around", 100.0, 1e5)):
        s = I.new_socket(n, in_out="INPUT", socket_type="NodeSocketFloat")
        s.default_value, s.min_value, s.max_value = v, 0 if n != "Level" else -1e4, hi
    for n, c in (("Air", (1.25, 1.52, 1.66, 1)), ("Air toward the sun", (2.5, 2.65, 2.5, 1))):
        I.new_socket(n, in_out="INPUT", socket_type="NodeSocketColor").default_value = c
    I.new_socket("Toward the sun", in_out="INPUT", socket_type="NodeSocketVector").default_value = (.545, -.65, .53)
    I.new_socket("Middle", in_out="INPUT", socket_type="NodeSocketVector")
    I.new_socket("Shader", in_out="OUTPUT", socket_type="NodeSocketShader")
    t = g.nodes

    def n(kind, ins=None, **kw):
        q = t.new(kind)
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
    i = n("NodeGroupInput").outputs
    far = n("ShaderNodeCameraData").outputs["View Distance"]
    geo = n("ShaderNodeNewGeometry").outputs
    z = m("MAXIMUM", m("SUBTRACT", n("ShaderNodeSeparateXYZ", {0: geo["Position"]}).outputs[2], i["Level"]), 0.0)
    time = n("ShaderNodeValue", label="Drift")
    time.name = "Drift"
    d = g.driver_add('nodes["Drift"].outputs[0].default_value').driver
    d.type = "SUM"
    v = d.variables.new(); v.type = "CONTEXT_PROP"; v.targets[0].context_property = "ACTIVE_SCENE"; v.targets[0].data_path = "frame_current"
    slide = n("ShaderNodeCombineXYZ", {0: m("MULTIPLY", time.outputs[0], .035), 1: m("MULTIPLY", time.outputs[0], .012)}).outputs[0]
    p = n("ShaderNodeVectorMath", {0: n("ShaderNodeVectorMath", {0: geo["Position"], 1: slide}, operation="ADD").outputs[0], 1: (1, 1, 2.6)}, operation="MULTIPLY").outputs[0]
    puff = n("ShaderNodeTexNoise", {"Vector": p, "Scale": .0085, "Detail": 5.0, "Roughness": .55}).outputs[0]
    lift = m("MULTIPLY", m("ADD", .35, m("MULTIPLY", puff, 1.9)), i["Mist height"])  # the mist lies in uneven banks
    low = m("EXPONENT", m("MULTIPLY", m("POWER", m("DIVIDE", z, lift), 1.35), -1.0))
    # the scene itself stays clear: the air thickens from its edge outward, so nothing shows where the old ground and water end
    flat = n("ShaderNodeVectorMath", {0: n("ShaderNodeVectorMath", {0: geo["Position"], 1: i["Middle"]}, operation="SUBTRACT").outputs[0], 1: (1, 1, 0)}, operation="MULTIPLY").outputs[0]
    out_ = m("SUBTRACT", n("ShaderNodeVectorMath", {0: flat}, operation="LENGTH").outputs["Value"], i["Clear around"])
    out_ = m("MINIMUM", m("DIVIDE", m("MAXIMUM", out_, 0.0), 260.0), 1.0)
    out_ = m("MULTIPLY", out_, m("SUBTRACT", 2.0, out_))
    thick = m("ADD", m("DIVIDE", far, i["Clear distance"]), m("MULTIPLY", m("MULTIPLY", low, i["Mist"]), m("MULTIPLY", far, .0050)))
    thick = m("MULTIPLY", thick, out_)
    veil = m("SUBTRACT", 1.0, m("EXPONENT", m("MULTIPLY", thick, -1.0)))
    look = n("ShaderNodeVectorMath", {0: geo["Incoming"], 1: i["Toward the sun"]}, operation="DOT_PRODUCT").outputs["Value"]
    glow = m("POWER", m("MAXIMUM", m("MULTIPLY", look, -1.0), 0.0), 5.0)
    col = n("ShaderNodeMix", {0: glow, 6: i["Air"], 7: i["Air toward the sun"]}, data_type="RGBA").outputs[2]
    air = n("ShaderNodeEmission", {0: col, 1: 1.0}).outputs[0]
    out = n("ShaderNodeMixShader", {0: veil, 1: i["Shader"], 2: air}).outputs[0]
    n("NodeGroupOutput", {0: out})
    return g


def _air(q, level, mist, clear, sun, middle, around):
    for k, v in (("Level", level), ("Mist", mist), ("Clear distance", clear), ("Toward the sun", sun), ("Middle", middle), ("Clear around", around)):
        q.inputs[k].default_value = v


def _finish(g, shader, scene, *air):
    q = g.n("ShaderNodeGroup", node_tree=_haze(scene))
    g.t.links.new(shader, q.inputs["Shader"])
    _air(q, *air)
    return g.end(q.outputs[0])


def _rock(name, *look):
    g = _Nodes(name)
    geo = g.n("ShaderNodeNewGeometry").outputs
    P = geo["Position"]
    nz = g.n("ShaderNodeSeparateXYZ", {0: geo["Normal"]}).outputs[2]

    def tex(scale, sq=(1, 1, 1), detail=6.0, rough=.6):
        return g.n("ShaderNodeTexNoise", {"Vector": g.n("ShaderNodeVectorMath", {0: P, 1: sq}, operation="MULTIPLY").outputs[0], "Scale": scale, "Detail": detail, "Roughness": rough}).outputs[0]
    streak, patch, grain = tex(.11, (1, 1, .14)), tex(.035), tex(.6, detail=5.0)
    col = g.mix(g.ramp(streak, .36, .62), (.075, .072, .066), (.33, .31, .275))
    col = g.mix(g.ramp(patch, .45, .7, 0, .6), col, (.36, .285, .20))
    col = g.mix(g.ramp(grain, .35, .7, 0, .35), col, (.12, .115, .10))
    moss = g.math("ADD", g.math("ADD", nz, g.math("MULTIPLY", g.math("SUBTRACT", grain, .5), 1.1)), g.math("MULTIPLY", g.math("SUBTRACT", patch, .5), 1.5))
    leaf = g.mix(g.ramp(grain, .3, .7), (.014, .032, .010), (.055, .095, .025))
    green = g.ramp(moss, .20, .42)
    col = g.mix(green, col, leaf)
    h = g.math("ADD", g.math("MULTIPLY", streak, 2.5), g.math("ADD", grain, g.math("MULTIPLY", green, .8)))
    bump = g.n("ShaderNodeBump", {"Height": h, "Strength": .8, "Distance": 1.6}).outputs[0]
    p = g.n("ShaderNodeBsdfPrincipled", {"Base Color": col, "Roughness": .92, "Normal": bump, "Specular IOR Level": .2})
    return _finish(g, p.outputs[0], *look)


def _leaf(name, dark, light, *look):
    g = _Nodes(name)
    P = g.n("ShaderNodeNewGeometry").outputs["Position"]
    r = g.n("ShaderNodeObjectInfo").outputs["Random"]
    n = g.n("ShaderNodeTexNoise", {"Vector": P, "Scale": 1.1, "Detail": 5.0, "Roughness": .7}).outputs[0]
    col = g.mix(g.math("ADD", g.math("MULTIPLY", n, .8), g.math("MULTIPLY", r, .4)), dark, light)
    bump = g.n("ShaderNodeBump", {"Height": n, "Strength": 1.0, "Distance": 1.2}).outputs[0]
    p = g.n("ShaderNodeBsdfPrincipled", {"Base Color": col, "Roughness": .8, "Normal": bump, "Specular IOR Level": .2})
    return _finish(g, p.outputs[0], *look)


def _land_look(name, *look):
    g = _Nodes(name)
    P = g.n("ShaderNodeNewGeometry").outputs["Position"]
    a = g.n("ShaderNodeTexNoise", {"Vector": P, "Scale": .03, "Detail": 7.0}).outputs[0]
    b = g.n("ShaderNodeTexNoise", {"Vector": P, "Scale": .7, "Detail": 5.0}).outputs[0]
    col = g.mix(g.ramp(a, .35, .65), (.045, .085, .018), (.095, .125, .035))
    col = g.mix(g.ramp(b, .4, .7, 0, .5), col, (.03, .055, .012))
    bump = g.n("ShaderNodeBump", {"Height": b, "Strength": .6, "Distance": .6}).outputs[0]
    p = g.n("ShaderNodeBsdfPrincipled", {"Base Color": col, "Roughness": .95, "Normal": bump, "Specular IOR Level": .15})
    return _finish(g, p.outputs[0], *look)


def _bush(name, seed, squash):
    """A round, leafy clump, 1 wide: a dark heart with a coat of small leaves."""
    rng = np.random.default_rng(seed)
    balls = [((0, 0, .32 * squash), .34)] + [((*rng.uniform(-.27, .27, 2), rng.uniform(.18, .55) * squash), float(rng.uniform(.15, .25))) for _ in range(6)]
    v, f = [], []
    for c, r in balls:
        n = int(1500 * r * r / .115)
        d = rng.normal(size=(n, 3)); d /= np.linalg.norm(d, axis=1)[:, None]
        at = np.array(c) + d * (r * rng.uniform(.80, 1.10, n))[:, None] * np.array([1, 1, squash ** .5])
        side = np.cross(d, rng.normal(size=(n, 3))); side /= np.linalg.norm(side, axis=1)[:, None]
        tip = np.cross(d, side) + d * rng.uniform(-.2, .8, n)[:, None]
        s = rng.uniform(.035, .065, n)[:, None]
        k = sum(len(x) for x in v)
        v.append(np.stack([at - side * s * .6, at - tip * s * .4 + d * .004, at + side * s * .6, at + tip * s * 1.5], 1).reshape(-1, 3))
        f.append(np.arange(n * 4).reshape(-1, 4) + k)
    me = bpy.data.meshes.new(name)
    me.from_pydata(np.concatenate(v).tolist(), [], np.concatenate(f).tolist())
    import bmesh
    bm = bmesh.new(); bm.from_mesh(me)
    for c, r in balls:
        bmesh.ops.create_icosphere(bm, subdivisions=1, radius=r * .84, matrix=Matrix.Translation(c))
    bm.to_mesh(me); bm.free()
    return me


# ---------------------------------------------------------------- growing things on it, kept live

def _grow_group(plants):
    """Bushes on every ledge and head: a modifier with sliders, so they follow when a mountain is moved or scaled."""
    name = "Mountain Bushes"
    g = bpy.data.node_groups.get(name)
    if g:
        return g
    g = bpy.data.node_groups.new(name, "GeometryNodeTree")
    g.is_modifier = True
    I = g.interface
    I.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    for n, v, hi in (("Per square meter", .02, 10.0), ("Size", 6.0, 100.0), ("Flattest wall", .30, 1.0), ("From height", 0.0, 1e4)):
        s = I.new_socket(n, in_out="INPUT", socket_type="NodeSocketFloat"); s.default_value, s.min_value, s.max_value = v, 0 if n != "From height" else -hi, hi
    s = I.new_socket("Seed", in_out="INPUT", socket_type="NodeSocketInt"); s.default_value = 0
    I.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")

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
    i = n("NodeGroupInput").outputs
    up = n("ShaderNodeSeparateXYZ", {0: n("GeometryNodeInputNormal").outputs[0]}).outputs[2]
    pick = n("FunctionNodeCompare", {0: up, 1: i["Flattest wall"]}, data_type="FLOAT", operation="GREATER_THAN").outputs[0]
    place = n("ShaderNodeSeparateXYZ", {0: n("GeometryNodeInputPosition").outputs[0]}).outputs[2]
    dry = n("FunctionNodeCompare", {0: place, 1: i["From height"]}, data_type="FLOAT", operation="GREATER_THAN").outputs[0]
    pick = n("FunctionNodeBooleanMath", {0: pick, 1: dry}, operation="AND").outputs[0]
    scale = n("GeometryNodeObjectInfo", transform_space="ORIGINAL")
    self_ = n("GeometryNodeSelfObject").outputs[0]
    g.links.new(self_, scale.inputs[0])
    k = n("ShaderNodeSeparateXYZ", {0: scale.outputs["Scale"]}).outputs[2]
    dens = n("ShaderNodeMath", {0: i["Per square meter"], 1: n("ShaderNodeMath", {0: k, 1: k}, operation="MULTIPLY").outputs[0]}, operation="MULTIPLY").outputs[0]
    pts = n("GeometryNodeDistributePointsOnFaces", {"Mesh": i["Geometry"], "Selection": pick, "Density": dens, "Seed": i["Seed"]})
    col = n("GeometryNodeCollectionInfo", {"Collection": plants, "Separate Children": True, "Reset Children": True})
    turn = n("FunctionNodeRandomValue", {0: (0, 0, 0), 1: (.25, .25, 6.283)}, data_type="FLOAT_VECTOR").outputs[0]
    pick = n("FunctionNodeRandomValue", data_type="FLOAT")
    lo_, hi_ = [q for q in pick.inputs if q.name in ("Min", "Max") and q.type == "VALUE"]
    lo_.default_value, hi_.default_value = .55, 1.35
    big = next(q for q in pick.outputs if q.type == "VALUE")
    size = n("ShaderNodeMath", {0: n("ShaderNodeMath", {0: big, 1: i["Size"]}, operation="MULTIPLY").outputs[0], 1: k}, operation="DIVIDE").outputs[0]
    inst = n("GeometryNodeInstanceOnPoints", {"Points": pts.outputs[0], "Instance": col.outputs[0], "Pick Instance": True, "Rotation": turn, "Scale": size}).outputs[0]
    out = n("GeometryNodeJoinGeometry")
    g.links.new(i["Geometry"], out.inputs[0]); g.links.new(inst, out.inputs[0])
    n("NodeGroupOutput", {0: out.outputs[0]})
    return g


def _bushes(ob, group, seed, per, size, wall, low=0.0):
    m = ob.modifiers.new("Bushes", "NODES")
    m.node_group = group
    for item in group.interface.items_tree:
        v = {"Per square meter": per, "Size": size, "Flattest wall": wall, "Seed": seed, "From height": low}.get(item.name)
        if v is not None and item.in_out == "INPUT":
            _set_input(m, item.identifier, v)
    return m


def _edge_loop(ob):
    """The outline of a square piece of ground in world space, by angle around its middle."""
    me = ob.data
    n = len(me.vertices)
    co = np.empty(n * 3, "f"); me.vertices.foreach_get("co", co)
    M = np.array(ob.matrix_world)
    co = co.reshape(-1, 3) @ M[:3, :3].T + M[:3, 3]
    lo, hi = co[:, :2].min(0), co[:, :2].max(0)
    on = (np.abs(co[:, 0] - lo[0]) < .02) | (np.abs(co[:, 0] - hi[0]) < .02) | (np.abs(co[:, 1] - lo[1]) < .02) | (np.abs(co[:, 1] - hi[1]) < .02)
    c = co[on]
    mid = (lo + hi) / 2
    a = np.arctan2(c[:, 1] - mid[1], c[:, 0] - mid[0])
    k = np.argsort(a, kind="stable")
    c = c[k]
    keep = np.concatenate([[True], np.linalg.norm(np.diff(c[:, :2], axis=0), axis=1) > 1e-3])
    return c[keep], mid


def _lake_shape(x, y, lake):
    """How deep inside the lake a point is, 0 at the shore, in meters (negative on land)."""
    along = lake["from_y"] - y
    t = np.clip(along / lake["length"], 0, 1)
    half0, half1 = (lake["x"][1] - lake["x"][0]) / 2, lake["width"] / 2
    mid = (lake["x"][0] + lake["x"][1]) / 2 + lake.get("bend", 0) * t ** 1.5
    half = half0 + (half1 - half0) * smooth(t, 0, .55)
    half = half * np.sqrt(np.clip(1 - smooth(t, .72, 1.0) ** 2, 0, 1))
    w = np.sin(x * .021 + 1.3) * 9 + np.sin(y * .034 + x * .017) * 7 + np.sin(y * .083 + 2) * 2.5
    return half - np.abs(x - mid) + w * smooth(along, 5, 70) + np.where(along < 0, along, 0)


def op_mountains_new(args):
    scene = _scene()
    name = _name({"name": args.get("name") or "Mountains"}, "name")
    ground = _obj(args.get("ground"))
    if ground.type != "MESH":
        raise OpError("ground must be the mesh the scene stands on")
    seed = _int(args, "seed", 1, 0, 10 ** 6)
    count = _int(args, "count", 46, 1, 400)
    near, far = _num(args, "nearest", 210, 5, 1e5), _num(args, "farthest", 1150, 10, 1e5)
    tall = args.get("height") or [90, 260]
    detail = _num(args, "detail", 1.0, .2, 3)
    mist = _num(args, "mist", 1.0, 0, 10)
    clear = _num(args, "clear_distance", 2600, 50, 1e6)
    lake = args.get("lake")
    if lake:
        lake = {"length": 900.0, "width": 420.0, "bend": 0.0, **lake}
    if name in bpy.data.collections:
        raise OpError(f"{name} exists already; move its mountains by hand or choose another name")
    if lake and lake.get("material") and lake["material"] not in bpy.data.materials:
        raise OpError(f"no material named {lake['material']}")
    ring, mid = _edge_loop(ground)
    span = float(np.abs(ring[:, :2] - mid).max())
    if near < span * 1.42:
        near = span * 1.42
    if far <= near:
        if args.get("farthest") is not None:
            raise OpError(f"farthest must lie beyond nearest, which is {near:.0f} m here")
        far = near + 940
    level = float(lake["level"]) if lake else float(ring[:, 2].min())
    sun = next((o for o in scene.objects if o.type == "LIGHT" and o.data.type == "SUN"), None)
    way = tuple((sun.matrix_world.to_3x3() @ Vector((0, 0, 1))).normalized()) if sun else (.5, -.6, .6)
    col = bpy.data.collections.new(name); scene.collection.children.link(col)
    kit = bpy.data.collections.new(f"{name} Plants")
    look = (scene, level, mist, clear, way, (float(mid[0]), float(mid[1]), 0.0), span)
    rock = _rock(f"{name} Rock", *look)
    col["bgmcp_rock"] = rock                               # Blender numbers the name when an artist has it already
    leaves = [_leaf(f"{name} Leaves {i + 1}", *c, *look) for i, c in enumerate((((.012, .03, .008), (.055, .10, .022)), ((.02, .036, .008), (.10, .125, .03)), ((.010, .026, .012), (.035, .07, .03))))]
    for i in range(6):
        me = _bush(f"{name} Bush {i + 1}", seed * 31 + i, (.95, 1.25, .8, 1.5, 1.1, .9)[i])
        me.materials.append(leaves[i % 3])
        kit.objects.link(bpy.data.objects.new(me.name, me))
    grow = _grow_group(kit)
    rng = np.random.default_rng(seed)
    # the land between the scene and the mountains
    steps = np.concatenate([[0], np.geomspace(1.5, 60, 26), np.linspace(68, far * 1.6, 74)])
    d = ring[:, :2] - mid
    r0 = np.linalg.norm(d, axis=1)
    u = d / r0[:, None]
    rr = r0[None] + steps[:, None]
    round_ = smooth(steps, 20, 160)[:, None]
    rr = rr * (1 - round_) + (span * 1.2 + steps[:, None]) * round_
    X, Y = mid[0] + rr * u[None, :, 0], mid[1] + rr * u[None, :, 1]
    P = np.stack([X.ravel() * .006, Y.ravel() * .006, np.full(X.size, seed * 7.3)], 1)
    roll = _fbm(P, 5).reshape(X.shape)
    base = level + 5 + 9 * roll + 14 * smooth(steps, 200, 900)[:, None] * (roll + .4)
    w = smooth(steps, 0, 46)[:, None]
    # keep the slope the ground already has at its edge for a few meters
    Z = ring[None, :, 2] * (1 - w) + base * w
    if lake:
        inside = _lake_shape(X, Y, lake)
        bank = smooth(inside, -14, 3)
        bed = level - 5.0 * smooth(inside, -1, 26) - .25
        Zl = Z * (1 - bank) + np.minimum(bed, Z) * bank
        dry = smooth(inside, 1, -4)      # beside the lake the land stands above it, also where the scene's own edge is low
        Zl = Zl * (1 - dry) + np.maximum(Zl, level + .5 + .5 * roll) * dry
        Z = np.where(steps[:, None] > 0, Zl * smooth(steps, 0, 3)[:, None] + ring[None, :, 2] * (1 - smooth(steps, 0, 3)[:, None]), Z)
    n, m = X.shape
    i = (np.arange(n - 1)[:, None] * m + np.arange(m)[None]).ravel()
    j = (np.arange(n - 1)[:, None] * m + (np.arange(m)[None] + 1) % m).ravel()
    me = bpy.data.meshes.new(f"{name} Land")
    me.from_pydata(np.stack([X, Y, Z], 2).reshape(-1, 3).tolist(), [], np.stack([i, i + m, j + m, j], 1).tolist())
    me.shade_smooth(); me.materials.append(_land_look(f"{name} Land", *look))
    land = bpy.data.objects.new(me.name, me); col.objects.link(land)
    if land.data.polygons[0].normal.z < 0:
        me.flip_normals()
    _bushes(land, grow, seed, _num(args, "land_plants", .006, 0, 1), 4.2, .5, level + 1.2)

    water = _outer_water(name, lake, level, look, mid, span) if lake else None
    if water:
        col.objects.link(water)

    # a few unlike mountains, each used many times: every one its own object
    kinds = []
    for k in range(SHAPES):
        me = _mountain(f"{name} Shape {k + 1}", seed * 101 + k, detail)
        me.materials.append(rock)
        kinds.append(me)
    placed, tries = [], 0
    gold = rng.uniform(0, 2 * math.pi)
    while len(placed) < count and tries < count * 60:
        k, tries = len(placed), tries + 1
        ang = gold + k * 2.399963 + rng.uniform(-.25, .25)
        dist = near + (far - near) * float(rng.uniform(0, 1)) ** .8
        h = float(rng.uniform(tall[0], tall[1])) * (.62 + .55 * (dist - near) / max(far - near, 1))
        x, y = mid[0] + math.cos(ang) * dist, mid[1] + math.sin(ang) * dist
        foot = h * .34
        if any(math.hypot(x - q["at"][0], y - q["at"][1]) < foot * 1.3 + q["radius"] for q in args.get("clear_spots") or []):
            continue
        if any(abs((math.degrees(ang) - math.degrees(math.atan2(q["toward"][1], q["toward"][0])) + 180) % 360 - 180) < q["degrees"] + math.degrees(math.atan2(foot, dist)) for q in args.get("clear_views") or []):
            continue
        if dist - foot < span * 1.42 + 12 or any(math.hypot(x - a, y - b) < (foot + c) * .62 for a, b, c in placed):
            continue
        island = False
        if lake:
            deep = float(_lake_shape(np.array([x]), np.array([y]), lake)[0])
            island = deep > 0
            if deep > -foot * .5 and not (dist > near * 1.6 and rng.uniform() < .30):
                continue
            if island:
                h *= .7
        placed.append((x, y, foot))
        ob = bpy.data.objects.new(f"{name} {k + 1:02d}", kinds[int(rng.integers(SHAPES))])
        ob.location = (x, y, level - 1.5 if island else level + 2)
        ob.rotation_euler = (0, 0, float(rng.uniform(0, 2 * math.pi)))
        wide = h * float(rng.uniform(.85, 1.25))
        ob.scale = (wide, wide, h)
        col.objects.link(ob)
        _bushes(ob, grow, seed + k, _num(args, "plants", .022, 0, 1), 6.5, .27)
    col[KEY] = json.dumps(args, sort_keys=True)
    bpy.context.view_layer.update()
    return {"collection": name, "mountains": len(placed), "shapes": SHAPES, "land": land.name, "water": water.name if water else None,
            "nearest_m": round(min(math.hypot(a - mid[0], b - mid[1]) for a, b, _ in placed), 1) if placed else None,
            "note": "every mountain is an object: move, turn or scale it by hand; its bushes follow. The camera must see that far: check its clip end."}


def _outer_water(name, lake, level, look, mid, span):
    """The lake goes on beyond the edge of the scene, with the look of the water that is there."""
    y0, y1 = lake["from_y"], lake["from_y"] - lake["length"] * 1.02
    half = lake["width"] * .75 + abs(lake.get("bend", 0))
    ys = y0 - np.concatenate([np.linspace(0, 40, 41), np.geomspace(42, y0 - y1, 70)])
    xs = np.linspace(-half, half, 241) + mid[0]
    X, Y = np.meshgrid(xs, ys)
    inside = _lake_shape(X, Y, lake)
    n, m = X.shape
    i = (np.arange(n - 1)[:, None] * m + np.arange(m - 1)[None]).ravel()
    f = np.stack([i, i + m, i + m + 1, i + 1], 1)
    f = f[inside.ravel()[f].max(1) > -7]
    used, f = np.unique(f, return_inverse=True)
    f = f.reshape(-1, 4)
    me = bpy.data.meshes.new(f"{name} Lake")
    me.from_pydata(np.stack([X.ravel(), Y.ravel(), np.full(X.size, level)], 1)[used].tolist(), [], f.tolist())
    me.shade_smooth()
    if me.polygons[0].normal.z < 0:
        me.flip_normals()
    d = me.attributes.new("depth", "FLOAT", "POINT")
    d.data.foreach_set("value", (5.2 * smooth(inside, -1, 26)).ravel()[used].astype("f"))
    like = bpy.data.materials.get(lake.get("material") or "")
    if like:
        mat = like.copy()
        mat.name = f"{name} Water"
        nt = mat.node_tree
        out = next(q for q in nt.nodes if q.type == "OUTPUT_MATERIAL" and q.is_active_output)
        q = nt.nodes.new("ShaderNodeGroup"); q.node_tree = _haze(look[0])
        src = out.inputs[0].links[0].from_socket
        nt.links.new(src, q.inputs["Shader"]); nt.links.new(q.outputs[0], out.inputs[0])
        _air(q, look[1], look[2] * .5, *look[3:])
        me.materials.append(mat)
    return bpy.data.objects.new(me.name, me)


# ---------------------------------------------------------------- a great snow mountain

def peak_height(r, height, radius, rim):
    """The long, hollow slope of a volcano, with a shallow bowl on top."""
    k = 2.2
    h = height * (np.exp(-k * np.maximum(r, rim) / radius) - math.exp(-k)) / (1 - math.exp(-k))
    return h - .05 * height * smooth(rim - r, 0, rim * .7)


def _peak(name, height, radius, rim, seed):
    n, m = 340, 900
    r = np.concatenate([np.linspace(0, rim * 1.6, 60, endpoint=False), rim * 1.6 + (radius - rim * 1.6) * np.linspace(0, 1, n - 60) ** 1.5])
    a = np.linspace(0, 2 * np.pi, m, endpoint=False)
    R, T = np.meshgrid(r, a, indexing="ij")
    dx, dy = np.cos(T), np.sin(T)
    fall = R / radius
    P = np.stack([dx * 7, dy * 7, fall * 2.2], 2).reshape(-1, 3) + seed
    gully = _fbm(P, 5, True).reshape(R.shape) - 1.1
    rough = _fbm(np.stack([dx * R, dy * R, 0 * R], 2).reshape(-1, 3) * (9 / radius) + seed * 2, 6).reshape(R.shape)
    H = peak_height(R, height, radius, rim)
    H = H + height * (.020 * gully * smooth(fall, .03, .25) * (1 - smooth(fall, .6, 1)) + .012 * rough * smooth(fall, .02, .1))
    H = H + height * .010 * _fbm(np.stack([dx * 2.5, dy * 2.5, 0 * R], 2).reshape(-1, 3) - seed, 3).reshape(R.shape) * smooth(R, rim * .4, rim) * (1 - smooth(R, rim, rim * 3))
    up = H / height
    # snow reaches further down in the gullies
    snow = smooth(up - .10 * rough - .16 * np.clip(gully, -1, 1) * -1, .52, .66)
    me = bpy.data.meshes.new(name)
    i = (np.arange(n - 1)[:, None] * m + np.arange(m)[None]).ravel(); j = (np.arange(n - 1)[:, None] * m + (np.arange(m)[None] + 1) % m).ravel()
    me.from_pydata(np.stack([R * dx, R * dy, H], 2).reshape(-1, 3).tolist(), [], np.stack([i, i + m, j + m, j], 1).tolist())
    me.shade_smooth()
    me.attributes.new("snow", "FLOAT", "POINT").data.foreach_set("value", snow.ravel().astype("f"))
    return me


def _peak_look(name, *look):
    g = _Nodes(name)
    P = g.n("ShaderNodeNewGeometry").outputs["Position"]
    a = g.n("ShaderNodeTexNoise", {"Vector": P, "Scale": .012, "Detail": 8.0, "Roughness": .62}).outputs[0]
    b = g.n("ShaderNodeTexNoise", {"Vector": P, "Scale": .06, "Detail": 6.0, "Roughness": .6}).outputs[0]
    z = g.n("ShaderNodeSeparateXYZ", {0: P}).outputs[2]
    rock = g.mix(g.ramp(b, .35, .65), (.045, .05, .065), (.12, .12, .14))
    wood = g.mix(g.ramp(a, .35, .65), (.018, .04, .028), (.045, .08, .045))
    col = g.mix(g.ramp(g.math("ADD", z, g.math("MULTIPLY", g.math("SUBTRACT", a, .5), 500.0)), 260, 520), wood, rock)
    s = g.ramp(g.math("ADD", g.attr("snow"), g.math("MULTIPLY", g.math("SUBTRACT", b, .5), .55)), .42, .58)
    col = g.mix(s, col, (.86, .89, .94))
    bump = g.n("ShaderNodeBump", {"Height": g.math("ADD", b, a), "Strength": .6, "Distance": 14.0}).outputs[0]
    p = g.n("ShaderNodeBsdfPrincipled", {"Base Color": col, "Roughness": .8, "Normal": bump, "Specular IOR Level": .2})
    return _finish(g, p.outputs[0], *look)


def _air_of(name):
    """The air the mountains named so stand in."""
    col = bpy.data.collections.get(name)
    m = (col.get("bgmcp_rock") if col else None) or bpy.data.materials.get(f"{name} Rock")
    q = next((q for q in m.node_tree.nodes if q.type == "GROUP" and q.node_tree and q.node_tree.name == "Mountain Mist"), None) if m else None
    if q is None:
        raise OpError(f"there are no mountains named {name}; make them with mountains_new first")
    v = [q.inputs[k].default_value for k in ("Level", "Mist", "Clear distance", "Toward the sun", "Middle", "Clear around")]
    return [_scene()] + [x if isinstance(x, float) else tuple(x) for x in v]


def op_mountains_peak(args):
    """One great snow mountain far behind the others."""
    name = _name({"name": args.get("name") or "Snow Mountain"})
    if name in bpy.data.objects:
        raise OpError(f"an object named {name} already exists")
    height = _num(args, "height", 1500, 10, 1e5)
    radius = _num(args, "radius", height * 1.75, 10, 1e6)
    rim = _num(args, "rim", height * .073, 1, 1e5)
    at = _vec(args, "at", [0, 3600, 0])
    group = args.get("mountains") or "Mountains"
    look = _air_of(group)
    look[3] = _num(args, "clear_distance", 9000, 50, 1e6)
    me = _peak(name, height, radius, rim, _int(args, "seed", 5, 0, 10 ** 6))
    me.materials.append(_peak_look(name, *look))
    ob = bpy.data.objects.new(name, me)
    ob.location = at
    bpy.data.collections[group].objects.link(ob)
    bpy.context.view_layer.update()
    return {"object": name, "top_z": round(at[2] + float(peak_height(np.array([rim]), height, radius, rim)[0]), 1), "rim_radius_m": rim, "radius_m": radius}


# ---------------------------------------------------------------- a cave to live in

def op_mountains_cave(args):
    """A rock tower with a cave: the opening lies at `at`, looks along `facing`, and runs back into the rock."""
    import openvdb
    name = _name({"name": args.get("name") or "Cave"})
    if name in bpy.data.objects:
        raise OpError(f"an object named {name} already exists")
    at = np.array(_vec(args, "at", [0, 0, 0]), float)
    face = np.array((args.get("facing") or [0, -1])[:2] + [0], float)
    if np.linalg.norm(face) < 1e-6:
        raise OpError("facing must be a direction [x, y]")
    face /= np.linalg.norm(face)
    wide = _num(args, "opening", 6.5, .5, 1000)
    group = args.get("mountains") or "Mountains"
    look = _air_of(group)
    rng = np.random.default_rng(_int(args, "seed", 2, 0, 10 ** 6))
    k = wide / 6.5
    # in its own space the cave opens at the origin toward -Y, 6.5 half wide
    step = .85
    lo, hi = np.array([-52., -12., -40.]), np.array([52., 74., 92.])
    ax = [np.arange(lo[i], hi[i], step) for i in range(3)]
    p = np.stack(np.meshgrid(*ax, indexing="ij"), -1).astype("f")

    def egg(c, r):
        q = (p - np.array(c, "f")) / np.array(r, "f")
        n = np.linalg.norm(q, axis=-1)
        return (n - 1) * min(r)

    def join(a, b, s):
        h = np.clip(s - np.abs(a - b), 0, None) / s
        return np.minimum(a, b) - h * h * s / 4
    f = egg((0, 33, 6), (34, 32, 62))
    for c, r in (((-24, 38, -4), (24, 25, 46)), ((25, 40, 2), (22, 26, 58)), ((3, 40, 30), (22, 22, 55)), ((-13, 15, -20), (17, 16, 24)), ((15, 14, -22), (18, 15, 22))):
        f = join(f, egg(c, r), 7.0)
    y = np.clip(p[..., 1], -14, 44)
    bow = np.sin(y * .08) * 1.2
    r = 6.5 + 1.6 * np.exp(-np.abs(p[..., 1] - 2) / 7) - .02 * np.maximum(p[..., 1], 0)
    turn = np.arctan2(p[..., 2], p[..., 0])
    r = r + 1.5 * np.sin(turn * 2 + 1.1 + p[..., 1] * .10) + .9 * np.sin(turn * 5 - p[..., 1] * .23) + .5 * np.sin(turn * 9 + p[..., 1] * .5)
    q = np.stack([(p[..., 0] - bow) / 1.12, p[..., 1] - y, np.where(p[..., 2] < 0, 1.25, .92) * p[..., 2]], -1)
    cave = np.linalg.norm(q, axis=-1) - r
    cave = np.maximum(cave, -5.4 - .5 * np.sin(p[..., 0] * .9 + p[..., 1] * .3) - p[..., 2])          # a floor to walk on
    h = np.clip(2.5 - np.abs(f + cave), 0, None) / 2.5
    f = np.maximum(f, -cave) + h * h * 2.5 / 4
    g = openvdb.FloatGrid(3 * step)
    g.copyFromArray(np.clip(f, -3 * step, 3 * step).astype(np.float32))
    v, quads = g.convertToQuads(0.0)
    v = v * step + lo
    quads = quads[:, ::-1]
    # only the rock itself: no loose crumbs in the air
    group_ = np.arange(len(v))
    while True:
        low = group_[quads].min(1)
        new = group_.copy(); np.minimum.at(new, quads.ravel(), np.repeat(low, 4)); new = new[new]
        if (new == group_).all():
            break
        group_ = new
    ids, many = np.unique(group_, return_counts=True)
    ok = group_ == ids[many.argmax()]
    at_ = np.cumsum(ok) - 1
    quads, v = at_[quads[ok[quads].all(1)]], v[ok]
    me = bpy.data.meshes.new(name)
    me.from_pydata(v.tolist(), [], quads.tolist())
    no = np.empty(len(v) * 3, "f"); me.vertices.foreach_get("normal", no); no = no.reshape(-1, 3)
    s = rng.uniform(-40, 40, 3)
    ledge = _fbm(v * np.array([.045, .045, .22]) + s, 5)
    flute = _fbm(v * np.array([.13, .13, .025]) - s, 4, True) - 1.1
    fine = _fbm(v * .42 + s * 2, 4)
    inside = smooth(np.linalg.norm((v - np.stack([0 * v[:, 0], np.clip(v[:, 1], -14, 44), 0 * v[:, 0]], 1)) / np.array([1.12, 1, 1]), axis=1), 10.0, 7.5)
    # the way through stays free: inside, the rock only gives way outward
    push = (2.6 * ledge + 1.7 * flute + .55 * fine) * (1 - .55 * inside)
    v = v + no * np.where(inside > .3, np.minimum(push, .7), push)[:, None]
    me.vertices.foreach_set("co", v.astype("f").ravel())
    me.shade_smooth()
    me.materials.append(bpy.data.materials[f"{group} Rock"])
    ob = bpy.data.objects.new(name, me)
    ob.location = at
    ob.rotation_euler = (0, 0, math.atan2(face[0], -face[1]))
    ob.scale = (k, k, k)
    col = bpy.data.collections[group]
    col.objects.link(ob)
    _bushes(ob, bpy.data.node_groups["Mountain Bushes"], 9, _num(args, "plants", .05, 0, 1), 3.2, .35, 9.0)
    glow = _num(args, "glow", 1.0, 0, 1000)
    lamps = []
    if glow:
        for n, (y, power) in enumerate(((15, 1100), (36, 4500))):
            li = bpy.data.lights.new(f"{name} Glow {n + 1}", "POINT")
            li.energy, li.color, li.shadow_soft_size = power * glow * k * k, (1.0, .47, .16), 1.2 * k
            lo_ = bpy.data.objects.new(li.name, li)
            lo_.location = (at - face * y * k + np.array([0, 0, 3.2 * k])).tolist()
            col.objects.link(lo_); lamps.append(lo_.name)
    bpy.context.view_layer.update()
    return {"object": name, "lamps": lamps, "deep_m": round(44 * k, 1), "half_wide_m": round(6.5 * k, 1),
            "way_in": [at.tolist(), (at - face * 40 * k).round(2).tolist()]}


OPS = {"mountains_new": op_mountains_new, "mountains_peak": op_mountains_peak, "mountains_cave": op_mountains_cave}
