"""Crowd movement in numpy: walkers and herds that avoid each other (ORCA), way
finding around obstacles, flocks, and the choice of clip and step for every
agent. No scene access: ops_crowd.py feeds it and stores the result.

Ground agents are discs. Each step every agent takes the velocity closest to the
one it wants among those that keep it clear of its neighbours for the next
seconds, with both sides giving way by half (van den Berg et al., "Reciprocal
n-body collision avoidance"). The linear programs run for all agents at once.
Whatever a crush still squeezes together is then pushed apart, so the paths that
come out never overlap unless there is no room, and that is measured.
"""

import heapq

import numpy as np
from mathutils import kdtree

EPS = 1e-7
AHEAD = 2.0  # seconds of warning before two paths would meet


def cross(a, b):
    return a[..., 0] * b[..., 1] - a[..., 1] * b[..., 0]


def norm(v):
    return np.sqrt(np.sum(v * v, -1))


def unit(v):
    n = norm(v)[..., None]
    return np.where(n > EPS, v / np.maximum(n, EPS), 0.0)


def turned(yaw, v):
    """Turn x, y offsets by yaw."""
    c, s = np.cos(yaw), np.sin(yaw)
    return np.stack([c * v[..., 0] - s * v[..., 1], s * v[..., 0] + c * v[..., 1]], -1)


# ------------------------------------------------------------- neighbours

def neighbours(P, k, reach):
    """The k nearest others within reach: indices and which of them are real."""
    N, dim = P.shape
    k = min(k, N - 1)
    if k < 1:
        return np.zeros((N, 1), int), np.zeros((N, 1), bool)
    pts = np.zeros((N, 3))
    pts[:, :dim] = P
    tree = kdtree.KDTree(N)
    for i, p in enumerate(pts.tolist()):
        tree.insert(p, i)
    tree.balance()
    who, far = np.zeros((N, k), int), np.full((N, k), np.inf)
    for i, p in enumerate(pts.tolist()):
        row = [(d, j) for _, j, d in tree.find_n(p, k + 1) if j != i][:k]
        who[i], far[i] = [j for _, j in row], [d for d, _ in row]
    return who, far < reach


def push_apart(P, r, who, live, rounds=4):
    """Separate overlapping discs or spheres, each side moving half of it."""
    rows = np.arange(len(P))[:, None]
    for _ in range(rounds):
        d = P[:, None] - P[who]
        dist = norm(d)
        need = np.where(live, r[:, None] + r[who] - dist, 0)
        if need.max() <= 1e-6:
            break
        away = np.where(dist[..., None] > EPS, d / np.maximum(dist, EPS)[..., None], 0)
        same = (dist <= EPS) & live
        if same.any():
            away[same, 0] = np.where((rows > who)[same], 1.0, -1.0)
        P = P + 0.5 * np.sum(np.maximum(need, 0)[..., None] * away, 1)
    return P


def tightest(P, r):
    """Smallest gap between any two agents at one moment; negative is overlap."""
    if len(P) < 2:
        return np.inf
    who, _ = neighbours(P, 8, np.inf)
    return float((norm(P[:, None] - P[who]) - r[:, None] - r[who]).min())


# ------------------------------------------------------------- obstacles

def hull(points):
    """Convex outline of 2D points, counter-clockwise."""
    pts = sorted(set(map(tuple, np.round(points, 5).tolist())))
    if len(pts) < 3:
        return None

    def half(seq):
        out = []
        for p in seq:
            while len(out) > 1 and (out[-1][0] - out[-2][0]) * (p[1] - out[-2][1]) - (out[-1][1] - out[-2][1]) * (p[0] - out[-2][0]) <= 1e-9:
                out.pop()
            out.append(p)
        return out[:-1]
    out = half(pts) + half(pts[::-1])
    return np.array(out) if len(out) > 2 else None


def wall_distance(P, poly):
    """Signed distance to a convex outline (or an Edge) and the direction out of it."""
    if isinstance(poly, Edge):
        return poly.distance(P)
    a, b = poly, np.roll(poly, -1, 0)
    e = b - a
    rel = P[:, None] - a
    t = np.clip(np.sum(rel * e, -1) / np.sum(e * e, -1), 0, 1)
    gap = rel - t[..., None] * e
    d = norm(gap)
    near = np.argmin(d, 1)
    rows = np.arange(len(P))
    out = unit(np.stack([e[:, 1], -e[:, 0]], -1))
    depth = np.sum(rel * out, -1)
    inside = np.all(depth <= 0, 1)
    side = np.argmax(depth, 1)
    n = np.where(((d[rows, near] > EPS) & ~inside)[:, None], unit(gap[rows, near]), out[side])
    return np.where(inside, depth[rows, side], d[rows, near]), n


