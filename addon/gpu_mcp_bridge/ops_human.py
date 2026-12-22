"""Human movement: gait cycles, standing, and walks along a path that start,
turn and stop.

One engine makes all of them. It is given where and when each foot is planted
(a plan) and works out the rest: leg angles from measurements of people
(motion_human.py), hips that carry the whole body's weight over the feet,
a chest and arms that counter the legs, and loose hands. Feet that are planted
do not move. Same rules as ops.py: bounded arguments, no eval or exec.
"""

import math

import numpy as np

from . import motion_human as mh
from . import motion_math as mm
from .ops import OpError, _choice, _name, _num, _scene
from .ops_anim import _armature
from .ops_motion import FINGERS, Body, _clip_name, _ground, _note, _slide_cm, _summary, _write

TIPTOE, TIPTOE_RUN = 0.04, 0.02  # the ball of the foot lifts this much of a cycle before the toes do (estimate)
FAR = 1e9  # a foot that was always down, or never leaves
# tune: name to (setting, least, most)
TUNE = {"arm_swing_deg": ("arm", 0, 90), "elbow_deg": ("elbow", 0, 140), "lean_deg": ("lean", -20, 45),
        "bounce": ("bounce", -0.15, 0.15), "sway": ("sway", 0, 0.15), "step_width": ("width", 0, 0.5),
        "knee_lift": ("lift", 0, 0.6), "crouch": ("crouch", 0, 0.35), "hip_yaw_deg": ("pelvis_yaw", 0, 25)}
CARRY = ("back", "front", "left_hand", "right_hand", "both_hands", "head")


def _rot(axis, deg):
    return mm.axis_angle(axis, np.radians(deg))


def _aim(sk, a, b):
    return (sk.P0[b] if b is not None else sk.tail[a]) - sk.P0[a]


class Weights:
    """Where the center of mass is, for any pose of this rig."""

    def __init__(self, body, load=None, back_by=0.06):
        sk, at = body.skel, dict(body.at)
        if body.spine:
            at["spine"], at["chest"] = body.spine[0], body.spine[-1]
        else:
            at["spine"] = at["chest"] = at["hips"]
        after = {"chest": "neck", "spine": "chest"}
        for s in "LR":
            after.update({f"upper_arm.{s}": f"lower_arm.{s}", f"lower_arm.{s}": f"hand.{s}", f"upper_leg.{s}": f"lower_leg.{s}",
                          f"lower_leg.{s}": f"foot.{s}", f"foot.{s}": f"toe.{s}"})
        rows = []
        for n, m, along in mh.SEGMENTS:
            if n in at:
                b = at[n]
                # standing people carry their trunk a little behind the hip joints
                back = back_by * body.leg * body.forward if n in ("hips", "spine", "chest") else 0
                rows.append((b, m, sk.P0[b] + along * _aim(sk, b, at.get(after.get(n))) - back))
        if load:
            L, chest = body.leg, at["chest"]
            for where in (("left_hand", "right_hand") if load["where"] == "both_hands" else (load["where"],)):
                share = load["share"] / (2 if load["where"] == "both_hands" else 1)
                if where in ("left_hand", "right_hand"):
                    s = "LR"[where == "right_hand"]
                    b = at.get(f"hand.{s}", at.get(f"lower_arm.{s}", chest))
                    p = sk.tail[b] + 0.15 * L * mm.unit(sk.tail[b] - sk.P0[b])
                elif where == "head":
                    b = at.get("head", chest)
                    p = sk.tail[b] + 0.1 * L * mm.UP
                else:
                    b = chest
                    p = sk.P0[b] + 0.08 * L * mm.UP + (0.24 if where == "front" else -0.22) * L * body.forward
                rows.append((b, share, p))
        total = sum(m for _, m, _ in rows)
        self.rows = [(b, m / total, sk.R0[b].T @ (p - sk.P0[b])) for b, m, p in rows]

    def center(self, R, P):
        return sum(m * (P[:, b] + R[:, b] @ p) for b, m, p in self.rows)


# Both set on the recorded walks (see motion_human)
PAD = 0.006  # how far heel and shoe give on landing, as a share of leg length
RISE = 1.2  # smoothing takes some of a walker's rise and fall away; this puts it back


def _curves(v, run, st, L):
    """Joint curves for one speed and style over a cycle, on a grid of 200."""
    c = mh.leg_angles(v, run)
    if st["crouch"] > 0:
        extra = math.degrees(math.acos(max(1 - st["crouch"], 0.2)))
        c["hip"], c["knee"], c["ankle"] = c["hip"] + extra, c["knee"] + 2 * extra, c["ankle"] + extra
    d = st["duty"] or float(mh.stance_share(v, run))
    natural = float(mh.stance_share(v, run))
    p = np.arange(200) / 200
    # a style with a longer or shorter stance plays the same curves stretched to fit
    warp = np.where(p < d, p * natural / d, natural + (p - d) * (1 - natural) / (1 - d))
    c = {j: np.interp(warp, np.arange(201) / 200, np.append(x, x[0])) for j, x in c.items()}
    foot = c["hip"] - c["knee"] + c["ankle"] - (0 if run else mh.SOLE)
    foot = np.where(foot > 0, foot * st["strike"], foot * st["push"])
    flat = 0.21 * d
    down = p < d
    foot = np.where(down, np.where(p < 0.4 * d, foot * (1 - mm.smooth(p / flat)), np.minimum(foot, 0) * mm.smooth((p - 0.55 * d) / (0.3 * d))), foot)
    return {**c, "foot": foot, "duty": d}


def _roll(pitch, ankle, reach, ball_up, heel):
    """The ankle over a planted sole: it turns about the heel while the toes are
    up, about the ball of the foot once the heel is up, and stays put between."""
    a = np.radians(pitch)
    c, s = np.cos(a), np.sin(a)
    px, dx = np.where(a > 0, -heel, reach), np.where(a > 0, heel, -reach)
    pz = np.where(a > 0, 0.0, ball_up)
    return px + c * dx - s * (ankle - pz), pz + s * dx + c * (ankle - pz)


def _fade(a, slope, u):
    """From a, leaving at a given slope, to nothing at u = 1."""
    u = np.clip(u, 0, 1)[:, None]
    return (2 * u ** 3 - 3 * u ** 2 + 1) * a + (u ** 3 - 2 * u ** 2 + u) * slope


class _Table:
    """Joint curves for every speed in a plan, looked up by sample."""

    def __init__(self, v, run, st, L):
        self.n, self.run = len(v), run
        self.marks = np.unique(np.round(v / 0.1)) * 0.1 if np.ptp(v) > 1e-9 else v[:1]
        self.kinds = [r for r in (0, 1) if (run.min() < 1 if r == 0 else run.max() > 0)]
        self.sets = {r: [_curves(float(x), bool(r), st, L) for x in self.marks] for r in self.kinds}
        i = np.clip(np.searchsorted(self.marks, v, "right") - 1, 0, max(len(self.marks) - 2, 0))
        j = np.minimum(i + 1, len(self.marks) - 1)
        w = np.where(j > i, (v - self.marks[i]) / np.where(j > i, self.marks[j] - self.marks[i], 1), 0).clip(0, 1)
        self.i, self.j, self.w = i, j, w

    def __call__(self, name, p):
        grid, k, out = np.arange(201) / 200, np.arange(self.n), 0
        for r in self.kinds:
            rows = np.array([np.interp(p, grid, np.append(c[name], c[name][0])) for c in self.sets[r]])
            part = rows[self.i, k] * (1 - self.w) + rows[self.j, k] * self.w
            out = out + part * (self.run if r else 1 - self.run)
        return out


