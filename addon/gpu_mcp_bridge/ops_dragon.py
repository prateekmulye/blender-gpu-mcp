"""A two-coloured dragon for close-ups: sculpted body, face with lids and jaw,
skin wings that billow, and a rig. dragon_fly.py makes it perform."""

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
        ob.modifiers.new("Armature", "ARMATURE").object = rig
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
    g = _Nodes(name)
    rest = g.attr("rest_place", True)
    fine = g.attr("fine")
    size = g.ramp(fine, 0, 1, 19.0, 38.0)
    stretch = g.n("ShaderNodeVectorMath", {0: rest, 1: (1.0, 0.72, 1.0)}, operation="MULTIPLY").outputs[0]
    cell = g.n("ShaderNodeTexVoronoi", {"Vector": stretch, "Scale": size, "Randomness": 0.55}, feature="F1")
    edge = g.n("ShaderNodeTexVoronoi", {"Vector": stretch, "Scale": size, "Randomness": 0.55}, feature="DISTANCE_TO_EDGE").outputs[0]
    line = g.ramp(edge, 0.0, 0.16)
    noise = g.n("ShaderNodeTexNoise", {"Vector": rest, "Scale": 2.3, "Detail": 4.0}).outputs[0]
    belly = g.ramp(g.math("ADD", g.attr("belly"), g.math("MULTIPLY", g.math("SUBTRACT", noise, 0.5), 0.35)), 0.32, 0.62)
    tone = g.n("ShaderNodeSeparateColor", {0: cell.outputs["Color"]}).outputs[0]
    top = g.mix(g.math("MULTIPLY", tone, 0.75), _shade(back, 0.55), _shade(back, 1.5))
    top = g.mix(g.ramp(noise, 0.45, 0.75, 0, 0.45), top, _shade((back[2] * .5, back[1] * 1.3, back[2] * 1.25), 1.0))
    # belly plates: wide soft bands across
    y = g.n("ShaderNodeSeparateXYZ", {0: rest}).outputs[1]
    band = g.math("PINGPONG", g.math("MULTIPLY", y, 7.5), 0.5)
    plate = g.ramp(band, 0.02, 0.16)
    low = g.mix(plate, _shade(front, 0.42), front)
    low = g.mix(g.ramp(tone, 0, 1, 0, 0.18), low, (1, .9, .7))
    col = g.mix(belly, g.mix(line, _shade(back, 0.22), top), low)
    col = g.mix(g.attr("mouth"), col, (0.20, 0.025, 0.03))
    rim = g.n("ShaderNodeLayerWeight", {"Blend": 0.35}).outputs["Facing"]
    col = g.mix(g.math("MULTIPLY", g.ramp(rim, 0.45, 1.0, 0, 0.5), g.math("SUBTRACT", 1.0, belly)), col, _shade((back[0] * 4 + .05, back[1] * 2.2 + .1, back[2] * 2 + .15), 1))
    h = g.math("ADD", g.math("MULTIPLY", line, g.math("SUBTRACT", 1.0, belly)), g.math("MULTIPLY", plate, belly))
    bump = g.n("ShaderNodeBump", {"Height": h, "Strength": 0.42, "Distance": 0.012}).outputs[0]
    rough = g.math("ADD", 0.30, g.math("MULTIPLY", tone, 0.18))
    p = g.n("ShaderNodeBsdfPrincipled", {"Base Color": col, "Roughness": rough, "Normal": bump, "Coat Weight": 0.15, "Coat Roughness": 0.25,
                                        "Subsurface Weight": 0.06, "Subsurface Scale": 0.03})
    return g.end(p.outputs[0])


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
    col = g.mix(g.ramp(ring, 0.0, 0.35, 0.35, 0.0), col, _shade(dark, 0.5))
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
    cut = ds.HEAD[1] + .10
    big = ds.solid((0, -3.46, -1.40), (2.62, 5.10, .98), step)
    v, f = big.surface(lambda p: p[:, 1] > cut - step)
    small = ds.solid((0, ds.HEAD[1] - 1.26 * ds.HS, .30), (.42, cut + .10, 1.16), head_step)
    hv, hf = small.surface(lambda p: p[:, 1] < cut + step)
    return (v, f), (hv, hf)


