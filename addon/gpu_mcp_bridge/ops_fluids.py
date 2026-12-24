"""Liquids, gases and light: substances with measured optics, wet surfaces,
caustics, fog given as visibility, and water that reacts to bodies.

Same rules as ops.py: bounded arguments, everything checked before the scene
changes, workspace-only paths, no eval/exec. One scene unit is one meter.
"""

import json
import math
import os
import struct

import bmesh
import bpy
import mathutils
import numpy as np
from mathutils.bvhtree import BVHTree

from . import ops, outputs, water_math
from .ops import OpError, _choice, _int, _name, _num, _obj, _scene, _vec, progress
from .ops_anim import _channelbag
from .ops_vfx import MAX_KEY_SAMPLES, _cache_root, _check_keys, _frames, _names

# Clear substances: refractive index at 589 nm, Abbe number, absorption per meter
# at about 630, 532 and 465 nm. Water: Pope and Fry 1997. The other absorption
# colors are ordinary looks, not measurements.
CLEAR = {
    "water": (1.333, 55.7, (0.292, 0.0448, 0.0101)),
    "sea_water": (1.339, 55.0, (0.33, 0.08, 0.07)),
    "ice": (1.309, 57.0, (0.26, 0.06, 0.03)),
    "glass": (1.517, 64.2, (4.0, 1.5, 3.0)),
    "crystal": (1.62, 36.4, (0.0, 0.0, 0.0)),
    "diamond": (2.417, 55.3, (0.0, 0.0, 0.0)),
    "oil": (1.47, 58.0, (1.5, 3.0, 25.0)),
    "alcohol": (1.361, 60.6, (0.0, 0.0, 0.0)),
}
# Metals: complex refractive index n, k at about 630, 532 and 465 nm.
METALS = {
    "gold": ((0.18299, 0.42108, 1.37340), (3.42420, 2.34590, 1.77040)),
    "silver": ((0.15943, 0.14512, 0.13547), (3.92910, 3.19000, 2.38080)),
    "copper": ((0.27105, 0.67693, 1.31640), (3.60920, 2.62480, 2.29210)),
    "aluminium": ((1.34560, 0.96521, 0.61722), (7.47460, 6.39950, 5.30310)),
    "iron": ((2.91140, 2.94970, 2.58450), (3.08930, 2.93180, 2.76700)),
    "chrome": ((3.10710, 3.18120, 2.32300), (3.33140, 3.32910, 3.13500)),
    "mercury": ((2.07330, 1.55230, 1.06060), (5.33830, 4.65100, 3.86280)),
}
SUBSTANCES = (*CLEAR, "milk", *METALS)
# Light inside a wet surface bounces back off the underside of the film this often:
# 1 - (1 - 0.066) / 1.333^2, with 0.066 the film's reflectance for light from everywhere.
FILM_BACK = 1 - (1 - 0.066) / 1.333 ** 2
CONTRAST = 3.912  # -ln(0.02): the contrast at which a dark object is lost in fog
FLOAT_KEYS = ("object", "density")
SEAL = 0.005  # water reaches this far into its walls and floor, so no gap or shared face shows


# ------------------------------------------------------------- helpers

class Graph:
    """Short hand for wiring nodes. A value is a number, a tuple or a socket."""

    def __init__(self, tree):
        self.t = tree

    def put(self, socket, v):
        if isinstance(v, bpy.types.NodeSocket):
            self.t.links.new(v, socket)
        elif isinstance(v, (tuple, list)) and len(socket.default_value) == 4 and len(v) == 3:
            socket.default_value = (*v, 1.0)
        else:
            socket.default_value = v

    def node(self, kind, inputs=None, **props):
        n = self.t.nodes.new(kind)
        for k, v in props.items():
            setattr(n, k, v)
        for k, v in (inputs or {}).items():
            self.put(n.inputs[k], v)
        return n

    def math(self, op, a, b=0.0, c=0.0, clamp=False):
        n = self.node("ShaderNodeMath", operation=op, use_clamp=clamp)
        for s, v in zip(n.inputs, (a, b, c)):
            self.put(s, v)
        return n.outputs[0]

    def vmath(self, op, a, b=(0, 0, 0), scale=None):
        n = self.node("ShaderNodeVectorMath", operation=op)
        self.put(n.inputs[0], a)
        if scale is None:
            self.put(n.inputs[1], b)
        else:
            self.put(n.inputs["Scale"], scale)
        return n.outputs["Value"] if op in ("DOT_PRODUCT", "LENGTH", "DISTANCE") else n.outputs["Vector"]


def _tree(mat):
    try:
        if not mat.use_nodes:
            mat.use_nodes = True
    except AttributeError:
        pass  # newer Blender: materials always use nodes
    return mat.node_tree


def _output(tree):
    out = tree.get_output_node("ALL") or tree.get_output_node("CYCLES")
    return out or tree.nodes.new("ShaderNodeOutputMaterial")


def _can_shade(o):
    if o.type not in ("MESH", "CURVE", "SURFACE", "META", "FONT"):
        raise OpError(f"{o.name} cannot hold materials")


def _closed(o):
    """Is the mesh a closed solid, as Blender will render it?"""
    e = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
    me = e.to_mesh()
    try:
        n = np.empty(len(me.loops), np.int64)
        me.loops.foreach_get("edge_index", n)
        return len(n) > 0 and bool((np.bincount(n, minlength=len(me.edges)) == 2).all())
    finally:
        e.to_mesh_clear()


def _linear(idb):
    cb = _channelbag(idb)
    for fc in cb.fcurves if cb else ():
        for k in fc.keyframe_points:
            k.interpolation = "LINEAR"


def _drop_material(mat):
    if mat and mat.users == 0:
        bpy.data.materials.remove(mat)


# ------------------------------------------------------------- substances

