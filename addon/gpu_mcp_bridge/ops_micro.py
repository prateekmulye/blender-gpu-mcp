"""Micro: worlds at microscope scale. Cells, tissue, dividing embryos, viruses,
DNA, crystals and their atoms, snowflakes, fibres and cloth, neurons and
vessels, reaction-diffusion skins, Brownian and flowing swarms, imaging looks.

Lengths ending in _um are micrometres. A scene keeps one scale, stored as
scene["micro_um_per_unit"], because Blender's floats and clip planes fail at
true size (1e-6 m). Everything is computed with numpy from a seed, so the same
arguments give the same result. No eval, no exec, no network.

Growable meshes carry attributes the "Micro Growth" node group reads: birth
(0 to 1, when a vertex appears), span (how long it takes to reach its place),
grow_from (where it comes out of) and birth_face (when a face appears).
"""

import itertools
import math

import bpy
import mathutils
import numpy as np

from .ops import OpError, _choice, _int, _name, _num, _obj, _scene, _vec, progress

UNIT_KEY, LOOK_KEY, FIELD_KEY = "micro_um_per_unit", "micro_look", "micro_field_um"
LOOKS = ("cinematic", "sem", "fluorescence", "brightfield", "darkfield")
FINISHES = ("solid", "membrane", "crystal")
MAX_VERTS = 4_000_000
MAX_COPIES = 3000
MAX_KEY_VALUES = 10_000_000
BOLTZMANN = 1.380649e-23


# ---------------------------------------------------------------- arguments

def _bool(args, key, default):
    v = args.get(key, default)
    if not isinstance(v, bool):
        raise OpError(f"{key} must be true or false")
    return v


def _color(args, key, default):
    return np.array(_vec(args, key, [float(x) for x in default], 0, 1))


def _unit():
    return float(_scene().get(UNIT_KEY, 10.0))


def _um(args, key, default, lo=1e-5, hi=1e6):
    """A length in micrometres, returned in scene units."""
    return _num(args, key, default, lo, hi) / _unit()


def _fresh(args):
    name = _name(args)
    if name in bpy.data.objects:
        raise OpError(f"an object named {name!r} already exists; delete it or pick another name")
    return name


def _mesh_obj(args, key):
    o = _obj(_name(args, key))
    if o.type != "MESH":
        raise OpError(f"{key} must be a mesh")
    return o


def _whole(args, key, n, default, lo, hi):
    v = args.get(key, default)
    if not isinstance(v, list) or len(v) != n or any(isinstance(x, bool) or not isinstance(x, int) or not lo <= x <= hi for x in v):
        raise OpError(f"{key} must be {n} whole numbers from {lo} to {hi}")
    return v


def _frames(args):
    a, b = _whole(args, "frames", 2, [_scene().frame_start, _scene().frame_end], 0, 1048574)
    if a >= b or b - a > 5000:
        raise OpError("frames must be [start, end], start before end, at most 5000 apart")
    return a, b


def _budget(n, what="vertices", cap=MAX_VERTS):
    if n > cap:
        raise OpError(f"this would make about {int(n):,} {what}; the limit is {cap:,}. Lower the count, size or detail")


# ---------------------------------------------------------------- mesh building

def _norm(a):
    return a / np.maximum(np.linalg.norm(a, axis=-1, keepdims=True), 1e-12)


_ICO = {}


def _ico(level):
    """Unit icosphere: vertices, outward triangles."""
    if 0 not in _ICO:
        p = (1 + math.sqrt(5)) / 2
        v = _norm(np.array([(-1, p, 0), (1, p, 0), (-1, -p, 0), (1, -p, 0), (0, -1, p), (0, 1, p), (0, -1, -p), (0, 1, -p),
                            (p, 0, -1), (p, 0, 1), (-p, 0, -1), (-p, 0, 1)], dtype=float))
        f = np.array([(0, 11, 5), (0, 5, 1), (0, 1, 7), (0, 7, 10), (0, 10, 11), (1, 5, 9), (5, 11, 4), (11, 10, 2), (10, 7, 6),
                      (7, 1, 8), (3, 9, 4), (3, 4, 2), (3, 2, 6), (3, 6, 8), (3, 8, 9), (4, 9, 5), (2, 4, 11), (6, 2, 10),
                      (8, 6, 7), (9, 8, 1)])
        _ICO[0] = (v, f)
    for k in range(max(_ICO) + 1, level + 1):
        v, f = _ICO[k - 1]
        e = np.sort(np.concatenate((f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]])), axis=1)
        uniq, inv = np.unique(e, axis=0, return_inverse=True)
        inv = inv.reshape(-1) + len(v)
        m = len(f)
        ab, bc, ca = inv[:m], inv[m:2 * m], inv[2 * m:]
        a, b, c = f.T
        _ICO[k] = (np.concatenate((v, _norm(v[uniq[:, 0]] + v[uniq[:, 1]]))),
                   np.concatenate([np.stack(t, 1) for t in ((a, ab, ca), (b, bc, ab), (c, ca, bc), (ab, bc, ca))]))
    return _ICO[level]


def _listed(faces):
    return [np.asarray(f) for f in (faces if isinstance(faces, list) else [faces]) if len(f)]


class Soup:
    """Collects shells into one mesh, with colour, finish and growth per part."""

    def __init__(self):
        self.co, self.loops, self.sizes, self.mat, self.tint, self.smooth = [], [], [], [], [], []
        self.birth, self.span, self.origin = [], [], []
        self.finishes, self.n = [], 0

    def add(self, co, faces, tint, finish="solid", smooth=True, birth=0.0, span=1.0, origin=None):
        """tint, birth, span and origin are one value, or one per vertex."""
        co = np.asarray(co, dtype=float)
        n = len(co)
        _budget(self.n + n)
        if finish not in self.finishes:
            self.finishes.append(finish)
        tint = np.clip(np.asarray(tint, dtype=np.float32), 0, 1)
        for f in _listed(faces):
            self.loops.append(f.ravel() + self.n)
            self.sizes.append(np.full(len(f), f.shape[1]))
            self.mat.append(np.full(len(f), self.finishes.index(finish)))
            self.smooth.append(np.full(len(f), smooth))
            self.tint.append(np.broadcast_to(tint, (f.size, 3)) if tint.ndim == 1 else tint[f.ravel()])
        self.co.append(co)
        self.birth.append(np.broadcast_to(np.asarray(birth, dtype=np.float32), n))
        self.span.append(np.broadcast_to(np.asarray(span, dtype=np.float32), n))
        self.origin.append(np.broadcast_to(co.mean(0) if origin is None else np.asarray(origin, dtype=float), (n, 3)))
        self.n += n

    def copies(self, co, faces, at, tint, rot=None, scale=None, birth=0.0, span=1.0, **kw):
        """The same small part at m places; rot, scale, tint, birth and span may differ per copy. Each grows from its place."""
        at = np.asarray(at, dtype=float).reshape(-1, 3)
        m, n = len(at), len(co)
        if m == 0:
            return
        _budget(self.n + m * n)
        p = np.broadcast_to(co, (m, n, 3))
        if scale is not None:
            p = p * np.asarray(scale, dtype=float).reshape(m, 1, -1)
        if rot is not None:
            p = np.einsum("mij,mnj->mni", rot, p)
        p = p + at[:, None]
        tint = np.asarray(tint, dtype=np.float32)
        if tint.ndim == 2:
            tint = np.repeat(tint, n, axis=0)
        f = [(x[None] + (np.arange(m) * n)[:, None, None]).reshape(-1, x.shape[1]) for x in _listed(faces)]
        self.add(p.reshape(-1, 3), f, tint, birth=np.repeat(np.broadcast_to(birth, m), n),
                 span=np.repeat(np.broadcast_to(span, m), n), origin=np.repeat(at, n, axis=0), **kw)

    def build(self, name, location=(0, 0, 0), growable=False, kind="", facts=None):
        me = _mesh(name, np.concatenate(self.co), np.concatenate(self.loops), np.concatenate(self.sizes), np.concatenate(self.smooth))
        me.polygons.foreach_set("material_index", np.concatenate(self.mat).astype(np.int32))
        _tint(me, np.concatenate(self.tint))
        if growable:
            _growth(me, np.concatenate(self.birth), np.concatenate(self.span), np.concatenate(self.origin))
        for f in self.finishes:
            me.materials.append(_material(f, _look()))
        return _object(name, me, location, kind, facts)


def _mesh(name, co, loops, sizes, smooth):
    me = bpy.data.meshes.new(name)
    me.vertices.add(len(co))
    me.vertices.foreach_set("co", np.asarray(co, dtype=np.float32).ravel())
    sizes = np.asarray(sizes, dtype=np.int32)
    me.loops.add(len(loops))
    me.loops.foreach_set("vertex_index", np.asarray(loops, dtype=np.int32))
    me.polygons.add(len(sizes))
    me.polygons.foreach_set("loop_start", np.concatenate(([0], np.cumsum(sizes)[:-1])).astype(np.int32))
    me.polygons.foreach_set("use_smooth", np.asarray(smooth, dtype=bool))
    me.update(calc_edges=True)
    return me


def _attr(me, name, kind, domain, values, field="value"):
    a = me.attributes.get(name)
    if a is not None:
        me.attributes.remove(a)
    me.attributes.new(name, kind, domain).data.foreach_set(field, np.asarray(values, dtype=np.float32).ravel())


def _tint(me, corner_rgb):
    """The plain colour as vertex colour "tint": every look starts from it, and it is what a GLB can carry."""
    rgba = np.ones((len(corner_rgb), 4), dtype=np.float32)
    rgba[:, :3] = corner_rgb
    _attr(me, "tint", "BYTE_COLOR", "CORNER", rgba, "color")
    me.color_attributes.active_color_name = "tint"
    me.color_attributes.render_color_index = me.color_attributes.find("tint")


def _loop_verts(me):
    out = np.empty(len(me.loops), dtype=np.int32)
    me.loops.foreach_get("vertex_index", out)
    return out


def _growth(me, birth, span, origin):
    birth = np.asarray(birth, dtype=np.float32)
    _attr(me, "birth", "FLOAT", "POINT", birth)
    _attr(me, "span", "FLOAT", "POINT", np.maximum(np.minimum(span, 1 - birth), 1e-5))
    _attr(me, "grow_from", "FLOAT_VECTOR", "POINT", origin, "vector")
    start = np.empty(len(me.polygons), dtype=np.int32)
    me.polygons.foreach_get("loop_start", start)
    # a face exists once its first vertex is born; the others are still inside grow_from
    _attr(me, "birth_face", "FLOAT", "FACE", np.minimum.reduceat(birth[_loop_verts(me)], start))


def _object(name, me, location, kind, facts=None):
    o = bpy.data.objects.new(name, me)
    o.location = location
    o["micro_kind"] = kind
    for k, v in (facts or {}).items():
        o[f"micro_{k}"] = v
    _scene().collection.objects.link(o)
    return o


def _coords(me):
    co = np.empty(len(me.vertices) * 3, dtype=np.float32)
    me.vertices.foreach_get("co", co)
    return co.reshape(-1, 3).astype(float)


def _dims(me):
    co = _coords(me)
    return np.ptp(co, axis=0) if len(co) else np.zeros(3)


def _reply(o, **more):
    me = o.data
    return {"name": o.name, **_size(_dims(me) * _unit()), "vertices": len(me.vertices), "faces": len(me.polygons), "scale": _scale(), **more}


def _size(um):
    """Width, depth and height in the unit that suits them: the server rounds numbers in replies to four decimals."""
    small = max(um) < 1
    return {"size_nm" if small else "size_um": [round(float(x) * (1000 if small else 1), 4) for x in um]}


def _scale():
    return f"1 scene unit = {_length_text(_unit())}"


def _noise(p, freq, seed, octaves=3):
    """Fractal noise at each point, about -1 to 1."""
    off = mathutils.Vector((seed * 7.31 % 97, seed * 3.17 % 89, seed * 5.71 % 83))
    f = mathutils.noise.fractal
    return np.array([f(mathutils.Vector(q) * freq + off, 0.8, 2.0, octaves) for q in np.asarray(p, dtype=float)])


def _carry(t):
    """Side vectors along m paths of unit tangents (m, n, 3), carried without twist."""
    ref = np.where(np.abs(t[:, 0, 2:3]) < 0.9, [[0, 0, 1.0]], [[1.0, 0, 0]])
    u = np.empty_like(t)
    u[:, 0] = _norm(np.cross(t[:, 0], ref))
    for i in range(1, t.shape[1]):
        u[:, i] = _norm(u[:, i - 1] - (u[:, i - 1] * t[:, i]).sum(1, keepdims=True) * t[:, i])
    return u, np.cross(t, u)


def _tangents(p):
    t = np.empty_like(p)
    t[:, 1:-1] = p[:, 2:] - p[:, :-2]
    t[:, 0], t[:, -1] = p[:, 1] - p[:, 0], p[:, -1] - p[:, -2]
    return _norm(t)


def _rings(m, sides):
    """Faces of a tube of m rings: side quads, then a fan at each end. The two end points follow the rings."""
    k = np.arange(sides)
    b, c = np.arange(m - 1)[:, None] * sides + k, np.arange(m - 1)[:, None] * sides + (k + 1) % sides
    quad = np.stack((b, c, c + sides, b + sides), -1).reshape(-1, 4)
    tip, top = m * sides, (m - 1) * sides
    fan = np.concatenate((np.stack((np.full(sides, tip), (k + 1) % sides, k), -1),
                          np.stack((np.full(sides, tip + 1), top + k, top + (k + 1) % sides), -1)))
    return [quad, fan]


def _tubes(paths, radii, sides):
    """Closed tubes along m paths of n points. Returns vertices, faces, the ring of every vertex and where it grows from."""
    p = np.asarray(paths, dtype=float)
    if p.ndim == 2:
        p = p[None]
    m, n, _ = p.shape
    r = np.broadcast_to(np.asarray(radii, dtype=float), (m, n))
    t = _tangents(p)
    u, w = _carry(t)
    a = np.arange(sides) * math.tau / sides
    ring = p[:, :, None] + r[:, :, None, None] * (u[:, :, None] * np.cos(a)[:, None] + w[:, :, None] * np.sin(a)[:, None])
    ends = np.stack((p[:, 0] - t[:, 0] * r[:, :1] * 0.6, p[:, -1] + t[:, -1] * r[:, -1:] * 0.6), 1)
    co = np.concatenate((ring.reshape(m, n * sides, 3), ends), 1)
    shift = (np.arange(m) * (n * sides + 2))[:, None, None]
    faces = [(f[None] + shift).reshape(-1, f.shape[1]) for f in _rings(n, sides)]
    ring_of = np.concatenate((np.repeat(np.arange(n), sides), [0, n - 1]))
    prev = np.concatenate((p[:, :1], p[:, :-1]), 1)
    return co.reshape(-1, 3), faces, np.tile(ring_of, m), prev[:, ring_of].reshape(-1, 3)


def _revolve(r, z, seg):
    """Closed surface from a profile whose first and last radius are 0, bottom to top."""
    r, z = np.asarray(r, dtype=float)[1:-1], np.asarray(z, dtype=float)
    a = np.arange(seg) * math.tau / seg
    co = np.stack((r[:, None] * np.cos(a), r[:, None] * np.sin(a), np.repeat(z[1:-1, None], seg, 1)), -1).reshape(-1, 3)
    return np.concatenate((co, [[0, 0, z[0]], [0, 0, z[-1]]])), _rings(len(r), seg)


def _capsule(length, radius, seg=12, rings=5):
    """Rod along Z, length including both round ends."""
    half = max(length / 2 - radius, 0)
    a = np.linspace(0, math.pi / 2, rings + 1)
    r = np.concatenate((np.sin(a), np.cos(a))) * radius
    z = np.concatenate((-half - np.cos(a) * radius, half + np.sin(a) * radius))
    if half == 0:  # the two equators coincide
        r, z = np.delete(r, rings), np.delete(z, rings)
    r[0] = r[-1] = 0
    return _revolve(r, z, seg)


def _basis(z, roll=None):
    """Rotation matrices whose third column is z (m, 3), with an optional turn about it."""
    z = _norm(np.asarray(z, dtype=float).reshape(-1, 3))
    ref = np.where(np.abs(z[:, 2:3]) < 0.9, [[0, 0, 1.0]], [[1.0, 0, 0]])
    x = _norm(np.cross(ref, z))
    y = np.cross(z, x)
    if roll is not None:
        c, s = np.cos(roll)[:, None], np.sin(roll)[:, None]
        x, y = x * c + y * s, y * c - x * s
    return np.stack((x, y, z), -1)


def _directions(n, rng):
    return _norm(rng.normal(size=(n, 3)))


def _golden(n):
    """n nearly even directions."""
    i = np.arange(n) + 0.5
    z = 1 - 2 * i / n
    a = i * math.pi * (3 - math.sqrt(5))
    s = np.sqrt(1 - z * z)
    return np.stack((np.cos(a) * s, np.sin(a) * s, z), -1)


def _volume(co, faces):
    """Volume inside closed, outward-facing shells."""
    total = 0.0
    for f in _listed(faces):
        for i in range(1, f.shape[1] - 1):
            total += np.einsum("ij,ij->i", co[f[:, 0]], np.cross(co[f[:, i]], co[f[:, i + 1]])).sum() / 6
    return float(total)


# ---------------------------------------------------------------- looks

def _look():
    v = _scene().get(LOOK_KEY, "cinematic")
    return v if v in LOOKS else "cinematic"


def _tree(idb):
    if idb.node_tree is None:
        idb.use_nodes = True
    return idb.node_tree


