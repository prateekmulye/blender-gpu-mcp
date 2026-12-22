"""Numbers behind the motion and face toolset: skeleton poses, leg IK, foot
contacts, procedural gaits, clip loops and speech analysis. numpy only, no
Blender, so tests/motion_math.py can check it on its own.

Conventions: Z is up, meters, seconds. Rotation arrays are (..., 3, 3) and act
on column vectors. A pose is a rotation and an offset per bone, relative to the
bone's rest, like Blender's pose bones. F is frames, B is bones.
"""

import math

import numpy as np

UP = np.array([0.0, 0.0, 1.0])
EPS = 1e-9


# ------------------------------------------------------------- rotations

def unit(v, fallback=None):
    n = np.linalg.norm(v, axis=-1, keepdims=True)
    out = v / np.maximum(n, EPS)
    if fallback is not None:
        out = np.where(n < 1e-7, fallback, out)
    return out


def quat_to_mat(q):
    q = np.asarray(q, float)
    q = q / np.maximum(np.linalg.norm(q, axis=-1, keepdims=True), EPS)
    w, x, y, z = np.moveaxis(q, -1, 0)
    return np.stack([
        np.stack([1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)], -1),
        np.stack([2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)], -1),
        np.stack([2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)], -1)], -2)


def mat_to_quat(m):
    m = np.asarray(m, float)
    t = np.stack([
        1 + m[..., 0, 0] + m[..., 1, 1] + m[..., 2, 2],
        1 + m[..., 0, 0] - m[..., 1, 1] - m[..., 2, 2],
        1 - m[..., 0, 0] + m[..., 1, 1] - m[..., 2, 2],
        1 - m[..., 0, 0] - m[..., 1, 1] + m[..., 2, 2]], -1)
    a, b, c = m[..., 2, 1] - m[..., 1, 2], m[..., 0, 2] - m[..., 2, 0], m[..., 1, 0] - m[..., 0, 1]
    d, e, f = m[..., 1, 0] + m[..., 0, 1], m[..., 0, 2] + m[..., 2, 0], m[..., 2, 1] + m[..., 1, 2]
    rows = np.stack([np.stack([t[..., 0], a, b, c], -1), np.stack([a, t[..., 1], d, e], -1),
                     np.stack([b, d, t[..., 2], f], -1), np.stack([c, e, f, t[..., 3]], -1)], -2)
    best = np.argmax(t, -1)
    q = np.take_along_axis(rows, best[..., None, None], -2)[..., 0, :]
    return q / np.maximum(np.linalg.norm(q, axis=-1, keepdims=True), EPS)


def continuous(q):
    """Flip signs along axis 0 so neighbouring frames never take the long way round."""
    q = np.array(q, float)
    dots = np.sum(q[1:] * q[:-1], -1)
    flips = np.cumprod(np.where(dots < 0, -1.0, 1.0), axis=0)
    q[1:] *= flips[..., None]
    return q


def slerp(a, b, t):
    """Rotation matrices from a to b by t (broadcast over leading axes)."""
    qa, qb = mat_to_quat(a), mat_to_quat(b)
    qa, qb = np.broadcast_arrays(qa, qb)
    t = np.asarray(t, float)[..., None]
    d = np.sum(qa * qb, -1, keepdims=True)
    qb = np.where(d < 0, -qb, qb)
    d = np.clip(np.abs(d), 0, 1)
    ang = np.arccos(d)
    s = np.sin(ang)
    near = s < 1e-6
    s = np.where(near, 1, s)
    wa = np.where(near, 1 - t, np.sin((1 - t) * ang) / s)
    wb = np.where(near, t, np.sin(t * ang) / s)
    return quat_to_mat(wa * qa + wb * qb)


