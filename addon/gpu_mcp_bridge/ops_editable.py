"""Editable worlds: rebuilt from a short description, around whatever an artist
changed by hand.

A world is a collection that carries its description and, for every part it made,
what the generator last produced. Before a change each part is compared three
ways, as version control does with text: what was made last time, what is in the
scene now, and what would be made next. Only the scene differs: an artist edit,
kept. Only the generator differs: updated. Both differ: a conflict, and nothing
is written until it is answered. Nobody has to declare what they touched.

Parts are found by an id stored on them, so names stay free to edit. Existing
objects are updated in place, so parents, constraints, keys and materials that
point at them keep working. No eval, no exec, no network.
"""

import copy
import json
import math

import bpy
import mathutils
import numpy as np
from mathutils.bvhtree import BVHTree

from . import editable_math as M
from . import editable_parts as P
from . import ops_worlds as W
from .ops import OpError, _choice, _name, _obj, _scene, progress
from .ops_check import _points

TAG = "bgmcp_part"  # "<world id>/<part id>" on everything a world made
BOOK = "bgmcp_world"
HISTORY = 20
TOUCH = 0.05  # metres between a thing and the ground that still counts as standing on it
SETTLE = 0.02  # ground may move this much under a thing before we ask
AIR = 0.3  # clear height wanted between water and what crosses it
MAX_ARTIST = 400
MAX_HELD = 4000
MAX_PLANTS = 2_000_000

# key -> (low, high) for numbers, or a kind of value
NUM = {
    "ground": {"relief": (0, 2000), "feature_size": (1, 20000), "ridge": (0, 1), "base": (-5000, 5000)},
    "hills": {"at": "xy", "radius": (0.5, 10000), "height": (-3000, 3000)},
    "pads": {"at": "xy", "radius": (0.1, 5000), "blend": (0.05, 5000), "level": (-5000, 5000)},
    "paths": {"points": "line", "width": (0.2, 100)},
    "ponds": {"at": "xy", "radius": (0.5, 5000), "depth": (0.05, 200), "bank": (0.1, 1000), "level": (-5000, 5000), "ragged": (0, 0.6)},
    "streams": {"points": "line", "width": (0.2, 2000), "depth": (0.05, 200), "bank": (0.1, 1000), "level": "levels", "ragged": (0, 0.6)},
    "bridges": {"from": "xy", "to": "xy", "width": (0.4, 60), "rise": (0, 100), "rails": "bool"},
    "layers": {"kind": "kind", "objects": "names", "weights": "weights", "surface": "name", "density": (1e-6, 1000), "count": (1, MAX_PLANTS), "spacing": (0.03, 1000),
               "shore": "range", "slope": "range", "height": "range", "avoid": "avoid", "clear": "clear", "clump": (0.05, 1), "scale": "scale", "align": (0, 1),
               "size": (0.02, 200), "bloom": (0, 4), "ground": "bool", "off_path": "bool"},
}
NONE_OK = {"level", "rise", "kind", "objects", "weights", "surface", "density", "count", "shore", "slope", "height", "clump", "align", "size"}


# ---------------------------------------------------------------- reading a description

def _check(key, k, v, label):
    want = NUM[key].get(k)
    if want is None:
        raise OpError(f"{label} does not take {k!r}; it takes {', '.join(sorted(NUM[key]))}")
    if v is None and k in NONE_OK:
        return None

    def num(x, lo, hi):
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or not lo <= x <= hi:
            raise OpError(f"{label}.{k} must be a number from {lo:g} to {hi:g}")
        return float(x)
    if isinstance(want, tuple):
        v = num(v, *want)
        return int(v) if k == "count" else v
    if want == "bool":
        if not isinstance(v, bool):
            raise OpError(f"{label}.{k} must be true or false")
        return v
    if want == "kind":
        if v not in M.KINDS:
            raise OpError(f"{label}.kind must be one of: {', '.join(M.KINDS)}")
        return v
    if want == "name":
        return _name({k: v}, k)
    if not isinstance(v, list):
        raise OpError(f"{label}.{k} must be a list")
    if want in ("xy", "range", "levels", "scale"):
        if len(v) != 2:
            raise OpError(f"{label}.{k} must be two numbers")
        v = [num(x, 0.001 if want == "scale" else -20000, 20000) for x in v]
        if want in ("range", "scale") and v[0] > v[1]:
            raise OpError(f"{label}.{k} must be [min, max]")
        if want == "levels" and v[0] < v[1]:
            raise OpError(f"{label}.level must be [at the source, at the mouth], and water does not run uphill")
        return v
    if want == "line":
        if not 2 <= len(v) <= 128:
            raise OpError(f"{label}.points must list 2 to 128 places")
        pts = [[num(x, -20000, 20000) for x in p] if isinstance(p, list) and len(p) == 2 else num(None, 0, 0) for p in v]
        if any(math.dist(a, b) < 0.05 for a, b in zip(pts, pts[1:])):
            raise OpError(f"{label}.points repeats a place")
        return pts
    if len(v) > 32:
        raise OpError(f"{label}.{k} takes at most 32")
    if want == "names":
        if not v:
            raise OpError(f"{label}.objects is empty")
        return [_name({"objects": x}, "objects") for x in v]
    if want == "weights":
        return [num(x, 0, 1e6) for x in v]
    out = []
    for x in v:
        if not isinstance(x, dict):
            raise OpError(f"{label}.{k} lists objects")
        if want == "clear":
            if set(x) != {"at", "radius"} or not isinstance(x["at"], list) or len(x["at"]) != 2:
                raise OpError(f"{label}.clear takes at and radius")
            out.append({"at": [num(q, -20000, 20000) for q in x["at"]], "radius": num(x["radius"], 0, 20000)})
        else:
            if set(x) - {"object", "distance"} or "object" not in x:
                raise OpError(f"{label}.avoid takes object and distance")
            out.append({"object": _name(x, "object"), "distance": num(x.get("distance", 0.5), 0, 1000)})
    return out


def _ident(v, label):
    if not isinstance(v, str) or not 1 <= len(v) <= 32 or not all(c.isascii() and (c.isalnum() or c in "_-") for c in v):
        raise OpError(f"{label} needs an id: 1 to 32 letters, digits, _ or -")
    return v


def _changed(old, ask, full=False):
    """The next description: old with ask laid over it. Lists are matched by id. shift and times act on what is there."""
    if not isinstance(ask, dict):
        raise OpError("the description must be an object")
    s = copy.deepcopy(old) if old and not full else M.clean({"hold": old["hold"]} if old else {})
    allowed = {"seed", "season", "size", "resolution", "center", "ground", "hold", *M.LISTS}
    if set(ask) - allowed:
        raise OpError(f"unknown: {', '.join(sorted(set(ask) - allowed))}. A world takes {', '.join(sorted(allowed))}")
    if "seed" in ask:
        s["seed"] = W._int(ask, "seed", 1, 0, 1_000_000)
    if "season" in ask:
        s["season"] = _choice(ask, "season", "spring", M.SEASONS)
    if ask.get("size") is not None:
        s["size"] = W._num(ask, "size", 0, 4, 16000)
        s["resolution"] = s["resolution"] or 257
    if ask.get("resolution") is not None:
        if ask["resolution"] not in (129, 257, 513, 1025):
            raise OpError("resolution must be 129, 257, 513 or 1025")
        s["resolution"] = ask["resolution"]
    if not s["size"]:
        s["resolution"] = None
    if "center" in ask:
        s["center"] = W._pair(ask["center"], "center", -20000, 20000)
    for k, v in (ask.get("ground") or {}).items():
        s["ground"][k] = _check("ground", k, v, "ground")
    for key in M.LISTS:
        rows = ask.get(key, [])
        if not isinstance(rows, list) or len(rows) > 64:
            raise OpError(f"{key} must list at most 64 items")
        for row in rows:
            if not isinstance(row, dict):
                raise OpError(f"{key} lists objects")
            ident = _ident(row.get("id"), key)
            label = f"{key}[{ident}]"
            at = next((i for i, x in enumerate(s[key]) if x["id"] == ident), None)
            if row.get("remove"):
                if at is None:
                    raise OpError(f"{label} is not in this world")
                s[key].pop(at)
                continue
            if at is None:
                other = next((k for k in M.LISTS if any(x["id"] == ident for x in s[k])), None)
                if other or ident == "ground":
                    raise OpError(f"the id {ident!r} is already used in {other or 'every world'}")
                s[key].append({**copy.deepcopy(M.DEFAULTS[key]), "id": ident})
                at = len(s[key]) - 1
            item = s[key][at]
            for k, v in row.items():
                if k not in ("id", "shift", "times", "remove"):
                    item[k] = _check(key, k, v, label)
            if "count" in row and row["count"] is not None and "density" not in row:
                item["density"] = None
            if "density" in row and row["density"] is not None and "count" not in row:
                item["count"] = None
            if "shift" in row:
                dx, dy = W._pair(row["shift"], f"{label}.shift", -20000, 20000)
                places = [k for k in ("at", "from", "to", "points") if k in item]
                if not places:
                    raise OpError(f"{label} has no place to shift")
                for k in places:
                    item[k] = [[a + dx, b + dy] for a, b in item[k]] if k == "points" else [item[k][0] + dx, item[k][1] + dy]
            for k, f in (row.get("times") or {}).items():
                if isinstance(f, bool) or not isinstance(f, (int, float)) or not 0 < f <= 1000:
                    raise OpError(f"{label}.times.{k} must be a number above 0")
                if not isinstance(item.get(k), (int, float)) or isinstance(item.get(k), bool):
                    raise OpError(f"{label}.{k} has no number to multiply; set it first")
                item[k] = _check(key, k, round(item[k] * f) if k == "count" else item[k] * f, label)
            _whole(key, item, label, s)
    for row in ask.get("hold", []):
        if not isinstance(row, dict) or set(row) - {"object", "margin", "remove"}:
            raise OpError("hold takes object, margin and remove")
        n = _name(row, "object")
        s["hold"] = [h for h in s["hold"] if h["object"] != n] if row.get("remove") or "margin" in row or not any(h["object"] == n for h in s["hold"]) else s["hold"]
        if not row.get("remove") and not any(h["object"] == n for h in s["hold"]):
            s["hold"].append({"object": n, "margin": W._num(row, "margin", 1.5, 0.05, 200), "seen": None, "frozen": None})
    if len(s["hold"]) > 64:
        raise OpError("at most 64 objects can be held")
    return json.loads(M.canon(s))