def _material(finish, look):
    name = f"Micro {finish} {look}"
    mat = bpy.data.materials.get(name)
    if mat is not None:
        return mat
    mat = bpy.data.materials.new(name)
    nt = _tree(mat)
    nt.nodes.clear()
    ln = nt.links.new

    def node(kind, *order, **named):
        n = nt.nodes.new(kind)
        for s, v in [(n.inputs[i], v) for i, v in enumerate(order)] + [(n.inputs[k.replace("_", " ")], v) for k, v in named.items()]:
            if isinstance(v, bpy.types.NodeSocket):
                ln(v, s)
            else:
                s.default_value = v
        return n

    def calc(op, *v):
        n = node("ShaderNodeMath", *v)
        n.operation = op
        return n.outputs[0]

    def blend(factor, a, b):
        n = nt.nodes.new("ShaderNodeMix")
        n.data_type = "RGBA"
        for s, v in zip([n.inputs[0]] + [i for i in n.inputs if i.type == "RGBA"], (factor, a, b)):
            if isinstance(v, bpy.types.NodeSocket):
                ln(v, s)
            else:
                s.default_value = v
        return next(x for x in n.outputs if x.type == "RGBA")

    at = nt.nodes.new("ShaderNodeAttribute")
    at.attribute_name = "tint"
    tint = at.outputs["Color"]
    edge = node("ShaderNodeLayerWeight", 0.5).outputs["Facing"]  # 0 facing the camera, 1 at the silhouette

    def rim(low, high, power):
        return calc("MULTIPLY_ADD", calc("POWER", edge, power), high - low, low)

    if look in ("cinematic", "sem"):
        grain = node("ShaderNodeTexNoise", Vector=nt.nodes.new("ShaderNodeTexCoord").outputs["Object"], Scale=9.0, Detail=6.0)
        depth = {"solid": 0.18, "membrane": 0.1, "crystal": 0.0}[finish] * (1.5 if look == "sem" else 1)
        bump = node("ShaderNodeBump", Strength=depth, Distance=0.05, Height=grain.outputs[0]).outputs[0]
    if look == "sem":
        # Secondary electrons escape most at grazing edges: bright rims, no colour, nothing is see-through.
        grey = calc("MULTIPLY_ADD", node("ShaderNodeRGBToBW", tint).outputs[0], 0.35, 0.22)
        level = node("ShaderNodeCombineColor", grey, grey, grey).outputs[0]
        surface = node("ShaderNodeBsdfPrincipled", Base_Color=level, Roughness=0.75, Specular_IOR_Level=0.1, Normal=bump,
                       Emission_Color=(1, 1, 1, 1), Emission_Strength=rim(0.015, 0.75, 3.0)).outputs[0]
    elif look == "cinematic" and finish == "crystal":
        surface = node("ShaderNodeBsdfPrincipled", Base_Color=tint, Roughness=0.04, IOR=1.54, Transmission_Weight=0.75,
                       Emission_Color=tint, Emission_Strength=rim(0.06, 0.4, 2.0)).outputs[0]
    elif look == "cinematic":
        sh = node("ShaderNodeBsdfPrincipled", Base_Color=tint, Normal=bump, Roughness=0.38 if finish == "solid" else 0.22,
                  Subsurface_Weight=0.25, Subsurface_Radius=(0.3, 0.14, 0.1), Coat_Weight=0.35, Coat_Roughness=0.15,
                  Emission_Color=tint, Emission_Strength=rim(0.0, 0.5 if finish == "solid" else 0.7, 3.0))
        if finish == "membrane":
            ln(rim(0.16, 0.95, 1.6), sh.inputs["Alpha"])
        surface = sh.outputs[0]
    elif look == "brightfield":
        # Light passes through and is absorbed: overlapping parts multiply, as in a real slide.
        density = {"solid": (0.62, 0.95), "membrane": (0.16, 0.75), "crystal": (0.12, 0.6)}[finish]
        surface = node("ShaderNodeBsdfTransparent", blend(rim(*density, 2.0), (1, 1, 1, 1), tint)).outputs[0]
    else:
        gain, power, colour = {"solid": (0.22, 1.3), "membrane": (0.03, 1.1), "crystal": (0.05, 1.2)}[finish], 2.0, tint
        if look == "darkfield":  # scattered light keeps little of the stain's colour
            colour, gain, power = blend(0.6, tint, (0.75, 0.88, 1, 1)), (gain[0] * 0.15, gain[1] * 1.3), 3.5
        surface = node("ShaderNodeEmission", colour, rim(*gain, power)).outputs[0]
        if finish != "solid":
            # each layer dims what lies behind it, so a thick block fades with depth instead of burning out
            behind = node("ShaderNodeBsdfTransparent", blend(rim(0.12, 0.6, power), (1, 1, 1, 1), (0, 0, 0, 1))).outputs[0]
            surface = node("ShaderNodeAddShader", surface, behind).outputs[0]
    ln(surface, nt.nodes.new("ShaderNodeOutputMaterial").inputs["Surface"])
    return mat


def _apply_look(look):
    """Swap every micro material in the file for the same finish in another look."""
    n = 0
    for me in bpy.data.meshes:
        for i, m in enumerate(me.materials):
            bits = m.name.split(" ") if m else []
            if len(bits) == 3 and bits[0] == "Micro" and bits[1] in FINISHES and bits[2] in LOOKS:
                me.materials[i] = _material(bits[1], look)
                n += 1
    _scene()[LOOK_KEY] = look
    return n


# ---------------------------------------------------------------- stage

STAGE = ("Micro Camera", "Micro Key", "Micro Rim", "Micro Fill", "Micro Scale Bar", "Micro Scale Text")
BACKDROP = {"cinematic": (0.012, 0.02, 0.035), "sem": (0.012,) * 3, "fluorescence": (0.0,) * 3, "brightfield": (0.86, 0.88, 0.85), "darkfield": (0.0,) * 3}


def _micro_objects():
    return [o for o in _scene().objects if "micro_kind" in o]


def _nice(x):
    """The largest 1, 2 or 5 times a power of ten that is not above x."""
    p = 10.0 ** math.floor(math.log10(x) + 1e-9)
    return max(k * p for k in (1, 2, 5) if k * p <= x * (1 + 1e-9))


def _length_text(um):
    for unit, size in (("mm", 1000.0), ("µm", 1.0), ("nm", 0.001)):
        if um >= size * (1 - 1e-9):
            return f"{um / size:g} {unit}"
    return f"{um / 0.0001:g} Å"


def _drop(name):
    o = bpy.data.objects.get(name)
    if o is not None:
        data = o.data
        bpy.data.objects.remove(o)
        if data is not None and data.users == 0:
            bpy.data.batch_remove([data])


def _light(name, at, target, size, energy, colour):
    la = bpy.data.lights.new(name, "AREA")
    la.size, la.energy, la.color = size, energy, colour
    o = bpy.data.objects.new(name, la)
    o.location = at
    o.rotation_euler = (target - at).to_track_quat("-Z", "Y").to_euler()
    _scene().collection.objects.link(o)


def _ink(dark):
    name = f"Micro Ink {'dark' if dark else 'light'}"
    m = bpy.data.materials.get(name)
    if m is None:
        m = bpy.data.materials.new(name)
        nt = _tree(m)
        nt.nodes.clear()
        em = nt.nodes.new("ShaderNodeEmission")
        em.inputs["Color"].default_value = (0.01, 0.01, 0.01, 1) if dark else (1, 1, 1, 1)
        nt.links.new(em.outputs[0], nt.nodes.new("ShaderNodeOutputMaterial").inputs["Surface"])
    return m


def _background(colour):
    """Give the scene its own world; one the user built keeps its nodes."""
    sc = _scene()
    world = bpy.data.worlds.get("Micro World") or bpy.data.worlds.new("Micro World")
    sc.world = world
    nt = _tree(world)
    nt.nodes.clear()
    bg = nt.nodes.new("ShaderNodeBackground")
    bg.inputs["Color"].default_value = (*colour, 1)
    nt.links.new(bg.outputs[0], nt.nodes.new("ShaderNodeOutputWorld").inputs[0])


def op_micro_stage(args):
    sc = _scene()
    field = _num(args, "field_um", sc.get(FIELD_KEY, 100.0), 1e-4, 1e5)
    here = _micro_objects()
    unit = _num(args, "um_per_unit", _unit() if UNIT_KEY in sc or here else field / 10, 1e-6, 1e5)
    if here and abs(unit - _unit()) > 1e-9 * unit:
        raise OpError(f"{len(here)} objects were already built at {_unit():g} µm per unit; set the scale before building, or leave um_per_unit out")
    w = field / unit
    if not 0.05 <= w <= 2000:
        raise OpError(f"field_um {field:g} is {w:g} scene units wide at {unit:g} µm per unit; keep it between 0.05 and 2000 units"
                      + (" (start a new scene for another scale)" if here else " (set um_per_unit)"))
    look = _choice(args, "look", _look(), LOOKS)
    target = mathutils.Vector(_vec(args, "target", [0, 0, 0]))
    elev = math.radians(_num(args, "elevation_deg", 35, -90, 90))
    azim = math.radians(_num(args, "azimuth_deg", -60, -360, 360))
    lens = _num(args, "lens_mm", 70, 10, 400)
    depth = _num(args, "focus_depth_um", 0, 0, 1e6)
    bar = _bool(args, "scale_bar", True)
    for n in STAGE:
        _drop(n)
    sc[UNIT_KEY], sc[FIELD_KEY] = unit, field
    swapped = _apply_look(look)

    cam = bpy.data.cameras.new("Micro Camera")
    cam.lens, cam.sensor_fit = lens, "HORIZONTAL"
    dist = w * lens / cam.sensor_width
    cam.clip_start, cam.clip_end = dist / 500, dist * 200
    co = bpy.data.objects.new("Micro Camera", cam)
    away = mathutils.Vector((math.cos(elev) * math.cos(azim), math.cos(elev) * math.sin(azim), math.sin(elev)))
    co.location = target + away * dist
    co.rotation_euler = (math.pi / 2 - elev, 0, azim + math.pi / 2)
    sc.collection.objects.link(co)
    sc.camera = co
    if depth > 0:
        # At the near and far edge of the wanted depth, the blur disc is 1/400 of the field wide.
        half = depth / unit / 2
        aperture = w / 400 * (dist + half) / half
        cam.dof.use_dof = True
        cam.dof.focus_distance = dist
        cam.dof.aperture_fstop = max(1e-5, lens / 1000 / aperture)
    bpy.context.view_layer.update()

    _background(BACKDROP[look])
    sc.view_settings.view_transform = "AgX" if look == "cinematic" else "Standard"
    if hasattr(sc, "cycles"):
        sc.cycles.transparent_max_bounces = max(64, sc.cycles.transparent_max_bounces)
    if look in ("cinematic", "sem"):
        right, up, back = (co.matrix_world.to_3x3().col[i].normalized() for i in range(3))
        e, white = 12 * w * w, look == "sem"
        for n, at, size, power, colour in (("Micro Key", right * -1.0 + up * 1.1 + back * 0.8, 0.8, 1.6, (1, 0.93, 0.84)),
                                           ("Micro Rim", right * 1.1 + up * 0.5 - back * 1.1, 0.6, 0.7 if white else 2.6, (0.45, 0.72, 1)),
                                           ("Micro Fill", right * 1.2 - up * 0.6 + back * 0.9, 1.2, 0.35, (0.65, 0.75, 1))):
            _light(n, target + at * w, target, size * w, e * power, (1, 1, 1) if white else colour)
    out = {"field": _length_text(field), "scale": _scale(), "look": look, "camera": co.name, "distance": dist, "materials_switched": swapped}
    if bar:
        um = _nice(field / 5)
        near = 1.0 if depth > 0 else 0.3  # close to the lens nothing covers it; with blur on it must sit in focus
        k = near * w
        length = um / field * k
        rd = sc.render
        aspect = rd.resolution_y * rd.pixel_aspect_y / (rd.resolution_x * rd.pixel_aspect_x)
        x1, y0, thick = k * 0.46, k * (0.045 - aspect * 0.5), k * 0.006
        me = bpy.data.meshes.new("Micro Scale Bar")
        me.from_pydata([(x1 - length, y0, 0), (x1, y0, 0), (x1, y0 + thick, 0), (x1 - length, y0 + thick, 0)], [], [(0, 1, 2, 3)])
        cu = bpy.data.curves.new("Micro Scale Text", "FONT")
        cu.body, cu.size, cu.align_x = _length_text(um), k * 0.032, "CENTER"
        for n, data, at in (("Micro Scale Bar", me, (0, 0)), ("Micro Scale Text", cu, (x1 - length / 2, y0 + thick * 2.6))):
            data.materials.append(_ink(look == "brightfield"))
            o = bpy.data.objects.new(n, data)
            o.parent = co
            o.location = (*at, -dist * near)
            for flag in ("shadow", "diffuse", "glossy", "transmission", "volume_scatter"):
                setattr(o, f"visible_{flag}", False)
            sc.collection.objects.link(o)
        out["scale_bar"] = cu.body
    bpy.context.view_layer.update()
    return out


# ---------------------------------------------------------------- cells

CELLS = {  # usual size in µm, colour
    "red_blood": (7.82, (0.62, 0.035, 0.03)), "white_blood": (12.0, (0.72, 0.68, 0.78)), "animal": (20.0, (0.32, 0.62, 0.8)),
    "plant": (45.0, (0.35, 0.62, 0.2)), "bacterium": (2.5, (0.2, 0.55, 0.38)), "diatom": (40.0, (0.75, 0.62, 0.35)),
}


def _red_blood(d, seg=64, rings=40):
    """Evans and Fung's measured resting shape, scaled from its 7.82 µm diameter."""
    rho = np.sin(np.linspace(0, math.pi / 2, rings))  # dense at the rim
    h = 0.5 * np.sqrt(np.maximum(1 - rho ** 2, 0)) * (0.81 + 7.83 * rho ** 2 - 4.39 * rho ** 4) / 7.82 * d
    r = rho * d / 2
    return _revolve(np.concatenate((r, r[-2::-1])), np.concatenate((-h, h[-2::-1])), seg)


def _pack(n, radii, inside, rng, taken, tries=400):
    """Random places for balls that overlap neither each other nor the taken (centre, radius) balls. May return fewer."""
    c, r, out = [np.asarray(t[0], dtype=float) for t in taken], [t[1] for t in taken], []
    for i in range(n):
        for _ in range(tries):
            p = inside(rng, radii[i])
            if not c or (np.linalg.norm(np.array(c) - p, axis=1) > np.array(r) + radii[i]).all():
                c.append(p)
                r.append(radii[i])
                out.append(p)
                break
    return np.array(out).reshape(-1, 3)


def _open_wedge(co, faces):
    """Drop the faces in the quarter towards the default camera so the inside shows."""
    out = []
    for f in _listed(faces):
        c = co[f].mean(1)
        out.append(f[~((c[:, 0] > 0) & (c[:, 1] < 0))])
    return out


def _sheet(v, f, keep, radius, t):
    """A thin closed shell over part of a sphere: radius per vertex, half thickness t."""
    ff = f[keep[f].all(1)]
    used, inv = np.unique(ff, return_inverse=True)
    inv = inv.reshape(-1, 3)
    k = len(used)
    e = np.concatenate((inv[:, [0, 1]], inv[:, [1, 2]], inv[:, [2, 0]]))
    rim = e[~np.isin(e[:, 1] * k + e[:, 0], e[:, 0] * k + e[:, 1])]
    wall = np.stack((rim[:, 1], rim[:, 0], rim[:, 0] + k, rim[:, 1] + k), 1)
    co = np.concatenate((v[used] * (radius[used, None] + t), v[used] * (radius[used, None] - t)))
    return co, [np.concatenate((inv, inv[:, ::-1] + k)), wall]


def _organelles(s, R, rng, cutaway, box=None, nucleus=True):
    """Nucleus, mitochondria or chloroplasts, Golgi, reticulum and vesicles, packed without touching.
    box: half sizes of a plant cell; without it the cell is a ball of radius R. Without a nucleus its place stays empty."""
    plant = box is not None
    v, f = _ico(4)
    nuc_r = R * (0.27 if plant else 0.38)
    nuc = np.array([-0.45, 0.45, 0.0]) * R if plant else np.array([-0.18, 0.18, 0.0]) * R
    shell = v * nuc_r * (1 + 0.02 * np.clip(_noise(v, 2.2, 5), -1, 1)[:, None])
    if nucleus:
        s.add(shell + nuc, _open_wedge(shell, f) if cutaway else f, (0.36, 0.2, 0.62), finish="membrane")
        s.add(_ico(3)[0] * nuc_r * 0.38 + nuc, _ico(3)[1], (0.7, 0.25, 0.45))
    taken = [(nuc, nuc_r * (1.03 if plant else 1.42))]
    counts = {"nucleus": 1, "nucleolus": 1} if nucleus else {}

    def inside(g, r):
        if plant:
            return (g.random(3) * 2 - 1) * (box - r)
        return _directions(1, g)[0] * (R * 0.95 - r) * g.random() ** (1 / 3)

    if plant:  # one big clear vacuole pushes everything to the wall
        half, mid = box * np.array([0.6, 0.6, 0.72]), box * np.array([0.25, -0.25, 0])
        s.add(v * half + mid, f, (0.55, 0.75, 0.85), finish="membrane")
        taken += [(mid + np.array([0, 0, z]) * half[2], float(half[0]) * 1.05 * math.sqrt(1 - z * z)) for z in np.linspace(-0.9, 0.9, 9)]
        counts["vacuole"] = 1
    else:  # reticulum: folded sheets hugging the nucleus
        for i in range(3):
            fold = 1 + 0.03 * np.sin(v[:, 2] * 14 + i * 2) + 0.03 * np.sin(v[:, 1] * 11)
            s.add(*_sheet(v, f, v[:, 0] < 0.15 + 0.1 * i, nuc_r * (1.12 + 0.09 * i) * fold, nuc_r * 0.012) , (0.25, 0.45, 0.8))
            s.co[-1] = s.co[-1] + nuc
        counts["reticulum_sheets"] = 3
    # Golgi: a stack of bent discs
    g_r = R * 0.2
    gc = _pack(1, [g_r], inside, rng, taken, 3000)
    if len(gc):
        taken.append((gc[0], g_r))
        rot = _basis(_directions(1, rng))[0]
        for i in range(5):
            w = g_r * (0.8 - 0.08 * abs(i - 2))
            disc = _ico(3)[0] * np.array([w, w * 0.6, g_r * 0.05])
            disc[:, 2] += (i - 2) * g_r * 0.17 - 0.25 * disc[:, 0] ** 2 / g_r + 0.08 * g_r
            s.add(disc @ rot.T + gc[0], _ico(3)[1], (0.9, 0.7, 0.2))
        counts["golgi"] = 1
    m_len = R * (0.26 if plant else 0.3)
    n = 26 if plant else 22
    at = _pack(n, np.full(n, m_len / 2), inside, rng, taken)
    taken += [(p, m_len / 2) for p in at]
    cap, cf = _capsule(m_len * 0.96, m_len * (0.3 if plant else 0.18), 14, 6 if plant else 4)
    if not plant:  # folds of the inner membrane show as rings
        cap, cf = _revolve(*_ridged_rod(m_len * 0.96, m_len * 0.18), 14)
    s.copies(cap, cf, at, (0.12, 0.5, 0.1) if plant else (0.85, 0.32, 0.12), rot=_basis(_directions(len(at), rng)))
    counts["chloroplasts" if plant else "mitochondria"] = len(at)
    rad = np.sort(R * rng.uniform(0.02, 0.055, 60))[::-1]
    at = _pack(60, rad, inside, rng, taken)
    k = len(at)
    s.copies(*_ico(2), at, np.array([(0.8, 0.8, 0.45), (0.45, 0.8, 0.7), (0.8, 0.5, 0.7)])[rng.integers(0, 3, k)], scale=np.full(k, rad[-1]) if k < 60 else rad)
    counts["vesicles"] = k
    return counts


