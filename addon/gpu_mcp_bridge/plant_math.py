"""Trees and ground plants grown from a seed, as plain arrays. No Blender calls.

A tree is its wood plus one loose point for each leaf, blossom or shoot of
needles. A point says which way its leaf faces, how large it is, its colour and
the branch it grows on; the leaf itself is a small shape shared by all of them.
So one leaf can be edited for the whole tree, a branch can be cut with all that
grows on it, and a tree far away can show fewer leaves from the same data.

Every branch and leaf has a number that does not change when the tree gets more
blossom or another season: the skeleton comes from the kind, size and seed only.

Sources for the methods: space colonisation, Runions, Lane and Prusinkiewicz
2007; branch widths by the pipe model, Shinozaki et al. 1964, with the exponent
as a free number, as Murray and da Vinci's rules differ only in it."""

import math

import numpy as np

from . import editable_math as M

VERSION = 1  # raise when the same request would give another plant. A saved world keeps the number its plants were made with.
UP = np.array([0.0, 0.0, 1.0])

# crown: half width and height range as shares of the height, and how the width runs from its foot (0) to its top (1).
# leaf: length in metres, how many, which shape. sag: how far long branches hang. lead: how far the trunk runs up into the crown.
SPECIES = {
    "broadleaf": dict(wide=0.44, masses=26, foot=0.27, clear=0.27, lead=0.55, shape=(0.55, 1.0, 1.12, 1.05, 0.82, 0.35), lobes=0.24, up=0.10, sag=0.05, thick=0.0215, pipe=2.25,
                      leaf="ovate", length=0.085, count=30000, twig=0.075, droop=0.35, bark="furrowed"),
    "oak": dict(wide=0.52, masses=24, foot=0.24, clear=0.22, lead=0.35, shape=(0.7, 1.05, 1.15, 1.02, 0.78, 0.35), lobes=0.34, up=0.05, sag=0.03, thick=0.030, pipe=2.15,
                leaf="oak", length=0.10, count=28000, twig=0.065, droop=0.25, bark="furrowed"),
    "maple": dict(wide=0.46, masses=26, foot=0.24, clear=0.23, lead=0.5, shape=(0.62, 1.02, 1.12, 1.0, 0.76, 0.3), lobes=0.26, up=0.12, sag=0.05, thick=0.0215, pipe=2.25,
                  leaf="maple", length=0.078, count=24000, twig=0.07, droop=0.55, bark="furrowed"),
    "birch": dict(wide=0.27, masses=30, foot=0.20, clear=0.22, lead=0.9, shape=(0.6, 1.0, 1.05, 0.9, 0.62, 0.2), lobes=0.2, up=0.22, sag=0.16, thick=0.0135, pipe=2.35,
                  leaf="birch", length=0.055, count=30000, twig=0.085, droop=0.8, bark="birch"),
    "blossom": dict(wide=0.56, masses=24, foot=0.32, clear=0.25, lead=0.25, shape=(0.7, 1.06, 1.12, 0.98, 0.72, 0.3), lobes=0.26, up=0.03, sag=0.08, thick=0.027, pipe=2.2,
                    leaf="cherry", length=0.09, count=22000, twig=0.08, droop=0.6, bark="cherry"),
    "bush": dict(wide=0.62, foot=0.02, clear=0.0, lead=0.0, shape=(0.8, 1.0, 1.0, 0.9, 0.7, 0.3), lobes=0.2, up=0.12, sag=0.05, thick=0.014, pipe=2.3,
                 leaf="ovate", length=0.045, count=11000, twig=0.16, droop=0.2, bark="furrowed"),
    "pine": dict(wide=0.29, clear=0.06, foot=0.06, lead=0.9, leaf="needles", length=0.13, count=0, thick=0.016, bark="scaly"),
}
TREES = tuple(SPECIES)
GROUND = ("grass", "flower", "reed", "fern", "litter", "moss", "deadwood")

# Colours a leaf can have, from the first to turn to the last. Each leaf takes a place between them.
LEAF = {
    "broadleaf": {"spring": [(0.13, 0.25, 0.03), (0.19, 0.31, 0.045)], "summer": [(0.035, 0.105, 0.018), (0.075, 0.165, 0.028)], "autumn": [(0.20, 0.062, 0.018), (0.46, 0.155, 0.022), (0.62, 0.33, 0.045), (0.27, 0.25, 0.04)]},
    "oak": {"spring": [(0.15, 0.21, 0.03), (0.23, 0.25, 0.05)], "summer": [(0.03, 0.085, 0.017), (0.07, 0.14, 0.026)], "autumn": [(0.16, 0.06, 0.022), (0.34, 0.13, 0.03), (0.47, 0.24, 0.05), (0.20, 0.19, 0.04)]},
    "maple": {"spring": [(0.16, 0.26, 0.03), (0.25, 0.28, 0.05)], "summer": [(0.035, 0.11, 0.018), (0.08, 0.17, 0.03)], "autumn": [(0.36, 0.022, 0.016), (0.62, 0.075, 0.018), (0.74, 0.24, 0.025), (0.70, 0.42, 0.05)]},
    "birch": {"spring": [(0.17, 0.29, 0.035), (0.22, 0.33, 0.05)], "summer": [(0.05, 0.13, 0.022), (0.10, 0.19, 0.035)], "autumn": [(0.42, 0.20, 0.02), (0.70, 0.40, 0.03), (0.78, 0.53, 0.06), (0.34, 0.34, 0.05)]},
    "blossom": {"spring": [(0.20, 0.105, 0.035), (0.21, 0.22, 0.05)], "summer": [(0.035, 0.105, 0.018), (0.075, 0.155, 0.028)], "autumn": [(0.40, 0.035, 0.018), (0.60, 0.12, 0.025), (0.66, 0.27, 0.04), (0.28, 0.21, 0.035)]},
    "bush": {"spring": [(0.11, 0.21, 0.03), (0.17, 0.27, 0.045)], "summer": [(0.03, 0.085, 0.018), (0.065, 0.14, 0.028)], "autumn": [(0.28, 0.05, 0.02), (0.42, 0.13, 0.025), (0.40, 0.26, 0.045), (0.12, 0.15, 0.03)]},
}
SHARE = {"spring": 0.85, "summer": 1.0, "autumn": 0.78, "winter": 0.0}  # of the leaves of summer
PINE = [(0.018, 0.052, 0.018), (0.035, 0.082, 0.028)]
MOST_BLOOM = 150000
BLOOM = 60000  # blossoms at bloom 1


def unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)


def turn_of(along, face):
    """Quaternions (w, x, y, z) that take +Y to along and +Z as near to face as that allows."""
    y = unit(np.asarray(along, float))
    f = np.asarray(face, float)
    x = np.cross(y, f)
    flat = np.linalg.norm(x, axis=1) < 1e-6
    if flat.any():
        x[flat] = np.cross(y[flat], [0.31, 0.2, 0.93])
    x = unit(x)
    z = np.cross(x, y)
    m = np.stack([x, y, z], -1)
    q = np.empty((len(m), 4))
    t = np.stack([1 + m[:, 0, 0] + m[:, 1, 1] + m[:, 2, 2], 1 + m[:, 0, 0] - m[:, 1, 1] - m[:, 2, 2], 1 - m[:, 0, 0] + m[:, 1, 1] - m[:, 2, 2], 1 - m[:, 0, 0] - m[:, 1, 1] + m[:, 2, 2]], 1)
    k = t.argmax(1)
    for i, rows in enumerate((lambda a: (t[a, 0], m[a, 2, 1] - m[a, 1, 2], m[a, 0, 2] - m[a, 2, 0], m[a, 1, 0] - m[a, 0, 1]),
                              lambda a: (m[a, 2, 1] - m[a, 1, 2], t[a, 1], m[a, 1, 0] + m[a, 0, 1], m[a, 0, 2] + m[a, 2, 0]),
                              lambda a: (m[a, 0, 2] - m[a, 2, 0], m[a, 1, 0] + m[a, 0, 1], t[a, 2], m[a, 2, 1] + m[a, 1, 2]),
                              lambda a: (m[a, 1, 0] - m[a, 0, 1], m[a, 0, 2] + m[a, 2, 0], m[a, 2, 1] + m[a, 1, 2], t[a, 3]))):
        a = np.flatnonzero(k == i)
        q[a] = np.stack(rows(a), 1)
    q = unit(q)
    return np.where(q[:, :1] < 0, -q, q)


def spin(q, v):
    """Vectors turned by quaternions."""
    w, u = q[..., :1], q[..., 1:]
    t = 2 * np.cross(u, v)
    return v + w * t + np.cross(u, t)


def blend(colours, t):
    """Colours at t in [0, 1] along a row of them."""
    c = np.asarray(colours, float)
    x = np.clip(t, 0, 1) * (len(c) - 1)
    i = np.minimum(x.astype(int), len(c) - 2)
    return c[i] + (c[i + 1] - c[i]) * (x - i)[:, None]


# ---------------------------------------------------------------- shapes that points share

class Shape:
    """One small mesh: positions, faces, a place on the leaf for each vertex (u across, v along) and a shade."""

    def __init__(self, mats):
        self.mats, self.co, self.uv, self.tint, self.faces, self.slot = mats, [], [], [], [], []

    def add(self, co, faces, uv=None, tint=1.0, slot=0):
        n = len(self.co)
        co = np.asarray(co, float).reshape(-1, 3)
        self.co += co.tolist()
        self.uv += (np.asarray(uv, float) if uv is not None else np.zeros((len(co), 2))).tolist()
        t = np.asarray(tint, float)
        self.tint += np.broadcast_to(t[:, None] if t.ndim == 1 and len(t) == len(co) and len(co) != 3 else t, (len(co), 3)).tolist()
        self.faces += [tuple(int(i) + n for i in f) for f in faces]
        self.slot += [slot] * len(faces)

    def done(self):
        return {"co": np.array(self.co, np.float32), "loops": np.concatenate([np.array(f) for f in self.faces]).astype(np.int32), "sizes": np.array([len(f) for f in self.faces], np.int32),
                "uv": np.array(self.uv, np.float32), "tint": np.array(self.tint, np.float32), "slot": np.array(self.slot, np.int32), "mats": self.mats, "smooth": True, "at": [0.0, 0.0, 0.0], "by": "vertex"}


