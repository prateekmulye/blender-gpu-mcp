"""The natural motion solver: solids, sheets, flesh, strands, plants and grains
moved by one set of forces. Numbers only (numpy), no Blender, SI units.

One step, about 480 times a second:
 1. gravity, frame spin, air, wind and water push everything,
 2. bent, stretched and squeezed parts pull back: bending by one implicit solve
    (quadratic bending, Bergou et al. 2006), stretch and soft bodies by XPBD
    (Macklin et al. 2016, 2021), strands kept at length by a direct solve,
 3. contacts, friction, rolling resistance and joints are solved together for
    everything at once (accelerated projected Jacobi on impulses),
 4. solids turn with their angular momentum held exactly.
The same input gives the same output: no clock, no global random state.
"""

import math

import numpy as np

EPS = 1e-12


# ------------------------------------------------------------- small vector helpers

def cross(a, b):
    out = np.empty(np.broadcast_shapes(a.shape, b.shape))
    a0, a1, a2, b0, b1, b2 = a[..., 0], a[..., 1], a[..., 2], b[..., 0], b[..., 1], b[..., 2]
    out[..., 0] = a1 * b2 - a2 * b1
    out[..., 1] = a2 * b0 - a0 * b2
    out[..., 2] = a0 * b1 - a1 * b0
    return out


def dot(a, b):
    return np.einsum("...i,...i->...", a, b)


def norm(a):
    return np.sqrt(np.einsum("...i,...i->...", a, a))


def unit(a, fallback=(0.0, 0.0, 1.0)):
    n = norm(a)[..., None]
    return np.where(n > EPS, a / np.maximum(n, EPS), np.asarray(fallback))


def mul(m, v):
    return np.einsum("...ij,...j->...i", m, v)


def tmul(m, v):
    return np.einsum("...ji,...j->...i", m, v)


def scatter(idx, values, n):
    """Sum rows of values into n rows by index."""
    return np.stack([np.bincount(idx, values[:, k], n) for k in range(values.shape[1])], 1)


def quat_mul(a, b):
    w1, x1, y1, z1 = np.moveaxis(a, -1, 0)
    w2, x2, y2, z2 = np.moveaxis(b, -1, 0)
    return np.stack([w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2, w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
                     w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2, w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2], -1)


def quat_matrix(q):
    w, x, y, z = np.moveaxis(q, -1, 0)
    return np.stack([1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y),
                     2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x),
                     2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)], -1).reshape(*q.shape[:-1], 3, 3)


def matrix_quat(m):
    m = np.asarray(m, float)
    k = [m[0, 0] + m[1, 1] + m[2, 2], m[0, 0] - m[1, 1] - m[2, 2], m[1, 1] - m[0, 0] - m[2, 2], m[2, 2] - m[0, 0] - m[1, 1]]
    i = int(np.argmax(k))
    s = 2 * math.sqrt(max(k[i] + 1, EPS))
    if i == 0:
        q = [s / 4, (m[2, 1] - m[1, 2]) / s, (m[0, 2] - m[2, 0]) / s, (m[1, 0] - m[0, 1]) / s]
    elif i == 1:
        q = [(m[2, 1] - m[1, 2]) / s, s / 4, (m[0, 1] + m[1, 0]) / s, (m[0, 2] + m[2, 0]) / s]
    elif i == 2:
        q = [(m[0, 2] - m[2, 0]) / s, (m[0, 1] + m[1, 0]) / s, s / 4, (m[1, 2] + m[2, 1]) / s]
    else:
        q = [(m[1, 0] - m[0, 1]) / s, (m[0, 2] + m[2, 0]) / s, (m[1, 2] + m[2, 1]) / s, s / 4]
    q = np.array(q)
    return q / np.linalg.norm(q)


def rotation_between(a, b):
    """Smallest rotations taking unit vectors a to b."""
    v, c = cross(a, b), dot(a, b)
    k = 1 / np.maximum(1 + c, 1e-9)
    m = np.empty((*c.shape, 3, 3))
    x, y, z = np.moveaxis(v, -1, 0)
    m[..., 0, 0], m[..., 0, 1], m[..., 0, 2] = c + k * x * x, k * x * y - z, k * x * z + y
    m[..., 1, 0], m[..., 1, 1], m[..., 1, 2] = k * x * y + z, c + k * y * y, k * y * z - x
    m[..., 2, 0], m[..., 2, 1], m[..., 2, 2] = k * x * z - y, k * y * z + x, c + k * z * z
    return m


def colors(cells, n):
    """Split constraints into batches that share no point. cells: (m, k) point ids."""
    last = [0] * n  # bit mask of colours used at each point
    out = []
    for c, row in enumerate(cells.tolist()):
        used = 0
        for p in row:
            used |= last[p]
        k = (~used & (used + 1)).bit_length() - 1
        for p in row:
            last[p] |= 1 << k
        if k == len(out):
            out.append([])
        out[k].append(c)
    return [np.array(x) for x in out]


# ------------------------------------------------------------- the shared forces

class Forces:
    """Gravity, air, wind, water and a turning frame, the same for everything.

    gravity: [[seconds, [x, y, z]], ...] straight lines between entries. wind blows with
    gusts that drift along with it (frozen turbulence): a sum of swirls with no divergence.
    """

    def __init__(self, gravity=((0, (0, 0, -9.80665)),), air=1.204, wind=(0, 0, 0), gust=0.0, gust_size=5.0,
                 seed=0, spin=(0, 0, 0), spin_at=(0, 0, 0), water=None):
        self.gt = np.array([g[0] for g in gravity], float)
        self.gv = np.array([g[1] for g in gravity], float)
        self.air, self.wind = float(air), np.array(wind, float)
        self.spin, self.spin_at = np.array(spin, float), np.array(spin_at, float)
        self.spinning = bool(np.any(self.spin))
        self.water = water  # {"level", "density"}
        self.gusty = gust > 0 and np.any(self.wind) and air > 0
        if self.gusty:
            r = np.random.Generator(np.random.PCG64(seed))
            n = 24
            size = gust_size / 2 ** np.linspace(0, 3, n)
            k = unit(r.normal(size=(n, 3)))
            d = unit(cross(k, r.normal(size=(n, 3))))
            a = size ** (1 / 3)  # Kolmogorov: small swirls carry less
            a *= gust * np.linalg.norm(self.wind) * math.sqrt(2) / math.sqrt((a ** 2).sum())
            self.k, self.d, self.phase = k * (2 * math.pi / size)[:, None], d * a[:, None], r.uniform(0, 2 * math.pi, n)

    def gravity(self, t):
        if len(self.gt) == 1:
            return self.gv[0]
        return np.array([np.interp(t, self.gt, self.gv[:, i]) for i in range(3)])

    def accel(self, x, v, t):
        """What a free object at x moving at v feels, in the frame of the scene."""
        g = np.broadcast_to(self.gravity(t), x.shape)
        if not self.spinning:
            return g
        w = self.spin
        return g - cross(w, cross(w, x - self.spin_at)) - 2 * cross(w, v)

    def flow(self, x, t):
        """Speed and density of the air or water at each point."""
        u = np.broadcast_to(self.wind, x.shape)
        if self.gusty:
            a = np.einsum("ij,kj->ik", x - self.wind * t, self.k) + self.phase
            u = u + np.einsum("ik,kj->ij", np.cos(a), self.d)
        rho = np.full(len(x), self.air)
        if self.water:
            wet = x[:, 2] < self.water["level"]
            if wet.any():
                u = np.where(wet[:, None], 0.0, u)
                rho[wet] = self.water["density"]
        return u, rho


# ------------------------------------------------------------- mass and shape of solids

def mass_properties(co, tri):
    """Volume, centre and unit-density inertia about the centre of a closed mesh (exact)."""
    a, b, c = co[tri[:, 0]], co[tri[:, 1]], co[tri[:, 2]]
    d = dot(a, cross(b, c))
    vol = d.sum() / 6
    if abs(vol) < 1e-18:
        return 0.0, co.mean(0), np.eye(3)
    s = a + b + c
    center = (d[:, None] * s).sum(0) / 24 / vol
    m = np.einsum("t,ti,tj->ij", d, s, s) + sum(np.einsum("t,ti,tj->ij", d, p, p) for p in (a, b, c))
    m = m / 120 - vol * np.outer(center, center)
    size = abs(co - co[0]).max()
    return steady(vol, abs(vol)), steady(center, size), steady(np.eye(3) * np.trace(m) - m, abs(vol) * size ** 2)


def steady(x, size):
    """Drop the last digits: long sums end differently from one run of Blender to the next, and a
    scene must move the same way every time."""
    unit = 10.0 ** (math.floor(math.log10(max(size, 1e-300))) - 10)
    return np.round(np.asarray(x) / unit) * unit


def farthest(p, k):
    """Indices of k points spread as far apart as they can be."""
    if len(p) <= k:
        return np.arange(len(p))
    out = [int(np.argmax(norm(p - p.mean(0))))]
    d = norm(p - p[out[0]])
    while len(out) < k:
        out.append(int(np.argmax(d)))
        d = np.minimum(d, norm(p - p[out[-1]]))
    return np.array(out)


