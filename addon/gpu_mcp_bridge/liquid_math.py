"""A liquid made of particles that are never created or destroyed on the way.

FLIP on a staggered grid: particles carry the liquid, a grid makes it
incompressible. Every particle stands for the same volume and none is resampled,
so the volume is the particle count. A second solve per step moves crowded
particles apart, so the space they fill keeps that volume too.
Lengths are meters, velocities m/s; positions are relative to the box corner.
Only numpy, in a fixed order with a fixed seed: the same input repeats exactly.
"""

from concurrent.futures import ThreadPoolExecutor

import numpy as np

PER_CELL = 8
AXES = (0, 1, 2)


def _each(job):
    """Run a job per axis side by side. Each writes only its own result, so the order cannot matter."""
    with ThreadPoolExecutor(3) as pool:
        return list(pool.map(job, AXES))


def _slab(axis, s):
    k = [slice(None)] * 3
    k[axis] = s
    return tuple(k)


LOW = [_slab(a, slice(None, -1)) for a in AXES]
HIGH = [_slab(a, slice(1, None)) for a in AXES]
INNER = [_slab(a, slice(1, -1)) for a in AXES]


def thin_cells(phi, h):
    """Cells a wall runs through with room on both sides. At the tip of a round body the
    distance also turns negative between clear cells, but there it changes by h per cell."""
    both, steep = np.zeros(phi.shape, bool), np.zeros(phi.shape)
    for a in AXES:
        pad = np.concatenate((phi[_slab(a, slice(0, 1))], phi, phi[_slab(a, slice(-1, None))]), a)
        lo, hi = pad[_slab(a, slice(None, -2))], pad[_slab(a, slice(2, None))]
        both |= (lo > 0) & (hi > 0)
        steep += ((hi - lo) / (2 * h)) ** 2
    return (phi < 0) & both & (steep < 0.36)


def _corners(x, shape):
    """Trilinear: flat indices and weights of the 8 grid points around x, folded in at the edges."""
    i = np.floor(x).astype(np.int64)
    f = x - i
    top = np.array(shape) - 1
    a, b = np.clip(i, 0, top), np.clip(i + 1, 0, top)
    ix = ((a[:, 0] * shape[1], b[:, 0] * shape[1]), (a[:, 1], b[:, 1]), (a[:, 2], b[:, 2]))
    wt = tuple((1 - f[:, k], f[:, k]) for k in AXES)
    for p in (0, 1):
        for q in (0, 1):
            row, w = (ix[0][p] + ix[1][q]) * shape[2], wt[0][p] * wt[1][q]
            for r in (0, 1):
                yield row + ix[2][r], w * wt[2][r]


def _splat(corners, value, size):
    out = np.zeros(size)
    for i, w in corners:
        out += np.bincount(i, w if value is None else w * value, size)
    return out


def _gather(corners, *grids):
    out = [0.0] * len(grids)
    for i, w in corners:
        for k, g in enumerate(grids):
            out[k] = out[k] + w * g[i]
    return out


def _spread(u, known, layers):
    """Carry known values outward, a layer of grid points at a time."""
    u, known = np.where(known, u, 0.0), known.copy()
    for _ in range(layers):
        s, n = np.zeros_like(u), np.zeros(u.shape, np.int8)
        for a in AXES:
            s[LOW[a]] += u[HIGH[a]]
            n[LOW[a]] += known[HIGH[a]]
            s[HIGH[a]] += u[LOW[a]]
            n[HIGH[a]] += known[LOW[a]]
        new = ~known & (n > 0)
        u[new] = s[new] / n[new]
        known |= new
    return u


def _dot(a, b):
    return np.add.reduce(a * b)  # not BLAS: its threads change the last digits from machine to machine


def _cg(apply, diag, b, x, tol, most):
    if not len(b):
        return x, 0
    r = b - apply(x)
    z = r / diag
    p, rz = z.copy(), _dot(r, z)
    goal = tol * max(np.abs(b).max(), 1e-12)
    for i in range(most):
        if np.abs(r).max() <= goal:
            return x, i
        q = apply(p)
        alpha = rz / _dot(p, q)
        x += alpha * p
        r -= alpha * q
        z = r / diag
        rz, old = _dot(r, z), rz
        p = z + (rz / old) * p
    return x, most


