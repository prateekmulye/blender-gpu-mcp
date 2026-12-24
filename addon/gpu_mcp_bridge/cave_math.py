"""Where a cave or tunnel of an editable world runs, how the ground opens for it, and the rock inside. Only numpy, no bpy.

A height field has one height at each place, so it cannot hold a cave. The ground keeps all its points; the faces across
a mouth are marked and hidden, and the rock begins at exactly the points around that hole."""

import math

import numpy as np

from . import editable_math as M
from . import river_math as R

VERSION = 1
SHELL = 0.5  # metres of ground that must lie above a roof
AROUND = 72  # points round one ring of rock
DARK = 0.6  # how far the walls of the roughest rock stand back, as a share of half the width


def cell(spec):
    return spec["size"] / (spec["resolution"] - 1)


def before(spec):
    """The same world before its caves and before roads, which may run to a cave."""
    return {**spec, "caves": [], "routes": [], "layers": [], "hold": []}


def flat(spec, c):
    """Half the width of the level floor outside a mouth. A little of the ground beside the hole must be level too."""
    return wide(c) + 0.3 + 2.6 * cell(spec)


def wide(c):
    """Half the width of a cave with the hollows in its walls."""
    return c["width"] / 2 * (1 + DARK * c["rough"])


def _sides(line):
    d = np.gradient(line, axis=0)
    d /= np.maximum(np.hypot(*d.T), 1e-9)[:, None]
    return np.column_stack([-d[:, 1], d[:, 0]])


def _mouth(spec, c, line, s):
    """How far along a line the hill is high enough to go in, and the height of the floor there. The line starts outside."""
    got = M.land(before(spec), line[:, 0], line[:, 1])
    floor = float(got["z"][0])
    reach = flat(spec, c)
    need = floor + c["height"] + DARK * c["rough"] * c["width"] / 2 + SHELL
    side = _sides(line)
    rows = [M.land(before(spec), *(line + side * k * reach).T)["z"] for k in (-1, -0.5, 0, 0.5, 1)]
    low = np.min(rows, axis=0)
    face = np.flatnonzero(low >= need)
    wet = got["shore"] < 0.3
    if wet[0]:
        return {"wet": line[0].tolist()}
    if not len(face) or s[face[0]] > s[-1] - c["width"]:
        k = int(low.argmax())
        return {"low": round(float(need - low[k]), 2), "at": line[k].tolist()}
    if wet[:face[0] + 1].any():
        return {"wet": line[int(np.flatnonzero(wet)[0])].tolist()}
    return {"s": float(s[face[0]]), "floor": floor}


def found(spec):
    """Every cave: where it runs, its mouths and its measures; or why there is no place for it."""
    if not spec.get("caves"):
        return {}
    return R._once("caves", [VERSION, M.land_key(before(spec)), spec["resolution"], spec["caves"]], lambda: {c["id"]: _one(spec, c) for c in spec["caves"]})


