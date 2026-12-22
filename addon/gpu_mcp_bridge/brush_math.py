"""Brushes that Blender only runs under a real mouse, worked out here instead.

Hair brushes and the sculpt, colour and weight brushes for Grease Pencil have no
way to take a list of points: without a mouse Blender refuses them. These are
the same movements written with numpy. tests/brush_truth holds what the
real brushes did under a simulated mouse in the full app, and tests/brushes.py
measures how close these come.

Everything here works on plain arrays in world space; nothing touches bpy.
"""

import numpy as np


def smooth(p):
    return p * p * (3 - 2 * p)


FALLOFF = {
    "SMOOTH": smooth, "SMOOTHER": lambda p: p ** 3 * (p * (p * 6 - 15) + 10), "SHARP": lambda p: p * p, "ROOT": np.sqrt,
    "SPHERE": lambda p: np.sqrt(np.maximum(0, 2 * p - p * p)), "LIN": lambda p: p, "POW4": lambda p: p ** 4,
    "INVSQUARE": lambda p: p * (2 - p), "CONSTANT": np.ones_like}


class Reach:
    """How strongly a dab takes hold of each point: by distance from the path, through the
    model along the line of sight, or as a ball."""

    def __init__(self, look, radius, falloff="SMOOTH", ball=False):
        self.f = np.asarray(look, float) / np.linalg.norm(look)
        self.r, self.ball = radius, ball
        if isinstance(falloff, str):
            self.fall = FALLOFF.get(falloff, smooth)
        else:  # a hand-drawn curve, sampled evenly from the middle of the brush to its rim
            curve = np.asarray(falloff, float)
            self.fall = lambda p: np.interp(1 - p, np.linspace(0, 1, len(curve)), curve)

    def flat(self, v):
        return v if self.ball else v - (v @ self.f)[..., None] * self.f

    def distance(self, p, a, b=None):
        v = self.flat(p - a)
        if b is not None:
            d = self.flat(b - a)
            n = d @ d
            if n > 1e-18:
                v = v - np.clip(v @ d / n, 0, 1)[..., None] * d
        return np.linalg.norm(v, axis=-1)

    def __call__(self, p, a, b=None):
        return self.weight(self.distance(p, a, b))

    def weight(self, d):
        return np.where(d < self.r, self.fall(np.clip(1 - d / self.r, 0, 1)), 0.0)


# ---------------------------------------------------------------- hair
# Hair is held as P[curve, point, 3], padded with the last point, plus n[curve], the number of points.

def pack(points, sizes):
    k = int(sizes.max())
    start = np.concatenate([[0], np.cumsum(sizes)[:-1]])
    at = start[:, None] + np.minimum(np.arange(k), sizes[:, None] - 1)
    return points[at]


def unpack(P, sizes):
    return P[np.arange(P.shape[1]) < sizes[:, None]]


def _norm(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)


def lengths(P):
    return np.linalg.norm(np.diff(P, axis=1), axis=2)


def keep_lengths(P, seg):
    """Walk each hair from its root and give every piece its own length back."""
    for i in range(1, P.shape[1]):
        P[:, i] = P[:, i - 1] + _norm(P[:, i] - P[:, i - 1]) * seg[:, i - 1, None]
    return P


def keep_out(P, seg, push, gap):
    """Lift points that sank into the skin back to its surface; `push` maps points to (nearest, normal)."""
    for i in range(1, P.shape[1]):
        near, normal = push(P[:, i])
        deep = ((P[:, i] - near) * normal).sum(1)
        sunk = deep < gap
        if sunk.any():
            P[sunk, i] = (near + normal * gap)[sunk]
            step = _norm(P[sunk, i] - P[sunk, i - 1])
            P[sunk, i] = P[sunk, i - 1] + step * seg[sunk, i - 1, None]
    return P


def resample(P, n, at):
    """Points at the given distances (curve, k) along each hair."""
    seg = lengths(P)
    run = np.concatenate([np.zeros((len(P), 1)), np.cumsum(seg, 1)], 1)
    i = np.clip((run[:, None, :] <= at[:, :, None] + 1e-12).sum(2) - 1, 0, np.maximum(n - 2, 0)[:, None])
    c = np.arange(len(P))[:, None]
    t = np.clip((at - run[c, i]) / np.maximum(seg[c, i], 1e-12), 0, 1)
    return P[c, i] + (P[c, i + 1] - P[c, i]) * t[..., None]


