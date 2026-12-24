"""The long dragon's body as numbers: where its bones are, a solid sculpted from
smoothly joined volumes, antlers, claws, mane and the weight of every point on
every bone. numpy only, plus openvdb for turning the solid into a surface.

The dragon faces -Y, its left is +X, up is +Z, in meters at its natural size
(about 26 m from nose to tail tip, a meter thick). It has no wings."""

import numpy as np

HEAD = np.array([0.0, -3.30, 0.0])   # where the skull meets the neck
HS = 2.15                            # size of the head
MUZZLE = 0.62                        # how long the muzzle is drawn
CHEST = -0.30                        # y of the joint the neck and the back grow from
STEP, SPINES = 0.62, 34              # length and number of the bones behind it
LENGTH = 25.7


def A(*v):
    return np.array(v, float)


def smooth(x, lo, hi):
    t = np.clip((np.asarray(x, float) - lo) / (hi - lo), 0, 1)
    return t * t * (3 - 2 * t)


# ------------------------------------------------------------------ bones

NECK = [(-.30 - .60 * i, 0.0) for i in range(6)]
SPINE = [(CHEST + STEP * i, 0.0) for i in range(SPINES + 1)]
HIP = 15                                               # the hind legs hang on this bone of the back
ARM = [A(.34, .02, -.16), A(.74, .52, -.56), A(.70, -.04, -1.06), A(.70, -.36, -1.20)]
LEG = [A(.32, 8.80, -.12), A(.74, 8.24, -.52), A(.70, 8.98, -1.00), A(.70, 8.64, -1.18)]


def head_point(x, f, z):
    """Head coordinates: x to its left, f forward from the skull base (the nose is
    at 1, the eyes at 0.4), z up."""
    return HEAD + HS * A(x, -(f if f < .42 else .42 + (f - .42) * MUZZLE), z)


def forward(y):
    """The f of head_point for a place along the body."""
    f = (HEAD[1] - np.asarray(y, float)) / HS
    return np.where(f < .42, f, .42 + (f - .42) / MUZZLE)


def bones():
    """Name, head, tail, parent. Mirrored ones end in .L and .R."""
    out = [("root", A(0, CHEST, 0), A(0, CHEST - .5, 0), None)]
    last = "root"
    for i in range(len(NECK) - 1):
        out.append((f"neck.{i + 1}", A(0, *NECK[i]), A(0, *NECK[i + 1]), last))
        last = f"neck.{i + 1}"
    out += [("head", HEAD, head_point(0, 1.0, 0), last), ("jaw", head_point(0, .16, -.03), head_point(0, .92, -.05), "head")]
    last = "root"
    for i in range(SPINES):
        out.append((f"spine.{i + 1}", A(0, *SPINE[i]), A(0, *SPINE[i + 1]), last))
        last = f"spine.{i + 1}"
    for n, path, _ in MANE:
        if n.endswith("mid"):
            out += [(f"{n}.{k + 1}", path[k], path[k + 1], ("jaw" if n.startswith("beard") else "head") if k == 0 else f"{n}.{k}") for k in range(3)]
    side = [("lid", EYE, EYE + HS * A(.03, -.09, 0), "head"), ("lowlid", EYE, EYE + HS * A(.03, -.08, 0), "head"),
            ("eye", EYE, EYE + HS * A(.10, -.05, 0), "head"),
            ("ear", head_point(.17, .02, .06), head_point(.36, -.26, .10), "head"),
            ]
    w = WHISKER
    side += [(f"whisker.{i + 1}", w[i], w[i + 1], "head" if i == 0 else f"whisker.{i}") for i in range(4)]
    for n, path, _ in MANE:
        if not n.endswith("mid"):
            side += [(f"{n}.{k + 1}", path[k], path[k + 1], "head" if k == 0 else f"{n}.{k}") for k in range(3)]
    for n, c, parent in (("arm", ARM, "spine.1"), ("leg", LEG, f"spine.{HIP}")):
        side += [(f"{n}.upper", c[0], c[1], parent), (f"{n}.lower", c[1], c[2], f"{n}.upper"), (f"{n}.foot", c[2], c[3], f"{n}.lower")]
    mid = {b[0] for b in out}
    for s, m in ((".L", 1), (".R", -1)):
        flip = A(m, 1, 1)
        out += [(n + s, h * flip, t * flip, p if p in mid else p + s) for n, h, t, p in side]
    return out