def op_optic_material(args):
    objs = _names(args, "objects", n=64)
    sub = _choice(args, "substance", None, SUBSTANCES)
    rough = _num(args, "roughness", 0, 0, 1)
    film = _num(args, "film_nm", 0, 0, 5000)
    name = _name(args, "material", required=False) or sub.replace("_", " ").capitalize()
    clear = sub in CLEAR
    if not clear and ("tint" in args or "tint_depth" in args or args.get("dispersion")):
        raise OpError(f"tint and dispersion are for clear substances; {sub} is not one")
    unit = _scene().unit_settings.scale_length
    absorb = None
    if clear:
        absorb = CLEAR[sub][2]
        if "tint" in args:
            depth = _num(args, "tint_depth", 0.1, 1e-4, 1e4)
            absorb = tuple(-math.log(max(c, 1e-4)) / depth for c in _vec(args, "tint", None, 0, 1))
        elif "tint_depth" in args:
            raise OpError("tint_depth needs a tint")
    for o in objs:
        _can_shade(o)
    opened = [o.name for o in objs if clear and not _closed(o)]
    if opened:
        raise OpError(f"{', '.join(opened)}: not a closed solid, so light would go in and never come out. "
                      "Close the mesh or give it thickness (add_modifier SOLIDIFY)")
    mat = bpy.data.materials.get(name)
    if mat is None or not mat.get("bgmcp_optic"):
        mat = bpy.data.materials.new(name)
    t = _tree(mat)
    t.nodes.clear()
    g = Graph(t)
    out = g.node("ShaderNodeOutputMaterial")
    info = {"substance": sub, "roughness": rough}
    if sub in METALS:
        n, k = METALS[sub]
        s = g.node("ShaderNodeBsdfMetallic", {"IOR": n, "Extinction": k, "Roughness": rough,
                                              "Thin Film Thickness": film, "Thin Film IOR": 1.33}, fresnel_type="PHYSICAL_CONDUCTOR")
        info["reflects_head_on"] = [round(((a - 1) ** 2 + b * b) / ((a + 1) ** 2 + b * b), 3) for a, b in zip(n, k)]
    elif sub == "milk":
        # Whole milk, Jensen 2001: reduced scattering per meter and absorption per meter.
        sc, ab = (2550, 3210, 3770), (1.1, 2.4, 14.0)
        s = g.node("ShaderNodeBsdfPrincipled", {
            "Base Color": (0.95, 0.93, 0.85), "Roughness": rough, "IOR": 1.35, "Subsurface Weight": 1.0,
            "Subsurface Radius": tuple(1 / (a + b) for a, b in zip(sc, ab)), "Subsurface Scale": 1 / unit,
            "Thin Film Thickness": film, "Thin Film IOR": 1.33})
        info["ior"] = 1.35
    else:
        ior, abbe, _ = CLEAR[sub]
        s = g.node("ShaderNodeBsdfPrincipled", {
            "Base Color": (1, 1, 1), "Roughness": rough, "IOR": ior, "Transmission Weight": 1.0,
            "Transmission Dispersion Scale": 1.0 if args.get("dispersion") else 0.0, "Transmission Dispersion Abbe Number": abbe,
            "Thin Film Thickness": film, "Thin Film IOR": 1.47 if ior < 1.4 else 1.33})
        if any(absorb):
            v = g.node("ShaderNodeVolumeCoefficients", {
                "Absorption Coefficients": tuple(a * unit for a in absorb), "Scatter Coefficients": (0, 0, 0)})
            g.put(out.inputs["Volume"], v.outputs[0])
        info |= {"ior": ior, "reflects_head_on": round(((ior - 1) / (ior + 1)) ** 2, 4),
                 "half_gone_after_m": ["never" if a == 0 else f"{math.log(2) / a:.3g}" for a in absorb]}
    g.put(out.inputs["Surface"], s.outputs[0])
    mat["bgmcp_optic"] = sub
    mat.use_raytrace_refraction = True  # or EEVEE draws clear things opaque
    for o in objs:
        o.data.materials.clear()
        o.data.materials.append(mat)
    sc = _scene()
    if clear and sc.cycles.transmission_bounces < 12:
        sc.cycles.transmission_bounces = 12
        sc.cycles.max_bounces = max(sc.cycles.max_bounces, 12)
    return {"material": mat.name, "objects": [o.name for o in objs], **info}


# ------------------------------------------------------------- wet surfaces

# Share of the plane where Blender's noise (detail 2, roughness 0.5) is above a value.
# Measured by tests/fluids_blender.py, which fails if Blender's noise ever changes.
NOISE_ABOVE = ((1.0, 0.17), (0.98, 0.323), (0.95, 0.354), (0.9, 0.384), (0.8, 0.422), (0.7, 0.451), (0.6, 0.476),
               (0.5, 0.5), (0.4, 0.523), (0.3, 0.549), (0.2, 0.578), (0.1, 0.616), (0.05, 0.646), (0.02, 0.677), (0.0, 0.852))
NOISE_SPREAD = 0.0768  # standard deviation at detail 4, roughness 0.55


def _threshold(share):
    if share in (0, 1):
        return 2.0 if share == 0 else -1.0  # none at all, or every face
    xs, ys = zip(*reversed(NOISE_ABOVE))
    return float(np.interp(share, xs, ys))