def axis_angle(axis, angle):
    axis = unit(np.asarray(axis, float))
    angle = np.asarray(angle, float)
    half = angle[..., None] / 2
    return quat_to_mat(np.concatenate(
        [np.cos(half), np.broadcast_to(axis, np.broadcast_shapes(axis.shape, half.shape[:-1] + (3,))) * np.sin(half)], -1))


def euler_to_mat(e, order="XYZ"):
    """Blender's convention: order XYZ turns about X first, then Y, then Z."""
    out = None
    for ch in order:
        i = "XYZ".index(ch)
        r = axis_angle(np.eye(3)[i], e[..., i])
        out = r if out is None else r @ out
    return out


def align(u, v):
    """The shortest rotation that turns direction u to direction v."""
    u, v = np.broadcast_arrays(unit(np.asarray(u, float)), unit(np.asarray(v, float)))
    w = 1 + np.sum(u * v, -1, keepdims=True)
    xyz = np.cross(u, v)
    side = np.cross(u, np.where(np.abs(u[..., :1]) < 0.9, [1.0, 0, 0], [0, 1.0, 0]))
    opposite = w < 1e-8
    return quat_to_mat(np.concatenate([np.where(opposite, 0, w), np.where(opposite, unit(side), xyz)], -1))


def frame_from(d, side):
    """Rotation whose Y axis is d and whose X axis is the part of side at right angles to d."""
    y = unit(d)
    x = unit(side - np.sum(side * y, -1, keepdims=True) * y)
    return np.stack([x, y, np.cross(x, y)], -1)


def angle_between(u, v):
    return np.degrees(np.arccos(np.clip(np.sum(unit(u) * unit(v), -1), -1, 1)))


def rotation_angle(m):
    turn = np.stack([m[..., 2, 1] - m[..., 1, 2], m[..., 0, 2] - m[..., 2, 0], m[..., 1, 0] - m[..., 0, 1]], -1)
    return np.degrees(np.arctan2(np.linalg.norm(turn, axis=-1), np.trace(m, axis1=-2, axis2=-1) - 1))


def smooth(x):
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


# ------------------------------------------------------------- skeletons

class Skeleton:
    """Rest pose in world axes with the object's own position left out, so that
    clips do not depend on where the character stands. Parents come first."""

    def __init__(self, names, parents, rest_rot, heads, tails, scale=1.0):
        self.names = list(names)
        self.index = {n: i for i, n in enumerate(self.names)}
        self.parents = list(parents)
        self.R0 = np.asarray(rest_rot, float)
        self.P0 = np.asarray(heads, float)
        self.tail = np.asarray(tails, float)
        self.scale = float(scale)
        n = len(self.names)
        self.Rl, self.ol = np.zeros((n, 3, 3)), np.zeros((n, 3))
        for b, p in enumerate(self.parents):
            if p < 0:
                self.Rl[b], self.ol[b] = self.R0[b], self.P0[b]
            else:
                self.Rl[b] = self.R0[p].T @ self.R0[b]
                self.ol[b] = self.R0[p].T @ (self.P0[b] - self.P0[p])

    def rest(self, frames):
        n = len(self.names)
        return np.broadcast_to(np.eye(3), (frames, n, 3, 3)).copy(), np.zeros((frames, n, 3))

    def solve(self, rot, loc, want_rot=None, want_pos=None):
        """World rotation and position of every bone. want_rot and want_pos fix
        some bones in the world: rot and loc are rewritten in place to match."""
        want_rot, want_pos = want_rot or {}, want_pos or {}
        F, B = rot.shape[:2]
        R, P = np.empty((F, B, 3, 3)), np.empty((F, B, 3))
        for b, p in enumerate(self.parents):
            if p < 0:
                base = np.broadcast_to(self.Rl[b], (F, 3, 3))
                head = np.broadcast_to(self.ol[b], (F, 3))
            else:
                base = R[:, p] @ self.Rl[b]
                head = P[:, p] + R[:, p] @ self.ol[b]
            if b in want_pos:
                P[:, b] = want_pos[b]
                loc[:, b] = np.einsum("fji,fj->fi", base, P[:, b] - head) / self.scale
            else:
                P[:, b] = head + np.einsum("fij,fj->fi", base, loc[:, b]) * self.scale
            if b in want_rot:
                R[:, b] = want_rot[b]
                rot[:, b] = np.swapaxes(base, -1, -2) @ R[:, b]
            else:
                R[:, b] = base @ rot[:, b]
        return R, P

    def under(self, b, a):
        while b >= 0:
            if b == a:
                return True
            b = self.parents[b]
        return False