OUTLINE = {  # half width at steps along the blade, as a share of its length
    "ovate": ([0, .12, .3, .5, .7, .87, 1], [.02, .19, .29, .28, .20, .10, 0]),
    "cherry": ([0, .12, .3, .52, .72, .88, 1], [.02, .15, .225, .24, .19, .085, 0]),
    "birch": ([0, .08, .22, .42, .62, .83, 1], [.03, .27, .37, .30, .20, .085, 0]),
    "oak": ([0, .10, .15, .19, .22, .29, .34, .38, .41, .49, .54, .58, .61, .70, .76, .80, .83, .91, .97, 1], [.02, .05, .10, .115, .06, .155, .185, .175, .09, .225, .255, .235, .125, .265, .275, .235, .15, .19, .12, 0]),
}
MAPLE = [(-150, .20), (-128, .36), (-118, .27), (-102, .52), (-92, .66), (-80, .47), (-68, .40), (-62, .62), (-52, .72), (-43, .92), (-34, .70), (-24, .52), (-17, .72), (-9, .82), (0, 1.04)]  # angle, reach from the foot


def leaf(name, way, detail):
    """A leaf one unit long with its foot at the origin, the blade along +Y and its face up. way (0, 1, 2) bends it differently."""
    s = Shape(["foliage"])
    fold, curl, twist = [(0.26, 0.20, 0.05), (0.16, 0.42, -0.16), (0.38, 0.05, 0.22)][way % 3]
    stem = {"maple": 0.55, "birch": 0.32, "cherry": 0.24}.get(name, 0.12)

    def bend(x, y):
        """A flat place on the blade, folded along the midrib, curled down toward the tip and twisted."""
        x, y = np.asarray(x, float), np.asarray(y, float)
        z = np.abs(x) * fold - curl * y ** 2 * 0.5 + 0.035 * np.sin(y * 9 + way) * np.abs(x) * 4
        a = twist * y * 2
        return np.stack([x * np.cos(a) - z * np.sin(a), y * (1 - 0.10 * curl), z * np.cos(a) + x * np.sin(a)], -1)
    if detail == 0:
        w = 0.011
        s.add([(-w, -stem, -0.02), (w, -stem, -0.02), (w, 0.01, 0), (-w, 0.01, 0)], [(0, 1, 2, 3)], uv=[(.5, 0)] * 4, tint=0.8)
    if detail >= 2:  # far away: a folded diamond
        wide = 0.40 if name == "maple" else max(OUTLINE[name][1]) * 0.92
        s.add(bend([0, wide, 0, -wide], [0, .45, 1, .45]), [(0, 1, 2), (0, 2, 3)], uv=[(.5, 0), (1, .45), (.5, 1), (0, .45)])
    elif name == "maple":
        rows = MAPLE if detail == 0 else [MAPLE[i] for i in (0, 4, 6, 9, 11, 14)]
        half = np.array(rows, float)
        a = np.radians(np.concatenate([half[:, 0], -half[-2::-1, 0]]))
        r = np.concatenate([half[:, 1], half[-2::-1, 1]])
        x, y = np.sin(a) * r, np.cos(a) * r
        ridge = np.abs(np.sin(a * 3.45))
        co = bend(np.r_[0, x], np.r_[0, y])
        co[1:, 2] += 0.05 * ridge - 0.12 * r ** 2
        s.add(co, [(0, i + 2, i + 1) for i in range(len(x) - 1)], uv=np.stack([np.r_[0, x] * 0.7 + 0.5, np.r_[0, y] * 0.7 + 0.25], 1))
    else:
        y, w = (np.array(v, float) for v in OUTLINE[name])
        if detail == 1:
            y, w = (np.array([0, .3, .68, 1]), np.array([.02, *np.interp([.3, .68], y, w) * (1.0 if name != "oak" else 1.25), 0]))
        n = len(y)
        co = np.concatenate([bend(-w, y), bend(0 * y, y), bend(w, y)])
        faces = [(i, n + i, n + i + 1, i + 1) for i in range(n - 1)] + [(n + i, 2 * n + i, 2 * n + i + 1, n + i + 1) for i in range(n - 1)]
        faces[n - 2], faces[2 * n - 3] = (n - 2, 2 * n - 2, 2 * n - 1), (2 * n - 2, 3 * n - 2, 2 * n - 1)  # both sides end in the tip
        keep = np.array([i for i in range(3 * n) if i not in (n - 1, 3 * n - 1)])
        new = np.full(3 * n, -1)
        new[keep] = np.arange(len(keep))
        s.add(co[keep], [tuple(new[j] for j in f) for f in faces], uv=np.stack([np.r_[-w, 0 * w, w] / (2 * w.max()) + 0.5, np.r_[y, y, y]], 1)[keep])
    return s.done()


def blossom(way, detail):
    """A cherry flower on its stalk: the foot at the origin, the stalk along +Y, the flower open toward +Y. One unit is the width of the flower."""
    s = Shape(["blossom", "blade"])
    cup, turn, long = [(0.18, 0.0, 0.75), (0.34, 0.5, 0.95), (0.10, 0.9, 0.62), (0.95, 0.3, 0.70)][way % 4]  # the last is half open
    head = np.array([0, long, 0.0])
    wide = 0.5 / (1 + 0.35 * cup)
    if detail == 0:
        w = 0.022
        s.add([(0, 0, 0), (w, long, 0), (-w, long, 0), (0, 0, 0), (0, long, w), (0, long, -w)], [(0, 1, 2), (3, 4, 5)], tint=(0.55, 0.62, 0.35), slot=1)

    def place(r, a, up):
        return head + np.stack([np.cos(a) * r, up, np.sin(a) * r], -1)
    if detail >= 2:
        a = np.arange(4) * math.tau / 4 + turn
        s.add(place(np.full(4, wide * 0.95), a, np.full(4, cup * 0.22)), [(3, 2, 1, 0)], tint=0.97)
        return s.done()
    for i in range(5):
        mid = i * math.tau / 5 + turn
        lift = cup * (1 + 0.18 * math.sin(i * 2.4 + way))
        rows = [(0.06, 0.0), (0.55, -0.46), (0.93, -0.36), (0.86, 0.0), (0.93, 0.36), (0.55, 0.46)] if detail == 0 else [(0.05, 0.0), (0.72, -0.5), (0.98, 0.0), (0.72, 0.5)]
        r, side = np.array(rows).T
        a = mid + side * 1.18 * (1 - 0.28 * r)
        up = lift * wide * r ** 1.6 - 0.10 * wide * np.abs(side) * r + (0.05 if i % 2 else 0.0) * wide
        tone = np.array([0.80, 0.97, 1.03, 0.98, 1.03, 0.97] if detail == 0 else [0.84, 0.99, 1.02, 0.99])
        pink = np.stack([tone ** 0.35, tone ** 1.6, tone ** 1.2], 1)  # deeper toward the middle
        s.add(place(r * wide, a, up), [(0, 2, 1), (0, 3, 2), (0, 4, 3), (0, 5, 4)] if detail == 0 else [(0, 2, 1), (0, 3, 2)], uv=np.stack([side + 0.5, r], 1), tint=pink)
    if detail == 0:
        for i in range(5):  # stamens
            a, b = i * math.tau / 5 + turn + 0.6, (i * 0.37) % 1
            tip = place(np.array([wide * (0.20 + 0.16 * b)]), np.array([a]), np.array([wide * (0.42 + 0.2 * b)]))[0]
            d = np.array([-math.sin(a), 0, math.cos(a)]) * 0.012
            s.add([head, tip + d * 2, tip - d * 2], [(0, 1, 2)], tint=np.array([[0.9, 0.5, 0.6], [1.0, 1.0, 0.35], [1.0, 1.0, 0.35]]))
    return s.done()


def needles(way, detail):
    """A shoot of needles one unit long along +Y."""
    s = Shape(["needle"])
    r = M.rand(M.stream_key("needles", way), np.arange(60)[:, None], np.arange(4)[None])
    n, long, w = [(48, 0.27, 0.017), (15, 0.34, 0.050), (4, 0.46, 0.15)][min(detail, 2)]
    if detail == 0:
        s.add([(-.012, 0, 0), (.012, 0, 0), (0, .97, 0), (0, 0, -.012), (0, 0, .012)], [(0, 1, 2), (3, 4, 2)], tint=(1.6, 0.75, 0.5))
    for i in range(n):
        t = (i + r[i, 0]) / n
        a = i * 2.399963 + r[i, 1]
        out = np.array([math.cos(a), 0, math.sin(a) * 0.8 + 0.12])
        d = unit(out * (0.95 - 0.55 * t) + np.array([0, 0.62 + 0.5 * t, 0]))
        side = unit(np.cross(d, [0.2, 1, 0.1])) * w
        foot = np.array([0, t * 0.94, 0])
        tip = foot + d * long * (0.85 + 0.3 * r[i, 2])
        s.add([foot - side, foot + side, tip], [(0, 1, 2)], tint=np.repeat((0.8 + 0.4 * r[i, 3]), 3)[:, None] * np.array([[0.85], [0.85], [1.25]]))
    return s.done()


def shapes(kind, season):
    """The shapes a tree's points choose from, for near, middle and far. The first four are blossoms if there are any."""
    if kind == "pine":
        return [[needles(w, d) for w in range(2)] for d in range(3)]
    name = SPECIES[kind]["leaf"]
    flowers = kind == "blossom" and season == "spring"
    return [([blossom(w, d) for w in range(4)] if flowers else []) + ([leaf(name, w, d) for w in range(3)] if season != "winter" or flowers else []) for d in range(3)]


# ---------------------------------------------------------------- wood