EYE = head_point(.112, .385, .096)
WHISKER = [head_point(.060, .93, .030), head_point(.24, .92, .05), head_point(.46, .60, .0), head_point(.58, .05, -.08), head_point(.56, -.62, -.05)]
# locks that move together: a chain of three bones each, where it grows, streaming back and out
MANE = [("mane.mid", [head_point(0, .02, .17), head_point(0, -.26, .36), head_point(0, -.60, .42), head_point(0, -1.0, .40)], .10),
        ("beard.mid", [head_point(0, .62, -.10), head_point(0, .44, -.26), head_point(0, .20, -.38), head_point(0, -.08, -.44)], .05),
        ("mane.up", [head_point(.10, .02, .13), head_point(.24, -.24, .27), head_point(.33, -.56, .31), head_point(.36, -.94, .27)], .10),
        ("mane.low", [head_point(.13, .06, .0), head_point(.28, -.18, .0), head_point(.36, -.46, -.03), head_point(.38, -.80, -.07)], .10),
        ("jowl", [head_point(.10, .12, -.11), head_point(.19, -.10, -.21), head_point(.23, -.34, -.27), head_point(.24, -.60, -.29)], .08)]


# ------------------------------------------------------------- the solid

def _cone(p, a, b, ra, rb):
    """Distance to a rounded, tapering limb."""
    d = b - a
    t = np.clip(((p - a) @ d) / (d @ d), 0, 1)
    return np.linalg.norm(p - a - t[..., None] * d, axis=-1) - (ra + (rb - ra) * t)


def _egg(p, c, r, turn=0.0):
    """Distance, close enough, to an ellipsoid; turn tips its front up."""
    q = p - c
    if turn:
        s, k = np.sin(np.radians(turn)), np.cos(np.radians(turn))
        q = np.stack([q[..., 0], q[..., 1] * k + q[..., 2] * s, -q[..., 1] * s + q[..., 2] * k], -1)
    r = np.asarray(r, float)
    a, b = np.linalg.norm(q / r, axis=-1), np.linalg.norm(q / (r * r), axis=-1)
    return a * (a - 1) / np.maximum(b, 1e-6)


class Solid:
    """A distance field on a grid of the left half; mirrored at the end."""

    def __init__(self, lo, hi, step):
        self.lo, self.step = np.array([-3 * step, lo[1], lo[2]]), step
        self.n = np.ceil((np.array(hi) - self.lo) / step).astype(int) + 1
        self.f = np.full(self.n, 0.3, np.float32)

    def _box(self, lo, hi):
        a = np.clip(np.floor((np.asarray(lo) - self.lo) / self.step).astype(int), 0, self.n)
        b = np.clip(np.ceil((np.asarray(hi) - self.lo) / self.step).astype(int) + 1, 0, self.n)
        s = tuple(slice(x, y) for x, y in zip(a, b))
        axes = [self.lo[i] + self.step * np.arange(a[i], b[i]) for i in range(3)]
        return s, axes

    def join(self, fn, lo, hi, k=0.05, cut=False):
        pad = k + 0.06
        s, ax = self._box(np.asarray(lo) - pad, np.asarray(hi) + pad)
        if min(len(a) for a in ax) == 0:
            return
        p = np.stack(np.meshgrid(*ax, indexing="ij"), -1)
        d, f = fn(p), self.f[s]
        if cut:
            h = np.clip(k - np.abs(f + d), 0, None) / k
            self.f[s] = np.maximum(f, -d) + h * h * k / 4
        else:
            h = np.clip(k - np.abs(f - d), 0, None) / k
            self.f[s] = np.minimum(f, d) - h * h * k / 4

    def limb(self, a, b, ra, rb, k=0.05):
        r = max(ra, rb)
        self.join(lambda p: _cone(p, a, b, ra, rb), np.minimum(a, b) - r, np.maximum(a, b) + r, k)

    def egg(self, c, r, k=0.05, turn=0.0, cut=False):
        m = max(r) if turn else np.asarray(r)
        self.join(lambda p: _egg(p, c, r, turn), c - m, c + m, k, cut)

    def surface(self, keep=None):
        import openvdb
        g = openvdb.FloatGrid(0.3)
        full = np.concatenate([self.f[:3:-1], self.f[3:]], 0)  # mirror around x = 0
        g.copyFromArray(np.clip(full, -3 * self.step, 3 * self.step).astype(np.float32))
        g.background = 3 * self.step
        v, quads = g.convertToQuads(0.0)
        origin = np.array([-(self.n[0] - 4) * self.step, self.lo[1], self.lo[2]])
        v = v * self.step + origin
        if keep is not None:
            ok = keep(v)
            quads = quads[ok[quads].all(1)]
        used = np.unique(quads)
        at = np.full(len(v), -1)
        at[used] = np.arange(len(used))
        return v[used], at[quads][:, ::-1]


