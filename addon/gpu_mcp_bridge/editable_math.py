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

import numpy as np

VERSION = 1  # raise when the same description would give another world
SEASONS = ("spring", "summer", "autumn", "winter")
KINDS = ("pine", "broadleaf", "bush", "grass", "rock", "flower", "reed", "blossom")
SIZES = {"pine": 9.0, "broadleaf": 7.0, "bush": 1.1, "grass": 0.35, "rock": 0.5, "flower": 0.32, "reed": 1.1, "blossom": 5.0}
LISTS = ("hills", "pads", "paths", "ponds", "streams", "bridges", "layers")
MAX_SPOTS = 3_000_000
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
               "size": None, "bloom": 1.0, "ground": True, "off_path": True},
}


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
    s["ground"] = {**DEFAULTS["ground"], **spec.get("ground", {})}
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
    ix, iy = np.floor(x).astype(np.int64), np.floor(y).astype(np.int64)
    dx, dy = x - ix, y - iy
    u, v = (d * d * d * (d * (d * 6 - 15) + 10) for d in (dx, dy))

    def corner(cx, cy):
        g = _TURN[(rand(key, ix + cx, iy + cy) * 256).astype(int)]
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
    order = maybe[np.argsort(x[maybe], kind="stable")]
    sx = x[order]
    for i in range(len(line) - 1):
        (ax, ay), (bx, by) = line[i], line[i + 1]
        a, b = np.searchsorted(sx, (min(ax, bx) - reach, max(ax, bx) + reach))
        k = order[a:b]
        k = k[(y[k] >= min(ay, by) - reach) & (y[k] <= max(ay, by) + reach)]
        ex, ey = bx - ax, by - ay
        t = np.clip(((x[k] - ax) * ex + (y[k] - ay) * ey) / max(ex * ex + ey * ey, 1e-12), 0, 1)
        d = np.hypot(x[k] - ax - t * ex, y[k] - ay - t * ey)
        near = (d < best[k]) & (d <= reach)
        k, t = k[near], t[near]
        best[k], along[k] = d[near], s[i] + t * (s[i + 1] - s[i])
    return best, along


# ---------------------------------------------------------------- the land

def _bare(spec, x, y):
    """Ground before water, paths and pads."""
    g = spec["ground"]
    z = np.full(x.shape, float(g["base"]))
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


def waters(spec):
    """Every body of water with its line or centre and its level, highest first where they join."""
    out, ponds = [], {}
    for p in spec["ponds"]:
        x0, y0 = p["at"]
        a = np.arange(48) * math.tau / 48
        ring = _bare(spec, x0 + np.cos(a) * p["radius"], y0 + np.sin(a) * p["radius"])
        level = float(np.quantile(ring, 0.15)) - 0.15 if p["level"] is None else float(p["level"])
        w = {"id": p["id"], "kind": "pond", "at": np.array(p["at"], float), "radius": p["radius"], "depth": p["depth"], "bank": p["bank"],
             "ragged": p["ragged"], "key": stream_key(spec["seed"], "edge", p["id"]), "level": np.array([level, level])}
        ponds[p["id"]] = w
        out.append(w)
    for r in spec["streams"]:
        line, s = curve(r["points"], max(0.2, r["width"] * 0.2))
        if r["level"] is None:
            z = _bare(spec, line[:, 0], line[:, 1])
            k = max(1, int(6 / max(s[1] - s[0], 1e-6)))  # look at the valley, not at every bump
            z = np.convolve(np.pad(z, k, mode="edge"), np.ones(2 * k + 1) / (2 * k + 1), mode="valid")
            level = np.minimum.accumulate(z) - 0.35 * r["depth"]
        else:
            level = np.interp(s, [0, s[-1]], r["level"])
        level = level - np.linspace(0, 0.02, len(s))
        for w in ponds.values():
            if np.hypot(*(line[-1] - w["at"])) < w["radius"]:
                level = np.maximum(level, w["level"][0])
                level = np.minimum.accumulate(level)
            if np.hypot(*(line[0] - w["at"])) < w["radius"]:
                level = np.minimum(level, w["level"][0])
        out.append({"id": r["id"], "kind": "stream", "line": line, "s": s, "level": level, "half": r["width"] / 2, "depth": r["depth"],
                    "bank": r["bank"], "ragged": r["ragged"], "key": stream_key(spec["seed"], "edge", r["id"])})
    return out


