"""Trails and roads that find their own way over the land of an editable world.

A route goes from one place to another at no more than a given steepness, in
bends no tighter than a given radius, round water and whatever stands there, and
over water on bridges of its own. The search runs over a grid whose states are a
place and one of sixteen headings, so that how steep it is depends on which way
one goes, and a hillside too steep to climb straight is climbed in bends.

The way found is written into the description. It stays as it is while it can
still be walked, so a change elsewhere never moves it. No Blender calls."""

import math

import numpy as np

from . import cave_math as C
from . import editable_math as M
from . import editable_parts as P
from . import map_math
from . import river_math as R

VERSION = 1
KINDS = ("trail", "gravel", "paved")
GRID = 200  # most cells along a side of the search
STEPS = ((2, 0), (2, 1), (2, 2), (1, 2), (0, 2), (-1, 2), (-2, 2), (-2, 1), (-2, 0), (-2, -1), (-2, -2), (-1, -2), (0, -2), (1, -2), (2, -2), (2, -1))
TURN = 4.3  # cells in the radius of the tightest bend these steps can make
AIR = 0.3  # clear height between water and a bridge
BEAM = 0.3  # from the top of a deck to the underside of its beams
DECK = 0.08  # a deck lies this much over the ground at its ends


def grade_of(r):
    if r["grade"] is None and r.get("survey") and r["survey"].get("steep"):
        return r["survey"]["steep"]  # a surveyed road is as steep as its land
    return r["grade"] if r["grade"] is not None else {"trail": 0.2, "gravel": 0.12, "paved": 0.1}[r["kind"]]


def bend_of(r):
    if r["bend"] is None and r.get("survey"):
        return max(0.8 * r["width"], 1.5)  # as tight as it can be made: its line is known
    return r["bend"] if r["bend"] is not None else max(1.5 * r["width"], 2.5)


def dig_of(r):
    most = _dig_of(r)
    return max(most, r["survey"].get("dig") or 0) if r.get("survey") else most  # a surveyed road digs as deep as its line needs, once that is agreed


def _dig_of(r):
    return r["dig"] if r["dig"] is not None else float(np.clip(0.6 * r["width"], 1.0, 6))


def without(spec, ident=None):
    """The same world before its routes, or with only those that come before one of them."""
    n = next((i for i, r in enumerate(spec["routes"]) if r["id"] == ident), 0)
    return {**spec, "routes": spec["routes"][:n], "layers": [], "hold": []}


def shoulder(r):
    return 0.35 if r["kind"] == "trail" else 0.3 + 0.1 * r["width"]


def ground_cell(spec):
    return spec["size"] / (spec["resolution"] - 1)


def dryness(spec, x, y):
    """How far a place is from every bank, negative on a bank or in the water, and the height of the water there."""
    shape, x, y = np.shape(x), np.ravel(x), np.ravel(y)
    far, top = np.full(len(x), 60.0), np.full(len(x), -np.inf)
    flow = M.waters(spec)
    for w in flow:
        if w["kind"] in ("lake", "none"):
            continue
        d, h = M.shore_of(w, x, y, 60.0)
        far = np.minimum(far, d - w["bank"])
        top = np.where(d < 0, np.maximum(top, h), top)
    if any(w["kind"] == "lake" for w in flow):
        got = M.land(without(spec), x, y)
        far = np.minimum(far, got["shore"] - 0.5)
        top = np.maximum(top, got["top"])
    return far.reshape(shape), top.reshape(shape)


def wet(spec, r, blocked):
    """A place the route is told to begin, end or pass at that lies in the water, and the nearest dry one: {"at", "dry"} or None."""
    need = r["width"] / 2 + 0.1
    for at in (r["from"], r["to"], *r["via"]):
        if not isinstance(at, list) or dryness(spec, np.array(at[:1]), np.array(at[1:]))[0][0] >= need:
            continue
        far, a = np.meshgrid(np.arange(0.5, 60, 0.5), np.arange(48) * math.tau / 48, indexing="ij")
        x, y = (at[0] + far * np.cos(a)).ravel(), (at[1] + far * np.sin(a)).ravel()
        ok = (dryness(spec, x, y)[0] >= need + 0.3) & (np.maximum(np.abs(x - spec["center"][0]), np.abs(y - spec["center"][1])) < spec["size"] / 2 - need)
        k = np.flatnonzero(ok)
        k = k[~blocked(x[k], y[k], need + 0.2)] if len(k) else k
        return {"at": at, "dry": [round(float(x[k[0]]), 2) + 0.0, round(float(y[k[0]]), 2) + 0.0] if len(k) else None}
    return None


# ---------------------------------------------------------------- the search

