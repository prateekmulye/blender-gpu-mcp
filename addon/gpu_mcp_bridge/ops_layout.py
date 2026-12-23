"""Layout toolset, part two: where things stand.

arrange puts objects against each other: in line, evenly spaced, on a surface.
layout_check finds what stands wrong and names it: things that float, cut into
each other, come too close, stick out of what should hold them, or block a path.
"""

import heapq
import math

import bpy
import mathutils
import numpy as np

from . import layout_geo as G
from .ops import OpError, _choice, _int, _num, _scene, _vec, progress

MAX_SOLIDS = 3000
MAX_PAIRS = 20_000
AXES = {"x": 0, "y": 1, "z": 2}


# ---------------------------------------------------------------- arrange

class Group:
    """An object with everything hanging from it, moved as one."""

    def __init__(self, o, deps):
        self.o = o
        self.parts = [G.Thing(x.name, x, x.evaluated_get(deps).matrix_world) for x in G.family(o) if x.type in G.SOLID]
        self.parts = [t for t in self.parts if t.geo]
        self.was = np.array(o.matrix_world, np.float64)
        self.now = self.was.copy()

    @property
    def co(self):
        """Every point where the group stands now."""
        if not self.parts:
            return self.now[:3, 3][None]
        way = self.now @ np.linalg.inv(self.was)
        co = np.concatenate([t.co for t in self.parts])
        return co @ way[:3, :3].T + way[:3, 3]

    @property
    def tri(self):
        start = np.cumsum([0] + [len(t.co) for t in self.parts])
        return np.concatenate([t.tri + s for t, s in zip(self.parts, start)]) if self.parts else np.zeros((0, 3), int)

    def shift(self, v):
        self.now[:3, 3] += v

    def turn(self, rot, about):
        m = np.eye(4)
        m[:3, :3] = rot
        m[:3, 3] = about - rot @ about
        self.now = m @ self.now


def _may_move(o):
    if o.library or not o.is_editable:
        raise OpError(f"{o.name} is linked from another file and cannot be moved here")
    if any(o.lock_location):
        raise OpError(f"{o.name} is locked by the artist. Unlock its location first, or leave it out")
    if G.keyed(o):
        raise OpError(f"{o.name} has keys or a driver on its place, which would put it back. Key the new place with keyframe instead")


def _where(co, side):
    lo, hi = co.min(0), co.max(0)
    return {"min": lo, "max": hi, "center": (lo + hi) / 2}[side]


def _align(groups, args):
    axes = args.get("axes") or ["x"]
    side = _choice(args, "side", "center", ("min", "center", "max", "origin"))
    to = args.get("to")
    if isinstance(to, list):
        goal = np.array(_vec(args, "to", None), float)
    else:
        first = Group(G.named([to], "to")[0], bpy.context.evaluated_depsgraph_get()) if to else groups[0]
        goal = first.now[:3, 3].copy() if side == "origin" else _where(first.co, side)
    for g in groups:
        at = g.now[:3, 3] if side == "origin" else _where(g.co, side)
        v = np.zeros(3)
        for a in axes:
            v[AXES[a]] = (goal - at)[AXES[a]]
        g.shift(v)


def _distribute(groups, args):
    axes = args.get("axes") or ["x"]
    if len(axes) != 1:
        raise OpError("distribute works along one axis at a time")
    k = AXES[axes[0]]
    if len(groups) < 2 or len(groups) < 3 and "gap" not in args:
        raise OpError("distribute needs 3 objects, or 2 and a gap")
    box = [(g, g.co[:, k].min(), g.co[:, k].max()) for g in groups]
    box.sort(key=lambda b: b[1] + b[2])
    if "gap" in args:
        gap = _num(args, "gap", 0, -1000, 10000)
    else:
        gap = (box[-1][2] - box[0][1] - sum(hi - lo for _g, lo, hi in box)) / (len(box) - 1)
    at = box[0][1]
    for g, lo, hi in box:
        v = np.zeros(3)
        v[k] = at - lo
        g.shift(v)
        at += hi - lo + gap
    return {"gap_m": round(gap, 4)}


