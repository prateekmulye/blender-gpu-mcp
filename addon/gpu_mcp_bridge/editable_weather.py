"""Rain, snow and wind over an editable world, laid on top of what is there: no part is made again and nothing is moved.

The weather is one shader group per world, "<world> weather", with a labelled slider for each number. It is put in
front of the colour and roughness of the materials the world owns, and taken out again without a trace. A value on
each surface says how far it lies under something, so a roof keeps its own ground dry. The plants bend in their
scatter modifier, about their own feet, by a second small group, "<world> wind"."""
import contextlib
import itertools
import json
import math

import bpy
import mathutils
import numpy as np
from mathutils.bvhtree import BVHTree

from .ops import OpError

TAG = "bgmcp_part"
# name: default, low, high
NUM = {"rain": (0.0, 0, 1), "puddles": (0.5, 0, 1), "snow": (0.0, 0, 1), "snow_line": (None, -5000, 5000), "wind": (0.0, 0, 60), "wind_from": (270.0, -360, 360), "gusts": (0.5, 0, 1)}
SLIDERS = {"Rain": "rain", "Puddles": "puddles", "Snow": "snow", "Snow line": "snow_line", "Wind speed": "wind", "Wind from": "wind_from"}
NO_LINE = 1e6  # a snow line above every mountain
FALL = 9.0  # metres a second, how fast a large drop falls
REACH = 60.0  # how far up a roof still counts
SPREAD = math.radians(8)  # rain comes a little from all sides, so the edge of the dry ground is soft
HEAVY = 400_000  # an artist's object with more faces than this is not looked at as a roof
DRY = ("water", "fall", "mist", "glass", "glow", "bulb", "shade", "paper")  # looks that no rain changes
SWAY = {"grass": 1.0, "reed": 0.8, "flower": 0.8, "fern": 0.5, "bush": 0.16, "blossom": 0.07, "broadleaf": 0.07, "pine": 0.05, "oak": 0.05, "maple": 0.07, "birch": 0.1}
LEFT_OUT = "the weather of {} is left out: {} holds plain materials only, so the surfaces are written dry and without snow"
MARKS = ("sheltered", "pool")


# ---------------------------------------------------------------- the description

def changed(old, ask):
    """The weather that is asked for, laid over the one there is. None is none."""
    if ask is None:
        return None
    if not isinstance(ask, dict) or set(ask) - set(NUM):
        raise OpError(f"weather takes {', '.join(NUM)}, or null for none")
    out = {**{k: v[0] for k, v in NUM.items()}, **(old or {})}
    for k, v in ask.items():
        lo, hi = NUM[k][1:]
        if v is None and k == "snow_line":
            out[k] = None
            continue
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not lo <= v <= hi:
            raise OpError(f"weather.{k} must be a number from {lo:g} to {hi:g}")
        out[k] = float(v)
    return out


def wants(w):
    """The value of each slider for this weather."""
    return {label: NO_LINE if w[k] is None else w[k] for label, k in SLIDERS.items()}


def _group(wid, what):
    return next((n for n in bpy.data.node_groups if n.get(TAG) == f"{wid}/{what}"), None)


def moved(state):
    """Of sliders and what was last written on them, those that somebody moved since."""
    now, wrote = (state or {}).get("now", {}), (state or {}).get("wrote", {})
    return {k: round(float(now[k]), 5) for k in SLIDERS if k in now and k in wrote and abs(now[k] - wrote[k]) > 1e-5 * max(1.0, abs(wrote[k]))}


def by_hand(wid):
    """Sliders that somebody moved since they were last written."""
    return moved(sliders(wid))


def notes(p, old, new, there):
    """What a plan should say about it before anything is written."""
    wid, was, new = p.wid, (old or {}).get("weather"), new.get("weather")
    if was == new:
        return []
    say = ["the weather is laid over the materials and the plants. By itself it moves and remakes nothing, and weather: null takes it away without a trace"]
    if new is None:
        return say + [f"{k} was set to {v:g} by hand in the weather, and goes with it" for k, v in by_hand(wid).items()]
    say += [f"{m.name} is also on {name}, which is not part of this world, so the weather leaves {m.name} alone" for m, name in _worn(wid, there)[1].items()]
    if was is None:
        return say
    a, b = wants(was), wants(new)
    hand = by_hand(wid)
    back = {k: v for k, v in _returns(p, sliders(wid)["now"]).items() if abs(v - sliders(wid)["now"][k]) > 1e-5} if p.step is not None and hand else {}
    ends = lambda k: f"goes back to {back[k]:g}" if k in back else "stays" if p.step is not None or a[k] == b[k] else f"becomes {b[k]:g} as you ask now"
    return say + [f"{k} was set to {v:g} by hand in the weather, and {ends(k)}" for k, v in hand.items()]


