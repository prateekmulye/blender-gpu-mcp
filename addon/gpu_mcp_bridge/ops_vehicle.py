"""Vehicles: a rig for any wheeled model (or a ready car, van or truck),
driving along a route with wheels that really roll, and traffic on city
streets and roads.

How it moves. The middle of the front axle follows the route. The back axle
is towed along behind it, so the vehicle cuts corners the way a real one
does. Each wheel turns by the distance its own hub travels, and each steered
wheel points along its own hub's path, so no wheel slides sideways or spins
on the spot. The body sits on springs: it leans out of bends, dips under the
brakes and rides over bumps. Everything is worked out in one call and written
as plain keys, so any frame renders alone and exports to a game engine.

Vehicles face -Y like the other ready characters. Numbers are meters, seconds
and radians unless a name says otherwise.
"""

import json
import math

import bmesh
import bpy
import mathutils
import numpy as np
from mathutils.bvhtree import BVHTree

from .ops import OpError, _choice, _int, _name, _num, _obj, _scene, _vec, progress
from .ops_motion import _curve, _new_action
from .ops_worlds import _bool, _pair, _points2, _smooth_path

KEY = "bgmcp_vehicle"
STEP = 0.1  # spacing along a route
MAX_FRAMES = 20_000
# length, width, height, wheelbase, wheel radius, ground clearance, height of the bonnet, belt line and boot,
# then where the bonnet ends, the roof starts and ends, and the back glass ends (shares of the length from the nose).
KINDS = {
    "car": dict(size=(4.5, 1.82, 1.45), base=2.7, wheel=0.33, clear=0.17, nose=0.68, bonnet=0.88, belt=0.94, boot=1.02, at=(0.27, 0.42, 0.72, 0.88)),
    "van": dict(size=(4.95, 1.95, 1.98), base=3.0, wheel=0.35, clear=0.2, nose=0.85, bonnet=1.08, belt=1.18, boot=1.9, at=(0.14, 0.27, 0.985, 0.995)),
    "truck": dict(size=(7.2, 2.35, 3.0), base=4.1, wheel=0.46, clear=0.42, nose=1.25, bonnet=1.42, belt=1.6, boot=2.9, at=(0.03, 0.1, 0.27, 0.275)),
}
PAINTS = ((0.55, 0.57, 0.6), (0.02, 0.022, 0.026), (0.72, 0.72, 0.7), (0.16, 0.17, 0.18), (0.33, 0.02, 0.02), (0.02, 0.07, 0.2), (0.05, 0.12, 0.08), (0.6, 0.36, 0.05))


# ---------------------------------------------------------------- the ready models

def _material(name, color, metallic=0.0, rough=0.5, coat=0.0, glow=0.0, clear=0.0):
    m = bpy.data.materials.get(name)
    if m is not None:
        return m
    m = bpy.data.materials.new(name)
    m.diffuse_color = (*color, 1)
    m.metallic, m.roughness = metallic, rough
    b = m.node_tree.nodes.get("Principled BSDF")
    for key, v in (("Base Color", (*color, 1)), ("Metallic", metallic), ("Roughness", rough), ("Coat Weight", coat), ("Transmission Weight", clear),
                   ("Emission Color", (*color, 1)), ("Emission Strength", glow)):
        b.inputs[key].default_value = v
    return m


def _looks(paint, number):
    return [_material(f"Vehicle Paint {number}", paint, 0.35, 0.32, 1.0), _material("Vehicle Glass", (0.015, 0.02, 0.025), 0.0, 0.05, 0.5),
            _material("Vehicle Trim", (0.012, 0.012, 0.013), 0.0, 0.7), _material("Vehicle Headlight", (1.0, 0.93, 0.8), 0.0, 0.2, glow=4.0),
            _material("Vehicle Tail Light", (0.6, 0.01, 0.006), 0.0, 0.25, glow=2.0), _material("Vehicle Tyre", (0.014, 0.014, 0.014), 0.0, 0.85),
            _material("Vehicle Rim", (0.5, 0.5, 0.52), 1.0, 0.28)]