class Map:
    """What the search needs to know about a rectangle of land. blocked(x, y, room) is true where something stands within room."""

    def __init__(self, spec, r, lo, hi, blocked, slack):
        self.r = r
        side = float(max(hi - lo))
        self.cell = c = max(min(bend_of(r) / TURN, float(min(hi - lo)) / 4), side / GRID)  # a bend wider than the land still needs a few cells to look at
        self.lo, self.nx, self.ny = lo, int((hi[0] - lo[0]) / c) + 1, int((hi[1] - lo[1]) / c) + 1
        # heights and room on a grid twice as fine, so that the middle of every step is looked at too
        fx, fy = np.meshgrid(lo[0] + np.arange(2 * self.nx - 1) * c / 2, lo[1] + np.arange(2 * self.ny - 1) * c / 2)
        before = without(spec, r["id"])
        got = M.land(before, fx, fy)
        self.room = r["width"] / 2 + shoulder(r) + slack * c
        far, self.top = dryness(spec, fx, fy)
        edge = spec["size"] / 2 - np.maximum(np.abs(fx - spec["center"][0]), np.abs(fy - spec["center"][1]))
        inside = edge >= r["width"] / 2
        for p in (r["from"], r["to"]):  # a road may run off the edge of the ground where it begins or ends
            if isinstance(p, list):
                inside |= (edge >= 0) & (np.hypot(fx - p[0], fy - p[1]) < 2.5 * r["width"])
        stands = blocked(fx.ravel(), fy.ravel(), self.room).reshape(fx.shape) | ~inside
        self.dry = far >= self.room
        self.ok = self.dry & ~stands
        self.over = ~stands  # a bridge may pass here
        # small bumps are dug away: what counts is the lie of the land over the width of the route
        k = max(1, round(r["width"] / c))
        self.z = R._blur(got["z"], k) if min(fx.shape) > 6 * k else got["z"]
        self.trod = got["path"] > 0.5
        self.far = far

    def cell_of(self, p):
        return int(np.clip(round((p[1] - self.lo[1]) / self.cell), 0, self.ny - 1)), int(np.clip(round((p[0] - self.lo[0]) / self.cell), 0, self.nx - 1))

    def place(self, j, i):
        return np.array([self.lo[0] + i * self.cell, self.lo[1] + j * self.cell])

    def steps(self, steepest):
        """For each heading the cost of a step from every cell, and the bridges that start in it."""
        n, m, c, r = self.ny, self.nx, self.cell, self.r
        dig, cost, spans = dig_of(r), [], []
        gy, gx = np.gradient(self.z, c / 2)
        for h, (di, dj) in enumerate(STEPS):
            long = math.hypot(di, dj) * c
            a, b, at = _pair(n, m, di, dj)

            def fine(q, f):
                return q[2 * a[0] + int(f * dj), 2 * a[1] + int(f * di)]
            up = np.abs(fine(self.z, 2) - fine(self.z, 0)) / long
            free = fine(self.ok, 0) & fine(self.ok, 1) & fine(self.ok, 2)
            tilt = np.abs(fine(gx, 1) * -dj + fine(gy, 1) * di) * c / long  # across the way: more to dig
            over = np.maximum(up - steepest, 0) * long  # more than it may climb here has to be dug
            e = long * (1 + 2.5 * np.minimum(up / steepest, 1) ** 2 + 0.8 * np.minimum(tilt / 0.3, 3)) + self.dear * over / dig * c
            e = np.where(fine(self.trod, 1), e * 0.5, e)
            full = np.full((n, m), np.inf)
            full[at] = np.where(free & (over < dig), e, np.inf)
            cost.append(full)
            if r["longest_bridge"] > 0:
                spans.append(self._bridges(h, di, dj, long, steepest))
        return cost, spans

    def _bridges(self, h, di, dj, long, steepest):
        n, m, r = self.ny, self.nx, self.r
        # only from dry places whose next step is wet
        a, _b, _at = _pair(n, m, di, dj)
        j, i = a[0].ravel(), a[1].ravel()
        k = self.ok[2 * j, 2 * i] & ~(self.dry[2 * j + dj, 2 * i + di] & self.dry[2 * j + 2 * dj, 2 * i + 2 * di]) & self.over[2 * j, 2 * i]
        j, i = j[k], i[k]
        out = []
        live = np.arange(len(j))
        for t in range(1, int(r["longest_bridge"] / long) + 1):
            for f in (2 * t - 1, 2 * t):
                y, x = 2 * j[live] + f * dj, 2 * i[live] + f * di
                live = live[(y >= 0) & (x >= 0) & (y < 2 * n - 1) & (x < 2 * m - 1)]
                live = live[self.over[2 * j[live] + f * dj, 2 * i[live] + f * di]]
            if not len(live):
                break
            y, x = j[live] + t * dj, i[live] + t * di
            lands = self.ok[2 * y, 2 * x]
            up = np.abs(self.z[2 * y, 2 * x] - self.z[2 * j[live], 2 * i[live]])
            good = lands & (up <= 0.8 * steepest * t * long)
            q = live[good]
            out.append(np.column_stack([j[q], i[q], y[good], x[good], np.full(len(q), t)]))
            live = live[~lands]
        got = np.vstack(out) if out else np.zeros((0, 5), int)
        return got, 6 + 5 * got[:, 4] * long

    def way(self, start, heads, goal, ends, steepest):
        """The cheapest way from a cell to any goal cell: rows of (row, column, is a bridge before it), or None and how near it came.

        heads: headings it may set out in; ends: headings it may arrive in. None for any."""
        cost, spans = self.steps(steepest)
        n, m = self.ny, self.nx
        turn = 0.35 * bend_of(self.r)
        best = np.full((16, n, m), np.inf)  # from here to the goal, having come in this heading
        for h in range(16) if ends is None else ends:
            best[h][goal] = 0
        idle = best == 0
        rows, cols = np.flatnonzero(goal.any(1)), np.flatnonzero(goal.any(0))
        if not len(rows):
            return None
        box = [rows[0], rows[-1] + 1, cols[0], cols[-1] + 1]  # where something changed the last time round
        mine = range(16) if heads is None else heads
        far = max((int(np.abs(q[0][:, :2] - q[0][:, 2:4]).max(initial=0)) for q in spans), default=0)
        for _ in range(8 * GRID):
            wide = 2 if not far else max(2, far)
            y0, y1, x0, x1 = max(0, box[0] - wide), min(n, box[1] + wide), max(0, box[2] - wide), min(m, box[3] + wide)
            go = np.full((16, y1 - y0, x1 - x0), np.inf)
            for h, (di, dj) in enumerate(STEPS):
                u0, u1, v0, v1 = max(y0, -dj), min(y1, n - dj), max(x0, -di), min(x1, m - di)
                if u0 < u1 and v0 < v1:
                    go[h, u0 - y0:u1 - y0, v0 - x0:v1 - x0] = cost[h][u0:u1, v0:v1] + best[h, u0 + dj:u1 + dj, v0 + di:v1 + di]
            new = np.minimum(go, np.minimum(np.roll(go, 1, 0), np.roll(go, -1, 0)) + turn)
            for h, (rows, price) in enumerate(spans):
                k = np.flatnonzero((rows[:, 0] >= y0) & (rows[:, 0] < y1) & (rows[:, 1] >= x0) & (rows[:, 1] < x1)) if len(rows) else ()
                if len(k):
                    np.minimum.at(new[h], (rows[k, 0] - y0, rows[k, 1] - x0), price[k] + best[h][rows[k, 2], rows[k, 3]])
            was = best[:, y0:y1, x0:x1]
            less = (new < was) & ~idle[:, y0:y1, x0:x1]
            if not less.any():
                break
            least = float(new[less].min())
            was[less] = new[less]
            if min(float(best[h][start]) for h in mine) <= least:
                break  # nothing found from now on can be cheaper than what is found already
            less = less.any(0)
            ys, xs = np.flatnonzero(less.any(1)), np.flatnonzero(less.any(0))
            box = [y0 + ys[0], y0 + ys[-1] + 1, x0 + xs[0], x0 + xs[-1] + 1]
        j, i = start
        heads = list(range(16)) if heads is None else heads
        h = min(heads, key=lambda q: best[q, j, i])
        if not np.isfinite(best[h, j, i]):
            return None
        out = [(j, i, False)]
        while not idle[h, j, i]:
            here, pick = best[h, j, i], None
            rows, price = spans[h] if spans else (np.zeros((0, 5), int), np.zeros(0))
            for q in np.flatnonzero((rows[:, 0] == j) & (rows[:, 1] == i)):
                v = price[q] + best[h, rows[q, 2], rows[q, 3]]
                if v <= here + 1e-9 and (pick is None or v < pick[0]):
                    pick = (v, h, int(rows[q, 2]), int(rows[q, 3]), True)
            for more, d in ((0, 0), (turn, 1), (turn, -1)):
                g = (h + d) % 16
                y, x = j + STEPS[g][1], i + STEPS[g][0]
                if 0 <= y < n and 0 <= x < m:
                    v = more + cost[g][j, i] + best[g, y, x]
                    if pick is None or v < pick[0] - 1e-12:
                        pick = (v, g, y, x, False)
            _v, h, j, i, b = pick
            out.append((j, i, b))
            if len(out) > 40 * GRID:
                return None
        return out, h


