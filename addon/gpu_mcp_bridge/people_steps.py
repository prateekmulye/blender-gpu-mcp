"""How somebody who goes a known way sets the feet: when each foot lifts and lands, and where. Numpy only.

The way is looked at as a row of stretches between moments of standing. Each stretch gets a whole number of steps, the
first and last half as long, so everybody stands with both feet beside each other. A foot that is down does not move but
rolls, from the heel to the ball, as recorded walkers do it (motion_human). The hips are as high as both legs allow."""

import math

import numpy as np

from . import motion_human as H

VERSION = 1
RATE = 12  # moments kept per second
FINE = 4  # and looked at between two of them
THIGH, SHIN, ANKLE = 0.43, 0.42, 0.08  # metres, of somebody 1.75 m tall
REACH, HEEL = 0.125, 0.05  # from under the ankle to the ball of the foot, and back to the heel
HIP, WIDE = 0.088, 0.075  # half the width between the hip joints, and between the feet of a walker
BEHIND = 0.035  # the ankle is that far behind the middle of the body
TURN = 0.3  # a turn of one radian on the spot counts as so many metres
STEP, PACE = 0.72, 1.35  # metres a step at this many metres a second


def _fine(at, n):
    """A closed way of moments with n between each two, through them all."""
    m = len(at)
    k = np.arange(m * n)
    i, u = k // n, (k % n / n)[:, None]
    a, b, c, d = (at[(i + j) % m] for j in (-1, 0, 1, 2))
    return b + u / 2 * (c - a + u * (2 * a - 5 * b + 4 * c - d + u * (3 * (b - c) + d - a)))


def _resample(at, m):
    """The same closed way with m moments."""
    n = len(at)
    x = np.arange(m) * n / m
    i = np.floor(x).astype(int)
    u = (x - i)[:, None]
    a, b, c, d = (at[(i + j) % n] for j in (-1, 0, 1, 2))
    return b + u / 2 * (c - a + u * (2 * a - 5 * b + 4 * c - d + u * (3 * (b - c) + d - a)))


def _heading(v, dt):
    """Where the body looks, unwound, for one round and the turn it adds up to: where one goes, and while one stands, where one went."""
    n, sp = len(v), np.hypot(*v.T)
    go = np.flatnonzero(sp > 0.35)
    if not len(go):
        return np.zeros(n), 0.0
    raw = np.arctan2(v[go, 1], v[go, 0])
    turn = (np.diff(np.r_[raw, raw[0]]) + math.pi) % math.tau - math.pi
    way = np.r_[raw[0], raw[0] + np.cumsum(turn)]
    total = way[-1] - way[0]
    k = np.searchsorted(go, np.arange(n), "right") - 1
    yaw = np.where(k < 0, way[len(go) - 1] - total, way[np.maximum(k, 0)])
    # one turns a little before one sets off
    ramp = total * np.arange(n) / n
    back = H.soften(np.roll(yaw - ramp, -round(0.2 / dt)), 0.24 / dt, True)
    return back + ramp + total * round(0.2 / dt) / n, total


def _stretches(speed, dt):
    """From when to when somebody moves, as moments; the last may go on beyond the end of the round."""
    n, on = len(speed), speed > 0.07
    if on.all():
        k = int(np.argmin(speed))
        return [(k, k + n)]
    if not on.any():
        return []
    turned = np.flatnonzero(on & ~np.roll(on, 1))  # where somebody sets off
    rest = [(int(np.argmax(np.roll(on, -i)[::-1])), int(i)) for i in turned]  # and how long they stood before that
    longest, sets = max(rest)
    if longest * dt < 0.4:
        k = int(np.argmin(speed))
        return [(k, k + n)]
    start = (sets - longest) % n
    w = np.r_[False, np.roll(on, -start), False].astype(int)
    a, b = np.flatnonzero(np.diff(w) == 1), np.flatnonzero(np.diff(w) == -1)
    out = [[int(a[0]), int(b[0])]]
    for x, y in zip(a[1:], b[1:]):
        if (x - out[-1][1]) * dt < 0.4:
            out[-1][1] = int(y)
        else:
            out.append([int(x), int(y)])
    return [(x + start, y + start) for x, y in out]