def push_out(P, r, walls):
    for poly in walls:
        near = np.arange(len(P)) if isinstance(poly, Edge) else np.nonzero(np.all((P > poly.min(0) - r[:, None]) & (P < poly.max(0) + r[:, None]), 1))[0]
        if len(near):
            d, n = wall_distance(P[near], poly)
            P = P.copy()
            P[near] += np.maximum(r[near] - d, 0)[:, None] * n
    return P


# ------------------------------------------------------------- way finding

class Grid:
    """A walkable map. field() gives the shortest way to a goal from everywhere."""

    def __init__(self, lo, hi, walls, clear, most=220):
        self.lo = np.asarray(lo, float)
        span = np.asarray(hi, float) - self.lo
        self.cell = max(clear * 0.6, float(span.max()) / most)
        self.shape = tuple((np.ceil(span / self.cell).astype(int) + 1).tolist())
        ij = np.stack(np.meshgrid(*(np.arange(n) for n in self.shape), indexing="ij"), -1)
        self.points = self.lo + ij.reshape(-1, 2) * self.cell
        blocked = np.zeros(len(self.points), bool)
        for poly in walls:
            near = np.nonzero(np.all((self.points > poly.min(0) - clear) & (self.points < poly.max(0) + clear), 1))[0]
            if len(near):
                blocked[near] |= wall_distance(self.points[near], poly)[0] < clear
        self.blocked = blocked.reshape(self.shape)

    def at(self, P):
        ij = np.round((P - self.lo) / self.cell).astype(int)
        return tuple(np.clip(ij, 0, np.array(self.shape) - 1).T)

    def field(self, goal):
        """Travel distance to goal by fast marching, so paths are not tied to
        the grid's eight directions, and the direction to walk in."""
        w, h = self.shape
        T = [[np.inf] * h for _ in range(w)]
        shut = self.blocked.tolist()
        i, j = (int(x[0]) for x in self.at(np.asarray(goal, float)[None]))
        heap = [(0.0, i, j)]
        T[i][j] = 0.0
        done = [[False] * h for _ in range(w)]
        inf = np.inf
        while heap:
            t, i, j = heapq.heappop(heap)
            if done[i][j]:
                continue
            done[i][j] = True
            for x, y in ((i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)):
                if not (0 <= x < w and 0 <= y < h) or done[x][y] or shut[x][y]:
                    continue
                a = min(T[x - 1][y] if x else inf, T[x + 1][y] if x + 1 < w else inf)
                b = min(T[x][y - 1] if y else inf, T[x][y + 1] if y + 1 < h else inf)
                if a > b:
                    a, b = b, a
                new = a + 1 if b - a >= 1 else (a + b + (2 - (a - b) ** 2) ** 0.5) / 2
                if new < T[x][y]:
                    T[x][y] = new
                    heapq.heappush(heap, (new, x, y))
        T = np.array(T) * self.cell
        # walls look like high ground, so the way down leads around them
        full = T.copy()
        for _ in range(3):
            bad = ~np.isfinite(full)
            if not bad.any():
                break
            pad = np.pad(full, 1, constant_values=np.inf)
            low = np.min([pad[2:, 1:-1], pad[:-2, 1:-1], pad[1:-1, 2:], pad[1:-1, :-2]], 0)
            full[bad] = low[bad] + 2 * self.cell
        full[~np.isfinite(full)] = np.nanmax(np.where(np.isfinite(full), full, np.nan)) + 2 * self.cell
        way = -np.stack(np.gradient(full), -1)
        return T, unit(way)

    def read(self, way, P):
        """The direction field at each point."""
        return unit(self.blend(way, P))

    def blend(self, field, P):
        """Blend the four cells around each point."""
        q = np.clip((P - self.lo) / self.cell, 0, np.array(self.shape) - 1.001)
        i = q.astype(int)
        f = q - i
        out = 0
        for dx in (0, 1):
            for dy in (0, 1):
                w = np.abs(1 - dx - f[:, 0]) * np.abs(1 - dy - f[:, 1])
                out = out + w[:, None] * field[i[:, 0] + dx, i[:, 1] + dy]
        return out