def _pair(n, m, di, dj):
    """Cells a step may start in, the cells it leads to, and the slices of the first."""
    s = (slice(max(0, -dj), n - max(0, dj)), slice(max(0, -di), m - max(0, di)))
    a = np.mgrid[s]
    return a, (a[0] + dj, a[1] + di), s


def heading(v):
    a = [abs((math.atan2(d[1], d[0]) - math.atan2(v[1], v[0]) + math.pi) % math.tau - math.pi) for d in STEPS]
    return int(np.argmin(a))


def solve(spec, r, legs, blocked, steepest=None):
    """The line of a route and its bridges. legs: a dict for each stretch, with start and goal (places, or goals: many places
    of which any will do), out and into (the way it must set off and arrive, or None), and over, the bridge that follows it.
    Returns {"line", "spans"} or None."""
    g = (steepest or grade_of(r)) * 0.9
    for slack in (0.35, 1.0):
        line, spans, stops, head, ok = [], [], [], None, True
        for leg in legs:
            got = _leg(spec, r, leg, blocked, slack, g, head)
            if got is None:
                ok = False
                break
            p, marks, head = got
            line += [np.array(q, float) for q in leg.get("head", [])]
            n = len(line)
            if n and np.hypot(*(p[0] - line[-1])) < 1e-6:
                p, marks, n = p[1:], [(a - 1, b - 1, w) for a, b, w in marks], n
                stops.append(n - 1)  # a place it was told to pass
            line += list(p)
            spans += [(a + n, b + n, w) for a, b, w in marks]
            if leg.get("over"):
                a, b = leg["across"]
                line += [np.array(a, float), np.array(b, float)]
                spans.append((len(line) - 2, len(line) - 1, leg["over"]))
                head = None
        if not ok:
            if slack == 0.35:
                return None  # with more room round it there is even less
            break
        got = _rounded(np.array(line), spans, r, stops)
        why = "too long" if got is None else fits(spec, {**r, **got, "grade": steepest or grade_of(r)}, blocked)
        if why is None:
            return got
        if not why.endswith("way"):
            return None  # more room does not make it less steep
    return None


def _leg(spec, r, leg, blocked, slack, g, head):
    a = np.array(leg["start"], float)
    goals = np.array(leg.get("goals", [leg["goal"]] if "goal" in leg else None), float).reshape(-1, 2)
    b = goals[np.hypot(*(goals - a).T).argmin()]
    mid, c = np.array(spec["center"], float), spec["size"] / 2
    reach = 0.35 * float(np.hypot(*(b - a))) + 12 * bend_of(r)
    whole = (mid - c, mid + c)
    for near in (True, False):
        lo, hi = (np.maximum(np.minimum(a, b) - reach, whole[0]), np.minimum(np.maximum(a, b) + reach, whole[1])) if near else whole
        if not near and (hi - lo <= 1.05 * last).all():
            break
        last = hi - lo
        m = Map(spec, r, lo, hi, blocked, slack)
        start = m.cell_of(a)
        for q in (start, *(m.cell_of(x) for x in goals if ((x >= lo) & (x <= hi)).all())):
            y, x = 2 * q[0], 2 * q[1]
            free = m.over[max(0, y - 3):y + 4, max(0, x - 3):x + 4]
            m.ok[max(0, y - 3):y + 4, max(0, x - 3):x + 4] |= free & m.dry[max(0, y - 3):y + 4, max(0, x - 3):x + 4]
            m.ok[y, x] = True
        goal = np.zeros((m.ny, m.nx), bool)
        for x in goals:
            if ((x >= lo) & (x <= hi)).all():
                j, i = m.cell_of(x)
                goal[max(0, j - 1):j + 2, max(0, i - 1):i + 2] = True
                goal &= m.ok[::2, ::2]
        for m.dear in (4, 60):
            got = m.way(start, _about(leg.get("out"), head), goal, _about(leg.get("into"), None), g)
            if got is None:
                break
            cells, h = got
            p = np.array([m.place(j, i) for j, i, _b in cells])
            marks = [(k - 1, k, "new") for k, q in enumerate(cells) if q[2]]
            end = goals[np.hypot(*(goals - p[-1]).T).argmin()]
            tail = [np.array(q, float) for q in leg.get("tail", [])]
            p, marks = _ends(p, marks, a, end, 1.5 * bend_of(r))
            p = np.vstack([p, *[q[None] for q in tail]]) if tail else p
            line = np.vstack([p])
            s = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(line, axis=0).T))])
            if m.dear == 60 or _deepest(spec, r, line, s, marks, g) <= dig_of(r):
                return p, marks, None if leg.get("into") is not None else h
    return None


