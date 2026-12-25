"""The figure of the people of an editable world, as plain arrays. Somebody 1.75 m tall who stands on z 0, faces -Y and lets
the arms hang. Everybody wears the same figure, and it is bent, colored and dressed for each.

`legs` says how much of a point goes with the thigh, the shin and the foot, and `arms` with the upper arm, the forearm and
the head; the rest goes with the trunk. `wear` has the number of the hair or thing a point belongs to (0 is worn by all),
and how bare the skin there is with short sleeves (1) or short trousers (2)."""

import math

import numpy as np

from . import people_steps as G
from .fauna_build import _outward, _tube

VERSION = 1
KNEE = G.ANKLE + G.SHIN
HIP = KNEE + G.THIGH
SHOULDER, ELBOW, WRIST, NECK = (0.178, 1.41), 1.13, 0.885, 1.5
SKIN, HAIR, TOP, LEGS, SHOE, TRIM = range(6)
MATS = ["person.skin", "person.hair", "person.top", "person.legs", "person.shoe", "person.trim"]
SHORT, LONG, BUN, CAP, PACK, BAG, PHONE = 1, 2, 3, 4, 11, 12, 21
WHITE, DARK = (1.0, 1.0, 1.0), (0.02, 0.02, 0.022)


def _ease(x, a, b):
    """0 at a and 1 at b, softly."""
    t = np.clip((np.asarray(x, float) - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


class _Figure:
    def __init__(self):
        self.co, self.legs, self.arms, self.wear, self.faces, self.slot, self.tint, self.n = [], [], [], [], [], [], [], 0

    def add(self, co, faces, slot, tint=WHITE, legs=(0, 0, 0), arms=(0, 0, 0), wear=0, bare=0):
        co = np.asarray(co, float)
        full = lambda v: np.array(np.broadcast_to(np.asarray(v, float), (len(co), 3)))
        self.co.append(co)
        self.legs.append(full(legs))
        self.arms.append(full(arms))
        self.wear.append(np.column_stack([np.full(len(co), float(wear)), np.broadcast_to(np.asarray(bare, float), len(co)), np.zeros(len(co))]))
        self.faces += [[int(i) + self.n for i in f] for f in faces]
        self.slot.append(np.broadcast_to(slot, len(faces)))
        self.tint.append(np.broadcast_to(np.asarray(tint, float), (len(faces), 3)))
        self.n += len(co)

    def loft(self, rings, slot, tint=WHITE, **more):
        co = rings.reshape(-1, 3)
        self.add(co, _outward(co, _tube(rings)), slot, tint, **more)

    def egg(self, at, half, slot, tint=WHITE, n=5, m=8, **more):
        a, b = np.linspace(0, math.pi, n + 1)[1:-1], np.arange(m) / m * math.tau
        r = np.stack([np.sin(a)[:, None] * np.cos(b), np.sin(a)[:, None] * np.sin(b), np.repeat(np.cos(a)[:, None], m, 1)], -1)
        self.loft(r * half + at, slot, tint, **more)

    def done(self):
        cat = lambda v: np.vstack(v).astype(np.float32)
        return {"co": cat(self.co), "loops": np.array([i for f in self.faces for i in f], np.int32), "sizes": np.array([len(f) for f in self.faces], np.int32), "slot": np.concatenate(self.slot).astype(np.int32),
                "tint": cat(self.tint), "legs": cat(self.legs), "arms": cat(self.arms), "wear": cat(self.wear), "mats": list(MATS), "smooth": True, "at": [0.0, 0.0, 0.0]}


def _stack(rows, m, fine=0.03, square=2.0):
    """Rings one above the other. rows: height, half width, front, back (as y), and the middle in x; with rings between them."""
    rows = np.array([(*r, 0.0)[:5] for r in rows], float)
    s = np.r_[0, np.cumsum(np.abs(np.diff(rows[:, 0])) + 0.25 * np.abs(np.diff(rows[:, 1])))]
    at = np.unique(np.concatenate([np.linspace(a, b, max(1, math.ceil((b - a) / fine)) + 1) for a, b in zip(s, s[1:])]))
    d = np.gradient(rows, s, axis=0)
    i = np.clip(np.searchsorted(s, at, "right") - 1, 0, len(s) - 2)
    h = (s[i + 1] - s[i])[:, None]
    u = (at - s[i])[:, None] / h
    a, b = rows[i], rows[i + 1]
    lo, hi = np.minimum(a, b), np.maximum(a, b)
    v = (2 * u ** 3 - 3 * u ** 2 + 1) * a + (u ** 3 - 2 * u ** 2 + u) * h * d[i] + (3 * u ** 2 - 2 * u ** 3) * b + (u ** 3 - u ** 2) * h * d[i + 1]
    v = np.clip(v, lo - 0.004, hi + 0.004)
    v[:, 0] = a[:, 0] + (b[:, 0] - a[:, 0]) * u[:, 0]
    t = np.arange(m) / m * math.tau
    c, q = (np.sign(f(t)) * np.abs(f(t)) ** (2 / square) for f in (np.cos, np.sin))
    z, wide, front, back, mid = (v[:, k][:, None] for k in range(5))
    return np.stack([mid + wide * c, (front + back) / 2 + (back - front) / 2 * q, np.broadcast_to(z, (len(v), m))], -1)


def _mirror(add):
    for side in (1, -1):
        add(side)


HEAD = ((1.518, 0.012, -0.084, -0.058), (1.524, 0.032, -0.097, -0.02), (1.54, 0.049, -0.101, 0.03), (1.565, 0.06, -0.099, 0.058), (1.59, 0.067, -0.097, 0.075), (1.62, 0.071, -0.094, 0.087),
        (1.65, 0.0735, -0.095, 0.094), (1.68, 0.073, -0.093, 0.094), (1.705, 0.067, -0.083, 0.086), (1.728, 0.053, -0.06, 0.068), (1.743, 0.033, -0.031, 0.042), (1.75, 0.01, -0.004, 0.014))


def _skull(z, t):
    """The surface of the head at a height, in a direction (0 is the side, a quarter turn back)."""
    rows = np.array(HEAD)
    z = np.clip(z, rows[3, 0], rows[-1, 0])
    wide, front, back = (np.interp(z, rows[:, 0], rows[:, k]) for k in (1, 2, 3))
    return np.stack([wide * np.cos(t), (front + back) / 2 + (back - front) / 2 * np.sin(t)], -1)


def _head(b):
    top = (0, 0, 1)
    r = _stack(HEAD, 26, 0.0105)
    x, z = r[..., 0], r[..., 2]
    face = np.clip(-(r[..., 1] + 0.02) / 0.06, 0, 1)
    bump = lambda x0, z0, sx, sz: np.exp(-((x - x0) / sx) ** 2 - ((z - z0) / sz) ** 2) * face
    ridge = np.where(z > 1.594, np.exp(-((z - 1.594) / 0.03) ** 2), np.exp(-((z - 1.594) / 0.008) ** 2)) * np.exp(-(x / 0.0125) ** 2) * face
    out = 0.026 * ridge + 0.004 * bump(0, 1.568, 0.02, 0.009) + 0.006 * bump(0, 1.532, 0.02, 0.012)
    for s in (1, -1):
        out = out - 0.011 * bump(s * 0.031, 1.636, 0.016, 0.011) + 0.003 * bump(s * 0.036, 1.606, 0.018, 0.012)
    r[..., 1] -= out
    n, m = r.shape[:2]
    f = _tube(r)
    mid = r.reshape(-1, 3)[[q[0] for q in f]]
    lips = (np.abs(mid[:, 2] - 1.568) < 0.006) & (np.abs(mid[:, 0]) < 0.019) & (mid[:, 1] < -0.07)
    b.add(r.reshape(-1, 3), _outward(r.reshape(-1, 3), f), SKIN, np.where(lips[:, None], (0.86, 0.66, 0.63), WHITE), arms=top)
    neck = _stack([(1.43, 0.058, -0.045, 0.075), (1.49, 0.054, -0.05, 0.066), (1.53, 0.053, -0.056, 0.062), (1.57, 0.052, -0.058, 0.064)], 18)
    b.loft(neck, SKIN, arms=np.column_stack([0 * neck[..., 2].ravel()] * 2 + [_ease(neck[..., 2].ravel(), 1.45, 1.56)]))

    def side(s):
        b.egg((s * 0.031, -0.0775, 1.636), (0.0125, 0.0105, 0.0062), TRIM, (0.62, 0.6, 0.58), arms=top)
        b.egg((s * 0.0305, -0.0838, 1.636), (0.006, 0.0052, 0.0058), TRIM, (0.03, 0.018, 0.012), arms=top)
        b.egg((s * 0.0755, 0.006, 1.622), (0.009, 0.017, 0.029), SKIN, arms=top)
        b.egg((s * 0.032, -0.0905, 1.6535), (0.016, 0.005, 0.0028), HAIR, arms=top)
    _mirror(side)


def _scalp(front, temple, back, thick, wear, slot=HAIR, tint=WHITE, m=22, rows=8, fall=0.0):
    """Hair over the skull, down to a line that is front, temple and back high."""
    t = np.arange(m) / m * math.tau
    s = np.sin(t)  # -1 in front, 1 behind
    line = np.where(s < 0, temple + (front - temple) * _ease(-s, 0.35, 0.8), temple + (back - temple) * _ease(s, 0.0, 0.45))
    u = np.linspace(0, 1, rows)[:, None]
    z = line + (1.749 - line) * u ** 0.85
    xy = _skull(z, np.broadcast_to(t, z.shape))
    mid = np.array([0.0, 0.0])
    away = xy - mid
    away /= np.maximum(np.linalg.norm(away, axis=-1, keepdims=True), 1e-6)
    grow = thick * np.minimum(1, 0.35 + 3 * u) * np.where(s < 0, 1.0, 1.15)
    low = np.clip((1.6 - z) / 0.16, 0, 1)
    out = xy + away * (grow + fall * low)[..., None]
    skin = np.concatenate([np.concatenate([xy - away * 0.01, (line)[None, :, None] * np.ones((rows, 1, 1))], -1)[:1], np.concatenate([out, (z + thick * u ** 2)[..., None]], -1)])
    return skin, {"slot": slot, "tint": tint, "arms": (0, 0, 1), "wear": wear}


def _hair(b):
    for skin, more in (_scalp(1.704, 1.63, 1.545, 0.016, SHORT), _scalp(1.7, 1.47, 1.42, 0.02, LONG, fall=0.012, rows=11), _scalp(1.708, 1.64, 1.56, 0.011, BUN), _scalp(1.69, 1.655, 1.6, 0.013, CAP, TOP)):
        b.loft(skin, **more)
    b.egg((0, 0.115, 1.675), (0.036, 0.034, 0.036), HAIR, n=6, m=10, arms=(0, 0, 1), wear=BUN)
    skin, more = _scalp(1.66, 1.62, 1.55, 0.007, CAP)  # hair under the cap
    b.loft(skin, **more)
    t = np.linspace(math.pi, math.tau, 13)
    inner, outer = np.column_stack([0.074 * np.cos(t), 0.09 * np.sin(t) - 0.0, np.full(13, 1.69)]), np.column_stack([0.07 * np.cos(t), 0.09 * np.sin(t) - 0.066 * np.abs(np.sin(t)) ** 0.7, 1.69 - 0.016 * np.abs(np.sin(t))])
    top = np.concatenate([inner, outer])
    f = [[i, i + 1, i + 14, i + 13] for i in range(12)]
    co = np.concatenate([top, top - [0, 0, 0.005]])
    rim = [*range(13), *range(25, 12, -1)]
    f += [[k + 26 for k in q[::-1]] for q in f] + [[a, a + 26, c + 26, c] for a, c in zip(rim, rim[1:] + rim[:1])]
    b.add(co, _outward(co, f), TOP, (0.8, 0.8, 0.8), arms=(0, 0, 1), wear=CAP)


def _trunk(b):
    top = _stack([(0.862, 0.162, -0.108, 0.116), (0.85, 0.18, -0.125, 0.131), (0.87, 0.183, -0.128, 0.134), (0.95, 0.176, -0.12, 0.129), (1.03, 0.163, -0.111, 0.11), (1.1, 0.158, -0.11, 0.1), (1.2, 0.167, -0.119, 0.108), (1.29, 0.177, -0.124, 0.115),
                  (1.35, 0.18, -0.114, 0.115), (1.4, 0.177, -0.096, 0.106), (1.435, 0.155, -0.078, 0.094), (1.462, 0.112, -0.066, 0.084), (1.484, 0.072, -0.06, 0.077), (1.505, 0.063, -0.058, 0.073), (1.505, 0.056, -0.05, 0.066)], 24, 0.04, 2.35)
    z = top[..., 2].ravel()
    x = top[..., 0].ravel()
    low = 0.85 * _ease(z, 0.99, 0.86) * _ease(np.abs(x), -0.01, 0.05)  # the hem goes with the thighs, or they would show through
    b.loft(top, TOP, legs=np.column_stack([low, 0 * z, 0 * z]))
    seat = _stack([(0.795, 0.04, -0.035, 0.045), (0.81, 0.11, -0.07, 0.09), (0.85, 0.15, -0.095, 0.11), (0.92, 0.163, -0.1, 0.114), (1.0, 0.155, -0.095, 0.1)], 18, 0.06, 2.2)
    b.loft(seat, LEGS)


def _leg(b, s):
    x = s * G.HIP
    r = _stack([(0.985, 0.05, -0.06, 0.07, x), (0.95, 0.08, -0.09, 0.105, x), (0.88, 0.089, -0.095, 0.112, x), (0.8, 0.086, -0.09, 0.1, x), (0.7, 0.077, -0.083, 0.083, x), (0.58, 0.066, -0.073, 0.069, x), (KNEE, 0.061, -0.068, 0.062, x),
                (0.42, 0.059, -0.06, 0.07, x), (0.33, 0.057, -0.056, 0.072, x), (0.2, 0.052, -0.052, 0.06, x), (0.085, 0.052, -0.058, 0.054, x), (0.082, 0.044, -0.048, 0.046, x)], 14, 0.045)
    z = r[..., 2].ravel()
    thigh, shin = _ease(z, 0.99, 0.86), _ease(z, KNEE + 0.06, KNEE - 0.06)
    b.loft(r, LEGS, legs=np.column_stack([thigh * (1 - shin), shin, 0 * z]), bare=2 * _ease(z, KNEE + 0.05, KNEE + 0.03))
    sock = _stack([(0.05, 0.03, -0.035, 0.04, x), (0.08, 0.035, -0.042, 0.042, x), (0.14, 0.035, -0.037, 0.04, x)], 12)
    b.loft(sock, SHOE, (0.25, 0.25, 0.25), legs=(0, 1, 0))
    # the shoe, from the heel to the toe
    y = [0.074, 0.07, 0.055, 0.03, 0.0, -0.03, -0.06, -0.09, -0.11, -0.125, -0.14, -0.16, -0.18, -0.195, -0.203]
    wide = [0.016, 0.028, 0.035, 0.037, 0.037, 0.037, 0.039, 0.043, 0.046, 0.047, 0.047, 0.044, 0.036, 0.024, 0.01]
    high = [0.05, 0.075, 0.092, 0.1, 0.103, 0.1, 0.088, 0.073, 0.065, 0.06, 0.056, 0.05, 0.043, 0.035, 0.026]
    rings, sole = [], 0.022
    for a, w, h in zip(y, wide, high):
        g = 0.013 * _ease(a, -0.13, -0.2) + 0.005 * _ease(a, 0.05, 0.074)
        w2 = w * (0.55 if h > 0.085 else 0.5)
        half = [(0.0, g), (w * 0.9, g), (w + 0.003, g + 0.004), (w + 0.003, max(g + 0.008, sole)), (w - 0.002, sole + 0.002), (w * 0.98, min(h, sole + 0.02)), (max(w2, w * 0.8 if h < 0.04 else w2), h * 0.93), (0.0, h)]
        ring = half + [(-p, q) for p, q in half[-2:0:-1]]
        rings.append([(x + p, a, q) for p, q in ring])
    rings = np.array(rings)
    f = _tube(rings)
    col = np.array([i % 14 for i in range(len(f) - 2)])
    lower = np.isin(col, (0, 1, 2, 3, 10, 11, 12, 13))
    tint = np.where(np.r_[lower, True, True][:, None], (0.62, 0.6, 0.56), WHITE)
    co = rings.reshape(-1, 3)
    b.add(co, _outward(co, f), SHOE, tint, legs=(0, 0, 1))


def _arm(b, s):
    x = s * SHOULDER[0]
    r = _stack([(1.452, 0.02, -0.02, 0.034, x - s * 0.046), (1.445, 0.045, -0.042, 0.054, x - s * 0.026), (1.42, 0.055, -0.053, 0.062, x - s * 0.01), (1.38, 0.056, -0.057, 0.061, x - s * 0.001), (1.33, 0.053, -0.054, 0.056, x), (1.24, 0.048, -0.05, 0.05, x),
                (ELBOW, 0.043, -0.044, 0.047, x), (1.05, 0.042, -0.046, 0.042, x), (0.96, 0.036, -0.041, 0.035, x), (WRIST + 0.012, 0.0265, -0.033, 0.029, x), (WRIST + 0.008, 0.021, -0.028, 0.024, x)], 12, 0.042)
    z = r[..., 2].ravel()
    upper, fore = _ease(z, 1.47, 1.36), _ease(z, ELBOW + 0.05, ELBOW - 0.05)
    b.loft(r, TOP, arms=np.column_stack([upper * (1 - fore), fore, 0 * z]), bare=_ease(z, 1.235, 1.225))
    low = (0, 1, 0)
    inward = -s
    hand = [(0.93, 0.02, -0.026, 0.022, 0.0), (0.88, 0.02, -0.028, 0.024, 0.0), (0.85, 0.021, -0.036, 0.03, 0.001), (0.82, 0.018, -0.045, 0.036, 0.003), (0.79, 0.016, -0.046, 0.036, 0.005), (0.76, 0.014, -0.043, 0.033, 0.011),
            (0.73, 0.012, -0.036, 0.029, 0.021), (0.71, 0.009, -0.026, 0.022, 0.031), (0.702, 0.004, -0.012, 0.012, 0.035)]
    b.loft(_stack([(*q[:4], x + inward * q[4]) for q in hand], 10, 0.025, 2.4), SKIN, arms=low)
    thumb = [(0.852, 0.01, -0.036, -0.012, 0.004), (0.83, 0.0115, -0.052, -0.026, 0.01), (0.8, 0.0105, -0.062, -0.04, 0.018), (0.775, 0.009, -0.065, -0.046, 0.024), (0.766, 0.004, -0.06, -0.051, 0.026)]
    b.loft(_stack([(*q[:4], x + inward * q[4]) for q in thumb], 6, 0.03), SKIN, arms=low)


def _things(b):
    r = _stack([(0.99, 0.09, 0.115, 0.2), (0.995, 0.125, 0.105, 0.235), (1.1, 0.14, 0.098, 0.262), (1.25, 0.138, 0.106, 0.255), (1.38, 0.122, 0.1, 0.225), (1.43, 0.09, 0.1, 0.18), (1.437, 0.05, 0.11, 0.15)], 22, 0.05, 3.2)
    b.loft(r, TRIM, (0.09, 0.1, 0.12), wear=PACK)
    pocket = _stack([(1.03, 0.08, 0.235, 0.268), (1.035, 0.1, 0.22, 0.287), (1.17, 0.1, 0.22, 0.292), (1.18, 0.08, 0.235, 0.27)], 16, 0.06, 3.2)
    b.loft(pocket, TRIM, (0.06, 0.067, 0.08), wear=PACK)

    def strap(s):
        path = np.array([(0.1, 0.112, 1.05), (0.13, 0.105, 1.1), (0.115, 0.116, 1.4), (0.112, 0.06, 1.463), (0.11, -0.02, 1.462), (0.112, -0.088, 1.42), (0.12, -0.122, 1.34), (0.135, -0.121, 1.22), (0.155, -0.075, 1.12), (0.165, 0.01, 1.07), (0.14, 0.1, 1.05)]) * [s, 1, 1]
        _band(b, path, 0.02, (0.05, 0.055, 0.065), PACK)
    _mirror(strap)
    bag = _stack([(0.72, 0.03, -0.12, 0.13, -0.255), (0.725, 0.045, -0.14, 0.15, -0.255), (0.85, 0.043, -0.135, 0.145, -0.25), (0.95, 0.034, -0.125, 0.135, -0.24), (0.955, 0.02, -0.11, 0.12, -0.24)], 18, 0.05, 3.5)
    b.loft(bag, TRIM, (0.2, 0.09, 0.04), wear=BAG)
    path = np.array([(-0.24, -0.09, 0.94), (-0.195, -0.115, 1.03), (-0.1, -0.128, 1.17), (0.02, -0.132, 1.31), (0.1, -0.1, 1.415), (0.115, -0.02, 1.462), (0.115, 0.06, 1.462), (0.09, 0.118, 1.39), (0.0, 0.128, 1.25), (-0.11, 0.12, 1.1), (-0.2, 0.128, 1.0), (-0.24, 0.1, 0.94)])
    _band(b, path, 0.017, (0.12, 0.05, 0.025), BAG)
    s = -1  # the right hand holds the phone
    c = np.array([s * SHOULDER[0] + 0.03, -0.02, 0.77])
    q = np.array([[a, d, e] for a in (-1, 1) for d in (-1, 1) for e in (-1, 1)], float) * (0.0045, 0.036, 0.074) + c
    f = _outward(q, [[0, 1, 3, 2], [4, 6, 7, 5], [0, 4, 5, 1], [2, 3, 7, 6], [0, 2, 6, 4], [1, 5, 7, 3]])
    b.add(q, f, TRIM, DARK, arms=(0, 1, 0), wear=PHONE)


def _band(b, path, half, tint, wear):
    """A flat strap along a way over the trunk."""
    t = np.linspace(0, len(path) - 1, 2 * (len(path) - 1) + 1)
    p = np.column_stack([np.interp(t, np.arange(len(path)), path[:, k]) for k in range(3)])
    p[1:-1] = (p[:-2] + 2 * p[1:-1] + p[2:]) / 4
    d = np.gradient(p, axis=0)
    out = p - np.column_stack([0.25 * p[:, 0], np.full(len(p), 0.0), np.clip(p[:, 2], 0, 1.39)])
    side = np.cross(d, out)
    side /= np.linalg.norm(side, axis=1)[:, None]
    out = np.cross(side, d)
    out /= np.linalg.norm(out, axis=1)[:, None]
    r = np.stack([p + side * half + out * 0.004, p - side * half + out * 0.004, p - side * half - out * 0.005, p + side * half - out * 0.005], 1)
    b.loft(r, TRIM, tint, wear=wear)


def person():
    b = _Figure()
    _head(b)
    _hair(b)
    _trunk(b)
    for s in (1, -1):
        _leg(b, s)
        _arm(b, s)
    _things(b)
    return b.done()
