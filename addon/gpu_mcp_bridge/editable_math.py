"""The shape of an editable world, as plain functions of its description.

Nothing here touches Blender. Land, water levels, shore distance and planting
spots depend only on the description and the position asked about, so moving a
stream cannot change ground it does not reach, two neighbouring tiles agree
where they meet, and undoing a change gives back the same numbers.

Planting spots come from a fixed lattice in the world, not from the mesh. Each
spot has a number, a place and a rank from a hash of (seed, layer name, cell),
so a layer that is thinned keeps the ones that stay exactly where they are.
"""

import copy
import hashlib
import json
import math
import os
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from . import map_math

VERSION = 1  # raise when the same description would give another world
MADE_BY = 2  # raise when a maker gives other meshes for the same description: what stands in a file from before keeps its shape until its description asks for another
SEASONS = ("spring", "summer", "autumn", "winter")
NEW_KINDS = ("oak", "maple", "birch", "fern", "litter", "moss", "deadwood")  # only the newer plants have these
KINDS = ("pine", "broadleaf", "bush", "grass", "rock", "flower", "reed", "blossom", *NEW_KINDS)
SIZES = {"pine": 9.0, "broadleaf": 7.0, "bush": 1.1, "grass": 0.35, "rock": 0.5, "flower": 0.32, "reed": 1.1, "blossom": 5.0, "oak": 10.0, "maple": 8.0, "birch": 10.0, "fern": 0.6, "litter": 0.5, "moss": 0.35, "deadwood": 1.6}
LISTS = ("hills", "pads", "paths", "ponds", "streams", "bridges", "layers")
MAX_SPOTS = 40_000_000
PER_CELL = 4  # candidate spots in each lattice cell of one spacing by one spacing

DEFAULTS = {
    "ground": {"relief": 4.0, "feature_size": 40.0, "ridge": 0.0, "base": 0.0},
    "hills": {"radius": 10.0, "height": 3.0},
    "pads": {"radius": 3.0, "blend": 3.0, "level": None},
    "paths": {"width": 1.4},
    "ponds": {"radius": 5.0, "depth": 1.0, "bank": 2.0, "level": None, "ragged": 0.25},
    "streams": {"width": 3.0, "depth": 0.6, "bank": 2.5, "level": None, "ragged": 0.2},
    "bridges": {"width": 1.8, "rise": None, "rails": True},
    "layers": {"kind": None, "objects": None, "weights": None, "surface": None, "density": None, "count": None, "spacing": 1.0,
               "shore": None, "slope": None, "height": None, "avoid": [], "clear": [], "clump": None, "scale": [0.8, 1.2], "align": None,
               "size": None, "bloom": 1.0, "look": 1, "age": None, "trunk": None, "wild": 0.0, "under": None, "ground": True, "off_path": True},
}

KITS = {}  # lists another file adds to a description: name -> its rules


def join(name, kit):
    """Let another file add a list to every description, such as buildings.

    kit has: default (a dict), places (the keys that hold [x, y]), check(k, v, label, item), whole(item, label, spec),
    lay(spec), which gives None or a function of (x, y, z, path) that shapes dry ground, stamp(spec), what planting must grow
    around, keep_off(spec, x, y, wide, kind, tall), true where a plant may stand, parts(spec), rows of (id, key, make, label), home(id),
    the collection a part goes in, settle(spec), which gives a place to what has none, finish(p, there), if there is more to do once everything is written, look(p, old, held, clash), which asks about what a change would harm, and gone(p), if there is
    something to say once it is known what goes. A world without
    any of these items is made exactly as it was before the kit was there."""
    global LISTS
    if name not in KITS:
        LISTS += (name,)
    KITS[name], DEFAULTS[name] = kit, kit.default


def canon(v):
    return json.dumps(v, sort_keys=True, separators=(",", ":"))


def digest(*parts):
    h = hashlib.sha256()
    for p in parts:
        if isinstance(p, np.ndarray):
            h.update(str((p.dtype.str, p.shape)).encode())
            h.update(np.ascontiguousarray(p).tobytes())
        else:
            h.update(b"\x00" + (p if isinstance(p, bytes) else canon(p).encode()))
    return h.hexdigest()[:24]


def clean(spec):
    """A description with every default filled in, ready to hash and compare."""
    s = {"seed": int(spec.get("seed", 1)), "season": spec.get("season", "spring"), "center": [float(v) for v in spec.get("center", [0, 0])],
         "hold": copy.deepcopy(spec.get("hold", []))}
    s["size"] = float(spec["size"]) if spec.get("size") else None
    s["resolution"] = int(spec.get("resolution", 257)) if s["size"] else None
    s["light"] = copy.deepcopy(spec.get("light"))
    s["ground"] = {**DEFAULTS["ground"], **spec.get("ground", {})}
    if spec.get("water"):
        s["water"] = dict(spec["water"])
    for key in LISTS:
        s[key] = [{**copy.deepcopy(DEFAULTS[key]), **copy.deepcopy(x)} for x in spec.get(key, [])]
    return json.loads(canon(s))  # ints and floats settle into one form