def _ends(p, marks, a, b, near):
    """The cells' middles with the exact places at both ends, eased in over the first few steps. A bridge that lands near an end,
    where there is no room left to turn, points straight at it."""
    p = p.copy()
    if len(p) == 1:
        return np.vstack([a, b]), marks
    keep = np.ones(len(p), bool)
    for (i, j, _w), to in ((marks[-1], b), (marks[0][1::-1] + marks[0][2:], a)) if marks else ():
        end = len(p) - 1 if j > i else 0
        if np.hypot(*(p[j] - to)) < near and np.hypot(*(to - p[i])) > np.hypot(*(p[j] - p[i])):
            p[j] = p[i] + (to - p[i]) / np.hypot(*(to - p[i])) * np.hypot(*(p[j] - p[i]))
            keep[min(j, end) + (j < end):max(j, end) + (j < end)] = False
            keep[end], p[end] = True, to
            if j == end:
                p[j] = to
    fixed = {k for m in marks for k in m[:2]}
    for end, at in ((0, a), (-1, b)):
        d = at - p[end]
        for k in range(4):
            i = k if end == 0 else len(p) - 1 - k
            if not 0 <= i < len(p) or i in fixed:
                break
            p[i] = p[i] + d * (1 - k / 4)
    to = np.cumsum(keep) - 1
    return p[keep], [(int(to[i]), int(to[j]), w) for i, j, w in marks]


def _about(v, head):
    h = head if v is None else heading(v)
    return None if h is None else [h] if v is None else [(h - 1) % 16, h, (h + 1) % 16]


def _rounded(p, spans, r, stops=()):
    """The line at even spacing with its corners rounded to the bend asked for. Bridges stay straight, and stops, numbers of points, stay where they are."""
    keep = np.concatenate([[True], np.hypot(*np.diff(p, axis=0).T) > 1e-6])
    to = np.cumsum(keep) - 1
    p, spans = p[keep], [(int(to[a]), int(to[b]), w) for a, b, w in spans]
    want = bend_of(r)
    ds = float(np.clip(want / 5, 0.4, 4.0))
    out, held, marks = [p[:1]], [True], []
    over, stops = {a: w for a, b, w in spans}, {int(to[k]) for k in stops}
    for i in range(len(p) - 1):
        n = max(1, round(float(np.hypot(*(p[i + 1] - p[i]))) / ds))
        q = p[i] + (p[i + 1] - p[i]) * (np.arange(1, n + 1) / n)[:, None]
        if i in over:
            marks.append([len(held) - 1, len(held) - 1 + n, over[i]])
            held[-1] = True
        out.append(q)
        held += [i in over] * n
        held[-1] |= i + 1 in stops
    q, held = np.vstack(out), np.array(held)
    for a, b, _w in marks:  # and go straight on for a little on either side
        for end, way in ((a, -1), (b, 1)):
            d = (q[b] - q[a]) / np.hypot(*(q[b] - q[a])) * way
            for k in (1, 2):
                if 0 < end + way * k < len(q) - 1 and not held[end + way * k]:
                    q[end + way * k], held[end + way * k] = q[end] + d * ds * k, True
    held[-1] = True
    if len(q) > 6000:
        return None
    free = np.flatnonzero(~held)
    inner = free[(free > 0) & (free < len(q) - 1)]
    for _ in range(max(6, int(2.5 * (want / TURN / ds) ** 2) + 6)):
        q[inner] += 0.5 * ((q[inner - 1] + q[inner + 1]) / 2 - q[inner])
    _open(q, inner, want)
    return {"line": np.round(q, 3).tolist(), "spans": marks}


def _open(q, inner, want):
    """Bend a line open where it still turns too sharply: the point goes in and its neighbours go out, so that this also works beside a bridge, which stays."""
    move = np.zeros((len(q), 1))
    move[inner] = 1
    for _ in range(4000):
        k = np.flatnonzero(radius(q) < want * 1.05) + 1
        if not len(k):
            break
        d = (q[k - 1] + q[k + 1]) / 2 - q[k]
        push = np.zeros_like(q)
        np.add.at(push, k, 0.4 * d)
        np.add.at(push, k - 1, -0.2 * d)
        np.add.at(push, k + 1, -0.2 * d)
        q += push * move


# ---------------------------------------------------------------- a line that was surveyed

def _arcs(p, want, soft, ds):
    """A line of straight pieces with an arc at every corner: as wide as it can be while it stays within soft of the corner, but no tighter than want if there is room."""
    out = [p[:1]]
    a, b = p[1:-1] - p[:-2], p[2:] - p[1:-1]
    la, lb = np.hypot(*a.T), np.hypot(*b.T)
    turn = np.arctan2(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0], (a * b).sum(1))
    for i in range(len(turn)):
        half = min(abs(turn[i]) / 2, 1.5)
        if half < 0.002:
            out.append(p[i + 1:i + 2])
            continue
        r = max(want * 1.06, soft / (1 / math.cos(half) - 1))
        r = min(r, 0.5 * min(la[i], lb[i]) / math.tan(half))
        u, v = a[i] / la[i], b[i] / lb[i]
        n = max(2, math.ceil(2 * half * r / ds) + 1)
        w = np.linspace(0, 2 * half, n)[:, None]
        side = np.array([-u[1], u[0]]) * np.sign(turn[i])
        out.append(p[i + 1] - u * r * math.tan(half) + r * np.sin(w) * u + r * (1 - np.cos(w)) * side)
    out.append(p[-1:])
    q = np.vstack(out)
    q = q[np.r_[True, np.hypot(*np.diff(q, axis=0).T) > 1e-6]]
    return np.vstack([q[:1], *(q[i] + (q[i + 1] - q[i]) * (np.arange(1, n + 1) / n)[:, None] for i, n in enumerate(np.maximum(1, np.round(np.hypot(*np.diff(q, axis=0).T) / ds)).astype(int)))])


def _runs(k):
    """First and last of every row of trues."""
    e = np.flatnonzero(np.diff(np.r_[False, k, False]))
    return list(zip(e[::2].tolist(), (e[1::2] - 1).tolist()))


