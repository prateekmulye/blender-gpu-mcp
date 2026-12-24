"""The scene as solid things in space: what is there after modifiers, parents and
instancing, where it is, and how two of them stand to each other.

Used by the layout toolset. Reads only.
"""

import fnmatch
import math

import bpy
import mathutils
import numpy as np
from mathutils.bvhtree import BVHTree

from .ops import SOLID, OpError, _fcurves, _scene

MAX_TRIS = 3_000_000  # in one search tree
MAX_COPIES = 200_000  # instances read in one call


class Geo:
    """Points and triangles of one evaluated mesh, in its own space."""

    def __init__(self, me):
        self.co = np.empty(len(me.vertices) * 3, np.float32)
        me.vertices.foreach_get("co", self.co)
        self.co = self.co.reshape(-1, 3).astype(np.float64)
        me.calc_loop_triangles()
        self.tri = np.empty(len(me.loop_triangles) * 3, np.int32)
        me.loop_triangles.foreach_get("vertices", self.tri)
        self.tri = self.tri.reshape(-1, 3)
        self._closed = self._pieces = None

    @property
    def pieces(self):
        """For every point, a number shared by all points joined to it: petals merged into one mesh stay apart."""
        if self._pieces is None:
            lab = np.arange(len(self.co))
            while True:
                at = lab[self.tri]
                low = np.repeat(at.min(1), 3)
                if (low == at.ravel()).all():
                    break
                np.minimum.at(lab, at.ravel(), low)
                while (lab[lab] != lab).any():
                    lab = lab[lab]
            self._pieces = lab
        return self._pieces

    @property
    def closed(self):
        """Every edge has exactly two faces, so it has an inside."""
        if self._closed is None:
            e = np.sort(np.concatenate([self.tri[:, [0, 1]], self.tri[:, [1, 2]], self.tri[:, [2, 0]]]), axis=1)
            self._closed = bool(len(e)) and bool((np.unique(e, axis=0, return_counts=True)[1] == 2).all())
        return self._closed


def read(ob):
    """Geometry of an evaluated object, or None if it has no surface."""
    me = ob.to_mesh()
    try:
        got = Geo(me) if me is not None and len(me.polygons) else None
        return got if got and len(got.tri) else None
    finally:
        ob.to_mesh_clear()


class Thing:
    """One object, or one copy of an object made by an instancer."""

    def __init__(self, name, source, matrix, geo=None, copy_of=None, index=None):
        self.name, self.source, self.matrix = name, source, np.array(matrix, np.float64)
        self.copy_of, self.index = copy_of, index
        self._geo, self._co, self._tree = geo, None, None
        self._box = self._faces = None

    @property
    def geo(self):
        if self._geo is None:
            self._geo = read(self.source.evaluated_get(bpy.context.evaluated_depsgraph_get())) or False
        return self._geo or None

    @property
    def co(self):
        if self._co is None:
            self._co = self.geo.co @ self.matrix[:3, :3].T + self.matrix[:3, 3] if self.geo else np.zeros((0, 3))
        return self._co

    @property
    def tri(self):
        return self.geo.tri if self.geo else np.zeros((0, 3), np.int32)

    @property
    def box(self):
        if self._box is None:
            self._box = (self.co.min(0), self.co.max(0)) if len(self.co) else None
        return self._box

    @property
    def faces(self):
        """The box of every triangle."""
        if self._faces is None:
            c = self.co[self.tri]
            self._faces = c.min(1), c.max(1)
        return self._faces

    @property
    def tree(self):
        if self._tree is None:
            if len(self.tri) > MAX_TRIS:
                raise OpError(f"{self.name} has {len(self.tri):,} triangles, too many to measure. Give it fewer, or put it in ignore")
            self._tree = BVHTree.FromPolygons(self.co.tolist(), self.tri.tolist())
        return self._tree

    def at(self, matrix):
        """The same thing somewhere else."""
        return Thing(self.name, self.source, matrix, self._geo or self.geo, self.copy_of, self.index)

    def label(self):
        """How a reply names it: the object, or the instancer with the number of the copy."""
        if self.copy_of is None:
            return self.name
        out = {"object": self.copy_of, "copy": self.index, "of": self.source.name}
        o = bpy.data.objects.get(self.copy_of)
        ids = o.data.attributes.get("id") if o and o.type == "MESH" else None
        if ids is not None and ids.data_type == "INT" and self.index < len(ids.data):
            out["id"] = ids.data[self.index].value  # the plant's own number in an editable world
        return out