# ---------------------------------------------------------------- repeatable randomness

def _mix(x):
    """splitmix64's finisher: every input bit reaches every output bit."""
    x = (x ^ (x >> np.uint64(30))) * np.uint64(0xBF58476D1CE4E5B9)
    x = (x ^ (x >> np.uint64(27))) * np.uint64(0x94D049BB133111EB)
    return x ^ (x >> np.uint64(31))


def stream_key(*names):
    """A number for a named source of randomness, the same on every machine and run."""
    return int.from_bytes(hashlib.sha256(canon(list(names)).encode()).digest()[:8], "little")


def rand(key, *ints):
    """Even numbers in [0, 1) from integers."""
    with np.errstate(over="ignore"):
        x = np.full(np.broadcast(*ints).shape, np.uint64(key), dtype=np.uint64)
        for i, v in enumerate(ints):
            x = _mix(x + np.asarray(v).astype(np.int64).astype(np.uint64) * np.uint64(0x9E3779B97F4A7C15) + np.uint64(i + 1))
    return (x >> np.uint64(11)).astype(np.float64) * 2.0 ** -53


_TURN = np.stack([np.cos(np.arange(256) * math.tau / 256), np.sin(np.arange(256) * math.tau / 256)], -1)


def noise(x, y, key):
    """Gradient noise, about -1 to 1."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    if not x.size:
        return np.zeros(x.shape)
    fx, fy = np.floor(x), np.floor(y)
    ix, iy = fx.astype(np.int64), fy.astype(np.int64)
    dx, dy = x - fx, y - fy
    u, v = (d * d * d * (d * (d * 6 - 15) + 10) for d in (dx, dy))
    x0, y0 = int(ix.min()), int(iy.min())
    w, h = int(ix.max()) - x0 + 2, int(iy.max()) - y0 + 2
    if w * h < x.size:  # many points to a cell: work out each corner of the lattice once
        table = _TURN[(rand(key, np.arange(x0, x0 + w)[:, None], np.arange(y0, y0 + h)[None]) * 256).astype(int)].reshape(-1, 2)
        at = (ix - x0) * h + (iy - y0)

        def turn(cx, cy):
            return table[at + cx * h + cy]
    else:
        def turn(cx, cy):
            return _TURN[(rand(key, ix + cx, iy + cy) * 256).astype(int)]

    def corner(cx, cy):
        g = turn(cx, cy)
        return g[..., 0] * (dx - cx) + g[..., 1] * (dy - cy)
    a, b = corner(0, 0), corner(0, 1)
    a = a + u * (corner(1, 0) - a)
    b = b + u * (corner(1, 1) - b)
    return (a + v * (b - a)) * 1.5


def fbm(x, y, key, octaves, gain=0.45, ridge=0.0):
    out, amp, total = 0.0, 1.0, 0.0
    for i in range(octaves):
        f = 2.0 ** i
        n = noise(x * f + 17.3 * i, y * f - 9.1 * i, key + i)
        if ridge:
            n = n * (1 - ridge) + (1 - 2 * np.abs(n)) * ridge
        out = out + amp * n
        total += amp
        amp *= gain
    return out / total


def smooth(a, b, x):
    t = np.clip((x - a) / max(b - a, 1e-9), 0, 1)
    return t * t * (3 - 2 * t)


# ---------------------------------------------------------------- lines on the map

def curve(points, spacing):
    """A smooth line through the points at even spacing, and the distance along it."""
    p = np.asarray(points, float)
    if len(p) > 2:
        q = np.vstack([2 * p[0] - p[1], p, 2 * p[-1] - p[-2]])
        out = []
        for i in range(1, len(q) - 2):
            k = [0.0]
            for j in range(3):
                k.append(k[-1] + max(math.dist(q[i - 1 + j], q[i + j]), 1e-6) ** 0.5)
            u = np.linspace(k[1], k[2], max(4, int(math.dist(q[i], q[i + 1]) / spacing * 3)), endpoint=False)[:, None]

            def mix(a, b, ka, kb):
                return ((kb - u) * a + (u - ka) * b) / (kb - ka)
            a1, a2, a3 = (mix(q[i - 1 + j], q[i + j], k[j], k[j + 1]) for j in range(3))
            out.append(mix(mix(a1, a2, k[0], k[2]), mix(a2, a3, k[1], k[3]), k[1], k[2]))
        p = np.vstack(out + [p[-1:]])
    arc = np.concatenate(([0], np.cumsum(np.hypot(*np.diff(p, axis=0).T))))
    s = np.linspace(0, arc[-1], max(3, int(math.ceil(arc[-1] / spacing)) + 1))
    return np.stack([np.interp(s, arc, p[:, 0]), np.interp(s, arc, p[:, 1])], -1), s


def to_line(x, y, line, s, reach):
    """Distance from each point to a line and how far along it the nearest place is. Beyond reach: infinity."""
    best, along = np.full(x.shape, np.inf), np.zeros(x.shape)
    lo, hi = line.min(0) - reach, line.max(0) + reach
    maybe = np.flatnonzero((x >= lo[0]) & (x <= hi[0]) & (y >= lo[1]) & (y <= hi[1]))
    if not len(maybe):
        return best, along
    a, e = line[:-1], np.diff(line, axis=0)
    ee, ds = np.maximum((e * e).sum(1), 1e-12), np.diff(s)
    # Points are taken a tile at a time, against only the pieces of line that can be nearest to that tile.
    side = max(math.sqrt(float(np.prod(np.minimum(hi, (x[maybe].max(), y[maybe].max())) - np.maximum(lo, (x[maybe].min(), y[maybe].min())))) * 1500 / len(maybe)), 0.5)
    cx, cy = np.floor((x[maybe] - lo[0]) / side).astype(np.int64), np.floor((y[maybe] - lo[1]) / side).astype(np.int64)
    tile = cx * (int(cy.max()) + 1) + cy
    order = np.argsort(tile, kind="stable")
    maybe, tile = maybe[order], tile[order]
    edge = np.concatenate(([0], np.flatnonzero(np.diff(tile)) + 1, [len(tile)]))
    for b0, b1 in zip(edge[:-1].tolist(), edge[1:].tolist()):
        k = maybe[b0:b1]
        px, py = x[k], y[k]
        mx, my = (px.min() + px.max()) / 2, (py.min() + py.max()) / 2
        r = math.hypot(px.max() - mx, py.max() - my)
        t = np.clip(((mx - a[:, 0]) * e[:, 0] + (my - a[:, 1]) * e[:, 1]) / ee, 0, 1)
        d = np.sqrt((mx - a[:, 0] - t * e[:, 0]) ** 2 + (my - a[:, 1] - t * e[:, 1]) ** 2)
        if d.min() > reach + r:
            continue
        i = np.flatnonzero(d <= d.min() + 2 * r + 1e-9)
        ux, uy = px[:, None] - a[i, 0], py[:, None] - a[i, 1]
        t = np.clip((ux * e[i, 0] + uy * e[i, 1]) / ee[i], 0, 1)
        ux -= t * e[i, 0]
        uy -= t * e[i, 1]
        q = ux * ux + uy * uy
        m = q.argmin(1)
        n = np.arange(len(k))
        q = np.sqrt(q[n, m])
        near = q <= reach
        best[k[near]], along[k[near]] = q[near], (s[i[m]] + t[n, m] * ds[i[m]])[near]
    return best, along


# How many threads work on the land. The result is the same for any number.
THREADS = max(1, min(8, os.cpu_count() or 1))


def in_parts(f, *arrays, rows=65536):
    """f(*arrays) worked out on slices, side by side. f must treat each point on its own and return a dict of arrays."""
    n = len(arrays[0])
    if n <= rows:
        return f(*arrays)
    cuts = list(range(0, n, rows)) + [n]
    with ThreadPoolExecutor(THREADS) as pool:
        got = list(pool.map(lambda ab: f(*(a[ab[0]:ab[1]] for a in arrays)), zip(cuts[:-1], cuts[1:])))
    return {k: np.concatenate([g[k] for g in got]) for k in got[0]}


# ---------------------------------------------------------------- the land

def _bare(spec, x, y):
    """Ground before water, paths and pads."""
    z = _raw(spec, x, y)
    return z + river_math.cut(spec, x, y) if spec["ground"].get("erosion") and spec["size"] else z


def _raw(spec, x, y):
    """Ground as its bumps and hills make it, before any erosion."""
    g = spec["ground"]
    z = np.full(x.shape, float(g["base"]))
    if g.get("map"):
        z = z + map_math.height(g["map"], x, y)
    if g["relief"]:
        f = g["feature_size"]
        octaves = max(2, min(7, int(math.log2(max(f, 1) / 0.8)) + 1))
        z = z + g["relief"] * 0.9 * fbm(x / f, y / f, stream_key(spec["seed"], "land"), octaves, ridge=g["ridge"])
    for h in spec["hills"]:
        d = np.hypot(x - h["at"][0], y - h["at"][1]) / h["radius"]
        z = z + h["height"] * (1 - smooth(0, 1, d))
    return z


def bridge_ends(spec, b):
    """Where a bridge meets the ground: its two ends with their height."""
    p = np.array([b["from"], b["to"]], float)
    return p, _bare(spec, p[:, 0], p[:, 1])


def _fall(spec, r):
    """A stream's line and the height of its water before any pond changes it."""
    line, s = curve(r["points"], max(0.2, r["width"] * 0.2))
    if r["level"] is None:
        z = _bare(spec, line[:, 0], line[:, 1])
        k = max(1, int(6 / max(s[1] - s[0], 1e-6)))  # look at the valley, not at every bump
        z = np.convolve(np.pad(z, k, mode="edge"), np.ones(2 * k + 1) / (2 * k + 1), mode="valid")
        level = np.minimum.accumulate(z) - 0.35 * r["depth"]
    else:
        level = np.interp(s, [0, s[-1]], r["level"])
    return line, s, level - np.linspace(0, 0.02, len(s))


