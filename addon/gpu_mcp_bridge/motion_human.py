"""How people move, as numbers: measured joint curves, step timing, body
segment masses and the balance of a body on its feet. Plain numpy, no Blender,
so tests/motion_human.py can check it on its own.

Where the numbers come from:
  legs, walking   Moissenet, Leboeuf, Armand 2019, Sci Rep 9:9510, table 2
                  (54 adults; joint angles as a function of speed; CC BY 4.0)
  legs, running   Fukuchi, Fukuchi, Duarte 2017, PeerJ 5:e3298 (28 runners at
                  2.5, 3.5 and 4.5 m/s; peak angles, stride, cadence; CC BY 4.0)
  contact, running  PMC8048400 table 1 (37 runners, 3.8 to 5.4 m/s)
  trunk, pelvis   PMC2843703 (20 adults) and PMC5844821 table 2 (by speed);
                  timing from Huthwelker et al. 2023, table 3
  arms            PMC6935151 table 2 (healthy adults at 1.27 m/s) and the
                  speed trend in PMC4549059
  segment masses  de Leva 1996, J Biomech 29:1223
  tuning, walking Mendeley Data svx74xcrjr v3 (motion capture of 57 adults; CC BY
                  4.0): size and timing of the upper body, stride and swing were
                  set on 29 of them and checked on the other 28
                  (tests/recorded_walk.py repeats it)
Marked "estimate" below: values chosen by eye where no measurement was found.
"""

import math

import numpy as np

from .motion_math import GRAVITY, smooth

LEG = 0.92  # hip height of the people measured, meters
# Gait labs count hip flexion from a pelvis tipped forward and ankle flexion from
# marker positions, so both have an unknown zero. These two put the zeros where a
# planted foot lies flat and the body balances over it; both are within the 5 to 6
# degrees that the study gives as its own error.
TILT = 3.0
KNEE = 4.0  # the table has a straight knee at -3; living knees land a little bent
SOLE = 0.0
SWING = 0.18  # averages over people whose peaks differ in time run low; recorded knees lift this much more
HIP_EARLY = (0, 0.01, 0.045, 0.045, 0.025)  # share of the cycle by which recorded thighs start forward before the table's events
LEAN_RUN = 8.0  # a runner tips the pelvis further forward (estimate)
PERSON = np.array([1.0, 0.0, 30.0, 0.5, 22.0])  # intercept, speed, age, half way between the sexes, BMI

# Rows of table 2: timing in percent of the cycle, then angle in degrees, each as
# intercept, speed / sqrt(g leg), age, sex, BMI. Heel strike is percent 1.
_WALK = {
    "hip": [((1, 0, 0, 0, 0), (9.1713, 20.4474, -0.0393, -4.8, 0.4698)),
            ((37.0166, -10.9165, 0, -0.2067, 0), (-5.7088, 7.0238, -0.0345, -4.7659, 0.3042)),
            ((58.4489, -14.7747, 0, 0.7288, 0.0829), (-11.947, -17.096, -0.0655, -6.4275, 0.4643)),
            ((73.4992, -21.823, 0, -0.4234, 0), (2.7327, -29.6207, -0.0383, -5.9665, 0.35)),
            ((90.0414, -3.1646, 0, 1.0861, 0), (17.7667, 13.8347, -0.0619, -5.4664, 0.2803))],
    "knee": [((1, 0, 0, 0, 0), (-4.8743, 1.4053, 0.0702, -1.3015, 0)),
             ((12.0826, 6.6111, -0.0234, 0, 0), (-8.6072, 31.3556, 0.1093, 0, 0.1168)),
             ((34.9333, 4.5361, 0.0395, 1.2407, 0), (-3.1995, -2.5919, 0.0183, -1.2237, 0.1868)),
             ((56.0112, -16.3459, 0, -0.3331, 0), (5.0083, -5.4871, 0, -2.3842, 0.1132)),
             ((73.4992, -21.823, 0, -0.4234, 0), (35.5374, -12.2774, 0.0301, -2.5634, 0.198)),
             ((77.0733, -7.4887, 0, -0.5444, 0), (41.6388, 21.6639, 0, -1.7741, 0.1663)),
             ((94.2815, -5.5495, 0, -0.0796, 0), (3.4933, 16.9053, 0, 0, -0.1651))],
    "ankle": [((1, 0, 0, 0, 0), (-1.2223, 0, 0, 1.0414, 0)),
              ((7.2097, 0, 0, 0, 0), (-4.6017, 4.0205, 0, 0.7755, -0.0965)),
              ((37.0166, -10.9165, 0, -0.2067, 0), (7.0096, 1.0447, -0.0086, 0, 0.0789)),
              ((51.8442, -14.371, 0.058, 0, 0), (13.448, -2.3965, 0.0298, -0.4831, 0.0765)),
              ((72.0845, -15.6556, 0.0197, -0.2129, 0), (-9.3038, -15.558, 0, 1.428, 0)),
              ((84.7634, 0, 0.016, 0.7208, -0.0472), (7.4315, -2.8563, -0.033, 0, 0))],
}
# Speed m/s, then peak hip flexion and extension, knee flexion, ankle up and down, stride m, strides a minute
_RUN = np.array([[2.5, 43.75, -3.58, 93.52, 26.36, -16.62, 1.86, 80.82], [3.5, 52.76, -7.95, 108.68, 26.54, -20.47, 2.46, 85.68],
                 [4.5, 60.50, -11.75, 119.12, 26.79, -23.17, 2.96, 91.74]])

