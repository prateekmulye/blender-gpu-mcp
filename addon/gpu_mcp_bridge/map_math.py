"""Places on real maps. Numpy only.

A world lies on a map by one place, `at`, that its [0, 0] has there, and a turn. Between them only metres count. Maps in
degrees and the web's stretched maps are first laid out in metres, in the UTM zone the place lies in."""

import math

import numpy as np

GRS80, WGS84 = (6378137.0, 1 / 298.257222101), (6378137.0, 1 / 298.257223563)
K0 = 0.9996
ZONES = {"WGS 84": (1, 60), "ETRS89": (28, 38), "NAD83": (1, 23)}  # the numbers after them are other systems, such as the state planes
FAMILIES = {"WGS 84": (4326, 32600, 32700, WGS84), "ETRS89": (4258, 25800, None, GRS80), "NAD83": (4269, 26900, None, GRS80)}


def system(code):
    """What is known of a coordinate system: how its numbers become degrees. One that is not known is "flat": metres on a map, good for its own numbers only."""
    if not isinstance(code, str) or not code.upper().startswith("EPSG:") or not code[5:].isdigit():
        raise ValueError(f"a coordinate system is written as EPSG:32632, not {code!r}")
    n = int(code[5:])
    if n == 3857:
        return {"code": n, "kind": "web", "shape": WGS84, "family": "WGS 84"}
    for name, (geo, north, south, shape) in FAMILIES.items():
        if n == geo:
            return {"code": n, "kind": "degrees", "shape": shape, "family": name}
        for base, off in ((north, 0.0), (south, 1e7)):
            if base and ZONES[name][0] <= n - base <= ZONES[name][1]:
                return {"code": n, "kind": "utm", "zone": n - base, "off": off, "shape": shape, "family": name}
    return {"code": n, "kind": "flat", "shape": None, "family": None}


def zone_at(s, lon, lat):
    """The UTM system of a place given in degrees."""
    geo, north, south, _shape = FAMILIES[s["family"]]
    z = int(math.floor((lon + 180) / 6)) % 60 + 1
    if not -80 <= lat <= 84:
        raise ValueError("so near a pole no zone of metres is defined; give a map in metres")
    if lat < 0 and not south:
        raise ValueError(f"{s['family']} has no zones south of the equator")
    if not ZONES[s["family"]][0] <= z <= ZONES[s["family"]][1]:
        north, south = FAMILIES["WGS 84"][1:3]  # only to have metres to work in: the degrees are used as they are
    return system(f"EPSG:{(north if lat >= 0 else south) + z}")


def _series(f):
    n = f / (2 - f)
    a = [n / 2 - 2 * n**2 / 3 + 5 * n**3 / 16 + 41 * n**4 / 180, 13 * n**2 / 48 - 3 * n**3 / 5 + 557 * n**4 / 1440, 61 * n**3 / 240 - 103 * n**4 / 140, 49561 * n**4 / 161280]
    b = [n / 2 - 2 * n**2 / 3 + 37 * n**3 / 96 - n**4 / 360, n**2 / 48 + n**3 / 15 - 437 * n**4 / 1440, 17 * n**3 / 480 - 37 * n**4 / 840, 4397 * n**4 / 161280]
    return (1 + n**2 / 4 + n**4 / 64) / (1 + n), a, b


def _utm(s, lon, lat):
    """Transverse Mercator after Krueger, good to well under a millimetre in a zone."""
    a, f = s["shape"]
    e = math.sqrt(f * (2 - f))
    big, up, _down = _series(f)
    t = np.sinh(np.arctanh(np.sin(lat)) - e * np.arctanh(e * np.sin(lat)))
    dl = lon - math.radians(6 * s["zone"] - 183)
    xi, eta = np.arctan2(t, np.cos(dl)), np.arcsinh(np.sin(dl) / np.hypot(t, np.cos(dl)))
    x, y = eta.copy(), xi.copy()
    for j, c in enumerate(up, 1):
        y += c * np.sin(2 * j * xi) * np.cosh(2 * j * eta)
        x += c * np.cos(2 * j * xi) * np.sinh(2 * j * eta)
    return 500000 + K0 * a * big * x, s["off"] + K0 * a * big * y


