"""A long, wingless dragon in two colours for close-ups: sculpted body, face with lids and jaw,
antlers, mane, whiskers and a rig, and the score that makes it swim through air and water."""

import json
import math

import bpy
import numpy as np
from mathutils import Vector

from . import dragon_motion as dm
from . import dragon_shape as ds
from . import motion_math as mm
from .ops import OpError, _int, _name, _num, _obj, _scene, _vec

KEY = "bgmcp_dragon"
FISH = "bgmcp_fish"      # on a fish: the dragon it was made for
KEYS = "bgmcp_keys"      # on an action: this tool wrote its keys
A = ds.A


class _Mesh:
    """Collects parts, then makes one object of them."""

    def __init__(self):
        self.v, self.f, self.mat, self.w, self.attr, self.count = [], [], [], {}, {}, 0

    def add(self, verts, faces, mat, weights, **attrs):
        """weights: a bone name, or {bone: value per point}."""
        verts, base, n = np.asarray(verts, float), self.count, len(verts)
        self.v.append(verts)
        self.f += [[int(i) + base for i in f] for f in faces]
        self.mat += [mat] * len(faces)
        for k, x in ({weights: np.ones(n)} if isinstance(weights, str) else weights).items():
            self.w.setdefault(k, []).append((base, np.broadcast_to(x, n)))
        for k, x in attrs.items():
            self.attr.setdefault(k, []).append((base, np.asarray(x, float)))
        self.count += n

    def make(self, name, mats, rig, sharp=()):
        me = bpy.data.meshes.new(name)
        co = np.concatenate(self.v)
        me.from_pydata(co.tolist(), [], self.f)
        for m in mats:
            me.materials.append(m)
        me.polygons.foreach_set("material_index", self.mat)
        me.shade_smooth()
        rest = me.attributes.new("rest_place", "FLOAT_VECTOR", "POINT")
        rest.data.foreach_set("vector", co.astype("f").ravel())
        for k, parts in self.attr.items():
            x = np.zeros(self.count, "f")
            for base, vals in parts:
                x[base:base + len(vals)] = vals
            me.attributes.new(k, "FLOAT", "POINT").data.foreach_set("value", x)
        ob = bpy.data.objects.new(name, me)
        rig.users_collection[0].objects.link(ob)
        total = np.zeros(self.count)
        for parts in self.w.values():
            for base, x in parts:
                total[base:base + len(x)] += x
        for bone, parts in self.w.items():
            g = ob.vertex_groups.new(name=bone)
            for base, x in parts:
                q = np.round(x / np.maximum(total[base:base + len(x)], 1e-9), 3)
                for val in np.unique(q[q > 0.004]):
                    g.add((np.nonzero(q == val)[0] + base).tolist(), float(val), "REPLACE")
        ob.parent = rig
        a = ob.modifiers.new("Armature", "ARMATURE")
        a.object, a.use_deform_preserve_volume = rig, True
        return ob


# -------------------------------------------------------------- materials

class _Nodes:
    def __init__(self, name):
        m = bpy.data.materials.new(name)
        if m.node_tree is None:
            m.use_nodes = True
        self.m, self.t = m, m.node_tree
        self.t.nodes.clear()
        self.x = 0

    def n(self, kind, inputs=(), **props):
        q = self.t.nodes.new(kind)
        q.location = (self.x, 0); self.x += 190
        for k, v in props.items():
            setattr(q, k, v)
        for k, v in dict(inputs).items():
            s = q.inputs[k]
            if hasattr(v, "bl_idname") and hasattr(v, "is_output"):
                self.t.links.new(v, s)
            else:
                s.default_value = v
        return q

    def attr(self, name, vec=False):
        return self.n("ShaderNodeAttribute", attribute_name=name).outputs["Vector" if vec else "Fac"]

    def math(self, op, a, b=0.0, c=0.0):
        q = self.n("ShaderNodeMath", {0: a, 1: b, 2: c}, operation=op)
        return q.outputs[0]

    def ramp(self, x, lo, hi, a=0.0, b=1.0):
        return self.n("ShaderNodeMapRange", {"Value": x, "From Min": lo, "From Max": hi, "To Min": a, "To Max": b}, interpolation_type="SMOOTHSTEP").outputs[0]

    def mix(self, f, a, b, blend="MIX"):
        q = self.n("ShaderNodeMix", data_type="RGBA", blend_type=blend)
        for i, v in ((0, f), (6, a), (7, b)):
            if hasattr(v, "is_output"):
                self.t.links.new(v, q.inputs[i])
            else:
                q.inputs[i].default_value = v if i == 0 else tuple(v)[:3] + (1,)
        return q.outputs[2]

    def end(self, shader):
        self.n("ShaderNodeOutputMaterial", {"Surface": shader})
        return self.m


def _shade(c, k):
    return tuple(min(1, x * k) for x in c[:3])


def _skin(name, back, front):
    """Carp scales in rows on the body, small plates on head and legs, wide plates on the belly."""
    g = _Nodes(name)
    rest = g.attr("rest_place", True)
    head = g.attr("fine")
    # rows of overlapping scales: each covers the next row toward the tail
    row, around = g.attr("rows"), g.attr("around")
    r0, f = g.math("FLOOR", row), g.math("FRACT", row)
    odd = g.math("MULTIPLY", g.math("PINGPONG", r0, 1.0), 0.5)
    dx = g.math("SUBTRACT", g.math("FRACT", g.math("ADD", around, odd)), 0.5)

    def far(x, y):
        return g.math("SQRT", g.math("ADD", g.math("MULTIPLY", x, x), g.math("POWER", g.math("MULTIPLY", y, 0.25), 2.0)))
    own = far(dx, f)
    other = far(g.math("SUBTRACT", g.math("ABSOLUTE", dx), 0.5), g.math("ADD", f, 1.0))
    mine = g.math("LESS_THAN", own, 0.5)
    d = g.math("ADD", g.math("MULTIPLY", own, mine), g.math("MULTIPLY", other, g.math("SUBTRACT", 1.0, mine)))
    side = g.math("GREATER_THAN", dx, 0.0)
    column = g.math("FLOOR", g.math("ADD", g.math("ADD", around, odd), g.math("MULTIPLY", g.math("SUBTRACT", 1.0, mine), g.math("SUBTRACT", side, 0.5))))
    which = g.n("ShaderNodeCombineXYZ", {0: column, 1: g.math("SUBTRACT", r0, g.math("SUBTRACT", 1.0, mine))}).outputs[0]
    tone_c = g.n("ShaderNodeTexWhiteNoise", {"Vector": which}, noise_dimensions="3D").outputs[0]
    rim_c = g.ramp(d, 0.36, 0.47)
    # small plates
    size = g.ramp(head, 0, 1, 7.5, 15.0)
    cell = g.n("ShaderNodeTexVoronoi", {"Vector": rest, "Scale": size, "Randomness": 0.6}, feature="F1")
    edge = g.n("ShaderNodeTexVoronoi", {"Vector": rest, "Scale": size, "Randomness": 0.6}, feature="DISTANCE_TO_EDGE").outputs[0]
    line = g.ramp(edge, 0.0, 0.14)
    tone_v = g.n("ShaderNodeSeparateColor", {0: cell.outputs["Color"]}).outputs[0]
    carp = g.attr("carp")
    noise = g.n("ShaderNodeTexNoise", {"Vector": rest, "Scale": 1.1, "Detail": 4.0}).outputs[0]
    belly = g.ramp(g.math("ADD", g.attr("belly"), g.math("MULTIPLY", g.math("SUBTRACT", noise, 0.5), 0.18)), 0.40, 0.56)
    skin = g.mix(noise, _shade(back, 0.55), (back[0] * .6, back[1] * 1.25, back[2] * 1.1))
    top_c = g.mix(tone_c, _shade(back, 0.40), _shade((back[0], back[1] * 1.2, back[2] * 1.1), 1.05))
    top_c = g.mix(g.ramp(d, 0.0, 0.42, 0.0, 0.55), top_c, _shade((back[0], back[1] * 1.6, back[2] * 1.2), 1.15))
    top_c = g.mix(g.math("MULTIPLY", rim_c, 0.62), top_c, _shade(front, 0.75))
    top_v = g.mix(line, _shade(back, 0.25), g.mix(tone_v, skin, _shade(back, 1.8)))
    top = g.mix(carp, top_v, top_c)
    band = g.math("PINGPONG", g.math("MULTIPLY", row, 0.25), 0.5)
    plate = g.ramp(band, 0.02, 0.12)
    low = g.mix(plate, _shade(front, 0.35), g.mix(g.ramp(noise, .3, .7), front, _shade((1, .78, .42), .85)))
    col = g.mix(belly, top, low)
    col = g.mix(g.attr("mouth"), col, (0.20, 0.025, 0.03))
    # a scale stands up toward its rim, then drops to the one it lies on
    lift = g.math("SUBTRACT", g.math("MULTIPLY", d, 1.6), g.math("MULTIPLY", g.ramp(d, 0.44, 0.50), 0.7))
    h = g.math("ADD", g.math("MULTIPLY", lift, carp), g.math("MULTIPLY", line, g.math("SUBTRACT", 1.0, carp)))
    h = g.math("ADD", g.math("MULTIPLY", h, g.math("SUBTRACT", 1.0, belly)), g.math("MULTIPLY", plate, belly))
    bump = g.n("ShaderNodeBump", {"Height": h, "Strength": 0.55, "Distance": 0.03}).outputs[0]
    gold = g.math("MULTIPLY", g.math("MULTIPLY", rim_c, carp), g.math("SUBTRACT", 1.0, belly))
    p = g.n("ShaderNodeBsdfPrincipled", {"Base Color": col, "Roughness": g.math("ADD", 0.26, g.math("MULTIPLY", tone_v, 0.12)), "Normal": bump,
                                        "Metallic": g.math("MULTIPLY", gold, 0.6), "Coat Weight": 0.3, "Coat Roughness": 0.2})
    return g.end(p.outputs[0])