# along y: center height, half width, height above and below the center
_BODY = np.array([
    # y      z    wide  up    down
    [-3.75, .02, .27, .26, .25], [-3.30, .0, .285, .285, .275], [-2.70, .0, .305, .325, .315], [-1.90, .0, .350, .375, .370],
    [-1.10, .0, .415, .440, .440], [-.30, .0, .475, .490, .510], [1.0, .0, .500, .520, .530], [3.5, .0, .515, .535, .530],
    [6.5, .0, .500, .520, .510], [8.8, .0, .475, .490, .490], [10.5, .0, .400, .420, .420], [13.0, .0, .305, .325, .325],
    [15.5, .0, .220, .240, .240], [18.0, .0, .135, .150, .150], [19.8, .0, .070, .080, .080], [20.8, .0, .022, .026, .026]])


def _curve(y, col):
    """Smooth through the table: Catmull-Rom slopes, so there are no creases."""
    x, v = _BODY[:, 0], _BODY[:, col]
    m = np.gradient(v, x)
    i = np.clip(np.searchsorted(x, y) - 1, 0, len(x) - 2)
    h = x[i + 1] - x[i]
    t = np.clip((y - x[i]) / h, 0, 1)
    return ((2 * t ** 3 - 3 * t ** 2 + 1) * v[i] + (t ** 3 - 2 * t ** 2 + t) * h * m[i]
            + (-2 * t ** 3 + 3 * t ** 2) * v[i + 1] + (t ** 3 - t ** 2) * h * m[i + 1])


def _trunk(p):
    y = p[..., 1]
    line = y[0, :, 0]
    zc, w, up, dn = (_curve(line, c)[None, :, None] for c in (1, 2, 3, 4))
    z = p[..., 2] - zc
    h = np.where(z > 0, up, dn)
    a = np.sqrt((p[..., 0] / w) ** 2 + (z / h) ** 2)
    keel = 0.10 * w * np.exp(-(p[..., 0] / (0.16 * w)) ** 2) * (z > 0)  # a low ridge along the back
    return (a - 1) * np.minimum(w, h) * np.where(a > 1, 1, .9) - keel