def _one(spec, c):
    line, s = M.curve([c["from"], *c["via"], c["to"]], max(0.25, min(c["width"] * 0.12, 1.0)))
    a = _mouth(spec, c, line, s)
    out = {"c": c, "line": line, "s": s, "mouths": []}
    if "floor" not in a:
        return {**out, "why": a}
    z = np.full(len(s), a["floor"])
    if c["through"]:
        back = _mouth(spec, c, line[::-1], s[-1] - s[::-1])
        if "floor" not in back:
            return {**out, "why": back}
        ends = (a["s"], s[-1] - back["s"])
        if ends[1] - ends[0] < c["width"]:
            return {**out, "why": {"low": 0.0, "at": line[len(line) // 2].tolist()}}
        t = np.clip((s - ends[0]) / (ends[1] - ends[0]), 0, 1)
        z = a["floor"] + (back["floor"] - a["floor"]) * t
        out["mouths"] = [(ends[0], 1), (ends[1], -1)]
        last = ends[1]
    else:
        z = a["floor"] + c["fall"] * -np.maximum(s - a["s"], 0)
        out["mouths"] = [(a["s"], 1)]
        last = float(s[-1])
    out["z"], out["ends"] = z, (a["s"], last)
    return out


def size_at(q, s):
    """Half the width and the height of the clear space at places along a cave, where 1 is left over before its end closes."""
    c = q["c"]
    s = np.asarray(s, float)
    half, high = np.full(s.shape, c["width"] / 2), np.full(s.shape, float(c["height"]))
    if not c["through"]:
        end = q["ends"][1]
        r = max(c["room"] or 0, c["width"]) / 2
        if c["room"] and c["room"] > c["width"]:
            t = np.clip((s - (end - 2 * r)) / r, 0, 1)
            half = half + (r - half) * np.sin(t * math.pi / 2)
            high = high * (1 + 0.35 * (c["room"] / c["width"] - 1) * M.smooth(0, 1, t))
        close = np.sqrt(np.clip(1 - np.clip((s - (end - r)) / r, 0, 1) ** 2, 0, 1))
        half, high = half * close, high * close
    return half, high


def lay(spec):
    """The way in: level ground from outside to the face of the rock, as wide as the cave, between steep sides."""
    ways = [q for q in found(spec).values() if q["mouths"]]
    if not ways:
        return None

    def shape(x, y, z, path):
        for q in ways:
            level = flat(spec, q["c"])
            for face, way in q["mouths"]:
                k = q["s"] <= face + 2 if way > 0 else q["s"] >= face - 2
                line, s = q["line"][k], q["s"][k]
                reach = level + 12 + q["c"]["height"]
                d, at = M.to_line(x, y, line, s, reach)
                near = np.flatnonzero((d < reach) & (at < face if way > 0 else at > face))
                if not len(near):
                    continue
                floor, out = q["z"][k][0 if way > 0 else -1], np.maximum(d[near] - level, 0)
                new = np.clip(z[near], floor - 0.6 * out, floor + 1.6 * out)
                z[near] += (new - z[near]) * (1 - M.smooth(reach - 2, reach, d[near]))
                path[near] = np.maximum(path[near], 0.8 * (1 - M.smooth(level * 0.5, level, d[near])))
        return z, path
    return shape


# ---------------------------------------------------------------- the hole in the ground

def _window(land, q, at, reach):
    """The part of the grid near a place, as its first and last row and column."""
    n = land.n
    i = np.clip([math.floor((at[0] - reach - land.x0) / land.cell), math.ceil((at[0] + reach - land.x0) / land.cell)], 0, n - 1)
    j = np.clip([math.floor((at[1] - reach - land.y0) / land.cell), math.ceil((at[1] + reach - land.y0) / land.cell)], 0, n - 1)
    return int(i[0]), int(i[1]), int(j[0]), int(j[1])


def opening(spec, q, mouth, land):
    """Which faces of the ground lie across a mouth, and the points around them in order: numbers and places.
    A face is numbered by its row and column in the grid, as the ground's mesh has them."""
    face, way = mouth
    c = q["c"]
    at = np.array([np.interp(face, q["s"], q["line"][:, k]) for k in (0, 1)])
    i0, i1, j0, j1 = _window(land, q, at, flat(spec, c) + 4 * land.cell)
    j, i = np.meshgrid(np.arange(j0, j1 + 1), np.arange(i0, i1 + 1), indexing="ij")
    t = np.linspace(-land.size / 2, land.size / 2, land.n)
    x, y = t[i] + spec["center"][0], t[j] + spec["center"][1]
    d, s = M.to_line(x.ravel(), y.ravel(), q["line"], q["s"], 1e9)
    d, s = d.reshape(x.shape), s.reshape(x.shape)
    inside = s >= face if way > 0 else s <= face
    count = inside[:-1, :-1].astype(int) + inside[1:, :-1] + inside[:-1, 1:] + inside[1:, 1:]
    middle = (d[:-1, :-1] + d[1:, :-1] + d[:-1, 1:] + d[1:, 1:]) / 4
    take = (count > 0) & (count < 4) & (middle <= wide(c) + 0.15 + 1.1 * land.cell)
    jj, ii = np.nonzero(take)
    edges = set()
    for a, b in zip((jj + j0).tolist(), (ii + i0).tolist()):
        ring = [a * land.n + b, a * land.n + b + 1, (a + 1) * land.n + b + 1, (a + 1) * land.n + b]
        for u, v in zip(ring, ring[1:] + ring[:1]):
            if (v, u) in edges:
                edges.remove((v, u))
            else:
                edges.add((u, v))
    after = dict(sorted(edges))
    faces = (jj + j0) * (land.n - 1) + ii + i0
    if not after or len(after) < len(edges):
        return faces, None, None
    loop = [next(iter(after))]
    while after[loop[-1]] != loop[0] and len(loop) <= len(after):
        loop.append(after[loop[-1]])
        if loop[-1] not in after:
            return faces, None, None
    if len(loop) != len(after):
        return faces, None, None
    loop = np.array(loop)
    row, col = loop // land.n, loop % land.n
    co = np.column_stack([t[col] + spec["center"][0], t[row] + spec["center"][1], land.z[row, col]])
    return faces, loop, co


# ---------------------------------------------------------------- the rock

def _arch(n=AROUND):
    """Points round the clear space, for half a width of 1 and a height of 1: a level floor, upright walls, a round roof."""
    a = np.linspace(0, math.pi, 200)
    outline = np.vstack([[[-1, 0]], [[1, 0]], np.column_stack([np.cos(a), 0.45 + 0.55 * np.sin(a)]), [[-1, 0]]])
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(outline, axis=0).T))]
    k = n // 4
    at = np.r_[np.linspace(0, 2, k, endpoint=False), np.linspace(2, s[-1], n - k, endpoint=False)]
    return np.column_stack([np.interp(at, s, outline[:, 0]), np.interp(at, s, outline[:, 1])])


