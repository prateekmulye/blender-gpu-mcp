"""Clothes for a character: shirts, trousers, skirts, dresses and capes cut to
the body they are for.

Close-fitting parts are cut out of the body's own surface along clean hems and
let out by the ease, so they bend exactly where the body bends. Skirts and
capes are new sheets that hang around the body from the waist or shoulders.
Every garment is skinned to the character's skeleton, and the hanging parts
can become cloth held up by the fitted ones.
"""

import math

import bmesh
import bpy
import mathutils
import numpy as np
from mathutils.bvhtree import BVHTree

from .ops import OpError, _choice, _name, _num, _obj, _scene, _vec
from .ops_motion import _roles
from .ops_vfx import op_cloth, op_collision
from .ops_worlds import _bool, _build_mesh, _simple_material

KINDS = ("shirt", "trousers", "skirt", "dress", "cape")
KEY = "bgmcp_garment"
LEGS = ("upper_leg", "lower_leg", "foot", "toe")
ARMS = ("upper_arm", "lower_arm", "hand")


def _upright(rig, roles):
    """Turns and scales the skeleton's own space so the figure stands along Z and lengths are meters.
    Many downloaded characters are stored lying down, in centimeters."""
    b = rig.data.bones
    up = np.array(b[roles["upper_leg.L"]].head_local) - np.array(b[roles["foot.L"]].head_local)
    axis = int(np.abs(up).argmax())
    turn = np.eye(3)
    if axis != 2 or up[2] < 0:
        z = np.zeros(3)
        z[axis] = np.sign(up[axis])
        x = np.array([0.0, 1.0, 0.0]) if axis == 0 else np.array([1.0, 0.0, 0.0])
        turn = np.stack([x, np.cross(z, x), z])
    out = np.eye(4)
    out[:3, :3] = turn * float(np.mean(rig.matrix_world.to_scale()))
    return out


class Fit:
    """The body in its rest pose: points, faces, weights and where each point sits on the skeleton."""

    def __init__(self, body, rig, roles):
        me = body.data
        n = len(me.vertices)
        co = np.empty(n * 3)
        me.vertices.foreach_get("co", co)
        self.space = _upright(rig, roles)
        w = self.space @ np.array(rig.matrix_world.inverted() @ body.matrix_world)
        self.co = co.reshape(-1, 3) @ w[:3, :3].T + w[:3, 3]
        me.calc_loop_triangles()
        tri = np.empty(len(me.loop_triangles) * 3, np.int32)
        me.loop_triangles.foreach_get("vertices", tri)
        self.tri = tri.reshape(-1, 3)
        bones = [g.name for g in body.vertex_groups]
        self.bones = bones
        self.w = np.zeros((n, max(1, len(bones))))
        for v in me.vertices:
            for g in v.groups:
                self.w[v.index, g.group] = g.weight
        self.w /= np.maximum(self.w.sum(1, keepdims=True), 1e-9)
        part = {}
        for role, name in roles.items():
            for b in name if isinstance(name, list) else [name]:
                part[b] = role
        names = rig.data.bones

        def owner(b):
            b = names.get(b)
            while b is not None and b.name not in part:
                b = b.parent
            return part.get(b.name, "hips") if b is not None else "hips"
        own = [owner(b) for b in bones]
        limb = np.array([0 if not (r.split(".")[0] in LEGS or r.split(".")[0] in ARMS or r[:-3] in ("thumb", "index", "middle", "ring", "pinky")) else
                         (1 if r.split(".")[0] in LEGS else 2) * (1 if r.endswith("L") else -1) for r in own] or [0])
        head = np.array([r in ("head",) for r in own] or [False])
        share = np.stack([self.w[:, limb == k].sum(1) for k in (0, 1, -1, 2, -2)], -1)
        self.limb = np.array([0, 1, -1, 2, -2])[share.argmax(1)]
        self.head = self.w[:, head].sum(1)
        self.joint = {r: (self.space[:3, :3] @ np.array(names[b].head_local), self.space[:3, :3] @ np.array(names[b].tail_local)) for r, b in roles.items() if isinstance(b, str)}
        self.spine = [self.space[:3, :3] @ np.array(names[b].head_local) for b in roles.get("spine", [])]
        self.scale = float(np.linalg.norm(self.joint["upper_leg.L"][0] - self.joint["foot.L"][0])) / 0.84  # 1 for a grown person

    def along(self, kind, side):
        """Share of the limb passed at every point: 0 at its root, 1 at the wrist or ankle."""
        a, b, c = (self.joint[f"{p}.{side}"][0] for p in (("upper_arm", "lower_arm", "hand") if kind == 2 else ("upper_leg", "lower_leg", "foot")))
        l1, l2 = np.linalg.norm(b - a), np.linalg.norm(c - b)
        u, v = (self.co - a) @ (b - a) / l1, (self.co - b) @ (c - b) / l2
        return np.where(v > 0, l1 + v, np.minimum(u, l1)) / (l1 + l2)