class Liquid:
    def __init__(self, cells, h, open_sides=False, gravity=(0, 0, -9.81), viscosity=0.0, seed=0):
        self.n, self.h, self.open = tuple(cells), h, open_sides
        self.size = np.array(cells) * h
        self.g, self.nu = np.array(gravity, float), viscosity
        self.each = h ** 3 / PER_CELL
        self.rng = np.random.default_rng(seed)
        self.x, self.v = np.zeros((0, 3)), np.zeros((0, 3))
        self.id = np.zeros(0, np.int64)
        self.born = self.left = 0
        self.owed = {}
        self.was = self.x
        self.guard = None  # called with old and new positions, to stop particles at walls thinner than a cell
        self.faces = [tuple(c + (a == k) for k, c in enumerate(cells)) for a in AXES]
        self.solid(None, None)

    # solids -----------------------------------------------------------------
    def points(self, axis=None):
        """Where the cell centers (or the faces across an axis) are."""
        n = self.n if axis is None else self.faces[axis]
        return [(np.arange(n[k]) + (0.0 if axis == k else 0.5)) * self.h for k in AXES]

    def solid(self, phi, speed, thin=None):
        """phi: distance to the nearest solid at cell centers, negative inside. speed: its velocity there."""
        self.phi, self.speed = phi, speed
        self.wall = []
        for a in AXES:
            w, us = np.ones(self.faces[a]), np.zeros(self.faces[a])
            if phi is not None:
                w[INNER[a]] = np.clip(0.5 + 0.5 * (phi[LOW[a]] + phi[HIGH[a]]) / self.h, 0, 1)
                us[INNER[a]] = 0.5 * (speed[a][LOW[a]] + speed[a][HIGH[a]])
                w[w < 0.1] = 0
            for side in (0, -1):
                k = list(_slab(a, side))
                if not (a == 2 and side == -1) and not (self.open and a < 2):
                    w[tuple(k)] = 0
            self.wall.append((w, us))
        self.slip = [w for w, _ in self.wall]
        self.room = np.ones(self.n) if phi is None else np.clip(0.5 + phi / self.h, 0, 1)
        self.solid_share = np.zeros(self.n)
        if phi is None:
            return
        # A wall thinner than a cell leaves gaps on both sides of the cell it runs through: seal that cell.
        # Where it runs between two cells, thin holds the faces it crosses.
        shut = thin_cells(phi, self.h)
        self.room[shut] = 0
        for a in AXES:
            w = self.wall[a][0]
            w[LOW[a]][shut] = 0
            w[HIGH[a]][shut] = 0
            if thin is not None:
                w[INNER[a]][thin[a]] = 0
        # What a cell reads when all its room is full: particles beside a solid also count toward its cells.
        full = self.room
        for a in AXES:
            pad = np.concatenate((full[_slab(a, slice(0, 1))], full, full[_slab(a, slice(-1, None))]), a)
            full = 0.75 * full + 0.125 * (pad[_slab(a, slice(None, -2))] + pad[_slab(a, slice(2, None))])
        self.solid_share = 1 - full
        # Particles can sit in the outer corner of a cell that counts as solid. Crowding must be able to leave it.
        some = (phi > -0.87 * self.h) & ~shut
        for a in AXES:
            w = self.wall[a][0]
            wide = w.copy()
            k = INNER[a]
            loose = some[LOW[a]] & some[HIGH[a]]
            if thin is not None:
                loose &= ~thin[a]
            wide[k] = np.where(loose, np.maximum(w[k], 0.2), w[k])
            self.slip[a] = wide

    # liquid -----------------------------------------------------------------
    def add(self, x, v):
        x = np.atleast_2d(np.asarray(x, float))
        self.x = np.vstack((self.x, x))
        self.v = np.vstack((self.v, np.broadcast_to(np.asarray(v, float), x.shape)))
        self.id = np.concatenate((self.id, np.arange(self.born, self.born + len(x))))
        self.born += len(x)

    def pour(self, key, at, way, side, up, radius, speed, dt):
        """A round stream: exactly pi r^2 v dt of liquid, the fraction of a particle kept for next time."""
        owed = self.owed.get(key, 0.0) + np.pi * radius ** 2 * speed * dt / self.each
        k = int(owed)
        self.owed[key] = owed - k
        if not k:
            return
        # Sunflower points fill a disc evenly; the turn between steps keeps layers from lining up.
        j = np.arange(self.born, self.born + k) + 0.5
        r = radius * np.sqrt((j * 0.7548776662) % 1.0)
        turn = 2 * np.pi * ((j * 0.5698402910) % 1.0)
        along = speed * dt * (np.arange(k) + 0.5) / k
        self.add(at + np.outer(along, way) + np.outer(r * np.cos(turn), side) + np.outer(r * np.sin(turn), up), np.array(way) * speed)

    def _cells(self, all_of_them=False):
        c = np.clip((self.x / self.h).astype(np.int64), 0, np.array(self.n) - 1)
        wet = np.bincount((c[:, 0] * self.n[1] + c[:, 1]) * self.n[2] + c[:, 2], minlength=int(np.prod(self.n))) > 0
        return wet.reshape(self.n) if all_of_them else wet.reshape(self.n) & (self.room > 0)

    def _fill(self):
        """Share of each cell that is liquid or solid, blurred over a cell."""
        return _splat(_corners(self._at(None), self.n), None, int(np.prod(self.n))).reshape(self.n) / PER_CELL + self.solid_share

    def _solve(self, wet, rhs, tol, fill=None, open_faces=None):
        """Pressure in the wet cells, zero in air; returns its jump across every face.

        With fill, the pressure is zero where the surface really is between two
        cells, not at the center of the air cell. Without this, waves run 10% slow.
        """
        n = int(wet.sum())
        where = np.full(np.array(self.n) + 2, n, np.int64)
        where[1:-1, 1:-1, 1:-1][wet] = np.arange(n)
        ix = np.nonzero(wet)
        diag, links = np.zeros(n), []
        if fill is not None:
            around = np.zeros(np.array(self.n) + 2)
            around[1:-1, 1:-1, 1:-1] = np.where(wet, np.maximum(fill, 0.51), np.minimum(fill, 0.5))
            here = around[1:-1, 1:-1, 1:-1][wet]
        for a in AXES:
            w = open_faces[a] if open_faces else self.wall[a][0]
            for up in (0, 1):
                f = tuple(i + (up if k == a else 0) for k, i in enumerate(ix))
                c = tuple(i + 1 + ((2 * up - 1) if k == a else 0) for k, i in enumerate(ix))
                wf = w[f]
                if fill is not None:
                    air = around[c] <= 0.5
                    reach = np.clip((here - 0.5) / np.maximum(here - around[c], 1e-9), 0.2, 1.0)
                    wf = np.where(air, wf / reach, wf)
                diag += wf
                links.append((where[c], wf))
        diag += 1e-6
        pad = np.zeros(n + 1)

        def apply(p):
            pad[:n] = p
            out = diag * p
            for i, w in links:
                out -= w * pad[i]
            return out

        p, self.rounds = _cg(apply, np.maximum(diag, 1e-3), rhs[wet], np.zeros(n), tol, 600)
        full = np.zeros(np.array(self.n) + 2)
        full[1:-1, 1:-1, 1:-1][wet] = p
        jump = []
        for a in AXES:
            k = [slice(1, -1)] * 3
            lo, hi = list(k), list(k)
            lo[a], hi[a] = slice(None, -1), slice(1, None)
            d = full[tuple(hi)] - full[tuple(lo)]
            if fill is not None:
                p, q = around[tuple(lo)], around[tuple(hi)]
                top, low = np.maximum(p, q), np.minimum(p, q)
                edge = (top > 0.5) & (low <= 0.5)
                d = np.where(edge, d / np.clip((top - 0.5) / np.maximum(top - low, 1e-9), 0.2, 1.0), d)
            jump.append(d)
        return jump

    def _outflow(self, u, solid=True):
        d = np.zeros(self.n)
        for a in AXES:
            w, us = self.wall[a]
            q = w * u[a] + ((1 - w) * us if solid else 0)
            d += q[HIGH[a]] - q[LOW[a]]
        return d

    def _at(self, axis, x=None):
        shift = np.full(3, 0.5)
        if axis is not None:
            shift[axis] = 0.0
        return (self.x if x is None else x) / self.h - shift

    def _touch(self, wet):
        """Faces that border a wet cell."""
        out = []
        for a in AXES:
            t = np.zeros(self.faces[a], bool)
            t[LOW[a]] |= wet
            t[HIGH[a]] |= wet
            out.append(t)
        return out

    def _thicken(self, u, known, dt):
        """Viscosity: each velocity component spreads through the liquid and sticks to solids."""
        k = self.nu * dt / self.h ** 2
        for a in AXES:
            stuck = self.wall[a][0] == 0
            on = known[a] & ~stuck
            n = int(on.sum())
            where = np.full(np.array(u[a].shape) + 2, n, np.int64)
            where[1:-1, 1:-1, 1:-1][on] = np.arange(n)
            held = np.full(np.array(u[a].shape) + 2, 0, np.int8)
            held[1:-1, 1:-1, 1:-1][stuck] = 1
            pull = np.zeros(np.array(u[a].shape) + 2)
            pull[1:-1, 1:-1, 1:-1] = np.where(stuck, self.wall[a][1], 0)
            if not self.open:  # the box walls, half a cell away, count as twice as near
                for b in (0, 1):
                    if b != a:
                        held[_slab(b, 0)] = held[_slab(b, -1)] = 2
                if a != 2:
                    held[_slab(2, 0)] = 2
            elif a != 2:
                held[_slab(2, 0)] = 2
            ix = np.nonzero(on)
            diag, b0, links = np.ones(n), u[a][on].copy(), []
            for b in AXES:
                for s in (-1, 1):
                    c = tuple(i + 1 + (s if q == b else 0) for q, i in enumerate(ix))
                    j, h = where[c], held[c]
                    c_ = k * np.where(j < n, 1.0, h)
                    diag += c_
                    b0 += np.where(j < n, 0.0, c_ * pull[c])
                    links.append((j, np.where(j < n, c_, 0.0)))
            pad = np.zeros(n + 1)

            def apply(p, diag=diag, links=links, pad=pad, n=n):
                pad[:n] = p
                out = diag * p
                for i, w in links:
                    out -= w * pad[i]
                return out

            u[a][on], _ = _cg(apply, diag, b0, u[a][on].copy(), 1e-5, 400)

    def step(self, dt):
        if not len(self.x):
            return
        h, self.was = self.h, self.x
        corners = _each(lambda a: list(_corners(self._at(a), self.faces[a])))

        def to_grid(a):
            m = _splat(corners[a], None, int(np.prod(self.faces[a])))
            p = _splat(corners[a], self.v[:, a], m.size)
            return (m > 1e-9).reshape(self.faces[a]), np.divide(p, m, out=np.zeros_like(p), where=m > 1e-9).reshape(self.faces[a])

        known, u = (list(k) for k in zip(*_each(to_grid)))
        old = [c.copy() for c in u]
        for a in AXES:
            u[a][known[a]] += self.g[a] * dt
        if self.nu:
            self._thicken(u, known, dt)
        fill = self._fill()
        wet = self._cells() & (fill > 0.5)
        jump = self._solve(wet, -self._outflow(u), 1e-4, fill)

        def settle(a):
            w, us = self.wall[a]
            u[a] -= np.where(w > 0, jump[a], 0)
            u[a] = np.where(w > 0, u[a], us)
            u[a] = _spread(u[a], (known[a] & (w > 0)) | (w == 0), 3)

        _each(settle)
        flat, was = [c.ravel() for c in u], [c.ravel() for c in old]
        gain = np.zeros_like(self.v)

        def back(a):
            new, before = _gather(corners[a], flat[a], was[a])
            gain[:, a] = new - before
            self.v[:, a] = 0.97 * (self.v[:, a] + new - before) + 0.03 * new

        _each(back)
        if self.nu * dt > 0.05 * h * h:  # thick liquid has no eddies smaller than a cell
            for a in AXES:
                self.v[:, a] = _gather(corners[a], flat[a])[0]

        def flow(x):
            return np.stack(_each(lambda a: _gather(_corners(self._at(a, x), self.faces[a]), flat[a])[0]), 1)

        # Free fall covers v dt + g dt^2 / 2; the plain step would add g dt^2.
        kick = self.g * dt
        falls = np.abs(gain - kick).max(1) < 0.1 * np.abs(kick).max()
        self.x = self.x + dt * flow(self.x + 0.5 * dt * flow(self.x)) - 0.5 * dt * kick * falls[:, None]
        self._contain()
        self._unpack()
        self._contain()
        if self.guard:
            self.x, self.v = self.guard(self.was, self.x, self.v, dt)

    def _unpack(self):
        """Move particles from crowded cells to thin ones until each cell holds its share."""
        if not len(self.x):
            return
        # Particles at one spot all get the same push and never part, so crowded ones are nudged apart first.
        c = np.clip((self.x / self.h).astype(np.int64), 0, np.array(self.n) - 1)
        c = (c[:, 0] * self.n[1] + c[:, 1]) * self.n[2] + c[:, 2]
        tight = np.nonzero(np.bincount(c, minlength=int(np.prod(self.n)))[c] > 1.6 * PER_CELL)[0]
        if len(tight):
            self.x[tight] += self.rng.uniform(-0.2, 0.2, (len(tight), 3)) * self.h
            self._contain()
        wet = self._cells(True)
        extra = self._fill() - 1
        deep = wet.copy()
        for a in AXES:
            deep[HIGH[a]] &= wet[LOW[a]] | (self.slip[a][INNER[a]] == 0)
            deep[LOW[a]] &= wet[HIGH[a]] | (self.slip[a][INNER[a]] == 0)
        deep[:, :, -1] = False
        extra = np.where(deep, np.clip(extra, np.where(self.solid_share > 1e-9, -0.2, -0.5), 0.5), np.clip(extra, 0, 0.5))
        jump = self._solve(wet, extra, 1e-2, open_faces=self.slip)
        touch = self._touch(wet)

        def shift(a):
            w = self.slip[a]
            d = _spread(np.where(w > 0, -jump[a], 0), (touch[a] & (w > 0)) | (w == 0), 1).ravel()
            return _gather(_corners(self._at(a), self.faces[a]), d)[0]

        self.x += self.h * np.clip(np.stack(_each(shift), 1), -0.5, 0.5)

    def _contain(self):
        tiny = 1e-3 * self.h
        if self.phi is not None:
            at = self._at(None)
            d = _gather(_corners(at, self.n), self.phi.ravel())[0]
            near = np.nonzero(d < 0.02 * self.h)[0]
            if len(near):
                grad = np.zeros((len(near), 3))
                for a in AXES:
                    e = np.zeros(3)
                    e[a] = 0.5
                    hi, lo = (_gather(_corners(at[near] + s * e, self.n), self.phi.ravel())[0] for s in (1, -1))
                    grad[:, a] = hi - lo
                size = np.linalg.norm(grad, axis=1, keepdims=True)
                grad /= np.maximum(size, 1e-9)
                self.x[near] += (0.02 * self.h - d[near])[:, None] * grad
                # Contact stops the speed too, or a resting drop stores up gravity and bursts away later.
                push = np.stack(_gather(_corners(at[near], self.n), *(c.ravel() for c in self.speed)), 1)
                into = np.minimum(((self.v[near] - push) * grad).sum(1), 0)
                self.v[near] -= into[:, None] * grad
        out = self.x[:, 2] >= self.size[2]
        if self.open:
            out |= ((self.x[:, :2] < 0) | (self.x[:, :2] > self.size[:2])).any(1)
        if out.any():
            self.left += int(out.sum())
            self.x, self.v, self.id = self.x[~out], self.v[~out], self.id[~out]
            self.was = self.was[~out]
        x = np.clip(self.x, tiny, self.size - tiny)
        self.v = np.where(x > self.x, np.maximum(self.v, 0), np.where(x < self.x, np.minimum(self.v, 0), self.v))
        self.x = x

    def pace(self, dt, extra=0.0):
        """Steps needed so nothing crosses more than 1.5 cells at once."""
        fast = max(np.abs(self.v).max() if len(self.v) else 0, extra) + np.abs(self.g).max() * dt
        return int(np.clip(np.ceil(fast * dt / (1.5 * self.h)), 1, 40))


