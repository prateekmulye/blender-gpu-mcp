"""How the dragon moves: from a timed path and a short score to a pose per frame.
numpy only. The body leans into turns as its path asks (tan of the lean is the
sideways pull over gravity), rises and sinks against its own wing beats, the neck
is a curve that carries a steady head, tail and whiskers follow late.

Rotations are (F, 3, 3) in the dragon's own axes: it faces -Y, left is +X, up +Z."""

import numpy as np

from . import dragon_shape as ds

G = 9.81
A = ds.A

# what the wings do: beat size (deg), beats per second, how high they are held (deg),
# how folded (0 to 1), swept forward (deg), nose up against the path (deg), legs
WINGS = {
    "cruise": dict(amp=25, rate=.60, hold=7, fold=0, sweep=0, nose=4, legs="tuck"),
    "glide": dict(amp=1.2, rate=.35, hold=10, fold=.03, sweep=2, nose=3, legs="tuck"),
    "power": dict(amp=43, rate=1.0, hold=6, fold=0, sweep=4, nose=10, legs="trail"),
    "brake": dict(amp=26, rate=1.0, hold=24, fold=.02, sweep=14, nose=26, legs="reach"),
    "rest": dict(amp=.8, rate=.22, hold=24, fold=.93, sweep=0, nose=0, legs="paddle"),
    "raise": dict(amp=1, rate=.6, hold=52, fold=.12, sweep=6, nose=8, legs="paddle"),
}
LEGS = {  # where the ankle of (hand, foot) goes, and which way the paw points
    "tuck": ((.30, -.48, -.46), (0, -.6, -.5), (.27, 1.72, -.22), (0, 1, .02)),
    "trail": ((.31, -.44, -.52), (0, -.1, -.8), (.28, 1.70, -.32), (0, 1, -.15)),
    "reach": ((.40, -1.25, -.74), (0, -.8, .1), (.44, .18, -1.00), (0, -.9, .25)),
    "paddle": ((.36, -.80, -.84), (0, -.5, -.8), (.42, .92, -.92), (0, -.4, -.8)),
    "hold": ((.105, -1.86, -.50), (-.12, -.75, -.55), None, None),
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

def fly(score, fps, frames, size=1.0):
    """score: path [(t, xyz)], wings [(t, take, name)], head [(t, take, {..})], face [(t, yaw deg)] or None,
    jaw, blink, water level. Lengths in the score are world meters; the dragon is `size` times its natural size."""
    wanted, frames = frames, frames + int(round(fps))  # a second more, so that nothing eases out at the last frame
    t = np.arange(frames) / fps
    bones = ds.bones()
    rest = {n: (h, tl, p) for n, h, tl, p in bones}
    one = np.ones(frames)
    end = score["path"][-1][0]
    if t[wanted - 1] > end + 1e-6:
        raise ValueError("the path ends before the last frame")
    ends = np.array([end - 1e-3, end])
    place = spline(np.concatenate([np.minimum(t, end), ends]), [k[0] for k in score["path"]], [k[1] for k in score["path"]])
    path = place[:-2] + np.outer(np.maximum(t - end, 0), (place[-1] - place[-2]) / 1e-3)
    vel = np.gradient(path, 1 / fps, axis=0)
    acc = blur(np.gradient(vel, 1 / fps, axis=0), .12, fps)
    speed = np.linalg.norm(vel, axis=1)
    afloat = track(t, score.get("afloat") or [(0, 0, 0.0)], lambda v: np.full(frames, float(v)))
    # beats
    par = {k: track(t, score["wings"], lambda n, k=k: np.full(frames, float(WINGS[n][k]))) for k in ("amp", "rate", "hold", "fold", "sweep", "nose")}
    phase = 2 * np.pi * np.cumsum(par["rate"]) / fps + np.radians(score.get("phase", 0))
    ph = phase - .28 * np.sin(phase)  # the stroke down is a little slower than the one up
    # which way: along the path, or as told while it sits on the water
    flat = np.hypot(vel[:, 0], vel[:, 1])
    yaw = np.degrees(np.unwrap(np.arctan2(vel[:, 0], -vel[:, 1])))
    if score.get("face"):
        told = np.interp(t, [k[0] for k in score["face"]], [k[1] for k in score["face"]])
        told = blur(told, .5, fps)
        w = np.maximum(afloat, ds.smooth(flat, 2.2, .6))
        turns = 360 * np.round((told - yaw) / 360)
        yaw = blur(yaw * (1 - w) + (told - turns) * w, .18, fps)
    climb = np.degrees(np.arctan2(vel[:, 2], np.maximum(flat, 1.0))) * np.clip(speed / 3, 0, 1)
    pitch = blur((.80 * climb) * (1 - afloat) + par["nose"], .15, fps)
    side = np.stack([np.cos(np.radians(yaw)), np.sin(np.radians(yaw)), 0 * yaw], 1)  # its left
    pull = np.sum(acc * side, 1) * (1 - afloat)
    lean = blur(np.clip(np.degrees(np.arctan2(pull, G)), -52, 52), .16, fps)
    # the body rides on its own beats: lift peaks in the middle of the stroke down
    w2 = (2 * np.pi * np.maximum(par["rate"], .3)) ** 2
    beat = np.clip(par["amp"] / 25, 0, 1.8) * (1 - .9 * afloat)
    heave = -np.minimum(2.6 / w2, .24) * beat * np.sin(ph) * size
    surge = .05 * beat * np.cos(ph) * size
    bob = afloat * (.022 * np.sin(2 * np.pi * .31 * t) + .012 * np.sin(2 * np.pi * .47 * t + 1))
    pitch = pitch + 1.8 * beat * np.cos(ph) + afloat * .8 * np.sin(2 * np.pi * .31 * t + .9)
    R = rot(Z, yaw) @ nose_up(pitch) @ rot(FWD, -lean + afloat * 1.1 * np.sin(2 * np.pi * .23 * t))
    root = path + np.outer(heave + bob, Z) + np.einsum("fij,j->fi", R, FWD) * surge[:, None]

    L = {}
    I = np.tile(np.eye(3), (frames, 1, 1))
    # breathing and the wave of the beat through the back
    L["waist"] = nose_up(1.6 * beat * np.sin(ph - .4) - .5 * par["nose"] * .2)
    L["chest"] = nose_up(2.0 * beat * np.sin(ph - .1))
    L["pelvis"] = nose_up(2.2 * beat * np.sin(ph - 1.0) + .25 * par["nose"])

    # wings: the shoulder leads, elbow, wrist and finger tips follow
    lag = {"arm": 0.0, "fore": .55, 1: .95, 2: 1.35, 3: 1.7}
    amp, fold = par["amp"], par["fold"]
    gust = 1.2 * np.sin(2 * np.pi * .7 * t) + .8 * np.sin(2 * np.pi * 1.13 * t + 2)
    down = np.sin(ph)                 # above 0 while the wing goes down
    # close above the water the stroke stops short, so the tips only brush it
    room = path[:, 2] - score.get("water", -1e9)
    floor = np.degrees(np.arcsin(np.clip(-(room / size + .25) / 4.4, -1, .2)))
    keep = blur(np.clip((par["hold"] - floor) / np.maximum(1.75 * amp, 1e-3), .05, 1), .10, fps)

    def stroke(late_by):
        c = np.cos(ph - late_by)
        soft_ = .5 * (c + np.sqrt(c * c + .02))   # the part above the middle
        return soft_ + (c - soft_) * keep
    tuckup = np.clip(-np.sin(ph - .25), 0, 1) ** 1.4 * np.clip(amp / 30, 0, 1.2)
    f_ = np.clip(fold + .22 * tuckup * (1 - fold), 0, 1)
    for s, m in ((".L", 1), (".R", -1)):
        trim = m * (.10 * lean)       # the inner wing sits lower in a turn
        e1 = par["hold"] + amp * stroke(0) + trim + .4 * gust * (1 - fold)
        e2 = -.35 * par["hold"] * (1 - fold) + .62 * amp * stroke(lag["fore"]) - 6 * tuckup - 12 * fold
        tw = .42 * amp * np.sin(ph - .15) - .3 * par["nose"] * (1 - fold)
        arm = rot(FWD, e1) @ rot(Z, 46 * f_ - par["sweep"]) @ rot(X, tw)
        fore = rot(FWD, e2) @ rot(Z, -60 * f_) @ rot(X, .25 * amp * np.sin(ph - .7))
        M = np.diag([m, 1.0, 1.0])
        L["wing.arm" + s], L["wing.fore" + s] = M @ arm @ M, M @ fore @ M
        for i, (shut, flex) in enumerate(((86, 1.0), (60, .95), (35, .85), (10, .7))):
            base = rot(Z, shut * f_ - 3 * (1 - f_) * down * np.clip(amp / 40, 0, 1)) @ rot(FWD, flex * (.42 * amp * stroke(lag[1] + .08 * i)) + 2.5 * (1 - fold) + 5 * fold * (i - 1))
            L[f"finger{i + 1}.1{s}"] = M @ base @ M
            for j in (2, 3):
                b = flex * ((.26, .30)[j - 2] * amp * stroke(lag[j] + .1 * i)) + (1 - fold) * (3.0 + .8 * gust)
                L[f"finger{i + 1}.{j}{s}"] = M @ (rot(FWD, b) @ rot(Z, (6, 8)[j - 2] * fold)) @ M
    # the skin fills with air: up on the stroke down and while it glides, slack while folded
    load = (1 - fold) * np.clip(.42 + 1.05 * np.clip(amp / 40, 0, 1.2) * np.sin(ph - .2) + .03 * gust, -.7, 1.4) * np.clip(speed / 4 + amp / 40, 0, 1)
    billow = spring(load, 3.2, .55, fps)

    Gl, pos = {}, {}

    def place(n):
        h, _, p = rest[n]
        if p is None:
            Gl[n], pos[n] = R, root + np.einsum("fij,j->fi", R, h * size)
            return
        pos[n] = pos[p] + np.einsum("fij,j->fi", Gl[p], (h - rest[p][0]) * size)
        Gl[n] = Gl[p] @ L.get(n, I)

    for n in ("root", "waist", "chest", "pelvis"):
        place(n)

    # ---- head: where it is and where it looks
    calm = blur(path + np.outer(bob, Z), .10, fps)
    ahead_yaw = late(blur(yaw, .25, fps), -.45, fps)
    soft = rot(Z, blur(yaw, .3, fps)) @ nose_up(blur(pitch, .3, fps)) @ rot(FWD, -.75 * blur(lean, .2, fps))
    lead = np.clip(ahead_yaw - blur(yaw, .3, fps), -45, 45)

    def body_point(v):
        return calm + np.einsum("fij,...j->fi", soft, np.asarray(v, float) * size) + .25 * np.outer(heave, Z)

    def aim(d, roll=0.0):
        """Rotation that looks along d with the crown up."""
        d = unit(np.broadcast_to(d, (frames, 3)))
        y_ = np.degrees(np.arctan2(d[:, 0], -d[:, 1])); p_ = np.degrees(np.arcsin(np.clip(d[:, 2], -1, 1)))
        return y_, p_

    chest_way = np.einsum("fij,j->fi", soft, FWD)
    base = pos["chest"] + np.einsum("fij,j->fi", Gl["chest"], (rest["neck.1"][0] - rest["chest"][0]) * size)

    yb = blur(yaw, .3, fps)

    def head_state(k):
        """-> skull place (3), yaw relative to the body, pitch, roll, jaw (deg), lid (deg)"""
        do = k["do"]
        out = np.zeros((frames, 8))
        lid, jaw, roll = 13.0, 0.0, 0.0
        if do == "ahead":
            v = np.stack([.55 * np.sin(np.radians(lead)), 0 * lead - 3.25, .70 + .02 * np.sin(2 * np.pi * .2 * t)], 1)
            p = calm + np.einsum("fij,fj->fi", soft, v * size) + .25 * np.outer(heave, Z)
            y_, p_ = lead * .9 + k.get("yaw", 0), .55 * climb - 5 + k.get("pitch", 0) + 1.5 * np.sin(2 * np.pi * .17 * t)
            roll = -.30 * lean
        elif do == "eat":  # chin down to the hands
            p = body_point((0, -2.62, .30)); y_, p_ = 0 * t, blur(pitch, .3, fps) - 92; roll = -.75 * lean; lid = 18
        elif do == "chew":
            p = body_point((0, -3.10, .74)); y_, p_ = 0 * t, blur(pitch, .3, fps) - 26 + 2.5 * np.sin(2 * np.pi * 1.7 * t); roll = -.6 * lean; lid = 20
            jaw = 3.5 + 3.5 * np.sin(2 * np.pi * 1.7 * t)
        elif do == "upright":  # on the water: a swan's neck
            p = body_point((0, -1.95, 1.55)); y_, p_ = k.get("yaw", 0) + 2.5 * np.sin(2 * np.pi * .13 * t), k.get("pitch", -8) + 1.5 * np.sin(2 * np.pi * .19 * t + 1)
        elif do == "drink":  # lips on the water in front
            y_, p_ = 0 * t + k.get("yaw", 0), np.full(frames, -38.0)
            tip = body_point((0, -4.05, 0)); tip[:, 2] = score["water"] + .015 * size
            p = tip - _look(yb + y_, p_) * (_MUZZLE * size) + A(0, 0, .02); lid = 24; jaw = 3.0 + 1.6 * np.sin(2 * np.pi * 1.35 * t)
        elif do == "swallow":  # chin up, let it run down
            p = body_point((0, -1.78, 1.72)); y_, p_ = 0 * t + k.get("yaw", 0), 0 * t + k.get("pitch", 38); lid = 22; jaw = 1.5 + 1.5 * np.sin(2 * np.pi * 1.5 * t)
        elif do in ("bite", "track"):  # the mouth at a point of the world
            at = np.asarray(k["at"], float)
            way = at - (base + A(0, 0, .75 * size))
            y0, p0 = aim(way)
            y_ = (y0 - yb + 180) % 360 - 180; p_ = p0 * .9 + 4
            if do == "bite":
                p = at - _look(yb + y_, p_) * (.78 * _MUZZLE * size)
            else:
                p = body_point((0, -1.80, 1.45)) + .30 * size * unit(way) * A(1, 1, .3)
            lid = 2; jaw = k.get("jaw", 0)
        elif do == "low":  # neck stretched low and forward, before it leaps
            p = body_point((0, -3.05, .62)); y_, p_ = 0 * t, 0 * t + 6; lid = 6
        elif do == "sun":  # neck long, face to a direction
            y0, p0 = aim(np.asarray(k["toward"], float))
            p = body_point((0, -3.32, .62)); y_ = np.clip((y0 - yb + 180) % 360 - 180, -50, 50); p_ = .7 * p0 + .2 * climb; roll = -.3 * lean; lid = 15
        else:
            raise ValueError(do)
        out[:, :3] = p; out[:, 3] = y_; out[:, 4] = p_; out[:, 5] = roll; out[:, 6] = jaw; out[:, 7] = lid
        return out

    H = track(t, score["head"], head_state)
    H[:, :6] = blur(H[:, :6], .045, fps)
    for when, open_, shut in score.get("jaw", []):  # (time it shuts, how wide, how long open before)
        u = ease((t - when + shut) / (shut * .8)) * (1 - ease((t - when + .05) / .11))
        H[:, 6] = np.maximum(H[:, 6], open_ * u)
    Rh = rot(Z, yb + H[:, 3]) @ nose_up(H[:, 4]) @ rot(FWD, H[:, 5])

    # ---- neck: a curve from the shoulders to the skull with the right length
    seg = [np.linalg.norm(rest[f"neck.{i}"][1] - rest[f"neck.{i}"][0]) * size for i in range(1, 6)]
    total = sum(seg)
    d0 = np.einsum("fij,j->fi", Gl["chest"], unit(A(0, -1, .16)))
    way = H[:, :3] - base
    dist = np.linalg.norm(way, axis=1)
    lim = .965 * total
    short = np.where(dist > lim, lim + (total * .985 - lim) * np.tanh((dist - lim) / (total * .1)), dist)
    end = base + way * (short / dist)[:, None]
    d1 = unit(np.einsum("fij,j->fi", Rh, unit(A(0, -1, .30))) + .55 * unit(way))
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
    along = np.concatenate([np.zeros((frames, 1)), np.cumsum(np.linalg.norm(np.diff(c, axis=1), axis=2), 1)], 1)
    knots = np.concatenate([[0], np.cumsum(seg)]) / total
    pts = np.empty((frames, 6, 3))
    for f in range(frames):
        for k in range(3):
            pts[f, :, k] = np.interp(knots * along[f, -1], along[f], c[f, :, k])
    parent, twist_total = Gl["chest"], None
    chain = []
    for i in range(5):
        d_rest = unit(rest[f"neck.{i + 1}"][1] - rest[f"neck.{i + 1}"][0])
        now = np.einsum("fij,j->fi", parent, d_rest)
        parent = swing(now, pts[:, i + 1] - pts[:, i]) @ parent
        chain.append(parent)
    # share the skull's twist along the neck so no single joint wrings
    d_rest = unit(rest["neck.5"][1] - rest["neck.5"][0])
    rel = np.einsum("fji,fjk->fik", chain[-1], Rh)
    axis = d_rest
    v = np.stack([rel[:, 2, 1] - rel[:, 1, 2], rel[:, 0, 2] - rel[:, 2, 0], rel[:, 1, 0] - rel[:, 0, 1]], 1)
    tw = 2 * np.arctan2(v @ axis, 1 + np.trace(rel, axis1=1, axis2=2))
    tw = np.degrees(np.unwrap(tw)) * .8
    last = Gl["chest"]
    p0 = base
    for i in range(5):
        n = f"neck.{i + 1}"
        g = chain[i] @ rot(axis, tw * (i + 1) / 5)
        Gl[n], pos[n] = g, p0
        p0 = p0 + np.einsum("fij,j->fi", g, (rest[n][1] - rest[n][0]) * size)
        L[n] = np.einsum("fji,fjk->fik", last, g)
        last = g
    Gl["head"], pos["head"] = Rh, p0
    L["head"] = np.einsum("fji,fjk->fik", last, Rh)

    # jaw, lids, eyes
    L["jaw"] = nose_up(-H[:, 6])
    blink = np.zeros(frames)
    for b in score.get("blink", []):
        x = t - b
        blink = np.maximum(blink, ease(x / .10) * (1 - ease((x - .16) / .22)))
    lid = H[:, 7] * (1 - blink) + 40 * blink
    glance = track(t, score.get("eyes") or [(0, 0, 0.0)], lambda v: np.full(frames, float(v)))
    for s, m in ((".L", 1), (".R", -1)):
        slit = unit(A(-.67, -.74, 0)) * A(m, 1, 1)  # along the eye's opening
        L["lid" + s] = rot(slit, m * lid)
        L["lowlid" + s] = rot(slit, -m * (lid * .25 + 8 * blink))
        L["eye" + s] = rot(Z, m * -10 + glance)
        flick = 7 * blink + 3 * np.sin(2 * np.pi * .23 * t) - np.clip(speed, 0, 12) * 1.6
        L["ear" + s] = rot(Z, m * -flick)

    # ---- tail: each joint does what the body did, later, plus the wave of the beat
    v_lag = .10 + .04 * np.clip(10 - speed, 0, 6) / 6
    yawl, pitl = yaw, pitch - par["nose"] * .5
    prev_y, prev_p = yaw, pitch
    swish = afloat
    for i in range(1, 8):
        ly, lp = late(blur(yawl, .08, fps), v_lag * i, fps), late(blur(pitl, .08, fps), v_lag * i, fps)
        dy, dp = ly - prev_y, lp - prev_p
        prev_y, prev_p = ly, lp
        wave = beat * (1.0 + .45 * i) * np.sin(ph - 1.0 - .55 * i)
        lazy = (.8 + .55 * i) * np.sin(2 * np.pi * .16 * t - .5 * i) * (1 - .4 * swish) + swish * (1.5 + .7 * i) * np.sin(2 * np.pi * .21 * t - .6 * i)
        flatten = swish * (-1.2 if i < 4 else .5)
        L[f"tail.{i}"] = rot(Z, np.clip(dy, -22, 22) + lazy) @ nose_up(-np.clip(dp, -16, 16) * -1 + wave + flatten)

    # ---- legs
    def leg_goal(which, name):
        a, da, g, dg = LEGS[name]
        return (a, da) if which == "arm" else (g, dg)
    legs = [(w[0], w[1], WINGS[w[2]]["legs"]) for w in score["wings"]]
    for s, m in ((".L", 1), (".R", -1)):
        M = A(m, 1, 1)
        for which, parent, chain_ in (("arm", "chest", ds.ARM), ("leg", "pelvis", ds.LEG)):
            goal = track(t, legs, lambda n: np.tile(leg_goal(which, n)[0], (frames, 1)))
            paw = track(t, legs, lambda n: np.tile(_turned(leg_goal(which, n)[1]), (frames, 1)))
            if which == "arm" and score.get("hold"):
                h = track(t, score["hold"], lambda v: np.full(frames, float(v)))[:, None]
                goal = goal * (1 - h) + np.array(LEGS["hold"][0]) * h
                paw = paw * (1 - h) + np.array(_turned(LEGS["hold"][1])) * h
            paw = np.stack([paw[:, 0], -np.sin(paw[:, 1]), -np.cos(paw[:, 1])], 1)
            stir = afloat * np.sin(2 * np.pi * .45 * t + (0 if m > 0 else np.pi) + (0 if which == "arm" else 1.4))
            goal = goal + np.outer(stir, A(0, .16, .05)) + np.outer(beat * np.sin(ph - .9), A(0, .02, .03))
            goal, paw = goal * M, paw * M
            up, low, foot = (f"{which}.{k}{s}" for k in ("upper", "lower", "foot"))
            c = [q * M for q in chain_]
            la, lb = np.linalg.norm(c[1] - c[0]), np.linalg.norm(c[2] - c[1])
            v = goal - c[0]
            d = np.linalg.norm(v, axis=1)
            d2 = np.clip(d, abs(la - lb) * 1.05, (la + lb) * .985)
            v = unit(v)
            pole = np.array([m * .35, 1.0, .1]) if which == "arm" else np.array([m * .45, -1.0, -.1])
            pole = unit(pole - v * (v @ pole)[:, None])
            ca = np.clip((la ** 2 + d2 ** 2 - lb ** 2) / (2 * la * d2), -1, 1)
            knee = c[0] + v * (la * ca)[:, None] + pole * (la * np.sqrt(1 - ca ** 2))[:, None]
            ankle = c[0] + v * d2[:, None]
            g1 = swing(np.tile(c[1] - c[0], (frames, 1)), knee - c[0])
            g2 = swing(np.einsum("fij,j->fi", g1, c[2] - c[1]), ankle - knee) @ g1
            g3 = swing(np.einsum("fij,j->fi", g2, c[3] - c[2]), paw) @ g2
            L[up], L[low], L[foot] = g1, np.einsum("fji,fjk->fik", g1, g2), np.einsum("fji,fjk->fik", g2, g3)

    # ---- whiskers stream back in the wind and hang when it is still
    for n in [b[0] for b in bones]:
        if n not in Gl and not n.startswith("whisker"):
            place(n)
    head_v = np.gradient(pos["head"], 1 / fps, axis=0)
    wind = -blur(head_v, .06, fps)
    push = np.clip(np.linalg.norm(wind, axis=1) / 9, 0, 1)[:, None]
    for s, m in ((".L", 1), (".R", -1)):
        prev = Gl["head"]
        for i in range(1, 5):
            n = f"whisker.{i}{s}"
            h, tl, p = rest[n]
            d = unit(tl - h)
            keep = (.85, .55, .30, .15)[i - 1]
            want = np.einsum("fij,j->fi", Gl["head"], d)
            flow = unit(wind + 1e-6) + .12 * np.stack([np.sin(2 * np.pi * 1.1 * t - i + m), 0 * t, np.sin(2 * np.pi * .9 * t - i)], 1)
            want = unit(want * keep + (1 - keep) * (push * flow + (1 - push) * (A(0, 0, -.75) + .5 * want)))
            want = unit(spring(want, 2.6 - .4 * i, .42, fps))
            g = swing(np.einsum("fij,j->fi", prev, d), want) @ prev
            L[n], Gl[n] = np.einsum("fji,fjk->fik", prev, g), g
            pos[n] = pos[p] + np.einsum("fij,j->fi", Gl[p], (h - rest[p][0]) * size)
            prev = g
    out = dict(L=L, G=Gl, pos=pos, R=R, root=root, billow=billow, speed=speed, lean=lean, pitch=pitch, yaw=yaw, path=path, acc=acc,
               phase=ph, rate=par["rate"], neck_miss=np.linalg.norm(pos["head"] - H[:, :3], axis=1))

    def cut(x):
        return {k: cut(v) for k, v in x.items()} if isinstance(x, dict) else x[:wanted] if np.shape(x)[:1] == (frames,) else x
    return dict(cut(out), bones=bones)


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