def _ridged_rod(length, r, n=41):
    z = np.linspace(-length / 2, length / 2, n)
    end = np.maximum(np.abs(z) - (length / 2 - r), 0)
    p = np.sqrt(np.maximum(r * r - end ** 2, 0)) * (1 - 0.08 * (1 + np.cos(z / length * math.tau * 6)) / 2)
    p[0] = p[-1] = 0
    return p, z


def _diatom(R, tint):
    """A glass pillbox: each face carries a hexagonal net of pores inside a ribbed rim."""
    rings, seg, cell = 150, 360, 0.055
    A, P = np.meshgrid(np.arange(seg) * math.tau / seg, np.linspace(0, 1, rings))
    x, y = P * np.cos(A), P * np.sin(A)
    hx = cell / math.sqrt(3)
    q, r = (x * math.sqrt(3) / 3 - y / 3) / hx, (2 / 3 * y) / hx
    c = np.stack((q, -q - r, r), -1)  # cube coordinates of the nearest pore
    n = np.round(c)
    worst = np.abs(n - c).argmax(-1)
    total = n.sum(-1)
    n = np.where(np.arange(3) == worst[..., None], n - total[..., None], n)
    cx, cy = hx * math.sqrt(3) * (n[..., 0] + n[..., 2] / 2), hx * 1.5 * n[..., 2]
    open_ = (np.hypot(cx, cy) < 0.87) & (np.hypot(cx, cy) > 0.05)
    pore = np.clip((0.40 - np.hypot(x - cx, y - cy) / cell) / 0.12, 0, 1) * open_
    rib = np.clip((P - 0.9) / 0.03, 0, 1) * (0.5 + 0.5 * np.cos(A * 90))
    top = R * (0.16 + 0.05 * np.cos(P * math.pi) - 0.05 * pore + 0.012 * rib)
    up = np.stack((x * R, y * R, top), -1)[1:]
    co = np.concatenate(((up * [1, 1, -1]).reshape(-1, 3), up[::-1].reshape(-1, 3), [[0, 0, -top[0, 0]], [0, 0, top[0, 0]]]))
    shade = np.concatenate((pore[1:].ravel(), pore[1:][::-1].ravel(), [0, 0]))
    centres = np.unique(np.stack((n[open_][:, 0], n[open_][:, 2]), 1).astype(int), axis=0)
    return co, _rings(2 * (rings - 1), seg), tint * (1 - 0.65 * shade[:, None]), len(centres)


def op_cell_new(args):
    name = _fresh(args)
    kind = _choice(args, "kind", "animal", tuple(CELLS))
    d = _um(args, "size_um", CELLS[kind][0])
    loc = _vec(args, "location", [0, 0, 0])
    seed = _int(args, "seed", 0, 0, 2**31 - 1)
    tint = _color(args, "color", CELLS[kind][1])
    cut = _bool(args, "cutaway", False)
    if cut and kind not in ("animal", "plant"):
        raise OpError("cutaway only works on animal and plant cells, which have an inside")
    core = _bool(args, "nucleus", True)
    if not core and kind not in ("animal", "plant"):
        raise OpError("nucleus only applies to animal and plant cells; the other kinds are made without one")
    rng = np.random.default_rng(seed)
    s, facts, R = Soup(), {}, d / 2
    if kind == "red_blood":
        body = _red_blood(d)
        s.add(*body, tint)
    elif kind == "white_blood":  # ruffles are ridges of the noise
        v, f = _ico(6)
        ridge = np.clip(1 - np.abs(_noise(v, 3.2, seed)) * 2.2, 0, 1) ** 3
        co = v * (0.84 + 0.13 * ridge + 0.02 * _noise(v, 14, seed + 1, 2))[:, None]
        body = (co / np.ptp(co, axis=0).max() * d, f)
        s.add(*body, tint)
    elif kind == "animal":
        v, f = _ico(5)
        body = (v * (R * (0.98 + 0.02 * np.clip(_noise(v, 1.6, seed), -1, 1)))[:, None], f)
        s.add(body[0], _open_wedge(*body) if cut else f, tint, finish="membrane")
        facts = _organelles(s, R * 0.95, rng, cut, nucleus=core)
    elif kind == "plant":
        v, f = _ico(5)
        half = np.array([0.36, 0.36, 0.5]) * d
        p = v / (np.abs(v) ** 6).sum(1, keepdims=True) ** (1 / 6)  # rounded box
        body = (p * half, f)
        for k, c in ((1.0, tint), (0.94, tint * 0.6 + 0.3)):  # wall, then membrane
            s.add(p * half * k, _open_wedge(p, f) if cut else f, c, finish="membrane")
        facts = _organelles(s, float(half[0]) * 0.9, rng, cut, box=half * 0.76, nucleus=core)
    elif kind == "bacterium":
        r = d * 0.2
        co, f = _capsule(d, r, 40, 14)
        body = (co * (1 + 0.02 * np.clip(_noise(co / r, 2.5, seed), -1, 1)[:, None]), f)
        s.add(*body, tint)
        k = 90  # pili stand on the wall
        a = rng.uniform(0, math.tau, k)
        out = np.stack((np.cos(a), np.sin(a), np.zeros(k)), 1)
        root = out * r * 0.95 + np.outer(rng.uniform(-d / 2 + r, d / 2 - r, k), [0, 0, 1])
        t = np.linspace(0, 1, 6)[None, :, None]
        co, f, _, _ = _tubes(root[:, None] + out[:, None] * t * r * 0.9 + (_directions(k, rng) * r * 0.35)[:, None] * t ** 2, r * 0.022, 5)
        s.add(co, f, tint * 0.7 + 0.2)
        t = np.linspace(0, 1, 90)
        for i in range(4):  # flagella: left-handed helices from one pole
            ph = i * math.tau / 4
            amp = r * 0.5 * np.clip(t * 6, 0, 1)
            lean = np.array([math.cos(ph), math.sin(ph), 0]) * r
            path = np.stack((amp * np.cos(ph + t * 26), amp * np.sin(ph + t * 26), -d / 2 + r * 0.3 - t * d * 1.5), 1) + lean * (0.35 + 0.9 * t[:, None])
            co, f, _, _ = _tubes(path, r * 0.045, 6)
            s.add(co, f, tint * 0.6 + 0.35)
        facts = {"flagella": 4, "pili": k}
    else:
        co, f, col, pores = _diatom(R, tint)
        body = (co, f)
        s.add(co, f, col)
        facts = {"pores_per_face": pores}
    o = s.build(name, loc, kind=kind)
    return _reply(o, kind=kind, parts=facts, body_volume_um3=float(f"{_volume(*body) * _unit() ** 3:.6g}"))


# ---------------------------------------------------------------- tissue

def _nearest(p, k):
    """Indices of the k nearest other points, for every point."""
    out = np.empty((len(p), k), dtype=np.int64)
    for a in range(0, len(p), 512):
        d = ((p[a:a + 512, None] - p[None]) ** 2).sum(-1)
        d[np.arange(len(d)), np.arange(a, a + len(d))] = np.inf
        out[a:a + 512] = np.argpartition(d, k - 1, axis=1)[:, :k]
    return out


def _cell_radius(seeds, dirs, half, ball, gap, power, k):
    """How far each cell reaches along each direction: a soft minimum over the walls it
    shares with its neighbours. It never passes a wall, and is rounder for a lower power (0: sharp)."""
    n = len(seeds)
    k = min(k, n - 1)
    near = _nearest(seeds, k)
    out = np.empty((n, len(dirs)))
    for i in range(n):
        dv = seeds[near[i]] - seeds[i]
        ln = np.linalg.norm(dv, axis=1)
        inv = [np.maximum(dirs @ (dv / ln[:, None]).T, 0) / np.maximum(ln / 2 - gap / 2, ln * 0.02)]
        if ball is not None:
            b = dirs @ seeds[i]
            inv.append((1 / np.maximum(-b + np.sqrt(np.maximum(b * b + ball ** 2 - seeds[i] @ seeds[i], 0)), 1e-9))[:, None])
        else:
            for ax in range(3):
                for sign in (1, -1):
                    inv.append(np.maximum(sign * dirs[:, ax:ax + 1], 0) / max(half[ax] - sign * seeds[i, ax], 1e-9))
        q = np.concatenate(inv, 1)
        top = q.max(1)
        out[i] = 1 / top
        if power:
            out[i] /= ((q / top[:, None]) ** power).sum(1) ** (1 / power)
    return out


def op_tissue_new(args):
    name = _fresh(args)
    shape = _choice(args, "shape", "sheet", ("sheet", "block", "ball"))
    count = _int(args, "count", 200, 2, 3000)
    cell = _um(args, "cell_um", 15)
    gap = _num(args, "gap_um", 0.3, 0, 1e5) / _unit()
    rnd = _num(args, "roundness", 0.4, 0, 1)
    stretch = np.array(_vec(args, "stretch", [1, 1, 1], 0.2, 8))
    nuclei = _bool(args, "nuclei", True)
    detail = _int(args, "detail", 3, 2, 5)
    seed = _int(args, "seed", 0, 0, 2**31 - 1)
    tint = _color(args, "color", (0.85, 0.42, 0.5))
    nuc_tint = _color(args, "nucleus_color", (0.25, 0.12, 0.5))
    loc = _vec(args, "location", [0, 0, 0])
    if not nuclei and "nucleus_color" in args:
        raise OpError("nucleus_color needs nuclei")
    if gap > cell * 0.4:
        raise OpError("gap_um must be at most 0.4 of cell_um")
    v, f = _ico(detail)
    n = len(v)
    _budget(count * (n + (162 if nuclei else 0)))
    rng = np.random.default_rng(seed)
    # count cells of volume cell^3 fill the shape exactly; stretch is applied to the finished packing
    ball = None
    if shape == "ball":
        ball = (count * 3 / (4 * math.pi)) ** (1 / 3) * cell
        half = np.full(3, ball)
        seeds = _directions(count, rng) * ball * 0.98 * rng.random((count, 1)) ** (1 / 3)
    else:
        half = np.full(3, count ** (1 / 3) * cell / 2)
        if shape == "sheet":
            half = np.array([math.sqrt(count) * cell / 2] * 2 + [cell / 2])
        seeds = (rng.random((count, 3)) * 2 - 1) * half
        if shape == "sheet":
            seeds[:, 2] *= 0.1
    coarse = _ico(2)[0]
    for i in range(14):  # Lloyd: move every seed to the middle of its cell
        r = _cell_radius(seeds, coarse, half, ball, 0.0, 0, 32)
        seeds = seeds + 0.75 * ((r ** 4)[:, :, None] * coarse[None]).sum(1) / (r ** 3).sum(1, keepdims=True)
        progress(f"tissue: settling {i + 1} of 14")
    r = _cell_radius(seeds, v, half, ball, gap, 1.0 / (0.012 + 0.2 * rnd ** 1.5), 48)
    s = Soup()
    shade = tint * rng.uniform(0.78, 1.15, (count, 1)) + rng.uniform(-0.03, 0.03, (count, 3))
    far = np.linalg.norm(seeds, axis=1)
    birth = far / max(far.max(), 1e-9) * 0.7
    pts = (seeds[:, None] + r[:, :, None] * v[None]) * stretch
    s.add(pts.reshape(-1, 3), (f[None] + (np.arange(count) * n)[:, None, None]).reshape(-1, 3), np.repeat(shade, n, axis=0),
          finish="membrane" if nuclei else "solid", birth=np.repeat(birth, n), span=0.3, origin=np.repeat(seeds * stretch, n, axis=0))
    if nuclei:
        s.copies(*_ico(2), seeds * stretch, nuc_tint, scale=(r.min(1) * 0.6)[:, None] * np.minimum(stretch, stretch.min() * 1.6), birth=birth, span=0.3)
    o = s.build(name, loc, growable=True, kind="tissue", facts={"cells": count, "cell_vertices": n})
    vol = (r ** 3).sum(1) * 4 * math.pi / 3 / n * stretch.prod()
    return _reply(o, cells=count, mean_cell_volume_um3=float(f"{vol.mean() * _unit() ** 3:.6g}"), growable=True)


# ---------------------------------------------------------------- animation helpers

def _fcurves(idb):
    ad = idb.animation_data
    if ad is None or ad.action is None:
        return []
    act = ad.action
    if getattr(act, "layers", None):
        return [fc for la in act.layers for st in la.strips for bag in st.channelbags if bag.slot == ad.action_slot for fc in bag.fcurves]
    return list(getattr(act, "fcurves", []))


def _forget(idb, wanted):
    """Remove the curves whose data path passes the test."""
    ad = idb.animation_data
    if ad is None or ad.action is None:
        return
    act = ad.action
    bags = [bag for la in act.layers for st in la.strips for bag in st.channelbags if bag.slot == ad.action_slot] if getattr(act, "layers", None) else [act]
    for bag in bags:
        for fc in list(bag.fcurves):
            if wanted(fc.data_path):
                bag.fcurves.remove(fc)


def _interp(idb, interp, wanted=lambda path: True):
    for fc in _fcurves(idb):
        if wanted(fc.data_path):
            for kp in fc.keyframe_points:
                kp.interpolation = interp


def _shape_keys(o, shapes, frames):
    """Morph through whole shapes, one after the other. The keys live on the mesh, so its users share them."""
    o.shape_key_add(name="Basis", from_mix=False)
    for i, co in enumerate(shapes[1:], 1):
        kb = o.shape_key_add(name=f"s{i:03d}", from_mix=False)
        kb.data.foreach_set("co", np.asarray(co, dtype=np.float32).ravel())
        beats = [(frames[i - 1], 0.0), (frames[i], 1.0)] + ([(frames[i + 1], 0.0)] if i + 1 < len(frames) else [])
        for f, v in beats:
            kb.value = v
            kb.keyframe_insert("value", frame=f)
    _interp(o.data.shape_keys, "LINEAR")


# ---------------------------------------------------------------- division

SMALL = 0.5 ** (1 / 3)  # a daughter's radius: two of them hold the parent's volume


def _half_profile(k, blend, rings=34):
    """One daughter of a pinching cell of unit radius, as (radius, height) from the cut up.
    The cut is open: no wall shows inside a clear cell that has not split yet, and the neck shrinks to a point.
    k is large for a round parent and 0 when the neck closes; blend 0..1 rounds the daughter up afterwards.
    The volume is always half of the parent's."""
    u = np.cos(np.linspace(math.pi / 2, 0, rings))  # 0 at the cut, 1 at the pole
    length = 1 + (2 * SMALL - 1) / (1 + k)  # the pair stretches while it pinches
    r = np.sqrt(np.maximum((1 - u ** 2) * (u ** 2 + k) / (1 + k), 0))
    z = u * length
    if blend > 0:
        a = np.linspace(0, math.pi, rings)
        r, z = r * (1 - blend) + SMALL * np.sin(a) * blend, z * (1 - blend) + SMALL * (1 - np.cos(a)) * blend
    r[-1] = 0
    vol = math.pi * ((z[1:] - z[:-1]) * (r[1:] ** 2 + r[1:] * r[:-1] + r[:-1] ** 2) / 3).sum()
    return r * math.sqrt(2 * math.pi / 3 / vol), z


def _half_shell(r, z, seg):
    """The profile turned around the axis, open at the bottom ring."""
    co, faces = _revolve(np.insert(r, 0, 0), np.insert(z, 0, 0), seg)
    axis = len(co) - 2  # the point that would close the bottom
    keep = [f[(f != axis).all(1)] for f in faces]
    return np.delete(co, axis, 0), [f - (f > axis) for f in keep]


def op_cell_divide(args):
    name = _fresh(args)
    if len(name) > 40:
        raise OpError("name must be at most 40 characters here; the parts add their own endings")
    if bpy.data.collections.get(name):
        raise OpError(f"a collection named {name!r} already exists")
    gens = _int(args, "generations", 3, 1, 6)
    R = _um(args, "size_um", 100) / 2
    fa, fb = _frames(args)
    chrom = _int(args, "chromosomes", 8, 0, 46)
    seed = _int(args, "seed", 0, 0, 2**31 - 1)
    tint = _color(args, "color", (0.45, 0.68, 0.85))
    dna_tint = _color(args, "chromosome_color", (0.95, 0.3, 0.55))
    loc = np.array(_vec(args, "location", [0, 0, 0]))
    if (fb - fa) / gens < 16:
        raise OpError(f"{gens} generations need at least {gens * 16} frames, 16 for each division")
    if fa < 1:
        raise OpError("start at frame 1 or later; frame 0 holds the parts that are not born yet")
    rng = np.random.default_rng(seed)
    col = bpy.data.collections.new(name)
    _scene().collection.children.link(col)
    # time within one division: round until 0.35 while chromosomes line up, neck closed at 0.75, two round cells at 0.9
    stages = [(0.0, 1e6, 0), (0.35, 1e6, 0)]
    stages += [(0.35 + 0.4 * (i + 1) / 8, k, 0) for i, k in enumerate((4.0, 1.8, 0.9, 0.45, 0.22, 0.09, 0.025, 0.0))]
    stages += [(0.79, 0, 0.3), (0.83, 0, 0.6), (0.87, 0, 0.85), (0.9, 0, 1.0)]
    shapes = [_half_shell(*_half_profile(k, b), 40) for _, k, b in stages]
    faces = shapes[0][1]
    every = (fb - fa) / gens
    cells, radius, made = [(loc, np.array([0, 0, 1.0]))], R, 0
    for g in range(gens):
        # whole frames: a GLB samples whole frames only, and would miss a cell that ends between two
        t0 = round(fa + g * every)
        span = round(fa + (g + 1) * every) - t0
        s = Soup()
        s.add(shapes[0][0] * radius, faces, tint, finish="membrane" if chrom else "solid")
        body = s.build(f"{name} g{g + 1}")
        mesh = body.data
        _shape_keys(body, [x[0] * radius for x in shapes], [t0 + a * span for a, _, _ in stages])
        bpy.data.objects.remove(body)
        dna = _chromatids(f"{name} dna g{g + 1}", chrom, radius, dna_tint, rng, t0, span) if chrom else None
        new = []
        for c, prev in cells:
            # each division cuts across the last one, as in a real early embryo
            ax = np.array([1.0, 0, 0]) if g == 0 else _norm(np.cross(prev, _directions(1, rng)[0]))
            new += [(c, sign * ax) for sign in (1, -1)]
        there = np.array([c + ax * SMALL * radius for c, ax in new])
        ends = _settle(there, SMALL * radius)
        for j, (c, ax) in enumerate(new):
            for data, tag in ((mesh, "cell"), (dna, "dna")):
                if data is None:
                    continue
                o = bpy.data.objects.new(f"{name} {tag} {g + 1}.{j + 1}", data)
                o["micro_kind"] = "dividing_cell" if tag == "cell" else "chromosomes"
                o["micro_generation"] = g + 1
                o.rotation_mode = "QUATERNION"
                o.rotation_quaternion = mathutils.Matrix(_basis(ax)[0]).to_quaternion()
                col.objects.link(o)
                for f_, p in ((t0, c), (t0 + 0.75 * span, c), (t0 + span, c + ends[j] - there[j])):
                    o.location = p
                    o.keyframe_insert("location", frame=f_)
                # a cell exists only during its own generation; scale also works in game engines,
                # and the key on the last frame gives every clip the same length, so they loop together
                for f_, on in [(fa - 1, g == 0)] + ([(t0, True)] if g else []) + ([(t0 + span, False), (fb, False)] if g < gens - 1 else []):
                    o.scale = (1, 1, 1) if on else (0, 0, 0)
                    o.keyframe_insert("scale", frame=f_)
                _interp(o, "CONSTANT", lambda path: path == "scale")
                made += 1
        cells = [(ends[j], new[j][1]) for j in range(len(new))]
        radius *= SMALL
        progress(f"division {g + 1} of {gens}")
    _scene().frame_set(_scene().frame_current)
    return {"collection": name, "objects": made, "final_cells": 2 ** gens, "frames": [fa, fb], "start_diameter_um": R * 2 * _unit(),
            "final_diameter_um": float(f"{radius * 2 * _unit():.6g}"), "chromosomes": chrom, "scale": _scale()}


