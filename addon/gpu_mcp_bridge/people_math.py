"""People on foot: who is where at each moment of a round that repeats itself. Numpy only.

Everybody walks a closed way: along a path, a while of standing, and back on the other side. One after the other they are
given a stretch, a beginning and waits that keep them clear of all who have a way already, so nobody can touch or get
stuck. Who finds no such way is left out, and that is told."""

import math

import numpy as np

VERSION = 1
RATE = 8  # moments kept per second
BODY = 0.26  # half the width of the shoulders
CLEAR = 0.12  # air between two people at least
STEP = 0.72  # metres a step takes at a normal pace, for somebody 1.75 m tall
AHEAD = 1.55  # how many times more room somebody who walks needs ahead and behind, for legs and arms
START = 0.9  # m/s2, how gently one sets off and stops
SLOT = 0.95  # from one to the next in a queue
BESIDE = 0.78  # from one friend to the next
TRIES = 120


class Way:
    """A path by its length, with places beside its middle."""

    def __init__(self, line):
        self.p = np.asarray(line, float)[:, :2]
        self.s = np.r_[0, np.cumsum(np.hypot(*np.diff(self.p, axis=0).T))]
        d = np.gradient(self.p, axis=0)
        d /= np.maximum(np.linalg.norm(d, axis=1), 1e-9)[:, None]
        self.right = np.column_stack([d[:, 1], -d[:, 0]])

    def at(self, s, off):
        p, r = (np.column_stack([np.interp(s, self.s, q[:, c]) for c in (0, 1)]) for q in (self.p, self.right))
        return p + r * np.asarray(off)[..., None]


def there_and_back(way, a, b, off, back, n=241):
    """The closed way: on its right side from a to b, round, and back on the other. For each of its points how far along the
    path it is and how far to the right; and the point where b is reached."""
    s = np.linspace(a, b, n)
    u = np.linspace(0, math.pi, 13)[1:-1]
    mid, reach = (off - back) / 2, (off + back) / 2
    along = np.concatenate([s, np.clip(b + reach * np.sin(u), 0, way.s[-1]), s[::-1], np.clip(a - reach * np.sin(u), 0, way.s[-1]), s[:1]])
    side = np.concatenate([np.full(n, off), mid + reach * np.cos(u), np.full(n, -back), mid - reach * np.cos(u), [off]])
    return along, side, n - 1 + 6


def dodge(way, along, side, low, high, mates, others, room, cars, car):
    """How far to step aside at each moment, so that nobody comes near: the way with the fewest and smallest steps, that
    ends where it began. Or None."""
    k = RATE // 2  # looks twice a second
    s, o = along[::k], side[::k]
    m, bins = len(s), np.arange(-12, 13) * 0.14
    lat = o[:, None] + bins
    bad = (lat < low) | (lat > high)
    near = [(q[::k], w[::k]) for q, w in zip(others, heading(others))] if len(others) else []
    own = heading(way.at(along, side))[::k]
    for j in range(mates):
        p = way.at(np.repeat(s, len(bins)), (lat - j * BESIDE).ravel()).reshape(m, len(bins), 2)
        for q, w in near:
            bad |= apart(p - q[:, None], own[:, None], w[:, None]) < (room + 0.05) ** 2
        if cars:
            bad |= np.stack([~off_the_cars(p[:, i], [c[::k] for c in cars], car) for i in range(len(bins))], 1)
    first = int(np.argmin(np.where(bad[0], 99, np.abs(bins))))
    if bad[0, first] or bad.all(1).any():
        return None
    far = np.abs(bins[:, None] - bins[None])
    step = np.where(far < 0.3, far * far * 4, 1e9)  # as far as one steps aside in half a second
    cost, came = np.full(len(bins), 1e9), np.zeros((m + 1, len(bins)), int)
    cost[first] = 0
    for i in range(1, m + 1):
        all_ = cost[:, None] + step
        came[i] = all_.argmin(0)
        cost = all_.min(0) + np.where(bad[i % m], 1e9, 0.08 * np.abs(bins))
    if cost[first] >= 1e8:
        return None
    pick = [first]
    for i in range(m, 0, -1):
        pick.append(int(came[i][pick[-1]]))
    e = bins[pick[::-1]]
    e = np.interp(np.arange(len(along)) / k, np.arange(m + 1), e)
    soft = np.hanning(k * 2 + 3)[1:-1]
    return np.convolve(np.concatenate([e[-k:], e, e[:k]]), soft / soft.sum(), "valid")


def even(p):
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]
    return s


def went(q):
    """Metres walked up to each moment."""
    return np.r_[0, np.cumsum(np.hypot(*np.diff(q, axis=0).T))]