def _utm_back(s, e_, n_):
    a, f = s["shape"]
    e = math.sqrt(f * (2 - f))
    big, _up, down = _series(f)
    xi, eta = (n_ - s["off"]) / (K0 * a * big), (e_ - 500000) / (K0 * a * big)
    x, y = eta.copy(), xi.copy()
    for j, c in enumerate(down, 1):
        y -= c * np.sin(2 * j * xi) * np.cosh(2 * j * eta)
        x -= c * np.cos(2 * j * xi) * np.sinh(2 * j * eta)
    lon = np.arctan2(np.sinh(x), np.cos(y)) + math.radians(6 * s["zone"] - 183)
    want = np.sin(y) / np.hypot(np.sinh(x), np.cos(y))  # the tangent of the latitude, as if on a sphere
    t = want.copy()
    for _ in range(4):
        root = np.sqrt(1 + t * t)
        g = np.sinh(e * np.arctanh(e * t / root))
        now = t * np.sqrt(1 + g * g) - g * root
        t += (want - now) / np.sqrt(1 + now * now) * (1 + (1 - e * e) * t * t) / ((1 - e * e) * root)
    return lon, np.arctan(t)


def to_lonlat(s, e, n):
    e, n = np.asarray(e, float), np.asarray(n, float)
    if s["kind"] == "degrees":
        return e, n
    if s["kind"] == "web":
        r = s["shape"][0]
        return np.degrees(e / r), np.degrees(np.arctan(np.sinh(n / r)))
    if s["kind"] == "utm":
        return tuple(np.degrees(v) for v in _utm_back(s, e, n))
    raise ValueError(f"places in EPSG:{s['code']} cannot be turned into degrees here; only WGS 84, ETRS89 and NAD83 in degrees or UTM zones, and EPSG:3857, can")


def from_lonlat(s, lon, lat):
    lon, lat = np.asarray(lon, float), np.asarray(lat, float)
    if s["kind"] == "degrees":
        return lon, lat
    if s["kind"] == "web":
        r = s["shape"][0]
        return r * np.radians(lon), r * np.arcsinh(np.tan(np.radians(lat)))
    if s["kind"] == "utm":
        return _utm(s, np.radians(lon), np.radians(lat))
    raise ValueError(f"places in degrees cannot be turned into EPSG:{s['code']} here; only WGS 84, ETRS89 and NAD83 in degrees or UTM zones, and EPSG:3857, can")


def between(a, b, x, y):
    """Numbers of system a in system b."""
    return (np.asarray(x, float), np.asarray(y, float)) if a["code"] == b["code"] else from_lonlat(b, *to_lonlat(a, x, y))


def _spin(turn):
    c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    return c, s


def onto(m, x, y):
    """World to map metres: at is where [0, 0] lies, turn how far the world's axes stand counter-clockwise on the map."""
    c, s = _spin(m["turn"])
    return m["at"][0] + c * x - s * y, m["at"][1] + s * x + c * y


def back(m, e, n):
    c, s = _spin(m["turn"])
    e, n = np.asarray(e, float) - m["at"][0], np.asarray(n, float) - m["at"][1]
    return c * e + s * n, -s * e + c * n


def fit(there, here):
    """The place and turn that lay points of the world on their points of the map best, what each is off by, and how much longer the map is.

    Nothing is stretched to fit: a survey in other units, or a mistaken point, must show."""
    p, q = np.asarray(here, float), np.asarray(there, float)
    a, b = p - p.mean(0), q - q.mean(0)
    dot, cross = (a * b).sum(), (a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]).sum()
    turn = math.atan2(cross, dot)
    c, s = math.cos(turn), math.sin(turn)
    at = q.mean(0) - np.array([c * p.mean(0)[0] - s * p.mean(0)[1], s * p.mean(0)[0] + c * p.mean(0)[1]])
    laid = np.column_stack([c * p[:, 0] - s * p[:, 1], s * p[:, 0] + c * p[:, 1]]) + at
    return {"at": at.tolist(), "turn": math.degrees(turn), "off": np.hypot(*(laid - q).T).tolist(), "stretch": math.hypot(dot, cross) / (a * a).sum()}