def _fill(x, ok, loop):
    """Bridge samples that are not ok from their neighbors."""
    if ok.all():
        return x
    n, k = len(x), np.arange(len(x))
    at = np.concatenate([k[ok] - n, k[ok], k[ok] + n]) if loop else k[ok]
    flat = x.reshape(n, -1)
    return np.stack([np.interp(k, at, np.tile(c[ok], 3) if loop else c[ok]) for c in flat.T], -1).reshape(x.shape)


def _late(x, seconds, dt, loop):
    """The same movement a moment later."""
    n, k = len(x), np.arange(len(x)) - seconds / dt
    return np.interp(k % n, np.arange(n + 1), np.append(x, x[0])) if loop else np.interp(k, np.arange(n), x)


def _steps(body, side, plan, table):
    """Everything about one foot that the hips cannot change."""
    sk, f, L = body.skel, body.forward, body.leg
    t, n = np.arange(len(plan["path"])) * plan["dt"], len(plan["path"])
    ankle, ball = sk.P0[body.at[f"foot.{side}"]], body.ball0[side]
    reach = max(float((ball - ankle) @ f), 0.05 * L)
    size = (float(ankle[2]) - body.floor, reach, float(ball[2]) - body.floor, (0.42 if plan["run"].max() == 0 else 0.35) * reach)
    phase, load, on_foot, rest = np.full(n, 0.5), np.zeros(n), np.full(n, -1), np.zeros(n)
    spot, way, along, share = np.zeros((n, 3)), np.zeros(n), np.zeros(n), np.zeros(n)
    rows = plan["feet"][side]
    for k, (a, b, xy, yaw, d) in enumerate(rows):
        on = (t >= a - 1e-9) & (t <= b + 1e-9)
        first, last = a <= -FAR / 2, b >= FAR / 2
        if first and last:
            q = np.full(n, 0.42)
        elif first:
            q = np.clip(1 - (b - t) / plan["stance_s"], 0.42, 1)
        elif last:
            q = np.clip((t - a) / plan["stance_s"], 0, 0.42)
        else:
            q = (t - a) / (b - a)
        ease, wait = plan["ease_s"], 0.5 * plan["stance_s"]
        if first or last:  # standing still, the weight rests further back than in mid-step
            rest[on] = ((1 if last else mm.smooth((b - t) / wait - 0.5)) * (1 if first else mm.smooth((t - a) / wait)) * np.ones(n))[on]
        load += on * (1 if first else mm.smooth((t - a) / ease)) * (1 if last else mm.smooth((b - t) / ease))
        phase[on], along[on], on_foot[on], spot[on], way[on], share[on] = (q * d)[on], q[on], k, xy, yaw, d
        if k + 1 < len(rows):
            c = rows[k + 1][0]
            up = (t > b + 1e-9) & (t < c - 1e-9)
            phase[up], share[up] = (d + (1 - d) * (t - b) / max(c - b, 1e-6))[up], d
    pitch = table("foot", phase)
    down = on_foot >= 0
    ox, oz = _roll(pitch, *size)
    front = _rot(mm.UP, way) @ f
    hip = np.radians(table("hip", phase))
    knee = table("knee", phase)
    shin = hip - np.radians(knee)
    toe = np.where(pitch > 0, pitch, np.where(down, 0, pitch * mm.smooth((phase - share) / 0.12)))
    # heel pad and shoe give way on landing: recorded ankles keep sinking for the first tenth of the stance
    give = PAD * L * np.clip(1 - along / 0.12, 0, 1) ** 2 * (1 - plan["run"]) * (1 - rest) * down
    # the point of pressure rolls from heel to toe; a runner is on the forefoot sooner
    at = [0, 0.12, 0.45, 0.8, 1]
    under = np.interp(along, at, [-0.3, 0.1, 0.5, 1.0, 1.3]) * (1 - plan["run"]) + np.interp(along, at, [-0.25, 0.35, 0.8, 1.2, 1.35]) * plan["run"]
    return dict(rows=rows, size=size, phase=phase, load=load, down=down, pitch=pitch, toe=toe, way=way, knee=knee,
                ankle=spot + front * ox[:, None] + (oz + give + body.floor)[:, None] * mm.UP,
                press=spot + front * ((under * (1 - rest) + 0.35 * rest) * reach)[:, None],
                out=body.thigh * np.sin(hip) + body.shin * np.sin(shin), below=body.thigh * np.cos(hip) + body.shin * np.cos(shin))


def _swing(body, ft, plan, st, hip, fwd):
    """Ankle path and foot heading. In the air the leg follows the measured hip
    and knee, bent just enough to leave one footprint and land in the next."""
    dt, loop, path, L = plan["dt"], plan["loop"], plan["path"], body.leg
    n = len(path)
    free = hip + fwd * ft["out"][:, None] - mm.UP * ft["below"][:, None] - path
    at, way = ft["ankle"] - path, ft["way"].copy()
    a, reach, ball_up, heel = ft["size"]
    for (_, tb, _, w0, _), (tc, _, _, w1, _) in zip(ft["rows"], ft["rows"][1:]):
        i0, i1 = int(math.floor(tb / dt + 1e-6)), int(math.ceil(tc / dt - 1e-6))
        if i1 - i0 < 2 or (loop and (i1 < 0 or i0 > n)):
            continue
        k = np.arange(i0, i1 + 1)
        span, u, w = i1 - i0, (k - i0) / (i1 - i0), k % n if loop else k
        g, step = free[w], lambda x, i, j: _step(x, i, j, n, loop)
        off0, off1 = at[w[0]] - g[0], at[w[-1]] - g[-1]
        v0 = step(ft["ankle"] - path, i0 - 1, i0) - (g[1] - g[0])
        v1 = step(ft["ankle"] - path, i1, i1 + 1) - (g[-1] - g[-2])
        # meet both footprints, then return to the measured path: place over 40% of the swing, speed over 12%
        soon, late = max(0.12 * span, 1), max(0.25 * span, 1)
        way_out = (g + _fade(off0, 0 * v0, u / 0.4) + _fade(0 * off0, v0 * soon, u * span / soon)
                   + _fade(off1, 0 * v1, (1 - u) / 0.4) + _fade(0 * off1, -v1 * late, (1 - u) * span / late))
        hump = np.sin(np.pi * u) ** 2
        way_out[:, 2] += st["lift"] * L * hump
        c, s = np.cos(np.radians(ft["pitch"][w])), np.sin(np.radians(ft["pitch"][w]))
        low = np.minimum(way_out[:, 2] + s * reach - c * (a - ball_up) - ball_up, way_out[:, 2] - s * heel - c * a) - body.floor
        short = np.maximum(0.014 * L * hump - low, 0)  # toe and heel clear the ground on the way through
        way_out[:, 2] += np.maximum(mh.soften(short, 0.012 / dt, False) * np.minimum(1, 6 * hump), short)
        # a leg in the air stays at least 60% as bent as measured, however fast the hips move away
        leg = way_out + path[w] - hip[w]
        far = np.linalg.norm(leg, axis=1)
        most = np.sqrt(body.thigh ** 2 + body.shin ** 2 + 2 * body.thigh * body.shin * np.cos(np.radians(np.maximum(0.6 * ft["knee"][w], 1))))
        near = most - 0.004 * L * np.logaddexp(0, (most - far) / (0.004 * L))
        way_out += leg * (near / np.maximum(far, 1e-9) - 1)[:, None]
        at[w[1:-1]] = way_out[1:-1]
        way[w[1:-1]] = (w0 + ((w1 - w0 + 180) % 360 - 180) * mm.smooth(u))[1:-1]
    return at + path, way