# Share of body mass, bone, and where along the bone its center lies (from the joint nearer the trunk)
SEGMENTS = [("head", 0.0694, 0.5), ("chest", 0.1596, 0.5), ("spine", 0.1633, 0.5), ("hips", 0.1117, 0.0)] + [
    (f"{b}.{s}", m, at) for s in "LR" for b, m, at in (
        ("upper_arm", 0.0271, 0.5772), ("lower_arm", 0.0162, 0.4574), ("hand", 0.0061, 0.79),
        ("upper_leg", 0.1416, 0.4095), ("lower_leg", 0.0433, 0.4459), ("foot", 0.0137, 0.4415))]

# Each style is a change to the measured walk or run. crouch, lift and width are
# fractions of leg length; push, strike, arms, roll and yaw scale what was measured.
STYLES = {
    "walk": {}, "run": {},
    "sneak": dict(duty=0.68, crouch=0.08, lift=0.07, width=0.13, lean=18, stride=0.85, arms=0.5, elbow=55, strike=0.15, push=1.0, look=-14),
    "march": dict(duty=0.60, lift=0.2, lean=-1, arms=2.3, elbow=6, elbow_swing=0.3, stride=0.95, strike=0.4, roll=0.6),
    "tired": dict(duty=0.68, crouch=0.025, width=0.13, lean=11, stride=0.8, arms=0.6, strike=0.5, push=0.75, roll=1.25, look=16, lift=-0.01),
}


def rate(speed, hip):
    """Speed of a person of the measured size who moves the same way (equal Froude number)."""
    return speed * math.sqrt(LEG / hip)


def is_run(speed, hip):
    return speed * speed / (GRAVITY * hip) > 0.5


def stride_length(v, run):
    """Two steps, in meters, for the measured size at v m/s: a power law through
    the walkers of PMC2843703 and the runners of Fukuchi et al."""
    fr = np.maximum(v, 1e-6) ** 2 / (GRAVITY * LEG)
    return LEG * np.where(run, 2.36 * fr ** 0.4, 2.55 * fr ** 0.3)


def stance_share(v, run):
    """Share of the cycle that a foot is on the ground."""
    walk = (72.4992 - 21.823 * v / math.sqrt(GRAVITY * LEG) - 1.7) / 100
    held = 0.203 * (3.8 / np.maximum(v, 0.5)) ** 0.6
    return np.clip(np.where(run, held * v / stride_length(v, True), walk), 0.18, 0.72)


def push(v):
    """How far the force under a walker strays from body weight, in body weights:
    about 0.15 at 1 m/s and 0.4 at 1.8 (estimate, from typical force plate curves)."""
    return 0.18 * max(v, 0.5) ** 1.75


def _loop_spline(t, y, at):
    """Monotone cubic through points on a circle: peaks stay where they were measured."""
    order = np.argsort(t)
    t, y = np.asarray(t, float)[order], np.asarray(y, float)[order]
    t = np.concatenate([t[-2:] - 1, t, t[:2] + 1])
    y = np.concatenate([y[-2:], y, y[:2]])
    h, s = np.diff(t), np.diff(y) / np.diff(t)
    m = np.zeros(len(t))
    w1, w2 = 2 * h[1:] + h[:-1], h[1:] + 2 * h[:-1]
    same = s[1:] * s[:-1] > 0
    with np.errstate(divide="ignore", invalid="ignore"):
        m[1:-1] = np.where(same, (w1 + w2) / (w1 / s[:-1] + w2 / s[1:]), 0)
    at = np.asarray(at, float) % 1.0
    i = np.clip(np.searchsorted(t, at, "right") - 1, 0, len(h) - 1)
    u = (at - t[i]) / h[i]
    return ((2 * u ** 3 - 3 * u ** 2 + 1) * y[i] + (u ** 3 - 2 * u ** 2 + u) * h[i] * m[i]
            + (3 * u ** 2 - 2 * u ** 3) * y[i + 1] + (u ** 3 - u ** 2) * h[i] * m[i + 1])