def _chromatids(name, n, R, tint, rng, t0, span):
    """One daughter's set: loose in the nucleus, lined up on the plate, pulled to the pole V-shaped, loose again."""
    few = (8 / max(n, 8)) ** 0.5
    L, w = R * 0.34 * few, R * 0.045 * few ** 0.5
    t = np.linspace(-1, 1, 11)
    size, turn = rng.uniform(0.6, 1.0, n), rng.uniform(0, math.tau, n)
    pole = np.array([0, 0, SMALL * R])

    def rods(centre, lie, bend=0.0, scale=1.0, curl=0.0):
        side = np.stack((np.cos(lie), np.sin(lie), np.zeros(n)), 1)
        p = centre[:, None] + side[:, None] * (t[None] * (L * size / 2)[:, None] * scale)[..., None]
        p[:, :, 2] -= bend * L * size[:, None] * 0.7 * np.abs(t) ** 1.3 * scale
        return _tubes(p + curl * L * np.stack([np.sin(t[None] * 5 + turn[:, None] * k) for k in (1, 2, 3)], -1), w, 7)

    i = np.arange(n) + 0.5
    a = i * math.pi * (3 - math.sqrt(5))
    disc = np.sqrt(i / n) * R * 0.42
    plate = np.stack((disc * np.cos(a), disc * np.sin(a), np.full(n, w * 1.05)), 1)
    loose = _directions(n, rng) * R * 0.3 * rng.random((n, 1)) ** (1 / 3)
    nest = pole + loose * 0.75
    loose[:, 2] = np.abs(loose[:, 2]) + w * 3
    late = plate * np.array([0.6, 0.6, 0]) + pole + np.array([0, 0, R * 0.12])
    beats = [(0.0, rods(loose, turn, scale=0.9, curl=0.06)), (0.18, rods(plate, a)), (0.36, rods(plate, a)), (0.66, rods(late, a, 0.8, 0.9)),
             (0.8, rods(late, a, 0.5, 0.85)), (1.0, rods(nest, turn, scale=0.7, curl=0.06))]
    s = Soup()
    s.add(beats[0][1][0], beats[0][1][1], tint)
    o = s.build(name)
    me = o.data
    _shape_keys(o, [b[1][0] for b in beats], [t0 + b[0] * span for b in beats])
    bpy.data.objects.remove(o)
    return me


def _settle(p, r, steps=1500):
    """Equal soft balls: lean together, then push apart until none overlap."""
    p, mid = p.copy(), p.mean(0)
    for i in range(steps):
        d = p[:, None] - p[None]
        ln = np.linalg.norm(d, axis=-1) + np.eye(len(p)) * 1e9
        over = np.maximum(2 * r - ln, 0)
        if i > steps * 0.2 and over.max() < 1e-4 * r:
            break
        p += (d / ln[..., None] * over[..., None]).sum(1) * 0.3 + (mid - p) * (0.02 if i < steps * 0.15 else 0.0)
    return p


# ---------------------------------------------------------------- viruses

VIRUSES = {"capsid": (0.03, (0.3, 0.5, 0.85), (0.95, 0.55, 0.2)), "corona": (0.1, (0.55, 0.58, 0.62), (0.8, 0.12, 0.1)),
           "phage": (0.09, (0.35, 0.6, 0.75), (0.9, 0.65, 0.25))}


def _capsid_points(h, k):
    """Caspar and Klug: fold a hexagonal net (h, k) onto an icosahedron. Returns 10T + 2 places and which are five-fold."""
    turn = lambda p: np.array([p[0] / 2 - p[1] * math.sqrt(3) / 2, p[0] * math.sqrt(3) / 2 + p[1] / 2])
    e1 = np.array([1.0, 0])
    e2 = turn(e1)
    B = h * e1 + k * e2
    m = 2 * (h + k) + 2
    ij = np.array(list(itertools.product(range(-m, m + 1), repeat=2)))
    bc = np.linalg.solve(np.stack((B, turn(B)), 1), (ij[:, :1] * e1 + ij[:, 1:] * e2).T).T
    w = np.concatenate((1 - bc.sum(1, keepdims=True), bc), 1)
    w = w[(w > -1e-9).all(1)]
    v, f = _ico(0)
    pts = np.concatenate([w @ v[t] for t in f])
    keep = []
    for i, p in enumerate(pts):  # corners and edges are shared by several faces
        if not keep or np.linalg.norm(pts[keep] - p, axis=1).min() > 1e-6:
            keep.append(i)
    pts = pts[keep]
    return pts, np.linalg.norm(pts, axis=1) > 1 - 1e-6


def op_virus_new(args):
    name = _fresh(args)
    kind = _choice(args, "kind", "capsid", tuple(VIRUSES))
    size, tint, accent = VIRUSES[kind]
    d = _um(args, "size_um", size)
    h, k = _int(args, "h", 3 if kind == "phage" else 2, 0, 12), _int(args, "k", 1, 0, 12)
    spikes = _int(args, "spikes", 40, 0, 400)
    seed = _int(args, "seed", 0, 0, 2**31 - 1)
    tint, accent = _color(args, "color", tint), _color(args, "accent_color", accent)
    loc = _vec(args, "location", [0, 0, 0])
    if h + k == 0:
        raise OpError("h and k cannot both be 0")
    if kind == "corona" and ("h" in args or "k" in args):
        raise OpError("h and k shape an icosahedral shell; a corona virus has a soft round envelope")
    if kind != "corona" and ("spikes" in args or "seed" in args):
        raise OpError("spikes and seed belong to kind corona")
    rng = np.random.default_rng(seed)
    R = d / 2
    s, facts = Soup(), {}
    if kind == "corona":
        body = R / 1.42 if spikes else R / 1.04
        v, f = _ico(5)
        s.add(v * (body * (1 + 0.02 * np.clip(_noise(v, 4, seed), -1, 1) + 0.015 * np.clip(_noise(v, 16, seed + 1, 2), -1, 1)))[:, None], f, tint)
        if spikes:
            ax = _norm(_golden(spikes) + rng.normal(0, 0.25 / math.sqrt(spikes), (spikes, 3)))
            m = _basis(ax, rng.uniform(0, math.tau, spikes))
            tall = body * 0.42
            stalk, sf = _revolve([0, tall * 0.1, tall * 0.075, tall * 0.1, 0], [-tall * 0.15, 0, tall * 0.3, tall * 0.6, tall * 0.62], 10)
            s.copies(stalk, sf, ax * body, accent * 0.8, rot=m)
            for a in range(3):  # each spike is a trimer
                c = np.array([math.cos(a * math.tau / 3) * 0.17, math.sin(a * math.tau / 3) * 0.17, 0.76]) * tall
                s.copies(_ico(2)[0] * np.array([0.2, 0.2, 0.24]) * tall + c, _ico(2)[1], ax * body, accent, rot=m)
        facts = {"spikes": spikes}
    else:
        pts, five = _capsid_points(h, k)
        T = h * h + h * k + k * k
        _budget(60 * T * 162)
        # small shells are round, big ones keep the icosahedron's flat faces, as real ones do
        flat = 0.92 if kind == "phage" else min(0.85, 0.12 * math.sqrt(T))
        radial = _norm(pts)
        place = radial * (np.linalg.norm(pts, axis=1, keepdims=True) * flat + 1 - flat)
        dist = np.linalg.norm(place[:, None] - place[None], axis=-1)
        order = np.argsort(dist, axis=1)
        gap = np.sort(dist, axis=1)[:, 1:6].mean()
        at, rot, tints = [], [], []
        for i, z in enumerate(radial):
            m = 5 if five[i] else 6
            x = place[order[i, 1]] - place[i]
            x = _norm(x - (x @ z) * z)
            y = np.cross(z, x)
            for a in (np.arange(m) + 0.5) * math.tau / m:
                at.append(place[i] + (x * math.cos(a) + y * math.sin(a)) * gap * (0.235 if m == 5 else 0.27))
                rot.append(z)
                tints.append(accent if five[i] else tint)
        at, lobe = np.array(at), gap * 0.235
        scale = R / (np.linalg.norm(at, axis=1).max() + lobe * 1.2)
        s.copies(_ico(2)[0] * np.array([1, 1, 1.25]) * lobe * scale, _ico(2)[1], at * scale, np.array(tints), rot=_basis(rot))
        v, f = _ico(0)
        face = _norm(v[f].sum(1))
        ball, bf = _ico(4)
        ico = (face[0] @ v[f[0][0]]) / (ball @ face.T).max(1)  # distance to the icosahedron along each direction
        s.add(ball * ((ico * flat + 1 - flat) * scale * 0.97)[:, None], bf, tint * 0.5)
        facts = {"T": T, "pentamers": int(five.sum()), "hexamers": int((~five).sum()), "proteins": len(at)}
        if kind == "phage":
            facts.update(_phage_tail(s, d, R, -scale * float(ico[ball[:, 2].argmin()] * flat + 1 - flat), tint, accent))
    o = s.build(name, loc, kind=f"virus_{kind}", facts=facts)
    return _reply(o, kind=kind, parts=facts)


def _phage_tail(s, d, R, top, tint, accent):
    """A contractile tail with stacked rings, a base plate and six bent legs."""
    tail, n = d * 1.05, 23
    ring = np.arange(6) * math.tau / 6
    c = np.array([(math.cos(a + i * 0.36) * R * 0.17, math.sin(a + i * 0.36) * R * 0.17, top - (i + 0.5) * tail / n) for i in range(n) for a in ring])
    s.copies(_ico(2)[0] * np.array([R * 0.1, R * 0.1, tail / n * 0.62]), _ico(2)[1], c, accent)
    tube, tf = _capsule(tail * 1.04, R * 0.12, 14, 3)
    s.add(tube + [0, 0, top - tail / 2], tf, tint * 0.6)
    plate, pf = _revolve(np.array([0, 0.42, 0.46, 0.3, 0]) * R, np.array([-0.1, -0.1, 0, 0.1, 0.1]) * R, 6)
    base = np.array([0, 0, top - tail])
    s.add(plate + base, pf, accent * 0.8, smooth=False)
    t = np.linspace(0, 1, 12)[:, None]
    legs = []
    for a in ring:
        q = np.array([math.cos(a), math.sin(a), 0])
        p0, p1, p2 = base + q * R * 0.4, base + q * R * 1.25 + [0, 0, tail * 0.52], base + q * R * 2.05 + [0, 0, -R * 0.35]
        legs.append(np.concatenate((p0 + (p1 - p0) * t[:-1], p1 + (p2 - p1) * t)))
    co, f, _, _ = _tubes(np.array(legs), R * 0.035, 7)
    s.add(co, f, tint * 0.8)
    return {"tail_rings": n, "legs": 6}


# ---------------------------------------------------------------- DNA

BASES = {"A": (0.85, 0.2, 0.18), "T": (0.95, 0.75, 0.2), "G": (0.2, 0.6, 0.3), "C": (0.2, 0.4, 0.85)}
PAIR = {"A": "T", "T": "A", "G": "C", "C": "G"}
RISE_UM, TURN = 0.34e-3, 10.5  # per base pair, and base pairs per turn, of B-DNA in water


def op_dna_new(args):
    name = _fresh(args)
    seq, seed = args.get("sequence"), _int(args, "seed", 0, 0, 2**31 - 1)
    if seq is None:
        seq = "".join(np.random.default_rng(seed).choice(list("ATGC"), _int(args, "length_bp", 42, 2, 3000)))
    elif "length_bp" in args or "seed" in args:
        raise OpError("give sequence, or length_bp and seed for a random one, not both")
    elif not isinstance(seq, str) or not 2 <= len(seq) <= 3000 or set(seq.upper()) - set("ATGC"):
        raise OpError("sequence must be 2 to 3000 letters of A, T, G and C")
    seq = seq.upper()
    n = len(seq)
    opened = _num(args, "unzip", 0, 0, 1)
    tints = (_color(args, "color", (0.75, 0.78, 0.85)), _color(args, "color_2", (0.45, 0.55, 0.8)))
    loc = _vec(args, "location", [0, 0, 0])
    rise, R = RISE_UM / _unit(), 1.0e-3 / _unit()
    sub = 6
    i = np.linspace(0, n - 1, (n - 1) * sub + 1)
    z = (i - (n - 1) / 2) * rise
    start = (n - 1) * (1 - opened)  # from here on the strands unwind and lean apart
    past = np.maximum(i - start, 0)
    ang = (np.minimum(i, start) + past * 0.12) * math.tau / TURN
    lean = R * 6 * (1 - np.exp(-past / 14))
    away = np.array([math.cos(start * math.tau / TURN), math.sin(start * math.tau / TURN), 0])
    offset = math.radians(150)  # unequal angles make the wide and the narrow groove
    back = R * 0.87  # so the outside of the backbone is 2 nm across
    birth = i / (n - 1) * 0.92
    s, strands = Soup(), []
    for k, c in enumerate(tints):
        p = np.stack((back * np.cos(ang + k * offset), back * np.sin(ang + k * offset), z), 1) + (lean * (1 - 2 * k))[:, None] * away
        strands.append(p[::sub])
        co, f, ring, frm = _tubes(p, R * 0.13, 8)
        s.add(co, f, c, birth=birth[ring], span=0.92 / len(i), origin=frm)
    box = np.array([(x, y, w) for y in (0, 1) for x, w in ((-1, -1), (1, -1), (1, 1), (-1, 1))], dtype=float) * np.array([R * 0.17, 1, rise * 0.3])
    quads = np.array([(0, 1, 2, 3), (7, 6, 5, 4), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)])
    if _volume(box, quads) < 0:
        quads = quads[:, ::-1]
    whole = 2 * back * math.sin(offset / 2)
    for k in (0, 1):
        p, q = strands[k], strands[1 - k]
        way = _norm(q - p)
        side = _norm(np.cross(way, [0, 0, 1.0]))
        rot = np.stack((side, way, np.cross(side, way)), -1)
        for base in "ATGC":  # purines (A, G) are longer than pyrimidines, so a pair meets off centre
            m = np.array([(b if k == 0 else PAIR[b]) == base for b in seq])
            s.copies(box * np.array([1, whole * (0.57 if base in "AG" else 0.43), 1]), quads, p[m], BASES[base], rot=rot[m],
                     smooth=False, birth=birth[::sub][m], span=0.06)
    o = s.build(name, loc, growable=True, kind="dna", facts={"sequence": seq, "bp": n})
    return _reply(o, base_pairs=n, turns=round(start / TURN, 3), length_nm=round((n - 1) * RISE_UM * 1000, 4), sequence_start=seq[:40],
                  complement_start="".join(PAIR[x] for x in seq[:40]), growable=True)


# ---------------------------------------------------------------- crystals

def _lattice(p):
    """Rows are the cell vectors a, b, c in cartesian axes: a along X, b in the XY plane."""
    a, b, c = p[:3]
    al, be, ga = (math.radians(x) for x in p[3:])
    cx = math.cos(be)
    cy = (math.cos(al) - math.cos(be) * math.cos(ga)) / math.sin(ga)
    q = 1 - cx * cx - cy * cy
    if q <= 1e-6:
        raise OpError("these cell angles do not close a cell")
    return np.array([[a, 0, 0], [b * math.cos(ga), b * math.sin(ga), 0], [c * cx, c * cy, c * math.sqrt(q)]])


def _rot(axis, deg):
    """Rodrigues in double precision: mathutils is single, and its errors would add up into extra faces."""
    x, y, z = np.array(axis, dtype=float) / math.sqrt(sum(a * a for a in axis))
    k, a = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]]), math.radians(deg)
    return np.eye(3) + math.sin(a) * k + (1 - math.cos(a)) * k @ k


def _group(gens):
    """Every rotation and mirror the generators make."""
    ops = [np.eye(3)]
    for a in ops:  # grows while it runs
        for g in gens:
            m = a @ g
            if not any(np.abs(m - o).max() < 1e-4 for o in ops):
                ops.append(m)
    return np.array(ops)


INV = -np.eye(3)
Z3, D3 = (0, 0, 1), (1, 1, 1)
SYMMETRY = {
    "cubic": lambda: [_rot(Z3, 90), _rot(D3, 120), INV],
    "pyritohedral": lambda: [_rot(Z3, 180), _rot(D3, 120), INV],
    "tetrahedral": lambda: [_rot(Z3, 90) @ INV, _rot(D3, 120)],
    "hexagonal": lambda: [_rot(Z3, 60), _rot((1, 0, 0), 180), INV],
    "trigonal": lambda: [_rot(Z3, 120), _rot((1, 0, 0), 180), INV],
    "quartz": lambda: [_rot(Z3, 120), _rot((1, 0, 0), 180)],
    "tetragonal": lambda: [_rot(Z3, 90), _rot((1, 0, 0), 180), INV],
    "orthorhombic": lambda: [_rot(Z3, 180), _rot((1, 0, 0), 180), INV],
    "monoclinic": lambda: [_rot((0, 1, 0), 180), INV],
    "triclinic": lambda: [INV],
}


def _cube(a):
    return (a, a, a, 90, 90, 90)


def _hex(a, c):
    return (a, a, c, 90, 90, 120)