# ------------------------------------------------------------- legs

def two_bone(root, mid, goal, len_a, len_b, forward):
    """Knee position that puts the ankle on goal, bending the way it bends now
    (toward forward when the leg is straight). Returns knee, ankle and how far
    out of reach the goal was."""
    d = goal - root
    dist = np.linalg.norm(d, axis=-1)
    reach = np.clip(dist, abs(len_a - len_b) + 1e-6, (len_a + len_b) * 0.99995)
    line = unit(d, -UP)
    pole = (mid - root) + forward * (0.03 * len_a)
    pole = pole - np.sum(pole * line, -1, keepdims=True) * line
    fall = forward - np.sum(forward * line, -1, keepdims=True) * line
    pole = unit(pole, unit(fall))
    along = (len_a ** 2 - len_b ** 2 + reach ** 2) / (2 * reach)
    out = np.sqrt(np.maximum(len_a ** 2 - along ** 2, 0))
    knee = root + line * along[..., None] + pole * out[..., None]
    return knee, root + line * reach[..., None], np.maximum(dist - (len_a + len_b), 0)


def runs(mask):
    """[start, end] index pairs (both included) where mask is true."""
    m = np.concatenate([[False], np.asarray(mask, bool), [False]])
    edges = np.flatnonzero(m[1:] != m[:-1])
    return [[int(a), int(b) - 1] for a, b in zip(edges[::2], edges[1::2])]


def contacts(ball, fps, leg, speed=None, height=None):
    """Frames where the ball of the foot is planted: slow over the ground and
    near its lowest height. Thresholds scale with leg length."""
    F = len(ball)
    if F < 3:
        return []
    k = leg / 0.9
    v = np.linalg.norm(np.gradient(ball, axis=0), axis=-1) * fps
    low = np.percentile(ball[:, 2], 2)
    on = (v < (speed or 0.45 * k)) & (ball[:, 2] < low + (height or 0.05 * k))
    least = max(3, int(round(fps * 0.08)))
    for a, b in runs(~on):  # one or two noisy frames do not lift a foot
        if a > 0 and b < F - 1 and b - a + 1 <= max(1, int(fps * 0.05)):
            on[a:b + 1] = True
    return [r for r in runs(on) if r[1] - r[0] + 1 >= least]


def slide(ball, spans):
    """How far a planted foot wanders over the ground: worst and mean, in meters."""
    worst = []
    for a, b in spans:
        p = ball[a:b + 1, :2]
        worst.append(float(np.max(np.linalg.norm(p - p[0], axis=-1))))
    return (max(worst), float(np.mean(worst))) if worst else (0.0, 0.0)


def lock_offsets(ball, spans, blend):
    """Per-frame ground offset that holds each planted foot still, eased in and
    out over the frames around it."""
    F = len(ball)
    off = np.zeros((F, 3))
    held = []
    for a, b in spans:
        anchor = ball[a:b + 1, :2].mean(0)
        off[a:b + 1, :2] = anchor - ball[a:b + 1, :2]
        held.append((a, b))
    edges = [(-10 ** 9, None)] + held + [(10 ** 9, None)]
    for i in range(len(edges) - 1):
        left = edges[i][1] if i else None
        right = edges[i + 1][0] if i + 1 < len(edges) - 1 else None
        lo = left + 1 if left is not None else 0
        hi = right - 1 if right is not None else F - 1
        for f in range(max(lo, 0), min(hi, F - 1) + 1):
            o = np.zeros(3)
            if left is not None:
                o = o + off[left] * (1 - smooth((f - left) / (blend + 1)))
            if right is not None:
                o = o + off[right] * (1 - smooth((right - f) / (blend + 1)))
            off[f] = o
    return off