class Shape:
    """What a solid looks like to other things, in its own frame."""

    def __init__(self, kind, points, radius=0.0, planes=None, half=0.0, axis=2, grid=None, origin=None, cell=0.0):
        self.kind, self.radius, self.planes, self.half, self.axis = kind, radius, planes, half, axis
        self.points = np.asarray(points, float).reshape(-1, 3)
        self.grid, self.origin, self.cell = grid, origin, cell
        if kind == "sdf":
            hi = origin + cell * (np.array(grid.shape) - 1)
            self.bound = float(np.linalg.norm(np.maximum(abs(origin), abs(hi))))
        elif kind == "sphere":
            self.bound = radius
        elif kind == "cylinder":
            self.bound = math.hypot(radius, half)
        else:
            self.bound = float(norm(self.points).max())

    def distance(self, p, r):
        """Signed distance and outward normal at points p (balls of radius r) in this shape's frame."""
        if self.kind == "sphere":
            d = norm(p)
            return d - self.radius, unit(p)
        if self.kind == "cylinder":
            a = self.axis
            z = p[:, a]
            q = p.copy()
            q[:, a] = 0
            rho = norm(q)
            dz, dr = abs(z) - self.half, rho - self.radius
            nz = np.zeros_like(p)
            nz[:, a] = np.where(z < 0, -1.0, 1.0)
            nr = unit(q, (1.0, 0, 0) if a else (0, 1.0, 0))
            side = dr > dz
            d = np.where(side, dr, dz)
            n = np.where(side[:, None], nr, nz)
            rim = (dz > 0) & (dr > 0)
            if rim.any():
                v = nz * dz[:, None] + nr * dr[:, None]
                d = np.where(rim, norm(v), d)
                n = np.where(rim[:, None], unit(v), n)
            return d, n
        if self.kind == "convex":
            N, D = self.planes
            s = np.einsum("ij,kj->ik", p, N) - D
            j = s.argmax(1)
            d = s[np.arange(len(p)), j]
            n = N[j]
            far = (d > 0) & (np.broadcast_to(r, d.shape) > 0)
            if far.any():  # near an edge or corner the nearest point is not straight below a face
                c = p[far]
                q = c.copy()
                for _ in range(12):
                    s = np.einsum("ij,kj->ik", q, N) - D
                    j = s.argmax(1)
                    m = s[np.arange(len(q)), j]
                    if m.max() < 1e-9:
                        break
                    q -= N[j] * np.maximum(m, 0)[:, None]
                v = c - q
                d[far] = norm(v)
                n = n.copy()
                n[far] = unit(v)
            return d, n
        g, s = self.grid, np.array(self.grid.shape)
        u = (p - self.origin) / self.cell
        c = np.clip(u, 0, s - 1.000001)
        i = c.astype(int)
        f = c - i
        i0, i1, i2 = i.T
        fx, fy, fz = f.T
        v = [[[g[i0 + a, i1 + b, i2 + e] for e in (0, 1)] for b in (0, 1)] for a in (0, 1)]
        x0 = [[v[0][b][e] * (1 - fx) + v[1][b][e] * fx for e in (0, 1)] for b in (0, 1)]
        y0 = [x0[0][e] * (1 - fy) + x0[1][e] * fy for e in (0, 1)]
        d = y0[0] * (1 - fz) + y0[1] * fz
        dx = [[v[1][b][e] - v[0][b][e] for e in (0, 1)] for b in (0, 1)]
        gx = (dx[0][0] * (1 - fy) + dx[1][0] * fy) * (1 - fz) + (dx[0][1] * (1 - fy) + dx[1][1] * fy) * fz
        gy = (x0[1][0] - x0[0][0]) * (1 - fz) + (x0[1][1] - x0[0][1]) * fz
        gz = y0[1] - y0[0]
        return d + norm(u - c) * self.cell, unit(np.stack([gx, gy, gz], 1))


# ------------------------------------------------------------- the solver