def leg(way, v):
    """Seconds a stretch takes from standing to standing."""
    return way / v + v / START if way > v * v / START else 2 * math.sqrt(way / START)


def gone(way, v, t):
    """How far one is along a stretch after some seconds."""
    if way <= 0:
        return np.zeros_like(t)
    v = min(v, math.sqrt(way * START))
    up, all_ = v / START, leg(way, v)
    t = np.clip(t, 0, all_)
    return np.where(t < up, START / 2 * t * t, np.where(t > all_ - up, way - START / 2 * (all_ - t) ** 2, v * (t - up / 2)))


def clock(stops, waits, long, v, seconds, begin, t):
    """How far along a closed way at each moment, going round all the time: legs between the stops, with waits at them."""
    ends = [*stops[1:], stops[0] + long]
    out, at, u = np.full(len(t), float(stops[0])), 0.0, (t - begin) % seconds
    for a, b, wait in zip(stops, ends, waits):
        at += wait
        out = np.where(u >= at, a + gone(b - a, v, u - at), out)
        at += leg(b - a, v)
    return out


def place(p, s, u):
    return np.column_stack([np.interp(u % s[-1], s, p[:, c]) for c in (0, 1)])


def heading(at):
    """Where each goes at each moment of a closed round, shorter the slower they go: nothing below 0.4 m/s, one from 0.8 on."""
    v = (np.roll(at, -1, -2) - np.roll(at, 1, -2)) * (RATE / 2)
    fast = np.sqrt((v ** 2).sum(-1))
    return v * (np.clip(fast / 0.4 - 1, 0, 1) / np.maximum(fast, 1e-9))[..., None]


def apart(d, *ways):
    """How far apart two are, squared, for steps from one to the other: what lies along the way of one who walks counts less."""
    flat = (d ** 2).sum(-1)
    return flat - (1 - 1 / AHEAD ** 2) * np.maximum.reduce([(d * w).sum(-1) ** 2 for w in ways])


def clear(at, others, room):
    """Whether somebody keeps clear of all others all the time."""
    if not len(others):
        return True
    d = others - at[None]
    if (d ** 2).sum(-1).min() <= room * room:
        return False
    close = ((d ** 2).sum(-1) < (AHEAD * room) ** 2).any(1)
    return not close.any() or bool(apart(d[close], heading(at), heading(others[close])).min() > room * room)


def off_the_cars(at, cars, car):
    """At which moments somebody is clear of all cars."""
    ok = np.ones(len(at), bool)
    for c in cars:
        r, d = at - c[:, 0], c[:, 1]
        ok &= ~((np.abs((r * d).sum(-1)) < car[0] / 2 + BODY + 0.3) & (np.abs(r[:, 0] * d[:, 1] - r[:, 1] * d[:, 0]) < car[1] / 2 + BODY + 0.3))
    return ok