def traced(spec, r):
    """A route laid along its surveyed line: {"line", "spans", "off", "steep", "short"}, or {"why"}. Its line only leaves the survey to round
    corners and to cross water straight."""
    m, half = spec["ground"]["map"], spec["size"] / 2
    p = max(map_math.inside(map_math.laid(m, r["survey"]), spec["center"], half), key=map_math.long)
    p = map_math.thin(p, 0.02)
    if map_math.long(p) < 2 * r["width"]:
        return {"why": f"only {map_math.long(p):.1f} m of its line lie on the ground"}
    want, need = bend_of(r), r["width"] / 2 + 0.1
    ds = max(float(np.clip(want / 5, 0.4, 4.0)), map_math.long(p) / 5000)
    q = base = _arcs(p, want, max(0.25, 0.15 * r["width"]), ds)
    wet = dryness(spec, q[:, 0], q[:, 1])[0] < need
    if wet.all():
        return {"why": "its whole line lies in water or on a bank"}
    dry = np.flatnonzero(~wet)
    first, last = int(dry[0]), int(dry[-1])
    short = round(float(along(base)[-1] - np.ptp(along(base)[[first, last]])), 1)
    base, wet = base[first:last + 1], wet[first:last + 1]
    if len(base) < 4:
        return {"why": "its whole line lies in water or on a bank"}
    for _ in range(6):
        gaps = []
        for a, b in _runs(wet):
            a, b = max(a - 2, 0), min(b + 2, len(base) - 1)
            if gaps and a - gaps[-1][1] < 6:
                gaps[-1][1] = b
            else:
                gaps.append([a, b])
        rows, held, marks, of, at = [], [], [], [], 0
        for a, b in gaps:
            long = float(np.hypot(*(base[b] - base[a])))
            if long > r["longest_bridge"]:
                return {"why": f"near {_place(base[(a + b) // 2])} its line is over water or its banks for {long:.0f} m, and longest_bridge is {r['longest_bridge']:g} m. A larger longest_bridge or a narrower bank would do"}
            n = max(2, round(long / ds))
            rows += [base[at:a], base[a] + (base[b] - base[a]) * (np.arange(n + 1) / n)[:, None]]
            start = sum(map(len, rows[:-1]))
            held += [np.zeros(a - at, bool), np.ones(n + 1, bool)]
            of += [np.arange(at, a), np.round(np.linspace(a, b, n + 1)).astype(int)]
            marks.append([start, start + n, "new"])
            at = b + 1
        q, stay, of = np.vstack([*rows, base[at:]]), np.concatenate([*held, np.zeros(len(base) - at, bool)]), np.concatenate([*of, np.arange(at, len(base))])
        for a, b, _w in marks:  # straight on for a little on either side
            for end, way in ((a, -1), (b, 1)):
                d = (q[b] - q[a]) / np.hypot(*(q[b] - q[a])) * way
                for k in (1, 2):
                    if 0 < end + way * k < len(q) - 1 and not stay[end + way * k]:
                        q[end + way * k], stay[end + way * k] = q[end] + d * ds * k, True
        stay[[0, -1]] = True
        _open(q, np.flatnonzero(~stay), want)
        over = np.zeros(len(q), bool)
        for a, b, _w in marks:
            over[a:b + 1] = True
        still = (dryness(spec, q[:, 0], q[:, 1])[0] < need) & ~over
        still[[0, -1]] = False
        if marks:  # no room to turn beside a bridge: it begins a little sooner
            tight = np.flatnonzero(radius(q) < 0.9 * want) + 1
            for a, b, _w in marks:
                k = tight[((tight >= a - 8) & (tight <= a)) | ((tight >= b) & (tight <= b + 8))]
                still[k[~over[k]]] = True
        if not still.any():
            break
        wet = wet.copy()
        wet[of[still]] = True
    q = np.clip(np.round(q, 3), np.array(spec["center"]) - half, np.array(spec["center"]) + half)
    keep = np.r_[True, np.hypot(*np.diff(q, axis=0).T) > 1e-3]
    to = np.cumsum(keep) - 1
    q, marks = q[keep], [[int(to[a]), int(to[b]), w] for a, b, w in marks]
    got = {"line": q.tolist(), "spans": marks, "short": short if short > 1 else 0, "steep": None,
           "off": round(float(max(map_math.off(q, p).max(), map_math.off(p, q).max() if short <= 1 else 0)), 3)}
    s, usual = along(q), grade_of({**r, "survey": None})
    deep, most, bank = {}, _dig_of(r), 0.0
    if marks:  # a bridge that has to clear high water stands on banks as high as it needs
        z, was, _on = profile(spec, {**r, **got}, q, s, marks, 0.95)
        got["bank"] = bank = round(float((z - was)[[k for a, b, _w in marks for k in (a, b)]].max()), 2)
        most = max(most, bank + 0.05)
    for k in (1,) if r["grade"] is not None else (1, 1.25, 1.5, 2, 2.5, 3, 4, 6, 8, 100):
        g = min(usual * k, 1.0)
        deep[g] = _deepest(spec, {**r, **got}, q, s, marks, g * 0.95)
        if deep[g] <= most:
            break
    else:
        least = min(deep.values())
        g = min(k for k, v in deep.items() if v <= least * 1.1 + 0.1)
        if r["dig"] is not None or r["grade"] is not None or deep[g] > 3 * most:
            limit = f"dig is {r['dig']:g} m" if r["dig"] is not None else f"more than {most if r['grade'] is not None else 3 * most:.1f} m is only done when dig says so"
            return {"why": f"on its line it would have to dig or fill {deep[g]:.1f} m at most {g:.0%} steep, and {limit}. " + ("Give a larger grade or dig" if r["grade"] is not None and g < 1 else "Give a larger dig")}
    if r["grade"] is None and g > usual:
        got["steep"] = round(g, 4)
    got["dig"] = round(deep[g], 3)
    return got


def _place(p):
    return f"({p[0]:.0f}, {p[1]:.0f})"


def radius(p):
    """Radius of the bend at every point but the ends."""
    k = 1
    a, b, c = p[:-2 * k], p[k:-k], p[2 * k:]
    la, lb, lc = (np.hypot(*(u - v).T) for u, v in ((b, a), (c, b), (c, a)))
    area = np.abs((b - a)[:, 0] * (c - a)[:, 1] - (b - a)[:, 1] * (c - a)[:, 0]) / 2
    return la * lb * lc / np.maximum(4 * area, 1e-9)


# ---------------------------------------------------------------- heights

def _least(h, s, grade):
    """The lowest one gets to from anywhere on the line when going up at grade: the least of h + grade * distance."""
    up = grade * s
    return np.minimum(np.minimum.accumulate(h - up) + up, np.minimum.accumulate((h + up)[::-1])[::-1] - up)