# ---------------------------------------------------------------- what lies under something

def toward_rain(w):
    """The way up along which the drops come. Wind leans it."""
    a, lean = math.radians(w["wind_from"]), w["wind"] / FALL
    return mathutils.Vector((math.sin(a) * lean, math.cos(a) * lean, 1.0)).normalized()


def _rest(o):
    me = o.data
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", co)
    nor = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("normal", nor)
    m = np.array(o.matrix_world, np.float64)
    co = co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]
    nor = nor.reshape(-1, 3) @ np.linalg.inv(m[:3, :3])
    return co, nor / np.maximum(np.linalg.norm(nor, axis=1), 1e-9)[:, None]


def _roofs(own, lo, hi):
    """One tree of everything that can keep rain off: the world's built parts and what an artist put there. Plants let it through."""
    from . import shapes as S
    cos, tris, n, seen = [], [], 0, set()
    for o in [*own, *(x for x in bpy.context.scene.objects if TAG not in x and x.type in ("MESH", "CURVE", "SURFACE", "FONT") and not x.hide_render)]:
        if o.name in seen or o.modifiers.get("World Scatter") or o.type == "MESH" and len(o.data.polygons) > HEAVY:
            continue
        seen.add(o.name)
        co, tri = S.tris(o)
        if not len(tri) or (co[:, :2].max(0) < lo).any() or (co[:, :2].min(0) > hi).any():
            continue
        cos.append(co)
        tris.append(np.asarray(tri) + n)
        n += len(co)
    if not cos:
        return None
    co = np.concatenate(cos)
    return BVHTree.FromPolygons(co.tolist(), np.concatenate(tris).tolist()), co[:, :2].min(0), co[:, :2].max(0), float(co[:, 2].max())


def sheltered(co, nor, roofs, way):
    """How much of the rain at each point is caught by something above it, from 0 to 1."""
    out = np.zeros(len(co), np.float32)
    if roofs is None:
        return out
    tree, lo, hi, top = roofs
    lean = math.hypot(way.x, way.y) / max(way.z, 1e-6) + math.tan(SPREAD) + 0.01
    far = np.minimum(np.maximum(top - co[:, 2], 0), REACH) * lean + 0.05
    near = np.flatnonzero((co[:, 0] > lo[0] - far) & (co[:, 0] < hi[0] + far) & (co[:, 1] > lo[1] - far) & (co[:, 1] < hi[1] + far) & (co[:, 2] < top))
    side = way.orthogonal().normalized()
    ways = [way] + [(way + (mathutils.Quaternion(way, k * math.pi / 2) @ side) * math.tan(SPREAD)).normalized() for k in range(4)]
    start = co[near] + nor[near] * 0.01 + np.array(way) * 0.02
    for i, at in zip(near.tolist(), start.tolist()):
        out[i] = sum(tree.ray_cast(at, q, REACH)[0] is not None for q in ways) / len(ways)
    return out


