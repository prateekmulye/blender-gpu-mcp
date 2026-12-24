"""How the dragon moves: from a timed path and a short score to a pose per frame.
numpy only. It has no wings: the body follows the way its chest went, while slow
waves run from neck to tail; it leans into turns as its path asks, the neck
carries a steady head, and mane, whiskers and legs follow late.

Rotations are (F, 3, 3) in the dragon's own axes: it faces -Y, left is +X, up +Z."""

import numpy as np

from . import dragon_shape as ds

G = 9.81
A = ds.A

# how the body swims: size of the waves sideways and up (m), extra waves a second, legs
SWIM = {
    "cruise": dict(side=.95, up=.55, rate=.06, legs="tuck"),
    "glide": dict(side=.50, up=.22, rate=.04, legs="tuck"),
    "climb": dict(side=1.10, up=.80, rate=.16, legs="trail"),
    "land": dict(side=.40, up=.25, rate=.05, legs="reach"),
    "perch": dict(side=.04, up=.05, rate=.03, legs="paddle"),
    "strike": dict(side=.22, up=.14, rate=.10, legs="trail"),
    "float": dict(side=.38, up=.40, rate=.11, legs="paddle"),
}
WAVE = (11.0, 8.4)      # length of the sideways and the upward wave, m
LEGS = {  # where the ankle of (hand, foot) goes from its own joint, and which way the paw points
    "tuck": ((.36, 1.02, -.42), (0, .9, -.35), (.36, .98, -.42), (0, 1, -.2)),
    "trail": ((.30, 1.22, -.28), (0, 1, -.1), (.30, 1.16, -.28), (0, 1, 0)),
    "reach": ((.40, -.50, -.92), (0, -.8, -.1), (.40, -.30, -.92), (0, -.8, -.2)),
    "paddle": ((.52, -.05, -.88), (0, -.4, -.8), (.52, .1, -.88), (0, -.4, -.8)),
    "hold": ((-.10, -1.04, -.52), (-.10, -.85, -.35), None, None),
}


# ------------------------------------------------------------- small tools

def rot(axis, deg):
    """Rotations about one axis; deg is an array of F angles."""
    k = np.asarray(axis, float) / np.linalg.norm(axis)
    r = np.radians(np.atleast_1d(np.asarray(deg, float)))
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + np.sin(r)[:, None, None] * K + (1 - np.cos(r))[:, None, None] * (K @ K)


X, Y, Z, FWD = A(1, 0, 0), A(0, 1, 0), A(0, 0, 1), A(0, -1, 0)


def nose_up(deg):
    return rot(X, -np.asarray(deg, float))


def unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-9)


def ap(R, v):
    return np.einsum("fij,...j->fi", R, v) if np.ndim(v) == 1 else np.einsum("fij,fj->fi", R, v)


def swing(a, b):
    """The smallest turn from direction a to b, per frame."""
    a, b = np.broadcast_arrays(unit(a), unit(b))
    c, w = np.sum(a * b, -1), np.cross(a, b)
    K = np.zeros((len(a), 3, 3))
    K[:, 0, 1], K[:, 0, 2], K[:, 1, 2] = -w[:, 2], w[:, 1], -w[:, 0]
    K[:, 1, 0], K[:, 2, 0], K[:, 2, 1] = w[:, 2], -w[:, 1], w[:, 0]
    return np.eye(3) + K + (K @ K) / np.maximum(1 + c, 1e-6)[:, None, None]


def ease(x):
    x = np.clip(x, 0, 1)
    return x * x * x * (x * (6 * x - 15) + 10)


def spline(t, tk, pk):
    """Through the points at their times, with smooth speed and acceleration."""
    tk, pk = np.asarray(tk, float), np.asarray(pk, float)
    n, h = len(tk), np.diff(tk)
    if n == 2:
        return pk[0] + (pk[1] - pk[0]) * ((t - tk[0]) / h[0])[:, None]
    M, r = np.zeros((n, n)), np.zeros((n,) + pk.shape[1:])
    d = np.diff(pk, axis=0) / h[:, None]
    M[0, 0] = M[-1, -1] = 1
    for i in range(1, n - 1):
        M[i, i - 1:i + 2] = h[i - 1], 2 * (h[i - 1] + h[i]), h[i]
        r[i] = 6 * (d[i] - d[i - 1])
    m = np.linalg.solve(M, r)
    i = np.clip(np.searchsorted(tk, t, "right") - 1, 0, n - 2)
    a, b, hh = (tk[i + 1] - t)[:, None], (t - tk[i])[:, None], h[i][:, None]
    return (m[i] * a ** 3 + m[i + 1] * b ** 3) / (6 * hh) + (pk[i] / hh - m[i] * hh / 6) * a + (pk[i + 1] / hh - m[i + 1] * hh / 6) * b