def profile(spec, r, line, s, spans, grade):
    """The height of a route all along it, never steeper than grade, and the ground there before it. Its ends lie on the ground."""
    before = without(spec, r["id"])
    x, y = line[:, 0], line[:, 1]
    got = M.land(before, x, y)
    z = got["z"].copy()
    on = np.zeros(len(s), bool)  # over water or a bank: what the ground does there does not matter
    low = np.full(len(s), -np.inf)
    pins = [(0, z[0]), (len(s) - 1, z[-1])]
    for a, b, which in spans:
        on[a + 1:b] = True
        z[a:b + 1] = np.interp(s[a:b + 1], s[[a, b]], z[[a, b]])
        if which == "new":
            _far, top = dryness(spec, x[a:b + 1], y[a:b + 1])
            if np.isfinite(top).any():
                low[[a, b]] = float(top.max()) + AIR + BEAM + 0.05
        else:
            bridge = next(q for q in spec["bridges"] if q["id"] == which)
            ends, zs = M.bridge_ends(spec, bridge)
            i = int(np.hypot(*(ends - line[a]).T).argmin())
            pins += [(a, float(zs[i])), (b, float(zs[1 - i]))]
    # no quicker up and down than the faces of the ground can follow
    k = max(1, round(max(1.5 * r["width"], ground_cell(spec)) / max(float(np.median(np.diff(s))), 1e-6)))
    smooth = np.convolve(np.pad(z, k, mode="edge"), np.ones(2 * k + 1) / (2 * k + 1), mode="valid") if len(z) > 2 * k + 1 else z
    # where it runs over a street or an earlier route it takes that one's height
    want = np.maximum(np.where(got["path"] > 0.9, got["z"], smooth), low)
    z = (_least(want, s, grade) - _least(-want, s, grade)) / 2
    z = np.maximum(z, -_least(-low, s, grade))
    for i, h in pins:
        far = np.abs(s - s[i])
        z = np.clip(z, h - grade * far, h + grade * far)
    return z, got["z"], on


def _deepest(spec, r, line, s, spans, grade):
    z, was, on = profile(spec, r, line, s, spans, grade)
    return float(np.abs(z - was)[~on].max(initial=0))


def along(line):
    return np.concatenate([[0], np.cumsum(np.hypot(*np.diff(line, axis=0).T))])


def fits(spec, r, blocked):
    """Why a line can no longer be used, or None if it can."""
    line = np.array(r["line"], float)
    s = along(line)
    half = spec["size"] / 2
    if (np.abs(line - spec["center"]) > half + 1e-6).any():
        return "the ground no longer reaches that far"
    on = np.zeros(len(line), bool)
    for a, b, which in r["spans"]:
        on[a:b + 1] = True
        if which != "new" and not any(q["id"] == which for q in spec["bridges"]):
            return f"the bridge {which} is gone"
    if len(line) > 2 and radius(line).min() < 0.93 * bend_of(r):
        return "it bends too sharply"
    far, _top = dryness(spec, line[:, 0], line[:, 1])
    ends = np.minimum(s, s[-1] - s) < r["width"]
    if (far[~on & ~ends] < r["width"] / 2 + 0.1).any() or (far[on] < 0.0).any() and any(min(far[a], far[b]) < 0.2 for a, b, w in r["spans"] if w == "new"):
        return "there is water in its way"
    why = blocked(line[~ends, 0], line[~ends, 1], r["width"] / 2 + 0.15, True)
    if why:
        return f"{why} stands in its way"
    g = grade_of(r) * 0.95
    z, was, _on = profile(spec, r, line, s, r["spans"], g)
    if np.abs(z - was)[~on].max(initial=0) > dig_of(r) * 1.25 + 0.05:
        return "the land there changed too much"
    if (np.abs(np.diff(z)) / np.maximum(np.diff(s), 1e-9)).max() > g * 1.02:
        return "it would be too steep now"
    return None


def found(spec):
    """Every route that has a way: its line, how far along each point is, its heights, its bridges and its measures."""
    if not spec.get("routes"):
        return {}

    def make():
        out = {}
        for r in spec["routes"]:
            if not r.get("line"):
                continue
            line = np.array(r["line"], float)
            s = along(line)
            z, was, on = profile(spec, r, line, s, r["spans"], grade_of(r) * 0.95)
            out[r["id"]] = {"r": r, "line": line, "s": s, "z": z, "was": was, "on": on, "half": r["width"] / 2,
                            # how far the ground lies below a road: more where its faces are wide and cut across what the road rounds
                            "sink": 0.0 if r["kind"] == "trail" else 0.07 + min(0.02 * ground_cell(spec), 0.2) + (_sag(s, z, on, 1.5 * ground_cell(spec)) if r.get("survey") else 0.0), "spans": r["spans"],
                            "bridges": [_bridge(spec, r, line, z, a, b, n) for n, (a, b) in enumerate((a, b) for a, b, w in r["spans"] if w == "new")]}
        return out
    return R._once("routes", [VERSION, M.land_key(spec)], make)


def _sag(s, z, on, wide):
    """How far the flat faces of the ground, that wide, rise over a hollow in a road that follows steep land."""
    if s[-1] <= 2 * wide:
        return 0.0
    over = (np.interp(s - wide / 2, s, z) + np.interp(s + wide / 2, s, z)) / 2 - z
    return float(np.clip(over[~on].max(initial=0), 0, 1.0))


def _bridge(spec, r, line, z, a, b, n):
    long = float(np.hypot(*(line[b] - line[a])))
    tilt = abs(z[b] - z[a]) / long
    rise = max(0.0, min(0.1 * long, 0.9 * (grade_of(r) - tilt) * long / 4))
    ends = [float(z[a]) - DECK + 0.02, float(z[b]) - DECK + 0.02]
    # a brook may run higher than the land beside it: then the deck arches over it, steeper than the road itself may be
    t = np.linspace(0, 1, max(3, int(long / 0.5) + 1))[1:-1]
    p = line[a] + (line[b] - line[a]) * t[:, None]
    side = np.array([-(line[b] - line[a])[1], (line[b] - line[a])[0]]) / long * r["width"] / 2
    p = np.vstack([p - side, p, p + side])
    t = np.tile(t, 3)
    far, top = dryness(spec, p[:, 0], p[:, 1])
    wet = np.isfinite(top)
    if wet.any():
        # a hand's width under the beams is enough here: the wish for more air is met by the heights of the ends where they can
        need = top[wet] + BEAM + 0.1 - DECK - ends[0] - (ends[1] - ends[0]) * t[wet]
        rise = max(rise, float((need / (4 * t[wet] * (1 - t[wet]))).max()))
    return {"id": f"{r['id']}.bridge{n + 1}", "from": line[a].tolist(), "to": line[b].tolist(), "width": r["width"] + (0.4 if r["kind"] == "trail" else 0.8),
            "rise": round(rise, 4), "rails": True, "zs": ends, "steepest": tilt + 4 * rise / long}