def _head(s):
    h = head_point
    e = lambda x, f, z, r, k=.05, turn=0.0, cut=False: s.egg(h(x, f, z), HS * np.array([r[0], r[1], r[2]]), k, turn, cut)
    e(0, .17, .045, (.150, .25, .150), .10)
    e(.075, .10, -.03, (.095, .17, .110), .08)          # jaw muscle
    # the upper jaw: a long soft wedge, flat below at the mouth line
    def snout(p):
        f, x, z = forward(p[..., 1]), p[..., 0] / HS, (p[..., 2] - HEAD[2]) / HS
        wide = np.interp(f, [.10, .35, .60, .85, .97, 1.04], [.140, .126, .100, .098, .078, .02])
        top = np.interp(f, [.10, .35, .50, .65, .85, .97, 1.04], [.150, .150, .112, .088, .084, .060, .01])
        low = mouth_line(f)
        c, t = (top + low) / 2, np.maximum((top - low) / 2, .01)
        n = 2.7
        a = (np.abs(x / wide) ** n + np.abs((z - c) / t) ** n) ** (1 / n)
        d = (a - 1) * np.minimum(wide, t)
        return HS * np.maximum(d, np.maximum(f - 1.04, .1 - f))
    s.join(snout, A(-.1, h(0, 1.1, 0)[1], h(0, 0, -.12)[2]), A(.3, h(0, .02, 0)[1], h(0, 0, .25)[2]), .035)
    s.limb(h(.118, .50, .118), h(.150, .30, .172), .024 * HS, .034 * HS, .045)  # brow
    s.limb(h(.150, .30, .172), h(.135, .08, .165), .034 * HS, .030 * HS, .05)
    e(.060, .915, .082, (.044, .070, .040), .035)       # nose wings
    e(0, .72, .085, (.020, .20, .020), .04)             # bridge of the nose
    s.limb(h(.120, .42, .030), h(.135, .16, .01), .022 * HS, .034 * HS, .05)    # cheekbone
    e(.124, .385, .098, (.056, .068, .054), .022, 0, True)  # eye socket
    s.limb(h(.084, .47, .140), h(.098, .28, .168), .026 * HS, .036 * HS, .03)  # closes the gap the socket cuts between brow and skull
    e(.078, .975, .086, (.016, .028, .015), .012, 0, True)  # nostril


def mouth_line(f):
    """Height of the mouth along the head: level, then a small smile at the corner."""
    return -.028 + .034 * smooth(f, .46, .24) + .012 * np.sin(np.clip((f - .45) / .5, 0, 1) * np.pi)


def _jaw_solid(step):
    lo, hi = A(0, head_point(0, 1.06, 0)[1], head_point(0, 0, -.22)[2]), A(.26, head_point(0, .02, 0)[1], head_point(0, 0, .08)[2])
    s = Solid(lo, hi, step)

    def jaw(p):
        f, x, z = forward(p[..., 1]), p[..., 0] / HS, (p[..., 2] - HEAD[2]) / HS
        wide = np.interp(f, [.08, .30, .60, .85, .94, 1.0], [.110, .110, .090, .082, .062, .012])
        deep = np.interp(f, [.08, .30, .60, .85, .94, 1.0], [.100, .082, .055, .045, .036, .012])
        top = mouth_line(f) - .004
        c, t = top - deep / 2, deep / 2
        a = (np.abs(x / wide) ** 2.6 + np.abs((z - c) / t) ** 2.6) ** (1 / 2.6)
        d = (a - 1) * np.minimum(wide, t)
        return HS * np.maximum(d, np.maximum(f - 1.0, .08 - f))
    s.join(jaw, lo + .07, hi - .07, .02)
    s.egg(head_point(0, .885, -.075), HS * A(.030, .045, .030), .04)  # chin
    return s


def _limbs(s):
    for c, n, r in ((ARM, 0, 1.0), (LEG, 1, 1.12)):
        s.egg(c[0] + A(-.04, 0, 0), (.26 * r, .46 * r, .32 * r), .16)           # shoulder or thigh
        s.limb(c[0], c[1], .220 * r, .135 * r, .12); s.limb(c[1], c[2], .150 * r, .088, .07); s.limb(c[2], c[3], .092, .092, .05)
        s.egg(c[0] * .45 + c[1] * .55 + A(.02, .03, 0), (.16 * r, .22 * r, .17 * r), .10)
        for q in toes(n):
            s.limb(q[0], q[1], .060, .050, .035); s.limb(q[1], q[2], .050, .038, .02)
            s.egg(q[1], (.056, .056, .050), .02)


def toes(which):
    """Three long toes forward and one back, each a chain of three points."""
    c = (ARM, LEG)[which]
    base, out = c[3], []
    for dx, fwd in ((-.19, .36), (0, .46), (.19, .36)):
        k = base + A(dx * .45, -.02, -.01)
        out.append([k, k + A(dx * .6, -fwd * .55, .05), k + A(dx * 1.0, -fwd, -.07)])
    k = c[2] * .35 + c[3] * .65
    out.append([k, k + A(-.04, .18, -.07), k + A(-.06, .29, -.17)])
    return out