def _walk(way, half, rng, n, v, seconds, t, kerbs, others, cars, car, room):
    """One closed round for a group of n on a path, or None."""
    if way.s[-1] < 5.2:  # nobody goes to and fro on less than 4 m
        return None
    laps = 1
    while leg(way.s[-1] - 1.2, v) * 2 + 10 < seconds / (laps + 1) * 0.98:
        laps += 1
    if seconds / laps - leg(way.s[-1] - 1.2, v) * 2 - 10 > 6 and rng.random() < 0.85:
        laps += 1  # once more over a part of the path, and not a long wait at its end, where it is in the way
    each, wide = seconds / laps, half - 0.2
    n = min(n, max(1, 1 + int((2 * wide - room - 0.3) / BESIDE + 1e-6)))  # friends keep side by side, and somebody who comes towards them has room
    if 2 * wide < 0.64:  # to turn round
        return None
    need = (n - 1) * BESIDE
    rest = [float(rng.uniform(0.8, 2.5)), float(rng.uniform(0.8, 2.5))]
    go = min(way.s[-1] - 1.2, v * (each - sum(rest) - 2 * v / START - 6 * len(kerbs)) / 2 - 1.6)
    if go < 4:
        return None
    a = 0.6 + float(rng.uniform(0, max(way.s[-1] - 1.2 - go, 0)))
    b = a + go
    for lo, hi in kerbs:  # nobody turns round in the middle of a road
        if lo - 1.5 < a < hi + 1.5:
            a = min(hi + 1.5, b - 4)
        if lo - 1.5 < b < hi + 1.5:
            b = max(lo - 1.5, a + 4)
    lead = float(np.clip(rng.uniform(0.35, 0.75) + need / 2, 0, wide))  # to the right on the way out, all of them moved over together
    back = float(np.clip(rng.uniform(0.35, 0.75) - need / 2, 0.64 - lead, wide - need))
    along_, side, far = there_and_back(way, a, b, lead, back)
    p = way.at(along_, side)
    s = even(p)
    stops = [0.0]
    here = [(lo, hi) for lo, hi in kerbs if a < lo and hi < b]
    along = lambda x, home: s[far] + (s[far] - 0) * (b - x) / (b - a) if home else s[far] * (x - a) / (b - a)
    stops += [float(along(lo - 0.8, False)) for lo, hi in sorted(here)] + [float(s[far])] + [float(along(hi + 0.8, True)) for lo, hi in sorted(here, reverse=True)]
    waits = [rest[0]] + [0.0] * len(here) + [rest[1]] + [0.0] * len(here)
    walk = sum(leg(q - r, v) for r, q in zip(stops, [*stops[1:], s[-1]]))
    spare = each - walk - sum(waits)
    if spare < 0:
        return None
    begin = float(rng.uniform(0, seconds))
    for k in range(1, len(stops)):  # look before crossing
        if waits[k] or not cars:
            continue
        for w in np.arange(0, max(spare, 0) + 0.01, 0.5):
            trial = [*waits]
            trial[k] = w
            if off_the_cars(place(p, s, _upto(stops, trial, s[-1], v, each, begin, t, k)), cars, car).all():
                waits, spare = trial, spare - w
                break
        else:
            return None
    waits[0] += spare
    u = clock(stops, waits, s[-1], v, each, begin, t)
    where, off = np.interp(u % s[-1], s, along_), np.interp(u % s[-1], s, side)
    aside = dodge(way, where, off, need - wide, wide, n, others, room, cars, car)
    if aside is None:
        return None
    out = []
    for k in range(n):
        q = way.at(where, off + aside - k * BESIDE)
        if not clear(q, others, room) or cars and not off_the_cars(q, cars, car).all():
            return None
        out.append((q, went(q)))
    return out, s[-1], laps


def _upto(stops, waits, long, v, each, begin, t, k):
    """As clock, but whoever is not yet past stop k, or is beyond the one after, stands there: only that leg is looked at."""
    u = clock(stops, waits, long, v, each, begin, t)
    end = stops[k + 1] if k + 1 < len(stops) else long
    return np.clip(u, stops[k], end)


def _queue(q, ways, v, seconds, t, others, cars, car, room, rng):
    """A queue whose people walk off when it is their turn and come back later. All go the same round, one after the other."""
    front, tail = np.array(q["at"], float), np.array(q["to"], float)
    d = (tail - front) / max(np.linalg.norm(tail - front), 1e-9)
    n, w = q["count"], ways[q["way"]]
    slots = front + d * np.arange(n)[:, None] * SLOT
    s0 = w.s[np.argmin(np.linalg.norm(w.p - front, axis=1))]
    along = w.at(np.array([s0 + 0.5]), np.zeros(1))[0] - w.at(np.array([s0 - 0.5]), np.zeros(1))[0]
    for _ in range(TRIES):
        away = float(rng.uniform(8, 25)) * (1 if rng.random() < 0.5 else -1)
        side = np.array([-d[1], d[0]])
        side *= 1 if side @ along * away > 0 else -1  # they leave to the side they walk off to, and come back outside of that
        s1 = float(np.clip(s0 + away, 0.8, w.s[-1] - 0.8))
        if abs(s1 - s0) < 5:
            continue
        x, y = np.linspace(s0 + np.sign(away) * 1.2, s1, 60), np.linspace(s1, s0 + np.sign(away) * 3.2, 60)
        o = float(rng.uniform(0.35, 0.6)) * np.sign(away)
        end = slots[-1] + d * SLOT * 1.3
        p = np.vstack([front, front + side * 0.9 - d * 0.4, w.at(x, np.full(60, o)), w.at(y, np.full(60, -o)), slots[-1] + side * 2.4, end + side * 1.2, end, slots[-1]])
        p = _soft(p)
        long = even(p)
        walk = leg(long[-1], v)
        for people in range(n + 1, n + math.ceil(walk / 3) + 1):
            every = seconds / people  # each waits this long at each place of the queue
            if not (people - n) * every + 0.35 * n + 1 < walk < (people - n + 0.95) * every or every < 2.5:
                continue
            u = t % seconds
            at = np.empty((len(t), 2))
            run = np.zeros(len(t))
            walked = gone(long[-1], v, u)
            at[:] = place(p, long, np.minimum(walked, long[-1] - 1e-6))
            run[:] = walked
            back = (people - n) * every + every  # when one stands at the end of the queue
            for k in range(n - 1, 0, -1):  # and moves up, a moment after the one ahead
                moved = gone(SLOT, 0.8, u - (back + (n - 1 - k) * every) - 0.35 * k)
                at += -d * moved[:, None]
                run += moved
            shift = len(t) / people
            idx = [(np.arange(len(t)) - round(i * shift)) % len(t) for i in range(people)]
            all_ = [(at[i], run[i]) for i in idx]
            if all(((all_[0][0] - a[0]) ** 2).sum(-1).min() > room * room for a in all_[1:]) and all(clear(a[0], others, room) and (not cars or off_the_cars(a[0], cars, car).all()) for a in all_):
                return all_, float(long[-1] + SLOT * (n - 1)), every
    return None