def blur(x, sec, fps):
    """A soft average in time, no delay."""
    n = max(1, int(round(sec * fps * 1.5)))
    k = np.exp(-.5 * (np.arange(-2 * n, 2 * n + 1) / max(sec * fps, 1e-6)) ** 2)
    k /= k.sum()
    y = np.asarray(x, float)
    p = np.concatenate([np.repeat(y[:1], 2 * n, 0), y, np.repeat(y[-1:], 2 * n, 0)])
    if y.ndim == 1:
        return np.convolve(p, k, "valid")
    return np.stack([np.convolve(p[:, i], k, "valid") for i in range(y.shape[1])], 1)


def late(x, sec, fps):
    """The signal some seconds later in time (what follows, follows late)."""
    f = np.arange(len(x)) - np.asarray(sec, float) * fps
    f = np.clip(f, 0, len(x) - 1)
    i = np.minimum(f.astype(int), len(x) - 2)
    u = f - i
    return x[i] * (1 - u) + x[i + 1] * u if np.ndim(x) == 1 else x[i] * (1 - u)[:, None] + x[i + 1] * u[:, None]


def spring(x, hertz, damp, fps):
    """A mass on a spring that chases x: it lags, then overshoots a little."""
    w, dt = 2 * np.pi * hertz, 1 / fps / 4
    y, v, out = np.array(x[0], float), np.zeros_like(x[0], float), np.empty_like(np.asarray(x, float))
    for i in range(len(x)):
        for _ in range(4):
            v = v + dt * (w * w * (x[i] - y) - 2 * damp * w * v)
            y = y + dt * v
        out[i] = y
    return out


def track(t, keys, value, pre=None):
    """Blend from one key to the next: keys are (time, seconds to get there, thing)."""
    keys = sorted(keys, key=lambda k: k[0])
    out = np.array(value(keys[0][2]), float) * np.ones(1)
    out = np.broadcast_to(out, (len(t),) + out.shape[1:] if out.shape[:1] == (len(t),) else (len(t),) + out.shape).copy()
    for when, take, thing in keys[1:]:
        u = ease((t - when) / max(take, 1e-3))
        new = np.asarray(value(thing), float)
        out = out * (1 - u.reshape((-1,) + (1,) * (out.ndim - 1))) + new * u.reshape((-1,) + (1,) * (out.ndim - 1))
    return out


# ---------------------------------------------------------------- the pose

def _steady(t, tk, sk):
    """Rising values through the points without overshoot (Fritsch and Carlson)."""
    h, d = np.diff(tk), np.diff(sk) / np.diff(tk)
    m = np.concatenate([[d[0]], d[1:], [d[-1]]])
    a, b = 2 * h[1:] + h[:-1], h[1:] + 2 * h[:-1]
    m[1:-1] = (a + b) / (a / np.maximum(d[:-1], 1e-9) + b / np.maximum(d[1:], 1e-9))
    i = np.clip(np.searchsorted(tk, t, "right") - 1, 0, len(h) - 1)
    x = np.clip((t - tk[i]) / h[i], 0, 1)
    return ((1 + 2 * x) * (1 - x) ** 2 * sk[i] + x * (1 - x) ** 2 * h[i] * m[i]
            + x * x * (3 - 2 * x) * sk[i + 1] + x * x * (x - 1) * h[i] * m[i + 1])