class Edge:
    """Where the walkable ground ends (too steep, or no ground), for a grid whose
    blocked cells say so. Works like a wall of any shape."""

    def __init__(self, grid):
        self.grid, shut = grid, grid.blocked.ravel()
        d = np.full(len(shut), 1e3)
        for side, sign in ((shut, 1), (~shut, -1)):
            pts = grid.points[side]
            if not len(pts) or side.all():
                continue
            tree = kdtree.KDTree(len(pts))
            for i, p in enumerate(pts.tolist()):
                tree.insert((*p, 0), i)
            tree.balance()
            other = np.nonzero(~side)[0]
            d[other] = [sign * (tree.find((*p, 0))[2] - grid.cell / 2) for p in grid.points[other].tolist()]
        d = d.reshape(grid.shape)
        d = smooth_time(smooth_time(d, 0.7).T, 0.7).T
        self.map = np.concatenate([d[..., None], np.stack(np.gradient(d, grid.cell), -1)], -1)

    def distance(self, P):
        got = self.grid.blend(self.map, P)
        return got[:, 0], unit(got[:, 1:])


# ------------------------------------------------------------- reciprocal avoidance

def _on_line(D, Q, i, top, want, far):
    """Best velocity on line i that respects the lines before it."""
    d, q = D[:, i], Q[:, i]
    b = np.sum(q * d, -1)
    disc = b * b + top * top - np.sum(q * q, -1)
    ok = disc >= 0
    root = np.sqrt(np.maximum(disc, 0))
    lo, hi = -b - root, -b + root
    if i:
        den = cross(d[:, None], D[:, :i])
        num = cross(D[:, :i], q[:, None] - Q[:, :i])
        flat = np.abs(den) <= EPS
        ok &= ~np.any(flat & (num < 0), 1)
        t = num / np.where(flat, 1, den)
        hi = np.minimum(hi, np.where(~flat & (den > 0), t, np.inf).min(1))
        lo = np.maximum(lo, np.where(~flat & (den < 0), t, -np.inf).max(1))
        ok &= lo <= hi
    if far:
        s = np.where(np.sum(want * d, -1) > 0, hi, lo)
    else:
        s = np.maximum(np.minimum(np.sum((want - q) * d, -1), hi), lo)
    s = np.where(ok, s, 0)
    return q + s[:, None] * d, ok


def _best(D, Q, top, want, far=False):
    """Allowed velocity closest to want (or furthest along it), and the first
    line that could not be met (the line count when all were)."""
    M, K = D.shape[:2]
    size = norm(want)
    v = want * top[:, None] if far else want * np.minimum(1, top / np.maximum(size, EPS))[:, None]
    fail = np.full(M, K)
    for i in range(K):
        rows = np.nonzero((fail == K) & (cross(D[:, i], Q[:, i] - v) > 0))[0]
        if len(rows):
            new, ok = _on_line(D[rows], Q[rows], i, top[rows], want[rows], far)
            v[rows[ok]] = new[ok]
            fail[rows[~ok]] = i
    return v, fail


def _least_bad(D, Q, hard, top, v, fail):
    """No velocity satisfies everyone: break the promises to neighbours evenly
    and as little as possible, and never the first `hard` lines (walls)."""
    K = D.shape[1]
    worst = np.zeros(len(D))
    for i in range(hard, K):
        rows = np.nonzero((i >= fail) & (cross(D[:, i], Q[:, i] - v) > worst))[0]
        if not len(rows):
            continue
        d, q, Dj, Qj = D[rows, i][:, None], Q[rows, i][:, None], D[rows, hard:i], Q[rows, hard:i]
        det = cross(d, Dj)
        flat = np.abs(det) <= EPS
        same = flat & (np.sum(d * Dj, -1) > 0)
        mid = np.where(flat[..., None], (q + Qj) / 2, q + (cross(Dj, q - Qj) / np.where(flat, 1, det))[..., None] * d)
        way = unit(Dj - d)
        way[same], mid[same] = FREE
        lines = np.concatenate([D[rows, :hard], way], 1), np.concatenate([Q[rows, :hard], mid], 1)
        new, bad = _best(*lines, top[rows], np.stack([-d[:, 0, 1], d[:, 0, 0]], -1), True)
        ok = bad == lines[0].shape[1]
        v[rows[ok]] = new[ok]
        worst[rows] = cross(D[rows, i], Q[rows, i] - v[rows])
    return v


FREE = (np.array([1.0, 0.0]), np.array([0.0, -1e4]))  # a line that every velocity meets