class Solver:
    def __init__(self, forces, hz=480.0):
        self.f, self.h, self.t = forces, 1.0 / hz, 0.0
        self.solids, self.parts, self.plants = [], [], []
        self.joints = []
        self.iterations = 60
        self.sweeps = 30  # rounds of evening out the stretch of sheets in a step
        self.pulls, self.edges, self.webs, self.rods, self.tets = [], [], [], [], []
        self.cached = (np.empty(0, np.int64), np.empty((0, 6)))
        self.hits = []  # (seconds, solid a, b, speed, point)
        self.ready = False
        self.count = 0

    # -- building

    def add_solid(self, shape, x, rot, mass, inertia, v=(0, 0, 0), w=(0, 0, 0), mu=0.5, bounce=0.2, rolling=0.0, hard=1e9,
                  panels=None, thin=0.0, volume=None, moves=True, grain=False):
        """A solid whose frame sits on its centre of mass, axes along its principal axes. panels:
        (points, outward normals, areas) for air and water drag. volume: (points, cubic meters, size)
        for floating. moves False: it stays put or follows `drive`."""
        self.solids.append(dict(shape=shape, x=np.array(x, float), q=matrix_quat(rot), im=1 / mass if moves else 0.0,
                                ii=1 / np.maximum(np.asarray(inertia, float), 1e-300) if moves else np.zeros(3),
                                v=np.array(v, float), w=np.array(w, float), mu=mu, bounce=bounce, rolling=rolling, hard=hard,
                                panels=panels, thin=thin, volume=volume, drive=None, grain=grain))
        self.solids[-1]["mass"] = (self.solids[-1]["im"], self.solids[-1]["ii"])
        return len(self.solids) - 1

    def add_points(self, x, mass, pinned=None, radius=0.0, spread=0.0, mu=0.5, bounce=0.0, hard=1e5, damping=0.0, v=(0, 0, 0), rest=None):
        """Points of a sheet, soft body or strand. radius: half its thickness, for solids.
        spread: how close its points may come to other points. Returns the id of the first."""
        start = sum(len(p["x"]) for p in self.parts)
        n = len(x)
        im = 1 / np.broadcast_to(np.asarray(mass, float), n).copy()
        if pinned is not None:
            im[np.asarray(pinned, bool)] = 0
        self.parts.append(dict(x=np.array(x, float), im=im, radius=np.full(n, float(radius)), spread=np.full(n, float(spread)),
                               mu=np.full(n, float(mu)), bounce=np.full(n, float(bounce)), hard=np.full(n, float(hard)),
                               damping=float(damping), v=np.broadcast_to(np.asarray(v, float), (n, 3)).copy(),
                               rest=np.array(x if rest is None else rest, float)))
        return start

    def add_sheet(self, start, co, tri, bend, stretch, other=None, shear=1.0):
        """Cloth, paper, leather: bend stiffness B in N m, stretch stiffness in N/m. other, shear: see sheet_springs."""
        ed, rest, stiff, fold, coef, k = sheet_springs(co, tri, bend, stretch, other, shear)
        held = np.concatenate([p["im"] for p in self.parts])[start + fold] == 0
        k = np.where(held[:, :2].all(1) & (held[:, 2] ^ held[:, 3]), 2 * k, k)  # a clamped edge bends on one side only
        want = norm(np.einsum("nk,nki->ni", coef, co[fold])) if len(fold) else np.empty(0)
        want[want * np.sqrt(k) < 1e-6 * np.sqrt(max(bend, 1e-12))] = 0
        self.webs.append(dict(ids=start + np.arange(len(co))[None], fold=fold, coef=coef[None], kb=k[None], want=want[None]))
        self.edges.append(start + ed)
        self.pulls.append((start + ed, rest, 1 / stiff))

    def add_rods(self, ids, rest, stiffness, root=None, diameter=1e-4):
        """ids: (strands, points) from root to tip. rest: their rest places. stiffness: EI in N m2.
        root: per strand 3x3 turn of its root (updated by the caller)."""
        ids = np.asarray(ids)
        S, n = ids.shape
        e = np.diff(rest, axis=1)
        le = norm(e)
        ei = np.broadcast_to(stiffness, S).astype(float)[:, None]
        lm = (le[:, 1:] + le[:, :-1]) / 2
        held = np.concatenate([p["im"] for p in self.parts])[ids] == 0
        lm = np.where(held[:, 1:-1] & held[:, :-2], le[:, 1:] / 2, lm)  # a clamped root bends on one side only
        fold = np.stack([np.arange(n - 2), np.arange(1, n - 1), np.arange(2, n)], 1)
        coef = np.stack([1 / le[:, :-1], -1 / le[:, :-1] - 1 / le[:, 1:], 1 / le[:, 1:]], -1)
        self.webs.append(dict(ids=ids, rest=le, fold=fold, coef=coef,
                              kb=ei / lm, e=e, d=np.broadcast_to(diameter, S).astype(float),
                              root=np.broadcast_to(np.eye(3), (S, 3, 3)).copy() if root is None else root))
        self.rods.append(self.webs[-1])
        self.edges.append(np.stack([ids[:, :-1].ravel(), ids[:, 1:].ravel()], 1))
        return len(self.rods) - 1

    def add_tets(self, ids, rest, young, poisson):
        """Returns the mass-lumping volume of each corner."""
        ids = np.asarray(ids)
        d = np.stack([rest[ids[:, k]] - rest[ids[:, 0]] for k in (1, 2, 3)], -1)
        vol = np.linalg.det(d) / 6
        mu = young / (2 * (1 + poisson))
        lam = young * poisson / ((1 + poisson) * (1 - 2 * poisson)) + mu
        self.tets.append((ids, np.linalg.inv(d), vol, np.full(len(ids), mu), np.full(len(ids), lam)))

    def add_joint(self, a, b, point):
        """Hold two things together at a point. a, b: ("solid", i), ("point", i) or None for the world."""
        self.joints.append((a, b, np.array(point, float)))

    def add_air(self, tri, two_sided):
        self.airs = getattr(self, "airs", []) + [(np.asarray(tri), two_sided)]

    def finish(self):
        s, p = self.solids, self.parts
        self.ns = ns = len(s)
        self.np = np_ = sum(len(q["x"]) for q in p)
        self.n = n = ns + np_
        cat = lambda key, d: np.concatenate([np.array([q[key] for q in s], float).reshape(ns, *d), *[q[key] for q in p]]) if n else np.empty((0, *d))  # noqa: E731
        self.x, self.v = cat("x", (3,)), cat("v", (3,))
        self.im, self.mu, self.bounce, self.hard = (cat(k, ()) for k in ("im", "mu", "bounce", "hard"))
        self.q = np.array([b["q"] for b in s]).reshape(ns, 4)
        self.w = np.zeros((n, 3))
        self.w[:ns] = np.array([b["w"] for b in s]).reshape(ns, 3)
        self.ii = np.array([b["ii"] for b in s]).reshape(ns, 3)
        self.rolling = np.array([b["rolling"] for b in s] + [0.0] * np_)
        self.bound = np.array([b["shape"].bound for b in s])
        self.radius = np.concatenate([np.zeros(ns), *[q["radius"] for q in p]])
        self.spread = np.concatenate([np.zeros(ns), *[q["spread"] for q in p]])
        self.rest = np.concatenate([np.zeros((ns, 3)), *[q["rest"] for q in p]]) if n else np.empty((0, 3))
        self.damping = np.concatenate([np.zeros(ns), *[np.full(len(q["x"]), q["damping"]) for q in p]])
        self.grain = np.array([b["grain"] for b in s], bool)
        self.target = None  # where pinned points go this frame: (from, to, seconds from, to)
        self.iw = np.zeros((n, 3, 3))
        self._turn()
        # Panels and floating volume of all solids in flat arrays.
        pan = [(i, b["panels"], b["thin"]) for i, b in enumerate(s) if b["panels"] is not None and b["im"]]
        self.pan_i = np.concatenate([np.full(len(q[2]), i) for i, q, _ in pan]) if pan else np.empty(0, int)
        self.pan_p, self.pan_n = (np.concatenate([q[k] for _, q, _ in pan]) if pan else np.empty((0, 3)) for k in (0, 1))
        self.pan_a = np.concatenate([q[2] for _, q, _ in pan]) if pan else np.empty(0)
        self.thin = np.array([b["thin"] for b in s])
        self.chord = np.array([max(1e-9, abs(b["panels"][0]).max()) if b["panels"] is not None else 1.0 for b in s])
        vol = [(i, b["volume"]) for i, b in enumerate(s) if b["volume"] is not None and b["im"]]
        self.vol_i = np.concatenate([np.full(len(q[1]), i) for i, q in vol]) if vol else np.empty(0, int)
        self.vol_p = np.concatenate([q[0] for _, q in vol]) if vol else np.empty((0, 3))
        self.vol_v = np.concatenate([q[1] for _, q in vol]) if vol else np.empty(0)
        self.vol_s = np.concatenate([np.full(len(q[1]), q[2]) for _, q in vol]) if vol else np.empty(0)
        join = lambda rows, k: np.concatenate([r[k] for r in rows])  # noqa: E731
        airs = getattr(self, "airs", [])
        self.tri = join(airs, 0) + ns if airs else None
        self.tri_two = np.concatenate([np.full(len(a[0]), a[1]) for a in airs]) if airs else None
        self.batches = []
        if self.edges:
            self.edge_ij = np.concatenate(self.edges) + ns
        self.pull = []
        if self.pulls:
            ij, rest, c = (join(self.pulls, k) for k in range(3))
            self.pull = [(ij[b] + ns, rest[b], c[b]) for b in colors(ij, np_)]
        for g in self.webs:
            self._weave(g)
        if self.tets:
            ids, inv, vol, mu, lam = (join(self.tets, i) for i in range(5))
            self.batches += [(ids[b] + ns, inv[b], vol[b], mu[b], lam[b]) for b in colors(ids, np_)]
            self.edge_ij = np.concatenate([getattr(self, "edge_ij", np.empty((0, 2), int)), np.unique(np.sort(
                np.concatenate([ids[:, [a, b]] for a in range(4) for b in range(a)]), 1), axis=0) + ns])
        self._joints()
        self.no_touch = np.unique([min(a, b) * n + max(a, b) for a, b in zip(self.ja, self.jb) if a >= 0 and b >= 0]).astype(np.int64)
        # Solids that have come to rest are held still until something reaches them.
        self.slow = np.zeros(ns, int)
        self.asleep = np.zeros(ns, bool)
        self.awake = self.im[:ns].copy(), self.ii.copy()
        f = self.f
        self.can_rest = len(f.gt) == 1 and not f.spinning and not f.gusty and not f.water
        self.may_rest = (self.im[:ns] > 0) & self.can_rest
        self.may_rest[[j for j in (*self.ja, *self.jb) if 0 <= j < ns]] = False
        self.normal = None
        self.leaning = np.empty((0, 2), int)
        self.ready = True

    def _weave(self, g):
        """The matrix of one sheet or one bundle of strands, inverted once."""
        ids = g["ids"] = g["ids"] + self.ns
        S, n = ids.shape
        ih2 = 1 / self.h ** 2
        im = self.im[ids]
        g["free"] = free = np.flatnonzero((im > 0).any(0))
        g["held"] = held = np.flatnonzero((im == 0).all(0))
        m = np.where(im > 0, 1 / np.maximum(im, 1e-300), 0)
        m = np.where(im > 0, m, m.max() * 1e6)  # strands of one bundle may be held at different points
        g["m"] = m * ih2
        A = np.zeros((S, n, n))
        d = np.arange(n)
        A[:, d, d] = g["m"]
        F, C = g["fold"], g["coef"]
        for a in range(F.shape[1]):
            for b in range(F.shape[1]):
                np.add.at(A, (slice(None), F[:, a], F[:, b]), g["kb"] * C[..., a] * C[..., b])
        g["inv"] = np.linalg.inv(A[:, free[:, None], free])
        g["link"] = A[:, free[:, None], held]

    def _web(self, g, p):
        ids, free, held = g["ids"], g["free"], g["held"]
        S, n = ids.shape
        q = p[ids]
        rhs = q * g["m"][..., None]
        F, C = g["fold"], g["coef"]
        if "e" in g:
            t = self._curl(g, q)
        else:
            t = unit(np.einsum("sfk,sfki->sfi", C, q[:, F])) * g["want"][..., None] if g["want"].any() else None
        if t is not None:
            row = np.arange(S)[:, None] * n
            idx = np.concatenate([row + F[:, a] for a in range(F.shape[1])], 1)
            val = np.concatenate([t * (g["kb"] * C[..., a])[..., None] for a in range(F.shape[1])], 1)
            rhs += scatter(idx.ravel(), val.reshape(-1, 3), S * n).reshape(S, n, 3)
        rhs = rhs[:, free]
        if len(held):
            rhs = rhs - g["link"] @ q[:, held]
        q[:, free] = g["inv"] @ rhs
        if "e" in g:
            self._length(g, q)
        p[ids] = q

    def _length(self, g, q):
        """Hair and rope do not stretch: all pieces of a strand are brought to length together."""
        w = self.im[g["ids"]]
        m = q.shape[1] - 1
        for _ in range(2):
            d = np.diff(q, axis=1)
            le = np.maximum(norm(d), EPS)
            u = d / le[..., None]
            r = g["rest"] - le
            dia = w[:, :-1] + w[:, 1:] + EPS
            off = -w[:, 1:-1] * dot(u[:, :-1], u[:, 1:])
            c, y = np.zeros_like(off), np.zeros_like(r)
            y[:, 0] = r[:, 0] / dia[:, 0]
            for s in range(1, m):  # tridiagonal solve, all strands at once
                c[:, s - 1] = off[:, s - 1] / dia[:, s - 1] if s == 1 else off[:, s - 1] / k
                k = dia[:, s] - off[:, s - 1] * c[:, s - 1]
                k = np.where(abs(k) < EPS, EPS, k)
                y[:, s] = (r[:, s] - off[:, s - 1] * y[:, s - 1]) / k
            for s in range(m - 2, -1, -1):
                y[:, s] -= c[:, s] * y[:, s + 1]
            z = u * y[..., None]
            q[:, 1:] += z * w[:, 1:, None]
            q[:, :-1] -= z * w[:, :-1, None]

    def _curl(self, g, q):
        """The bend each strand has at rest, carried along by a frame that follows it without twisting."""
        e0, le = g["e"], g["rest"]
        u0 = e0 / le[..., None]
        k0 = u0[:, 1:] - u0[:, :-1]
        if not (abs(k0) > 1e-9).any():
            return np.zeros_like(k0)
        u = unit(np.diff(q, axis=1))
        turn, out = g["root"], []
        for s in range(k0.shape[1]):
            turn = np.einsum("nij,njk->nik", rotation_between(unit(mul(turn, u0[:, s])), u[:, s]), turn)
            out.append(mul(turn, k0[:, s]))
        return np.stack(out, 1)

    def _joints(self):
        rows = []
        inv = tmul
        for a, b, p in self.joints:
            side = []
            for s in (a, b):
                if s is None:
                    side += [-1, p]
                elif s[0] == "solid":
                    side += [s[1], inv(quat_matrix(self.q[s[1]]), p - self.x[s[1]])]
                else:
                    side += [self.ns + s[1], p - self.x[self.ns + s[1]]]
            rows.append(side)
        self.ja = np.array([r[0] for r in rows], int)
        self.jb = np.array([r[2] for r in rows], int)
        self.jpa = np.array([r[1] for r in rows], float).reshape(-1, 3)
        self.jpb = np.array([r[3] for r in rows], float).reshape(-1, 3)

    def _turn(self):
        self.R = quat_matrix(self.q)
        self.iw[:self.ns] = np.einsum("nij,nj,nkj->nik", self.R, self.ii, self.R)

    # -- 1. forces

    def _drag(self, x, v, n, area, thin, two_sided, t):
        """Force on small flat panels. Bulky things feel pressure like the square of the speed into
        the panel; thin plates like speed times that, as in a stream past a tilted plate."""
        u, rho = self.f.flow(x, t)
        r = u - v
        speed = norm(r)
        into = -dot(r, n)
        if two_sided is not True:
            into = np.where(two_sided, into, np.maximum(into, 0))
        p = 2 - thin
        mag = abs(into) ** p * np.maximum(speed, EPS) ** (2 - p)
        return -n * (0.5 * 1.17 * rho * area * mag * np.sign(into))[:, None], rho * area * speed * 1.17, r, speed, into

    def _push(self, t):
        ns, h, f = self.ns, self.h, self.f
        acc = f.accel(self.x, self.v, t) * (self.im > 0)[:, None]
        dv = acc * h
        dw = np.zeros((ns, 3))
        if len(self.pan_i) and (f.air > 0 or f.water):
            i = self.pan_i
            r = mul(self.R[i], self.pan_p)
            n = mul(self.R[i], self.pan_n)
            thin = self.thin[i]
            force, k, rel, speed, into = self._drag(self.x[i] + r, self.v[i] + cross(self.w[i], r), n, self.pan_a, thin, False, t)
            if thin.any():  # the front edge of a tilted plate carries more: this is what makes leaves flutter
                along = rel + n * into[:, None]
                s = -dot(r, unit(along)) / self.chord[i]
                force *= (1 + 1.5 * thin * s * (1 - into / np.maximum(speed, EPS)))[:, None]
            tq = cross(r, force)
            F, T = scatter(i, force, ns), scatter(i, tq, ns)
            k = np.bincount(i, k, ns)
            soft = 1 / (1 + h * k * self.im[:ns])  # keeps light things stable in strong wind
            kr = np.bincount(i, self.pan_a * 0 + dot(r, r) * k[i] / np.maximum(np.bincount(i, None, ns)[i], 1), ns)
            softw = 1 / (1 + h * kr * self.ii.min(1))
            dv[:ns] += F * (self.im[:ns] * soft * h)[:, None]
            dw += mul(self.iw[:ns], T) * (softw * h)[:, None]
        if len(self.vol_i) and (f.air > 0 or f.water):
            i = self.vol_i
            r = mul(self.R[i], self.vol_p)
            p = self.x[i] + r
            rho = np.full(len(i), f.air)
            if f.water:
                wet = np.clip((f.water["level"] - p[:, 2]) / self.vol_s + 0.5, 0, 1)
                rho += wet * (f.water["density"] - f.air)
            force = -acc[i] * (rho * self.vol_v)[:, None]
            dv[:ns] += scatter(i, force, ns) * (self.im[:ns] * h)[:, None]
            dw += mul(self.iw[:ns], scatter(i, cross(r, force), ns)) * h
        if self.tri is not None and (f.air > 0 or f.water):
            a, b, c = self.tri.T
            n2 = cross(self.x[b] - self.x[a], self.x[c] - self.x[a])
            area = norm(n2) / 2
            force, k, *_ = self._drag((self.x[a] + self.x[b] + self.x[c]) / 3, (self.v[a] + self.v[b] + self.v[c]) / 3,
                                      unit(n2), area, self.tri_two.astype(float), self.tri_two, t)
            idx = self.tri.T.ravel()
            F = scatter(idx, np.tile(force / 3, (3, 1)), self.n)
            k = np.bincount(idx, np.tile(k / 3, 3), self.n)
            dv += F * (self.im / (1 + h * k * self.im) * h)[:, None]
        for r in self.rods:
            if f.air <= 0 and not f.water:
                break
            a, b = r["ids"][:, :-1].ravel(), r["ids"][:, 1:].ravel()
            m = (self.x[a] + self.x[b]) / 2
            u, rho = f.flow(m, t)
            e = self.x[b] - self.x[a]
            le = norm(e)
            rel = u - (self.v[a] + self.v[b]) / 2
            rel = rel - e * (dot(rel, e) / np.maximum(le ** 2, EPS))[:, None]
            s = norm(rel)
            d = np.repeat(r["d"], r["ids"].shape[1] - 1)
            nu = np.where(rho > 100, 1e-6, 1.5e-5)
            cd = 1 + 10 / np.maximum(s * d / nu, 1e-6) ** (2 / 3)  # White: a cylinder across a stream, thin hair to rope
            k = 0.5 * rho * cd * d * le * s
            idx = np.concatenate([a, b])
            K = np.bincount(idx, np.tile(k / 2, 2), self.n)
            dv += scatter(idx, np.tile(rel * (k / 2)[:, None], (2, 1)), self.n) * (self.im / (1 + h * K * self.im) * h)[:, None]
        self.v += dv
        self.w[:ns] += dw

    # -- 2. elastic parts

    def _elastic(self):
        ns, h = self.ns, self.h
        x0 = self.x[ns:].copy()
        if hasattr(self, "edge_ij") and self.damping.any():  # inner friction: neighbours share speed
            i, j = self.edge_ij.T
            k = np.minimum(self.damping[i] * h, 0.2)
            m = k / np.maximum(self.im[i] + self.im[j], EPS) / np.maximum(self._degree(), 1)[np.minimum(i, j)]
            d = (self.v[j] - self.v[i]) * m[:, None]
            self.v += (scatter(i, d, self.n) - scatter(j, d, self.n)) * self.im[:, None]
        p = self.x + self.v * h * (self.im > 0)[:, None]
        if self.target is not None:
            p = self._pins(p, self.t + h)
        w = self.im
        ih2 = 1 / (h * h)
        for b in self.batches:
            ids, inv, vol, mu, la = b
            wq = w[ids]
            for part in (0, 1):
                q = p[ids]
                F = np.einsum("nki,nkj->nij", q[:, 1:] - q[:, :1], inv)
                if part == 0:
                    r = np.sqrt(np.einsum("nij,nij->n", F, F)) + EPS
                    P, C, al = F / r[:, None, None], r, ih2 / (mu * vol)
                else:
                    f0, f1, f2 = F[..., 0], F[..., 1], F[..., 2]
                    P = np.stack([cross(f1, f2), cross(f2, f0), cross(f0, f1)], -1)
                    C, al = dot(f0, P[..., 0]) - 1 - mu / la, ih2 / (la * vol)
                g3 = np.einsum("nij,nkj->nki", P, inv)
                g = np.concatenate([-g3.sum(1, keepdims=True), g3], 1)
                s = -C / (np.einsum("nk,nki,nki->n", wq, g, g) + al)
                p[ids] += g * (wq * s[:, None])[..., None]
        for g in self.webs:
            self._web(g, p)
        lam = [0.0] * len(self.pull)
        for _ in range(self.sweeps):
            for k, (ids, rest, c) in enumerate(self.pull):
                i, j = ids.T
                d = p[i] - p[j]
                le = np.maximum(norm(d), EPS)
                y = (rest - le - c * ih2 * lam[k]) / (w[i] + w[j] + c * ih2 + EPS)
                lam[k] = lam[k] + y
                d *= (y / le)[:, None]
                p[i] += d * w[i][:, None]
                p[j] -= d * w[j][:, None]
        self.v[ns:] = (p[ns:] - x0) / h

    def _degree(self):
        if not hasattr(self, "deg"):
            self.deg = np.bincount(self.edge_ij.ravel(), minlength=self.n).astype(float) / 2
        return self.deg

    def _pins(self, p, t):
        ids, a, b, ta, tb = self.target
        u = 1.0 if tb <= ta else min(1.0, max(0.0, (t - ta) / (tb - ta)))
        p[ids] = a + (b - a) * u
        return p

    # -- 3. contacts

    def _pairs(self):
        """Things close enough to touch before the next frame of pairing."""
        ns, x = self.ns, self.x
        reach = 0.06 * np.maximum(norm(self.v), 0.5) + 0.0
        self.pair_s = np.empty((0, 2), int)
        self.pair_g = np.empty((0, 2), int)
        self.pair_p = []
        self.pair_b = []
        self.flat = None
        if ns:
            ball = np.array([b["shape"].kind == "sphere" for b in self.solids])
            big = np.flatnonzero(~self.grain)
            r = self.bound + reach[:ns]
            rows = []
            for i in big:
                d = norm(x[:ns] - x[i])
                near = (d < r + r[i]) & (self.im[:ns] + self.im[i] > 0)
                near[i] = False
                if not ball[i]:
                    k = np.flatnonzero(near & ball)
                    if len(k):
                        self.pair_b.append((int(i), k))
                    near &= ~ball
                near[big] &= big > i
                j = np.flatnonzero(near)
                if len(j):
                    rows.append(np.stack([np.full(len(j), i), j], 1))
            if rows:
                self.pair_s = np.concatenate(rows)
                flat = [k for k, (i, j) in enumerate(self.pair_s.tolist())
                        if self.solids[i]["shape"].kind == self.solids[j]["shape"].kind == "convex"]
                if flat:
                    self._faces(self.pair_s[flat])
                    self.pair_s = np.delete(self.pair_s, flat, 0)
            g = np.flatnonzero(self.grain)
            if len(g) > 1:
                self.pair_g = g[close_pairs(x[g], 2 * self.bound[g].max() + 2 * min(reach[g].max(), self.bound[g].max()))]
        if self.np:
            pts = np.flatnonzero(self.im[ns:] > 0) + ns
            for i in range(ns):
                sel = pts[norm(x[pts] - x[i]) < self.bound[i] + reach[i] + reach[pts] + self.radius[pts]]
                if len(sel):
                    self.pair_p.append((i, sel))
            s = np.flatnonzero(self.spread > 0)
            self.pair_q = np.empty((0, 2), int)
            if len(s) > 1:
                top = self.spread[s].max() * 2
                ij = s[close_pairs(x[s], top * 1.5)]
                if len(ij):
                    a, b = ij.T
                    need = self.spread[a] + self.spread[b]
                    # Close neighbours are left to the bending: kept apart too, a tight fold would snag and tear.
                    self.pair_q = ij[(norm(self.rest[a] - self.rest[b]) > 5 * need) & (self.im[a] + self.im[b] > 0)]

    def _faces(self, pairs):
        """Lay out every flat-sided pair, both ways round: points of a against faces of b."""
        two = np.concatenate([pairs, pairs[:, ::-1]])
        shapes = [self.solids[i]["shape"] for i in two[:, 1]]
        m = max(len(s.planes[1]) for s in shapes)
        N, D = np.zeros((len(two), m, 3)), np.full((len(two), m), 1e9)
        for k, s in enumerate(shapes):
            N[k, :len(s.planes[1])], D[k, :len(s.planes[1])] = s.planes
        pts = [self.solids[i]["shape"].points for i in two[:, 0]]
        count = np.array([len(q) for q in pts])
        self.flat = (two, N, D, np.concatenate(pts), np.repeat(np.arange(len(two)), count), np.cumsum(count) - count,
                     np.concatenate([np.arange(c) for c in count]))

    def _touch_flat(self, h, speed, add):
        """Flat sides meeting: the face that separates the pair best says which way they push."""
        two, N, D, pts, row, start, num = self.flat
        x, n2 = self.x, len(two) // 2
        a, b = two.T
        turn = np.einsum("nji,njk->nik", self.R[b], self.R[a])
        p = mul(turn[row], pts) + tmul(self.R[b], x[a] - x[b])[row]
        s = np.einsum("ij,ikj->ik", p, N[row]) - D[row]
        low = np.minimum.reduceat(s, start)
        face = low.argmax(1)
        sep = low[np.arange(len(two)), face]
        nw = mul(self.R[b], N[np.arange(len(two)), face])
        other = np.concatenate([np.arange(n2, 2 * n2), np.arange(n2)])
        lim = h * 1.5 * (speed[a] + speed[b] + norm(self.w[a]) * self.bound[a] + norm(self.w[b]) * self.bound[b]) + 0.0005
        lead = (sep > sep[other] + 1e-6) | ((abs(sep - sep[other]) <= 1e-6) & (np.arange(len(two)) < n2))
        use = (sep < lim) & (sep[other] < lim) & (lead | (-dot(nw, nw[other]) > 0.98))
        gap = s[np.arange(len(row)), face[row]]
        s[np.arange(len(row)), face[row]] = -1
        k = np.flatnonzero(use[row] & (gap < lim[row]) & (s.max(1) < 1e-4))
        if not len(k):
            return
        # A flat patch is held by its outermost points.
        r = row[k]
        nk = nw[r]
        t1 = unit(cross(nk, np.where(abs(nk[:, :1]) < 0.7, [[1.0, 0, 0]], [[0, 1.0, 0]])))
        ra = mul(self.R[a[r]], pts[k])
        u, v = dot(ra, t1), dot(ra, cross(nk, t1))
        first = np.flatnonzero(np.r_[True, r[1:] != r[:-1]])
        keep = np.zeros(len(k), bool)
        for c in (0.3, 1.1, 1.9, 2.7):  # skew to common box corners, so ties are rare
            q = u * math.cos(c) + v * math.sin(c)
            for q in (q, -q):
                q = q + 1e-9 * np.arange(len(q))
                keep |= q == np.repeat(np.maximum.reduceat(q, first), np.diff(np.r_[first, len(q)]))
        k, r, nk, ra = k[keep], r[keep], nk[keep], ra[keep]
        ia, ib = a[r], b[r]
        add(ia, ib, nk, ra, x[ia] + ra - nk * gap[k][:, None] - x[ib], gap[k], ((ia * self.n + ib) << 9) + num[k])

    def _rim(self, i, normal):
        """Points of a round solid that lead towards a surface."""
        s = self.solids[i]["shape"]
        a = s.axis
        d = -tmul(self.R[i], normal)
        d[a] = 0
        if np.linalg.norm(d) < 1e-6:
            d = np.roll([1.0, 0, 0], a + 1)
        d = d / np.linalg.norm(d)
        e = np.cross(np.eye(3)[a], d)
        ring = np.stack([d, e, -d, -e]) * s.radius
        z = np.eye(3)[a] * s.half
        return np.concatenate([ring + z, ring - z])

    def _touch(self, h):
        """Every contact: solid a (or point a) against solid b."""
        ns, x = self.ns, self.x
        A, B, N, RA, RB, G, K = [], [], [], [], [], [], []

        def add(a, b, n, ra, rb, gap, key):
            A.append(a), B.append(b), N.append(n), RA.append(ra), RB.append(rb), G.append(gap), K.append(key)

        speed = norm(self.v)
        if self.flat is not None:
            self._touch_flat(h, speed, add)
        jobs = {}  # queries into the same solid are asked together
        for i, j in self.pair_s.tolist():
            if self.solids[i]["shape"].kind == "sphere":  # then both are balls
                jobs.setdefault(j, []).append((i, np.zeros((1, 3)), self.solids[i]["shape"].radius))
                continue
            for a, b in ((i, j), (j, i)):
                sa, sb = self.solids[a]["shape"], self.solids[b]["shape"]
                if sa.kind == "cylinder":
                    _, n = sb.distance(tmul(self.R[b], x[a] - x[b])[None], 0.0)
                    pts, rad = self._rim(a, mul(self.R[b], n[0])), 0.0
                else:
                    pts, rad = sa.points, 0.0
                if not len(pts):
                    continue
                jobs.setdefault(b, []).append((a, pts, rad))
        for b, list_ in jobs.items():
            sb = self.solids[b]["shape"]
            a = np.concatenate([np.full(len(p), i) for i, p, _ in list_])
            rad = np.concatenate([np.full(len(p), r) for _, p, r in list_])
            num = np.concatenate([np.arange(len(p)) for _, p, _ in list_])
            r = mul(self.R[a], np.concatenate([p for _, p, _ in list_]))
            pw = x[a] + r
            d, n = sb.distance(tmul(self.R[b], pw - x[b]), rad)
            gap = d - rad
            lim = h * 1.5 * (speed[a] + norm(self.w[a]) * norm(r) + speed[b] + norm(self.w[b]) * norm(pw - x[b])) + 0.0005
            k = np.flatnonzero(gap < lim)
            if len(k):
                nw = mul(self.R[b], n[k])
                at = pw[k] - nw * rad[k][:, None]
                add(a[k], np.full(len(k), b), nw, at - x[a[k]], at - nw * gap[k][:, None] - x[b], gap[k],
                    ((a[k] * self.n + b) << 9) + num[k])
        for i, sel in self.pair_b:  # balls against anything else
            sel = sel[(self.im[sel] > 0) | (self.im[i] > 0)]
            r = self.bound[sel]
            d, n = self.solids[i]["shape"].distance(tmul(self.R[i], x[sel] - x[i]), r)
            gap = d - r
            k = np.flatnonzero(gap < h * 1.5 * (speed[sel] + speed[i] + norm(self.w[i]) * self.bound[i]) + 0.0005)
            if len(k):
                a = sel[k]
                nw = mul(self.R[i], n[k])
                add(a, np.full(len(k), i), nw, -nw * r[k][:, None], x[a] - nw * d[k][:, None] - x[i], gap[k], (a * self.n + i) << 9)
        if len(self.pair_g):
            a, b = self.pair_g.T
            d = x[a] - x[b]
            le = norm(d)
            gap = le - self.bound[a] - self.bound[b]
            k = np.flatnonzero(gap < h * 1.5 * (speed[a] + speed[b]) + 1e-5)
            if len(k):
                n = unit(d[k])
                a, b = a[k], b[k]
                add(a, b, n, -n * self.bound[a][:, None], n * self.bound[b][:, None], gap[k], (a * self.n + b) << 9)
        if self.np:
            for i, sel in self.pair_p:
                s = self.solids[i]["shape"]
                d, n = s.distance(tmul(self.R[i], x[sel] - x[i]), self.radius[sel])
                gap = d - self.radius[sel]
                k = np.flatnonzero(gap < h * 1.5 * (speed[sel] + speed[i] + norm(self.w[i]) * self.bound[i]) + 1e-4)
                if len(k):
                    a = sel[k]
                    nw = mul(self.R[i], n[k])
                    add(a, np.full(len(k), i), nw, np.zeros((len(k), 3)), x[a] - nw * d[k][:, None] - x[i], gap[k], (a * self.n + i) << 9)
            if len(self.pair_q):
                a, b = self.pair_q.T
                d = x[a] - x[b]
                le = norm(d)
                gap = le - self.spread[a] - self.spread[b]
                k = np.flatnonzero(gap < h * (speed[a] + speed[b]))
                if len(k):
                    z = np.zeros((len(k), 3))
                    add(a[k], b[k], unit(d[k]), z, z, gap[k], (a[k] * self.n + b[k]) << 9)
        if not A:
            return None
        C = [np.concatenate(c) for c in (A, B, N, RA, RB, G, K)]
        free = self.im[C[0]] + self.im[C[1]] > 0  # two things that both stay put do not push each other
        if len(self.no_touch):  # nor do two that hang on one another
            free &= ~np.isin(np.minimum(C[0], C[1]) * self.n + np.maximum(C[0], C[1]), self.no_touch)
        return C if free.all() else [c[free] for c in C] if free.any() else None

    def _solve(self, before, bw):
        h, n = self.h, self.n
        C = self._touch(h)
        nj = len(self.ja)
        if C is None and not nj:
            self.cached, self.normal = (np.empty(0, np.int64), np.empty((0, 6))), None
            return
        a, b, N, ra, rb, gap, key = C if C is not None else (np.empty(0, int), np.empty(0, int), np.empty((0, 3)), np.empty((0, 3)),
                                                             np.empty((0, 3)), np.empty(0), np.empty(0, np.int64))
        m = len(a)
        # Two surfaces share the slippier side's friction and the softer side's bounce.
        mu = 2 * self.mu[a] * self.mu[b] / np.maximum(self.mu[a] + self.mu[b], EPS)
        ha, hb = self.hard[a], self.hard[b]
        e = (self.bounce[a] * hb + self.bounce[b] * ha) / (ha + hb)
        vn = dot(before[a] + cross(bw[a], ra) - before[b] - cross(bw[b], rb), N)
        g = np.linalg.norm(self.f.gravity(self.t)) + 1e-3
        hit = (vn < -(4 * g * h + 0.01)) & (gap + h * vn < 0)
        bias = np.where(gap > 0, gap / h, np.maximum(0.2 * gap / h, -0.25))
        bias = np.where(hit & (e > 0), np.minimum(e * vn, bias), bias)
        if hit.any():
            k = int(np.argmin(np.where(hit, vn, 0)))
            self.hits.append((self.t, int(a[k]), int(b[k]), float(-vn[k]), self.x[a[k]] + ra[k]))
        t1 = unit(cross(N, np.where(abs(N[:, :1]) < 0.7, [[1.0, 0, 0]], [[0, 1.0, 0]])))
        basis = np.stack([N, t1, cross(N, t1)], 1)
        off = np.zeros((m + nj, 3))
        off[:m, 0] = bias
        if nj:
            def side(j, p):
                s = np.flatnonzero((j >= 0) & (j < self.ns))
                r = p.copy()
                r[s] = mul(self.R[j[s]], p[s])
                at = np.where((j >= 0)[:, None], self.x[np.maximum(j, 0)], 0) + r
                return r, at
            ja, jb = self.ja, self.jb
            ra2, pa = side(ja, self.jpa)
            rb2, pb = side(jb, self.jpb)
            off[m:] = (pa - pb) * (0.5 / h)
            a, b = np.concatenate([a, ja]), np.concatenate([b, jb])
            ra, rb = np.concatenate([ra, ra2]), np.concatenate([rb, rb2])
            basis = np.concatenate([basis, np.broadcast_to(np.eye(3), (nj, 3, 3))])
        world = n  # row of zeros for "nothing"
        a, b = np.where(a < 0, world, a), np.where(b < 0, world, b)
        used, inv = np.unique(np.concatenate([a, b]), return_inverse=True)
        a, b = inv[:len(a)], inv[len(a):]
        nu = len(used)
        pad = lambda z: np.concatenate([z, np.zeros((1, *z.shape[1:]))])[used]  # noqa: E731
        im, iw, v, w = pad(self.im), pad(self.iw), pad(self.v), pad(self.w)
        cnt = np.bincount(np.concatenate([a[:m], b[:m]]), minlength=nu)
        diag = np.zeros((len(a), 3, 3))
        JA, JB = cross(ra[:, None], basis), cross(rb[:, None], basis)
        roll = np.zeros(len(a))
        ro = self.rolling[used[a[:m]]] + self.rolling[used[b[:m]]] if m else np.empty(0)
        roll[:m] = ro
        rolls = bool(ro.any())
        # Rolling resistance turns the same bodies as the contact does, so the two share the inertia.
        share = 1.0 + np.bincount(np.concatenate([a[:m], b[:m]]), np.tile(roll[:m] > 0, 2), minlength=nu) / np.maximum(cnt, 1)
        for i, J in ((a, JA), (b, JB)):
            diag += cnt[i][:, None, None] * (im[i][:, None, None] * np.eye(3) + share[i][:, None, None] * np.einsum("nij,njk,nlk->nil", J, iw[i], J))
        step = 1 / np.maximum(abs(diag).sum(2).max(1), 1e-300)
        big = abs(iw).sum(2).max(1) * share * cnt
        trw = 1 / np.maximum(big[a] + big[b], 1e-300)
        # Start from the last step's answer.
        G = np.zeros((len(a), 3))
        T = np.zeros((len(a), 3))
        okey, old = self.cached
        full = np.concatenate([key, -1 - np.arange(nj)])
        if len(okey):
            pos = np.minimum(np.searchsorted(okey, full), len(okey) - 1)
            same = okey[pos] == full
            G[same] = np.einsum("nij,nj->ni", basis[same], old[pos[same], :3])
            T[same] = old[pos[same], 3:]
        G[:m][hit] = 0
        both = np.concatenate([a[:m], b[:m]])
        lim = np.concatenate([mu, np.zeros(nj)])
        isj = np.arange(len(a)) >= m
        pg, pt, th = G, T, 1.0

        # Pivots are met exactly in every round, by one direct solve: a chain of any length then
        # carries its load at once, and only the contacts are left to iterate over.
        if nj:
            Jm = np.zeros((3 * nj, nu, 6))  # how each body's speed changes each pivot's gap
            r = np.arange(3 * nj).reshape(nj, 3)
            for i, q, sign in ((a[m:], JA[m:], 1.0), (b[m:], JB[m:], -1.0)):
                k = np.repeat(i, 3)
                np.add.at(Jm, (r.ravel(), k), sign * np.concatenate([np.broadcast_to(np.eye(3), (nj, 3, 3)), q], 2).reshape(-1, 6))
            MJ = np.concatenate([Jm[..., :3] * im[None, :, None], np.einsum("knj,nij->kni", Jm[..., 3:], iw)], 2)
            S = np.einsum("kni,lni->kl", Jm, MJ)
            S[np.diag_indices(3 * nj)] += 1e-9 * max(np.trace(S) / (3 * nj), 1e-300)
            Sinv = np.linalg.inv(S)

        def speeds(G, T):
            P = np.einsum("nij,ni->nj", basis[:m], G[:m])
            V = v + scatter(both, np.concatenate([P, -P]), nu) * im[:, None]
            tq = np.concatenate([cross(ra[:m], P) + T[:m], -cross(rb[:m], P) - T[:m]])
            W = w + mul(iw, scatter(both, tq, nu))
            if nj:
                pull = -Sinv @ (np.einsum("kni,ni->k", Jm, np.concatenate([V, W], 1)) + off[m:].ravel())
                d = np.einsum("k,kni->ni", pull, MJ)
                V, W = V + d[:, :3], W + d[:, 3:]
            return V, W

        tol = 2e-5
        for it in range(self.iterations):
            th2 = (1 + math.sqrt(1 + 4 * th * th)) / 2
            be = (th - 1) / th2
            Y, YT = G + be * (G - pg), T + be * (T - pt)
            V, W = speeds(Y, YT)
            rel = V[a] + cross(W[a], ra) - V[b] - cross(W[b], rb)
            res = np.einsum("nij,nj->ni", basis, rel) + off
            Z = Y - res * step[:, None]
            gn = np.where(isj, Z[:, 0], np.maximum(Z[:, 0], 0))
            s = norm(Z[:, 1:])
            clip = np.where(isj, 1.0, np.minimum(1, lim * gn / np.maximum(s, 1e-30)))
            Z = np.stack([gn, Z[:, 1] * clip, Z[:, 2] * clip], 1)
            pg, pt = G, T
            if rolls:
                ZT = YT - (W[a] - W[b]) * trw[:, None]
                s = norm(ZT)
                T = ZT * np.minimum(1, roll * gn / np.maximum(s, 1e-30))[:, None]
            G = Z
            d = G - pg
            if np.einsum("ij,ij->", Y - G, d) > 0:  # overshot: restart the momentum
                th2 = 1.0
            th = th2
            if it % 5 == 4 and abs(d / step[:, None]).max() < tol:
                break
        self.iters = it + 1
        V, W = speeds(G, T)
        real = used < n
        self.v[used[real]] = V[real]
        self.w[used[real]] = W[real]
        order = np.argsort(full, kind="stable")
        self.cached = (full[order], np.concatenate([np.einsum("nij,ni->nj", basis, G), T], 1)[order])
        self.normal = (used[a[:m]], used[b[:m]], G[:m, 0])

    def _rest(self, steps):
        ns = self.ns
        speed = norm(self.v[:ns]) + norm(self.w[:ns]) * self.bound
        self.slow = np.where(speed < 0.006, self.slow + steps, 0)
        live = self.im[:self.n] > 0
        a, b = self.normal[:2] if self.normal is not None else (np.empty(0, int),) * 2
        fast = live & (norm(self.v) > 0.02)
        for i, s in enumerate(self.solids):
            fast[i] |= s["drive"] is not None and bool(speed[i] > 1e-4)
        hit = np.zeros(self.n, bool)
        hit[a[fast[b]]] = hit[b[fast[a]]] = True
        wake = self.asleep & hit[:ns]
        if wake.any():
            i, j = self.leaning.T
            wake[i[wake[j]]] = wake[j[wake[i]]] = True
            wake &= self.asleep
            self.asleep &= ~wake
            self.slow[wake] = 0
            self.im[:ns][wake], self.ii[wake] = self.awake[0][wake], self.awake[1][wake]
        calm = np.ones(self.n, bool)
        calm[:ns] = (self.slow > 0.25 / self.h) | (self.im[:ns] == 0)
        calm[ns:] = self.im[ns:] == 0
        held = np.zeros(self.n, bool)
        held[a] = held[b] = True
        held[a[~calm[b]]] = held[b[~calm[a]]] = False
        rest = self.may_rest & ~self.asleep & calm[:ns] & held[:ns]
        if rest.any():
            keep = (a < ns) & (b < ns)
            new = np.stack([a[keep], b[keep]], 1)
            new = new[(self.awake[0][new] > 0).all(1) & rest[new].any(1)]
            self.leaning = np.unique(np.concatenate([self.leaning, new]), axis=0)
            self.asleep |= rest
            self.im[:ns][rest] = 0
            self.ii[rest] = 0
            self.v[:ns][rest] = self.w[:ns][rest] = 0
        if rest.any() or wake.any():
            self._turn()

    # -- 4. move

    def _move(self):
        h, ns = self.h, self.ns
        self.x += self.v * h
        if ns:
            live = self.ii[:, 0] > 0
            if live.any():
                R, ii = self.R[live], self.ii[live]
                L = mul(R, tmul(R, self.w[:ns][live]) / ii)
                q0 = self.q[live]

                def rate(q):
                    M = quat_matrix(q / norm(q)[:, None])
                    w = mul(M, tmul(M, L) * ii)
                    return 0.5 * quat_mul(np.concatenate([np.zeros((len(w), 1)), w], 1), q)

                k1 = rate(q0)
                k2 = rate(q0 + k1 * h / 2)
                k3 = rate(q0 + k2 * h / 2)
                k4 = rate(q0 + k3 * h)
                q = q0 + (k1 + 2 * k2 + 2 * k3 + k4) * h / 6
                q /= norm(q)[:, None]
                self.q[live] = q
                self._turn()
                self.w[:ns][live] = mul(self.iw[:ns][live], L)

    def drive(self, i, x0, q0, x1, q1, seconds):
        """Carry a solid along its own animation for one frame."""
        s = self.solids[i]
        dq = quat_mul(q1, q0 * np.array([1, -1, -1, -1]))
        if dq[0] < 0:
            dq = -dq
        ang = 2 * math.atan2(np.linalg.norm(dq[1:]), dq[0])
        s["drive"] = (np.array(x0), np.array(q0), (np.array(x1) - x0) / seconds, unit(dq[1:]) * ang / seconds)
        self.x[i], self.q[i] = x0, q0
        self.v[i], self.w[i] = s["drive"][2:]
        self._turn()

    def release(self, i):
        """Let go of a driven solid: it keeps the speed and spin it had."""
        s = self.solids[i]
        s["drive"] = None
        self.im[i], self.ii[i] = s["mass"][0], s["mass"][1]
        self.awake[0][i], self.awake[1][i] = s["mass"]
        self.may_rest[i] = self.can_rest
        self._turn()

    def _driven(self):
        for i, s in enumerate(self.solids):
            if s["drive"] is not None:
                w = s["drive"][3]
                a = np.linalg.norm(w) * self.h
                dq = np.concatenate([[math.cos(a / 2)], unit(w) * math.sin(a / 2)])
                self.q[i] = quat_mul(dq, self.q[i])
                self.v[i], self.w[i] = s["drive"][2:]

    def advance(self, steps):
        """Run some steps. Plants run beside: they feel the forces but touch nothing."""
        if not self.ready:
            self.finish()
        for k in range(steps):
            if k % 10 == 0:
                if self.ns:
                    self._rest(10)
                self._pairs()
            before, bw = self.v.copy(), self.w.copy()
            self._push(self.t)
            if self.np:
                self._elastic()
            self._solve(before, bw)
            self._move()
            self._driven()
            self.count += 1
            if self.count % 4 == 0:
                for p in self.plants:
                    p.step(self.f, self.t, self.h * 4)
            self.t += self.h
        if self.n and not np.isfinite(self.x).all():
            raise FloatingPointError("the motion blew up")

    def energy(self):
        """Kinetic plus height energy of the solids (joules), for checks."""
        on = np.flatnonzero(self.im[:self.ns] > 0)
        m = 1 / self.im[on]
        w = tmul(self.R[on], self.w[on])
        return float((0.5 * m * dot(self.v[on], self.v[on])).sum() + 0.5 * (w ** 2 / self.ii[on]).sum()
                     - (m * mul(self.x[on], self.f.gravity(self.t))).sum())