# ------------------------------------------------------------- gaits

STYLES = {
    # duty: share of the cycle each foot is down. bounce, sway, width, lift and
    # crouch are fractions of leg length; angles are degrees.
    "walk": dict(duty=0.62, bounce=0.022, sway=0.022, width=0.10, lift=0.05, crouch=0.01, lean=3, arms=24, elbow=18,
                 elbow_swing=12, strike=18, push=48, hip_yaw=6, hip_roll=4, chest_yaw=7, stride=1.0),
    "run": dict(duty=0.36, bounce=-0.045, sway=0.012, width=0.05, lift=0.24, crouch=0.05, lean=9, arms=42, elbow=85,
                elbow_swing=18, strike=4, push=58, hip_yaw=9, hip_roll=5, chest_yaw=13, stride=1.0),
    "sneak": dict(duty=0.68, bounce=0.012, sway=0.03, width=0.13, lift=0.12, crouch=0.13, lean=20, arms=10, elbow=60,
                  elbow_swing=6, strike=4, push=30, hip_yaw=5, hip_roll=3, chest_yaw=4, stride=0.85),
    "march": dict(duty=0.60, bounce=0.02, sway=0.01, width=0.08, lift=0.26, crouch=0.0, lean=0, arms=45, elbow=12,
                  elbow_swing=4, strike=8, push=40, hip_yaw=4, hip_roll=2, chest_yaw=4, stride=0.95),
    "tired": dict(duty=0.68, bounce=0.028, sway=0.04, width=0.14, lift=0.025, crouch=0.04, lean=14, arms=9, elbow=10,
                  elbow_swing=4, strike=6, push=30, hip_yaw=3, hip_roll=6, chest_yaw=3, stride=0.8),
}
GRAVITY = 9.81


def natural_stride(speed, hip):
    """Stride length (two steps) people and animals with this hip height use at a
    speed: Alexander's dynamic similarity rule, 2.3 Froude^0.3 hip heights."""
    return 2.3 * (speed * speed / (GRAVITY * hip)) ** 0.3 * hip


def is_run(speed, hip):
    return speed * speed / (GRAVITY * hip) > 0.5  # people switch to a run near Froude 0.5