def _whole(key, item, label, s):
    need = {"hills": ["at"], "pads": ["at"], "ponds": ["at"], "paths": ["points"], "streams": ["points"], "bridges": ["from", "to"]}.get(key, [])
    for k in need:
        if item.get(k) is None:
            raise OpError(f"{label} needs {k}")
    if key != "layers" and not s["size"]:
        raise OpError(f"{label} needs ground: give the world a size")
    if key == "bridges" and not 1 <= math.dist(item["from"], item["to"]) <= 500:
        raise OpError(f"{label} must be 1 to 500 m long")
    if key == "layers":
        if (item["kind"] is None) == (item["objects"] is None):
            raise OpError(f"{label} needs kind (something ready made) or objects (your own), not both")
        if item["weights"] is not None and (item["objects"] is None or len(item["weights"]) != len(item["objects"]) or sum(item["weights"]) <= 0):
            raise OpError(f"{label}.weights needs one number per object, not all zero")
        if item["density"] is None and item["count"] is None:
            raise OpError(f"{label} needs density (per square metre) or count")
        if item["surface"] is None and not s["size"]:
            raise OpError(f"{label} needs a surface, or a world with ground (size)")
        if item["surface"] is not None and item["shore"] is not None:
            raise OpError(f"{label}: shore works on the world's own ground, not on {item['surface']}")
        if item["density"] is not None:
            try:
                M.share_for(item["density"], item["spacing"])
            except ValueError as e:
                raise OpError(f"{label}: {e}") from None


# ---------------------------------------------------------------- what is in the scene

def _root(name):
    c = bpy.data.collections.get(name)
    return c if c is not None and c.get(BOOK) else None


def _book(root):
    return json.loads(root[BOOK])


def _find(wid):
    """part id -> objects that carry it. More than one means somebody made a copy."""
    out = {}
    for o in bpy.data.objects:
        t = o.get(TAG)
        if isinstance(t, str) and t.startswith(wid + "/") and o.library is None:
            out.setdefault(t[len(wid) + 1:], []).append(o)
    return out


def entity(world, part):
    """The object that is this part of a world, whatever it is called now. None if it is gone."""
    root = _root(world)
    if root is None:
        raise OpError(f"there is no editable world named {world!r}")
    got = _find(_book(root)["id"]).get(part, [])
    if len(got) > 1:
        raise OpError(f"{len(got)} objects claim to be {part}: {', '.join(o.name for o in got)}; detach the copy with world_own")
    return got[0] if got else None


def _get(prop, key, n, kind=np.float32):
    a = np.empty(n, dtype=kind)
    if n:
        prop.foreach_get(key, a)
    return a


def _co(me):
    return _get(me.vertices, "co", len(me.vertices) * 3)


def _faces(me):
    return _get(me.loops, "vertex_index", len(me.loops), np.int32), _get(me.polygons, "loop_total", len(me.polygons), np.int32)


def _values(me, name, kind, size, dtype=np.float32):
    a = me.attributes.get(name)
    return None if a is None else _get(a.data, kind, len(a.data) * size, dtype)


def _place_of(o):
    return M.digest(np.array(o.matrix_basis, dtype=np.float32), o.parent.name if o.parent else "")


def _now(o, kind):
    """What each side of a part looks like in the scene right now."""
    if o.type != "MESH":
        return {"shape": "not a mesh", "place": _place_of(o)}
    me = o.data
    if kind == "layer":
        return {"shape": M.digest(_co(me), *(_values(me, *a) if me.attributes.get(a[0]) else "gone" for a in LAYER_ATTRS)), "place": _place_of(o)}
    if kind == "ground":
        made, co = _values(me, "made_z", "value", 1), _co(me)
        same = made is not None and np.array_equal(co[2::3], made)
        return {"shape": "as made" if same else M.digest(co), "place": _place_of(o), "paint": _ground_paint(me)}
    return {"shape": M.digest(_co(me), *_faces(me)), "place": _place_of(o)}


def _ground_paint(me):
    a, b = _values(me, "ground", "color", 4), _values(me, "made_c", "color", 4)
    return "as made" if a is not None and b is not None and np.array_equal(a, b) else M.digest(a) if a is not None else "gone"


LAYER_ATTRS = (("id", "value", 1, np.int32), ("variant", "value", 1, np.int32), ("grow", "value", 1), ("turn", "value", 4))


def _outline(o):
    """A fingerprint of an artist's object as it stands, to notice when it moves or changes shape."""
    ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
    try:
        me = ev.to_mesh()
    except RuntimeError:
        me = None
    try:
        co = _co(me) if me is not None else np.zeros(0, np.float32)
    finally:
        ev.to_mesh_clear()
    return M.digest(co, np.array(o.matrix_world, dtype=np.float32))


def _named(root, name):
    """An artist's object by the name in the description, even after it was renamed."""
    o = root.get("ref " + name) if root is not None else None
    if isinstance(o, bpy.types.Object) and o.users_scene:
        return o
    o = bpy.data.objects.get(name)
    return o if o is not None and (o.users_scene or root is None or name in _scene().objects) else None


def _need(root, name):
    return _named(root, name) or _obj(name)


# ---------------------------------------------------------------- the ground, now and next

class Land:
    """Height, shore distance, path and slope over the world's square."""

    def __init__(self, spec, z, shore, path):
        self.n, self.size = spec["resolution"], spec["size"]
        self.x0, self.y0 = spec["center"][0] - self.size / 2, spec["center"][1] - self.size / 2
        self.cell = self.size / (self.n - 1)
        self.z, self.shore, self.path = z, shore, path
        self.slope = M.slope_deg(z, self.cell)

    def inside(self, x, y):
        return (x >= self.x0) & (x <= self.x0 + self.size) & (y >= self.y0) & (y <= self.y0 + self.size)

    def at(self, grid, x, y):
        u = np.clip((np.asarray(x, float) - self.x0) / self.cell, 0, self.n - 1)
        v = np.clip((np.asarray(y, float) - self.y0) / self.cell, 0, self.n - 1)
        i, j = np.minimum(u.astype(int), self.n - 2), np.minimum(v.astype(int), self.n - 2)
        fu, fv = u - i, v - j
        return (grid[j, i] * (1 - fu) + grid[j, i + 1] * fu) * (1 - fv) + (grid[j + 1, i] * (1 - fu) + grid[j + 1, i + 1] * fu) * fv

    def normal(self, x, y):
        e = self.cell
        gx = (self.at(self.z, x + e, y) - self.at(self.z, x - e, y)) / (2 * e)
        gy = (self.at(self.z, x, y + e) - self.at(self.z, x, y - e)) / (2 * e)
        n = np.stack([-gx, -gy, np.ones(len(gx))], -1)
        return n / np.linalg.norm(n, axis=1)[:, None]


def _axes(spec):
    t = np.linspace(-spec["size"] / 2, spec["size"] / 2, spec["resolution"])
    return np.meshgrid(t + spec["center"][0], t + spec["center"][1])


def _land_now(o, spec):
    n = spec["resolution"]
    me = o.data
    z = _co(me)[2::3].astype(np.float64)
    if len(z) != n * n:
        return None
    return Land(spec, z.reshape(n, n) + o.matrix_world.translation.z, *(_values(me, k, "value", 1).astype(np.float64).reshape(n, n) for k in ("shore", "path")))


def _contacts(o, land):
    """Places where an object stands in or on the ground: its low vertices, thinned to one per hand's breadth."""
    ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
    try:
        got = _points(ev)
    except RuntimeError:
        got = None
    if got is None:
        return None
    v = np.vstack(got)
    v = v[land.inside(v[:, 0], v[:, 1])]
    if not len(v):
        return None
    ground = land.at(land.z, v[:, 0], v[:, 1])
    gap = v[:, 2] - ground
    if gap.max() <= 0:
        return None
    on = v[(gap <= TOUCH) & (gap >= -1.0)]
    if not len(on):
        return None
    _, first = np.unique(np.round(on[:, :2] / 0.1).astype(np.int64), axis=0, return_index=True)
    return on[np.sort(first)]