def hair_comb(P, n, sel, reach, a, b, k, along=None):
    seg = lengths(P)
    w = reach(P, a, b) * k * sel
    if along is not None:
        w = w * along
    w[:, 0] = 0
    P = P + w[..., None] * (b - a)
    return keep_lengths(P, seg)


def hair_pinch(P, n, sel, reach, a, b, k):
    seg = lengths(P)
    w = reach(P, b) * k * sel * 0.074
    w[:, 0] = 0
    P = P + w[..., None] * (b - P)
    return keep_lengths(P, seg)


def hair_smooth(P, n, sel, reach, a, b, k):
    w = np.clip(reach(P, b) * k * sel * 0.155, 0, 1)
    c, at, last = np.arange(len(P))[:, None], np.arange(P.shape[1]), n[:, None] - 1
    mid = (P[c, np.maximum(at - 1, 0)] + P[c, np.minimum(at + 1, last)]) / 2
    w = np.where((at == 0) | (at >= last), 0, w)
    return P + (mid - P) * w[..., None]


def hair_puff(P, n, sel, reach, a, b, k, normals):
    seg = lengths(P)
    w = reach(P, b) * k * sel
    w = w.max(1)[:, None] * np.ones(P.shape[1])
    w[:, 0] = 0
    run = np.concatenate([np.zeros((len(P), 1)), np.cumsum(seg, 1)], 1)
    goal = P[:, :1] + normals[:, None] * run[..., None]
    P = P + (goal - P) * np.clip(w * 0.018, 0, 1)[..., None]
    return keep_lengths(P, seg)


def hair_pull(P, n, sel, reach, a, b, k):
    """Take hold of the tips and draw the hair out after them."""
    c = np.arange(len(P))
    tip = P[c, n - 1]
    w = reach(tip, a) * k * sel[c, n - 1]
    hold = w > 0
    if not hold.any():
        return P
    full = lengths(P).sum(1)
    Q = P.copy()
    Q[c, n - 1] += w[:, None] * (b - a)
    pad = np.arange(P.shape[1]) >= n[:, None]
    Q[pad] = np.repeat(Q[c, n - 1], P.shape[1] - n, axis=0)
    was = np.concatenate([np.zeros((len(P), 1)), np.cumsum(lengths(P), 1)], 1) / np.maximum(full, 1e-12)[:, None]
    now = lengths(Q).sum(1)
    R = resample(Q, n, was * now[:, None])
    return np.where(hold[:, None, None], R, P)


def hair_grow(P, n, sel, reach, a, b, k, shortest, scale=True):
    w = reach(P, a, b).max(1) * k * sel[:, 0]
    full = lengths(P).sum(1)
    more = np.linalg.norm(reach.flat(b - a)) * w
    new = np.where(w != 0, np.maximum(full + more, np.minimum(shortest, full)), full)
    if scale:
        return P[:, :1] + (P - P[:, :1]) * (new / np.maximum(full, 1e-12))[:, None, None]
    share = np.concatenate([np.zeros((len(P), 1)), np.cumsum(lengths(P), 1)], 1) / np.maximum(full, 1e-12)[:, None]
    at = share * new[:, None]
    R = resample(P, n, np.minimum(at, full[:, None]))
    c = np.arange(len(P))
    end = _norm(P[c, n - 1] - P[c, np.maximum(n - 2, 0)])
    return R + np.maximum(at - full[:, None], 0)[..., None] * end[:, None]


def hair_cut(P, n, reach, a, b, shortest, samples=16):
    """Where the brush first touches each hair, the hair ends. Returns (points, sizes)."""
    run = np.concatenate([np.zeros((len(P), 1)), np.cumsum(lengths(P), 1)], 1)
    full = run[:, -1]
    at = np.linspace(0, 1, samples * P.shape[1])[None] * full[:, None]
    near = reach.distance(resample(P, n, at), a, b) < reach.r
    hit = near.any(1)
    if not hit.any():
        return P, n
    c = np.arange(len(P))
    cut = np.minimum(np.maximum(at[c, near.argmax(1)], shortest), full)
    end = resample(P, n, cut[:, None])[:, 0]
    keep = np.maximum((run < cut[:, None] - 1e-9).sum(1), 1)  # points before the cut
    size = np.where(hit, np.minimum(keep + 1, n), n)
    past = hit[:, None] & (np.arange(P.shape[1]) >= size[:, None] - 1)
    return np.where(past[..., None], end[:, None], P), size