def rough(c, seed, s, z, high, arch):
    """How far each point of the rock stands back from the clear space, never into it: hollows, and ledges where one layer
    of rock is harder than the next."""
    key = M.stream_key(seed, c["id"], "rock")
    a = np.arctan2(arch[:, 1] - 0.4, arch[:, 0])
    big, w = max(c["width"], 1.0), c["width"] / 2
    u = np.asarray(s)[:, None] / big
    level = z[:, None] + high[:, None] * arch[:, 1]
    v = np.zeros(level.shape)
    for size, share in ((1.3, 0.4), (3.7, 0.2), (9.0, 0.1), (21.0, 0.05)):
        x, y = u * size + 0.9 * size * np.cos(a), 0.9 * size * np.sin(a) + 0.37 * u * size + 11 * size
        v += share * (0.5 + 0.5 * np.clip(1.7 * M.noise(x.ravel(), y.ravel(), key).reshape(v.shape), -1, 1))
    thick = 0.11 * big
    t = level / thick + 0.8 * M.noise((u * 0.8 + 3).ravel(), np.full(u.size, 0.5), key).reshape(u.shape)
    n = np.floor(t).astype(np.int64)
    hard = lambda k: M.rand(key, k.ravel() + 4096, np.zeros(k.size, np.int64)).reshape(k.shape)
    v += 0.25 * (hard(n) + (hard(n + 1) - hard(n)) * M.smooth(0.72, 1.0, t - n))
    return v * DARK * w * c["rough"] * np.clip(arch[:, 1] / 0.08, 0, 1)