def _step(x, i, j, n, loop):
    return x[j % n] - x[i % n] if loop else x[min(j, n - 1)] - x[max(i, 0)]


def _leg(body, side, pos, pelvis, goal):
    sk = body.skel
    up, low, foot = (body.at[f"{r}.{side}"] for r in ("upper_leg", "lower_leg", "foot"))
    a = pos + np.einsum("fij,j->fi", pelvis, sk.P0[up] - sk.P0[body.at["hips"]])
    front, left = pelvis @ body.forward, pelvis @ body.left
    knee, ankle, _ = mm.two_bone(a, (a + goal) / 2 + front * 1e-3, goal, body.thigh, body.shin, front)
    return {b: mm.frame_from(d1, left) @ mm.frame_from(d0, body.left).T @ sk.R0[b]
            for b, d0, d1 in ((up, sk.P0[low] - sk.P0[up], knee - a), (low, sk.P0[foot] - sk.P0[low], ankle - knee))}


def _arms(body, want, st, plan, chest, turn, phase):
    """Arms hang from the shoulders and swing against the legs. The elbow follows
    the shoulder, the hand follows the elbow, and fingers rest half closed."""
    sk, f, l, u = body.skel, body.forward, body.left, mm.UP
    dt, loop, live = plan["dt"], plan["loop"], plan["live"]
    load = plan.get("load")
    for s, out, sign, at in (("L", l, 1, 0.5), ("R", -l, -1, 0.0)):
        up, low, hand, collar = (body.at.get(f"{r}.{s}") for r in ("upper_arm", "lower_arm", "hand", "shoulder"))
        if up is None:
            continue
        held = load and (load["where"] in ("front", "both_hands", "left_hand" if s == "L" else "right_hand"))
        hug = load and load["where"] == "front"
        size = st["arm"] * (0.15 if hug else 0.4 if held else 1)
        swing = lambda lag: np.cos(2 * np.pi * (phase - at - lag))
        flex = (12 if hug else 0 if held else st["arm_mean"] * live) + size * live * swing(0.02)
        bend = (80 if hug else 6 if held else 16 + (st["elbow"] - 16) * live) + (0 if held else st["elbow_half"]) * live * swing(0.06)
        flex, bend = flex + plan["breath"] * 0.8, np.maximum(bend + plan["breath"] * 0.5, 3)
        spread = 8 + plan["breath"] * 0.5
        if collar is not None:
            want[collar] = chest @ _rot(u, -sign * 0.12 * flex) @ sk.R0[collar]
        upper = chest @ _rot(l, -flex) @ _rot(f, -sign * np.broadcast_to(spread, flex.shape))
        straight = mm.align(_aim(sk, up, low), -u)
        want[up] = upper @ _rot(u, np.full(len(flex), -sign * 8.0)) @ straight @ sk.R0[up]
        if low is None:
            continue
        inward = np.full(len(flex), -sign * (24.0 if st["elbow"] > 40 or hug else 5.0))
        fore = upper @ _rot(u, inward) @ _rot(l, -bend) @ _rot(f, np.full(len(flex), sign * 4.0))
        want[low] = fore @ _rot(u, np.full(len(flex), -sign * 14.0)) @ mm.align(_aim(sk, low, hand), -u) @ sk.R0[low]
        if hand is None:
            continue
        reach = flex + bend
        flop = np.clip(1.1 * (_late(reach, 0.05, dt, loop) - reach), -25, 25) * (0.2 if held else 1)
        palm = fore @ _rot(l, -flop - 4) @ _rot(u, np.full(len(flex), -sign * 24.0)) @ _rot(f, sign * np.full(len(flex), 6.0))
        rest = mm.align(_aim(sk, low, hand), -u)
        want[hand] = palm @ rest @ sk.R0[hand]
        _fingers(body, want, s, palm @ rest, flop, held)


def _fingers(body, want, side, palm, flop, held):
    sk, base = body.skel, {}
    for name in FINGERS:
        if f"{name}1.{side}" in body.at:
            base[name] = sk.P0[body.at[f"{name}1.{side}"]]
    if "index" not in base or not ({"pinky", "ring", "middle"} & set(base)):
        return
    far = next(base[x] for x in ("pinky", "ring", "middle") if x in base)
    ahead = mm.unit(sum(sk.tail[body.at[f"{x}1.{side}"]] - base[x] for x in base if x != "thumb"))
    across = mm.unit(base["index"] - far)
    inside = mm.unit(np.cross(ahead, across)) * (1 if side == "L" else -1)  # where the palm faces
    axis = mm.unit(np.cross(ahead, inside))
    for i, name in enumerate(("index", "middle", "ring", "pinky")):
        curl = np.zeros(len(palm))
        for k, rest in ((1, 16 + 4 * i), (2, 26 + 4 * i), (3, 14 + 2 * i)):
            b = body.at.get(f"{name}{k}.{side}")
            if b is None:
                break
            curl = curl + ((62.0, 80.0, 40.0)[k - 1] if held else rest - 0.35 * flop / k)
            want[b] = palm @ _rot(axis, curl) @ sk.R0[b]
    curl = np.zeros(len(palm))
    for k, rest in ((1, 8.0), (2, 14.0), (3, 12.0)):
        b = body.at.get(f"thumb{k}.{side}")
        if b is None:
            break
        curl = curl + rest * (2.2 if held else 1)
        want[b] = palm @ _rot(mm.unit(axis + 0.6 * ahead), curl) @ sk.R0[b]