def _wet_copy(dry, plan):
    """A copy of a material with a water film on every Principled shader."""
    mat = dry.copy()
    mat.name = f"{dry.name} wet"[:63]
    t = _tree(mat)
    g = Graph(t)
    shaders = [n for n in t.nodes if n.type == "BSDF_PRINCIPLED"]
    wet = g.node("ShaderNodeValue", name="Wetness", label="Wetness").outputs[0]
    level = g.node("ShaderNodeValue", name="Puddle level", label="Puddle level").outputs[0]
    for sock, values in ((wet, plan["wet"]), (level, [_threshold(p) for p in plan["puddles"]])):
        sock.default_value = values[0]
        if values[1] != values[0]:
            for f, v in zip(plan["frames"], values):
                sock.default_value = v
                sock.keyframe_insert("default_value", frame=f)
    _linear(t)
    geo = g.node("ShaderNodeNewGeometry")
    up = g.math("MULTIPLY_ADD", g.vmath("DOT_PRODUCT", geo.outputs["Normal"], (0, 0, 1)), 10.0, -8.5, clamp=True)
    at = g.vmath("ADD", geo.outputs["Position"], plan["offset"])
    noise = g.node("ShaderNodeTexNoise", {"Vector": at, "Scale": 0.5 / plan["size"], "Detail": 2.0, "Roughness": 0.5})
    edge = 0.006
    puddle = g.math("MULTIPLY", g.math("MULTIPLY_ADD", g.math("SUBTRACT", noise.outputs[0], level), 1 / (2 * edge), 0.5, clamp=True), up)
    film = g.math("MAXIMUM", wet, puddle)
    for p in shaders:
        i = p.inputs

        def now(key):
            s = i[key]
            if s.is_linked:
                return s.links[0].from_socket
            v = s.default_value
            return tuple(v)[:3] if hasattr(v, "__len__") else v

        # Under water light is thrown back at the surface again and again, and each
        # time some is absorbed: c (1 - p) / (1 - p c). White stays white, grey goes dark.
        c = now("Base Color")
        dark = g.vmath("DIVIDE", g.vmath("SCALE", c, scale=1 - FILM_BACK),
                       g.vmath("ADD", g.vmath("SCALE", c, scale=-FILM_BACK), (1, 1, 1)))
        soak = g.math("MULTIPLY", g.math("MULTIPLY", film, plan["porosity"]), g.math("SUBTRACT", 1.0, now("Metallic")))
        mix = g.node("ShaderNodeMix", data_type="RGBA")
        g.put(mix.inputs[0], soak)
        g.put(mix.inputs[6], c)
        g.put(mix.inputs[7], dark)
        bumps = now("Normal") if i["Normal"].is_linked else None
        g.put(i["Base Color"], mix.outputs[2])
        g.put(i["Coat Weight"], g.math("MAXIMUM", film, now("Coat Weight")))
        g.put(i["Coat IOR"], 1.333)
        g.put(i["Coat Tint"], (1, 1, 1))
        # A thin film follows the bumps and is a little uneven; standing water is flat.
        g.put(i["Coat Roughness"], g.math("MULTIPLY", g.math("SUBTRACT", 1.0, puddle), 0.12))
        if bumps is not None:
            flat = g.node("ShaderNodeMix", data_type="VECTOR")
            g.put(flat.inputs[0], puddle)
            g.put(flat.inputs[4], bumps)
            g.put(flat.inputs[5], geo.outputs["Normal"])
            g.put(i["Coat Normal"], flat.outputs[1])
    mat["bgmcp_dry"] = dry
    return mat


def op_wet_surface(args):
    objs = _names(args, "objects", n=64)
    slots = []
    for o in objs:
        _can_shade(o)
        slots += [(o, i, m) for i, m in enumerate(o.data.materials) if m]
    wet_now = [(o, i, m) for o, i, m in slots if m.get("bgmcp_dry")]
    if args.get("remove"):
        if not wet_now:
            raise OpError("none of these objects is wet")
        for o, i, m in wet_now:
            o.data.materials[i] = m["bgmcp_dry"]
        for m in {m for _, _, m in wet_now}:
            _drop_material(m)
        return {"dry_again": sorted({o.name for o, _, _ in wet_now})}
    wet = _num(args, "wetness", 1, 0, 1)
    pud = _num(args, "puddles", 0, 0, 1)
    ends = [k for k in ("wetness_end", "puddles_end") if k in args]
    if bool(ends) != ("frames" in args):
        raise OpError("give frames together with wetness_end or puddles_end")
    a, b = _frames(args)
    if ends and a == b:
        raise OpError("frames must cover at least two frames")
    seed = _int(args, "seed", 0, 0, 100_000)
    rng = np.random.Generator(np.random.PCG64(seed))
    plan = {"wet": (wet, _num(args, "wetness_end", wet, 0, 1)), "puddles": (pud, _num(args, "puddles_end", pud, 0, 1)),
            "size": _num(args, "puddle_size", 1, 0.001, 1000), "porosity": _num(args, "porosity", 1, 0, 1),
            "frames": (a, b), "offset": tuple(float(x) for x in rng.uniform(-500, 500, 3))}
    bare = [o.name for o in objs if not any(s[0] is o for s in slots)]
    if bare:
        raise OpError(f"{', '.join(bare)}: no material to make wet; use set_material first")
    dry_of = {m: m.get("bgmcp_dry") or m for _, _, m in slots}
    for d in dry_of.values():
        if not any(n.type == "BSDF_PRINCIPLED" for n in _tree(d).nodes):
            raise OpError(f"{d.name} has no Principled shader, so it cannot be made wet")
    made = {d: _wet_copy(d, plan) for d in dict.fromkeys(dry_of.values())}
    for o, i, m in slots:
        o.data.materials[i] = made[dry_of[m]]
    for _, _, m in wet_now:
        try:
            _drop_material(m)
        except ReferenceError:
            pass  # shared by two slots and already gone
    return {"objects": [o.name for o in objs], "materials": [m.name for m in made.values()],
            "wetness": list(plan["wet"]), "puddles": list(plan["puddles"]), **({"frames": [a, b]} if ends else {})}


# ------------------------------------------------------------- caustics

def _bends_light(o):
    for m in o.data.materials:
        for n in _tree(m).nodes if m else ():
            if n.type in ("BSDF_GLASS", "BSDF_REFRACTION") or (
                    n.type == "BSDF_PRINCIPLED" and (n.inputs["Transmission Weight"].is_linked or n.inputs["Transmission Weight"].default_value > 0)):
                return True
    return False