def shore_of(w, x, y, reach):
    """Signed distance to one water's edge in metres (negative in the water) and its level there."""
    if w["kind"] == "pond":
        dx, dy = x - w["at"][0], y - w["at"][1]
        d = np.hypot(dx, dy)
        a = np.arctan2(dy, dx)
        edge = w["radius"] * (1 + w["ragged"] * 0.6 * noise(np.cos(a) * 1.7 + 40, np.sin(a) * 1.7 + 40, w["key"]))
        return np.where(d - edge <= reach, d - edge, np.inf), np.full(x.shape, w["level"][0])
    widest = w["half"] * (1 + w["ragged"])
    d, at = to_line(x, y, w["line"], w["s"], reach + widest)
    half = w["half"] * (1 + w["ragged"] * noise(at / max(w["half"] * 4, 1), np.full(at.shape, 0.5), w["key"]))
    return d - half, np.interp(at, w["s"], w["level"])


def land(spec, x, y):
    """Height and the masks planting and colour follow, at any points on the map."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    shape = x.shape
    x, y = x.ravel(), y.ravel()
    z = _bare(spec, x, y)
    path = np.zeros(len(x))
    pads = [(np.array(p["at"], float), p["level"], p["radius"], p["blend"]) for p in spec["pads"]]
    for b in spec["bridges"]:
        ends, zs = bridge_ends(spec, b)
        pads += [(ends[i], float(zs[i]), b["width"] * 0.7, b["width"]) for i in (0, 1)]
    for at, level, radius, blend in pads:
        if level is None:
            level = float(_bare(spec, at[:1], at[1:])[0])
        w = 1 - smooth(radius, radius + blend, np.hypot(x - at[0], y - at[1]))
        z = z + (level - z) * w
    for p in spec["paths"]:
        line, s = curve(p["points"], max(0.25, p["width"] * 0.3))
        d, _ = to_line(x, y, line, s, p["width"] * 1.6)
        w = 1 - smooth(p["width"] * 0.42, p["width"] * 0.85, d + 0.12 * p["width"] * noise(x * 1.3, y * 1.3, stream_key(spec["seed"], p["id"])))
        path = np.maximum(path, w)
        z = z - 0.05 * w
    shore = np.full(len(x), np.inf)
    bed = np.full(len(x), np.inf)
    for w in waters(spec):
        d, level = shore_of(w, x, y, 60.0)
        t = smooth(0, 1, d / max(w["bank"], 1e-6))
        lip = level + np.clip(d, 0, None) * 0.18  # ground leaves the water at a walkable angle
        z = np.where(d >= 0, np.where(d < w["bank"], lip + (z - lip) * t, z), z)
        half = w["half"] if w["kind"] == "stream" else w["radius"]
        deep = np.clip(-d / max(half * 0.8, 1e-6), 0, 1)
        bed = np.where(d < 0, np.minimum(bed, level - w["depth"] * (1 - (1 - deep) ** 2)), bed)
        shore = np.minimum(shore, d)
    z = np.where(np.isfinite(bed), bed, z)
    return {"z": z.reshape(shape), "shore": np.minimum(shore, 60.0).reshape(shape), "path": (path * (shore > 0)).reshape(shape)}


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


def ground_colour(spec, x, y, z, shore, path, slope):
    meadow, dry, soil = (np.array(c) for c in GROUND[spec["season"]])
    key = stream_key(spec["seed"], "tint")
    n = fbm(x / 7, y / 7, key, 3)
    fine = fbm(x / 0.9, y / 0.9, key + 50, 2)
    c = meadow + (dry - meadow) * smooth(-0.15, 0.45, n + 0.02 * np.minimum(shore, 8))[..., None]
    rock = np.array([0.15, 0.135, 0.12])
    c = c + (rock - c) * smooth(34, 48, slope + fine * 10)[..., None]
    trodden = np.array([0.25, 0.185, 0.12]) if spec["season"] != "winter" else np.array([0.38, 0.36, 0.35])
    c = c + (trodden - c) * (path * smooth(-0.9, 0.1, fine + path - 0.6))[..., None]
    mud = 1 - smooth(0.0, 0.8, shore + fine * 0.35)  # the wet edge
    c = c + (soil * 0.8 - c) * mud[..., None]
    pebble = np.array([0.17, 0.155, 0.125]) * (1 + 0.55 * fbm(x / 0.22, y / 0.22, key + 90, 2))[..., None]
    c = np.where((shore < 0)[..., None], pebble * (1 + 0.35 * np.clip(shore, -1.5, 0))[..., None], c)
    return np.clip(c * (1 + 0.22 * fine)[..., None], 0, 1)


# ---------------------------------------------------------------- planting

def spots(spec, layer, lo, hi):
    """Every candidate place for a layer inside a box: number, x, y and rank."""
    g = float(layer["spacing"])
    i0, j0 = (int(math.floor(v / g)) for v in lo)
    i1, j1 = (int(math.floor(v / g)) for v in hi)
    if (i1 - i0 + 1) * (j1 - j0 + 1) * PER_CELL > MAX_SPOTS:
        raise ValueError(f"layer {layer['id']!r}: spacing {g:g} m is too fine for this area; use {math.sqrt((hi[0] - lo[0]) * (hi[1] - lo[1]) * PER_CELL / MAX_SPOTS):.2g} or more")
    i, j, k = (a.ravel() for a in np.meshgrid(np.arange(i0, i1 + 1), np.arange(j0, j1 + 1), np.arange(PER_CELL), indexing="ij"))
    key = stream_key(spec["seed"], "layer", layer["id"])
    x, y = (i + rand(key, i, j, k, 1)) * g, (j + rand(key, i, j, k, 2)) * g
    ok = (x >= lo[0]) & (x <= hi[0]) & (y >= lo[1]) & (y <= hi[1])
    i, j, k = i[ok], j[ok], k[ok]
    # A number that says where the spot is: cells within 8192 of the origin each way, 4 spots each.
    number = ((i + 8192) * 16384 + (j + 8192)) * PER_CELL + k
    if len(i) and (np.abs(i).max() >= 8192 or np.abs(j).max() >= 8192):
        raise ValueError(f"layer {layer['id']!r} is too far from the world origin for spacing {g:g} m")
    return {"id": number, "x": x[ok], "y": y[ok], "i": i, "j": j, "k": k, "key": key}


def rank(c):
    return rand(c["key"], c["i"], c["j"], c["k"], 0)


def apart(x, y, gap, order):
    """Walk the spots in order and keep each one that is at least gap from all kept before it."""
    size = gap / math.sqrt(2)  # a cell this size holds at most one
    cx, cy = np.floor(x / size).astype(np.int64).tolist(), np.floor(y / size).astype(np.int64).tolist()
    px, py, taken, kept, g2 = x.tolist(), y.tolist(), {}, [], gap * gap
    ring = [(a, b) for a in range(-2, 3) for b in range(-2, 3) if (a or b) and not (abs(a) == 2 and abs(b) == 2)]
    for n in order.tolist():
        a, b = cx[n], cy[n]
        if (a, b) in taken:
            continue
        for da, db in ring:
            m = taken.get((a + da, b + db))
            if m is not None and (px[m] - px[n]) ** 2 + (py[m] - py[n]) ** 2 < g2:
                break
        else:
            taken[(a, b)] = n
            kept.append(n)
    return np.array(kept, dtype=np.int64)


# Share of the lattice tried against plants that end up standing per spacing squared, measured on 25,600 cells.
TRIED = (0, .01, .025, .05, .1, .15, .2, .3, .4, .5, .6, .7, .8, .9, 1)
STAND = (0, .038, .088, .1569, .2485, .312, .3595, .4192, .4581, .4843, .505, .5203, .5331, .5432, .5516)


def share_for(density, spacing):
    """Which share of the ranked spots to try so that about this many plants stand on each square metre of open ground."""
    want = density * spacing * spacing
    if want > STAND[-1]:
        raise ValueError(f"{density:g} per square metre cannot stand {spacing:g} m apart; the most is {STAND[-1] / spacing ** 2:.3g}, or use spacing {math.sqrt(STAND[-1] / density) * 0.98:.2g}")
    return float(np.interp(want, STAND, TRIED))
