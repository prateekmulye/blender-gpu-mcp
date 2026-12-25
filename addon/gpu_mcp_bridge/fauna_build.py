"""The bodies of the animals of an editable world, as plain arrays. They face -Y. A point has a second place, `folded`:
where it is on a bird that stands. `limb` says what moves it: how far out on a wing or fin it is (0 to 1), how much it
belongs to the head, and how much to a leg."""

import math

import numpy as np

VERSION = 1
HIP = 0.2  # height of the middle of a standing bird's body, for its wingspan


class _Body:
    def __init__(self):
        self.co, self.to, self.limb, self.tint, self.faces, self.n = [], [], [], [], [], 0

    def add(self, co, faces, tint, limb=(0, 0, 0), to=None):
        co = np.asarray(co, float)
        self.co.append(co)
        self.to.append(co if to is None else np.asarray(to, float))
        self.limb.append(np.broadcast_to(np.asarray(limb, float), (len(co), 3)))
        self.tint.append(np.broadcast_to(np.asarray(tint, float), (len(co), 3)))
        self.faces += [[i + self.n for i in f] for f in faces]
        self.n += len(co)

    def done(self, role):
        co, to = np.vstack(self.co), np.vstack(self.to)
        return {"co": co.astype(np.float32), "loops": np.array([i for f in self.faces for i in f], np.int32), "sizes": np.array([len(f) for f in self.faces], np.int32),
                "slot": np.zeros(len(self.faces), np.int32), "tint": np.vstack(self.tint).astype(np.float32), "by": "vertex", "folded": to.astype(np.float32), "limb": np.vstack(self.limb).astype(np.float32),
                "mats": [role], "smooth": True, "at": [0.0, 0.0, 0.0]}


def _tube(rings):
    """Faces between closed rings of the same count, given from front (-Y) to back, with both ends closed. rings: [n, m, 3], counterclockwise seen from the front."""
    n, m = rings.shape[:2]
    f = [[(i * m + (j + 1) % m), i * m + j, (i + 1) * m + j, (i + 1) * m + (j + 1) % m] for i in range(n - 1) for j in range(m)]
    f.append(list(range(m)))
    f.append(list(range((n - 1) * m, n * m))[::-1])
    return f


def _rings(y, wide, high, mid, m=12, keel=0.0):
    a = np.arange(m) / m * math.tau
    x = np.cos(a)[None] * wide[:, None]
    z = np.sin(a)[None] * high[:, None] + mid[:, None]
    z = np.where(np.sin(a)[None] < 0, (z - mid[:, None]) * (1 + keel) + mid[:, None], z)
    return np.stack([x, np.repeat(y[:, None], m, 1), z], -1)


def _sheet(grid, out, thick):
    """A thin closed skin over a grid of points [i, j], thickest in the middle, as faces and points; out is the way its upper side faces."""
    n, m = grid.shape[:2]
    u, v = np.linspace(0, 1, n)[:, None], np.linspace(0, 1, m)[None]
    half = thick * np.sqrt(np.clip(4 * v * (1 - v), 0, 1)) * (1 - 0.8 * u)
    off = half[..., None] * np.asarray(out, float)
    top, low = grid + off, grid - off
    idx = np.arange(n * m).reshape(n, m)
    f = []
    for i in range(n - 1):
        for j in range(m - 1):
            a = [idx[i, j], idx[i + 1, j], idx[i + 1, j + 1], idx[i, j + 1]]
            f.append(a)
            f.append([k + n * m for k in a[::-1]])
    rim = [*idx[0, :-1], *idx[:-1, -1], *idx[-1, :0:-1], *idx[:0:-1, 0]]
    for a, b in zip(rim, rim[1:] + rim[:1]):
        f.append([a, b, b + n * m, a + n * m])
    return np.concatenate([top.reshape(-1, 3), low.reshape(-1, 3)]), [[int(k) for k in q] for q in f]


def _outward(co, faces):
    """Turn a closed skin so that it faces out."""
    v = 0.0
    c = co.mean(0)
    for f in faces:
        for a, b in zip(f[1:], f[2:]):
            v += float(np.dot(co[f[0]] - c, np.cross(co[a] - c, co[b] - c)))
    return faces if v > 0 else [q[::-1] for q in faces]