def op_caustics(args):
    through, onto = _names(args, "through", n=64), _names(args, "onto", n=64)
    lights = _names(args, "lights", required=False, n=64)
    method = _choice(args, "method", "fast", ("fast", "full"))
    if set(through) & set(onto):
        raise OpError("an object cannot be in both through and onto")
    for o in through + onto:
        if o.type != "MESH":
            raise OpError(f"{o.name} is not a mesh")
    sc = _scene()
    if args.get("remove"):
        for o in through:
            o.cycles.is_caustics_caster = False
        for o in onto:
            o.cycles.is_caustics_receiver = False
        return {"off": [o.name for o in through + onto]}
    for o in lights:
        if o.type != "LIGHT":
            raise OpError(f"{o.name} is not a light")
    picked = lights or [o for o in sc.objects if o.type == "LIGHT" and not o.hide_render]
    # Measured: Cycles' fast method loses about half of a sun's light and smears the rest.
    suns = [o.name for o in picked if o.data.type == "SUN"]
    if method == "fast":
        if lights and suns:
            raise OpError(f"{', '.join(suns)}: fast gets sun lights wrong. Use a small spot or area light far away (50 times the scene's size looks like sun), or method full")
        picked = [o for o in picked if o.data.type != "SUN"]
    lights = picked
    if not lights:
        raise OpError("no light to focus: add_light first. A small spot or area light far away gives the sharpest pattern" + ("; fast cannot use the sun" if suns else ""))
    warn = []
    c = sc.cycles
    if method == "fast":
        dull = [o.name for o in through if not _bends_light(o)]
        if dull:
            raise OpError(f"{', '.join(dull)}: light does not go through. Use optic_material with a clear substance, or method full for mirrors")
        rough = [o.name for o in through if not o.get("bgmcp_water") and not all(p.use_smooth for p in o.data.polygons)]
        if rough:
            warn.append(f"{', '.join(rough)} has flat-shaded faces, which cast hard facets: use shade smooth if that is not wanted")
        for o in through:
            o.cycles.is_caustics_caster = True
        for o in onto:
            o.cycles.is_caustics_receiver = True
        for o in lights:
            o.data.cycles.is_caustics_light = True
        c.caustics_refractive = True  # fast finds nothing with this off
    else:
        c.caustics_reflective = c.caustics_refractive = True
        c.blur_glossy = 0.0
        c.sample_clamp_indirect = 0.0
        if hasattr(c, "use_guiding"):
            c.use_guiding = True
        for o in through:
            o.cycles.is_caustics_caster = False  # the two methods must not both count the light
    points = [o.name for o in lights if (o.data.angle if o.data.type == "SUN" else getattr(o.data, "shadow_soft_size", 1)) <= 0]
    if points and method == "full":
        raise OpError(f"{', '.join(points)}: a light of size 0 is never hit by chance, so full finds nothing. Give it a size or use fast")
    if sc.render.engine != "CYCLES":
        warn.append("render with engine cycles; EEVEE does not show these")
    r = {"method": method, "through": [o.name for o in through], "onto": [o.name for o in onto], "lights": [o.name for o in lights],
         "samples": "128 or more" if method == "fast" else "2000 or more, or the pattern stays grainy"}
    if warn:
        r["warnings"] = warn
    return r


# ------------------------------------------------------------- fog

def _scene_wind():
    """The wind the forces tool set for the whole scene, or still air."""
    try:
        w = json.loads(_scene().get("bgmcp_forces", "{}")).get("wind", [0, 0, 0])
        return _vec({"wind": w}, "wind", None, -1000, 1000)
    except (ValueError, TypeError, AttributeError, OpError):
        return [0, 0, 0]


def rebuilt(op, default, either=()):
    """Making something again under its name keeps what this call does not mention, and where it was moved to.
    An empty list takes the listed things out. either: settings that replace each other."""
    def run(args):
        name = _name(args, required=False) or default
        old = bpy.data.objects.get(name)
        if args.get("remove"):
            return op(args)
        given = {k: v for k, v in args.items() if k != "name"}
        made = json.loads(old.get("bgmcp_made_with", "{}")) if old else {}
        kept = made.get("args", {})
        if made:
            moved = [a - b for a, b in zip(old.location, made["at"])]
            if max(map(abs, moved)) > 1e-5:
                kept["location"] = [a + b for a, b in zip(kept.get("location", [0, 0, 0]), moved)]
        if any(k in given for k in either):
            kept = {k: v for k, v in kept.items() if k not in either}
        full = {k: v for k, v in {**kept, **given}.items() if v != []}
        out = op({"name": name, **full})
        o = bpy.data.objects[name]
        o["bgmcp_made_with"] = json.dumps({"args": full, "at": list(o.location)})
        same = sorted(set(kept) - set(given))
        if same:
            out["kept"] = same
        return out
    return run


def _fog_as_made(o):
    """The settings a fog was made with, so that a change to one leaves the others alone."""
    was = json.loads(o["bgmcp_fog"])
    # Fog from before made_with was recorded lists only these.
    older = {"visibility_m": was.get("visibility_m"), "size": was.get("size"), "patchy": was.get("patchy"),
             "ground_layer_m": was.get("ground_layer_m"), "wind": was.get("wind_m_s")}
    made = dict(was.get("made_with") or {k: v for k, v in older.items() if v is not None})
    if any(abs(a - b) > 1e-5 for a, b in zip(o.location, made.get("location", [0, 0, 0]))):  # moved by hand since
        made["location"] = [round(v, 6) for v in o.location]
    return made