def decks(spec, q):
    """How high one drives on a route: its own heights, and over its bridges those of their arched decks."""
    z, made = q["z"].copy(), iter(q["bridges"])
    for a, b, which in q["spans"]:
        if which == "new":
            bridge = next(made)
            ends, zs = np.array([bridge["from"], bridge["to"]]), bridge["zs"]
        else:
            bridge = next(k for k in spec["bridges"] if k["id"] == which)
            ends, zs = M.bridge_ends(spec, bridge)
        way = ends[1] - ends[0]
        t = np.clip((q["line"][a:b + 1] - ends[0]) @ way / (way @ way), 0, 1)
        z[a:b + 1] = P.deck_height(bridge, ends, zs, t)
    return z


def hidden(spec, ident):
    """The earlier roads that a road lies wholly on, so that nothing of it shows: their names, or an empty list."""
    ways = found(spec)
    q = ways[ident]
    if q["r"]["kind"] == "trail" or q["bridges"]:
        return []
    side = _left(q["line"], q["s"]) * q["half"]
    p = np.vstack([q["line"] - side, q["line"], q["line"] + side])
    free, names = np.ones(len(p), bool), []
    for k, w in ways.items():
        if k == ident:
            break
        if w["r"]["kind"] == "trail":
            continue
        on = M.to_line(p[:, 0], p[:, 1], w["line"], w["s"], w["half"] + 1)[0] < w["half"] - 0.02
        if on.any():
            names.append(k)
        free &= ~on
    return [] if free.any() else names


EVEN = 8.0  # metres over which a road leans to meet the one it joins or crosses


def meet(q, earlier, x, y, h):
    """The height of a road at some places, given its own there: level across, but near an earlier road it lies as that one does."""
    if q["r"]["kind"] == "trail":
        return h
    for w in earlier:
        if w["r"]["kind"] == "trail":
            continue
        d, t = M.to_line(x, y, w["line"], w["s"], w["half"] + EVEN)
        z = np.interp(t, w["s"], w["z"])
        k = np.isfinite(d) & (np.abs(z - h) < 1.0)
        h = np.where(k, h + (z - h) * (1 - M.smooth(w["half"] + 0.4, w["half"] + EVEN, np.where(k, d, 0))), h)
    return h


def corners(spec):
    """The round corners where roads meet: between their edges, a piece of road that a car can turn on."""
    def make():
        ways, out = [q for q in found(spec).values() if q["r"]["kind"] != "trail"], []
        for n, b in enumerate(ways):
            for a in ways[:n]:
                near = a["half"] + b["half"] + 1
                if (a["line"].min(0) - near > b["line"].max(0)).any() or (b["line"].min(0) - near > a["line"].max(0)).any():
                    continue
                for p in (1, -1):
                    for q in (1, -1):
                        for sa, sb in _cross(edge(a, p), edge(b, q)):
                            c = _corner(spec, a, b, p, q, sa, sb, ways[:n])
                            if c:
                                out.append(c)
        return out
    return R._once("corners", [VERSION, M.land_key(spec)], make) if len(spec["routes"]) > 1 else []


def edge(q, side, off=0.0):
    """The left (1) or right (-1) edge of a road."""
    return q["line"] + _left(q["line"], q["s"]) * side * (q["half"] + off)


def _left(line, s):
    way = np.gradient(line, s, axis=0)
    way /= np.maximum(np.hypot(*way.T), 1e-9)[:, None]
    return np.column_stack([-way[:, 1], way[:, 0]])


def _cross(a, b):
    """Where two lines of points cross, as places between their points: [(i + share, j + share)]."""
    da, db = np.diff(a, axis=0), np.diff(b, axis=0)
    d = b[None, :-1] - a[:-1, None]
    turn = da[:, None, 0] * db[None, :, 1] - da[:, None, 1] * db[None, :, 0]
    beside = np.abs(turn) < 1e-12  # side by side: they never cross
    turn = np.where(beside, np.inf, turn)
    t = (d[..., 0] * db[None, :, 1] - d[..., 1] * db[None, :, 0]) / turn
    u = (d[..., 0] * da[:, None, 1] - d[..., 1] * da[:, None, 0]) / turn
    i, j = np.nonzero((t >= 0) & (t < 1) & (u >= 0) & (u < 1) & ~beside)
    return [(float(x + t[x, y]), float(y + u[x, y])) for x, y in zip(i, j)]


def _corner(spec, a, b, p, q, ia, ib, earlier):
    """One corner between edge p of road a and edge q of road b, or None where there is no room for it."""
    legs = []
    for w, i, side, other, k, far in ((a, ia, p, b, ib, q), (b, ib, q, a, ia, p)):
        t = np.arange(len(w["s"]))
        s = float(np.interp(i, t, w["s"]))
        way = _at(w["line"], w["s"], s + 0.5) - _at(w["line"], w["s"], s - 0.5)
        n = min(int(k), len(other["s"]) - 1)
        go = 1 if way @ (_left(other["line"], other["s"])[n] * far) > 0 else -1
        legs.append({"w": w, "s": s, "side": side, "go": go, "way": go * way / max(np.hypot(*way), 1e-9), "room": (w["s"][-1] - s if go > 0 else s) - 0.3})
    if abs(np.interp(legs[0]["s"], a["s"], a["z"]) - np.interp(legs[1]["s"], b["s"], b["z"])) > 0.5:
        return None
    turn = math.acos(float(np.clip(legs[0]["way"] @ legs[1]["way"], -1, 1)))
    if not math.radians(25) < turn < math.radians(165):
        return None
    wide = float(np.clip(0.6 * (a["half"] + b["half"]) + 2, 3, 9))
    long = min(wide / math.tan(turn / 2), 12.0, legs[0]["room"], legs[1]["room"])
    if long < 0.6:
        return None
    wide = long * math.tan(turn / 2)
    n = max(4, math.ceil(long / 0.5))
    inner, high = [], []
    for g in legs:
        w, s = g["w"], g["s"] + g["go"] * np.linspace(0, long, n + 1)
        if any(s.min() < w["s"][y] and s.max() > w["s"][x] for x, y, _w in w["spans"]):
            return None  # its road is on a bridge there
        line = edge(w, g["side"])
        inner.append(_at(line, w["s"], s))
        h = np.interp(s, w["s"], w["z"])
        high.append(h if w is a else meet(b, earlier, *inner[-1].T, h))
        g["from"], g["to"] = sorted((float(s[0]), float(s[-1])))
    e0, e1 = inner[0][-1], inner[1][-1]
    d0, d1 = (inner[k][-2] - inner[k][-1] for k in (0, 1))
    k = 4 / 3 * math.tan((math.pi - turn) / 4) * wide
    t = np.linspace(0, 1, 2 * n + 1)[:, None]
    c0, c1 = e0 + d0 / np.hypot(*d0) * k, e1 + d1 / np.hypot(*d1) * k
    arc = e0 * (1 - t) ** 3 + 3 * c0 * t * (1 - t) ** 2 + 3 * c1 * t * t * (1 - t) + e1 * t ** 3
    if (dryness(spec, arc[:, 0], arc[:, 1])[0] < 0.3).any() or (np.abs(arc - spec["center"]) > spec["size"] / 2).any():
        return None
    both = np.vstack([inner[0][::-1], inner[1][1:]])
    z = np.concatenate([high[0][::-1], high[1][1:]])
    return {"a": a["r"]["id"], "b": b["r"]["id"], "inner": both, "arc": arc, "z": z, "arc_z": z[0] + (z[-1] - z[0]) * t[:, 0], "radius": wide,
            "legs": {g["w"]["r"]["id"]: (g["side"], g["from"], g["to"]) for g in legs}, "sink": max(a["sink"], b["sink"])}