def hair_touched(P, n, reach, a, b, samples=4):
    full = lengths(P).sum(1)
    at = np.linspace(0, 1, samples * P.shape[1])[None] * full[:, None]
    return (reach.distance(resample(P, n, at), a, b) < reach.r).any(1)


# ---------------------------------------------------------------- drawings
# A drawing is X[point, 3], with `line` giving each point's stroke and `ends` marking stroke ends.

def blur_line(v, line, w, cyclic=None, times=1):
    """Each value towards the mean of itself and its neighbours along the stroke."""
    same_l = np.concatenate([[False], line[1:] == line[:-1]])
    same_r = np.concatenate([line[1:] == line[:-1], [False]])
    for _ in range(times):
        left = np.where(same_l.reshape(-1, *[1] * (v.ndim - 1)), np.roll(v, 1, 0), v)
        right = np.where(same_r.reshape(-1, *[1] * (v.ndim - 1)), np.roll(v, -1, 0), v)
        inner = same_l & same_r
        ww = np.where(inner, w, 0) if v.ndim > 1 and v.shape[1] == 3 else w
        v = v + ((left + v * 2 + right) / 4 - v) * ww.reshape(-1, *[1] * (v.ndim - 1))
    return v


def line_hold(X, reach, a, k):
    """Grab: how firmly each point is held for the whole stroke, set where it starts."""
    return reach(X, a) * k


def line_push(X, reach, a, b, k):
    return X + (reach(X, b) * k)[:, None] * reach.flat(b - a)


def line_pinch(X, reach, b, k):
    w = reach(X, b) * k
    return X + (w * w * 0.06)[:, None] * reach.flat(b - X)


def line_twist(X, reach, b, k):
    """Turn the points about the middle of the brush, a degree and a half per dab at full strength."""
    t = reach(X, b) * k * np.radians(1.5)
    q = reach.flat(X - b)
    side = np.cross(reach.f, q)
    return X + q * (np.cos(t) - 1)[:, None] - side * np.sin(t)[:, None]


def line_shake(X, reach, a, b, k, rng):
    """Push points to and fro across the stroke."""
    d = reach.flat(b - a)
    across = np.cross(reach.f, d)
    n = np.linalg.norm(across)
    if n < 1e-12:
        return X
    w = reach(X, b) * k * reach.r * 0.044 * rng.uniform(-1, 1, len(X))
    return X + w[:, None] * across / n


def mix(v, goal, w):
    return v + (goal - v) * np.clip(w, 0, 1).reshape(-1, *[1] * (v.ndim - 1))


def paint_color(v, color, w):
    """Colour over what is there; points without any colour yet gain cover as they are painted."""
    w = np.clip(w, 0, 1)
    out = v.copy()
    out[:, :3] = mix(v[:, :3], np.asarray(color, float), w)
    out[:, 3] = np.sqrt(v[:, 3] ** 2 + (1 - v[:, 3] ** 2) * w)
    return out


def middle(v, w):
    """The mean under the brush, by how strongly it reaches each point."""
    total = w.sum()
    return (v * w.reshape(-1, *[1] * (v.ndim - 1))).sum(0) / total if total > 1e-12 else None


def nearest(X, at, k):
    """Indices of the k nearest points of X to each of `at`, in blocks to keep memory small."""
    k = min(k, len(X))
    out = np.empty((len(at), k), int)
    for i in range(0, len(at), 2048):
        d = ((at[i:i + 2048, None] - X[None]) ** 2).sum(2)
        out[i:i + 2048] = np.argsort(d, axis=1, kind="stable")[:, :k]
    return out


def blur_near(X, v, w, k=5):
    on = w > 0
    out = v.copy()
    if on.any():
        out[on] = mix(v[on], v[nearest(X, X[on], k)].mean(1), w[on])
    return out


def smear(X, v, w, step):
    """Carry values along with the brush: each point takes on what lay one step behind it."""
    on = w > 0
    out = v.copy()
    if on.any() and np.linalg.norm(step) > 1e-12:
        out[on] = mix(v[on], v[nearest(X, X[on] - step, 1)[:, 0]], w[on])
    return out