def op_fog(args):
    name = _name(args, required=False) or "Fog"
    old = bpy.data.objects.get(name)
    if old and not old.get("bgmcp_fog"):
        raise OpError(f"{name} exists and is not fog")
    given = {k: v for k, v in args.items() if k != "name"}
    kept = _fog_as_made(old) if old else {}
    args = {**kept, **given}
    if "visibility_m" not in args:
        raise OpError("new fog needs visibility_m, the distance you can see in it")
    vis = _num(args, "visibility_m", None, 0.05, 1e5)
    size = _vec(args, "size", [40, 40, 6], 0.001, 10000)
    loc = _vec(args, "location", [0, 0, 0])
    layer = _num(args, "ground_layer_m", 0, 0, 1e4) or None
    patchy = _num(args, "patchy", 0, 0, 1)
    patch = _num(args, "patch_size", 4, 0.001, 1e4)
    wind = _vec(args, "wind", _scene_wind(), -1000, 1000)
    color = _vec(args, "color", [1, 1, 1], 0, 1)
    forward = _num(args, "forward", 0.8, -0.95, 0.95)
    seed = _int(args, "seed", 0, 0, 100_000)
    sc = _scene()
    unit = sc.unit_settings.scale_length
    sigma = CONTRAST / vis * unit
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1)
    for v in bm.verts:
        # The bottom goes just below the ground: two faces in one place render as neither.
        v.co = (v.co.x * size[0], v.co.y * size[1], size[2] if v.co.z > 0 else -min(SEAL / unit * 4, 0.01 * size[2]))
    bm.to_mesh(me)
    bm.free()
    mat = bpy.data.materials.new(name)
    t = _tree(mat)
    t.nodes.clear()
    g = Graph(t)
    co = g.node("ShaderNodeTexCoord").outputs["Object"]
    dens = sigma
    if layer:
        z = g.vmath("DOT_PRODUCT", co, (0, 0, 1))
        dens = g.math("MULTIPLY", g.math("EXPONENT", g.math("DIVIDE", z, -layer / unit)), sigma)
    if patchy:
        off = np.random.Generator(np.random.PCG64(seed)).uniform(-500, 500, 3)
        moved = g.node("ShaderNodeVectorMath", {0: co}, name="Drift", operation="ADD")
        v = moved.inputs[1]
        a, b = sc.frame_start, max(sc.frame_end, sc.frame_start + 1)
        fps = sc.render.fps / sc.render.fps_base
        for f in (a, b) if any(wind) else (a,):
            v.default_value = [o - w * (f - a) / fps / unit for o, w in zip(off, wind)]
            if any(wind):
                v.keyframe_insert("default_value", frame=f)
        _linear(t)
        for fc in _channelbag(t).fcurves if any(wind) else ():
            fc.extrapolation = "LINEAR"
        n = g.node("ShaderNodeTexNoise", {"Vector": moved.outputs[0], "Scale": unit / patch, "Detail": 4.0, "Roughness": 0.55})
        # Stretch the noise about its mean of one half, cut off at empty air, and
        # divide by what the cut adds, so the average density stays as asked.
        k = 12.0 * patchy
        z = 1 / (k * NOISE_SPREAD)
        mean = 0.5 * (1 + math.erf(z / math.sqrt(2))) + math.exp(-z * z / 2) / (z * math.sqrt(2 * math.pi))
        wisps = g.math("DIVIDE", g.math("MAXIMUM", g.math("MULTIPLY_ADD", n.outputs[0], k, 1 - k / 2), 0.0), mean)
        dens = g.math("MULTIPLY", wisps, dens)
    vol = g.node("ShaderNodeVolumeCoefficients", {"Anisotropy": forward}, phase="HENYEY_GREENSTEIN")
    for key, share in (("Scatter Coefficients", color), ("Absorption Coefficients", [1 - c for c in color])):
        g.put(vol.inputs[key], g.vmath("SCALE", tuple(share), scale=dens) if isinstance(dens, bpy.types.NodeSocket) else tuple(s * dens for s in share))
    g.put(g.node("ShaderNodeOutputMaterial").inputs["Volume"], vol.outputs[0])
    me.materials.append(mat)
    if old:
        gone, mats = old.data, [m for m in old.data.materials if m]
        old.data = me
        o = old
        bpy.data.meshes.remove(gone)
        for m in mats:
            _drop_material(m)
    else:
        o = bpy.data.objects.new(name, me)
        sc.collection.objects.link(o)
    me.name = mat.name = name
    if not old or "location" in given:
        o.location = loc
    o.display_type = "WIRE"
    o["bgmcp_fog"] = json.dumps({"made_with": args, "visibility_m": vis, "size": size, "patchy": patchy, "ground_layer_m": layer, "wind_m_s": wind})
    # Fog scatters light many times over; with none, thick fog renders dark.
    sc.cycles.volume_bounces = max(sc.cycles.volume_bounces, 4)
    sc.cycles.max_bounces = max(sc.cycles.max_bounces, 8)
    across = math.exp(-CONTRAST / vis * size[1] * unit)
    out = {"fog": o.name, "visibility_m": vis, "per_meter": f"{CONTRAST / vis:.4g}", "light_left_across_depth": round(across, 4)}
    if old:
        out["changed"] = {k: [kept.get(k), v] for k, v in given.items() if kept.get(k) != v}
        out["kept"] = sorted(set(kept) - set(given))
    return out


# ------------------------------------------------------------- water

def _columns(tree, inv, xs, ys, z0, z1):
    """Where a vertical line through each x, y is inside a closed mesh: rows of
    (index, bottom, top). tree is in the mesh's own space; inv leads there."""
    rows = []
    down = (inv.to_3x3() @ mathutils.Vector((0, 0, -1)))
    stretch = down.length
    down.normalize()
    span = (z1 - z0 + 2e-3) * stretch
    for n, (x, y) in enumerate(zip(xs, ys)):
        o = inv @ mathutils.Vector((x, y, z1 + 1e-3))
        hits, far = [], 0.0
        while len(hits) < 32:
            hit = tree.ray_cast(o + down * far, down, span - far)
            if hit[0] is None:
                break
            far += hit[3]
            hits.append(z1 + 1e-3 - far / stretch)
            far += 1e-5 * stretch
            if far >= span:
                break
        for top, bottom in zip(hits[::2], hits[1::2]):
            rows.append((n, bottom, top))
    return np.array(rows, dtype=np.float64).reshape(-1, 3)


class _Body:
    """A mesh read as vertical columns, wherever it is on this frame."""

    def __init__(self, o, dg):
        self.o = o
        self.rigid = not o.modifiers and not (o.data.shape_keys and o.data.shape_keys.animation_data)
        self.tree = self.box = None
        self.read(dg)

    def read(self, dg):
        e = self.o.evaluated_get(dg)
        if self.tree is None or not self.rigid:
            self.tree = BVHTree.FromObject(self.o, dg)
            me = e.data
            co = np.empty(len(me.vertices) * 3, np.float32)
            me.vertices.foreach_get("co", co)
            self.co = co.reshape(-1, 3).astype(np.float64)
        self.m = e.matrix_world.copy()

    def columns(self, tank_box, cell, matrix=None):
        m = matrix or self.m
        w = self.co @ np.array(m.to_3x3()).T + np.array(m.translation)
        lo, hi = w.min(0), w.max(0)
        lo[:2], hi[:2] = np.maximum(lo[:2], tank_box[0]), np.minimum(hi[:2], tank_box[1])
        ext = hi - lo
        if (ext[:2] <= 0).any():
            return None
        n = [int(np.clip(math.ceil(s / cell), 14, 160)) for s in ext[:2]]
        d = ext[:2] / n
        gx, gy = np.meshgrid(lo[0] + (np.arange(n[0]) + 0.5) * d[0], lo[1] + (np.arange(n[1]) + 0.5) * d[1], indexing="ij")
        gx, gy = gx.ravel(), gy.ravel()
        rows = _columns(self.tree, m.inverted(), gx, gy, float(lo[2]), float(hi[2]))
        i = rows[:, 0].astype(int)
        return gx[i], gy[i], rows[:, 1], rows[:, 2], float(d[0] * d[1])