def _at(p, s, t):
    return np.stack([np.interp(t, s, p[:, k]) for k in range(p.shape[1])], -1)


def bed(spec):
    """The round corners as short wide ways, for whatever has to be level under them or stay off them."""
    out = []
    for c in corners(spec):
        line = (c["inner"] + c["arc"]) / 2
        line, k = line[1:-1], np.r_[True, np.hypot(*np.diff(line[1:-1], axis=0).T) > 1e-4]
        line, z = line[k], ((c["z"] + c["arc_z"]) / 2)[1:-1][k]
        if len(line) > 1:
            out.append({"line": line, "s": along(line), "z": z, "half": float(np.hypot(*(c["arc"] - c["inner"]).T).max()) / 2, "sink": c["sink"], "spans": [], "bridges": [], "of": (c["a"], c["b"])})
    return out


# ---------------------------------------------------------------- the ground

def _stretches(q):
    """The pieces of a route that lie on the ground."""
    out, a = [], 0
    for x, y, _w in sorted(q["spans"]):
        if x > a:
            out.append((a, x))
        a = y
    if a < len(q["line"]) - 1:
        out.append((a, len(q["line"]) - 1))
    return out


def lay(spec):
    """What shapes the ground: level across the route, and slopes beside it no steeper than earth lies."""
    if not any(r.get("line") for r in spec["routes"]):
        return None
    ways = found(spec)
    ways = [*ways.values(), *({**q, "r": ways[q["of"][1]]["r"]} for q in bed(spec))]
    cell = ground_cell(spec)

    def shape(x, y, z, path):
        taken = np.zeros(len(x))  # the bed of an earlier route is left as it is by one that joins or crosses it
        for n, q in enumerate(ways):
            r, half = q["r"], q["half"]
            edge = half + shoulder(r) + 1.45 * cell
            span = 1.3 * dig_of(r) / 0.6 + 0.5
            if r.get("survey"):
                span = max(span, edge)
            reach = edge + span
            pieces = [(q["line"][a:b + 1], q["s"][a:b + 1]) for a, b in _stretches(q)]
            d, at = np.full(len(x), np.inf), np.zeros(len(x))
            for line, s in pieces:
                e, t = M.to_line(x, y, line, s, reach)
                k = e < d
                d[k], at[k] = e[k], t[k]
            d[C.behind(spec, [q["line"][0], q["line"][-1]], x, y)] = np.inf
            near = np.flatnonzero(d < reach)
            if not len(near):
                continue
            dn, h = d[near], np.interp(at[near], q["s"], q["z"])
            if "of" not in q:
                h = meet(q, ways[:n], x[near], y[near], h)
            out = np.maximum(dn - edge, 0)
            bed = h - q["sink"]
            new = np.clip(z[near], bed - 0.6 * out, bed + 0.7 * out)
            most = (0.6 * span + edge) * np.maximum(1 - out / span, 0) + 0.6 * (span - out)  # on land steeper than its banks they must meet it all the same
            new = z[near] + np.clip(new - z[near], -most, most)
            ease = 1 - M.smooth(reach - 0.5, reach, dn)
            z[near] += (new - z[near]) * ease * (1 - taken[near])
            taken[near] = np.maximum(taken[near], 1 - M.smooth(edge, edge + 0.6, dn))
            wob = 0.12 * r["width"] * M.noise(x[near] * 1.3, y[near] * 1.3, M.stream_key(spec["seed"], r["id"])) if r["kind"] == "trail" else 0
            for b in q["bridges"]:  # what would come up through its deck is dug away
                ends = np.array([b["from"], b["to"]])
                long = math.dist(*ends)
                wide = b["width"] / 2 + 0.1 + 1.45 * cell
                e, t = M.to_line(x, y, ends, np.array([0, long]), wide + 3)
                way = (ends[1] - ends[0]) / long
                ahead = (x - ends[0, 0]) * way[0] + (y - ends[0, 1]) * way[1]
                k = np.flatnonzero(np.isfinite(e) & (ahead > 0.7 * cell) & (ahead < long - 0.7 * cell))  # not the ground its ends rest on
                share = t[k] / long
                deck = b["zs"][0] + (b["zs"][1] - b["zs"][0]) * share + DECK + b["rise"] * 4 * share * (1 - share)
                under = deck - 0.12 - np.minimum(0.5 * np.minimum(t[k], long - t[k]), 0.35) + 0.8 * np.maximum(e[k] - wide, 0)
                z[k] = np.minimum(z[k], np.where(e[k] < wide + 2.5, under, np.inf))
            full = half * 0.84 if r["kind"] == "trail" else half + 0.15
            path[near] = np.maximum(path[near], 1 - M.smooth(full, full + max(0.4 * half, 0.35), dn + wob))
        return z, path
    return shape