def in_pond(p, xy):
    """How far places are from the middle of a pond, where its radius is the edge however long it is."""
    dx, dy = (np.asarray(xy, float) - np.asarray(p["at"], float)).T
    if p.get("long"):  # one of waters(), ready made
        dx, dy = _round(p, dx, dy)
    elif p.get("length"):
        dx, dy = _round({"long": p["length"] / 2 / p["radius"], "turn": math.radians(p.get("turn") or 0.0)}, dx, dy)
    return np.hypot(dx, dy)


def stream_through(spec, p, only=None):
    """The stream that flows in and out of a pond, if one does."""
    for r in (r for r in spec["streams"] if only in (None, r["id"])):
        line, _ = curve(r["points"], max(0.2, r["width"] * 0.2))
        d = in_pond(p, line)
        if d.min() < p["radius"] * 0.7 and d[0] > p["radius"] and (d[-1] > p["radius"] or only is not None):  # named, it may also end there
            return r["id"]
    return None


def waters(spec):
    """Every body of water with its line or centre and its level, highest first where they join."""
    out, ponds = [], {}
    falls = {r["id"]: _fall(spec, r) for r in spec["streams"]}
    for p in spec["ponds"]:
        x0, y0 = p["at"]
        if p["level"] is not None:
            level = float(p["level"])
        elif p.get("on"):  # as high as its stream is where it leaves
            line, _, lv = falls[p["on"]]
            level = float(lv[np.flatnonzero(in_pond(p, line) < p["radius"])[-1]])
        else:
            a = np.arange(48) * math.tau / 48
            dx, dy = np.cos(a) * p["radius"], np.sin(a) * p["radius"]
            if p.get("length"):
                k, t = p["length"] / 2 / p["radius"], math.radians(p.get("turn") or 0.0)
                dx, dy = dx * k * math.cos(t) - dy * math.sin(t), dx * k * math.sin(t) + dy * math.cos(t)
            ring = _bare(spec, x0 + dx, y0 + dy)
            level = float(np.quantile(ring, 0.15)) - 0.15
        w = {"id": p["id"], "kind": "pond", "at": np.array(p["at"], float), "radius": p["radius"], "depth": p["depth"], "bank": p["bank"],
             "ragged": p["ragged"], "key": stream_key(spec["seed"], "edge", p["id"]), "level": np.array([level, level])}
        if p.get("on"):
            w["on"] = p["on"]
        w.update({k: p[k] for k in ("coves", "fine") if p.get(k)})
        if p.get("length"):
            w["long"], w["turn"] = p["length"] / 2 / p["radius"], math.radians(p.get("turn") or 0.0)
        ponds[p["id"]] = w
        out.append(w)
    for r in spec["streams"]:
        line, s, level = falls[r["id"]]
        for w in ponds.values():
            if w.get("on") == r["id"]:
                wet = np.flatnonzero((in_pond(w, line) < w["radius"]) | (shore_of(w, *line.T, r["width"] + 1.0)[0] < r["width"] * 0.7 + 0.4))
                still = w["level"][0]  # level from where its first bank touches the shore, and it comes down to that, not over a step
                level = np.concatenate([np.maximum(np.minimum(level[:wet[0]], still + (s[wet[0]] - s[:wet[0]]) * 0.12), still), np.full(wet[-1] + 1 - wet[0], still), np.minimum(level[wet[-1] + 1:], still)])
                continue
            if in_pond(w, line[-1:])[0] < w["radius"]:
                level = np.maximum(level, w["level"][0])
                level = np.minimum.accumulate(level)
            if in_pond(w, line[:1])[0] < w["radius"]:
                level = np.minimum(level, w["level"][0])
        out.append({"id": r["id"], "kind": "stream", "line": line, "s": s, "level": level, "half": r["width"] / 2, "depth": r["depth"],
                    "bank": r["bank"], "ragged": r["ragged"], "key": stream_key(spec["seed"], "edge", r["id"])})
    if spec["size"] and (spec.get("springs") or spec.get("dams")):
        return river_math.waters(spec, out)
    return fall_math.cut(spec, out)


