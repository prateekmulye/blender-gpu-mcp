"""The dragon's body as numbers: where its bones are, a solid sculpted from
smoothly joined volumes, wing skin, horns, claws and the weight of every point
on every bone. numpy only, plus openvdb for turning the solid into a surface.

The dragon faces -Y, its left is +X, up is +Z, in meters at its natural size
(about 9.5 m from nose to tail tip, 10 m between the wing tips)."""

import numpy as np

HEAD = np.array([0.0, -3.30, 0.74])  # where the skull meets the neck
HS = 1.22                            # size of the head
MUZZLE = 0.76                        # how long the muzzle is drawn


def A(*v):
    return np.array(v, float)


def smooth(x, lo, hi):
    t = np.clip((np.asarray(x, float) - lo) / (hi - lo), 0, 1)
    return t * t * (3 - 2 * t)


# ------------------------------------------------------------------ bones

SPINE_Y = [1.05, 0.35, -0.45, -1.20]                  # pelvis, waist, chest, neck base
NECK = [(-1.20, 0.13), (-1.62, 0.22), (-2.04, 0.33), (-2.46, 0.46), (-2.88, 0.60), (-3.30, 0.74)]
TAIL = [(1.05, 0.0), (1.55, 0.0), (2.05, -0.01), (2.58, -0.03), (3.14, -0.05), (3.74, -0.06), (4.38, -0.06), (5.05, -0.05)]
WING = dict(shoulder=A(.36, -.86, .40), elbow=A(1.30, -.36, .47), wrist=A(2.50, -1.16, .50))
TIPS = [A(5.20, -.42, .50), A(4.92, .80, .50), A(4.00, 1.72, .50), A(2.80, 2.16, .50)]
FLANK = A(.30, 1.18, .10)
ARM = [A(.34, -.92, -.18), A(.45, -.52, -.62), A(.41, -.90, -.98), A(.40, -1.13, -1.08)]
LEG = [A(.27, .86, -.06), A(.43, .42, -.56), A(.40, 1.02, -.94), A(.40, .74, -1.14)]


def _finger(i):
    """Three segments from the wrist to a wing tip, gently bowed."""
    w, t = WING["wrist"], TIPS[i]
    d = t - w
    side = A(d[1], -d[0], 0) / np.linalg.norm(d)
    bow = [0.05, 0.07, 0.06, 0.03][i] * np.linalg.norm(d)
    return [w + d * u + side * bow * np.sin(np.pi * u) for u in (0, .38, .70, 1.0)]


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
    out = [("root", A(0, .35, 0), A(0, -.25, 0), None),
           ("pelvis", A(0, .35, .02), A(0, 1.05, 0), "root"),
           ("waist", A(0, .35, .02), A(0, -.45, .02), "root"),
           ("chest", A(0, -.45, .02), A(0, -1.20, .13), "waist")]
    last = "chest"
    for i in range(len(NECK) - 1):
        out.append((f"neck.{i + 1}", A(0, *NECK[i]), A(0, *NECK[i + 1]), last))
        last = f"neck.{i + 1}"
    out += [("head", HEAD, head_point(0, 1.0, 0), last), ("jaw", head_point(0, .16, -.03), head_point(0, .92, -.05), "head")]
    last = "pelvis"
    for i in range(len(TAIL) - 1):
        out.append((f"tail.{i + 1}", A(0, *TAIL[i]), A(0, *TAIL[i + 1]), last))
        last = f"tail.{i + 1}"
    side = [("lid", EYE, EYE + HS * A(.03, -.09, 0), "head"), ("lowlid", EYE, EYE + HS * A(.03, -.08, 0), "head"),
            ("eye", EYE, EYE + HS * A(.10, -.05, 0), "head"),
            ("ear", head_point(.17, .02, .06), head_point(.36, -.26, .10), "head"),
            ("wing.arm", WING["shoulder"], WING["elbow"], "chest"), ("wing.fore", WING["elbow"], WING["wrist"], "wing.arm")]
    w = WHISKER
    side += [(f"whisker.{i + 1}", w[i], w[i + 1], "head" if i == 0 else f"whisker.{i}") for i in range(4)]
    for f in range(4):
        p = _finger(f)
        side += [(f"finger{f + 1}.{j + 1}", p[j], p[j + 1], "wing.fore" if j == 0 else f"finger{f + 1}.{j}") for j in range(3)]
    for n, c, parent in (("arm", ARM, "chest"), ("leg", LEG, "pelvis")):
        side += [(f"{n}.upper", c[0], c[1], parent), (f"{n}.lower", c[1], c[2], f"{n}.upper"), (f"{n}.foot", c[2], c[3], f"{n}.lower")]
    mid = {b[0] for b in out}
    for s, m in ((".L", 1), (".R", -1)):
        flip = A(m, 1, 1)
        out += [(n + s, h * flip, t * flip, p if p in mid else p + s) for n, h, t, p in side]
    return out