def _travel(score, frames, fps):
    """The path by its own length: where the leading joint is at each frame, and any place before or after it."""
    tk, pk = np.array([k[0] for k in score["path"]], float), np.array([k[1] for k in score["path"]], float)
    # the way itself: smooth through the points; when it is where: never backward, however slow
    gone = np.linalg.norm(np.diff(pk, axis=0), axis=1)
    if gone.max() <= 1e-5:                                  # one that stays in one place still faces somewhere: -Y
        pk = pk[:1] + np.arange(len(pk))[:, None] * np.array([0, -1e-5, 0]); gone[:] = 1
    new = np.concatenate([[True], gone > 1e-5])             # a wait is time spent, not a bend in the way
    u = np.concatenate([[0], np.cumsum(np.sqrt(np.maximum(gone[new[1:]], 1e-3)))])
    many = np.unique(np.concatenate([np.linspace(a, b, 240) for a, b in zip(u[:-1], u[1:])]))
    p = spline(many, u, pk[new])
    out0, out1 = unit(p[0] - p[1]), unit(p[-1] - p[-2])
    s = np.concatenate([[0], np.cumsum(np.maximum(np.linalg.norm(np.diff(p, axis=0), axis=1), 1e-9))])
    sk = np.interp(u, many, s)[np.cumsum(new) - 1]
    fine = np.arange(tk[0], tk[-1] + 1e-9, 1 / 96)
    when = blur(_steady(fine, tk, sk), .30, 96)
    if len(fine) > 80:
        speed_end = (when[-60] - when[-61]) * 96
        when = np.where(fine > tk[-1] - .8, np.maximum(when, when[-77] + speed_end * (fine - fine[-77])), when)
    else:                                                   # too short for an end of its own
        speed_end = (when[-1] - when[-2]) * 96
    t = np.arange(frames) / fps
    here = np.interp(t, fine, when)
    here = here + np.maximum(t - fine[-1], 0) * speed_end

    def at(x):
        x = np.asarray(x, float)
        q = np.stack([np.interp(x, s, p[:, k]) for k in range(3)], -1)
        return q + np.minimum(x, 0)[..., None] * -out0 + np.maximum(x - s[-1], 0)[..., None] * out1
    return at, here


def frame_of(d, lean=0.0, near=None):
    """Turn that points -Y along d and keeps the back up, leaned over by some degrees.
    Straight up or down no side is up: `near`, the side of the joint before, then decides, so the body can't flip over."""
    d = unit(d)
    left = np.cross(np.broadcast_to(Z, d.shape), d)
    if near is not None:
        near = near - d * np.sum(near * d, -1, keepdims=True)
        left = left + .5 * near
    left = unit(left)
    up = np.cross(d, left)
    a = np.radians(np.asarray(lean))[..., None]
    left, up = left * np.cos(a) - up * np.sin(a), up * np.cos(a) + left * np.sin(a)
    return np.stack([left, -d, up], -1)