def only_mist(o):
    """True for a box that only holds fog: every material it wears has a volume and no surface."""
    mats = [s.material for s in o.material_slots if s.material]
    outs = [m.node_tree.get_output_node("ALL") if m.node_tree else None for m in mats]
    return bool(outs) and all(n is not None and n.inputs["Volume"].is_linked and not n.inputs["Surface"].is_linked for n in outs)


def things(copies=True, keep=None):
    """Everything with a surface that a render of this view layer shows. Second value: copies left unread."""
    scene, deps = _scene(), bpy.context.evaluated_depsgraph_get()
    out, shapes, left = [], {}, 0
    names = {o.name for o in scene.objects}
    for inst in deps.object_instances:
        ob = inst.object
        if ob.type not in SOLID:
            continue
        real = ob.original
        if not inst.is_instance:
            if real.hide_render or not inst.show_self or real.name not in names or keep and not keep(real):
                continue
            out.append(Thing(real.name, real, inst.matrix_world.copy()))
            continue
        boss = inst.parent.original if inst.parent else None
        if not copies or boss is None or boss.hide_render or keep and not keep(boss):
            continue
        if len(out) >= MAX_COPIES:
            left += 1
            continue
        key = (real.name, ob.data.as_pointer() if ob.data else 0)
        if key not in shapes:
            shapes[key] = read(ob) or False
        if shapes[key]:
            index = inst.persistent_id[0]
            out.append(Thing(f"{boss.name}[{index}]", real, inst.matrix_world.copy(), shapes[key], boss.name, index))
    return [t for t in out if t.copy_of or t.geo], left


def matches(name, patterns):
    """`*` stands for anything. Case matters, as it does in Blender."""
    return any(name == p or fnmatch.fnmatchcase(name, p.replace("[", "[[]")) for p in patterns)


def named(patterns, what="objects"):
    """Scene objects by name, by `*` pattern, or by the name of a collection they are in."""
    scene, out = _scene(), []
    for p in patterns:
        got = [o for o in scene.objects if matches(o.name, [p])]
        c = bpy.data.collections.get(p)
        if not got and c is not None:
            inside = set(c.all_objects)
            got = [o for o in scene.objects if o in inside]
        if not got:
            raise OpError(f"{what}: nothing in this scene is called {p!r}. Give an object, a collection or a pattern such as Beam*")
        out += [o for o in got if o not in out]
    return out


def family(o):
    """The object with everything parented to it, at any depth."""
    return [o, *o.children_recursive]


def keyed(o):
    """True if keys or a driver set its own location, rotation or scale."""
    ad = o.animation_data
    return bool(ad) and any(f.data_path.startswith(("location", "rotation", "scale", "delta_")) for f in [*_fcurves(ad), *ad.drivers])


def moves(o):
    """True if keys or a driver move it, or anything it hangs from."""
    while o is not None:
        if keyed(o) or any(not c.mute and c.type == "FOLLOW_PATH" for c in o.constraints):
            return True
        o = o.parent
    return False


# ---------------------------------------------------------------- measuring