def _act(body, plan, st):
    """Turn a plan into a pose for every sample."""
    sk, f0, l0, u0, L = body.skel, body.forward, body.left, mm.UP, body.leg
    dt, loop, path, run, live = plan["dt"], plan["loop"], plan["path"], plan["run"], plan["live"]
    n, hips = len(path), body.at["hips"]
    turn = _rot(u0, plan["heading"])
    fwd, left = turn @ f0, turn @ l0
    table = _Table(plan["speed"], run, st, L)
    feet = {s: _steps(body, s, plan, table) for s in "LR"}
    PL = feet["L"]["phase"]
    total = feet["L"]["load"] + feet["R"]["load"]
    down = total > 1e-6
    share = {s: _fill(np.where(down, feet[s]["load"] / np.maximum(total, 1e-6), 0), down, loop) for s in "LR"}
    if plan.get("rest_on") is not None:  # standing: how much of the weight the left foot takes
        share = {"L": plan["rest_on"], "R": 1 - plan["rest_on"]}
    press = sum(share[s][:, None] * feet[s]["press"] for s in "LR") + plan.get("lead", 0)
    press = _fill(press - path, down, loop) + path
    # pelvis and chest: the hip of the leg that reaches forward leads, the chest answers
    beat = lambda at, k=1: live * np.cos(2 * np.pi * k * (PL - at))
    more = plan["rock"]
    # timing of the overtones from the recorded walks (see motion_human); runs keep the plain swing
    walk = 1 - run
    pel_yaw = -st["pelvis_yaw"] * (beat(0.03) + walk * (0.23 * beat(-0.05, 3))) + more["yaw"]
    chest_yaw = st["chest_yaw"] * (beat(0.96) + walk * 0.18 * beat(0.12, 3)) + plan["ahead_chest"]
    pel_roll, chest_roll = st["pelvis_roll"] * (run * beat(0.12) + walk * (0.8 * beat(0.2) + 0.5 * beat(0.168, 3))) + more["roll"], -st["chest_roll"] * beat(0.12) + more["chest_roll"]
    nod = st["nod"] * (run * beat(0.08, 2) + walk * beat(0.45, 2)) + more["nod"]
    lean = st["lean"] * (0.25 + 0.75 * live if st["upright"] else 1) + plan["surge"]
    joints = {s: sk.P0[body.at[f"upper_leg.{s}"]] - sk.P0[hips] for s in "LR"}
    middle = (sk.P0[body.at["upper_leg.L"]] + sk.P0[body.at["upper_leg.R"]]) / 2
    pos = path + (sk.P0[hips] - middle) * [1, 1, 0] + sk.P0[hips] * [0, 0, 1]
    back = -0.01 + (0.065 + 0.01) * float(run.max())
    masses, bare = Weights(body, plan.get("load"), back), Weights(body, None, back)
    drift = 0 if loop else mh.soften(mh.second(path, dt, False), 0.05 / dt, False)[:, :2]
    pull = np.zeros(2) if plan.get("pull") is None else plan["pull"]
    hop, thrust = plan["hop"]
    trim = np.zeros(2)  # how far the trunk leans away from a load, forward and left
    height = np.full(n, float(middle[2]))
    first, last = (2, 9) if plan.get("load") else (0, 0)  # laps that settle the lean, once the legs are in place
    for lap in range(8 + first):
        pelvis = turn @ _rot(u0, pel_yaw) @ _rot(l0, 0.3 * (lean + trim[0])) @ _rot(f0, pel_roll + 0.5 * plan["bank"] - 0.3 * trim[1])
        chest = turn @ _rot(u0, chest_yaw) @ _rot(l0, lean + nod + trim[0]) @ _rot(f0, chest_roll + 0.7 * plan["bank"] - trim[1])
        want = {hips: pelvis @ sk.R0[hips]}
        for i, b in enumerate(body.spine):
            want[b] = mm.slerp(pelvis, chest, np.full(n, (i + 1) / len(body.spine))) @ sk.R0[b]
        top = chest if body.spine else pelvis
        # the eyes stay on something ahead: the head tips down as the body rises
        level = height - (height.mean() if loop else mh.soften(height, 0.5 / dt, False))
        level = level * run + _late(level, 0.1 * plan["cycle_s"], dt, loop) * walk
        look = np.degrees(np.arctan2(level, 1.1 * L)) + st["look"] + 0.12 * lean + more["look"]
        # and it still turns and tilts a little with the chest, by as much as in the recorded walks
        calm = (turn @ _rot(u0, plan["ahead_head"] + 1.35 * walk * beat(0.96)) @ _rot(l0, look)
                @ _rot(f0, 0.25 * plan["bank"] - walk * (1.6 * beat(0.14) - 0.5 * beat(0.08, 3))))
        for r, k in (("neck", 0.5), ("head", 1.0)):
            if r in body.at:
                want[body.at[r]] = mm.slerp(top, calm, np.full(n, k)) @ sk.R0[body.at[r]]
        _arms(body, want, st, plan, top, turn, PL)
        hip = {s: np.einsum("fij,j->fi", pelvis, joints[s]) for s in "LR"}
        goal, rise, most = {}, np.zeros(n), np.full(n, np.inf)
        for s in "LR":
            ft = feet[s]
            goal[s], way = _swing(body, ft, plan, st, pos + hip[s], fwd)
            face = _rot(u0, way)
            want[body.at[f"foot.{s}"]] = face @ _rot(l0, -ft["pitch"]) @ sk.R0[body.at[f"foot.{s}"]]
            if (tip := body.at.get(f"toe.{s}")) is not None:  # just off the ground the toes stay bent up, or their tips would dig in
                a, reach, ball_up, _ = ft["size"]
                c, d = np.cos(np.radians(ft["pitch"])), np.sin(np.radians(ft["pitch"]))
                room = goal[s][:, 2] + d * reach - c * (a - ball_up) - ball_up - body.floor
                long = 1.15 * float(np.linalg.norm(sk.tail[tip] - sk.P0[tip]))
                want[tip] = face @ _rot(l0, -np.maximum(ft["toe"], -np.degrees(np.arcsin(np.clip(room / long, 0, 1))))) @ sk.R0[tip]
            # how high this leg holds the hips with the knee bent as measured, and at the most
            flat = ((goal[s] - pos - hip[s])[:, :2] ** 2).sum(-1)
            bend = np.radians(np.maximum(ft["knee"], 1))
            stand = lambda sq: goal[s][:, 2] - hip[s][:, 2] + np.sqrt(np.maximum(sq - flat, (0.3 * L) ** 2))
            rise += share[s] * stand(body.thigh ** 2 + body.shin ** 2 + 2 * body.thigh * body.shin * np.cos(bend))
            most = np.where(ft["down"], np.minimum(most, stand(((0.9975 if run.max() == 0 else 0.9985) * L) ** 2)), most)
        rise = _fill(np.minimum(rise, most) if run.max() == 0 else rise, down, loop)
        if loop and live.min() > 0:
            if run.max() == 0:  # recorded bodies answer the legs a moment later than stiff ones would
                rise = np.roll(rise, int(round(0.045 * n)))
            walked, room = mh.low_pass(rise, 2), np.where(np.isfinite(most), most, 1e9)
            for _ in range(40):  # the smoothest rise and fall that no planted leg has to stretch for
                rise = rise - np.maximum(walked - room, 0)
                walked = mh.low_pass(rise, 2)
            # but no livelier than the push that people give the ground at this speed
            jolt = np.abs(mh.second(walked, dt, True)).max() / mm.GRAVITY
            walked = walked.mean() + (walked - walked.mean()) * min(RISE, mh.push(plan["speed"][0]) / max(jolt, 1e-6))
        else:
            walked, room = mh.soften(rise, 0.075 / dt, loop), np.where(np.isfinite(most), most, 1e9)
            for _ in range(40):
                rise = rise - np.maximum(walked - room, 0)
                walked = mh.soften(rise, 0.075 / dt, loop)
        weigh = lambda: masses.center(*_solve(body, want, pos, pelvis, goal))
        height = walked
        if run.max() > 0:  # in the air it is the center of mass that flies, not the hips
            inner = (weigh() - pos)[:, 2]
            calmly = (lambda x: np.full(n, np.sum(x * thrust) / thrust.sum())) if loop else (lambda x: mh.soften(x, 0.3 / dt, False))
            flown = hop - inner
            height = walked * (1 - run) + (calmly(rise - flown) + flown) * run
        if st["bounce"] is not None:
            mid = height.mean()
            height = mid + (height - mid) * (st["bounce"] * (1 if run.max() == 0 else -1)) * L / max(np.ptp(height) / 2, 1e-6)
        over = np.maximum(height - np.where(np.isfinite(most), most, 1e9), 0)
        if loop and live.min() > 0:
            height = height - over.max()  # lower all of it: a bump would jolt the body
        elif over.max() > 0:
            size = max(int(0.12 / dt), 1)
            peak = np.lib.stride_tricks.sliding_window_view(np.pad(over, size, mode="wrap" if loop else "edge"), 2 * size + 1).max(-1)
            height = height - np.maximum(mh.soften(peak, 0.06 / dt, loop), over)
        pos = pos * [1, 1, 0] + height[:, None] * u0
        # balance: the center of mass rides on the point of pressure under the feet
        R, P = _solve(body, want, pos, pelvis, goal)
        com = masses.center(R, P)
        lift = 1 + mh.second(mh.soften(com[:, 2], 0.02 / dt, loop), dt, loop) / mm.GRAVITY
        force = np.where(run > 0, thrust * run + np.clip(lift, 0.2, 2.5) * (1 - run), np.clip(lift, 0.2, 2.5))
        k = mm.GRAVITY * force / np.maximum(com[:, 2] - body.floor, 0.2 * L)
        aim = mh.ride(k, (press - path)[:, :2], pull - drift, dt, loop)
        if st["sway"] is not None:
            side = np.sum(aim * left[:, :2], -1)
            aim = aim + ((side - side.mean()) * (st["sway"] * L / max(np.ptp(side) / 2, 1e-6) - 1))[:, None] * left[:, :2]
        miss = (aim + path[:, :2] - com[:, :2]) @ np.eye(2, 3)
        if first <= lap < last:  # lean until the hips are back over the feet, or most of the way
            aside = lambda c: np.array([np.mean(np.sum((c - pos) * d, -1)) for d in (fwd, left)])
            if lap == first:
                own = aside(bare.center(R, P))
                # the hips give way for part of it; a load on the head stays over an upright body
                spare = {"head": 1.0, "back": 0.25}.get(plan["load"]["where"], 0.42) * (aside(com) - own)
            trim = np.clip(trim - 0.8 * np.degrees((aside(com) - own - spare) / (0.5 * L)), -35, 45)
        pos = pos + miss
        if lap > 2 and np.abs(miss).max() < 2e-4 * L and lap >= last:
            break
    for s in "LR":
        want.update(_leg(body, s, pos, pelvis, goal[s]))
    return want, pos, feet, goal