def foot_path(p, stride, st, ankle, ball, ball_up, heel):
    """One foot over the cycle, in the ground frame of a body that moves stride
    per cycle and passes x = 0 at p = 0. p = 0 is the first touch.

    Returns ankle forward, ankle height, foot pitch (toe up is positive, radians)
    and toe pitch. While the pitch is up the heel point stays put; while it is
    down the ball does. In between the whole sole does."""
    duty, up, down = st["duty"], math.radians(st["strike"]), math.radians(st["push"])
    x0 = stride * duty * st.get("ahead", 0.5)
    flat, off = 0.16 * duty, 0.58 * duty

    def stance(q):
        pitch = np.where(q < flat, up * (1 - smooth(q / flat)), -down * np.clip((q - off) / (duty - off), 0, 1) ** 2)
        c, s = np.cos(pitch), np.sin(pitch)
        px, dx = np.where(pitch > 0, -heel, ball), np.where(pitch > 0, heel, -ball)
        pz = np.where(pitch > 0, 0.0, ball_up)  # roll over the heel, then over the toe joint
        return x0 + px + c * dx - s * (ankle - pz), pz + s * dx + c * (ankle - pz), pitch

    def swing(q):
        u = (q - duty) / (1 - duty)
        h = 1e-4
        xa, za, pa = stance(np.array([duty - h, duty]))
        xb, zb, pb = stance(np.array([0.0, h]))
        span = 1 - duty
        m0, m1 = (np.array([(v[1] - v[0]) / h * span for v in (xa, za, pa)]),
                  np.array([(v[1] - v[0]) / h * span for v in (xb, zb, pb)]))
        m0[2] = 0.35 * m0[2]
        out = []
        for a, b, d0, d1 in ((xa[1], xb[0] + stride, m0[0], m1[0]), (za[1], zb[0], m0[1], m1[1]), (pa[1], pb[0], m0[2], m1[2])):
            out.append((2 * u ** 3 - 3 * u ** 2 + 1) * a + (u ** 3 - 2 * u ** 2 + u) * d0
                       + (3 * u ** 2 - 2 * u ** 3) * b + (u ** 3 - u ** 2) * d1)
        x, z, pitch = out
        bump = np.sin(np.pi * np.clip(u, 0, 1)) ** 2
        z = z + st["lift_m"] * bump
        # toe and heel never cut into the ground on the way through
        s, c = np.sin(pitch), np.cos(pitch)
        low = np.minimum(z + s * ball - c * (ankle - ball_up) - ball_up, z - s * heel - c * ankle)
        clear = 0.012 * bump
        z = z + np.maximum(clear - low, 0)
        return x, z, pitch

    p = np.asarray(p, float) % 1.0
    down_now = p <= duty
    sx, sz, sp = stance(np.where(down_now, p, 0))
    wx, wz, wp = swing(np.where(down_now, 1.0, p))
    x, z, pitch = np.where(down_now, sx, wx), np.where(down_now, sz, wz), np.where(down_now, sp, wp)
    u = (p - duty) / (1 - duty)
    toe = np.where(down_now, np.maximum(pitch, 0), np.where(pitch < 0, pitch * smooth(u * 2.5), pitch))
    return x, z, pitch, toe


# ------------------------------------------------------------- loops

def pose_features(P, root, forward):
    """Joint positions around the root with heading taken out, for comparing poses."""
    rel = P - P[:, root:root + 1] * np.array([1, 1, 0])
    yaw = np.arctan2(forward[:, 1], forward[:, 0])
    c, s = np.cos(-yaw)[:, None], np.sin(-yaw)[:, None]
    x, y = rel[..., 0] * c - rel[..., 1] * s, rel[..., 0] * s + rel[..., 1] * c
    return np.stack([x, y, rel[..., 2]], -1).reshape(len(P), -1)


def find_loop(feat, least, most):
    """The [start, end] frames whose pose and motion match best."""
    F = len(feat)
    vel = np.gradient(feat, axis=0) * 4
    x = np.concatenate([feat, vel], -1)
    sq = np.sum(x * x, -1)
    d = np.maximum(sq[:, None] + sq[None] - 2 * x @ x.T, 0)
    i, j = np.meshgrid(np.arange(F), np.arange(F), indexing="ij")
    ok = (j - i >= least) & (j - i <= most)
    if not ok.any():
        return None
    # prefer the longer of near-equal loops a little less than a better match
    d = np.where(ok, np.sqrt(d / (x.shape[1] / 3)), np.inf)
    a, b = np.unravel_index(np.argmin(d), d.shape)
    return int(a), int(b), float(d[a, b])


# ------------------------------------------------------------- speech

VOWELS = ("aa", "E", "I", "O", "U")
HEARD = (  # mouth shape and the first three formants in Hz: Peterson and Barney's averages for men, 1952
    ("I", 270, 2290, 3010), ("I", 390, 1990, 2550), ("E", 530, 1840, 2480), ("aa", 660, 1720, 2410),
    ("aa", 730, 1090, 2440), ("O", 570, 840, 2410), ("U", 440, 1020, 2240), ("U", 300, 870, 2240),
    ("aa", 640, 1190, 2390), ("E", 490, 1350, 1690), ("U", 320, 1450, 2300),  # last: today's fronted "oo", our estimate
)
VISEMES = ("sil", "PP", "FF", "SS", "aa", "E", "I", "O", "U")


