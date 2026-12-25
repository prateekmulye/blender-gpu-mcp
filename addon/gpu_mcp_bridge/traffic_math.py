"""How cars move on the roads of an editable world. numpy only.

The roads are read as a net of lanes that meet at crossings. Every car gets a way through the net and a moment to set out.
Then a whole round is driven through in small steps: each car follows the one ahead, brakes for bends, and enters a crossing
only when nobody whose way it would cut is in it and there is room to leave it again, so a crossing is never blocked. The
round is driven until it repeats itself. If it does not, or if somebody is stuck, there are too many cars and it is tried
with fewer."""

import math

import numpy as np

from . import editable_math as M

VERSION = 1
RATE = 8  # moments kept per second
DT = 0.1
WIDE = 0.46  # a car's width with its mirrors, for its length
AXLES = 0.6  # between its axles
PULL, STOP, GAP, HEAD = 1.6, 2.4, 1.7, 1.25  # how fast it speeds up and slows down, metres kept standing, seconds kept driving
SIDEWAYS = 2.6  # how hard it takes a bend, in m/s2
AMBER = 2.5


def lanes(road, size):
    """How many lanes a road has for cars of a length: 2, 1 for one way, or 0."""
    w = 2 * road["half"]
    return 2 if w >= 2 * (WIDE * size + 0.45) else 1 if w >= WIDE * size + 0.8 else 0


class Net:
    """The roads, where they meet, and which way one may go."""

    def __init__(self, roads, size, left=False):
        self.roads, self.size, self.side = {r["id"]: r for r in roads}, size, -1 if left else 1
        seeds = []
        for i, a in enumerate(roads):
            for b in roads[:i]:
                seeds += _meet(a, b)
        near = 1.6 * size + 3
        self.crossings = []
        for seed in seeds:
            hit = [c for c in self.crossings if any(k in c and c[k][0] - near < seed[k][1] and seed[k][0] - near < c[k][1] for k in seed)]
            for c in hit:
                self.crossings.remove(c)
                for k, (lo, hi) in c.items():
                    seed[k] = (min(lo, seed[k][0]), max(hi, seed[k][1])) if k in seed else (lo, hi)
            self.crossings.append(seed)
        self.crossings.sort(key=lambda c: sorted((k, v) for k, v in c.items()))
        self.on = {k: sorted((c[k][0], c[k][1], j) for j, c in enumerate(self.crossings) if k in c) for k in self.roads}

    def two(self, k):
        return self.roads[k]["lanes"] == 2

    def exits(self, j, k, way):
        """Where one may leave a crossing that was entered on a road: (road, direction)."""
        out = []
        for q, (lo, hi) in sorted(self.crossings[j].items()):
            if hi < self.roads[q]["s"][-1] - 1.2 * self.size and (q, way) != (k, -1):
                out.append((q, 1))
            if lo > 1.2 * self.size and self.two(q) and (q, way) != (k, 1):
                out.append((q, -1))
        return out

    def gates(self):
        """Ends of roads where cars come in."""
        out = []
        for k, r in self.roads.items():
            on, long = self.on[k], r["s"][-1]
            if not on or on[0][0] > 1.2 * self.size:
                out.append((k, 1))
            if self.two(k) and (not on or on[-1][1] < long - 1.2 * self.size):
                out.append((k, -1))
        return out

    def lane(self, k, way, a, b):
        """Points along a lane between two places of its road, in the direction of travel."""
        r = self.roads[k]
        s = np.linspace(a, b, max(2, int(abs(b - a) / 0.5) + 1))
        p = np.column_stack([*(np.interp(s, r["s"], r["line"][:, c]) for c in (0, 1)), np.interp(s, r["s"], r["z"])])
        h = np.column_stack([np.interp(s + 0.75, r["s"], r["line"][:, c]) - np.interp(s - 0.75, r["s"], r["line"][:, c]) for c in (0, 1)])
        h *= way / np.maximum(np.linalg.norm(h, axis=1), 1e-9)[:, None]
        off = self.side * r["half"] / 2 if self.two(k) else 0.0
        return p + np.column_stack([h[:, 1], -h[:, 0], 0 * h[:, 0]]) * off, h

    def height(self, j, p):
        """About how high the roads of a crossing are at some places: as high as the nearest of them."""
        best, z = np.full(len(p), np.inf), p[:, 2].copy()
        for k in self.crossings[j]:
            r = self.roads[k]
            d, t = M.to_line(p[:, 0], p[:, 1], r["line"], r["s"], 2 * r["half"] + 20)
            near = d < best
            best, z = np.where(near, d, best), np.where(near, np.interp(t, r["s"], r["z"]), z)
        return z

    def trip(self, rng, gate):
        """A way from one gate to an end of a road: its points, its lanes and its crossings. None if it does not get out."""
        k, way = gate
        s = 0.0 if way > 0 else self.roads[k]["s"][-1]
        pts, lanes_, zones, long = [], [], [], 0.0
        for _ in range(16):
            ahead = [c for c in (self.on[k] if way > 0 else self.on[k][::-1]) if ((c[0] if way > 0 else c[1]) - s) * way > -1e-6]
            stop = (ahead[0][0] if way > 0 else ahead[0][1]) if ahead else (self.roads[k]["s"][-1] if way > 0 else 0.0)
            if (stop - s) * way > 0.05:
                p, h = self.lane(k, way, s, stop)
                m = _long(p)
                lanes_.append(((k, way), long, long + m, way * s, way * stop))
                pts.append(p)
                long += m
            elif not pts:
                return None
            if not ahead:
                q = np.vstack([pts[0], *(x[1:] for x in pts[1:])])
                return {"p": q, "length": long, "lanes": lanes_, "zones": zones}
            j = ahead[0][2]
            out = self.exits(j, k, way)
            if not out:
                return None
            on = [e for e in out if e == (k, way)]
            e = on[0] if on and rng.random() < 0.5 else out[int(rng.integers(len(out)))]
            c = self.crossings[j][e[0]]
            s2 = c[1] if e[1] > 0 else c[0]
            pa, ha = self.lane(k, way, stop, stop)
            pb, hb = self.lane(*e, s2, s2)
            if e == (k, way) and len(self.crossings[j]) and abs(s2 - stop) > 0:
                p, _h = self.lane(k, way, stop, s2)  # straight on follows the road itself
            else:
                p = _curve(pa[0], ha[0], pb[0], hb[0])
                p[:, 2] = self.height(j, p)
            m = _long(p)
            zones.append({"at": j, "in": long, "out": long + m, "from": (k, way), "to": e, "p": p})
            lanes_.append((("in", j, k, way), long, long + m, 0.0, m))
            pts.append(p)
            long += m
            k, way = e
            s = s2
        return None