def op_dragon_new(args):
    name = _name(args)
    size = _num(args, "length", 9.5, 0.05, 500) / 9.5
    back = _vec(args, "color", [0.012, 0.085, 0.13, 1], 0, 1, 4)
    front = _vec(args, "second_color", [0.82, 0.40, 0.09, 1], 0, 1, 4)
    detail = _num(args, "detail", 1.0, 0.25, 2.0)
    loc = _vec(args, "location", [0, 0, 0])
    for n in (name, f"{name} Body", f"{name} Wings"):
        if n in bpy.data.objects:
            raise OpError(f"an object named {n} already exists")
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
    web = _membrane(f"{name} Wing Skin", back, front)
    eye = _eye(f"{name} Eye", (.80, .30, .03))
    tooth, tongue = _plain(f"{name} Teeth", (.85, .78, .62), .3, .1), _plain(f"{name} Tongue", (.45, .07, .08), .3, .2)
    mats = [skin, horn, web, eye, tooth, tongue]

    m = _Mesh()
    (v, f), (hv, hf) = _body(.024 / detail, .0115 / detail)
    for p, q in ((v, f), (hv, hf)):
        w, belly, limb, skull = ds.body_weights(p)
        fz = (p[:, 2] - ds.HEAD[2]) / ds.HS
        ff = ds.forward(p[:, 1])
        inside = skull * (ff > .26) * (np.abs(p[:, 0]) / ds.HS < .09) * ds.smooth(fz - ds.mouth_line(ff), .012, .002)
        m.add(p, q, 0, w, belly=belly, fine=np.maximum(skull, ds.smooth(p[:, 1], -2.2, -3.2) * .5), mouth=inside)
    jv, jf = ds._jaw_solid(.0115 / detail).surface()
    fz, ff = (jv[:, 2] - ds.HEAD[2]) / ds.HS, ds.forward(jv[:, 1])
    m.add(jv, jf, 0, "jaw", belly=np.ones(len(jv)) * .8, fine=np.ones(len(jv)),
          mouth=ds.smooth(fz - ds.mouth_line(ff), -.012, -.004) * (np.abs(jv[:, 0]) / ds.HS < .062) * (ff > .30))
    for path, r, bone in ds.horns():
        n = len(path)
        p, q, u = ds.tube(path, r * (1 - np.linspace(0, 1, n) ** 1.6 * .97), 12)
        m.add(p, q, 1, bone, along=u)
    # claws
    for s, k in ((".L", 1), (".R", -1)):
        for which, foot in ((0, "arm.foot"), (1, "leg.foot")):
            for q in ds.toes(which):
                d = q[2] - q[1]
                path = ds.bend([q[2] - d * .15, q[2] + d * .30 + A(0, 0, -.015), q[2] + d * .48 + A(0, 0, -.085)], 10) * A(k, 1, 1)
                p, fc, u = ds.tube(path, .031 * (1 - np.linspace(0, 1, 10) ** 1.5 * .95), 8)
                m.add(p, fc, 1, foot + s, along=u * .6)
        # teeth: small, and only the upper ones show when the mouth is shut
        for i, ft in enumerate(np.linspace(.52, .955, 9)):
            wide = float(np.interp(ft, [.35, .60, .85, .97], [.108, .078, .070, .048]))
            long_ = .040 if i == 7 else .017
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
        p, fc, u = ds.tube(path, .011 * (1 - np.linspace(0, 1, 40) * .9), 8)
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
        zc, up = float(ds._curve(np.array([y]), 1)[0]), float(ds._curve(np.array([y]), 3)[0])
        n, k2 = 9, 7
        u, t = (x.ravel() for x in np.meshgrid(np.linspace(0, 1, n), np.linspace(0, 1, k2), indexing="ij"))
        yy = y + long_ * ((t - .5) * (1 - u ** 1.5 * .95) + .62 * u ** 1.3)
        ground = ds._curve(yy, 1) + ds._curve(yy, 3) + .02
        zz = ground * (1 - u) + (zc + up) * u - .035 + tall * u
        for sx in (1, -1):
            x = sx * .017 * (1 - u) * np.sin(np.pi * np.clip(t, .02, .98)) ** .5
            p = np.stack([x, yy, zz], -1)
            w, *_ = ds.body_weights(np.stack([0 * yy, np.full_like(yy, y), np.full_like(yy, zc + up)], -1))
            m.add(p, ds.grid_faces(n, k2)[::1] if sx > 0 else [q[::-1] for q in ds.grid_faces(n, k2)], 2, w, edge=.02 + .5 * u ** .8)
    # tail leaf
    for sx in (1, -1):
        n, k2 = 22, 7
        u, t = (x.ravel() for x in np.meshgrid(np.linspace(0, 1, n), np.linspace(0, 1, k2), indexing="ij"))
        wide = .40 * np.sin(np.pi * u ** .75) ** .8 * (1 - .12 * np.abs(np.sin(5 * np.pi * u)))
        p = np.stack([sx * t * wide, 4.05 + 1.30 * u + .28 * t * u, -.06 + .02 * t], -1)
        w = ds.chain_weights(np.clip((p[:, 1] - 3.74) / (5.05 - 3.74), 0, 1), np.array([0, .49, 1.0]), ["tail.6", "tail.7"])
        m.add(p, ds.grid_faces(n, k2) if sx < 0 else [q[::-1] for q in ds.grid_faces(n, k2)], 2, w, edge=.02 + t * .4)
    body = m.make(f"{name} Body", mats, rig)

    # wings: bones of the fingers, then the skin with its billow
    m, load, loadn = _Mesh(), [], []
    for s, k in ((".L", 1), (".R", -1)):
        skins, fingers = ds.wing_skin(k)
        for p, fc, w, edge, ld in skins:
            m.add(p, fc, 0, w, edge=edge)
            load.append(ld)
        for i, path in enumerate(fingers):
            u = np.linspace(0, 1, len(path))
            p, fc, u2 = ds.tube(path * A(k, 1, 1), (.040, .034, .032, .032)[i] * (1 - .82 * u) * (1 + .35 * np.exp(-((u - .38) / .03) ** 2) + .25 * np.exp(-((u - .70) / .03) ** 2)), 8)
            m.add(p, fc, 1, ds.chain_weights(u2, np.array([0, .38, .70, 1]), [f"finger{i + 1}.{j}{s}" for j in (1, 2, 3)]), belly=np.zeros(len(p)), fine=np.full(len(p), .3), mouth=np.zeros(len(p)))
            load.append(np.zeros(len(p)))
        c = ds.WING["wrist"]
        path = ds.bend([c + A(-.02, .0, .0), c + A(-.04, -.16, .03), c + A(-.10, -.27, -.03)], 10) * A(k, 1, 1)
        p, fc, u = ds.tube(path, .036 * (1 - np.linspace(0, 1, 10) ** 1.5 * .95), 8)
        m.add(p, fc, 2, "wing.fore" + s, along=u * .6)
        load.append(np.zeros(len(p)))
    wings = m.make(f"{name} Wings", [web, skin, horn], rig)
    load = np.concatenate(load)
    wings.shape_key_add(name="Basis", from_mix=False)
    co = np.concatenate(m.v)
    side = co[:, 0] > 0
    for n_, sel in (("Billow.L", side), ("Billow.R", ~side)):
        sk = wings.shape_key_add(name=n_, from_mix=False)
        q = co.copy()
        q[:, 2] += load * sel
        sk.data.foreach_set("co", q.astype("f").ravel())
        sk.slider_min = -1.5; sk.slider_max = 1.5
    for ob in (body, wings):
        ob.modifiers["Armature"].use_deform_preserve_volume = False
    rig.scale = (size,) * 3
    rig.location = loc
    rig[KEY] = json.dumps({"version": 1, "length": size * 9.5, "span": size * 10.4})
    for b in rig.pose.bones:
        b.rotation_mode = "QUATERNION"
    view.update()
    return {"armature": rig.name, "objects": [body.name, wings.name], "length_m": round(size * 9.5, 2), "wingspan_m": round(size * 10.4, 2),
            "vertices": len(body.data.vertices) + len(wings.data.vertices), "bones": len(arm.bones)}


