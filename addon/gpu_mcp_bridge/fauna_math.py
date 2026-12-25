"""Where the animals of an editable world go. numpy only.

Every animal has a closed way and a table of what it does over one round of time: how far along it is, how it tips and
banks, how its wings are held and how often it has beaten them. A pose is read from those by the time alone, so any frame
can be opened first, and two animals can be measured against each other over the whole round before anything is made."""

import math

import numpy as np

from . import editable_math as M

VERSION = 1
RATE = 8  # moments kept per second
G = 9.81
KINDS = ("fish", "bird")
SIZES = {"fish": 0.5, "bird": 0.4}
FAT = 0.24  # how thick a fish is for its length, with its fins
ALONG = np.array([0.42, 0.2, -0.02, -0.24, -0.46])  # places on a fish measured against others, for its length


def speed_of(a, size):
    return a["speed"] or (0.75 * math.sqrt(size) if a["kind"] == "fish" else 8.5 * math.sqrt(size))


def pace(size):
    """Wing beats a second: small birds beat faster."""
    return 3.0 * size ** -0.6


# ---------------------------------------------------------------- closed lines

def ring_smooth(v, sigma):
    """A closed row of values, blurred over sigma samples."""
    v = np.asarray(v, float)
    if sigma <= 0:
        return v.copy()
    n = len(v)
    f = np.exp(-2 * (math.pi * sigma * np.fft.rfftfreq(n)) ** 2)
    return np.fft.irfft(np.fft.rfft(v, axis=0) * (f[:, None] if v.ndim == 2 else f), n, axis=0)


def even(p, n):
    """A closed line as n + 1 points at equal steps, the last on the first, and its length."""
    q = np.vstack([p, p[:1]])
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(q, axis=0), axis=1))]
    t = np.linspace(0, s[-1], n + 1)
    out = np.column_stack([np.interp(t, s, q[:, k]) for k in range(q.shape[1])])
    out[-1] = out[0]
    return out, float(s[-1])


def bend(p):
    """How sharply a closed line of equal steps turns at each point, per metre, seen from above; left is positive."""
    d = np.diff(p[:, :2], axis=0)
    d = np.vstack([d[-1:], d])
    a = np.arctan2(d[:, 1], d[:, 0])
    turn = (np.roll(a[1:], -1) - a[1:] + math.pi) % math.tau - math.pi
    step = np.maximum(np.linalg.norm(d[1:], axis=1), 1e-9)
    k = np.roll(turn / step, 1)
    return np.r_[k, k[0]]


def at(p, length, s):
    """Places on an even closed line after s metres."""
    n = len(p) - 1
    u = np.mod(np.asarray(s, float) / length, 1.0) * n
    i = np.minimum(u.astype(int), n - 1)
    f = (u - i)[..., None]
    return p[i] * (1 - f) + p[i + 1] * f


def wander(rng, n, waves=4):
    """A smooth closed row from about -1 to 1."""
    t = np.arange(n) / n * math.tau
    out = sum(rng.normal() / k ** 0.7 * np.sin(k * t + rng.uniform(0, math.tau)) for k in range(1, waves + 1))
    return out / max(np.abs(out).max(), 1e-9)


# ---------------------------------------------------------------- grids

def grow(g, cells, least=False):
    """Each value becomes the largest (or the smallest) within so many cells."""
    f = np.minimum if least else np.maximum
    for _ in range(int(cells)):
        h = g.copy()
        h[1:] = f(h[1:], g[:-1])
        h[:-1] = f(h[:-1], g[1:])
        g = h.copy()
        g[:, 1:] = f(g[:, 1:], h[:, :-1])
        g[:, :-1] = f(g[:, :-1], h[:, 1:])
    return g


def inner(mask, cell, most):
    """About how far each place of a mask is from its edge, in metres, up to most."""
    out, m, k = np.zeros(mask.shape), mask.copy(), 0
    m[[0, -1]] = m[:, [0, -1]] = False
    while m.any() and k * cell < most:
        out += m * cell
        cross = m[1:-1, 1:-1] & m[:-2, 1:-1] & m[2:, 1:-1] & m[1:-1, :-2] & m[1:-1, 2:]
        if k % 2:
            cross &= m[:-2, :-2] & m[2:, 2:] & m[:-2, 2:] & m[2:, :-2]
        m = np.zeros_like(m)
        m[1:-1, 1:-1] = cross
        k += 1
    return out


