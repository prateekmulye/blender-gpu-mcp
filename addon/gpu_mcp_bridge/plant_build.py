"""Trees and plants in Blender: the meshes of plant_math.py, the one modifier that
puts leaves on their points, and the look of bark, leaves and petals.

The modifier is ordinary Geometry Nodes. Its settings (how many leaves, how
large) work in a Blender that has never seen this add-on."""

import bpy
import numpy as np

from . import ops_worlds as W
from . import plant_math as G

GROUP = "Leaves on their points"
SHARES = (1.0, 0.62, 0.24)  # of the leaves, near to far. The ones that stay grow to cover for the rest.
THIN = (0.0, 0.0, 0.0022)  # wood thinner than this share of the tree's height is left out far away


def write(me, made):
    """The extra data of a plant on its mesh: what each vertex carries, and a place on the picture for each corner."""
    me["bgmcp_plant"] = G.VERSION
    for k, (kind, field, _n) in G.POINT.items():
        if k in made:
            W._attr(me, k, kind, "POINT", made[k], field)
    if "uv" in made:
        uv = made["uv"]
        if len(uv) != len(me.loops):
            uv = uv[made["loops"]]
        layer = me.uv_layers.get("UVMap") or me.uv_layers.new(name="UVMap")
        layer.uv.foreach_set("vector", np.ascontiguousarray(uv, np.float32).ravel())


def corners(made):
    """The colour of each face corner, for a plant whose colours are kept per face or per vertex."""
    t = made["tint"][made["loops"]] if made.get("by") == "vertex" else np.repeat(made["tint"], made["sizes"], axis=0)
    return np.column_stack([t, np.ones(len(t), np.float32)]).astype(np.float32)


def _attribute(nt, name, kind="FLOAT"):
    nd = nt.nodes.new("GeometryNodeInputNamedAttribute")
    nd.data_type = kind
    nd.inputs["Name"].default_value = name
    return next(s for s in nd.outputs if s.enabled and s.name == "Attribute")