EYE = head_point(.112, .385, .096)
WHISKER = [head_point(.055, .90, .035), head_point(.19, .84, .01), head_point(.32, .62, -.05), head_point(.41, .28, -.11), head_point(.45, -.10, -.12)]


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
    # y      z     wide  up    down
    [-3.55, .80, .150, .150, .150], [-3.30, .74, .160, .165, .165], [-2.88, .60, .165, .185, .180], [-2.46, .46, .180, .205, .205],
    [-2.04, .33, .205, .235, .240], [-1.62, .22, .250, .280, .300], [-1.20, .13, .335, .350, .420], [-.80, .06, .430, .410, .560],
    [-.45, .02, .445, .405, .590], [0.0, .01, .390, .370, .500], [.35, .02, .335, .345, .410], [.75, .01, .330, .335, .360],
    [1.05, .00, .300, .310, .320], [1.55, .00, .215, .235, .235], [2.05, -.01, .160, .180, .180], [2.58, -.03, .122, .138, .138],
    [3.14, -.05, .092, .104, .104], [3.74, -.06, .064, .074, .074], [4.38, -.06, .040, .046, .046], [5.05, -.05, .012, .014, .014]])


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
        wide = np.interp(f, [.10, .35, .60, .85, .97, 1.04], [.135, .118, .088, .080, .062, .02])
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
    e(.052, .925, .070, (.034, .055, .030), .035)       # nose wings
    e(0, .72, .085, (.020, .20, .020), .04)             # bridge of the nose
    s.limb(h(.120, .42, .030), h(.135, .16, .01), .022 * HS, .034 * HS, .05)    # cheekbone
    e(.124, .385, .098, (.056, .068, .054), .022, 0, True)  # eye socket
    e(.066, .965, .075, (.014, .026, .013), .012, 0, True)  # nostril


def mouth_line(f):
    """Height of the mouth along the head: level, then a small smile at the corner."""
    return -.028 + .034 * smooth(f, .46, .24) + .012 * np.sin(np.clip((f - .45) / .5, 0, 1) * np.pi)


def _jaw_solid(step):
    lo, hi = A(0, head_point(0, 1.06, 0)[1], head_point(0, 0, -.22)[2]), A(.26, head_point(0, .02, 0)[1], head_point(0, 0, .08)[2])
    s = Solid(lo, hi, step)

    def jaw(p):
        f, x, z = forward(p[..., 1]), p[..., 0] / HS, (p[..., 2] - HEAD[2]) / HS
        wide = np.interp(f, [.08, .30, .60, .85, .94, 1.0], [.105, .104, .078, .066, .050, .012])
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
    a, w = ARM, WING
    s.egg(A(.30, -.86, -.06), (.17, .30, .30), .12)            # shoulder
    s.limb(a[0], a[1], .150, .088, .10); s.limb(a[1], a[2], .098, .056, .05); s.limb(a[2], a[3], .060, .055, .04)
    s.egg(A(.09, -.72, -.30), (.27, .46, .27), .22)            # breast muscle
    g = LEG
    s.egg(A(.27, .72, -.14), (.18, .36, .30), .12)             # thigh
    s.limb(g[0], g[1], .215, .112, .10); s.limb(g[1], g[2], .122, .060, .05); s.limb(g[2], g[3], .064, .062, .04)
    for c, n in ((a, 0), (g, 1)):
        for q in toes(n):
            s.limb(q[0], q[1], .036, .032, .025); s.limb(q[1], q[2], .032, .024, .015)
    s.egg(A(.27, -.80, .30), (.20, .34, .17), .14)             # wing shoulder
    s.limb(w["shoulder"], w["elbow"], .135, .076, .10); s.limb(w["elbow"], w["wrist"], .082, .050, .04)
    s.egg((w["shoulder"] * .6 + w["elbow"] * .4) + A(0, .03, -.01), (.24, .13, .095), .08)
    s.egg((w["elbow"] * .72 + w["wrist"] * .28), (.20, .15, .075), .06)
    s.egg(w["wrist"], (.075, .075, .06), .04)


def toes(which):
    """Three toes forward and one back, each a chain of three points."""
    c = (ARM, LEG)[which]
    base, out = c[3], []
    for dx, fwd in ((-.085, .20), (0, .25), (.085, .20)):
        k = base + A(dx * .5, -.02, -.01)
        out.append([k, k + A(dx * .7, -fwd * .6, .012), k + A(dx * 1.2, -fwd, -.045)])
    k = c[2] * .35 + c[3] * .65
    out.append([k, k + A(-.02, .10, -.05), k + A(-.03, .17, -.09)])
    return out