def species(kind, age=None, trunk=None):
    """The numbers of a kind, made younger or older (age 0 to 1, 0.6 as in the table), with the crown raised to trunk, a share of the height."""
    sp = dict(SPECIES[kind])
    if age is not None:
        k = age - 0.6
        for name, by in (("thick", 0.9), ("wide", 0.45), ("sag", 1.2), ("lobes", 0.6)):
            if name in sp:
                sp[name] *= max(1 + by * k, 0.25)
        if "clear" in sp:
            sp["clear"], sp["lead"] = sp["clear"] * (1 + 0.5 * k), min(max(sp["lead"] - 0.5 * k, 0), 0.92)
    if trunk is not None and "clear" in sp:
        sp["foot"], sp["clear"] = min(sp["foot"] + max(trunk - sp["clear"], -sp["foot"] + 0.02), 0.85), trunk
    return sp


def crown(kind, sp, size, seed, count):
    """Points that branches grow toward: a crown of the kind's outline, thicker toward the outside, in a few dozen
    masses with gaps between them where the sky shows."""
    want, count = count, count if kind == "bush" else count * 4
    key = M.stream_key("crown", kind, seed)
    u = M.rand(key, np.arange(count)[:, None], np.arange(4)[None])
    g = M.rand(key + 1, np.arange(12))
    h = u[:, 0] ** 0.9
    prof = np.interp(h, np.linspace(0, 1, len(sp["shape"])), sp["shape"])
    a = u[:, 1] * math.tau
    lobes = 1 + sp["lobes"] * (0.6 * np.cos(a * 2 + g[0] * math.tau + h * 3) + 0.6 * np.cos(a * 3 + g[1] * math.tau - h * 4) + 0.5 * np.cos(a * 5 + g[2] * math.tau + h * 6))
    r = u[:, 2] ** 0.42 * prof * lobes * sp["wide"]
    lean = (g[3:5] - 0.5) * 0.16
    z = sp["foot"] + h * (0.985 - sp["foot"])
    out = np.stack([np.cos(a) * r + lean[0] * z, np.sin(a) * r + lean[1] * z, z], 1)
    if kind != "bush":
        n = sp["masses"]
        q = M.rand(key + 2, np.arange(n)[:, None], np.arange(4)[None])
        i = np.arange(n)
        mh = 0.06 + 0.86 * ((i + 0.5) / n) ** 1.05
        ma = i * 2.39996 + (q[:, 0] - 0.5) * 1.3
        mr = np.interp(mh, np.linspace(0, 1, len(sp["shape"])), sp["shape"]) * sp["wide"] * (0.52 + 0.34 * q[:, 1])
        mz = sp["foot"] + mh * (0.985 - sp["foot"])
        middle = np.stack([np.cos(ma) * mr + lean[0] * mz, np.sin(ma) * mr + lean[1] * mz, mz], 1)
        wide = sp["wide"] * (0.31 + 0.23 * q[:, 2])
        off = (out[:, None] - middle[None]) * np.array([1, 1, 1.45])  # flatter than wide, as branches spread
        out = out[(np.linalg.norm(off, axis=2) < wide[None]).any(1)][:want]
    return out * size


def skeleton(kind, sp, size, seed):
    """Nodes, the node each grew from, and whether it is a tip. Always one connected tree."""
    g = M.rand(M.stream_key("trunk", kind, seed), np.arange(40))
    bush = kind == "bush"
    goal = crown(kind, sp, size, seed, 1500 if not bush else 700)
    step = size * (0.020 if not bush else 0.035)
    reach, kill = size * 0.30, size * (0.042 if not bush else 0.07)
    P, parent = [np.zeros(3)], [-1]
    if bush:  # many stems from one foot
        for i in range(7):
            a = (i + g[i]) * math.tau / 7
            at, last = np.zeros(3), 0
            d = unit(np.array([math.cos(a) * 0.75, math.sin(a) * 0.75, 0.8]))
            for _ in range(4):
                at = at + d * step
                P.append(at)
                parent.append(last)
                last = len(P) - 1
    else:
        top = sp["clear"] + (sp["lead"] * (1 - sp["clear"]) * 0.92)
        lean, sway = (g[:2] - 0.5) * 0.16, (g[2:6] - 0.5) * (0.055 if kind in ("birch", "pine") else 0.11)
        n = max(4, int(math.ceil(top * size / step)))
        z = np.linspace(0, 1, n + 1)[1:] * top
        x = lean[0] * z + sway[0] * np.sin(z * 9 + g[6] * 6) * z ** 0.5 + sway[1] * np.sin(z * 19 + g[7] * 6) * z
        y = lean[1] * z + sway[2] * np.sin(z * 8 + g[8] * 6) * z ** 0.5 + sway[3] * np.sin(z * 17 + g[9] * 6) * z
        for row in np.stack([x - lean[0] * 0, y, z], 1) * size:
            P.append(row)
            parent.append(len(P) - 2)
    P = np.array(P)
    dist, who = np.full(len(goal), np.inf), np.zeros(len(goal), int)
    low = sp["clear"] * size * 0.98
    born = np.arange(len(P))
    can = P[:, 2] >= low  # nothing sprouts from the bare trunk
    alive = np.ones(len(goal), bool)
    grown = np.zeros(len(P), int)
    for _ in range(140):
        born = born[can[born]]
        if len(born):
            d = np.linalg.norm(goal[:, None] - P[born][None], axis=2)
            m = d.argmin(1)
            near = d[np.arange(len(goal)), m]
            better = near < dist - 1e-9 * size
            dist[better], who[better] = near[better], born[m[better]]
        alive &= dist > kill
        pull = alive & (dist < reach)
        if not pull.any() or len(P) > 5200:
            break
        v = unit(goal[pull] - P[who[pull]])
        total = np.zeros((len(P), 3))
        np.add.at(total, who[pull], v)
        src = np.unique(who[pull])
        src = src[grown[src] < 3]  # three shoots from one place at most
        if not len(src):
            break
        keep_way = unit(P[src] - P[np.maximum(np.array(parent)[src], 0)] + UP * 1e-9)
        way = unit(unit(total[src]) + 0.42 * keep_way + UP * sp["up"])
        q = P[src] + way * step
        ok = np.ones(len(q), bool)
        for part in np.array_split(np.arange(len(q)), len(q) // 256 + 1):
            ok[part] = np.linalg.norm(q[part][:, None] - P[None, -900:], axis=2).min(1) > step * 0.45
        if not ok.any():
            break
        grown[src[ok]] += 1
        born = np.arange(len(P), len(P) + int(ok.sum()))
        P = np.vstack([P, q[ok]])
        parent += src[ok].tolist()
        can = np.r_[can, np.ones(len(born), bool)]
        grown = np.r_[grown, np.zeros(len(born), int)]
    parent = np.array(parent)
    kids = np.bincount(parent[1:], minlength=len(P))
    # Grown step by step, branches zigzag: ease each node toward the middle of its neighbours, forks less.
    for _ in range(4):
        mean = np.zeros_like(P)
        np.add.at(mean, parent[1:], P[1:])
        mean = np.where(kids[:, None] > 0, mean / np.maximum(kids, 1)[:, None], P)
        mid = (mean + P[np.maximum(parent, 0)]) / 2
        w = np.where(kids == 1, 0.5, np.where(kids > 1, 0.25, 0.0))[:, None]
        w[0] = 0
        P = P + (mid - P) * w
    # Weight: what reaches far out from the trunk hangs.
    out = np.zeros(len(P))
    for i in range(1, len(P)):
        out[i] = out[parent[i]] + np.linalg.norm(P[i, :2] - P[parent[i], :2])
    P[:, 2] -= sp["sag"] * out ** 2 / (size * 0.35)
    return P, parent, kids == 0


def widths(P, parent, tips, size, sp):
    """Every branch carries the wood of all it bears: r^k is the sum of its shoots'."""
    k = sp["pipe"]
    area = np.where(tips, 1.0, 0.12)
    for i in range(len(P) - 1, 0, -1):
        area[parent[i]] += area[i]
    r = area ** (1 / k)
    r = r / r[0] * sp["thick"] * size
    return np.maximum(r, size * 0.0009)


class Wood:
    """Tubes with a branch number, a place on the bark and a width at each vertex."""

    def __init__(self):
        self.co, self.faces, self.branch, self.bark, self.thick, self.uv, self.n = [], [], [], [], [], [], 0

    def tubes(self, pts, radii, sides, branch, knobs=None):
        """pts (tubes, rings, 3), radii (tubes, rings). Rings do not twist along a tube."""
        pts, radii = np.asarray(pts, float), np.asarray(radii, float)
        T, R = pts.shape[:2]
        d = unit(np.gradient(pts, axis=1))
        a = unit(np.cross(d[:, 0], [0.31, 0.95, 0.02]))
        rings = []
        run = np.concatenate([np.zeros((T, 1)), np.cumsum(np.linalg.norm(np.diff(pts, axis=1), axis=2), axis=1)], 1)
        w = np.arange(sides) * math.tau / sides
        cos, sin = np.cos(w)[None, :, None], np.sin(w)[None, :, None]
        for i in range(R):
            a = unit(a - d[:, i] * (a * d[:, i]).sum(1, keepdims=True))
            b = np.cross(d[:, i], a)
            r = radii[:, i, None, None] * (knobs[:, i, :, None] if knobs is not None else 1)
            rings.append(pts[:, i, None] + (a[:, None] * cos + b[:, None] * sin) * r)
        co = np.stack(rings, 1)  # tubes, rings, sides
        base = radii.mean(1)[:, None, None]
        self.bark.append(np.stack(np.broadcast_arrays(np.cos(w)[None, None] * base, np.sin(w)[None, None] * base, run[:, :, None]), -1).reshape(-1, 3))
        self.co.append(co.reshape(-1, 3))
        self.thick.append(np.repeat(radii.ravel(), sides))
        self.branch.append(np.repeat(np.asarray(branch), R * sides))
        t, i, s = np.meshgrid(np.arange(T), np.arange(R - 1), np.arange(sides), indexing="ij")
        q = (s + 1) % sides
        at = lambda ring, side: self.n + (t * R + ring) * sides + side
        self.faces.append(np.stack([at(i, s), at(i, q), at(i + 1, q), at(i + 1, s)], -1).reshape(-1, 4))
        around = np.maximum(np.round(base[:, 0, 0] * math.tau / 0.25), 1)  # a bark picture repeats about every quarter metre
        long = run / 0.25
        self.uv.append(np.stack([np.stack([x / sides * around[t], long[t, y]], -1) for x, y in ((s, i), (s + 1, i), (s + 1, i + 1), (s, i + 1))], -2).reshape(-1, 2))
        self.n += T * R * sides

    def done(self):
        return {k: np.concatenate(getattr(self, k)) for k in ("co", "faces", "branch", "bark", "thick", "uv")}


def branches(P, parent, r):
    """Runs of nodes from a fork to a tip, each following its widest shoot. The trunk is number 0."""
    kids = [[] for _ in P]
    for i, p in enumerate(parent.tolist()):
        if p >= 0:
            kids[p].append(i)
    out, heads = [], [(0, None)]
    while heads:
        i, came = heads.pop(0)
        run = [i]
        while kids[run[-1]]:
            nxt = sorted(kids[run[-1]], key=lambda k: (-r[k], k))
            heads += [(k, run[-1]) for k in nxt[1:]]
            run.append(nxt[0])
        out.append((came, run))
    return out


def _curve(pts, r, step, forks=()):
    """A run of nodes as a smooth line, with a ring every so often: close where it is thin, never fewer than three.
    There is always a ring at a fork, so that the branch that starts there starts inside this one."""
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))]
    n = max(3, int(round(s[-1] / step)) + 1)
    t = np.linspace(0, s[-1], n)
    if len(forks):
        at = s[forks]
        apart = np.abs(t[:, None] - at[None]).min(1) > 0.4 * s[-1] / (n - 1)
        apart[[0, -1]] = True
        t = np.unique(np.r_[t[apart], at])
    i = np.clip(np.searchsorted(s, t, "right") - 1, 0, len(s) - 2)
    u = (t - s[i]) / np.maximum(s[i + 1] - s[i], 1e-12)
    before, after = pts[np.maximum(i - 1, 0)], pts[np.minimum(i + 2, len(pts) - 1)]
    a, b = pts[i], pts[i + 1]
    u = u[:, None]
    c = 0.5 * (2 * a + (b - before) * u + (2 * before - 5 * a + 4 * b - after) * u ** 2 + (3 * a - before - 3 * b + after) * u ** 3)
    return c, np.interp(t, s, r)