def reach_of(mask, seed):
    """The places of a mask that hang together with one of them, and the step before each."""
    n = mask.shape[1]
    flat = mask.ravel()
    before = np.full(flat.shape, -1, np.int64)
    before[seed] = seed
    edge = np.array([seed])
    while len(edge):
        fresh = []
        for d in (1, -1, n, -n, n + 1, n - 1, -n + 1, -n - 1):
            q = edge + d
            ok = (q >= 0) & (q < len(flat))
            q, e = q[ok], edge[ok]
            ok = flat[q] & (before[q] < 0) & (np.abs(q % n - e % n) <= 1)
            q, first = np.unique(q[ok], return_index=True)
            before[q] = e[ok][first]
            fresh.append(q)
        edge = np.concatenate(fresh)
    return before


# ---------------------------------------------------------------- fish

class Water:
    """Where a fish of one size has room, on the grid of the ground."""

    def __init__(self, land, top, size, blocked, near=None, reach=None):
        c = land.cell
        level = np.where(np.isfinite(top), top, np.nan)
        for _ in range(3):  # carried a little over the shore, so it can be read between two points
            wide = np.pad(level, 1, constant_values=np.nan)
            out = np.stack([wide[1:-1, 1:-1], wide[:-2, 1:-1], wide[2:, 1:-1], wide[1:-1, :-2], wide[1:-1, 2:]])
            with np.errstate(all="ignore"):
                m = np.where(np.isnan(out).all(0), np.nan, np.nanmax(np.where(np.isnan(out), -np.inf, out), 0))
            level = np.where(np.isnan(level), m, level)
        self.land, self.size = land, size
        self.level = np.nan_to_num(level, nan=-1e6)
        self.bed = grow(np.where(blocked, 1e6, land.z), max(1, math.ceil(0.3 * size / c)))
        self.deep = np.where(np.isfinite(top), self.level - land.z, 0.0)
        self.need = 0.42 * size
        ok = np.isfinite(top) & (self.level - self.bed > self.need) & (land.shore < -0.2 * size)
        if near is not None and reach is not None:
            x = land.x0 + np.arange(land.n) * c
            y = land.y0 + np.arange(land.n) * c
            ok &= np.hypot(x[None] - near[0], y[:, None] - near[1]) <= reach
        self.room = inner(ok, c, 40 * size)
        self.ok = ok
        self.cells = np.zeros(0, int)
        if ok.any():
            if near is None:
                seed = int(self.room.argmax())
            else:
                j, i = np.nonzero(ok)
                k = np.hypot(land.x0 + i * c - near[0], land.y0 + j * c - near[1]).argmin()
                seed = int(j[k] * land.n + i[k])
            self.before = reach_of(ok, seed)
            self.cells = np.flatnonzero(self.before >= 0)
            self.ok = (self.before >= 0).reshape(ok.shape)
            self.room = np.where(self.ok, self.room, 0)
        gy, gx = np.gradient(_blur(self.room, 2))
        self.push = gx / c, gy / c
        self.steps = {}

    def xy(self, cell):
        n = self.land.n
        return np.column_stack([self.land.x0 + (cell % n) * self.land.cell, self.land.y0 + (cell // n) * self.land.cell])

    def way(self, a, b):
        """Cells from a to b through the water."""
        if b not in self.steps:
            self.steps[b] = reach_of(self.ok, b)
        out = [a]
        while out[-1] != b:
            out.append(int(self.steps[b][out[-1]]))
        return np.array(out)


def _blur(g, times):
    for _ in range(times):
        p = np.pad(g, 1, mode="edge")
        g = (p[1:-1, 1:-1] * 2 + p[:-2, 1:-1] + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:]) / 6
    return g


def _round_way(w, rng):
    """A bent ring in open water."""
    L, room = w.size, w.room.ravel()[w.cells]
    wide = np.flatnonzero(room > 1.1 * L)
    if not len(wide):
        return None
    k = w.cells[rng.choice(wide)]
    far = float(w.room.ravel()[k])
    r = rng.uniform(max(0.9 * L, 0.35 * far), max(far, 1.0 * L)) * 0.95
    a = np.arange(128) / 128 * math.tau
    rr = r * (1 + 0.18 * wander(rng, 128, 3))
    turn, flat = rng.uniform(0, math.tau), rng.uniform(0.65, 1.0)
    x, y = rr * np.cos(a), rr * np.sin(a) * flat
    p = w.xy(np.array([k])) + np.column_stack([x * math.cos(turn) - y * math.sin(turn), x * math.sin(turn) + y * math.cos(turn)])
    return p[::-1] if rng.random() < 0.5 else p


def _long_way(w, rng, stops):
    """There and back through the water, keeping to one side."""
    n = min(len(stops), int(rng.integers(2, 5)))
    pick = rng.choice(stops, n, replace=False)
    cells = np.concatenate([w.way(int(a), int(b))[:-1] for a, b in zip(pick, np.roll(pick, -1))])
    if len(cells) < 8:
        return None
    p, length = even(w.xy(cells), max(64, min(1024, int(len(cells)))))
    p = p[:-1]
    step = length / len(p)
    p = ring_smooth(p, 0.8 * w.size / step)
    d = np.roll(p, -1, 0) - np.roll(p, 1, 0)
    d /= np.maximum(np.linalg.norm(d, axis=1), 1e-9)[:, None]
    side = np.minimum(0.55 * w.land.at(w.room, *p.T), 1.6 * w.size) * rng.uniform(0.6, 1.0)
    return p + np.column_stack([d[:, 1], -d[:, 0]]) * side[:, None]


def fish_way(w, rng, stops, n, tries=12):
    """One closed way with room for the whole body all along, or None."""
    L = w.size
    for _ in range(tries):
        p = _round_way(w, rng) if rng.random() < 0.55 else _long_way(w, rng, stops)
        if p is None:
            continue
        for _k in range(24):  # away from the banks, and round
            p, length = even(p, 160)
            p = p[:-1]
            if length < 4 * L:
                break
            tight = np.clip(0.55 * L - w.land.at(w.room, *p.T), 0, None)
            gx, gy = (w.land.at(g, *p.T) for g in w.push)
            p = ring_smooth(p + np.column_stack([gx, gy]) * tight[:, None], 0.12 * L / (length / 160))
        p, length = even(p, n)
        if not 4 * L < length < 1e4:
            continue
        soft = ring_smooth(p[:-1], 0.25 * L / (length / n))
        p, length = even(soft, n)
        if np.abs(ring_smooth(bend(p)[:-1], 0.15 * L / (length / n))).max() > 1 / (0.62 * L):
            continue
        z = _depths(w, rng, p, length)
        if z is None:
            continue
        got, length = even(np.column_stack([p, z])[:-1], n)
        return got, length
    return None


def _depths(w, rng, p, length):
    L, n = w.size, len(p) - 1
    if w.land.at(w.ok.astype(float), *p.T).min() < 0.999:
        return None
    level, bed = w.land.at(w.level, *p.T), w.land.at(w.bed, *p.T)
    lo, hi = bed + 0.17 * L, level - 0.21 * L
    step = length / n
    k = max(1, int(0.6 * L / step))
    for j in range(-k, k + 1, max(1, k // 4)):  # the whole body has to fit, not only its middle
        lo, hi = np.maximum(lo, np.roll(bed[:-1], j)[np.r_[:n, 0]] + 0.17 * L), np.minimum(hi, np.roll(level[:-1], j)[np.r_[:n, 0]] - 0.21 * L)
    if (hi - lo).min() < 0:
        return None
    share = np.clip(rng.uniform(0.3, 0.85) + 0.3 * wander(rng, n, 3), 0.05, 0.95)
    for _ in range(int(rng.integers(0, 3))):  # up to the surface for something to eat
        d = np.abs((np.arange(n) - rng.integers(n) + n / 2) % n - n / 2) * step
        share = np.maximum(share, 1 - np.clip(d / (2.5 * L), 0, 1) ** 2 * 1.0)
    z = lo[:-1] + (hi - lo)[:-1] * share
    for _ in range(40):
        z = np.clip(ring_smooth(z, 0.5 * L / step), lo[:-1], hi[:-1])
    if np.abs(np.diff(np.r_[z, z[:1]])).max() / step > 0.5:
        return None
    return np.r_[z, z[:1]]


def fish_table(rng, size, length, speed, n, seconds, together):
    """How far a fish is at each moment of a round. together: all of them rest when the round begins."""
    laps = max(1, round(speed * seconds / length))
    v = 1 + 0.45 * wander(rng, n, 5)
    if together:
        t = np.arange(n) / n * seconds
        v = v * M.smooth(0, 1.5, np.minimum(t, seconds - t))
    run = np.r_[0, np.cumsum(v)]
    run *= laps * length / run[-1]
    if not together:
        run += rng.uniform(0, length)
    beats = np.r_[0, np.cumsum(0.35 * seconds / n + v / v.mean() * laps * length / n / (0.65 * size))]
    beats *= max(1, round(beats[-1])) / beats[-1]
    zero = np.zeros(n + 1)
    hard = np.clip(np.r_[v, v[0]] / max(v.mean(), 1e-9), 0, 1.6) * 0.6 + 0.4
    return {"run": run, "tip": zero, "bank": zero, "fold": zero, "legs": zero, "beat": hard, "count": beats + rng.uniform(0, 1), "look": zero, "bow": zero}


def fish_body(p, length, run, size):
    return at(p, length, run[:, None] + ALONG[None] * size)


# ---------------------------------------------------------------- birds

class Air:
    """What stands on the land, so that a bird flies over it."""

    def __init__(self, land, tops, size):
        self.land, self.size = land, size
        self.near = grow(tops, max(1, math.ceil(0.55 * size / land.cell)))
        self.tops = tops


def bird_way(air, rng, spot, home, reach, high, speed, n, lead=None, slot=(0.0, 0.0)):
    """A closed flight that begins and ends on a spot in the same direction, or None. lead: the flight of the first of a flock."""
    S, land = air.size, air.land
    m = 720
    u = np.arange(m) / m
    out = M.smooth(0, 0.22, np.minimum(u, 1 - u))  # 0 on the spot, 1 well away
    if lead is None:
        least = max(speed ** 2 / (G * 1.0), 2.2 * S)
        most = max(min(reach, land.size / 2) * 0.75, least * 1.02)
        R = rng.uniform(least, max(most, least * 1.05))
        laps = int(rng.integers(1, 3))
        b = rng.uniform(0, math.tau)
        way = 1 if rng.random() < 0.5 else -1
        a = b + math.pi + way * u * math.tau * laps
        r = R * (1 + 0.28 * wander(rng, m, 2 + laps) * out)
        c = spot[:2] + R * np.array([math.cos(b), math.sin(b)])
        drift = (np.asarray(home) - c) * rng.uniform(0.2, 0.9)
        p = c + np.column_stack([np.cos(a), np.sin(a)]) * r[:, None] + drift * out[:, None]
    else:
        q, _ = even(lead["xy"], m)
        d = np.roll(q[:-1], -1, 0) - np.roll(q[:-1], 1, 0)
        d /= np.maximum(np.linalg.norm(d, axis=1), 1e-9)[:, None]
        p = q[:-1] + (np.asarray(spot[:2]) - lead["spot"][:2]) * (1 - out[:, None]) + np.column_stack([-d[:, 1], d[:, 0]]) * (slot[0] * out)[:, None]
    p, length = even(p, n)
    step = length / n
    if lead is None and speed * 3 > length:
        return None
    edge = S
    if not land.inside(*(p - edge).T).all() or not land.inside(*(p + edge).T).all() or np.hypot(*(p - np.asarray(home)).T).max() > max(reach, np.hypot(*(spot[:2] - np.asarray(home))) + S):
        return None
    if np.abs(ring_smooth(bend(p)[:-1], 0.3 * S / step)).max() * speed ** 2 / G > 2.4:
        return None
    s = np.linspace(0, length, n + 1)
    off = np.hypot(*(p - spot[:2]).T)
    tops = land.at(air.near, *p.T)
    by = off < 1.3 * S
    if tops[by].max(initial=-np.inf) > spot[2] + 0.12 * S + 0.1:
        return None
    need = np.where(by, spot[2] + np.minimum(0.45 * np.minimum(s, length - s), 0.6 * S), tops + 0.6 * S)
    climb = spot[2] + np.minimum(0.6 * s, 0.5 * (length - s))
    if (need > climb + 1e-6).any():
        return None
    if lead is None:
        want = spot[2] + high * np.interp(np.linspace(0, 1, n + 1), u, out, period=1) * (1 + 0.25 * np.r_[wander(rng, n, 3), 0])
    else:
        want = np.interp(np.linspace(0, 1, n + 1), np.linspace(0, 1, len(lead["z"])), lead["z"]) - lead["spot"][2] + spot[2] + slot[1]
    floor = need.copy()
    for k in range(1, n):  # it has to begin its climb early enough
        floor[k] = max(floor[k], floor[k - 1] - 0.5 * step)
    for k in range(n - 1, 0, -1):
        floor[k] = max(floor[k], floor[k + 1] - 0.6 * step)
    if (floor > climb + 0.05 * S).any():
        return None
    z = np.minimum(np.maximum(want, floor), climb)
    soft = np.minimum(np.minimum(s, length - s) / (2 * S), 1)
    for _ in range(3):
        z = np.maximum(z + (ring_smooth(z[:-1], 0.9 * S / step)[np.r_[:n, 0]] - z) * soft, np.minimum(floor, z))
    z[0] = z[-1] = spot[2]
    if (z < need - 0.2 * S).any():
        return None
    return {"xy": p[:-1], "z": z, "p": np.column_stack([p, z]), "length": length, "spot": np.asarray(spot, float)}


def flight_time(length, speed):
    """Moments of a flight, for even steps along it: it springs off, and slows down to land."""
    s = np.linspace(0, length, 4001)
    v = np.minimum(speed, np.minimum(np.sqrt(2 * 5.0 * s) + 0.6, np.sqrt(2 * 3.0 * (length - s)) + 0.12))
    v = np.minimum(v, np.where(length - s < 0.12, 0.12 + 6 * (length - s), v))
    mid = (s[1:] - s[:-1]) / ((v[1:] + v[:-1]) / 2)
    return s, np.r_[0, np.cumsum(mid)], v


def bird_table(rng, way, size, speed, n, seconds, begin, moments=None):
    """What a bird does at each moment of a round. It sits on its spot from the end of its flight until begin of the next round."""
    length, p = way["length"], way["p"]
    s, t, _v = flight_time(length, speed) if moments is None else moments
    last = begin + t[-1]
    now = np.arange(n + 1) / n * seconds
    run = np.interp(now, begin + t, s)
    steps = len(p) - 1
    d3 = np.diff(p, axis=0)
    slope = d3[:, 2] / np.maximum(np.linalg.norm(d3[:, :2], axis=1), 1e-9)
    slope = ring_smooth(slope, 1.0 * size / (length / steps))
    turn = ring_smooth(bend(p)[:-1], 1.0 * size / (length / steps))
    u = np.minimum((run / length * steps).astype(int), steps - 1)
    v = np.gradient(run, now)
    v = np.convolve(np.pad(v, 2, mode="edge"), np.ones(5) / 5, "valid")
    air = np.clip(np.minimum((now - begin) / 0.35, (last - now) / 0.35), 0, 1)
    slow = np.clip(1 - v / speed, 0, 1)
    tip = (np.arctan(slope[u]) * 0.6 + 0.75 * slow ** 2) * air
    bank = np.clip(np.arctan(v ** 2 * turn[u] / G), -1.0, 1.0) * air
    work = np.clip(0.75 + 2.2 * slope[u] + 1.2 * slow, 0, 1.25)
    sail = wander(rng, n, 9)[np.r_[:n, 0]] > 0.15
    calm = (run > 5 * size + 2) & (length - run > 6 * size + 3) & (slope[u] < 0.05)
    beat = np.where(sail & calm, 0.05, work)
    k = max(1, round(0.4 * n / seconds))
    beat = np.convolve(np.pad(beat, k, mode="edge"), np.ones(2 * k + 1) / (2 * k + 1), "valid") * np.clip(np.minimum((now - begin) / 0.12 + 0.3, (last - now) / 0.2 + 0.4), 0, 1)
    fold = 1 - M.smooth(begin - 0.3, begin - 0.02, now) * (1 - M.smooth(last + 0.05, last + 0.6, now))
    legs = 1 - M.smooth(begin + 0.12, begin + 0.7, now) * (1 - M.smooth(last - 0.9, last - 0.15, now))
    beats = np.r_[0, np.cumsum(np.where((now[1:] > begin - 0.3) & (now[1:] < last + 0.6), pace(size) * seconds / n, 0))]
    beats *= max(1, round(beats[-1])) / max(beats[-1], 1e-9)
    look, bow, q = np.zeros(n + 1), np.zeros(n + 1), 0.0
    still = np.flatnonzero((now < begin - 0.6) | (now > last + 0.9))
    if len(still):
        k = still[0]
        while k <= n:
            m = min(n + 1, k + int(rng.uniform(0.5, 2.5) * n / seconds) + 1)
            look[k:m] = rng.uniform(-1.1, 1.1)
            if rng.random() < 0.25:
                bow[k:min(m, k + max(2, int(0.5 * n / seconds)))] = 1.0
            k = m
        calm = np.isin(np.arange(n + 1), still)
        look, bow = look * calm, bow * calm
        k = max(1, round(0.12 * n / seconds))
        look, bow = (np.convolve(np.pad(x, k, mode="wrap"), np.ones(2 * k + 1) / (2 * k + 1), "valid") for x in (look, bow))
        look[-1], bow[-1] = look[0], bow[0]
    return {"run": run, "tip": tip, "bank": bank, "fold": fold, "legs": legs, "beat": beat, "count": beats, "look": look, "bow": bow}


def rolled(table, k):
    """The same round begun at another moment."""
    n = len(table["run"]) - 1
    k %= n
    out = {}
    for name, v in table.items():
        total = v[-1] - v[0] if name in ("run", "count") else 0.0
        long = np.r_[v[:-1], v + total]
        out[name] = long[k:k + n + 1] - (v[0] if name == "count" else 0)
    return out


# ---------------------------------------------------------------- keeping apart

def swept(p, length, most, lift=0.0):
    """All the places an animal ever passes: points of its way, and how far around them it reaches."""
    n = len(p) - 1
    skip = max(1, int(0.5 * most / (length / n)))
    return p[:-1:skip] + [0, 0, lift], most + skip * length / n / 2


def closest(a, b, same):
    """How near two moving bodies come, less what they need. Each is [moment, place on the body, xyz], [moment] of sizes, and what `swept` gives.

    same: they keep the same time. Otherwise all the places of one are held against all the places of the other."""
    (pa, ra, sa), (pb, rb, sb) = a, b
    if same:
        lo, hi = pa.min((0, 1)), pa.max((0, 1))
        far = np.maximum(np.maximum(pb.min((0, 1)) - hi, lo - pb.max((0, 1))), 0)
        if np.linalg.norm(far) > ra.max() + rb.max():
            return float(np.linalg.norm(far) - ra.max() - rb.max())
        d = np.sqrt(((pa[:, :, None] - pb[:, None]) ** 2).sum(-1)).min((1, 2)) - ra - rb
        return float(d.min())
    (qa, wa), (qb, wb) = sa, sb
    need = wa + wb
    near = lambda q, r: q[((q > r.min(0) - need) & (q < r.max(0) + need)).all(1)]
    qa = near(qa, qb)
    qb = near(qb, qa) if len(qa) else qb[:0]
    if not len(qb):
        return need  # further apart than they need
    return min(float(np.sqrt(((part[:, None] - qb[None]) ** 2).sum(-1)).min()) for part in np.array_split(qa, len(qa) // 256 + 1)) - need