def _round(w, dx, dy):
    """A place in a long pond, as if the pond were round."""
    c, s = math.cos(w["turn"]), math.sin(w["turn"])
    return (dx * c + dy * s) / w["long"], dy * c - dx * s


def shore_of(w, x, y, reach):
    """Signed distance to one water's edge in metres (negative in the water) and its level there."""
    return _shore(w, x, y, reach)[:2]


def pond_edge(w, a):
    """The radius of a pond's edge at every angle, as if it were round. coves adds bays and points of land of a few metres and more."""
    k = w["ragged"] * 0.6 * noise(np.cos(a) * 1.7 + 40, np.sin(a) * 1.7 + 40, w["key"])
    if w.get("coves"):
        far = w["radius"] * (1 + (w.get("long", 1) - 1) / 2)
        for size, high in ((22, 0.1), (9, 0.045), (3.5, 0.015)):  # metres from bay to bay, and how deep a bay is for its size
            if far > size:
                f = far / size
                k = k + w["coves"] * high * min(1.0, 30 / far) * noise(np.cos(a) * f + 7 + size, np.sin(a) * f + 7, w["key"])
    return w["radius"] * (1 + k)


def _shore(w, x, y, reach):
    """shore_of, and half the width of the water there."""
    if w["kind"] == "none":
        return np.full(x.shape, np.inf), np.full(x.shape, -np.inf), 1.0
    if w["kind"] == "lake":
        d = river_math.lake_shore(w, x, y)
        return np.where(d <= reach, d, np.inf), np.full(x.shape, w["level"][0]), 1.0
    if w["kind"] == "pond":
        dx, dy = x - w["at"][0], y - w["at"][1]
        if w.get("long"):
            dx, dy = _round(w, dx, dy)
        d = np.hypot(dx, dy)
        a = np.arctan2(dy, dx)
        edge = pond_edge(w, a)
        off = d - edge
        if w.get("long"):  # metres again, not the stretched measure
            off = off * np.where(d > 1e-6, d / np.maximum(np.hypot(dx / w["long"], dy), 1e-9), 1)
        return np.where(off <= reach, off, np.inf), np.full(x.shape, w["level"][0]), w["radius"]
    widest = max(w["half"], float(np.max(w.get("halves", 0)))) * (1 + w["ragged"])
    d, at = to_line(x, y, w["line"], w["s"], reach + widest)
    wide = w["half"] if w.get("halves") is None else np.interp(at, w["s"], w["halves"])
    half = wide * (1 + w["ragged"] * noise(at / max(w["half"] * 4, 1), np.full(at.shape, 0.5), w["key"]))
    return d - half, np.interp(at, w["s"], w["level"]), wide


