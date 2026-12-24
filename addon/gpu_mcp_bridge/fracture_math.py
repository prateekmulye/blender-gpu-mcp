"""Geometry and ballistics for the destruct toolset. No Blender scene access.

Cells are lists of (tag, [vertex, ...]) convex polygons with outward winding.
Vertices are plain float tuples and an edge is always cut from its smaller end,
so the faces of one cell share bit-identical corners: every cell is watertight
by construction.
"""

import math

import numpy as np


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def box_cell(lo, hi, tag=-1):
    c = [(x, y, z) for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
    return [(tag, [c[i] for i in f]) for f in ((0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3))]


def clip(cell, n, d, tag, eps):
    """The part of a convex cell where n.x <= d. Returns the same list when nothing is cut."""
    side = {}
    for _t, poly in cell:
        for v in poly:
            if v not in side:
                side[v] = _dot(n, v) - d
    if max(side.values()) <= eps:
        return cell
    out, rim = [], {}
    for t, poly in cell:
        kept = []
        for i, a in enumerate(poly):
            b = poly[(i + 1) % len(poly)]
            sa, sb = side[a], side[b]
            if sa <= eps:
                kept.append(a)
                if sa >= -eps:
                    rim[a] = True
            if (sa > eps and sb < -eps) or (sa < -eps and sb > eps):
                p, q, sp, sq = (a, b, sa, sb) if a < b else (b, a, sb, sa)
                k = sp / (sp - sq)
                v = (p[0] + (q[0] - p[0]) * k, p[1] + (q[1] - p[1]) * k, p[2] + (q[2] - p[2]) * k)
                kept.append(v)
                rim[v] = True
        if len(kept) >= 3 and not all(abs(side.get(v, 0.0)) <= eps for v in kept):
            out.append((t, kept))
    rim = list(rim)
    if len(out) < 3 or len(rim) < 3:
        return []
    m = tuple(sum(v[i] for v in rim) / len(rim) for i in range(3))
    u = _cross(n, (1.0, 0.0, 0.0) if abs(n[0]) < 0.7 else (0.0, 1.0, 0.0))
    w = _cross(n, u)
    rim.sort(key=lambda v: math.atan2(_dot(_sub(v, m), w), _dot(_sub(v, m), u)))
    out.append((tag, rim))
    return out


def voronoi(seeds, lo, hi):
    """One convex cell per seed inside the box. Tags name the neighbouring seed."""
    seeds = np.asarray(seeds, dtype=float)
    eps = 1e-9 * max(1.0, float(np.max(np.abs(np.concatenate([lo, hi])))))
    pts = [tuple(map(float, s)) for s in seeds]
    cells = []
    for i, s in enumerate(pts):
        dist = np.linalg.norm(seeds - seeds[i], axis=1)
        order = np.argsort(dist)
        cell = box_cell(lo, hi)
        reach = max(math.dist(s, v) for _t, p in cell for v in p)
        for j in order:
            dj = float(dist[j])
            if j == i or dj < 1e-12:
                continue
            if dj > 2 * reach:
                break
            q = pts[j]
            n = tuple((q[k] - s[k]) / dj for k in range(3))
            new = clip(cell, n, _dot(n, tuple((q[k] + s[k]) / 2 for k in range(3))), int(j), eps)
            if new is not cell:
                cell = new
                if not cell:
                    break
                reach = max(math.dist(s, v) for _t, p in cell for v in p)
        cells.append(cell)
    return cells


def bricks(lo, hi, along, length, height):
    """Running bond. Every face is split at half a brick, so rows above and
    below share the same corners and the joints can be roughened."""
    depth = 1 - along
    half = length / 2
    cols = int(math.ceil((hi[along] - lo[along]) / half - 1e-6))
    rows = int(math.ceil((hi[2] - lo[2]) / height - 1e-6))
    pad = max(hi[k] - lo[k] for k in range(3)) * 0.1 + 0.01

    def x(i):  # the outer cells reach past the wall
        return lo[along] + i * half + (-pad if i <= 0 else pad if i >= cols else 0)

    def z(r):
        return lo[2] + r * height + (-pad if r <= 0 else pad if r >= rows else 0)

    cells = []
    for r in range(rows):
        for c in range(-(r % 2), cols, 2):
            a, b = max(c, 0), min(c + 2, cols)
            cell = []
            for i in range(a, b):
                p, q = [0.0] * 3, [0.0] * 3
                p[along], q[along] = x(i), x(i + 1)
                p[depth], q[depth] = lo[depth] - pad, hi[depth] + pad
                p[2], q[2] = z(r), z(r + 1)
                faces = box_cell(p, q)
                ends = (0, 1) if along == 0 else (2, 3)
                drop = {ends[0]} if i > a else set()
                if i < b - 1:
                    drop.add(ends[1])
                cell += [f for k, f in enumerate(faces) if k not in drop]
            cells.append(cell)
    return cells


def tessellate(cell, levels, warp=None):
    """(vertices, triangles, tags) of a cell. Each polygon becomes a fan around its
    middle, halved `levels` times: two cells sharing a face split it the same way,
    so a continuous warp keeps them touching everywhere."""
    index, verts, tris, tags = {}, [], [], []

    def vid(v):
        k = index.get(v)
        if k is None:
            k = index[v] = len(verts)
            verts.append(v)
        return k

    def mid(a, b):
        return ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, (a[2] + b[2]) / 2)

    for tag, poly in cell:
        m = tuple(sum(v[i] for v in poly) / len(poly) for i in range(3))
        fan = [(m, poly[i], poly[(i + 1) % len(poly)]) for i in range(len(poly))]
        for _ in range(levels):
            nxt = []
            for a, b, c in fan:
                ab, bc, ca = mid(a, b), mid(b, c), mid(c, a)
                nxt += [(a, ab, ca), (ab, b, bc), (ca, bc, c), (ab, bc, ca)]
            fan = nxt
        for t in fan:
            tris.append(tuple(vid(v) for v in t))
            tags.append(tag)
    if warp is not None:
        verts = [warp(v) for v in verts]
    return verts, tris, tags


