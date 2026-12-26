"""Meshes for the parts of a building, as plain arrays, from the numbers in building_math.

Walls, doors and windows are made in the frame of their own wall: x along it, y
into the building, z up from the storey's floor. Each part says where it stands
and which way it is turned, so a window can be slid along its wall and a door
leaf, whose origin is its hinge, opened by turning it about Z. No Blender calls."""

import math

import numpy as np

from . import building_math as B
from .editable_math import rand, stream_key
from .editable_parts import Soup

UP = np.array([0, 0, 1.0])


def _grain(mat, upright):
    """Wood is two materials, so that its grain runs along each piece whichever way that stands."""
    return mat + "_upright" if upright and mat in ("timber", "board", "oak") else mat


class Kit(Soup):
    """A mesh under construction. Materials are named; only those used end up in it."""

    def __init__(self):
        super().__init__([])
        self.flags = []  # for each face whether light should run round it, as on a cushion

    def add(self, co, faces, slot=0, tint=(1, 1, 1), smooth=False):
        super().add(co, faces, slot=slot, tint=tint)
        self.flags.append(np.full(len(self.sizes[-1]), smooth))

    def done(self, smooth=False, at=(0, 0, 0)):
        return super().done(smooth=np.concatenate(self.flags) if any(f.any() for f in self.flags) else smooth, at=at)

    def m(self, name):
        if name not in self.mats:
            self.mats.append(name)
        return self.mats.index(name)

    def block(self, x0, x1, y0, y1, z0, z1, mat, tint):
        mat = _grain(mat, z1 - z0 > max(x1 - x0, y1 - y0))
        self.box(((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2), ((x1 - x0) / 2, 0, 0), (0, (y1 - y0) / 2, 0), (0, 0, (z1 - z0) / 2), slot=self.m(mat), tint=tint)

    def beam(self, a, b, wide, tall, mat, tint, up=UP, chamfer=0.12):
        """A timber from a to b with its long edges taken off, so that they catch the light."""
        a, b = np.asarray(a, float), np.asarray(b, float)
        d = b - a
        n = np.linalg.norm(d)
        if n < 1e-6:
            return
        d /= n
        mat = _grain(mat, abs(d[2]) > 0.7)
        s = np.cross(d, up)
        if np.linalg.norm(s) < 1e-6:
            s = np.array([1.0, 0, 0]) if abs(d[0]) < 0.9 else np.array([0, 1.0, 0])
        s /= np.linalg.norm(s)
        t = np.cross(s, d)
        w, h, c = wide / 2, tall / 2, min(wide, tall) * chamfer
        ring = np.array([(w - c, -h), (w, -h + c), (w, h - c), (w - c, h), (-w + c, h), (-w, h - c), (-w, -h + c), (-w + c, -h)])
        off = s * ring[:, :1] + t * ring[:, 1:]
        i = np.arange(8)
        j = (i + 1) % 8
        self.add(np.vstack([a + off, b + off]), np.stack([i, i + 8, j + 8, j], -1), slot=self.m(mat), tint=tint)
        self.add(np.vstack([a + off, b + off]), [i, i[::-1] + 8], slot=self.m(mat), tint=tint)

    def lathe(self, at, zs, rs, sides, mat, tint):
        """A round thing standing at a place: heights and radii from bottom to top."""
        mat = _grain(mat, True)
        w = np.arange(sides) * math.tau / sides
        c = np.stack([np.cos(w), np.sin(w), 0 * w], -1)
        at = np.asarray(at, float)
        co = np.vstack([at + c * r + UP * z for z, r in zip(zs, rs)])
        n = len(zs)
        i, k = (v.ravel() for v in np.meshgrid(np.arange(n - 1), np.arange(sides), indexing="ij"))
        q = (k + 1) % sides
        self.add(co, np.stack([i * sides + k, i * sides + q, (i + 1) * sides + q, (i + 1) * sides + k], -1), slot=self.m(mat), tint=tint)
        self.add(np.vstack([co[:sides], co[-sides:]]), [np.arange(sides)[::-1], np.arange(sides) + sides], slot=self.m(mat), tint=tint)

    def sheet(self, grid, mat, tint, flip=False):
        """A grid of points as faces. tint may hold one colour for every face."""
        n, k = grid.shape[:2]
        i, j = (v.ravel() for v in np.meshgrid(np.arange(n - 1), np.arange(k - 1), indexing="ij"))
        f = np.stack([i * k + j, (i + 1) * k + j, (i + 1) * k + j + 1, i * k + j + 1], -1)
        self.add(grid.reshape(-1, 3), f[:, ::-1] if flip else f, slot=self.m(mat), tint=tint)


def _shade(c, *names, spread=0.22, n=None):
    """A colour a little lighter or darker, the same each time for the same name."""
    r = rand(stream_key(*names), np.arange(n or 1))
    out = np.asarray(c, float) * (1 - spread / 2 + spread * r)[:, None]
    return out if n else out[0]


# ---------------------------------------------------------------- walls

def _panel(k, xs, zs, thick, holes, mat, tint, inner, lining=None):
    """A wall with holes as one closed shell: no doubled faces and no seams between its pieces."""
    xs = np.unique(np.round([*xs, *(v for h in holes for v in h[:2])], 5))
    zs = np.unique(np.round([*zs, *(v for h in holes for v in h[2:])], 5))
    mx, mz = (xs[1:] + xs[:-1]) / 2, (zs[1:] + zs[:-1]) / 2
    solid = np.ones((len(mx), len(mz)), bool)
    for x0, x1, z0, z1 in holes:
        solid[np.ix_((mx > x0) & (mx < x1), (mz > z0) & (mz < z1))] = False
    X, Z = np.meshgrid(xs, zs, indexing="ij")
    n = len(zs)
    co = np.vstack([np.stack([X.ravel(), np.full(X.size, y), Z.ravel()], -1) for y in (0, thick)])
    far = X.size
    i, j = np.nonzero(solid)
    a, b, c, d = i * n + j, (i + 1) * n + j, (i + 1) * n + j + 1, i * n + j + 1
    faces = [np.stack([a, b, c, d], -1), np.stack([a, d, c, b], -1) + far]
    colour = [np.tile(tint, (len(i), 1)), np.tile(inner, (len(i), 1))]
    pad = np.pad(solid, 1)
    for di, dj, p, q in ((-1, 0, d, a), (1, 0, b, c), (0, -1, a, b), (0, 1, c, d)):
        open_ = ~pad[i + 1 + di, j + 1 + dj]
        faces.append(np.stack([p, p + far, q + far, q], -1)[open_])
        colour.append(np.tile(tint, (int(open_.sum()), 1)))
    slot = np.full(sum(len(f) for f in faces), k.m(mat))
    if lining:  # the side towards the room may be of something else
        slot[len(i):2 * len(i)] = k.m(lining)
    k.add(co, np.vstack(faces), slot=slot, tint=np.vstack(colour))


SKIN = {"plaster": "wall", "lattice": "wall", "brick": "brick", "stone": "masonry", "plank": "board", "adobe": "adobe", "panel": "panel"}
COAT = {"thatch": "straw", "sheet": "sheet", "plate": "panel"}  # what a covering is made of where it is not tiles
BARE = ("masonry", "plain")  # walls that carry themselves and show no frame


def _finished(k, finish):
    """The same mesh in other materials, where a way of building has its own for wood, stone or tiles."""
    if not any(m in finish for m in k.mats):
        return k
    slot, tint = np.concatenate(k.slot), np.vstack(k.tint).copy()
    names, to = [], np.zeros(len(k.mats), int)
    for i, m in enumerate(k.mats):
        new = finish.get(m, m)
        new, colour = new if isinstance(new, tuple) else (new, None)
        here = slot == i
        if colour is not None and here.any():  # another hue, as light or dark against the rest as it was
            grey = tint[here] @ [0.2126, 0.7152, 0.0722]
            tint[here] = np.asarray(colour) * np.clip(grey / max(float(np.median(grey)), 1e-4), 0.6, 1.4)[:, None]
        if new not in names:
            names.append(new)
        to[i] = names.index(new)
    k.mats, k.slot, k.tint = names, [to[slot]], [tint]
    return k


PROUD = 0.004  # what is let into a wall stands this far out of it, so that no two faces lie in one plane


def _under_roof(p, side, st, out):
    """How far a moulding that reaches out from the head of a wall has to come down to stay under the roof."""
    form = dict(p.roofs()).get("roof")
    if st < p.storeys - 1 or not form or p.stack:
        return 0.0
    a, c = p.half(st)
    x = np.array([-a - out, a + out, 0.0, 0.0, -a - out, a + out, a + out, -a - out])
    y = np.array([0.0, 0.0, -c - out, c + out, -c - out, -c - out, c + out, c + out])
    return float(np.clip(p.plate - (form.under(x, y) - THICK).min() + 0.01, 0.0, 0.6))


def wall(p, side, st):
    """One wall of one storey, with its holes."""
    s, k = p.s, Kit()
    half, _out, x, ks = p.side(side, st)
    holes = [h for i in range(len(ks)) if (h := p.opening(side, st, i))]
    rects = [(h["at"] - h["w"] / 2, h["at"] + h["w"] / 2, h["lo"], h["hi"]) for h in holes]
    c = p.colors["wall"]
    end = half if side in ("front", "back") else half - p.thick
    inner = np.array([0.55, 0.47, 0.36]) if s["walls"] != "plank" else c * 1.15
    if s["walls"] == "plank":
        # Upright boards, cut round the holes, over a thin backing that closes the gaps.
        _panel(k, (-end, end), (0, p.high), 0.05, rects, "board", c * 0.35, inner)
        w = 0.19
        n = int(math.ceil(end / w))
        for i in range(-n, n):
            x0, x1 = max(i * w, -end), min((i + 1) * w, end)
            if x1 - x0 < 0.03:
                continue
            cuts = [(z0, z1) for a, b, z0, z1 in rects if a < x1 - 0.02 and b > x0 + 0.02]
            tone, z = _shade(c, p.seed, "board", side, st, i, spread=0.5), 0.0
            for z0, z1 in [*sorted(cuts), (p.high - PROUD, p.high)]:
                if z0 - z > 0.03:
                    k.block(x0 + 0.006, x1 - 0.006, -0.026 - 0.008 * (i % 2), 0.0, z, z0, "board", tone)
                z = z1
        return k
    _panel(k, (-end, end), (0, p.high), p.thick, rects, SKIN[s["walls"]], c, inner, "lime" if p.inside else None)
    if s["frame"] == "plain":  # wooden lintels let into the wall
        for a, b, _z0, z1 in rects:
            k.block(a - 0.22, b + 0.22, -0.035, 0.04, z1 - PROUD, z1 + 0.17, "timber", p.colors["wood"])
    if s["frame"] == "masonry":
        t = p.colors["trim"]
        for a, b, z0, z1 in rects:
            k.block(a - 0.13, b + 0.13, -0.035, 0.03, z1 - PROUD, z1 + 0.24, "masonry", t)
            k.block(a - 0.03, b + 0.03, -0.055, -0.03, z1 + 0.05, z1 + 0.27, "masonry", t * 1.06)
            if z0 > 0.05:
                k.block(a - 0.12, b + 0.12, -0.10, 0.05, z0 - 0.11, z0 + PROUD, "masonry", t)
        z = p.high - _under_roof(p, side, st, 0.10)
        k.block(-half - 0.05, half + 0.05, -0.06, 0.02, z - 0.16, z - 0.02, "masonry", t)
        k.block(-half - 0.09, half + 0.09, -0.10, 0.02, z - 0.07, z, "masonry", t * 1.05)
        if st == 0:
            k.block(-half - 0.05, half + 0.05, -0.05, 0.02, 0.0, 0.001, "masonry", t)
        if p.full:  # quoins
            for sgn in (-1, 1):
                for i in range(int(p.high / 0.34)):
                    long = 0.42 if i % 2 else 0.26
                    k.block(*sorted((sgn * (half + 0.03), sgn * (half - long))), -0.032, 0.0, i * 0.34 + 0.012, (i + 1) * 0.34 - 0.012, "masonry", _shade(t, p.seed, "quoin", side, st, sgn, i, spread=0.16))
    return k


def _rib(k, lo, hi, outline, tint):
    """An upright rib: outline(d) is its plan where it stands d out of the wall."""
    up = min(0.24, (hi - lo) / 3)
    rings = [[(*xy, z) for xy in outline(d)] for z, d in ((lo, 0.03), (lo + up, 0.17), (hi - up, 0.17), (hi, 0.03))]
    n, m = len(rings[0]), len(rings)
    co, slot = [v for r in rings for v in r], k.m("timber")
    k.add(co, [range(n - 1, -1, -1), range((m - 1) * n, m * n)], slot=slot, tint=tint)
    k.add(co, [(i * n + j, i * n + (j + 1) % n, i * n + n + (j + 1) % n, i * n + n + j) for i in range(m - 1) for j in range(n)], slot=slot, tint=tint)


def timbers(p, side, st):
    """What carries a wall of one storey and shows on it: sill, head, posts and braces, or a tie beam between columns."""
    s, k = p.s, Kit()
    half, _o, x, ks = p.side(side, st)
    c, w = p.colors["wood"], s["post"]
    key = (p.seed, "timber", side, st)
    if s["frame"] == "columns":
        for z, tall, deep, over in ((p.high - 0.62, 0.2, 0.16, 0.3), (p.high - 0.13, 0.26, 0.22, 0.38), (0.1, 0.2, 0.15, 0.0)):
            k.beam((-half - over, 0, z), (half + over, 0, z), deep, tall, "timber", _shade(c, *key, z))
        zs = p.high - 0.375
        for i in range(len(ks)):
            a, b = x[i] + w / 2, x[i + 1] - w / 2
            k.block(a, b, -0.03, 0.03, zs - 0.15, zs + 0.13, "wall", p.colors["wall"])
            n = max(2, round((b - a) / 0.42))
            for q in range(1, n):
                k.block(a + (b - a) * q / n - 0.022, a + (b - a) * q / n + 0.022, -0.05, 0.05, zs - 0.15, zs + 0.13, "timber", c)
        return k
    y = -0.035 if s["walls"] != "plank" else -0.045
    deep = 0.13
    if s["walls"] == "open":
        k.beam((-half, 0, p.high - w), (half, 0, p.high - w), w * 1.1, w * 1.5, "timber", c)
        return k
    for z, tall in ((w * 0.55, w * 1.1), (p.high - w * 0.6, w * 1.2)):
        k.beam((-half - 0.02, y + deep / 2, z), (half + 0.02, y + deep / 2, z), deep, tall, "timber", _shade(c, *key, z), chamfer=0.07)
    lo, hi = w * 1.1, p.high - w * 1.2
    if s["frame"] in ("steel", "ribs"):  # a post at every bay line and a rail over every opening, and nothing slanted
        for i in range(len(x)):
            px = np.clip(x[i], -half + w / 2, half - w / 2)
            if s["frame"] == "steel":  # two flanges with a web between them
                k.block(px - w / 2, px + w / 2, y - 0.045, y - 0.03, lo, hi, "timber", c)
                k.block(px - 0.012, px + 0.012, y - 0.03, 0.0, lo, hi, "timber", c * 0.8)
            elif 0 < i < len(x) - 1:  # a rib that tapers outwards, and runs into the band above and below it
                _rib(k, lo - 0.03, hi + 0.03, lambda d, px=px: [(px - w / 2, 0.0), (px - w * 0.28, -d), (px + w * 0.28, -d), (px + w / 2, 0.0)], c)
            elif side in ("front", "back"):  # one bent rib round the corner, for both walls
                q = 1 if i else -1
                _rib(k, lo - 0.03, hi + 0.03, lambda d, q=q: [(q * u, v) for u, v in ((half - w, 0.0), (half - w * 0.78, -d), (half + d * 0.4, -d), (half + d, -d * 0.4), (half + d, w * 0.78), (half, w))][::q], c)
        for i in range(len(ks)):
            h = p.opening(side, st, i)
            if h and h["hi"] + 0.1 < hi and s["frame"] == "steel":
                k.block(h["at"] - h["w"] / 2 - 0.12, h["at"] + h["w"] / 2 + 0.12, y - 0.03, 0.02, h["hi"] - PROUD, h["hi"] + 0.11, "timber", c)
        return k
    for i in range(len(x)):
        px = np.clip(x[i], -half + w / 2, half - w / 2)
        k.beam((px, y + deep / 2, lo), (px, y + deep / 2, hi), w, deep, "timber", _shade(c, *key, "post", i), up=np.array([0, 1.0, 0]), chamfer=0.07)
    if s["walls"] == "plank":
        return k
    for i, n in enumerate(ks):
        h, a, b = p.opening(side, st, i), x[i] + w / 2, x[i + 1] - w / 2
        thin = w * 0.82
        if h is None:
            r = B._chance(p.seed, p.id, "brace", side, st, n)
            mid = (lo + hi) / 2
            if r < 0.45:
                k.beam((a, y + deep / 2, lo), (b, y + deep / 2, hi), thin, deep * 0.9, "timber", _shade(c, *key, "b", i), up=np.array([0, 1.0, 0]), chamfer=0.07)
            else:
                k.beam((a, y + deep / 2, mid), (b, y + deep / 2, mid), deep * 0.95, thin, "timber", _shade(c, *key, "m", i), chamfer=0.07)
                for u, v, q in ((a, (a + b) / 2, 1), (b, (a + b) / 2, -1)):
                    k.beam((u, y + deep / 2, lo), (v, y + deep / 2, mid), thin, deep * 0.85, "timber", _shade(c, *key, "x", i, q), up=np.array([0, 1.0, 0]), chamfer=0.07)
            continue
        l, r = h["at"] - h["w"] / 2 - thin / 2 + PROUD, h["at"] + h["w"] / 2 + thin / 2 - PROUD
        if l - a > thin * 0.4:
            for u in (l, r):
                k.beam((u, y + deep / 2, lo if h["kind"] != "door" else 0), (u, y + deep / 2, hi), thin, deep * 0.95, "timber", _shade(c, *key, "j", i, u), up=np.array([0, 1.0, 0]), chamfer=0.07)
        for z in ([h["hi"] + thin / 2 - PROUD] if h["hi"] + thin < hi else []) + ([h["lo"] - thin / 2 + PROUD] if h["lo"] > lo + thin else []):
            k.beam((a, y + deep / 2, z), (b, y + deep / 2, z), deep * 0.9, thin, "timber", _shade(c, *key, "r", i, z), chamfer=0.07)
        if h["kind"] == "window" and h["lo"] > 0.75 and n in (ks[0], ks[-1]) and len(ks) > 1:
            q = 1 if n == ks[0] else -1  # the end bays lean into the corner posts
            u, v = (a, l - thin / 2) if q == 1 else (b, r + thin / 2)
            if abs(v - u) > 0.25:
                k.beam((v, y + deep / 2, lo), (u, y + deep / 2, hi), thin * 0.9, deep * 0.85, "timber", _shade(c, *key, "k", i), up=np.array([0, 1.0, 0]), chamfer=0.07)
    if s["inset"] < 0 and st > 0 and side in ("front", "back"):  # joist ends under a storey that steps out
        n = max(2, round(2 * half / 0.45))
        for q in range(n + 1):
            u = -half + 0.09 + (2 * half - 0.18) * q / n
            k.beam((u, -0.05, -0.1), (u, 0.35, -0.1), 0.12, 0.17, "timber", _shade(c, *key, "joist", q))
    return k


def frieze(p, side, tall):
    """The strip of wall behind the brackets."""
    k = Kit()
    half, _o, _x, _k = p.side(side, p.storeys - 1)
    end = half - 0.1 if p.twin and side in ("left", "right") else half  # there are no brackets in front of the corner then
    k.block(-end, end, 0.0, 0.1, 0, tall, "wall", p.colors["wall"])
    if p.s["frame"] not in BARE:
        k.beam((-half - 0.1, 0.02, tall - 0.24), (half + 0.1, 0.02, tall - 0.24), 0.2, 0.18, "timber", p.colors["wood"])
    return k


def column(p, storey, tall):
    """A round post on a stone, with a stack of brackets under the eave."""
    k, r, c = Kit(), p.s["post"] / 2, p.colors["wood"]
    zs = np.array([0, 0.02, 0.1, 0.17])
    k.lathe((0, 0, 0), zs, r * np.array([1.75, 1.8, 1.7, 1.3]), 20, "masonry", p.colors["stone"] * 1.05)
    h = np.array([0.17, 0.3, tall * 0.5, tall - 0.3, tall - 0.28, tall - 0.1])
    k.lathe((0, 0, 0), h, r * np.array([1.04, 1.02, 1.0, 0.93, 0.93, 0.93]), 24, "timber", c)
    k.lathe((0, 0, 0), [tall - 0.34, tall - 0.33, tall - 0.29, tall - 0.28], r * np.array([0.95, 1.04, 1.04, 0.95]), 24, "gilt", p.colors["trim"])
    return k


def bracket(p, corner):
    """Blocks and arms that carry the eave, in front of the wall (towards -y). A corner one reaches both ways."""
    k, c, t = Kit(), p.colors["wood"], p.colors["wood"] * 0.75
    k.block(-0.2, 0.2, -0.2, 0.2, 0.0, 0.14, "timber", t)
    reach = min(p.s["eave"] * 0.32, 0.72)
    dirs = [np.array([0, -1.0, 0])] if not corner else [np.array([0, -1.0, 0]), np.array([1.0, 0, 0]) * corner, np.array([corner, -1.0, 0]) / math.sqrt(2)]
    for lv in range(2):
        z, out = 0.21 + lv * 0.22, reach * (lv + 1) / 2
        for d in dirs:
            g = 1.0 if abs(d).max() == 1 else math.sqrt(2)
            k.beam(-d * 0.25 + UP * z, d * out * g + UP * z, 0.13, 0.15, "timber", c)
            k.beam(d * out * g * 0.98 + UP * z, d * (out * g + 0.02) + UP * z, 0.10, 0.11, "gilt", p.colors["trim"])
        side = np.array([1.0, 0, 0])
        for y in (0, -out) if not corner else (0,):
            w = 0.42 + 0.16 * lv
            k.beam(side * -w + UP * z + [0, y, 0], side * w + UP * z + [0, y, 0], 0.12, 0.14, "timber", c)
            for q in (-1, 0, 1):
                k.block(q * w * 0.86 - 0.085, q * w * 0.86 + 0.085, y - 0.085, y + 0.085, z + 0.07, z + 0.17, "timber", t)
    return k


# ---------------------------------------------------------------- doors and windows

def _grid(k, x0, x1, z0, z1, nx, nz, y, bar, mat, tint, deep=0.03):
    for i in range(1, nx):
        x = x0 + (x1 - x0) * i / nx
        k.block(x - bar / 2, x + bar / 2, y - deep / 2, y + deep / 2, z0, z1, mat, tint)
    for i in range(1, nz):
        z = z0 + (z1 - z0) * i / nz
        k.block(x0, x1, y - deep * 0.45, y + deep * 0.45, z - bar / 2, z + bar / 2, mat, tint)


def _rim(k, x0, x1, z0, z1, w, y0, y1, mat, tint, sill=True):
    k.block(x0, x0 + w, y0, y1, z0, z1, mat, tint)
    k.block(x1 - w, x1, y0, y1, z0, z1, mat, tint)
    k.block(x0 + w, x1 - w, y0, y1, z1 - w, z1, mat, tint)
    if sill:
        k.block(x0 + w, x1 - w, y0, y1, z0, z0 + w, mat, tint)


def _pane(k, x0, x1, z0, z1, y, lit, tag):
    """Glass, with a warm room behind it where a lamp is on."""
    k.block(x0, x1, y - 0.004, y + 0.004, z0, z1, "glass", (0.03, 0.036, 0.04))
    if lit > 0:
        r = float(rand(stream_key("lamp", *tag), 0))
        k.block(x0, x1, y + 0.05, y + 0.054, z0, z1, "glow", np.array([1.0, 0.50 + 0.1 * r, 0.17 + 0.09 * r]) * (0.55 + 0.6 * r) * lit)


def _round(k, z, rings, mat, tint, n=32):
    """A round thing that faces out of the wall, about a middle z up: radii and depths, one ring after the other."""
    a = np.arange(n) * math.tau / n
    co = np.vstack([np.stack([r * np.cos(a), np.full(n, y), z + r * np.sin(a)], -1) for r, y in rings])
    i, j = (v.ravel() for v in np.meshgrid(np.arange(len(rings) - 1), np.arange(n), indexing="ij"))
    q = (j + 1) % n
    k.add(co, np.stack([i * n + j, i * n + q, (i + 1) * n + q, (i + 1) * n + j], -1), slot=k.m(mat), tint=tint)


def _disc(k, z, r, y, mat, tint, n=32):
    a = np.arange(n) * math.tau / n
    co = np.stack([r * np.cos(a), np.full(n, y), z + r * np.sin(a)], -1)
    k.add(np.vstack([co, co + [0, 0.008, 0]]), [range(n), range(2 * n - 1, n - 1, -1)], slot=k.m(mat), tint=tint)


def _porthole(p, k, w, t, y0, deep, lit, tag):
    """A round pane in a bolted plate that fills the square hole, held by a raised ring. The plate is plain: seams on it would not meet those of the wall."""
    c, trim = p.colors["wall"], p.colors["trim"]
    r, n, z = min(w, t / 2) * 0.86, 32, t / 2
    a = np.arange(n) * math.tau / n
    ca, sa = np.cos(a), np.sin(a)
    out = 1 / np.maximum(np.abs(ca) / w, np.abs(sa) / z)
    j = np.arange(n)
    for y, way in ((y0, 1), (deep, -1)):  # the plate, seen from both sides
        co = np.vstack([np.stack([out * ca, np.full(n, y), z + out * sa], -1), np.stack([r * ca, np.full(n, y), z + r * sa], -1)])
        f = np.stack([j, (j + 1) % n, (j + 1) % n + n, j + n], -1)
        k.add(co, f[:, ::way], slot=k.m("enamel"), tint=c * 0.9)
    co = np.vstack([np.stack([out * ca, np.full(n, y), z + out * sa], -1) for y in (y0, 0.01)])  # its edge, back to the wall
    k.add(co, np.stack([j, j + n, (j + 1) % n + n, (j + 1) % n], -1), slot=k.m("enamel"), tint=c * 0.9)
    _round(k, z, [(r, y0), (r, deep)], "enamel", c * 0.8)
    for x in (-1, 1):
        for v in (0.06, t - 0.06):
            k.block(x * (w - 0.06) - 0.016, x * (w - 0.06) + 0.016, y0 - 0.012, y0, v - 0.016, v + 0.016, "enamel", c * 0.6)
    _round(k, z, [(r * 1.13, y0), (r * 1.11, y0 - 0.05), (r * 1.0, y0 - 0.06), (r * 0.94, y0 - 0.02), (r * 0.94, y0 + 0.07)], "enamel", trim)
    for i in range(8):
        u = (i + 0.5) * math.tau / 8
        at = (r * 1.06 * math.cos(u), y0 - 0.058, z + r * 1.06 * math.sin(u))
        k.block(at[0] - 0.013, at[0] + 0.013, at[1] - 0.012, at[1], at[2] - 0.013, at[2] + 0.013, "enamel", trim * 0.6)
    _disc(k, z, r * 0.95, y0 + 0.05, "glass", (0.03, 0.036, 0.04))
    if lit > 0:
        q = float(rand(stream_key("lamp", *tag), 0))
        _disc(k, z, r * 0.95, y0 + 0.1, "glow", np.array([1.0, 0.78 + 0.1 * q, 0.55 + 0.15 * q]) * (0.5 + 0.4 * q) * lit)


def window(p, side, st, h):
    """A window in its hole. The origin is the middle of its sill, on the face of the wall."""
    s, k, w, t = p.s, Kit(), h["w"] / 2, h["hi"] - h["lo"]
    wood, trim, deep = p.colors["wood"], p.colors["trim"], max(p.thick, 0.1)
    tag = (p.seed, p.id, side, st, h["k"])
    lit = p.b["lit"] if s["walls"] == "lattice" or B._chance("lit", *tag) < 0.3 + 0.7 * p.b["lit"] else 0
    if p.inside:  # the lamps are in the rooms now, and daylight comes in through the panes
        lit = 0
    kit = h["kit"]
    if kit == "lattice":
        ink = p.colors["door"]
        _rim(k, -w, w, 0, t, 0.09, -0.05, 0.07, "timber", wood)
        n = max(1, round(2 * w / 0.95))
        for i in range(n):
            a, b = -w + 0.09 + (2 * w - 0.18) * i / n, -w + 0.09 + (2 * w - 0.18) * (i + 1) / n
            _rim(k, a, b, 0.09, t - 0.09, 0.05, -0.02, 0.04, "board", ink)
            _grid(k, a + 0.05, b - 0.05, 0.14, t - 0.14, max(2, round((b - a) / 0.19)), max(2, round(t / 0.24)), 0.0, 0.022, "board", ink)
        paper = np.array([0.80, 0.70, 0.52])
        if lit:
            k.block(-w + 0.09, w - 0.09, 0.028, 0.034, 0.09, t - 0.09, "glow", np.array([1.0, 0.56, 0.22]) * 0.9 * lit)
        else:
            k.block(-w + 0.09, w - 0.09, 0.028, 0.034, 0.09, t - 0.09, "paper" if p.inside else "wall", paper)
        if h["lo"] > 0.3:
            k.block(-w + PROUD, w - PROUD, -0.03, 0.05, -h["lo"] + 0.2 + PROUD, 0, "board", wood * 0.7)
            for i in range(n + 1):
                x = -w + 0.045 + (2 * w - 0.09) * i / n
                k.block(x - 0.045, x + 0.045, -0.05, 0.06, -h["lo"] + 0.2, 0, "timber", wood)
        return k
    if kit == "porthole":
        _porthole(p, k, w, t, -0.012, deep, lit, tag)
        return k
    y = min(deep * 0.45, 0.13) if kit != "deep" else deep * 0.6
    frame = trim if s["frame"] == "masonry" else wood
    if kit == "grid":  # many small panes between thin bars
        frame = p.colors["trim"]
        _rim(k, -w, w, 0, t, 0.05, y - 0.04, y + 0.04, "enamel", frame)
        nx, nz = max(2, round(2 * w / 0.42)), max(2, round(t / 0.42))
        _grid(k, -w + 0.05, w - 0.05, 0.05, t - 0.05, nx, nz, y, 0.026, "enamel", frame, 0.04)
        _pane(k, -w + 0.05, w - 0.05, 0.05, t - 0.05, y, lit, tag)
        k.block(-w - 0.08, w + 0.08, -0.08, y, -0.07, 3 * PROUD, "masonry", p.colors["stone"])
        return k
    _rim(k, -w, w, 0, t, 0.06, y - 0.05, y + 0.05, "board", frame)
    if kit == "sash":
        for z0, z1, off in ((0.06, t / 2 + 0.02, 0.0), (t / 2 - 0.02, t - 0.06, -0.03)):
            _rim(k, -w + 0.06, w - 0.06, z0, z1, 0.045, y + off - 0.018, y + off + 0.018, "board", frame)
            _grid(k, -w + 0.105, w - 0.105, z0 + 0.045, z1 - 0.045, 3, 2, y + off, 0.02, "board", frame, 0.025)
            _pane(k, -w + 0.105, w - 0.105, z0 + 0.045, z1 - 0.045, y + off, lit, tag)
        return k
    n = 2 if kit != "shop" else max(2, round(2 * w / 0.7))
    for i in range(n):
        a, b = -w + 0.06 + (2 * w - 0.12) * i / n, -w + 0.06 + (2 * w - 0.12) * (i + 1) / n
        _rim(k, a, b, 0.06, t - 0.06, 0.045, y - 0.025, y + 0.02, "board", frame)
        _grid(k, a + 0.045, b - 0.045, 0.105, t - 0.105, 2 if b - a > 0.4 else 1, 3, y, 0.018, "board", frame, 0.022)
        _pane(k, a + 0.045, b - 0.045, 0.105, t - 0.105, y, lit, tag)
    k.block(-w - 0.08, w + 0.08, -0.09, y, -0.05, 3 * PROUD, "board", frame)
    if kit == "shutter" or s["shutters"]:
        c = p.colors["door"] if s["shutters"] else p.colors["wall"] * 1.15
        _half, _out, x, ks = p.side(side, st)
        i = ks.index(h["k"])
        for sgn, room in ((-1, h["at"] - x[i]), (1, x[i + 1] - h["at"])):
            x0 = sgn * (w + 0.02)
            q = min(w * 0.98, room - w - 0.03) / 3  # in a narrow bay they are narrower, so that they do not hang into the next one
            if q < 0.04:
                continue
            for i in range(3):
                a, b = sorted((x0 + sgn * i * q, x0 + sgn * ((i + 1) * q - 0.012)))
                k.block(a, b, -0.085, -0.055, 0.0, t, "board", _shade(c, *tag, sgn, i, spread=0.2))
            for z in (t * 0.2, t * 0.8):
                a, b = sorted((x0 + sgn * 0.02, x0 + sgn * (3 * q - 0.03)))
                k.block(a, b, -0.105, -0.085, z - 0.04, z + 0.04, "board", c * 0.8)
    if s["shutters"] and side == "front" and p.full and p.s["walls"] == "plaster":  # a box of flowers on the sill
        k.block(-w, w, -0.27, -0.09, -0.2, -0.03, "board", wood * 1.5)
        r = rand(stream_key("box", *tag), np.arange(46)[:, None], np.arange(5)[None])
        for q in r:
            at = np.array([-w + 0.04 + (2 * w - 0.08) * q[0], -0.25 + 0.14 * q[1], -0.02 + 0.16 * q[2]])
            u, v = np.array([math.cos(q[3] * 6.3), math.sin(q[3] * 6.3), 0.4]) * 0.05, np.array([-math.sin(q[3] * 6.3), math.cos(q[3] * 6.3), 0.5]) * 0.05
            green = q[4] < 0.55
            k.add([at - u, at - v, at + u, at + v], [(0, 1, 2, 3)], slot=k.m("wall"), tint=(0.05, 0.12, 0.025) if green else (0.62, 0.06, 0.05) if q[4] < 0.8 else (0.8, 0.5, 0.45))
    return k


def door(p, h):
    """The part of a door that stays: jambs, head and threshold, and whatever hangs over it."""
    k, w, t, s = Kit(), h["w"] / 2, h["hi"], p.s
    c, trim = p.colors["wood"], p.colors["trim"]
    deep = max(p.thick, 0.12)
    frame = trim if s["frame"] == "masonry" or h["kit"] == "hatch" else c
    if h["kit"] == "hatch":  # a raised ring round the opening, its corners cut off
        def outline(g):  # from foot to foot over the top; g is how far it stands from the opening
            e = g * 1.5
            half = [(-w - g, 0.0), (-w - g, t + g - e), (-w - g + e / 2, t + g - e / 2), (-w - g + e, t + g)] if g else [(-w, 0.0), (-w, t / 2), (-w, t), (-w / 2, t)]
            return np.array(half + [(-x, z) for x, z in half[::-1]])
        steps_ = [(0.16, 0.0), (0.16, -0.09), (0.064, -0.09), (0.064, -0.14), (0, -0.14), (0, -0.03)]
        pts = np.vstack([np.column_stack([o[:, 0], np.full(8, y), o[:, 1]]) for g, y in steps_ for o in [outline(g)]])
        for i in range(len(steps_) - 1):
            j = np.arange(7)
            k.add(pts, np.stack([j + 8 * i, j + 8 + 8 * i, j + 9 + 8 * i, j + 1 + 8 * i], -1), slot=k.m("enamel"), tint=trim * (1.0 if i < 2 else 0.8))
    k.block(-w, -w + 0.07, -0.03, deep, 0, t, "timber", frame)
    k.block(w - 0.07, w, -0.03, deep, 0, t, "timber", frame)
    k.block(-w + 0.07, w - 0.07, -0.03, deep, t - 0.08, t, "timber", frame)
    k.block(-w, w, -0.12, deep, -0.02, 0.025, "masonry" if s["frame"] == "masonry" else "timber", p.colors["stone"] if s["frame"] == "masonry" else c * 0.8)
    if h["kit"] == "panel":  # a small hood on two brackets
        k.block(-w - 0.28, w + 0.28, -0.5, 0, t + 0.2, t + 0.28, "masonry", trim)
        k.block(-w - 0.34, w + 0.34, -0.56, 0, t + 0.28, t + 0.36, "masonry", trim * 1.05)
        for q in (-1, 1):
            k.block(q * (w + 0.12) - 0.06, q * (w + 0.12) + 0.06, -0.38, 0, t - 0.02, t + 0.2, "masonry", trim * 0.95)
            k.block(q * (w + 0.12) - 0.06, q * (w + 0.12) + 0.06, -0.2, 0, t - 0.2, t - 0.02, "masonry", trim * 0.95)
    elif h["kit"] == "plank" and not p.porch and p.high > t + 0.75 or h["kit"] == "plank" and p.storeys > 1 and not p.porch:  # a little tiled roof on struts
        out, rise = 0.75, 0.42
        for q in (-1, 1):
            u = q * (w + 0.12)
            k.beam((u, 0, t + 0.12), (u, -out, t + 0.12), 0.08, 0.1, "timber", c)
            k.beam((u, 0, t - 0.4), (u, -out * 0.8, t + 0.1), 0.07, 0.08, "timber", c)
            v = 0.045
            a, b = np.array([q * (w + 0.38), 0, t + 0.14]), np.array([0, 0, t + 0.16 + rise])
            n = 5
            for i in range(n):
                e0, e1 = a + (b - a) * i / n, a + (b - a) * min((i + 1.12) / n, 1)
                m = 7
                for j in range(m):
                    y0, y1 = 0.0 - (out + 0.12) * j / m, 0.0 - (out + 0.12) * (j + 1) / m
                    lift = UP * v
                    face = [e0 + lift + [0, y0, 0], e0 + lift + [0, y1, 0], e1 + [0, y1, 0.012], e1 + [0, y0, 0.012]]
                    low = [e0 + [0, y0, 0], e0 + [0, y1, 0]]
                    tone = _shade(p.colors["roof"], "hood", q, i, j, spread=0.5)
                    f = [(0, 1, 2, 3), (4, 5, 1, 0)]
                    k.add([*face, *low], f if q < 0 else [r[::-1] for r in f], slot=k.m("tile"), tint=tone)
            k.add([a, b, b + [0, -out - 0.12, 0], a + [0, -out - 0.12, 0]], [(0, 1, 2, 3)] if q > 0 else [(3, 2, 1, 0)], slot=k.m("timber"), tint=c)
            k.beam(a + [0, -out - 0.1, 0.0], b + [0, -out - 0.1, 0.0], 0.05, 0.12, "timber", c)
    return k


def leaves(h):
    """How a door opens: for each leaf the hinge, the width, and which way it turns (1 is anticlockwise from above)."""
    w = h["w"] / 2 - 0.07
    if h["kit"] in ("barn", "lattice"):
        out = -1 if h["kit"] == "barn" else 1  # a barn door swings out, clear of what is stored inside
        return [(-w, w - 0.004, out), (w, w - 0.004, -out)]
    if h["w"] > 1.5:  # a wide doorway of any kind has two
        return [(-w, w - 0.004, 1), (w, w - 0.004, -1)]
    return [(-w, 2 * w - 0.004, 1)]


def leaf(p, h, n):
    """A door leaf. Its origin is the hinge, it lies along +x (or -x for the right-hand one), and its foot is just off the floor."""
    k = Kit()
    hinge, w, _way = leaves(h)[n]
    q = 1 if hinge < 0 else -1
    t = h["hi"] - 0.09
    c, z0 = p.colors["door"], 0.03
    tag = (p.seed, p.id, "leaf", n)
    y0, y1 = -0.028, 0.022

    def blk(a, b, *rest):
        k.block(*sorted((q * a, q * b)), *rest)
    if h["kit"] == "lattice":
        _rim(k, *sorted((0.0, q * w)), z0, t, 0.06, y0, y1, "board", c)
        low = z0 + (t - z0) * 0.27
        blk(0.06, w - 0.06, y0, y1, low - 0.03, low + 0.03, "board", c)
        blk(0.06, w - 0.06, -0.012, 0.01, z0 + 0.06, low - 0.03, "board", p.colors["wood"] * 0.8)
        a, b = sorted((q * 0.06, q * (w - 0.06)))
        _grid(k, a, b, low + 0.03, t - 0.06, max(2, round(w / 0.17)), max(2, round((t - low) / 0.2)), -0.008, 0.02, "board", c)
        lit = 0 if p.inside else p.b["lit"]
        k.block(a, b, 0.012, 0.016, low + 0.03, t - 0.06, "glow" if lit else "paper" if p.inside else "wall", np.array([1.0, 0.56, 0.22]) * 0.9 * lit if lit else (0.80, 0.70, 0.52))
    elif h["kit"] == "panel":
        top = t - 0.42 if t > 2.2 else t
        blk(0, w, y0 + 0.012, y1 - 0.012, z0, top, "board", c)
        for a, b in ((0, 0.11), (w / 2 - 0.05, w / 2 + 0.05), (w - 0.11, w)):
            blk(a, b, y0, y1, z0, top, "board", c)
        for a, b in ((z0, z0 + 0.2), (z0 + 0.85, z0 + 1.0), (top - 0.12, top)):
            blk(0.11, w - 0.11, y0 + 0.001, y1 - 0.001, a, b, "board", c)
        if top < t:
            _rim(k, *sorted((0.0, q * w)), top + 0.02, t, 0.045, y0, y1, "board", p.colors["trim"])
            _pane(k, *sorted((q * 0.045, q * (w - 0.045))), top + 0.065, t - 0.045, 0, 0 if p.inside else p.b["lit"], tag)
    elif h["kit"] == "steel":  # a flat leaf with two stiffening plates and a small wired pane
        lo, hi = t * 0.62, t * 0.62 + 0.42
        for a, b, z, e in ((0, w, z0, lo), (0, w, hi, t), (0, w * 0.3, lo, hi), (w * 0.7, w, lo, hi)):
            blk(a, b, y0 + 0.006, y1 - 0.006, z, e, "enamel", c)
        _pane(k, *sorted((q * w * 0.3, q * w * 0.7)), lo, hi, 0, 0 if p.inside else p.b["lit"], tag)
        for y in ((y0, y0 + 0.006), (y1 - 0.006, y1)):
            blk(0.06, w - 0.06, *y, z0 + 0.02, z0 + 0.3, "sheet", (0.42, 0.42, 0.41))
            blk(0.1, w - 0.1, *y, z0 + 0.42, lo - 0.12, "enamel", c * 1.15)
    elif h["kit"] == "hatch":  # a thick leaf with a raised field, bolts along its edge and a wheel
        blk(0, w, y0 - 0.02, y1 + 0.02, z0, t, "enamel", c)
        for y in ((y0 - 0.045, y0 - 0.02), (y1 + 0.02, y1 + 0.045)):
            for a, b in ((z0 + 0.14, t * 0.45), (t * 0.62, t - 0.14)):
                blk(0.13, w - 0.13, *y, a, b, "enamel", c * 1.12)
        y0, y1 = y0 - 0.045, y1 + 0.045
        a = np.linspace(0, math.tau, 25)
        for y in (y0 - 0.05, y1 + 0.05):
            mid = np.array([q * w / 2, y, t * 0.535])
            k.tube(mid + np.stack([0.15 * np.cos(a), 0 * a, 0.15 * np.sin(a)], -1), np.full(25, 0.014), 8, cap=False, slot=k.m("gilt"), tint=(0.35, 0.36, 0.38))
            for u in (0, math.pi / 3, 2 * math.pi / 3):
                d = np.array([math.cos(u), 0, math.sin(u)]) * 0.15
                k.beam(mid - d, mid + d, 0.018, 0.018, "gilt", (0.35, 0.36, 0.38))
            k.beam(mid, mid * [1, 0, 1], 0.04, 0.04, "gilt", (0.35, 0.36, 0.38))
        return k
    else:
        m = max(3, round(w / 0.17))
        for i in range(m):
            blk(w * i / m + (0.004 if i else 0), w * (i + 1) / m, y0 + 0.004, y1, z0, t, "board", _shade(c, *tag, i, spread=0.35))
        if h["kit"] == "barn":
            for a, b in ((z0 + 0.12, z0 + 0.28), (t - 0.3, t - 0.14), ((z0 + t) / 2 - 0.08, (z0 + t) / 2 + 0.08)):
                blk(0.0, w, y0 - 0.03, y0 + 0.004, a, b, "board", c * 0.72)
            for a, b in ((z0 + 0.28, (z0 + t) / 2 - 0.08), ((z0 + t) / 2 + 0.08, t - 0.3)):
                k.beam((q * 0.07, y0 - 0.012, a), (q * (w - 0.07), y0 - 0.012, b), 0.12, 0.03, "board", c * 0.72, up=np.array([0, 1.0, 0]), chamfer=0.05)
        for z in (z0 + 0.36, t - 0.4) if h["kit"] == "plank" else ():
            blk(0.0, w * 0.72, y0 - 0.006, y0 + 0.004, z - 0.022, z + 0.022, "gilt", (0.02, 0.02, 0.022))
    hand = q * (w - 0.07)
    if h["kit"] != "lattice":
        for y in (y0 - 0.05, y1 + 0.05):
            k.lathe((hand, y, 0), [1.0, 1.02, 1.12, 1.14], [0.012, 0.016, 0.016, 0.012], 8, "gilt", (0.05, 0.045, 0.04) if h["kit"] != "panel" else (0.55, 0.36, 0.1))
        k.block(hand - 0.01, hand + 0.01, y0 - 0.05, y1 + 0.05, 1.06, 1.08, "gilt", (0.05, 0.045, 0.04))
    return k


# ---------------------------------------------------------------- base, steps, floors

def _uncut(p, rect):
    """A floor in the pieces that are left once the stair has come up through it."""
    if not p.inside or not p.inside.stair:
        return [rect]
    from . import room_parts
    return room_parts.around(rect, room_parts.well(p))


def base(p):
    """The plinth, going on down into the ground so that uneven land never shows a gap, and the floors."""
    k, s = Kit(), p.s
    a, f, b = p.platform()
    c, z = p.colors["stone"], p.floor
    deep = -1.2
    if z > 0:
        k.block(-a, a, -f, b, deep, z - 0.13, "masonry", c)
        lip = 0.07 if z > 0.3 else 0.03
        # The rim is laid in slabs, so its joints show.
        for x0, x1, y0, y1, along in ((-a - lip, a + lip, -f - lip, -f + 0.42, 0), (-a - lip, a + lip, b - 0.42, b + lip, 0), (-a - lip, -a + 0.42, -f + 0.42, b - 0.42, 1), (a - 0.42, a + lip, -f + 0.42, b - 0.42, 1)):
            lo, hi = (x0, x1) if not along else (y0, y1)
            n = max(1, round((hi - lo) / 1.25))
            for i in range(n):
                u, v = lo + (hi - lo) * i / n + 0.004, lo + (hi - lo) * (i + 1) / n - 0.004
                tone = _shade(c * 1.12, p.seed, "slab", x0, y0, i, spread=0.2)
                k.block(*((u, v, y0, y1) if not along else (x0, x1, u, v)), z - 0.13, z, "masonry", tone)
        k.block(-a + 0.42, a - 0.42, -f + 0.42, b - 0.42, z - 0.13, z - 0.005, "timber" if s["frame"] != "masonry" else "masonry", p.colors["wood"] * 0.8 + 0.03)
    for st in range(1, p.storeys):
        x, y = p.half(st)
        t = p.thick if s["walls"] != "plank" else 0.05
        grow = 0 if p.inset >= 0 else -p.inset
        for x0, y0, x1, y1 in _uncut(p, (-x + t * 0.5, -y + t * 0.5, x - t * 0.5, y - t * 0.5)):
            k.block(x0, x1, y0, y1, z + st * p.high - 0.14, z + st * p.high - 0.005, "timber", p.colors["wood"] * 0.9 + 0.03)
        for x0, y0, x1, y1 in _uncut(p, (-x, -y, x, y)) if grow else ():
            k.block(x0, x1, y0, y1, z + st * p.high - 0.06, z + st * p.high - 0.002, "timber", p.colors["wood"])
    return k


def steps(p, st):
    """Steps up to the door between two cheeks, with a rail if the style has one. The origin is on the ground at their foot."""
    k, c = Kit(), p.colors["stone"]
    rise, w, n, go = p.floor / st["n"], st["w"] / 2, st["n"], st["go"]
    for i in range(n - 1 if n > 1 else 1):
        y0 = go * i
        k.block(-w, w, y0, n * go, max(rise * i, -0.0) - (1.0 if i == 0 else 0.0), rise * (i + 1), "masonry", _shade(c * 1.1, p.seed, "step", i, spread=0.16))
    if p.floor > 0.55:
        for q in (-1, 1):
            x0, x1 = sorted((q * w, q * (w + 0.3)))
            top, foot = p.floor + 0.12, rise + 0.12
            y = np.array([-0.12, n * go * 0.04, n * go + 0.0])
            z = np.array([foot, foot, top])
            pts = [(x, yy, zz) for x in (x0, x1) for yy, zz in [*zip(y, z), (n * go, -1.0), (-0.12, -1.0)]]
            m = 5
            k.add(pts, [range(m)], slot=k.m("masonry"), tint=c)
            k.add(pts, [range(2 * m - 1, m - 1, -1)], slot=k.m("masonry"), tint=c)
            k.add(pts, [(i, i + m, (i + 1) % m + m, (i + 1) % m) for i in range(m)], slot=k.m("masonry"), tint=c * 1.08)
            if p.s["rails"]:
                x, red = q * (w + 0.15), p.colors["wood"]
                a, b = np.array([x, 0.06, foot]), np.array([x, n * go - 0.1, top])
                for at, tall in ((a, 0.95), (b, 0.95), ((a + b) / 2, 0.85)):
                    _newel(k, at, tall, red, p.colors["trim"])
                for h, r in ((0.78, 0.045), (0.42, 0.03)):
                    k.beam(a + UP * h, b + UP * h, r * 2, r * 2, "timber", red)
    return k


def _newel(k, at, tall, wood, cap):
    at = np.asarray(at, float)
    k.beam(at - UP * 0.05, at + UP * tall, 0.12, 0.12, "timber", wood)
    k.lathe(at, tall + np.array([-0.06, 0.0, 0.05, 0.1, 0.16]), [0.07, 0.085, 0.06, 0.055, 0.008], 12, "gilt", cap)


def _runs(p, side):
    a, f, b = p.platform()
    st, half = p.steps(), (a if side in ("front", "back") else (f + b) / 2) - 0.16
    runs = [(-half, half)] if side != "front" or not st else [(-half, st["at"] - st["w"] / 2 - 0.15), (st["at"] + st["w"] / 2 + 0.15, half)]
    return [r for r in runs if r[1] - r[0] >= 0.3]


def railing(p, side):
    """A rail round the gallery, open where the steps come up. It stands in the frame of its side, on the floor."""
    k, runs = Kit(), _runs(p, side)
    red = p.colors["wood"]
    for u, v in runs:
        n = max(1, round((v - u) / 1.4))
        for i in range(n + 1):
            if side in ("front", "back") or 0 < i < n:  # the long sides own the corner posts
                _newel(k, (u + (v - u) * i / n, 0, 0), 0.86, red, p.colors["trim"])
        for h, r in ((0.76, 0.05), (0.5, 0.032), (0.14, 0.036)):
            k.beam((u, 0, h), (v, 0, h), r * 2, r * 2, "timber", red)
        m = n * 4
        for i in range(m + 1):
            x = u + (v - u) * i / m
            k.block(x - 0.016, x + 0.016, -0.016, 0.016, 0.14, 0.5, "timber", red)
    return k


# ---------------------------------------------------------------- roofs

THICK = 0.11


def deck(p, form, small):
    """What carries the covering: boards, rafters that show under the eaves, and the boards along the edges."""
    k, c = Kit(), p.colors["wood"]
    under = c * 0.8 if not small else c
    sweep, coat = form.curve > 0, COAT.get(p.s["cover"], "tile")  # a roof that bends the other way is a vault, without the gilt and close rafters
    edge = c if sweep or p.way == "stone" else p.colors["trim"]  # the trim of a stone house is stone, which no board is
    cloth = p.s["cover"] == "cloth"
    t = 0.02 if cloth else THICK
    for f in form.faces:
        for d0, d1, w0, w1 in f.bands:
            n, m = max(2, min(28, round(w0 / 0.5))) * (1 if p.full else 1), max(1, round((d1 - d0) / 0.7)) if form.curve else 1
            d = np.linspace(d0, d1, m + 1)
            # Close to the corners the eave bends most.
            u = np.linspace(-1, 1, 2 * n + 1)
            q = u[None] * (w0 + (w1 - w0) * (d - d0) / (d1 - d0))[:, None]
            g = form.point(f, q, d[:, None])
            k.sheet(g - UP * t, "timber", under, flip=False)
            if cloth:
                stripe = np.where(np.arange(2 * n) % 2, 1, 0)
                tone = np.where(np.tile(stripe, m)[:, None], p.colors["roof"], p.colors["trim"])
                k.sheet(g, "cloth", tone, flip=True)
            else:
                k.sheet(g - UP * (0.045 if form.curve else 0.004), coat, p.colors["roof"] * 0.45, flip=True)  # seen only in the joints of the covering
        d0 = f.bands[0]
        n = max(4, min(60, round(d0[2] / 0.3)))
        q = np.linspace(-1, 1, 2 * n + 1) * d0[2]
        top, z = form.point(f, q, np.zeros(len(q))), 0.0 if cloth else 0.02 if not p.twin else -0.02
        if cloth:  # the hanging edge
            drop = 0.2 - 0.07 * np.abs(np.sin(np.arange(len(q)) * math.pi / 2))
            tone = np.where((np.arange(2 * n) // 1 % 2)[:, None], p.colors["roof"], p.colors["trim"])
            k.sheet(np.stack([top, top - UP * drop[:, None]]), "cloth", tone)
            back = (form.point(f, q, np.full(len(q), 0.012)) - top) * [1, 1, 0]
            k.sheet(np.stack([top + back, top + back - UP * drop[:, None]]), "cloth", tone, flip=True)
            continue
        board = 0.2 if not sweep else 0.17
        k.sheet(np.stack([top + UP * z, top - UP * board]), "timber", edge)
        inn = form.point(f, q * (1 - 0.05 / f.half), np.full(len(q), 0.05))
        k.sheet(np.stack([top - UP * board, inn - UP * board]), "timber", c)
        k.sheet(np.stack([inn - UP * board, inn]), "timber", c)
        if sweep:
            k.sheet(np.stack([top - UP * (board - 0.05) + (top - inn) * 0.35, top - UP * board + (top - inn) * 0.35]), "gilt", p.colors["trim"])
        if form.kind == "shed":  # its high edge is open to the back, so a board closes it
            q = np.array([-1.0, 1.0]) * f.bands[-1][3]
            end = form.point(f, q, np.full(2, f.deep))
            k.sheet(np.stack([end + UP * 0.02, end - UP * board]), "timber", edge, flip=True)
            inn = form.point(f, q, np.full(2, f.deep - 0.05))
            k.sheet(np.stack([end - UP * board, inn - UP * board]), "timber", c, flip=True)
            k.sheet(np.stack([inn - UP * board, inn]), "timber", c, flip=True)
        # rafters, spaced from the middle so that a longer roof keeps the ones it had
        gap = 0.32 if sweep else 0.55
        wall = p.thick - 0.02 if p.inside and p.inside.ceiling(p.storeys - 1) is not None else 0.35  # in a house with rooms they end inside the wall, else they would hang in the room
        if p.full or sweep:
            m = int((f.half - 0.1) / gap)
            for i in range(-m, m + 1):
                x = i * gap
                far = min(float(f.depth(x)), form.eave + wall if form.kind not in ("lean", "skirt") else form.run)
                if far < 0.25:
                    continue
                ds = np.linspace(0.07, far, 4 if form.curve else 2)
                pts = form.point(f, np.full(len(ds), x), ds) - UP * (t + 0.05)
                for u, v in zip(pts[:-1], pts[1:]):
                    k.beam(u, v, 0.085 if sweep else 0.09, 0.11, "timber", c, chamfer=0.06)
    # verges: boards that follow the slope at the gable ends
    if form.kind in ("gable", "hipgable", "shed", "lean"):
        for f in form.faces:
            if f.n % 2:
                continue
            d0, d1, w0, _w = f.bands[-1]
            ds = np.linspace(d0, d1, 14 if form.curve else 2)
            for sgn in (-1, 1):
                e = form.point(f, np.full(len(ds), sgn * w0), ds)
                along = np.array([sgn * (1 if f.n == 0 else -1), 0, 0], float)
                if form.across:
                    along = np.array([0, along[0], 0])
                tall = 0.26 if not cloth else 0.05
                tone = edge
                e[0] -= (e[1] - e[0]) / np.linalg.norm((e[1] - e[0])[:2]) * PROUD  # its foot in front of the board along the eave
                run = np.gradient(e, axis=0)
                high = np.abs(tall / 2 * np.linalg.norm(run, axis=1) / np.maximum(np.linalg.norm(run[:, :2], axis=1), 1e-6))[:, None] * UP
                mid = e - UP * (tall / 2 - 0.03)  # sawn upright at both ends, so that two boards meet under the ridge and do not cross
                co = np.stack([mid - high, mid + high, mid + high - along * 0.06, mid - high - along * 0.06], 1).reshape(-1, 3)
                n = len(e)
                quads = [(4 * i + j, 4 * i + 4 + j, 4 * i + 4 + (j + 1) % 4, 4 * i + (j + 1) % 4) for i in range(n - 1) for j in range(4)] + [(0, 1, 2, 3), tuple(4 * n - 1 - j for j in range(4))]
                if np.cross(high[0], e[-1] - e[0]) @ along > 0:
                    quads = [q[::-1] for q in quads]
                k.add(co, quads, slot=k.m("timber"), tint=tone)
    return k


def cover(p, form):
    """The covering itself: courses of tiles or shingles laid from the eave up, or rows of round tiles, or thatch."""
    kind, k, c = p.s["cover"], Kit(), p.colors["roof"]
    key = stream_key(p.seed, p.id, "tiles")
    if kind == "thatch":
        return _thatch(p, form)
    for fi, f in enumerate(form.faces):
        slant = math.sqrt(1 + form.slope ** 2)
        if kind == "barrel":
            _barrel(k, p, form, f, slant, key + fi)
            continue
        if kind in ("sheet", "plate"):
            _ribbed(k, p, form, f, key + fi)
            continue
        wide, show, thick = {"plain": (0.21, 0.19, 0.022), "shingle": (0.19, 0.24, 0.026)}[kind]
        if not p.full:
            wide, show = wide * 1.7, show * 1.5
        step = show / slant
        rows = np.arange(-1, int(math.ceil(f.deep / step)))
        half = int(math.ceil(f.half / wide)) + 1
        i, j = (v.ravel() for v in np.meshgrid(rows, np.arange(-half, half + 1), indexing="ij"))
        r = rand(key + fi, i, j, np.arange(3)[:, None])
        # Shingles are split, not made: no two are as wide.
        uneven = (rand(key + fi + 40, i, j) - 0.5) * (0.5 if kind == "shingle" else 0.0)
        after = (rand(key + fi + 40, i, j + 1) - 0.5) * (0.5 if kind == "shingle" else 0.0)
        shift = 0.5 * (i % 2)
        d0 = np.clip(i * step + (r[0] - 0.5) * step * (0.12 if kind == "shingle" else 0.04), -0.06, None)
        d1 = np.minimum((i + 1) * step + step * 0.3, f.deep)
        q0, q1 = (j + shift + uneven) * wide + 0.003, (j + 1 + shift + after) * wide - 0.003
        lo, hi = f.width(np.clip(d0, 0, None)), f.width(d1)
        flat = np.abs(lo - hi) < 1e-9
        edge = np.where(flat, 0.05, 0.0)  # tiles reach just over a verge
        a0, b0 = np.clip(q0, -lo - edge, lo + edge), np.clip(q1, -lo - edge, lo + edge)
        a1, b1 = np.clip(q0, -hi - edge, hi + edge), np.clip(q1, -hi - edge, hi + edge)
        ok = (b0 - a0 > 0.015) & (d1 > d0 + 0.02)
        d0, d1, a0, b0, a1, b1, r = d0[ok], d1[ok], a0[ok], b0[ok], a1[ok], b1[ok], r[:, ok]
        lift = thick * (1.7 + 0.5 * r[1])
        tl, tr = form.point(f, a0, d0, lift), form.point(f, b0, d0, lift)
        ul, ur = form.point(f, a1, d1, 0.012), form.point(f, b1, d1, 0.012)
        dl, dr = form.point(f, a0, d0, 0.002), form.point(f, b0, d0, 0.002)
        n = len(a0)
        co = np.stack([tl, tr, ur, ul, dl, dr], 1).reshape(-1, 3)
        at = np.arange(n)[:, None] * 6
        tone = c * (0.62 + 0.72 * r[2:3].T) * np.where(rand(key + 9, np.arange(n)) < 0.06, 0.6, 1.0)[:, None]
        k.add(co, np.vstack([at + [0, 1, 2, 3], at + [4, 5, 1, 0]]), slot=k.m("tile"), tint=np.vstack([tone, tone * 0.8]))
    return k


def _barrel(k, p, form, f, slant, key):
    """Round cover tiles in rows straight down the slope over flat pans, each tucked under the next, with a disc at the eave."""
    c = p.colors["roof"]
    gap, long = 0.27, 0.34 / slant * (1 if p.full else 2)
    m = int(f.half / gap) + 1
    j = np.arange(-m, m + 1)
    q = j * gap
    ok = np.abs(q) < f.half - 0.06
    j, q = j[ok], q[ok]
    deep = f.depth(q)
    most = int(math.ceil(f.deep / long))
    J, I = (v.ravel() for v in np.meshgrid(np.arange(len(q)), np.arange(most), indexing="ij"))
    d0, d1 = I * long, np.minimum((I + 1) * long + 0.02, deep[J])
    ok = d1 - d0 > 0.03
    J, I, d0, d1 = J[ok], I[ok], d0[ok], d1[ok]
    w = np.linspace(0, math.pi, 7 if p.full else 5)
    r0, r1 = 0.078, 0.066
    side = np.cos(w)[None] * np.array([r0, r1])[:, None]
    high = np.sin(w)[None] * np.array([r0, r1])[:, None] + 0.012
    n, s = len(J), len(w)
    ends = []
    for e, d in enumerate((d0, d1)):
        g = form.point(f, np.repeat(q[J], s), np.repeat(d, s)).reshape(n, s, 3)
        x = np.array([(1, 0, 0), (0, 1, 0), (-1, 0, 0), (0, -1, 0)][f.n], float)
        if form.across:
            x = np.array([-x[1], x[0], 0])
        ends.append(g + side[e][None, :, None] * x + high[e][None, :, None] * UP)
    co = np.concatenate(ends, 1).reshape(-1, 3)
    at = np.arange(n)[:, None, None] * 2 * s
    i = np.arange(s - 1)
    quad = np.stack([i, i + s, i + s + 1, i + 1], -1)[None]
    r = rand(key, J, I)
    tone = c * (0.72 + 0.6 * r)[:, None]
    k.add(co, (at + quad).reshape(-1, 4), slot=k.m("tile"), tint=np.repeat(tone, s - 1, 0))
    lip = np.arange(s)[None]
    k.add(ends[0].reshape(-1, 3), (np.arange(n)[:, None] * s + lip), slot=k.m("tile"), tint=tone * 0.55)
    # discs
    first = np.unique(J)
    at = form.point(f, q[first], np.zeros(len(first)), 0.03)
    out = np.array([(0, -1, 0), (1, 0, 0), (0, 1, 0), (-1, 0, 0)][f.n], float)
    x = np.array([(1, 0, 0), (0, 1, 0), (-1, 0, 0), (0, -1, 0)][f.n], float)
    if form.across:
        out, x = np.array([-out[1], out[0], 0]), np.array([-x[1], x[0], 0])
    a = np.arange(12) * math.tau / 12
    ring = np.cos(a)[:, None] * x + np.sin(a)[:, None] * UP
    for size, o, tint in ((0.092, 0.03, c * 0.9), (0.055, 0.042, c * 1.7)):
        co = (at[:, None] + ring[None] * size + out * o).reshape(-1, 3)
        k.add(co, np.arange(len(at))[:, None] * 12 + np.arange(12), slot=k.m("tile"), tint=tint)
        if size > 0.09:
            back = (at[:, None] + ring[None] * size - out * 0.03).reshape(-1, 3)
            i = np.arange(12)
            nx = (i + 1) % 12
            quad = np.stack([i, i + len(co), nx + len(co), nx], -1)
            k.add(np.vstack([co, back]), (np.arange(len(at))[:, None, None] * 12 + quad[None]).reshape(-1, 4), slot=k.m("tile"), tint=c * 0.7)
    # pans between the rows, in the same courses, dished a little
    qs = (j[:-1] + 0.5) * gap
    J, I = (v.ravel() for v in np.meshgrid(np.arange(len(qs)), np.arange(most), indexing="ij"))
    d0, d1 = I * long, np.minimum((I + 1) * long + 0.02, f.deep)
    lo, hi = f.width(d0), f.width(np.minimum(d1, f.deep))
    pts = []
    for u, drop in ((-0.5, 0.03), (0, 0.0), (0.5, 0.03)):
        pts.append((np.clip(qs[J] + u * gap, -lo, lo), d0, 0.036 + drop - 0.02))
        pts.append((np.clip(qs[J] + u * gap, -hi, hi), d1, 0.008 + drop - 0.02))
    ok = (pts[4][0] - pts[0][0] > 0.01) & (d1 > d0 + 0.02)
    g = np.stack([form.point(f, a[ok], b[ok], e + 0.02) for a, b, e in pts], 1)
    n = len(g)
    at = np.arange(n)[:, None] * 6
    tone = c * (0.5 + 0.4 * rand(key + 3, J[ok], I[ok]))[:, None]
    k.add(g.reshape(-1, 3), np.vstack([at + [0, 2, 3, 1], at + [2, 4, 5, 3]]), slot=k.m("tile"), tint=np.vstack([tone, tone]))


def _ribbed(k, p, form, f, key):
    """Metal laid up the slope: narrow ribs close together, or wide plates with a raised seam between them."""
    plate = p.s["cover"] == "plate"
    gap, wide, tall = (0.92, 0.05, 0.055) if plate else (0.26 if p.full else 0.52, 0.045, 0.034)
    c, mat, base = p.colors["roof"], COAT[p.s["cover"]], 0.02
    n = int(f.half / gap) + 1
    lines_ = np.arange(-n, n + 1) * gap
    off, up = np.array([-wide, -wide * 0.55, wide * 0.55, wide]), np.array([0, tall, tall, 0]) + base
    for d0, d1, w0, w1 in f.bands:  # a roof that is wider above than where its lower slope ends is covered slope by slope
        m = max(2, round((d1 - d0) / 0.45)) if form.curve else 2
        deep = lambda q: d0 + (d1 - d0) * (np.clip((w0 - np.abs(q)) / (w0 - w1), 0, 1) if w0 > w1 else 1.0)
        for a, b in zip(lines_[:-1], lines_[1:]):  # one length of metal between two ribs
            q = np.clip([a, (a + b) / 2, b], -w0, w0)
            if q[2] - q[0] < 1e-6:
                continue
            d = d0 + (deep(q) - d0) * np.linspace(0, 1, m + 1)[:, None]
            d = np.broadcast_to(d, (m + 1, 3))
            at = np.broadcast_to(q, d.shape)
            tone = c * (0.86 + 0.28 * float(rand(key, int(round(a / gap)) + 500)))
            k.sheet(form.point(f, at, d, base), mat, tone, flip=True)
            k.sheet(np.stack([form.point(f, at[0], d[0], base), form.point(f, at[0], d[0], -0.03)]), mat, tone * 0.8)
        q = lines_[np.abs(lines_) < w0 - wide]
        end = np.broadcast_to(deep(q), q.shape)
        q, end = q[end - d0 > 0.1], end[end - d0 > 0.1]
        if not len(q):
            continue
        d = d0 + (end - d0)[:, None, None] * np.linspace(0, 1, m + 1)[None, :, None]
        g = form.point(f, np.broadcast_to(q[:, None, None] + off, (len(q), m + 1, 4)), np.broadcast_to(d, (len(q), m + 1, 4)), np.broadcast_to(up, (len(q), m + 1, 4)))
        i, j, e = (v.ravel() for v in np.meshgrid(np.arange(len(q)), np.arange(m), np.arange(3), indexing="ij"))
        s = i * (m + 1) * 4 + j * 4 + e
        k.add(g.reshape(-1, 3), np.stack([s, s + 1, s + 5, s + 4], -1), slot=k.m(mat), tint=c * 1.06)
        s = np.arange(len(q))[:, None] * (m + 1) * 4
        k.add(g.reshape(-1, 3), s + [0, 1, 2, 3][::-1], slot=k.m(mat), tint=c * 0.7)


def _thatch(p, form):
    """A thick coat of straw with a round, cut edge, and a stitched ridge."""
    k, c = Kit(), p.colors["roof"]
    key = stream_key(p.seed, p.id, "straw")
    th = 0.26
    for fi, f in enumerate(form.faces):
        for d0, d1, w0, w1 in f.bands:
            n, m = max(6, round(w0 / 0.14)), max(6, round((d1 - d0) / 0.12))
            if not p.full:
                n, m = n // 3 + 2, m // 3 + 2
            v = np.linspace(d0, d1, m + 1)
            if d0 == 0:
                v[0] = -0.07  # the cut edge hangs in front of the board under it
            u = np.linspace(-1, 1, 2 * n + 1)
            q = u[None] * (w0 + 0.06 + (w1 - w0) * (v - d0) / (d1 - d0))[:, None]
            dd = np.repeat(v[:, None], len(u), 1)
            r = rand(key + fi, np.arange(m + 1)[:, None], np.arange(len(u))[None])
            # Coats of straw end in soft steps up the slope, and the coat rounds off at the eave and the verges.
            coat = 0.035 * (((dd / 0.62 + 1) % 1.0) < 0.55)
            edge = np.minimum(np.clip((dd + 0.07) / 0.22, 0, 1), np.clip((w0 + 0.06 - np.abs(q)) / 0.2, 0, 1) if w0 == w1 else 1)
            h = th * np.sqrt(1 - (1 - edge) ** 2 * 0.75) + coat * edge + (r - 0.5) * 0.028
            g = form.point(f, q, dd) + UP * h[..., None]
            tone = c * (0.8 + 0.2 * rand(key + 5 + fi, np.arange(m)[:, None], np.arange(2 * n)[None]) + 0.2 * rand(key + 6 + fi, np.arange(m)[:, None] // 5, np.arange(2 * n)[None])).reshape(-1, 1)
            k.sheet(g, "straw", tone, flip=True)
            low = form.point(f, q[0], np.zeros(len(u)) + v[0]) - UP * 0.03
            if d0 == 0:
                rim = c * (0.42 + 0.3 * rand(key + 11, np.arange(2 * n))[:, None])
                k.sheet(np.stack([g[0], low]), "straw", rim)
            if w0 == w1:
                for e, s in ((0, 1), (-1, 0)):
                    foot = form.point(f, q[:, e], v) - UP * 0.05
                    k.sheet(np.stack([g[:, e], foot]), "straw", c * 0.55, flip=bool(s))
    x = form.faces[0].bands[-1][3] + (0.1 if form.kind in ("gable", "hipgable") else 0)
    top = form.top() + th
    n = 2 * max(4, round(x / 0.3))
    a = np.linspace(0, math.pi, 9)
    xs = np.linspace(-x, x, n + 1)
    prof = np.stack([np.cos(a) * 0.42, np.sin(a) * 0.17 - 0.15], -1)
    wave = 0.012 * (np.arange(n + 1) % 2)
    g = np.stack([np.stack([np.full(len(a), v), prof[:, 0] * (1 + w), prof[:, 1] + top + w], -1) for v, w in zip(xs, wave)])
    if form.across:
        g = np.stack([-g[..., 1], g[..., 0], g[..., 2]], -1)
    k.sheet(g, "straw", c * 0.8, flip=True)
    for i in (0, -1):
        k.add(g[i], [range(len(a))] if not i else [range(len(a) - 1, -1, -1)], slot=k.m("straw"), tint=c * 0.6)
    for y in (-0.33, 0.33):  # hazel rods along the ridge
        rod = np.array([[-x, y, top - 0.02], [x, y, top - 0.02]])
        if form.across:
            rod = np.stack([-rod[:, 1], rod[:, 0], rod[:, 2]], -1)
        k.beam(rod[0], rod[1], 0.035, 0.035, "timber", c * 0.4)
    return k


def ridge(p, form):
    """Caps along the ridge and the hips, with their ornaments on a curved roof."""
    kind = p.s["cover"]
    k, c = Kit(), p.colors["roof"]
    fancy, coat = kind == "barrel", COAT.get(kind, "tile")

    def spin(v):
        v = np.asarray(v, float)
        return np.stack([-v[..., 1], v[..., 0], v[..., 2]], -1) if form.across else v
    top = form.top()
    if form.kind != "skirt":
        x = form.faces[0].bands[-1][3] + (0.04 if form.kind != "hip" else 0.05)
        if x > 0.1:
            n = max(2, round(x / 0.36)) * 2
            xs = np.linspace(-x, x, n + 1)
            if fancy:
                bend = 0.16 * (np.abs(xs) / x) ** 3
                for y0, z0, z1, tone in ((0.17, -0.12, 0.10, 0.75), (0.13, 0.10, 0.30, 1.0), (0.165, 0.30, 0.345, 0.8)):
                    for a, b, e, g in zip(xs[:-1], xs[1:], bend[:-1], bend[1:]):
                        box = [(a, -y0, top + z0 + e), (b, -y0, top + z0 + g), (b, y0, top + z0 + g), (a, y0, top + z0 + e), (a, -y0, top + z1 + e), (b, -y0, top + z1 + g), (b, y0, top + z1 + g), (a, y0, top + z1 + e)]
                        k.add(spin(box), [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)], slot=k.m("tile"), tint=c * tone)
                pts = spin(np.stack([xs, 0 * xs, top + 0.38 + bend], -1))
                k.tube(pts, np.full(len(xs), 0.095), 10, slot=k.m("tile"), tint=c * 1.25)
                for q in (-1, 1):
                    _horn(k, spin((q * (x - 0.02), 0, top + 0.2 + 0.16)), spin(np.array([q, 0, 0.0])), 0.62, c * 0.9, p.colors["trim"])
            else:
                for i in range(n):
                    a, b = xs[i], xs[i + 1] + 0.03
                    w = np.linspace(-0.15, math.pi + 0.15, 8)
                    ring = np.stack([0 * w, np.cos(w) * 0.13, np.sin(w) * 0.10], -1)
                    g = np.stack([ring * [1, 1, 1] + [a, 0, top], ring * [1, 0.9, 0.9] + [b, 0, top]])
                    k.sheet(spin(g), coat, _shade(c, p.seed, "ridge", i - n // 2, spread=0.4 if coat == "tile" else 0.1), flip=True)
                    k.add(spin(g[0]), [range(8)], slot=k.m(coat), tint=c * 0.5)
    if form.kind in ("hip", "hipgable", "skirt"):
        g = {"hip": form.run, "hipgable": form.turn_in, "skirt": form.run}[form.kind]
        for sx in (-1, 1):
            for sy in (-1, 1):
                d = np.linspace(0.0, g, max(4, round(g * 1.45 / 0.36)) + 1)
                pts = np.stack([sx * (form.A - d), sy * (form.C - d), form.z(d, d)], -1)
                if fancy:
                    v = np.array([sx, sy, 0]) / math.sqrt(2)
                    pts = np.vstack([pts[0] + v * 0.12 + UP * 0.06, pts])
                    k.tube(spin(pts + UP * 0.09), np.full(len(pts), 0.12), 10, slot=k.m("tile"), tint=c * 0.85)
                    k.tube(spin(pts + UP * 0.235), np.full(len(pts), 0.075), 10, slot=k.m("tile"), tint=c * 1.25)
                    _horn(k, spin(pts[0] + UP * 0.15), spin(v), 0.42, c * 0.9, p.colors["trim"])
                else:
                    for i in range(len(pts) - 1):
                        a, b = pts[i] + UP * 0.02, pts[i + 1] + (pts[i + 1] - pts[i]) * 0.1 + UP * 0.02
                        k.tube(spin([a, b]), [0.12, 0.1], 10, slot=k.m(coat), tint=_shade(c, p.seed, "hip", sx, sy, i, spread=0.4))
    if form.kind == "hipgable":  # the ridge that runs down beside the gable
        f0 = form.faces[0]
        x = f0.bands[-1][2] - 0.22
        d = np.linspace(form.turn_in - 0.05, form.run - 0.05, 8)
        for sx in (-1, 1):
            for sy in (-1, 1):
                pts = np.stack([np.full(8, sx * x), sy * (form.C - d), form.z(d, np.full(8, 99.0))], -1)
                k.tube(spin(pts + UP * 0.1), np.full(8, 0.11), 10, slot=k.m(coat), tint=c * 0.85)
                k.tube(spin(pts + UP * 0.22), np.full(8, 0.07), 10, slot=k.m(coat), tint=c * 1.25)
    return k


def _horn(k, at, out, size, tone, tip):
    """An ornament that curls up and out at the end of a ridge."""
    t = np.linspace(0, 1, 8)
    at, out = np.asarray(at, float), np.asarray(out, float)
    pts = at + out * (size * (0.5 * t - 0.12 * t ** 3))[:, None] + UP * (size * (0.15 * t + 0.85 * t ** 2.2))[:, None]
    k.tube(pts, 0.105 * (size / 0.5) ** 0.5 * (1 - 0.72 * t), 10, slot=k.m("tile"), tint=tone)
    r = 0.045 * (size / 0.5) ** 0.5
    k.lathe(pts[-1], [-r, -r * 0.5, r * 0.4, r], [r * 0.5, r, r, r * 0.3], 10, "gilt", tip)


def gable(p, form, sgn):
    """The wall that closes the end of a roof, up to the underside of its boards. Its frame is that of the wall below, at plate height."""
    k, s = Kit(), p.s
    x = form.a if form.kind != "hipgable" else form.gable_at
    if form.kind == "hipgable":
        half, foot = form.C - form.turn_in, float(form.low + form.rise(form.turn_in)) - p.plate - 0.05
    else:
        half, foot = form.c, 0.0
    n = 24 if form.curve else 2
    t = np.linspace(-half, half, n + 1)
    over = form.under(np.full(n + 1, x), t) if not form.across else form.under(-t, np.full(n + 1, x))
    if form.kind == "shed":
        over = over if sgn < 0 else over[::-1]
    hi = np.maximum(over - THICK - 0.01 - p.plate, foot + 0.005)
    timber = form.kind == "hipgable"
    thick = 0.12 if timber or s["walls"] in ("plank", "open") else p.thick
    mat = SKIN.get(s["walls"], "board") if not timber else "wall"
    c = p.colors["wall"]
    front = np.stack([np.stack([t, 0 * t, np.full(n + 1, foot)], -1), np.stack([t, 0 * t, hi], -1)])
    k.sheet(front, mat, c, flip=True)
    k.sheet(front + [0, thick, 0], mat, c, flip=False)
    if s["walls"] == "plank":
        w = 0.19
        m = int(math.ceil(half / w))
        for i in range(-m, m):
            a, b = max(i * w, -half) + 0.006, min((i + 1) * w, half) - 0.006
            if b - a < 0.03:
                continue
            za, zb = np.interp([a, b], t, hi)
            if min(za, zb) < 0.04:
                continue
            y0, y1 = -0.026 - 0.008 * (i % 2), 0.0
            co = [(a, y0, 0), (b, y0, 0), (b, y1, 0), (a, y1, 0), (a, y0, za), (b, y0, zb), (b, y1, zb), (a, y1, za)]
            k.add(co, [(3, 2, 1, 0), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)], slot=k.m("board"), tint=_shade(c, p.seed, "gboard", sgn, i, spread=0.5))
    wood = p.colors["wood"]
    w, y = max(s["post"] * 0.9, 0.12) if not timber else 0.14, -0.02
    fits = np.linspace(-half, half, 97)
    fits = fits[np.interp(fits, t, hi) > foot + w]  # where a beam stays under the tiles: nowhere at the end of a very low roof
    if s["frame"] not in BARE and len(fits) > 1:
        ends = (float(fits[0]), float(fits[-1]))
        k.beam((ends[0], y, foot + w / 2), (ends[1], y, foot + w / 2), 0.13, w, "timber", wood, chamfer=0.07)
        edge = np.array([0, 1.0, 0])
        for q in (-1, 1) if form.kind != "shed" else ():
            pts = [(q * v, y, float(np.interp(q * v, t, hi)) - w * 0.62) for v in np.linspace(half * 0.94, 0.0, 9 if form.curve else 2)]
            for a, b in zip(pts[:-1], pts[1:]):
                k.beam(a, b, w, 0.12, "timber", wood, up=edge, chamfer=0.07)
        if s["frame"] not in ("steel", "ribs") and (s["walls"] != "plank" or timber):
            m = max(1, round(half / 0.95))
            for i in range(-m + 1, m):
                u = half * i / m
                z = float(np.interp(u, t, hi)) - w
                if z - foot > 0.3:
                    k.beam((u, y, foot + w), (u, y, z), w * 0.85, 0.12, "timber", _shade(wood, p.seed, "gp", sgn, i), up=edge, chamfer=0.07)
            z = foot + (hi.max() - foot) * 0.5
            u = float(np.interp(-(z + w), -hi[: n // 2 + 1][::-1], -t[: n // 2 + 1][::-1])) if n > 1 else 0
            ends = (-u, u)
            if form.kind == "shed":
                high = np.linspace(-half, half, 97)[np.interp(np.linspace(-half, half, 97), t, hi) > z + w]
                ends = (float(high[0]), float(high[-1])) if len(high) else (0, 0)
            if ends[1] - ends[0] > 0.8 and not timber:
                k.beam((ends[0], y, z), (ends[1], y, z), 0.115, w * 0.85, "timber", wood, chamfer=0.07)
        if timber:
            k.block(-0.1, 0.1, -0.13, -0.05, float(hi.max()) - 0.75, float(hi.max()) - 0.12, "gilt", p.colors["trim"])
    if s["walls"] == "plank" and hi.max() > 1.5 and form.kind == "gable":  # a loft hatch
        z = 0.35
        _rim(k, -0.45, 0.45, z, z + 0.95, 0.07, -0.1, 0.0, "timber", wood)
        k.block(-0.38, 0.38, -0.07, -0.03, z + 0.07, z + 0.88, "board", p.colors["door"])
        k.beam((0, 0, z + 1.2), (0, -0.75, z + 1.2), 0.1, 0.12, "timber", wood)
    return k


def flat_roof(p):
    """A flat roof behind a low wall, with a cornice under it."""
    k = Kit()
    a, c = p.half(p.storeys - 1)
    t, stone, z = p.colors["trim"], p.colors["wall"], p.plate
    k.block(-a, a, -c, c, z - 0.05, z + 0.12, "masonry", p.colors["roof"])
    for y0, y1, x0, x1 in ((-c, -c + 0.28, -a, a), (c - 0.28, c, -a, a), (-c + 0.28, c - 0.28, -a, -a + 0.28), (-c + 0.28, c - 0.28, a - 0.28, a)):
        k.block(x0, x1, y0, y1, z + 0.12, z + 0.8, "masonry", stone)
    for out, lo, hi in ((0.12, 0.0, 0.1), (0.2, 0.1, 0.17), (0.3, 0.17, 0.26), (0.07, 0.8, 0.9)):
        for y0, y1, x0, x1 in ((-c - out, -c, -a - out, a + out), (c, c + out, -a - out, a + out), (-c, c, -a - out, -a), (-c, c, a, a + out)) if hi < 0.5 else ((-c - out, -c + 0.34, -a - out, a + out), (c - 0.34, c + out, -a - out, a + out), (-c + 0.34, c - 0.34, -a - out, -a + 0.34), (-c + 0.34, c - 0.34, a - 0.34, a + out)):
            k.block(x0, x1, y0, y1, z + lo, z + hi, "masonry", t)
    n = round(2 * a / 0.45)
    for i in range(n):
        x = -a + 2 * a * (i + 0.5) / n
        for y0, y1 in ((-c - 0.24, -c), (c, c + 0.24)):
            k.block(x - 0.07, x + 0.07, y0, y1, z - 0.02, z + 0.17, "masonry", t * 0.95)
    return k


def _earth_roof(p):
    """A flat roof of beams and earth: their round ends stick out under a low, soft-edged wall."""
    k = Kit()
    a, c = p.half(p.storeys - 1)
    z, wood, t = p.plate, p.colors["wood"], max(p.thick, 0.26)
    mat, tone = SKIN[p.s["walls"]], p.colors["wall"]
    k.block(-a + t, a - t, -c + t, c - t, z - 0.12, z + 0.1, mat, p.colors["roof"] * 1.1)
    _low_wall(k, (-a, -c, a, c), t, z, 0.52, mat, tone)
    n = max(2, round(2 * a / 0.85))
    for i in range(n):
        x = -a + 2 * a * (i + 0.5) / n
        r = 0.075 + 0.02 * B._chance(p.seed, p.id, "beam", i)
        for y in (-1, 1):
            k.tube([(x, y * (c - 0.1), z - 0.2), (x, y * (c + 0.34 + 0.08 * B._chance(p.seed, p.id, "end", i, y)), z - 0.2)], [r, r], 10, slot=k.m("timber"), tint=_shade(wood, p.seed, "viga", i, y))
    return k


def _low_wall(k, rect, t, z, tall, mat, tone):
    """A wall round a flat roof, thinner and rounded towards its top."""
    x0, y0, x1, y1 = rect
    rings = []
    for grow, up in ((0, 0), (0, tall * 0.6), (-0.025, tall * 0.88), (-0.09, tall), (-t + 0.09, tall), (-t + 0.025, tall * 0.88), (-t, tall * 0.6), (-t, 0)):
        rings.append([(x0 - grow, y0 - grow, z + up), (x1 + grow, y0 - grow, z + up), (x1 + grow, y1 + grow, z + up), (x0 - grow, y1 + grow, z + up)])
    n = len(rings)
    i, j = (v.ravel() for v in np.meshgrid(np.arange(n), np.arange(4), indexing="ij"))
    q, u = (j + 1) % 4, (i + 1) % n
    k.add(np.array(rings).reshape(-1, 3), np.stack([i * 4 + j, i * 4 + q, u * 4 + q, u * 4 + j], -1), slot=k.m(mat), tint=tone)


def ledge(p, st):
    """The terrace that is left where the storey above steps in."""
    k = Kit()
    (a, c), (x, y) = p.half(st), p.half(st + 1)
    z, mat = p.floor + (st + 1) * p.high, SKIN[p.s["walls"]]
    mat, tone = ("timber", p.colors["wood"]) if mat in ("wall", "board") else (mat, p.colors["roof"])
    a, c = a - 0.05, c - 0.05  # clear of the faces of the wall it lies on
    for r in ((-a, -c, a, -y), (-a, y, a, c), (-a, -y, -x, y), (x, -y, a, y)):
        k.block(r[0], r[2], r[1], r[3], z - 0.12, z + 0.02, mat, tone)
    if p.s["frame"] != "plain":  # a course that closes the top of the wall and of the beam or moulding before it
        out, inn = 0.05 + {"masonry": 0.14, "columns": 0.16}.get(p.s["frame"], 0.075), min(0.12, p.inset)
        u, v, i, j = a + out, c + out, a - inn, c - inn
        for r in ((-u, -v, u, -j), (-u, j, u, v), (-u, -j, -i, j), (i, -j, u, j)):
            k.block(r[0], r[2], r[1], r[3], z - 0.03, z + 0.035, mat, tone * 0.9)
    if p.inset > 0.45:
        _low_wall(k, (-a - 0.05, -c - 0.05, a + 0.05, c + 0.05), 0.2, z, 0.36, SKIN[p.s["walls"]], p.colors["wall"])
    return k


def chimney(p, form, at=None):
    """A stack through the roof near one end, down to the floor. Its origin is at its foot."""
    k, a = Kit(), 0.36
    c = p.colors["stone"] if p.s["walls"] != "brick" else p.colors["wall"]
    if p.s["cover"] == "plain" and p.s["walls"] == "plaster":
        c = np.array([0.24, 0.10, 0.065])
    top = (form.top() + 0.85 if form else p.plate + 1.35) - p.floor
    if at and form:  # a stack by an outer wall of a hipped roof need not reach as high as the ridge
        top = min(top, float(form.under(*at)) + 2.3 - p.floor)
    k.block(-a, a, -a * 0.85, a * 0.85, 0, top, "masonry", c)
    for g, lo, hi in ((0.05, top - 0.3, top - 0.2), (0.09, top - 0.1, top)):
        k.block(-a - g, a + g, -a * 0.85 - g, a * 0.85 + g, lo, hi, "masonry", c * 1.1)
    k.block(-a * 0.9, a * 0.9, -a * 0.75, a * 0.75, top, top + 0.05, "masonry", c * 0.8)
    if p.s["frame"] == "ribs":  # a vent: a lid on short legs
        for x in (-0.28, 0.28):
            k.block(x - 0.03, x + 0.03, -0.2, 0.2, top + 0.05, top + 0.2, "masonry", c * 0.8)
        k.block(-a - 0.09, a + 0.09, -a * 0.85 - 0.09, a * 0.85 + 0.09, top + 0.2, top + 0.27, "masonry", c * 1.1)
        return k
    for x in (-0.16, 0.16):
        k.lathe((x, 0, top), [0.03, 0.05, 0.3, 0.33, 0.37], [0.12, 0.125, 0.095, 0.12, 0.115], 14, "tile", (0.30, 0.12, 0.06))
    return k


def sign(p):
    """A board that hangs from an iron arm beside the door. The arm is let into the wall, 5 cm behind the origin."""
    k, iron = Kit(), (0.015, 0.015, 0.017)
    k.beam((0, 0.09, 0), (0, -0.95, 0), 0.03, 0.035, "gilt", iron)
    k.beam((0, 0.09, -0.483), (0, -0.6, -0.02), 0.022, 0.025, "gilt", iron)
    for y in (-0.38, -0.84):
        k.beam((0, y, -0.02), (0, y, -0.14), 0.012, 0.012, "gilt", iron)
    _c = p.colors["trim"]
    k.block(-0.03, 0.03, -0.92, -0.3, -0.62, -0.14, "board", p.colors["door"] * 1.2)
    for a, b, z0, z1 in ((-0.95, -0.27, -0.66, -0.61), (-0.95, -0.27, -0.15, -0.10), (-0.95, -0.9, -0.61, -0.15), (-0.32, -0.27, -0.61, -0.15)):
        k.block(-0.042, 0.042, a, b, z0, z1, "board", _c)
    a = np.linspace(0, math.tau, 24, endpoint=False)
    for x in (-0.034, 0.034):  # a plain disc, so nothing is written that nobody asked for
        co = np.stack([np.full(24, x), -0.61 + 0.14 * np.cos(a), -0.38 + 0.14 * np.sin(a)], -1)
        k.add(co, [range(24)] if x > 0 else [range(23, -1, -1)], slot=k.m("gilt"), tint=(0.62, 0.42, 0.12))
    return k


def counter(p):
    """The table of a market stall with crates of goods. The origin is on the ground under its middle."""
    k, c = Kit(), p.colors["wood"]
    w, y = p.w / 2 - 0.15, -p.d / 2 + 0.35
    k.block(-w, w, y - 0.38, y + 0.38, 0.82, 0.88, "board", c * 1.1)
    k.sheet(np.array([[(-w, y - 0.38, 0.86), (w, y - 0.38, 0.86)], [(-w, y - 0.41, 0.3), (w, y - 0.41, 0.3)]]), "cloth", p.colors["trim"])
    for sx in (-1, 1):
        for sy in (-1, 1):
            k.beam((sx * (w - 0.1), y + sy * 0.3, 0), (sx * (w - 0.1), y + sy * 0.3, 0.82), 0.07, 0.07, "timber", c)
    n = max(2, int(2 * w / 0.62))
    goods = [(0.55, 0.06, 0.03), (0.60, 0.30, 0.03), (0.16, 0.25, 0.04), (0.62, 0.45, 0.10), (0.24, 0.05, 0.10), (0.42, 0.22, 0.08)]
    for i in range(n):
        x = -w + (i + 0.5) * 2 * w / n
        h = 0.26
        _z = 0.88
        for a, b, y0, y1 in ((-h, h, -0.3, -0.28), (-h, h, 0.28, 0.3), (-h, -h + 0.02, -0.28, 0.28), (h - 0.02, h, -0.28, 0.28)):
            k.block(x + a, x + b, y + y0, y + y1, _z, _z + 0.16, "board", c * 1.4)
        k.block(x - h, x + h, y - 0.28, y + 0.28, _z, _z + 0.02, "board", c)
        pick = goods[int(B._chance(p.seed, p.id, "goods", i) * len(goods))]
        r = rand(stream_key(p.seed, p.id, "fruit", i), np.arange(24)[:, None], np.arange(3)[None])
        for q in range(24):
            u, v = (q % 6 + 0.5) / 6, (q // 6 + 0.5) / 4
            s = 0.046 + 0.008 * r[q, 0]
            k.lathe((x - h + 0.03 + u * (2 * h - 0.06), y - 0.26 + v * 0.52, _z + 0.13 + 0.03 * r[q, 1]), [-s, -s * 0.5, s * 0.5, s], [s * 0.4, s * 0.92, s * 0.92, s * 0.4], 7, "wall", np.array(pick) * (0.7 + 0.6 * r[q, 2]))
    return k


# ---------------------------------------------------------------- the whole building

def parts(p):
    """Every part of a building: name, function that makes its mesh, place in the building's frame, turn in degrees."""
    s, out = p.s, []

    def put(name, make, at=(0, 0, 0), turn=0.0):
        if p.finish and name != "collision":
            make = (lambda raw=make: _finished(raw(), p.finish))
        out.append((name, make, tuple(float(v) for v in at), float(turn)))

    def stand(side, x, y, z, out_):
        """A place on a wall in the building's frame."""
        a = math.radians(B.TURN[side])
        y = y - out_
        return (x * math.cos(a) - y * math.sin(a), x * math.sin(a) + y * math.cos(a), z)
    if p.floor or p.storeys > 1:
        put("base", lambda: base(p))
    st = p.steps()
    if st:
        put("steps", lambda: steps(p, st), (st["at"], -st["out"] - st["n"] * st["go"], 0))
    if s["porch"] == "around" and s["rails"]:
        a, f, b = p.platform()
        for side in B.SIDES:
            far = {"front": f, "back": b}.get(side, a) - 0.16
            if _runs(p, side):
                put(f"rail.{side}", lambda side=side: railing(p, side), stand(side, 0, 0, p.floor, far), B.TURN[side])
    for level in range(p.storeys):
        z = p.floor + level * p.high
        for side in B.SIDES:
            half, far, x, ks = p.side(side, level)
            here = f"{side}.{level + 1}"
            if s["walls"] != "open":
                put(f"{here}.wall", lambda side=side, level=level: wall(p, side, level), stand(side, 0, 0, z, far), B.TURN[side])
            if s["frame"] not in BARE:
                put(f"{here}.timbers", lambda side=side, level=level: timbers(p, side, level), stand(side, 0, 0, z, far), B.TURN[side])
            for i, n in enumerate(ks):
                h = p.opening(side, level, i)
                if h is None or h["kind"] == "open":
                    continue
                if h["kind"] == "window":
                    put(f"{here}.{n}.window", lambda side=side, level=level, h=h: window(p, side, level, h), stand(side, h["at"], 0, z + h["lo"], far), B.TURN[side])
                    continue
                put(f"{here}.{n}.door", lambda h=h: door(p, h), stand(side, h["at"], 0, z, far), B.TURN[side])
                for q, (hinge, _w, way) in enumerate(leaves(h)):
                    put(f"{here}.{n}.leaf{q + 1}", lambda h=h, q=q: leaf(p, h, q), stand(side, h["at"] + hinge, min(p.thick * 0.5, 0.1), z, far), B.TURN[side] + way * p.b["ajar"])
        if s["frame"] == "columns" or s["walls"] == "open":
            a, c = p.half(level)
            xs, nx = B.lines(p.nx, p.bay, a)
            ys, ny = B.lines(p.ny, p.bay, c)
            nx, ny = [*nx, nx[-1] + 1], [*ny, ny[-1] + 1]
            for i, x in zip(nx, xs):
                for j, y in zip(ny, ys):
                    edge = i in (nx[0], nx[-1]), j in (ny[0], ny[-1])
                    if not any(edge) or s["walls"] == "open" and p.ny > 1 and not all(edge) and not edge[1]:
                        continue
                    if s["frame"] == "columns":
                        put(f"post.{level + 1}.{i}.{j}", lambda level=level: column(p, level, p.high), (x, y, z))
                        if s["brackets"]:
                            turn = 0 if j == ny[0] else 180 if j == ny[-1] else 90 if i == nx[-1] else 270
                            hand = 0
                            if all(edge):
                                hand = {(True, True): 1, (True, False): -1, (False, True): -1, (False, False): 1}[(j == ny[0], i == nx[-1])]
                            if level == p.storeys - 1 or s["skirts"]:
                                if level == p.storeys - 1:
                                    put(f"bracket.{level + 1}.{i}.{j}", lambda hand=hand: bracket(p, hand), (x, y, z + p.high - 0.02), turn)
                    else:
                        put(f"post.{level + 1}.{i}.{j}", lambda: _pole(p), (x, y, z))
    if p.stack:
        for side in B.SIDES:
            put(f"{side}.frieze", lambda side=side: frieze(p, side, p.stack), stand(side, 0, 0, p.plate - p.stack, p.side(side, p.storeys - 1)[1]), B.TURN[side])
    if s["porch"] == "front" and not s["skirts"]:
        xs, nx = B.lines(p.nx, p.bay)
        tall = min(p.high - 0.1, 2.9) - 0.55
        for i, x in zip([*nx, nx[-1] + 1], xs):
            put(f"porch.{i}", lambda tall=tall: _porch_post(p, tall), (np.clip(x, -p.w / 2 + 0.1, p.w / 2 - 0.1), -p.d / 2 - p.porch + 0.15, p.floor))
        put("porch.beam", lambda tall=tall: _porch_beam(p, tall), (0, -p.d / 2 - p.porch + 0.15, p.floor + tall))
    def stack(top):
        """The chimney, through the roof on top. Built another way it stands where it stood."""
        form = dict((p.twin or p).roofs()).get("roof")
        if not s["chimney"] or not form:
            return
        x, y = p.w / 2 - 1.1, 0.35 if not form.across else 0.0
        x, y = (x, y) if not form.across else (0.35, p.d / 2 - 1.1)
        if form.kind == "hip":
            x, y = (min(x, form.a - form.c * 0.55), y) if not form.across else (x, min(y, form.a - form.c * 0.55))
        wall_ = None
        if p.inside and p.inside.stack:
            x, y = wall_ = (p.inside.stack["x"], p.inside.stack["y"])
        put("chimney", lambda: chimney(p, top, wall_ and ((wall_[1], wall_[0]) if top and top.across else wall_)), (x, y, p.floor))
    for name, form in p.roofs():
        put(name + ".frame", lambda form=form, name=name: deck(p, form, name != "roof"))
        if s["cover"] != "cloth":
            put(name + ".tiles", lambda form=form: cover(p, form))
        if s["cover"] not in ("cloth", "thatch") and form.kind not in ("shed", "lean"):
            put(name + ".ridge", lambda form=form: ridge(p, form))
        if name == "roof" and form.kind in ("gable", "hipgable", "shed") and s["walls"] != "open":
            ends = (("back", -1), ("front", 1)) if form.across else (("right", -1), ("left", 1))
            for side, sgn in ends:
                far = form.a if form.kind != "hipgable" else form.gable_at
                put(f"gable.{side}", lambda form=form, sgn=sgn: gable(p, form, sgn), stand(side, 0, 0, p.plate, far), B.TURN[side])
        if name == "roof" and form.kind == "shed" and s["walls"] != "open":
            put("back.top", lambda form=form: _high_wall(p, form), stand("back", 0, 0, p.plate, form.c), 180)
        if name == "roof":
            stack(form)
    if s["roof"] == "flat" and p.twin:
        stack(None)
    if s["roof"] == "flat":
        put("roof.flat", lambda: _earth_roof(p) if s["frame"] == "plain" else flat_roof(p))
    for st_ in range(p.storeys - 1) if p.ledges else ():
        put(f"ledge{st_ + 1}", lambda st_=st_: ledge(p, st_))
    if s["sign"]:
        _h, far, x, ks = p.side("front", 0)
        i = ks.index(p.door_bay) if p.door_bay in ks else 0
        z = p.floor + min(p.high - 0.15, 2.75)
        for name, form in p.roofs():  # its arm stays under the eave
            if name in ("roof1", "porch_roof") or name == "roof" and p.storeys == 1:
                z = min(z, float(form.under(x[i + 1], max(-far - 1.0, -(form.A if form.across else form.C)))) - THICK - 0.06)
        put("sign", lambda: sign(p), (x[i + 1], -far - 0.05, z))
    if p.inside:
        from . import room_parts
        room_parts.parts(p, put)
    if p.b.get("collision") and (p.floor or s["walls"] != "open"):
        put("collision", lambda: solids(p))
    if s["walls"] == "open" and s["cover"] == "cloth":
        put("counter", lambda: counter(p), (0, 0, p.floor))
    return out


def solids(p):
    """What something walking or falling would hit, as plain closed boxes: floors, a ramp for the steps, and walls with their doorways left open."""
    k = Kit()

    def box(*b):
        k.block(*b, "timber", (0.1, 0.6, 0.2))
    a, f, b = p.platform()
    if p.floor:
        box(-a, a, -f, b, -0.5, p.floor)
    st = p.steps()
    if st:
        x0, x1, y0, y1 = st["at"] - st["w"] / 2, st["at"] + st["w"] / 2, -st["out"] - st["n"] * st["go"], -st["out"]
        pts = [(x, y, z) for x in (x0, x1) for y, z in ((y0, 0.0), (y1, p.floor), (y1, 0.0))]
        k.add(pts, [(0, 1, 2)[::-1], (3, 4, 5)], slot=k.m("timber"), tint=(0.1, 0.6, 0.2))
        k.add(pts, [(0, 3, 4, 1)[::-1], (1, 4, 5, 2)[::-1], (2, 5, 3, 0)[::-1]], slot=k.m("timber"), tint=(0.1, 0.6, 0.2))
    for level in range(p.storeys):
        z = p.floor + level * p.high
        if level:
            x, y = p.half(level)
            for x0, y0, x1, y1 in _uncut(p, (-x, -y, x, y)):
                box(x0, x1, y0, y1, z - 0.14, z)
        if p.s["walls"] == "open":
            continue
        for side in B.SIDES:
            half, far, _x, ks = p.side(side, level)
            doors = [h for h in (p.opening(side, level, i) for i in range(len(ks))) if h and h["lo"] <= 0.01]
            cuts = [-half, *(v for h in sorted(doors, key=lambda h: h["at"]) for v in (h["at"] - h["w"] / 2, h["at"] + h["w"] / 2)), half]
            rows = [(u, v, 0.0, p.high) for u, v in zip(cuts[::2], cuts[1::2]) if v - u > 0.01] + [(h["at"] - h["w"] / 2, h["at"] + h["w"] / 2, h["hi"], p.high) for h in doors]
            t = max(p.thick, 0.06)
            for u, v, lo, hi in rows:
                c = {"front": (u, v, -far, -far + t), "back": (-v, -u, far - t, far), "right": (far - t, far, u, v), "left": (-far, -far + t, -v, -u)}[side]
                box(*c, z + lo, z + hi)
    if p.inside:
        from . import room_parts
        room_parts.solids(p, k, box)
    return k


def _pole(p):
    k, w = Kit(), p.s["post"]
    k.beam((0, 0, -0.3), (0, 0, p.high - 0.07), w, w, "timber", p.colors["wood"])
    return k


def _porch_post(p, tall):
    k, w, c = Kit(), max(p.s["post"] * 0.8, 0.11), p.colors["wood"]
    k.block(-w * 0.8, w * 0.8, -w * 0.8, w * 0.8, 0, 0.14, "masonry", p.colors["stone"])
    k.beam((0, 0, 0.14), (0, 0, tall), w, w, "timber", c)
    for q in (-1, 1):
        k.beam((q * w * 0.4, 0, tall - 0.5), (q * 0.45, 0, tall - 0.03), 0.07, 0.08, "timber", c)
    return k


def _porch_beam(p, tall):
    k = Kit()
    k.beam((-p.w / 2 - 0.1, 0, 0.07), (p.w / 2 + 0.1, 0, 0.07), 0.13, 0.16, "timber", p.colors["wood"])
    return k


def _high_wall(p, form):
    """The strip above the back wall of a roof that slopes one way."""
    k = Kit()
    top = float(form.z(form.C + form.c, 99.0)) - THICK - p.plate
    k.block(-form.a + PROUD, form.a - PROUD, PROUD, 0.08, 0, max(top, 0.01), SKIN.get(p.s["walls"], "board"), p.colors["wall"])
    return k