def solid(lo, hi, step):
    s = Solid(lo, hi, step)
    s.join(_trunk, A(-.1, -3.45, -.75), A(.55, 5.06, 1.05), .02)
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


def _along(points, weights_names, u):
    """Point at u (0 to 1 by length) on a chain, with its bone weights, soft at the joints."""
    p = np.asarray(points); seg = np.linalg.norm(np.diff(p, axis=0), axis=1)
    at = np.concatenate([[0], np.cumsum(seg)]) / seg.sum()
    q = np.stack([np.interp(u, at, p[:, k]) for k in range(3)], -1)
    return q, chain_weights(u, at, weights_names)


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


def wing_skin(side):
    """The skin between the fingers and the body: list of (points, faces, weights, edge, load).
    load says how much a point may billow, edge how close it is to a bone."""
    out = []
    s = ".L" if side > 0 else ".R"
    flip = A(side, 1, 1)
    fingers = [bend(_finger(i), 40) for i in range(4)]

    def on_finger(i, u):
        path = fingers[i]
        t = u * (len(path) - 1)
        q = np.stack([np.interp(t, np.arange(len(path)), path[:, k]) for k in range(3)], -1)
        return q, chain_weights(u, np.array([0, .38, .70, 1.0]), [f"finger{i + 1}.{j}{s}" for j in (1, 2, 3)])

    def emit(p, w, n, m, load, edge):
        out.append((p * flip, grid_faces(n, m) if side > 0 else [f[::-1] for f in grid_faces(n, m)], w, edge, load))

    n, m = 30, 13
    for i in range(3):
        u, v = np.meshgrid(np.linspace(0.02, 1, n), np.linspace(0, 1, m), indexing="ij")
        u, v = u.ravel(), v.ravel()
        cut = u * (1 - (.20, .17, .15)[i] * np.sin(np.pi * v) ** .8 * u)
        a, wa = on_finger(i, cut); b, wb = on_finger(i + 1, cut)
        w = {k: x * (1 - v) for k, x in wa.items()}
        for k, x in wb.items():
            w[k] = w.get(k, 0) + x * v
        load = np.sin(np.pi * v) * u ** 1.2 * (.24, .24, .22)[i]
        emit(a * (1 - v)[:, None] + b * v[:, None], w, n, m, load, np.minimum(v, 1 - v))
    # from the last finger to the flank, hanging from the arm
    n, m = 30, 25
    u, v = np.meshgrid(np.linspace(0, 1, n), np.linspace(0, 1, m), indexing="ij")
    u, v = u.ravel(), v.ravel()
    cut = u * (1 - .17 * np.sin(np.pi * v) ** .8 * u)
    a, wa = on_finger(3, cut)
    body = [WING["shoulder"] + A(-.10, .10, -.02), A(.40, -.30, .22), A(.36, .35, .16), FLANK]
    path = bend(body, 40)
    b = np.stack([np.interp(cut * 39, np.arange(40), path[:, k]) for k in range(3)], -1)
    wb = chain_weights(cut, np.array([0, .30, .62, 1.0]), ["chest", "waist", "pelvis"])
    t, wt = _along([WING["wrist"], WING["elbow"], WING["shoulder"] + A(-.10, .10, -.02)], [f"wing.fore{s}", f"wing.arm{s}"], v)
    c0, c1 = WING["wrist"], body[0]
    sides = a * (1 - v)[:, None] + b * v[:, None]
    lift = t - (c0 * (1 - v)[:, None] + c1 * v[:, None])
    top = (1 - u) ** 1.6
    p = sides + lift * top[:, None]
    w = {}
    hang = (1 - u) ** 1.3 * np.sin(np.pi * v) ** .5
    for k, x in wa.items(): w[k] = w.get(k, 0) + x * (1 - v) * (1 - hang)
    for k, x in wb.items(): w[k] = w.get(k, 0) + x * v * (1 - hang)
    for k, x in wt.items(): w[k] = w.get(k, 0) + x * hang
    emit(p, w, n, m, np.sin(np.pi * v) * u * .34, np.minimum(np.minimum(v, 1 - v), .3))
    # the small skin in front of the elbow
    n, m = 16, 7
    u, v = np.meshgrid(np.linspace(0, 1, n), np.linspace(0, 1, m), indexing="ij")
    u, v = u.ravel(), v.ravel()
    a, wa = _along([WING["shoulder"], WING["elbow"], WING["wrist"]], [f"wing.arm{s}", f"wing.fore{s}"], u)
    b = bend([WING["shoulder"] + A(.02, -.16, .02), A(1.35, -.86, .47), WING["wrist"] + A(0, -.03, 0)], 60)
    b = np.stack([np.interp(u * 59, np.arange(60), b[:, k]) for k in range(3)], -1)
    emit(a * (1 - v)[:, None] + b * v[:, None], wa, n, m, np.sin(np.pi * v) * .05, 1 - v)
    return out, [f for f in fingers]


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