def polygons(cell):
    """(vertices, polygons, tags) of a cell without extra points."""
    index, verts, polys, tags = {}, [], [], []
    for tag, poly in cell:
        row = []
        for v in poly:
            if v not in index:
                index[v] = len(verts)
                verts.append(v)
            row.append(index[v])
        polys.append(row)
        tags.append(tag)
    return verts, polys, tags


# ------------------------------------------------------------- where to break

def spread(pool, n, rng, tries=10):
    """n points from the pool, kept apart (best of a few candidates each time)."""
    pool = np.asarray(pool)
    out = np.empty((n, 3))
    out[0] = pool[rng.integers(len(pool))]
    near = np.linalg.norm(pool - out[0], axis=1)
    for i in range(1, n):
        c = rng.integers(len(pool), size=tries)
        k = c[np.argmax(near[c])]
        out[i] = pool[k]
        near = np.minimum(near, np.linalg.norm(pool - pool[k], axis=1))
    return out


def toward(pool, n, hits, focus, rng):
    """n points crowding around the hits: weight falls with the cube of distance."""
    pool = np.asarray(pool)
    d = np.min([np.linalg.norm(pool - np.asarray(h), axis=1) for h in hits], axis=0)
    w = 1.0 / (1.0 + (d / focus) ** 3)
    return pool[rng.choice(len(pool), size=min(n, len(pool)), replace=False, p=w / w.sum())]