def build(spec, q, land):
    """The rock of one cave, from the rim of each hole inwards. Returns points, faces, which are floor, and the marked faces of the ground."""
    c, seed = q["c"], spec["seed"]
    a, b = q["ends"]
    arch = _arch()
    n = len(arch)
    reach = b - a
    gap = max(0.12, c["width"] * 0.045)
    lead = min(0.5 * c["width"], 0.2 * reach)  # the rim eases into the full roughness
    m = max(4, min(int(reach / gap) + 1, 1500))
    start = a + min(0.6, 0.1 * reach)
    stop = b - min(0.6, 0.1 * reach) if c["through"] else b
    s = np.linspace(start, stop, m)
    if not c["through"]:  # closer rings where the end closes
        r = min(max(c["room"] or 0, c["width"]) / 2, 0.8 * reach)
        s = np.r_[s[s < b - r], b - r + r * np.sin(np.linspace(0, math.pi / 2, max(6, int(r / gap) + 2)))]
        m = len(s)
    half, high = size_at(q, s)
    line = np.column_stack([np.interp(s, q["s"], q["line"][:, k]) for k in (0, 1)])
    side = _sides(q["line"])
    side = np.column_stack([np.interp(s, q["s"], side[:, k]) for k in (0, 1)])
    side /= np.maximum(np.hypot(*side.T), 1e-9)[:, None]
    z = np.interp(s, q["s"], q["z"])
    out = arch - [0, 0.4]
    out = out / np.linalg.norm(out, axis=1)[:, None]
    ease = (0.55 + 0.45 * M.smooth(0, lead, s - a)) * (0.55 + 0.45 * M.smooth(0, lead, b - s) if c["through"] else np.clip(half / (c["width"] / 2), 0, 1))
    push = rough(c, seed, s, z, high, arch) * ease[:, None]
    u = half[:, None] * arch[:, 0] + push * out[:, 0]
    v = high[:, None] * arch[:, 1] + push * np.maximum(out[:, 1], 0)
    rings = np.concatenate([line[:, None] - side[:, None] * u[..., None], (z[:, None] + v)[..., None]], -1)
    co, faces = [rings.reshape(-1, 3)], []
    i, k = np.meshgrid(np.arange(m - 1), np.arange(n), indexing="ij")
    w = (k + 1) % n
    quads = np.stack([i * n + k, i * n + w, (i + 1) * n + w, (i + 1) * n + k], -1).reshape(-1, 4)
    if not c["through"]:  # the last ring is one point
        co[0] = np.vstack([rings[:-1].reshape(-1, 3), rings[-1].mean(0)])
        tip = (m - 1) * n
        ends = quads[(m - 2) * n:]
        quads = quads[:(m - 2) * n]
        faces += [(p, r, tip) for p, r in ends[:, :2].tolist()]
    faces += [tuple(f) for f in quads.tolist()]
    total, marked = len(co[0]), []
    edge_of = [np.zeros(total)]
    for (face, way), first in zip(q["mouths"], (0, (m - 1) * n)):
        hole, loop, rim = opening(spec, q, (face, way), land)
        marked.append(hole)
        if rim is None:
            return None
        ring = rings[0 if way > 0 else -1]
        eye = np.array([*[np.interp(face, q["s"], q["line"][:, k]) for k in (0, 1)], np.interp(face, q["s"], q["z"]) + 0.4 * c["height"]])
        across = np.array([np.interp(face, q["s"], _sides(q["line"])[:, k]) for k in (0, 1)])
        angle = lambda p: np.arctan2(p[:, 2] - eye[2], -((p[:, :2] - eye[:2]) @ across))
        ra, la = angle(ring), angle(rim)
        turn = np.unwrap(np.r_[la, la[0]])
        if turn[-1] < turn[0]:
            rim, la = rim[::-1], la[::-1]
        first_l = int(np.abs(np.angle(np.exp(1j * (la - ra[0])))).argmin())
        rim, la = np.roll(rim, -first_l, 0), np.roll(la, -first_l)
        lu, ru = np.maximum.accumulate(np.unwrap(la)), np.maximum.accumulate(np.unwrap(ra))
        lu, ru = lu - lu[0], ru - ru[0]
        closed = np.vstack([rim, rim[:1]])
        spread = np.column_stack([np.interp(ru, np.r_[lu, 2 * math.pi], closed[:, k]) for k in range(3)])  # the rim met at the angle of each point of the ring
        steps = max(3, min(14, int(np.linalg.norm(spread - ring, axis=1).max() / (1.2 * gap))))
        ahead = np.array([across[1], -across[0], 0.0]) * way
        prev, sheet = np.arange(first, first + n), []
        for t in np.linspace(0, 1, steps + 1)[1:-1]:
            p = ring + (spread - ring) * t
            bump = M.noise((p[:, 0] * 1.1 + p[:, 1] * 1.3) / max(c["width"] * 0.16, 0.3), p[:, 2] / max(c["width"] * 0.12, 0.3), M.stream_key(seed, c["id"], "face"))
            high_up = np.clip((p[:, 2] - eye[2]) / (0.4 * c["height"]) + 0.9, 0, 1)  # the floor stays level
            p = p + ahead * (bump * 0.16 * c["width"] / 2 * c["rough"] * 16 * (t * (1 - t)) ** 2 * high_up)[:, None]
            sheet.append(p)
            edge_of.append(np.full(n, M.smooth(0.25, 1.0, t)))
            now = np.arange(total, total + n)
            total += n
            quad = [(prev[g], prev[(g + 1) % n], now[(g + 1) % n], now[g]) for g in range(n)]
            faces += [f[::-1] if way > 0 else f for f in quad]
            prev = now
        co += sheet
        co.append(rim)
        edge_of.append(np.ones(len(rim)))
        edge, L = np.arange(total, total + len(rim)), len(rim)
        total += L
        g = h = 0
        ru2, lu2 = np.r_[ru, 2 * math.pi], np.r_[lu, 2 * math.pi]
        while g < n or h < L:
            if h == L or g < n and ru2[g + 1] <= lu2[h + 1]:
                f = (prev[g % n], prev[(g + 1) % n], edge[h % L])
                g += 1
            else:
                f = (prev[g % n], edge[(h + 1) % L], edge[h % L])
                h += 1
            faces.append(f[::-1] if way > 0 else f)
    co = np.vstack(co)
    sizes = np.array([len(f) for f in faces])
    loops = np.concatenate([np.asarray(f, np.int64) for f in faces])
    return {"co": co, "loops": loops, "sizes": sizes, "rim": np.concatenate(edge_of), "marked": np.unique(np.concatenate(marked)), "at": np.array([*line[0], z[0]])}