# mineral: symmetry, cell (Å and degrees), faces as (h, k, l, relative distance), colour
MINERALS = {
    "halite": ("cubic", _cube(5.640), [(1, 0, 0, 1)], (0.92, 0.93, 0.95)),
    "fluorite": ("cubic", _cube(5.463), [(1, 1, 1, 1)], (0.45, 0.3, 0.8)),
    "galena": ("cubic", _cube(5.936), [(1, 0, 0, 1), (1, 1, 1, 1.35)], (0.45, 0.47, 0.52)),
    "diamond": ("cubic", _cube(3.567), [(1, 1, 1, 1), (1, 1, 0, 1.17)], (0.93, 0.95, 0.98)),
    "garnet": ("cubic", _cube(11.53), [(1, 1, 0, 1)], (0.5, 0.05, 0.08)),
    "pyrite": ("pyritohedral", _cube(5.417), [(2, 1, 0, 1)], (0.75, 0.6, 0.25)),
    "tetrahedrite": ("tetrahedral", _cube(10.33), [(1, 1, 1, 1)], (0.3, 0.3, 0.32)),
    "quartz": ("quartz", _hex(4.9137, 5.4047), [(1, 0, 0, 1), (1, 0, 1, 2.6), (0, 1, 1, 2.8)], (0.86, 0.88, 0.95)),
    "calcite": ("trigonal", _hex(4.9896, 17.061), [(1, 0, 4, 1)], (0.95, 0.88, 0.7)),
    "beryl": ("hexagonal", _hex(9.215, 9.192), [(1, 0, 0, 1), (0, 0, 1, 2.2)], (0.15, 0.7, 0.45)),
    "ice": ("hexagonal", _hex(4.518, 7.356), [(1, 0, 0, 1), (0, 0, 1, 0.45)], (0.82, 0.92, 1.0)),
    "zircon": ("tetragonal", (6.604, 6.604, 5.979, 90, 90, 90), [(1, 0, 0, 1), (1, 0, 1, 1.7)], (0.7, 0.3, 0.15)),
    "topaz": ("orthorhombic", (4.65, 8.80, 8.40, 90, 90, 90), [(1, 1, 0, 1), (1, 2, 0, 1), (0, 1, 1, 1.6), (1, 1, 1, 1.8)], (0.9, 0.65, 0.3)),
    "sulfur": ("orthorhombic", (10.47, 12.87, 24.49, 90, 90, 90), [(1, 1, 1, 1), (1, 1, 3, 1.05), (0, 0, 1, 1.2)], (0.95, 0.85, 0.1)),
}


def _planes(symmetry, cell, forms):
    """Unit normal, distance and form number of every face of the crystal."""
    lat = _lattice(cell)
    rec = np.linalg.inv(lat).T  # rows a*, b*, c*
    ops = _group(SYMMETRY[symmetry]())
    for g in ops:  # the symmetry has to map this lattice onto itself, or the faces would not repeat
        m = lat @ g.T @ np.linalg.inv(lat)
        if np.abs(m - np.round(m)).max() > 1e-3:
            raise OpError(f"{symmetry} symmetry does not fit a cell of {', '.join(f'{x:g}' for x in cell)}")
    ns, ds, kind = [], [], []
    for i, (h, k, l_, d) in enumerate(forms):
        for g in ops:
            n = g @ _norm(np.array([h, k, l_], dtype=float) @ rec)
            if not ns or (np.array(ns) @ n).max() < 1 - 1e-9:
                ns.append(n)
                ds.append(d)
                kind.append(i)
    if len(ns) > 100:
        raise OpError(f"{len(ns)} faces; use forms with fewer (at most 100 in all)")
    return np.array(ns), np.array(ds, dtype=float), np.array(kind)


def _polytope(n, d):
    """Corners and outward faces (corner numbers per plane, or none) of the solid n.x <= d."""
    t = np.array(list(itertools.combinations(range(len(n)), 3)), dtype=int).reshape(-1, 3)
    det = np.einsum("ij,ij->i", n[t[:, 0]], np.cross(n[t[:, 1]], n[t[:, 2]]))
    t = t[np.abs(det) > 1e-7]
    # closed only if every direction runs into a face
    if len(t) == 0 or (_ico(3)[0] @ n.T).max(1).min() < 1e-2:
        raise OpError("these faces do not close a solid; add another form")
    x = np.linalg.solve(n[t], d[t][:, :, None])[:, :, 0]
    x = x[(x @ n.T <= d + 1e-7 * d.max()).all(1)]
    corners = []
    for p in x:
        if not corners or np.linalg.norm(np.array(corners) - p, axis=1).min() > 1e-5 * d.max():
            corners.append(p)
    x, faces = np.array(corners), []
    for i in range(len(n)):
        on = np.flatnonzero(np.abs(x @ n[i] - d[i]) < 2e-5 * d.max())
        q = (x[on] - x[on].mean(0)) @ _basis(n[i])[0] if len(on) >= 3 else None
        faces.append([] if q is None else on[np.argsort(np.arctan2(q[:, 1], q[:, 0]))].tolist())
    return x, faces


def _forms(args):
    fs = args["forms"]
    if not isinstance(fs, list) or not 1 <= len(fs) <= 8:
        raise OpError("forms must list 1 to 8 faces")
    out = []
    for x in fs:
        if not isinstance(x, dict) or set(x) - {"hkl", "distance"}:
            raise OpError("each form is {hkl, distance}")
        hkl = _whole(x, "hkl", 3, None, -9, 9)
        if not any(hkl):
            raise OpError("hkl cannot be all 0")
        out.append((*hkl, _num(x, "distance", 1, 0.05, 20)))
    return out


def op_crystal_new(args):
    name = _fresh(args)
    if "mineral" in args:
        if "cell" in args or "symmetry" in args:
            raise OpError("a mineral already has its cell and symmetry; leave them out")
        sym, cell, forms, tint = MINERALS[_choice(args, "mineral", None, tuple(MINERALS))]
    elif {"cell", "symmetry", "forms"} <= set(args):
        sym, tint = _choice(args, "symmetry", None, tuple(SYMMETRY)), (0.8, 0.85, 0.95)
        cell = _vec(args, "cell", None, 0.5, 170, n=6)
        if min(cell[3:]) < 30:
            raise OpError("cell angles must be 30 to 170 degrees")
    else:
        raise OpError("give a mineral, or symmetry, cell and forms together")
    if "forms" in args:
        forms = _forms(args)
    size = _um(args, "size_um", 50)
    count = _int(args, "count", 1, 1, 3000)
    on = _mesh_obj(args, "on") if "on" in args else None
    cluster = count > 1 or on is not None
    if not cluster and any(k in args for k in ("spread_um", "lean_deg", "size_variation", "seed")):
        raise OpError("spread_um, lean_deg, size_variation and seed shape a cluster; set count above 1")
    if on is not None and ("spread_um" in args or "location" in args):
        raise OpError("with on, the crystals sit where that mesh is; leave out spread_um and location")
    vary = _num(args, "size_variation", 0.5, 0, 1)
    spread = _num(args, "spread_um", size * _unit() * math.sqrt(count) * 0.35, 0, 1e6) / _unit()
    lean = math.radians(_num(args, "lean_deg", 25, 0, 80))
    seed = _int(args, "seed", 0, 0, 2**31 - 1)
    tint = _color(args, "color", tint)
    loc = _vec(args, "location", [0, 0, 0])
    inward = _bool(args, "inward", False)
    if inward and on is None:
        raise OpError("inward needs on: the hollow the crystals line")
    rng = np.random.default_rng(seed)
    n, d, kind = _planes(sym, cell, forms)
    x, faces = _polytope(n, d)
    x = x / np.ptp(x, axis=0).max() * size
    shown = sorted({forms[kind[i]][:3] for i in range(len(n)) if faces[i]})
    hidden = [list(f[:3]) for f in forms if f[:3] not in shown]
    _budget(sum(map(len, faces)) * count)
    rot, at, scale, birth, shade = np.eye(3)[None], np.zeros((1, 3)), np.ones(1), np.zeros(1), tint
    if cluster:
        scale = np.exp(rng.normal(0, 0.55 * vary, count))
        scale = np.sort(scale / scale.max())[::-1]
        if on is None:  # a druse: the biggest in the middle, fanning out
            r, a = np.sqrt(rng.random(count)) * spread, rng.uniform(0, math.tau, count)
            r[0] = 0
            out = np.stack((np.cos(a), np.sin(a), np.zeros(count)), 1)
            at = out * r[:, None]
            axis = out * (math.tan(lean) * r / max(spread, 1e-9))[:, None] + [0, 0, 1]
        else:
            at, axis = _sample_surface(on, count, rng)
            axis = -axis if inward else axis
        rot = _basis(_norm(axis) + rng.normal(0, math.tan(lean) * 0.3, (count, 3)), rng.uniform(0, math.tau, count))
        birth = rng.random(count) * 0.5
        birth[0] = 0
        shade = tint * rng.uniform(0.9, 1.05, (count, 1))
    # corners are repeated for each face, so every facet keeps its own edge
    by_size, k = {}, 0
    for f in faces:
        if f:
            by_size.setdefault(len(f), []).append(list(range(k, k + len(f))))
            k += len(f)
    s = Soup()
    s.copies(np.concatenate([x[f] for f in faces if f]), [np.array(q) for q in by_size.values()], at, shade, rot=rot, scale=scale,
             finish="crystal", smooth=False, birth=birth, span=1 - birth)
    o = s.build(name, loc, growable=True, kind="crystal", facts={"mineral": args.get("mineral", "custom"), "count": count})
    e = {"crystals": count, "faces_per_crystal": sum(1 for f in faces if f), "forms_shown": [list(q) for q in shown], "growable": True}
    if hidden:
        e["forms_hidden"] = hidden
        e["note"] = "a hidden form lies outside the others; lower its distance to see it"
    return _reply(o, **e)


def _sample_surface(o, n, rng):
    """Random points on a mesh, evenly by area, and the normals there, in world space."""
    bpy.context.view_layer.update()
    ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
    me = ev.to_mesh()
    try:
        me.calc_loop_triangles()
        co, tri = _coords(me), np.empty(len(me.loop_triangles) * 3, dtype=np.int32)
        me.loop_triangles.foreach_get("vertices", tri)
    finally:
        ev.to_mesh_clear()
    mw = np.array(o.matrix_world)
    p = (co @ mw[:3, :3].T + mw[:3, 3])[tri.reshape(-1, 3)] if len(tri) else np.zeros((0, 3, 3))
    nor = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]) * (1 if np.linalg.det(mw[:3, :3]) > 0 else -1)
    area = np.linalg.norm(nor, axis=1)
    if area.sum() <= 0:
        raise OpError(f"{o.name} has no surface")
    i = rng.choice(len(p), n, p=area / area.sum())
    a, b = np.sqrt(rng.random(n)), rng.random(n)
    return np.einsum("ij,ijk->ik", np.stack((1 - a, a * (1 - b), a * b), 1), p[i]), _norm(nor[i])


# ---------------------------------------------------------------- atoms

FCC = [(0, 0, 0), (0, .5, .5), (.5, 0, .5), (.5, .5, 0)]


def _moved(pts, s):
    return [tuple((np.array(p) + s) % 1) for p in pts]


STRUCTURES = {  # cell (Å), atoms as (element, places in the cell), the pair that bonds
    "halite": (_cube(5.640), [("Na", FCC), ("Cl", _moved(FCC, .5))], ("Na", "Cl")),
    "cesium_chloride": (_cube(4.123), [("Cs", [(0, 0, 0)]), ("Cl", [(.5, .5, .5)])], ("Cs", "Cl")),
    "diamond": (_cube(3.567), [("C", FCC + _moved(FCC, .25))], ("C", "C")),
    "silicon": (_cube(5.431), [("Si", FCC + _moved(FCC, .25))], ("Si", "Si")),
    "zinc_blende": (_cube(5.409), [("Zn", FCC), ("S", _moved(FCC, .25))], ("Zn", "S")),
    "fluorite": (_cube(5.463), [("Ca", FCC), ("F", _moved(FCC, .25) + _moved(FCC, .75))], ("Ca", "F")),
    "gold": (_cube(4.078), [("Au", FCC)], ("Au", "Au")),
    "iron": (_cube(2.866), [("Fe", [(0, 0, 0), (.5, .5, .5)])], ("Fe", "Fe")),
    "graphite": (_hex(2.461, 6.708), [("C", [(0, 0, .25), (0, 0, .75), (1 / 3, 2 / 3, .25), (2 / 3, 1 / 3, .75)])], ("C", "C")),
    "ice": (_hex(4.518, 7.356), [("O", [(1 / 3, 2 / 3, .0622), (2 / 3, 1 / 3, .5622), (2 / 3, 1 / 3, .9378), (1 / 3, 2 / 3, .4378)])], ("O", "O")),
    "perovskite": (_cube(3.905), [("Sr", [(0, 0, 0)]), ("Ti", [(.5, .5, .5)]), ("O", [(.5, .5, 0), (.5, 0, .5), (0, .5, .5)])], ("Ti", "O")),
}
ELEMENTS = {"Na": (1.66, (0.55, 0.3, 0.9)), "Cl": (1.02, (0.2, 0.75, 0.2)), "Cs": (2.44, (0.4, 0.15, 0.6)), "C": (0.76, (0.09, 0.09, 0.1)),
            "Si": (1.11, (0.75, 0.6, 0.4)), "Zn": (1.22, (0.45, 0.47, 0.65)), "S": (1.05, (0.9, 0.8, 0.12)), "Ca": (1.76, (0.2, 0.65, 0.15)),
            "F": (0.57, (0.45, 0.8, 0.35)), "Au": (1.36, (0.95, 0.65, 0.12)), "Fe": (1.32, (0.75, 0.33, 0.12)),
            "O": (0.66, (0.8, 0.06, 0.05)), "Sr": (1.95, (0.15, 0.7, 0.15)), "Ti": (1.6, (0.6, 0.62, 0.66))}


def op_crystal_lattice(args):
    name = _fresh(args)
    kind = _choice(args, "structure", "halite", tuple(STRUCTURES))
    cells = _whole(args, "cells", 3, [3, 3, 3], 1, 40)
    size = _num(args, "atom_scale", 0.4, 0.05, 1.5)
    bonds = _bool(args, "bonds", True)
    loc = _vec(args, "location", [0, 0, 0])
    cell, atoms, pair = STRUCTURES[kind]
    total = sum(len(p) for _, p in atoms) * math.prod(cells)
    _budget(total, "atoms", 12000)
    A = 1e-4 / _unit()  # one ångström in scene units
    lat = _lattice(cell)
    grid = np.array(list(itertools.product(*map(range, cells))), dtype=float)
    pos = np.concatenate([grid + np.array(p) for _, places in atoms for p in places]) @ lat
    el = np.repeat([e for e, places in atoms for _ in places], len(grid))
    pos -= (pos.max(0) + pos.min(0)) / 2
    v, f = _ico(3 if total <= 250 else 2 if total <= 3000 else 1)
    s = Soup()
    for e, _ in atoms:
        r, colour = ELEMENTS[e]
        s.copies(v * r * size * A, f, pos[el == e] * A, colour)
    a, b = np.flatnonzero(el == pair[0]), np.flatnonzero(el == pair[1])
    near, found = np.inf, []
    for i0 in range(0, len(a), 512):
        dd = np.linalg.norm(pos[a[i0:i0 + 512], None] - pos[b][None], axis=-1)
        dd[dd < 1e-6] = np.inf
        near = min(near, float(dd.min()))
        i, j = np.nonzero(dd < near * 1.04)
        found.append(np.stack((a[i + i0], b[j], dd[i, j]), 1))
    ends = np.concatenate(found)
    ends = ends[ends[:, 2] < near * 1.04][:, :2].astype(int)
    if pair[0] == pair[1]:
        ends = ends[ends[:, 0] < ends[:, 1]]
    if bonds and len(ends):
        p, q = pos[ends[:, 0]] * A, pos[ends[:, 1]] * A
        for x, y, e in ((p, (p + q) / 2, 0), ((p + q) / 2, q, 1)):  # each half in its atom's colour
            co, fc, _, _ = _tubes(np.stack((x, y), 1), 0.13 * A * max(size / 0.4, 0.4), 8)
            s.add(co, fc, ELEMENTS[pair[e]][1])
    o = s.build(name, loc, kind="lattice", facts={"structure": kind, "atoms": total})
    return _reply(o, structure=kind, atoms={e: int((el == e).sum()) for e, _ in atoms}, bonds=len(ends) if bonds else 0,
                  bond_length_angstrom=round(near, 4) if math.isfinite(near) else None, cell_angstrom=list(cell[:3]))


# ---------------------------------------------------------------- snow

ONE = 1 << 40
SNOW = {  # vapour far away, vapour added to ice per step, diffusion
    "dendrite": (0.40, 0.0010, 1.0), "fern": (0.30, 0.0001, 1.0), "stellar": (0.50, 0.0008, 1.2), "sector": (0.60, 0.0030, 1.0), "plate": (0.92, 0.0050, 1.4)}
HEXN = ((1, 0), (-1, 0), (0, 1), (0, -1), (1, -1), (-1, 1))


def _snow(radius, beta, gamma, alpha, limit=60000):
    """Reiter's snow crystal automaton in whole-number arithmetic, so all six arms stay exactly equal.
    Returns when each cell froze (-1: never), how much ice it holds, the cell coordinates and the steps taken."""
    n = 2 * radius + 1
    q, r = np.meshgrid(np.arange(n) - radius, np.arange(n) - radius, indexing="ij")
    ring = np.maximum(np.maximum(np.abs(q), np.abs(r)), np.abs(q + r))
    b, g, num = int(beta * ONE), int(gamma * ONE), round(alpha * 64)
    s = np.full((n, n), b, dtype=np.int64)
    s[radius, radius] = ONE
    born = np.full((n, n), -1, dtype=np.int64)
    born[radius, radius] = 0
    stop = int(radius * 0.86)

    def around(x):
        return sum(np.roll(x, d, (0, 1)) for d in HEXN)

    frozen = born >= 0
    near = frozen | (around(frozen.astype(np.int64)) > 0)
    for t in range(1, limit):
        u = np.where(near, 0, s)
        s = np.where(near, s + g, 0) + u + (around(u) - 6 * u) * num // 768  # alpha / 2 times (mean - u)
        s[ring >= radius] = b
        fresh = (s >= ONE) & near & ~frozen
        if fresh.any():
            born[fresh] = t
            frozen |= fresh
            near = frozen | (around(frozen.astype(np.int64)) > 0)
            if ring[fresh].max() >= stop:
                break
        if t % 500 == 0:
            progress(f"snow crystal: step {t}")
    return born, s, q, r, t