def spread(co, tri, count):
    """Points spread over a surface by area. Fixed, so the same scene always measures the same."""
    if not len(tri):
        return co[:: max(1, len(co) // count)]
    a, b, c = (co[tri[:, i]] for i in range(3))
    area = np.linalg.norm(np.cross(b - a, c - a), axis=1)
    if area.sum() <= 0:
        return co[:: max(1, len(co) // count)]
    k = np.arange(count) + 0.5
    pick = np.minimum(np.searchsorted(np.cumsum(area) / area.sum(), k / count), len(area) - 1)
    u, v = (k * 0.7548776662466927) % 1, (k * 0.5698402909980532) % 1
    over = u + v > 1
    u[over], v[over] = 1 - u[over], 1 - v[over]
    return a[pick] + (b - a)[pick] * u[:, None] + (c - a)[pick] * v[:, None]


def lowest(co, n):
    """The points nearest the ground, all of them up to n, then a share of the rest."""
    order = np.argsort(co[:, 2], kind="stable")
    return np.concatenate([co[order[:n]], co[:: max(1, len(co) // n)]])


def touching_boxes(items, others, gap):
    """Index pairs whose bounding boxes come within gap of each other."""
    if not items or not others:
        return np.zeros((0, 2), int)
    alo, ahi = (np.array([t.box[i] for t in items]) for i in (0, 1))
    blo, bhi = (np.array([t.box[i] for t in others]) for i in (0, 1))
    out = []
    for i in range(0, len(items), 512):
        near = ((alo[i:i + 512, None] <= bhi[None] + gap) & (blo[None] <= ahi[i:i + 512, None] + gap)).all(2)
        out.append(np.argwhere(near) + [i, 0])
    return np.concatenate(out)


def inside(points, tree, far):
    """Which points lie within a closed surface: a ray out of it crosses the surface an odd number of times."""
    out = np.zeros(len(points), bool)
    way = mathutils.Vector((0.1379, 0.2718, 0.9524)).normalized()  # slanted, so it seldom runs along a face
    for i, p in enumerate(points):
        p, n = mathutils.Vector(p), 0
        for _ in range(64):
            hit = tree.ray_cast(p, way, far)[0]
            if hit is None:
                break
            n += 1
            p = hit + way * 1e-5
        out[i] = n % 2 == 1
    return out


def _within(pts, box, gap):
    return pts[((pts >= box[0] - gap) & (pts <= box[1] + gap)).all(1)]


def probes(t, box, gap, count=300):
    """Points of a thing's surface near a box: its corners there, and points between them. Empty if no face comes near."""
    lo, hi = t.faces
    near = ((lo <= box[1] + gap) & (hi >= box[0] - gap)).all(1)
    if not near.any():
        return np.zeros((0, 3))
    tri = t.tri[near]
    pts = _within(t.co[np.unique(tri)], box, gap)
    pts = pts[:: max(1, len(pts) // count)]
    for n in (1000, 20_000, 200_000):  # a small box on a large face takes many tries
        more = _within(spread(t.co, tri, n), box, gap)
        if len(more) >= 60:
            break
    return np.concatenate([pts, more[:: max(1, len(more) // count)]])


def distance(a, b, limit=None):
    """Shortest way between two surfaces: (metres, point on a, point on b), or None beyond limit. 0 if they cross."""
    if limit is not None and not len(touching_boxes([a], [b], limit)):
        return None
    hit = a.tree.overlap(b.tree)
    if hit:
        p = a.co[a.tri[hit[0][0]]].mean(0)
        return 0.0, p, p
    best = None
    for one, two in ((a, b), (b, a)):
        if limit is None:
            pts = np.concatenate([one.co[:: max(1, len(one.co) // 1500)], spread(one.co, one.tri, 600)])
        else:
            pts = probes(one, two.box, limit)
            if not len(pts):
                return None
        for p in pts:
            q, _n, _i, d = two.tree.find_nearest(p) if limit is None else two.tree.find_nearest(p, limit * 2 + 0.05)
            if q is not None and (best is None or d < best[0]):
                best = (d, p, q) if one is a else (d, q, p)
    if best is None:
        return None
    # Walk back and forth between the surfaces: the samples only had to land near the closest place.
    d, _p, q = best
    for _ in range(40):
        p = a.tree.find_nearest(q)[0]
        q, _n, _i, now = b.tree.find_nearest(p)
        if d - now < 1e-7:
            d = min(d, now)
            break
        d = now
    if limit is not None and d > limit:
        return None
    return float(d), np.array(p), np.array(q)


def _depth_in_sheet(one, faces, two, theirs):
    """How far the pieces of one that cross a surface go through it: (metres, where, share of its height that is under if the surface is ground, else None).
    In ground the part below counts, in a wall or a cloth the smaller part. Each piece is judged by itself, and the worst one is told."""
    lab = one.geo.pieces
    crossing = np.unique(lab[one.tri[faces][:, 0]])
    crossing = crossing[:: max(1, len(crossing) // 200)]
    pts = np.flatnonzero(np.isin(lab, crossing))
    each = max(8, 3000 // len(crossing))
    order = pts[np.argsort(lab[pts], kind="stable")]
    _u, start, many = np.unique(lab[order], return_index=True, return_counts=True)
    far, level, spans = [], [], []
    for s, n in zip(start, many):
        sides = {1: (0.0, None), -1: (0.0, None)}
        for i in order[s : s + n : max(1, n // each)]:
            p = mathutils.Vector(one.co[i])
            q, normal, _f, d = two.tree.find_nearest(p)
            level.append(abs(normal.z))
            up = normal if abs(normal.z) < 1e-6 else normal * math.copysign(1, normal.z)
            side = 1 if (p - q).dot(up) >= 0 else -1
            if d > sides[side][0]:
                sides[side] = (float(d), one.co[i])
        size = np.ptp(one.co[order[s : s + n]], axis=0)
        spans.append(size[:2])
        far.append((sides, float(size[2])))
    # Ground is level and wider than what stands on it; a leaf is neither the ground of a post nor of a wall.
    lab = two.geo.pieces
    names, at = np.unique(lab, return_inverse=True)
    lo, hi = np.full((len(names), 2), np.inf), np.full((len(names), 2), -np.inf)
    np.minimum.at(lo, at, two.co[:, :2])
    np.maximum.at(hi, at, two.co[:, :2])
    crossed = np.isin(names, lab[two.tri[theirs][:, 0]])
    wide = (hi - lo)[crossed].max(0)
    ground = bool(level) and float(np.mean(level)) > 0.5 and bool((wide >= np.median(spans, axis=0)).all())
    if ground:
        sides, high = max(far, key=lambda f: f[0][-1][0] / max(f[1], 1e-9))
        return (*sides[-1], min(1.0, sides[-1][0] / high) if high > 1e-9 else 0.0)
    return (*max((min(s.values(), key=lambda x: x[0]) for s, _h in far), key=lambda x: x[0]), None)


def _held(one, two):
    """Points of one that are inside two, which is closed."""
    pts = probes(one, two.box, 0.0)
    return pts[inside(pts, two.tree, 2 * float(np.linalg.norm(two.box[1] - two.box[0])) + 1)] if len(pts) else pts


def cut(a, b):
    """How deep two things are in each other: (metres, where, which is whole inside or None, share of one's height that is in the ground or None), or None if they only touch.
    The depth is that of the deepest point of one below the surface of the other."""
    pairs = a.tree.overlap(b.tree)
    best, whole = None, None
    if pairs and not (a.geo.closed and b.geo.closed):  # a sheet has no inside
        hit = np.array(pairs)
        mine, theirs = np.unique(hit[:, 0]), np.unique(hit[:, 1])
        ways = [(a, mine, b, theirs)] if not b.geo.closed else []
        ways += [(b, theirs, a, mine)] if not a.geo.closed else []
        far, at, ground = min((_depth_in_sheet(*w) for w in ways), key=lambda r: r[0])
        for one, two in ((a, b), (b, a)):
            if ground is None and two.geo.closed:  # a leaf stuck in a post is as deep as the leaf goes in
                deep = [(two.tree.find_nearest(p)[3], p) for p in _held(one, two)]
                if deep:
                    far, at = min((far, at), max(deep, key=lambda d: d[0]), key=lambda d: d[0])
        return None if at is None else (far, at, None, ground)
    for one, two in ((a, b), (b, a)):
        if not two.geo.closed:
            continue
        pts = _held(one, two)
        for p in pts:
            q, _n, _i, d = two.tree.find_nearest(p)
            if q is not None and (best is None or d > best[0]):
                best = (float(d), p)
        if not pairs and len(pts):
            whole = one.name
    return None if best is None else (best[0], best[1], whole, None)


class Union:
    """Many things as one surface that remembers whose each face is."""

    def __init__(self, items):
        self.items = items
        n = sum(len(t.tri) for t in items)
        if n > MAX_TRIS:
            raise OpError(f"{n:,} triangles are too many to search at once. Name fewer objects, or put heavy ones in ignore")
        start = np.cumsum([0] + [len(t.co) for t in items])
        self.co = np.concatenate([t.co for t in items]) if items else np.zeros((0, 3))
        self.tri = np.concatenate([t.tri + s for t, s in zip(items, start)]) if items else np.zeros((0, 3), int)
        self.owner = np.repeat(np.arange(len(items)), [len(t.tri) for t in items])
        self.tree = BVHTree.FromPolygons(self.co.tolist(), self.tri.tolist()) if len(self.tri) else None

    def ray(self, start, way, far=1e6, skip=()):
        """First face of something not in skip: (point, normal, thing, metres) or None."""
        if self.tree is None:
            return None
        way = mathutils.Vector(way).normalized()
        at, gone = mathutils.Vector(start), 0.0
        for _ in range(64):
            hit, n, i, d = self.tree.ray_cast(at, way, far - gone)
            if hit is None:
                return None
            gone += d
            t = self.items[self.owner[i]]
            if t not in skip:
                return hit, n, t, gone
            at, gone = hit + way * 1e-5, gone + 1e-5
        return None


def r3(v, n=3):
    return [round(float(x), n) for x in v]