def land(spec, x, y):
    """Height and the masks planting and colour follow, at any points on the map."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    flow = waters(spec)
    laid = [f for f in (kit.lay(spec) for k, kit in KITS.items() if spec.get(k)) if f]
    got = in_parts(lambda a, b: _land(spec, flow, a, b, laid), x.ravel(), y.ravel())
    return {k: v.reshape(x.shape) for k, v in got.items()}


def dry(spec, x, y):
    """Ground with its hills and pads, before paths and water."""
    z = _bare(spec, x, y)
    pads = [(np.array(p["at"], float), p["level"], p["radius"], p["blend"]) for p in spec["pads"]]
    for b in spec["bridges"]:
        ends, zs = bridge_ends(spec, b)
        pads += [(ends[i], float(zs[i]), b["width"] * 0.7, b["width"]) for i in (0, 1)]
    for at, level, radius, blend in pads:
        if level is None:
            level = float(_bare(spec, at[:1], at[1:])[0])
        w = 1 - smooth(radius, radius + blend, np.hypot(x - at[0], y - at[1]))
        z = z + (level - z) * w
    return z


def _land(spec, flow, x, y, laid=()):
    z = dry(spec, x, y)
    path = np.zeros(len(x))
    for f in laid:
        z, path = f(x, y, z, path)
    for p in spec["paths"]:
        line, s = curve(p["points"], max(0.25, p["width"] * 0.3))
        d, _ = to_line(x, y, line, s, p["width"] * 1.6)
        w = 1 - smooth(p["width"] * 0.42, p["width"] * 0.85, d + 0.12 * p["width"] * noise(x * 1.3, y * 1.3, stream_key(spec["seed"], p["id"])))
        path = np.maximum(path, w)
        z = z - 0.05 * w
    shore = np.full(len(x), np.inf)
    bed = np.full(len(x), np.inf)
    top = np.full(len(x), -np.inf)
    for w in flow:
        if w["kind"] in ("lake", "none"):
            continue
        d, level, half = _shore(w, x, y, 60.0)
        t = smooth(0, 1, d / max(w["bank"], 1e-6))
        lip = level + np.clip(d, 0, None) * 0.18  # ground leaves the water at a walkable angle
        side = (d >= 0) & (d < w["bank"])
        z[side] = lip[side] + (z[side] - lip[side]) * t[side]
        deep = np.clip(-d / np.maximum(half * 0.8, 1e-6), 0, 1)
        bed = np.where(d < 0, np.minimum(bed, level - w["depth"] * (1 - (1 - deep) ** 2)), bed)
        shore = np.minimum(shore, d)
        top = np.where(d < 0, np.maximum(top, level), top)
    for w in flow:
        if w.get("fan"):  # silt where a river enters a pond, never quite up to the surface
            under = np.isfinite(bed) & (bed < w["level"][-1])
            up = river_math.fan(w, x[under], y[under])
            bed[under] += (w["level"][-1] - 0.04 - bed[under]) * np.clip(up, 0, 1) * (bed[under] < w["level"][-1] - 0.04)
    for w in flow:
        if w.get("falls"):
            bed = fall_math.pool(w, x, y, bed)
    z = np.where(np.isfinite(bed), bed, z)
    runs = top
    for w in flow:
        if w["kind"] == "lake":  # its edge is where the ground comes up through it
            d, wet = river_math.lake_edge(w, x, y, z)
            shore = np.minimum(shore, d)
            top = np.where(wet, np.maximum(top, w["level"][0]), top)
    return {"z": z, "shore": np.minimum(shore, 60.0), "path": path * (shore > 0), "top": top, "runs": runs}


def land_key(spec):
    """Everything the height of the land depends on."""
    return digest("land", VERSION, {k: v for k, v in spec.items() if k not in ("layers", "hold", "season", "light", "water", "weather", "style", "rings", "scans")})


def land_grid(spec, x, y):
    """land for the whole square of ground. Where the land is eroded, no small hollow is left that holds back water."""
    got = land(spec, x, y)
    if spec["ground"].get("erosion"):
        got["z"] = river_math.no_hollows(spec, got, x, y)
    return got


def hold(z, x, y, held, margin):
    """Bend new ground back to where it was under something that stands on it.

    held is a list of [x, y, z] places that must not move. At those places the
    result is exact; it eases back to the new ground over the margin."""
    held = np.asarray(held, float)
    lo, hi = held[:, :2].min(0) - margin, held[:, :2].max(0) + margin
    k = np.flatnonzero((x >= lo[0]) & (x <= hi[0]) & (y >= lo[1]) & (y <= hi[1]))
    out = z.copy()
    many = min(6, len(held))
    for part in np.array_split(k, len(k) // 2048 + 1):
        if not len(part):
            continue
        d = np.hypot(x[part, None] - held[None, :, 0], y[part, None] - held[None, :, 1])
        near = np.argsort(d, axis=1, kind="stable")[:, :many]
        d = np.take_along_axis(d, near, 1)
        w = 1 / np.maximum(d, 1e-9) ** 2
        level = (w * held[near, 2]).sum(1) / w.sum(1)
        level = np.where(d[:, 0] < 1e-4, held[near[:, 0], 2], level)
        ease = np.where(d[:, 0] < 1e-4, 0, smooth(0, 1, d[:, 0] / margin))
        out[part] = level + (z[part] - level) * ease
    return out


def slope_deg(z, cell):
    gy, gx = np.gradient(z, cell)
    return np.degrees(np.arctan(np.hypot(gx, gy)))


# ---------------------------------------------------------------- colour of the ground (linear RGB)

GROUND = {  # meadow, dry meadow, soil
    "spring": ((0.085, 0.15, 0.028), (0.15, 0.17, 0.05), (0.12, 0.08, 0.05)),
    "summer": ((0.06, 0.125, 0.022), (0.17, 0.165, 0.055), (0.13, 0.09, 0.055)),
    "autumn": ((0.16, 0.12, 0.035), (0.24, 0.145, 0.05), (0.10, 0.065, 0.042)),
    "winter": ((0.72, 0.77, 0.84), (0.62, 0.66, 0.72), (0.16, 0.14, 0.13)),
}


# Colours for a whole place. The first six are colours of the ground; the rest multiply what is there: green leaves, stones,
# what lies on top of stones where no moss grows, and what each part of a building is painted. Bark, petals and whatever somebody chose by name stay as they are.
PALETTES = {
    "moss": {"meadow": (0.050, 0.096, 0.024), "dry": (0.090, 0.115, 0.034), "soil": (0.075, 0.055, 0.038), "bare": (0.095, 0.092, 0.075), "trodden": (0.165, 0.135, 0.098), "pebble": (0.125, 0.135, 0.115),
             "plants": (0.72, 0.90, 0.85), "stones": (0.84, 0.95, 0.84), "buildings": {"wall": (0.90, 0.97, 0.88), "roof": (0.84, 0.98, 0.88), "stone": (0.88, 1.0, 0.86)}},
    "asphalt": {"meadow": (0.058, 0.060, 0.063), "dry": (0.086, 0.086, 0.085), "soil": (0.046, 0.044, 0.042), "bare": (0.105, 0.100, 0.094), "trodden": (0.205, 0.200, 0.190), "pebble": (0.115, 0.117, 0.120),
                "plants": (0.80, 0.80, 0.92), "stones": (0.80, 0.83, 0.88), "dust": (0.070, 0.072, 0.066), "buildings": {"wall": (0.84, 0.87, 0.92), "roof": (0.80, 0.86, 0.94), "stone": (0.80, 0.84, 0.90)}},
    "sand": {"meadow": (0.460, 0.310, 0.170), "dry": (0.550, 0.390, 0.225), "soil": (0.330, 0.200, 0.110), "bare": (0.380, 0.205, 0.110), "trodden": (0.290, 0.175, 0.095), "pebble": (0.350, 0.260, 0.175),
             "plants": (2.70, 1.42, 2.00), "stones": (1.70, 1.12, 0.78), "dust": (0.500, 0.350, 0.200), "buildings": {"wall": (1.08, 0.98, 0.84), "roof": (1.10, 0.97, 0.82), "stone": (1.15, 0.98, 0.78)}},
    "station": {"meadow": (0.160, 0.163, 0.172), "dry": (0.215, 0.217, 0.224), "soil": (0.110, 0.111, 0.118), "bare": (0.130, 0.130, 0.137), "trodden": (0.330, 0.333, 0.342), "pebble": (0.180, 0.182, 0.190),
                "plants": (0.80, 1.00, 1.10), "stones": (0.92, 0.95, 1.04), "dust": (0.200, 0.203, 0.212), "buildings": {"wall": (0.94, 1.0, 1.07), "roof": (0.92, 1.0, 1.08), "stone": (0.94, 1.0, 1.06)}},
}
THICKER = (0.0, 4.0)  # how much of what a layer plants for each square metre may stand


def palette(spec):
    """The palette of a world in a list, or an empty one, so that a world without one is called what it was called before."""
    name = (spec.get("style") or {}).get("palette")
    return [name] if name else []


def toned(made, name):
    """A plant or stone in the colours of a palette. Only what is green turns: bark, petals, straw and snow keep their colour."""
    q = PALETTES[name]
    if "stone" in made["mats"]:
        made = {**made, "tint": np.clip(made["tint"] * np.array(q["stones"], np.float32), 0, 1).astype(np.float32)}
    for k in ("cover",) if "stone" in made["mats"] else ("shade",) if "leaf" in made else ("tint",):
        if k in made:
            c = np.asarray(made[k], np.float32)
            r, g, b = c[:, 0], c[:, 1], c[:, 2]
            green = np.clip((g / np.maximum(r, 1e-6) - 0.9) / 0.1, 0, 1) * np.clip((g - b) / np.maximum(g, 1e-6) / 0.2, 0, 1)
            if k == "shade":
                green = green * (made["leaf"] > 0)
            c = c.copy()
            if k == "cover" and "dust" in q:  # moss does not grow there: what lies on the stones is sand, soot or dust
                c[:, :3] += (np.array(q["dust"], np.float32) - c[:, :3]) * green[:, None]
                made = {**made, k: c}
                continue
            c[:, :3] = np.clip(c[:, :3] * (1 + (np.array(q["plants"]) - 1) * green[:, None]), 0, 1)
            made = {**made, k: c}
    return made


def as_thick(spec, layer):
    """A layer with as much on each square metre as the world's density says, or that share of an exact number of plants."""
    f = (spec.get("style") or {}).get("density")
    if f is None:
        return layer
    if layer["density"] is None:
        return {**layer, "count": max(round(layer["count"] * f), 1)} if f else {**layer, "count": None, "density": 1e-9}
    return {**layer, "density": min(max(layer["density"] * f, 1e-9), STAND[-1] / layer["spacing"] ** 2 * 0.999)}