def _roll(v):
    """The pitch of the foot over one stride of a walker, in radians; toes up is positive. And the share of it on the ground."""
    c = H.leg_angles(v, False)
    d = float(H.stance_share(v, False))
    p = np.arange(200) / 200
    foot = c["hip"] - c["knee"] + c["ankle"]
    ease = lambda x: np.clip(x, 0, 1) ** 2 * (3 - 2 * np.clip(x, 0, 1))
    down = np.where(p < 0.4 * d, foot * (1 - ease(p / (0.21 * d))), np.minimum(foot, 0) * ease((p - 0.4 * d) / (0.42 * d)))
    return np.radians(np.where(p < d, down, foot)), d


def _over(pitch):
    """The ankle over a foot that is down: how far ahead of its print, and how high. It turns about the heel or about the ball."""
    c, s = np.cos(pitch), np.sin(pitch)
    x = np.where(pitch > 0, -HEEL, REACH)
    return x - x * c - s * ANKLE, -x * s + c * ANKLE


def steps(at, seconds, tall=1.0, floor=None, first=0):
    """The feet of somebody over one round. at: where, at even moments of a round that closes. tall: against 1.75 m.

    root: where the middle of the body is, on the ground; yaw: where it faces; hips: how high the hip joints are over the
    root; ankle [m, side, 3]; pitch and way of each foot; flex: how far the toes are bent up; down: which foot is on the ground; lands: every step."""
    floor = floor or (lambda xy: np.zeros(len(xy)))
    exact = getattr(floor, "exact", floor)  # for where a foot is set down
    keep = round(seconds * RATE)
    n, dt = keep * FINE, seconds / (keep * FINE)
    p = H.soften(_resample(np.asarray(at, float), n), 0.1 / dt, True)
    v = (np.roll(p, -1, 0) - np.roll(p, 1, 0)) / (2 * dt)
    yaw, total = _heading(v, dt)
    spin = np.gradient(np.r_[yaw[-1] - total, yaw, yaw[0] + total])[1:-1] / dt
    speed = np.hypot(np.hypot(*v.T), TURN * tall * spin)
    far = np.r_[0, np.cumsum((speed + np.roll(speed, -1)) / 2 * dt)]
    whole = far[-1]
    gone = lambda k: far[k % n] + whole * (k // n)
    grid = np.arange(2 * n + 1)
    long = gone(grid) + grid * 1e-9

    def stand(k, side, wide):
        """A print beside the body at moment k (fine moments, may be broken)."""
        i, u = int(math.floor(k)), k - math.floor(k)
        q = p[i % n] * (1 - u) + p[(i + 1) % n] * u
        a = (yaw[i % n] + total * (i // n)) * (1 - u) + (yaw[(i + 1) % n] + total * ((i + 1) // n)) * u
        fwd, right = np.array([math.cos(a), math.sin(a)]), np.array([math.sin(a), -math.cos(a)])
        return q - fwd * BEHIND * tall + right * (wide if side else -wide) * tall, a
    lands = []
    for a, b in _stretches(speed, dt):
        s0, D = long[a], long[b] - long[a]
        if D < 0.04:
            continue
        near = STEP * tall * float(np.clip((D / max((b - a) * dt - 0.7, 0.3) / PACE) ** 0.42, 0.35, 1.15))
        on = max(1, round(D / near))
        each = D / on
        when = lambda s: float(np.interp(s0 + s, long[a:b + 1], np.arange(a, b + 1)))
        d = _share(each, tall)
        mid = (a + b) // 2 % n
        right = np.array([math.sin(yaw[a % n]), -math.cos(yaw[a % n])])
        aside = float((p[b % n] - p[a % n]) @ right) + 0.3 * ((yaw[a % n] + total * (a // n)) - (yaw[b % n] + total * (b // n)))
        lead = int(aside > 0) if abs(aside) > 0.3 * D and on < 4 else (first + mid) % 2  # who goes to the right steps off with the right foot
        t = []
        for j in range(1, on + 2):
            up, land = when(max(0.02, (j - 1.5 + 2 * d - 1) * each)), when((j - 0.5) * each) if j <= on else b
            slow = min(0.62, 0.36 + 0.4 * each / tall) / dt
            if j == 1:
                up = max(up, land - slow)
            elif j == on + 1:
                land = min(land, up + slow)
            if land - up < 0.3 / dt:
                up = land - 0.3 / dt
            t.append([up, land])
        for j, (up, land) in enumerate(t, 1):
            side = (lead + j - 1) % 2
            if j > 1:
                t[j - 1][0] = up = max(up, t[j - 2][1] + 1.05 / RATE / dt)  # never both in the air, also between two moments that are kept
                t[j - 1][1] = land = max(land, up + 0.22 / dt)
            xy, way = stand(when(j * each) if j <= on else b, side, WIDE if j < on else 0.09)
            xy = _even(xy, way, side, tall, exact)
            lands.append({"side": side, "up": up, "land": land, "xy": xy, "way": way, "long": min(1.0, each / (0.68 * tall)), "pace": each})
    for q in lands:  # a stretch may go on into the next round
        r = math.floor(q["land"] / n)
        q["land"], q["up"], q["way"] = q["land"] - r * n, q["up"] - r * n, q["way"] - total * r
    lands.sort(key=lambda q: q["land"])
    feet = [_foot([q for q in lands if q["side"] == side], n, dt, total, tall, floor, exact, stand(0, side, 0.09)) for side in (0, 1)]
    root, hips = _hips(p, yaw, feet, dt, tall, floor)
    turned = np.r_[yaw, yaw[0] + total]
    close = lambda x: np.concatenate([x, x[:1]])[::FINE]
    base = floor(root)
    ways = np.stack([np.r_[f["way"], f["way"][0] + total] for f in feet], -1)[::FINE]
    return {"root": close(np.column_stack([root, base])), "yaw": turned[::FINE], "hips": close(hips - base), "ankle": np.stack([close(f["ankle"]) for f in feet], 1), "pitch": np.stack([close(f["pitch"]) for f in feet], -1),
            "flex": np.stack([close(f["flex"]) for f in feet], -1), "way": ways, "down": np.stack([close(f["down"]) for f in feet], -1), "still": close(H.soften((speed < 0.12).astype(float), 0.35 / dt, True)),
            "lands": [{"side": q["side"], "t": q["land"] * dt, "at": [*q["xy"]], "way": q["way"]} for q in lands]}


_SHIFTS = np.array(sorted(((f * 0.03, o * 0.03) for f in range(-8, 9) for o in range(-1, 6)), key=lambda v: (math.hypot(v[0], 1.5 * v[1]), v)))  # ahead and outwards, the least first


_PATCH = np.array([-0.02, 0.0, 0.02])


def _even(xy, way, side, tall, floor):
    """The nearest place ahead, behind or a little outwards where the whole shoe finds even ground, so that nobody treads on the edge of a kerb or a step."""
    fwd = np.array([math.cos(way), math.sin(way)])
    along = np.linspace(-HEEL - 0.03, REACH + 0.085, 8) * tall
    right = np.array([fwd[1], -fwd[0]])
    shifts = _SHIFTS[:, :1] * fwd * tall + _SHIFTS[:, 1:] * right * (tall if side else -tall)
    best, least = xy, math.inf
    for few in (shifts[:1], shifts[1:]):
        at = xy + few[:, None] + fwd * along[None, :, None] + right * 0.058 * tall * np.array([-1.0, 0.0, 1.0])[:, None, None, None]
        z = floor(at.reshape(-1, 2)).reshape(3, len(few), -1).transpose(1, 0, 2)
        most = np.median(z, (1, 2), keepdims=True)
        gap = z < most - 0.3
        z = np.where(gap & (gap.mean((1, 2), keepdims=True) <= 0.25), most, z)  # between two planks
        mid = z.mean(1)
        tilt = ((mid - mid.mean(1, keepdims=True)) * (along - along.mean())).sum(1) / ((along - along.mean()) ** 2).sum()
        off = np.abs(z - z.mean((1, 2))[:, None, None] - tilt[:, None, None] * (along - along.mean())).max((1, 2)) + np.maximum(np.abs(tilt) - 0.5, 0)
        good = np.flatnonzero(off < 0.02)
        if len(good):
            return xy + few[good[0]]
        if off.min() < least:
            least, best = float(off.min()), xy + few[int(off.argmin())]
    return best


def _share(each, tall):
    """The share of a stride on the ground, for steps of this length."""
    v = PACE * (max(each, 0.2) / (STEP * tall)) ** (1 / 0.42) if each < STEP * tall else PACE * each / (STEP * tall)
    return float(H.stance_share(float(np.clip(v, 0.55, 1.8)), False))


_ROLLS = {}


def _foot(rows, n, dt, total, tall, floor, exact, rest):
    """One foot at every fine moment."""
    t = np.arange(n, dtype=float)
    if not rows:
        xy, way = rest
        z = float(exact(np.array([xy]))[0])
        return {"ankle": np.tile([*xy, z + ANKLE * tall], (n, 1)), "pitch": np.zeros(n), "way": np.full(n, way), "flex": np.zeros(n), "down": np.ones(n, bool)}
    m = len(rows)
    prints = []
    for q in rows:
        fwd = np.array([math.cos(q["way"]), math.sin(q["way"])])
        under = q["xy"] + fwd * np.array([-HEEL, REACH])[:, None, None] * tall + fwd * _PATCH[:, None] * tall
        z = exact(under.reshape(-1, 2)).reshape(2, -1).max(1)  # a sole lies over the gap between two planks
        slope = math.atan2(z[1] - z[0], (HEEL + REACH) * tall)
        prints.append((q["xy"], q["way"], float(z[0] + (z[1] - z[0]) * HEEL / (HEEL + REACH)), slope))
    key = round(float(np.median([q["pace"] for q in rows])) / tall, 1)
    if key not in _ROLLS:
        _ROLLS[key] = _roll(float(np.clip(PACE * (max(key, 0.3) / STEP) ** 1.6, 0.6, 1.7)))
    roll, d = _ROLLS[key]
    look = lambda x: np.interp(x % 1.0, np.arange(201) / 200, np.r_[roll, roll[0]])
    ankle, pitch, ways, flex, down = np.zeros((n, 3)), np.zeros(n), np.zeros(n), np.zeros(n), np.zeros(n, bool)

    def planted(k, x):
        """Ankle and pitch over print k of the row (it may count on into other rounds) at moments x."""
        r, i = divmod(k, m)
        here, nxt = rows[i], rows[(k + 1) % m]
        land, up = here["land"] + r * n, nxt["up"] + (k + 1) // m * n
        cyc, cyc2 = (here["land"] - here["up"]) / (1 - d), (nxt["land"] - nxt["up"]) / (1 - d)
        early, late = (x - land) / cyc, d - (up - x) / cyc2
        a = np.where(early < 0.4 * d, look(np.clip(early, 0, 0.4 * d)) * here["long"], 0) + np.where(late > 0.4 * d, look(np.clip(late, 0.4 * d, d - 1e-6)) * nxt["long"], 0)
        xy, way, z, slope = prints[i]
        ox, oz = _over(a)
        ox, oz = (ox * math.cos(slope) - oz * math.sin(slope)) * tall, (ox * math.sin(slope) + oz * math.cos(slope)) * tall
        return np.column_stack([xy[0] + math.cos(way) * ox, xy[1] + math.sin(way) * ox, z + oz]), a + slope, way + total * r
    for k in range(-1, m + 1):
        r, i = divmod(k, m)
        nxt = rows[(k + 1) % m]
        land, up, again = rows[i]["land"] + r * n, nxt["up"] + (k + 1) // m * n, nxt["land"] + (k + 1) // m * n
        w = np.flatnonzero((t >= land) & (t <= up))
        if len(w):
            ankle[w], pitch[w], ways[w] = planted(k, t[w])
            down[w] = True
            flex[w] = np.maximum(prints[i][3] - pitch[w], 0)  # the toes lie flat until they leave the ground
        w = np.flatnonzero((t > up) & (t < again))
        if len(w):
            (a, pa, wa), (b, pb, wb) = planted(k, np.array([up - 1.0, up])), planted(k + 1, np.array([again, again + 1.0]))
            T = again - up
            u = ((t[w] - up) / T)[:, None]
            va, vb = (a[1] - a[0]) * T, (b[1] - b[0]) * T
            q = (2 * u ** 3 - 3 * u ** 2 + 1) * a[1] + (u ** 3 - 2 * u ** 2 + u) * va + (3 * u ** 2 - 2 * u ** 3) * b[0] + (u ** 3 - u ** 2) * vb
            u = u[:, 0]
            sa, sb = prints[i][3], prints[(k + 1) % m][3]
            ang = look(d + (1 - d) * u) * nxt["long"] * np.where(u < 0.5, 1.0, 1.0)
            ang += (pa[1] - sa - look(d) * nxt["long"]) * np.clip(1 - 4 * u, 0, 1) + (pb[0] - sb - look(1 - 1e-6) * nxt["long"]) * np.clip(4 * u - 3, 0, 1)
            ang += sa + (sb - sa) * u
            ease = u * u * (3 - 2 * u)
            way = wa + (wb - wa) * ease
            hump = np.sin(math.pi * u) ** 2
            q[:, 2] += 0.012 * tall * hump
            low = np.minimum(*(q[:, 2] + tall * (x * np.sin(ang) - ANKLE * np.cos(ang)) - floor(np.column_stack([q[:, 0] + np.cos(way) * (x * np.cos(ang) + ANKLE * np.sin(ang)) * tall, q[:, 1] + np.sin(way) * (x * np.cos(ang) + ANKLE * np.sin(ang)) * tall])) for x in (REACH + 0.078, -HEEL)))
            short = np.maximum(0.018 * tall * hump - low, 0)
            q[:, 2] += np.maximum(H.soften(short, 0.03 / dt, False) * np.minimum(1, 4 * hump), short)
            ankle[w], pitch[w], ways[w] = q, ang, way
            flex[w] = max(sa - pa[1], 0) * (1 - np.clip(2.5 * u, 0, 1)) ** 2
    return {"ankle": ankle, "pitch": pitch, "way": ways, "flex": flex, "down": down}


def _hips(p, yaw, feet, dt, tall, floor):
    """Where the body is over its feet, a little to the side of the one that carries it, and how high the hips are."""
    n = len(p)
    load = np.stack([H.soften(f["down"].astype(float), 0.07 / dt, True) for f in feet], -1)
    share = load[:, 1] / np.maximum(load.sum(1), 1e-6) - 0.5
    right = np.column_stack([np.sin(yaw), -np.cos(yaw)])
    root = p + right * (share * 0.045 * tall)[:, None]
    leg, most = (THIGH + SHIN) * tall, np.full(n, np.inf)
    for side, f in enumerate(feet):
        j = root + right * ((HIP if side else -HIP) * tall)
        d2 = ((f["ankle"][:, :2] - j) ** 2).sum(1)
        most = np.minimum(most, f["ankle"][:, 2] + np.sqrt(np.maximum((0.993 * leg) ** 2 - d2, (0.55 * leg) ** 2)))
    r = max(1, round(0.09 / dt))
    low = np.min(np.stack([np.roll(most, i) for i in range(-r, r + 1)]), 0)
    return root, H.soften(low, 0.045 / dt, True)


def hip(r, side, tall):
    """The hip joint at every moment that was kept."""
    right = np.column_stack([np.sin(r["yaw"]), -np.cos(r["yaw"])])
    out = r["root"].copy()
    out[:, :2] += right * ((HIP if side else -HIP) * tall)
    out[:, 2] += r["hips"]
    return out


def sole(r, side, tall, which):
    """A point under the foot at every moment that was kept: heel or ball."""
    x, a, w = (REACH if which == "ball" else -HEEL), r["pitch"][:, side], r["way"][:, side]
    out, c, s = x * np.cos(a) + ANKLE * np.sin(a), np.cos(a), np.sin(a)
    return r["ankle"][:, side] + np.column_stack([np.cos(w) * out, np.sin(w) * out, x * s - ANKLE * c]) * tall