def _long(p):
    return float(np.linalg.norm(np.diff(p[:, :2], axis=0), axis=1).sum())


def _curve(a, ha, b, hb):
    """From one lane into another, as a circle where both are as far from the corner."""
    d = math.dist(a[:2], b[:2])
    turn = math.acos(float(np.clip(ha @ hb, -1, 1)))
    k = d * (2 / 3 * math.tan(turn / 4) / math.sin(turn / 2) if turn > 1e-3 else 1 / 3)
    t = np.linspace(0, 1, max(6, int(d / 0.4)))[:, None]
    p = a[:2] * (1 - t) ** 3 + 3 * (a[:2] + ha * k) * t * (1 - t) ** 2 + 3 * (b[:2] - hb * k) * t * t * (1 - t) + b[:2] * t ** 3
    return np.column_stack([p, a[2] + (b[2] - a[2]) * t])


def _meet(a, b):
    """Where two roads touch: for each place, the stretch of either that lies in the crossing."""
    da, ta = M.to_line(*a["line"].T, b["line"], b["s"], a["half"] + b["half"] + 10)
    db, _t = M.to_line(*b["line"].T, a["line"], a["s"], a["half"] + b["half"] + 10)
    corner = float(np.clip(0.6 * (a["half"] + b["half"]) + 2, 3, 9))  # as round as the roads are there
    wide = a["half"] + corner
    out = []
    for lo, hi in _runs(da < b["half"] + corner):
        i = lo + int(da[lo:hi + 1].argmin())
        if da[i] > max(a["half"], b["half"]) + 1.0 or abs(float(np.interp(ta[i], b["s"], b["z"])) - a["z"][i]) > 2:
            continue
        j = int(np.abs(b["s"] - ta[i]).argmin())
        run = next(((x, y) for x, y in _runs(db < wide) if x - 1 <= j <= y + 1), None)
        if run:
            out.append({a["id"]: (float(a["s"][lo]), float(a["s"][hi])), b["id"]: (float(b["s"][run[0]]), float(b["s"][run[1]]))})
    return out