def op_snowflake_new(args):
    name = _fresh(args)
    kind = _choice(args, "kind", "dendrite", tuple(SNOW))
    beta, gamma, alpha = SNOW[kind]
    beta, gamma = _num(args, "vapour", beta, 0.05, 0.98), _num(args, "feed", gamma, 0, 0.05)
    size = _um(args, "size_um", 2000)
    cells = _int(args, "resolution", 140, 30, 300)
    thick = _num(args, "thickness", 0.03, 0.002, 0.3) * size
    tint = _color(args, "color", (0.86, 0.94, 1.0))
    loc = _vec(args, "location", [0, 0, 0])
    if beta < 0.2 and gamma == 0:
        raise OpError("too little vapour to freeze; raise vapour or feed")
    born, ice, q, r, steps = _snow(cells, beta, gamma, alpha)
    on = np.argwhere(born >= 0)
    if len(on) < 7:
        raise OpError("nothing froze with these settings; raise vapour or feed")
    b = born[on[:, 0], on[:, 1]] / steps
    qa, ra = q[on[:, 0], on[:, 1]], r[on[:, 0], on[:, 1]]
    # old ice is thickest, and the relief comes from the ice each cell gathered
    mass = np.log2(ice[on[:, 0], on[:, 1]] / ONE + 1)
    mass = (mass - mass.min()) / max(np.ptp(mass), 1e-9)
    h = 0.35 + 0.65 * (0.55 * (1 - b) ** 2 + 0.45 * mass)
    index = np.full(born.shape, -1)
    index[on[:, 0], on[:, 1]] = np.arange(len(on))
    nb = np.stack([index[on[:, 0] + d[0], on[:, 1] + d[1]] for d in HEXN], 1)
    nb_born = np.where(nb >= 0, b[nb], 2)
    first = nb[np.arange(len(on)), nb_born.argmin(1)]
    parent = np.where(nb_born.min(1) < b, first, np.arange(len(on)))  # the cell each one froze onto
    # cells share corners: name a corner by whole numbers, thirds of a cell step
    ring = np.array([(1, 1), (-1, 2), (-2, 1), (-1, -1), (1, -2), (2, -1)])
    key = np.stack((3 * qa[:, None] + ring[:, 0], 3 * ra[:, None] + ring[:, 1]), -1)
    corner, inv = np.unique(key.reshape(-1, 2), axis=0, return_inverse=True)
    inv, m = inv.reshape(-1, 6), len(corner)

    def plane(a):
        return np.stack((a[:, 0] + a[:, 1] / 2, a[:, 1] * math.sqrt(3) / 2), 1)

    xy = plane(corner / 3)
    p0, p1, p2 = xy[inv[0, :3]]
    if (p1 - p0)[0] * (p2 - p1)[1] - (p1 - p0)[1] * (p2 - p1)[0] < 0:
        inv = inv[:, ::-1]
    who = np.repeat(np.arange(len(on)), 6)
    height = np.bincount(inv.ravel(), h[who], minlength=m) / np.bincount(inv.ravel(), minlength=m)
    order = np.lexsort((b[who], inv.ravel()))
    oldest = who[order[np.unique(inv.ravel()[order], return_index=True)[1]]]  # the first cell to own each corner
    e = np.stack((inv, np.roll(inv, -1, 1)), -1).reshape(-1, 2)
    rim = e[~np.isin(e[:, 1] * m + e[:, 0], e[:, 0] * m + e[:, 1])]
    for _ in range(3):  # soften the stair-steps of the outline
        total = np.zeros((m, 2))
        np.add.at(total, rim[:, 0], xy[rim[:, 1]])
        np.add.at(total, rim[:, 1], xy[rim[:, 0]])
        count = np.bincount(rim.ravel(), minlength=m)
        edge = count > 0
        xy[edge] = xy[edge] / 2 + total[edge] / count[edge, None] / 2
    k = size / np.ptp(xy, axis=0).max()
    top = np.concatenate((xy * k, (height / height.max() * thick / 2)[:, None]), 1)
    frm = np.concatenate((plane(np.stack((qa, ra), 1)[parent[oldest]]) * k, np.zeros((m, 1))), 1)
    s = Soup()
    s.add(np.concatenate((top, top * [1, 1, -1])),
          [np.concatenate((inv, inv[:, ::-1] + m)), np.stack((rim[:, 1], rim[:, 0], rim[:, 0] + m, rim[:, 1] + m), 1)],
          tint, finish="crystal", smooth=False, birth=np.tile(b[oldest] * 0.97, 2), span=0.03, origin=np.tile(frm, (2, 1)))
    o = s.build(name, loc, growable=True, kind="snowflake", facts={"preset": kind})
    reach = int(np.maximum(np.maximum(abs(qa), abs(ra)), abs(qa + ra)).max())
    return _reply(o, kind=kind, frozen_cells=len(on), growth_steps=int(steps), fill=round(len(on) / (3 * reach * (reach + 1) + 1), 3), growable=True)


# ---------------------------------------------------------------- fibres

def _strands(s, paths, radius, tint, filaments, twist, sides=10):
    """Threads along paths (m, n, 3): one tube each, or a twisted bundle of thinner ones inside the same radius."""
    paths, tint = np.asarray(paths, dtype=float), np.asarray(tint, dtype=float)
    if filaments > 1:
        rings = {7: 1, 19: 2}[filaments]
        fr = radius / (2 * rings + 1)
        u, w = _carry(_tangents(paths))
        run = np.concatenate((np.zeros((len(paths), 1)), np.cumsum(np.linalg.norm(np.diff(paths, axis=1), axis=2), 1)), 1)
        # a hexagonal bundle: the middle, six around it, then twelve
        spots = [(0.0, 0.0)] + [(2 * fr, j * math.tau / 6) for j in range(6)]
        if rings == 2:
            spots += [(4 * fr if j % 2 == 0 else 2 * math.sqrt(3) * fr, j * math.tau / 12) for j in range(12)]
        out = []
        # leaning filaments come closer than their cross-section says, most of all inside a bend
        off, t = 2 * rings * fr, _tangents(paths)
        bend = (np.linalg.norm(np.diff(t, axis=1), axis=2) / np.maximum(np.diff(run, axis=1), 1e-12)).max()
        slope = off / (2 * radius) * twist / max(1 - bend * off, 0.25)
        for rr, a0 in spots:
            a = a0 + run / (2 * radius) * twist
            out.append(paths + rr * (u * np.cos(a)[..., None] + w * np.sin(a)[..., None]))
        paths, radius, sides = np.concatenate(out), fr * 0.97 * math.cos(math.atan(slope)), 6
        tint = np.tile(tint, (len(spots), 1))
    m, n, _ = paths.shape
    _budget(s.n + m * (n * sides + 2))
    co, f, ring, frm = _tubes(paths, radius, sides)
    s.add(co, f, np.repeat(tint, n * sides + 2, axis=0), birth=ring / (n - 1) * 0.95, span=0.95 / (n - 1), origin=frm)