# ---------------------------------------------------------------- heights

def filled(z):
    """The same heights with every gap closed softly from its edges, coarse first."""
    gap = np.isnan(z)
    if not gap.any():
        return z
    have, sums = [(~gap).astype(float)], [np.where(gap, 0.0, z)]
    while have[-1].size > 1:
        w, v = (np.pad(q, [(0, q.shape[0] % 2), (0, q.shape[1] % 2)]) for q in (have[-1], sums[-1]))
        w, v = (q[::2, ::2] + q[1::2, ::2] + q[::2, 1::2] + q[1::2, 1::2] for q in (w, v))
        have.append(np.minimum(w, 1.0))
        sums.append(np.where(w > 0, v / np.maximum(w, 1e-12), 0.0) * have[-1])
    out = sums[-1]
    for w, v in zip(have[-2::-1], sums[-2::-1]):
        up = _twice(out, w.shape)
        out = v + (1 - w) * up
    z = np.where(gap, out, z)
    for _ in range(24):  # the steps of the coarse rounds go
        q = np.pad(z, 1, mode="edge")
        z = np.where(gap, (q[2:, 1:-1] + q[:-2, 1:-1] + q[1:-1, 2:] + q[1:-1, :-2]) / 4, z)
    return z


def _twice(a, shape):
    j, i = (np.clip((np.arange(n) + 0.5) / 2 - 0.5, 0, m - 1) for n, m in zip(shape, a.shape))
    j0, i0 = np.minimum(j.astype(int), max(a.shape[0] - 2, 0)), np.minimum(i.astype(int), max(a.shape[1] - 2, 0))
    j1, i1 = np.minimum(j0 + 1, a.shape[0] - 1), np.minimum(i0 + 1, a.shape[1] - 1)
    fj, fi = (j - j0)[:, None], (i - i0)[None]
    return (a[j0][:, i0] * (1 - fi) + a[j0][:, i1] * fi) * (1 - fj) + (a[j1][:, i0] * (1 - fi) + a[j1][:, i1] * fi) * fj


def _weights(t):
    return np.stack([((2 - t) * t - 1) * t, (3 * t - 5) * t * t + 2, ((4 - 3 * t) * t + 1) * t, (t - 1) * t * t], -1) / 2


def sample(z, u, v):
    """Heights at column u and row v: exact at the posts, smooth between them."""
    u, v = np.clip(u, 0, z.shape[1] - 1), np.clip(v, 0, z.shape[0] - 1)
    i, j = np.floor(u).astype(int), np.floor(v).astype(int)
    a, b = _weights(u - i), _weights(v - j)
    out = np.zeros(u.shape)
    for k in range(4):
        row = np.clip(j + k - 1, 0, z.shape[0] - 1)
        out += b[..., k] * sum(a[..., q] * z[row, np.clip(i + q - 1, 0, z.shape[1] - 1)] for q in range(4))
    return out


def cells(m, x, y):
    """Column and row of the kept heights under places of the world."""
    e, n = onto(m, np.asarray(x, float), np.asarray(y, float))
    e, n = between(system(m["works_in"]), system(m["crs"]), e / m["long"], n / m["long"])
    x0, y0, dx, dy = m["cells"]
    return (e - x0) / dx, (n - y0) / dy


def missing(gap, u, v):
    """Whether a place has no measured height: beyond the map, or beside a post without one."""
    h, w = gap.shape
    out = (u < -0.5) | (v < -0.5) | (u > w - 0.5) | (v > h - 0.5)
    if gap.any():
        i, j = np.clip(np.floor(u).astype(int), 0, w - 1), np.clip(np.floor(v).astype(int), 0, h - 1)
        for a in (0, 1):
            for b in (0, 1):
                out |= gap[np.minimum(j + b, h - 1), np.minimum(i + a, w - 1)] & (np.abs(u - i - a) < 1 - 1e-9) & (np.abs(v - j - b) < 1 - 1e-9)
    return out