def close_pairs(p, r):
    """All i < j with points closer than about r (a grid of cells of size r)."""
    c = np.floor((p - p.min(0)) / r).astype(np.int64) + 1
    size = c.max(0) + 2
    key = (c[:, 0] * size[1] + c[:, 1]) * size[2] + c[:, 2]
    order = np.argsort(key, kind="stable")
    ks = key[order]
    out = []
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            for dz in (-1, 0, 1):
                d = (dx * size[1] + dy) * size[2] + dz
                if d < 0:
                    continue
                lo, hi = np.searchsorted(ks, key + d, "left"), np.searchsorted(ks, key + d, "right")
                n = hi - lo
                i = np.repeat(np.arange(len(p)), n)
                if not len(i):
                    continue
                j = order[np.arange(len(i)) - np.repeat(np.cumsum(n) - n, n) + np.repeat(lo, n)]
                out.append(np.stack([i, j], 1)[i < j] if d == 0 else np.stack([i, j], 1))
    if not out:
        return np.empty((0, 2), int)
    ij = np.concatenate(out)
    ij = ij[norm(p[ij[:, 0]] - p[ij[:, 1]]) < r]
    ij.sort(1)
    return ij[np.lexsort((ij[:, 1], ij[:, 0]))]


# ------------------------------------------------------------- plants