def body_weights(p):
    """Every body point's share of every bone, plus colour masks."""
    ys = np.array([-3.30, -2.88, -2.46, -2.04, -1.62, -1.20, -.45, .35, 1.05, 1.55, 2.05, 2.58, 3.14, 3.74, 4.38, 5.05])
    names = ["neck.5", "neck.4", "neck.3", "neck.2", "neck.1", "chest", "waist", "pelvis"] + [f"tail.{i}" for i in range(1, 8)]
    spine = chain_weights(p[:, 1], ys, names, .48)
    # the skull: everything in front of the last joint, with a soft nape
    skull = smooth(p[:, 1], HEAD[1] + .16, HEAD[1] - .08)
    spine = {k: v * (1 - skull) for k, v in spine.items()}
    spine["head"] = skull
    total = {k: v.copy() for k, v in spine.items()}
    zc, wide, up, dn = (_curve(p[:, 1], c) for c in (1, 2, 3, 4))
    z = p[:, 2] - zc
    own = (np.sqrt((p[:, 0] / wide) ** 2 + (z / np.where(z > 0, up, dn)) ** 2) - 1) * np.minimum(wide, up)
    limb_share = np.zeros(len(p))
    for s, m in ((".L", 1), (".R", -1)):
        q = p * A(m, 1, 1)
        for c, r, bones_, inside in (
                (ARM + [toes(0)[1][2]], [.15, .09, .058, .055, .03], ["arm.upper", "arm.lower", "arm.foot", "arm.foot"], .10),
                (LEG + [toes(1)[1][2]], [.215, .115, .062, .062, .03], ["leg.upper", "leg.lower", "leg.foot", "leg.foot"], .16),
                ([WING["shoulder"], WING["elbow"], WING["wrist"]], [.14, .08, .05], ["wing.arm", "wing.fore"], .08)):
            d, u, at = _project(q, c)
            d = d - np.interp(u, at, r)
            # limb wins where its own surface is closer than the trunk's
            share = smooth(own - np.maximum(d, 0) * .6, .005, inside) * smooth(q[:, 0], .02, .16) * smooth(d, .16, .05)
            share = np.minimum(share, 1 - limb_share)
            limb_share += share
            for k in total:
                total[k] = total[k] * (1 - share)
            for k, x in chain_weights(u, at, [b + s for b in bones_], .40).items():
                total[k] = total.get(k, 0) + x * share
    # colour: how much of the light belly colour, and the inside of the mouth
    low = -z / np.maximum(dn, 1e-6)
    belly = smooth(low, .18, .52) * (1 - smooth(limb_share, .2, .8)) * (1 - skull)
    f, x, hz = forward(p[:, 1]), np.abs(p[:, 0]) / HS, (p[:, 2] - HEAD[2]) / HS
    belly = np.maximum(belly, skull * smooth(hz, .035, -.02))
    return total, belly, limb_share, skull


def horns():
    """Curved horns, cheek and chin spikes: (path, radii, bone)."""
    out = []
    h = head_point
    for s, m in ((".L", 1), (".R", -1)):
        f = A(m, 1, 1)
        out.append((bend([h(.085, .10, .15), h(.125, -.12, .27), h(.17, -.40, .33), h(.20, -.70, .33), h(.19, -.98, .40)], 40) * f, .060 * HS, "head"))
        out.append((bend([h(.13, .02, .085), h(.20, -.13, .12), h(.25, -.30, .12)], 16) * f, .032 * HS, "head"))
        out.append((bend([h(.13, .06, -.05), h(.185, -.06, -.07), h(.215, -.18, -.065)], 14) * f, .026 * HS, "head"))
    return out


def back_fins():
    """Soft plates down the neck, back and tail: a strip per plate, (y, height, length)."""
    out = []
    for y in np.concatenate([np.arange(-3.12, -1.1, .20), np.arange(-1.0, 1.0, .235), np.arange(1.1, 4.5, .20)]):
        tall = .10 + .15 * smooth(y, -3.2, -2.2) * smooth(y, -.6, -1.8) + .09 * smooth(y, .3, 1.4)
        out.append((float(y), float(tall * smooth(y, 5.0, 3.6) + .03), .26))
    return out