def _body_mesh(name, kind, looks):
    """A smooth shell from cross-sections along the length, with wheel arches cut out of it."""
    k = KINDS[kind]
    (long, wide, high), clear = k["size"], k["clear"]
    a, b, c, d = k["at"]
    top = [(0, k["nose"]), (0.02, k["nose"] + 0.05), (a, k["bonnet"]), (b, high - 0.05), ((b + c) / 2, high), (c, high - 0.07), (d, k["boot"]), (0.985, k["boot"] - 0.03), (1, k["boot"] - 0.12)]
    cab = c if kind == "truck" else None  # the box behind a truck's cab is a second shape
    if cab:
        top = [t for t in top if t[0] <= 0.271] + [(0.275, high - 0.08), (1, high - 0.08)]
    us = np.unique(np.concatenate([np.linspace(0, 1, 41), [a, b, c, d, 0.01, 0.99]]))
    us = us[np.concatenate([[True], np.diff(us) > 0.004])]
    us[-1] = 1.0
    tops = np.interp(us, [t[0] for t in top], [t[1] for t in top])
    ends = 1 - 0.13 * np.clip(1 - us / 0.1, 0, 1) ** 2 - 0.08 * np.clip(1 - (1 - us) / 0.08, 0, 1) ** 2  # rounded in plan
    bottom = clear + 0.1 * np.clip(1 - us / 0.06, 0, 1) + 0.12 * np.clip(1 - (1 - us) / 0.08, 0, 1)
    co, rows = [], []
    for u, t, e, z0 in zip(us, tops, ends, bottom):
        half, y = wide / 2 * e, (u - 0.5) * long
        belt = min(k["belt"], t - 0.03)
        glass = max(0.0, t - belt - 0.06)
        lean = half - min(0.24 if kind == "car" else 0.12, glass * 0.42) if glass > 0 else half * 0.93
        ring = [(0.0, z0), (half * 0.86, z0), (half * 0.965, z0 + 0.07), (half, (z0 + belt) * 0.5), (half * 0.985, belt - 0.03), (half * 0.965, belt),
                (lean + (half * 0.965 - lean) * 0.12, t - max(0.05, glass * 0.1)), (lean * 0.9, t), (0.0, t + 0.02)]
        rows.append(len(co))
        co += [(x, y, z) for x, z in ring] + [(-x, y, z) for x, z in ring[-2:0:-1]]
    n = 16
    faces, look = [], []
    slope = np.gradient(tops, us * long)
    for i in range(len(us) - 1):
        mid = (us[i] + us[i + 1]) / 2
        for j in range(n):
            p, q = rows[i], rows[i + 1]
            faces.append((p + j, p + (j + 1) % n, q + (j + 1) % n, q + j))
            side, roof = j in (5, 10), j in (7, 8)
            inside = tops[i] - k["belt"] > 0.12 and tops[i + 1] - k["belt"] > 0.12
            windows = inside and b * 0.8 + a * 0.2 < mid < (c if cab else 0.93 * c + 0.07 * d) and all(abs(mid - post) > 0.012 for post in ((b + c) / 2, b))
            if kind == "van":
                windows = windows and mid < 0.62
            screen = (a < mid < b or (not cab and c < mid < d)) and abs(slope[i] + slope[i + 1]) > 0.5
            look.append(1 if (side and windows) or (roof and screen) else 2 if j in (0, 15) else 0)
    faces += [tuple(range(rows[0], rows[0] + n))[::-1], tuple(range(rows[-1], rows[-1] + n))]
    look += [2, 2 if cab else 0]
    me = bpy.data.meshes.new(name)
    me.from_pydata(co, [], faces)
    for m in looks:
        me.materials.append(m)
    me.polygons.foreach_set("material_index", look)
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me)
    bm.free()
    shell = bpy.data.objects.new(name, me)
    col = _scene().collection
    col.objects.link(shell)
    r = k["wheel"]
    bm = bmesh.new()
    for y in (-k["base"] / 2, k["base"] / 2):
        for x in (-1, 1):
            at = mathutils.Matrix.Translation((x * wide / 2, y, r)) @ mathutils.Matrix.Rotation(math.pi / 2, 4, "Y")
            bmesh.ops.create_cone(bm, cap_ends=True, segments=36, radius1=r * 1.17, radius2=r * 1.17, depth=0.62, matrix=at)
    for f in bm.faces:
        f.material_index = 2
    cut = bpy.data.meshes.new(name + " cut")
    bm.to_mesh(cut)
    bm.free()
    for m in looks:
        cut.materials.append(m)
    tool = bpy.data.objects.new(name + " cut", cut)
    col.objects.link(tool)
    mod = shell.modifiers.new("Arches", "BOOLEAN")
    mod.operation, mod.object, mod.solver = "DIFFERENCE", tool, "EXACT"
    bpy.context.view_layer.update()
    out = bpy.data.meshes.new_from_object(shell.evaluated_get(bpy.context.evaluated_depsgraph_get()))
    bpy.data.objects.remove(shell)
    bpy.data.objects.remove(tool)
    bpy.data.meshes.remove(me)
    bpy.data.meshes.remove(cut)
    # Lamps, mirrors and number plates.
    bm = bmesh.new()
    bm.from_mesh(out)

    def blob(at, size, look, round_=True):
        m = mathutils.Matrix.Translation(at) @ mathutils.Matrix.Diagonal((*size, 1))
        made = bmesh.ops.create_uvsphere(bm, u_segments=14, v_segments=8, radius=0.5, matrix=m) if round_ else bmesh.ops.create_cube(bm, size=1, matrix=m)
        for f in {f for v in made["verts"] for f in v.link_faces}:
            f.material_index = look
    zl = k["nose"] * 0.92
    for x in (-1, 1):
        blob((x * wide * 0.335, -long / 2 + 0.03, zl), (0.36, 0.2, 0.15), 3)
        blob((x * wide * 0.36, long / 2 - 0.02, min(k["belt"] * 0.9, 1.0)), (0.3, 0.12, 0.14), 4)
        blob((x * (wide / 2 + 0.07), (b * 0.75 + a * 0.25 - 0.5) * long + 0.1, k["belt"] + 0.06), (0.2, 0.1, 0.14), 2)
    blob((0, -long / 2, clear + 0.25), (0.52, 0.03, 0.12), 6, False)
    blob((0, long / 2, clear + 0.45), (0.52, 0.03, 0.12), 6, False)
    bm.to_mesh(out)
    bm.free()
    out.name = name
    out.polygons.foreach_set("use_smooth", np.ones(len(out.polygons), bool))
    out.set_sharp_from_angle(angle=math.radians(38))
    return out


def _wheel_mesh(name, r, width, looks):
    """Tyre and a five-spoke rim around the X axis, the same from both sides."""
    bm = bmesh.new()
    seg = 40
    profile = [(-0.5, 0.66), (-0.5, 0.93), (-0.42, 0.985), (-0.3, 1.0), (0.3, 1.0), (0.42, 0.985), (0.5, 0.93), (0.5, 0.66), (0.4, 0.62), (-0.4, 0.62)]
    ring = []
    for i in range(seg):
        t = math.tau * i / seg
        ring.append([bm.verts.new((x * width, math.sin(t) * q * r, math.cos(t) * q * r)) for x, q in profile])
    for i in range(seg):
        p, q = ring[i], ring[(i + 1) % seg]
        for j in range(len(profile)):
            m = (j + 1) % len(profile)
            f = bm.faces.new((p[j], q[j], q[m], p[m]))
            f.material_index, f.smooth = (6 if j in (7, 8, 9) else 5), True
    for i in range(5):
        at = mathutils.Matrix.Rotation(math.tau * i / 5, 4, "X") @ mathutils.Matrix.Translation((0, 0, r * 0.36)) @ mathutils.Matrix.Diagonal((width * 0.7, r * 0.17, r * 0.56, 1))
        made = bmesh.ops.create_cube(bm, size=1, matrix=at)
        for f in {f for v in made["verts"] for f in v.link_faces}:
            f.material_index = 6
    made = bmesh.ops.create_cone(bm, cap_ends=True, segments=20, radius1=r * 0.2, radius2=r * 0.2, depth=width * 0.82, matrix=mathutils.Matrix.Rotation(math.pi / 2, 4, "Y"))
    for f in {f for v in made["verts"] for f in v.link_faces}:
        f.material_index = 6
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for m in looks:
        me.materials.append(m)
    return me


def _hubs(kind):
    k = KINDS[kind]
    x = k["size"][1] / 2 - 0.13
    return [("FL", (x, -k["base"] / 2)), ("FR", (-x, -k["base"] / 2)), ("BL", (x, k["base"] / 2)), ("BR", (-x, k["base"] / 2))]


# ---------------------------------------------------------------- the rig

def _empty(name, parent=None, shape="PLAIN_AXES", size=0.5):
    e = bpy.data.objects.new(name, None)
    e.empty_display_type, e.empty_display_size = shape, size
    _scene().collection.objects.link(e)
    e.parent = parent
    return e


