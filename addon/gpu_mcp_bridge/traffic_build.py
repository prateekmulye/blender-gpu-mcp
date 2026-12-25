"""The body of the cars of an editable world, and its traffic lights, as plain arrays. A car faces -Y and stands on z 0, half
way between its axles. `hub` is the middle of the wheel a point belongs to, and `limb` says of a point on a wheel its radius
and whether it steers. A lamp of a traffic light has `shows`: from when until when in the cycle it is lit."""

import math

import numpy as np

from .fauna_build import _outward, _tube

VERSION = 1
LONG = 4.3  # the car is drawn at this length and scaled
RADIUS, ARCH, AXLE = 0.32, 0.385, 1.29
PAINT, GLASS, TRIM, LAMP = range(4)
WHITE, DARK, RED = (1.0, 1.0, 1.0), (0.018, 0.018, 0.02), (0.75, 0.01, 0.008)


class _Shell:
    def __init__(self):
        self.co, self.hub, self.limb, self.shows, self.faces, self.slot, self.tint, self.smooth, self.n = [], [], [], [], [], [], [], [], 0

    def add(self, co, faces, slot, tint, smooth=True, hub=(0, 0, 0), limb=(0, 0, 0), shows=(0, 0, 0)):
        co = np.asarray(co, float)
        for rows, v in ((self.hub, hub), (self.limb, limb), (self.shows, shows)):
            rows.append(np.broadcast_to(np.asarray(v, float), (len(co), 3)))
        self.co.append(co)
        self.faces += [[int(i) + self.n for i in f] for f in faces]
        self.slot.append(np.broadcast_to(slot, len(faces)))
        self.tint.append(np.broadcast_to(np.asarray(tint, float), (len(faces), 3)))
        self.smooth.append(np.full(len(faces), smooth))
        self.n += len(co)

    def egg(self, at, half, slot, tint, n=10, m=14):
        a, b = np.linspace(0, math.pi, n + 1)[1:-1], np.arange(m) / m * math.tau
        r = np.stack([np.sin(a)[:, None] * np.cos(b)[None], np.repeat(-np.cos(a)[:, None], m, 1), np.sin(a)[:, None] * np.sin(b)[None]], -1)
        co = (r * half + at).reshape(-1, 3)
        self.add(co, _outward(co, _tube(r)), slot, tint)

    def box(self, at, half, slot, tint, turn=None, **more):
        s = np.array([[x, y, z] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)], float) * half
        co = (s if turn is None else s @ np.asarray(turn).T) + at
        self.add(co, _outward(co, [[0, 1, 3, 2], [4, 6, 7, 5], [0, 4, 5, 1], [2, 3, 7, 6], [0, 2, 6, 4], [1, 5, 7, 3]]), slot, tint, False, **more)

    def rod(self, at, foot, top, r, slot, tint, m=12):
        a = np.arange(m) / m * math.tau
        r3 = np.stack([np.stack([np.cos(a) * r, np.sin(a) * r, np.full(m, z)], -1) for z in (foot, top)])
        co = (r3 + at).reshape(-1, 3)
        self.add(co, _outward(co, _tube(r3)), slot, tint)

    def done(self, mats, crease):
        return {"co": np.vstack(self.co).astype(np.float32), "loops": np.array([i for f in self.faces for i in f], np.int32), "sizes": np.array([len(f) for f in self.faces], np.int32),
                "slot": np.concatenate(self.slot).astype(np.int32), "tint": np.vstack(self.tint).astype(np.float32), "hub": np.vstack(self.hub).astype(np.float32), "limb": np.vstack(self.limb).astype(np.float32),
                "shows": np.vstack(self.shows).astype(np.float32), "mats": list(mats), "smooth": np.concatenate(self.smooth), "crease": crease, "at": [0.0, 0.0, 0.0]}


def _line(y, *rows):
    k, v = np.array(rows).T
    return np.interp(y, k, v)