def avoid(P, V, r, want, top, who, live, walls=(), dt=1 / 24, ahead=AHEAD, wall_ahead=0.4):
    """One reciprocal avoidance step: the new velocity of every agent."""
    N = len(P)
    p, v = P[who] - P[:, None], V[:, None] - V[who]
    R = r[:, None] + r[who]
    d2 = np.sum(p * p, -1)
    hit = d2 <= R * R
    tau = np.where(hit, dt, ahead)
    w = v - p / tau[..., None]
    wl, dot = norm(w), np.sum(w * p, -1)
    disc = hit | ((dot < 0) & (dot * dot > R * R * wl * wl))
    uw = np.where(wl[..., None] > EPS, w / np.maximum(wl, EPS)[..., None], unit(-p))
    leg = np.sqrt(np.maximum(d2 - R * R, 0))
    dd = np.maximum(d2, EPS)
    px, py = p[..., 0], p[..., 1]
    left = np.stack([px * leg - py * R, px * R + py * leg], -1) / dd[..., None]
    right = -np.stack([px * leg + py * R, -px * R + py * leg], -1) / dd[..., None]
    side = np.where((cross(p, w) > 0)[..., None], left, right)
    D = np.where(disc[..., None], np.stack([uw[..., 1], -uw[..., 0]], -1), side)
    u = np.where(disc[..., None], (R / tau - wl)[..., None] * uw, np.sum(v * side, -1)[..., None] * side - v)
    Q = V[:, None] + 0.5 * u
    D[~live], Q[~live] = FREE
    hard = min(len(walls), 3)
    if hard:
        gaps, outs = zip(*(wall_distance(P, poly) for poly in walls))
        gaps, outs = np.stack(gaps, 1) - r[:, None], np.stack(outs, 1)
        rows, near = np.arange(N)[:, None], np.argsort(gaps, 1)[:, :hard]
        g, n = gaps[rows, near], outs[rows, near]
        g = np.where(g < 0, np.maximum(g / wall_ahead, -0.5 * top[:, None]), g / wall_ahead)
        D = np.concatenate([np.stack([n[..., 1], -n[..., 0]], -1), D], 1)
        Q = np.concatenate([-n * np.minimum(g, 100)[..., None], Q], 1)
    new, fail = _best(D, Q, top, want)
    stuck = np.nonzero(fail < D.shape[1])[0]
    if len(stuck):
        new[stuck] = _least_bad(D[stuck], Q[stuck], hard, top[stuck], new[stuck], fail[stuck])
    return new


# ------------------------------------------------------------- walkers and herds

START, FLEE = 1.0, 6.0  # how fast someone picks up speed, at ease and in panic, m/s2