# ------------------------------------------------------------------- fish

def _fish_mesh(name, long_, col):
    """A flying fish: slim, blue above and silver below, with long side fins. Faces -Y."""
    m = _Mesh()
    n, k = 34, 18
    u = np.linspace(0, 1, n)
    hi = .100 * np.sin(np.pi * np.clip(u, .012, .985) ** .62) ** .75 * (1 - .55 * u) + .010
    wide = hi * .72
    q = np.arange(k) / k * 2 * np.pi
    co = np.stack([np.outer(wide, np.sin(q)), np.repeat((u - .45)[:, None], k, 1), np.outer(hi, np.cos(q)) + .008 * np.sin(np.pi * u)[:, None]], -1).reshape(-1, 3)
    i, j = np.meshgrid(np.arange(n - 1), np.arange(k), indexing="ij")
    f = np.stack([i * k + j, i * k + (j + 1) % k, (i + 1) * k + (j + 1) % k, (i + 1) * k + j], -1).reshape(-1, 4)[:, ::-1].tolist()
    f += [list(range(k)), [(n - 1) * k + x for x in range(k)][::-1]]
    m.add(co, f, 0, "fish", low=-np.outer(np.ones(n), np.cos(q)).ravel(), at=np.repeat(u, k))

    def fin(corner, mat, a, b):
        g1, g2 = 9, 6
        s_, t_ = (x.ravel() for x in np.meshgrid(np.linspace(0, 1, g1), np.linspace(0, 1, g2), indexing="ij"))
        c = [np.asarray(x, float) for x in corner]
        p = (c[0] * (1 - t_)[:, None] + c[1] * t_[:, None]) * (1 - s_)[:, None] + (c[2] * (1 - t_)[:, None] + c[3] * t_[:, None]) * s_[:, None]
        m.add(p, ds.grid_faces(g1, g2), mat, "fish", low=np.zeros(len(p)), at=s_)
    for x in (1, -1):
        fin([(x * .05, -.22, .0), (x * .055, -.10, -.02), (x * .44, -.04, .13), (x * .30, .12, .09)], 1, 0, 0)   # flying fins
        fin([(x * .03, .16, -.04), (x * .03, .22, -.04), (x * .15, .25, -.07), (x * .10, .31, -.06)], 1, 0, 0)
    fin([(0, .50, .012), (0, .54, 0), (0, .70, .15), (0, .60, .10)], 1, 0, 0)
    fin([(0, .50, -.012), (0, .54, 0), (0, .75, -.20), (0, .62, -.12)], 1, 0, 0)
    fin([(0, .10, .07), (0, .26, .05), (0, .20, .15), (0, .30, .11)], 1, 0, 0)
    for x in (1, -1):
        c = A(x * .046, -.375, .018)
        p, fc, d = _ball(c, .021, 20, 12)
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
            q[(np.abs(co[:, 0]) > .078)] = [0, at + .05, 0]
        k.data.foreach_set("co", (q * long_).astype("f").ravel())
    ob.rotation_mode = "QUATERNION"
    return ob