def low_pass(x, keep):
    """Keep the first few harmonics of a loop (the last sample is not repeated)."""
    k = np.fft.rfft(x, axis=0)
    k[keep + 1:] = 0
    return np.fft.irfft(k, len(x), axis=0)


def leg_angles(v, run, n=200):
    """Hip, knee and ankle over one cycle from touch-down, in degrees. Flexion
    and toes-up are positive; the hip is measured from the upright thigh."""
    at = np.arange(n) / n
    if not run:
        who = PERSON.copy()
        who[1] = min(max(v, 0.4), 2.2) / math.sqrt(GRAVITY * LEG)
        out = {}
        for j, rows in _WALK.items():
            early = HIP_EARLY if j == "hip" else [0] * len(rows)
            out[j] = low_pass(_loop_spline([(np.dot(a, who) - 1) / 100 - e for (a, _), e in zip(rows, early)], [np.dot(b, who) for _, b in rows], at), 9)
        out["hip"], out["knee"] = out["hip"] - TILT, out["knee"] + KNEE
        out["knee"] = out["knee"] + SWING * np.maximum(out["knee"] - 15, 0)
        return out
    row = [np.interp(v, _RUN[:, 0], _RUN[:, i]) for i in range(1, 6)]
    slope = (_RUN[-1, 1:6] - _RUN[0, 1:6]) / 2.0
    row = [r + s * (min(v, 7.0) - np.clip(v, 2.5, 4.5)) * 0.6 for r, s in zip(row, slope)]
    hf, he, kf, up, down = row
    d = float(stance_share(v, True))
    # Peaks are measured. When they happen, and the values between them, are an estimate.
    return {"hip": low_pass(_loop_spline([0, 0.5 * d, d + 0.03, 0.80], [0.66 * hf, 0.40 * hf, he, hf], at), 7) - LEAN_RUN,
            "knee": low_pass(_loop_spline([0, 0.42 * d, d, 0.40 + 0.85 * d, 0.95], [15, 43, 20, kf, 13], at), 9),
            "ankle": low_pass(_loop_spline([0, 0.12 * d, 0.55 * d, d + 0.02, 0.58, 0.82], [5, 3, up, down, 0, 6], at), 9)}


def upper_body(v, run):
    """Half ranges in degrees of what moves above the hips."""
    if run:  # estimate, except that arms and chest grow with speed as they do in walking
        k = np.clip(v / 3.5, 0.5, 1.6)
        return dict(pelvis_yaw=5.5 * k, chest_yaw=8.0 * k, pelvis_roll=4.5, chest_roll=2.0, nod=2.0, arm=27.0 * k, arm_mean=-14.0,
                    elbow=92.0, elbow_half=14.0 * k, lean=6.0 + 1.0 * v)
    twist, side = max(3.4 + 8.5 * v, 4.0), max(0.2 + 8.5 * v, 2.5)  # chest against pelvis, by speed
    grow = np.clip(1 + 1.1 * (v - 1.27), 0.25, 2.0)
    return dict(pelvis_yaw=0.38 * twist, chest_yaw=0.24 * twist, pelvis_roll=max(side - 3.3, 1.5) * 0.28, chest_roll=2.6, nod=1.3,
                arm=12.25 * grow, arm_mean=-2.0, elbow=16 + 11 * min(1.0, grow), elbow_half=14.0 * min(grow, 1.4), lean=2.2 * v)


# ------------------------------------------------------------- balance