def walk(P, r, speed, top, routes, F, dt, walls=(), grid=None, threats=None, herd=None, seed=0, tick=None, under_way=False):
    """Paths on the ground, F x N x 2, and how alarmed each agent is.
    Nobody picks up speed faster than legs can; under_way: whoever has a
    route is walking it on the first frame already.

    routes: one per group: rows (agents), goals (list of points), slots (places
    to stand around the last goal, one each), ways (a field per goal or None), repeat, near,
    and track (F x 2) when the group goes after something that moves.
    threats: (F x T x 2 positions, reach per threat). herd: cohesion and alignment."""
    rng = np.random.default_rng(seed)
    N = len(P)
    P, V, fear = P.copy(), np.zeros((N, 2)), np.zeros(N)
    out, alarm = np.empty((F, N, 2)), np.zeros((F, N))
    leg, place = np.zeros(N, int), np.full((N, 2), np.nan)
    for g in routes:
        g["free"] = np.ones(len(g["rows"]), bool)
    out[0] = P
    fat = r * 1.05  # planned a little wide; smoothing the path afterwards uses the slack
    reach = 2 * r.max() + 2 * float(np.max(top)) * 1.2
    drift, held, gain = rng.uniform(0, 2 * np.pi, N), np.zeros(N), np.zeros(N)
    for f in range(1, F):
        who, live = neighbours(P, 10, reach)
        want, eager, hurry = np.zeros((N, 2)), np.ones(N), np.zeros(N)
        going = np.zeros(N, bool)
        for g in routes:
            rows, goals = g["rows"], g["goals"]
            if not goals:
                continue
            trail = g.get("track") is not None
            if trail:  # everyone keeps a place around the leader, no further out than the group is wide
                own = P[rows] - P[rows].mean(0)
                spot = np.zeros((N, 2))
                spot[rows] = own * np.minimum(1, g["near"] / np.maximum(norm(own), EPS))[:, None] * 0.95
                goals[0] = g["track"][f]
            for k in np.unique(leg[rows]):
                on = rows[leg[rows] == k]
                to = goals[k] - P[on] + (spot[on] if trail else 0)
                d = norm(to)
                last = k == len(goals) - 1 and not g["repeat"]
                if last:  # whoever gets there first takes the furthest free place
                    for i in on[(d < g["near"]) & np.isnan(place[on, 0])]:
                        ahead = np.where(g["free"], g["slots"] @ unit(goals[k] - P[i]), -np.inf)
                        pick = int(np.argmax(ahead))
                        g["free"][pick] = False
                        place[i] = g["slots"][pick]
                    to = to + np.nan_to_num(place[on])
                    d = np.where(np.isnan(place[on, 0]), np.maximum(d, 1), norm(to))
                way = unit(to)
                if g["ways"][k] is not None:
                    far = norm(goals[k] - P[on]) > g["near"]
                    if far.any():
                        way[far] = grid.read(g["ways"][k], P[on[far]])
                want[on] = way
                eager[on] = np.minimum(1, d / 0.5) * (d > 0.06) if last else np.clip(d / (0.15 * g["near"]) - 0.4, 0, 1) if trail else 1
                going[on] = d > 0.06 if last else True
                if trail:  # left behind by the leader: catch up
                    hurry[on] = np.clip((d / g["near"] - 0.25) / 0.5, 0, 1)
                if not last:
                    leg[on[d < g["near"]]] = (k + 1) % len(goals)
        if herd:
            near = live[..., None]
            count = np.maximum(live.sum(1), 1)[:, None]
            middle = np.sum(np.where(near, P[who], 0), 1) / count - P
            along = np.sum(np.where(near, V[who], 0), 1) / count
            gap = norm(middle)
            pull = unit(middle) * np.clip((gap - 3 * r) / (6 * r), 0, 1)[:, None] * live.any(1)[:, None]
            drift += rng.normal(0, 1.2 * dt ** 0.5, N)
            graze = np.stack([np.cos(drift), np.sin(drift)], -1)
            idle = ~going
            want = want + herd["cohesion"] * pull + herd["alignment"] * 0.6 * unit(along) * np.minimum(1, norm(along) / speed)[:, None] * (~idle)[:, None]
            want[idle] = 0.5 * graze[idle] + herd["cohesion"] * pull[idle]
            want = np.where(idle[:, None], want, unit(want))
            eager = np.where(idle, np.clip(np.sin(drift * 1.7 + np.arange(N)), 0, 1), eager)
        pace = speed + (top - speed) * hurry
        if threats is not None:
            fear *= np.exp(-dt / 2.5)
            away = np.zeros((N, 2))
            for j, safe in enumerate(threats[1]):
                d = P - threats[0][f, j]
                close = np.clip((safe - norm(d)) / (0.5 * safe), 0, 1)
                fear = np.maximum(fear, close)
                away += unit(d) * close[:, None]
            told = np.where(live & (norm(P[who] - P[:, None]) < 8 * r[:, None]), fear[who], 0)
            caught = told.max(1) * 0.97
            spread = caught > fear
            fear = np.where(spread, fear + (caught - fear) * min(1, dt / 0.15), fear)
            crowd = unit(np.sum(told[..., None] * V[who], 1))
            flee = unit(away * 2 + crowd * 0.8 + unit(want) * 0.6 * going[:, None])
            want = unit(want) * (norm(want) * (1 - fear))[:, None] + flee * fear[:, None]
            eager = np.maximum(eager, np.minimum(1, fear * 2))
            pace = speed + (top - speed) * np.maximum(np.clip(fear * 1.3, 0, 1), hurry)
            alarm[f] = fear
        # whoever is held up drifts to the right, as people do: it undoes deadlocks
        ahead = np.sum(V * unit(want), -1) / speed
        held += (np.clip(1 - ahead, 0, 1) * (eager > 0.9) * (gain < 0.5) - held) * min(1, dt / 0.8)
        # and in a jam where everyone leans on everyone, now one and then another steps back
        yields = (held > 0.85) & (np.sin(drift + 1.1 * f * dt * (1 + 0.3 * np.sin(5 * drift))) > 0.6)
        want = np.where(yields[:, None], -0.6 * want, turned(-1.3 * np.clip(held * 1.6 - 0.5, 0, 1), want))
        want = want * (pace * eager)[:, None] + rng.normal(0, 0.01, (N, 2)) * (eager > 0)[:, None]
        limit = np.maximum(pace * 1.25, 0.5 * speed)
        if under_way and f == 1:
            V = want.copy()
        new = avoid(P, V, fat, want, limit, who, live, walls, dt)
        rush = (START + (FLEE - START) * np.maximum(fear, hurry)) * dt
        had = norm(V)
        V = V + (new - V) * min(1, dt / 0.08)
        V *= np.minimum(1, (had + rush) / np.maximum(norm(V), EPS))[:, None]
        gain = (norm(V) - had) / rush
        was = P
        P = push_out(push_apart(P + V * dt, fat, who, live), fat, walls)
        V = (P - was) / dt
        size = norm(V)
        V = V * np.minimum(1, limit / np.maximum(size, EPS))[:, None]
        out[f] = P
        if tick:
            tick(f)
    return out, alarm