class Whitewater:
    """Spray, foam and bubbles that ride on a Liquid and never push it.

    After Ihmsen and others, "Unified spray, foam and air bubbles for particle-based
    fluids" (2012): they are born where fast liquid mixes (particles in one cell going
    different ways) or a surface breaks up, and what each one is follows from the
    liquid around it at that moment. Spray flies, foam floats along and fades,
    bubbles are carried and rise.
    """
    SPRAY, FOAM, BUBBLE = 1, 2, 3

    def __init__(self, sim, amount, seconds, most, seed=0):
        self.sim, self.amount, self.seconds, self.most = sim, amount, seconds, most
        self.rng = np.random.default_rng([seed, 7])
        self.x, self.v = np.zeros((0, 3)), np.zeros((0, 3))
        self.id, self.life = np.zeros(0, np.int64), np.zeros(0)
        self.born = 0

    def kinds(self, fill=None):
        """What each one is now: little liquid around it is spray, all liquid is a bubble, between is foam."""
        s = self.sim
        fill = s._fill() if fill is None else fill
        share = _gather(_corners(s._at(None, self.x), s.n), fill.ravel())[0]
        return np.where(share < 0.15, self.SPRAY, np.where(share > 0.8, self.BUBBLE, self.FOAM))

    def step(self, dt):
        s = self.sim
        size = int(np.prod(s.n))
        fill = s._fill()
        if len(s.x):
            here = list(_corners(s._at(None), s.n))
            m = _splat(here, None, size)
            some = np.maximum(m, 1e-9)
            flow = [_splat(here, s.v[:, a], size) / some for a in AXES]
            spread = np.sqrt(sum(np.maximum(_splat(here, s.v[:, a] ** 2, size) / some - flow[a] ** 2, 0) for a in AXES))
        else:
            m, flow, spread = np.zeros(size), [np.zeros(size)] * 3, np.zeros(size)
        if len(self.x):
            kind = self.kinds(fill)
            at = _corners(s._at(None, self.x), s.n)
            near = np.stack(_gather(at, *flow), 1)
            g = np.linalg.norm(s.g)
            fly, foam, bubble = kind == self.SPRAY, kind == self.FOAM, kind == self.BUBBLE
            self.v[fly] += s.g * dt
            self.v[foam] = near[foam]
            # A small bubble soon has the speed of the water around it plus its own rise, about 0.25 m/s.
            rise = -s.g / max(g, 1e-9) * 0.25 * (g > 0)
            self.v[bubble] += (near[bubble] + rise - self.v[bubble]) * min(1.0, 12 * dt)
            self.x = self.x + self.v * dt
            self.life = self.life - dt * np.where(foam, 1.0, 0.25)
            self._tidy()
        room = self.most - len(self.x)
        if not len(s.x) or room <= 0:
            return
        here = _corners(s._at(None), s.n)
        mixing = _gather(here, spread)[0]
        speed = np.linalg.norm(s.v, axis=1)
        # Below these speeds water stays clear; well above them it is white. Froude-like: small scenes foam at smaller speeds.
        scale = np.sqrt(max(np.linalg.norm(s.g), 1.0) * s.h)
        rate = np.clip((mixing - 0.5 * scale) / (2.5 * scale), 0, 1) * np.clip((speed - 1.5 * scale) / (4 * scale), 0, 1)
        want = rate * self.amount * 120 * dt
        k = np.floor(want + self.rng.random(len(want))).astype(np.int64)
        src = np.repeat(np.arange(len(k)), k)
        if len(src) > room:
            src = src[np.sort(self.rng.permutation(len(src))[:room])]
        n = len(src)
        self.x = np.vstack((self.x, s.x[src] + self.rng.uniform(-0.5, 0.5, (n, 3)) * s.h))
        self.v = np.vstack((self.v, s.v[src] * self.rng.uniform(0.85, 1.15, (n, 1)) + self.rng.normal(0, 1, (n, 3)) * 0.35 * mixing[src][:, None]))
        self.id = np.concatenate((self.id, np.arange(self.born, self.born + n)))
        self.life = np.concatenate((self.life, self.seconds * self.rng.uniform(0.4, 1.0, n)))
        self.born += n
        self._tidy()

    def _tidy(self):
        """Keep them out of solids and inside the box; drop what faded or flew off."""
        s = self.sim
        if s.phi is not None and len(self.x):
            at = s._at(None, self.x)
            d = _gather(_corners(at, s.n), s.phi.ravel())[0]
            near = np.nonzero(d < 0)[0]
            if len(near):
                grad = np.zeros((len(near), 3))
                for a in AXES:
                    e = np.zeros(3)
                    e[a] = 0.5
                    hi, lo = (_gather(_corners(at[near] + q * e, s.n), s.phi.ravel())[0] for q in (1, -1))
                    grad[:, a] = hi - lo
                grad /= np.maximum(np.linalg.norm(grad, axis=1, keepdims=True), 1e-9)
                self.x[near] -= d[near][:, None] * grad
                self.v[near] -= np.minimum((self.v[near] * grad).sum(1), 0)[:, None] * grad
        keep = (self.life > 0) & (self.x[:, 2] < s.size[2])
        if s.open:
            keep &= ((self.x[:, :2] > 0) & (self.x[:, :2] < s.size[:2])).all(1)
        self.x, self.v, self.id, self.life = self.x[keep], self.v[keep], self.id[keep], self.life[keep]
        x = np.clip(self.x, 1e-3 * s.h, s.size - 1e-3 * s.h)
        self.v = np.where(x == self.x, self.v, 0)
        self.x = x