def resample(x, rate, new):
    """Low-pass and resample. Windowed-sinc filter, then linear pick-up."""
    if rate == new:
        return x
    if new < rate:
        cut = 0.45 * new / rate
        n = np.arange(-48, 49)
        h = 2 * cut * np.sinc(2 * cut * n) * np.hamming(len(n))
        x = np.convolve(x, h / h.sum(), "same")
    t = np.arange(int(len(x) * new / rate)) * rate / new
    return np.interp(t, np.arange(len(x)), x)


BANDS = np.geomspace(220, 3800, 48)  # Hz, where the mouth's shape shows


def _level(db):
    """Take out loudness and overall tilt, which come from the voice, not the mouth."""
    k = np.log(BANDS / BANDS[0])
    k = (k - k.mean()) / np.linalg.norm(k - k.mean())
    db = db - db.mean(-1, keepdims=True)
    return db - (db @ k)[..., None] * k


def envelope(frame, rate, order=12):
    """How strongly the vocal tract passes each band, by linear prediction (dB)."""
    x = np.append(frame[0], frame[1:] - 0.97 * frame[:-1]) * np.hamming(len(frame))
    r = np.correlate(x, x, "full")[len(x) - 1:len(x) + order]
    if r[0] <= 0:
        return None
    r[0] *= 1.0001
    a, err = np.array([1.0]), r[0]
    for i in range(1, order + 1):  # Levinson-Durbin
        k = -np.dot(a, r[i:0:-1][:len(a)]) / err
        a = np.append(a, 0) + k * np.append(a, 0)[::-1]
        err *= 1 - k * k
        if err <= 0:
            return None
    z = np.exp(-2j * np.pi * BANDS / rate)
    return _level(-20 * np.log10(np.abs(np.polyval(a[::-1], z)) + 1e-9))


def vowel_shape(f1, f2, f3, size=1.0):
    """The same curve for a textbook vowel: resonances in a row."""
    s = 2j * np.pi * BANDS
    db = 0
    for f, bw in ((f1, 80), (f2, 110), (f3, 160), (3500, 220), (4500, 300)):
        w, d = 2 * np.pi * f * size, np.pi * bw
        db = db + 20 * np.log10(np.abs((w * w + d * d) / ((s + d) ** 2 + w * w)))
    return _level(db)


