"""Meshes for rivers that a lake or a dam cuts, for lakes behind dams, and for
the dams themselves. Plain arrays, no Blender calls."""

import math

import numpy as np

from . import editable_math as M
from . import river_math as R
from .building_parts import Kit

UP = np.array([0, 0, 1.0])
COURSE = 0.42  # height of a course of stone in metres
STONE = np.array([0.30, 0.285, 0.26])


def lake(w, look=0):
    """The surface of the water behind a dam. It reaches a little into its banks, and to the middle of the wall."""
    f, n = w["field"], w["field"].n
    wet = w["lake"].ravel()
    a = np.arange(n * n).reshape(n, n)[:-1, :-1].ravel()
    quads = np.stack([a, a + 1, a + n + 1, a + n], -1)
    quads = quads[wet[quads].any(1)]
    nodes, faces = np.unique(quads, return_inverse=True)
    xy = f.place(nodes)
    band = R._sides(None, *w["ends"], None, w["thick"], f.cell, *xy.T)  # nodes at the wall lie on its middle plane
    over = (xy - w["mid"]) @ w["way"]
    xy = xy - np.where(band & ~wet[nodes], over, 0)[:, None] * w["way"]
    at = [round(float(v), 4) for v in (*w["mid"], w["level"][0])]
    k = Kit()
    k.add(np.column_stack([xy - at[:2], np.zeros(len(xy))]), faces.reshape(-1, 4), slot=k.m("water"))
    out = k.done(True, at)
    out["depth"] = np.maximum(w["deep"].ravel()[nodes], 0).astype(np.float32)
    out["run"] = np.zeros(len(nodes), np.float32)
    if look:
        out["mats"], out["flow"] = ["water.1"], np.zeros((len(nodes), 3), np.float32)
    return out


def _across(w):
    """The dam seen from above: places along it with how high it is there. The spillway is a notch in the middle."""
    a, b = w["ends"]
    length = math.dist(a, b)
    mid = float(np.hypot(*(w["mid"] - a)))
    half, sill = w["notch"] / 2, w["level"][0] - 0.08
    t = [*np.linspace(0, mid - half, max(2, int((mid - half) / 0.9) + 1)), *np.linspace(mid - half, mid + half, max(2, int(2 * half / 0.9) + 1)), *np.linspace(mid + half, length, max(2, int((length - mid - half) / 0.9) + 1))]
    n1, n2 = max(2, int((mid - half) / 0.9) + 1), max(2, int(2 * half / 0.9) + 1)
    top = np.full(len(t), w["crest"])
    top[n1:n1 + n2] = sill
    return np.array(t), top, (b - a) / length


def footing(spec, w):
    """How deep the dam goes at each place along it: well under the lowest ground beside it."""
    t, _top, e = _across(w)
    p = w["ends"][0] + e * t[:, None]
    low = np.full(len(t), np.inf)
    for off in np.linspace(-w["thick"] / 2, R.toe(w), 7):
        q = p + w["way"] * off
        low = np.minimum(low, M.land(spec, q[:, 0], q[:, 1])["z"])
    return np.round(low - 0.6, 3)