def _turned(a, b, share=1.0):
    """The smallest turn that takes direction a to b, or part of the way."""
    q = mathutils.Vector(a).rotation_difference(mathutils.Vector(b))
    return np.array(mathutils.Quaternion().slerp(q, share).to_matrix(), float)


def _thin(co, n):
    return co[:: max(1, len(co) // n)]


def _snap(g, land, way, args):
    """Set one group down on a surface along a direction. way points at the surface."""
    lean = _num(args, "lean", 0.0, 0, 1)
    contact = _choice(args, "contact", "no_gap" if lean < 1 else "touch", ("touch", "middle", "no_gap"))
    clear = _num(args, "clearance", 0.0, -100, 100)
    co = g.co
    deep = co @ way
    tall = max(float(np.ptp(deep)), 1e-3)

    def base(co):
        deep = co @ way
        return co[deep >= deep.max() - max(0.02 * tall, 1e-5)]

    def drop(p):
        """From a point of the underside to the surface: positive is a gap, negative is buried."""
        # Start inside the object's own height, so a roof above it is not what it is set on.
        for up in (tall, 1e4):
            hit = land.ray(p - way * up, way)
            if hit:
                return hit[3] - up, np.array(hit[1])
        return None

    foot = base(co)
    middle = (foot.min(0) + foot.max(0)) / 2
    middle = middle - way * (middle @ way - foot.max(0) @ way) if abs(way).max() < 1 else middle
    hits = [h for h in (drop(p) for p in [middle, *_thin(foot, 60)]) if h]
    if not hits:
        raise OpError(f"{g.o.name}: no surface of {', '.join(sorted({t.name for t in land.items})[:3])} lies in that direction. Move it over the surface first")
    normal = np.mean([n if n @ way < 0 else -n for _d, n in hits], axis=0)
    normal /= np.linalg.norm(normal)
    slope = math.degrees(math.acos(max(-1, min(1, float(-normal @ way)))))
    if lean and slope > 0.01:
        g.turn(_turned(-way, normal, lean), middle)
        co = g.co
        foot = base(co) if lean < 1 else co[co @ -normal >= (co @ -normal).max() - max(0.02 * tall, 1e-5)]
        middle = (foot.min(0) + foot.max(0)) / 2
    if contact == "middle":
        got = drop(middle) or hits[0]
        move = got[0]
    elif contact == "no_gap":
        # The whole underside is on or in the surface.
        got = [h[0] for h in (drop(p) for p in _thin(foot, 400)) if h]
        move = max(got) if got else hits[0][0]
    else:
        got = [h[0] for h in (drop(p) for p in np.concatenate([_thin(foot, 400), _thin(co, 800)])) if h]
        # The surface may poke up between the object's corners: look from its side too.
        lo, hi = co.min(0), co.max(0)
        side = np.abs(way) < 0.999
        mine = G.Union([_Solid(co, g.tri)])
        near = land.co[((land.co >= lo - 1e-6) | ~side).all(1) & ((land.co <= hi + 1e-6) | ~side).all(1)]
        for p in _thin(near, 800):
            hit = mine.ray(p + way * 2 * tall + way * 1e-3, -way)
            if hit:
                got.append(hit[3] - 2 * tall - 1e-3)
        move = min(got) if got else hits[0][0]
    g.shift(way * (move - clear))
    left = [h[0] for h in (drop(p) for p in _thin(base(g.co) if lean < 1 else foot + way * (move - clear), 200)) if h]
    return {"slope_deg": round(slope, 2), "leans_deg": round(slope * lean, 2), "largest_gap_m": round(max(0.0, *left), 4) if left else 0.0,
            "deepest_in_surface_m": round(max(0.0, *(-v for v in left)), 4) if left else 0.0}


class _Solid:
    def __init__(self, co, tri):
        self.co, self.tri, self.name = co, tri, ""


def _pivot(o, args):
    """Move the origin and leave everything visible where it is."""
    _may_move(o)
    if o.type != "MESH":
        raise OpError(f"{o.name} is not a mesh; only a mesh's origin can be moved here")
    if o.data.users > 1:
        raise OpError(f"{o.name} shares its mesh with {', '.join(x.name for x in bpy.data.objects if x.data == o.data and x != o)}, which would move too. Make it a single user first")
    if o.data.library or o.mode != "OBJECT":
        raise OpError(f"{o.name} cannot be changed: its mesh is linked, or it is not in object mode")
    before = G.Thing(o.name, o, o.evaluated_get(bpy.context.evaluated_depsgraph_get()).matrix_world)
    if not before.geo:
        raise OpError(f"{o.name} has no surface")
    old, lo, hi = before.co, *before.box
    at = args.get("at", "base")
    if isinstance(at, list):
        goal = np.array(_vec(args, "at", None), float)
    elif at == "base":
        goal = np.array([*((lo + hi) / 2)[:2], lo[2]])
    elif at == "center":
        goal = (lo + hi) / 2
    else:
        raise OpError("at is base, center or a place [x, y, z]")
    was = o.matrix_world.copy()
    if abs(was.determinant()) < 1e-12:
        raise OpError(f"{o.name} has a scale of 0")
    step = was.inverted() @ mathutils.Vector(goal)
    kids = [(k, k.matrix_parent_inverse.copy()) for k in o.children]

    def go(v):
        o.data.transform(mathutils.Matrix.Translation(-v), shape_keys=True)
        o.matrix_world = o.matrix_world @ mathutils.Matrix.Translation(v)
        for k in o.children:
            k.matrix_parent_inverse = mathutils.Matrix.Translation(-v) @ k.matrix_parent_inverse
        bpy.context.view_layer.update()
    go(step)
    now = G.Thing(o.name, o, o.evaluated_get(bpy.context.evaluated_depsgraph_get()).matrix_world).co
    off = np.abs(now - old).max() if now.shape == old.shape else math.inf
    if off > 1e-4 * max(1.0, float(np.abs(old).max())):
        go(-step)
        for k, inv in kids:
            k.matrix_parent_inverse = inv
        raise OpError(f"{o.name} would change shape: a modifier or constraint measures from its origin. Nothing was changed")
    return {"name": o.name, "origin": G.r3(o.matrix_world.translation), "moved_m": 0.0}


def op_arrange(args):
    action = _choice(args, "action", None, ("align", "distribute", "snap", "origin"))
    objs = G.named(args["objects"])
    bpy.context.view_layer.update()
    if action == "origin":
        if args.get("preview"):
            raise OpError("origin has no preview: nothing visible changes")
        for o in objs:
            _may_move(o)
        return {"changed": [_pivot(o, args) for o in objs]}
    deps = bpy.context.evaluated_depsgraph_get()
    tops = [o for o in objs if not any(p in objs for p in _above(o))]
    fixed = action == "align" and not args.get("to")
    for o in tops[1:] if fixed else tops:
        _may_move(o)
    groups = [Group(o, deps) for o in tops]
    extra = {}
    if action == "align":
        _align(groups, args)
    elif action == "distribute":
        extra = _distribute(groups, args)
    else:
        if not args.get("to"):
            raise OpError("snap needs to: the object, collection or pattern to set things on")
        to = args["to"] if isinstance(args["to"], str) else None
        if to is None:
            raise OpError("snap needs the name of a surface, not a place")
        mine = {x for o in tops for x in G.family(o)}
        land = [o for o in G.named([to], "to") if o not in mine and o.type in G.SOLID]
        land = [t for t in (G.Thing(o.name, o, o.evaluated_get(deps).matrix_world) for o in land) if t.geo]
        if not land:
            raise OpError(f"{to} has no surface to stand on")
        land = G.Union(land)
        way = args.get("direction", "down")
        way = np.array({"down": [0, 0, -1], "up": [0, 0, 1]}.get(way, way) if isinstance(way, str) else _vec(args, "direction", None), float) if way in ("down", "up") or isinstance(way, list) else None
        if way is None or np.linalg.norm(way) < 1e-9:
            raise OpError("direction is down, up or [x, y, z]")
        way /= np.linalg.norm(way)
        extra = {"stands": {g.o.name: _snap(g, land, way, args) for g in groups}}
    rows = []
    for g in groups:
        loc = g.now[:3, 3] - g.was[:3, 3]
        rows.append({"name": g.o.name, "moved_m": round(float(np.linalg.norm(loc)), 5), "by": G.r3(loc, 5), **({"carries": len(G.family(g.o)) - 1} if g.o.children else {})})
    if args.get("preview"):
        return {"preview": True, "would_change": rows, **extra}
    was = [(g.o, {k: getattr(g.o, k)[:] for k in ("location", "rotation_euler", "rotation_quaternion", "rotation_axis_angle", "scale")}) for g in groups]
    for g in groups:
        if np.abs(g.now - g.was).max() > 1e-7:
            if np.abs(g.now[:3, :3] - g.was[:3, :3]).max() < 1e-9:  # only a move: leave rotation and scale exactly as written
                p = g.o.matrix_world.copy()
                p.translation = mathutils.Vector(g.now[:3, 3])
                keep = {k: getattr(g.o, k)[:] for k in ("rotation_euler", "rotation_quaternion", "rotation_axis_angle", "scale")}
                g.o.matrix_world = p
                for k, v in keep.items():
                    setattr(g.o, k, v)
            else:
                g.o.matrix_world = mathutils.Matrix(g.now.tolist())
    bpy.context.view_layer.update()
    for g in groups:
        off = np.abs(np.array(g.o.matrix_world) - g.now).max()
        if off > 1e-4 * max(1.0, float(np.abs(g.now[:3, 3]).max())):
            for o, values in was:
                for k, v in values.items():
                    setattr(o, k, v)
            bpy.context.view_layer.update()
            raise OpError(f"{g.o.name} does not go where it is put: a constraint or a squashed parent holds it. Nothing was changed")
    return {"changed": rows, **extra}


def _above(o):
    while o.parent:
        o = o.parent
        yield o


# ---------------------------------------------------------------- layout_check

def _pairs_allowed(allow):
    rules = [(r["a"], r["b"], r.get("max_depth")) for r in allow or []]

    def ok(a, b, depth=0.0):
        return any((G.matches(a, [x]) and G.matches(b, [y]) or G.matches(a, [y]) and G.matches(b, [x])) and (m is None or depth <= m) for x, y, m in rules)
    return ok


def _surrounds(items):
    """A sky dome or a backdrop room: everything else is inside its box."""
    if len(items) < 3:
        return []
    lo, hi = (np.array([t.box[i] for t in items]) for i in (0, 1))
    out = []
    for i in range(len(items)):
        rest = np.arange(len(items)) != i
        if (lo[i] < lo[rest].min(0)).all() and (hi[i] > hi[rest].max(0)).all():
            out.append(items[i])
    return out


def _groups(n, links):
    """Which things hold together: a number per thing."""
    top = list(range(n))

    def find(i):
        while top[i] != i:
            top[i] = top[top[i]]
            i = top[i]
        return i
    for a, b in links:
        top[find(a)] = find(b)
    return [find(i) for i in range(n)]


def _floating(items, links, union, gap, skip, asked):
    """Groups of touching things with air under them."""
    of, out = _groups(len(items), links), []
    area = {}
    for i, t in enumerate(items):
        w = t.box[1] - t.box[0]
        area[of[i]] = max(area.get(of[i], 0), float(w[0] * w[1]))
    base = max(area, key=area.get) if area else None
    members = {}
    for i, g in enumerate(of):
        members.setdefault(g, []).append(items[i])
    for g, ts in members.items():
        if g == base or all(t in skip for t in ts) or asked is not None and not any(t in asked for t in ts):
            continue
        low = min(float(t.box[0][2]) for t in ts)
        best = None
        for t in ts:
            pts = np.concatenate([G.lowest(t.co, 200), G.spread(t.co, t.tri, 100)])
            for p in pts:
                hit = union.ray(p + [0, 0, 1e-4], (0, 0, -1), skip=ts)
                if hit and (best is None or hit[3] < best[0]):
                    best = (hit[3] - 1e-4, hit[2], p)
        row = {"kind": "floating", "object": min(ts, key=lambda t: t.box[0][2]).label(), "lowest_z": round(low, 4)}
        if len(ts) > 1:
            row["with"] = [t.name for t in ts if t.name != min(ts, key=lambda t: t.box[0][2]).name][:10]
        if best is None:
            if len(ts) * 2 > len(items) and len(ts) > 2:  # most of the scene in one piece is the ground, even beside a wider backdrop
                continue
            row.update(kind="nothing_below", say="nothing is under it")
        elif best[0] > gap:
            row.update(distance_m=round(best[0], 4), above=best[1].label(), at=G.r3(best[2]))
        else:
            continue
        out.append(row)
    return out


def _path_points(p):
    if "along" in p:
        o = G.named([p["along"]], "along")[0]
        if o.type != "CURVE":
            raise OpError(f"{o.name} is not a curve")
        me = o.evaluated_get(bpy.context.evaluated_depsgraph_get()).to_mesh()
        co = [o.matrix_world @ v.co for v in me.vertices] if me else []
        o.evaluated_get(bpy.context.evaluated_depsgraph_get()).to_mesh_clear()
        if len(co) < 2:
            raise OpError(f"{o.name} has no length")
        return np.array(co, float)
    if len(p.get("points") or []) < 2:
        raise OpError("a path needs points (at least 2) or along (a curve)")
    return np.array(p["points"], float)


def _walk(p, items):
    """Walk a body along a path and stop where it cannot go on."""
    pts = _path_points(p)
    wide, tall = _num(p, "width", 0.6, 0.05, 100), _num(p, "height", 1.9, 0.1, 100)
    step, slope = _num(p, "step", 0.2, 0.0, 10), _num(p, "slope_deg", 45, 0, 89)
    name = p.get("name", "path")
    lo, hi = pts.min(0) - [wide, wide, tall + 5], pts.max(0) + [wide, wide, tall + 5]
    near = [t for t in items if (t.box[0] <= hi).all() and (t.box[1] >= lo).all()]
    world = G.Union(near)
    pace = min(0.1, wide / 3)
    length = np.r_[0, np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))]
    n = min(20_000, max(2, int(length[-1] / pace) + 1))
    s = np.linspace(0, length[-1], n)
    line = np.stack([np.interp(s, length, pts[:, k]) for k in range(3)], 1)
    out, floor, blocked, last = [], None, set(), None
    for i, c in enumerate(line):
        flat = line[min(i + 1, n - 1)] - line[max(i - 1, 0)]
        flat = np.array([flat[0], flat[1], 0.0])
        flat = flat / np.linalg.norm(flat) if np.linalg.norm(flat) > 1e-9 else np.array([1.0, 0, 0])
        side = np.array([-flat[1], flat[0], 0])
        eye = (c[2] if floor is None else floor) + tall * 0.6
        hit = world.ray([c[0], c[1], eye], (0, 0, -1), eye - min(c[2], floor if floor is not None else c[2]) + 5)
        at = [round(float(c[0]), 2), round(float(c[1]), 2)]
        if hit is None:
            if last != "hole":
                out.append({"kind": "no_floor", "path": name, "after_m": round(float(s[i]), 2), "at": [*at, round(float(c[2]), 2)]})
            last = "hole"
            continue
        z, up = float(hit[0].z), abs(hit[1].z)
        rise = 0.0 if floor is None else z - floor
        if abs(rise) > step + 1e-3:
            who = hit[2]
            key = (who.name, "step", rise > 0)
            if key not in blocked:
                blocked.add(key)
                out.append({"kind": "blocked" if rise > 0 else "drop", "path": name, "object": who.label(), "after_m": round(float(s[i]), 2), "at": [*at, round(z, 3)],
                            "distance_m": round(abs(rise), 3), "say": f"a step {'up' if rise > 0 else 'down'} of {abs(rise):.2f} m, more than {step:g}"})
            if rise > 0:  # go on as if it were taken away
                under = world.ray([c[0], c[1], eye], (0, 0, -1), skip=[who])
                z = float(under[0].z) if under and abs(under[0].z - floor) <= step * 3 else floor
        elif up < math.cos(math.radians(slope)) and (hit[2].name, "steep") not in blocked:
            blocked.add((hit[2].name, "steep"))
            out.append({"kind": "too_steep", "path": name, "object": hit[2].label(), "after_m": round(float(s[i]), 2), "at": [*at, round(z, 3)], "slope_deg": round(math.degrees(math.acos(up)), 1)})
        floor, last = z, None
        # The body: rays across its width at several heights above what a foot can step over, and up to the head.
        for h in np.linspace(min(step * 1.5 + 0.02, tall / 2), tall, 7):
            for a, b in ((c - side * wide / 2, side), (c + side * wide / 2, -side)):
                got = world.ray([a[0], a[1], z + h], b, wide)
                if got and (got[2].name, "body") not in blocked:
                    blocked.add((got[2].name, "body"))
                    out.append({"kind": "blocked", "path": name, "object": got[2].label(), "after_m": round(float(s[i]), 2), "at": G.r3(got[0]),
                                "say": f"in the way {h:.2f} m above the floor"})
        for k in (-0.45, 0, 0.45):
            a = c + side * wide * k
            got = world.ray([a[0], a[1], z + step * 1.5 + 0.02], (0, 0, 1), tall - step * 1.5 - 0.02)
            if got and (got[2].name, "body") not in blocked:
                blocked.add((got[2].name, "body"))
                out.append({"kind": "blocked", "path": name, "object": got[2].label(), "after_m": round(float(s[i]), 2), "at": G.r3(got[0]),
                            "distance_m": round(float(got[0].z) - z, 3), "say": f"headroom is {float(got[0].z) - z:.2f} m, less than {tall:g}"})
    return out, {"path": name, "length_m": round(float(length[-1]), 2), "clear": not out}