def speech(x, rate, hop=0.01):
    """What the mouth is doing, 100 times a second: loudness 0-1 and a weight per
    viseme. Vowels come from the vocal tract's resonances, hiss from the high band, closed lips from
    short dips between voiced sounds. It hears mouth shapes, not words."""
    x = np.asarray(x, float)
    x = x - x.mean()
    peak = np.max(np.abs(x)) if len(x) else 0
    n = int(len(x) / rate / hop)
    weights = {v: np.zeros(n) for v in VISEMES}
    if peak < 1e-5 or n < 4:
        weights["sil"][:] = 1
        return np.zeros(n), weights
    x = x / peak
    hi, lo = resample(x, rate, 16000), resample(x, rate, 11025)
    level, hiss, centre, voiced = np.zeros(n), np.zeros(n), np.zeros(n), np.zeros(n)
    curves = np.full((n, len(BANDS)), np.nan)
    win = np.hanning(400)
    freqs = np.fft.rfftfreq(400, 1 / 16000)
    hi, lo = np.pad(hi, 512), np.pad(lo, 512)
    for i in range(n):
        c = int((i + 0.5) * hop * 16000) + 512
        w = hi[c - 200:c + 200]
        if len(w) < 400:
            break
        level[i] = np.sqrt(np.mean(w * w))
        s = np.abs(np.fft.rfft(w * win)) ** 2
        total = s.sum() + 1e-12
        hiss[i] = s[freqs > 3500].sum() / total
        centre[i] = (s * freqs).sum() / total
        ac = np.fft.irfft(np.abs(np.fft.rfft(w - w.mean(), 1024)) ** 2)
        if ac[0] > 0:
            voiced[i] = np.max(ac[40:230]) / ac[0]
    db = 20 * np.log10(level + 1e-6)
    top = np.percentile(db, 95)
    floor = max(top - 38, min(np.percentile(db, 5) + 8, top - 15))
    loud = np.clip((db - floor) / max(top - floor, 1), 0, 1)
    for i in np.flatnonzero((loud > 0.25) & (hiss < 0.5) & (voiced > 0.3)):
        c = int((i + 0.5) * hop * 11025) + 512
        e = envelope(lo[c - 165:c + 165], 11025)
        if e is not None:
            curves[i] = e
    have = np.flatnonzero(np.isfinite(curves[:, 0]))
    if len(have):
        best = None
        for size in np.geomspace(0.88, 1.36, 9):  # shorter vocal tracts ring higher: fit one size per voice
            shapes = np.stack([vowel_shape(*f, size) for _, *f in HEARD])
            off = np.sqrt(np.mean((curves[have, None] - shapes[None]) ** 2, -1))
            fit = off.min(1).mean() + 3 * abs(math.log(size / 1.05))
            if best is None or fit < best[0]:
                best = fit, off
        off = np.stack([best[1][:, [i for i, h in enumerate(HEARD) if h[0] == v]].min(1) for v in VOWELS])
        off = np.stack([median(o, 5) if len(have) >= 5 else o for o in off])
        score = np.exp(-(off - off.min(0)) / 1.2)
        score /= score.sum(0)
        k = np.arange(n)
        for row, v in zip(score, VOWELS):
            weights[v] = np.interp(k, have, row)
    noisy = np.clip((hiss - 0.35) / 0.3, 0, 1) * (loud > 0.05)
    strong = np.clip((loud - 0.25) / 0.25, 0, 1)
    weights["SS"], weights["FF"] = noisy * strong, noisy * (1 - strong)
    quiet = 1 - np.clip(loud / 0.12, 0, 1)
    shut = np.zeros(n)
    for a, b in runs(loud < 0.3):  # 30-160 ms dips with sound on both sides: lips or tongue closed
        if a > 0 and b < n - 1 and 3 <= b - a + 1 <= 16 and noisy[a:b + 1].mean() < 0.3:
            shut[a:b + 1] = 1
    weights["PP"], weights["sil"] = shut, quiet * (1 - shut)
    rest = np.clip(1 - weights["PP"] - weights["sil"] - weights["SS"] - weights["FF"], 0, 1)
    for v in VOWELS:
        weights[v] = weights[v] * rest
    return loud, weights


def median(x, k):
    pad = np.pad(x, k // 2, mode="edge")
    return np.median(np.lib.stride_tricks.sliding_window_view(pad, k), -1)


def gaussian(x, sigma):
    if sigma < 0.3:
        return x
    r = int(math.ceil(3 * sigma))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    return np.convolve(np.pad(x, r, mode="edge"), k / k.sum(), "valid")


def thin(t, v, tol):
    """Indices of the keys worth keeping so that straight lines between them stay within tol."""
    keep, stack = {0, len(v) - 1}, [(0, len(v) - 1)]
    while stack:
        a, b = stack.pop()
        if b - a < 2:
            continue
        line = v[a] + (v[b] - v[a]) * (t[a + 1:b] - t[a]) / (t[b] - t[a])
        e = np.abs(v[a + 1:b] - line)
        m = int(np.argmax(e))
        if e[m] > tol:
            keep.add(a + 1 + m)
            stack += [(a, a + 1 + m), (a + 1 + m, b)]
    return sorted(keep)