def fly(score, fps, frames, size=1.0):
    """score: path [(t, xyz)] of the joint between neck and back (its times may start before 0), swim [(t, take, name)],
    head [(t, take, {..})], jaw, blink, water level. Lengths in the score are world meters; the dragon is `size` times
    its natural size. The body follows the way the chest went, with waves that run from neck to tail."""
    wanted, frames = frames, frames + int(round(fps))  # a second more, so that nothing eases out at the last frame
    t = np.arange(frames) / fps
    rest = {n: (h, tl, p) for n, h, tl, p in ds.bones()}
    if t[wanted - 1] > score["path"][-1][0] + 1e-6 or score["path"][0][0] > 0:
        raise ValueError("the path must cover every frame")
    at, here = _travel(score, frames, fps)
    speed = np.gradient(here, 1 / fps)
    afloat = track(t, score.get("afloat") or [(0, 0, 0.0)], lambda v: np.full(frames, float(v)))
    par = {k: track(t, score["swim"], lambda n, k=k: np.full(frames, float(SWIM[n][k]))) for k in ("side", "up", "rate")}

    # the centre line: s is the distance behind the chest, negative toward the head
    neck_n = len(ds.NECK) - 1
    neck_len, back_len = ds.CHEST - ds.HEAD[1], ds.STEP * ds.SPINES
    ds_ = .14
    s = np.arange(-neck_len * 1.45, back_len * 1.30, ds_)            # natural size
    way = here[:, None] - s[None] * size
    line = at(way)
    along = unit(np.gradient(line, axis=1) * -1)                       # toward the head
    # where the body stands on end, left turns over at once: the waves fade out there instead of jumping
    left = np.cross(np.broadcast_to(Z, along.shape), along)
    left /= np.maximum(np.linalg.norm(left, axis=2, keepdims=True), .42)
    up = np.cross(along, left)
    quick = np.minimum(1, 17 / np.maximum(speed / size, 1e-6))         # smaller waves at speed, or they become a tremble
    k = 2 * int(fps * .4) + 1
    quick = np.convolve(np.pad(quick, k // 2, mode="edge"), np.hanning(k + 2)[1:-1] / np.hanning(k + 2)[1:-1].sum(), "valid")
    grow = .22 + .78 * ds.smooth(s, -neck_len, 6.0) + .30 * ds.smooth(s, 8, back_len)
    wave = np.zeros_like(line)
    for k, (axis, slip, shift) in enumerate(((left, 1.12, 0.0), (up, 1.18, 1.1))):
        turn = np.cumsum(speed / size * slip / WAVE[k] + par["rate"] * (1 - .25 * k)) / fps
        ph = 2 * np.pi * (turn[:, None] - s[None] / WAVE[k]) + shift
        calm = late2(par[("side", "up")[k]], np.maximum(s, 0) / np.maximum(np.mean(speed) / size, 1), fps)  # a change runs down the body
        wave += axis * (calm * quick[:, None] * grow * np.sin(ph))[..., None] * size
    line = line + wave
    bob = afloat * (.05 * np.sin(2 * np.pi * .21 * t) + .03 * np.sin(2 * np.pi * .34 * t + 1)) * size
    line[..., 2] += bob[:, None]

    # joints at equal distances along it
    zero = int(np.argmin(np.abs(s)))
    d_ = np.linalg.norm(np.diff(line, axis=1), axis=2)
    run = np.concatenate([np.zeros((frames, 1)), np.cumsum(d_, 1)], 1)
    run -= run[:, zero:zero + 1]

    def joints(dist):
        out = np.empty((frames, len(dist), 3))
        for f in range(frames):
            for k in range(3):
                out[f, :, k] = np.interp(dist, run[f], line[f, :, k])
        return out
    back = joints(ds.STEP * size * np.arange(ds.SPINES + 1))
    step = neck_len / neck_n
    front = joints(-step * size * np.arange(neck_n + 1)[::-1])[:, ::-1]     # chest .. skull
    chest = back[:, 0]

    # lean: the pull sideways where the body is now, later for what comes later
    vel = np.gradient(blur(chest, .10, fps), 1 / fps, axis=0)
    acc = blur(np.gradient(vel, 1 / fps, axis=0), .25, fps)
    head_way = blur(unit(front[:, 1] - back[:, 2]), .30, fps)
    side = unit(np.cross(np.broadcast_to(Z, head_way.shape), head_way))
    path_v = np.gradient(at(here), 1 / fps, axis=0); path_a = np.gradient(path_v, 1 / fps, axis=0)
    pull = blur(np.sum(path_a * side, 1), .2, fps) * (1 - afloat)
    lean = -blur(np.clip(1.25 * np.degrees(np.arctan2(pull, G)), -48, 48), .3, fps) * -1

    Gl, pos, L = {}, {}, {}
    R = frame_of(blur(unit(front[:, 1] - back[:, 1]), .06, fps), -lean)
    Gl["root"], pos["root"] = R, chest
    prev, p0, side_ = R, chest, frame_of(unit(front[:, 1] - back[:, 1]))[..., 0]
    for i in range(ds.SPINES):
        n = f"spine.{i + 1}"
        d = unit(back[:, i] - back[:, i + 1])
        wait = ds.STEP * size * i / np.maximum(blur(speed, .5, fps), 2.0 * size)
        side_ = frame_of(d, near=side_)[..., 0]
        g = frame_of(d, -late(lean, wait, fps), near=side_)
        Gl[n], pos[n] = g, p0
        p0 = p0 - d * ds.STEP * size
        # bones point to the tail: their own rest turn is the same as the body's
        L[n] = np.einsum("fji,fjk->fik", prev, g)
        prev = g

    # ---- head: where it is and where it looks
    soft_way = blur(unit(front[:, 1] - back[:, 2]), .35, fps)
    yb = np.degrees(np.unwrap(np.arctan2(soft_way[:, 0], -soft_way[:, 1])))
    pb = np.degrees(np.arcsin(np.clip(soft_way[:, 2], -1, 1)))
    calm = blur(chest, .12, fps)
    soft = rot(Z, yb) @ nose_up(pb * (1 - .7 * afloat)) @ rot(FWD, -.6 * lean)
    base = chest
    lead_way = blur(unit(front[:, -1] - front[:, -3]), .14, fps)
    lead_yaw = np.degrees(np.unwrap(np.arctan2(lead_way[:, 0], -lead_way[:, 1])))
    lead_yaw = lead_yaw - yb; lead_yaw = (lead_yaw + 180) % 360 - 180
    lead_pitch = np.degrees(np.arcsin(np.clip(lead_way[:, 2], -1, 1)))

    def body_point(v):
        return calm + np.einsum("fij,...j->fi", soft, np.asarray(v, float) * size)

    def aim(d):
        d = unit(np.broadcast_to(d, (frames, 3)))
        return np.degrees(np.arctan2(d[:, 0], -d[:, 1])), np.degrees(np.arcsin(np.clip(d[:, 2], -1, 1)))
    reach = (ds.HEAD - ds.head_point(0, .80, -.03))[1] * size

    def head_state(k):
        """-> skull place (3), yaw relative to the body, pitch, roll, jaw, lid (deg), 1 where the neck is free of the body's line"""
        do = k["do"]
        out = np.zeros((frames, 9))
        lid, jaw, roll, free = 13.0, 0.0, 0.0, 1.0
        if do == "ahead":     # the head leads, the body follows its way
            p = blur(front[:, -1], .05, fps)
            y_, p_ = lead_yaw + k.get("yaw", 0), .85 * lead_pitch + k.get("pitch", 0) + 1.2 * np.sin(2 * np.pi * .17 * t)
            roll, free = -.55 * lean, 0.0
        elif do == "eat":     # chin down to the hands
            y_, p_ = 0 * t, pb * .6 - 69
            p = body_point(k.get("at", (0, -1.52, -.60))) - _look(yb + y_, p_) * reach; roll = -.4 * lean; lid = 18
        elif do == "chew":
            y_, p_ = 0 * t + 4 * np.sin(2 * np.pi * .4 * t), pb * .7 - 12 + 2.0 * np.sin(2 * np.pi * 1.5 * t)
            p = body_point((0, -2.45, .78)); roll = -.5 * lean; lid = 20
            jaw = 3.5 + 3.5 * np.sin(2 * np.pi * 1.5 * t)
        elif do == "upright":  # on the water: neck raised like a swan's
            p = body_point((0, -1.25, 2.30)); y_, p_ = k.get("yaw", 0) + 2.5 * np.sin(2 * np.pi * .13 * t), k.get("pitch", -8) + 1.5 * np.sin(2 * np.pi * .19 * t + 1)
        elif do == "drink":   # lips on the water in front
            y_, p_ = 0 * t + k.get("yaw", 0), np.full(frames, -40.0)
            tip = body_point((0, -3.15, 0)); tip[:, 2] = score["water"] + .02 * size
            p = tip - _look(yb + y_, p_) * (_MUZZLE * size) + A(0, 0, .04) * size; lid = 24; jaw = 3.0 + 1.6 * np.sin(2 * np.pi * 1.2 * t)
        elif do == "swallow":  # chin up, let it run down
            p = body_point((0, -1.05, 2.48)); y_, p_ = 0 * t + k.get("yaw", 0), 0 * t + k.get("pitch", 36); lid = 22; jaw = 1.5 + 1.5 * np.sin(2 * np.pi * 1.4 * t)
        elif do in ("bite", "track"):  # the mouth at a point of the world
            to = np.asarray(k["at"], float)     # one point, or one for each frame
            if to.ndim == 2:
                to = np.concatenate([to, np.repeat(to[-1:], max(0, frames - len(to)), 0)])[:frames]
            way_ = to - (base + A(0, 0, 1.3 * size))
            y0, p0_ = aim(way_)
            y_ = (y0 - yb + 180) % 360 - 180; p_ = p0_ * .9 + 4
            p = to - _look(yb + y_, p_) * reach if do == "bite" else body_point((0, -1.10, 2.10)) + .45 * size * unit(way_) * A(1, 1, .3)
            lid = k.get("lid", 2); jaw = k.get("jaw", 0)
        elif do == "sun":     # the neck follows the body, the face turns to a direction
            y0, p0_ = aim(np.asarray(k["toward"], float))
            p = blur(front[:, -1], .05, fps); free = 0.0
            y_, p_ = .5 * lead_yaw + .5 * np.clip((y0 - yb + 180) % 360 - 180, -40, 40), .5 * lead_pitch + .5 * p0_; roll = -.4 * lean; lid = 15
        else:
            raise ValueError(f"the head can't {do}")
        out[:, :3] = p; out[:, 3] = y_; out[:, 4] = p_; out[:, 5] = roll; out[:, 6] = jaw; out[:, 7] = lid; out[:, 8] = free
        return out

    H = track(t, score["head"], head_state)
    H[:, :6] = blur(H[:, :6], .05, fps)
    for when, open_, shut in score.get("jaw", []):  # (time it shuts, how wide, how long open before)
        u = ease((t - when + shut) / (shut * .8)) * (1 - ease((t - when + .05) / .13))
        H[:, 6] = np.maximum(H[:, 6], open_ * u)
    Rh = rot(Z, yb + H[:, 3]) @ nose_up(H[:, 4]) @ rot(FWD, H[:, 5])

    # ---- neck: the body's own line, or a curve from the shoulders to the skull with the right length
    seg = np.full(neck_n, step * size)
    total = seg.sum()
    way_ = H[:, :3] - base
    dist = np.linalg.norm(way_, axis=1)
    slack = ds.smooth(1 - dist / total, .22, .55)[:, None]      # a head near the chest: the neck goes up and over in a round bow
    rise = A(0, -.72, .35) * (1 - slack) + A(0, -.22, .95) * slack
    d0 = unit(np.einsum("fij,fj->fi", soft, rise) * H[:, 8:9] + unit(front[:, 1] - base) * (1 - H[:, 8:9]))
    lim = .955 * total
    short = np.where(dist > lim, lim + (total * .985 - lim) * np.tanh((dist - lim) / (total * .1)), dist)
    end = base + way_ * (short / np.maximum(dist, 1e-9))[:, None]
    d1 = unit(np.einsum("fij,j->fi", Rh, unit(A(0, -1, .10))) + .45 * unit(way_))
    lo, hi = np.full(frames, .02), np.full(frames, 6.0) * size
    u = np.linspace(0, 1, 41)
    B = np.stack([(1 - u) ** 3, 3 * u * (1 - u) ** 2, 3 * u * u * (1 - u), u ** 3], 1)

    def curve(m):
        c = np.stack([base, base + d0 * m[:, None], end - d1 * m[:, None], end], 1)
        return np.einsum("ub,fbk->fuk", B, c)
    for _ in range(26):
        mid = (lo + hi) / 2
        long_ = np.linalg.norm(np.diff(curve(mid), axis=1), axis=2).sum(1) > total * 1.004
        hi, lo = np.where(long_, mid, hi), np.where(long_, lo, mid)
    c = curve(blur(lo, .10, fps))  # near full stretch the bend would vanish at a stroke
    far = np.concatenate([np.zeros((frames, 1)), np.cumsum(np.linalg.norm(np.diff(c, axis=1), axis=2), 1)], 1)
    knots = np.linspace(0, 1, neck_n + 1)
    pts = np.empty((frames, neck_n + 1, 3))
    for f in range(frames):
        for k in range(3):
            pts[f, :, k] = np.interp(knots * far[f, -1], far[f], c[f, :, k])
    w = H[:, 8][:, None, None]
    pts = pts * w + front * (1 - w)
    parent, chain = R, []
    for i in range(neck_n):
        now = np.einsum("fij,j->fi", parent, FWD)
        parent = swing(now, pts[:, i + 1] - pts[:, i]) @ parent
        chain.append(parent)
    # share the skull's twist along the neck so no single joint wrings
    rel = np.einsum("fji,fjk->fik", chain[-1], Rh)
    v = np.stack([rel[:, 2, 1] - rel[:, 1, 2], rel[:, 0, 2] - rel[:, 2, 0], rel[:, 1, 0] - rel[:, 0, 1]], 1)
    tw = 2 * np.arctan2(v @ FWD, 1 + np.trace(rel, axis1=1, axis2=2))
    tw = np.degrees(np.unwrap(tw)) * .8
    last, p0 = R, base
    for i in range(neck_n):
        n = f"neck.{i + 1}"
        g = chain[i] @ rot(FWD, tw * (i + 1) / neck_n)
        Gl[n], pos[n] = g, p0
        p0 = p0 + np.einsum("fij,j->fi", g, FWD) * step * size
        L[n] = np.einsum("fji,fjk->fik", last, g)
        last = g
    Gl["head"], pos["head"] = Rh, p0
    L["head"] = np.einsum("fji,fjk->fik", last, Rh)

    # jaw, lids, eyes
    L["jaw"] = nose_up(-H[:, 6])
    blink = np.zeros(frames)
    for b in score.get("blink", []):
        x = t - b
        blink = np.maximum(blink, ease(x / .12) * (1 - ease((x - .20) / .28)))
    lid = H[:, 7] * (1 - blink) + 40 * blink
    glance = track(t, score.get("eyes") or [(0, 0, 0.0)], lambda v: np.full(frames, float(v)))
    for sd, m in ((".L", 1), (".R", -1)):
        slit = unit(A(-.67, -.74, 0)) * A(m, 1, 1)  # along the eye's opening
        L["lid" + sd] = rot(slit, m * lid)
        L["lowlid" + sd] = rot(slit, -m * (lid * .25 + 8 * blink))
        L["eye" + sd] = rot(Z, m * -10 + glance)
        flick = 7 * blink + 3 * np.sin(2 * np.pi * .23 * t) - np.clip(speed, 0, 12) * 1.6
        L["ear" + sd] = rot(Z, m * -flick)

    # ---- legs hang from the back
    def leg_goal(which, n):
        a, da, g, dg = LEGS[n]
        return (a, da) if which == "arm" else (g, dg)
    legs = [(w_[0], w_[1], SWIM[w_[2]]["legs"]) for w_ in score["swim"]]
    for sd, m in ((".L", 1), (".R", -1)):
        M = A(m, 1, 1)
        for which, chain_, wait in (("arm", ds.ARM, 0.0), ("leg", ds.LEG, 1.0)):
            goal = track(t, legs, lambda n: np.tile(leg_goal(which, n)[0], (frames, 1)))
            paw = track(t, legs, lambda n: np.tile(_turned(leg_goal(which, n)[1]), (frames, 1)))
            if which == "arm" and score.get("hold"):
                h = track(t, score["hold"], lambda v: np.full(frames, float(v)))[:, None]
                goal = goal * (1 - h) + np.array(LEGS["hold"][0]) * h
                paw = paw * (1 - h) + np.array(_turned(LEGS["hold"][1])) * h
            else:
                h = np.zeros((frames, 1))
            paw = np.stack([paw[:, 0], -np.sin(paw[:, 1]), -np.cos(paw[:, 1])], 1)
            beat = 2 * np.pi * (.42 * t + (0 if m > 0 else .5) + (0 if which == "arm" else .25))
            stir = afloat * np.sin(beat)
            drift = (1 - afloat) * np.sin(2 * np.pi * (.31 * t + (.2 if m > 0 else .55)) + wait)
            goal = goal + (np.outer(stir, A(0, .30, .10)) + np.outer(drift, A(.02, .06, .06))) * (1 - h)
            goal = goal + np.outer(1 - h[:, 0], A(.0, 0, 0))
            c = [q * M for q in chain_]
            goal, paw = goal * M + c[0], paw * M
            up_, low, foot = (f"{which}.{k}{sd}" for k in ("upper", "lower", "foot"))
            la, lb = np.linalg.norm(c[1] - c[0]), np.linalg.norm(c[2] - c[1])
            v = goal - c[0]
            d = np.linalg.norm(v, axis=1)
            d2 = np.clip(d, abs(la - lb) * 1.05 + .05, (la + lb) * .985)
            v = unit(v)
            pole = np.array([m * .55, 1.0, .25]) if which == "arm" else np.array([m * .55, -1.0, .1])
            pole = unit(pole - v * (v @ pole)[:, None])
            ca = np.clip((la ** 2 + d2 ** 2 - lb ** 2) / (2 * la * d2), -1, 1)
            knee = c[0] + v * (la * ca)[:, None] + pole * (la * np.sqrt(1 - ca ** 2))[:, None]
            ankle = c[0] + v * d2[:, None]
            g1 = swing(np.tile(c[1] - c[0], (frames, 1)), knee - c[0])
            g2 = swing(np.einsum("fij,j->fi", g1, c[2] - c[1]), ankle - knee) @ g1
            g3 = swing(np.einsum("fij,j->fi", g2, c[3] - c[2]), paw) @ g2
            L[up_], L[low], L[foot] = g1, np.einsum("fji,fjk->fik", g1, g2), np.einsum("fji,fjk->fik", g2, g3)

    I = np.tile(np.eye(3), (frames, 1, 1))
    for n, (h, _, p) in rest.items():
        if n not in Gl and not n.startswith(("whisker", "mane", "beard", "jowl")):
            pos[n] = pos[p] + np.einsum("fij,j->fi", Gl[p], (h - rest[p][0]) * size)
            Gl[n] = Gl[p] @ L.get(n, I)

    # ---- mane, beard and whiskers stream back in the wind and hang when it is still
    head_v = np.gradient(pos["head"], 1 / fps, axis=0)
    wind = -blur(head_v, .08, fps)
    push = np.clip(np.linalg.norm(wind, axis=1) / (8 * size), 0, 1)[:, None]
    wet = score.get("water", -1e9)
    chains = [("whisker", 4, (".L", ".R"), (.85, .55, .32, .16), 1.5, .45, .55)]
    chains += [(n, 3, ("",) if n.endswith("mid") else (".L", ".R"), (.86, .60, .40), 2.0, .5, .30) for n in ds.CHAINS]
    for name, count, sides, stiff, hertz, damp, flutter in chains:
        for sd in sides:
            m, prev = (-1 if sd == ".R" else 1), Gl[rest[f"{name}.1{sd}"][2]]     # the skull, or the jaw for the beard
            hold = prev
            for i in range(1, count + 1):
                n = f"{name}.{i}{sd}"
                h, tl, p = rest[n]
                d = unit(tl - h)
                keep = stiff[i - 1]
                want = np.einsum("fij,j->fi", hold, d)
                q = len(name) + i * .9
                flow = unit(wind + 1e-6) + flutter * np.stack([np.sin(2 * np.pi * .7 * t - q + m), 0 * t, np.sin(2 * np.pi * .55 * t - q * 1.3)], 1)
                want = unit(want * keep + (1 - keep) * (push * flow + (1 - push) * (A(0, 0, -.8) + .5 * want)))
                want = unit(spring(want, hertz - .25 * i, damp, fps))
                g = swing(np.einsum("fij,j->fi", prev, d), want) @ prev
                L[n], Gl[n] = np.einsum("fji,fjk->fik", prev, g), g
                pos[n] = pos[p] + np.einsum("fij,j->fi", Gl[p], (h - rest[p][0]) * size)
                prev = g
    root = chest - np.einsum("fij,j->fi", R, A(0, ds.CHEST, 0)) * size
    pos["root"] = chest
    out = dict(L=L, G=Gl, pos=pos, R=R, root=root, speed=speed, lean=lean, path=at(here), back=back,
               neck_miss=np.linalg.norm(pos["head"] - (H[:, :3] * H[:, 8:9] + pos["head"] * (1 - H[:, 8:9])), axis=1))

    def cut(x):
        return {k: cut(v) for k, v in x.items()} if isinstance(x, dict) else x[:wanted] if np.shape(x)[:1] == (frames,) else x
    return cut(out)


def late2(x, sec, fps):
    """x (F) at several delays (S) -> (F, S)."""
    f = np.clip(np.arange(len(x))[:, None] - np.asarray(sec)[None] * fps, 0, len(x) - 1)
    i = np.minimum(f.astype(int), len(x) - 2)
    return x[i] * (1 - (f - i)) + x[i + 1] * (f - i)


def _turned(d):
    """A paw direction as (sideways, turn from straight down to the front), so that a foot swings through down, never through itself."""
    r = np.hypot(d[1], d[2])
    return d[0] / r, np.arctan2(-d[1], -d[2])


_MUZZLE = (ds.HEAD - ds.head_point(0, 1.0, 0))[1]


def _look(yaw, pitch):
    y, p = np.radians(yaw), np.radians(pitch)
    return np.stack([np.sin(y) * np.cos(p), -np.cos(y) * np.cos(p), np.sin(p) * np.ones_like(y)], 1)


def mouth_point(out, size=1.0, f=.78, drop=-.03):
    """The place between the teeth, per frame."""
    v = (ds.head_point(0, f, drop) - ds.HEAD) * size
    return out["pos"]["head"] + np.einsum("fij,j->fi", out["G"]["head"], v)