def _hair(name, root, tip):
    """Mane: fine strands along every lock."""
    g = _Nodes(name)
    u, a, r = g.attr("along"), g.attr("across"), g.attr("lock")
    strand = g.n("ShaderNodeTexNoise", {"Vector": g.n("ShaderNodeCombineXYZ", {0: g.math("MULTIPLY", a, 26.0), 1: g.math("MULTIPLY", u, 2.2), 2: g.math("MULTIPLY", r, 91.0)}).outputs[0],
                                        "Scale": 1.0, "Detail": 3.0}).outputs[0]
    col = g.mix(g.ramp(g.math("ADD", u, g.math("MULTIPLY", g.math("SUBTRACT", r, 0.5), 0.35)), 0.0, 0.75), root, tip)
    col = g.mix(g.ramp(strand, 0.35, 0.62, 0.45, 0.0), col, _shade(root, 0.7))
    col = g.mix(g.ramp(strand, 0.58, 0.75, 0.0, 0.5), col, _shade((1, .86, .58), 1))
    bump = g.n("ShaderNodeBump", {"Height": strand, "Strength": 0.7, "Distance": 0.02}).outputs[0]
    p = g.n("ShaderNodeBsdfPrincipled", {"Base Color": col, "Roughness": 0.38, "Normal": bump, "Anisotropic": 0.5, "Sheen Weight": 0.3})
    q = g.n("ShaderNodeBsdfTranslucent", {"Color": col, "Normal": bump})
    return g.end(g.n("ShaderNodeMixShader", {0: 0.25, 1: p.outputs[0], 2: q.outputs[0]}).outputs[0])


def _membrane(name, back, front):
    g = _Nodes(name)
    rest, edge = g.attr("rest_place", True), g.attr("edge")
    noise = g.n("ShaderNodeTexNoise", {"Vector": rest, "Scale": 3.0, "Detail": 6.0, "Roughness": 0.6}).outputs[0]
    vein = g.n("ShaderNodeTexVoronoi", {"Vector": g.n("ShaderNodeVectorMath", {0: rest, 1: (1.0, .45, 1.0)}, operation="MULTIPLY").outputs[0], "Scale": 11.0}, feature="DISTANCE_TO_EDGE").outputs[0]
    vein = g.ramp(vein, 0.0, 0.07)
    col = g.mix(g.ramp(noise, 0.3, 0.7), _shade(front, 0.62), front)
    col = g.mix(g.ramp(vein, 0, 1, 0.22, 0.0), col, _shade((front[0], front[1] * .45, front[2] * .5), .55))
    col = g.mix(g.ramp(g.math("ADD", edge, g.math("MULTIPLY", g.math("SUBTRACT", noise, .5), .12)), 0.16, 0.0), col, _shade(back, 0.9))
    bump = g.n("ShaderNodeBump", {"Height": g.math("ADD", vein, noise), "Strength": 0.25, "Distance": 0.01}).outputs[0]
    p = g.n("ShaderNodeBsdfPrincipled", {"Base Color": col, "Roughness": 0.45, "Normal": bump})
    q = g.n("ShaderNodeBsdfTranslucent", {"Color": g.mix(1.0, col, (1, .72, .5), "MULTIPLY"), "Normal": bump})
    return g.end(g.n("ShaderNodeMixShader", {0: 0.42, 1: p.outputs[0], 2: q.outputs[0]}).outputs[0])


def _horn(name, dark, light):
    g = _Nodes(name)
    u = g.attr("along")
    ring = g.math("PINGPONG", g.math("MULTIPLY", u, 22.0), 0.5)
    col = g.mix(g.ramp(u, 0.05, 0.95), dark, light)
    col = g.mix(g.ramp(ring, 0.0, 0.35, 0.16, 0.0), col, _shade(dark, 0.5))
    bump = g.n("ShaderNodeBump", {"Height": ring, "Strength": 0.35, "Distance": 0.008}).outputs[0]
    return g.end(g.n("ShaderNodeBsdfPrincipled", {"Base Color": col, "Roughness": 0.32, "Normal": bump}).outputs[0])


def _eye(name, iris):
    g = _Nodes(name)
    a, b = g.attr("gaze_x"), g.attr("gaze_z")
    r = g.math("SQRT", g.math("ADD", g.math("MULTIPLY", a, a), g.math("MULTIPLY", b, b)))
    slit = g.math("SQRT", g.math("ADD", g.math("POWER", g.math("DIVIDE", a, 0.15), 2.0), g.math("POWER", g.math("DIVIDE", b, 0.40), 2.0)))
    col = g.mix(g.ramp(r, 0.12, 0.56), _shade((1, .85, .35), 1), iris)
    col = g.mix(g.ramp(r, 0.54, 0.66), col, (0.02, 0.012, 0.01))
    col = g.mix(g.ramp(slit, 1.12, 0.92), col, (0.002, 0.002, 0.003))
    return g.end(g.n("ShaderNodeBsdfPrincipled", {"Base Color": col, "Roughness": 0.05, "Coat Weight": 1.0, "Coat Roughness": 0.02,
                                                  "Emission Color": col, "Emission Strength": 0.18}).outputs[0])