def _measure(items, asked, args, cutting=True):
    """Everything about the pairs: links between touching things, and what cuts into what.
    With asked, only as much as it takes to know what they cut into and what holds them up."""
    gap = _num(args, "tolerance", 0.01, 0.0, 10)
    allowed = _pairs_allowed(args.get("allow"))
    pairs = G.touching_boxes(items, items, gap)
    pairs = pairs[pairs[:, 0] < pairs[:, 1]] if len(pairs) else pairs
    links, cuts, expected, done = [], [], 0, 0

    def compare(i, j, tell):
        nonlocal expected, done
        a, b = items[i], items[j]
        done += 1
        if done % 500 == 0:
            progress(f"compared {done} of at most {len(pairs)} pairs")
        d = G.distance(a, b, gap)
        if d is None:
            within = any((p.box[0] >= q.box[0]).all() and (p.box[1] <= q.box[1]).all() for p, q in ((a, b), (b, a)))
            deep = G.cut(a, b) if within else None
            if deep is None or deep[2] is None:
                return
        else:
            deep = G.cut(a, b) if tell and d[0] == 0 else None
        links.append((i, j))
        if not tell or deep is None or deep[0] <= gap:
            return
        whole = deep[2]
        if allowed(a.name, b.name, deep[0]):
            expected += 1
            return
        row = {"kind": "inside" if whole else "cuts_into", "objects": [a.label(), b.label()], "distance_m": round(deep[0], 4), "at": G.r3(deep[1])}
        if whole:
            row["whole"] = whole
        # Set into the ground is how things stand; more than half is a mistake.
        if deep[3] is not None:
            row["kind"], row["share_of_height"] = "sunk", round(deep[3], 2)
        if row["kind"] == "sunk" and row["share_of_height"] <= 0.5:
            return
        cuts.append(row)

    if asked is None:
        for i, j in pairs[:MAX_PAIRS].tolist():
            compare(i, j, cutting)
        return links, cuts, expected, len(pairs) > MAX_PAIRS
    near, seen = {}, set()
    for i, j in pairs.tolist():
        near.setdefault(i, []).append(j)
        near.setdefault(j, []).append(i)
    mine = [i for i, t in enumerate(items) if t in asked]
    wide = [float(np.prod((t.box[1] - t.box[0])[:2])) for t in items]
    base = int(np.argmax(wide)) if wide else -1  # as in _floating: what covers the most is the ground
    for i in mine if cutting else []:
        for j in near.get(i, []):
            if (min(i, j), max(i, j)) not in seen and done < MAX_PAIRS:
                seen.add((min(i, j), max(i, j)))
                compare(min(i, j), max(i, j), True)
    if "floating" in (args.get("checks") or ["floating"]):
        top, joined, known = list(range(len(items))), {}, 0

        def root(i):
            while top[i] != i:
                top[i] = top[top[i]]
                i = top[i]
            return i

        def learn():
            nonlocal known
            for x, y in links[known:]:
                top[root(x)] = root(y)
                joined.setdefault(x, []).append(y)
                joined.setdefault(y, []).append(x)
            known = len(links)
        learn()
        for start in mine:  # from each thing outwards, the widest neighbour first, until the ground holds it
            queue, been = [(-wide[start], start)], set()
            while queue and root(start) != root(base) and done < MAX_PAIRS:
                i = heapq.heappop(queue)[1]
                if i in been:
                    continue
                been.add(i)
                for j in sorted(near.get(i, []), key=lambda k: -wide[k]):
                    pair = (min(i, j), max(i, j))
                    if pair not in seen and root(i) != root(j):  # what already hangs together tells nothing new
                        seen.add(pair)
                        compare(*pair, False)
                        learn()
                        if root(start) == root(base):
                            break
                for j in joined.get(i, []):
                    if j not in been:
                        heapq.heappush(queue, (-wide[j], j))
    return links, cuts, expected, done >= MAX_PAIRS