FIBRES = {  # usual thread in µm, colour, the arguments only this kind takes
    "yarn": (300, (0.75, 0.3, 0.22), {"plies", "filaments", "twist", "length_um"}),
    "weave": (200, (0.2, 0.35, 0.6), {"pattern", "threads", "spacing", "filaments", "twist", "color_2"}),
    "knit": (300, (0.75, 0.55, 0.25), {"threads", "filaments", "twist"}),
    "network": (2, (0.8, 0.72, 0.6), {"count", "size_um", "alignment"}),
    "hair": (70, (0.32, 0.18, 0.1), {"length_um"}),
}
# Stitch curve (t + a sin 2t, h cos t, d cos 2t), rows apart by row, thread 1 thick at this scale.
# Threads come no closer than 1.54 with these numbers, and every loop passes over and under the next row.
KNIT = {"a": 1.5, "h": 4.0, "d": 1.2, "row": 4.8, "thread": 1.45}
WEAVES = {"plain": lambda x, y: (x + y) % 2 == 0, "twill": lambda x, y: (x + y) % 4 < 2, "satin": lambda x, y: (x * 2 + y) % 5 == 0,
          "basket": lambda x, y: (x // 2 + y // 2) % 2 == 0}


def _over_under(levels, per=10):
    """Height of a thread through its crossings: level over each one, sloping in between."""
    k = levels.shape[1]
    t = np.arange((k - 1) * per + 1) / per
    i = np.minimum(t.astype(int), k - 2)
    f = np.clip((t - i - 0.12) / 0.76, 0, 1)
    f = f * f * (3 - 2 * f)
    return levels[:, i] * (1 - f) + levels[:, i + 1] * f, t - 1


def _hair(r, length, seed, tint):
    """A shaft under overlapping scales whose free edges point to the tip."""
    seg = 96
    n = int(np.clip(length / (r * 0.02), 60, 3000))
    z, a = np.linspace(-length / 2, length / 2, n), np.arange(seg) * math.tau / seg
    jag = _noise(np.stack((np.cos(a) * 2.2, np.sin(a) * 2.2, a * 0), 1), 1.0, seed, 4)
    q = z[:, None] / (r * 0.28) + jag[None] * 1.6
    phase = q - np.floor(q)
    rad = r * (0.955 + 0.045 * phase)
    co = np.stack((rad * np.cos(a), rad * np.sin(a), np.broadcast_to(z[:, None], rad.shape)), -1).reshape(-1, 3)
    ring = np.concatenate((np.repeat(np.arange(n), seg), [0, n - 1]))
    frm = np.stack((ring * 0.0, ring * 0.0, z[np.maximum(ring - 1, 0)]), 1)
    shade = tint * (0.7 + 0.5 * np.concatenate((phase.ravel(), [0.5, 0.5])))[:, None]
    return (np.concatenate((co, [[0, 0, z[0]], [0, 0, z[-1]]])), _rings(n, seg), shade), dict(birth=ring / (n - 1) * 0.95, span=0.95 / (n - 1), origin=frm)


def op_fibre_new(args):
    name = _fresh(args)
    kind = _choice(args, "kind", "weave", tuple(FIBRES))
    usual, tint, mine = FIBRES[kind]
    extra = set(args) - mine - {"name", "kind", "thread_um", "color", "seed", "location"}
    if extra:
        raise OpError(f"kind {kind} does not take {', '.join(sorted(extra))}")
    d = _um(args, "thread_um", usual)
    r = d / 2
    seed = _int(args, "seed", 0, 0, 2**31 - 1)
    tint = _color(args, "color", tint)
    loc = _vec(args, "location", [0, 0, 0])
    fil = _int(args, "filaments", 1, 1, 19)
    if fil not in (1, 7, 19):
        raise OpError("filaments must be 1, 7 or 19")
    twist = _num(args, "twist", 0.35, -1.5, 1.5)
    rng = np.random.default_rng(seed)
    s = Soup()
    if kind == "yarn":
        plies = _int(args, "plies", 3, 1, 6)
        length = _um(args, "length_um", 4000)
        orbit = r / (1 + math.sin(math.pi / plies)) if plies > 1 else 0.0  # touching plies fill the thread
        turn = 0.5 * twist / r
        # leaning rods come closer than their cross-section says: thin them by the lean
        thin = (r - orbit) * math.cos(math.atan(orbit * turn)) * 0.97
        n = int(np.clip(length / r * 4, 20, 1500))
        z = np.linspace(-length / 2, length / 2, n)
        ph = np.arange(plies)[:, None] * math.tau / plies + z[None] * turn
        _strands(s, np.stack((orbit * np.cos(ph), orbit * np.sin(ph), np.broadcast_to(z, ph.shape)), -1), thin,
                 tint * np.linspace(0.85, 1.1, plies)[:, None], fil, -twist * 1.4)
        facts = {"plies": plies}
    elif kind == "weave":
        pattern = _choice(args, "pattern", "plain", tuple(WEAVES))
        nx, ny = _whole(args, "threads", 2, [16, 16], 2, 120)
        space = _num(args, "spacing", 1.7, 1.5, 5) * d
        c2 = _color(args, "color_2", np.clip(tint * 0.55 + 0.35, 0, 1))
        up = WEAVES[pattern](*np.meshgrid(np.arange(-1, nx + 1), np.arange(-1, ny + 1), indexing="ij"))
        amp = r * 1.02
        cx, cy = (np.arange(nx) - (nx - 1) / 2) * space, (np.arange(ny) - (ny - 1) / 2) * space
        warp, t = _over_under(np.where(up[1:-1], amp, -amp))  # warp runs along Y, weft along X
        weft, t2 = _over_under(np.where(up[:, 1:-1].T, -amp, amp))
        y, x = (t - (ny - 1) / 2) * space, (t2 - (nx - 1) / 2) * space
        for p, c in ((np.stack((np.broadcast_to(cx[:, None], warp.shape), np.broadcast_to(y, warp.shape), warp), -1), tint),
                     (np.stack((np.broadcast_to(x, weft.shape), np.broadcast_to(cy[:, None], weft.shape), weft), -1), c2)):
            _strands(s, p, r * 0.98, c * rng.uniform(0.93, 1.05, (len(p), 1)), fil, twist * 2)
        facts = {"pattern": pattern, "warp": nx, "weft": ny, "warp_on_top": int(up[1:-1, 1:-1].sum()), "crossings": nx * ny}
    elif kind == "knit":
        nx, ny = _whole(args, "threads", 2, [10, 10], 2, 80)
        t = np.linspace(0, nx * math.tau, nx * 60 + 1)
        k = d / KNIT["thread"]
        x = (t + KNIT["a"] * np.sin(2 * t)) * k
        rows = [np.stack((x - x[-1] / 2, (KNIT["h"] * np.cos(t) + (j - (ny - 1) / 2) * KNIT["row"]) * k, KNIT["d"] * np.cos(2 * t) * k), -1) for j in range(ny)]
        _strands(s, rows, r * 0.98, tint * rng.uniform(0.95, 1.04, (ny, 1)), fil, twist * 2)
        facts = {"stitches": nx * ny, "rows": ny}
    elif kind == "network":
        count = _int(args, "count", 250, 2, 4000)
        box = _um(args, "size_um", 100)
        align = _num(args, "alignment", 0.0, 0, 1)
        if d > box / 5:
            raise OpError("thread_um must be under a fifth of size_um")
        n = 40
        a = rng.uniform(-math.pi / 2, math.pi / 2, count) * (1 - align) + rng.normal(0, 0.1, count) * align
        tilt = rng.normal(0, 0.14, count)
        way = np.stack((np.cos(a) * np.cos(tilt), np.sin(a) * np.cos(tilt), np.sin(tilt)), 1)
        t = np.linspace(-0.6, 0.6, n)
        paths = ((rng.random((count, 3)) - 0.5) * [box, box, box * 0.25])[:, None] + way[:, None] * t[None, :, None] * box
        side = _basis(way)
        for h in range(1, 5):  # fibres wander, long waves strongest
            for ax in (0, 1):
                wave = rng.normal(0, 0.035 * box / h ** 1.4, count)[:, None] * np.sin(t[None] * h * 5 + rng.uniform(0, math.tau, count)[:, None])
                paths += side[:, None, :, ax] * wave[..., None]
        co, f, ring, frm = _tubes(paths, np.repeat(r * np.exp(rng.normal(0, 0.3, count))[:, None], n, 1), 7)
        s.add(co, f, np.repeat(tint * rng.uniform(0.75, 1.15, (count, 1)), n * 7 + 2, axis=0), birth=ring / (n - 1) * 0.95, span=0.95 / (n - 1), origin=frm)
        facts = {"fibres": count}
    else:
        length = _um(args, "length_um", 350)
        if length < d:
            raise OpError("length_um must be at least thread_um")
        shaft, grow = _hair(r, length, seed, tint)
        s.add(*shaft, **grow)
        facts = {"scale_rows": int(length / (r * 0.28))}
    o = s.build(name, loc, growable=True, kind=f"fibre_{kind}", facts={"thread_um": d * _unit()})
    return _reply(o, kind=kind, **facts, growable=True)


# ---------------------------------------------------------------- branching

BRANCHES = {  # usual size and trunk width in µm, exponent of the branching law, how flat, colour
    "neuron": (300, 4.0, 1.5, 0.0, (0.95, 0.62, 0.2)), "vessel": (2000, 120.0, 3.0, 0.8, (0.7, 0.06, 0.05)),
    "mycelium": (1500, 8.0, 3.0, 0.95, (0.9, 0.88, 0.78)), "coral": (30000, 2500.0, 2.5, 0.0, (0.9, 0.35, 0.3)),
}


def _colonise(pts, roots, step, kill, rng, cap):
    """Space colonisation: every free point pulls its nearest twig. Returns node places and parents."""
    pos, parent = [np.array(r, dtype=float) for r in roots], [-1] * len(roots)
    d = np.linalg.norm(pts[:, None] - np.array(pos)[None], axis=-1)
    near, dist = d.argmin(1), d.min(1)
    alive, seen = dist > kill, set()
    for it in range(800):
        idx = np.flatnonzero(alive)
        if len(idx) == 0 or len(pos) >= cap:
            break
        P = np.array(pos)
        pull = np.zeros_like(P)
        np.add.at(pull, near[idx], _norm(pts[idx] - P[near[idx]]))
        new, par = [], []
        for t in np.unique(near[idx]):
            way = _norm(_norm(pull[t]) + rng.normal(0, 0.12, 3))
            key = (int(t), *np.round(way * 3).astype(int).tolist())
            if key in seen:  # two points pull this twig back and forth
                alive[idx[near[idx] == t]] = False
                continue
            seen.add(key)
            new.append(P[t] + way * step)
            par.append(int(t))
        if not new:
            continue
        base = len(pos)
        pos += new
        parent += par
        N, idx = np.array(new), np.flatnonzero(alive)
        dd = np.linalg.norm(pts[idx, None] - N[None], axis=-1)
        j = dd.argmin(1)
        m = dd[np.arange(len(idx)), j]
        better = m < dist[idx]
        near[idx[better]], dist[idx[better]] = base + j[better], m[better]
        alive &= dist > kill
        if it % 20 == 0:
            progress(f"branching: {len(pos)} segments")
    return np.array(pos), np.array(parent)


def _branch_space(kind, R, count, flat, soma, rng):
    """Where branches start and the points they reach for."""
    if kind == "neuron":
        way = _norm(_golden(6) + rng.normal(0, 0.15, (6, 3)))
        pts = _directions(count, rng) * R * (0.2 + 0.8 * rng.random((count, 1)) ** 0.6)
        pts = pts[(pts[:, 0] < 0) | (np.linalg.norm(pts[:, 1:], axis=1) > R * 0.25)]  # room for the axon
        roots, pts = way * soma * 0.8, np.concatenate((pts, way * R * 0.3))
    elif kind == "vessel":
        roots, pts = np.array([[-R, 0, 0]]), (rng.random((count, 3)) * 2 - 1) * R
    elif kind == "mycelium":
        a, b = np.arange(9) * math.tau / 9, rng.uniform(0, math.tau, count)
        roots = np.stack((np.cos(a), np.sin(a), a * 0), 1) * R * 0.03
        rr = np.sqrt(rng.random(count)) * R
        pts = np.stack((rr * np.cos(b), rr * np.sin(b), rng.uniform(-1, 1, count) * R), 1)
    else:
        roots = np.zeros((1, 3))
        pts = _directions(count, rng) * R * (0.35 + 0.65 * rng.random((count, 1)) ** 0.5)
        pts[:, 2] = np.abs(pts[:, 2]) * 1.4 + R * 0.25
    pts[:, 2] *= 1 - flat
    return roots, pts


def op_branch_new(args):
    name = _fresh(args)
    kind = _choice(args, "kind", "neuron", tuple(BRANCHES))
    dsize, dtrunk, law, dflat, dtint = BRANCHES[kind]
    size = _um(args, "size_um", dsize)
    trunk = _num(args, "trunk_um", dtrunk * size * _unit() / dsize, 1e-5, 1e6) / _unit() / 2
    count = _int(args, "density", 500, 20, 4000)
    seed = _int(args, "seed", 0, 0, 2**31 - 1)
    tint = _color(args, "color", dtint)
    flat = _num(args, "flatness", dflat, 0, 1)
    loc = _vec(args, "location", [0, 0, 0])
    if trunk > size * 0.1:
        raise OpError("trunk_um must be under a fifth of size_um")
    rng = np.random.default_rng(seed)
    R, s = size / 2, Soup()
    soma = max(R * 0.055, trunk * 2.2)
    roots, pts = _branch_space(kind, R, count, flat, soma, rng)
    reach = size / count ** (1 / (2 if flat > 0.6 else 3))
    pos, parent = _colonise(pts, roots, reach * 0.3, reach * 0.45, rng, 60000)
    n = len(pos)
    kids = [[] for _ in range(n)]
    for i in range(n):
        if parent[i] >= 0:
            kids[parent[i]].append(i)
    load, run = np.zeros(n), np.zeros(n)
    for i in range(n - 1, -1, -1):  # a child always comes after its parent
        load[i] = sum(load[c] for c in kids[i]) or 1.0
        kids[i].sort(key=lambda c: -load[c])
    # the branching law: (branch radius)^law is the sum of (child radius)^law
    rad = (load / load[parent < 0].max()) ** (1 / law) * trunk
    inner = np.array([i for i in range(n) if parent[i] >= 0 and len(kids[i]) == 1], dtype=int)
    after = np.array([kids[i][0] for i in inner], dtype=int)
    for _ in range(3):  # smooth the zigzag of the growth steps; forks and tips stay
        pos[inner] = pos[inner] / 2 + (pos[parent[inner]] + pos[after]) / 4
    for i in range(n):
        if parent[i] >= 0:
            run[i] = run[parent[i]] + np.linalg.norm(pos[i] - pos[parent[i]])
    start = 0.08 if kind == "neuron" else 0.0
    pace = (0.96 - start) / max(run.max(), 1e-9)
    # follow the thickest child; every other child starts a new tube at the fork
    todo = [[i] for i in range(n) if parent[i] < 0]
    while todo:
        path = todo.pop()
        while kids[path[-1]]:
            first, *rest = kids[path[-1]]
            todo += [[path[-1], c] for c in rest]
            path.append(first)
        if len(path) < 2:
            continue
        r = rad[path].copy()
        if parent[path[0]] >= 0 or kids[path[0]][0] != path[1]:
            r[0] = r[1]  # a side branch leaves with its own width
        co, f, ring, frm = _tubes(pos[path], r, 9)
        s.add(co, f, tint, birth=(start + run[path] * pace)[ring], span=max(reach * 0.3 * pace, 1e-4), origin=frm)
    tips = [i for i in range(n) if not kids[i]]
    facts = {"segments": n, "forks": sum(len(k) > 1 for k in kids), "tips": len(tips), "branching_exponent": law}
    if kind == "neuron":
        _soma_and_axon(s, R, soma, trunk, tint, start, seed, rng)
        facts["boutons"] = 9
    o = s.build(name, loc, growable=True, kind=f"branch_{kind}", facts={"exponent": law})
    return _reply(o, kind=kind, trunk_um=float(f"{trunk * 2 * _unit():.6g}"), tip_um=float(f"{rad[tips].min() * 2 * _unit():.6g}"), **facts, growable=True)


def _soma_and_axon(s, R, soma, trunk, tint, start, seed, rng):
    v, f = _ico(4)
    s.add(v * (soma * (1 + 0.12 * np.clip(_noise(v, 1.8, seed), -1, 1)))[:, None], f, tint, span=0.1, origin=(0, 0, 0))
    t = np.linspace(0, 1, 160)
    ax = np.stack((soma * 0.7 + t * R * 2.2, R * 0.06 * np.sin(t * 9 + seed) * t, R * 0.05 * np.sin(t * 7 + 2) * t), 1)
    co, f, ring, frm = _tubes(ax, trunk * (0.8 - 0.35 * t), 9)
    s.add(co, f, tint * 0.8, birth=start + t[ring] * 0.75, span=0.01, origin=frm)
    t = np.linspace(0, 1, 24)
    for j in range(9):  # the axon splits and ends in boutons
        q = _norm(np.array([1.0, *rng.normal(0, 0.7, 2)])) * R * rng.uniform(0.15, 0.32)
        twig = ax[-1] + q * t[:, None] + np.stack((t * 0, np.sin(t * 6 + j) - math.sin(j), np.cos(t * 5 + j) - math.cos(j)), 1) * R * 0.012
        co, f, ring, frm = _tubes(twig, trunk * 0.22, 7)
        s.add(co, f, tint * 0.8, birth=0.83 + t[ring] * 0.11, span=0.01, origin=frm)
        s.add(_ico(2)[0] * trunk * 0.8 + twig[-1], _ico(2)[1], tint * [0.9, 0.5, 0.4], birth=0.94, span=0.05, origin=twig[-1])


# ---------------------------------------------------------------- growth playback

def _growth_group():
    g = bpy.data.node_groups.get("Micro Growth")
    if g is not None:
        return g
    g = bpy.data.node_groups.new("Micro Growth", "GeometryNodeTree")
    g.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    v = g.interface.new_socket("Growth", in_out="INPUT", socket_type="NodeSocketFloat")
    v.default_value, v.min_value, v.max_value = 1.0, 0.0, 1.0
    g.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    ln = g.links.new

    def node(kind, **props):
        n = g.nodes.new(kind)
        for k, x in props.items():
            setattr(n, k, x)
        return n

    def named(name, kind):
        n = node("GeometryNodeInputNamedAttribute", data_type=kind)
        n.inputs["Name"].default_value = name
        return n.outputs["Attribute"]

    def floats(kind, a, b, **props):
        n = node(kind, **props)
        ln(a, n.inputs[0])
        if isinstance(b, float):
            n.inputs[1].default_value = b
        else:
            ln(b, n.inputs[1])
        return n.outputs[0]

    gi, go = node("NodeGroupInput"), node("NodeGroupOutput")
    grow = gi.outputs["Growth"]
    since = floats("ShaderNodeMath", grow, named("birth", "FLOAT"), operation="SUBTRACT")
    share = floats("ShaderNodeMath", since, named("span", "FLOAT"), operation="DIVIDE", use_clamp=True)
    mix = node("ShaderNodeMix", data_type="VECTOR")
    ln(share, mix.inputs[0])
    a, b = [i for i in mix.inputs if i.type == "VECTOR" and i.enabled][-2:]
    ln(named("grow_from", "FLOAT_VECTOR"), a)
    ln(node("GeometryNodeInputPosition").outputs[0], b)
    put = node("GeometryNodeSetPosition")
    ln(gi.outputs["Geometry"], put.inputs["Geometry"])
    ln(next(x for x in mix.outputs if x.type == "VECTOR"), put.inputs["Position"])
    cut = node("GeometryNodeDeleteGeometry", domain="FACE")
    ln(put.outputs[0], cut.inputs["Geometry"])
    ln(floats("FunctionNodeCompare", named("birth_face", "FLOAT"), grow, data_type="FLOAT", operation="GREATER_THAN"), cut.inputs["Selection"])
    # fully grown, an object is exactly itself: skip the nodes at 1
    sw = node("GeometryNodeSwitch", input_type="GEOMETRY")
    ln(floats("FunctionNodeCompare", grow, 1.0, data_type="FLOAT", operation="GREATER_EQUAL"), sw.inputs["Switch"])
    ln(cut.outputs[0], sw.inputs["False"])
    ln(gi.outputs["Geometry"], sw.inputs["True"])
    ln(sw.outputs[0], go.inputs["Geometry"])
    return g


def _set_input(mod, sid, value):
    """Set a node modifier input; returns its data path from the object."""
    props = getattr(mod, "properties", None)
    if props is not None and hasattr(props, "inputs"):  # Blender 5.2 and later
        getattr(props.inputs, sid).value = value
        return f'modifiers["{mod.name}"].properties.inputs.{sid}.value'
    mod[sid] = value
    return f'modifiers["{mod.name}"]["{sid}"]'


EASES = {"linear": ("LINEAR", "AUTO"), "smooth": ("SINE", "EASE_IN_OUT"), "slow_start": ("QUAD", "EASE_IN"), "slow_end": ("QUAD", "EASE_OUT")}


def op_micro_grow(args):
    o = _mesh_obj(args, "object")
    if any(a not in o.data.attributes for a in ("birth", "span", "grow_from", "birth_face")):
        raise OpError(f"{o.name} has no growth data; crystals, snowflakes, tissue, DNA, fibres and branches have it")
    fa, fb = _frames(args)
    ease = _choice(args, "ease", "linear", tuple(EASES))
    back = _bool(args, "reverse", False)
    g = _growth_group()
    mod = next((m for m in o.modifiers if m.type == "NODES" and m.node_group == g), None)
    if mod is None:
        mod = o.modifiers.new("Micro Growth", "NODES")
        mod.node_group = g
    sid = next(i.identifier for i in g.interface.items_tree if i.name == "Growth")
    path = _set_input(mod, sid, 0.0)
    _forget(o, lambda p: p == path)
    for f, v in ((fa, float(back)), (fb, float(not back))):
        _set_input(mod, sid, v)
        o.keyframe_insert(path, frame=f)
    for fc in _fcurves(o):
        if fc.data_path == path:
            for kp in fc.keyframe_points:
                kp.interpolation, kp.easing = EASES[ease]
    o.update_tag()
    _scene().frame_set(_scene().frame_current)
    return {"object": o.name, "frames": [fa, fb], "ease": ease, "reverse": back,
            "note": "Plays in renders and video. A GLB gets the shape at the current frame, not the growth."}


# ---------------------------------------------------------------- reaction-diffusion

PATTERNS = {  # feed and kill of the Gray-Scott system with diffusion 1 and 0.5
    "spots": (0.030, 0.062), "stripes": (0.037, 0.060), "coral": (0.0545, 0.062), "mitosis": (0.0367, 0.0649),
    "holes": (0.039, 0.058), "maze": (0.029, 0.057), "worms": (0.046, 0.063),
}


def _network(me):
    """Neighbours and symmetric weights of every vertex, padded to a table, so diffusion neither makes nor loses anything."""
    n = len(me.vertices)
    e = np.empty(len(me.edges) * 2, dtype=np.int32)
    me.edges.foreach_get("vertices", e)
    e = e.reshape(-1, 2)
    w = np.full(len(e), 1 / 6)
    if len(me.polygons) and len(me.loops) == 4 * len(me.polygons):
        q = _loop_verts(me)
        size = np.empty(len(me.polygons), dtype=np.int32)
        me.polygons.foreach_get("loop_total", size)
        if (size == 4).all():  # squares also talk across their diagonals, or the pattern lines up with the grid
            q = q.reshape(-1, 4)
            diag = np.unique(np.sort(np.concatenate((q[:, [0, 2]], q[:, [1, 3]])), axis=1), axis=0)
            w = np.concatenate((np.full(len(e), 0.2), np.full(len(diag), 0.05)))
            e = np.concatenate((e, diag))
    total = np.bincount(e.ravel(), np.repeat(w, 2), minlength=n)
    w = w / np.maximum(1, np.maximum(total[e[:, 0]], total[e[:, 1]]))  # keeps crowded vertices stable
    a, b, w = np.concatenate((e[:, 0], e[:, 1])), np.concatenate((e[:, 1], e[:, 0])), np.concatenate((w, w))
    order = np.argsort(a, kind="stable")
    a, b, w = a[order], b[order], w[order]
    deg = np.bincount(a, minlength=n)
    if not len(a) or deg.max() > 128 or deg.min() == 0:
        raise OpError("the mesh has loose vertices or ones with over 128 neighbours; remesh it first (voxel_remesh)")
    slot = np.arange(len(a)) - np.repeat(np.cumsum(deg) - deg, deg)
    tab, wt = np.zeros((deg.max(), n), dtype=np.int64), np.zeros((deg.max(), n), dtype=np.float32)
    tab[slot, a], wt[slot, a] = b, w
    return tab, wt, wt.sum(0)


def _spread(u, net):
    """The change diffusion makes in one step."""
    tab, wt, total = net
    out = -total * u
    for j in range(len(tab)):
        out += wt[j] * u[tab[j]]
    return out


def _gray_scott(u, v, net, feed, kill, stages, every):
    """Advance in place; returns v after each stage."""
    snaps = []
    for t in range(1, stages * every + 1):
        r = u * v * v
        du, dv = _spread(u, net) - r + feed * (1 - u), 0.5 * _spread(v, net) + r - (feed + kill) * v
        u += du
        v += dv
        if t % every == 0:
            snaps.append(v.copy())
            progress(f"pattern: step {t} of {stages * every}")
    return snaps


def _level(v):
    """Concentration to 0..1 with soft edges."""
    t = np.clip((v - 0.08) / 0.2, 0, 1)
    return t * t * (3 - 2 * t)


def op_pattern_grow(args):
    pat = _choice(args, "pattern", "coral", tuple(PATTERNS))
    feed, kill = _num(args, "feed", PATTERNS[pat][0], 0, 0.12), _num(args, "kill", PATTERNS[pat][1], 0, 0.08)
    on = _mesh_obj(args, "object") if "object" in args else None
    if on is not None:
        bad = [k for k in ("name", "shape", "size_um", "resolution", "location") if k in args]
        if bad:
            raise OpError(f"{', '.join(bad)} describe a new object; leave them out when object is given")
        if on.data.shape_keys:
            raise OpError(f"{on.name} already has shape keys; use a copy without them")
        if on.data.users > 1:
            raise OpError(f"{on.name} shares its mesh with other objects")
        if not 500 <= len(on.data.vertices) <= 150000:
            raise OpError(f"{on.name} has {len(on.data.vertices):,} vertices; the pattern needs 500 to 150,000, evenly spread (voxel_remesh or subdivision)")
    else:
        name = _fresh(args)
    shape = _choice(args, "shape", "sheet", ("sheet", "sphere"))
    size = _um(args, "size_um", 200)
    res = _int(args, "resolution", 160, 40, 320)
    steps, stages = _int(args, "steps", 4000, 100, 20000), _int(args, "stages", 12, 1, 40)
    seeds, seed = _int(args, "seeds", 12, 1, 500), _int(args, "seed", 0, 0, 2**31 - 1)
    if "stages" in args and "frames" not in args:
        raise OpError("stages are the steps of an animation; give frames too")
    frames = _frames(args) if "frames" in args else None
    low, high = _color(args, "color", (0.93, 0.82, 0.62)), _color(args, "color_2", (0.35, 0.07, 0.12))
    loc = _vec(args, "location", [0, 0, 0])
    ref = _dims(on.data).max() if on else size
    height = _num(args, "height_um", ref * 0.015 * _unit(), 0, 1e5) / _unit()
    if on is None:
        if shape == "sheet":
            x = np.linspace(-size / 2, size / 2, res)
            X, Y = np.meshgrid(x, x, indexing="ij")
            co = np.stack((X, Y, X * 0), -1).reshape(-1, 3)
            i = (np.arange(res - 1)[:, None] * res + np.arange(res - 1)).ravel()
            f = np.stack((i, i + res, i + res + 1, i + 1), 1)
        else:
            co, f = _ico(6 if res > 110 else 5)
            co = co * size / 2
        me = _mesh("micro pattern", co, f.ravel(), np.full(len(f), f.shape[1]), np.ones(len(f), bool))
    else:
        me = on.data
    try:
        net = _network(me)
        n = len(me.vertices)
        rng = np.random.default_rng(seed)
        u, v = np.ones(n, dtype=np.float32), np.zeros(n, dtype=np.float32)
        spot = np.zeros(n, bool)
        spot[rng.choice(n, min(seeds, n), replace=False)] = True
        for _ in range(4):
            spot |= (spot[net[0]] & (net[1] > 0)).any(0)
        u[spot], v[spot] = 0.5, 0.25 + 0.02 * rng.random(int(spot.sum()))
        snaps = _gray_scott(u, v, net, feed, kill, stages, steps // stages)
        if not np.isfinite(snaps[-1]).all():
            raise OpError("the pattern blew up; use feed and kill nearer to a preset")
    except OpError:
        if on is None:
            bpy.data.meshes.remove(me)
        raise
    o = on if on is not None else _object(name, me, loc, "pattern")
    if on is None:
        me.name = name
    o["micro_kind"] = "pattern"
    nor = np.empty(n * 3, dtype=np.float32)
    me.vertices.foreach_get("normal", nor)
    lift = nor.reshape(-1, 3) * height
    base, last = _coords(me), _level(snaps[-1])
    _tint(me, (low + (high - low) * last[:, None])[_loop_verts(me)])
    _attr(me, "pattern", "FLOAT", "POINT", snaps[-1])
    me.materials.clear()
    me.materials.append(_material("solid", _look()))
    if frames is None:
        me.vertices.foreach_set("co", (base + lift * last[:, None]).astype(np.float32).ravel())
        me.update()
    else:
        _shape_keys(o, [base] + [base + lift * _level(x)[:, None] for x in snaps], np.linspace(*frames, stages + 1).tolist())
        for i, x in enumerate([np.zeros(n)] + snaps):
            _attr(me, f"rd_{i}", "FLOAT", "POINT", _level(x))
        _pattern_colours(o, stages, frames, low, high)
        _scene().frame_set(_scene().frame_current)
    alive = float((snaps[-1] > 0.12).mean())
    out = _reply(o, pattern=pat, feed=feed, kill=kill, steps=steps // stages * stages, coverage=round(alive, 4))
    if alive < 0.002:
        out["warning"] = "the pattern died out; use more seeds, or a preset's feed and kill"
    if frames is not None:
        out["frames"], out["shape_keys"] = list(frames), stages
    return out


def _pattern_colours(o, stages, frames, low, high):
    """A node modifier that recolours "tint" from the stored stages as the shape keys play."""
    g = bpy.data.node_groups.new(f"Micro Pattern {o.name}"[:63], "GeometryNodeTree")
    g.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    g.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    ln = g.links.new

    def calc(op, *v, clamp=False):
        n = g.nodes.new("ShaderNodeMath")
        n.operation, n.use_clamp = op, clamp
        for s, x in zip(n.inputs, v):
            if isinstance(x, bpy.types.NodeSocket):
                ln(x, s)
            else:
                s.default_value = x
        return n.outputs[0]

    now = g.nodes.new("GeometryNodeInputSceneTime").outputs["Frame"]
    at = calc("MULTIPLY", calc("DIVIDE", calc("SUBTRACT", now, frames[0]), frames[1] - frames[0], clamp=True), stages)
    total = 0.0
    for i in range(stages + 1):  # each stage fades in and out like its shape key
        a = g.nodes.new("GeometryNodeInputNamedAttribute")
        a.data_type = "FLOAT"
        a.inputs["Name"].default_value = f"rd_{i}"
        weight = calc("SUBTRACT", 1.0, calc("ABSOLUTE", calc("SUBTRACT", at, i)), clamp=True)
        total = calc("MULTIPLY_ADD", weight, a.outputs["Attribute"], total)
    mix = g.nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    ln(total, mix.inputs[0])
    a, b = [x for x in mix.inputs if x.type == "RGBA"]
    a.default_value, b.default_value = (*low, 1), (*high, 1)
    st = g.nodes.new("GeometryNodeStoreNamedAttribute")
    st.data_type, st.domain = "FLOAT_COLOR", "POINT"
    st.inputs["Name"].default_value = "tint"
    ln(g.nodes.new("NodeGroupInput").outputs[0], st.inputs["Geometry"])
    ln(next(x for x in mix.outputs if x.type == "RGBA"), st.inputs["Value"])
    ln(st.outputs[0], g.nodes.new("NodeGroupOutput").inputs[0])
    o.modifiers.new("Micro Pattern", "NODES").node_group = g


# ---------------------------------------------------------------- swarms

def _axis_quat(axis, angle):
    angle = np.broadcast_to(angle, len(axis))
    return np.concatenate((np.cos(angle / 2)[:, None], axis * np.sin(angle / 2)[:, None]), 1)


def _quat_mul(a, b):
    w1, x1, y1, z1 = a.T
    w2, x2, y2, z2 = b.T
    return np.stack((w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2, w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
                     w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2, w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2), 1)


def _headed(head):
    return np.array([mathutils.Vector(h).to_track_quat("Z", "Y") for h in head])


def _apart(n, half, gap, rng):
    """Random places in a box, none closer than gap."""
    out, k = np.empty((n, 3)), 0
    for p in (rng.random((max(n * 60, 3000), 3)) * 2 - 1) * half:
        if k == 0 or ((out[:k] - p) ** 2).sum(1).min() >= gap * gap:
            out[k] = p
            k += 1
            if k == n:
                return out
    raise OpError(f"only {k} of {n} fit without touching; lower count or widen region_um")


def _hard_moves(p, move, half, gap, rng):
    """Move each ball unless it would hit another; the walls reflect."""
    p, hit = p.copy(), np.zeros(len(p), bool)
    x = np.mod(p + move + half, 4 * half)
    want = np.where(x > 2 * half, 4 * half - x, x) - half
    for i in rng.permutation(len(p)):
        d = ((p - want[i]) ** 2).sum(1)
        d[i] = np.inf
        if d.min() >= gap * gap:
            p[i] = want[i]
        else:
            hit[i] = True
    return p, hit


def _flow_plan(count, half, bound, speed, t, rng):
    """Lanes along X through a round tube. Every lane keeps one speed, so nothing can collide."""
    tube, w = float(min(half[1], half[2])), 2.04 * bound
    k = int(tube / w * 1.2) + 2
    lanes = np.array([(w * (i + 0.5 * (j % 2)), w * j * math.sqrt(3) / 2) for i in range(-k, k + 1) for j in range(-k, k + 1)])
    lanes = lanes[np.hypot(*lanes.T) + bound <= tube]
    per = int(2 * half[0] / w)
    if len(lanes) * per < count:
        raise OpError(f"at most {len(lanes) * per} fit in this tube without touching; lower count or widen region_um")
    slots = rng.permutation(len(lanes) * per)[:count]
    lane, pitch = lanes[slots % len(lanes)], 2 * half[0] / per
    x0 = (slots // len(lanes) + 0.5) * pitch + rng.uniform(-0.5, 0.5, count) * (pitch - w)
    r = np.hypot(*lane.T)
    vel = speed * (1 - (r / tube) ** 2)  # Poiseuille: fastest in the middle, still at the wall
    x = x0[:, None] + vel[:, None] * t
    turns = np.floor(x / (2 * half[0]))
    if np.abs(np.diff(x, axis=1)).max(initial=0) > half[0]:
        raise OpError("things cross more than half the region between keys; lower speed_um_s, seconds_per_second or key_every")
    pos = np.stack((x - (2 * turns + 1) * half[0], np.repeat(lane[:, :1], len(t), 1), np.repeat(lane[:, 1:], len(t), 1)), -1)
    # they tumble with the shear: faster near the wall
    q0, axis = _norm(rng.normal(size=(count, 4))), _directions(count, rng)
    quat = np.stack([_quat_mul(_axis_quat(axis, speed * r / tube ** 2 * tt), q0) for tt in t], 1)
    return pos, quat, np.diff(turns, axis=1) > 0, float(vel.max()), len(lanes)


MOTIONS = {"still": set(), "brownian": {"temperature_c", "viscosity_mpa_s", "seconds_per_second", "frames", "key_every"},
           "flow": {"speed_um_s", "seconds_per_second", "frames", "key_every"}, "swim": {"speed_um_s", "seconds_per_second", "frames", "key_every"}}


def op_micro_swarm(args):
    src = _mesh_obj(args, "object")
    name = _name(args)
    if len(name) > 50:
        raise OpError("name must be at most 50 characters")
    if bpy.data.collections.get(name):
        raise OpError(f"a collection named {name!r} already exists")
    count = _int(args, "count", 100, 1, MAX_COPIES)
    motion = _choice(args, "motion", "brownian", tuple(MOTIONS))
    extra = (set(args) & set().union(*MOTIONS.values())) - MOTIONS[motion]
    if extra:
        raise OpError(f"motion {motion} does not take {', '.join(sorted(extra))}")
    u = _unit()
    half = np.array(_vec(args, "region_um", [100, 100, 100], 1e-4, 1e6)) / u / 2
    seed = _int(args, "seed", 0, 0, 2**31 - 1)
    loc = np.array(_vec(args, "location", [0, 0, 0]))
    temp = _num(args, "temperature_c", 25, 0, 100) + 273.15
    visc = _num(args, "viscosity_mpa_s", 0.89, 0.01, 1e5) * 1e-3
    pace = _num(args, "seconds_per_second", 1.0, 1e-9, 1e6)
    speed = _num(args, "speed_um_s", 25 if motion == "swim" else 100, 0.001, 1e6)
    step = _int(args, "key_every", 2, 1, 50)
    if motion == "still":
        fa = fb = _scene().frame_current
    else:
        fa, fb = _frames(args)
    times = np.array(sorted(set(range(fa, fb + 1, step)) | {fb}))
    keyed = None
    if motion == "flow":  # worked out on every frame, so a cell that starts again at the entrance does so on time
        every = np.arange(fa, fb + 1)
        times, keyed = every, np.isin(every, times)
    _budget(count * len(times) * 7, "keyframe values", MAX_KEY_VALUES)
    if src.data.shape_keys:
        raise OpError(f"{src.name} has shape keys; its copies would all move alike")
    co = _coords(src.data) * np.array(src.scale)
    if len(co) == 0:
        raise OpError(f"{src.name} has no vertices")
    centre = (co.max(0) + co.min(0)) / 2
    bound = float(np.linalg.norm(co - centre, axis=1).max())
    if (half <= bound).any():
        raise OpError(f"region_um must be wider than the object ({2 * bound * u:g} µm across)")
    t = (times - fa) / (_scene().render.fps / _scene().render.fps_base) * pace  # real seconds
    rng = np.random.default_rng(seed)
    out, jump = {}, None
    if motion == "flow":
        pos, quat, jump, top, lanes = _flow_plan(count, half, bound, speed / u, t, rng)
        out = {"fastest_um_s": round(top * u, 6), "lanes": lanes}
    else:
        p, q, head = _apart(count, half - bound, 2.02 * bound, rng), _norm(rng.normal(size=(count, 4))), _directions(count, rng)
        if motion == "brownian":
            src.data.calc_loop_triangles()
            tri = np.empty(len(src.data.loop_triangles) * 3, dtype=np.int32)
            src.data.loop_triangles.foreach_get("vertices", tri)
            vol = abs(_volume(co - centre, tri.reshape(-1, 3)))
            a = ((3 * vol / (4 * math.pi)) ** (1 / 3) if vol > 1e-3 * bound ** 3 else bound) * u  # a ball of the same volume
            D = BOLTZMANN * temp / (6 * math.pi * visc * a * 1e-6) * 1e12  # Stokes-Einstein, µm²/s
            Dr = BOLTZMANN * temp / (8 * math.pi * visc * (a * 1e-6) ** 3)
            out = {"diffusion_um2_s": float(f"{D:.6g}"), "ball_radius": _length_text(a)}
        elif motion == "swim":
            q, out = _headed(head), {"speed_um_s": speed}
        pos, quat, blocked = [p], [q], 0
        for i, dt in enumerate(np.diff(t)):
            if motion == "brownian":
                move = rng.normal(0, math.sqrt(2 * D * dt) / u, (count, 3))
                turn = rng.normal(0, math.sqrt(2 * Dr * dt), (count, 3))
                q = _quat_mul(_axis_quat(_norm(turn), np.linalg.norm(turn, axis=1)), q)
            else:  # run and tumble: straight runs of about a second, then a new heading
                tumble = rng.random(count) < 1 - math.exp(-dt)
                head[tumble] = _norm(head[tumble] * 0.4 + _directions(int(tumble.sum()), rng))
                wall = np.abs(p + head * speed / u * dt) > half - bound
                head = np.where(wall, -head, head)
                move = head * speed / u * dt
            p, hit = _hard_moves(p, move, half - bound, 2.0 * bound, rng)
            blocked += int(hit.sum())
            if motion == "swim":
                q = _headed(head)
                head[hit] = _directions(int(hit.sum()), rng)
            pos.append(p)
            quat.append(q)
            if i % 20 == 0:
                progress(f"swarm: key {i} of {len(t)}")
        pos, quat = np.stack(pos, 1), np.stack(quat, 1)
        if motion != "still":
            out["blocked_moves"] = round(blocked / (count * (len(t) - 1)), 5)
    for i in range(1, quat.shape[1]):  # neighbouring keys must take the short way round
        quat[(quat[:, i] * quat[:, i - 1]).sum(1) < 0, i] *= -1
    col = bpy.data.collections.new(name)
    _scene().collection.children.link(col)
    for i in range(count):
        o = bpy.data.objects.new(f"{name}.{i + 1:04d}", src.data)
        o["micro_kind"] = "swarm"
        o.scale = src.scale
        o.rotation_mode = "QUATERNION"
        # the source's origin may be off its middle: turn about the middle
        p = pos[i] + loc - np.array([mathutils.Quaternion(x) @ mathutils.Vector(centre) for x in quat[i]])
        o.location, o.rotation_quaternion = p[0], quat[i, 0]
        col.objects.link(o)
        if motion != "still":
            if jump is None:
                _write_keys(o, times, p, quat[i])
            else:
                keep = keyed | np.append(jump[i], False) | np.append(False, jump[i])
                _write_keys(o, times[keep], p[keep], quat[i][keep], np.append(jump[i], False)[keep][:-1])
    return {"collection": name, "count": count, "motion": motion, "frames": None if motion == "still" else [fa, fb], "scale": _scale(),
            "bounding_diameter": _length_text(2 * bound * u), **out}


def _write_keys(o, times, pos, quat, jump=None):
    o.keyframe_insert("location", frame=int(times[0]))
    o.keyframe_insert("rotation_quaternion", frame=int(times[0]))
    modes = bpy.types.Keyframe.bl_rna.properties["interpolation"].enum_items
    for fc in _fcurves(o):
        place = fc.data_path == "location"
        kp = fc.keyframe_points
        kp.add(len(times) - len(kp))
        kp.foreach_set("co", np.stack((times, (pos if place else quat)[:, fc.array_index]), 1).astype(np.float32).ravel())
        mode = np.full(len(times), modes["LINEAR"].value, dtype=np.int32)
        if jump is not None and place:
            mode[:-1][jump] = modes["CONSTANT"].value  # leave at one end, come back at the other
        kp.foreach_set("interpolation", mode)
        fc.update()


# ---------------------------------------------------------------- zoom

def op_micro_zoom(args):
    sc = _scene()
    cam = sc.camera
    if cam is None or cam.type != "CAMERA" or cam.data.type != "PERSP":
        raise OpError("the zoom needs a perspective scene camera; micro_stage makes one")
    a, b = _num(args, "from_um", None, 1e-4, 1e7), _num(args, "to_um", None, 1e-4, 1e7)
    fa, fb = _frames(args)
    u = _unit()
    if abs(a / b - 1) < 1e-6:
        raise OpError("from_um and to_um are the same")
    if abs(math.log10(a / b)) > 6:
        raise OpError("one zoom can cover at most a million times; chain two shots")
    if min(a, b) / u < 1e-3:
        raise OpError(f"{min(a, b):g} µm is under 0.001 scene units at {u:g} µm per unit; Blender's numbers are too coarse there")
    if "target" in args and "object" in args:
        raise OpError("give target or object, not both")
    bpy.context.view_layer.update()
    if "object" in args:
        o = _obj(_name(args, "object"))
        target = o.matrix_world @ (sum((mathutils.Vector(x) for x in o.bound_box), mathutils.Vector()) / 8)
    else:
        target = mathutils.Vector(_vec(args, "target", [0, 0, 0]))
    turn = math.radians(_num(args, "orbit_deg", 0, -720, 720))
    away = cam.matrix_world.translation - target
    if away.length < 1e-9 or cam.parent is not None or cam.constraints:
        raise OpError("the camera must be free (no parent or constraints) and away from the target")
    away.normalize()
    data = cam.data
    wide = 2 * math.tan(data.angle_x / 2)
    moves, optics = ("location", "rotation_quaternion"), ("clip_start", "clip_end", "dof.focus_distance", "dof.aperture_fstop")
    _forget(cam, lambda p: p.startswith("rotation") or p == "location")
    _forget(data, lambda p: p in optics)
    # keep the same share of the picture sharp all the way in
    stop0, dist0 = data.dof.aperture_fstop, data.dof.focus_distance or 1
    cam.rotation_mode = "QUATERNION"
    hidden = False
    for n in ("Micro Scale Bar", "Micro Scale Text"):
        x = bpy.data.objects.get(n)
        if x is not None:  # its number would be wrong once the view changes
            x.hide_render = x.hide_viewport = hidden = True
    last = None
    for f in range(fa, fb + 1):
        t = (f - fa) / (fb - fa)
        dist = a * (b / a) ** t / u / wide  # the same magnification every frame
        way = mathutils.Quaternion((0, 0, 1), turn * t) @ away
        q = (-way).to_track_quat("-Z", "Y")
        if last is not None and q.dot(last) < 0:
            q.negate()
        last = q
        cam.location, cam.rotation_quaternion = target + way * dist, q
        data.clip_start, data.clip_end = max(1e-6, dist / 100), max(dist * 1000, 10)
        data.dof.focus_distance, data.dof.aperture_fstop = dist, min(max(stop0 * dist0 / dist, 1e-5), 1e6)
        for path in moves:
            cam.keyframe_insert(path, frame=f)
        for path in optics:
            data.keyframe_insert(path, frame=f)
    _interp(cam, "LINEAR", lambda p: p in moves)
    _interp(data, "LINEAR", lambda p: p in optics)
    sc.frame_set(sc.frame_current)
    return {"camera": cam.name, "frames": [fa, fb], "field": [_length_text(a), _length_text(b)], "magnification": round(max(a, b) / min(a, b), 6),
            "zoom_per_frame": round((a / b) ** (1 / (fb - fa)), 6), "scale_bar_hidden": hidden}


# ---------------------------------------------------------------- report

def op_micro_info(args):
    sc = _scene()
    rows, swarms, more = [], {}, 0
    for o in _micro_objects():
        if o["micro_kind"] == "swarm":
            key = o.name.rsplit(".", 1)[0]
            swarms[key] = swarms.get(key, 0) + 1
        elif len(rows) >= 100:
            more += 1
        else:
            me = o.data
            e = np.empty(len(me.loops), dtype=np.int32)
            me.loops.foreach_get("edge_index", e)
            size = _dims(me) * np.array(o.matrix_world.to_scale()) * _unit()
            rows.append({"name": o.name, "kind": o["micro_kind"], **_size(size), "vertices": len(me.vertices),
                         "open_edges": int((np.bincount(e, minlength=len(me.edges)) == 1).sum()), "growable": "birth" in me.attributes,
                         "facts": {k[6:]: (v[:60] if isinstance(v, str) else v) for k, v in o.items() if k.startswith("micro_") and k != "micro_kind"}})
    out = {"scale": _scale(), "scale_set": UNIT_KEY in sc, "field": _length_text(sc.get(FIELD_KEY, 100.0)), "look": _look(), "objects": rows, "swarms": swarms}
    if more:
        out["not_listed"] = more
    return out


OPS = {
    "micro_stage": op_micro_stage,
    "cell_new": op_cell_new,
    "tissue_new": op_tissue_new,
    "cell_divide": op_cell_divide,
    "virus_new": op_virus_new,
    "dna_new": op_dna_new,
    "crystal_new": op_crystal_new,
    "crystal_lattice": op_crystal_lattice,
    "snowflake_new": op_snowflake_new,
    "fibre_new": op_fibre_new,
    "branch_new": op_branch_new,
    "pattern_grow": op_pattern_grow,
    "micro_grow": op_micro_grow,
    "micro_swarm": op_micro_swarm,
    "micro_zoom": op_micro_zoom,
    "micro_info": op_micro_info,
}