BETA = np.array([1.8751040687, 4.6940911330])


def beam_mode(k, s):
    """Shape k of a cantilever at s in 0..1, 1 at the tip, and its slope."""
    b = BETA[k]
    r = (math.cosh(b) + math.cos(b)) / (math.sinh(b) + math.sin(b))
    f = np.cosh(b * s) - np.cos(b * s) - r * (np.sinh(b * s) - np.sin(b * s))
    d = b * (np.sinh(b * s) + np.sin(b * s) - r * (np.cosh(b * s) - np.cos(b * s)))
    tip = math.cosh(b) - math.cos(b) - r * (math.sinh(b) - math.sin(b))
    return f / tip, d / tip


class Plants:
    """Stems, blades, trunks and leaves as bending beams (first two shapes of a cantilever).

    base, axis: root and direction to the tip; length; width across the wind; stiff: EI; line:
    kg per meter. parent: -1 for rooted ones, or the row of the beam a leaf sits on. drag_area:
    extra square meters of leaves a trunk carries."""
    SPOTS = np.array([0.1, 0.3, 0.5, 0.7, 0.85, 0.97])
    SHARE = np.array([0.2, 0.2, 0.2, 0.175, 0.135, 0.09])

    def __init__(self, base, axis, length, width, stiff, line, damping, parent=None, extra_area=0.0, extra_mass=0.0):
        n = len(base)
        full = lambda z: np.broadcast_to(np.asarray(z, float), n).copy()  # noqa: E731
        self.base, self.axis = np.asarray(base, float), unit(np.asarray(axis, float))
        self.length, self.width, self.line = full(length), full(width), full(line)
        self.line += full(extra_mass) / self.length
        self.extra = full(extra_area)
        self.parent = np.full(n, -1) if parent is None else np.asarray(parent)
        self.omega = BETA[None] ** 2 * np.sqrt(full(stiff) / self.line)[:, None] / self.length[:, None] ** 2
        self.zeta = full(damping)
        self.mass = self.line * self.length / 4  # of each shape, tip = 1
        side = np.where(abs(self.axis[:, 2:]) < 0.9, [[0.0, 0, 1]], [[1.0, 0, 0]])
        self.u = unit(cross(side, self.axis))
        self.w = cross(self.axis, self.u)
        self.q = np.zeros((n, 2, 2))  # beam, shape, direction
        self.qd = np.zeros((n, 2, 2))
        self.phi = np.stack([beam_mode(k, self.SPOTS)[0] for k in (0, 1)])

    def hz(self):
        return self.omega[:, 0] / (2 * math.pi)

    def load(self, f, t):
        n, S = len(self.base), len(self.SPOTS)
        z = self.SPOTS[None] * self.length[:, None]
        lat = np.einsum("nkd,ks->nsd", self.q, self.phi)
        vel = np.einsum("nkd,ks->nsd", self.qd, self.phi)
        flat = lambda a: a.reshape(n * S, -1)  # noqa: E731
        x = self.base[:, None] + self.axis[:, None] * z[..., None] + self.u[:, None] * lat[..., :1] + self.w[:, None] * lat[..., 1:]
        air, rho = f.flow(flat(x), t)
        air = air.reshape(n, S, 3)
        rel = np.stack([dot(air, self.u[:, None]), dot(air, self.w[:, None])], -1) - vel
        area = (self.width * self.length + self.extra)[:, None] * self.SHARE
        F = 0.5 * 1.1 * rho.reshape(n, S, 1) * area[..., None] * norm(rel)[..., None] * rel
        # The model was drawn standing in Earth gravity: only a change from that bends it.
        g = f.accel(flat(x), np.zeros((n * S, 3)), t).reshape(n, S, 3) - np.array([0, 0, -9.80665])
        m = (self.line * self.length)[:, None, None] * self.SHARE[None, :, None]
        F = F + m * np.stack([dot(g, self.u[:, None]), dot(g, self.w[:, None])], -1)
        return np.einsum("nsd,ks->nkd", F, self.phi)

    def step(self, f, t, h):
        """Exact motion of a damped spring over h under a steady push."""
        a = self.load(f, t) / self.mass[:, None, None]
        w = self.omega[..., None]
        z = np.minimum(self.zeta, 0.95)[:, None, None]
        rest = a / w ** 2
        wd = w * np.sqrt(1 - z * z)
        e, c, s = np.exp(-z * w * h), np.cos(wd * h), np.sin(wd * h)
        y = self.q - rest
        b = (self.qd + z * w * y) / wd
        self.q = rest + e * (y * c + b * s)
        self.qd = e * (-z * w * (y * c + b * s) + wd * (b * c - y * s))

    def pose(self, row, along, off):
        """Where points of beams go. row: beam of each point; along: 0..1 from the root;
        off: the point's offset from its beam's axis. Length is kept: beams bend, they don't stretch."""
        S = 25
        s = np.linspace(0, 1, S)
        slope = np.stack([beam_mode(k, s)[1] for k in (0, 1)])
        th = np.einsum("nkd,ks->nsd", self.q, slope) / self.length[:, None, None]
        ang = norm(th)
        ang2 = 1.5 * np.tanh(ang / 1.5)  # a stem lies down in a gale, it does not fold over
        d = th / np.maximum(ang, EPS)[..., None]
        tang = np.cos(ang2)[..., None] * self.axis[:, None] + np.sin(ang2)[..., None] * (d[..., :1] * self.u[:, None] + d[..., 1:] * self.w[:, None])
        mid = (tang[:, 1:] + tang[:, :-1]) / 2
        pos = np.concatenate([np.zeros((len(self.base), 1, 3)), np.cumsum(mid, 1) / (S - 1)], 1) * self.length[:, None, None]

        def at(row, along):
            c = np.clip(along, 0, 1) * (S - 1)
            i = np.minimum(c.astype(int), S - 2)
            f = (c - i)[:, None]
            p = pos[row, i] * (1 - f) + pos[row, i + 1] * f
            t = unit(tang[row, i] * (1 - f) + tang[row, i + 1] * f)
            return p + (t * ((along - np.clip(along, 0, 1)) * self.length[row])[:, None]), rotation_between(self.axis[row], t)

        p, R = at(row, along)
        out = p + mul(R, off)
        kid = np.flatnonzero(self.parent >= 0)
        if len(kid):  # a leaf rides on its branch
            par = self.parent[kid]
            rel = self.base[kid] - self.base[par]
            al = dot(rel, self.axis[par])
            pp, RR = at(par, al / self.length[par])
            move = np.zeros((len(self.base), 3))
            turn = np.broadcast_to(np.eye(3), (len(self.base), 3, 3)).copy()
            move[kid] = self.base[par] + pp + mul(RR, rel - self.axis[par] * al[:, None]) - self.base[kid]
            turn[kid] = RR
            return self.base[row] + move[row] + mul(turn[row], out)
        return self.base[row] + out