def _solve(body, want, pos, pelvis, goal):
    rot, loc = body.skel.rest(len(pos))
    legs = {}
    for s in "LR":
        legs.update(_leg(body, s, pos, pelvis, goal[s]))
    return body.skel.solve(rot, loc, {**want, **legs}, {body.at["hips"]: pos})


# ------------------------------------------------------------- plans

def _style(style, v, args):
    """Settings for one style: the measured upper body, then the style's own
    changes, then the caller's."""
    run = style == "run"
    change = mh.STYLES.get(style, {})
    st = {**mh.upper_body(v, run), "duty": None, "crouch": 0.0, "lift": 0.0, "width": 0.05 if run else 0.11, "strike": 1.0, "push": 1.0 if run else 0.93,
          "look": 0.0, "bounce": None, "sway": None, "stride": 1.0, "upright": style in ("walk", "run")}
    for k, x in change.items():
        if k == "arms":
            st["arm"] *= x
            st["elbow_half"] *= x if x < 1 else 1
        elif k in ("roll", "elbow_swing"):
            for name in {"roll": ("pelvis_roll", "chest_roll"), "elbow_swing": ("elbow_half",)}[k]:
                st[name] *= x
        else:
            st[k] = x
    tune = args.get("tune", {})
    if not isinstance(tune, dict) or set(tune) - set(TUNE):
        raise OpError(f"tune takes {', '.join(TUNE)}")
    for k in tune:
        key, lo, hi = TUNE[k]
        st[key] = _num(tune, k, 0, lo, hi)
    return st


def _load(args, body):
    """What the character carries, as a share of its own weight."""
    c = args.get("carry")
    if c is None:
        return None
    if not isinstance(c, dict) or set(c) - {"kg", "where", "body_kg"}:
        raise OpError("carry takes kg, where and body_kg")
    where = c.get("where", "back")
    if where not in CARRY:
        raise OpError(f"carry.where must be one of: {', '.join(CARRY)}")
    tall = body.leg / 0.48
    own = _num(c, "body_kg", 22.0 * tall ** 2 * max(tall / 1.75, 0.2), 0.01, 100_000)
    share = _num(c, "kg", None, 0, 100_000) / own
    if share > 0.6:
        raise OpError(f"that is {100 * share:.0f}% of a {own:.0f} kg body; people walk with 60% at most (set body_kg for a heavier character)")
    return {"where": where, "share": share} if share else None


def _pull(args, body):
    """A steady push on the body, as an acceleration in the clip's own axes."""
    p = args.get("push")
    if p is None:
        return None
    if not isinstance(p, dict) or set(p) - {"forward", "left"}:
        raise OpError("push takes forward and left, as a share of body weight")
    return mm.GRAVITY * (_num(p, "forward", 0, -0.3, 0.3) * body.forward + _num(p, "left", 0, -0.3, 0.3) * body.left)[:2]


def _still(n):
    zero = np.zeros(n)
    return {"roll": zero, "chest_roll": zero, "nod": zero, "yaw": zero, "look": zero}


def _fine(fps):
    return int(max(1, math.ceil(180 / fps)))