def tree_wood(kind, sp, size, seed):
    """The wood of a tree, and the twigs its leaves grow on. Nothing here depends on the season or on blossom."""
    P, parent, tips = skeleton(kind, sp, size, seed)
    r = widths(P, parent, tips, size, sp)
    wood = Wood()
    runs = branches(P, parent, r)
    key = M.stream_key("wood", kind, seed)
    g = M.rand(key, np.arange(24))
    hosts, forks = [], {came for came, _run in runs}
    for b, (came, run) in enumerate(runs):
        line = ([came] if came is not None else []) + run
        if len(line) < 2:
            continue
        pts, rad = P[line].copy(), r[line].copy()
        if came is not None:
            rad[0] = min(r[came] * 0.92, rad[1] * 1.7)  # a collar where a branch leaves its bearer
        rad[-1] *= 0.55
        fat = rad.max() / size
        trunk = came is None and kind != "bush"
        sides = 24 if trunk else 12 if fat > 0.008 else 8 if fat > 0.004 else 5
        c, w = _curve(pts, rad, max(size * 0.010, min(rad.max() * 1.6, size * 0.03)), [j for j in range(1, len(line) - 1) if line[j] in forks])
        knobs = None
        if trunk:
            c = np.vstack([c[0] - [0, 0, size * 0.035], c])
            w = np.r_[w[0], w]
            up = np.maximum(c[:, 2] / size, -0.02)[:, None]
            a = np.arange(sides)[None] * math.tau / sides
            foot = np.exp(-np.maximum(up, 0) / 0.022)
            roots = 0.55 + 0.45 * np.cos(a * 5 + g[0] * 6.3 + 0.8 * np.sin(a * 2 + g[1] * 6.3)) ** 1
            knobs = (1 + foot * (0.35 + 0.85 * roots) + 0.055 * np.sin(a * 3 + g[2] * 6 + up * 30) + 0.035 * np.sin(a * 5 + g[3] * 6 - up * 47))[None]
        wood.tubes(c[None], w[None], sides, [b], knobs)
        hosts.append((b, line))
    # Twigs: on every node that is thin enough, at the angles buds sit at.
    thin = size * (0.0050 if kind != "bush" else 0.012)
    on, along, order, of = [], [], [], []
    for b, line in hosts:
        seq = 0
        for j in range(1, len(line)):
            i = line[j]
            if r[i] < thin and P[i, 2] > sp["clear"] * size * 0.8:
                on.append(i)
                along.append(P[i] - P[line[j - 1]])
                order.append(seq)
                of.append(b)
                seq += 1
    on, order, along, of = np.array(on), np.array(order), np.array(along), np.array(of)
    back = np.linalg.norm(along, axis=1)  # to the node before
    along = unit(along)
    most = 3200
    if len(on) > most:
        pick = np.sort(np.argsort(M.rand(key + 5, on))[:most])
        on, order, along, of, back = on[pick], order[pick], along[pick], of[pick], back[pick]
    rep = max(1, min(3, round(2600 / max(len(on), 1))))
    idx = np.repeat(np.arange(len(on)), rep)
    which = np.tile(np.arange(rep), len(on))
    q = M.rand(key + 2, on[idx][:, None] * 4 + which[:, None], np.arange(8)[None])
    a = (order[idx] * rep + which) * 2.399963 + q[:, 0] * 1.1
    d = along[idx]
    s1 = unit(np.cross(d, [0.31, 0.95, 0.02]))
    s2 = np.cross(d, s1)
    side = s1 * np.cos(a)[:, None] + s2 * np.sin(a)[:, None]
    end = tips[on[idx]] & (which == 0)
    way = unit(side * np.where(end, 0.15, 0.85 + 0.3 * q[:, 1])[:, None] + d * 0.72 + UP * 0.22)
    long = size * sp["twig"] * (0.55 + 0.75 * q[:, 2])
    S = 5
    t = np.linspace(0, 1, S)[None, :, None]
    wob = (q[:, 3:6] - 0.5)[:, None] * 0.22 * np.sin(t * math.pi * 1.3)
    fall = -UP * (t ** 2) * (sp["droop"] * 0.55) + UP * (t ** 2) * 0.12
    first = P[on[idx]] - along[idx] * (q[:, 6:7] * np.minimum(size * 0.018, back[idx] * 0.9)[:, None])
    pts = first[:, None] + (way[:, None] * t + wob + fall) * long[:, None, None]
    start = np.minimum(r[on[idx]] * 0.8, size * 0.0014 + 0.0004 * long)
    rad = start[:, None] * (1 - 0.72 * t[..., 0])
    number = len(runs) + on[idx] * 4 + which  # the same twig has the same number whatever else is there
    wood.tubes(pts, rad, 3, number)
    w = wood.done()
    w["twigs"] = {"pts": pts, "number": number, "long": long, "host": of[idx]}
    w["skeleton"] = {"at": P, "parent": parent, "radius": r, "branch_of": {b: line for b, line in hosts}}
    return w


def on_twigs(tw, pick, t):
    """Places at shares t of the length of twigs, and the direction of the twig there."""
    p = tw["pts"][pick]
    x = np.clip(t, 0, 0.9999) * (p.shape[1] - 1)
    i = x.astype(int)
    n = np.arange(len(pick))
    a, b = p[n, i], p[n, i + 1]
    return a + (b - a) * (x - i)[:, None], unit(b - a)


def leaves(kind, sp, size, seed, season, tw, first_shape, share):
    """Where every leaf sits: alternate along the twigs, the blades turned to the light and pulled down by their weight."""
    key = M.stream_key("leaf", kind, seed)
    n = int(sp["count"] * share)
    T = len(tw["pts"])
    if not n or not T:
        return None
    i = np.arange(n)
    q = M.rand(key, i[:, None], np.arange(8)[None])
    seat = i % (T * max(1, math.ceil(sp["count"] / T)))
    pick, place = seat % T, seat // T
    per = math.ceil(sp["count"] / T)
    t = 0.10 + 0.92 * (place + 0.35 + 0.3 * q[:, 0]) / per
    at, d = on_twigs(tw, pick, t)
    side = unit(np.cross(d, UP) + (q[:, 1:4] - 0.5) * 0.7) * np.where(place % 2, 1, -1)[:, None]
    out = unit(side * 0.85 + d * (0.55 + 0.5 * q[:, 4:5]) - UP * sp["droop"] * (0.35 + 0.9 * q[:, 5:6]))
    face = unit(UP + (q[:, 1:4] - 0.5) * 1.5 + side * 0.25)
    # Leaves are as long as in life where the tree is of common size; a larger tree has larger ones, not more, so that paint stays on it.
    area = 2 * math.pi * (sp["wide"] * size) ** 2 * 3.2
    fill = math.sqrt(area / (sp["count"] * 0.34))
    long = np.clip(fill, sp["length"] * 0.75, sp["length"] * 1.7) * (0.55 if season == "spring" and kind == "blossom" else 0.8 if season == "spring" else 1.0)
    centre = np.array([0, 0, 0.55 * size])
    sun = np.clip(np.linalg.norm((at - centre) / np.array([sp["wide"], sp["wide"], 0.45]) / size, axis=1), 0, 1.2)
    patch = M.noise(at[:, 0] / size * 5 + 31.3, at[:, 1] / size * 5 + at[:, 2] / size * 4.1, key + 9)
    colours = LEAF[kind][season if season != "winter" else "autumn"]
    if season == "autumn":
        tone = blend(colours, 1.02 - 0.55 * sun + 0.62 * patch + (q[:, 6] - 0.5) * 0.5)
    else:
        tone = blend(colours, 0.2 + 0.45 * sun + (q[:, 6] - 0.5) * 0.7)
    tone = tone * (0.82 + 0.36 * q[:, 7:8])
    stem = {"maple": 0.5, "birch": 0.3, "cherry": 0.22}.get(sp["leaf"], 0.11)
    grow = long * (0.68 + 0.55 * q[:, 5]) * (1 - 0.3 * np.clip(t - 0.75, 0, 1))
    return {"co": at + out * (grow * stem)[:, None], "turn": turn_of(out, face), "grow": grow, "shape": first_shape + (q[:, 3] * 3).astype(int).clip(0, 2), "shade": tone, "branch": tw["number"][pick], "id": i + 1, "span": long}


