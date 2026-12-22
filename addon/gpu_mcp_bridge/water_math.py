"""Linear water waves on a rectangular tank, solved exactly in time.

Each cosine mode is a harmonic oscillator with the gravity-capillary dispersion
relation w^2 = (g k + s/rho k^3) tanh(k h), so a time step of any length is
exact and never blows up. Bodies push the surface through the volume they
displace, so the mean level follows Archimedes. NumPy only, no Blender, no
randomness: the same input gives the same bytes.
"""

import math

import numpy as np

G = 9.81
SURFACE_TENSION = 0.0728  # N/m, clean water at 20 C
RHO = 998.0
NU = 1.0e-6  # m^2/s
STEEPEST = 0.5  # slope at which a wave breaks (the sharpest steady crest is 0.577)


def omega(k, depth, g=G):
    k = np.asarray(k, dtype=np.float64)
    return np.sqrt((g * k + SURFACE_TENSION / RHO * k ** 3) * np.tanh(np.minimum(k * depth, 50.0)))


class Tank:
    """Surface height on nx by ny nodes; the outer nodes sit on the walls."""

    def __init__(self, nx, ny, lx, ly, depth, dt, calm=0.0, open_edges=False, g=G):
        self.nx, self.ny, self.dt = nx, ny, dt
        self.dx, self.dy = lx / (nx - 1), ly / (ny - 1)
        kx = np.pi * np.fft.fftfreq(2 * (nx - 1), 1 / (2 * (nx - 1))) / lx
        ky = np.pi * np.arange(ny) / ly
        self.k = np.hypot(kx[:, None], ky[None, :])
        self.w = omega(self.k, depth, g)
        self.damp = np.exp(-(calm + 2 * NU * self.k ** 2) * dt)
        self.damp[0, 0] = 1.0  # water does not vanish
        self.cos = np.cos(self.w * dt)
        # sin(w t) / w and (1 - cos(w t)) / w^2, both finite at w = 0
        self.sinc = dt * np.sinc(self.w * dt / np.pi)
        # A body's edge is sharper than the grid can carry; round it off by about a cell.
        self.soft = np.exp(-1.2 * (self.k * max(self.dx, self.dy)) ** 2)
        self.eta = np.zeros_like(self.k, dtype=np.complex128)
        self.vel = np.zeros_like(self.eta)
        self.source = np.zeros_like(self.eta)
        self.broke = 0  # steps on which waves broke
        self.edge = None
        if open_edges:
            def ramp(n):
                m = max(2, n // 8)
                d = np.minimum(np.arange(n), np.arange(n)[::-1])
                return np.clip(1 - d / m, 0, 1) ** 2
            a = np.maximum(ramp(nx)[:, None], ramp(ny)[None, :])
            c = math.sqrt(g * min(depth, 1e3) if depth < lx / 6 else g * lx / 12)
            self.edge = np.exp(-a * 6 * c / (max(2, nx // 8) * self.dx) * dt)

    def to_modes(self, f):
        e = np.concatenate([f, f[-2:0:-1]], axis=0)
        e = np.concatenate([e, e[:, -2:0:-1]], axis=1)
        return np.fft.rfft2(e)

    def to_grid(self, m):
        return np.fft.irfft2(m, s=(2 * (self.nx - 1), 2 * (self.ny - 1)))[: self.nx, : self.ny]

    def level(self):
        """How far the mean surface has moved."""
        return float(self.eta[0, 0].real) / (4 * (self.nx - 1) * (self.ny - 1))

    def displaced(self, bodies):
        """Modes of the water pushed up by bodies [(thickness grid, depth of its top)]."""
        s = np.zeros_like(self.eta)
        for thick, top in bodies:
            if thick is not None and thick.any():
                # The surface feels a body at depth d through exp(-k d).
                s += self.to_modes(thick) * self.soft * np.exp(-np.minimum(self.k * top, 50.0))
        return s

    def calm_breakers(self, f):
        """Let crests steeper than water can stand slump until they can. Moves water, never makes any."""
        lx, ly = STEEPEST * self.dx, STEEPEST * self.dy
        if np.abs(np.diff(f, axis=0)).max() <= lx * 1.05 and np.abs(np.diff(f, axis=1)).max() <= ly * 1.05:
            return None
        f = f.copy()
        for _ in range(400):
            worst = 0.0
            for axis, lim in ((0, lx), (1, ly)):
                g = f if axis == 0 else f.T
                d = np.diff(g, axis=0)
                over = np.sign(d) * np.maximum(np.abs(d) - lim, 0)
                worst = max(worst, float(np.abs(over).max()) / lim)
                flow = 0.25 * over
                gain = np.zeros_like(g)
                gain[:-1] += flow
                gain[1:] -= flow
                gain[[0, -1]] *= 2  # wall nodes stand for half a cell
                g += gain
            if worst < 0.05:
                break
        return f

    def step(self, bodies):
        """Advance dt while the displaced volume goes linearly to its new value."""
        new = self.displaced(bodies)
        r = (new - self.source) / self.dt
        self.source = new
        v = self.vel + r  # d(eta)/dt = vel + r, d(vel)/dt = -w^2 eta
        eta = self.eta * self.cos + v * self.sinc
        self.vel = (-self.eta * self.w ** 2 * self.sinc + v * self.cos - r) * self.damp
        self.eta = eta * self.damp
        out = self.to_grid(self.eta)
        calmer = self.calm_breakers(out)
        if calmer is not None:
            self.broke += 1
            keep, level = self.vel[0, 0], self.eta[0, 0]
            self.eta = self.to_modes(calmer)
            # A breaking crest turns its motion into foam and heat.
            self.vel = self.to_modes(self.to_grid(self.vel) * np.exp(-np.abs(calmer - out) / (0.1 * STEEPEST * self.dx)))
            self.vel[0, 0], self.eta[0, 0] = keep, level
        if self.edge is not None:
            level = self.eta[0, 0]
            self.eta = self.to_modes(self.to_grid(self.eta) * self.edge)
            self.vel = self.to_modes(self.to_grid(self.vel) * self.edge)
            self.eta[0, 0] = level
        return self.to_grid(self.eta)


def wind_waves(x, y, t, depth, height, length, direction, seed, g=G, count=32):
    """Travelling waves around one direction. height is four times the standard
    deviation, which is what sailors call significant wave height."""
    rng = np.random.Generator(np.random.PCG64(seed))
    lam = length * np.exp(rng.uniform(-0.9, 0.5, count))
    k = 2 * np.pi / lam
    a = lam / length * rng.uniform(0.5, 1.0, count)
    a *= height / 4 / math.sqrt(float((a ** 2).sum()) / 2)
    ang = direction + rng.normal(0, 0.45, count)
    ph = rng.uniform(0, 2 * np.pi, count)
    out = np.zeros_like(x)
    for i in range(count):
        out += a[i] * np.cos(k[i] * (np.cos(ang[i]) * x + np.sin(ang[i]) * y) - float(omega(k[i], depth, g)) * t + ph[i])
    return out