def fish(size):
    """A carp, as long as size from its mouth to the end of its tail."""
    b, L = _Body(), size
    u = np.array([0, 0.02, 0.06, 0.12, 0.2, 0.3, 0.42, 0.54, 0.64, 0.72, 0.78, 0.82])
    wide = np.interp(u, [0, 0.02, 0.06, 0.12, 0.25, 0.4, 0.6, 0.75, 0.82], [0.012, 0.03, 0.05, 0.067, 0.08, 0.075, 0.045, 0.02, 0.012]) * L
    high = np.interp(u, [0, 0.02, 0.06, 0.12, 0.25, 0.4, 0.6, 0.75, 0.82], [0.012, 0.03, 0.052, 0.078, 0.105, 0.105, 0.072, 0.042, 0.038]) * L
    y = (u - 0.5) * L
    r = _rings(y, wide, high, np.interp(u, [0, 0.12, 0.8], [-0.015, 0, 0.005]) * L, 16, 0.05)
    p = r.reshape(-1, 3)
    up = np.clip(p[:, 2] / (0.1 * L), -1, 1)
    skin = np.array([0.72, 0.68, 0.6]) * (0.88 + 0.12 * up[:, None])
    f = _tube(r)
    b.add(p, _outward(p, f), skin)
    for side in (1, -1):  # eyes
        a = np.arange(8) / 8 * math.tau
        x = np.array([0.0, 0.0085, 0.0095])[:, None] * L
        rr = np.array([0.012, 0.009, 0.003])[:, None] * L
        e = np.stack([side * (0.052 * L + np.broadcast_to(x, (3, 8))), -0.415 * L + rr * np.cos(a), 0.018 * L + rr * np.sin(a)], -1).reshape(-1, 3)
        b.add(e, _outward(e, _tube(e.reshape(3, 8, 3))), (0.01, 0.01, 0.01))
    fin = np.array([0.62, 0.52, 0.42])

    def blade(root, tip, n=5, m=6, out=(1, 0, 0), thick=0.004, limb=0.0, sweep=0.0):
        """A fin between a line on the body and its outer edge."""
        root, tip = np.asarray(root, float) * L, np.asarray(tip, float) * L
        k = np.linspace(0, 1, m)
        q = lambda e: np.column_stack([np.interp(k, np.linspace(0, 1, len(e)), e[:, c]) for c in range(3)])
        a, c = q(root), q(tip)
        t = np.linspace(0, 1, n)[:, None, None]
        g = a[None] * (1 - t) + c[None] * t
        g[..., 1] += sweep * L * (t[..., 0] * (1 - t[..., 0]))
        co, fs = _sheet(g, out, thick * L)
        w = np.tile(np.repeat(np.linspace(0, 1, n), m), 2) * limb
        b.add(co, _outward(co, fs), fin, np.column_stack([w, w * 0, w * 0]))
    blade([(0, 0.27, 0.035), (0, 0.31, 0.02), (0, 0.32, 0), (0, 0.31, -0.02), (0, 0.27, -0.035)],
          [(0, 0.5, 0.15), (0, 0.475, 0.08), (0, 0.415, 0.0), (0, 0.475, -0.075), (0, 0.49, -0.135)], 6, 13)
    blade([(0, -0.13, 0.095), (0, 0.0, 0.092), (0, 0.14, 0.06)], [(0, -0.05, 0.175), (0, 0.07, 0.145), (0, 0.2, 0.1)], 5, 9)
    blade([(0, 0.13, -0.065), (0, 0.2, -0.045)], [(0, 0.2, -0.125), (0, 0.245, -0.085)], 4, 5)
    for side in (1, -1):
        blade([(side * 0.055, -0.27, -0.05), (side * 0.062, -0.235, -0.058)], [(side * 0.16, -0.205, -0.085), (side * 0.12, -0.13, -0.09)], 6, 5, (0, 0, 1), 0.003, 1.0)
        blade([(side * 0.045, -0.02, -0.09), (side * 0.04, 0.02, -0.085)], [(side * 0.09, 0.05, -0.135), (side * 0.06, 0.09, -0.12)], 4, 4, (0, 0, 1), 0.003, 0.6)
    return b.done("fish")