class _Surface:
    """The grid of a tank in world space."""

    def __init__(self, center, size, res, depth, dt, calm, open_edges, g):
        long = max(size)
        self.n = [max(9, int(round(res * s / long)) + 1) for s in size]
        self.c, self.size, self.depth = center, size, depth
        self.lo = np.array([center[0] - size[0] / 2, center[1] - size[1] / 2])
        self.hi = self.lo + size
        self.new_tank = lambda: water_math.Tank(*self.n, size[0], size[1], depth, dt, calm, open_edges, g)
        self.tank = self.new_tank()
        self.g = g
        self.d = np.array([self.tank.dx, self.tank.dy])
        self.x = self.lo[0] + np.arange(self.n[0]) * self.d[0]
        self.y = self.lo[1] + np.arange(self.n[1]) * self.d[1]
        self.X, self.Y = np.meshgrid(self.x, self.y, indexing="ij")
        wx, wy = np.ones(self.n[0]), np.ones(self.n[1])
        wx[[0, -1]] = wy[[0, -1]] = 0.5
        self.area = wx[:, None] * wy[None, :] * self.d[0] * self.d[1]

    def displaced(self, cols):
        """(height of body under the still level on each node, depth of its top)"""
        if cols is None:
            return None, 0.0
        x, y, lo, hi, a = cols
        level = self.c[2]
        t = np.clip(np.minimum(hi, level) - np.maximum(lo, level - self.depth), 0, None) * a
        grid = np.zeros(self.n)
        if t.sum() <= 0:
            return grid, 0.0
        u, v = (x - self.lo[0]) / self.d[0], (y - self.lo[1]) / self.d[1]
        i, j = np.minimum(u.astype(int), self.n[0] - 2), np.minimum(v.astype(int), self.n[1] - 2)
        fu, fv = u - i, v - j
        for di, wu in ((0, 1 - fu), (1, fu)):
            for dj, wv in ((0, 1 - fv), (1, fv)):
                np.add.at(grid, (i + di, j + dj), t * wu * wv)
        return grid / self.area, float((np.clip(level - hi, 0, None) * t).sum() / t.sum())


class _Float:
    """A body that heaves with buoyancy, weight, drag and added mass, and leans with the water."""

    def __init__(self, o, density, surf, dg):
        self.o, self.body, self.density = o, _Body(o, dg), density
        self.start = o.matrix_world.copy()
        self.z, self.v = float(self.start.translation.z), 0.0
        cell = float(min(surf.d))
        box = ((-1e9, -1e9), (1e9, 1e9))
        x, y, lo, hi, a = self.body.columns(box, cell)
        self.lo, self.t = lo - self.z, hi - lo
        self.volume = float(self.t.sum() * a)
        self.foot = float(len(set(zip(x.tolist(), y.tolist()))) * a)
        self.at = np.array([x.mean(), y.mean()])
        self.r = max(np.hypot(x - self.at[0], y - self.at[1]).max(), 2 * cell)
        dist = np.hypot(surf.X - self.at[0], surf.Y - self.at[1])
        self.ring = (dist > self.r) & (dist < self.r + max(0.5 * self.r, 3 * cell))
        if self.ring.sum() < 8:
            raise OpError(f"{o.name} does not leave enough open water around it")
        self.fit = np.linalg.pinv(np.stack([np.ones(self.ring.sum()), surf.X[self.ring] - self.at[0], surf.Y[self.ring] - self.at[1]], 1))
        self.lean = np.zeros(2)
        self.g = surf.g
        # Its own waves live in a tank of their own. Fed back one frame late they would
        # push it ever harder, so they act on it as damping instead.
        self.waves = surf.new_tank()
        self.eta = np.zeros(surf.n)
        self.damp = 2 * 0.1 * math.sqrt(self.g / max(self.volume * density / water_math.RHO / self.foot, 1e-6))
        self.matrix = self.start.copy()

    def under(self, level):
        return float(np.clip(level - (self.z + self.lo), 0, self.t).sum() / self.t.sum())

    def step(self, eta, level, dt):
        h, sx, sy = self.fit @ eta[self.ring]
        n = 24
        for _ in range(n):
            u = self.under(level + h)
            push = self.g * (water_math.RHO / self.density * u - 1) - self.damp * u * self.v
            drag = 0.5 * 1.0 * self.foot * abs(self.v) * self.v * u / self.volume * water_math.RHO / self.density
            self.v += (push - drag) / (1 + 0.5 * u * water_math.RHO / self.density) * dt / n
            self.z += self.v * dt / n
        want = np.array([sx, sy]) * min(1.0, 4 * self.under(level + h))
        self.lean += (want - self.lean) * (1 - math.exp(-8 * dt))
        up = mathutils.Vector((-self.lean[0], -self.lean[1], 1)).normalized()
        turn = mathutils.Vector((0, 0, 1)).rotation_difference(up).to_matrix().to_4x4()
        rest = self.start.copy()
        rest.translation = (0, 0, 0)
        p = self.start.translation
        self.matrix = mathutils.Matrix.Translation((p.x, p.y, self.z)) @ turn @ rest


def _seal(surf):
    return min(SEAL, 0.01 * min(*surf.size, surf.depth))


def _block(name, surf, top):
    """A closed block of water: grid on top, walls and a floor."""
    nx, ny = surf.n
    ix = np.arange(nx * ny).reshape(nx, ny)
    rim = np.concatenate([ix[:-1, 0], ix[-1, :-1], ix[:0:-1, -1], ix[0, :0:-1]])
    e = _seal(surf)
    x, y = (surf.X - surf.c[0]).copy(), (surf.Y - surf.c[1]).copy()
    x[0] -= e
    x[-1] += e
    y[:, 0] -= e
    y[:, -1] += e
    x, y = x.ravel(), y.ravel()
    co = np.concatenate([np.stack([x, y, top.ravel()], 1), np.stack([x[rim], y[rim], np.full(len(rim), -surf.depth - e)], 1)])
    quads = np.stack([ix[:-1, :-1], ix[1:, :-1], ix[1:, 1:], ix[:-1, 1:]], -1).reshape(-1, 4)
    low = nx * ny + np.arange(len(rim))
    walls = np.stack([rim, low, np.roll(low, -1), np.roll(rim, -1)], 1)
    loops = np.concatenate([quads.ravel(), walls.ravel(), low[::-1]]).astype(np.int32)
    starts = np.concatenate([np.arange(len(quads) + len(walls)) * 4, [4 * (len(quads) + len(walls))]]).astype(np.int32)
    me = bpy.data.meshes.new(name)
    me.vertices.add(len(co))
    me.vertices.foreach_set("co", co.astype(np.float32).ravel())
    me.loops.add(len(loops))
    me.loops.foreach_set("vertex_index", loops)
    me.polygons.add(len(starts))
    me.polygons.foreach_set("loop_start", starts)
    me.update(calc_edges=True)
    me.polygons.foreach_set("use_smooth", np.arange(len(starts)) < len(quads))
    return me, co.astype(np.float32)


def _waters():
    return [o for o in _scene().objects if o.get("bgmcp_water")]