def flowers(size, seed, tw, bloom):
    """Cherry blossom in bunches of three to five on short spurs along the twigs. More bloom only adds bunches."""
    n = int(min(BLOOM * bloom, MOST_BLOOM))
    if n <= 0:
        return None
    key = M.stream_key("bloom", seed)
    T = len(tw["pts"])
    i = np.arange(n)
    bunch = i // 4
    g = M.rand(key, bunch[:, None], np.arange(8)[None])
    q = M.rand(key + 1, i[:, None], np.arange(8)[None])
    pick = (g[:, 0] * T).astype(int)
    at, d = on_twigs(tw, pick, 0.12 + 0.88 * g[:, 1] ** 0.8)
    a = g[:, 2] * math.tau
    s1 = unit(np.cross(d, [0.31, 0.95, 0.02]))
    out = unit(s1 * np.cos(a)[:, None] + np.cross(d, s1) * np.sin(a)[:, None] + d * 0.25)
    b = (i % 4 + g[:, 3]) * math.tau / 4
    e1 = unit(np.cross(out, [0.2, 0.4, 0.9]))
    way = unit(out * (0.55 + 0.4 * q[:, 1:2]) + (e1 * np.cos(b)[:, None] + np.cross(out, e1) * np.sin(b)[:, None]) * (0.75 + 0.3 * q[:, 2:3]) - UP * 0.28)
    area = 2 * math.pi * (SPECIES["blossom"]["wide"] * size) ** 2 * 2.2
    wide = float(np.clip(math.sqrt(area / (BLOOM * 0.55)), 0.030, 0.064))
    grow = wide * (0.8 + 0.4 * q[:, 3])
    pale = np.clip(0.25 + 0.75 * g[:, 4] ** 0.7 + (q[:, 4] - 0.5) * 0.3, 0, 1)
    tone = blend([(0.80, 0.27, 0.40), (0.89, 0.47, 0.57), (0.93, 0.66, 0.72), (0.94, 0.80, 0.81)], pale)
    shape = np.where(q[:, 5] < 0.13, 3, (q[:, 6] * 3).astype(int).clip(0, 2))
    return {"co": at, "turn": turn_of(way, e1), "grow": grow, "shape": shape, "shade": tone, "branch": tw["number"][pick], "id": i + 1_000_000, "span": wide}


def pine_wood(sp, size, seed):
    """A conifer: whorls of branches up one straight trunk, each a flat spray that sinks with age and turns up at its end."""
    key = M.stream_key("pine", seed)
    g = M.rand(key, np.arange(24))
    wood = Wood()
    z = np.linspace(0, 1, 40)
    lean = (g[:2] - 0.5) * 0.05
    pts = np.stack([lean[0] * z ** 2 + 0.006 * np.sin(z * 9 + g[2] * 6), lean[1] * z ** 2 + 0.006 * np.sin(z * 8 + g[3] * 6), z * 0.985], 1) * size
    r = sp["thick"] * size * (1 - 0.965 * z) ** 0.9 + size * 0.0006
    a = np.arange(16)[None] * math.tau / 16
    knobs = 1 + np.exp(-z[:, None] / 0.018) * (0.5 + 0.35 * np.cos(a * 5 + g[4] * 6)) + 0.03 * np.sin(a * 3 + z[:, None] * 60)
    pts = np.vstack([pts[0] - [0, 0, size * 0.035], pts])
    wood.tubes(pts[None], np.r_[r[0], r][None], 16, [0], np.vstack([knobs[:1], knobs])[None])
    level, rows = (0.07 if sp.get("clear") is None else sp["clear"]) + 0.03 * g[5], []
    w = 0
    while level < 0.975:
        n = 5 + int(M.rand(key + 1, np.array([w]))[0] * 2.2)
        u = M.rand(key + 2, w * 16 + np.arange(n)[:, None], np.arange(6)[None])
        for i in range(n):
            rows.append((level + (u[i, 0] - 0.5) * 0.016, (i + 0.5 * u[i, 1]) * math.tau / n + w * 1.9, u[i, 2], u[i, 3], w * 16 + i))
        level += 0.036 - 0.014 * level
        w += 1
    h, a, u1, u2, number = (np.array(v, float) for v in zip(*rows))
    long = size * (sp["wide"] * (1 - h) ** 0.78 * (0.78 + 0.36 * u1) + 0.012) * np.interp(h, [0, 0.12, 0.22], [0.72, 0.94, 1])
    S = 8
    t = np.linspace(0, 1, S)[None]
    rise = np.interp(h, [0, 0.4, 0.8, 1], [-0.20, 0.0, 0.42, 1.1])[:, None]
    sink = np.interp(h, [0, 0.5, 1], [0.44, 0.34, 0.10])[:, None] * (0.8 + 0.4 * u2[:, None])
    reach = t * long[:, None]
    up = (rise * t - sink * t ** 1.4 + sink * 0.62 * t ** 3.4) * long[:, None]
    foot = np.stack([np.interp(h, z, pts[1:, k] / size) for k in range(3)], 1) * size
    turn = a[:, None] + 0.12 * np.sin(t * 3 + u1[:, None] * 6)
    B = foot[:, None] + np.stack([np.cos(turn) * reach, np.sin(turn) * reach, up], -1)
    rb = np.maximum(long * 0.013, size * 0.0009)[:, None] * (1 - 0.82 * t)
    bn = 1 + number.astype(int)
    wood.tubes(B, rb, 6, bn)
    # side sprays, left and right in the plane of the branch
    m = 15
    j = np.arange(m)
    tt = 0.13 + 0.85 * (j + 0.5) / m
    k = np.repeat(np.arange(len(B)), m)
    tj = np.tile(tt, len(B))
    v = M.rand(key + 3, bn[k][:, None] * 32 + np.tile(j, len(B))[:, None], np.arange(5)[None])
    at, d = on_twigs({"pts": B}, k, np.clip(tj + (v[:, 0] - 0.5) * 0.03, 0.05, 0.99))
    flat = unit(np.cross(d, UP)) * np.where(np.tile(j, len(B)) % 2, 1, -1)[:, None]
    way = unit(flat * 0.82 + d * 0.62 + (v[:, 1:4] - 0.5) * 0.16)
    ls = long[k] * (0.52 * (1 - tj) ** 0.7 * np.minimum(tj / 0.22, 1) + 0.055) * (0.8 + 0.4 * v[:, 4])
    s = np.linspace(0, 1, 5)[None, :, None]
    Q = at[:, None] + (way[:, None] * s + UP * (-0.20 * s ** 1.5 + 0.12 * s ** 3)) * ls[:, None, None]
    sn = 100_000 + bn[k] * 32 + np.tile(j, len(B))
    wood.tubes(Q, np.maximum(ls * 0.011, size * 0.0004)[:, None] * (1 - 0.7 * s[..., 0]), 3, sn)
    out = wood.done()
    out["twigs"] = {"main": B, "main_n": bn, "main_l": long, "side": Q, "side_n": sn, "side_l": ls}
    return out


def pine_needles(size, seed, tw):
    key = M.stream_key("needle", seed)
    span = float(np.clip(size * 0.0185, 0.10, 0.30))
    rows = []
    for pts, number, long, lo in ((tw["main"], tw["main_n"], tw["main_l"], 0.12), (tw["side"], tw["side_n"], tw["side_l"], 0.0)):
        n = np.maximum(1, np.round(long * (1 - lo) / (span * 0.30)).astype(int))
        k = np.repeat(np.arange(len(pts)), n)
        j = np.arange(len(k)) - np.repeat(np.cumsum(n) - n, n)
        t = lo + (1 - lo) * (j + 0.2) / n[k]
        at, d = on_twigs({"pts": pts}, k, t)
        rows.append((at, d, number[k], number[k] * 64 + j))
    at, d, number, ident = (np.concatenate(v) for v in zip(*rows))
    q = M.rand(key, ident[:, None], np.arange(6)[None])
    fan = np.array([0, 0.95, -0.95])[ident % 3][:, None] * (0.8 + 0.4 * q[:, 5:6])
    way = unit(d + unit(np.cross(d, UP)) * fan + (q[:, :3] - 0.5) * 0.3 + UP * 0.06)
    outer = np.clip(np.linalg.norm(at[:, :2], axis=1) / (0.2 * size * np.maximum(1 - at[:, 2] / size, 0.08)), 0, 1.2)
    tone = blend(PINE, 0.15 + 0.6 * outer ** 2 + (q[:, 3] - 0.5) * 0.5) * (0.8 + 0.4 * q[:, 4:5])
    return {"co": at, "turn": turn_of(way, UP + (q[:, :3] - 0.5) * 0.5), "grow": span * (0.85 + 0.35 * q[:, 5]), "shape": (q[:, 4] * 2).astype(int), "shade": tone, "branch": number, "id": np.arange(len(at)) + 1, "span": span}


POINT = {"leaf": ("INT", "value", 1), "turn": ("QUATERNION", "value", 4), "grow": ("FLOAT", "value", 1), "shade": ("BYTE_COLOR", "color", 4), "rank": ("FLOAT", "value", 1), "number": ("INT", "value", 1),
         "branch": ("INT", "value", 1), "bark": ("FLOAT_VECTOR", "vector", 3), "thick": ("FLOAT", "value", 1)}  # what each vertex of a tree carries