def _runs(on):
    k = np.flatnonzero(np.diff(np.r_[False, on, False].astype(int)))
    return [(int(a), int(b) - 1) for a, b in zip(k[::2], k[1::2])]


def even(p, n):
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p[:, :2], axis=0), axis=1))]
    t = np.linspace(0, s[-1], n + 1)
    return np.column_stack([np.interp(t, s, p[:, k]) for k in range(p.shape[1])])


def limits(p, length, speed):
    """How fast a car may be at each point of its way: slower in bends, and slowing down in time before them."""
    n = len(p) - 1
    step = length / n
    k = max(1, round(1.2 / step))
    pad = np.vstack([p[0] + (p[0] - p[1]) * np.arange(k, 0, -1)[:, None], p, p[-1] + (p[-1] - p[-2]) * np.arange(1, k + 1)[:, None]])
    d1, d2 = pad[k:-k] - pad[:-2 * k], pad[2 * k:] - pad[k:-k]
    turn = (np.arctan2(d2[:, 1], d2[:, 0]) - np.arctan2(d1[:, 1], d1[:, 0]) + math.pi) % math.tau - math.pi
    bend = np.abs(turn) / (k * step)
    v = np.minimum(speed, np.sqrt(SIDEWAYS / np.maximum(bend, 1e-4)))
    for i in range(n - 1, -1, -1):
        v[i] = min(v[i], math.sqrt(v[i + 1] ** 2 + 2 * 1.8 * step))
    return np.maximum(v, min(1.0, speed))


# ---------------------------------------------------------------- lights

def cycle(seconds):
    """Seconds until the lights repeat: a whole number of times in a round."""
    return seconds / max(1, round(seconds / 24))


class Lights:
    """Which road has green at a crossing, by the time alone."""

    def __init__(self, net, seconds):
        self.net, self.cycle = net, cycle(seconds)

    def times(self, j, k):
        """When a road's green, its amber and its red begin in the cycle."""
        roads = sorted(self.net.crossings[j])
        each = self.cycle / len(roads)
        begin = roads.index(k) * each - 3.7 * j
        return begin, begin + each - AMBER - 1.5, begin + each - 1.5

    def phase(self, j, k, t):
        """("green", seconds left), ("amber", ...) or ("red", 0) for a road."""
        green, amber, red = self.times(j, k)
        u = (t - green) % self.cycle
        return ("green", amber - green - u) if u < amber - green else ("amber", red - green - u) if u < red - green else ("red", 0.0)


# ---------------------------------------------------------------- driving

def _cut(a, b, wide):
    """Whether two ways through one crossing come too near each other."""
    if a["from"] == b["from"]:
        return False  # one behind the other
    d = ((a["p"][:, None, :2] - b["p"][None, :, :2]) ** 2).sum(-1).min()
    return d < (wide + 0.7) ** 2


def _eta(way, v, speed):
    """Seconds until a car that speeds up gently has gone some way."""
    if way <= 0:
        return 0.0
    top = 0.8 * speed
    v = min(v, top)
    ramp = (top * top - v * v) / (2 * 1.1)
    return (math.sqrt(v * v + 2 * 1.1 * way) - v) / 1.1 if way < ramp else (top - v) / 1.1 + (way - ramp) / top