def _between(args, items):
    """Named distances and containers."""
    out, good = [], []

    def pick(p, what):
        objs = {o.name for o in G.named([p], what)}
        return [t for t in items if t.name in objs]
    for r in args.get("clearance") or []:
        for a in pick(r["a"], "clearance"):
            for b in pick(r["b"], "clearance"):
                if a.name == b.name:
                    continue
                got = G.distance(a, b)
                row = {"objects": [a.label(), b.label()], "distance_m": round(got[0], 4), "wanted_m": r["min"], "at": G.r3(got[1])}
                (out if got[0] < r["min"] else good).append({"kind": "too_close", **row} if got[0] < r["min"] else row)
    for r in args.get("inside") or []:
        for box in pick(r["of"], "inside")[:1]:
            for t in pick(r["object"], "inside"):
                pts = np.concatenate([_thin(t.co, 800), G.spread(t.co, t.tri, 300)])
                if box.geo.closed:
                    out_there = pts[~G.inside(pts, box.tree, 1e5)]
                    far = [(box.tree.find_nearest(p)[3], p) for p in out_there]
                else:
                    over = np.maximum(box.box[0] - pts, pts - box.box[1]).max(1)
                    far = [(v, p) for v, p in zip(over, pts) if v > 0]
                far = max(far, key=lambda v: v[0]) if far else (0, None)
                if far[0] > _num(args, "tolerance", 0.01, 0.0, 10):
                    out.append({"kind": "sticks_out", "objects": [t.label(), box.label()], "distance_m": round(float(far[0]), 4), "at": G.r3(far[1])})
                else:
                    good.append({"objects": [t.label(), box.label()], "inside": True})
    return out, good