def group():
    """The node group that turns leaf points into leaves. One for the whole file."""
    nt = bpy.data.node_groups.get(GROUP)
    if nt is not None and nt.get("bgmcp_leaves") == 1:
        return nt
    nt = bpy.data.node_groups.new(GROUP, "GeometryNodeTree")
    nt["bgmcp_leaves"] = 1
    face = nt.interface
    face.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    for name, kind, value, lo, hi, about in (
            ("Leaves", "NodeSocketFloat", 1.0, 0.0, 1.0, "Share of the leaves or blossoms to show"), ("Leaf Size", "NodeSocketFloat", 1.0, 0.0, 10.0, "Times their own size"),
            ("Shapes", "NodeSocketCollection", None, None, None, "The leaves to choose from, in the order of their names"), ("Shapes per Level", "NodeSocketInt", 1, 1, 64, ""),
            ("Level", "NodeSocketInt", 0, 0, 2, "0 near, 1 middle, 2 far"), ("Thinnest Wood", "NodeSocketFloat", 0.0, 0.0, 10.0, "Thinner twigs are left out")):
        s = face.new_socket(name, in_out="INPUT", socket_type=kind)
        if value is not None:
            s.default_value, s.min_value, s.max_value = value, lo, hi
        s.description = about
    face.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    gin, gout = nt.nodes.new("NodeGroupInput"), nt.nodes.new("NodeGroupOutput")
    node, math, link = lambda *a, **k: W._node(nt, *a, **k), lambda *a: W._math(nt, *a), nt.links.new
    level = gin.outputs["Level"]
    leaf = _attribute(nt, "leaf", "INT")
    parts = node("GeometryNodeSeparateGeometry", {"Geometry": gin.outputs["Geometry"], "Selection": math("GREATER_THAN", leaf, 0.5)}, domain="POINT")
    wood = node("GeometryNodeDeleteGeometry", {"Geometry": parts.outputs[1], "Selection": math("LESS_THAN", _attribute(nt, "thick"), gin.outputs["Thinnest Wood"])}, domain="FACE")
    share = math("ADD", math("MULTIPLY", math("COMPARE", level, 0.0, 0.5), SHARES[0]), math("ADD", math("MULTIPLY", math("COMPARE", level, 1.0, 0.5), SHARES[1]), math("MULTIPLY", math("GREATER_THAN", level, 1.5), SHARES[2])))
    keep = math("LESS_THAN", _attribute(nt, "rank"), math("MULTIPLY", gin.outputs["Leaves"], share))
    pick = math("ADD", math("ADD", math("MULTIPLY", level, gin.outputs["Shapes per Level"]), leaf), -0.75)  # to an index: numbers round down
    src = node("GeometryNodeCollectionInfo", {"Collection": gin.outputs["Shapes"], "Separate Children": True, "Reset Children": True})
    grow = math("MULTIPLY", math("MULTIPLY", _attribute(nt, "grow"), gin.outputs["Leaf Size"]), math("INVERSE_SQRT", share))
    inst = node("GeometryNodeInstanceOnPoints", {"Points": parts.outputs[0], "Selection": keep, "Instance": src.outputs[0], "Pick Instance": True, "Instance Index": pick,
                                                 "Rotation": _attribute(nt, "turn", "QUATERNION"), "Scale": grow})

    def without(what, *names):  # a tree in blossom has millions of points: what no material reads would cost half of its memory
        for name in names:
            what = node("GeometryNodeRemoveAttribute", {"Geometry": what, "Name": name}).outputs[0]
        return what
    real = node("GeometryNodeRealizeInstances", {"Geometry": without(inst.outputs[0], "leaf", "turn", "rank", "number", "branch", "grow", "bark", "thick")})
    tint = node("ShaderNodeVectorMath", {0: _attribute(nt, "tint", "FLOAT_COLOR"), 1: _attribute(nt, "shade", "FLOAT_COLOR")}, operation="MULTIPLY")
    done = node("GeometryNodeStoreNamedAttribute", {"Geometry": real.outputs[0], "Name": "tint", "Value": tint.outputs[0]}, data_type="BYTE_COLOR", domain="CORNER")
    join = nt.nodes.new("GeometryNodeJoinGeometry")
    link(without(done.outputs[0], "shade"), join.inputs[0])
    link(without(wood.outputs[0], "leaf", "turn", "rank", "number", "branch", "grow", "shade"), join.inputs[0])
    link(join.outputs[0], gout.inputs[0])
    return nt


def sockets(nt):
    return {i.name: i.identifier for i in nt.interface.items_tree if i.item_type == "SOCKET" and i.in_out == "INPUT"}


def setting(md, name):
    """A setting of the modifier: what holds it, the key it has there, and its path. Blender 5.2 moved them."""
    key = sockets(md.node_group)[name]
    if hasattr(md, "properties") and hasattr(md.properties, "inputs"):
        return getattr(md.properties.inputs, key), "value", f'modifiers["{md.name}"].properties.inputs.{key}.value'
    return md, f'["{key}"]', f'modifiers["{md.name}"]["{key}"]'


def put(md, name, value):
    own, key, _path = setting(md, name)
    if key == "value":
        own.value = value
    else:
        own[key[2:-2]] = value


def dress(o, shapes, per_level, level=0, height=1.0, near=None):
    """Give a tree its leaves. near: the tree this one stands in for, whose settings it follows."""
    md = o.modifiers.new("Leaves", "NODES")
    md.node_group = group()
    for name, value in (("Shapes", shapes), ("Shapes per Level", per_level), ("Level", level), ("Thinnest Wood", THIN[level] * height)):
        put(md, name, value)
    if near is not None:
        for name in ("Leaves", "Leaf Size"):
            own, key, path = setting(md, name)
            d = own.driver_add(key).driver
            d.type = "AVERAGE"
            v = d.variables.new()
            v.targets[0].id = near
            v.targets[0].data_path = path
    return md


# ---------------------------------------------------------------- looks