def pools(co):
    """Where water would stand after rain: places lower than what is around them, on ground that is nearly level."""
    n = math.isqrt(len(co))
    z = co[:, 2].reshape(n, n)
    cell = abs(float(co[1, 0] - co[0, 0])) or 1.0
    r = max(1, round(0.8 / cell))
    pad = np.pad(z, r, mode="edge")
    s = np.pad(pad, ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    k = 2 * r + 1
    mean = (s[k:, k:] - s[:-k, k:] - s[k:, :-k] + s[:-k, :-k]) / k ** 2
    steep = np.hypot(*np.gradient(mean, cell))
    return (np.clip((mean - z) / 0.03, 0, 1) * np.clip(1.6 - steep * 10, 0, 1)).astype(np.float32).ravel()


def _mark(p, me, name, want):
    """Write one value per point, or take it away with None. Undone with the rest."""
    a = me.attributes.get(name)
    was = None
    if a is not None:
        was = np.empty(len(a.data), np.float32)
        a.data.foreach_get("value", was)
    if (want is None and was is None) or (want is not None and was is not None and np.array_equal(was, want)):
        return

    def put(v):
        a = me.attributes.get(name)
        if v is None:
            if a is not None:
                me.attributes.remove(a)
            return
        if a is None:
            a = me.attributes.new(name, "FLOAT", "POINT")
        a.data.foreach_set("value", v)
        me.update_tag()
    p.back.append(lambda: put(was))
    put(want)


# ---------------------------------------------------------------- the two groups

def _build(world, wid):
    """The shader group. Colour and roughness go in dry and come out wet or white."""
    from . import ops_worlds as W
    nt = bpy.data.node_groups.new(f"{world} weather"[:63], "ShaderNodeTree")
    nt[TAG] = f"{wid}/weather"
    face = nt.interface
    for name, kind, value in (("Color", "NodeSocketColor", (0.5, 0.5, 0.5, 1)), ("Roughness", "NodeSocketFloat", 0.5), ("Thin", "NodeSocketFloat", 0.0)):
        s = face.new_socket(name, in_out="INPUT", socket_type=kind)
        s.default_value = value
        if name == "Thin":
            s.description = "1 for leaves and petals, which hold less water and snow"
    for name, kind in (("Color", "NodeSocketColor"), ("Roughness", "NodeSocketFloat"), ("Ripples", "NodeSocketFloat"), ("Drift", "NodeSocketVector")):
        face.new_socket(name, in_out="OUTPUT", socket_type=kind)
    gin, gout = nt.nodes.new("NodeGroupInput"), nt.nodes.new("NodeGroupOutput")
    node, sums, link = lambda *a, **k: W._node(nt, *a, **k), lambda *a: W._math(nt, *a), nt.links.new

    def slider(label):
        n = node("ShaderNodeValue")
        n.name = n.label = label
        return n.outputs[0]

    def ramp(v, a, b, lo=0.0, hi=1.0):
        return node("ShaderNodeMapRange", {0: v, 1: a, 2: b, 3: lo, 4: hi}, interpolation_type="SMOOTHSTEP").outputs[0]

    def mix(f, a, b):
        n = node("ShaderNodeMix", {0: f}, data_type="RGBA")
        for v, s in ((a, n.inputs[6]), (b, n.inputs[7])):
            if isinstance(v, tuple):
                s.default_value = v
            else:
                link(v, s)
        return n.outputs[2]
    rain, puddles, snow, line, speed, comes = (slider(k) for k in SLIDERS)
    geo = node("ShaderNodeNewGeometry")
    open_ = sums("SUBTRACT", 1.0, node("ShaderNodeAttribute", attribute_name="sheltered").outputs["Fac"])
    turn = sums("RADIANS", comes)
    lean = sums("DIVIDE", speed, FALL)
    way = node("ShaderNodeVectorMath", {0: node("ShaderNodeCombineXYZ", {0: sums("MULTIPLY", sums("SINE", turn), lean), 1: sums("MULTIPLY", sums("COSINE", turn), lean), 2: 1.0}).outputs[0]}, operation="NORMALIZE").outputs[0]
    face_ = node("ShaderNodeVectorMath", {0: geo.outputs["Normal"], 1: way}, operation="DOT_PRODUCT").outputs["Value"]
    met = sums("MULTIPLY", open_, ramp(face_, -0.15, 0.7, 0.25, 1.0))  # a wall gets a quarter of what the ground gets
    spots = node("ShaderNodeTexNoise", {"Vector": geo.outputs["Position"], "Scale": 1.4, "Detail": 4.0, "Roughness": 0.6}).outputs[0]
    wet = ramp(sums("ADD", sums("SUBTRACT", rain, sums("SUBTRACT", 1.0, met)), sums("MULTIPLY", sums("SUBTRACT", spots, 0.5), sums("MULTIPLY", rain, 0.3))), 0.0, 0.45)
    wet = sums("MULTIPLY", wet, sums("MULTIPLY", open_, sums("GREATER_THAN", rain, 0.0)))
    dark = sums("SUBTRACT", 1.0, sums("MULTIPLY", wet, sums("SUBTRACT", 0.45, sums("MULTIPLY", gin.outputs["Thin"], 0.3))))
    colour = node("ShaderNodeVectorMath", {0: gin.outputs["Color"], "Scale": dark}, operation="SCALE").outputs[0]
    colour = node("ShaderNodeHueSaturation", {"Saturation": sums("ADD", 1.0, sums("MULTIPLY", wet, 0.15)), "Color": colour}).outputs[0]
    rough = sums("ADD", gin.outputs["Roughness"], sums("MULTIPLY", wet, sums("MULTIPLY", sums("SUBTRACT", 0.35, gin.outputs["Roughness"]), 0.55)))
    pool = sums("ADD", node("ShaderNodeAttribute", attribute_name="pool").outputs["Fac"], sums("MULTIPLY", sums("SUBTRACT", spots, 0.5), 0.8))
    stands = sums("MULTIPLY", ramp(pool, sums("SUBTRACT", 1.0, sums("MULTIPLY", puddles, 0.9)), sums("SUBTRACT", 1.12, sums("MULTIPLY", puddles, 0.9))), sums("MULTIPLY", wet, sums("GREATER_THAN", node("ShaderNodeAttribute", attribute_name="pool").outputs["Fac"], 0.02)))
    stands = sums("MULTIPLY", stands, ramp(rain, 0.35, 0.8))
    colour = mix(stands, colour, (0.02, 0.02, 0.018, 1))
    rough = sums("ADD", rough, sums("MULTIPLY", stands, sums("SUBTRACT", 0.03, rough)))
    # Snow: as much as was asked for, and all of it above the line, whose edge is ragged.
    up = node("ShaderNodeSeparateXYZ", {0: geo.outputs["Normal"]}).outputs[2]
    height = node("ShaderNodeSeparateXYZ", {0: geo.outputs["Position"]}).outputs[2]
    above = ramp(sums("SUBTRACT", sums("ADD", height, sums("MULTIPLY", sums("SUBTRACT", spots, 0.5), 2.0)), line), -0.5, 1.5)
    much = sums("MAXIMUM", snow, above)
    edge = sums("SUBTRACT", 1.0, sums("MULTIPLY", much, 0.8))  # how level a place must be to hold it; no amount sticks to a wall
    lies = ramp(sums("ADD", up, sums("MULTIPLY", sums("SUBTRACT", spots, 0.5), 0.35)), edge, sums("ADD", edge, 0.25))
    lies = sums("MULTIPLY", sums("MULTIPLY", lies, open_), sums("GREATER_THAN", much, 0.0))
    lies = sums("MULTIPLY", lies, sums("SUBTRACT", 1.0, sums("MULTIPLY", gin.outputs["Thin"], 0.35)))
    colour = mix(lies, colour, (0.83, 0.87, 0.93, 1))
    rough = sums("ADD", rough, sums("MULTIPLY", lies, sums("SUBTRACT", 0.6, rough)))
    link(colour, gout.inputs["Color"])
    link(rough, gout.inputs["Roughness"])
    link(sums("ADD", 1.0, sums("MULTIPLY", speed, 0.16)), gout.inputs["Ripples"])
    frame = slider("Frame")
    frame.driver_add("default_value").driver.expression = "frame"
    run = sums("MULTIPLY", sums("MULTIPLY", frame, slider("Ripple speed")), sums("MULTIPLY", speed, 0.03))
    link(node("ShaderNodeCombineXYZ", {0: sums("MULTIPLY", sums("SINE", turn), run), 1: sums("MULTIPLY", sums("COSINE", turn), run), 2: 0.0}).outputs[0], gout.inputs["Drift"])
    nt.nodes["Ripple speed"].outputs[0].default_value = 1 / 24
    return nt


def _breeze(world, wid):
    """The geometry group that bends plants about their feet. Gusts are waves that travel over the land, so neighbours move together."""
    from . import ops_worlds as W
    nt = bpy.data.node_groups.new(f"{world} wind"[:63], "GeometryNodeTree")
    nt[TAG] = f"{wid}/wind"
    for name, kind, value in (("Rotation", "NodeSocketRotation", None), ("Bend", "NodeSocketFloat", 1.0), ("Wind speed", "NodeSocketFloat", 0.0), ("Wind from", "NodeSocketFloat", 270.0), ("Gusts", "NodeSocketFloat", 0.5)):
        s = nt.interface.new_socket(name, in_out="INPUT", socket_type=kind)
        if value is not None:
            s.default_value = value
    nt.interface.new_socket("Rotation", in_out="OUTPUT", socket_type="NodeSocketRotation")
    gin, gout = nt.nodes.new("NodeGroupInput"), nt.nodes.new("NodeGroupOutput")
    node, sums = lambda *a, **k: W._node(nt, *a, **k), lambda *a: W._math(nt, *a)
    at = nt.nodes.new("GeometryNodeInputPosition").outputs[0]
    time = nt.nodes.new("GeometryNodeInputSceneTime").outputs["Seconds"]
    speed, turn = gin.outputs["Wind speed"], sums("RADIANS", gin.outputs["Wind from"])
    sin, cos = sums("SINE", turn), sums("COSINE", turn)
    gone = sums("MULTIPLY", sums("MULTIPLY", time, speed), 0.6)  # gusts travel a little slower than the air in them
    ride = node("ShaderNodeVectorMath", {0: at, 1: node("ShaderNodeCombineXYZ", {0: sums("MULTIPLY", sin, gone), 1: sums("MULTIPLY", cos, gone), 2: 0.0}).outputs[0]}, operation="ADD").outputs[0]
    gust = node("ShaderNodeTexNoise", {"Vector": ride, "Scale": 0.11, "Detail": 2.0}, noise_dimensions="3D").outputs[0]
    own = node("ShaderNodeTexNoise", {"Vector": at, "W": sums("MULTIPLY", time, 1.7), "Scale": 2.3, "Detail": 1.0}, noise_dimensions="4D").outputs[0]
    push = sums("ADD", 1.0, sums("MULTIPLY", gin.outputs["Gusts"], sums("ADD", sums("MULTIPLY", sums("SUBTRACT", gust, 0.5), 3.0), sums("MULTIPLY", sums("SUBTRACT", own, 0.5), 0.9))))
    full = sums("SUBTRACT", 1.0, sums("EXPONENT", sums("MULTIPLY", speed, -0.07)))  # a gale lays grass down, not into the ground
    angle = sums("MULTIPLY", sums("MULTIPLY", sums("MULTIPLY", full, math.radians(48)), gin.outputs["Bend"]), sums("MAXIMUM", push, 0.0))
    axis = node("ShaderNodeCombineXYZ", {0: cos, 1: sums("MULTIPLY", sin, -1.0), 2: 0.0}).outputs[0]
    by = node("FunctionNodeAxisAngleToRotation", {"Axis": axis, "Angle": angle}).outputs[0]
    done = node("FunctionNodeRotateRotation", {"Rotation": gin.outputs["Rotation"], "Rotate By": by}, rotation_space="GLOBAL").outputs[0]
    nt.links.new(done, gout.inputs[0])
    return nt


# ---------------------------------------------------------------- putting them in and taking them out

def _through(nt, kind, group, label):
    n = nt.nodes.new(kind)
    n.node_tree = group
    n.name = n.label = label
    return n


def _in_front(nt, n, name, sock):
    """Lead whatever feeds a socket through the node, or its plain value."""
    if sock.is_linked:
        nt.links.new(sock.links[0].from_socket, n.inputs[name])
    else:
        n.inputs[name].default_value = sock.default_value
    nt.links.new(n.outputs[name], sock)


def _dress(m, group):
    """Put the weather into one material. Gives back what takes it out again, or None if there is nothing to put it on."""
    nt = m.node_tree
    role = str(m.get(TAG, "")).partition("/mat.")[2]
    if role.startswith("water.1") or role == "water":
        return _dress_water(nt, group)
    if role.startswith(DRY) or any(k in role for k in ("glass", "glow", "bulb")):
        return None
    lit = [x for x in nt.nodes if x.type == "BSDF_PRINCIPLED"]
    if len(lit) != 1 or any(x.type == "GROUP" and x.node_tree == group for x in nt.nodes):
        return None
    lit = lit[0]
    if lit.inputs["Transmission Weight"].is_linked or lit.inputs["Transmission Weight"].default_value > 0.3:
        return None  # somebody's own glass or water
    n = _through(nt, "ShaderNodeGroup", group, "Weather")
    n.location = (lit.location.x - 220, lit.location.y + 160)
    n.inputs["Thin"].default_value = 1.0 if role in ("leaf", "petal", "foliage", "needle", "blade", "blossom") else 0.0
    for name, sock in (("Color", lit.inputs["Base Color"]), ("Roughness", lit.inputs["Roughness"])):
        _in_front(nt, n, name, sock)
    return n


def _dress_water(nt, group):
    """Wind makes the ripples higher and carries them along. Water without a slider for them stays as it is."""
    knob = nt.nodes.get("Ripple height")
    if knob is None or any(x.type == "GROUP" and x.node_tree == group for x in nt.nodes):
        return None
    n = _through(nt, "ShaderNodeGroup", group, "Weather")
    for link in list(knob.outputs[0].links):
        by = nt.nodes.new("ShaderNodeMath")
        by.operation, by.name, by.label = "MULTIPLY", "Weather ripples", "Weather ripples"
        to = link.to_socket
        nt.links.new(knob.outputs[0], by.inputs[0])
        nt.links.new(n.outputs["Ripples"], by.inputs[1])
        nt.links.new(by.outputs[0], to)
    for noise in [x for x in nt.nodes if x.type == "TEX_NOISE" and x.inputs["Vector"].is_linked]:
        add = nt.nodes.new("ShaderNodeVectorMath")
        add.operation, add.name, add.label = "ADD", "Weather drift", "Weather drift"
        nt.links.new(noise.inputs["Vector"].links[0].from_socket, add.inputs[0])
        nt.links.new(n.outputs["Drift"], add.inputs[1])
        nt.links.new(add.outputs[0], noise.inputs["Vector"])
    return n


def _lift(nt, n):
    """Lead colour and roughness past the weather. Gives back what leads them through it again."""
    back = []
    for name in ("Color", "Roughness"):
        for link in list(n.outputs[name].links):
            to = link.to_socket
            back.append((n.outputs[name], to))
            if n.inputs[name].is_linked:
                nt.links.new(n.inputs[name].links[0].from_socket, to)
            else:
                value = n.inputs[name].default_value
                nt.links.remove(link)
                to.default_value = value
    return lambda: [nt.links.new(a, b) for a, b in back]


def _undress(nt, group):
    """Take the weather out of a material and join each wire, or value, as it was."""
    for n in [x for x in nt.nodes if x.type == "GROUP" and x.node_tree == group]:
        _lift(nt, n)
        between = {k.to_node for name in ("Ripples", "Drift") for k in n.outputs[name].links}
        for b in between:
            for link in list(b.outputs[0].links):
                nt.links.new(b.inputs[0].links[0].from_socket, link.to_socket)
            nt.nodes.remove(b)
        nt.nodes.remove(n)


@contextlib.contextmanager
def dry():
    """Hold the weather off every surface while a file format that knows only plain materials is written. Gives the worlds it was held off."""
    back, worlds = [], set()
    try:
        for m in bpy.data.materials:
            for n in [x for x in m.node_tree.nodes if x.type == "GROUP"] if m.node_tree and m.library is None else []:
                tag = str(n.node_tree.get(TAG, "")) if n.node_tree else ""
                if tag.endswith("/weather") and n.outputs["Color"].is_linked:
                    back.append(_lift(m.node_tree, n))
                    worlds.add(n.node_tree.name.removesuffix(" weather"))
        yield sorted(worlds)
    finally:
        for f in back:
            f()


def _worn(wid, there):
    """The materials the weather goes on: the world's own, and paint somebody put on its parts. Paint that is also on something
    the world does not own is left alone, or that would get wet too: those come second, each with the name of that thing."""
    ours = {m for m in bpy.data.materials if str(m.get(TAG, "")).startswith(wid + "/mat.") and m.node_tree}
    on = {m for i, got in there.items() if not i.endswith(".water") for o in got if getattr(o, "data", None) is not None for m in getattr(o.data, "materials", ()) if m and m.node_tree and m.library is None and not m.get(TAG)}
    other = {}
    for o in bpy.data.objects:
        if not str(o.get(TAG, "")).startswith(wid + "/"):
            for q in o.material_slots:
                if q.material in on:
                    other.setdefault(q.material, o.name)
    order = lambda ms: sorted(ms, key=lambda m: m.name)
    return order(ours | on - set(other)), {m: other[m] for m in order(other)}


def _sway(md, layer, group, w):
    """Put the wind between a plant's own turn and the copy that stands there, or take it out (group None)."""
    nt = md.node_group
    inst = next((n for n in nt.nodes if n.bl_idname == "GeometryNodeInstanceOnPoints"), None)
    if inst is None:
        return False
    old = next((n for n in nt.nodes if n.type == "GROUP" and str(n.node_tree.get(TAG, "") if n.node_tree else "").endswith("/wind")), None)
    if group is None:
        if old is not None:
            nt.links.new(old.inputs["Rotation"].links[0].from_socket, inst.inputs["Rotation"])
            nt.nodes.remove(old)
        return old is not None
    if old is None:
        if not inst.inputs["Rotation"].is_linked:
            return False
        old = _through(nt, "GeometryNodeGroup", group, "Wind")
        nt.links.new(inst.inputs["Rotation"].links[0].from_socket, old.inputs["Rotation"])
        nt.links.new(old.outputs[0], inst.inputs["Rotation"])
        old.inputs["Bend"].default_value = SWAY[layer["kind"]]
    for name, k in (("Wind speed", "wind"), ("Wind from", "wind_from"), ("Gusts", "gusts")):
        old.inputs[name].default_value = w[k]
    return True


def finish(p, there):
    """Bring the weather of a world up to date with its description, as the last step of a change."""
    w = p.spec.get("weather")
    group, breeze = _group(p.wid, "weather"), _group(p.wid, "wind")
    if w is None and group is None:
        return
    layers = {x["id"]: x for x in p.spec["layers"]}
    going = {x for store, x in p.drop if store == "objects"}
    built = [o for i, got in there.items() for o in got[:1] if o.type == "MESH" and o not in going and i.split(".")[0] not in layers and ".leaves." not in i]
    mats = _worn(p.wid, there)[0]
    # Light parts first, so that a failure takes back little.
    if w is None:
        for o in built:
            for name in MARKS:
                _mark(p, o.data, name, None)
    else:
        solid = [o for o in built if not any(str(m.get(TAG, "")).partition("/mat.")[2].startswith(("water", "fall", "mist")) for m in o.data.materials if m)]
        bpy.context.view_layer.update()
        spots = {o: _rest(o) for o in solid}
        ground = there.get("ground", [None])[0]
        if spots:
            lo, hi = np.min([c[:, :2].min(0) for c, _n in spots.values() if len(c)], axis=0), np.max([c[:, :2].max(0) for c, _n in spots.values() if len(c)], axis=0)
            roofs = _roofs([o for o in solid if o is not ground], lo, hi)
            for o, (co, nor) in spots.items():
                _mark(p, o.data, "sheltered", sheltered(co, nor, roofs, toward_rain(w)))
                if o is ground and math.isqrt(len(co)) ** 2 == len(co) and len(co) > 9:
                    _mark(p, o.data, "pool", pools(co))
        if group is None:
            group = _build(p.world, p.wid)
            p.born.append(("node_groups", group))
        _slide(p, group, w)
    if w is None:
        for m in [m for m in bpy.data.materials if m.node_tree and m.library is None]:
            if any(x.type == "GROUP" and x.node_tree == group for x in m.node_tree.nodes):
                _undress(m.node_tree, group)
                p.back.append(lambda m=m: _dress(m, group))
        p.drop.append(("node_groups", group))
    else:
        for m in mats:
            if _dress(m, group) is not None:
                p.back.append(lambda m=m: _undress(m.node_tree, group))
    blows = w is not None and w["wind"] > 0
    if blows and breeze is None:
        breeze = _breeze(p.world, p.wid)
        p.born.append(("node_groups", breeze))
    was = p.book["spec"].get("weather") if p.book else None
    for ident, layer in layers.items():
        o = there.get(ident, [None])[0]
        md = o.modifiers.get("World Scatter") if o is not None else None
        if md is None or md.node_group is None or SWAY.get(layer["kind"]) is None:
            continue
        nt = md.node_group
        had = any(n.type == "GROUP" and n.node_tree == breeze for n in nt.nodes) if breeze else False
        if blows or had:
            p.back.append(lambda md=md, layer=layer, had=had: _sway(md, layer, _group(p.wid, "wind") if had else None, was))
            _sway(md, layer, breeze if blows else None, w)
    if not blows and breeze is not None:
        p.drop.append(("node_groups", breeze))


def sliders(wid):
    """How the weather stands before a change, for the step that brings it back."""
    nt = _group(wid, "weather")
    return None if nt is None else {"now": {k: nt.nodes[k].outputs[0].default_value for k in SLIDERS if k in nt.nodes}, **{k: json.loads(nt.get(k, "{}")) for k in ("wrote", "left", "again")}}


def _returns(p, now):
    """The sliders a step brings back, and how they stood then: those nobody moved since the change it goes over. Going
    back over several changes, what was set by hand after the revision and not replaced since stays. Of what was replaced,
    the oldest that was set on what comes back returns, as with shapes."""
    then = (p.step or {}).get("weather") or {"now": {}, "wrote": {}}
    keys = [k for k in then["now"] if k in then["wrote"] and k in now]
    if p.way == "redo":
        return {k: then["now"][k] for k in keys if now[k] == then.get("put", {}).get(k, now[k])}
    steps = [h.get("weather") or {"now": {}, "wrote": {}} for h in p.book["history"] if h["revision"] >= p.step["revision"]] if p.step else []

    here = sliders(p.wid) or {}
    again = {k for k, v in here.get("again", {}).items() if now.get(k) == v}

    def stays(k):
        at = here
        for was in reversed(steps):
            if at.get("again", {}).get(k) == now[k]:
                return False  # replaced once and back by an undo, so it is no more than what stood there
            if now[k] != at.get("left", {}).get(k, now[k]):
                return True
            if was["now"].get(k) != now[k]:
                return False  # that change wrote it
            at = was
        return False

    def untouched(k):
        """Whether none of these steps wrote it: then what is back stays."""
        return k in again and all(after.get("left", {}).get(k) == was["now"].get(k) for was, after in zip(steps, [*steps[1:], here]))
    return {k: next((x["now"][k] for x in itertools.takewhile(lambda x: x["wrote"].get(k) == then["wrote"][k], steps) if k in moved(x)), now[k] if untouched(k) else then["now"][k]) for k in keys if not stays(k)}


def differs(p):
    """Whether a step would move a slider although it brings back the same description."""
    now = (sliders(p.wid) or {"now": {}})["now"]
    return bool(p.spec.get("weather")) and any(now[k] != v for k, v in _returns(p, now).items())


def _slide(p, nt, w):
    """Write the sliders. One that somebody moved keeps its place unless this change is about it. A step back or
    forward puts them as they stood then, but for those moved since the last change."""
    old = p.book["spec"].get("weather") if p.book else None
    wrote, hand = json.loads(nt.get("wrote", "{}")), by_hand(p.wid)
    asked, before = wants(w), wants(old) if old else {}
    values = {k: nt.nodes[k].outputs[0].default_value for k in SLIDERS}
    notes = {k: nt.get(k) for k in ("wrote", "left", "again")}
    then = (p.step or {}).get("weather") or {"now": {}, "wrote": {}}

    def undo():
        for k, v in values.items():
            nt.nodes[k].outputs[0].default_value = v
        for k, v in notes.items():
            if v is not None:
                nt[k] = v
            elif k in nt:
                del nt[k]
    p.back.append(undo)
    returns = _returns(p, values)
    for k, v in asked.items():
        if p.step is not None and k in then["now"] and k in then["wrote"]:
            wrote[k] = then["wrote"][k]
            if k in returns:
                nt.nodes[k].outputs[0].default_value = returns[k]
        elif k not in hand or before.get(k) != v:
            nt.nodes[k].outputs[0].default_value = v
            wrote[k] = float(nt.nodes[k].outputs[0].default_value)
    nt["wrote"] = json.dumps(wrote)
    left = then.get("left", {}) if p.way in ("undo", "redo") else {}  # the last change is now another one: what stands there since that one is yours
    nt["left"] = json.dumps({k: left.get(k, nt.nodes[k].outputs[0].default_value) for k in SLIDERS})
    # a value of yours that a change replaced and its undo brought back: going on back goes over it, as going back at once does
    again = {**{k: v for k, v in then.get("again", {}).items() if nt.nodes[k].outputs[0].default_value == v}, **{k: v for k, v in returns.items() if p.way == "undo" and (v != values[k] or json.loads(notes["again"] or "{}").get(k) == v)}} if p.way in ("undo", "redo") else {}
    if again:
        nt["again"] = json.dumps(again)
    elif "again" in nt:
        del nt["again"]
