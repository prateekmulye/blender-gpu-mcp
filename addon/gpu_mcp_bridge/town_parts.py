"""Things a town is furnished with: a well, benches, carts, fences, the paving of a square. Plain arrays, no Blender calls.

Each stands on the ground at its origin with its front towards -Y, like a building."""

import math

import numpy as np

from .building_parts import UP, Kit, _shade

WOOD, DARK, STONE, IRON = np.array([0.15, 0.092, 0.054]), np.array([0.085, 0.052, 0.032]), np.array([0.29, 0.27, 0.235]), np.array([0.018, 0.018, 0.02])
# Half width, depth in front and behind, and height: what the thing fills, for checks and for keeping ways clear.
ROOM = {"well": (1.0, 1.0, 1.0, 2.7), "lamp": (0.2, 0.55, 0.2, 3.3), "bench": (0.8, 0.28, 0.28, 0.85), "chair": (0.24, 0.24, 0.26, 0.95), "table": (0.85, 0.42, 0.42, 0.76), "trough": (0.85, 0.3, 0.3, 0.55),
        "woodpile": (1.05, 0.3, 0.3, 1.1), "cart": (0.75, 2.3, 1.2, 1.2), "crates": (0.75, 0.4, 0.4, 1.0), "barrels": (0.75, 0.4, 0.4, 0.9), "planter": (1.4, 0.6, 0.6, 1.3), "gate": (0, 0.1, 0.1, 2.6)}
NOT_BLOCKING = ("gate", "paving")


def well(seed):
    k = Kit()
    for i in range(5):  # courses of the ring
        for j in range(12):
            a0, a1 = ((j + (i % 2) / 2 + q) * math.tau / 12 for q in (0.02, 0.98))
            w = np.linspace(a0, a1, 4)
            c = np.stack([np.cos(w), np.sin(w), 0 * w], -1)
            z0, z1 = i * 0.17 - (0.4 if i == 0 else 0), (i + 1) * 0.17 - 0.012
            tone = _shade(STONE, seed, "well", i, j, spread=0.4)
            g = 0.02 * (i == 4)
            k.sheet(np.stack([c * r + UP * z for r, z in ((0.92 + g, z0), (0.92 + g, z1), (0.62, z1), (0.62, z0))]), "masonry", tone, flip=True)
            for e, f in ((0, False), (-1, True)):
                q = [c[e] * r + UP * z for r, z in ((0.92 + g, z0), (0.92 + g, z1), (0.62, z1), (0.62, z0))]
                k.add(q, [(0, 1, 2, 3)[::-1] if f else (0, 1, 2, 3)], slot=k.m("masonry"), tint=tone)
    k.lathe((0, 0, 0), [0.1, 0.12], [0.64, 0.64], 24, "glass", (0.02, 0.03, 0.035))
    for x in (-0.78, 0.78):
        k.beam((x, 0, 0.8), (x, 0, 2.25), 0.13, 0.13, "timber", DARK)
        k.beam((x, -0.42, 1.98), (x, 0.42, 1.98), 0.09, 0.09, "timber", DARK)
    k.beam((-0.95, 0, 1.5), (0.95, 0, 1.5), 0.15, 0.15, "timber", WOOD)
    for a in np.linspace(-0.22, 0.22, 9):
        w = np.linspace(0, math.tau, 13)
        ring = np.stack([np.full(13, a), 0.095 * np.cos(w), 1.5 + 0.095 * np.sin(w)], -1)
        k.sheet(np.stack([ring - [0.024, 0, 0], ring + [0.024, 0, 0]]), "straw", (0.34, 0.27, 0.15))
    k.beam((0.95, 0, 1.5), (1.12, 0, 1.5), 0.04, 0.04, "gilt", IRON)
    k.beam((1.1, 0, 1.5), (1.1, 0.2, 1.3), 0.04, 0.04, "gilt", IRON)
    k.beam((0.1, -0.095, 1.5), (0.1, -0.095, 1.12), 0.02, 0.02, "straw", (0.34, 0.27, 0.15))
    k.lathe((0.1, -0.095, 0.84), [0, 0.02, 0.24, 0.26], [0.10, 0.11, 0.135, 0.13], 14, "board", WOOD)
    for s in (-1, 1):
        for i in range(5):  # boards of the little roof, lapped
            y0, y1 = s * (0.72 - i * 0.145), s * (0.72 - i * 0.145 - 0.175)
            z0, z1 = 1.86 + i * 0.105, 1.86 + i * 0.105 + 0.12
            for j in range(4):
                x0 = -1.05 + j * 0.525
                k.beam((x0 + 0.005, (y0 + y1) / 2, (z0 + z1) / 2), (x0 + 0.52, (y0 + y1) / 2, (z0 + z1) / 2), 0.20, 0.025, "board", _shade(WOOD, seed, "lid", s, i, j, spread=0.35), up=np.array([0, -s * (z1 - z0), abs(y1 - y0)]))
    k.beam((-1.08, 0, 2.44), (1.08, 0, 2.44), 0.1, 0.07, "timber", DARK)
    return k


