"""Meshes for the parts of an editable world, as plain arrays: water, timber
bridges, flowers, reeds and trees grown by space colonisation.

No Blender calls. A part that only changes size keeps its number and order of
vertices, so paint and vertex groups an artist added still fit."""

import math

import numpy as np

from . import editable_math as M
from . import water_looks as L


class Soup:
    """Collects vertices and faces of one mesh, with a material slot and a plain colour for each face."""

    def __init__(self, mats):
        self.mats, self.co, self.loops, self.sizes, self.slot, self.tint, self.n = mats, [], [], [], [], [], 0

    def add(self, co, faces, slot=0, tint=(1, 1, 1)):
        """faces: an array with one row of corners per face."""
        co, faces = np.asarray(co, float), np.asarray(faces, dtype=np.int64)
        self.co.append(co)
        self.loops.append((faces + self.n).ravel())
        self.sizes.append(np.full(len(faces), faces.shape[1]))
        self.slot.append(np.full(len(faces), slot))
        self.tint.append(np.broadcast_to(np.asarray(tint, float), (len(faces), 3)))
        self.n += len(co)

    def box(self, centre, x, y, z, **k):
        """A box from its centre and three half-axes."""
        c, x, y, z = (np.asarray(v, float) for v in (centre, x, y, z))
        co = [c + a * x + b * y + d * z for d in (-1, 1) for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        f = [(3, 2, 1, 0), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
        self.add(co, f if np.dot(np.cross(x, y), z) > 0 else [q[::-1] for q in f], **k)

    def tube(self, pts, radii, sides=6, cap=True, **k):
        pts = np.asarray(pts, float)
        d = np.gradient(pts, axis=0)
        d /= np.maximum(np.linalg.norm(d, axis=1), 1e-9)[:, None]
        a = np.cross(d, [0.31, 0.95, 0.02])
        a /= np.maximum(np.linalg.norm(a, axis=1), 1e-9)[:, None]
        b = np.cross(d, a)
        w = np.arange(sides) * math.tau / sides
        r = np.asarray(radii, float)[:, None, None]
        co = (pts[:, None] + (a[:, None] * np.cos(w)[None, :, None] + b[:, None] * np.sin(w)[None, :, None]) * r).reshape(-1, 3)
        i, s = np.meshgrid(np.arange(len(pts) - 1), np.arange(sides), indexing="ij")
        q = (s + 1) % sides
        self.add(co, np.stack([i * sides + s, i * sides + q, (i + 1) * sides + q, (i + 1) * sides + s], -1).reshape(-1, 4), **k)
        if cap:
            e = (len(pts) - 1) * sides
            self.add(co[[*range(sides)][::-1] + [*range(e, e + sides)]], [range(sides), range(sides, 2 * sides)], **k)

    def done(self, smooth=False, at=(0, 0, 0)):
        return {"co": np.vstack(self.co).astype(np.float32), "loops": np.concatenate(self.loops).astype(np.int32), "sizes": np.concatenate(self.sizes).astype(np.int32),
                "slot": np.concatenate(self.slot).astype(np.int32), "tint": np.vstack(self.tint).astype(np.float32), "mats": self.mats, "smooth": smooth,
                "at": [float(v) for v in at]}


# ---------------------------------------------------------------- water

def water(w, seen=None, spec=None, flow=()):
    """The surface of a stream or pond, reaching a little under its banks. Point attribute depth: 0 at the edge.
    seen says which places along a stream show it, where a lake or a dam hides part of it. spec and flow: for water you can look into."""
    s = Soup(["water"])
    if spec is not None and L.of(spec):
        if w["kind"] == "pond":
            return L.pond(w, spec, s)
        return L.stream(w, spec, s, seen, [q for q in flow if q["kind"] in ("pond", "stream") and (q["id"] == w.get("into") or q.get("on") == w["id"])])
    if w["kind"] == "pond":
        rings = np.array([0, 0.35, 0.6, 0.8, 0.92, 1.0, 1.06])
        a = np.arange(96) * math.tau / 96
        edge = w["radius"] * (1 + w["ragged"] * 0.6 * M.noise(np.cos(a) * 1.7 + 40, np.sin(a) * 1.7 + 40, w["key"]))
        x, y = np.outer(rings[1:], np.cos(a) * edge), np.outer(rings[1:], np.sin(a) * edge)
        co = np.vstack([[[0, 0, 0]], np.stack([x, y, 0 * x], -1).reshape(-1, 3)])
        n = len(a)
        s.add(co, [(0, 1 + i, 1 + (i + 1) % n) for i in range(n)])
        r, i = np.meshgrid(np.arange(len(rings) - 2), np.arange(n), indexing="ij")
        q = (i + 1) % n
        s.loops.append((1 + np.stack([r * n + i, (r + 1) * n + i, (r + 1) * n + q, r * n + q], -1)).ravel())
        s.sizes.append(np.full(r.size, 4))
        s.slot.append(np.zeros(r.size, int))
        s.tint.append(np.ones((r.size, 3)))
        out = s.done(True, (*w["at"], w["level"][0]))
        out["depth"] = np.concatenate([[1], np.repeat(np.clip((1 - rings[1:]) / 0.8, 0, 1), n)]).astype(np.float32) * w["depth"]
        out["run"] = np.zeros(len(co), dtype=np.float32)
        return out
    line, at = w["line"], w["s"]
    d = np.gradient(line, axis=0)
    d /= np.maximum(np.hypot(*d.T), 1e-9)[:, None]
    side = np.stack([-d[:, 1], d[:, 0]], -1)
    half = w.get("halves", w["half"]) * (1 + w["ragged"] * M.noise(at / max(w["half"] * 4, 1), np.full(len(at), 0.5), w["key"]))
    over = np.array([-1.0, -0.75, -0.4, 0, 0.4, 0.75, 1.0])
    reach = half + min(0.3, w["bank"] * 0.25)
    xy = line[:, None] + side[:, None] * (over[None] * reach[:, None])[..., None]
    co = np.concatenate([xy, np.repeat(w["level"][:, None, None], len(over), 1)], -1).reshape(-1, 3)
    m = len(over)
    pieces = np.arange(len(line) - 1)
    if seen is not None:
        pieces = pieces[seen[:-1] | seen[1:]]
    r, i = np.meshgrid(pieces, np.arange(m - 1), indexing="ij")
    s.add(co, np.stack([(r + 1) * m + i, r * m + i, r * m + i + 1, (r + 1) * m + i + 1], -1).reshape(-1, 4))
    out = s.done(True)
    out["depth"] = np.tile(np.clip(1.05 - np.abs(over), 0, 1), len(line)).astype(np.float32) * w["depth"]
    out["run"] = np.repeat(at, m).astype(np.float32)
    return out


# ---------------------------------------------------------------- timber bridge

def deck_height(b, ends, zs, t):
    """Top of the deck at a share t of its length."""
    length = math.dist(*ends)
    rise = length * 0.1 if b["rise"] is None else b["rise"]
    return zs[0] + (zs[1] - zs[0]) * t + 0.08 + rise * 4 * t * (1 - t)


def bridge(b, ends, zs, seed):
    """An arched bridge between two places on the ground. Returns its parts by name."""
    ends = np.asarray(ends, float)
    length = math.dist(*ends)
    e = np.append((ends[1] - ends[0]) / length, 0)
    side, up = np.array([-e[1], e[0], 0]), np.array([0, 0, 1.0])
    at = np.array([*ends[0], zs[0]])
    half = b["width"] / 2

    def on(t, lift=0.0, off=0.0):
        t = np.asarray(t, float)
        return e * (t * length)[..., None] + side * off + up * (deck_height(b, ends, zs, t) - zs[0] + lift)[..., None]

    def along(t):
        v = on(np.array([t - 0.01, t + 0.01]))
        v = v[1] - v[0]
        return v / np.linalg.norm(v)
    key = M.stream_key(seed, "wood", b["id"])
    n = max(6, int(round(length / 0.21)))
    parts = {}
    deck = Soup(["wood"])
    for i in range(n):
        t, r = (i + 0.5) / n, M.rand(key, i, np.arange(4))
        d = along(t)
        nor = np.cross(d, side)
        nor *= math.copysign(1, nor[2])
        shade = 0.72 + 0.5 * r[0]
        deck.box(on(t) - nor * (0.03 - 0.007 * r[1]), d * (length / n / 2 - 0.007), side * (half + 0.03 * (r[2] - 0.5) * half), nor * 0.03, tint=np.array([0.2, 0.108, 0.058]) * shade)
    parts["deck"] = deck.done(at=at)
    frame = Soup(["wood"])
    ts = np.linspace(0, 1, 19)
    dark = np.array([0.105, 0.055, 0.032])
    for off in (-half * 0.82, half * 0.82):
        line = on(ts, -0.17, off)
        for p, q in zip(line[:-1], line[1:]):
            v = (q - p) / 2
            u = v / np.linalg.norm(v)
            frame.box((p + q) / 2, v * 1.03, side * 0.06, np.cross(side, u) * -0.11, tint=dark)
        for t in (0.0, 1.0):
            foot = on(np.array(t), 0, off)
            frame.box(foot + up * -0.42 + e * (0.09 if t == 0 else -0.09), e * 0.1, side * 0.1, up * 0.42, tint=dark * 0.9)
    parts["frame"] = frame.done(at=at)
    if b["rails"]:
        posts = max(3, int(round(length / 1.35))) + 1
        for name, sgn in (("rail_left", 1), ("rail_right", -1)):
            s = Soup(["wood"])
            off = sgn * (half - 0.05)
            red = np.array([0.22, 0.09, 0.05])
            for i in range(posts):
                t = 0.02 + 0.96 * i / (posts - 1)
                foot = on(np.array(t), 0, off)
                tall = 0.98 if i in (0, posts - 1) else 0.86
                s.box(foot + up * (tall / 2 - 0.12), e * 0.05, side * 0.05, up * (tall / 2 + 0.12), tint=red)
                s.box(foot + up * (tall + 0.03), e * 0.068, side * 0.068, up * 0.022, tint=red * 0.7)
            for lift, r in ((0.8, 0.042), (0.42, 0.026)):
                s.tube(on(np.linspace(0.0, 1.0, 25), lift, off), np.full(25, r), 8, tint=red * 1.1)
            parts[name] = s.done(at=at)
    return parts


# ---------------------------------------------------------------- plants

LEAF = {  # share of green kept, colours
    "spring": (0.10, 0.19, 0.035), "summer": (0.055, 0.125, 0.022), "autumn": (0.42, 0.13, 0.025), "winter": (0.17, 0.13, 0.085)}
PETALS = [(0.86, 0.42, 0.50), (0.92, 0.80, 0.52), (0.55, 0.36, 0.74), (0.93, 0.90, 0.86)]


def flower(size, seed, season):
    """A tuft of thin stems with five-petal heads."""
    s = Soup(["petal", "leaf"])
    rng = M.rand(M.stream_key("flower", seed), np.arange(400))
    g = np.array(LEAF[season]) * 0.8
    petal = np.array(PETALS[seed % len(PETALS)])
    k = 0
    if season == "winter":
        petal, g = np.array((0.30, 0.22, 0.14)), np.array((0.24, 0.19, 0.12))
    for i in range(7):
        a, r, h, b, l = rng[k:k + 5]
        k += 5
        root = np.array([math.cos(a * math.tau), math.sin(a * math.tau), 0]) * size * 0.32 * math.sqrt(r)
        lean = np.array([math.cos(b * math.tau), math.sin(b * math.tau), 0]) * size * 0.25 * l
        top = root + lean + [0, 0, size * (0.6 + 0.4 * h)]
        w = np.array([0.008, 0, 0]) * size * 1.6
        mid = root + lean * 0.35 + [0, 0, top[2] * 0.55]
        s.add([root - w, root + w, mid + w, mid - w, top], [(0, 1, 2, 3)], slot=1, tint=g)
        s.add([mid - w, mid + w, top], [(0, 1, 2)], slot=1, tint=g)
        for j in range(5):
            q = j * math.tau / 5 + a
            u, v = np.array([math.cos(q), math.sin(q), 0.35]), np.array([-math.sin(q), math.cos(q), 0])
            p = size * (0.12 if season != "winter" else 0.05)
            s.add([top, top + u * p * 0.6 + v * p * 0.42, top + u * p, top + u * p * 0.6 - v * p * 0.42], [(0, 1, 2, 3)][:1], tint=petal * (0.85 + 0.3 * h))
        s.add([top + np.array([math.cos(q), math.sin(q), 0]) * size * 0.022 + [0, 0, size * 0.012] for q in np.arange(5) * math.tau / 5], [range(5)], tint=(0.8, 0.5, 0.06))
    for i in range(6):
        a, r, b, l = rng[k:k + 4]
        k += 4
        d = np.array([math.cos(b * math.tau), math.sin(b * math.tau), 0])
        root = np.array([math.cos(a * math.tau), math.sin(a * math.tau), 0]) * size * 0.25 * r
        v = np.array([-d[1], d[0], 0]) * size * 0.045
        s.add([root, root + d * size * 0.2 + v + [0, 0, size * 0.18], root + d * size * 0.45 + [0, 0, size * 0.22 * (0.4 + l)], root + d * size * 0.2 - v + [0, 0, size * 0.18]], [(0, 1, 2, 3)], slot=1, tint=g)
    return s.done()


def reed(size, seed, season):
    s = Soup(["leaf", "bark"])
    r = M.rand(M.stream_key("reed", seed), np.arange(30)[:, None], np.arange(6)[None])
    g = np.array((0.13, 0.16, 0.05) if season in ("spring", "summer") else (0.30, 0.21, 0.10))
    for i in range(26):
        a, d, h, b, l, c = r[i]
        root = np.array([math.cos(a * math.tau), math.sin(a * math.tau), 0]) * size * 0.16 * math.sqrt(d)
        lean = np.array([math.cos(b * math.tau), math.sin(b * math.tau), 0]) * size * (0.08 + 0.3 * l * l)
        tall = size * (0.55 + 0.45 * h)
        w = np.array([-math.sin(b * math.tau), math.cos(b * math.tau), 0]) * size * 0.009
        rows = [root + lean * t ** 2.2 + [0, 0, tall * t * (1 - 0.12 * l * t)] for t in (0, 0.4, 0.75, 1)]
        co = [p + q for p, k in zip(rows, (1, 1, 0.7, 0.05)) for q in (-w * k, w * k)]
        s.add(co, [(0, 1, 3, 2), (2, 3, 5, 4), (4, 5, 7, 6)], tint=g * (0.7 + 0.6 * c))
        if i < 4:
            s.tube([rows[0], rows[1] * 0.5 + rows[0] * 0.5, rows[2] + [0, 0, tall * 0.1]], [size * 0.005] * 3, 5, slot=0, tint=g)
            p = rows[2] + [0, 0, tall * 0.1]
            s.tube([p, p + [0, 0, size * 0.02], p + [0, 0, size * 0.12], p + [0, 0, size * 0.14]], [size * 0.004, size * 0.016, size * 0.016, size * 0.004], 7, slot=1, tint=(0.11, 0.05, 0.025))
    return s.done()


def skeleton(size, seed, attractors=900, limit=2600):
    """Branches grown toward points in a crown (space colonisation, Runions et al. 2007).

    Returns nodes, each node's parent and each node's radius. Always one connected tree."""
    key = M.stream_key("tree", seed)
    u = M.rand(key, np.arange(attractors)[:, None], np.arange(5)[None])
    a, r = u[:, 0] * math.tau, u[:, 1] ** (1 / 2.4)
    z = u[:, 2] * 2 - 1
    flat = np.sqrt(1 - z * z)
    lobe = 1 + 0.22 * np.cos(a * 3 + u[0, 3] * math.tau) + 0.12 * np.cos(a * 5 + u[1, 3] * math.tau)
    crown = np.stack([np.cos(a) * flat * r * lobe * 0.52, np.sin(a) * flat * r * lobe * 0.52, 0.66 + z * r * 0.32], -1) * size
    crown += np.array([u[2, 3] - 0.5, u[3, 3] - 0.5, 0]) * size * 0.25
    crown = crown[crown[:, 2] > size * 0.36]
    step, reach, kill = size * 0.024, size * 0.26, size * 0.045
    bend = np.array([u[4, 3] - 0.5, u[5, 3] - 0.5, 0]) * 0.5
    nodes, parent = [np.zeros(3)], [-1]
    while nodes[-1][2] < size * 0.30:  # trunk
        t = nodes[-1][2] / (size * 0.30)
        d = np.array([0, 0, 1.0]) + bend * math.sin(t * math.pi) + 0.35 * bend[[1, 0, 2]] * math.cos(t * 5)
        nodes.append(nodes[-1] + d / np.linalg.norm(d) * step)
        parent.append(len(nodes) - 2)
    P = np.array(nodes)
    left = np.ones(len(crown), bool)
    dist, who = np.full(len(crown), np.inf), np.zeros(len(crown), int)
    start = 0
    for _ in range(200):
        new = P[start:]
        if len(new):
            d = np.linalg.norm(crown[:, None] - new[None], axis=2)
            m = d.argmin(1)
            dm = d[np.arange(len(crown)), m]
            better = dm < dist - 1e-12
            dist[better], who[better] = dm[better], m[better] + start
        left &= dist > kill
        pull = left & (dist < reach)
        if not pull.any() or len(P) >= limit:
            break
        start = len(P)
        v = crown[pull] - P[who[pull]]
        v /= np.maximum(np.linalg.norm(v, axis=1), 1e-9)[:, None]
        total = np.zeros((len(P), 3))
        np.add.at(total, who[pull], v)
        src = np.unique(who[pull])
        g = total[src] / np.maximum(np.linalg.norm(total[src], axis=1), 1e-9)[:, None] + [0, 0, 0.08]
        g /= np.linalg.norm(g, axis=1)[:, None]
        q = P[src] + g * step
        # Two pulls can cancel out and grow the same node again: drop repeats.
        d = np.linalg.norm(q[:, None] - P[None, max(0, len(P) - 600):], axis=2).min(1)
        ok = d > step * 0.35
        if not ok.any():
            break
        P = np.vstack([P, q[ok]])
        parent += src[ok].tolist()
    parent = np.array(parent)
    tips = np.ones(len(P), bool)
    tips[parent[1:]] = False
    area = np.where(tips, 1.0, 0.0)
    for i in range(len(P) - 1, 0, -1):
        area[parent[i]] += area[i]
    radius = size * 0.0019 * area ** 0.5  # pipes that join: the trunk carries every twig
    flare = np.clip(1 - P[:, 2] / (size * 0.09), 0, 1)
    return P, parent, radius * (1 + 0.55 * flare ** 2) * (parent != -2), tips


def tree(size, seed, season, bloom=1.0):
    """A flowering tree. Its branches do not depend on bloom, and more bloom only adds flowers."""
    P, parent, radius, tips = skeleton(size, seed)
    s = Soup(["bark", "petal", "leaf"])
    kids = [[] for _ in P]
    for i, p in enumerate(parent.tolist()):
        if p >= 0:
            kids[p].append(i)
    heads = [(0, None)]
    while heads:
        i, came = heads.pop()
        run = [i]
        while kids[run[-1]]:
            nxt = sorted(kids[run[-1]], key=lambda k: -radius[k])
            heads += [(k, run[-1]) for k in nxt[1:]]
            run.append(nxt[0])
        line = [came, *run] if came is not None else run
        if len(line) < 2:
            continue
        r = radius[line].copy()
        if came is not None:
            r[0] = r[1] * 1.15
        r[-1] *= 0.5
        thick = r[0] / size
        s.tube(P[line], r, 14 if thick > 0.012 else 7 if thick > 0.005 else 4, tint=(0.085, 0.056, 0.045))
    order = np.flatnonzero(radius < size * 0.0085)
    most = 9000
    n = int(min(most * bloom, 20000)) if season == "spring" else 0
    key = M.stream_key("bloom", seed)

    def scatter(n, key, spread):
        r = M.rand(key, np.arange(n)[:, None], np.arange(8)[None])
        on = order[(r[:, 0] * len(order)).astype(int)]
        base = P[on] + (P[np.maximum(parent[on], 0)] - P[on]) * r[:, 1:2]
        a, z = r[:, 2] * math.tau, r[:, 3] * 2 - 1
        out = np.stack([np.cos(a) * np.sqrt(1 - z * z), np.sin(a) * np.sqrt(1 - z * z), z], -1)
        return base + out * spread * r[:, 4:5] ** 0.5, out, r
    if n:
        c, out, r = scatter(n, key, size * 0.032)
        u = np.cross(out, [0.3, 0.2, 0.93])
        u /= np.maximum(np.linalg.norm(u, axis=1), 1e-9)[:, None]
        v = np.cross(out, u)
        p = size * 0.0105 * (0.75 + 0.5 * r[:, 5:6])
        rows, shade = [], []
        pink = np.array([0.93, 0.55, 0.64]) + (np.array([0.96, 0.88, 0.86]) - [0.93, 0.55, 0.64]) * r[:, 6:7] ** 1.5
        for j in range(5):
            q = j * math.tau / 5 + r[:, 7:8] * math.tau
            d, e = u * np.cos(q) + v * np.sin(q), v * np.cos(q) - u * np.sin(q)
            rows.append(np.stack([c, c + (d * 0.62 + e * 0.42 + out * 0.2) * p, c + (d + out * 0.32) * p, c + (d * 0.62 - e * 0.42 + out * 0.2) * p], 1))
            shade.append(pink * (0.94 + 0.03 * j))
        co = np.stack(rows, 1).reshape(-1, 3)
        s.add(co, np.arange(len(co)).reshape(-1, 4), slot=1, tint=np.stack(shade, 1).reshape(-1, 3))
    green = {"spring": 1100, "summer": 9000, "autumn": 6000, "winter": 0}[season]
    if green:
        c, out, r = scatter(green, key + 7, size * 0.02)
        side = np.cross(out, [0.2, 0.4, 0.9])
        side /= np.maximum(np.linalg.norm(side, axis=1), 1e-9)[:, None]
        p = size * (0.013 if season != "spring" else 0.008) * (0.7 + 0.6 * r[:, 5:6])
        co = np.stack([c, c + (out * 0.5 + side * 0.32) * p, c + out * p - [0, 0, 1] * p * 0.3, c + (out * 0.5 - side * 0.32) * p], 1).reshape(-1, 3)
        s.add(co, np.arange(len(co)).reshape(-1, 4), slot=2, tint=np.array(LEAF[season]) * (0.6 + 0.8 * r[:, 6:7]))
    return s.done()