def car(size):
    """A plain hatchback, as long as size."""
    b = _Shell()
    seams, win = (-0.7, 0.03, 0.98), ((-0.66, -0.02), (0.08, 0.92))
    y = [-2.15, -2.12, -2.05, -1.95, -1.83, -0.92, -0.6, -0.45, -0.28, -0.1, 0.1, 0.35, 0.6, 0.85, 1.14, 1.4, 1.68, 1.8, 1.92, 2.03, 2.1, 2.14, *(v for w in win for v in w), *(v + d for v in seams for d in (0, 0.012))]
    for c in (-AXLE, AXLE):
        y += [c + ARCH * v for v in (-1.012, *(-math.cos(a) for a in np.linspace(0, math.pi, 13)), 1.012)]
    y = np.unique(np.round(y, 4))
    y = y[np.r_[True, np.diff(y) > 0.003]]
    belt = _line(y, (-2.15, 0.6), (-2.05, 0.68), (-1.83, 0.745), (-1.3, 0.81), (-0.92, 0.86), (0, 0.9), (1.2, 0.94), (1.68, 0.95), (2.03, 0.9), (2.14, 0.8))
    top = _line(y, (-2.15, 0.64), (-2.05, 0.73), (-1.83, 0.805), (-1.3, 0.89), (-0.92, 0.95), (-0.28, 1.33), (-0.1, 1.395), (0.1, 1.435), (0.35, 1.455), (0.6, 1.455), (0.85, 1.44), (1.14, 1.395), (1.68, 1.03), (1.8, 0.99), (2.03, 0.94), (2.14, 0.84))
    w = _line(y, (-2.15, 0.6), (-2.12, 0.67), (-2.05, 0.74), (-1.95, 0.79), (-1.83, 0.82), (-1.4, 0.855), (-0.5, 0.865), (0.8, 0.865), (1.5, 0.855), (1.92, 0.815), (2.03, 0.775), (2.1, 0.72), (2.14, 0.65))
    roof = _line(y, (-2.15, 0.48), (-1.83, 0.66), (-0.92, 0.7), (-0.28, 0.585), (0.1, 0.56), (0.85, 0.555), (1.14, 0.56), (1.68, 0.63), (2.14, 0.5))
    low = _line(y, (-2.15, 0.33), (-2.05, 0.25), (-1.83, 0.2), (1.8, 0.21), (2.03, 0.27), (2.14, 0.36))
    for c in (-AXLE, AXLE):
        inside = np.abs(y - c) <= ARCH + 1e-4
        low = np.where(inside, RADIUS + np.sqrt(np.clip(ARCH ** 2 - (y - c) ** 2, 0, None)), low)
    up = lambda t: low + (belt - low) * t
    part = [(0 * w, low), (w * 0.6, low), (w - 0.02, low), (w, low + 0.03), (w + 0.006, up(0.45)), (w + 0.004, up(0.8)), (w - 0.022, belt), (w - 0.055, belt + 0.012),
            (roof + 0.035, belt + (top - belt) * 0.85), (roof - 0.05, top - 0.03 * np.clip((top - belt) / 0.4, 0.3, 1)), (roof * 0.5, top - 0.006), (0 * w, top)]
    m = len(part)
    half = np.stack([np.column_stack([x, y, z]) for x, z in part], 1)
    ring = np.concatenate([half, (half * [-1, 1, 1])[:, m - 2:0:-1]], 1)
    k = ring.shape[1]
    f, slot, tint = [], [], []
    cut = lambda a, c, lo, hi: a >= lo - 1e-4 and c <= hi + 1e-4
    for i in range(len(y) - 1):
        for j in range(k):
            f.append([i * k + (j + 1) % k, i * k + j, (i + 1) * k + j, (i + 1) * k + (j + 1) % k])
            col = min(j, k - 1 - j)
            s, t = PAINT, WHITE
            if col < 2:
                s, t = TRIM, DARK
            elif col < 3:
                s, t = TRIM, (0.03, 0.03, 0.032)
            elif 3 <= col <= 6 and any(cut(y[i], y[i + 1], v, v + 0.012) for v in seams):
                s, t = TRIM, DARK
            elif col == 7 and any(cut(y[i], y[i + 1], *v) for v in win) or col >= 9 and (cut(y[i], y[i + 1], -0.92, -0.28) or cut(y[i], y[i + 1], 1.14, 1.68)):
                s, t = GLASS, WHITE
            elif col == 7 and cut(y[i], y[i + 1], -0.02, 0.08):
                s, t = TRIM, DARK
            slot.append(s)
            tint.append(t)
    co = ring.reshape(-1, 3)
    f += [list(range(k)), list(range((len(y) - 1) * k, len(y) * k))[::-1]]
    b.add(co, _outward(co, f), np.array([*slot, PAINT, PAINT]), np.array([*tint, WHITE, WHITE]))
    b.box((0, -2.15, 0.5), (0.42, 0.012, 0.055), TRIM, DARK)
    b.box((0, -2.1, 0.33), (0.6, 0.03, 0.05), TRIM, DARK)
    b.box((0, -2.166, 0.42), (0.26, 0.006, 0.045), TRIM, (0.7, 0.7, 0.68))
    b.box((0, 2.144, 0.62), (0.26, 0.008, 0.05), TRIM, (0.7, 0.7, 0.68))
    b.box((0, 2.09, 0.36), (0.62, 0.03, 0.07), TRIM, DARK)
    for side in (1, -1):
        b.egg((side * 0.58, -2.035, 0.635), (0.165, 0.12, 0.062), LAMP, WHITE)
        b.egg((side * 0.63, 2.04, 0.79), (0.125, 0.105, 0.085), LAMP, RED)
        b.egg((side * 0.905, -0.52, 0.95), (0.075, 0.05, 0.055), PAINT, WHITE)
        for at in (-0.12, 0.84):
            b.box((side * 0.866, at, 0.79), (0.012, 0.075, 0.013), TRIM, DARK)
        for front in (1, 0):
            _wheel(b, side, front)
    out = b.done(["car.paint", "car.glass", "car.trim", "car.lamp"], 32.0)
    k = size / LONG
    for name in ("co", "hub"):
        out[name] = (out[name] * k).astype(np.float32)
    out["limb"][:, 0] *= k
    return out