def ground_colour(spec, *fields):
    """The colour of the ground from x, y, height, shore distance, path and slope."""
    got = in_parts(lambda *a: {"c": _ground_colour(spec, *a)}, *(np.asarray(f, float).ravel() for f in fields))
    return got["c"].reshape(*np.shape(fields[0]), 3)


def _ground_colour(spec, x, y, z, shore, path, slope):
    meadow, dry, soil = (np.array(c) for c in GROUND[spec["season"]])
    q, snow = {k: np.array(v) for n in palette(spec) for k, v in PALETTES[n].items() if k != "buildings"}, spec["season"] == "winter"
    if q:
        meadow, dry, soil = meadow if snow else q["meadow"], dry if snow else q["dry"], q["soil"]
    key = stream_key(spec["seed"], "tint")
    n = fbm(x / 7, y / 7, key, 3)
    fine = fbm(x / 0.9, y / 0.9, key + 50, 2)
    c = meadow + (dry - meadow) * smooth(-0.15, 0.45, n + 0.02 * np.minimum(shore, 8))[..., None]
    rock = q.get("bare", np.array([0.115, 0.088, 0.062]))  # bare earth where grass cannot hold
    c = c + (rock - c) * smooth(36, 54, slope + fine * 22)[..., None]
    trodden = q.get("trodden", np.array([0.25, 0.185, 0.12])) if not snow else np.array([0.38, 0.36, 0.35])
    c = c + (trodden - c) * (path * smooth(-0.9, 0.1, fine + path - 0.6))[..., None]
    mud = 1 - smooth(0.0, 0.8, shore + fine * 0.35)  # the wet edge
    c = c + (soil * 0.8 - c) * mud[..., None]
    pebble = q.get("pebble", np.array([0.17, 0.155, 0.125])) * (1 + 0.55 * fbm(x / 0.22, y / 0.22, key + 90, 2))[..., None]
    c = np.where((shore < 0)[..., None], pebble * (1 + 0.35 * np.clip(shore, -1.5, 0))[..., None], c)
    return np.clip(c * (1 + 0.22 * fine)[..., None], 0, 1)