def _bark(kind):
    """Bark in the round: the pattern lives on the unrolled branch, so it has no seam and follows every bend."""
    def make(m):
        nt, bsdf = W._nodes(m)
        node, math = lambda *a, **k: W._node(nt, *a, **k), lambda *a: W._math(nt, *a)
        at = node("ShaderNodeAttribute", attribute_name="bark").outputs["Vector"]
        own = node("ShaderNodeObjectInfo").outputs["Random"]
        at = node("ShaderNodeVectorMath", {0: at, 1: node("ShaderNodeCombineXYZ", {0: math("MULTIPLY", own, 17.0), 1: 0.0, 2: 0.0}).outputs[0]}, operation="ADD").outputs[0]
        fine = node("ShaderNodeTexNoise", {"Vector": at, "Scale": 60.0, "Detail": 5.0, "Roughness": 0.65}).outputs[0]
        wide = node("ShaderNodeTexNoise", {"Vector": at, "Scale": 3.2, "Detail": 4.0, "Roughness": 0.6}).outputs[0]
        if kind in ("furrowed", "scaly"):
            bend = node("ShaderNodeVectorMath", {0: at, 1: node("ShaderNodeVectorMath", {0: node("ShaderNodeTexNoise", {"Vector": at, "Scale": 9.0, "Detail": 3.0}).outputs["Color"], "Scale": 0.05}, operation="SCALE").outputs[0]}, operation="ADD").outputs[0]
            long = node("ShaderNodeMapping", {"Vector": bend, "Scale": (1, 1, 0.16) if kind == "furrowed" else (1, 1, 0.5)}).outputs[0]
            crack = node("ShaderNodeTexVoronoi", {"Vector": long, "Scale": 34.0 if kind == "furrowed" else 26.0}, feature="DISTANCE_TO_EDGE").outputs["Distance"]
            plate = node("ShaderNodeMapRange", {"Value": crack, "From Min": 0.0, "From Max": 0.22 if kind == "furrowed" else 0.12}, interpolation_type="SMOOTHSTEP").outputs[0]
            height = math("ADD", plate, math("MULTIPLY", fine, 0.35))
            tone = math("MULTIPLY", node("ShaderNodeMapRange", {"Value": plate, "To Min": 0.28, "To Max": 1.15}).outputs[0], node("ShaderNodeMapRange", {"Value": math("ADD", math("MULTIPLY", fine, 0.6), math("MULTIPLY", wide, 0.6)), "From Min": 0.35, "From Max": 0.85, "To Min": 0.55, "To Max": 1.55}).outputs[0])
            deep, rough = 0.012, 0.92
        else:  # smooth bark with short lines around the stem
            flat = node("ShaderNodeMapping", {"Vector": at, "Scale": (1, 1, 7.5) if kind == "cherry" else (1, 1, 9.0)}).outputs[0]
            line = node("ShaderNodeTexNoise", {"Vector": flat, "Scale": 11.0 if kind == "cherry" else 8.0, "Detail": 3.0, "Roughness": 0.55}).outputs[0]
            mark = node("ShaderNodeMapRange", {"Value": line, "From Min": 0.60 if kind == "cherry" else 0.61, "From Max": 0.67}, interpolation_type="SMOOTHSTEP").outputs[0]
            grain = node("ShaderNodeMapRange", {"Value": math("ADD", math("MULTIPLY", fine, 0.5), math("MULTIPLY", wide, 0.7)), "From Min": 0.35, "From Max": 0.85, "To Min": 0.62, "To Max": 1.4}).outputs[0]
            if kind == "birch":
                foot = node("ShaderNodeMapRange", {"Value": math("ADD", node("ShaderNodeSeparateXYZ", {0: at}).outputs[2], math("MULTIPLY", wide, 1.2)), "From Min": 0.55, "From Max": 1.05, "To Min": 1.0, "To Max": 0.0}).outputs[0]
                thin = node("ShaderNodeMapRange", {"Value": node("ShaderNodeAttribute", attribute_name="thick").outputs["Fac"], "From Min": 0.008, "From Max": 0.024, "To Min": 1.0, "To Max": 0.0}).outputs[0]
                dark = math("MAXIMUM", math("MULTIPLY", mark, 0.92), math("MAXIMUM", math("MULTIPLY", foot, node("ShaderNodeMapRange", {"Value": fine, "From Min": 0.35, "From Max": 0.6}).outputs[0]), thin))
                tone = math("MULTIPLY", grain, node("ShaderNodeMapRange", {"Value": dark, "To Min": 1.1, "To Max": 0.10}).outputs[0])
                height = math("MULTIPLY", dark, -0.8)
            else:
                tone = math("MULTIPLY", grain, node("ShaderNodeMapRange", {"Value": mark, "To Min": 0.95, "To Max": 1.9}).outputs[0])
                height = math("ADD", mark, math("MULTIPLY", fine, 0.5))
            deep, rough = 0.004, 0.62 if kind == "cherry" else 0.7
        W._colour_times(nt, bsdf, "tint", tone)
        bsdf.inputs["Roughness"].default_value = rough
        bump = node("ShaderNodeBump", {"Height": height, "Strength": 0.85, "Distance": deep})
        nt.links.new(bump.outputs[0], bsdf.inputs["Normal"])
    return make