def _plain(name, col, rough=0.4, sss=0.0):
    g = _Nodes(name)
    return g.end(g.n("ShaderNodeBsdfPrincipled", {"Base Color": tuple(col[:3]) + (1,), "Roughness": rough, "Subsurface Weight": sss}).outputs[0])


# ------------------------------------------------------------------ build

def _ball(c, r, n=40, m=24):
    """A ball with its poles along the look direction, for the eye."""
    v = []
    for i in range(m + 1):
        t = math.pi * i / m
        for j in range(n):
            q = 2 * math.pi * j / n
            v.append((math.sin(t) * math.cos(q), -math.cos(t), math.sin(t) * math.sin(q)))
    f = [[i * n + j, i * n + (j + 1) % n, (i + 1) * n + (j + 1) % n, (i + 1) * n + j] for i in range(m) for j in range(n)]
    return np.array(v) * r + c, f, np.array(v)


def _lid(side, upper):
    """Half a shell round the eye, open edge along the look; the bone turns it shut."""
    n, m, r = 25, 13, .0665 * ds.HS
    ajar = math.radians(30 if upper else 36)
    look = A(.74, -.67, 0) * A(side, 1, 1)
    out = A(look[1], -look[0], 0) * side  # along the slit
    v = []
    for i in range(n):
        a = math.pi * i / (n - 1)              # from one corner of the eye to the other
        for j in range(m):
            b = ajar + math.pi * 0.52 * j / (m - 1)   # from the open edge up and back
            d = math.cos(a) * out + math.sin(a) * (math.cos(b) * look + math.sin(b) * A(0, 0, 1 if upper else -1))
            v.append(d * r * (1 + .10 * math.sin(a) * max(0, 1 - j / 1.5)))
    f = ds.grid_faces(n, m)
    return np.array(v) + ds.EYE * A(side, 1, 1), f if (side > 0) != upper else [x[::-1] for x in f]


def _body(step, head_step):
    """Skin of trunk and limbs, and of the head in finer steps."""
    cut = ds.HEAD[1] + .16
    big = ds.solid((0, -3.62, -1.72), (1.12, 20.9, .72), step)
    v, f = big.surface(lambda p: p[:, 1] > cut - step)
    small = ds.solid((0, ds.HEAD[1] - 1.02 * ds.HS, -.34 * ds.HS), (.34 * ds.HS, cut + .16, .34 * ds.HS), head_step)
    hv, hf = small.surface(lambda p: p[:, 1] < cut + step)
    return (v, f), (hv, hf)


def _in_air(mat, air):
    """Puts the mist and haze of the mountains between the camera and this material, so that it fades as they do."""
    from .ops_mountains import _air, _haze
    nt = mat.node_tree
    end = next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output)
    link = end.inputs["Surface"].links[0]
    q = nt.nodes.new("ShaderNodeGroup")
    q.node_tree = _haze(air[0])
    q.location = end.location
    end.location.x += 220
    _air(q, *air[1:])
    came = link.from_socket
    nt.links.new(came, q.inputs["Shader"])
    nt.links.new(q.outputs[0], end.inputs["Surface"])