def _forget_water(o):
    """Take a water object apart: its cache file, and the keys it gave to floats."""
    info = json.loads(o["bgmcp_water"])
    for name, m in info["floats"].items():
        f = bpy.data.objects.get(name)
        if f:
            act = f.animation_data and f.animation_data.action
            f.animation_data_clear()
            if act and act.users == 0:
                bpy.data.actions.remove(act)
            f.matrix_world = mathutils.Matrix(m)
    path = os.path.join(_cache_root(), os.path.basename(info["cache"])) if info["cache"] else None
    mats = list(o.data.materials)
    keys = o.data.shape_keys
    act = keys.animation_data.action if keys and keys.animation_data else None
    me = o.data
    bpy.data.objects.remove(o)
    if me.users == 0:
        bpy.data.meshes.remove(me)
    if act and act.users == 0:
        bpy.data.actions.remove(act)
    if path and os.path.isfile(path):
        os.remove(path)
    return mats


def op_water_surface(args):
    name = _name(args, required=False) or "Water"
    old = bpy.data.objects.get(name)
    if old and not old.get("bgmcp_water"):
        raise OpError(f"{name} exists and is not water")
    if args.get("remove"):
        if not old:
            raise OpError(f"no water named {name}")
        for m in _forget_water(old):
            _drop_material(m)
        return {"removed": name}
    if "size" not in args:
        raise OpError("size is required: [length, width] in meters")
    size = _vec(args, "size", None, 0.001, 10000, n=2)
    depth = _num(args, "depth", 1, 0.01, 1000)
    loc = _vec(args, "location", [0, 0, 0])
    res = _int(args, "resolution", 160, 16, 384)
    a, b = _frames(args)
    bodies = _names(args, "bodies", required=False, n=64)
    calm = _num(args, "calm", 0.15, 0, 20)
    edges = _choice(args, "edges", "walls", ("walls", "open"))
    store = _choice(args, "store", "cache", ("cache", "keys"))
    wh, wl = _num(args, "wind_wave_height", 0, 0, 100), _num(args, "wind_wave_length", 1, 0.01, 1000)
    wdir = math.radians(_num(args, "wind_deg", 0, -360, 360))
    seed = _int(args, "seed", 0, 0, 100_000)
    floats = args.get("floats", [])
    if not isinstance(floats, list) or len(floats) > 16:
        raise OpError("floats must list up to 16 objects")
    sc = _scene()
    if abs(sc.unit_settings.scale_length - 1) > 1e-6:
        raise OpError("water_surface needs a scene where 1 unit is 1 meter")
    g = -sc.gravity[2] if sc.use_gravity else 0.0
    if g < 0.01:
        raise OpError("waves need gravity pointing down: set it with rigid_body gravity or scene settings")
    was = json.loads(old["bgmcp_water"]) if old else {"floats": {}}
    plan = []
    for i, f in enumerate(floats):
        if not isinstance(f, dict):
            raise OpError(f"floats[{i}] must be an object")
        _check_keys(f, FLOAT_KEYS, f"floats[{i}]")
        o = _obj(_name(f, "object"))
        plan.append((o, _num(f, "density", None, 1, 990)))
        if o.type != "MESH" or not _closed(o):
            raise OpError(f"{o.name} is not a closed mesh")
        if o.parent or o.rigid_body or o.constraints or (o.animation_data and o.name not in was["floats"]):
            raise OpError(f"{o.name}: something else already moves it (keys, parent, physics or constraint)")
    movers = bodies + [o for o, _ in plan]
    if len(set(movers)) != len(movers) or (old and old in movers):
        raise OpError("each object can be listed once, and the water itself cannot be in it")
    for o in bodies:
        if o.type != "MESH":
            raise OpError(f"{o.name} is not a mesh")
        if not _closed(o):
            raise OpError(f"{o.name} is not a closed solid, so how much water it moves is unknown")
    long = max(size)
    cell = long / res
    if min(size) < 8 * cell:
        raise OpError("the narrow side has fewer than 8 cells: raise resolution or widen it")
    if wh and wl < 4 * cell:
        raise OpError(f"wind_wave_length must be at least 4 cells ({4 * cell:.3g} m): raise resolution or lengthen it")
    if wh and wh > wl / 7:
        raise OpError(f"waves {wl} m long break above {wl / 7:.3g} m: lower wind_wave_height")
    count = b - a + 1
    nodes = (int(round(res * size[0] / long)) + 1) * (int(round(res * size[1] / long)) + 1)
    if nodes * count > (MAX_KEY_SAMPLES if store == "keys" else 150_000_000):
        raise OpError("too many cells times frames for " + ("keys: lower resolution or frames" if store == "keys" else "one cache: lower resolution or frames"))

    # Everything is checked. An old water of this name goes first, so floats are back where they began.
    mats = _forget_water(old) if old else []
    fps = sc.render.fps / sc.render.fps_base
    dt = 1 / fps
    now, sub = sc.frame_current, sc.frame_subframe
    path = os.path.join(_cache_root(), f"water_{name}.pc2") if store == "cache" else None
    surf = _Surface(loc, size, res, depth, dt, calm, edges == "open", g)
    box = (surf.lo, surf.hi)
    keep, high, low, steep, small = [], 0.0, 0.0, 0.0, []
    poses = {}
    fh = None
    try:
        sc.frame_set(a)
        dg = bpy.context.evaluated_depsgraph_get()
        solids = [_Body(o, dg) for o in bodies]
        buoys = [_Float(o, d, surf, dg) for o, d in plan]
        for s in solids + [f.body for f in buoys]:
            w = s.co @ np.array(s.m.to_3x3()).T
            if (w.max(0) - w.min(0))[:2].max() < 3 * cell:
                small.append(s.o.name)

        def pushed(fl=None):
            return [surf.displaced(fl.body.columns(box, cell, fl.matrix))] if fl else [surf.displaced(s.columns(box, cell)) for s in solids]

        # The water starts at rest around what is already in it.
        surf.tank.source = surf.tank.displaced(pushed())
        for fl in buoys:
            fl.waves.source = fl.waves.displaced(pushed(fl))
        eta = np.zeros(surf.n)
        me = None
        for f in range(a, b + 1):
            if f > a:
                sc.frame_set(f)
                dg = bpy.context.evaluated_depsgraph_get()
                for s in solids:
                    s.read(dg)
                for fl in buoys:
                    fl.step(eta - fl.eta + fl.waves.level(), loc[2], dt)
                eta = surf.tank.step(pushed())
                for fl in buoys:
                    fl.eta = fl.waves.step(pushed(fl))
                    eta = eta + fl.eta
            for fl in buoys:
                poses.setdefault(fl.o.name, []).append(fl.matrix.copy())
            top = eta
            if wh:
                top = eta + water_math.wind_waves(surf.X - loc[0], surf.Y - loc[1], (f - a) * dt, depth, wh, wl, wdir, seed, g)
            top = np.maximum(top, -depth * 0.98)
            high, low = max(high, float(top.max())), min(low, float(top.min()))
            steep = max(steep, float(np.percentile(np.hypot(*np.gradient(top, *surf.d)), 99.9)))
            if me is None:
                me, co = _block(name, surf, top)
                if path:
                    fh = open(path + ".part", "wb")
                    fh.write(struct.pack("<12siiffi", b"POINTCACHE2\0", 1, len(co), float(a), 1.0, count))
            co[: top.size, 2] = top.ravel()
            if fh:
                fh.write(co.astype("<f4").tobytes())
            else:
                keep.append(co.copy())
            if (f - a) % 12 == 0:
                progress(f"water frame {f} of {b}")
        if fh:
            fh.close()
            outputs.move(path + ".part", path)
    except Exception:
        if fh:
            fh.close()
        if path and os.path.isfile(path + ".part"):
            os.remove(path + ".part")
        raise
    finally:
        sc.frame_set(now, subframe=sub)
    level = surf.tank.level() + sum(fl.waves.level() for fl in buoys)
    o = bpy.data.objects.new(name, me)
    o.location = loc
    sc.collection.objects.link(o)
    for m in mats:
        me.materials.append(m)
    if path:
        m = o.modifiers.new("Water", "MESH_CACHE")
        m.cache_format, m.filepath, m.frame_start = "PC2", path, a
        m.interpolation = "LINEAR"
    else:
        o.shape_key_add(name="Basis", from_mix=False)
        for i, c in enumerate(keep):
            k = o.shape_key_add(name=f"f{a + i:04d}", from_mix=False)
            k.data.foreach_set("co", c.ravel())
            for ff, val in ((a + i - 1, 0.0), (a + i, 1.0), (a + i + 1, 0.0)):
                if a <= ff <= b:
                    k.value = val
                    k.keyframe_insert("value", frame=ff)
        _linear(me.shape_keys)
    start = {}
    for fl in buoys:
        ob = fl.o
        start[ob.name] = [list(r) for r in fl.start]
        ob.rotation_mode = "XYZ"
        prev = None
        for i, m in enumerate(poses[ob.name]):
            p, q, _ = m.decompose()
            e = q.to_euler("XYZ", prev) if prev else q.to_euler("XYZ")
            prev = e
            ob.location, ob.rotation_euler = p, e
            ob.keyframe_insert("location", frame=a + i)
            ob.keyframe_insert("rotation_euler", frame=a + i)
        _linear(ob)
    info = {"size": size, "depth": depth, "frames": [a, b], "cells": [n - 1 for n in surf.n], "level_change": round(level, 5),
            "highest": round(high, 4), "lowest": round(low, 4), "steepest": round(steep, 3), "store": store,
            "level": loc[2], "density": water_math.RHO, "cache": os.path.basename(path) if path else None, "bodies": [x.name for x in bodies], "floats": start}
    o["bgmcp_water"] = json.dumps(info)
    if not mats:
        op_optic_material({"objects": [name], "substance": "water"})
    sc.frame_set(now, subframe=sub)
    broke = surf.tank.broke + sum(fl.waves.broke for fl in buoys)
    r = {"water": o.name, **{k: v for k, v in info.items() if k not in ("floats", "cache", "size", "level", "density")}}
    if buoys:
        r["floats"] = {fl.o.name: {"z_at_end": round(fl.z, 4), "share_under": round(fl.under(loc[2] + float(eta[fl.ring].mean())), 3)} for fl in buoys}
    warn = []
    if broke:
        warn.append(f"waves broke on {broke} frames. This surface lets them slump instead of throwing drops: move the bodies more slowly, or add spray there")
    if small:
        warn.append(f"{', '.join(small)}: under 3 cells wide, so its waves are blurred. Raise resolution")
    if warn:
        r["warnings"] = warn
    return r


