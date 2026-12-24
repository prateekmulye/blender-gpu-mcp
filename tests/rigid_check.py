"""The object solver on made-up points, where the answer is known. Needs numpy only.

    python3 tests/rigid_check.py [box sign face]

Shapes: a box, a flat sign and a face-like bump, at three sizes in the frame,
with a tenth of a pixel of noise, points that come and go, and some that lie.
"""
# proof: in-blender
import importlib.util, math
from pathlib import Path

import numpy as np

spec = importlib.util.spec_from_file_location("rigid", Path(__file__).resolve().parent.parent / "addon/gpu_mcp_bridge/rigid.py")
rigid = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rigid)


def spin(deg):
    return rigid._exp(np.radians(np.array([deg], float)))[0]


def scene(kind, away, turn, seed, frames=40, points=50, liars=0, noise=0.1):
    """Points on a thing about 1 m across, moving and turning in front of a 35 mm lens at 1280 px."""
    rng = np.random.default_rng(seed)
    X = rng.uniform(-0.5, 0.5, (points, 3))
    if kind == "box":
        X[np.arange(points), rng.integers(0, 3, points)] = rng.choice([-0.5, 0.5], points)
    elif kind == "sign":
        X[:, 2] = 0
    else:
        X[:, 2] = 0.35 * np.exp(-4 * (X[:, :2] ** 2).sum(1))
    s = np.linspace(0, 1, frames)
    R = np.array([spin(np.array(turn) * k) @ spin((12, -20, 5)) for k in s])
    t = np.stack([-0.8 + 1.6 * s, 0.2 * np.sin(3 * s), -away + 0.15 * away * s], 1)
    f = 1280 * 35 / 36
    uv, _c, _d = rigid.look(R, t, X)
    obs = uv + rng.normal(0, noise / f, uv.shape)
    seen = np.ones((frames, points), bool)
    for p in range(points):  # a third arrive late, a third leave early
        if p % 3 == 1:
            seen[: rng.integers(0, frames // 2), p] = False
        elif p % 3 == 2:
            seen[rng.integers(frames // 2, frames):, p] = False
    for p in rng.choice(points, liars, False):  # points that slid onto something else
        obs[:, p] += np.linspace(0, 1, frames)[:, None] * rng.uniform(-1, 1, 2) * 25 / f
    return obs, seen, f, R, t


def judge(got, R, t):
    """Largest error in turning (degrees) and in place (share of the distance), with the first frame lined up."""
    fr = got["frames"]
    A = got["R"][0].T @ R[fr[0]]
    deg = [math.degrees(math.acos(max(-1, min(1, (np.trace((got["R"][i] @ A).T @ R[n]) - 1) / 2)))) for i, n in enumerate(fr)]
    # The solver measures from the middle of its points; carry the true middle along.
    k = -t[fr[0], 2]
    best = np.linalg.lstsq(np.concatenate([np.concatenate([got["R"][i] @ A, got["t"][i][:, None]], 1) for i in range(len(fr))]),
                           np.concatenate([t[n] for n in fr]), rcond=None)[0]
    off = [np.linalg.norm(got["R"][i] @ A @ best[:3] + got["t"][i] * best[3] - t[n]) / k for i, n in enumerate(fr)]
    return max(deg), 100 * max(off), len(fr)


if __name__ == "__main__":
    import sys
    for kind in [k for k in ("box", "sign", "face") if k in sys.argv] or ("box", "sign", "face"):
        for away in (3.0, 7.0):
            for seed, turn in enumerate(((0, 50, 10), (-25, 15, 0))):
                obs, seen, f, R, t = scene(kind, away, turn, seed, liars=6)
                got = rigid.solve(obs, seen, f)
                assert got, (kind, away, turn)
                deg, off, n = judge(got, R, t)
                print(f"{kind:5} {away:.0f} m away, turn {turn}: worst turning error {deg:.2f} deg, worst place error {off:.2f}% of the distance, {n} frames, dropped {len(got['dropped'])}")
                assert deg < 2 and off < 0.5 and n == 40, (kind, away, turn, deg, off, n)
    # Points on two things that move apart are not one thing: the smaller group is thrown out, not averaged in.
    obs, seen, f, R, t = scene("box", 3.0, (0, 50, 10), 0)
    other = scene("box", 3.0, (40, -30, 0), 5)[0]
    obs[:, :12] = other[:, :12]
    got = rigid.solve(obs, seen, f)
    deg, off, n = judge(got, R, t)
    print(f"a quarter of the points on another thing: worst turning error {deg:.2f} deg, dropped or unused {sorted(got['dropped'] + got['unused'])}")
    assert deg < 2 and not set(range(12)) & set(got["points"]), (deg, got["points"])
    print("rigid: all checks passed")