def _hold(o, parent):
    """Parent without moving."""
    world = o.matrix_world.copy()
    o.parent = parent
    o.matrix_parent_inverse = parent.matrix_world.inverted()
    o.matrix_world = world


def _points(objs):
    dg = bpy.context.evaluated_depsgraph_get()
    out = []
    for o in objs:
        me = o.evaluated_get(dg).data
        co = np.empty(len(me.vertices) * 3)
        me.vertices.foreach_get("co", co)
        w = np.array(o.matrix_world)
        out.append(co.reshape(-1, 3) @ w[:3, :3].T + w[:3, 3])
    return np.concatenate(out)


def op_vehicle_rig(args):
    name = _name(args)
    kind = _choice(args, "kind", None, tuple(KINDS)) if "kind" in args else None
    own = "body" in args or "wheels" in args
    if bool(kind) == own:
        raise OpError("give kind for a ready vehicle, or body and wheels for your own model")
    extra = [name, f"{name} Body"] + [f"{name} Wheel {i}" for i in ("FL", "FR", "BL", "BR", *range(1, 13))]
    if len(name) > 50 or any(n in bpy.data.objects for n in extra):
        raise OpError(f"{name!r} is too long or already in use")
    if kind:
        color = _vec(args, "color", list(PAINTS[0]), 0, 1)
        root = _empty(name, shape="CUBE", size=0.3)
        used = sum(1 for m in bpy.data.materials if m.name.startswith("Vehicle Paint"))
        looks = _looks(color, used + 1)
        body = bpy.data.objects.new(f"{name} Body", _body_mesh(f"{name} Body", kind, looks))
        _scene().collection.objects.link(body)
        body.parent = root
        r = KINDS[kind]["wheel"]
        tyre = _wheel_mesh(f"{name} Wheel", r, 0.24 if kind != "truck" else 0.32, looks)
        wheels = []
        for tag, (x, y) in _hubs(kind):
            w = bpy.data.objects.new(f"{name} Wheel {tag}", tyre)
            _scene().collection.objects.link(w)
            w.parent, w.location = root, (x, y, r)
            wheels.append({"object": w.name, "x": x, "y": y, "z": r, "radius": r, "steers": y < 0})
    else:
        if "color" in args:
            raise OpError("color is for a ready vehicle")
        parts = [_obj(n) for n in args.get("body") or []]
        tyres = [_obj(n) for n in args.get("wheels") or []]
        if not parts or not 2 <= len(tyres) <= 12:
            raise OpError("name at least one body object and 2 to 12 wheels, each wheel its own object")
        if len({*parts, *tyres}) != len(parts) + len(tyres):
            raise OpError("an object is named twice")
        for o in parts + tyres:
            if o.type != "MESH":
                raise OpError(f"{o.name} is not a mesh")
        bpy.context.view_layer.update()
        front = _choice(args, "front", "-y", ("x", "-x", "y", "-y"))
        turn = {"-y": 0, "x": 90, "y": 180, "-x": 270}[front]
        spin = np.array(mathutils.Matrix.Rotation(math.radians(turn), 3, "Z"))
        size = []
        for o in tyres:
            p = _points([o])
            lo, hi = p.min(0), p.max(0)
            size.append(((lo + hi) / 2, (hi[2] - lo[2]) / 2, (hi - lo) @ np.abs(spin)))
            if size[-1][1] <= 0 or abs(size[-1][2][1] - (hi[2] - lo[2])) > 0.12 * (hi[2] - lo[2]):
                raise OpError(f"{o.name} is not round when seen from the side; each wheel must be its own upright, unsteered object, and front must be the way the vehicle faces")
        hubs = np.array([s[0] for s in size]) @ spin  # in vehicle space
        ys = hubs[:, 1]
        if np.ptp(ys) < 0.2:
            raise OpError("the wheels all sit side by side; front must be the way the vehicle faces")
        steers = ys < ys.min() + 0.15 * np.ptp(ys)
        floor = min(s[0][2] - s[1] for s in size)
        mid = np.array([(hubs[:, 0].min() + hubs[:, 0].max()) / 2, (ys.min() + ys.max()) / 2])
        root = _empty(name, shape="CUBE", size=0.3)
        root.rotation_euler = (0, 0, math.radians(turn))
        root.location = (*(spin[:2, :2] @ mid), floor)
        bpy.context.view_layer.update()
        frame = _empty(f"{name} Body", root)
        bpy.context.view_layer.update()
        for o in parts:
            _hold(o, frame)
        wheels = []
        for i, o in enumerate(tyres):
            e = _empty(f"{name} Wheel {i + 1}", root, "SPHERE", size[i][1])
            x, y, z = hubs[i][0] - mid[0], hubs[i][1] - mid[1], size[i][0][2] - floor
            e.location = (x, y, z)
            bpy.context.view_layer.update()
            _hold(o, e)
            wheels.append({"object": e.name, "x": float(x), "y": float(y), "z": float(z), "radius": float(size[i][1]), "steers": bool(steers[i])})
    root[KEY] = json.dumps({"body": f"{name} Body", "wheels": wheels})
    if "location" in args:
        root.location = _vec(args, "location", None)
    if "heading_deg" in args:
        root.rotation_euler = (0, 0, math.radians(_num(args, "heading_deg", 0, -360, 360)))
    bpy.context.view_layer.update()
    base = _axles(wheels)
    out = {"vehicle": name, "body": f"{name} Body", "wheels": [w["object"] for w in wheels], "steered": [w["object"] for w in wheels if w["steers"]],
           "wheelbase_m": round(base[0] + base[1], 3), "wheel_radius_m": [round(w["radius"], 3) for w in wheels]}
    if kind:
        out["size_m"] = list(KINDS[kind]["size"])
        out["triangles"] = sum(len(p.vertices) - 2 for p in bpy.data.objects[f"{name} Body"].data.polygons)
    return out


def _axles(wheels):
    """How far the steered axle is ahead of the middle, and the other wheels behind it."""
    return -float(np.mean([w["y"] for w in wheels if w["steers"]])), float(np.mean([w["y"] for w in wheels if not w["steers"]]))


# ---------------------------------------------------------------- driving