def drive(net, trips, starts, seconds, speed, lights=None, rounds=9):
    """Where each car is at each step of a round that repeats itself: [car, step], nan while it is not on the road. Or the number of a car that is one too many, and why."""
    size, wide = net.size, WIDE * net.size
    steps = round(seconds / DT)
    n = len(trips)
    half = size / 2
    cut = {}

    def cuts(a, b, x, y):
        key = (min(a, b), max(a, b), x if a < b else y, y if a < b else x)
        if key not in cut:
            cut[key] = _cut(trips[a]["zones"][x], trips[b]["zones"][y], wide)
        return cut[key]
    vmax = [t["vmax"] for t in trips]
    first, last = half + 0.1, [t["length"] - half - 0.1 for t in trips]
    s, v, on = [0.0] * n, [0.0] * n, [False] * n
    zone, held, asked, wait = [0] * n, [False] * n, [None] * n, []
    lane = [0] * n
    before, still, longest, ran = None, [0.0] * n, 0.0, 0
    for r in range(rounds):
        now = np.full((n, steps), np.nan)
        arrived = [False] * n
        longest, ran = 0.0, 0
        for step in range(steps):
            t = step * DT
            clock = r * seconds + t
            for i in range(n):
                if starts[i] == step:
                    if on[i] or i in wait:
                        return i, "a drive takes longer than a round"
                    wait.append(i)
            # who is where
            places = {}
            for i in range(n):
                if not on[i]:
                    continue
                ls = trips[i]["lanes"]
                while lane[i] < len(ls) - 1 and s[i] > ls[lane[i]][2]:
                    lane[i] += 1
                key, a, b, sa, sb = ls[lane[i]]
                places.setdefault(key, []).append((sa + (s[i] - a) / max(b - a, 1e-9) * (sb - sa), i))
            for q in places.values():
                q.sort()
            for i in list(wait):
                key, a, b, sa, sb = trips[i]["lanes"][0]
                at = sa + first
                room = min((x - at for x, _q in places.get(key, [])), default=99.0)
                if room > size + GAP + 2.0:
                    wait.remove(i)
                    s[i], on[i], lane[i], zone[i], held[i], asked[i], still[i] = first, True, 0, 0, False, None, 0.0
                    v[i] = min(float(vmax[i][0]), math.sqrt(2 * STOP * max(room - size - GAP, 0.0)))
                    if trips[i]["zones"]:  # slow enough to stop before a crossing that is close by
                        v[i] = min(v[i], math.sqrt(2 * STOP * max(trips[i]["zones"][0]["in"] - first - half, 0.0)))
                    places.setdefault(key, []).append((at, i))
                    places[key].sort()
            # who may enter a crossing
            queue = []
            for i in range(n):
                if not on[i] or zone[i] >= len(trips[i]["zones"]):
                    continue
                z = trips[i]["zones"][zone[i]]
                front = z["in"] - s[i] - half
                if held[i]:
                    colour, left = lights.phase(z["at"], z["from"][0], clock) if lights is not None and front > 0 else ("green", 99.0)
                    if colour == "green" and left < 90:
                        left += AMBER
                    if left < 90 and _eta(front, v[i], speed) > left - 0.3 and front > v[i] ** 2 / (2 * 3.2) + 0.02:
                        held[i] = False  # it would come at red, and can still stop
                    else:
                        continue
                if front < v[i] ** 2 / 3 + 9:
                    if asked[i] is None:
                        asked[i] = clock
                    queue.append((asked[i], i))
            holders = {}
            for i in range(n):
                if on[i]:
                    for x, z in enumerate(trips[i]["zones"][:zone[i] + 1]):
                        if (x < zone[i] or held[i]) and s[i] - half - 0.3 < z["out"]:
                            holders.setdefault(z["at"], []).append((i, x))
            turned = {}
            for _t, i in sorted(queue):
                x = zone[i]
                z = trips[i]["zones"][x]
                front = z["in"] - s[i] - half
                if lights is not None:
                    colour, left = lights.phase(z["at"], z["from"][0], clock)
                    if colour != "green" or _eta(front, v[i], speed) > left + AMBER - 0.6:
                        continue
                ahead = [(q, y) for q, y in holders.get(z["at"], [])]
                same = sum(trips[q]["zones"][y]["to"] == z["to"] for q, y in ahead)
                key = z["to"]
                way = next(((a, b, sa, sb) for k, a, b, sa, sb in trips[i]["lanes"] if k == key and a >= z["out"] - 1e-6), None)
                room = min((q - way[2] - half for q, _i in places.get(key, []) if q >= way[2] - 1e-6), default=99.0) if way else 99.0
                fits = room > (same + 1) * (size + GAP) + 0.5
                blocked = any(cuts(i, q, x, y) for q, y in ahead)
                if fits and not blocked and not any(cuts(i, q, x, y) for q, y in turned.get(z["at"], [])):
                    held[i] = True
                    holders.setdefault(z["at"], []).append((i, x))
                elif fits:
                    turned.setdefault(z["at"], []).append((i, x))  # those that came later do not slip in before it
            # drive on
            new = []
            for i in range(n):
                if not on[i]:
                    continue
                trip, best, slow = trips[i], 1e9, 0.0
                for x in range(lane[i], len(trip["lanes"])):
                    key, a, b, sa, sb = trip["lanes"][x]
                    if a - s[i] > 70:
                        break
                    mine = sa + (s[i] - a) / max(b - a, 1e-9) * (sb - sa) if x == lane[i] else sa - 1e-6
                    q = next(((y, j) for y, j in places.get(key, []) if j != i and (y > mine or y == mine and j > i)), None)
                    if q:
                        best, slow = a + (q[0] - sa) / max(abs(sb - sa), 1e-9) * (b - a) - s[i] - size, v[q[1]]
                        break
                x = zone[i] + held[i]  # the next crossing it may not enter yet: one may follow close behind the one it is in
                if x < len(trip["zones"]):
                    d = trip["zones"][x]["in"] - s[i] - half + GAP - 0.6
                    if d < best:
                        best, slow = d, 0.0
                top = float(np.interp(s[i] + v[i] * 0.3, trip["at"], vmax[i]))
                want = GAP + max(0.0, v[i] * HEAD + v[i] * (v[i] - slow) / (2 * math.sqrt(PULL * STOP)))
                acc = PULL * (1 - (v[i] / top) ** 4 - (want / max(best, 0.05)) ** 2)
                new.append((i, max(-6.0, acc)))
            for i, acc in new:
                was = v[i]
                v[i] = max(0.0, was + acc * DT)
                if v[i] < 0.03 and acc < 0.05:
                    v[i] = 0.0
                go = (was + v[i]) / 2 * DT
                z = trips[i]["zones"]
                if zone[i] < len(z) and s[i] + half <= z[zone[i]]["in"] < s[i] + go + half and lights is not None and lights.phase(z[zone[i]]["at"], z[zone[i]]["from"][0], clock)[0] == "red":
                    ran += 1
                now[i, step] = s[i]
                s[i] += go
                still[i] = still[i] + DT if v[i] < 0.1 else 0.0
                longest = max(longest, still[i])
                if zone[i] < len(z) and held[i] and s[i] > z[zone[i]]["in"] + half:
                    zone[i], held[i], asked[i] = zone[i] + 1, False, None
                if s[i] >= last[i]:
                    on[i], arrived[i] = False, True
            if longest > seconds * 0.9:
                return int(np.argmax(still)), "some would wait for ever"
        if before is not None and all(arrived) and (np.isnan(before) == np.isnan(now)).all() and np.nanmax(np.abs(before - now), initial=0) < 0.004:
            return {"s": now, "wait": longest, "ran": ran}, ""
        before = now
    return n - 1, "the round never comes to repeat itself" if all(arrived) else "not all arrive within a round"