def ride(k, target, push, dt, loop):
    """Solve x'' = k (x - target) + push: a body held up by its feet, which
    falls away from the point that carries it. Of all the ways it could go this
    returns the one that never topples, so it starts to lean before a step does."""
    n = len(k)
    k = np.asarray(k, float)
    rhs = k[:, None] * target - push
    laps = 1
    if loop:  # many laps, keep the middle one: the ends no longer matter
        laps = 2 * int(math.ceil(8 / max(math.sqrt(k.mean()) * n * dt, 0.5))) + 1
        k, rhs = np.tile(k, laps), np.tile(rhs, (laps, 1))
    m, c = len(k), 1 / dt ** 2
    diag, right = -2 * c - k, -rhs
    up = np.full(m, c)
    up[0] = 2 * c  # it starts and ends without speed relative to its path
    low = np.full(m, c)
    low[-1] = 2 * c
    a, b = np.empty(m), np.empty_like(right)
    a[0], b[0] = up[0] / diag[0], right[0] / diag[0]
    for i in range(1, m):
        w = diag[i] - low[i] * a[i - 1]
        a[i], b[i] = up[i] / w, (right[i] - low[i] * b[i - 1]) / w
    x = b
    for i in range(m - 2, -1, -1):
        x[i] -= a[i] * x[i + 1]
    return x[(laps // 2) * n:(laps // 2) * n + n]


def bounce(share, step_seconds, n=200):
    """Height of a running body over one step from touch-down, in meters, and the
    force on the foot in body weights: a half sine push, then free flight."""
    u = np.arange(n) / n
    peak = math.pi / 2 / share
    force = np.where(u < share, peak * np.sin(np.pi * np.minimum(u / share, 1)), 0)
    a = (force - force.mean()) * GRAVITY
    k = np.fft.rfft(a)
    w = 2 * np.pi * np.arange(len(k)) / step_seconds
    k[1:] /= -w[1:] ** 2
    k[0] = 0
    return np.fft.irfft(k, n), force


def second(x, dt, loop):
    """Second difference over time."""
    y = np.concatenate([x[-1:], x, x[:1]]) if loop else np.concatenate([x[:1], x, x[-1:]])
    return (y[2:] - 2 * y[1:-1] + y[:-2]) / dt ** 2


def soften(x, sigma, loop):
    """Gaussian smoothing along time, wrapping round for loops."""
    if sigma < 0.3:
        return x
    r = int(4 * sigma) + 1
    g = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    g /= g.sum()
    n = len(x)
    i = np.arange(-r, n + r)
    y = x[i % n] if loop else x[np.clip(i, 0, n - 1)]
    flat = y.reshape(len(y), -1)
    return np.stack([np.convolve(c, g, "valid") for c in flat.T], -1).reshape(x.shape)


# ------------------------------------------------------------- joint limits

# How far joints turn, in degrees, as (bend, twist, side) ranges. Bend is flexion: the joint
# closes, the back leans forward, the foot and toes lift. Elbows and knees count from a
# straight limb, everything else from the rest pose. Starting points: CDC Normal Joint Range
# of Motion Study, ages 20 to 44 (hip 131 to 134, knee 138 to 142, elbow 145 to 150, forearm
# 77 to 91, ankle -55 to -62), and the average ranges in the Australian GARP table 3.5.1
# (wrist, neck, back). Widened by about 10% for supple people; forearms stand 10 to 15 off the
# upper arm sideways. Ankles lift further under body weight than in either table: Rabin 2015
# (J Athl Train 50(1):30) measured the shin leaning 50 +- 7 in a lunge, which counts bending
# inside the foot too, so 38 is a cautious estimate. Fingers, toes and collar bones are our
# own estimates.
# "spine" and "neck" are whole columns: share them between the bones. The shoulder is a ball
# joint whose range depends on the direction, so it has no entry.
JOINT_LIMITS = {
    "spine": ((-35, 95), (-40, 40), (-35, 35)),
    "neck": ((-60, 55), (-85, 85), (-50, 50)),
    "shoulder": ((-15, 45), (-30, 30), (-35, 35)),
    "lower_arm": ((-8, 155), (-100, 100), (-16, 16)),
    "hand": ((-75, 85), (-25, 25), (-40, 40)),
    "upper_leg": ((-30, 140), (-55, 55), (-55, 55)),
    "lower_leg": ((-6, 155), (-35, 35), (-10, 10)),
    "foot": ((-65, 38), (-35, 35), (-40, 40)),
    "toe": ((-50, 90), (-15, 15), (-20, 20)),
    "finger1": ((-30, 95), (-15, 15), (-28, 28)),
    "finger2": ((-6, 115), (-10, 10), (-10, 10)),
    "finger3": ((-12, 88), (-10, 10), (-10, 10)),
    "thumb1": ((-50, 55), (-45, 45), (-50, 50)),
    "thumb2": ((-15, 65), (-15, 15), (-15, 15)),
    "thumb3": ((-20, 88), (-10, 10), (-10, 10)),
}