def _gauss(x, sigma, closed=False):
    """Smooth along the first axis; the ends stay where they are."""
    if sigma < 0.3 or len(x) < 3:
        return x
    n = min(int(3 * sigma) + 1, len(x) - 1)
    k = np.exp(-0.5 * (np.arange(-n, n + 1) / sigma) ** 2)
    k /= k.sum()
    y = x.reshape(len(x), -1)
    pad = np.concatenate([y[-n:], y, y[:n]]) if closed else np.concatenate([2 * y[0] - y[n:0:-1], y, 2 * y[-1] - y[-2:-n - 2:-1]])
    return np.stack([np.convolve(pad[:, i], k, "valid") for i in range(y.shape[1])], -1).reshape(x.shape)


class Way:
    """A route sampled every STEP meters, with the heading, steering and wheel travel of a vehicle on it."""

    def __init__(self, pts, front, back, closed=False):
        gap = np.hypot(*np.diff(np.vstack([pts, pts[:1]]) if closed else pts, axis=0).T)
        s = np.concatenate([[0], np.cumsum(gap)])
        full = np.vstack([pts, pts[:1]]) if closed else pts
        n = max(8, int(round(s[-1] / STEP)))
        at = np.linspace(0, s[-1], n, endpoint=not closed)
        p = np.stack([np.interp(at, s, full[:, i]) for i in (0, 1)], -1)
        p = _gauss(p, 0.8 / STEP, closed)
        self.closed = closed
        if closed:  # walk it twice: the first lap only settles the towed axle
            p = np.vstack([p, p, p[:1]])
        ds = np.hypot(*np.diff(p, axis=0).T)
        self.s = np.concatenate([[0], np.cumsum(ds)])
        way = np.unwrap(np.arctan2(*np.diff(p, axis=0).T[::-1]))  # direction of each piece
        base = front + back
        yaw = np.empty(len(p))
        yaw[0] = way[0]
        for i, (d, a) in enumerate(zip(ds, way)):  # the back axle rolls only along the vehicle
            k1 = math.sin(a - yaw[i]) / base
            k2 = math.sin(a - (yaw[i] + d * k1 / 2)) / base
            yaw[i + 1] = yaw[i] + d * k2
        if closed:
            half = len(p) // 2
            p, yaw, self.s, way = p[half:], yaw[half:] - math.tau * round(yaw[half] / math.tau), self.s[half:] - self.s[half], way[half:]
        self.length = float(self.s[-1])
        self.front, self.yaw = p, yaw
        self.dir = np.stack([np.cos(yaw), np.sin(yaw)], -1)
        self.side = np.stack([-self.dir[:, 1], self.dir[:, 0]], -1)  # the vehicle's left
        self.mid = p - self.dir * front
        turn = np.gradient(_gauss(np.append(way, way[-1] if not closed else way[0] + (yaw[-1] - yaw[0])), 0.5 / STEP), self.s)
        self.bend = np.abs(turn)

    def wheel(self, x, y):
        """Path of one hub, the way it points against the vehicle and how far it rolls."""
        # Vehicle space has +X to its left when it faces -Y.
        hub = self.mid - self.dir * y + self.side * x
        v = np.gradient(hub, self.s, axis=0)
        ahead, across = (v * self.dir).sum(-1), (v * self.side).sum(-1)
        return hub, ahead, across

    def limit(self, top, side_g, push, brake, start, stop):
        """Speed along the route: held back by bends, by pulling away and by braking in time."""
        v = np.minimum(top, np.sqrt(side_g / np.maximum(self.bend, 1e-6)))
        ds = np.diff(self.s)
        if start:
            v[0] = 0
        if stop:
            v[-1] = 0
        for _ in range(2 if self.closed else 1):
            for i in range(len(ds)):
                v[i + 1] = min(v[i + 1], math.sqrt(v[i] ** 2 + 2 * push * ds[i]))
            for i in range(len(ds) - 1, -1, -1):
                v[i] = min(v[i], math.sqrt(v[i + 1] ** 2 + 2 * brake * ds[i]))
            if self.closed:
                v[0] = v[-1] = min(v[0], v[-1])
        return v


def _rounded(pts, closed, spacing):
    """A smooth line through the points; a loop is as smooth at its seam as anywhere else."""
    if not closed:
        return _smooth_path(pts, spacing)[0] if len(pts) > 2 else pts
    full = _smooth_path(np.vstack([pts[-2:], pts, pts[:3]]), spacing)[0]
    gap = np.hypot(*(full - pts[0]).T)
    half = len(full) // 2
    return full[int(np.argmin(gap[:half])):half + int(np.argmin(gap[half:]))]


def _height(ground):
    """Function giving the height of the ground at points in the plan."""
    if ground is None:
        return lambda xy: np.zeros(len(xy))
    dg = bpy.context.evaluated_depsgraph_get()
    co = _points([ground])
    me = ground.evaluated_get(dg).data
    tris = np.empty(len(me.loop_triangles) * 3, np.int32)
    me.loop_triangles.foreach_get("vertices", tris)
    tree = BVHTree.FromPolygons(co.tolist(), tris.reshape(-1, 3).tolist())
    top = float(co[:, 2].max()) + 1

    def at(xy):
        out = np.empty(len(xy))
        for i, (x, y) in enumerate(xy):
            hit = tree.ray_cast((x, y, top), (0, 0, -1))[0]
            if hit is None:
                raise OpError(f"the route leaves {ground.name} at [{x:.1f}, {y:.1f}]")
            out[i] = hit.z
        return out
    at.tree = tree
    return at


def _spring(push, fps, hertz=1.5, damp=0.38):
    """A sprung mass answering an acceleration given per frame."""
    sub = max(4, int(math.ceil(240 / fps)))
    dt, w = 1 / fps / sub, math.tau * hertz
    x = v = 0.0
    out = np.empty(len(push))
    for i in range(len(push)):
        out[i] = x
        to = push[min(i + 1, len(push) - 1)]
        for j in range(sub):
            a = push[i] + (to - push[i]) * j / sub
            v += (a - w * w * x - 2 * damp * w * v) * dt
            x += v * dt
    return out


def _put(o, channels, frames, constant=()):
    """Plain keys on an object. constant: indexes of keys that jump to the next one."""
    ad = o.animation_data_create()
    old = ad.action
    act, slot, bag = _new_action(f"{o.name} Drive"[:63], "OBJECT", o.name)
    for path, index, values in channels:
        f = _curve(bag, path, index, "Drive", frames, values)
        for i in constant:
            f.keyframe_points[i].interpolation = "CONSTANT"
    ad.action, ad.action_slot = act, slot
    if old is not None and old.users == 0 and old.name.endswith(("Drive", "Drive.001")):
        bpy.data.actions.remove(old)