def strand_frames(root, rest, now):
    """How each piece of each strand has turned since rest, without twist. (strands, pieces, 3, 3)"""
    a, b = unit(np.diff(rest, axis=1)), unit(np.diff(now, axis=1))
    turn, out = root, []
    for s in range(a.shape[1]):
        turn = np.einsum("nij,njk->nik", rotation_between(unit(mul(turn, a[:, s])), b[:, s]), turn)
        out.append(turn)
    return np.stack(out, 1)


# ------------------------------------------------------------- building sheets

def _springs(co, tri):
    """Edges, rest lengths and shares of area; folds, their weights, triangle areas (one triangulation)."""
    side = np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]])
    far = np.concatenate([tri[:, 2], tri[:, 0], tri[:, 1]])
    key = side.min(1) * len(co) + side.max(1)
    order = np.argsort(key, kind="stable")
    k, side, far = key[order], side[order], far[order]
    first = np.flatnonzero(np.r_[True, k[1:] != k[:-1]])
    count = np.diff(np.r_[first, len(k)])
    ta = np.tile(norm(cross(co[tri[:, 1]] - co[tri[:, 0]], co[tri[:, 2]] - co[tri[:, 0]])) / 2, 3)[order]
    f = first[count == 2]
    f = f[np.minimum(ta[f], ta[f + 1]) > 1e-14]
    i, j = side[f].T
    a, b = far[f], far[f + 1]

    def cot(o, p, q):
        u, v = co[p] - co[o], co[q] - co[o]
        return dot(u, v) / np.maximum(norm(cross(u, v)), EPS)

    ia, ib, ja, jb = cot(i, j, a), cot(i, j, b), cot(j, i, a), cot(j, i, b)
    K = np.stack([ja + jb, ia + ib, -ia - ja, -ib - jb], 1)
    return k[first], np.add.reduceat(ta, first), count == 1, np.stack([i, j, a, b], 1), K, ta[f] + ta[f + 1]