def _freeze(o, spec, land_made, contact):
    """The grid points around an object's feet with the height they have now."""
    x, y = _axes(spec)
    cell = spec["size"] / (spec["resolution"] - 1)
    r = max(0.35, 1.5 * cell)
    lo, hi = contact[:, :2].min(0) - r, contact[:, :2].max(0) + r
    k = np.flatnonzero(((x >= lo[0]) & (x <= hi[0]) & (y >= lo[1]) & (y <= hi[1])).ravel())
    px, py = x.ravel()[k], y.ravel()[k]
    near = np.zeros(len(k), bool)
    for part in np.array_split(contact, len(contact) // 256 + 1):
        near |= (np.hypot(px[:, None] - part[None, :, 0], py[:, None] - part[None, :, 1]) <= r).any(1)
    k = k[near]
    if len(k) > MAX_HELD:
        raise OpError(f"{o.name} stands on too much ground to hold ({len(k)} grid points, at most {MAX_HELD}); use a pad or a coarser resolution")
    return [[float(a), float(b), float(c)] for a, b, c in zip(x.ravel()[k], y.ravel()[k], land_made.ravel()[k])]


# ---------------------------------------------------------------- the plan

class Part:
    """One thing the world makes: what it is made from (key), how, and what became of it."""

    def __init__(self, ident, kind, key, make, label):
        self.id, self.kind, self.key, self.make, self.label = ident, kind, key, make, label
        self.made = None
        self.write = []


class Plan:
    pass


def _artists(root, wid, held):
    """Visible things with a surface that the world did not make."""
    sets = {o for c in bpy.data.collections if str(c.get(TAG, "")).startswith(wid + "/") for o in c.objects}
    out = [o for o in _scene().objects if o.type in ("MESH", "CURVE", "FONT", "SURFACE", "META") and TAG not in o and o not in held and o not in sets
           and o.visible_get() and "bgmcp_scatter" not in o and "bgmcp_terrain" not in o]
    return out


def _part_way(ask, old, t):
    """The same request, only a share t of the way."""
    def down(v):
        return math.trunc(v * 100) / 100
    out = {}
    for key, rows in ask.items():
        if key not in M.LISTS:
            out[key] = rows
            continue
        out[key] = []
        for row in rows:
            was = next((x for x in old[key] if x["id"] == row["id"]), None)
            new = dict(row)
            if was is None or row.get("remove"):
                if was is None:
                    return None
                out[key].append(new)
                continue
            for k, v in row.items():
                if k == "shift":
                    new[k] = [down(q * t) for q in v]
                elif k == "times":
                    new[k] = {a: round(1 + down((f - 1) * t), 4) for a, f in v.items()}
                elif k in ("points", "at", "from", "to", "width", "depth", "bank", "radius") and was.get(k) is not None:
                    a, b = np.array(was[k], float), np.array(v, float)
                    if a.shape != b.shape:
                        return None
                    new[k] = np.round(a + (b - a) * t, 2).tolist()
            out[key].append(new)
    return out


def _wet_feet(spec, feet, over):
    """Where water would reach the feet of something, or run too close under it. Returns the worst of each."""
    out = {}
    if len(feet):
        d = M.land(spec, feet[:, 0], feet[:, 1])["shore"]
        i = int(d.argmin())
        if d[i] < 0.15:
            out["footing_in_water"] = (float(0.15 - d[i]), feet[i])
    if len(over):
        level = np.full(len(over), -np.inf)
        for w in M.waters(spec):
            d, h = M.shore_of(w, over[:, 0], over[:, 1], 1.0)
            level = np.where(d < 0, np.maximum(level, h), level)
        room = over[:, 2] - level
        i = int(room.argmin())
        if np.isfinite(room[i]) and room[i] < AIR:
            out["too_low_over_water"] = (float(AIR - room[i]), over[i])
    return out


def _solid(o):
    ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
    try:
        got = _points(ev, 400)
    except RuntimeError:
        got = None
    return np.vstack(got) if got is not None else np.zeros((0, 3))


def _bridge_shape(spec, b):
    ends, zs = M.bridge_ends(spec, b)
    t = np.linspace(0.05, 0.95, 40)
    q = ends[0] + (ends[1] - ends[0]) * t[:, None]
    under = P.deck_height(b, ends, zs, t) - 0.3
    e = (ends[1] - ends[0]) / math.dist(*ends)
    s = np.array([-e[1], e[0]]) * b["width"] / 2
    feet = np.vstack([p + k * s for p in ends for k in (-1, 0, 1)])
    return np.column_stack([feet, np.repeat(zs, 3)]), np.column_stack([q, under])


def _work(args, force=()):
    """Everything a change would do, worked out without touching the scene."""
    p = Plan()
    p.world = _name(args, "world")
    if len(p.world) > 40:
        raise OpError("world must be at most 40 characters")
    ways = [k for k in ("spec", "change", "undo", "back_to") if args.get(k) not in (None, False)]
    if len(ways) > 1:
        raise OpError("give one of spec, change, undo or back_to")
    p.root = root = _root(p.world)
    if root is None:
        if bpy.data.collections.get(p.world):
            raise OpError(f"a collection named {p.world!r} already exists and is not an editable world; pick another name")
        if "spec" not in ways:
            raise OpError(f"there is no editable world named {p.world!r}; make one with spec")
    p.book = book = _book(root) if root is not None else None
    old = book["spec"] if book else None
    p.first = copy.deepcopy(book["first"]) if book else {}
    p.blobs = dict(book["blobs"]) if book else {}
    p.promoted = copy.deepcopy(book["promoted"]) if book else {}
    p.wid = book["id"] if book else M.digest("world", p.world, args["spec"])[:12]
    ask = args.get("change") or args.get("spec") or {}
    if "undo" in ways or "back_to" in ways:
        past = {h["revision"]: h for h in book["history"]}
        n = args["back_to"] if "back_to" in ways else max(past, default=None)
        if n not in past:
            raise OpError(f"no revision {n} to go back to; there is: {', '.join(map(str, sorted(past))) or 'none'}")
        spec, p.first = copy.deepcopy(past[n]["spec"]), copy.deepcopy(past[n]["first"])
    else:
        spec = _changed(old, ask, full="spec" in ways)
    resolve = args.get("resolve") or {}
    if not isinstance(resolve, dict) or len(resolve) > 200:
        raise OpError("resolve maps a conflict's id to one of its choices")
    for k, v in resolve.items():
        if v == "hold" and k.startswith("on:"):
            spec = _changed(spec, {"hold": [{"object": k[3:]}]})
    p.conflicts, p.notes, p.used = [], [], set()
    p.refs = {}

    def clash(ident, kind, say, choices, about=(), **more):
        got = resolve.get(ident)
        if got is not None and got in choices:
            p.used.add(ident)
            return got
        if got is not None:
            raise OpError(f"{ident} can be: {', '.join(choices) or 'only fixed by changing the request'}")
        p.conflicts.append({"id": ident, "kind": kind, "say": say, "about": list(about), "choices": list(choices), **more})
        return None

    there = _find(p.wid) if book else {}
    known = book["parts"] if book else {}
    ground_o = there.get("ground", [None])[0]
    land_old = _land_now(ground_o, old) if ground_o is not None and old and old["size"] and ground_o.type == "MESH" else None

    # --- what stands on the ground and must keep it
    held = {}
    for h in spec["hold"]:
        o = _need(root, h["object"]) if h["frozen"] is None else _named(root, h["object"])
        if o is None:
            p.notes.append(f"{h['object']} is gone, so its ground is no longer held")
            h["gone"] = True
            continue
        held[h["object"]] = o
        p.refs[h["object"]] = o
        seen = _outline(o)
        if h["frozen"] is None or seen != h["seen"]:
            if land_old is None:
                raise OpError("make the ground first, then hold what stands on it")
            feet = _contacts(o, land_old)
            if feet is None:
                if h["frozen"] is None:
                    raise OpError(f"{o.name} does not touch the ground, so there is nothing to hold; set it down first")
                p.notes.append(f"{o.name} was moved off the ground, so its ground is no longer held")
                h["gone"] = True
                continue
            if h["frozen"] is not None:
                p.notes.append(f"{o.name} was moved or changed; the ground is now held where it stands")
            made = _values(ground_o.data, "made_z", "value", 1).astype(np.float64)
            blob = _freeze(o, spec if spec["resolution"] == old["resolution"] and spec["size"] == old["size"] else old, made, feet)
            h["seen"], h["frozen"] = seen, M.digest(blob)
            p.blobs[h["frozen"]] = blob
    spec["hold"] = [h for h in spec["hold"] if not h.pop("gone", False)]
    p.spec = spec

    # --- can the water go where it is asked to
    if spec["size"] and (old is None or any(spec[k] != old[k] for k in ("streams", "ponds", "bridges", "ground", "hills", "hold", "seed"))):
        things = []
        for h in spec["hold"]:
            o = held[h["object"]]
            feet = _contacts(o, land_old) if land_old is not None else None
            things.append((o.name, "on:" + h["object"], np.zeros((0, 3)) if feet is None else feet, _solid(o), old))
        for b in spec["bridges"]:
            was = next((x for x in old["bridges"] if x["id"] == b["id"]), None) if old else None
            things.append((b["id"], "water:" + b["id"], *_bridge_shape(spec, b), old if was == b else None))
        for name, ident, feet, over, before in things:
            bad = _wet_feet(spec, feet, over)
            had = _wet_feet(before, feet, over) if before else {}
            for kind, (short, where) in bad.items():
                if kind in had and had[kind][0] >= short - 1e-3:
                    continue
                more = {}
                if old and "change" in ways:
                    lo, hi = 0.0, 1.0
                    for _ in range(12):
                        mid = (lo + hi) / 2
                        part = _part_way(ask, old, mid)
                        if part is None:
                            break
                        try:
                            trial = _changed(old, part)
                        except OpError:
                            hi = mid
                            continue
                        b = next((x for x in trial["bridges"] if x["id"] == name), None)
                        f, v = _bridge_shape(trial, b) if ident.startswith("water:") and b else (feet, over)
                        lo, hi = (lo, mid) if _wet_feet(trial, f, v) else (mid, hi)
                    if lo > 0.02 and part is not None:
                        more["instead"] = _part_way(ask, old, lo)
                        more["share_possible"] = round(lo, 3)
                text = (f"{name}: a footing at ({where[0]:.2f}, {where[1]:.2f}) would stand in the water, {short:.2f} m too close" if kind == "footing_in_water"
                        else f"{name}: only {AIR - short:.2f} m between the water and its underside at ({where[0]:.2f}, {where[1]:.2f}); {AIR} m is wanted")
                clash(f"{ident}:{kind}", kind, text, ["allow"], [name], at=[round(float(v), 3) for v in where], short_by_m=round(short, 3), **more)

    # --- parts, in the order they depend on each other
    parts = []
    base = [M.VERSION, spec["seed"], spec["ground"], spec["hills"]]
    if spec["size"]:
        gkey = M.digest(base, [spec[k] for k in ("size", "resolution", "center", "season", "pads", "paths", "ponds", "streams")],
                        [[b[k] for k in ("id", "from", "to", "width")] for b in spec["bridges"]], [[h["frozen"], h["margin"]] for h in spec["hold"]])
        parts.append(Part("ground", "ground", gkey, None, "ground"))
        flow = {w["id"]: w for w in M.waters(spec)}
        for r in spec["ponds"] + spec["streams"]:
            parts.append(Part(r["id"] + ".water", "mesh", M.digest(base, r, spec["ponds"]), lambda r=r: P.water(flow[r["id"]]), r["id"] + " water"))
        for b in spec["bridges"]:
            ends, zs = M.bridge_ends(spec, b)
            memo = {}

            def timber(name, b=b, ends=ends, zs=zs, memo=memo):
                if not memo:
                    memo.update(P.bridge(b, ends, zs, spec["seed"]))
                return memo[name]
            for name in ("deck", "frame", *(("rail_left", "rail_right") if b["rails"] else ())):
                parts.append(Part(f"{b['id']}.{name}", "mesh", M.digest(M.VERSION, spec["seed"], b, zs), lambda n=name, f=timber: f(n), f"{b['id']} {name.replace('_', ' ')}"))
    p.parts = parts
    p.actions = []

    # --- ground
    land = None
    if spec["size"]:
        g = parts[0]
        rec = known.get("ground")
        o = _one(p, "ground", there, clash)
        if rec and o is None and "ground" not in force and not any(c["id"].startswith("ground:") for c in p.conflicts):
            raise OpError("the world's ground was deleted; bring it back with world_own reset ground, or undo in Blender")
        if o is not None and land_old is None:
            raise OpError(f"{o.name} was remeshed or cut, so its grid is gone. Use world_own detach to keep it as your own object, then reset ground for a new one")
        cur = _now(o, "ground") if o is not None else None
        g.current = cur
        if o is not None and cur["place"] != rec["base"]["place"]:
            raise OpError(f"{o.name} was moved or turned. The rest of the world is measured from it: put it back, or set center in the description")
        same_grid = old and all(old[k] == spec[k] for k in ("size", "resolution", "center"))
        if o is not None and g.key == rec["key"] and "ground" not in force:
            land = land_old
        else:
            progress("shaping the ground")
            x, y = _axes(spec)
            m = M.land(spec, x, y)
            z = m["z"].ravel()
            for h in spec["hold"]:
                z = M.hold(z, x.ravel(), y.ravel(), p.blobs[h["frozen"]], h["margin"])
            made = z.astype(np.float32)  # what you sculpted is kept as a difference in double precision, so going back gives the same bytes
            n = len(made)
            mine, own_paint = np.zeros(n), None
            if o is not None and same_grid and ("ground", "shape") not in force and "ground" not in force:
                me = o.data
                zc, was = _co(me)[2::3], _values(me, "made_z", "value", 1).astype(np.float64)
                d = _values(me, "mine_z", "value", 1).astype(np.float64) + _values(me, "mine_lo", "value", 1)
                mine = np.where(zc == (was + d).astype(np.float32), d, zc - was)
                if mine.any():
                    dive = (mine != 0) & (m["shore"].ravel() < 0) & (land_old.shore.ravel() >= 0)
                    if dive.any():
                        i = np.flatnonzero(dive)[np.abs(mine[dive]).argmax()]
                        got = clash("ground:sculpt", "sculpt_in_water", f"{int(dive.sum())} points you sculpted would now lie in the water, the most at ({x.ravel()[i]:.1f}, {y.ravel()[i]:.1f})",
                                    ["keep", "take"], ["ground"], at=[float(x.ravel()[i]), float(y.ravel()[i])])
                        if got == "take":
                            mine[dive] = 0
                    p.notes.append(f"{int((mine != 0).sum())} sculpted ground points kept")
            if o is not None and same_grid and "ground" not in force:
                c, was_c = _values(o.data, "ground", "color", 4), _values(o.data, "made_c", "color", 4)
                if c is not None and was_c is not None and not np.array_equal(c, was_c):
                    hit = (c != was_c).reshape(-1, 4).any(1)
                    own_paint = (hit, c.reshape(-1, 4)[hit])
                    p.notes.append(f"{int(hit.sum())} painted ground points kept")
            if o is not None and not same_grid and cur["shape"] != "as made":
                got = clash("ground:shape", "edited", "the ground was sculpted by hand, and another size, center or resolution makes a new grid", ["take"], ["ground"])
            total = (made + mine).astype(np.float32).reshape(m["z"].shape)
            land = Land(spec, total.astype(np.float64), m["shore"], m["path"])
            col = np.ones((n, 4), np.float32)
            col[:, :3] = M.ground_colour(spec, x, y, land.z, m["shore"], m["path"], land.slope).reshape(-1, 3)
            shown = col.copy()
            if own_paint:
                shown[own_paint[0]] = own_paint[1]
            g.made = {"z": total.ravel(), "made_z": made, "mine_z": mine.astype(np.float32), "mine_lo": (mine - mine.astype(np.float32)).astype(np.float32), "made_c": col, "ground": shown, "shore": m["shore"].astype(np.float32).ravel(),
                      "path": m["path"].astype(np.float32).ravel(), "slope": land.slope.astype(np.float32).ravel()}
            if o is None:
                g.write = ["new"]
            else:
                g.write = [k for k, same in (("shape", same_grid and np.array_equal(_co(o.data)[2::3], g.made["z"]) and np.array_equal(_values(o.data, "shore", "value", 1), g.made["shore"])),
                                             ("paint", same_grid and np.array_equal(_values(o.data, "ground", "color", 4), shown.ravel()))) if not same]
                if not same_grid:
                    g.write = ["new mesh"]
            p.actions.append((g, o))
            if land_old is not None:
                _ask_about_what_stands(p, root, held, land_old, land, clash)
    p.land = land

    # --- layers
    for layer in spec["layers"]:
        _layer_parts(p, layer, land, there, known, clash, resolve, force)

    # --- everything that is a plain mesh or a layer: three-way comparison
    for part in p.parts:
        if part.kind == "ground":
            continue
        rec = known.get(part.id)
        o = _one(p, part.id, there, clash)
        part.current = _now(o, part.kind) if o is not None and part.kind != "copy" else None
        forced = part.id in force or any(isinstance(f, tuple) and f[0] == part.id for f in force)
        if o is None and rec and not forced:
            if not any(c["id"] == part.id + ":copies" for c in p.conflicts):
                p.notes.append(f"{part.id} was deleted by hand and stays deleted")
            continue
        if o is not None and rec["key"] == part.key and not forced:
            continue
        if part.made is None and part.kind != "copy":
            part.made = part.make()
        if part.kind == "copy":
            part.write = ["new"] if o is None else ["source"]
            p.actions.append((part, o))
            continue
        new = _base(part)
        if o is None:
            part.write = ["new"]
            p.actions.append((part, None))
            continue
        for side in ("shape", "place"):
            if new[side] == rec["base"][side] and not forced:
                continue
            edited = part.current[side] != rec["base"][side]
            mine = side in rec.get("protect", [])
            if forced and (part.id in force or (part.id, side) in force):
                if part.current[side] != new[side]:
                    part.write.append(side)
            elif new[side] == rec["base"][side]:
                continue
            elif edited or mine:
                choices = ["keep", "take"] + (["carry"] if side == "place" and edited and o.parent is None else [])
                got = clash(f"{part.id}:{side}", "edited" if edited else "protected",
                            f"{o.name}: its {side} was {'changed by hand' if edited else 'protected'}, and this change would make it again", choices, [part.id])
                if got in ("take", "carry"):
                    part.write.append(side if got == "take" else "carry")
            else:
                part.write.append(side)
        if "shape" in part.write and part.kind == "mesh" and not _same_faces(o.data, part.made):
            extra = _artist_data(o.data)
            if extra and not forced:
                got = clash(f"{part.id}:data", "edited", f"{o.name} gets another number of vertices, which would drop what you added to it: {', '.join(extra)}", ["keep", "take"], [part.id])
                if got == "keep":
                    part.write.remove("shape")
        p.actions.append((part, o))

    # --- parts that are no longer wanted
    p.remove = []
    want = {x.id for x in p.parts}
    for ident, rec in known.items():
        if ident in want:
            continue
        got = there.get(ident, [])
        for o in got[:1]:
            why = _worth_keeping(o, rec)
            choice = "take"
            if why:
                choice = clash(f"{ident}:remove", "removing_your_work", f"{o.name} would be removed, but {why}", ["keep", "take"], [ident])
            p.remove.append((ident, o, choice))
        if not got:
            p.remove.append((ident, None, "take"))
    unused = set(resolve) - p.used - {k for k, v in resolve.items() if v == "hold"}
    if unused:
        p.notes.append(f"resolve named {', '.join(sorted(unused))}, which is not a conflict here")

    # --- a digest of all of it: what was asked, what is there now, what would happen
    p.create = [x.id for x, o in p.actions if "new" in x.write]
    p.update = {x.id: list(x.write) for x, o in p.actions if x.write and "new" not in x.write}
    p.rekey = {x.id: x.key for x, _o in p.actions if not x.write}
    state = {i: [[o.name, _now(o, known[i]["kind"]) if i in known and known[i]["kind"] != "copy" else ""] for o in got] for i, got in there.items() if "#" not in i}
    p.digest = M.digest(M.VERSION, p.wid, book["revision"] if book else 0, spec, p.first, p.promoted, resolve, state, p.create, p.update, sorted(i for i, _o, _c in p.remove),
                        p.conflicts, {k: _outline(o) for k, o in sorted(p.refs.items())})
    p.empty = not (p.create or p.update or p.remove) and book is not None and spec == old and p.first == book["first"] and p.promoted == book["promoted"]
    return p


def _one(p, ident, there, clash):
    got = there.get(ident, [])
    if len(got) > 1:
        clash(ident + ":copies", "copies", f"{len(got)} objects carry the id of {ident}: {', '.join(o.name for o in got)}. Say which is your copy with world_own detach (object)", [], [ident], objects=[o.name for o in got])
        return None
    return got[0] if got else None


def _worth_keeping(o, rec):
    why = []
    now = _now(o, rec["kind"]) if rec["kind"] != "copy" else {}
    if any(now[k] != rec["base"].get(k, now[k]) for k in now):
        why.append("you changed it by hand")
    if rec.get("protect"):
        why.append("it is protected")
    kids = [c.name for c in o.children]
    if kids:
        why.append(f"{', '.join(kids[:5])} hangs on it")
    if o.animation_data and o.animation_data.action:
        why.append("it is animated")
    users = sorted({x.name for x in bpy.data.objects for c in x.constraints if getattr(c, "target", None) == o})
    if users:
        why.append(f"{', '.join(users[:5])} follows it")
    return " and ".join(why)


def _artist_data(me):
    ours = {"position", "material_index", "sharp_face", "tint", "depth", "run", ".edge_verts", ".corner_vert", ".corner_edge", "sharp_edge"}
    return [a.name for a in me.attributes if a.name not in ours and not a.name.startswith(".")] + (["shape keys"] if me.shape_keys else [])


def _ask_about_what_stands(p, root, held, was, new, clash):
    moved = np.abs(new.z - was.z) > SETTLE / 2 if new.z.shape == was.z.shape else None
    things = _artists(root, p.wid, set(held.values()))
    if len(things) > MAX_ARTIST:
        p.notes.append(f"checked the {MAX_ARTIST} largest of {len(things)} other objects for ground that moves under them")
        things = sorted(things, key=lambda o: (-max(o.dimensions), o.name))[:MAX_ARTIST]
    if moved is not None and not moved.any() and not ((new.shore < 0) & (was.shore >= 0)).any():
        return
    for o in things:
        feet = _contacts(o, was)
        if feet is None:
            continue
        x, y = feet[:, 0], feet[:, 1]
        d = new.at(new.z, x, y) - was.at(was.z, x, y)
        wet = (new.at(new.shore, x, y) < 0) & (was.at(was.shore, x, y) >= 0)
        i = int(np.abs(d).argmax())
        if abs(d[i]) <= SETTLE and not wet.any():
            continue
        say = f"{o.name} stands on ground that would {'rise' if d[i] > 0 else 'drop'} {abs(d[i]):.2f} m" + (" and go under water" if wet.any() else "")
        clash("on:" + o.name, "ground_moves_under", say + ". hold keeps the ground under it; leave lets the ground go and does not move your object",
              ["leave"] if wet.any() else ["hold", "leave"], [o.name], at=[round(float(v), 3) for v in feet[i]], by_m=round(float(d[i]), 3))


# ---------------------------------------------------------------- planting

def _layer_parts(p, layer, land, there, known, clash, resolve, force):
    spec, root = p.spec, p.root
    ident = layer["id"]
    sources = []
    if layer["objects"]:
        for name in layer["objects"]:
            o = _need(root, name)
            if o.type not in ("MESH", "CURVE", "FONT", "SURFACE", "META"):
                raise OpError(f"{o.name} has no surface to copy")
            p.refs[name] = o
            sources.append(o)
            p.parts.append(Part(f"{ident}.{len(sources) - 1}", "copy", M.digest("copy", name, layer["ground"], _outline_local(o)), None, f"{ident} {name}"))
            p.parts[-1].source = o
        weights = layer["weights"] or [1.0] * len(sources)
    else:
        kind, size = layer["kind"], layer["size"] or M.SIZES[layer["kind"]]
        many = {"blossom": 3, "flower": 4}.get(kind, 3)
        weights = [1.0] * many
        for i in range(many):
            seed = M.stream_key(spec["seed"], ident, i) % 1_000_000 // 4 * 4 + i
            key = M.digest(M.VERSION, kind, size, seed, spec["season"] if kind in ("flower", "reed", "blossom", "grass", "broadleaf", "bush") else "", layer["bloom"] if kind == "blossom" else 1)
            p.parts.append(Part(f"{ident}.{i}", "mesh", key, lambda k=kind, s=size, q=seed: _plant(k, s, q, spec["season"], layer["bloom"]), f"{ident} {i}"))
    for a in layer["avoid"]:
        p.refs[a["object"]] = _need(root, a["object"])
    surface = None
    if layer["surface"]:
        surface = p.refs[layer["surface"]] = _need(root, layer["surface"])
    gone = p.promoted.get(ident, [])
    live = [(q["id"], root.get(f"own {ident}/{q['id']}") if root is not None else None) for q in gone]
    live = [(i, o) for i, o in live if isinstance(o, bpy.types.Object) and o.users_scene]
    look = {k: v for k, v in layer.items() if k not in ("bloom", "size", "ground")}
    deps = [M.VERSION, spec["seed"], look, sorted(q["id"] for q in gone), [[i, np.array(o.matrix_world.translation).round(5).tolist()] for i, o in live],
            [[_outline(p.refs[a["object"]]), a["distance"]] for a in layer["avoid"]], [[b[k] for k in ("from", "to", "width")] for b in spec["bridges"]],
            [h["seen"] for h in spec["hold"]]]
    if surface is not None:
        deps += [_outline(surface), spec["size"]]
    else:
        deps += [M.digest(land.z, land.shore, land.path)]
    rec = known.get(ident)
    o = there.get(ident, [None])[0]
    key = M.digest(deps, p.first.get(ident))
    part = Part(ident, "layer", key, None, ident)
    part.layer, part.count = layer, len(weights)
    p.parts.append(part)
    if rec and rec["key"] == key and ident not in force and o is not None:
        return
    # An exact number keeps the plants that are there: new places only fill what is missing.
    undoing = p.book is not None and p.first != p.book["first"]
    if layer["count"] is not None and o is not None and not undoing:
        ids = _values(o.data, "id", "value", 1, np.int32)
        if ids is not None:
            blob = sorted(ids.tolist())
            p.first[ident] = M.digest(blob)
            p.blobs[p.first[ident]] = blob
            part.key = M.digest(deps, p.first[ident])
    elif layer["count"] is None:
        p.first.pop(ident, None)
        part.key = M.digest(deps, None)
    progress(f"planting {ident}")
    part.made = _plant_out(p, layer, land, surface, weights, gone, live, p.blobs.get(p.first.get(ident)), clash)


def _outline_local(o):
    """An object's own shape and turn, without where it stands: a source parked elsewhere is the same source."""
    m = np.array(o.matrix_world.to_3x3(), dtype=np.float32)
    return M.digest(o.data.name, m)


def _plant_out(p, layer, land, surface, weights, gone, live, first, clash):
    spec = p.spec
    gap = layer["spacing"]
    if surface is not None:
        tree, lo, hi = _surface(surface)
    else:
        lo, hi = (land.x0, land.y0), (land.x0 + land.size, land.y0 + land.size)
    try:
        c = M.spots(spec, layer, lo, hi)
    except ValueError as e:
        raise OpError(str(e)) from None
    r = M.rank(c)
    ok = np.ones(len(r), bool)
    dropped = {}

    def cut(label, keep):
        nonlocal ok
        n = int(ok.sum())
        ok &= keep
        dropped[label] = n - int(ok.sum())
    share = 1.0
    if layer["count"] is None:
        share = M.share_for(layer["density"], gap)
        ok &= r < share
    x, y = c["x"], c["y"]
    if surface is not None:
        z, nor = np.full(len(x), np.nan), np.zeros((len(x), 3))
        k = np.flatnonzero(ok)
        top = tree["top"]
        for i, a, b in zip(k.tolist(), x[k].tolist(), y[k].tolist()):
            hit, n, _f, _d = tree["bvh"].ray_cast((a, b, top), (0, 0, -1))
            if hit is not None:
                z[i], nor[i] = hit.z, n if n.z >= 0 else -n
        cut("off_the_surface", np.isfinite(z))
    else:
        z, nor = land.at(land.z, x, y), None
        shore = land.at(land.shore, x, y)
        if layer["shore"]:
            cut("shore", (shore >= layer["shore"][0]) & (shore <= layer["shore"][1]))
        else:
            cut("water", shore >= 0.05)
        if layer["off_path"]:
            cut("path", land.at(land.path, x, y) < 0.35)
    if layer["height"]:
        cut("height", (z >= layer["height"][0]) & (z <= layer["height"][1]))
    if layer["slope"]:
        deg = land.at(land.slope, x, y) if surface is None else np.degrees(np.arccos(np.clip(nor[:, 2], -1, 1)))
        cut("slope", (deg >= layer["slope"][0]) & (deg <= layer["slope"][1]))
    if layer["clump"] is not None and layer["clump"] < 1:
        patch = M.fbm(x / (gap * 9), y / (gap * 9), c["key"] + 9, 2)
        cut("clump", patch > _above(layer["clump"]))
    for q in layer["clear"]:
        cut("clear", np.hypot(x - q["at"][0], y - q["at"][1]) >= q["radius"])
    if surface is None:
        for b in spec["bridges"]:
            line = np.array([b["from"], b["to"]], float)
            d, _ = M.to_line(x, y, line, np.array([0, math.dist(*line)]), b["width"] / 2 + 0.6)
            cut("bridge", d > b["width"] / 2 + 0.15)
        for h in spec["hold"]:
            k = np.flatnonzero(ok)
            near = np.zeros(len(ok), bool)
            near[k] = W._within(*W._footprint_tree(p.refs[h["object"]]), x[k], y[k], 0.12)
            cut("held", ~near)
    for a in layer["avoid"]:
        k = np.flatnonzero(ok)
        near = np.zeros(len(ok), bool)
        near[k] = W._within(*W._footprint_tree(p.refs[a["object"]]), x[k], y[k], a["distance"])
        cut("avoid", ~near)
    if gone:
        cut("taken_out", ~np.isin(c["id"], [q["id"] for q in gone]))
        for _i, o in live:
            t = o.matrix_world.translation
            cut("near_yours", np.hypot(x - t.x, y - t.y) >= gap * 0.999)
    k = np.flatnonzero(ok)
    late = ~np.isin(c["id"][k], first) if first is not None else np.zeros(len(k), bool)
    order = np.lexsort((c["id"][k], r[k], late))
    keep = k[M.apart(x[k], y[k], gap, order)] if len(k) else k
    dropped["spacing"] = len(k) - len(keep)
    want = max(layer["count"] - len(gone), 0) if layer["count"] is not None else None
    if want is not None and len(keep) < want:
        worst = max(dropped, key=dropped.get)
        clash(layer["id"] + ":fit", "does_not_fit", f"only {len(keep)} of {want} {layer['id']} fit; {worst} rules out the most places ({dropped[worst]}). Lower count or loosen {worst}",
              ["fewer"], [layer["id"]], fits=len(keep), ruled_out=dropped)
    if want is not None:
        keep = keep[:want]
    if len(keep) > MAX_PLANTS:
        raise OpError(f"{layer['id']}: {len(keep)} plants, at most {MAX_PLANTS}")
    keep = keep[np.argsort(c["id"][keep])]
    i, j, q = c["i"][keep], c["j"][keep], c["k"][keep]
    u = [M.rand(c["key"], i, j, q, n) for n in range(3, 8)]
    lo_s, hi_s = layer["scale"]
    grow = lo_s + (hi_s - lo_s) * u[0]
    nor = nor[keep] if nor is not None else land.normal(x[keep], y[keep])
    align = layer["align"] if layer["align"] is not None else 0.8 if layer["kind"] == "rock" else 0.0
    turn = W._quats(nor, u[1] * math.tau, align, 0, None)
    variant = np.searchsorted(np.cumsum(weights) / sum(weights), u[2], side="right").clip(0, len(weights) - 1)
    pos = np.stack([x[keep], y[keep], z[keep] - (0.02 if layer["ground"] and surface is None else 0) * grow], -1)
    return {"co": pos.astype(np.float32), "id": c["id"][keep].astype(np.int32), "variant": variant.astype(np.int32), "grow": grow.astype(np.float32), "turn": turn.astype(np.float32), "dropped": dropped}


def _above(cover):
    """The noise level that leaves this share of the land above it (the noise is close to a bell curve of width 0.27)."""
    lo, hi = -3.0, 3.0
    for _ in range(40):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if 0.5 * math.erfc(mid / math.sqrt(2)) > cover else (lo, mid)
    return lo * 0.27


def _surface(o):
    co, tri = W._tri_mesh(o)
    m = np.array(o.matrix_world)
    co = np.asarray(co, float) @ m[:3, :3].T + m[:3, 3]
    if not len(tri):
        raise OpError(f"{o.name} has no faces to plant on")
    return {"bvh": BVHTree.FromPolygons(co.tolist(), np.asarray(tri).tolist()), "top": float(co[:, 2].max()) + 1}, co[:, :2].min(0), co[:, :2].max(0)


def _plant(kind, size, seed, season, bloom):
    """One ready-made plant or rock."""
    if kind == "flower":
        return P.flower(size, seed, season)
    if kind == "reed":
        return P.reed(size, seed, season)
    if kind == "blossom":
        return P.tree(size, seed, season, bloom)
    co, faces, mats = W._prop_geometry(kind, size, seed, 1.0 if kind in ("rock", "grass") else 0.35)
    colours = [W.PROP_COLORS[kind]] if kind in ("rock", "grass") else [W.PROP_COLORS["bark"], W.PROP_COLORS[kind]]
    if kind != "rock" and kind != "pine" and season != "summer":
        colours[-1] = {"spring": (0.10, 0.185, 0.035), "autumn": (0.36, 0.16, 0.03), "winter": (0.30, 0.25, 0.17)}[season]
    slots = ["stone"] if kind == "rock" else ["leaf"] if kind == "grass" else ["bark", "leaf"]
    return {"co": np.asarray(co, np.float32), "loops": np.concatenate([np.array(f) for f in faces]).astype(np.int32), "sizes": np.array([len(f) for f in faces], np.int32),
            "slot": np.array(mats, np.int32), "tint": np.array(colours, np.float32)[np.array(mats)], "mats": slots, "smooth": kind == "rock", "at": [0, 0, 0]}


# ---------------------------------------------------------------- writing

def _base(part):
    """What the generator made, in the same form as _now reads it back."""
    if part.kind == "layer":
        m = part.made
        return {"shape": M.digest(m["co"].ravel(), m["id"], m["variant"], m["grow"], m["turn"].ravel()), "place": _place_at((0, 0, 0))}
    if part.kind == "ground":
        return {"shape": "as made", "paint": "as made", "place": _place_at(part.at)}
    return {"shape": M.digest(part.made["co"].ravel(), part.made["loops"], part.made["sizes"]), "place": _place_at(part.made["at"])}


def _place_at(at):
    m = np.eye(4, dtype=np.float32)
    m[:3, 3] = at
    return M.digest(m, "")


def _same_faces(me, made):
    a, b = _faces(me)
    return len(me.vertices) == len(made["co"]) and np.array_equal(a, made["loops"]) and np.array_equal(b, made["sizes"])


def _material(p, role):
    """This world's own copy of a material, made once. After that it belongs to whoever edits it."""
    tag = f"{p.wid}/mat.{role}"
    m = next((x for x in bpy.data.materials if x.get(TAG) == tag), None)
    if m is None:
        m = bpy.data.materials.new(f"{p.world} {role}")
        p.born.append(("materials", m))
        m[TAG] = tag
        MATERIALS[role](m)
    return m


def _ground_look(m):
    nt, bsdf = W._nodes(m)
    pos = W._node(nt, "ShaderNodeNewGeometry").outputs["Position"]
    n = W._node(nt, "ShaderNodeTexNoise", {"Vector": pos, "Scale": 5.0, "Detail": 8.0, "Roughness": 0.65})
    shade = W._node(nt, "ShaderNodeMapRange", {"Value": n.outputs[0], "To Min": 0.5, "To Max": 1.5})
    W._colour_times(nt, bsdf, "ground", shade.outputs[0])
    bump = W._node(nt, "ShaderNodeBump", {"Height": n.outputs[0], "Strength": 0.6, "Distance": 0.06})
    nt.links.new(bump.outputs[0], bsdf.inputs["Normal"])
    wet = W._node(nt, "ShaderNodeMapRange", {"Value": W._node(nt, "ShaderNodeAttribute", attribute_name="shore").outputs["Fac"], "From Min": -0.1, "From Max": 0.7, "To Min": 0.32, "To Max": 0.93})
    nt.links.new(wet.outputs[0], bsdf.inputs["Roughness"])


def _water_look(m):
    """Clear at the edge, tinted where it is deep, mirror-like at a low angle. The bed shows through; it is not bent as real refraction would."""
    nt, bsdf = W._nodes(m)
    out = next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL")
    pos = W._node(nt, "ShaderNodeNewGeometry").outputs["Position"]
    big = W._node(nt, "ShaderNodeTexNoise", {"Vector": pos, "Scale": 2.2, "Detail": 3.0, "Distortion": 0.6})
    bump = W._node(nt, "ShaderNodeBump", {"Height": big.outputs[0], "Strength": 0.35, "Distance": 0.05})
    bsdf.inputs["Base Color"].default_value = (0.02, 0.09, 0.085, 1)
    bsdf.inputs["Roughness"].default_value = 0.04
    bsdf.inputs["IOR"].default_value = 1.333
    nt.links.new(bump.outputs[0], bsdf.inputs["Normal"])
    clear = W._node(nt, "ShaderNodeBsdfTransparent", {"Color": (0.72, 0.9, 0.86, 1)})
    deep = W._node(nt, "ShaderNodeAttribute", attribute_name="depth").outputs["Fac"]
    body = W._node(nt, "ShaderNodeMapRange", {"Value": deep, "From Min": 0.0, "From Max": 1.0, "To Min": 0.05, "To Max": 0.62}).outputs[0]
    fres = W._node(nt, "ShaderNodeFresnel", {"IOR": 1.333, "Normal": bump.outputs[0]}).outputs[0]
    mix = W._node(nt, "ShaderNodeMixShader", {0: W._math(nt, "MAXIMUM", body, fres), 1: clear.outputs[0], 2: bsdf.outputs[0]})
    nt.links.new(mix.outputs[0], out.inputs["Surface"])


def _tinted(rough, scale, lo, hi, bump=0.0, stretch=None, through=0.0):
    """A material that multiplies each face's own colour by noise."""
    def make(m):
        nt, bsdf = W._nodes(m)
        at = W._node(nt, "ShaderNodeTexCoord").outputs["Object"]
        if stretch:
            at = W._node(nt, "ShaderNodeMapping", {"Vector": at, "Scale": stretch}).outputs[0]
        n = W._node(nt, "ShaderNodeTexNoise", {"Vector": at, "Scale": scale, "Detail": 7.0, "Roughness": 0.6})
        r = W._node(nt, "ShaderNodeMapRange", {"Value": n.outputs[0], "To Min": lo, "To Max": hi})
        W._colour_times(nt, bsdf, "tint", r.outputs[0])
        bsdf.inputs["Roughness"].default_value = rough
        if bump:
            b = W._node(nt, "ShaderNodeBump", {"Height": n.outputs[0], "Strength": 0.5, "Distance": bump})
            nt.links.new(b.outputs[0], bsdf.inputs["Normal"])
        if through:  # light through thin leaves and petals
            out = next(x for x in nt.nodes if x.type == "OUTPUT_MATERIAL")
            t = W._node(nt, "ShaderNodeBsdfTranslucent", {"Color": W._node(nt, "ShaderNodeAttribute", attribute_name="tint").outputs["Color"]})
            mix = W._node(nt, "ShaderNodeMixShader", {0: through, 1: bsdf.outputs[0], 2: t.outputs[0]})
            nt.links.new(mix.outputs[0], out.inputs["Surface"])
    return make


MATERIALS = {"ground": _ground_look, "water": _water_look, "wood": _tinted(0.7, 6.0, 0.55, 1.45, 0.012, (1.0, 7.0, 7.0)), "stone": _tinted(0.85, 5.0, 0.5, 1.5, 0.03),
             "bark": _tinted(0.9, 9.0, 0.5, 1.5, 0.02), "leaf": _tinted(0.6, 3.0, 0.75, 1.25, 0, None, 0.3), "petal": _tinted(0.6, 3.0, 0.9, 1.08, 0, None, 0.4)}


def _mesh(p, part):
    m = part.made
    me = W._build_mesh(f"{p.world} {part.label}"[:63], m["co"], m["loops"], m["sizes"], smooth=m["smooth"])
    p.born.append(("meshes", me))
    if len(m["mats"]) > 1:
        me.polygons.foreach_set("material_index", m["slot"])
    _paint_mesh(me, m)
    return me


def _paint_mesh(me, m):
    if "tint" in m and "depth" not in m:
        W._tint(me, m["tint"])
    for k in ("depth", "run"):
        if k in m:
            W._attr(me, k, "FLOAT", "POINT", m[k])


def _new_object(p, part, data, home):
    o = bpy.data.objects.new(f"{p.world} {part.label}"[:63], data)
    p.born.append(("objects", o))
    o[TAG] = f"{p.wid}/{part.id}"
    home.objects.link(o)
    return o


def _home(p, part):
    """Which collection a part lives in: the world's own, or a layer's set of things to copy."""
    if part.kind == "copy" or (part.id.rpartition(".")[0] in {x["id"] for x in p.spec["layers"]}):
        layer = part.id.rpartition(".")[0]
        tag = f"{p.wid}/set.{layer}"
        c = next((c for c in bpy.data.collections if c.get(TAG) == tag), None)
        if c is None:
            c = bpy.data.collections.new(f"{p.world} {layer} set"[:63])
            p.born.append(("collections", c))
            c[TAG] = tag
        return c
    return p.root


def _put(p, part, o):
    """Write one part. Everything it replaces goes on p.back, so a failure later can be taken back."""
    back = p.back.append
    if part.kind == "ground":
        return _put_ground(p, part, o)
    if part.kind == "layer":
        return _put_layer(p, part, o)
    if part.kind == "copy":
        s = part.source
        co, _t = W._tri_mesh(s)
        m = s.matrix_world.to_3x3().to_4x4()
        low = float((np.asarray(co, float) @ np.array(m)[:3, :3].T)[:, 2].min()) if part.id.rpartition(".")[0] in {x["id"] for x in p.spec["layers"] if x["ground"]} and len(co) else 0.0
        if o is None:
            o = _new_object(p, part, s.data, _home(p, part))
        else:
            was, data = o.matrix_basis.copy(), o.data
            back(lambda: (setattr(o, "matrix_basis", was), setattr(o, "data", data)))
            o.data = s.data
        o.matrix_basis = mathutils.Matrix.Translation((0, 0, -low)) @ m
        return o
    if o is None:
        me = _mesh(p, part)
        for role in part.made["mats"]:
            me.materials.append(_material(p, role))
        o = _new_object(p, part, me, _home(p, part))
        o.location = part.made["at"]
        return o
    if "shape" in part.write:
        me = o.data
        if _same_faces(me, part.made):  # same build, other sizes: paint, groups and UVs stay
            was = _co(me)
            tints = {k: _values(me, k, *a) for k, a in (("tint", ("color", 4)), ("depth", ("value", 1)), ("run", ("value", 1))) if me.attributes.get(k)}

            def undo():
                me.vertices.foreach_set("co", was)
                for k, v in tints.items():
                    me.attributes[k].data.foreach_set("color" if k == "tint" else "value", v)
                me.update()
            back(undo)
            me.vertices.foreach_set("co", part.made["co"].ravel())
            if "depth" in part.made:
                _paint_mesh(me, part.made)
            elif _tint_is_ours(p, part, tints):
                _paint_mesh(me, part.made)
            me.update()
        else:
            new = _mesh(p, part)
            for m in me.materials:
                new.materials.append(m)
            for i in range(len(me.materials), len(part.made["mats"])):
                new.materials.append(_material(p, part.made["mats"][i]))
            back(lambda: setattr(o, "data", me))
            o.data = new
            p.drop.append(("meshes", me))
    if "place" in part.write or "carry" in part.write:
        was, parent = o.matrix_basis.copy(), o.parent
        back(lambda: (setattr(o, "parent", parent), setattr(o, "matrix_basis", was)))
        at = mathutils.Vector(part.made["at"])
        if "carry" in part.write:
            o.matrix_basis = mathutils.Matrix.Translation(at - mathutils.Vector(p.book["parts"][part.id]["at"])) @ was
        else:
            o.parent = None
            o.matrix_basis = mathutils.Matrix.Translation(at)
    return o


def _tint_is_ours(p, part, now):
    """Repaint a part's own colour only where nobody painted over it."""
    rec = p.book["parts"].get(part.id, {})
    return "tint" in now and rec.get("tint") == M.digest(now["tint"])


def _put_ground(p, part, o):
    m = part.made
    names = {"made_z": ("FLOAT", "value"), "mine_z": ("FLOAT", "value"), "mine_lo": ("FLOAT", "value"), "made_c": ("FLOAT_COLOR", "color"), "ground": ("FLOAT_COLOR", "color"),
             "shore": ("FLOAT", "value"), "path": ("FLOAT", "value"), "slope": ("FLOAT", "value")}
    spec = p.spec
    if o is None or "new mesh" in part.write:
        me = W._grid_mesh(f"{p.world} ground", m["z"].reshape(spec["resolution"], -1), spec["size"])
        p.born.append(("meshes", me))
        for k, (kind, field) in names.items():
            W._attr(me, k, kind, "POINT", m[k], field)
        me.color_attributes.active_color_name = "ground"
        if o is None:
            me.materials.append(_material(p, "ground"))
            o = _new_object(p, part, me, p.root)
        else:
            was, data, meta = o.location.copy(), o.data, dict(o["bgmcp_terrain"])
            for x in data.materials:
                me.materials.append(x)
            p.back.append(lambda: (setattr(o, "data", data), setattr(o, "location", was), o.__setitem__("bgmcp_terrain", meta)))
            o.data = me
            p.drop.append(("meshes", data))
        o.location = part.at
        o["bgmcp_terrain"] = {"resolution": spec["resolution"], "size": spec["size"], "palette": "temperate", "preset": "flat", "seed": spec["seed"]}
        return o
    me = o.data
    was = {k: _values(me, k, f, 4 if t == "FLOAT_COLOR" else 1) for k, (t, f) in names.items()}
    co = _co(me)
    new = co.copy()
    new[2::3] = m["z"]

    def undo():
        me.vertices.foreach_set("co", co)
        for k, v in was.items():
            me.attributes[k].data.foreach_set(names[k][1], v)
        me.update()
    p.back.append(undo)
    me.vertices.foreach_set("co", new)
    for k, (kind, field) in names.items():
        W._attr(me, k, kind, "POINT", m[k], field)
    me.update()
    return o


def _put_layer(p, part, o):
    m = part.made
    n = len(m["co"])
    me = bpy.data.meshes.new(f"{p.world} {part.label}"[:63])
    p.born.append(("meshes", me))
    me.vertices.add(n)
    me.vertices.foreach_set("co", m["co"].ravel())
    for k, kind in (("id", "INT"), ("variant", "INT"), ("grow", "FLOAT"), ("turn", "QUATERNION")):
        W._attr(me, k, kind, "POINT", m[k])
    me.update()
    if o is None:
        o = _new_object(p, part, me, p.root)
        col = _home(p, Part(part.id + ".0", "copy", "", None, ""))
        # Instances are picked by the order of names in the set: name them so that it stays the order of variants.
        tree = W._layer_tree(o.name, col, 1, 1e8, None)
        p.born.append(("node_groups", tree))
        md = o.modifiers.new("World Scatter", "NODES")
        md.node_group = tree
        o["bgmcp_scatter"] = {"levels": 1, "cull": 1e8, "camera_cull": []}
        o["bgmcp_set"] = col.name
        return o
    if "shape" in part.write:
        old = o.data
        p.back.append(lambda: setattr(o, "data", old))
        o.data = me
        p.drop.append(("meshes", old))
    return o


def _commit(p, summary):
    """Write a plan. Either all of it happens or none of it."""
    p.back, p.born, p.drop = [], [], []
    fresh = p.root is None
    book = p.book or {"format": 1, "id": p.wid, "revision": 0, "parts": {}, "history": [], "done": []}
    before = json.dumps(book)
    try:
        if fresh:
            p.root = bpy.data.collections.new(p.world)
            p.born.append(("collections", p.root))
            _scene().collection.children.link(p.root)
        for part, o in p.actions:
            part.at = (p.spec["center"][0], p.spec["center"][1], 0.0) if part.kind == "ground" else None
            if part.write:
                o = _put(p, part, o)
            rec = book["parts"].setdefault(part.id, {"kind": part.kind, "protect": []})
            rec["key"] = part.key
            if part.kind != "copy":
                rec["base"] = _base(part)
                if part.kind == "mesh":
                    rec["at"] = part.made["at"]
                    if part.write and "tint" in part.made and "depth" not in part.made and o.data.attributes.get("tint") and ("new" in part.write or "shape" in part.write):
                        if "new" in part.write or _same_tint(o.data, part.made):
                            rec["tint"] = M.digest(_values(o.data, "tint", "color", 4))
            else:
                rec["base"] = {}
        for ident, o, choice in p.remove:
            book["parts"].pop(ident, None)
            if o is not None and choice == "keep":
                tag = o[TAG]
                p.back.append(lambda o=o, tag=tag: o.__setitem__(TAG, tag))
                del o[TAG]
            elif o is not None:
                p.drop.append(("objects", o))
        if p.book is not None:
            book["history"] = (book["history"] + [{"revision": book["revision"], "spec": p.book["spec"], "first": p.book["first"], "why": summary}])[-HISTORY:]
        book["revision"] += 1
        book["done"] = (book["done"] + [[p.digest, book["revision"]]])[-HISTORY:]
        book["spec"], book["first"], book["promoted"] = p.spec, p.first, p.promoted
        used = {h["frozen"] for s in [p.spec, *(x["spec"] for x in book["history"])] for h in s["hold"]} | {v for f in [p.first, *(x["first"] for x in book["history"])] for v in f.values()}
        book["blobs"] = {k: v for k, v in p.blobs.items() if k in used}
        had = {k: p.root[k] for k in p.root.keys() if k.startswith("ref ")}

        def undo_refs():
            for k in [k for k in p.root.keys() if k.startswith("ref ") and k not in had]:
                del p.root[k]
        if not fresh:
            p.back.append(undo_refs)
            p.back.append(lambda: p.root.__setitem__(BOOK, before))
        for name, o in p.refs.items():
            p.root["ref " + name] = o
        p.root[BOOK] = json.dumps(book)
    except BaseException:
        for f in reversed(p.back):
            f()
        for store, x in reversed(p.born):
            getattr(bpy.data, store).remove(x)
        bpy.context.view_layer.update()
        raise
    # From here on only things nothing points at any more are cleared away.
    sets = set()
    for store, x in p.drop:
        if store == "objects":
            data = x.data
            tree = x.modifiers["World Scatter"].node_group if x.modifiers.get("World Scatter") else None
            sets |= {c for c in x.users_collection if str(c.get(TAG, "")).startswith(p.wid + "/set.")}
            bpy.data.objects.remove(x)
            if tree is not None and tree.users == 0:
                bpy.data.node_groups.remove(tree)
            if isinstance(data, bpy.types.Mesh) and data.users == 0:
                bpy.data.meshes.remove(data)
        elif x.users == 0:
            getattr(bpy.data, store).remove(x)
    for c in sets:
        if not c.objects:
            bpy.data.collections.remove(c)
    bpy.context.view_layer.update()
    return book


def _same_tint(me, made):
    now = _values(me, "tint", "color", 4)
    sizes = made["sizes"]
    want = np.repeat(np.column_stack([made["tint"], np.ones(len(sizes))]), sizes, axis=0).ravel()
    return now is not None and len(now) == len(want) and np.abs(now - want).max() < 0.02


# ---------------------------------------------------------------- operations

def _brief(p):
    res = {"world": p.world, "revision": p.book["revision"] if p.book else 0, "plan": p.digest, "create": p.create, "update": p.update,
           "remove": [i for i, _o, _c in p.remove], "conflicts": p.conflicts, "notes": p.notes}
    plants = {}
    for part in p.parts:
        if part.kind == "layer" and part.made is not None:
            row = {"instances": len(part.made["id"])}
            o = (_find(p.wid).get(part.id) or [None])[0] if p.book else None
            if o is not None and o.type == "MESH" and o.data.attributes.get("id"):
                was = _values(o.data, "id", "value", 1, np.int32)
                same = np.intersect1d(was, part.made["id"], assume_unique=True)
                a, b = np.isin(was, same), np.isin(part.made["id"], same)
                still = np.abs(_co(o.data).reshape(-1, 3)[a][np.argsort(was[a])] - part.made["co"][b]).max(1) < 1e-6 if len(same) else np.zeros(0, bool)
                row.update(added=int(len(part.made["id"]) - len(same)), removed=int(len(was) - len(same)), resettled=int((~still).sum()), untouched=int(still.sum()))
            plants[part.id] = row
    if plants:
        res["plants"] = plants
    return res


def op_world_plan(args):
    return _brief(_work(args))


def op_world_apply(args):
    want = args.get("plan")
    if not isinstance(want, str) or not want:
        raise OpError("plan is required: the plan value world_plan returned for this same request")
    root = _root(_name(args, "world"))
    if root is not None:
        book = _book(root)
        for digest, rev in book["done"]:
            if digest == want:
                return {"world": args["world"], "revision": book["revision"], "already_applied": True, "applied_as": rev}
    p = _work(args)
    if p.digest != want:
        raise OpError("the scene or the request has changed since this plan was made, so nothing was written. Call world_plan again and look at what is different")
    if p.conflicts:
        raise OpError("nothing was written; first answer: " + "; ".join(f"{c['id']} ({c['say']}) choices: {', '.join(c['choices']) or 'none'}" for c in p.conflicts[:6]))
    res = _brief(p)
    if p.empty:
        return {**res, "changed": False}
    book = _commit(p, _summary(args))
    return {**res, "revision": book["revision"], "changed": True}


def _summary(args):
    for k in ("undo", "back_to"):
        if args.get(k) not in (None, False):
            return k
    return M.canon(args.get("change") or "new description")[:200]


def op_world_state(args):
    root = _root(_name(args, "world"))
    if root is None:
        have = [c.name for c in bpy.data.collections if c.get(BOOK)]
        raise OpError(f"there is no editable world named {args['world']!r}; there is: {', '.join(have) or 'none'}")
    book = _book(root)
    there = _find(book["id"])
    rows = []
    for ident, rec in book["parts"].items():
        got = there.get(ident, [])
        row = {"id": ident, "objects": [o.name for o in got], "made_by": "world"}
        if not got:
            row["deleted_by_hand"] = True
        elif len(got) > 1:
            row["copies"] = True
        else:
            o = got[0]
            if rec["kind"] != "copy":
                now = _now(o, rec["kind"])
                edited = [k for k in now if now[k] != rec["base"][k]]
                if edited:
                    row["edited"] = edited
            if rec["protect"]:
                row["protected"] = rec["protect"]
            if o.animation_data and o.animation_data.action:
                row["animated"] = True
            if o.children:
                row["carries"] = [c.name for c in o.children][:20]
            if rec["kind"] == "layer":
                kids = [i for i in book["parts"] if i.rpartition(".")[0] == ident]
                shared = {there[i][0].data.name for i in kids if there.get(i)}
                tris = {i: sum(max(q.loop_total - 2, 0) for q in there[i][0].data.polygons) for i in kids if there.get(i)}
                variant = _values(o.data, "variant", "value", 1, np.int32)
                per = np.bincount(variant, minlength=len(kids))
                row.update(instances=len(o.data.vertices), prototypes=len(shared), stored_triangles=sum(tris.values()),
                           drawn_triangles=int(sum(int(per[n]) * tris.get(f"{ident}.{n}", 0) for n in range(len(kids)))), taken_out=[q["id"] for q in book["promoted"].get(ident, [])])
        rows.append(row)
    return {"world": root.name, "id": book["id"], "revision": book["revision"], "description": {k: v for k, v in book["spec"].items() if v not in (None, [])}, "parts": rows,
            "history": [{"revision": h["revision"], "then": h["why"]} for h in book["history"]]}


def op_world_own(args):
    world = _name(args, "world")
    root = _root(world)
    if root is None:
        raise OpError(f"there is no editable world named {world!r}")
    action = _choice(args, "action", None, ("protect", "release", "detach", "reset", "promote"))
    book = _book(root)
    side = args.get("part")
    if side is not None and side not in ("shape", "place", "paint"):
        raise OpError("part must be shape, place or paint")
    if action == "detach" and args.get("object"):
        o = _obj(_name(args, "object"))
        if not str(o.get(TAG, "")).startswith(book["id"] + "/"):
            raise OpError(f"{o.name} is not part of {world}")
        ident = o[TAG].split("/", 1)[1]
        del o[TAG]
        left = _find(book["id"]).get(ident, [])
        return {"detached": o.name, "from": ident, "part_is_now": left[0].name if len(left) == 1 else None}
    ident = args.get("id")
    if ident not in book["parts"]:
        raise OpError(f"{world} has no part {ident!r}; it has: {', '.join(book['parts'])}")
    rec = book["parts"][ident]
    if action in ("protect", "release"):
        sides = [side] if side else ["shape", "place"]
        rec["protect"] = sorted(set(rec["protect"]) | set(sides)) if action == "protect" else [s for s in rec["protect"] if side and s != side]
        root[BOOK] = json.dumps(book)
        return {"id": ident, "protected": rec["protect"]}
    if action == "detach":
        o = entity(world, ident)
        if o is None:
            raise OpError(f"{ident} is not in the scene")
        del o[TAG]
        return {"detached": o.name, "from": ident}
    if action == "reset":
        p = _work({"world": world, "change": {}}, force=((ident, side),) if side else (ident,))
        if p.conflicts:
            raise OpError("first answer: " + "; ".join(c["say"] for c in p.conflicts))
        n = _commit(p, f"reset {ident}")
        return {"id": ident, "reset": p.update.get(ident) or ("made again" if ident in p.create else "nothing to reset"), "revision": n["revision"]}
    o = entity(world, ident)
    if rec["kind"] != "layer" or o is None:
        raise OpError(f"promote takes one plant out of a layer; {ident} is not a layer in the scene")
    number = args.get("instance")
    ids = _values(o.data, "id", "value", 1, np.int32)
    if number is None and "near" in args:
        at = W._pair(args["near"], "near", -20000, 20000)
        co = _co(o.data).reshape(-1, 3)
        number = int(ids[np.hypot(co[:, 0] - at[0], co[:, 1] - at[1]).argmin()]) if len(ids) else None
    k = np.flatnonzero(ids == number) if isinstance(number, int) and not isinstance(number, bool) else []
    if not len(k):
        raise OpError(f"{ident} has no plant {number}; give instance (an id) or near ([x, y])")
    pos, variant, grow, turn = W._layer_arrays(o)
    k = int(k[0])
    src = entity(world, f"{ident}.{variant[k]}")
    c = src.copy()
    c.data = src.data.copy()
    del c[TAG]
    c.name = f"{world} {ident} {number}"[:63]
    c.matrix_basis = mathutils.Matrix.LocRotScale(pos[k], mathutils.Quaternion(turn[k]), [float(grow[k])] * 3) @ src.matrix_basis
    _scene().collection.objects.link(c)
    root[f"own {ident}/{number}"] = c
    book["promoted"].setdefault(ident, []).append({"id": number})
    keep = root[BOOK]
    root[BOOK] = json.dumps(book)
    bpy.context.view_layer.update()
    try:
        p = _work({"world": world, "change": {}})
        blocking = [q for q in p.conflicts if ident in q["about"]]
        if blocking:
            raise OpError("first answer: " + "; ".join(q["say"] for q in blocking))
        n = _commit(p, f"took {number} out of {ident}")
    except BaseException:
        root[BOOK] = keep
        me = c.data
        del root[f"own {ident}/{number}"]
        bpy.data.objects.remove(c)
        bpy.data.meshes.remove(me)
        raise
    return {"object": c.name, "instance": number, "left_in_layer": len(entity(world, ident).data.vertices), "revision": n["revision"]}


OPS = {"world_plan": op_world_plan, "world_apply": op_world_apply, "world_state": op_world_state, "world_own": op_world_own}
