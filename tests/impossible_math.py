"""Checks the geometry of the impossible toolset without Blender. Needs numpy.

    python3 tests/impossible_math.py
"""
# proof: in-blender
import math
import pathlib
import sys

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "addon" / "gpu_mcp_bridge"))
import impossible_math as im  # noqa: E402


def refused(fn, words):
    try:
        fn()
    except im.GeometryError as e:
        assert words in str(e), e
        return
    raise AssertionError(f"expected a refusal about {words!r}")


def screen(view, p):
    """Image coordinates, up to a fixed affine map."""
    p = np.asarray(p, float)
    f = view.forward if view.eye is None else -view.eye / np.linalg.norm(view.eye)
    r = np.cross(f, [0, 0, 1.0])
    r /= np.linalg.norm(r)
    up = np.cross(r, f)
    d = p if view.eye is None else p - view.eye
    w = 1.0 if view.eye is None else (d @ f)[..., None]
    return np.stack([d @ r, d @ up], axis=-1) / w


# Impossible loops close on screen, never in space, from many cameras.
views = [im.View(eye=(6 * math.cos(a), 6 * math.sin(a), h)) for a in np.radians([-70, -45, -20, 30, 100, 200]) for h in (3, 6)]
views += [im.View(forward=(-1, 1, -0.8)), im.View(forward=(-1, 0.6, -1.2))]
for view in views:
    r = view.ray((0, 0, 0))
    tri = [(i, math.copysign(1, r[i])) for i in range(3)]
    loops = [im.BeamLoop(tri, 2.0, 0.35, (0, 0, 0), view),
             im.BeamLoop([tri[0], tri[1], (0, -tri[0][1]), tri[2]], 2.0, 0.3, (0, 0, 0), view),
             im.StairLoop((2, 3, 2, 3), 3.0, 0.7, 0.12, 1.0, (0, 0, 0), view)]
    for lp in loops:
        assert lp.turn.miss < 1e-9, lp.turn.miss
        assert lp.turn.gap > 0.3, lp.turn.gap
        seams = lp.seams()
        assert seams, (lp.kind, r)
        v, f, axes, (near, far) = lp.mesh(seams[0])
        assert len(f) == len(axes) and max(max(x) for x in f) == len(v) - 1
        assert np.abs(screen(view, near) - screen(view, far)).max() < 1e-9
        edges = [(x[i], x[(i + 1) % 4]) for x in f for i in range(4)]
        assert len(set(edges)) == len(edges) and im.signed_volume(v, f) > 0, lp.kind  # faces agree and point outward
        a, sa = lp.path(0.0, seams[0])
        b, sb = lp.path(1 - 1e-9, seams[0])
        assert np.abs(screen(view, a) - screen(view, b)).max() < 1e-6 and np.linalg.norm(a - b) > 0.3
    assert np.allclose(np.linalg.norm(np.diff(np.vstack([loops[0].c, loops[0].turn(loops[0].c[0])]), axis=0), axis=1), loops[0].lengths)
v0 = im.View(eye=(5, -5, 4))
refused(lambda: im.BeamLoop(["+x", "+y", "+x"], 2, 0.3, (0, 0, 0), v0), "turn a corner")
refused(lambda: im.BeamLoop(["+x", "+y", "-x", "-y"], 2, 0.3, (0, 0, 0), v0), "three axes")
refused(lambda: im.BeamLoop(["+x", "+y", "+z"], 2, 0.3, (0, 0, 0), v0), "cannot look closed")
refused(lambda: im.StairLoop((2, 2, 2, 2), 3, 0.7, 0.1, 1, (0, 0, 0), im.View(eye=(9, 0, 0.5))), "look down")

# Ambiguous objects: one rim, two shapes.
e1, e2 = np.array([0, -8, 6.0]), np.array([0, 11, 6.0])
for a in im.SHAPES:
    for b in im.SHAPES:
        rim, pa, pb = im.ambiguous_rim(im._shape_poly(a), im._shape_poly(b), 1.0, e1, e2)
        assert im.view_error(rim, pa, e1) < 1e-9 and im.view_error(rim, pb, e2) < 1e-9, (a, b)
        assert (a == b) == (np.abs(rim[:, 2]).max() < 1e-9), (a, b)