def trail(p, length, base):
    """Where the rear axle is for each place of the front one: it is drawn along, so it cuts the corner. Its places and how far it went."""
    fine = max(1, math.ceil(length / (len(p) - 1) / 0.1))
    n = (len(p) - 1) * fine
    k = np.arange(n + 1) / fine
    q = np.column_stack([np.interp(k, np.arange(len(p)), p[:, c]) for c in (0, 1)]).tolist()
    hx, hy = q[1][0] - q[0][0], q[1][1] - q[0][1]
    d = math.hypot(hx, hy) or 1.0
    x, y, went = q[0][0] - hx / d * base, q[0][1] - hy / d * base, 0.0
    out = [(x, y, 0.0)]
    for i, (fx, fy) in enumerate(q[1:], 1):
        hx, hy = fx - x, fy - y
        d = math.hypot(hx, hy)
        go = d - base
        x, y, went = x + hx / d * go, y + hy / d * go, went + go
        if i % fine == 0:
            out.append((x, y, went))
    out = np.array(out)
    return out[:, :2], out[:, 2]


def boxes(p, rear, length, run, size):
    """Middle and direction of a car at each moment, from where its middle is along its way."""
    f, b = (_at(q[:, :2], length, run + AXLES / 2 * size) for q in (p, rear))
    d = f - b
    d /= np.maximum(np.linalg.norm(d, axis=-1), 1e-9)[..., None]
    return (f + b) / 2, d


def _at(p, length, s):
    n = len(p) - 1
    u = np.clip(np.nan_to_num(s) / length, 0, 1) * n
    i = np.minimum(u.astype(int), n - 1)
    f = (u - i)[..., None]
    return p[i] * (1 - f) + p[i + 1] * f