def _wheel(b, side, front, n=30):
    hub = np.array([side * 0.745, -AXLE if front else AXLE, RADIUS])
    more = {"hub": hub, "limb": (RADIUS, front, 0)}
    a = np.arange(n) / n * math.tau
    spin = lambda rows: np.stack([np.stack([np.full(n, x * side), np.cos(a) * r, np.sin(a) * r], -1) for x, r in rows])
    tyre = spin([(-0.095, 0.2), (-0.1, 0.29), (-0.08, RADIUS), (0.08, RADIUS), (0.1, 0.29), (0.088, 0.215), (0.04, 0.21)])
    co = (tyre + hub).reshape(-1, 3)
    b.add(co, _outward(co, _tube(tyre)), TRIM, (0.022, 0.022, 0.023), **more)
    rim = spin([(0.045, 0.21), (0.084, 0.205), (0.074, 0.185), (0.066, 0.06), (0.078, 0.045), (0.078, 0.004)])
    f = [[i * n + (j + 1) % n, i * n + j, (i + 1) * n + j, (i + 1) * n + (j + 1) % n] for i in range(5) for j in range(n)]
    metal, gap = (0.55, 0.56, 0.58), (0.012, 0.012, 0.013)
    tint = [gap if i == 2 and j % 6 > 2 else metal for i in range(5) for j in range(n)]
    co = (rim + hub).reshape(-1, 3)
    u = co[np.array(f[-1])]
    if np.cross(u[1] - u[0], u[2] - u[0])[0] * side < 0:
        f = [q[::-1] for q in f]
    b.add(co, f, TRIM, tint, **more)


def lights(posts):
    """Traffic lights: for each, where it stands, the way the drivers it is for are going, and when it turns green, amber and red in its cycle."""
    b = _Shell()
    for at, way, (green, amber, red) in posts:
        way = np.array([way[0], way[1], 0.0]) / math.hypot(*way[:2])
        turn = np.column_stack([np.cross(way, (0, 0, 1)), way, (0, 0, 1)])
        at = np.asarray(at, float)
        b.rod(at, -0.3, 3.0, 0.055, 0, (0.05, 0.055, 0.055))
        b.box(at + turn @ (0, -0.06, 2.95), (0.15, 0.1, 0.45), 0, DARK, turn)
        for z, tint, shows in ((3.23, (1.0, 0.03, 0.02), (green, red, -1)), (2.95, (1.0, 0.45, 0.02), (amber, red, 1)), (2.67, (0.05, 1.0, 0.35), (green, amber, 1))):
            a = np.arange(16) / 16 * math.tau
            disc = np.array([[0, -0.185, 0], *np.column_stack([np.cos(a) * 0.1, np.full(16, -0.163), np.sin(a) * 0.1])]) + [0, 0, z]
            f = [[0, 1 + i, 1 + (i + 1) % 16] for i in range(16)]
            co = disc @ turn.T + at
            b.add(co, f, 1, tint, shows=shows)
            hood = np.array([[math.cos(q) * r, y, math.sin(q) * r + z] for y, r in ((-0.16, 0.115), (-0.3, 0.115)) for q in np.linspace(0, math.pi, 9)]) @ turn.T + at
            b.add(hood, [[i, i + 1, i + 10, i + 9] for i in range(8)], 0, DARK)
    if not b.n:
        b.add(np.zeros((0, 3)), [], 0, WHITE)
        b.tint = [np.zeros((0, 3))]
    return b.done(["car.trim", "car.signal"], 40.0)