def lamp(seed):
    """A post with a lantern hung from its arm. The glass is a material of its own, so it can be lit."""
    k = Kit()
    k.block(-0.14, 0.14, -0.14, 0.14, -0.3, 0.16, "masonry", STONE)
    k.beam((0, 0, 0.1), (0, 0, 3.05), 0.12, 0.12, "timber", DARK)
    k.beam((0, 0.12, 2.86), (0, -0.62, 2.86), 0.08, 0.09, "timber", DARK)
    k.beam((0, -0.03, 2.4), (0, -0.4, 2.82), 0.055, 0.06, "timber", DARK)
    y = -0.5
    k.beam((0, y, 2.83), (0, y, 2.68), 0.015, 0.015, "gilt", IRON)
    k.lathe((0, y, 2.28), [0.36, 0.38, 0.45, 0.47], [0.17, 0.165, 0.05, 0.02], 4, "gilt", IRON)
    k.lathe((0, y, 2.28), [0.0, 0.03], [0.13, 0.14], 4, "gilt", IRON)
    k.lathe((0, y, 2.28), [0.03, 0.36], [0.10, 0.115], 4, "glow", (1.0, 0.62, 0.26))
    for i in range(4):
        a = i * math.pi / 2
        c = np.array([math.cos(a), math.sin(a), 0]) * 0.125
        k.beam(np.array([0, y, 2.3]) + c, np.array([0, y, 2.65]) + c * 1.06, 0.018, 0.018, "gilt", IRON)
    return k


def bench(seed):
    k = Kit()
    for x in (-0.62, 0.62):
        k.block(x - 0.05, x + 0.05, -0.2, 0.2, -0.05, 0.4, "board", DARK)
    for i, y in enumerate((-0.125, 0.125)):
        k.beam((-0.8, y, 0.43), (0.8, y, 0.43), 0.24, 0.055, "board", _shade(WOOD * 1.2, seed, "bench", i))
    k.beam((-0.6, 0, 0.2), (0.6, 0, 0.2), 0.045, 0.09, "board", DARK)
    return k


def chair(seed):
    k = Kit()
    for x in (-0.18, 0.18):
        k.beam((x, -0.17, 0), (x, -0.17, 0.44), 0.042, 0.042, "timber", WOOD)
        k.beam((x, 0.17, 0), (x, 0.23, 0.95), 0.042, 0.042, "timber", WOOD)
        k.beam((x, -0.17, 0.18), (x, 0.18, 0.18), 0.026, 0.026, "timber", WOOD)
    k.block(-0.215, 0.215, -0.205, 0.2, 0.43, 0.465, "board", WOOD * 1.25)
    for z in (0.62, 0.75, 0.88):
        y = 0.17 + 0.06 * z / 0.95 + 0.004
        k.beam((-0.18, y, z), (0.18, y, z), 0.02, 0.065, "board", WOOD * 1.1)
    k.beam((-0.18, -0.17, 0.24), (0.18, -0.17, 0.24), 0.026, 0.026, "timber", WOOD)
    return k