def tree(kind, size, seed, season, bloom=1.0, age=None, trunk=None):
    """A whole tree as one mesh: wood, then a loose point per leaf or blossom. leaf is 0 on wood, otherwise the number of the shape plus one."""
    sp = species(kind, age, trunk)
    if kind == "pine":
        w = pine_wood(sp, size, seed)
        green = [pine_needles(size, seed, w["twigs"])]
    else:
        w = tree_wood(kind, sp, size, seed)
        tw = w["twigs"]
        if kind == "blossom" and season == "spring":
            green = [flowers(size, seed, tw, bloom), leaves(kind, sp, size, seed, season, tw, 4, 0.10)]
        else:
            green = [leaves(kind, sp, size, seed, season, tw, 0, SHARE[season])]
    green = [g for g in green if g]
    n = len(w["co"])
    many = [len(g["co"]) for g in green]
    key = M.stream_key("rank", kind, seed)

    def full(name, blank, of=None):
        return np.concatenate([np.broadcast_to(np.asarray(blank if of is None else of, float), (n, *np.shape(blank))), *(np.asarray(g[name], float).reshape(-1, *np.shape(blank)) for g in green)])
    out = {"co": np.vstack([w["co"], *(g["co"] for g in green)]).astype(np.float32), "loops": w["faces"].ravel().astype(np.int32), "sizes": np.full(len(w["faces"]), 4, np.int32), "slot": np.zeros(len(w["faces"]), np.int32),
           "uv": w["uv"].astype(np.float32), "mats": [sp["bark"] + " bark"], "smooth": True, "at": [0.0, 0.0, 0.0], "wood": n,
           "leaf": np.concatenate([np.zeros(n), *(g["shape"] + 1 for g in green)]).astype(np.int32), "turn": full("turn", (1.0, 0, 0, 0)).astype(np.float32), "grow": full("grow", 1.0).astype(np.float32),
           "rank": np.concatenate([np.zeros(n), *(M.rand(key, g["id"]) for g in green)]).astype(np.float32), "number": np.concatenate([np.arange(n) - 2 ** 30, *(g["id"] for g in green)]).astype(np.int32),
           "branch": np.concatenate([w["branch"], *(g["branch"] for g in green)]).astype(np.int32), "thick": np.concatenate([w["thick"], np.zeros(sum(many))]).astype(np.float32),
           "bark": np.vstack([w["bark"], np.zeros((sum(many), 3))]).astype(np.float32), "span": max([g["span"] for g in green], default=0.05)}
    shade = full("shade", (0.0, 0, 0))
    out["shade"] = np.column_stack([shade, np.ones(len(shade))]).astype(np.float32)
    base = {"furrowed": (0.115, 0.085, 0.062), "birch": (0.55, 0.52, 0.47), "cherry": (0.105, 0.060, 0.050), "scaly": (0.125, 0.072, 0.048)}[sp["bark"]]
    out["tint"] = np.broadcast_to(np.array(base, np.float32), (len(out["sizes"]), 3)).copy()
    return out


# ---------------------------------------------------------------- where each kind likes to grow

# Each number runs from 0 to 1. wet: 1 is the water's edge, 0.35 ordinary ground. warm: 0.6 is a mild lowland. deep: soil,
# thin on slopes. light: 1 is open sky, 0 under a closed crown. A pair is the best value and how far from it a kind still does well;
# with three, how far below and how far above. crowns: how much of its own crown and a neighbour's may share the same air.
LIKES = {
    "blossom": dict(wet=(0.50, 0.22, 0.30), warm=(0.62, 0.22), deep=0.7, light=(1.0, 0.55), crowns=0.22),
    "maple": dict(wet=(0.48, 0.20, 0.30), warm=(0.55, 0.25), deep=0.7, light=(0.8, 0.8), crowns=0.30),
    "oak": dict(wet=(0.32, 0.25, 0.22), warm=(0.65, 0.25), deep=0.8, light=(1.0, 0.6), crowns=0.18),
    "birch": dict(wet=(0.50, 0.30, 0.38), warm=(0.45, 0.30), deep=0.3, light=(1.0, 0.45), crowns=0.25),
    "broadleaf": dict(wet=(0.45, 0.22, 0.28), warm=(0.60, 0.25), deep=0.7, light=(0.9, 0.7), crowns=0.28),
    "pine": dict(wet=(0.28, 0.30, 0.28), warm=(0.38, 0.35), deep=0.2, light=(1.0, 0.6), crowns=0.28),
    "bush": dict(wet=(0.45, 0.25, 0.32), warm=(0.60, 0.30), deep=0.4, light=(0.7, 0.42), crowns=0.35),
    "grass": dict(wet=(0.36, 0.30, 0.17), warm=(0.60, 0.35), deep=0.2, light=(1.0, 0.45), crowns=1.0),
    "flower": dict(wet=(0.45, 0.20, 0.22), warm=(0.65, 0.25), deep=0.4, light=(1.0, 0.45), crowns=1.0),
    "reed": dict(wet=(1.0, 0.13, 0.30), warm=(0.60, 0.40), deep=0.2, light=(1.0, 0.75), crowns=1.0),
    "fern": dict(wet=(0.62, 0.24, 0.24), warm=(0.52, 0.25), deep=0.4, light=(0.25, 0.42), crowns=1.0),
    "moss": dict(wet=(0.72, 0.28, 0.20), warm=(0.48, 0.30), deep=0.0, light=(0.15, 0.50), crowns=1.0),
    "litter": dict(wet=(0.35, 1.0, 0.45), warm=(0.6, 1.0), deep=0.0, light=(0.0, 0.62), crowns=1.0),
    "deadwood": dict(wet=(0.4, 1.0, 0.45), warm=(0.6, 1.0), deep=0.0, light=(0.1, 0.60), crowns=1.0),
}


def suits(kind, wet, warm, deep, light):
    """How well a kind does at each place, 0 to 1: as well as the worst of what it needs allows."""
    q = LIKES[kind]

    def near(v, best, below, above=None):
        d = np.asarray(v, float) - best
        return np.exp(-(d / np.where(d < 0, below, above or below)) ** 2)
    soil = 1 - q["deep"] * (1 - np.clip(np.asarray(deep, float), 0, 1))
    return near(wet, *q["wet"]) * near(warm, *q["warm"]) * near(light, *q["light"]) * soil


# ---------------------------------------------------------------- plants near the ground

class Tuft:
    """A small plant as one mesh, with a colour at each vertex so that blades can go from dark at the foot to pale at the tip."""

    def __init__(self, mats):
        self.mats, self.co, self.loops, self.sizes, self.slot, self.tint, self.uv, self.n = mats, [], [], [], [], [], [], 0

    def add(self, co, faces, tint, slot=0, uv=None):
        co, faces = np.asarray(co, float).reshape(-1, 3), np.asarray(faces)
        self.co.append(co)
        self.loops.append(faces.ravel() + self.n)
        self.sizes.append(np.full(len(faces), faces.shape[1]))
        self.slot.append(np.full(len(faces), slot))
        self.tint.append(np.broadcast_to(tint, (len(co), 3)))
        self.uv.append(np.zeros((len(co), 2)) if uv is None else np.asarray(uv, float).reshape(-1, 2))
        self.n += len(co)

    def ribbons(self, mid, side, tint, slot=0):
        """Blades: mid (blades, rings, 3), side the half width as a vector at each ring, tint (blades, rings, 3)."""
        n, r = mid.shape[:2]
        co = np.stack([mid - side, mid + side], 2).reshape(-1, 3)
        b, i = np.meshgrid(np.arange(n), np.arange(r - 1), indexing="ij")
        k = (b * r + i).ravel() * 2
        v = np.broadcast_to(np.linspace(0, 1, r)[None, :], (n, r))
        self.add(co, np.stack([k, k + 1, k + 3, k + 2], 1), np.repeat(tint.reshape(-1, 3), 2, 0), slot, np.stack([np.stack([0 * v, v], -1), np.stack([0 * v + 1, v], -1)], 2))

    def shape(self, s, at, turn, grow, tint, slot):
        """Copies of a shared shape, baked in."""
        n, m = len(at), len(s["co"])
        co = spin(np.repeat(turn, m, 0), np.tile(s["co"].astype(float), (n, 1)) * np.repeat(grow, m)[:, None]) + np.repeat(at, m, 0)
        for size in np.unique(s["sizes"]):
            start = np.cumsum(s["sizes"]) - s["sizes"]
            f = s["loops"][start[s["sizes"] == size][:, None] + np.arange(size)[None]]
            self.add(co, (f[None] + np.arange(n)[:, None, None] * m).reshape(-1, size), np.tile(s["tint"], (n, 1)) * np.repeat(tint, m, 0), slot, np.tile(s["uv"], (n, 1)))

    def done(self):
        return {"co": np.vstack(self.co).astype(np.float32), "loops": np.concatenate(self.loops).astype(np.int32), "sizes": np.concatenate(self.sizes).astype(np.int32), "slot": np.concatenate(self.slot).astype(np.int32),
                "tint": np.vstack(self.tint).astype(np.float32), "uv": np.vstack(self.uv).astype(np.float32), "mats": self.mats, "smooth": True, "at": [0.0, 0.0, 0.0], "by": "vertex"}


GRASS = {"spring": [(0.045, 0.105, 0.014), (0.16, 0.27, 0.045), (0.36, 0.36, 0.14)], "summer": [(0.045, 0.09, 0.014), (0.15, 0.22, 0.045), (0.42, 0.35, 0.15)],
         "autumn": [(0.09, 0.075, 0.02), (0.30, 0.20, 0.055), (0.46, 0.33, 0.14)], "winter": [(0.12, 0.10, 0.05), (0.32, 0.25, 0.14), (0.48, 0.40, 0.25)]}  # foot, tip, dry