def spokes(n, hit, axis, radius, rng):
    """Points on rings around the hit, in the plane across `axis`: radial and ring cracks."""
    rings = max(2, int(round(math.sqrt(n / 2.6))))
    per = max(5, int(round(n / rings)))
    u, v = [k for k in range(3) if k != axis]
    turn = rng.uniform(0, 2 * math.pi, per) * 0.25 / per + np.arange(per) * 2 * math.pi / per + rng.normal(0, 0.12 * 2 * math.pi / per, per)
    out = []
    for r in range(rings):
        rad = radius * ((r + 0.6) / rings) ** 1.7
        for a in turn:
            p = [0.0, 0.0, 0.0]
            k = rad * (1 + rng.uniform(-0.12, 0.12))
            a = a + rng.normal(0, 0.05 * 2 * math.pi / per)
            p[axis], p[u], p[v] = hit[axis], hit[u] + k * math.cos(a), hit[v] + k * math.sin(a)
            out.append(p)
    return np.array(out)


# ------------------------------------------------------------- measuring

def solid(co, tris):
    """Volume and centre of mass of a closed triangle mesh."""
    co = np.asarray(co, dtype=float)
    o = co.mean(axis=0)
    a, b, c = (co[tris[:, k]] - o for k in range(3))
    v = np.einsum("ij,ij->i", a, np.cross(b, c)) / 6
    vol = float(v.sum())
    com = o + (v[:, None] * (a + b + c) / 4).sum(axis=0) / vol if abs(vol) > 1e-18 else o
    return vol, com


def samples(co, tris, step, cap=400):
    """Points spread over triangles: (points, normals, area each stands for)."""
    a, b, c = (co[tris[:, k]] for k in range(3))
    n = np.cross(b - a, c - a)
    dbl = np.linalg.norm(n, axis=1)
    ok = dbl > 1e-16
    a, b, c, n, dbl = a[ok], b[ok], c[ok], n[ok] / dbl[ok, None], dbl[ok]
    k = np.clip(np.ceil(np.sqrt(dbl / 2) / step), 1, max(1, int(math.sqrt(cap)))).astype(int)
    P, N, A = [], [], []
    for m in np.unique(k):
        s = k == m
        uv = [((i + 1 / 3) / m, (j + 1 / 3) / m) for i in range(m) for j in range(m - i)]
        uv += [((i + 2 / 3) / m, (j + 2 / 3) / m) for i in range(m - 1) for j in range(m - 1 - i)]
        for x, y in uv:
            P.append(a[s] + (b[s] - a[s]) * x + (c[s] - a[s]) * y)
            N.append(n[s])
            A.append(dbl[s] / 2 / len(uv))
    if not P:
        return np.empty((0, 3)), np.empty((0, 3)), np.empty(0)
    return np.concatenate(P), np.concatenate(N), np.concatenate(A)


# ------------------------------------------------------------- flying chips

def throw(p, v, g, cast, step, life, bounce, grip, legs):
    """Free flight with bounces. Returns up to `legs` flights [(t, p, v)] and
    the resting (t, p), or None when it never comes to rest in `life` seconds.
    cast(origin, direction, length) -> (point, normal) or None."""
    out, t0, t = [(0.0, p.copy(), v.copy())], 0.0, 0.0
    pos = p.copy()
    while t < life:
        nt = t + step
        q = p + v * (nt - t0) + g * (0.5 * (nt - t0) ** 2)
        d = q - pos
        ln = float(np.linalg.norm(d))
        hit = cast(pos, d / ln, ln) if ln > 1e-9 else None
        if hit is None:
            pos, t = q, nt
            continue
        point, n = hit
        th = t + step * min(1.0, float(np.linalg.norm(point - pos)) / ln)
        vh = v + g * (th - t0)
        vn = float(vh @ n)
        if vn > 0:
            n, vn = -n, -vn
        p = point + n * 1e-4
        v = (vh - n * vn) * grip - n * vn * bounce
        if len(out) >= legs or (-vn * bounce < 0.35 and n[2] > 0.5):
            return out, (th, p)
        out.append((th, p.copy(), v.copy()))
        t0 = t = th
        pos = p.copy()
    return out, None