def _loose_copies(copies, union, gap):
    """Copies in the thousands: is there air under each one's foot? Whole layers are measured, one ray each."""
    out = []
    for t in copies:
        foot = t.co[np.argmin(t.co[:, 2])]
        half = float(t.box[1][2] - t.box[0][2]) / 2
        hit = union.ray(foot + [0, 0, half], (0, 0, -1))
        if hit is None:
            out.append({"kind": "nothing_below", "object": t.label(), "lowest_z": round(float(foot[2]), 4)})
        elif hit[3] - half > gap:
            out.append({"kind": "floating", "object": t.label(), "distance_m": round(hit[3] - half, 4), "above": hit[2].label(), "at": G.r3(foot)})
        t._co = t._box = t._faces = None
    return out


def op_layout_check(args):
    checks = args.get("checks") or ["floating", "intersections"]
    gap = _num(args, "tolerance", 0.01, 0.0, 10)
    limit = _int(args, "limit", 40, 1, 500)
    ignore = args.get("ignore") or []
    for p in ignore:
        if "*" not in p:
            G.named([p], "ignore")
    skip_names = {o.name for p in ignore for o in (G.named([p], "ignore") if p in bpy.data.collections or p in bpy.data.objects else [])}
    mist = {o.name for o in _scene().objects if o.type in G.SOLID and G.only_mist(o)}
    items, unread = G.things(keep=lambda o: o.name not in skip_names and o.name not in mist and not G.matches(o.name, ignore))
    whole = [t for t in items if t.copy_of is None]
    copies = [t for t in items if t.copy_of is not None]
    if len(whole) > MAX_SOLIDS:
        raise OpError(f"{len(whole)} objects are too many to compare in one call. Name the ones that matter in objects, and put the rest in ignore")
    many = len(copies) > 400
    solids = whole if many else whole + copies
    around = _surrounds(solids)
    solids = [t for t in solids if t not in around]
    asked = None
    if args.get("objects"):
        names = {o.name for o in G.named(args["objects"])}
        asked = {t for t in solids if t.name in names or t.copy_of in names}
    out, good = [], {}
    notes = []
    moving = [t for t in solids if G.moves(bpy.data.objects[t.copy_of or t.name])]
    if "floating" in checks or "intersections" in checks:
        links, cuts, expected, heavy = _measure(solids, asked, args, "intersections" in checks)
        if heavy:
            notes.append(f"only the first {MAX_PAIRS} pairs were compared; name objects to narrow it down")
        if "intersections" in checks:
            out += cuts
            good["allowed_intersections"] = expected
        if "floating" in checks:
            union = G.Union(solids)
            hold = [t for t in solids if t in moving or G.matches(t.name, args.get("may_float") or [])]
            out += _floating(solids, links, union, gap, hold, asked)
            if many:
                ground = [t for t in copies if asked is None or t.copy_of in {o.name for o in G.named(args["objects"])}]
                out += [r for r in _loose_copies(ground, union, gap) if not G.matches(r["object"]["object"], args.get("may_float") or [])]
    if args.get("clearance") or args.get("inside"):
        bad, fine = _between(args, solids)
        out += bad
        if fine:
            good["fine"] = fine[:limit]
    for p in args.get("paths") or []:
        bad, row = _walk(p, solids + (copies if many else []))
        out += bad
        good.setdefault("paths", []).append(row)
    order = {"floating": 0, "blocked": 0, "no_floor": 0, "cuts_into": 1, "inside": 1, "too_close": 1, "sticks_out": 1}
    out.sort(key=lambda r: (order.get(r["kind"], 2), -r.get("distance_m", 0)))
    count = {}
    for r in out:
        count[r["kind"]] = count.get(r["kind"], 0) + 1
    if around:
        notes.append(f"left out, because everything else is inside: {', '.join(t.name for t in around)}")
    if mist:
        notes.append(f"left out, because it is only fog: {', '.join(sorted(mist)[:10])}")
    if moving and "floating" in checks:
        notes.append(f"{len(moving)} animated things are not asked to stand on anything")
    if many:
        notes.append(f"{len(copies)} copies were checked for standing on something, not against each other")
    if unread:
        notes.append(f"{unread} copies were not read")
    if len(out) > limit:
        tally = {}
        for r in out:
            for n in r.get("objects") or [r.get("object")]:
                n = n["object"] if isinstance(n, dict) else n
                if n:
                    tally[n] = tally.get(n, 0) + 1
        good["most_often"] = dict(sorted(tally.items(), key=lambda kv: -kv[1])[:10])
    return {"ok": not out, "measured": {"objects": len(whole), "copies": len(copies), "tolerance_m": gap, "frame": _scene().frame_current}, "count": count,
            "problems": out[:limit], **({"more": len(out) - limit} if len(out) > limit else {}), **good, **({"notes": notes} if notes else {})}


OPS = {"arrange": op_arrange, "layout_check": op_layout_check}