def op_dragon_new(args):
    name = _name({"name": args.get("name") or "Dragon"})
    size = _num(args, "length", 26, 0.1, 1000) / 26
    back = _vec(args, "color", [0.012, 0.085, 0.13, 1], 0, 1, 4)
    front = _vec(args, "second_color", [0.82, 0.40, 0.09, 1], 0, 1, 4)
    detail = _num(args, "detail", 1.0, 0.25, 2.0)
    loc = _vec(args, "location", [0, 0, 0])
    for n in (name, f"{name} Body", f"{name} Mane"):
        if n in bpy.data.objects:
            raise OpError(f"an object named {n} already exists")
    air = None
    if args.get("air_of"):
        from .ops_mountains import _air_of
        air = _air_of(args["air_of"])
        air[3] = 9000.0                          # as the great peak: something this large is seen from afar
    scene = _scene()
    col = bpy.data.collections.new(name)
    scene.collection.children.link(col)
    arm = bpy.data.armatures.new(name)
    rig = bpy.data.objects.new(name, arm)
    col.objects.link(rig)
    view = bpy.context.view_layer
    was, chosen = view.objects.active, [o for o in view.objects if o.select_get()]
    view.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    for n, h, t, parent in ds.bones():
        b = arm.edit_bones.new(n)
        b.head, b.tail = h, t
        b.roll = 0
        if parent:
            b.parent = arm.edit_bones[parent]
    bpy.ops.object.mode_set(mode="OBJECT")
    for o in chosen:
        o.select_set(True)
    view.objects.active = was
    arm.display_type = "STICK"
    rig.show_in_front = True

    skin = _skin(f"{name} Skin", back, front)
    horn = _horn(f"{name} Horn", (.055, .035, .03), (.75, .55, .30))
    web = _membrane(f"{name} Fins", back, front)
    eye = _eye(f"{name} Eye", (.80, .30, .03))
    tooth, tongue = _plain(f"{name} Teeth", (.85, .78, .62), .3, .1), _plain(f"{name} Tongue", (.45, .07, .08), .3, .2)
    mats = [skin, horn, web, eye, tooth, tongue]

    m = _Mesh()
    (v, f), (hv, hf) = _body(.036 / detail, .0175 / detail)
    for p, q in ((v, f), (hv, hf)):
        w, belly, limb, skull = ds.body_weights(p)
        fz = (p[:, 2] - ds.HEAD[2]) / ds.HS
        ff = ds.forward(p[:, 1])
        inside = skull * (ff > .26) * (np.abs(p[:, 0]) / ds.HS < .09) * ds.smooth(fz - ds.mouth_line(ff), .012, .002)
        around, rows = ds.scale_place(p)
        m.add(p, q, 0, w, belly=belly, fine=skull, mouth=inside, carp=(1 - skull) * (1 - ds.smooth(limb, .15, .6)), around=around, rows=rows)
    jv, jf = ds._jaw_solid(.0175 / detail).surface()
    fz, ff = (jv[:, 2] - ds.HEAD[2]) / ds.HS, ds.forward(jv[:, 1])
    m.add(jv, jf, 0, "jaw", belly=np.ones(len(jv)) * .8, fine=np.ones(len(jv)),
          mouth=ds.smooth(fz - ds.mouth_line(ff), -.012, -.004) * (np.abs(jv[:, 0]) / ds.HS < .062) * (ff > .30))
    for k_, (path, r, bone) in enumerate(ds.horns()):
        n = len(path)
        p, q, u = ds.tube(path, r * (1 - np.linspace(0, 1, n) ** 1.6 * .97), 12)
        m.add(p, q, 1, bone, along=.15 + .85 * u if k_ % 5 == 0 else .55 + .45 * u)
    # claws
    for s, k in ((".L", 1), (".R", -1)):
        for which, foot in ((0, "arm.foot"), (1, "leg.foot")):
            for q in ds.toes(which):
                d = q[2] - q[1]
                path = ds.bend([q[2] - d * .15, q[2] + d * .42 + A(0, 0, -.02), q[2] + d * .72 + A(0, 0, -.15)], 10) * A(k, 1, 1)
                p, fc, u = ds.tube(path, .050 * (1 - np.linspace(0, 1, 10) ** 1.5 * .95), 8)
                m.add(p, fc, 1, foot + s, along=u * .6)
        # teeth: small, and only the upper ones show when the mouth is shut
        for i, ft in enumerate(np.linspace(.55, .95, 7)):
            wide = float(np.interp(ft, [.35, .60, .85, .97], [.108, .078, .070, .048]))
            long_ = .036 if i == 5 else .017
            root = ds.head_point(k * wide * .80, ft, float(ds.mouth_line(ft)) + .012)
            p, fc, _ = ds.tube(np.linspace(root, root + A(0, .004, -(long_ + .012) * ds.HS), 6), .0075 * ds.HS * (1 - np.linspace(0, 1, 6) ** 1.6 * .9), 7)
            m.add(p, fc, 4, "head")
            root = ds.head_point(k * wide * .66, ft - .025, float(ds.mouth_line(ft)) - .020)
            p, fc, _ = ds.tube(np.linspace(root, root + A(0, .002, .026 * ds.HS), 6), .0065 * ds.HS * (1 - np.linspace(0, 1, 6) ** 1.6 * .9), 7)
            m.add(p, fc, 4, "jaw")
        # eye, lids, whisker, ear
        c = ds.EYE * A(k, 1, 1)
        p, fc, d = _ball(c, .0610 * ds.HS)
        ang = math.radians(48) * k
        look = A(math.sin(ang), -math.cos(ang), 0)
        p = (p - c) @ np.array([[math.cos(ang), math.sin(ang), 0], [-math.sin(ang), math.cos(ang), 0], [0, 0, 1]]) + c
        front_ = (-d[:, 1] > 0)
        m.add(p, fc, 3, "eye" + s, gaze_x=np.where(front_, d[:, 0], 9), gaze_z=np.where(front_, d[:, 2], 9))
        for up, bone in ((True, "lid"), (False, "lowlid")):
            p, fc = _lid(k, up)
            m.add(p, fc, 0, bone + s, belly=np.zeros(len(p)), fine=np.ones(len(p)), mouth=np.zeros(len(p)))
        path = ds.bend(ds.WHISKER, 40) * A(k, 1, 1)
        p, fc, u = ds.tube(path, .030 * (1 - np.linspace(0, 1, 40) * .92), 8)
        m.add(p, fc, 1, ds.chain_weights(u, np.linspace(0, 1, 5), [f"whisker.{i}{s}" for i in (1, 2, 3, 4)]), along=.35 + .65 * u)
        # the ear: a small fin with three ribs
        n, mm_ = 14, 11
        u, t = (x.ravel() for x in np.meshgrid(np.linspace(0, 1, n), np.linspace(0, 1, mm_), indexing="ij"))
        rim = .34 * (1 - .22 * np.abs(np.sin(3 * np.pi * t))) * (.55 + .45 * np.sin(np.pi * (.25 + .6 * t)))
        a_ = np.radians(-28 + 78 * t)
        base = ds.head_point(.142, .02, .03)
        p = base + ds.HS * u[:, None] * rim[:, None] * np.stack([np.full_like(t, .62) + .25 * u, np.cos(a_), np.sin(a_)], -1) + ds.HS * np.stack([0 * t, 0 * t, .06 * (t - .4)], -1)
        m.add(p * A(k, 1, 1), ds.grid_faces(n, mm_), 2, {"ear" + s: ds.smooth(u, -.1, .25), "head": 1 - ds.smooth(u, -.1, .25)}, edge=np.abs(np.sin(3 * np.pi * t)) * .3 * u + .02)
    # tongue
    n = 14
    path = np.array([ds.head_point(0, x, float(ds.mouth_line(x)) - .022) for x in np.linspace(.22, .84, n)])
    p, fc, _ = ds.tube(path, .050 * ds.HS * np.sin(np.linspace(.9, 3.0, n)) ** .5, 12, flat=.32)
    m.add(p, fc, 5, "jaw")
    # plates down the back, soft at the base
    for y, tall, long_ in ds.back_fins():
        n, k2 = 9, 7
        u, t = (x.ravel() for x in np.meshgrid(np.linspace(0, 1, n), np.linspace(0, 1, k2), indexing="ij"))
        yy = y + long_ * ((t - .5) * (1 - u ** 1.6 * .95) + .85 * u ** 1.5)
        zz = (ds._curve(yy, 1) + ds._curve(yy, 3)) * (1 - u) + (ds._curve(np.full(1, y + .85 * long_ * .3), 3)) * u - .04 + tall * u
        for sx in (1, -1):
            x = sx * .035 * (1 - u) * np.sin(np.pi * np.clip(t, .02, .98)) ** .5
            p = np.stack([x, yy, zz], -1)
            m.add(p, ds.grid_faces(n, k2) if sx > 0 else [q[::-1] for q in ds.grid_faces(n, k2)], 2, ds.spine_weights(y + (yy - y) * .5), edge=.02 + .5 * u ** .8)
    body = m.make(f"{name} Body", mats, rig)

    # the mane, on its own so that it can be hidden or combed by hand
    m = _Mesh()
    for i, (path, wide, flat, bone, side) in enumerate(ds.locks()):
        n = len(path)
        u = np.linspace(0, 1, n)
        p, fc, along = ds.tube(path, wide * (.45 + .9 * np.sin(np.pi * u ** .8) ** .8) * (1 - u ** 3) + .001, 9, flat=flat)
        across = np.tile(np.arange(9) / 9, n)
        if bone == "tail":
            w = ds.spine_weights(np.minimum(path[:, 1], 20.7).repeat(9))
        elif bone in ds.CHAINS:
            b = [f"{bone}.{k}" + ("" if not side else ".L" if side > 0 else ".R") for k in (1, 2, 3)]
            w = ds.chain_weights(along, np.array([.10, .40, .70, 1.0]), b)
            hold = ds.smooth(along, .02, .22)
            w = {**{k: x * hold for k, x in w.items()}, "jaw" if bone.startswith("beard") else "head": 1 - hold}
        else:
            w = bone
        m.add(p, fc, 0, w, along=along, across=across, lock=np.full(len(p), (i * .618) % 1))
    mane = m.make(f"{name} Mane", [_hair(f"{name} Mane", _shade((front[0], front[1] * .72, front[2] * .6), .80), _shade((front[0] * 1.15, front[1] * 1.75, front[2] * 4.2), 1.0))], rig)
    rig.scale = (size,) * 3
    for m in {m for o in (body, mane) for m in o.data.materials}:
        for n in m.node_tree.nodes:
            if n.type == "BUMP":        # its height is in world meters: a big dragon needs deeper scales to show any
                n.inputs["Distance"].default_value *= size
        if air:
            _in_air(m, air)
    rig.location = loc
    rig[KEY] = json.dumps({"version": 1, "length": size * 26})
    for b in rig.pose.bones:
        b.rotation_mode = "QUATERNION"
    view.update()
    return {"armature": rig.name, "objects": [body.name, mane.name], "length_m": round(size * 26, 2),
            "vertices": len(body.data.vertices) + len(mane.data.vertices), "bones": len(arm.bones)}


# ------------------------------------------------------------------- fish