# ------------------------------------------------------------- info

def op_fluids_info(args):
    sc = _scene()
    objs = list(sc.objects)
    shaded = [o for o in objs if hasattr(o.data, "materials")]
    waters = []
    for o in _waters():
        i = json.loads(o["bgmcp_water"])
        i["water"], i["floats"] = o.name, sorted(i["floats"])
        i["cache_missing"] = bool(i["cache"]) and not os.path.isfile(os.path.join(_cache_root(), os.path.basename(i["cache"])))
        i.pop("cache")
        waters.append(i)
    sims = []
    for o in objs:
        if o.get("bgmcp_fluidsim"):
            i = json.loads(o["bgmcp_fluidsim"])
            sims.append({"name": o.name, "kind": i.get("liquid") or i.get("gas"), "frames": i["frames"], "cell_m": i["cell_m"], "measured": i.get("measured", []),
                         "cache_missing": not os.path.isdir(os.path.join(_cache_root(), os.path.basename(i["cache"])))})
    return {"waters": waters, "sims": sims,
            "fogs": [{"fog": o.name, **{k: v for k, v in json.loads(o["bgmcp_fog"]).items() if k != "made_with"}} for o in objs if o.get("bgmcp_fog")],
            "wet": [o.name for o in shaded if any(m and m.get("bgmcp_dry") for m in o.data.materials)],
            "substances": {o.name: m["bgmcp_optic"] for o in shaded for m in o.data.materials if m and m.get("bgmcp_optic")},
            "caustics": {"through": [o.name for o in objs if o.cycles.is_caustics_caster],
                         "onto": [o.name for o in objs if o.cycles.is_caustics_receiver],
                         "lights": [o.name for o in objs if o.type == "LIGHT" and o.data.cycles.is_caustics_light]}}


OPS = {
    "optic_material": op_optic_material,
    "wet_surface": op_wet_surface,
    "caustics": op_caustics,
    "fog": op_fog,
    "water_surface": rebuilt(op_water_surface, "Water"),
    "fluids_info": op_fluids_info,
}