def blades(s, key, n, size, spread, tall, wide, lean, colours, dry=0.1, slot=0, rings=5):
    """Grass-like leaves that rise and bow over, some of them dry."""
    q = M.rand(key, np.arange(n)[:, None], np.arange(10)[None])
    a, b = q[:, 0] * math.tau, q[:, 2] * math.tau
    root = np.stack([np.cos(a), np.sin(a), 0 * a], 1) * (size * spread * np.sqrt(q[:, 1]))[:, None]
    way = unit(np.stack([np.cos(b), np.sin(b), 0 * b], 1) * 0.8 + root / (size * spread) * 1.1)
    h = size * (tall[0] + (tall[1] - tall[0]) * q[:, 3] ** 0.8)
    bow = lean[0] + (lean[1] - lean[0]) * q[:, 4] ** 1.5
    t = np.linspace(0, 1, rings)[None, :, None]
    mid = root[:, None] + way[:, None] * (h * bow)[:, None, None] * t ** 2.1 + UP * h[:, None, None] * (t - 0.42 * bow[:, None, None] * t ** 3)
    side = np.cross(way, UP)
    side = unit(side + way * (q[:, 5:6] - 0.5) * 1.1)[:, None] * (size * wide * (0.6 + 0.8 * q[:, 6]))[:, None, None] * (np.minimum(1, 0.55 + 1.5 * t) * (1 - t ** 2.2) + 0.03)
    tip = np.where(q[:, 7:8] < dry, colours[2], colours[1])
    low = np.where(q[:, 7:8] < dry, np.array(colours[2]) * 0.45, colours[0])
    tone = (low[:, None] + (tip - low)[:, None] * t ** 0.7) * (0.75 + 0.5 * q[:, 8])[:, None, None]
    s.ribbons(mid, side, tone, slot)
    return mid


def grass(size, seed, season):
    s = Tuft(["blade"])
    key = M.stream_key("grass", seed)
    blades(s, key, 85, size, 0.42, (0.40, 1.0), 0.0085, (0.12, 0.85), GRASS[season], {"spring": 0.05, "summer": 0.13}.get(season, 0.45))
    stems = blades(s, key + 1, 5, size, 0.3, (1.05, 1.35), 0.0035, (0.1, 0.35), GRASS[season], 0.6)
    q = M.rand(key + 2, np.arange(5)[:, None], np.arange(12)[None])
    for i, line in enumerate(stems):  # a loose head of seeds
        end, d = line[-1], unit(line[-1] - line[-2])
        for j in range(12):
            a = j * 2.4 + q[i, 0] * 6
            at = end - d * size * 0.022 * j
            out = unit(d + np.array([math.cos(a), math.sin(a), 0]) * 0.55) * size * 0.05
            w = unit(np.cross(out, UP + 0.01)) * size * 0.007
            s.add([at, at + out * 0.5 + w, at + out, at + out * 0.5 - w], [(0, 1, 2, 3)], np.array(GRASS[season][2]) * (0.7 + 0.5 * q[i, j]))
    return s.done()


def flower(size, seed, season):
    """Four wild flowers, by seed: a daisy, a pink five-petal, a blue spike and a buttercup."""
    sort = seed % 4
    s = Tuft(["blossom", "blade"])
    key = M.stream_key("flower", seed)
    dead = season == "winter"
    green = GRASS[season] if dead or season == "autumn" else [(0.035, 0.085, 0.016), (0.10, 0.20, 0.035), (0.2, 0.22, 0.06)]
    blades(s, key, 22, size, 0.28, (0.22, 0.52), 0.020 if sort != 2 else 0.009, (0.5, 1.3), green, 0.05, 1)
    stems = blades(s, key + 1, [6, 7, 8, 9][sort], size, 0.24, (0.62, 1.0), 0.0045, (0.05, 0.4), green, 0.0, 1)
    q = M.rand(key + 2, np.arange(len(stems))[:, None], np.arange(40)[None])
    petal = np.array([(0.90, 0.89, 0.85), (0.83, 0.25, 0.42), (0.27, 0.20, 0.68), (0.93, 0.66, 0.03)][sort]) if not dead else np.array((0.22, 0.16, 0.10))
    eye = np.array((0.80, 0.45, 0.03)) if not dead else np.array((0.12, 0.08, 0.05))
    for i, line in enumerate(stems):
        end, d = line[-1], unit(line[-1] - line[-2] + UP * 0.03 * size)
        u = unit(np.cross(d, [0.3, 0.9, 0.1]))
        v = np.cross(d, u)
        ring = lambda a, r, up: end + (u * np.cos(a)[:, None] + v * np.sin(a)[:, None]) * r + d * up
        if sort == 2:
            for j in range(30):
                a, up = j * 2.399963, -size * 0.30 * j / 30
                out = u * math.cos(a) + v * math.sin(a)
                at = end + d * up
                r = size * 0.026 * min(1, 0.35 + j / 12)
                w = np.cross(d, out) * r * 0.55
                s.add([at, at + out * r + w + d * r * 0.4, at + out * r * 1.5 + d * r * 0.9, at + out * r - w + d * r * 0.4], [(0, 1, 2, 3)], petal * (0.7 + 0.6 * q[i, j]))
            continue
        n, long, broad, cup = [(17, 0.082, 0.135, 0.10), (5, 0.095, 0.56, 0.35), (0, 0, 0, 0), (5, 0.052, 0.60, 0.75)][sort]
        long *= size * (0.85 + 0.3 * q[i, 0]) * (0.4 if dead else 1)
        for j in range(n):
            a = j * math.tau / n + q[i, 1] * 6
            lift = long * (cup + 0.12 * (q[i, 2 + j % 20] - 0.5))
            co = np.vstack([ring(np.array([a]), long * 0.10, 0), ring(np.array([a - broad]), long * 0.62, lift * 0.45), ring(np.array([a - broad * 0.62]), long * 0.97, lift), ring(np.array([a]), long * (0.93 if sort == 1 else 1.02), lift * 1.05),
                            ring(np.array([a + broad * 0.62]), long * 0.97, lift), ring(np.array([a + broad]), long * 0.62, lift * 0.45)])
            s.add(co, [(0, 1, 2, 3), (0, 3, 4, 5)], petal * (0.88 + 0.2 * q[i, 20 + j % 18]) * np.array([0.72, 0.95, 1, 1, 1, 0.95])[:, None])
        a = np.arange(8) * math.tau / 8
        r = size * [0.024, 0.013, 0, 0.014][sort]
        s.add(np.vstack([ring(a, r, r * 0.25), ring(a, r * 0.6, r * 0.7), [end + d * r * 0.85]]), [(k, (k + 1) % 8, 8 + (k + 1) % 8, 8 + k) for k in range(8)], eye)
        s.add(np.vstack([ring(a, r * 0.6, r * 0.7), [end + d * r * 0.85]]), [(k, (k + 1) % 8, 8) for k in range(8)], eye * 1.15)
    return s.done()


def reed(size, seed, season):
    """Cattails: long upright leaves and a few brown heads."""
    s = Tuft(["blade"])
    key = M.stream_key("reed", seed)
    fresh = season in ("spring", "summer")
    colours = [(0.05, 0.075, 0.02), (0.17, 0.23, 0.06), (0.40, 0.32, 0.15)] if fresh else [(0.14, 0.10, 0.04), (0.40, 0.29, 0.12), (0.52, 0.41, 0.22)]
    blades(s, key, 44, size, 0.17, (0.55, 1.0), 0.0075, (0.03, 0.42), colours, 0.1 if fresh else 0.4, 0, 6)
    stems = blades(s, key + 1, 4, size, 0.12, (0.86, 1.06), 0.003, (0.02, 0.10), colours)
    w = np.arange(8) * math.tau / 8
    for line in stems:
        d = unit(line[-1] - line[-2])
        u = unit(np.cross(d, [0.3, 0.9, 0.1]))
        v = np.cross(d, u)
        h, r = np.array([-.13, -.125, -.07, -.012, 0]) * size, np.array([.003, .0125, .0135, .0115, .002]) * size
        co = (line[-1] + d * h[:, None])[:, None] + (u * np.cos(w)[:, None] + v * np.sin(w)[:, None])[None] * r[:, None, None]
        i, k = np.meshgrid(np.arange(4), np.arange(8), indexing="ij")
        s.add(co, np.stack([i * 8 + k, i * 8 + (k + 1) % 8, (i + 1) * 8 + (k + 1) % 8, (i + 1) * 8 + k], -1).reshape(-1, 4), (0.115, 0.052, 0.022))
    return s.done()


def fern(size, seed, season):
    """A crown of arching fronds, each with leaflets that shorten toward the tip."""
    s = Tuft(["blade"])
    key = M.stream_key("fern", seed)
    q = M.rand(key, np.arange(11)[:, None], np.arange(8)[None])
    young, old = {"spring": ((0.07, 0.17, 0.02), (0.17, 0.32, 0.05)), "summer": ((0.035, 0.105, 0.018), (0.09, 0.20, 0.03)), "autumn": ((0.20, 0.095, 0.02), (0.44, 0.25, 0.045)), "winter": ((0.13, 0.07, 0.03), (0.26, 0.16, 0.07))}[season]
    m = 24
    t = np.linspace(0, 1, m + 1)
    for i in range(len(q)):
        a = (i + 0.7 * q[i, 0]) * math.tau / len(q)
        out = np.array([math.cos(a), math.sin(a), 0])
        long = size * (1.0 + 0.45 * q[i, 1])
        bow = 0.62 + 0.4 * q[i, 2]
        line = out * (long * bow * t ** 1.25)[:, None] + UP * (long * (0.98 * t - (0.45 + 0.4 * bow) * t ** 2.6))[:, None] * (1.05 - 0.3 * bow)
        cross = unit(np.cross(out, UP) + out * (q[i, 3] - 0.5) * 0.3)
        tone = np.array(young) + (np.array(old) - young) * (0.3 + 0.7 * q[i, 4])
        s.ribbons(line[None], np.broadcast_to(cross * size * 0.006, (1, m + 1, 3)) * (1.1 - t[None, :, None]), np.broadcast_to(tone * 0.6, (1, m + 1, 3)))
        d = unit(np.gradient(line, axis=0))
        j = np.arange(4, m)
        for sign in (-1, 1):
            reach = (long * 0.27 * np.sin(np.clip(t[j] * 1.10, 0, 1) ** 0.62 * math.pi) ** 0.85 + size * 0.012)[:, None]
            way = unit(cross * sign * 0.95 + d[j] * 0.42 - UP * 0.16)
            foot, wide = line[j], d[j] * (long / m * 0.42)
            r = np.array([0, 0.22, 0.5, 0.78, 1.0])[None, :, None]
            mid = foot[:, None] + way[:, None] * reach[:, None] * r - UP * (r ** 2) * reach[:, None] * 0.16
            half = wide[:, None] * np.array([0.55, 1.0, 0.82, 0.5, 0.05])[None, :, None]
            s.ribbons(mid, half * sign, tone * (0.7 + 0.45 * np.broadcast_to(r, (len(j), 5, 1))))
    return s.done()