def smooth_time(X, sigma):
    """Gaussian blur along time that keeps the ends in place."""
    if sigma < 0.3 or len(X) < 3:
        return X
    n = min(int(3 * sigma + 1), len(X) - 1)
    k = np.exp(-0.5 * (np.arange(-n, n + 1) / sigma) ** 2)
    k /= k.sum()
    pad = np.concatenate([2 * X[:1] - X[n:0:-1], X, 2 * X[-1:] - X[-2:-n - 2:-1]])
    out = np.zeros_like(X)
    for i, w in enumerate(k):
        out += w * pad[i:i + len(X)]
    return out


def settle(path, r, walls=(), solid=None):
    """Smoothing can cut a corner: push any overlap apart again, frame by frame."""
    for f in range(len(path)):
        P = path[f]
        for _ in range(12):
            who, live = neighbours(P, 8, 2.2 * r.max())
            new = push_apart(P, r * 1.001, who, live, 6)
            new = solid(new) if solid else push_out(new, r * 1.001, walls)
            still = np.abs(new - P).max() < 1e-6
            P = new
            if still:
                break
        path[f] = P
    return path


def headings(path, dt, slow, sigma, most, start):
    """Facing over time: along the path, held while standing, turning no faster
    than `most` radians per second."""
    F, N = path.shape[:2]
    v = np.gradient(path[..., :2], dt, axis=0) if F > 1 else np.zeros((F, N, 2))
    v = smooth_time(v, sigma / dt)
    moving = norm(v) > slow
    yaw = np.arctan2(v[..., 1], v[..., 0])
    out = np.empty((F, N))
    first = np.argmax(moving, 0)
    ever = moving.any(0)
    out[0] = np.where(ever & ((first * dt < 0.5) | np.isnan(start)), yaw[first, np.arange(N)], np.nan_to_num(start))
    for f in range(1, F):
        turn = (yaw[f] - out[f - 1] + np.pi) % (2 * np.pi) - np.pi
        out[f] = out[f - 1] + np.where(moving[f], np.clip(turn, -most * dt, most * dt), 0)
    return out


# ------------------------------------------------------------- flocks

class Boxes:
    """Solid boxes in space: centre, axes (columns) and half sizes."""

    def __init__(self, rows):
        self.rows = rows

    def near(self, P, pad):
        """Per box: signed distance from a padded box, and the way out."""
        for c, A, h in self.rows:
            q = (P - c) @ A
            over = np.abs(q) - (h + pad[:, None])
            out = np.maximum(over, 0)
            d = norm(out)
            inside = over.max(1)
            k = np.argmax(over, 1)
            n = np.where((d > EPS)[:, None], unit(out * np.sign(q)), np.eye(3)[k] * np.where(q >= 0, 1, -1))
            yield np.where(d > EPS, d, inside), n @ A.T

    def push(self, P, r):
        for c, A, h in self.rows:
            d, n = next(Boxes([(c, A, h)]).near(P, r))
            P = P + np.maximum(-d, 0)[:, None] * n
        return P