# ---------------------------------------------------------------- planting

TILE = 128  # cells looked at together


def spots(spec, layer, lo, hi, share=1.0, may=None):
    """The candidate places for a layer inside a box whose rank is below share: number, x, y and rank.

    may(x0, y0, x1, y1) can say that a tile holds nothing of use, so that only the land that matters is looked at."""
    g = float(layer["spacing"])
    i0, j0 = (int(math.floor(v / g)) for v in lo)
    i1, j1 = (int(math.floor(v / g)) for v in hi)
    if min(i0, j0) <= -8192 or max(i1, j1) >= 8192:
        raise ValueError(f"layer {layer['id']!r}: spacing {g:g} m works up to {8191 * g:.0f} m from the world origin")
    key = stream_key(spec["seed"], "layer", layer["id"])
    out, seen = [], 0
    for a in range(i0 // TILE, i1 // TILE + 1):
        for b in range(j0 // TILE, j1 // TILE + 1):
            if may is not None and not may(a * TILE * g, b * TILE * g, (a + 1) * TILE * g, (b + 1) * TILE * g):
                continue
            seen += TILE * TILE * PER_CELL
            if seen > MAX_SPOTS:
                raise ValueError(f"layer {layer['id']!r}: spacing {g:g} m is too fine for this much land; use a wider spacing or a narrower shore range")
            i, j, k = (v.ravel() for v in np.meshgrid(np.arange(max(a * TILE, i0), min((a + 1) * TILE - 1, i1) + 1), np.arange(max(b * TILE, j0), min((b + 1) * TILE - 1, j1) + 1), np.arange(PER_CELL), indexing="ij"))
            r = rand(key, i, j, k, 0)
            ok = r < share
            i, j, k, r = i[ok], j[ok], k[ok], r[ok]
            x, y = (i + rand(key, i, j, k, 1)) * g, (j + rand(key, i, j, k, 2)) * g
            ok = (x >= lo[0]) & (x <= hi[0]) & (y >= lo[1]) & (y <= hi[1])
            out.append([v[ok] for v in (i, j, k, x, y, r)])
    i, j, k, x, y, r = (np.concatenate(v) for v in zip(*out)) if out else (np.zeros(0, np.int64), np.zeros(0, np.int64), np.zeros(0, np.int64), np.zeros(0), np.zeros(0), np.zeros(0))
    # A number that says where the spot is: cells within 8192 of the origin each way, 4 spots each.
    return {"id": ((i + 8192) * 16384 + (j + 8192)) * PER_CELL + k, "x": x, "y": y, "i": i, "j": j, "k": k, "rank": r, "key": key}


def apart(x, y, gap, order):
    """Walk the spots in order and keep each one that is at least gap from all kept before it.

    Worked out in rounds: a spot that comes before all its undecided neighbours is kept and rules them out.
    That gives exactly what walking them one by one gives."""
    n = len(x)
    if not n:
        return np.zeros(0, np.int64)
    turn = np.empty(n, np.int64)
    turn[order] = np.arange(n)
    cx, cy = np.floor(x / gap).astype(np.int64), np.floor(y / gap).astype(np.int64)
    cx, cy = cx - cx.min() + 1, cy - cy.min() + 1
    wide = int(cy.max()) + 2
    cell = cx * wide + cy
    by = np.argsort(cell, kind="stable")
    there = cell[by]
    first, second = [], []
    for step in (0, 1, wide - 1, wide, wide + 1):  # each pair of cells once
        a, b = np.searchsorted(there, cell + step, "left"), np.searchsorted(there, cell + step, "right")
        many = b - a
        i = np.repeat(np.arange(n), many)
        j = by[np.arange(len(i)) - np.repeat(np.cumsum(many) - many, many) + np.repeat(a, many)]
        ok = (x[i] - x[j]) ** 2 + (y[i] - y[j]) ** 2 < gap * gap
        if step == 0:
            ok &= i < j
        i, j = i[ok], j[ok]
        swap = turn[i] > turn[j]
        first.append(np.where(swap, j, i))
        second.append(np.where(swap, i, j))
    a, b = np.concatenate(first), np.concatenate(second)
    kept, out = np.zeros(n, bool), np.zeros(n, bool)
    while len(a):
        waits = np.zeros(n, bool)
        waits[b] = True
        wins = ~(waits | kept | out)
        kept |= wins
        out[b[wins[a] | kept[a]]] = True
        live = ~(out[a] | out[b] | kept[a])
        a, b = a[live], b[live]
    kept |= ~out
    return order[kept[order]]


# Share of the lattice tried against plants that end up standing per spacing squared, measured on 25,600 cells.
TRIED = (0, .01, .025, .05, .1, .15, .2, .3, .4, .5, .6, .7, .8, .9, 1)
STAND = (0, .038, .088, .1569, .2485, .312, .3595, .4192, .4581, .4843, .505, .5203, .5331, .5432, .5516)


def share_for(density, spacing):
    """Which share of the ranked spots to try so that about this many plants stand on each square metre of open ground."""
    want = density * spacing * spacing
    if want > STAND[-1]:
        raise ValueError(f"{density:g} per square metre cannot stand {spacing:g} m apart; the most is {STAND[-1] / spacing ** 2:.3g}, or use spacing {math.sqrt(STAND[-1] / density) * 0.98:.2g}")
    return float(np.interp(want, STAND, TRIED))


from . import fall_math, river_math  # noqa: E402  they need this file whole