def _clip(fit, field):
    """The part of the body where the field is above zero, cut cleanly through the faces. Returns points,
    faces and where each point came from (two body points and a mix)."""
    f = np.where(np.abs(field) < 1e-9, 1e-9, field)
    up = f[fit.tri] > 0
    faces = [t for t, u in zip(fit.tri, up) if u.all()]
    used, src, out = {}, [], []

    def point(a, b=None):
        if b is None:
            key, row = a, (a, a, 0.0)
        else:
            a, b = (a, b) if a < b else (b, a)
            key, row = (a, b), (a, b, float(f[a] / (f[a] - f[b])))
        if key not in used:
            used[key] = len(src)
            src.append(row)
        return used[key]
    for t in faces:
        out.append([point(int(i)) for i in t])
    for t, u in zip(fit.tri, up):
        if u.any() and not u.all():
            poly = []
            for i in range(3):
                a, b = int(t[i]), int(t[(i + 1) % 3])
                if u[i]:
                    poly.append(point(a))
                if u[i] != u[(i + 1) % 3]:
                    poly.append(point(a, b))
            out.append(poly)
    if len(out) < 12:
        raise OpError("the garment covers almost nothing; check rig_map, or give longer sleeves, legs or length")
    a, b = (np.array([s[i] for s in src]) for i in (0, 1))
    t = np.array([s[2] for s in src])[:, None]
    return out, a, b, t


def _hull(points, angles):
    """Distance from the middle to the outline around the points, in each direction."""
    pick = mathutils.geometry.convex_hull_2d([tuple(p) for p in points])
    h = points[pick]
    a, b = h, np.roll(h, -1, axis=0)
    out = np.zeros(len(angles))
    for i, t in enumerate(angles):
        d = np.array([math.cos(t), math.sin(t)])
        e = b - a
        det = d[0] * -e[:, 1] + d[1] * e[:, 0]
        with np.errstate(divide="ignore", invalid="ignore"):
            r = (a[:, 0] * -e[:, 1] + a[:, 1] * e[:, 0]) / det
            u = (d[0] * a[:, 1] - d[1] * a[:, 0]) / det
        ok = (u >= -1e-6) & (u <= 1 + 1e-6) & (r > 0)
        out[i] = r[ok].max() if ok.any() else 0
    return out


def _hang(fit, keep, top, length, flare, ease, angles, closed, step):
    """A sheet that drops from a height around the body, never cutting into it. Rows run from top to bottom."""
    pts = fit.co[keep]
    slab = pts[np.abs(pts[:, 2] - top) < 0.05 * fit.scale]
    if len(slab) < 6:
        raise OpError("could not find the body at the height where the garment hangs; check rig_map")
    mid = (slab[:, :2].min(0) + slab[:, :2].max(0)) / 2
    fine = 0.01 * fit.scale
    z = np.arange(top, top - length - fine, -fine)
    reach = []
    for h in z:
        band = pts[np.abs(pts[:, 2] - h) < 1.6 * fine]
        reach.append(_hull(band[:, :2] - mid, angles) if len(band) >= 3 and np.ptp(band[:, 0]) > 1e-3 and np.ptp(band[:, 1]) > 1e-3 else np.zeros(len(angles)))
    r = np.maximum.accumulate(np.array(reach), axis=0) + ease  # cloth hangs from the widest place above it
    r[0] = np.array(reach[0]) + ease
    r += (np.clip((top - z) / max(length, 1e-6), 0, 1)[:, None]) * flare * length
    for _ in range(6):  # soften the profile, but never inwards
        s = r.copy()
        s[1:-1] = (r[:-2] + r[1:-1] + r[2:]) / 3
        around = (np.roll(s, 1, 1) + s + np.roll(s, -1, 1)) / 3
        if not closed:
            around[:, 0], around[:, -1] = s[:, 0], s[:, -1]
        r = np.maximum(r, around)
    # Even rows along each strip, however flat the shoulders are.
    rows = max(3, int(round(length / step)))
    grid = np.empty((rows + 1, len(angles), 3))
    for j, t in enumerate(angles):
        line = np.stack([mid[0] + math.cos(t) * r[:, j], mid[1] + math.sin(t) * r[:, j], z], -1)
        s = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(line, axis=0), axis=1))])
        at = np.linspace(0, s[-1], rows + 1)
        grid[:, j] = np.stack([np.interp(at, s, line[:, k]) for k in range(3)], -1)
    return grid