def table(seed):
    k = Kit()
    for i in range(4):
        y = -0.315 + i * 0.21
        k.beam((-0.85, y, 0.735), (0.85, y, 0.735), 0.204, 0.045, "board", _shade(WOOD * 1.25, seed, "table", i))
    for x in (-0.68, 0.68):
        for y in (-0.3, 0.3):
            k.beam((x, y, 0), (x, y, 0.71), 0.08, 0.08, "timber", WOOD)
        k.beam((x, -0.3, 0.64), (x, 0.3, 0.64), 0.05, 0.1, "timber", WOOD)
    k.beam((-0.68, 0, 0.16), (0.68, 0, 0.16), 0.05, 0.07, "timber", WOOD)
    k.lathe((0.32, 0.08, 0.758), [0, 0.03, 0.14, 0.2, 0.23], [0.05, 0.075, 0.085, 0.045, 0.05], 16, "tile", (0.34, 0.16, 0.08))
    for x, y in ((0.02, -0.16), (-0.38, 0.12)):
        k.lathe((x, y, 0.758), [0, 0.02, 0.055], [0.04, 0.075, 0.09], 16, "board", WOOD * 1.7)
    return k


def trough(seed):
    k = Kit()
    k.block(-0.85, 0.85, -0.3, 0.3, 0.0, 0.14, "masonry", STONE)
    for x0, x1, y0, y1 in ((-0.85, 0.85, -0.3, -0.2), (-0.85, 0.85, 0.2, 0.3), (-0.85, -0.74, -0.2, 0.2), (0.74, 0.85, -0.2, 0.2)):
        k.block(x0, x1, y0, y1, 0.14, 0.52, "masonry", STONE * 1.06)
    k.block(-0.74, 0.74, -0.2, 0.2, 0.40, 0.42, "glass", (0.03, 0.045, 0.045))
    return k


def woodpile(seed):
    k, r = Kit(), 0.085
    for row in range(6):
        n = 12 - (row % 2)
        for i in range(n):
            x = (i - (n - 1) / 2) * 2 * r
            t = _shade(WOOD, seed, "log", row, i, spread=0.5)
            q = r * (0.86 + 0.13 * math.sin(row * 7.1 + i * 3.3))
            z = r + row * r * 1.74
            w = np.arange(8) * math.tau / 8
            ring = np.stack([x + q * np.cos(w), 0 * w, z + q * np.sin(w)], -1)
            a, b = ring + [0, -0.27, 0], ring + [0, 0.27, 0]
            j = np.arange(8)
            k.add(np.vstack([a, b]), np.stack([j, (j + 1) % 8, (j + 1) % 8 + 8, j + 8], -1), slot=k.m("timber"), tint=t)
            k.add(np.vstack([a, b]), [j, j[::-1] + 8], slot=k.m("board"), tint=np.array([0.42, 0.29, 0.16]) * (t.mean() / WOOD.mean()))
    for x in (-1.05, 1.05):
        k.beam((x, 0, 0), (x, 0, 1.08), 0.07, 0.07, "timber", DARK)
    return k


def cart(seed):
    k = Kit()
    z, c = 0.72, WOOD * 0.9
    for i in range(6):
        x = -0.5 + i * 0.2
        k.beam((x, -0.95, z), (x, 1.05, z), 0.19, 0.04, "board", _shade(c * 1.15, seed, "bed", i))
    for x in (-0.58, 0.58):
        k.beam((x, -2.25, z - 0.28), (x, -0.95, z - 0.05), 0.07, 0.08, "timber", c)
        k.beam((x, -1.0, z - 0.06), (x, 1.1, z - 0.06), 0.07, 0.08, "timber", c)
        for h in (0.14, 0.32):
            k.beam((x * 1.06, -0.95, z + h), (x * 1.06, 1.05, z + h), 0.025, 0.14, "board", _shade(c, seed, "side", x, h))
        for y in (-0.9, 0.05, 1.0):
            k.beam((x * 1.02, y, z), (x * 1.02, y, z + 0.42), 0.045, 0.045, "timber", c)
        # A wheel: rim, hub and spokes.
        wx, r = x * 1.28, 0.55
        w = np.linspace(0, math.tau, 25)
        rim = lambda q, d: np.stack([np.full(25, wx + d), 0.1 + q * np.cos(w), r + q * np.sin(w)], -1)
        k.sheet(np.stack([rim(r, -0.035), rim(r, 0.035), rim(r - 0.085, 0.035), rim(r - 0.085, -0.035), rim(r, -0.035)]), "timber", c, flip=True)
        for i in range(8):
            a = i * math.pi / 4
            k.beam((wx, 0.1, r), (wx, 0.1 + (r - 0.07) * math.cos(a), r + (r - 0.07) * math.sin(a)), 0.035, 0.045, "timber", c * 1.1, up=np.array([1.0, 0, 0]))
        k.beam((wx - 0.09, 0.1, r), (wx + 0.09, 0.1, r), 0.15, 0.15, "timber", c, chamfer=0.3)
    k.beam((-0.74, 0.1, 0.55), (0.74, 0.1, 0.55), 0.07, 0.07, "timber", DARK)
    k.beam((-0.58, -0.95, z + 0.2), (0.58, -0.95, z + 0.2), 0.03, 0.3, "board", c)
    # Straw, heaped: a grid with a rounded top.
    u, v = np.meshgrid(np.linspace(-0.55, 0.55, 12), np.linspace(-0.9, 1.0, 18), indexing="ij")
    h = z + 0.12 + 0.48 * np.clip(1 - (u / 0.56) ** 4, 0, 1) * np.clip(1 - ((v - 0.05) / 0.96) ** 4, 0, 1) + 0.05 * np.sin(u * 23 + v * 9) * np.sin(v * 17)
    k.sheet(np.stack([u, v, h], -1), "straw", (0.40, 0.29, 0.12), flip=False)
    # Something under the shafts, or it would tip.
    k.beam((-0.5, -2.1, 0), (-0.5, -2.1, z - 0.29), 0.06, 0.06, "timber", DARK)
    k.beam((0.5, -2.1, 0), (0.5, -2.1, z - 0.29), 0.06, 0.06, "timber", DARK)
    return k