def _fish_mesh(name, long_, col):
    """A flying fish: a full round body, a forked tail, and long side fins spread on their rays. Faces -Y."""
    m = _Mesh()
    n, k = 60, 28
    u = np.linspace(0, 1, n) ** 1.25
    at = [0, .02, .06, .14, .28, .42, .58, .74, .88, .95, 1]

    def soft(v):
        c = ds.bend([A(x, y, 0) for x, y in zip(at, v)], 200)
        return np.interp(u, c[:, 0], c[:, 1])
    hi, wide = soft([.004, .026, .050, .077, .096, .097, .080, .055, .033, .030, .034]), soft([.004, .022, .041, .062, .074, .073, .058, .038, .020, .013, .006])
    y = u - .45
    q = np.arange(k) / k * 2 * np.pi
    co = np.stack([np.outer(wide, np.sin(q)), np.repeat(y[:, None], k, 1), np.outer(hi, np.cos(q))], -1).reshape(-1, 3)
    i, j = np.meshgrid(np.arange(n - 1), np.arange(k), indexing="ij")
    f = np.stack([i * k + j, i * k + (j + 1) % k, (i + 1) * k + (j + 1) % k, (i + 1) * k + j], -1).reshape(-1, 4)[:, ::-1].tolist()
    f += [list(range(k)), [(n - 1) * k + x for x in range(k)][::-1]]
    m.add(co, f, 0, "fish", low=-np.outer(np.ones(n), np.cos(q)).ravel(), at=np.repeat(u, k))

    def fin(root, tips, rays, bow=0.0, side=1):
        """A skin between a short root and a rounded outline; every other row stands up a little, as rays do."""
        g1, g2 = 14, rays * 4 + 1
        s_, t_ = np.meshgrid(np.linspace(0, 1, g1), np.linspace(0, 1, g2), indexing="ij")
        a, b = (np.asarray(x, float) for x in root)
        edge = ds.bend([np.asarray(x, float) for x in tips], g2)
        base = a * (1 - t_[..., None]) + b * t_[..., None]
        p = base + (edge[None] - base) * s_[..., None]
        out = np.cross(b - a, edge[g2 // 2] - a)
        out /= np.linalg.norm(out)
        p += out * (bow * np.sin(np.pi * s_) + .0035 * np.cos(2 * np.pi * rays * t_) * np.sin(np.pi * np.clip(s_, .03, .97)))[..., None]
        p = (p * A(side, 1, 1)).reshape(-1, 3)
        m.add(p, ds.grid_faces(g1, g2), 1, "fish", low=np.zeros(len(p)), at=s_.ravel())
    for x in (1, -1):
        fin([(.058, -.235, .030), (.062, -.150, -.022)], [(.40, -.115, .130), (.47, -.030, .135), (.455, .060, .120), (.36, .120, .090), (.22, .110, .045), (.10, .030, -.005)], 9, .022, x)
        fin([(.040, .130, -.060), (.036, .185, -.055)], [(.13, .215, -.105), (.150, .255, -.100), (.10, .275, -.080), (.045, .240, -.058)], 5, .006, x)
    for up, long1 in ((1, .185), (-1, .235)):                        # the forked tail, longer below
        fin([(0, .525, .030 * up), (0, .545, 0)], [(0, .640, long1 * .72 * up), (0, .725, long1 * up), (0, .715, long1 * .80 * up), (0, .640, long1 * .36 * up), (0, .605, 0)], 6)
    fin([(0, .120, .083), (0, .300, .052)], [(0, .180, .165), (0, .230, .160), (0, .300, .110), (0, .350, .078)], 6)
    fin([(0, .200, -.074), (0, .330, -.046)], [(0, .255, -.125), (0, .300, -.120), (0, .345, -.090), (0, .365, -.066)], 5)
    for x in (1, -1):
        c = A(x * .040, -.374, .016)
        p, fc, d = _ball(c, .020, 20, 12)
        m.add(p, fc, 2, "fish", low=np.zeros(len(p)), at=np.zeros(len(p)))
    return m


def _fish_new(name, long_, top, collection):
    g = _Nodes(f"{name} Skin")
    low = g.ramp(g.attr("low"), -.35, .30)
    rest = g.attr("rest_place", True)
    cell = g.n("ShaderNodeTexVoronoi", {"Vector": rest, "Scale": 42.0, "Randomness": .3}, feature="DISTANCE_TO_EDGE").outputs[0]
    col = g.mix(low, tuple(top[:3]), (.86, .88, .90))
    col = g.mix(g.ramp(cell, 0, .12, .45, 0), col, _shade(top, .4))
    skin = g.end(g.n("ShaderNodeBsdfPrincipled", {"Base Color": col, "Metallic": .45, "Roughness": .22, "Coat Weight": .6}).outputs[0])
    g = _Nodes(f"{name} Fins")
    c = _shade(top, 2.2)
    p, q = g.n("ShaderNodeBsdfPrincipled", {"Base Color": tuple(c) + (1,), "Roughness": .25}), g.n("ShaderNodeBsdfTranslucent", {"Color": tuple(c) + (1,)})
    fins = g.end(g.n("ShaderNodeMixShader", {0: .5, 1: p.outputs[0], 2: q.outputs[0]}).outputs[0])
    m = _fish_mesh(name, long_, top)
    me = bpy.data.meshes.new(name)
    co = np.concatenate(m.v)
    me.from_pydata((co * long_).tolist(), [], m.f)
    for x in (skin, fins, _plain(f"{name} Eye", (.01, .01, .012), .05)):
        me.materials.append(x)
    me.polygons.foreach_set("material_index", m.mat)
    me.shade_smooth()
    me.attributes.new("rest_place", "FLOAT_VECTOR", "POINT").data.foreach_set("vector", co.astype("f").ravel())
    for k, parts in m.attr.items():
        x = np.concatenate([v for _, v in parts]).astype("f")
        me.attributes.new(k, "FLOAT", "POINT").data.foreach_set("value", x)
    ob = bpy.data.objects.new(name, me)
    collection.objects.link(ob)
    ob.shape_key_add(name="Basis", from_mix=False)
    y = co[:, 1]
    bend = ob.shape_key_add(name="Bend", from_mix=False)
    q = co.copy()
    q[:, 0] += .26 * np.clip(y + .1, 0, None) ** 1.6 + .05 * np.clip(-y - .1, 0, None)
    bend.data.foreach_set("co", (q * long_).astype("f").ravel())
    bend.slider_min = -1.5; bend.slider_max = 1.5
    for i, at in enumerate((-.24, -.02, .20)):  # what is left after each bite
        k = ob.shape_key_add(name=f"Bite {i + 1}", from_mix=False)
        q = co.copy()
        edge = at + .035 * np.sin(co[:, 2] * 70) + .02 * np.sin(co[:, 0] * 90)
        gone = y < edge
        q[gone, 1] = edge[gone]
        q[gone, 0] *= .55
        q[gone, 2] *= .75
        if i:
            q[(np.abs(co[:, 0]) > .078) & (y < .13)] = [0, at + .05, 0]
        k.data.foreach_set("co", (q * long_).astype("f").ravel())
    for k in ob.data.shape_keys.key_blocks[1:]:
        k.value = 0                              # Blender adds them fully on
    ob.rotation_mode = "QUATERNION"
    return ob


# ------------------------------------------------------------- the performance

def _key(ob, name, curves, frames):
    """curves: {(path, index): values}. Replaces only an action made here; one an artist made stays in the file."""
    from .ops_motion import _curve, _new_action
    ad = ob.animation_data or ob.animation_data_create()
    before = ad.action
    if before is not None and KEYS not in before:
        before.use_fake_user = True              # nobody plays it now, so Blender would drop it on saving
    idt = "OBJECT" if isinstance(ob, bpy.types.Object) else "KEY"
    act, slot, bag = _new_action(name, idt, ob.name)
    act[KEYS] = True
    for (path, i), v in curves.items():
        group = path.split('"')[1] if '"' in path else "Move"
        _curve(bag, path, i, group, frames, np.asarray(v, float))
    ad.action, ad.action_slot = act, slot
    for old in {before, bpy.data.actions.get(name)} - {None, act}:
        if KEYS in old and not old.users:
            bpy.data.actions.remove(old)
    act.name = name
    return act


def _catch_head(rows):
    """How the head goes for a fish that is caught in the air."""
    out = []
    for r in rows or []:
        j = r.get("leap")
        if j and not j.get("missed"):
            c, at = float(j["caught"]), [float(x) for x in j["at"]]
            out += [{"t": c - .85, "take": .55, "do": "track", "at": at}, {"t": c - .36, "take": .36, "do": "bite", "at": at}]
    return out


def _own_fish(rows, rig, seconds):
    """Stops before anything changes when a fish has the name of something this tool did not make for this dragon."""
    names = [r["name"] for r in rows]
    if len(set(names)) < len(names):
        raise OpError("each fish needs its own name")
    for r in rows:
        if not r.get("leap") and not r.get("eaten"):
            raise OpError(f"fish {r['name']} needs eaten or leap")
        j = r.get("leap")
        if j:
            t0, tc = float(j["t"]), float(j["caught"])
            if not 0 <= t0 < tc or (tc > seconds and not j.get("missed")):
                raise OpError(f"fish {r['name']} must leap at 0 or later and be caught after that, within the {seconds:g} seconds")
        ob = bpy.data.objects.get(r["name"])
        if ob is None:
            continue
        if FISH not in ob:
            raise OpError(f"{ob.name} is already in the scene and is not a fish made by dragon_act; give the fish another name. Nothing was changed")
        owner = bpy.data.objects.get(str(ob[FISH]))
        if owner is not None and owner != rig:
            raise OpError(f"{ob.name} is a fish of {owner.name}; give this one another name. Nothing was changed")
        have = ob.data.shape_keys.key_blocks if ob.type == "MESH" and ob.data.shape_keys else {}
        if any(k not in have for k in ("Bend", "Bite 1", "Bite 2", "Bite 3")):
            raise OpError(f"{ob.name} was changed by hand and can no longer be bent or bitten; rename it, or give the fish another name. Nothing was changed")


def _place_curves(pos, rot, scale=None):
    out = {("location", i): pos[:, i] for i in range(3)}
    q = mm.continuous(mm.mat_to_quat(rot))
    out.update({("rotation_quaternion", i): q[:, i] for i in range(4)})
    if scale is not None:
        out.update({("scale", i): scale for i in range(3)})
    return out


def _times(rows, what):
    """[{t, take, do, ..}] -> [(t, take, value)]"""
    if not rows:
        raise OpError(f"{what} needs at least one entry")
    return [(float(r["t"]), float(r.get("take", 1.0)), r["do"] if what == "swim" else r) for r in rows]


_flown = {}     # the last flights worked out for a dragon that another one watches


def _flight_of(rig, fps, F, shift):
    """Where the bones of another dragon are at each frame, from the score it was given. Where that one
    itself watches a dragon its head is taken straight ahead, so two can watch each other."""
    if rig is None or KEY not in rig or "score" not in json.loads(rig[KEY]):
        raise OpError("follow names a dragon that has no flight yet: give that one its dragon_act first, then this one again")
    text, size = json.loads(rig[KEY])["score"], rig.scale[0]
    key = (rig.name, json.dumps(text, sort_keys=True), size, fps)
    if key not in _flown:
        n = int(round(float(text.get("seconds", 10)) * fps)) + 1
        head = [{"t": r["t"], "take": r.get("take", 1), "do": "ahead"} if r.get("follow") else r for r in text.get("head") or [{"t": 0, "do": "ahead"}]]
        score = {"path": [(float(p["t"]), p["at"]) for p in text["path"]], "swim": _times(text.get("swim") or [{"t": 0, "do": "cruise"}], "swim"),
                 "head": sorted(_times(head + _catch_head(text.get("fish")), "head"), key=lambda k: k[0]), "water": text.get("water_level", 0.0)}
        for k in ("afloat", "hold"):
            if text.get(k):
                score[k] = [(float(r["t"]), float(r.get("take", 1)), float(r["to"])) for r in text[k]]
        for old in [k for k in _flown if k[0] == rig.name]:
            del _flown[old]
        _flown[key] = dm.fly(score, fps, n, size)["pos"]
    pos = _flown[key]
    i = np.clip(np.arange(F) + shift(text), 0, len(pos["head"]) - 1)
    return {b: v[i] for b, v in pos.items()}


def _follow(args, fps, F, start):
    """Head rows that watch or bite another dragon get that dragon's place at every frame."""
    rows = []
    for r in args.get("head") or [{"t": 0, "do": "ahead"}]:
        f = r.get("follow")
        if f:
            if r["do"] not in ("track", "bite"):
                raise OpError("follow goes with track or bite")
            other = _flight_of(bpy.data.objects.get(f["dragon"]), fps, F, lambda t: start - int(t.get("frame_start", _scene().frame_start)))
            b = f.get("bone", "head")
            if b not in other:
                raise OpError(f"{f['dragon']} has no bone {b}")
            r = {**r, "at": other[b] + np.array(f.get("offset", (0, 0, 0)), float)}
        elif r["do"] in ("track", "bite") and "at" not in r:
            raise OpError(f"{r['do']} needs at or follow")
        rows.append(r)
    return rows


def op_dragon_act(args):
    rig = _obj(args.get("dragon"))
    if KEY not in rig or rig.type != "ARMATURE":
        raise OpError(f"{rig.name} is not a dragon made by dragon_new")
    scene = _scene()
    fps = scene.render.fps / scene.render.fps_base
    start = _int(args, "frame_start", scene.frame_start, -100000, 1000000)
    seconds = _num(args, "seconds", 10, .5, 600)
    F = int(round(seconds * fps)) + 1
    size = rig.scale[0]
    _own_fish(args.get("fish", []), rig, seconds)
    way = args.get("path") or []
    if len(way) < 2:
        raise OpError("path needs at least two points: {t, at}")
    for r in args.get("swim", []):
        if r.get("do") not in dm.SWIM:
            raise OpError(f"swim can be {', '.join(dm.SWIM)}; not {r.get('do')}")
    score = {"path": [(float(p["t"]), p["at"]) for p in way], "swim": _times(args.get("swim") or [{"t": 0, "do": "cruise"}], "swim"),
             "head": _times(_follow(args, fps, F, start), "head"), "blink": args.get("blink", []), "water": args.get("water_level", 0.0)}
    if way[0]["t"] > 0 or way[-1]["t"] < seconds:
        raise OpError("the path must cover the whole time, from t 0 to seconds")
    for k in ("afloat", "hold", "eyes"):
        if args.get(k):
            score[k] = [(float(r["t"]), float(r.get("take", 1)), float(r["to"])) for r in args[k]]
    score["jaw"] = [(float(r["t"]), float(r.get("open", 30)), float(r.get("before", .5))) for r in args.get("bites", [])]
    # leaping fish: the arc is set by gravity from where it leaves the water to where it is caught
    leaps = []
    for r in args.get("fish", []):
        if r.get("leap"):
            j = r["leap"]
            T = float(j["caught"]) - float(j["t"])
            p0, p1 = np.array(j["from"], float), np.array(j["at"], float)
            v0 = (p1 - p0) / T + A(0, 0, .5 * dm.G * T)
            leaps.append((r, float(j["t"]), float(j["caught"]), p0, v0))
            if j.get("missed"):
                continue
            score["jaw"].append((float(j["caught"]) + .03, 34, .42))
    score["head"] += _times(_catch_head(args.get("fish")), "head") if _catch_head(args.get("fish")) else []
    score["head"].sort(key=lambda k: k[0])
    try:
        out = dm.fly(score, fps, F, size)
    except (KeyError, ValueError) as e:
        raise OpError(f"the score can't be played: {e}")
    frames = np.arange(start, start + F)
    curves = {}
    for b in rig.data.bones:
        if b.name == "root" or b.name not in out["L"]:
            continue
        R0 = np.array(b.matrix_local.to_3x3())
        q = mm.continuous(mm.mat_to_quat(R0.T @ out["L"][b.name] @ R0))
        path = f'pose.bones["{b.name}"].rotation_quaternion'
        curves.update({(path, i): q[:, i] for i in range(4)})
    rig.rotation_mode = "QUATERNION"
    curves.update(_place_curves(out["root"], out["R"]))
    _key(rig, f"{rig.name} Flight", curves, frames)
    t = np.arange(F) / fps
    made, col = [], rig.users_collection[0]
    mouth = dm.mouth_point(out, size)
    facing = out["G"]["head"]
    contacts = []
    for r in args.get("fish", []):
        n = r["name"]
        long_ = float(r.get("length", .6))
        ob = bpy.data.objects.get(n) or _fish_new(n, long_, r.get("color", [.03, .13, .30]), col)
        ob[FISH] = rig.name
        pos, turn, scale, wag, bites = np.zeros((F, 3)), np.tile(np.eye(3), (F, 1, 1)), np.ones(F), np.zeros(F), []
        if r.get("leap"):
            _, t0, tc, p0, v0 = next(x for x in leaps if x[0] is r)
            miss = r["leap"].get("missed")
            s = np.clip(t - t0, -.6, None)
            pos = p0 + np.outer(s, v0) - np.outer(.5 * dm.G * s * s, dm.Z)
            v = v0 - np.outer(dm.G * s, dm.Z)
            y = np.degrees(np.arctan2(v[:, 0], -v[:, 1])); p = np.degrees(np.arctan2(v[:, 2], np.hypot(v[:, 0], v[:, 1])))
            turn = dm.rot(dm.Z, y) @ dm.nose_up(p * .9) @ dm.rot(dm.FWD, 14 * np.sin(2 * np.pi * 2.1 * s))
            wag = .85 * np.sin(2 * np.pi * 7 * t)
            level = score["water"]
            under = p0[2] - level
            if miss:
                back = np.argmax((s > .05) & (pos[:, 2] < level - .1)) or F - 1
                scale = np.where((t < t0 - .25) | (np.arange(F) > back + 5), 0, 1.0)
                contacts += [{"t": round(t0 + max(0, -under / max(v0[2], .1)), 3), "at": p0.round(2).tolist()}, {"t": round(back / fps, 3), "at": pos[back].round(2).tolist()}]
            else:
                gulp = float(r["leap"].get("swallowed", tc + 1.5))
                i = int(round(tc * fps))
                hold = t >= tc
                cross = facing @ dm.rot(dm.Z, np.full(F, 78.0))        # it lies across the jaws
                down_ = facing @ dm.rot(dm.Z, np.full(F, 180.0))       # then goes down head first
                u = dm.ease((t - tc - .1) / .14)
                g = dm.ease((t - gulp + .55) / .45)
                q0, q1, q2 = (mm.mat_to_quat(x) for x in (turn, cross, down_))
                q0 = np.repeat(q0[i:i + 1], F, 0)
                def mixq(a, b, w):
                    b = b * np.where(np.sum(a * b, 1) < 0, -1, 1)[:, None]
                    c = a * (1 - w)[:, None] + b * w[:, None]
                    return c / np.linalg.norm(c, axis=1, keepdims=True)
                held = mm.quat_to_mat(mixq(mixq(q0, q1, u), q2, g))
                deep = dm.mouth_point(out, size, .30, -.03)
                spot = mouth * (1 - g)[:, None] + deep * g[:, None]
                miss_by = float(np.linalg.norm(mouth[i] - pos[i]))
                pos = np.where(hold[:, None], spot + (pos[i] - mouth[i]) * (1 - dm.ease((t - tc) / .12))[:, None], pos)
                turn = np.where(hold[:, None, None], held, turn)
                wag = np.where(hold, .9 * np.exp(-(t - tc) / .7) * np.sin(2 * np.pi * 8 * t), wag)
                scale = np.where(t < t0 - .25, 0, 1 - .9 * dm.ease((t - gulp + .22) / .2)) * (t < gulp + .02)
                r["_miss"] = miss_by
                contacts.append({"t": round(t0 + max(0, -under / max(v0[2], .1)), 3), "at": p0.round(2).tolist()})
        else:  # held in the hands and eaten bite by bite
            bites = [float(x) for x in r["eaten"]]
            a = [(out["pos"][f"arm.foot{s}"] + np.einsum("fij,j->fi", out["G"][f"arm.foot{s}"], (ds.ARM[3] - ds.ARM[2]) * A(k, 1, 1) * size * 1.9)) for s, k in ((".L", 1), (".R", -1))]
            C = out["G"]["root"]
            turn = C @ dm.rot(dm.X, np.full(F, -58.0)) @ dm.rot(dm.Z, 6 * np.sin(2 * np.pi * .4 * t))
            pos = (a[0] + a[1]) / 2 + np.einsum("fij,j->fi", turn, A(0, -.10 * long_, 0))
            wag = .10 * np.sin(2 * np.pi * .8 * t)
            if len(bites) > 3:
                scale = (t < bites[3] + .04) * 1.0
        ob.rotation_mode = "QUATERNION"
        _key(ob, f"{n} Move", _place_curves(pos, turn, scale), frames)
        keys = {('key_blocks["Bend"].value', 0): wag}
        for i, b in enumerate(bites[:3]):
            on = dm.ease((t - b) / .07) * ((1 - dm.ease((t - bites[i + 1]) / .07)) if i + 1 < min(3, len(bites)) else 1)
            keys[(f'key_blocks["Bite {i + 1}"].value', 0)] = on
        _key(ob.data.shape_keys, f"{n} Bend", keys, frames)
        off = r.pop("_miss", None)
        made.append({"name": n, **({"mouth_misses_by_cm": round(100 * off, 1)} if off is not None else {}),
                     **({"note": "out of reach: catch it nearer to the chest, or let the path come closer"} if (off or 0) > .15 * max(size, .05) else {})})
    rig[KEY] = json.dumps({**json.loads(rig[KEY]), "score": args})
    if scene.frame_end < frames[-1]:
        scene.frame_end = int(frames[-1])
    bpy.context.view_layer.update()
    a = np.linalg.norm(np.gradient(np.gradient(out["path"], 1 / fps, axis=0), 1 / fps, axis=0), axis=1)
    return {"dragon": rig.name, "frames": [int(frames[0]), int(frames[-1])], "fish": made, "splashes": contacts,
            "speed_m_s": [round(float(out["speed"].min()), 1), round(float(out["speed"].max()), 1)], "most_lean_deg": round(float(np.abs(out["lean"]).max()), 1),
            "most_pull_g": round(float(a.max() / dm.G), 2), "head_off_target_cm": round(100 * float(out["neck_miss"].max()), 1)}


def _flames(name, size, reach, wide):
    """Rolling fire inside a cone: it streams along -Y, white at the root, red and torn at the end."""
    m = bpy.data.materials.new(name)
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

    def ramp(x, a, b, lo=0.0, hi=1.0):
        return n("ShaderNodeMapRange", {0: x, 1: a, 2: b, 3: lo, 4: hi}, interpolation_type="SMOOTHSTEP").outputs[0]

    def prop(k):
        return n("ShaderNodeAttribute", attribute_type="OBJECT", attribute_name=k).outputs["Fac"]
    p = n("ShaderNodeTexCoord").outputs["Object"]
    x, y, z = n("ShaderNodeSeparateXYZ", {0: p}).outputs
    along = f("DIVIDE", f("MULTIPLY", y, -1.0), reach)
    age = prop("age")
    radius = f("ADD", .16, f("MULTIPLY", f("POWER", f("MAXIMUM", along, 0.0), .85), wide - .16))
    rad = f("DIVIDE", f("SQRT", f("ADD", f("MULTIPLY", x, x), f("MULTIPLY", z, z))), radius)
    slow = f("ADD", y, f("MULTIPLY", age, reach * .95))          # the gas streams outward
    big = n("ShaderNodeTexNoise", {"Vector": n("ShaderNodeCombineXYZ", {0: x, 1: f("MULTIPLY", slow, .55), 2: z}).outputs[0], "W": f("MULTIPLY", age, .9), "Scale": .95, "Detail": 9.0, "Roughness": .66, "Distortion": .7}, noise_dimensions="4D").outputs[0]
    field = f("SUBTRACT", f("ADD", 1.0, f("MULTIPLY", f("SUBTRACT", big, .5), f("ADD", 1.6, f("MULTIPLY", along, 2.6)))), rad)
    on = f("MULTIPLY", ramp(f("ADD", along, f("MULTIPLY", f("SUBTRACT", big, .5), .5)), prop("front"), f("SUBTRACT", prop("front"), .16)),
           ramp(f("ADD", along, f("MULTIPLY", f("SUBTRACT", big, .5), .4)), prop("tail"), f("ADD", prop("tail"), .16)))
    # torn off by the same noise before the sides and the end of the mesh it burns in, or a flat cut shows
    on = f("MULTIPLY", on, f("MULTIPLY", ramp(f("ADD", along, f("MULTIPLY", f("SUBTRACT", big, .5), .7)), 1.0, .66), ramp(rad, 1.75, 1.15)))
    body = f("MULTIPLY", ramp(field, .08, .34), on)
    heat = f("MULTIPLY", f("MULTIPLY", ramp(field, .0, 1.0), f("SUBTRACT", 1.15, f("MULTIPLY", along, .55))), on)
    c = n("ShaderNodeValToRGB", {0: heat})
    e = c.color_ramp.elements
    e[0].position, e[0].color = 0.0, (.10, .008, .002, 1)
    e[1].position, e[1].color = 1.0, (1.0, .78, .38, 1)
    for at, k in ((.22, (.80, .06, .004, 1)), (.45, (1.0, .24, .02, 1)), (.70, (1.0, .46, .08, 1))):
        q = e.new(at); q.color = k
    power = f("ADD", .55, f("MULTIPLY", f("POWER", heat, 1.9), 11.0))
    thick = f("MULTIPLY", f("MULTIPLY", body, 4.2 / (size * .8)), prop("thin"))
    glow = n("ShaderNodeEmission", {0: c.outputs[0], 1: f("MULTIPLY", thick, power)}).outputs[0]
    soot = n("ShaderNodeVolumeAbsorption", {0: (.10, .07, .05, 1), 1: thick}).outputs[0]
    n("ShaderNodeOutputMaterial", {1: n("ShaderNodeAddShader", {0: glow, 1: soot}).outputs[0]})
    return m


def op_dragon_fire(args):
    """Fire from the mouth between two moments. It hangs on the head, so it follows every change of the flight."""
    rig = _obj(args.get("dragon"))
    if KEY not in rig or rig.type != "ARMATURE":
        raise OpError(f"{rig.name} is not a dragon made by dragon_new")
    scene = _scene()
    fps = scene.render.fps / scene.render.fps_base
    start = _int(args, "frame_start", scene.frame_start, -100000, 1000000)
    t0, t1 = _num(args, "from_t", 0, -1e5, 1e5), _num(args, "to_t", 2, -1e5, 1e5)
    if t1 <= t0:
        raise OpError("to_t must come after from_t")
    fade = _num(args, "fade", 0, 0, 60)
    reach, wide = _num(args, "reach", 9, .5, 60), _num(args, "wide", 1.9, .2, 20)
    name = args.get("name") or f"{rig.name} Fire"
    if name in bpy.data.objects:
        raise OpError(f"an object named {name} already exists")
    size = rig.scale[0]
    n, k = 16, 28
    u = np.linspace(0, 1, n)
    p, faces, _ = ds.tube(np.stack([0 * u, .15 - u * reach * 1.25, 0 * u], 1), (.16 + (wide - .16) * (1.25 * u) ** .85) * 1.9 + .1, k)
    me = bpy.data.meshes.new(name)
    me.from_pydata(p.tolist(), [], [list(map(int, q)) for q in faces])
    me.materials.append(_flames(name, size, reach, wide))
    ob = bpy.data.objects.new(name, me)
    col = rig.users_collection[0]
    col.objects.link(ob)
    b = rig.data.bones["head"]
    root = ds.head_point(0, .62, -.035)
    lamp = bpy.data.lights.new(f"{name} Light", "POINT")
    lamp.color, lamp.shadow_soft_size = (1.0, .42, .12), .8 * size
    lo = bpy.data.objects.new(lamp.name, lamp)
    col.objects.link(lo)
    for o, at in ((ob, root), (lo, root + A(0, -reach * .30, 0))):
        o.parent, o.parent_type, o.parent_bone = rig, "BONE", "head"
        # a child of a bone hangs on its tail; this puts it where it belongs on the dragon at rest
        tail = b.matrix_local.copy()
        tail.translation = b.tail_local
        from mathutils import Matrix
        o.matrix_parent_inverse = tail.inverted()
        o.matrix_basis = Matrix.Translation(Vector(at.tolist()))
    frames = np.arange(start + int(t0 * fps) - 2, start + int((t1 + 1.2 + fade) * fps) + 3)
    t = (frames - start) / fps
    ob["age"], ob["front"], ob["tail"], ob["thin"] = 0.0, 0.0, 0.0, 1.0
    front = 1.25 * np.clip((t - t0) / .75, 0, 1) ** .8 - .001
    tail = 1.3 * np.clip((t - t1) / (.7 + fade), 0, 1) - .2
    thin = (1 - np.clip((t - t1) / fade, 0, 1)) ** 2.5 if fade else np.ones(len(t))
    flick = 1 + .18 * np.sin(t * 41) * np.sin(t * 23) + .1 * np.sin(t * 67)
    _key(ob, f"{name} Burn", {('["age"]', 0): t - t0, ('["front"]', 0): front, ('["tail"]', 0): tail, ('["thin"]', 0): thin}, frames)
    power = _num(args, "light", 1.0, 0, 100) * 9000 * size * size
    lamp.energy = power
    _key(lo, f"{name} Light Burn", {("scale", i): np.ones(len(t)) for i in range(3)}, frames)
    on = np.clip((t - t0) / .4, 0, 1) * (thin if fade else 1 - np.clip((t - t1) / .5, 0, 1)) * flick * power
    lamp.animation_data_create()
    for fr, v in zip(frames, on):
        lamp.energy = float(v)
        lamp.keyframe_insert("energy", frame=int(fr))
    for o in (ob, lo):
        for hide, fr in ((True, frames[0] - 1), (False, frames[0]), (True, frames[-1])):
            o.hide_render = o.hide_viewport = hide
            o.keyframe_insert("hide_render", frame=int(fr)); o.keyframe_insert("hide_viewport", frame=int(fr))
    bpy.context.view_layer.update()
    return {"fire": name, "light": lo.name, "frames": [int(frames[0]), int(frames[-1])], "reach_m": round(reach * size, 1)}


OPS = {"dragon_new": op_dragon_new, "dragon_act": op_dragon_act, "dragon_fire": op_dragon_fire}