def wall(w, foot, seed):
    """A stone dam: upright on the side of the water, sloping on the other, with a coping and a notch where the water runs over."""
    t, top, e = _across(w)
    k = Kit()
    key = M.stream_key(seed, "dam", w["id"])
    s = k.m("masonry")
    e3, way = np.append(e, 0), np.append(w["way"], 0)
    base = np.append(w["ends"][0] - w["mid"], 0)
    high = w["crest"]
    rows = max(1, math.ceil((high - foot.min()) / COURSE))
    level = high - COURSE * np.arange(rows + 1)  # one row of stones after another, from the top
    z = np.clip(level[None], foot[:, None], np.maximum(top, foot)[:, None])  # place along, row
    slant = w["thick"] / 2 + 0.45 * (high - z)

    def points(off):
        return base + e3 * t[:, None, None] + way * off[..., None] + UP * (z - high)[..., None]
    m = rows + 1
    i, j = (v.ravel() for v in np.meshgrid(np.arange(len(t) - 1), np.arange(rows), indexing="ij"))
    quad = np.stack([i * m + j, i * m + j + 1, (i + 1) * m + j + 1, (i + 1) * m + j], -1)
    there = (t[i + 1] - t[i] > 1e-6) & ((z[i, j] - z[i, j + 1] > 1e-6) | (z[i + 1, j] - z[i + 1, j + 1] > 1e-6))
    shade = STONE * (0.86 + 0.28 * M.rand(key, i, j))[:, None]
    for off, turn in ((np.full(z.shape, -w["thick"] / 2), 1), (slant, -1)):
        k.add(points(off).reshape(-1, 3), quad[there][:, ::turn], slot=s, tint=shade[there])
    front, back = points(np.full(z.shape, -w["thick"] / 2)), points(slant)
    for row, turn in ((0, 1), (-1, -1)):  # top and bottom
        co = np.concatenate([front[:, row], back[:, row]])
        n = len(t)
        q = np.arange(n - 1)
        ok = t[1:] - t[:-1] > 1e-6
        k.add(co, np.stack([q, q + 1, q + 1 + n, q + n], -1)[ok][:, ::turn], slot=s, tint=STONE)
    for n, turn in ((0, 1), (len(t) - 1, -1), *((int(i), 1 if top[i + 1] < top[i] else -1) for i in np.flatnonzero(np.diff(t) < 1e-6))):  # the two ends and the sides of the notch
        if 0 < n < len(t) - 1:
            n, turn = (n, -1) if top[n + 1] < top[n] else (n + 1, 1)
        co = np.concatenate([front[n], back[n]])
        q = np.arange(rows)
        k.add(co, np.stack([q, q + 1, q + 1 + m, q + m], -1)[:, ::turn], slot=s, tint=STONE)
    lip = 0.14
    for a, b in ((0.0, float(np.hypot(*(w["mid"] - w["ends"][0]))) - w["notch"] / 2), (float(np.hypot(*(w["mid"] - w["ends"][0]))) + w["notch"] / 2, float(t[-1]))):
        n = max(1, round((b - a) / 1.3))
        for j in range(n):  # coping stones
            c = base + e3 * (a + (b - a) * (j + 0.5) / n) + UP * (lip / 2 + 0.004 * float(M.rand(key + 1, j, int(a * 10))))
            k.box(c, e3 * ((b - a) / n / 2 - 0.006), way * (w["thick"] / 2 + 0.1), UP * lip / 2, slot=s, tint=STONE * (0.95 + 0.3 * float(M.rand(key + 2, j, int(a * 10)))))
    out = k.done(False, [round(float(v), 4) for v in (*w["mid"], high)])
    turn = math.atan2(e[1], e[0])  # the stones lie along the wall, so it is made along x and then turned
    c, d = math.cos(turn), math.sin(turn)
    out["co"] = (out["co"].astype(float) @ np.array([[c, -d, 0], [d, c, 0], [0, 0, 1]])).astype(np.float32)
    out["yaw"] = turn
    return out


def spill(w, look=0):
    """The water that runs over the notch and down the sloping side into the river below."""
    drop = w["level"][0] - 0.03
    side = np.array([-w["way"][1], w["way"][0]])
    prof = [(-w["thick"] / 2 - 0.4, drop + 0.02), (-w["thick"] / 2, drop), (w["thick"] / 2 + 0.45 * (w["crest"] - drop), drop - 0.02)]
    for z in np.linspace(drop - 0.02, w["foot"], max(3, int((drop - w["foot"]) / 0.3)))[1:]:
        prof.append((w["thick"] / 2 + 0.45 * (w["crest"] - z) + 0.05, z))
    prof.append((R.toe(w) + 0.8, w["foot"] + 0.005))
    prof = np.array(prof)
    over = np.linspace(-1, 1, 7) * (w["notch"] / 2 - 0.02)
    co = np.concatenate([w["way"] * prof[:, None, :1] + side * over[None, :, None], np.repeat((prof[:, 1] - w["crest"])[:, None, None], 7, 1)], -1).reshape(-1, 3)
    i, j = (v.ravel() for v in np.meshgrid(np.arange(len(prof) - 1), np.arange(6), indexing="ij"))
    k = Kit()
    k.add(co, np.stack([(i + 1) * 7 + j, i * 7 + j, i * 7 + j + 1, (i + 1) * 7 + j + 1], -1)[:, ::-1], slot=k.m("water"))
    out = k.done(True, [round(float(v), 4) for v in (*w["mid"], w["crest"])])
    run = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(prof, axis=0).T))])
    out["depth"], out["run"] = np.full(len(co), 0.12, np.float32), np.repeat(run, 7).astype(np.float32)
    if look:
        pace = 2.0 * np.append(w["way"], 0)
        out["mats"], out["flow"] = ["water.1"], np.tile(pace, (len(co), 1)).astype(np.float32)
    return out