def _save(rig, body, name, want, pos, sub, note, loop):
    """Thin the fine samples down to frames and write the clip."""
    pick = lambda x: np.concatenate([x[::sub], x[:1]]) if loop else x[::sub]
    want, pos = {b: pick(r) for b, r in want.items()}, pick(pos)
    rot, loc = body.skel.rest(len(pos))
    hips = body.at["hips"]
    travel = note.pop("carry_on", None)
    if travel is not None:
        pos = pos + np.arange(len(pos))[:, None] * travel
    R, P = body.skel.solve(rot, loc, want, {hips: pos})
    return _write(rig, body.skel, name, rot, loc, set(want), {hips}, note), R, P


def _home(body):
    return (body.skel.P0[body.at["upper_leg.L"]] + body.skel.P0[body.at["upper_leg.R"]]) / 2 * [1, 1, 0]


def op_gait_cycle(args):
    rig = _armature(_name(args, "armature"))
    body = Body(rig)
    fps = _scene().render.fps / _scene().render.fps_base
    style = _choice(args, "style", "auto", ("auto", "idle") + tuple(mh.STYLES))
    L = body.leg
    hip = float(np.mean([body.skel.P0[body.at[f"upper_leg.{s}"]][2] for s in "LR"])) - body.floor
    speed = _num(args, "speed", {"idle": 0.0, "run": 3.4 * math.sqrt(L / 0.9), "sneak": 0.7, "tired": 0.8}.get(style, 1.35)
                 * (1 if style in ("run", "idle") else math.sqrt(L / 0.9)), 0, 15)
    if style == "auto":
        style = "idle" if speed == 0 else "run" if mh.is_run(speed, hip) else "walk"
    if style != "idle" and speed < 0.05 * math.sqrt(L):
        raise OpError("speed is too slow to walk; use style idle to stand")
    name = _clip_name(args, f"{rig.name}{style.title()}")
    v, run = mh.rate(speed, hip), style == "run"
    st, load, pull = _style(style, v, args), _load(args, body), _pull(args, body)
    if style not in ("idle", "run") and speed ** 2 > mm.GRAVITY * hip:
        raise OpError(f"at {speed:g} m/s these legs would leave the ground: nobody walks faster than {math.sqrt(mm.GRAVITY * hip):.1f} m/s at this size; use style run")
    if style == "idle":
        return _idle(args, rig, body, name, fps, st, load, pull)
    in_place = args.get("in_place", True) is not False
    stride = _num(args, "stride", float(mh.stride_length(v, run)) * hip / mh.LEG * st["stride"], 0.02, 20)
    N = int(round(stride / speed * fps))
    if N < 6:
        raise OpError(f"that is {N} frames per cycle at {fps:g} fps; slow down, lengthen the stride or raise the frame rate (6 at least)")
    if N > 600:
        raise OpError("that is over 600 frames per cycle; speed up or shorten the stride")
    stride = speed * N / fps  # whole frames, so the loop closes and the speed is exact
    duty = st["duty"] or float(mh.stance_share(v, run))
    if stride * duty > 1.55 * L:
        raise OpError(f"a {stride:.2f} m stride is too long for {L:.2f} m legs; lower the speed or the stride")
    sub = _fine(fps)
    n, T = N * sub, N / fps
    dt = T / n
    st["duty"] = duty
    velocity = speed * body.forward
    reach = {s: max(float((body.ball0[s] - body.skel.P0[body.at[f"foot.{s}"]]) @ body.forward), 0.05 * L) for s in "LR"}
    held = duty - (TIPTOE_RUN if run else TIPTOE)
    feet = {}
    for s, sign, late in (("L", 1, 0.0), ("R", -1, 0.5)):
        feet[s] = []
        for k in range(-2, 3):
            a = (k + late) * T
            spot = velocity * (a + duty * T / 2) - 0.35 * reach[s] * body.forward + sign * st["width"] * L / 2 * body.left
            feet[s].append((a, a + held * T, spot, 0.0, held))
    k = np.arange(n)
    wave, force = mh.bounce(min(2 * duty, 0.98), T / 2, max(n // 2, 8)) if run else (np.zeros(2), np.ones(2))
    beat = lambda x: np.interp((k / n * 2) % 1.0, np.arange(len(x) + 1) / len(x), np.append(x, x[0]))
    plan = dict(dt=dt, loop=True, path=np.outer(k * dt, velocity), heading=np.zeros(n), speed=np.full(n, v), run=np.full(n, float(run)),
                live=np.ones(n), feet=feet, stance_s=duty * T, cycle_s=T, ease_s=max(duty - 0.5, 0.05) * T if not run else 0.2 * duty * T,
                rock=_still(n), ahead_chest=np.zeros(n), ahead_head=np.zeros(n), surge=np.zeros(n), bank=np.zeros(n), breath=np.zeros(n),
                hop=(beat(wave), beat(force)), load=load, pull=pull)
    want, pos, tracks, _ = _act(body, plan, st)
    pos = pos - plan["path"] + _home(body)
    note = {"kind": "gait", "style": style, "loop": True, "in_place": in_place, "cycle": N, "leg": L, "speed": speed,
            "travel": [stride, 0.0], "signature": body.signature(), "carry_on": None if in_place else velocity / fps}
    down, t = {}, np.arange(N + 1) / N
    for s, late in (("L", 0.0), ("R", 0.5)):
        p = (t + late) % 1.0
        down[s] = mm.runs((p >= 0.16 * duty - 1e-9) & (p <= held + 1e-9))
    note["contacts"] = {s: [[a + 1, b + 1] for a, b in rows] for s, rows in down.items()}
    act, R, P = _save(rig, body, name, want, pos, sub, note, True)
    out = _summary(act, _note(act), armature=rig.name, style=style, cycle_frames=N, stride_m=round(stride, 3),
                   steps_per_minute=round(120 * fps / N, 1), planted_share=round(duty, 3),
                   slide_cm=_slide_cm(body, R, P, _ground(_note(act), body, N + 1), down), note="play and repeat it with clip_use")
    return out


def _idle(args, rig, body, name, fps, st, load, pull):
    """Standing: weight that drifts from leg to leg, breath, and small glances. Loops."""
    N = int(round(_num(args, "seconds", 4.0, 1.0, 30.0) * fps))
    sub, L = _fine(fps), body.leg
    n = N * sub
    dt = N / fps / n
    u = np.arange(n) / n
    wave = lambda k, at=0.0: np.sin(2 * np.pi * (k * u - at))
    breaths = max(1, round(N / fps / 4))
    shift = 0.8 * wave(1) + (0.2 * wave(2, 0.1) if N / fps >= 6 else 0)
    breath = wave(breaths, 0.1)
    rock = _still(n)
    rock["roll"], rock["chest_roll"] = 2.2 * shift, -1.0 * shift
    rock["nod"], rock["yaw"], rock["look"] = -0.7 * breath, 1.5 * shift, 0.8 * wave(1, 0.3)
    glance = 3.0 * wave(1, 0.2) + (2.0 * wave(3, 0.4) if N / fps >= 6 else 0)
    zero = np.zeros(n)
    feet = {}
    for s, sign in (("L", 1), ("R", -1)):
        p = body.skel.P0[body.at[f"foot.{s}"]]
        feet[s] = [(-FAR, FAR, (p * [1, 1, 0]) - _home(body), 0.0, 0.62)]
    plan = dict(dt=dt, loop=True, path=np.zeros((n, 3)), heading=zero, speed=np.full(n, 0.8), run=zero, live=zero, feet=feet, stance_s=1.0, cycle_s=0.0, ease_s=0.2,
                rock=rock, ahead_chest=0.35 * glance, ahead_head=glance, surge=zero, bank=zero, breath=breath, hop=(zero, np.ones(n)),
                rest_on=0.5 + 0.22 * shift, load=load, pull=pull)
    want, pos, _, _ = _act(body, plan, {**st, "lean": st["lean"] * 0.3})
    down = {s: [[0, N]] for s in "LR"}
    note = {"kind": "gait", "style": "idle", "loop": True, "in_place": True, "cycle": N, "leg": L, "speed": 0.0, "travel": [0.0, 0.0],
            "signature": body.signature(), "contacts": {s: [[1, N + 1]] for s in "LR"}}
    act, R, P = _save(rig, body, name, want, pos + _home(body), sub, note, True)
    return _summary(act, _note(act), armature=rig.name, style="idle", cycle_frames=N,
                    slide_cm=_slide_cm(body, R, P, np.zeros((N + 1, 3)), down), note="play and repeat it with clip_use")


# ------------------------------------------------------------- walking somewhere

def _route(rig, body, points):
    """The way to go, in world meters from where the rig stands, with corners rounded as people round them."""
    if not isinstance(points, list) or not 1 <= len(points) <= 200:
        raise OpError("points must be 1 to 200 places, each [x, y] in world meters")
    start = np.array(rig.matrix_world.translation[:2])  # Body already has the rig's turn and scale in it
    rows = [_home(body)[:2]]
    for i, p in enumerate(points):
        if not isinstance(p, (list, tuple)) or len(p) not in (2, 3) or any(isinstance(x, bool) or not isinstance(x, (int, float)) or not abs(x) < 1e5 for x in p):
            raise OpError(f"points[{i}] must be [x, y] in world meters")
        rows.append(np.array(p[:2], float) - start)
    rows = np.array(rows)
    far = np.linalg.norm(np.diff(rows, axis=0), axis=1)
    if (far < 0.05 * body.leg).any():
        raise OpError(f"points[{int(np.argmax(far < 0.05 * body.leg))}] is where the walk already is; leave it out")
    if far.sum() < 0.5 * body.leg:
        raise OpError(f"that is only {far.sum():.2f} m; a walk needs half a leg length at least")
    at = np.concatenate([[0], np.cumsum(far)])
    ds = 0.01 * body.leg
    n = max(int(at[-1] / ds), 8)
    if n > 200_000:
        raise OpError("that route is too long")
    s = np.linspace(0, at[-1], n + 1)
    line = np.stack([np.interp(s, at, rows[:, i]) for i in (0, 1)], -1)
    # round the corners, but start and stop exactly where asked
    pad = 120
    ends = np.concatenate([2 * line[:1] - line[pad:0:-1] if n > pad else np.repeat(line[:1], pad, 0), line,
                           2 * line[-1:] - line[-2:-pad - 2:-1] if n > pad else np.repeat(line[-1:], pad, 0)])
    if n > pad:
        k = np.arange(-pad, pad + 1)
        w = np.exp(-0.5 * (k / (pad / 3)) ** 2)
        line = np.stack([np.convolve(ends[:, i], w / w.sum(), "valid") for i in (0, 1)], -1)
    off = max(float(np.linalg.norm(line - r, axis=1).min()) for r in rows)
    s = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(line, axis=0), axis=1))])
    way = np.degrees(np.unwrap(np.arctan2(*(np.gradient(line, axis=0) @ np.stack([body.left[:2], body.forward[:2]], -1)).T)))
    return line, s, way, off