def bird(size):
    """A songbird with a wingspan of size, its feet at the origin."""
    b, S = _Body(), size
    hb = HIP * S
    rise = math.radians(32)

    def upright(p, head=0.0):
        """The place of a point of the body on a bird that stands: leaning up, its head level."""
        q = p - [0, 0, hb]
        c, s = math.cos(rise), math.sin(rise)
        out = np.column_stack([q[:, 0], q[:, 1] * c + q[:, 2] * s, -q[:, 1] * s + q[:, 2] * c])
        if np.any(head):
            n = np.array([0, -0.17 * S, 0.02 * S])
            m = np.array([n[0], n[1] * c + n[2] * s, -n[1] * s + n[2] * c])
            level = (q - n) + m
            out = out * (1 - head[:, None]) + level * head[:, None]
        return out + [0, 0, hb]
    u = np.array([0, 0.03, 0.08, 0.14, 0.2, 0.26, 0.34, 0.46, 0.58, 0.7, 0.82, 0.92, 1.0])  # from the beak's root to the root of the tail
    y = (-0.27 + 0.46 * u) * S
    wide = np.interp(u, [0, 0.03, 0.08, 0.14, 0.2, 0.26, 0.4, 0.55, 0.75, 1], [0.012, 0.03, 0.048, 0.054, 0.05, 0.052, 0.078, 0.08, 0.055, 0.018]) * S
    high = wide * np.interp(u, [0, 0.3, 1], [1, 1.03, 0.8])
    mid = hb + np.interp(u, [0, 0.14, 0.3, 0.6, 1], [0.03, 0.035, 0.01, 0, 0.02]) * S
    r = _rings(y, wide, high, mid, 14, 0.05)
    p = r.reshape(-1, 3)
    head = np.clip(1 - (np.repeat(u, 14) - 0.16) / 0.14, 0, 1)
    up = (p[:, 2] - np.repeat(mid, 14)) / np.repeat(high, 14)
    t = np.clip(up * 1.6 + 0.35, 0, 1)[:, None]
    back, belly, cap = np.array([0.12, 0.14, 0.18]), np.array([0.62, 0.55, 0.45]), np.array([0.06, 0.07, 0.09])
    skin = belly * (1 - t) + back * t
    skin = np.where(((head > 0.6) & (up > 0.1))[:, None], cap, skin)
    chest = np.exp(-(((np.repeat(u, 14) - 0.36) / 0.13) ** 2))[:, None] * np.clip(-up * 1.5 + 0.4, 0, 1)[:, None]
    skin = skin * (1 - 0.75 * chest) + np.array([0.6, 0.26, 0.08]) * 0.75 * chest
    limb = np.column_stack([head * 0, head, head * 0])
    b.add(p, _outward(p, _tube(r)), skin, limb, upright(p, head))
    beak = _rings(np.array([-0.335, -0.3, -0.262]) * S, np.array([0.002, 0.009, 0.016]) * S, np.array([0.002, 0.008, 0.015]) * S, np.array([0.022, 0.026, 0.03]) * S + hb, 8)
    q = beak.reshape(-1, 3)
    one = np.ones(len(q))
    b.add(q, _outward(q, _tube(beak)), (0.12, 0.09, 0.05), (0, 1, 0), upright(q, one))
    for side in (1, -1):
        a = np.arange(8) / 8 * math.tau
        x, rr = np.array([0.0, 0.008, 0.0095])[:, None] * S, np.array([0.0105, 0.0085, 0.003])[:, None] * S
        e = np.stack([side * (0.046 * S + np.broadcast_to(x, (3, 8))), -0.232 * S + rr * np.cos(a), hb + 0.048 * S + rr * np.sin(a)], -1).reshape(-1, 3)
        b.add(e, _outward(e, _tube(e.reshape(3, 8, 3))), (0.005, 0.005, 0.005), (0, 1, 0), upright(e, np.ones(len(e))))
    n, m = 5, 9  # the tail
    k, t = np.linspace(0, 1, n)[:, None], np.linspace(-1, 1, m)[None]
    g = np.stack([t * (0.02 + 0.055 * k) * S, (0.17 + 0.2 * k * (1 - 0.12 * np.abs(t))) * S, np.broadcast_to(hb + 0.02 * S, (n, m)) - 0.01 * S * np.abs(t)], -1)
    co, f = _sheet(g, (0, 0, 1), 0.006 * S)
    to = co.copy()
    to[:, 0] *= 0.62
    b.add(co, _outward(co, f), back * 0.8, (0, 0, 0), upright(to))
    n, m = 17, 9  # the wings: out along the span, and from the front edge to the back
    w = np.linspace(0, 1, n)
    front = np.interp(w, [0, 0.15, 0.4, 0.7, 1], [-0.07, -0.1, -0.115, -0.075, 0.035]) * S
    deep = np.interp(w, [0, 0.2, 0.45, 0.7, 0.88, 1], [0.15, 0.165, 0.16, 0.135, 0.095, 0.02]) * S
    v = np.linspace(0, 1, m)
    for side in (1, -1):
        x = side * (0.055 + w * 0.445) * S
        notch = 1 - 0.1 * (np.arange(n) % 2) * (w > 0.45) * 1.0  # tips of single feathers
        g = np.stack([np.repeat(x[:, None], m, 1), front[:, None] + deep[:, None] * v[None] * np.where(v[None] > 0.9, notch[:, None], 1), hb + (0.045 + 0.02 * np.sin(math.pi * v[None]) * (1 - w[:, None])) * S], -1)
        co, f = _sheet(g, (0, 0, 1), 0.007 * S)
        # folded: the arm goes back along the flank, the hand feathers over the tail
        yy = (-0.12 + 0.36 * w[:, None] + 0.05 * v[None] * (1 - w[:, None])) * S
        zz = hb + (0.055 - (0.105 * v[None]) * np.interp(w, [0, 0.3, 0.7, 1], [0.8, 1.0, 0.6, 0.12])[:, None] - 0.02 * w[:, None]) * S
        body = np.interp(yy / S, [-0.2, -0.09, 0.0, 0.1, 0.19, 0.3], [0.045, 0.07, 0.08, 0.06, 0.022, 0.014]) * S
        tuck = np.sqrt(np.clip(1 - np.clip((zz - hb) / (0.09 * S), -1, 1) ** 2, 0.12, 1))
        h = np.stack([side * (body * tuck + (0.012 - 0.004 * v[None]) * S), yy, zz], -1)
        to, _ = _sheet(h, (side, 0, 0.25), 0.005 * S)
        shade = np.tile((0.75 + 0.5 * v[None] * (1 - w[:, None])).ravel() * np.repeat(1 - 0.55 * w, m), 2)
        bar = np.tile((np.abs(np.broadcast_to(v[None], (n, m)) - 0.5) < 0.08).ravel() & np.repeat((w > 0.1) & (w < 0.5), m), 2)
        tint = np.where(bar[:, None], [0.55, 0.52, 0.47], back * shade[:, None])
        ww = np.tile(np.repeat(np.maximum(w, 0.02), m), 2)
        b.add(co, _outward(co, f), tint, np.column_stack([ww, ww * 0, ww * 0]), upright(to))
    horn = (0.2, 0.13, 0.08)
    for side in (1, -1):  # legs and toes, first as they stand
        x, foot = side * 0.032 * S, side * 0.034 * S
        rod = [np.array([x, 0.035 * S, hb - 0.03 * S]), np.array([foot, 0.03 * S, 0.055 * S]), np.array([foot, 0.0, 0.007 * S])]
        parts = [_rod(rod, [0.013 * S, 0.0055 * S, 0.0055 * S])]
        for turn, far in ((-28, 0.05), (0, 0.06), (28, 0.05), (180, 0.036)):
            a = math.radians(turn)
            tip = np.array([foot + math.sin(a) * far * S, -math.cos(a) * far * S, 0.0035 * S])
            parts.append(_rod([rod[2] - [0, 0, 0.0025 * S], (rod[2] + tip) / 2 + [0, 0, 0.001 * S], tip], [0.0045 * S, 0.0042 * S, 0.0033 * S]))
        for co, f in parts:
            to = co.copy()
            to[:, 2] = np.maximum(to[:, 2], 0.0)
            k = np.clip((hb - 0.03 * S - co[:, 2]) / (hb - 0.03 * S), 0, 1)
            air = np.column_stack([co[:, 0] * 0.7, 0.05 * S + k * 0.1 * S + co[:, 1] * 0.3, hb - 0.052 * S - (1 - k) * 0.004 * S + co[:, 2] * 0.05])
            b.add(air, _outward(to, f), horn, (0, 0, 1), to)
    return b.done("bird")


def _rod(path, radii, m=6):
    path = np.asarray(path, float)
    d = np.gradient(path, axis=0)
    d /= np.linalg.norm(d, axis=1)[:, None]
    side = np.cross(d, [1.0, 0.02, 0.03])
    side /= np.linalg.norm(side, axis=1)[:, None]
    up = np.cross(d, side)
    a = np.arange(m) / m * math.tau
    r = path[:, None] + np.asarray(radii)[:, None, None] * (np.cos(a)[None, :, None] * side[:, None] + np.sin(a)[None, :, None] * up[:, None])
    return r.reshape(-1, 3), _tube(r)


def triangles(m):
    return int(np.maximum(m["sizes"] - 2, 0).sum())