def fly(P, r, speed, routes, F, dt, boxes=None, bounds=None, floor=None, threats=None, follow=None, tune=None, seed=0, tick=None):
    """A flock or shoal, F x N x 3. Everyone watches its seven nearest neighbours,
    whatever the distance, as starlings do (Ballerini et al. 2008)."""
    rng = np.random.default_rng(seed)
    tune = {"cohesion": 1.0, "alignment": 1.0, "separation": 1.0, **(tune or {})}
    N = len(P)
    P = P.copy()
    head = rng.normal(0, 0.15, (N, 3))
    for g in routes:
        aim = (g["goals"][0] - P[g["rows"]].mean(0)) if g["goals"] else np.array([np.cos(g["yaw"]), np.sin(g["yaw"]), 0])
        head[g["rows"]] += unit(aim)
    V = unit(head) * speed[:, None]
    out, alarm, fear = np.empty((F, N, 3)), np.zeros((F, N)), np.zeros(N)
    out[0] = P
    leg = [0] * len(routes)
    room = 5.0 * r * tune["separation"]
    push = 2.2 * speed  # strongest steering, m/s2
    gust = np.zeros((N, 3))
    for f in range(1, F):
        who, live = neighbours(P, 7, np.inf)
        rel = P[who] - P[:, None]
        d = norm(rel)
        w = live / np.maximum(live.sum(1), 1)[:, None]
        close = np.clip(1 - d / (room[:, None] + room[who]) * 2, 0, 1)
        force = -3.5 * np.sum(unit(rel) * (close * live)[..., None], 1)
        force += 1.1 * tune["alignment"] * (np.sum(V[who] * w[..., None], 1) - V) / speed[:, None]
        middle = np.sum(rel * w[..., None], 1)
        force += 0.5 * tune["cohesion"] * unit(middle) * np.clip(norm(middle) / room - 0.6, 0, 1.5)[:, None]
        for k, g in enumerate(routes):
            rows = g["rows"]
            c = P[rows].mean(0)
            goal = follow[f] if follow is not None else g["goals"][leg[k]] if g["goals"] else None
            if goal is not None:
                to = goal - P[rows]
                force[rows] += 0.7 * unit(to) * np.clip(norm(to) / g["near"], 0.15, 1)[:, None]
                if follow is None and norm(goal - c) < g["near"]:
                    leg[k] = (leg[k] + 1) % len(g["goals"]) if g["repeat"] else min(leg[k] + 1, len(g["goals"]) - 1)
            force[rows] += 0.25 * tune["cohesion"] * unit(c - P[rows]) * np.clip(norm(c - P[rows]) / g["near"] - 0.8, 0, 2)[:, None]
        if bounds is not None:
            q = (P + V * 0.8 - bounds[0]) / bounds[1]
            force -= 2.5 * np.sign(q) * np.clip(np.abs(q) - 0.7, 0, 1) / 0.3
        if floor is not None:
            force[:, 2] += 3 * np.clip(1 - (P[:, 2] + 0.6 * np.minimum(V[:, 2], 0) - floor(P[:, :2])) / (6 * r), 0, 1)
        if boxes is not None:
            for t in (0.4, 0.9, 1.5):
                for gap, n in boxes.near(P + V * t, 2.0 * r):
                    k = np.clip(-gap / (2 * r) + 0.6, 0, 1) * (gap < 1.2 * r)
                    way = unit(V)
                    slip = n - np.sum(n * way, -1, keepdims=True) * way
                    slip = np.where(norm(slip)[:, None] > 0.05, unit(slip), unit(np.cross(way, [0, 0, 1.0])))
                    force += (4.0 / (1 + t)) * k[:, None] * (0.4 * n + slip)
        pace = speed
        if threats is not None:
            fear *= np.exp(-dt / 0.8)
            for j, safe in enumerate(threats[1]):
                gap = P - threats[0][f, j]
                close = np.clip((safe - norm(gap)) / (0.6 * safe), 0, 1)
                fear = np.maximum(fear, close)
                force += 5 * unit(gap) * close[:, None]
            fear = np.maximum(fear, 0.9 * np.max(np.where(live, fear[who], 0), 1))
            pace = speed * (1 + 0.6 * fear)
            alarm[f] = fear
        gust += -gust * dt / 0.7 + rng.normal(0, 0.55 * dt ** 0.5, (N, 3)) * [1, 1, 0.5]
        force = force + gust
        size = norm(force)
        force = force * (np.minimum(size, 1.0 + 1.5 * fear) / np.maximum(size, EPS))[:, None] * push[:, None]
        V = V + force * dt
        V[:, 2] *= 1 - 0.5 * dt
        s = norm(V)
        V = unit(V) * np.clip(s + (pace - s) * dt / 0.3, 0.6 * pace, 1.5 * pace)[:, None]
        P = push_apart(P + V * dt, r * 1.1, who, live)
        if boxes is not None:
            P = boxes.push(P, r * 1.1)
        if floor is not None:
            P[:, 2] = np.maximum(P[:, 2], floor(P[:, :2]) + r)
        out[f] = P
        if tick:
            tick(f)
    return out, alarm


# ------------------------------------------------------------- which clip, which step

HURRY = 1.7  # how much faster than recorded a step may play
STEPS = 16  # in-between poses in every change of gait