def solid(lo, hi, step):
    s = Solid(lo, hi, step)
    s.join(_trunk, A(-.1, -3.62, -.7), A(.62, 20.85, .7), .02)
    _limbs(s)
    _head(s)
    return s


# ------------------------------------------------------------ thin parts

def tube(path, radius, sides=10, flat=1.0, cap=True):
    """A round strip along a path; returns points, quads and place along it."""
    p = np.asarray(path, float)
    r = np.broadcast_to(radius, len(p))
    t = np.gradient(p, axis=0)
    t /= np.linalg.norm(t, axis=1, keepdims=True)
    u = np.cross(t[0], A(0, 0, 1.0)); u = u if np.linalg.norm(u) > .1 else np.cross(t[0], A(0, 1.0, 0))
    v, along = [], []
    for i in range(len(p)):
        u = u - t[i] * (u @ t[i]); u /= np.linalg.norm(u)
        w = np.cross(t[i], u)
        a = np.arange(sides) / sides * 2 * np.pi
        v.append(p[i] + r[i] * (np.cos(a)[:, None] * u + flat * np.sin(a)[:, None] * w))
        along += [i / (len(p) - 1)] * sides
    i, j = np.meshgrid(np.arange(len(p) - 1), np.arange(sides), indexing="ij")
    q = np.stack([i * sides + j, i * sides + (j + 1) % sides, (i + 1) * sides + (j + 1) % sides, (i + 1) * sides + j], -1).reshape(-1, 4)
    faces = q.tolist()
    if cap:
        faces += [list(range(sides))[::-1], [(len(p) - 1) * sides + k for k in range(sides)]]
    return np.concatenate(v), faces, np.array(along)


def bend(points, n):
    """A smooth curve through a few points."""
    p = np.asarray(points, float)
    q = np.concatenate([[2 * p[0] - p[1]], p, [2 * p[-1] - p[-2]]])
    out = []
    for x in np.linspace(0, len(p) - 1, n):
        i = min(int(x), len(p) - 2); t = x - i
        a, b, c, d = q[i:i + 4]
        out.append(.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t * t + (3 * b - a - 3 * c + d) * t ** 3))
    return np.array(out)


def grid_faces(n, m):
    i, j = np.meshgrid(np.arange(n - 1), np.arange(m - 1), indexing="ij")
    return np.stack([i * m + j, i * m + j + 1, (i + 1) * m + j + 1, (i + 1) * m + j], -1).reshape(-1, 4).tolist()


def chain_weights(u, at, names, soft=0.35):
    """Weights of the bones between the marks at[i] and at[i + 1], blended over the joints."""
    u = np.asarray(u, float)
    out = {}
    size = np.diff(at)
    edge = [np.ones_like(u)]
    for i in range(1, len(size)):
        half = soft * min(size[i - 1], size[i])
        edge.append(smooth(u, at[i] - half, at[i] + half))
    edge.append(np.zeros_like(u))
    for i, n in enumerate(names):
        w = edge[i] * (1 - edge[i + 1]) if i + 1 < len(names) else edge[i]
        out[n] = out.get(n, 0) + w
    return out


# ------------------------------------------------------------- weights

def _project(p, chain):
    """Nearest place on a chain: distance, and how far along it (0 to 1 by length)."""
    c = np.asarray(chain, float)
    seg = np.linalg.norm(np.diff(c, axis=0), axis=1); at = np.concatenate([[0], np.cumsum(seg)]) / seg.sum()
    best, where = np.full(len(p), 1e9), np.zeros(len(p))
    for i in range(len(c) - 1):
        d = c[i + 1] - c[i]
        t = np.clip((p - c[i]) @ d / (d @ d), 0, 1)
        e = np.linalg.norm(p - c[i] - t[:, None] * d, axis=1)
        near = e < best
        best[near], where[near] = e[near], (at[i] + t * (at[i + 1] - at[i]))[near]
    return best, where, at


BACK = [f"spine.{i + 1}" for i in range(SPINES)]