# ------------------------------------------------------------- the performance

def _key(ob, name, curves, frames):
    """curves: {(path, index): values}. Replaces only the action this tool made."""
    from .ops_motion import _curve, _new_action
    old = bpy.data.actions.get(name)
    if old is not None:
        bpy.data.actions.remove(old)
    idt = "OBJECT" if isinstance(ob, bpy.types.Object) else "KEY"
    act, slot, bag = _new_action(name, idt, ob.name)
    for (path, i), v in curves.items():
        group = path.split('"')[1] if '"' in path else "Move"
        _curve(bag, path, i, group, frames, np.asarray(v, float))
    ad = ob.animation_data or ob.animation_data_create()
    ad.action, ad.action_slot = act, slot
    return act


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
    return [(float(r["t"]), float(r.get("take", 1.0)), r["do"] if what == "wings" else r) for r in rows]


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
    way = args.get("path") or []
    if len(way) < 2:
        raise OpError("path needs at least two points: {t, at}")
    for r in args.get("wings", []):
        if r.get("do") not in dm.WINGS:
            raise OpError(f"wings can do {', '.join(dm.WINGS)}; not {r.get('do')}")
    score = {"path": [(float(p["t"]), p["at"]) for p in way], "wings": _times(args.get("wings") or [{"t": 0, "do": "cruise"}], "wings"),
             "head": _times(args.get("head") or [{"t": 0, "do": "ahead"}], "head"), "blink": args.get("blink", []), "water": args.get("water_level", 0.0)}
    if way[0]["t"] > 0 or way[-1]["t"] < seconds:
        raise OpError("the path must cover the whole time, from t 0 to seconds")
    for k in ("afloat", "hold", "eyes"):
        if args.get(k):
            score[k] = [(float(r["t"]), float(r.get("take", 1)), float(r["to"])) for r in args[k]]
    if args.get("face"):
        score["face"] = [(float(r["t"]), float(r["yaw"])) for r in args["face"]]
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
            c = float(j["caught"])
            score["head"] += [(c - .85, .55, {"do": "track", "at": p1.tolist()}), (c - .36, .36, {"do": "bite", "at": p1.tolist()})]
            score["jaw"].append((c + .03, 34, .42))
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
    wings = bpy.data.objects.get(f"{rig.name} Wings")
    if wings:
        _key(wings.data.shape_keys, f"{rig.name} Billow", {(f'key_blocks["Billow{s}"].value', 0): out["billow"] for s in (".L", ".R")}, frames)
    t = np.arange(F) / fps
    made, col = [], rig.users_collection[0]
    mouth = dm.mouth_point(out, size)
    facing = out["G"]["head"]
    contacts = []
    for r in args.get("fish", []):
        n = r["name"]
        long_ = float(r.get("length", .6))
        ob = bpy.data.objects.get(n) or _fish_new(n, long_, r.get("color", [.03, .13, .30]), col)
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
            a = [(out["pos"][f"arm.foot{s}"] + np.einsum("fij,j->fi", out["G"][f"arm.foot{s}"], (ds.ARM[3] - ds.ARM[2]) * A(k, 1, 1) * size * 1.35)) for s, k in ((".L", 1), (".R", -1))]
            C = out["G"]["chest"]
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
        made.append({"name": n, **({"mouth_misses_by_cm": round(100 * r["_miss"], 1)} if "_miss" in r else {})})
    rig[KEY] = json.dumps({**json.loads(rig[KEY]), "score": args})
    if scene.frame_end < frames[-1]:
        scene.frame_end = int(frames[-1])
    bpy.context.view_layer.update()
    a = np.linalg.norm(np.gradient(np.gradient(out["path"], 1 / fps, axis=0), 1 / fps, axis=0), axis=1)
    return {"dragon": rig.name, "frames": [int(frames[0]), int(frames[-1])], "fish": made, "splashes": contacts,
            "speed_m_s": [round(float(out["speed"].min()), 1), round(float(out["speed"].max()), 1)], "most_lean_deg": round(float(np.abs(out["lean"]).max()), 1),
            "most_pull_g": round(float(a.max() / dm.G), 2), "head_off_target_cm": round(100 * float(out["neck_miss"].max()), 1)}


OPS = {"dragon_new": op_dragon_new, "dragon_act": op_dragon_act}