def cover(q, land):
    """The least ground above the roof between the mouths: how much, and where."""
    a, b = q["ends"]
    k = (q["s"] > a + 0.3) & (q["s"] < b - 0.3)
    half, high = size_at(q, q["s"][k])
    line, side, best = q["line"][k], _sides(q["line"])[k], (math.inf, None)
    more = wide(q["c"]) - q["c"]["width"] / 2
    for t in np.linspace(-1, 1, 7):
        p = line + side * (t * (half + more))[:, None]
        over = land.at(land.z, p[:, 0], p[:, 1]) - q["z"][k] - high - more
        i = int(over.argmin())
        if over[i] < best[0]:
            best = (float(over[i]), p[i].tolist())
    return best


def meet(q, r):
    """The place where two caves run into each other, if they do."""
    def tube(w):
        k = (w["s"] >= w["ends"][0]) & (w["s"] <= w["ends"][1])
        return w["line"][k], w["z"][k], *(v * (1 + DARK * w["c"]["rough"]) for v in size_at(w, w["s"][k]))
    (a, az, ah, at), (b, bz, bh, bt) = tube(q), tube(r)
    for i in range(0, len(a), 256):
        gap = np.hypot(a[i:i + 256, None, 0] - b[None, :, 0], a[i:i + 256, None, 1] - b[None, :, 1]) - ah[i:i + 256, None] - bh[None]
        up = np.maximum(az[i:i + 256, None] - (bz + bt)[None], bz[None] - (az + at)[i:i + 256, None])
        bad = np.argwhere((gap < 0.3) & (up < 0.3))
        if len(bad):
            return a[i + bad[0][0]].tolist()
    return None