def spine_weights(y):
    """Neck and back share every point over three bones, so that tight bends stay round."""
    ys = np.concatenate([[p[0] for p in NECK[::-1]], [p[0] for p in SPINE[1:]]])
    names = [f"neck.{i}" for i in (5, 4, 3, 2, 1)] + BACK
    u = np.interp(np.asarray(y, float), ys, np.arange(len(ys)))
    out, total = {}, 0
    for i, n in enumerate(names):
        x = np.abs(u - (i + .5))
        out[n] = np.where(x < .5, .75 - x * x, np.where(x < 1.5, .5 * (1.5 - x) ** 2, 0))
        total = total + out[n]
    return {n: w / total for n, w in out.items()}


_YS = np.linspace(-3.8, 20.9, 800)
_ROWS = np.concatenate([[0], np.cumsum(np.diff(_YS) / (.112 * _curve(_YS[1:], 2)))])


def scale_place(p):
    """Where a point lies in the rows of scales: around the body and along it. Scales shrink with the body."""
    zc, wide = _curve(p[:, 1], 1), _curve(p[:, 1], 2)
    turn = np.arctan2(p[:, 0] / wide, (p[:, 2] - zc) / _curve(p[:, 1], 3))
    return turn / np.pi * 7, np.interp(p[:, 1], _YS, _ROWS)


def body_weights(p):
    """Every body point's share of every bone, plus colour masks."""
    spine = spine_weights(p[:, 1])
    # the skull: everything in front of the last joint, with a soft nape
    skull = smooth(p[:, 1], HEAD[1] + .26, HEAD[1] - .12)
    total = {k: v * (1 - skull) for k, v in spine.items()}
    total["head"] = skull
    zc, wide, up, dn = (_curve(p[:, 1], c) for c in (1, 2, 3, 4))
    z = p[:, 2] - zc
    own = (np.sqrt((p[:, 0] / wide) ** 2 + (z / np.where(z > 0, up, dn)) ** 2) - 1) * np.minimum(wide, up)
    limb_share = np.zeros(len(p))
    for s, m in ((".L", 1), (".R", -1)):
        q = p * A(m, 1, 1)
        for c, r, bones_ in ((ARM + [toes(0)[1][2]], [.22, .14, .09, .09, .04], ["arm.upper", "arm.lower", "arm.foot", "arm.foot"]),
                             (LEG + [toes(1)[1][2]], [.25, .15, .09, .09, .04], ["leg.upper", "leg.lower", "leg.foot", "leg.foot"])):
            d, u, at = _project(q, c)
            d = d - np.interp(u, at, r)
            for toe in toes(0 if c[0] is ARM[0] else 1):              # every toe belongs to the foot
                e, _, _ = _project(q, toe)
                e = e - .05
                near = e < d
                d, u = np.where(near, e, d), np.where(near, 1.0, u)
            # the nearer of limb and trunk wins, with a soft shoulder
            share = smooth(own - np.maximum(d, 0), .0, .20) * smooth(q[:, 0], .06, .26) * smooth(d, .40, .10)
            share = np.where((u > .55) & (d < .12) & (q[:, 0] > .1), 1.0, share)
            share = np.minimum(share, 1 - limb_share)
            limb_share += share
            for k in total:
                total[k] = total[k] * (1 - share)
            for k, x in chain_weights(u, at, [b + s for b in bones_], .40).items():
                total[k] = total.get(k, 0) + x * share
    # colour: how much of the light belly colour, and the inside of the mouth
    low = -z / np.maximum(dn, 1e-6)
    belly = smooth(low, .30, .56) * (1 - smooth(limb_share, .2, .8)) * (1 - skull)
    hz = (p[:, 2] - HEAD[2]) / HS
    belly = np.maximum(belly, skull * smooth(hz, .035, -.02))
    return total, belly, limb_share, skull


def horns():
    """Antlers with tines, and small cheek spikes: (path, radii, bone)."""
    out = []
    h = head_point
    for s, m in ((".L", 1), (".R", -1)):
        f = A(m, 1, 1)
        beam = bend([h(.085, .10, .15), h(.15, -.04, .30), h(.24, -.24, .43), h(.29, -.50, .50), h(.27, -.80, .62)], 44)
        out.append((beam * f, .046 * HS, "head"))
        for at, d, long_, r in ((9, (.05, .20, .17), 1.0, .028), (20, (.17, -.02, .16), 1.0, .027), (30, (-.02, -.02, .20), .8, .021)):
            b = beam[at]
            e = b + HS * A(d[0], -d[1], d[2]) * long_
            out.append((bend([b, b * .5 + e * .5 + HS * A(.02, .03, -.015), e], 18) * f, r * HS, "head"))
        out.append((bend([h(.13, .06, -.05), h(.185, -.06, -.07), h(.215, -.18, -.065)], 14) * f, .024 * HS, "head"))
    return out