def _route(args):
    """The points of a route: given in the plan, or taken from a curve object."""
    if ("points" in args) == ("curve" in args):
        raise OpError("give points, or curve (a curve object to follow)")
    if "points" in args:
        return _points2(args, "points", 2, 512)
    o = _obj(_name(args, "curve"))
    if o.type != "CURVE":
        raise OpError(f"{o.name} is not a curve")
    me = o.to_mesh()
    try:
        co = np.array([(o.matrix_world @ v.co)[:2] for v in me.vertices])
    finally:
        o.to_mesh_clear()
    if len(co) < 2:
        raise OpError(f"{o.name} has no length")
    return co[np.concatenate([[True], np.hypot(*np.diff(co, axis=0).T) > 1e-4])]


def _along(t, clock, s, v):
    """Distance at each time, with steady acceleration between the samples."""
    i = np.clip(np.searchsorted(clock, t, "right") - 1, 0, len(s) - 2)
    span = np.maximum(clock[i + 1] - clock[i], 1e-9)
    d = np.clip(t - clock[i], 0, span)
    return np.minimum(s[i] + v[i] * d + (v[i + 1] - v[i]) / span * d * d / 2, s[-1])


def _stand(way, wheels, height, level, rough):
    """How the vehicle stands on the ground along the route: the plane under it (height, slope to its left,
    slope to its back), and the height of the ground under each tyre, where the tilted vehicle really puts it."""
    n = len(way.s)
    at = np.unique(np.append(np.arange(0, n, 2 if rough else max(1, n // 2)), n - 1))
    mid, side, back = way.mid[at], way.side[at], -way.dir[at]
    x, y = (np.array([w[k] for w in wheels]) for k in "xy")
    A = np.linalg.pinv(np.stack([np.ones(len(x)), x, y], -1)).T
    fit = np.zeros((len(at), 3))
    for _ in range(4 if rough else 1):
        a, b = fit[:, 1], fit[:, 2]
        # Vehicle axes in (left, back, up), as the rotation below builds them.
        ax = np.stack([np.ones_like(a), 0 * a, a], -1) / np.sqrt(1 + a * a)[:, None]
        az = np.stack([-a, -b, np.ones_like(a)], -1) / np.sqrt(1 + a * a + b * b)[:, None]
        ay = np.cross(az, ax)
        u = x * ax[:, :1] + y * ay[:, :1]
        w = x * ax[:, 1:2] + y * ay[:, 1:2]
        xy = mid[:, None] + u[..., None] * side[:, None] + w[..., None] * back[:, None]
        z = height(xy.reshape(-1, 2)).reshape(u.shape) + level
        if rough:  # a tyre rolls over what is smaller than itself
            z = _gauss(z, 0.12 / (2 * STEP))
            M = np.stack([np.ones_like(u), u, w], -1)
            fit = np.einsum("nij,nj->ni", np.linalg.pinv(M), z)
        else:
            fit = z @ A
    travel = np.zeros_like(z)
    if rough:  # each spring lets its wheel up or down until the tyre just touches
        root = np.concatenate([mid, fit[:, :1]], -1)
        X, Y, Z = (np.concatenate([v[:, :1] * side + v[:, 1:2] * back, v[:, 2:]], -1) for v in (ax, ay, az))
        for j, wheel in enumerate(wheels):
            hub = root + X * wheel["x"] + Y * wheel["y"] + Z * wheel["z"]
            for i in range(len(at)):
                h, up = mathutils.Vector(hub[i]), mathutils.Vector(Z[i])
                h += up * 0.5  # come down from above, so the near side of the ground is found
                gone = 0.5
                for _ in range(8):
                    spot, face, _k, far = height.tree.find_nearest(h)
                    step = (far - wheel["radius"]) / max(0.4, abs(face.dot(up)))
                    h, gone = h - up * step, gone - step
                    if abs(step) < 1e-4:
                        break
                travel[i, j] = gone
    return at, fit, travel, z


def op_vehicle_drive(args):
    root = _obj(_name(args, "vehicle"))
    try:
        rig = json.loads(root[KEY])
        wheels = [dict(w, o=bpy.data.objects[w["object"]]) for w in rig["wheels"]]
        body = bpy.data.objects[rig["body"]]
    except (KeyError, TypeError, ValueError):
        raise OpError(f"{root.name} is not a vehicle made by vehicle_rig")
    if root.parent is not None:
        raise OpError(f"{root.name} has a parent; clear it before driving")
    closed = _bool(args, "loop", False)
    pts = _route(args)
    if closed and math.dist(pts[0], pts[-1]) < 0.5:
        pts = pts[:-1]
    if closed and len(pts) < 3:
        raise OpError("a loop needs at least 3 points")
    front, back = _axles(wheels)
    base = front + back
    if "curve" not in args:
        pts = _rounded(pts, closed, 0.25)
    if np.hypot(*np.diff(pts, axis=0).T).sum() < base * 1.5:
        raise OpError(f"the route is shorter than the vehicle needs; make it at least {base * 1.5:.1f} m")
    way = Way(pts, front, back, closed)
    tight = float(way.bend.max())
    if tight * base > 0.8:
        raise OpError(f"a bend with a radius of {1 / tight:.1f} m is too tight for a wheelbase of {base:.1f} m; keep bends wider than {base / 0.8:.1f} m")
    top = _num(args, "speed_kmh", 50, 1, 400) / 3.6
    side = _num(args, "cornering_g", 0.35, 0.05, 2) * 9.81
    push, brake = _num(args, "acceleration", 3, 0.2, 30), _num(args, "braking", 4.5, 0.2, 30)
    v = way.limit(top, side, push, brake, _bool(args, "from_rest", not closed), _bool(args, "stop_at_end", not closed))
    soft = _num(args, "softness", 1.0, 0, 3)
    sc = _scene()
    fps = sc.render.fps / sc.render.fps_base
    ds = np.diff(way.s)
    clock = np.concatenate([[0], np.cumsum(2 * ds / np.maximum(v[1:] + v[:-1], 1e-3))])
    laps = _int(args, "laps", 1, 1, 100)
    if laps > 1 and not closed:
        raise OpError("laps need loop: true")
    total = clock[-1] * laps
    count = int(math.ceil(total * fps)) + 1
    if count > MAX_FRAMES:
        raise OpError(f"the drive takes {count} frames, over the limit of {MAX_FRAMES}; shorten the route or go faster")
    start = _int(args, "start", sc.frame_start, -100_000, 1_000_000)
    frames = start + np.arange(count)
    t = np.minimum(np.arange(count) / fps, total)
    lap = np.minimum((t / clock[-1]).astype(int), laps - 1)
    s = _along(t - lap * clock[-1], clock, way.s, v)
    ground = _obj(_name(args, "ground")) if "ground" in args else None
    if ground is not None and ground.type != "MESH":
        raise OpError(f"{ground.name} is not a mesh")
    progress("reading the ground under each wheel")
    height = _height(ground)
    level = 0.0 if ground is not None else float(root.location.z)

    def of(a, whole=0.0):  # a value along the route at every frame; whole is its change in one lap
        return np.interp(s, way.s, a) + lap * whole
    at, stand, off, floor = _stand(way, wheels, height, level, ground is not None)
    fit = np.stack([of(np.interp(way.s, way.s[at], stand[:, i])) for i in range(3)], -1)
    grid = []
    for i, w in enumerate(wheels):
        _hub, ahead, across = way.wheel(w["x"], w["y"])
        climb = np.gradient(np.interp(way.s, way.s[at], floor[:, i]), way.s)
        rate = np.sqrt(ahead ** 2 + (across ** 2 if w["steers"] else 0) + climb ** 2)
        roll = np.concatenate([[0], np.cumsum((rate[1:] + rate[:-1]) / 2 * ds)])
        grid.append((of(np.interp(way.s, way.s[at], off[:, i])), of(np.unwrap(np.arctan2(across, ahead))) if w["steers"] else np.zeros(count), of(roll, roll[-1])))
    yaw = of(way.yaw, way.yaw[-1] - way.yaw[0])
    mid = np.stack([of(way.mid[:, 0]), of(way.mid[:, 1])], -1)
    turn, last = np.empty((count, 3)), None
    tilt = np.empty((count, 3, 3))
    for i in range(count):
        c, n = math.cos(yaw[i] + math.pi / 2), math.sin(yaw[i] + math.pi / 2)
        z = mathutils.Vector((-fit[i, 1], -fit[i, 2], 1)).normalized()
        x = mathutils.Vector((1, 0, fit[i, 1])).normalized()
        m = mathutils.Matrix((x, z.cross(x), z)).transposed()
        m = mathutils.Matrix(((c, -n, 0), (n, c, 0), (0, 0, 1))) @ m
        last = m.to_euler("XYZ", last) if last is not None else m.to_euler("XYZ")
        turn[i], tilt[i] = last[:], m
    # The body on its springs.
    speed = of(v)
    speed = _gauss(speed, 0.06 * fps)
    pull = np.gradient(speed) * fps
    lean = speed ** 2 * of(np.gradient(way.yaw, way.s))
    bump = -np.gradient(np.gradient(_gauss(fit[:, 0], 0.04 * fps))) * fps * fps
    w2 = (math.tau * 1.5) ** 2
    heave = np.clip(_spring(bump, fps), -0.09, 0.09) * soft
    pitch = np.clip(_spring(pull * math.radians(0.42) * w2, fps), -0.07, 0.07) * soft  # nose up when it pulls away
    roll = np.clip(_spring(lean * math.radians(0.55) * w2, fps), -0.09, 0.09) * soft
    root.rotation_mode = body.rotation_mode = "XYZ"
    _put(root, [("location", 0, mid[:, 0]), ("location", 1, mid[:, 1]), ("location", 2, fit[:, 0])] + [("rotation_euler", i, turn[:, i]) for i in range(3)], frames)
    _put(body, [("location", 2, heave), ("rotation_euler", 0, -pitch), ("rotation_euler", 1, -roll)], frames)
    for w, (gap, steer, rolled) in zip(wheels, grid):
        o = w["o"]
        o.rotation_mode = "XYZ"
        rows = [("location", 0, np.full(count, w["x"])), ("location", 1, np.full(count, w["y"])), ("location", 2, w["z"] + gap), ("rotation_euler", 0, rolled / w["radius"])]
        if w["steers"]:
            rows.append(("rotation_euler", 2, steer))
        _put(o, rows, frames)
    if _bool(args, "set_timeline", True):
        sc.frame_start, sc.frame_end = min(sc.frame_start, start), max(sc.frame_end, int(frames[-1]))
    sc.frame_set(start)
    steer = max(float(np.abs(g[1]).max()) for g in grid)
    return {"vehicle": root.name, "frames": [int(frames[0]), int(frames[-1])], "seconds": round(float(total), 2), "distance_m": round(way.length * laps, 2),
            "top_speed_kmh": round(float(speed.max()) * 3.6, 1), "tightest_bend_m": round(1 / tight, 1) if tight > 1e-3 else None,
            "most_steering_deg": round(math.degrees(steer), 1), "most_lean_deg": round(math.degrees(np.abs(roll).max()), 2), "most_dip_deg": round(math.degrees(np.abs(pitch).max()), 2),
            "wheel_turns": round(float(grid[0][2][-1] / wheels[0]["radius"] / math.tau), 2)}


# ---------------------------------------------------------------- traffic

def _city_loops(name, side):
    """A lane around every block of a city, next to its kerb. Going round a block never crosses another block's lane."""
    o = bpy.data.objects.get(f"{name} Kerbs")
    if o is None:
        raise OpError(f"no city named {name!r} (city_new makes one)")
    co = np.array([(o.matrix_world @ v.co)[:] for v in o.data.vertices])
    near = [[] for _ in co]
    for e in o.data.edges:
        a, b = e.vertices
        near[a].append(b)
        near[b].append(a)
    seen, blocks = set(), []
    for i in range(len(co)):
        if i in seen:
            continue
        ring, at = [], i
        while at is not None and at not in seen:
            seen.add(at)
            ring.append(at)
            at = next((j for j in near[at] if j not in seen), None)
        p = co[ring]
        x, y = p[:, 0], p[:, 1]
        if (x * np.roll(y, -1) - y * np.roll(x, -1)).sum() < 0:
            p = p[::-1]
        if len(p) >= 3:
            blocks.append(p)
    edge = []  # points along every block's edge, to measure how wide the streets are
    for i, p in enumerate(blocks):
        q = np.roll(p, -1, axis=0)
        k = np.linspace(0, 1, 9)[:-1, None]
        edge.append(np.concatenate([a + (b - a) * k for a, b in zip(p[:, :2], q[:, :2])]))
    loops = []
    for i, p in enumerate(blocks):
        others = [e for j, e in enumerate(edge) if j != i]
        gap = min((float(np.hypot(*(edge[i][:, None] - e[None]).transpose(2, 0, 1)).min()) for e in others), default=14.0) - 1.4
        if gap < 7.5:
            continue  # an alley: no room for two cars to pass
        out = 0.7 + min(max(gap / 4, 1.7), 3.4)
        path = []
        for a in range(len(p)):
            here, before, after = p[a, :2], p[a - 1, :2], p[(a + 1) % len(p), :2]
            d1, d2 = here - before, after - here
            t1, t2 = math.atan2(-d1[0], d1[1]), math.atan2(-d2[0], d2[1])
            sweep = (t2 - t1) % math.tau
            for u in np.linspace(0, 1, max(2, int(math.degrees(sweep) / 8))):
                ang = t1 + sweep * u
                path.append(here + out * np.array([math.cos(ang), math.sin(ang)]))
        path = np.array(path)
        if side == "right":
            path = path[::-1]
        loops.append((path, True, float(p[:, 2].mean()) - 0.15))
    if not loops:
        raise OpError(f"the streets of {name} are too narrow for traffic")
    return loops


def _follow(ways, cars, fps, count, rng, top):
    """Where every car is at every frame. Each keeps its distance from the one ahead (the intelligent driver model)."""
    dt_sub = max(2, int(math.ceil(30 / fps)))
    dt = 1 / fps / dt_sub
    out = {}
    for wi, (way, z) in enumerate(ways):
        mine = [c for c in cars if c["way"] == wi]
        if not mine:
            continue
        n, L = len(mine), way.length
        room = L / n
        s = (np.arange(n) * room + rng.uniform(0, 0.25, n) * max(0, room - 9) + rng.uniform(0, L)) % L
        s = np.sort(s)
        limit = way.limit(top * 1.3, 2.2, 1.6, 2.0, False, False)
        want = top * np.array([c["pace"] for c in mine])
        long = np.array([c["long"] for c in mine])
        v = np.minimum(want, np.interp(s, way.s, limit)) * 0.8
        track, gone = np.empty((count, n)), np.zeros(n)
        settle = int(8 / dt)
        for k in range(settle + count * dt_sub):
            j = k - settle
            if j >= 0 and j % dt_sub == 0:
                track[j // dt_sub] = s + gone
            ahead = np.roll(s, -1)
            gap = (ahead - s) % L if n > 1 else np.full(1, L)
            gap = np.maximum(gap - (np.roll(long, -1) + long) / 2, 0.1)
            goal = np.minimum(want, np.interp(s, way.s, limit))
            close = v - np.roll(v, -1) if n > 1 else np.zeros(1)
            keep = 2.2 + np.maximum(0, v * 1.3 + v * close / (2 * math.sqrt(1.6 * 2.5)))
            a = 1.6 * (1 - (v / np.maximum(goal, 0.3)) ** 4 - (keep / gap) ** 2)
            a = np.clip(a, -6, 1.6)
            v2 = np.maximum(v + a * dt, 0)
            s = s + (v + v2) / 2 * dt
            v = v2
            over = s >= L
            s[over] -= L
            if j >= 0:
                gone[over] += L
            if over.any():
                order = np.argsort(s)
                s, v, want, long, gone = s[order], v[order], want[order], long[order], gone[order]
                mine = [mine[i] for i in order]
                if j >= 0:  # keep each column the same car
                    track[:] = track[:, order]
        for i, c in enumerate(mine):
            out[c["id"]] = track[:, i]
    return out


def _corners(xy, yaw, long, wide):
    d = np.stack([np.cos(yaw), np.sin(yaw)], -1) * long / 2
    n = np.stack([-np.sin(yaw), np.cos(yaw)], -1) * wide / 2
    return np.stack([xy + d + n, xy + d - n, xy - d - n, xy - d + n], -2)


def _apart(a, b):
    """Gap between two rectangles; 0 when they touch."""
    best = math.inf
    for p, q in ((a, b), (b, a)):
        for i in range(4):
            e = p[(i + 1) % 4] - p[i]
            u = np.clip(((q - p[i]) @ e) / (e @ e), 0, 1)
            best = min(best, float(np.hypot(*(q - p[i] - u[:, None] * e).T).min()))
    for p, q in ((a, b), (b, a)):
        for i in range(2):
            ax = p[(i + 1) % 4] - p[i]
            u, w = p @ ax, q @ ax
            if u.max() < w.min() or w.max() < u.min():
                return best
    return 0.0


def op_traffic_new(args):
    name = _name(args)
    if len(name) > 40 or name in bpy.data.collections or any(o.name.startswith(f"{name} Car ") for o in bpy.data.objects):
        raise OpError(f"{name!r} is too long or already in use")
    if sum(k in args for k in ("city", "points", "curve")) != 1:
        raise OpError("give city (its name), points, or curve")
    side = _choice(args, "side", "right", ("right", "left"))
    kinds = args.get("kinds", ["car", "car", "car", "van"])
    if not isinstance(kinds, list) or not 1 <= len(kinds) <= 16 or any(k not in KINDS for k in kinds):
        raise OpError(f"kinds must list 1 to 16 of: {', '.join(KINDS)}")
    seed = _int(args, "seed", 1, 0, 2_147_483_647)
    top = _num(args, "speed_kmh", 40, 5, 200) / 3.6
    want = _int(args, "count", 40, 1, 300)
    sc = _scene()
    fps = sc.render.fps / sc.render.fps_base
    start = _int(args, "start", sc.frame_start, -100_000, 1_000_000)
    count = _int(args, "frames", max(2, sc.frame_end - start + 1), 2, 5000)
    if want * count > 200_000:
        raise OpError("over 200000 cars x frames; lower count or frames")
    rng = np.random.default_rng(seed)
    ground = _obj(_name(args, "ground")) if "ground" in args else None
    if ground is not None and ground.type != "MESH":
        raise OpError(f"{ground.name} is not a mesh")
    long_base = max(KINDS[k]["base"] for k in kinds)
    if "city" in args:
        if "truck" in kinds:
            raise OpError("trucks cannot turn at a city's street corners; use cars and vans there")
        lanes = _city_loops(_name(args, "city"), side)
    else:
        pts = _route(args)
        closed = _bool(args, "loop", False)
        if closed and math.dist(pts[0], pts[-1]) < 0.5:
            pts = pts[:-1]
        if "curve" not in args:
            pts = _rounded(pts, closed, 0.5)
        lane = _num(args, "lane_width", 3.5, 2.2, 10)
        per = _int(args, "lanes", 1, 1, 5)
        d = np.gradient(pts, axis=0)
        if closed:
            d = (np.roll(pts, -1, axis=0) - np.roll(pts, 1, axis=0))
        d /= np.maximum(np.hypot(*d.T), 1e-9)[:, None]
        right = np.stack([d[:, 1], -d[:, 0]], -1) * (1 if side == "right" else -1)
        lanes = []
        for i in range(per):
            off = (i + 0.5) * lane
            lanes.append((pts + right * off, closed, 0.0))
            if _bool(args, "both_ways", True):
                lanes.append(((pts - right * off)[::-1], closed, 0.0))
    base = {k: KINDS[k]["base"] / 2 for k in KINDS}
    ways = []
    for p, closed, z in lanes:
        w = Way(p, long_base / 2, long_base / 2, closed)
        if w.bend.max() * long_base > 0.85:
            raise OpError(f"a bend with a radius of {1 / w.bend.max():.1f} m is too tight; keep bends wider than {long_base / 0.85:.1f} m")
        ways.append((w, z))
    # Share the cars out by lane length, never closer than they can stand.
    need = max(KINDS[k]["size"][0] for k in kinds) + 7
    room = np.array([int(w.length // need) for w, _ in ways])
    if room.sum() < 1:
        raise OpError("the lanes are too short for a car")
    placed = min(want, int(room.sum()))
    share = np.zeros(len(ways), int)
    lens = np.array([w.length for w, _ in ways]) * rng.uniform(0.6, 1.4, len(ways))
    for _ in range(placed):
        score = np.where(share < room, lens / (share + 1), -1)
        share[int(np.argmax(score))] += 1
    cars = []
    for wi, n in enumerate(share):
        for _ in range(n):
            k = kinds[int(rng.integers(len(kinds)))]
            cars.append({"id": len(cars), "way": wi, "kind": k, "long": KINDS[k]["size"][0], "paint": int(rng.integers(len(PAINTS))), "pace": float(rng.uniform(0.82, 1.12))})
    progress(f"driving {len(cars)} vehicles")
    at = _follow(ways, cars, fps, count, rng, top)
    col = bpy.data.collections.new(name)
    sc.collection.children.link(col)
    shared, frames = {}, start + np.arange(count)
    height = _height(ground) if ground is not None else None
    boxes = []
    for c in cars:
        way, z = ways[c["way"]]
        k = KINDS[c["kind"]]
        key = (c["kind"], c["paint"])
        if key not in shared:
            looks = _looks(PAINTS[c["paint"]], f"Traffic {c['paint'] + 1}")
            tyre = next((v[1] for q, v in shared.items() if q[0] == c["kind"]), None) or _wheel_mesh(f"{name} {c['kind']} wheel", k["wheel"], 0.24 if c["kind"] != "truck" else 0.32, looks)
            shared[key] = (_body_mesh(f"{name} {c['kind']} {c['paint'] + 1}", c["kind"], looks), tyre)
        shell, tyre = shared[key]
        total = at[c["id"]]
        lap = np.floor(total / way.length)
        s = total - lap * way.length

        def of(a, whole=0.0):
            return np.interp(s, way.s, a) + (lap - lap[0]) * whole
        xy = np.stack([of(way.mid[:, 0]), of(way.mid[:, 1])], -1)
        spin = way.yaw[-1] - way.yaw[0]
        yaw = of(way.yaw, spin if way.closed else 0.0) + math.pi / 2
        jumps = [] if way.closed else [int(i) for i in np.nonzero(np.diff(lap) > 0)[0]]
        o = bpy.data.objects.new(f"{name} Car {c['id'] + 1:03d}", shell)
        col.objects.link(o)
        zs, tip, bank = np.full(count, z), np.zeros(count), np.zeros(count)
        if height is not None:
            d = np.stack([np.cos(yaw - math.pi / 2), np.sin(yaw - math.pi / 2)], -1)
            n = np.stack([-d[:, 1], d[:, 0]], -1)
            f, b = height(xy + d * k["base"] / 2), height(xy - d * k["base"] / 2)
            le, r = height(xy + n * 0.7), height(xy - n * 0.7)
            zs, tip, bank = (f + b) / 2, -np.arctan2(f - b, k["base"]), -np.arctan2(le - r, 1.4)
        _put(o, [("location", 0, xy[:, 0]), ("location", 1, xy[:, 1]), ("location", 2, zs), ("rotation_euler", 0, tip), ("rotation_euler", 1, bank), ("rotation_euler", 2, yaw)], frames, jumps)
        for tag, (x, y) in _hubs(c["kind"]):
            w = bpy.data.objects.new(f"{o.name} {tag}", tyre)
            col.objects.link(w)
            w.parent, w.location = o, (x, y, k["wheel"])
            _hub, ahead, across = way.wheel(x, y)
            rate = np.hypot(ahead, across) if y < 0 else ahead
            roll = np.concatenate([[0], np.cumsum((rate[1:] + rate[:-1]) / 2 * np.diff(way.s))])
            rows = [("rotation_euler", 0, of(roll, roll[-1]) / k["wheel"])]
            if y < 0:
                rows.append(("rotation_euler", 2, of(np.unwrap(np.arctan2(across, ahead)))))
            _put(w, rows, frames, jumps)
        boxes.append(_corners(xy, yaw - math.pi / 2, k["size"][0], k["size"][1]))
    closest, look = math.inf, range(0, count, max(1, int(fps / 3)))
    box = np.array(boxes)
    mid = box.mean(2)
    for f in look:
        gap = np.hypot(*(mid[:, None, f] - mid[None, :, f]).transpose(2, 0, 1))
        for i, j in zip(*np.nonzero(np.triu(gap < 14, 1))):
            closest = min(closest, _apart(box[i, f], box[j, f]))
    travel = np.array([at[c["id"]] for c in cars])
    out = {"collection": name, "vehicles": len(cars), "lanes": len(ways), "frames": [start, int(frames[-1])], "models": len(shared),
           "average_speed_kmh": round(float((travel[:, -1] - travel[:, 0]).mean() / ((count - 1) / fps)) * 3.6, 1), "closest_gap_m": round(closest, 2) if closest < math.inf else None}
    if len(cars) < want:
        out["note"] = f"the lanes hold {len(cars)} vehicles with a safe distance, not {want}"
    if "city" not in args and not ways[0][0].closed:
        out["ends"] = "vehicles that reach the end of the route start again at its beginning; keep both ends out of the picture"
    sc.frame_set(sc.frame_current)
    return out


OPS = {
    "vehicle_rig": op_vehicle_rig,
    "vehicle_drive": op_vehicle_drive,
    "traffic_new": op_traffic_new,
}