rim, pa, pb = im.ambiguous_rim(im._shape_poly("circle"), im._shape_poly("diamond"), 1.0, (6, 0, 5), (0, 6, 5))
assert im.view_error(rim, pa, np.array([6, 0, 5.0])) < 1e-9
refused(lambda: im.ambiguous_rim([[0, 0], [2, 0], [1, 1], [3, 2], [0, 2]], im._shape_poly("circle"), 1, e1, e2), "exactly twice")
refused(lambda: im.ambiguous_rim(im._shape_poly("circle"), im._shape_poly("circle"), 1, e1, (0, 11, 3)), "same height")

# 4D polytopes: the textbook counts, all edges one length, and symmetric loops.
for kind, nv, ne in (("5-cell", 5, 10), ("tesseract", 16, 32), ("16-cell", 8, 24), ("24-cell", 24, 96),
                     ("600-cell", 120, 720), ("120-cell", 600, 1200)):
    v, e, _ = im.polytope(kind)
    assert (len(v), len(e)) == (nv, ne), (kind, len(v), len(e))
    ln = np.linalg.norm(v[e[:, 0]] - v[e[:, 1]], axis=1)
    assert np.ptp(ln) < 1e-7, (kind, np.ptp(ln))
    assert im.loop_error(v, v @ im.rotation4(2 * math.pi, 2 * math.pi).T) < 1e-9
v, _, _ = im.polytope("tesseract")
assert im.loop_error(v, v @ im.rotation4(math.pi / 2, 0).T) < 1e-9
assert im.loop_error(v, v @ im.rotation4(0.7, 0).T) > 0.1
fib, _ = im.hopf_fibers(3, 8, 64)
assert np.allclose(np.linalg.norm(fib, axis=2), 1)
p, s = im.project4(fib, 1.4)
assert np.isfinite(p).all() and np.linalg.norm(p, axis=-1).max() < 1.0001

# The sphere turns inside out: same round sphere at both ends, opposite sides, never a crease.
rows, cols = 40, 80
faces = im.sphere_faces(rows, cols)
start, _ = im.eversion_frame(0.0, rows, cols)
end, _ = im.eversion_frame(1.0, rows, cols)
rad = np.linalg.norm(start, axis=1)
assert np.ptp(rad) < 1e-3 * rad.mean(), np.ptp(rad)
assert np.allclose(start, -end, atol=1e-6)
va, vb = im.signed_volume(start, faces), im.signed_volume(end, faces)
assert va * vb < 0 and abs(va + vb) < 1e-6 * abs(va)
worst, jump, prev = 9.0, 0.0, None
for u in np.linspace(0, 1, 401):
    x, area = im.eversion_frame(u, rows, cols)
    assert np.isfinite(x).all(), u
    worst = min(worst, area.min())
    if prev is not None:
        jump = max(jump, np.linalg.norm(x - prev, axis=1).max())
    prev = x
print(f"eversion: least stretch {worst:.4f}, largest move between 400 steps {jump:.3f}, radius {rad.mean():.3f}")
assert worst > 1e-3 and jump < 0.3

# The catenoid bends to a helicoid without stretching.
uu, vv = np.meshgrid(np.linspace(0, 2 * math.pi, 60), np.linspace(-1, 1, 20), indexing="ij")
d = 1e-5
for a in np.linspace(0, math.pi / 2, 7):
    xu = (im.helicatenoid(uu + d, vv, a) - im.helicatenoid(uu - d, vv, a)) / (2 * d)
    xv = (im.helicatenoid(uu, vv + d, a) - im.helicatenoid(uu, vv - d, a)) / (2 * d)
    g = np.stack([(xu * xu).sum(-1), (xu * xv).sum(-1), (xv * xv).sum(-1)])
    assert np.abs(g - np.stack([np.cosh(vv) ** 2, 0 * vv, np.cosh(vv) ** 2])).max() < 1e-6
# A cut through a tesseract along its long diagonal is, halfway, a regular octahedron.
v, e, edge = im.polytope("tesseract")
d = v / np.linalg.norm(v, axis=1)[:, None]
turn = np.linalg.qr(np.c_[d[0], np.eye(4)[:, :3]])[0][:, ::-1]
mid = np.unique(np.round(im.slice4(v @ turn, e, 1e-9), 6), axis=0)
assert len({tuple(np.round(p, 3)) for p in mid}) == 6 and np.ptp(np.linalg.norm(mid, axis=1)) < 1e-4, mid
assert abs(im.hypervolume("16-cell", math.sqrt(2)) - 2 / 3) < 1e-12
print("impossible geometry OK")