CHAINS = {n for n, _, _ in MANE}


def locks(seed=4):
    """Mane, beard, brows, elbow and tail tufts: (path, width, flatness, chain name or bone, side)."""
    rng = np.random.default_rng(seed)
    out = []
    for n, path, spread in MANE:
        c = bend(path, 26)
        many = {"mane.mid": 30, "beard.mid": 16}.get(n, 36 if n != "jowl" else 20)
        for side in ((0,) if n.endswith("mid") else (1, -1)):
            for k in range(many):
                long_ = rng.uniform(.6, 1.35)
                root = rng.normal(0, 1, 3) * A(1, .9, .8) * spread * .34 * HS
                root[1] = -abs(root[1]) * .25 if n.startswith("beard") else root[1] * .9
                fan = rng.normal(0, 1, 3) * A(1, .35, 1) * spread * 1.35 * HS
                u = np.linspace(0, 1, 26)[:, None]
                q = c[0] + (c - c[0]) * long_
                wave = np.sin(u * rng.uniform(4.5, 7.5) + rng.uniform(0, 6.28)) * u * rng.uniform(.03, .065) * HS
                q = q + root * (1 - .5 * u) + fan * u ** 1.4 + wave * unit3(rng.normal(0, 1, 3) * A(1, .2, 1))
                if n.startswith("beard"):                    # it grows under the chin, never into the mouth
                    q[:, 2] = np.minimum(q[:, 2], HEAD[2] - .082 * HS)
                if side:
                    q = q * A(side, 1, 1)
                out.append((q, rng.uniform(.015, .030) * HS, .45, n, side))
    for side in (1, -1):                                 # brows
        for k in range(5):
            b = head_point(.135, .36 - .05 * k, .165)
            e = b + HS * A(.05 + .02 * k, .20 + .02 * k, .10 + .015 * k)
            out.append((bend([b, b * .5 + e * .5 + HS * A(.03, 0, .035), e], 14) * A(side, 1, 1), .017 * HS, .5, "head", side))
        for c, bone in ((ARM, "arm.lower"), (LEG, "leg.lower")):   # behind elbow and knee
            back = 1 if c is ARM else -1
            for k in range(6):
                b = c[1] + rng.normal(0, .035, 3)
                e = b + A(rng.uniform(.02, .2), rng.uniform(.38, .62), rng.uniform(-.05, .28))
                out.append((bend([b, b * .5 + e * .5 + A(.02, 0, .06), e], 14) * A(side, 1, 1), .050, .45, bone + (".L" if side > 0 else ".R"), side))
    for k in range(54):                                  # the tail ends in a flame
        y0 = rng.uniform(18.6, 20.6)
        a = rng.uniform(0, 2 * np.pi)
        long_ = rng.uniform(.9, 1.7)
        d = A(np.cos(a) * .75, 0, np.sin(a))
        u = np.linspace(0, 1, 22)[:, None]
        q = A(0, y0, 0) + A(0, 1, 0) * u * long_ + d * np.sin(u * np.pi * .85) * rng.uniform(.16, .36) * long_
        out.append((q, rng.uniform(.024, .046), .45, "tail", 0))
    return out


def unit3(v):
    return v / np.linalg.norm(v)


def back_fins():
    """Flame-shaped plates down the neck, back and tail: (y, height, length)."""
    out = []
    y = -2.7
    while y < 19.4:
        r = float(_curve(np.array([y]), 3)[0])
        tall = (.16 + .50 * r) * (1.0 + .18 * np.sin(y * 7.0))
        out.append((float(y), float(tall), float(.30 + .55 * r)))
        y += .17 + .30 * r
    return out