def _crate(k, seed, x, y, z, w, h, t):
    tone = _shade(WOOD * 1.35, seed, "crate", x, y, z)
    c, s = math.cos(t), math.sin(t)
    at = lambda a, b, q: (x + a * c - b * s, y + a * s + b * c, z + q)
    n = 3
    for i in range(n):
        q = (i + 0.5) * h / n
        for a, b in (((-w, -w), (w, -w)), ((w, -w), (w, w)), ((w, w), (-w, w)), ((-w, w), (-w, -w))):
            k.beam(at(*a, q), at(*b, q), 0.022, h / n - 0.014, "board", tone * (0.92 + 0.08 * i))
    for a in (-w, w):
        for b in (-w, w):
            k.beam(at(a * 0.93, b * 0.93, 0), at(a * 0.93, b * 0.93, h), 0.05, 0.05, "board", tone * 0.85)
    for i in range(4):
        a = -w + (i + 0.5) * w / 2
        k.beam(at(a, -w, h), at(a, w, h), w / 2 - 0.01, 0.02, "board", tone * 1.05)


def crates(seed):
    k = Kit()
    _crate(k, seed, -0.38, 0.0, 0.0, 0.29, 0.5, 0.06)
    _crate(k, seed, 0.32, 0.05, 0.0, 0.27, 0.44, -0.12)
    _crate(k, seed, -0.34, 0.02, 0.51, 0.22, 0.36, 0.32)
    return k


def barrels(seed):
    k = Kit()
    for i, (x, y, r, h) in enumerate(((-0.36, 0.02, 0.3, 0.86), (0.34, 0.06, 0.27, 0.78))):
        zs = np.array([0, 0.08, 0.26, 0.5, 0.74, 0.92, 1.0]) * h
        rs = np.array([0.84, 0.89, 0.97, 1.0, 0.97, 0.89, 0.84]) * r
        k.lathe((x, y, 0), zs, rs, 18, "board", _shade(WOOD * 1.1, seed, "barrel", i))
        for q in (0.1, 0.3, 0.7, 0.9):
            w = np.interp(q * h, zs, rs) + 0.008
            k.lathe((x, y, 0), [q * h - 0.02, q * h + 0.02], [w, w], 18, "gilt", IRON * 1.6)
        k.lathe((x, y, h), [-0.03, 0.004], [r * 0.7, r * 0.7], 18, "board", WOOD * 1.3)
    return k