def _nearest_weights(fit, pts, keep):
    tri = fit.tri[keep[fit.tri].all(1)]
    tree = BVHTree.FromPolygons(fit.co.tolist(), tri.tolist())
    out = np.empty((len(pts), fit.w.shape[1]))
    for i, p in enumerate(pts):
        at, _n, face, _d = tree.find_nearest(p.tolist())
        a, b, c = tri[face]
        bar = mathutils.interpolate.poly_3d_calc([fit.co[a].tolist(), fit.co[b].tolist(), fit.co[c].tolist()], at)
        out[i] = fit.w[a] * bar[0] + fit.w[b] * bar[1] + fit.w[c] * bar[2]
    return out


def _outside(tree, pts, out, gap, reach, which):
    """The points in which, moved outwards until they lie the gap above the outermost surface within reach."""
    q = pts.copy()
    for i in np.nonzero(which)[0]:
        p, n = pts[i], mathutils.Vector(out[i])
        top = mathutils.Vector(p) + n * reach
        at, left = top, reach + gap
        while left > 0:
            hit, no, _f, far = tree.ray_cast(at, -n, left)
            if hit is None:
                break
            if no.dot(n) > 0.2:  # seen from outside; the inside of a neighbouring limb does not count
                need = gap - (mathutils.Vector(p) - hit).dot(n)
                if need > 0:
                    q[i] += np.array(n) * need
                break
            at, left = hit - n * 1e-5, left - far - 1e-5
    return q


def _worn(body, rig, space):
    """The garments already made for this body, in its rest pose."""
    out = []
    for o in rig.children:
        if o.get(KEY) == body.name and o.type == "MESH":
            out.append(BVHTree.FromPolygons([(space[:3, :3] @ np.array(v.co)).tolist() for v in o.data.vertices], [tuple(p.vertices) for p in o.data.polygons]))
    return out