KEPT = {}  # digest -> the heights of a map as a world keeps them: z without gaps, gap where it had none
FETCH = []  # how to get one back from the file that is open


def keep(grid, raw):
    """File a map's heights, a float32 grid with nan in its gaps, under their digest."""
    KEPT.pop(grid, None)
    KEPT[grid] = {"raw": raw, "gap": np.isnan(raw), "z": filled(raw.astype(float))}
    while len(KEPT) > 6:
        KEPT.pop(next(iter(KEPT)))
    return KEPT[grid]


def kept(m):
    got = KEPT.get(m["grid"])
    if got is None:
        for f in FETCH:
            raw = f(m["grid"])
            if raw is not None:
                return keep(m["grid"], raw)
        raise ValueError(f"the heights of {m['asked']['file']} are not in this file any more")
    return got


def height(m, x, y):
    """Metres above what the world calls 0, as the map has it there."""
    return sample(kept(m)["z"], *cells(m, x, y)) * m["metres"] - m["zero"]


def unmeasured(m, x, y):
    return missing(kept(m)["gap"], *cells(m, x, y))


def to_file(m, x, y):
    """Places of the world in the map's own numbers."""
    e, n = onto(m, np.asarray(x, float), np.asarray(y, float))
    return between(system(m["works_in"]), system(m["crs"]), e / m["long"], n / m["long"])


def from_file(m, e, n):
    e, n = between(system(m["crs"]), system(m["works_in"]), e, n)
    return back(m, np.asarray(e) * m["long"], np.asarray(n) * m["long"])


# ---------------------------------------------------------------- lines

def laid(m, survey):
    """A surveyed line in places of the world."""
    p = np.array(survey["line"], float)
    e, n = between(system(survey["crs"]), system(m["works_in"]), p[:, 0], p[:, 1])
    return np.column_stack(back(m, e * m["long"], n * m["long"]))


def off(p, line):
    """How far each place is from a line of straight pieces."""
    a, e = line[:-1], np.diff(line, axis=0)
    ee = np.maximum((e * e).sum(1), 1e-18)
    out = np.empty(len(p))
    for k in range(0, len(p), 256):
        d = p[k:k + 256, None] - a
        t = np.clip((d * e).sum(2) / ee, 0, 1)
        out[k:k + 256] = np.sqrt(((d - t[..., None] * e) ** 2).sum(2).min(1))
    return out


def thin(p, most):
    """The points of a line without those it does not need to stay within most of where it was."""
    keep, todo = np.zeros(len(p), bool), [(0, len(p) - 1)]
    keep[[0, -1]] = True
    while todo:
        a, b = todo.pop()
        if b - a < 2:
            continue
        d = off(p[a + 1:b], p[[a, b]])
        k = int(d.argmax())
        if d[k] > most:
            keep[a + 1 + k] = True
            todo += [(a, a + 1 + k), (a + 1 + k, b)]
    return p[keep]


def inside(p, center, half):
    """The pieces of a line that lie on a square of ground, in order."""
    out, now = [], []
    lo, hi = np.array(center) - half, np.array(center) + half
    for a, b in zip(p[:-1], p[1:]):
        d, t0, t1 = b - a, 0.0, 1.0
        for k in (0, 1):
            if abs(d[k]) < 1e-12:
                if not lo[k] <= a[k] <= hi[k]:
                    t1 = -1.0
                continue
            u, v = sorted(((lo[k] - a[k]) / d[k], (hi[k] - a[k]) / d[k]))
            t0, t1 = max(t0, u), min(t1, v)
        if t1 <= t0:
            continue
        if not now or t0 > 0:
            now = [np.clip(a + d * t0, lo, hi)]
            out.append(now)
        now.append(np.clip(a + d * t1, lo, hi))
        if t1 < 1:
            now = []
    return [np.array(q) for q in out]


def long(p):
    return float(np.hypot(*np.diff(p, axis=0).T).sum())