def _thin(through, glow, rough, veins):
    """A thin leaf or petal: a skin that shines a little, light that comes through, and every tree a little different."""
    def make(m):
        nt, bsdf = W._nodes(m)
        node, math = lambda *a, **k: W._node(nt, *a, **k), lambda *a: W._math(nt, *a)
        out = next(x for x in nt.nodes if x.type == "OUTPUT_MATERIAL")
        own = node("ShaderNodeObjectInfo").outputs["Random"]
        value = node("ShaderNodeMapRange", {"Value": math("FRACT", math("MULTIPLY", own, 7.31)), "To Min": 0.84, "To Max": 1.18}).outputs[0]
        shade = value
        if veins:
            xy = node("ShaderNodeSeparateXYZ", {0: node("ShaderNodeAttribute", attribute_name="UVMap").outputs["Vector"]})
            off = math("ABSOLUTE", math("SUBTRACT", xy.outputs[0], 0.5))
            mid = node("ShaderNodeMapRange", {"Value": off, "From Min": 0.012, "From Max": 0.045, "To Min": 1.0, "To Max": 0.0}).outputs[0]
            wave = math("ABSOLUTE", math("SUBTRACT", math("FRACT", math("SUBTRACT", math("MULTIPLY", xy.outputs[1], 8.0), math("MULTIPLY", off, 6.0))), 0.5))
            side = node("ShaderNodeMapRange", {"Value": wave, "From Min": 0.03, "From Max": 0.13, "To Min": 0.6, "To Max": 0.0}).outputs[0]
            vein = math("MAXIMUM", mid, side)
            shade = math("MULTIPLY", value, node("ShaderNodeMapRange", {"Value": vein, "To Min": 0.96, "To Max": 1.28}).outputs[0])
            bump = node("ShaderNodeBump", {"Height": vein, "Strength": 0.35, "Distance": 0.0015})
            nt.links.new(bump.outputs[0], bsdf.inputs["Normal"])
        W._colour_times(nt, bsdf, "tint", shade)
        bsdf.inputs["Roughness"].default_value = rough
        bsdf.inputs["Specular IOR Level"].default_value = 0.35
        tint = node("ShaderNodeAttribute", attribute_name="tint").outputs["Color"]
        lit = node("ShaderNodeVectorMath", {0: tint, 1: tuple(glow)}, operation="MULTIPLY").outputs[0]
        lit = node("ShaderNodeVectorMath", {0: lit, "Scale": shade}, operation="SCALE").outputs[0]
        t = node("ShaderNodeBsdfTranslucent", {"Color": lit})
        mix = node("ShaderNodeMixShader", {0: through, 1: bsdf.outputs[0], 2: t.outputs[0]})
        nt.links.new(mix.outputs[0], out.inputs["Surface"])
    return make


LOOKS = {**{f"{k} bark": _bark(k) for k in ("furrowed", "scaly", "birch", "cherry")},
         "foliage": _thin(0.42, (1.7, 1.5, 0.7), 0.48, True), "needle": _thin(0.12, (1.3, 1.3, 0.8), 0.5, False), "blade": _thin(0.35, (1.4, 1.35, 0.7), 0.5, False), "blossom": _thin(0.5, (1.06, 0.98, 1.0), 0.6, False)}