def litter(size, seed, season, of="broadleaf"):
    """A patch of what a tree has dropped: leaves, or petals under a tree in blossom."""
    key = M.stream_key("litter", seed)
    petals = of == "blossom" and season == "spring"
    n = 90 if petals else 26
    q = M.rand(key, np.arange(n)[:, None], np.arange(10)[None])
    a = q[:, 0] * math.tau
    r = size * q[:, 1] ** 0.7
    s = Tuft(["blossom"] if petals else ["foliage"])
    at = np.stack([np.cos(a) * r, np.sin(a) * r, size * 0.004 + (0.006 if petals else 0.016) * q[:, 2]], 1)
    b = q[:, 3] * math.tau
    along = np.stack([np.cos(b), np.sin(b), (q[:, 4] - 0.5) * 0.35], 1)
    face = unit(np.stack([(q[:, 5] - 0.5) * 0.7, (q[:, 6] - 0.5) * 0.7, np.where(q[:, 7] < 0.35, -1.0, 1.0)], 1))
    turn = turn_of(along, face)
    if petals:
        p = {"co": np.array([(0, 0, 0), (-.42, .5, .10), (-.2, 1, .16), (.2, 1, .16), (.42, .5, .10)], np.float32), "loops": np.arange(5, dtype=np.int32), "sizes": np.array([5], np.int32), "uv": np.zeros((5, 2), np.float32), "tint": np.ones((5, 3), np.float32)}
        s.shape(p, at, turn, 0.016 * (0.8 + 0.5 * q[:, 8]), blend([(0.86, 0.45, 0.55), (0.94, 0.72, 0.76), (0.94, 0.82, 0.82)], q[:, 9]), 0)
        return s.done()
    of = "broadleaf" if of in ("pine", "bush") or of not in LEAF else of
    sp = SPECIES[of]
    tone = blend(LEAF[of]["autumn"][:3], q[:, 9]) * (0.45 + 0.45 * q[:, 8:9]) * (1.0 if season == "autumn" else 0.55)
    for w in range(3):
        k = np.flatnonzero((q[:, 2] * 3).astype(int).clip(0, 2) == w)
        if len(k):
            s.shape(leaf(sp["leaf"], w, 1 if sp["leaf"] != "oak" else 0), at[k], turn[k], sp["length"] * (0.75 + 0.5 * q[k, 8]), tone[k], 0)
    return s.done()


MOSS = {"spring": [(0.030, 0.060, 0.010), (0.115, 0.185, 0.022)], "summer": [(0.026, 0.050, 0.010), (0.095, 0.150, 0.020)], "autumn": [(0.034, 0.048, 0.011), (0.120, 0.130, 0.024)], "winter": [(0.028, 0.044, 0.012), (0.075, 0.105, 0.024)]}


def moss(size, seed, season):
    """A cushion of moss: low domes that run into each other, set all over with short shoots."""
    key = M.stream_key("moss", seed)
    s = Tuft(["blade"])
    g = M.rand(key, np.arange(9)[:, None], np.arange(4)[None])
    a = g[:, 0] * math.tau
    mid = np.stack([np.cos(a), np.sin(a)], 1) * (size * 0.72 * np.sqrt(np.arange(9) / 9))[:, None]
    wide = size * (0.24 + 0.22 * g[:, 1])
    tall = wide * (0.22 + 0.16 * g[:, 2])

    def top(p):
        d = np.linalg.norm(p[:, None] - mid[None], axis=2) / wide[None]
        return (np.maximum(1 - d ** 2, 0) ** 0.5 * tall[None]).max(1)
    low, high = np.array(MOSS[season])
    rings, sides = 7, 26
    w = np.arange(sides) * math.tau / sides
    for k in range(9):  # the ground of each dome, dark between the shoots
        t = np.linspace(0, 1, rings)[1:]
        p = np.concatenate([mid[k][None], (mid[k][None, None] + np.stack([np.cos(w), np.sin(w)], 1)[None] * (t * wide[k])[:, None, None]).reshape(-1, 2)])
        q = np.arange(sides)
        s.add(np.column_stack([p, np.maximum(1 - (np.r_[0, np.repeat(t, sides)]) ** 2, 0) ** 0.5 * tall[k] - 0.004 * size]), np.stack([q * 0, 1 + q, 1 + (q + 1) % sides], 1), low + (high - low) * 0.28)
        i, j = (v.ravel() for v in np.meshgrid(np.arange(rings - 2), q, indexing="ij"))
        s.loops.append(np.stack([1 + i * sides + j, 1 + (i + 1) * sides + j, 1 + (i + 1) * sides + (j + 1) % sides, 1 + i * sides + (j + 1) % sides], 1).ravel() + s.n - len(p))
        s.sizes.append(np.full(len(i), 4))
        s.slot.append(np.zeros(len(i), int))
    n = 2600
    q = M.rand(key + 1, np.arange(n)[:, None], np.arange(9)[None])
    of = np.searchsorted(np.cumsum(wide ** 2) / (wide ** 2).sum(), (np.arange(n) + 0.5) / n).clip(0, 8)
    many = np.bincount(of, minlength=9)
    turn = np.arange(n) - np.searchsorted(of, of)  # a sunflower's order covers each dome evenly
    a = turn * 2.39996 + (q[:, 1] - 0.5) * 0.7
    p = mid[of] + np.stack([np.cos(a), np.sin(a)], 1) * (wide[of] * np.sqrt((turn + q[:, 2]) / many[of]) * 1.02)[:, None]
    root = np.column_stack([p, top(p) - 0.006 * size])
    out = unit(np.column_stack([(p - mid[of]) / wide[of][:, None], np.full(n, 0.9)]) + (q[:, 3:6] - 0.5) * 0.9)
    long = size * (0.045 + 0.05 * q[:, 6])
    t = np.linspace(0, 1, 3)[None, :, None]
    line = root[:, None] + out[:, None] * (long[:, None, None] * t)
    side = unit(np.cross(out, q[:, 3:6] - 0.5 + 1e-3))[:, None] * (size * 0.0075) * np.array([0.8, 1.0, 0.12])[None, :, None]
    tone = (low + (high - low) * (t ** 0.8)) * (0.7 + 0.6 * q[:, 7])[:, None, None]
    s.ribbons(line, side, tone)
    return s.done()


def deadwood(size, seed, season):
    """A fallen limb with the stubs of its branches, moss on its upper side."""
    key = M.stream_key("deadwood", seed)
    g = M.rand(key, np.arange(12))
    wood = Wood()
    t = np.r_[-0.5, -0.4985, np.linspace(-0.47, 0.5, 22)]
    thick = size * (0.032 + 0.028 * g[0])
    line = np.stack([t * size, 0.05 * size * np.sin(t * 5 + g[1] * 6), thick * 0.72 + 0.012 * size * np.sin(t * 9 + g[2] * 6)], 1)
    rad = thick * np.interp(t, [-0.5, -0.4985, -0.47, 0.42, 0.5], [0.02, 0.9, 1.0, 0.62, 0.05]) * (1 + 0.07 * np.sin(t * 40 + g[3] * 6))
    sides = 14
    w = np.arange(sides) * math.tau / sides
    knobs = 1 + 0.06 * np.sin(w * 3 + t[:, None] * 8)[None] + 0.04 * np.sin(w * 5 - t[:, None] * 17)[None]
    wood.tubes(line[None], rad[None], sides, [0], knobs)
    for i in range(5):
        q = M.rand(key + 1 + i, np.arange(6))
        k = int(4 + q[0] * 15)
        a = q[1] * math.pi
        way = unit(np.array([0.7, math.cos(a), 0.15 + math.sin(a)]))
        long = size * (0.05 + 0.24 * q[2] ** 2)
        s5 = np.linspace(0, 1, 5)
        wood.tubes((line[k] + way * (s5 * long)[:, None] + UP * (-(s5 ** 2) * long * 0.25)[:, None])[None], (rad[k] * (0.5 - 0.2 * q[3]) * (1 - 0.7 * s5))[None], 6, [i + 1])
    d = wood.done()
    out = {"co": d["co"].astype(np.float32), "loops": d["faces"].ravel().astype(np.int32), "sizes": np.full(len(d["faces"]), 4, np.int32), "uv": d["uv"].astype(np.float32), "slot": np.zeros(len(d["faces"]), np.int32),
           "mats": ["furrowed bark"], "smooth": True, "at": [0.0, 0.0, 0.0], "by": "vertex", "bark": d["bark"].astype(np.float32), "thick": d["thick"].astype(np.float32)}
    up = np.zeros((len(out["co"]), 3))
    f = d["faces"]
    normal = np.cross(out["co"][f[:, 2]] - out["co"][f[:, 0]], out["co"][f[:, 3]] - out["co"][f[:, 1]])
    for k in range(4):
        np.add.at(up, f[:, k], normal)
    up = unit(up)[:, 2]
    x = out["co"] / size
    grown = np.clip((up * 0.9 + M.noise(x[:, 0] * 9 + 40.2, x[:, 1] * 9 + x[:, 2] * 7 + 3.1, key) * 1.1 - 0.55) * 3, 0, 1)[:, None]
    out["tint"] = (np.array([0.105, 0.082, 0.064]) * (1 - grown) + np.array(MOSS[season][1]) * 0.9 * grown).astype(np.float32)
    return out


def plant(kind, size, seed, season, bloom=1.0, **more):
    """Anything that grows."""
    if kind in SPECIES:
        return tree(kind, size, seed, season, bloom, **more)
    return {"grass": grass, "flower": flower, "reed": reed, "fern": fern, "litter": litter, "moss": moss, "deadwood": deadwood}[kind](size, seed, season, **more)