def planter(seed):
    """A raised stone bed with clipped green in it."""
    k = Kit()
    for x0, x1, y0, y1 in ((-1.4, 1.4, -0.6, -0.45), (-1.4, 1.4, 0.45, 0.6), (-1.4, -1.25, -0.45, 0.45), (1.25, 1.4, -0.45, 0.45)):
        k.block(x0, x1, y0, y1, -0.3, 0.5, "masonry", STONE * 1.1)
    k.block(-1.25, 1.25, -0.45, 0.45, -0.1, 0.4, "straw", (0.05, 0.035, 0.022))
    for i in range(3):
        x = -0.8 + i * 0.8
        a, b = np.meshgrid(np.linspace(0, math.tau, 25), np.linspace(-0.5, 1, 11) * math.pi / 2, indexing="ij")
        r = 0.42 * (1 + 0.07 * np.sin(a * 7 + i) * np.cos(b * 9) + 0.04 * np.sin(a * 13 + b * 11))
        g = np.stack([x + r * np.cos(a) * np.cos(b), r * np.sin(a) * np.cos(b), 0.62 + r * 1.2 * np.sin(b)], -1)
        k.sheet(g, "straw", np.array([0.045, 0.095, 0.022]) * (0.9 + 0.15 * i), flip=True)
    return k


def fence(seed, n):
    """Posts and rails along +X for n metres, starting at the origin."""
    k = Kit()
    m = max(1, round(n / 1.9))
    for i in range(m + 1):
        x = n * i / m
        k.beam((x, 0, -0.35), (x, 0, 1.15), 0.11, 0.11, "timber", _shade(DARK * 1.3, seed, "post", i))
        k.lathe((x, 0, 1.15), [0, 0.05], [0.075, 0.01], 4, "timber", DARK)
    for i in range(m):
        for j, z in enumerate((0.32, 0.65, 0.98)):
            a, b = n * i / m, n * (i + 1) / m
            k.beam((a, -0.05, z), (b, -0.05, z + 0.012 * ((i + j) % 3 - 1)), 0.035, 0.13, "board", _shade(WOOD, seed, "rail", i, j, spread=0.35))
    return k


def gate(seed, wide):
    """Two tall posts with a lintel over the way in, its leaves folded back."""
    k = Kit()
    for s in (-1, 1):
        x = s * wide / 2
        k.beam((x, 0, -0.4), (x, 0, 2.5), 0.2, 0.2, "timber", DARK * 1.2)
        k.beam((x, 0, 1.85), (x - s * 0.55, 0, 2.42), 0.09, 0.1, "timber", DARK * 1.2)
    k.beam((-wide / 2 - 0.35, 0, 2.55), (wide / 2 + 0.35, 0, 2.55), 0.2, 0.22, "timber", DARK * 1.2)
    return k


def gate_leaf(seed, long, hand):
    """One leaf, its origin at its hinge, lying along X. hand is 1 when it reaches towards +X."""
    k = Kit()
    for z in (0.22, 0.6, 0.98):
        k.beam((0.02 * hand, 0, z), (long * hand, 0, z), 0.035, 0.11, "board", WOOD)
    for x in (0.05, long - 0.04):
        k.beam((x * hand, 0, 0.12), (x * hand, 0, 1.1), 0.05, 0.08, "timber", WOOD * 0.9)
    k.beam((0.05 * hand, 0.02, 0.2), ((long - 0.05) * hand, 0.02, 1.0), 0.03, 0.09, "board", WOOD * 0.95)
    return k


def paving(seed, rect):
    """The floor of a square: slabs of its own in a border, small setts inside, hardly above the ground."""
    k = Kit()
    x0, y0, x1, y1 = rect
    b = 0.55
    k.block(x0 + b, x1 - b, y0 + b, y1 - b, -0.25, 0.03, "paving", STONE * 0.8)
    for lo, hi, across, a0, a1 in ((x0, x1, False, y0, y0 + b), (x0, x1, False, y1 - b, y1), (y0 + b, y1 - b, True, x0, x0 + b), (y0 + b, y1 - b, True, x1 - b, x1)):
        n = max(1, round((hi - lo) / 1.1))
        for i in range(n):
            u, v = lo + (hi - lo) * i / n + 0.006, lo + (hi - lo) * (i + 1) / n - 0.006
            t = _shade(STONE * 1.05, seed, "kerb", a0, across, i, spread=0.25)
            k.block(*((a0, a1, u, v) if across else (u, v, a0, a1)), -0.25, 0.045, "masonry", t)
    return k


MAKE = {"well": well, "lamp": lamp, "bench": bench, "chair": chair, "table": table, "trough": trough, "woodpile": woodpile, "cart": cart, "crates": crates, "barrels": barrels, "planter": planter}