def _soft(p, step=0.12, rounds=30):
    """The same way with its corners rounded; its ends stay."""
    s = even(p)
    n = max(8, int(s[-1] / step))
    q = np.column_stack([np.interp(np.linspace(0, s[-1], n), s, p[:, c]) for c in (0, 1)])
    for _ in range(rounds):
        q[1:-1] = (q[:-2] + 2 * q[1:-1] + q[2:]) / 4
    return q


def plan(ways, seed, count, speed, seconds, together=0.3, queues=(), cars=(), car=(4.3, 2.0), kerbs=None, taken=None):
    """The rounds of as many people as have room, at most count and those of the queues."""
    lines = {w["id"]: Way(w["line"]) for w in ways}
    n = round(seconds * RATE)
    t = np.arange(n) * (seconds / n)
    room = 2 * BODY + CLEAR + 0.5 * 1.4 / RATE  # and what two can come nearer between two moments
    at, run, on, group, long, why, every = [], [], [], [], [], "", []
    before = np.empty((0, len(t), 2)) if taken is None else np.asarray(taken, float)  # who walks there already
    others = before
    for i, q in enumerate(queues):
        got = _queue(q, lines, speed, seconds, t, others, cars, car, room, np.random.default_rng([seed, 7, i]))
        if got is None:
            why = f"the queue at {q.get('said', q['at'])} finds no round on {q['way']} that keeps everybody apart"
            continue
        for p, r in got[0]:
            at.append(p), run.append(r), on.append(q["way"]), group.append(-1 - i), long.append(got[1])
        every.append(got[2])
        others = np.concatenate([before, at])
    queued, g, full = len(at), 0, 0
    total = sum(w.s[-1] for w in lines.values())
    share = np.cumsum([lines[w["id"]].s[-1] / total for w in ways])
    size, left = [], count
    draw = np.random.default_rng([seed, 3])
    while left:
        size.append(min(1 + (draw.random() < together) * (1 + (draw.random() < 0.3)), left))
        left -= size[-1]
    size.sort(reverse=True)  # the groups first, while there is room for them
    while len(at) - queued < count and full < 3:
        rng = np.random.default_rng([seed, 1, g])
        n = min(size[g] if g < len(size) else 1, count - (len(at) - queued))
        got = None
        for k in range(TRIES):
            w = ways[min(int(np.searchsorted(share, rng.random())), len(ways) - 1)]
            v = speed * float(rng.uniform(0.86, 1.14)) * (0.92 if n > 1 else 1)
            got = _walk(lines[w["id"]], w["half"], rng, n if k < TRIES * 0.7 else 1, v, seconds, t, (kerbs or {}).get(w["id"], []), others, cars, car, room)
            if got:
                break
        g += 1
        if not got:
            full, why = full + 1, "nobody else finds a way that keeps clear of the others"
            continue
        for p, r in got[0]:
            at.append(p), run.append(r), on.append(w["id"]), group.append(g), long.append(got[1])
        others = np.concatenate([before, at])
    if not at:
        return {"n": 0, "why": why or "these paths are too short or too narrow", "at": others[:0]}
    run = np.array(run)
    pace = np.random.default_rng([seed, 2]).random(len(at))
    out = {"n": len(at), "queued": queued, "why": why, "at": np.array(at), "run": run, "on": on, "group": np.array(group), "round": seconds, "every": every}
    out["steps"] = run / (2 * STEP) + pace[:, None]
    out["near"] = closest(out["at"])
    return out


def closest(at):
    """How near two people ever come, middle to middle."""
    best = np.inf
    fine = np.concatenate([at, (at + np.roll(at, -1, 1)) / 2], 1)
    for i in range(1, len(at)):
        d = fine[:i] - fine[i]
        best = min(best, float((d ** 2).sum(-1).min()))
    return math.sqrt(best)