def _pace(s, way, top, start, stop, run, L):
    """Speed along the route: gentle starts and stops, and slower round tight turns."""
    g = mm.GRAVITY
    bend = np.abs(np.gradient(np.radians(way), s))
    side, go, halt = (0.25, 0.15, 0.15) if run else (0.13, 0.11, 0.12)  # shares of gravity (estimate)
    v = np.minimum(top, np.sqrt(side * g / np.maximum(bend, 1e-6)))
    v = np.maximum(v, 0.35 * math.sqrt(g * L) * 0.4)
    v[0], v[-1] = top if start == "moving" else 0.0, top if stop == "moving" else 0.0
    ds = np.diff(s)
    for i in range(len(ds)):
        v[i + 1] = min(v[i + 1], math.sqrt(v[i] ** 2 + 2 * go * g * ds[i]))
    for i in range(len(ds) - 1, -1, -1):
        v[i] = min(v[i], math.sqrt(v[i + 1] ** 2 + 2 * halt * g * ds[i]))
    return v


def op_walk_path(args):
    """Walk or run a route: lean into the first step, speed up, bank through turns
    with the head leading, slow down and stop with the feet together."""
    rig = _armature(_name(args, "armature"))
    body = Body(rig)
    fps = _scene().render.fps / _scene().render.fps_base
    style = _choice(args, "style", "auto", ("auto",) + tuple(mh.STYLES))
    L = body.leg
    hip = float(np.mean([body.skel.P0[body.at[f"upper_leg.{s}"]][2] for s in "LR"])) - body.floor
    top = _num(args, "speed", {"run": 3.0, "sneak": 0.7, "tired": 0.8}.get(style, 1.35) * math.sqrt(L / 0.9), 0.05, 15)
    if style == "auto":
        style = "run" if mh.is_run(top, hip) else "walk"
    if style != "run" and top ** 2 > mm.GRAVITY * hip:
        raise OpError(f"nobody of this size walks faster than {math.sqrt(mm.GRAVITY * hip):.1f} m/s; use style run")
    name = _clip_name(args, f"{rig.name}Path")
    before, after = _num(args, "stand_before", 0.6, 0.3, 20), _num(args, "stand_after", 1.0, 0.5, 20)
    line, s_at, way, off = _route(rig, body, args.get("points"))
    v_at = _pace(s_at, way, top, "stand", "stand", style == "run", L)

    # when the body is where
    sub = _fine(fps)
    dt = 1 / fps / sub
    mean = np.maximum((v_at[1:] + v_at[:-1]) / 2, 1e-3)
    clock = np.concatenate([[0], np.cumsum(np.diff(s_at) / mean)])
    face = way[0]  # turn on the spot first when the route starts behind the character
    spin = abs(face) / 110.0 if abs(face) > 50 else 0.0
    t0 = before + spin
    seconds = t0 + clock[-1] + after + 0.9 * math.sqrt(L / 0.9)
    if seconds * fps > 20_000:
        raise OpError(f"that walk takes {seconds:.0f} s, over 20000 frames; shorten the route or raise the speed")
    n = int(math.ceil(seconds * fps)) * sub + 1
    t = np.arange(n) * dt
    where = mh.soften(np.interp(t - t0, clock, s_at), 0.12 / dt, False)
    where = np.clip((where - where[0]) / (where[-1] - where[0]), 0, 1) * s_at[-1]
    v = np.gradient(where, dt)
    path = np.stack([np.interp(where, s_at, line[:, i]) for i in (0, 1)] + [np.zeros(n)], -1)
    heading = np.interp(where, s_at, way)
    turn_s = spin if spin else max(abs(face) / 110.0, 0.5)
    heading = heading - face * (1 - mm.smooth((t - (before if spin else before - 0.1)) / turn_s))
    heading = mh.soften(heading, 0.1 / dt, False)

    # steps: cadence follows speed, but no step is slower than an easy one
    rate = np.array([mh.rate(x, hip) for x in v])
    run = mh.soften(mm.smooth((rate - 1.9) / 0.5), 0.1 / dt, False) if style == "run" else np.zeros(n)
    st = _style(style, float(rate.max()), args)
    easy = 0.6 * float(rate.max()) if style != "run" else 1.3
    pace = np.maximum(rate, min(easy, 1.0))
    stride = np.array(mh.stride_length(pace, False)) * (1 - run) + np.array(mh.stride_length(pace, True)) * run
    turn = pace / (stride * st["stride"]) * math.sqrt(mh.LEG / hip)  # cycles per second
    duty = np.array([st["duty"] or float(mh.stance_share(x, False)) for x in pace[::sub]])
    duty = np.interp(t, t[::sub], duty) * (1 - run) + np.interp(t, t[::sub], [float(mh.stance_share(max(x, 1.9), True)) for x in pace[::sub]]) * run
    duty = duty - TIPTOE * (1 - run) - TIPTOE_RUN * run
    going = (t >= before) & (t <= t0 + clock[-1])
    done = np.cumsum(np.where(going, turn, 0)) * dt
    d0, d1 = duty[np.argmax(going)], duty[-1]
    count = max(int(round(2 * (done[-1] - 0.2 + d0 - 0.5))), 1)
    turn = turn * (count / 2 + 0.2 - (d0 - 0.5)) / done[-1]
    phase = d0 - 0.5 + np.cumsum(np.where(t >= before, turn, 0)) * dt
    when = lambda p: float(np.interp(p, phase[t >= before], t[t >= before]))
    first = "L" if (way[min(len(way) - 1, 40)] if abs(face) < 1 else face) > 5 else "R"
    sides = [first if k % 2 else "LR"[first == "L"] for k in range(count + 2)]
    spread = st["width"] * L / 2
    reach = {s: max(float((body.ball0[s] - body.skel.P0[body.at[f"foot.{s}"]]) @ body.forward), 0.05 * L) for s in "LR"}

    def stand(side, i):
        a = math.radians(heading[i])
        f, l = (math.cos(a) * body.forward + math.sin(a) * body.left), (math.cos(a) * body.left - math.sin(a) * body.forward)
        return path[i] - 0.35 * reach[side] * f + (1 if side == "L" else -1) * spread * l
    feet = {s: [[-FAR, None, stand(s, 0), 0.0, float(d0)]] for s in "LR"}
    for k in range(1, count + 2):
        side = sides[k]
        lands = when(k / 2)
        i = min(int(lands / dt), n - 1)
        d = float(duty[i])
        leaves = when(k / 2 + d)
        prior = feet[side][-1]
        prior[1] = when(k / 2 - 1 + float(duty[min(int(when(max(k / 2 - 1, 0)) / dt), n - 1)])) if prior[1] is None else prior[1]
        final = k >= count
        mid = n - 1 if final else min(int((lands + leaves) / 2 / dt), n - 1)
        # a runner who speeds up or slows down covers unequal halves: the foot goes halfway between where the hips arrive and leave
        ends = 0 if final else run[mid] * ((path[i] + path[min(int(leaves / dt), n - 1)]) / 2 - path[mid])
        feet[side].append([lands, FAR if final else leaves, stand(side, mid) + ends, float(heading[mid]), d])
    feet = {s: [tuple(r) for r in rows] for s, rows in feet.items()}
    last = max(rows[-1][0] for rows in feet.values())

    live = mm.smooth((t - before + 0.1) / 0.5) * (1 - mm.smooth((t - last + 0.45) / 0.6))
    ahead = lambda sec: np.interp(t + sec, t, heading) - heading
    speed_up = mh.soften(np.gradient(v, dt), 0.1 / dt, False)
    curl = np.gradient(np.radians(heading), dt) * v
    breath = np.sin(2 * np.pi * t / 3.6) * (1 - 0.5 * live)
    step_s = 1 / float(turn.max()) / 2
    half = 2 * phase % 1.0
    if run.max() > 0:
        wave, force = mh.bounce(min(2 * float(duty.min()), 0.98), step_s, 200)
        beat = lambda x: np.interp(half, np.arange(201) / 200, np.append(x, x[0]))
        hop = (beat(wave), beat(force))
    else:
        hop = (np.zeros(n), np.ones(n))
    plan = dict(dt=dt, loop=False, path=path, heading=heading, speed=np.maximum(rate, 0.5), run=run, live=live, feet=feet,
                cycle_s=float(np.median(1 / turn[going])), stance_s=float(np.median(duty)) / float(np.median(turn[going])), ease_s=0.1 * float(np.median(1 / turn[going])),
                rock=_still(n), ahead_chest=np.clip(0.6 * ahead(0.15), -25, 25), ahead_head=np.clip(ahead(0.35), -55, 55),
                surge=np.clip(np.degrees(np.arctan(speed_up / mm.GRAVITY)) * 0.8, -8, 12), bank=-np.degrees(np.arctan(curl / mm.GRAVITY)),
                breath=breath, hop=hop, load=_load(args, body), pull=None)
    want, pos, tracks, _ = _act(body, plan, st)
    down = {s: [[max(int(math.ceil((a + (0.16 * (b - a) if b < FAR / 2 and a > -FAR / 2 else 0.1 if a > -FAR / 2 else 0)) * fps - 1e-6)), 0),
                 min(int(math.floor(b * fps + 1e-6)), (n - 1) // sub)] for a, b, *_ in rows] for s, rows in feet.items()}
    note = {"kind": "path", "style": style, "loop": False, "in_place": False, "leg": L, "travel": [0.0, 0.0], "signature": body.signature(),
            "contacts": {s: [[a + 1, b + 1] for a, b in rows if b >= a] for s, rows in down.items()}}
    act, R, P = _save(rig, body, name, want, pos, sub, note, False)
    F = len(R)
    return _summary(act, _note(act), armature=rig.name, style=style, steps=count + 1, route_m=round(float(s_at[-1]), 2), top_speed_mps=round(float(v.max()), 2),
                    corners_cut_m=round(off, 2), slide_cm=_slide_cm(body, R, P, np.zeros((F, 3)), {s: [r for r in rows if r[1] > r[0]] for s, rows in down.items()}),
                    note="the character walks from where it stands; play it with clip_use")


OPS = {"gait_cycle": op_gait_cycle, "walk_path": op_walk_path}