def apart(a, b, size):
    """How near two cars come: [moment, xy] middles and directions. 0 when they touch."""
    (ma, da), (mb, db) = a, b
    k = np.flatnonzero(np.hypot(*(ma - mb).T) < 2.2 * size)
    if not len(k):
        return np.inf
    corner = np.array([[1, 1], [1, -1], [-1, -1], [-1, 1]]) * [size / 2, WIDE * size / 2]
    pts = [m[k][:, None] + corner[None, :, :1] * d[k][:, None] + corner[None, :, 1:] * np.stack([-d[k][:, 1], d[k][:, 0]], -1)[:, None] for m, d in ((ma, da), (mb, db))]
    best = np.inf
    for x, (m, d) in ((pts[0], (mb[k], db[k])), (pts[1], (ma[k], da[k]))):
        for tight in (x, (x + np.roll(x, 1, 1)) / 2):
            r = tight - m[:, None]
            q = np.stack([np.abs((r * d[:, None]).sum(-1)) - size / 2, np.abs(r[..., 1] * d[:, None, 0] - r[..., 0] * d[:, None, 1]) - WIDE * size / 2], -1)
            best = min(best, float((np.linalg.norm(np.maximum(q, 0), axis=-1) + np.minimum(q.max(-1), 0)).min()))
    return max(best, 0.0)


def plan(roads, seed, count, size, speed, seconds, left=False, signals=False):
    """The drives of as many cars as have room, at most count."""
    net = Net(roads, size, left)
    gates = net.gates()
    if not gates:
        return {"n": 0, "why": "none of these roads has an end where cars could come in", "net": net}
    lights = Lights(net, seconds) if signals else None
    trips = []
    for i in range(count):
        rng = np.random.default_rng([seed, i])
        for _ in range(20):
            got = net.trip(rng, gates[(i + _) % len(gates)])
            if got and got["length"] > 3 * size:
                m = max(24, int(got["length"] / 0.5))
                q = even(got["p"], m)
                got.update({"vmax": limits(q, got["length"], speed * float(rng.uniform(0.88, 1.08))), "at": np.linspace(0, got["length"], m + 1), "kin": float(rng.random())})
                got["begin"] = float(rng.random())
                trips.append(got)
                break
    if not trips:
        return {"n": 0, "why": "no way through these roads is long enough for a car", "net": net}
    use, why, most, times = list(trips), "", round(seconds / DT), [((i * 0.6180339887) % 1.0 + 0.1 * t["begin"] / len(trips)) % 1.0 for i, t in enumerate(trips)]
    while use:
        n = len(use)
        starts = [int(t * most) for t in times]
        got, said = drive(net, use, starts, seconds, speed, lights)
        out = got
        if isinstance(got, dict):
            m = min(8192, max(int(seconds * RATE), 240, *(int(t["length"] / 0.5) for t in use)))
            keep = np.linspace(0, most, m + 1)
            i0 = np.minimum(keep.astype(int), most - 1)
            runs = []
            for row in got["s"]:
                ring = np.r_[row, row[:1]]
                runs.append(ring[i0] + (ring[i0 + 1] - ring[i0]) * (keep - i0))
            paths = [even(t["p"], m) for t in use]
            rears = [trail(p, t["length"], AXLES * size) for p, t in zip(paths, use)]
            shapes = [boxes(p, q[0], t["length"], r, size) for p, q, t, r in zip(paths, rears, use, runs)]
            near, out = np.inf, n - 1
            for i in range(n):
                for j in range(i):
                    k = ~(np.isnan(runs[i]) | np.isnan(runs[j]))
                    if k.any():
                        d = apart((shapes[i][0][k], shapes[i][1][k]), (shapes[j][0][k], shapes[j][1][k]), size)
                        if d < near:
                            near, out = d, i
            if near > 0.3:
                return {"n": n, "why": why, "net": net, "lights": lights, "trips": use, "runs": runs, "paths": paths, "rears": rears, "near": near, "wait": got["wait"], "ran": got["ran"]}
            said = "two would come nearer than 0.3 m"
        why = said
        drop = {out, *range(n - max(0, n // 12), n)}  # the one in the way, and of many some more, so that it does not take long
        use, times = ([v for i, v in enumerate(q) if i not in drop] for q in (use, times))
    return {"n": 0, "why": why, "net": net}
