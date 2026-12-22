"""Reads a character's movement out of Blender the way a gait lab reads a person:
joint angles, center of mass, and the ground force that movement needs.

Used by tests/human_motion.py. Shares no code with the add-on: everything comes
from evaluated bones, frame by frame."""
import math

import bpy
import numpy as np

G = 9.81
# de Leva 1996: share of body mass, and where the center lies between two joints
MASS = {"head": (0.0694, "head", None, 0.5), "chest": (0.1596, "chest", "neck", 0.5), "belly": (0.1633, "spine", "chest", 0.5), "pelvis": (0.1117, "hips", None, 0.0)}
for _s in "LR":
    MASS.update({f"upper_arm.{_s}": (0.0271, f"upper_arm.{_s}", f"lower_arm.{_s}", 0.5772), f"lower_arm.{_s}": (0.0162, f"lower_arm.{_s}", f"hand.{_s}", 0.4574),
                 f"hand.{_s}": (0.0061, f"hand.{_s}", None, 0.5), f"upper_leg.{_s}": (0.1416, f"upper_leg.{_s}", f"lower_leg.{_s}", 0.4095),
                 f"lower_leg.{_s}": (0.0433, f"lower_leg.{_s}", f"foot.{_s}", 0.4459), f"foot.{_s}": (0.0137, f"foot.{_s}", f"toe.{_s}", 0.5)})


def record(rig, frames):
    """Joint positions and rotations away from rest, in the rig's own space plus its travel."""
    sc, names = bpy.context.scene, [b.name for b in rig.data.bones]
    rest = np.array([np.array(rig.data.bones[n].matrix_local.to_3x3()) for n in names])
    P, T, R = [], [], []
    for f in frames:
        sc.frame_set(int(math.floor(f)), subframe=f - math.floor(f))
        ev = rig.evaluated_get(bpy.context.evaluated_depsgraph_get())
        mw = np.array(ev.matrix_world)
        m = np.array([np.array(ev.pose.bones[n].matrix) for n in names])
        P.append((mw[:3, :3] @ m[:, :3, 3].T).T + mw[:3, 3])
        T.append([(ev.matrix_world @ ev.pose.bones[n].tail)[:] for n in names])
        R.append(m[:, :3, :3] @ rest.transpose(0, 2, 1))
    at = {n: i for i, n in enumerate(names)}
    P, T, R = np.array(P), np.array(T), np.array(R)
    return {n: P[:, i] for n, i in at.items()}, {n: T[:, i] for n, i in at.items()}, {n: R[:, i] for n, i in at.items()}


def center(P, T):
    total, x = 0.0, 0.0
    for m, a, b, k in MASS.values():
        end = P[b] if b else T[a]
        x, total = x + m * (P[a] + k * (end - P[a])), total + m
    return x / total


def pitch(v):
    """How far a vector that hangs down swings forward (the rig faces -Y), in degrees."""
    return np.degrees(np.arctan2(-v[..., 1], -v[..., 2]))


def yaw(R):
    return np.degrees(np.arctan2(R[..., 1, 0], R[..., 0, 0]))


def roll(R):
    """Left side up is positive."""
    return np.degrees(np.arctan2(R[..., 2, 0], np.hypot(R[..., 0, 0], R[..., 1, 0])))


def tip(R):
    """Forward lean."""
    return np.degrees(np.arctan2(R[..., 2, 1], np.hypot(R[..., 0, 1], R[..., 1, 1])))


def wrap2(x, dt, loop=True):
    if loop:
        return (np.roll(x, -1, 0) - 2 * x + np.roll(x, 1, 0)) / dt ** 2
    y = np.concatenate([2 * x[:1] - x[1:2], x, 2 * x[-1:] - x[-2:-1]])
    return (y[2:] - 2 * y[1:-1] + y[:-2]) / dt ** 2


def angles(P, T, R, side):
    see = lambda v: np.einsum("fij,fj->fi", un, v)  # everything seen from the pelvis
    a = np.radians(yaw(R["hips"]))  # the way the pelvis faces, so that a turning walker is measured from the side too
    c, z, o = np.cos(a), np.sin(a), 0 * a
    level = np.stack([np.stack([c, z, o], -1), np.stack([-z, c, o], -1), np.stack([o, o, o + 1], -1)], 1)
    P, R = {n: np.einsum("fij,fj->fi", level, v) for n, v in P.items()}, {n: level @ v for n, v in R.items()}
    un = np.swapaxes(R["hips"], -1, -2)
    thigh, shin = P[f"lower_leg.{side}"] - P[f"upper_leg.{side}"], P[f"foot.{side}"] - P[f"lower_leg.{side}"]
    foot = np.degrees(np.arctan2(R[f"foot.{side}"][..., 2, 1], R[f"foot.{side}"][..., 1, 1]))
    ua, la = P[f"lower_arm.{side}"] - P[f"upper_arm.{side}"], P[f"hand.{side}"] - P[f"lower_arm.{side}"]
    cos = lambda a, b: np.degrees(np.arccos(np.clip((a * b).sum(-1) / np.linalg.norm(a, axis=-1) / np.linalg.norm(b, axis=-1), -1, 1)))
    trunk = np.einsum("fji,fj->fi", R["chest"], ua)
    return {"hip": pitch(see(thigh)), "knee": pitch(thigh) - pitch(shin), "ankle": -foot - pitch(shin),
            "shoulder": pitch(trunk), "elbow": cos(ua, la)}


def report(rig, N, speed, fps, start=1):
    """One loop of N frames. The rig may walk on the spot: speed puts the travel back."""
    P, T, R = record(rig, range(start, start + N))
    dt = 1 / fps
    com = center(P, T)
    acc = wrap2(com, dt)
    out = {f"{k}.{s}": v for s in "LR" for k, v in angles(P, T, R, s).items()}
    out.update(com=com, force=acc / G + (0, 0, 1), P=P, R=R, T=T)
    out["pressure"] = com[:, :2] - acc[:, :2] * (com[:, 2:] / (acc[:, 2:] + G))
    return out