def play(clips, K, moved, dt, size, match, mixes, rng, climb=None):
    """Clip and phase of every agent on every frame.

    clips: speed, travel (m per cycle at size 1, or 0), seconds, drive, style.
    moved: F x N meters forward in each frame. Steps follow the ground covered,
    so feet stay down when the pace changes. mixes: the baked changes of gait,
    [from, to, phase in from, phase in to, cycles both run on]; with 0 cycles
    (standing to walking) it also plays backwards. An agent waits for the phase
    where one begins, a third of a second at most. A change in progress comes out
    as clip -1-m with the phase as how far it is. Clips without a baked change
    (gliding) switch at the closest pose: match[a, b] has it for each pose of a."""
    F, N = moved.shape
    speeds, travel, seconds = (np.array([c[k] for c in clips], float) for k in ("speed", "travel", "seconds"))
    timed = np.array([c["drive"] == "time" for c in clips])
    least = np.array([0.5 if c["drive"] == "swim" else 0.0 for c in clips])
    glide = next((i for i, c in enumerate(clips) if c["style"] == "glide"), None)
    ladder = np.array([i for i in np.argsort(speeds, kind="stable") if i != glide])
    rung = {int(c): i for i, c in enumerate(ladder)}
    edge = (speeds[ladder][1:] + speeds[ladder][:-1]) / 2
    if len(edge) and speeds[ladder[0]] == 0:
        edge[0] = 0.45 * speeds[ladder[1]]
    options = {}
    for m, (a, b, pa, pb, span) in enumerate(mixes):
        options.setdefault((a, b), []).append((m, pa, 1))
        if span == 0:
            options.setdefault((b, a), []).append((m, pb, -1))
    pace = np.abs(moved) / dt / size
    pace[0] = pace[min(1, F - 1)]  # nothing moved before the first frame
    pace = smooth_time(pace, 0.12 / dt)
    clip = ladder[np.searchsorted(edge, pace[0])]
    phase, own = rng.uniform(0, 1, N), rng.uniform(0.9, 1.1, N)
    wait, since = np.zeros(N), np.full(N, 9.0)
    mix, part, way, rate, most = np.full(N, -1), np.zeros(N), np.zeros(N), np.zeros(N), np.zeros(N)
    out_c, out_p = np.empty((F, N), int), np.empty((F, N))
    for f in range(F):
        if f:
            ground = np.where(travel[clip] > 0, np.maximum(moved[f] / np.maximum(travel[clip] * size, EPS), least[clip] * dt), 0)
            # a person speeding up is ahead of the clip for a moment: let a foot slip rather than whirl
            ground = np.where(least[clip] > 0, ground, np.minimum(ground, HURRY * dt / seconds[clip]))
            step = np.where(timed[clip], dt / seconds[clip] * own, ground)
            busy = mix >= 0
            part = part + way * np.maximum(np.minimum(moved[f] * rate, most), dt / 0.8)
            for i in np.nonzero(busy & ((part >= 1) | (part <= 0)))[0]:
                a, b, pa, pb, span = mixes[mix[i]]
                clip[i], phase[i] = (b, (pb + span) % 1.0) if part[i] >= 1 else (a, pa)
                mix[i], since[i] = -1, 0
            free = ~busy
            wrapped = free & (phase + step >= 1)
            phase = np.where(free, (phase + step) % 1.0, phase)
            now = np.array([rung.get(int(c), 0) for c in clip])
            up, down = np.append(edge, np.inf)[now] * 1.08, np.insert(edge, 0, -np.inf)[now] * 0.92
            goal = np.where((pace[f] > up) | (pace[f] < down), ladder[np.searchsorted(edge, pace[f])], clip)
            if glide is not None:
                sink = climb[f] < -0.05 * speeds.max()
                goal = np.where(clip == glide, np.where((since > 0.6) & ~sink, ladder[-1], glide), np.where(sink & (since > 0.5), glide, goal))
            else:  # one gait at a time: a jump from standing to running would show
                aim = np.array([rung[int(g)] for g in goal])
                goal = ladder[now + np.sign(aim - now)]
            turn = free & (goal != clip)
            wait = np.where(turn, wait + dt, 0)
            since += dt
            for i in np.nonzero(turn & (since > 0.1))[0]:
                a, b = int(clip[i]), int(goal[i])
                ready = options.get((a, b))
                if ready:
                    if speeds[a] == 0:  # any moment is a good one to start from standing
                        gap, (m, _, w) = 0, ready[rng.integers(len(ready))]
                    else:
                        # one it has just passed: starting one that is still ahead would skip part of a step
                        gap, (m, _, w) = min((((phase[i] - o[1]) % 1, o) for o in ready), key=lambda x: x[0])
                    if gap <= max(step[i], 0.02) or wait[i] > 0.35:
                        span = mixes[m][4]
                        late = min(gap / span, 0.3) if span else 0
                        mix[i], way[i], part[i], wait[i] = m, w, max(late, 0.04) if w > 0 else 0.96, 0
                        rate[i] = 2 / ((travel[a] + travel[b]) * size[i] * span) if span else 0
                        most[i] = 2 * HURRY * dt / ((seconds[a] + seconds[b]) * span) if span else 0
                elif wrapped[i] or wait[i] > 0.35:
                    k = int(phase[i] * K) % K
                    clip[i], phase[i], wait[i], since[i] = b, (match[a, b][0][k] + 0.5) / K, 0, 0
        out_c[f] = np.where(mix >= 0, -1 - mix, clip)
        out_p[f] = np.where(mix >= 0, np.clip(part, 0, 1), phase)
    return out_c, out_p