def sheet_springs(co, tri, bend, stretch, other=None, shear=1.0):
    """Edges and folds of a sheet. Returns (edges, rest, stiffness, folds, their weights, stiffness):
    a fold's energy is stiffness/2 times the square of its weighted sum of four points.
    other: the same faces split the other way (four-sided faces cut along the other diagonal),
    so that a sheet does not bend more easily one way because of how it was cut. shear: how
    strongly those diagonals resist, against the edges; woven cloth gives on the bias."""
    cuts = [_springs(co, t) for t in ((tri,) if other is None else (tri, other))]
    n = len(cuts)
    key, inv = np.unique(np.concatenate([c[0] for c in cuts]), return_inverse=True)
    ed = np.stack([key // len(co), key % len(co)], 1)
    share = np.bincount(inv, np.concatenate([c[1] for c in cuts])) / n
    border = np.bincount(inv, np.concatenate([c[2] for c in cuts])) > 0
    rest = norm(co[ed[:, 0]] - co[ed[:, 1]])
    stiff = stretch * share * 2 / 3 / np.maximum(rest, EPS) ** 2
    if n == 2:
        stiff = np.where(np.bincount(inv) == 1, stiff * shear, stiff)
    fold, K, pair = (np.concatenate([c[k] for c in cuts]) for k in (3, 4, 5))
    i, j, a, b = fold.T
    kb = 3 * bend / pair / n
    if len(fold):
        # How much a mesh resists depends on how its triangles lie. Bend it into gentle rolls in
        # every direction and scale the folds, so that it resists like the real sheet. A flat sheet
        # is evened out between directions too.
        le = norm(co[j] - co[i])
        nt = unit(cross(co[tri[:, 1]] - co[tri[:, 0]], co[tri[:, 2]] - co[tri[:, 0]]))
        up = unit(nt.sum(0))
        th = np.stack([np.cos(np.arange(8) * math.pi / 8), np.sin(np.arange(8) * math.pi / 8)])
        area = norm(cross(co[tri[:, 1]] - co[tri[:, 0]], co[tri[:, 2]] - co[tri[:, 0]])).sum() / 2
        even = (abs(dot(nt, up)) > 0.98).all()
        if even:
            t1 = unit(cross(up, np.array([1.0, 0, 0]) if abs(up[0]) < 0.7 else np.array([0, 1.0, 0])))
            flat = np.stack([dot(co, t1), dot(co, cross(up, t1))], -1)[np.stack([i, j, a, b], 1)]
        else:
            flat = np.zeros((len(fold), 4, 2))
            flat[:, 1, 0] = le
            for c, (o, sg) in enumerate(((a, 1), (b, -1))):
                v = co[o] - co[i]
                flat[:, 2 + c, 0] = dot(v, co[j] - co[i]) / le
                flat[:, 2 + c, 1] = sg * norm(cross(v, co[j] - co[i])) / le
        z = np.einsum("fkx,xt->fkt", flat - flat[:, :1], th) ** 2 / 2
        got = kb[:, None] * np.einsum("fk,fkt->ft", K, z) ** 2
        w = np.full(len(fold), bend * area / max(got.sum(0).mean(), 1e-300))
        for _ in range(400 if even else 0):  # raise the folds that work where the sheet is too limp, never below nothing
            w *= (got @ (bend * area / np.maximum(got.T @ w, 1e-300)) + 0.02 * got.max()) / (got.sum(1) + 0.02 * got.max())
        kb *= w
        rim = np.zeros(len(co), bool)
        rim[ed[border]] = True
        rim[ed[rim[ed].any(1)]] = True
        free = np.flatnonzero(~rim)
        if even and 4 <= len(free) <= 3000:
            # Between its triangles a mesh can give a little more than a smooth roll: hold the rim of
            # each roll, let the inside settle, and make up for what it gave.
            A = np.zeros((len(co), len(co)))
            for x in range(4):
                for y in range(4):
                    np.add.at(A, (fold[:, x], fold[:, y]), kb * K[:, x] * K[:, y])
            q = np.stack([dot(co, t1), dot(co, cross(up, t1))], -1)
            Z = np.einsum("nx,xt->nt", q - q.mean(0), th) ** 2 / 2
            full = np.einsum("nt,nm,mt->t", Z, A, Z)
            Z[free] = np.linalg.solve(A[free[:, None], free] + np.eye(len(free)) * 1e-9 * A.max(), -A[free[:, None], rim] @ Z[rim])
            kb *= (full / np.einsum("nt,nm,mt->t", Z, A, Z)).mean()
    return ed, rest, stiff, fold, K, kb