def op_garment_new(args):
    body = _obj(_name(args, "body"))
    if body.type != "MESH":
        raise OpError(f"{body.name} is not a mesh")
    rig = next((m.object for m in body.modifiers if m.type == "ARMATURE" and m.object), None) or (body.parent if body.parent and body.parent.type == "ARMATURE" else None)
    if rig is None:
        raise OpError(f"{body.name} is not skinned to a skeleton")
    kind = _choice(args, "kind", None, KINDS)
    name = _name(args) if "name" in args else f"{rig.name} {kind.title()}"
    if name in bpy.data.objects:
        raise OpError(f"an object named {name!r} already exists")
    roles = _roles(rig, ("hips", "upper_leg.L", "upper_leg.R", "lower_leg.L", "lower_leg.R", "foot.L", "foot.R") +
                   (("upper_arm.L", "upper_arm.R", "lower_arm.L", "lower_arm.R", "hand.L", "hand.R", "neck") if kind in ("shirt", "dress", "cape") else ()))
    fit = Fit(body, rig, roles)
    k = fit.scale
    ease = _num(args, "ease", {"shirt": 0.012, "trousers": 0.01, "skirt": 0.012, "dress": 0.01, "cape": 0.03}[kind], 0.001, 0.5)
    J = fit.joint
    hip = (J["upper_leg.L"][0] + J["upper_leg.R"][0]) / 2
    ankle = (J["foot.L"][0][2] + J["foot.R"][0][2]) / 2
    leg = hip[2] - ankle
    waist = hip[2] + 0.14 * k
    torso = np.isin(fit.limb, (0,))
    legs = np.isin(fit.limb, (1, -1))
    z = fit.co[:, 2]
    sheet = None
    if kind in ("shirt", "dress"):
        sleeves = _num(args, "sleeves", 0.35 if kind == "shirt" else 0.12, 0.03, 0.98)
        neck = J["neck"]
        axis = (neck[1] - neck[0]) / np.linalg.norm(neck[1] - neck[0])
        collar = 0.02 * k + _num(args, "collar", 0.25, -1, 1) * np.linalg.norm(neck[1] - neck[0])
        field = np.minimum(collar - (fit.co - neck[0]) @ axis, 0.05 * k - fit.head)
        arms = np.full(len(z), 1.0)
        for side, sign in (("L", 2), ("R", -2)):
            on = fit.limb == sign
            arms[on] = (sleeves - fit.along(2, side)[on]) * 0.55 * k
        hem = waist + 0.02 * k if kind == "dress" else hip[2] - _num(args, "length", 0.08, -0.3, 0.9) * leg
        field = np.where(np.abs(fit.limb) == 2, arms, np.minimum(field, z - hem))
    elif kind == "trousers":
        share = _num(args, "length", 0.96, 0.05, 0.99)
        field = np.minimum(waist - z, 1.0)
        for side, sign in (("L", 1), ("R", -1)):
            on = fit.limb == sign
            field[on] = np.minimum(field[on], (share - fit.along(1, side)[on]) * leg)
        field[np.abs(fit.limb) == 2] = -1
    else:
        field = None
    if kind in ("skirt", "dress", "cape"):
        flare = _num(args, "flare", {"skirt": 0.25, "dress": 0.22, "cape": 0.12}[kind], 0, 2)
        length = _num(args, "length", {"skirt": 0.55, "dress": 0.6, "cape": 0.9}[kind], 0.1, 1.05)
        cell = _num(args, "detail", 0.02, 0.004, 0.2) * k
        if kind == "cape":
            top = float(J["neck"][0][2] + 0.01 * k)
            drop = (top - ankle) * length
            open_ = math.radians(_num(args, "width_deg", 190, 60, 330))
            angles = np.linspace(math.pi / 2 - open_ / 2, math.pi / 2 + open_ / 2, max(24, int(open_ * 0.35 * k / cell)))
            keep = torso & (fit.head < 0.3)
        else:
            top = waist
            drop = (waist - ankle) * length
            angles = np.linspace(0, math.tau, max(48, int(math.tau * 0.25 * k / cell)), endpoint=False)
            keep = torso | legs
        # Characters face -Y in their rest pose; turn the sheet with those that do not.
        toe = sum((J[f"toe.{s}"][1] if f"toe.{s}" in J else J[f"foot.{s}"][1]) - J[f"foot.{s}"][0] for s in "LR")
        angles = angles + math.atan2(toe[1], toe[0]) + math.pi / 2
        sheet = _hang(fit, keep, top, drop, flare, ease, angles, kind != "cape", cell)
        sheet_keep = keep
    # Put the parts together.
    faces, co, weight, hang, groups = [], [], [], [], 0
    shell_n = 0
    if field is not None:
        polys, a, b, t = _clip(fit, field)
        p = fit.co[a] * (1 - t) + fit.co[b] * t
        w = fit.w[a] * (1 - t) + fit.w[b] * t
        me = _build_mesh("tmp garment", p, [i for f in polys for i in f], [len(f) for f in polys])
        bm = bmesh.new()
        bm.from_mesh(me)
        bpy.data.meshes.remove(me)
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        bm.verts.ensure_lookup_table()
        out = np.array([v.normal[:] for v in bm.verts])
        body_tree = BVHTree.FromPolygons(fit.co.tolist(), fit.tri.tolist())
        test = [body_tree.find_nearest((p[i] + out[i] * 0.004 * k).tolist()) for i in range(0, len(p), max(1, len(p) // 200))]
        if np.mean([((p[i] + out[i] * 0.004 * k) - np.array(h[0])) @ np.array(h[1]) for i, h in zip(range(0, len(p), max(1, len(p) // 200)), test)]) < 0:
            out = -out
            bmesh.ops.reverse_faces(bm, faces=bm.faces)
        near = [[e.other_vert(v).index for e in v.link_edges] for v in bm.verts]
        rim = np.array([v.is_boundary for v in bm.verts])
        level = np.zeros(len(p), bool)
        if kind != "trousers":  # a hem hangs level: where hips and thighs run into each other it must not be pushed down
            level = np.abs(fit.limb[a]) != 2
            edge = level & rim & (p[:, 2] < hem + 0.01 * k)
            out[edge, 2] = 0
            out[edge] /= np.maximum(np.linalg.norm(out[edge], axis=1, keepdims=True), 1e-6)
        q = p + out * ease
        for _ in range(4):  # cloth bridges the small hollows of the body
            m = np.array([q[n].mean(0) if n else q[i] for i, n in enumerate(near)])
            q = np.where(rim[:, None], q, q * 0.5 + m * 0.5)
        # Bodies are often built from parts that run into each other, so look for the outermost surface
        # near each point, of the body and of what it already wears, and stay outside that.
        # Arms and trunk do not push each other: a sleeve let out over the chest would spike as soon as the arm comes down.
        arm, arm_tri = np.abs(fit.limb[a]) == 2, (np.abs(fit.limb[fit.tri]) == 2).sum(1) > 1
        parts = [(BVHTree.FromPolygons(fit.co.tolist(), fit.tri[f].tolist()), ease, w) for f, w in ((arm_tri, arm), (~arm_tri, ~arm)) if f.any() and w.any()]
        layers = parts + [(tree, ease * 0.6, np.ones(len(q), bool)) for tree in _worn(body, rig, fit.space)]
        for last in (False, True):
            for tree, gap, which in layers:
                q = _outside(tree, q, out, gap, 0.05 * k, which)
            if not last:
                m = np.array([q[n].mean(0) if n else q[i] for i, n in enumerate(near)])
                q = np.where(rim[:, None], q, q * 0.4 + m * 0.6)
        if level.any():
            q[level, 2] = np.maximum(q[level, 2], hem)
        faces += [[v.index for v in f.verts] for f in bm.faces]
        bm.free()
        co, weight, hang = [q], [w], [np.zeros(len(q))]
        shell_n = len(q)
    if sheet is not None:
        rows, cols = sheet.shape[:2]
        closed = kind != "cape"
        at = lambda i, j: shell_n + i * cols + j % cols
        for i in range(rows - 1):
            for j in range(cols if closed else cols - 1):
                faces.append([at(i, j), at(i + 1, j), at(i + 1, j + 1), at(i, j + 1)])
        flat = sheet.reshape(-1, 3)
        w = _nearest_weights(fit, flat, sheet_keep).reshape(rows, cols, -1)
        for _ in range(8):  # skirts share the movement of both legs
            s = w.copy()
            s[1:] = (w[:-1] + w[1:]) / 2
            w = (s + np.roll(s, 1, 1) + np.roll(s, -1, 1)) / 3 if closed else np.concatenate([s[:, :1], (s[:, :-2] + s[:, 1:-1] + s[:, 2:]) / 3, s[:, -1:]], 1)
        if kind == "cape":  # hangs from the back, not from the legs
            w[1:] = np.linspace(1, 0, rows)[1:, None, None] * 0.2 * w[1:] + (1 - np.linspace(1, 0, rows)[1:, None, None] * 0.2) * w[:1].mean((0, 1))
        co.append(flat)
        weight.append(w.reshape(rows * cols, -1))
        hang.append(np.repeat(np.linspace(0, 1, rows), cols))
    co, weight, hang = np.concatenate(co), np.concatenate(weight), np.concatenate(hang)
    me = _build_mesh(name, co, [i for f in faces for i in f], [len(f) for f in faces], True)
    if kind == "dress":  # sew the top to the skirt
        bm = bmesh.new()
        bm.from_mesh(me)
        bm.verts.ensure_lookup_table()
        low = waist + 0.05 * k
        ring = [e for e in bm.edges if e.is_boundary and all(v.index < shell_n and v.co.z < low for v in e.verts)]
        first = [e for e in bm.edges if e.is_boundary and all(shell_n <= v.index < shell_n + sheet.shape[1] for v in e.verts)]
        bmesh.ops.bridge_loops(bm, edges=ring + first)
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        for f in bm.faces:
            f.smooth = True
        bm.to_mesh(me)
        bm.free()
    # Cloth length in meters as UVs, so fabrics keep their scale: around the body across, down the body along.
    uv = me.uv_layers.new(name="UVMap")
    loops = np.empty(len(me.loops), np.int32)
    me.loops.foreach_get("vertex_index", loops)
    turn = np.arctan2(co[:, 1] - hip[1], co[:, 0] - hip[0])[loops]
    start = np.empty(len(me.polygons), np.int32)
    me.polygons.foreach_get("loop_start", start)
    own = np.repeat(start, np.diff(np.append(start, len(loops))))
    turn += math.tau * np.round((turn[own] - turn) / math.tau)
    uv.data.foreach_set("uv", np.stack([turn * 0.18 * k, co[loops, 2]], -1).astype(np.float32).ravel())
    back = np.linalg.inv(fit.space[:3, :3])
    me.vertices.foreach_set("co", (co @ back.T).astype(np.float32).ravel())
    if np.linalg.det(back) < 0:
        raise OpError("the skeleton is mirrored; apply its scale first")
    me.update()
    o = bpy.data.objects.new(name, me)
    _scene().collection.objects.link(o)
    o.parent = rig
    o[KEY] = body.name
    if field is not None:
        o[KEY + "_ease"] = ease
    for i, b in enumerate(fit.bones):
        on = np.nonzero(weight[:, i] > 1e-4)[0]
        if len(on) and b in rig.data.bones:
            g = o.vertex_groups.new(name=b)
            for v in on:
                g.add([int(v)], float(weight[v, i]), "REPLACE")
    o.modifiers.new("Armature", "ARMATURE").object = rig
    color = _vec(args, "color", {"shirt": [0.12, 0.2, 0.32], "trousers": [0.05, 0.055, 0.07], "skirt": [0.25, 0.06, 0.09], "dress": [0.3, 0.05, 0.07], "cape": [0.16, 0.03, 0.03]}[kind], 0, 1)
    mat = _simple_material(f"{name} Fabric"[:63], color, 0.85)
    me.materials.append(mat)
    b = mat.node_tree.nodes.get("Principled BSDF")
    if b:
        b.inputs["Sheen Weight"].default_value = 0.25
    cloth = None
    if _bool(args, "cloth", False):
        if sheet is None:
            bpy.data.objects.remove(o)
            raise OpError("cloth is for the hanging kinds: skirt, dress and cape. Shirts and trousers follow the body")
        pin = o.vertex_groups.new(name="Held")
        for v in range(len(co)):
            pin.add([v], float(np.clip(1 - hang[v] * 14, 0, 1)), "REPLACE")
        cloth = op_cloth({"object": name, "preset": _choice(args, "fabric", "cotton", ("cotton", "silk", "denim", "leather")), "pin_group": "Held", "quality": 8,
                          "thickness": max(0.002, min(ease * 0.6, 0.012))})
        # The cloth keeps clear of what is worn under it too.
        under = max((float(c.get(KEY + "_ease", 0)) for c in rig.children if c.get(KEY) == body.name and c is not o), default=0.0)
        gap = max(0.002, min(ease * 0.4, 0.01)) + under
        if not any(m.type == "COLLISION" for m in body.modifiers):
            op_collision({"objects": [body.name], "thickness": gap, "friction": 5})
        elif body.collision:
            body.collision.thickness_outer = max(body.collision.thickness_outer, gap)
        # Skin hidden under other clothes must still stop the cloth, so the collision comes before the hiding.
        first = next((i for i, m in enumerate(body.modifiers) if m.type == "MASK"), None)
        at = next((i for i, m in enumerate(body.modifiers) if m.type == "COLLISION"), None)
        if first is not None and at is not None and at > first:
            body.modifiers.move(at, first)
    thick = o.modifiers.new("Thickness", "SOLIDIFY")
    thick.thickness, thick.offset = _num(args, "thickness", 0.0015, 0.0002, 0.05) / float(np.mean(rig.matrix_world.to_scale())), 1  # the modifier counts in the skeleton's own units
    hidden = 0
    if field is not None and _bool(args, "hide_body", True):
        # The skin under the fabric cannot poke through if it is not drawn. A margin stays at every hem.
        under = np.nonzero(field > 0.035 * k)[0]
        gname = f"Under {name}"[:63]
        g = body.vertex_groups.new(name=gname)
        g.add([int(v) for v in under], 1.0, "REPLACE")
        m = body.modifiers.new(gname, "MASK")
        m.vertex_group, m.invert_vertex_group = g.name, True
        hidden = len(under)
    bpy.context.view_layer.update()
    return {"garment": name, "kind": kind, "body": body.name, "armature": rig.name, "points": len(me.vertices), "ease_m": ease, "hidden_body_points": hidden,
            "cloth": {"preset": cloth["preset"], "next": "run bake_physics over the shot; start a few frames early so the cloth can settle"} if cloth else None}


OPS = {"garment_new": op_garment_new}
