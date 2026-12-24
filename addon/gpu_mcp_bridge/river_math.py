"""How water shapes the ground of an editable world: valleys cut by erosion,
rivers that start at a spring and find their own way down, and dams with the
lakes behind them. Plain functions of the description; nothing here touches
Blender.

Everything is worked out on one grid of the world's square that does not depend
on how fine the mesh is. Each step only looks at what drains through a place, or
at what lies within a fixed reach, so a change in one valley gives back the same
numbers, to the last bit, in the next one."""

import json
import math

import numpy as np

from . import editable_math as M
from . import fall_math
from .flow_math import D8, _flood, _outlets, _receivers, _accumulate

GRID = 257
FALL = 1e-3  # least fall of filled ground, in heights per metre
FREE = 0.12  # share of a dam's height between its spillway and its crest
KEEP = 24  # answers remembered
_KEPT = {}


def _once(name, parts, make):
    key = name + M.digest(*parts)
    if key in _KEPT:
        _KEPT[key] = _KEPT.pop(key)
    else:
        _KEPT[key] = make()
        while len(_KEPT) > KEEP:
            _KEPT.pop(next(iter(_KEPT)))
    return _KEPT[key]


def _shape_of(spec):
    return [spec[k] for k in ("seed", "ground", "hills", "size", "center")]


def erosion(spec):
    return float(spec["ground"].get("erosion", 0) or 0) if spec["size"] else 0.0


# ---------------------------------------------------------------- valleys

def spread(b, a, reach):
    """The lowest of b(c) + a * steps(c)^2 over every cell c within reach: a valley with its floor at b."""
    for ax in (0, 1):
        out = b.copy()
        for k in range(1, min(reach, b.shape[ax] - 1) + 1):
            up, down = [slice(None)] * 2, [slice(None)] * 2
            up[ax], down[ax] = slice(k, None), slice(None, -k)
            up, down = tuple(up), tuple(down)
            np.minimum(out[up], b[down] + a * k * k, out=out[up])
            np.minimum(out[down], b[up] + a * k * k, out=out[down])
        b = out
    return b


def _blur(q, r):
    """Three passes of a plain mean. Summed step by step, so nothing beyond its reach leaves a trace in the last bits."""
    for _ in range(3):
        for ax in (0, 1):
            p = np.pad(q, [(r, r) if i == ax else (0, 0) for i in (0, 1)], mode="reflect", reflect_type="odd")
            n = q.shape[ax]
            q = sum(p[tuple(slice(k, k + n) if i == ax else slice(None) for i in (0, 1))] for k in range(2 * r + 1)) / (2 * r + 1)
    return q


def drain(z, fall, seeds=None, fixed=None):
    """Hollows filled so that every place has a way down, each step at least fall lower. fixed cells are not raised."""
    order, _fill, parent = _flood(z, _outlets(z, None) if seeds is None else seeds)
    v, up = z.ravel().tolist(), parent.tolist()
    still = None if fixed is None else fixed.ravel().tolist()
    for i in order.tolist():
        q = up[i]
        if q >= 0 and v[i] < v[q] + fall and not (still and still[i]):
            v[i] = v[q] + fall
    return np.array(v).reshape(z.shape)


def _eroded(z, cell, amount, relief, wide):
    """The same land after streams have cut their valleys. Every place drains to the edge of the square."""
    out = _outlets(z, None)
    order, fill, parent = _flood(z, out)
    rcv, _ = _receivers(fill, parent)
    rcv[out] = -1
    area = _accumulate(rcv) * cell * cell
    least, much, tall = (wide * (0.4 - 0.2 * amount)) ** 2, (1.5 * wide) ** 2, max(relief, 0.05 * wide)
    # Floors never climb on the way down: a stream cuts through what holds a hollow back, and silts up part of the hollow.
    floor, down = (z + 0.6 * (fill - z)).ravel().tolist(), rcv.tolist()
    for i in order[::-1].tolist():
        r = down[i]
        if r >= 0 and floor[i] < floor[r]:
            floor[r] = floor[i]
    big = np.clip((area - least) / much, 0, 2.5)
    floor = np.array(floor) - amount * 0.35 * tall * big ** 0.4
    valley = np.full(z.shape, np.inf)
    sizes = (0, 0.05, 0.15, 0.4, 1, 2.5)
    for lo, hi in zip(sizes[:-1], sizes[1:]):
        k = (area >= least) & (area / much >= lo) & ((area / much < hi) | (hi == sizes[-1]))
        if k.any():
            half = wide * (0.10 + 0.18 * ((lo + hi) / 2) ** 0.4)
            valley = np.minimum(valley, spread(np.where(k, floor, np.inf).reshape(z.shape), 0.5 * tall / half ** 2 * cell * cell, int(3 * half / cell)))
    soft = 0.25 * tall * amount
    over = np.where(np.isfinite(valley), valley - z, 1e9)
    h = np.clip(0.5 + 0.5 * over / soft, 0, 1)
    new = np.where(over >= soft, z, z + np.where(over < soft, over, 0) * (1 - h) - soft * h * (1 - h) * 0.5)
    r = max(1, round(wide * 0.03 / cell))
    cut = _blur(new - z, r)
    rough = z - _blur(z, r)
    return drain(z + cut - 0.5 * rough * np.clip(-cut / (0.6 * tall), 0, 1), FALL * cell)


class Field:
    """The land before pads, paths and water, on the grid, with where each cell drains to."""

    def __init__(self, spec):
        self.size, n = spec["size"], GRID
        self.n, self.cell = n, spec["size"] / (n - 1)
        self.x0, self.y0 = (c - spec["size"] / 2 for c in spec["center"])
        t = np.arange(n) * self.cell
        self.x, self.y = np.meshgrid(t + self.x0, t + self.y0)
        raw = M.in_parts(lambda a, b: {"z": M._raw(spec, a, b)}, self.x.ravel(), self.y.ravel())["z"].reshape(n, n)
        e = erosion(spec)
        self.z = _eroded(raw, self.cell, e, spec["ground"]["relief"], spec["ground"]["feature_size"]) if e else raw
        self.cut = self.z - raw if e else None
        out = _outlets(self.z, None)
        self.order, self.fill, parent = _flood(self.z, out)
        self.down, _ = _receivers(self.fill, parent)
        self.down[out] = -1
        self.area = _accumulate(self.down) * self.cell ** 2

    def of(self, grid, x, y):
        """A grid read at any place, straight between its points."""
        u = np.clip((np.asarray(x, float) - self.x0) / self.cell, 0, self.n - 1)
        v = np.clip((np.asarray(y, float) - self.y0) / self.cell, 0, self.n - 1)
        i, j = np.minimum(u.astype(int), self.n - 2), np.minimum(v.astype(int), self.n - 2)
        fu, fv = u - i, v - j
        return (grid[j, i] * (1 - fu) + grid[j, i + 1] * fu) * (1 - fv) + (grid[j + 1, i] * (1 - fu) + grid[j + 1, i + 1] * fu) * fv

    def smooth_of(self, grid, x, y):
        """A grid read at any place without creases."""
        u = np.clip((np.asarray(x, float) - self.x0) / self.cell, 0, self.n - 1)
        v = np.clip((np.asarray(y, float) - self.y0) / self.cell, 0, self.n - 1)
        i, j = np.minimum(u.astype(int), self.n - 2), np.minimum(v.astype(int), self.n - 2)

        def share(f):
            return (-0.5 * f + f * f - 0.5 * f ** 3, 1 - 2.5 * f * f + 1.5 * f ** 3, 0.5 * f + 2 * f * f - 1.5 * f ** 3, -0.5 * f * f + 0.5 * f ** 3)
        p = np.pad(grid, 1, mode="reflect", reflect_type="odd")
        a, b = share(u - i), share(v - j)
        return sum(b[r] * sum(a[c] * p[j + r, i + c] for c in range(4)) for r in range(4))

    def cell_at(self, x, y):
        i = int(np.clip(round((x - self.x0) / self.cell), 0, self.n - 1))
        j = int(np.clip(round((y - self.y0) / self.cell), 0, self.n - 1))
        return j * self.n + i

    def place(self, k):
        k = np.asarray(k)
        return np.stack([self.x0 + (k % self.n) * self.cell, self.y0 + (k // self.n) * self.cell], -1)

    def way(self, k):
        """The cells a drop runs through from cell k to the edge of the square."""
        out = [int(k)]
        while self.down[out[-1]] >= 0:
            out.append(int(self.down[out[-1]]))
        return out

    def above(self, k):
        """Every cell whose water runs through cell k, or through any of several."""
        n = self.n * self.n
        got = np.zeros(n + 1, bool)
        got[k] = True
        to = np.append(np.where(self.down < 0, n, self.down), n)
        to[k] = n
        while (to[:n] != n).any():
            got |= got[to]
            to = to[to]
        got[n] = False
        return got[:n].reshape(self.n, self.n)


def field(spec):
    return _once("field", _shape_of(spec), lambda: Field(spec))


def cut(spec, x, y):
    """How far erosion lowered or silted up the ground at any place."""
    f = field(spec)
    return M.in_parts(lambda a, b: {"d": f.smooth_of(f.cut, a, b)}, np.ravel(x), np.ravel(y))["d"].reshape(np.shape(x))


# ---------------------------------------------------------------- rivers

def rivers(spec, have):
    """The rivers that rise at the springs. have: ponds and drawn streams, which a river may end in."""
    f, out = field(spec), []
    owner = {}
    ponds = [w for w in have if w["kind"] == "pond"]
    drawn = [w for w in have if w["kind"] == "stream"]
    for r in spec["springs"]:
        cells = f.way(f.cell_at(*r["at"]))
        ends, into = "edge", None
        for n, k in enumerate(cells):
            x, y = f.place(k)
            pond = next((w for w in ponds if M.in_pond(w, [(x, y)])[0] < w["radius"] * 0.6), None)
            if pond is not None and n:
                ends, into, cells = "pond", pond, cells[:n + 1]
                break
            if k in owner:
                ends, into, cells = "river", owner[k], cells[:n + 1]
                break
            near = next((w for w in drawn if n and np.hypot(*(w["line"] - (x, y)).T).min() < max(w["half"] * 0.5, f.cell)), None)
            if near is not None:
                ends, into, cells = "river", near, cells[:n + 1]
                break
        if len(cells) < 4:
            out.append({"id": r["id"], "kind": "none", "why": "it would be shorter than a few steps: it starts at the edge, in water or on another river"})
            continue
        p = f.place(cells).astype(float)
        p[0] = np.clip(r["at"], (f.x0, f.y0), (f.x0 + f.size, f.y0 + f.size))
        if ends == "river":
            p[-1] = into["line"][np.hypot(*(into["line"] - p[-1]).T).argmin()]
        # The steps of the grid are rounded into bends about as wide as the river; both ends stay.
        p = _no_loops(p, max(1.5 * f.cell, r["width"]))
        k = max(2, round(1.2 * r["width"] / f.cell))
        for _ in range(2):
            q = np.vstack([2 * p[0] - p[k:0:-1], p, 2 * p[-1] - p[-2:-k - 2:-1]]) if len(p) > k + 1 else None
            if q is None:
                k = max(1, (len(p) - 2) // 2)
                q = np.vstack([2 * p[0] - p[k:0:-1], p, 2 * p[-1] - p[-2:-k - 2:-1]])
            p = np.stack([np.convolve(q[:, c], np.ones(2 * k + 1) / (2 * k + 1), "valid") for c in (0, 1)], -1)
        keep = list(range(0, len(p) - 1, max(1, k)))
        if len(p) - 1 - keep[-1] < k / 2 and len(keep) > 1:
            keep.pop()
        line, s = M.curve(p[[*keep, len(p) - 1]], max(0.2, r["width"] * 0.2))
        z = M._bare(spec, line[:, 0], line[:, 1])
        w = max(1, int(max(6, r["width"]) / max(s[1] - s[0], 1e-6)))
        z = np.convolve(np.pad(z, w, mode="edge"), np.ones(2 * w + 1) / (2 * w + 1), mode="valid")
        level = np.minimum.accumulate(z) - 0.35 * r["depth"] - np.linspace(0, 0.02, len(s))
        if into is not None:
            there = float(into["level"][0]) if ends == "pond" else float(into["level"][np.hypot(*(into["line"] - line[-1]).T).argmin()])
            level = np.maximum(np.minimum(level, there + (s[-1] - s) * 0.12), there)
        # Wider as more land drains into it: the width asked for is the width at the mouth.
        much = np.interp(np.linspace(0, 1, len(s)), np.linspace(0, 1, len(cells)), f.area[cells])
        much = np.maximum.accumulate(much)
        halves = r["width"] / 2 * (0.4 + 0.6 * np.sqrt(much / much[-1])) * (0.35 + 0.65 * M.smooth(0, 2 * r["width"], s))
        halves = np.maximum(halves, spec["size"] / (spec["resolution"] - 1))  # a narrower bed would fall between the points of the ground
        w = {"id": r["id"], "kind": "stream", "line": line, "s": s, "level": level, "half": max(r["width"] / 2, float(halves.max())), "halves": halves, "depth": r["depth"], "bank": r["bank"], "ragged": r["ragged"],
             "key": M.stream_key(spec["seed"], "edge", r["id"]), "spring": True, "ends": ends, "into": into["id"] if into else None, "cells": cells, "drains": float(f.area[cells[-1]]), "fan": r["fan"] if ends == "pond" else 0.0}
        if w["fan"]:
            w["mouth"] = _mouth(w, into)
        for k in cells[:-1] if ends == "river" else cells:
            owner.setdefault(k, w)
        out.append(w)
    return out


def _no_loops(p, near):
    """A line without the places where it wanders off and comes back beside itself, as it does over the flat floor of a hollow."""
    keep, i = [0], 0
    while i < len(p) - 1:
        d = np.hypot(*(p[i + 1:i + 160] - p[i]).T)
        back = np.flatnonzero((d <= near) & (np.arange(len(d)) >= 3 * max(near, 1e-9) / max(d[0], 1e-9)))
        i += 1 + (int(back[-1]) if len(back) else 0)
        keep.append(i)
    return p[keep]


def _mouth(w, pond):
    """Where a river's line comes to the edge of a pond, and which way it is going there."""
    d, _ = M.shore_of(pond, w["line"][:, 0], w["line"][:, 1], 1e4)
    i = int(np.argmax(d < 0)) if (d < 0).any() else len(d) - 1
    way = w["line"][min(i + 2, len(d) - 1)] - w["line"][max(i - 2, 0)]
    return w["line"][i], way / max(np.hypot(*way), 1e-9)


def fan(w, x, y):
    """The silt a river drops where it enters still water: how high the bed is built up, as a share of the depth there."""
    at, way = w["mouth"]
    dx, dy = x - at[0], y - at[1]
    ahead, aside = dx * way[0] + dy * way[1], -dx * way[1] + dy * way[0]
    reach = w["half"] * (2 + 5 * w["fan"])
    d = np.hypot(np.maximum(ahead, 0) + 3 * np.maximum(-ahead, 0), aside * 1.15)
    arms = 1 - 0.35 * np.clip(np.cos(np.arctan2(aside, np.maximum(ahead, 1e-6)) * 5), 0, 1) * np.clip(d / reach * 3, 0, 1)  # the water keeps a few ways open
    return w["fan"] ** 0.5 * (1 - M.smooth(0.15, 1, d / reach)) * arms


def start(spec, taken):
    """A good place for a river when nobody gave one: the head of the largest stream that has no river yet."""
    f = field(spec)
    used = np.zeros(f.n * f.n + 1, bool)
    for r in taken:
        used[f.way(f.cell_at(*r["at"]))] = True
    for w in M.waters({**spec, "springs": [], "dams": [], "falls": []}):  # a river ends where it comes to water
        used[:-1] |= M.shore_of(w, f.x.ravel(), f.y.ravel(), 1.0)[0] < f.cell
    root = np.flatnonzero(~used[:-1] & (used[f.down] | (f.down < 0)))
    up = np.argsort(f.down, kind="stable")
    there, longest = f.down[up], (0, 0)
    for k in root[np.argsort(-f.area[root], kind="stable")][:40].tolist():  # the largest valley that is long enough to look like a river
        least, steps = max(f.area[k] * 0.06, 12 * f.cell ** 2), 0
        while True:
            a, b = np.searchsorted(there, [k, k + 1])
            more = up[a:b]
            more = more[~used[more]]
            if not len(more) or f.area[more].max() < least:
                break
            k, steps = int(more[f.area[more].argmax()]), steps + 1
        longest = max(longest, (steps, k))
        if steps > 0.12 * f.n:
            break
    return [round(float(v), 2) for v in f.place(longest[1])]


# ---------------------------------------------------------------- dams and the lakes behind them

def _sides(z, a, b, top, thick, cell, x, y):
    """The cells a wall from a to b closes off."""
    e = b - a
    t = np.clip(((x - a[0]) * e[0] + (y - a[1]) * e[1]) / max(float(e @ e), 1e-9), 0, 1)
    return np.hypot(x - a[0] - t * e[0], y - a[1] - t * e[1]) <= max(thick / 2, 0.75 * cell)


def _reach(low, k):
    """All low cells joined to cell k."""
    n = low.shape[0]
    todo, seen = [k], np.zeros(low.size, bool)
    free = low.ravel()
    seen[k] = True
    while len(todo):
        c = np.asarray(todo)
        i, j = c % n, c // n
        out = []
        for dr, dc, _d in D8:
            ok = (i + dc >= 0) & (i + dc < n) & (j + dr >= 0) & (j + dr < n)
            q = c[ok] + dr * n + dc
            out.append(q[free[q] & ~seen[q]])
        todo = np.unique(np.concatenate(out))
        seen[todo] = True
    return seen.reshape(n, n)


def _wall(spec, f, z, d, w):
    """Where a dam stands: across its river at the place nearest to at, from bank to bank."""
    i = int(np.hypot(*(w["line"] - d["at"]).T).argmin())
    i = min(max(i, 2), len(w["line"]) - 3)
    k = max(2, int(2 * w["half"] / max(w["s"][1], 1e-6)))
    way = w["line"][min(i + k, len(w["line"]) - 1)] - w["line"][max(i - k, 0)]
    way = way / max(np.hypot(*way), 1e-9)
    mid, side = w["line"][i], np.array([-way[1], way[0]])
    crest = float(w["level"][i]) + d["height"]
    step = min(f.cell, 0.5)
    ends, fits = [], True
    for sign in (-1, 1):
        t = np.arange(0, f.size, step)
        q = mid + sign * side * t[:, None]
        inside = (q[:, 0] >= f.x0) & (q[:, 0] <= f.x0 + f.size) & (q[:, 1] >= f.y0) & (q[:, 1] <= f.y0 + f.size)
        high = np.flatnonzero((f.of(z, q[:, 0], q[:, 1]) > crest) & (t > w["half"]))
        if len(high) and inside[high[0]]:
            ends.append(mid + sign * side * (t[high[0]] + max(0.5, d["thick"] / 2)))
        else:
            ends.append(q[inside][-1])
            fits = False
    return i, mid, way, np.array(ends), crest, fits


def _cut_land(spec, flow):
    """The land with the beds of its rivers and ponds in it, on the grid: what a lake lies on."""
    f = field(spec)
    parts = [_shape_of(spec), *(spec[k] for k in ("resolution", "pads", "bridges", "ponds", "streams", "springs")), spec.get("falls")]
    plain = {**spec, "paths": []}
    return _once("cut", parts, lambda: M.in_parts(lambda a, b: {"z": M._land(plain, flow, a, b)["z"]}, f.x.ravel(), f.y.ravel())["z"].reshape(f.n, f.n))


def dams(spec, have):
    """Each dam with the lake it holds. have: every river and stream."""
    f, out = field(spec), []
    if not spec["dams"]:
        return out
    z = _cut_land(spec, have)
    flows = [w for w in have if w["kind"] == "stream"]
    for d in spec["dams"]:
        near = [(float(np.hypot(*(w["line"] - d["at"]).T).min()), n) for n, w in enumerate(flows)]
        if not near:
            out.append({"id": d["id"], "kind": "none", "why": "there is no river or stream for it to stand in"})
            continue
        off, n = min(near)
        w = flows[n]
        if off > max(4 * w["half"], 0.05 * f.size):
            out.append({"id": d["id"], "kind": "none", "why": f"the nearest river, {w['id']}, is {off:.1f} m away; put it at a place on the river"})
            continue
        out.append(_dam(spec, f, z, d, w))
    return out


def _dam(spec, f, z, d, w):
    i, mid, way, ends, crest, fits = _wall(spec, f, z, d, w)
    free = min(max(FREE * d["height"], 0.15), 2.0, 0.5 * d["height"])
    level = crest - free
    wall = _sides(z, *ends, crest, d["thick"], f.cell, f.x, f.y)
    # Which land drains through the wall, and which of it lies lower than the water would.
    path = w.get("cells") or f.way(f.cell_at(*w["line"][i]))
    foot = path[int(np.hypot(*(f.place(path) - mid).T).argmin())]
    own = f.above(np.append(np.flatnonzero(wall.ravel()), foot))
    back = (f.x - mid[0]) * way[0] + (f.y - mid[1]) * way[1]
    river = np.zeros_like(wall)
    for q in w["line"][:i]:
        c = f.cell_at(*q)
        river[c // f.n, c % f.n] = True
    low = (z < level) & ~wall
    seeds = np.flatnonzero((low & river).ravel())
    lake = np.zeros_like(wall)
    if len(seeds):
        gap = np.hypot(*(f.place(seeds) - mid).T)
        lake = _reach(low, int(seeds[gap.argmin()]))
    rim = np.zeros_like(lake)
    rim[[0, -1]] = rim[:, [0, -1]] = True
    ahead = lake & (back > d["thick"] / 2 + 1.5 * f.cell) & ~own
    why = None
    if not fits:
        why = "the ground beside it is lower than its top, so water would run around its end"
        q = ends[0] if f.of(z, *ends[0]) < f.of(z, *ends[1]) else ends[1]
    elif (lake & rim).any():
        why, q = "its lake would run off the edge of the ground", f.place(np.flatnonzero((lake & rim).ravel())[0])
    elif ahead.sum() > 3 or (lake & ~own).sum() > max(6, 0.03 * lake.sum()):
        why = "its lake would spill over a ridge into the next valley"
        far = np.flatnonzero((lake & ~own).ravel())
        q = f.place(far[f.fill.ravel()[far].argmax()])
    if why:
        lake &= own
    got = {"id": d["id"], "kind": "lake", "level": np.array([level, level]), "crest": crest, "mid": mid, "way": way, "ends": ends, "thick": d["thick"], "height": d["height"], "river": w["id"], "index": i,
           "fits": why is None, "why": why, "where": None if why is None else [float(v) for v in q], "foot": float(np.interp(w["s"][i] + d["thick"] / 2 + 0.45 * d["height"], w["s"], w["level"])), "bed": w["depth"], "lake": lake, "own": own, "notch": min(2 * w["half"], 0.35 * math.dist(*ends)), "field": f}
    got["deep"] = np.where(lake, level - z, 0)
    reach = int(min(60.0, f.size) / f.cell)
    inf = np.inf
    a = f.cell ** 2
    away = np.sqrt(spread(np.where(lake, 0, inf), a, reach)) - f.cell / 2
    within = np.sqrt(spread(np.where(lake, inf, 0), a, reach)) - f.cell / 2
    # A lake wets the ground of its own valley only, and never the foot of the wall that holds it.
    dry_side = wall | (~own & ~lake) | ((back > 0) & ~lake)
    got["sd"] = np.where(lake, -within, np.where(dry_side, inf, away))
    rim = spread(np.where(lake, 0, inf), 1.0, 1) < 3
    got["rim"] = lake | (rim & ~dry_side)
    return got


def tallest(spec, ident):
    """The greatest height at which a dam still holds its lake."""
    lo, hi = 0.0, next(d["height"] for d in spec["dams"] if d["id"] == ident)
    if next(w for w in M.waters(spec) if w["id"] == ident).get("fits"):
        return hi
    for _ in range(10):
        mid = (lo + hi) / 2
        trial = {**spec, "dams": [{**d, "height": mid} for d in spec["dams"] if d["id"] == ident]}
        got = next((w for w in M.waters(trial) if w["id"] == ident), None)
        lo, hi = (mid, hi) if got is not None and got["kind"] == "lake" and (got["fits"] or not got["lake"].any()) else (lo, mid)
    return math.floor(lo * 100) / 100


def dam_place(spec, height, thick, on=None):
    """Where a dam of this height holds the most water for its length. If it fits nowhere, the place that comes nearest to it."""
    f, there = field(spec), M.waters({**spec, "dams": []})
    flow, tries = [w for w in there if w["kind"] == "stream" and on in (None, w["id"])], []
    z = _cut_land(spec, there)
    for w in flow:
        for t in np.linspace(0.12, 0.9, 27):
            i = int(t * (len(w["s"]) - 1))
            d = {"id": "?", "at": w["line"][i], "height": height, "thick": thick}
            _i, _mid, _way, ends, _crest, fits = _wall(spec, f, z, d, w)
            tries.append((not fits, math.dist(*ends), w, d))
    best = None
    for share in (1, 0.7, 0.5, 0.35, 0.2, 0.1):
        for _no, _wide, w, d in sorted(tries, key=lambda t: t[:2])[:9]:
            got = _dam(spec, f, z, {**d, "height": height * share}, w)
            if got["fits"] and got["lake"].any() and not any(meets(got, q) for q in spec["ponds"]):
                worth = float(got["lake"].sum()) * f.cell ** 2 / math.dist(*got["ends"])
                if best is None or worth > best[0]:
                    best = worth, d["at"]
        if best:
            break
    at = best[1] if best else sorted(tries, key=lambda t: t[:2])[0][3]["at"] if tries else None
    return None if at is None else [round(float(v), 2) for v in at]


def meets(w, pond):
    """Whether a lake reaches a pond."""
    a = np.arange(24) * math.tau / 24
    x, y = (np.append(np.outer([1, 0.5], turn(a) * pond["radius"]).ravel(), 0) for turn in (np.cos, np.sin))
    if pond.get("length"):
        k, t = pond["length"] / 2 / pond["radius"], math.radians(pond.get("turn") or 0.0)
        x, y = x * k * math.cos(t) - y * math.sin(t), x * k * math.sin(t) + y * math.cos(t)
    x, y = x + pond["at"][0], y + pond["at"][1]
    return bool((lake_shore(w, x, y) < 0).any())


def seen(w, flow):
    """Which places along a river show its own surface: not those under a lake, inside a dam, or in the pond or river it ends in."""
    keep = np.ones(len(w["s"]), bool)
    x, y = w["line"].T
    for q in (q for q in flow if q["kind"] == "lake"):
        f = q["field"]
        c = np.clip(np.round((y - f.y0) / f.cell), 0, f.n - 1).astype(int) * f.n + np.clip(np.round((x - f.x0) / f.cell), 0, f.n - 1).astype(int)
        wet = q["rim"].ravel()[c] & (w["level"] < q["level"][0] - 1e-6)
        if q["river"] == w["id"]:
            i, ahead = q["index"], w["s"] - w["s"][q["index"]]
            wet = (w["level"] < q["level"][0] - 1e-6) & (ahead < 0)  # a river only falls, so this is one stretch up to the wall
            wet |= (ahead >= 0) & (ahead < toe(q))
        keep &= ~wet
    for q in (q for q in flow if q["kind"] == "pond" and q.get("on") == w["id"]):
        keep &= M.shore_of(q, x, y, 1e4)[0] > -0.3
    into = next((q for q in flow if q["id"] == w.get("into")), None)
    if into is not None:
        d, _ = M.shore_of(into, x, y, 1e4)
        late = np.flatnonzero(d > -min(0.5, 0.3 * into.get("half", 2.0)))
        keep[late[-1] + 1 if len(late) else 0:] = False
    return keep


def toe(q):
    """How far below the middle of a dam its sloping side reaches the river."""
    return q["thick"] / 2 + 0.45 * (q["crest"] - q["foot"])


def lake_shore(w, x, y):
    """Distance to a lake's edge as the grid knows it."""
    f = w["field"]
    sd = np.where(np.isfinite(w["sd"]), w["sd"], 1e6)
    d = f.of(sd, x, y)
    inside = (x >= f.x0) & (x <= f.x0 + f.size) & (y >= f.y0) & (y <= f.y0 + f.size)
    return np.where(inside & (d < 1e3), d, np.inf)


def lake_edge(w, x, y, z):
    """Distance to a lake's edge, and what is under it, for ground of height z."""
    f = w["field"]
    d = lake_shore(w, x, y)
    may = f.of(w["rim"].astype(float), x, y) > 0.3
    wet = may & (z < w["level"][0])
    near = np.clip(np.abs(np.where(np.isfinite(d), d, 1.0)), 1e-3, None)
    return np.where(wet, -near, np.where(np.isfinite(d), near, np.inf)), wet


def waters(spec, have):
    """Ponds and drawn streams with the rivers from springs and the lakes behind dams."""
    parts = [_shape_of(spec), *(spec[k] for k in ("resolution", "ponds", "streams", "springs", "dams", "pads", "bridges")), spec.get("falls")]

    def make():
        found = {"w": fall_math.cut(spec, have + _once("rivers", parts[:5], lambda: rivers(spec, have)))}
        found["w"] = found["w"] + dams(spec, found["w"])
        return found
    return list(_once("waters", parts, make)["w"])


def no_hollows(spec, got, x, y, most=0.25):
    """Heights with every small hollow filled. Water is level ground here: a river drains, a pond is where water ends."""
    z, wet = got["z"], np.isfinite(got["runs"])
    cell = spec["size"] / (z.shape[0] - 1)
    top = np.where(wet, got["runs"], z)  # lakes behind dams are left out, so that a dam never moves ground
    seeds = _outlets(top, None)
    still = np.zeros(z.size, bool)
    for w in (w for w in M.waters(spec) if w["kind"] == "pond"):
        d, _ = M.shore_of(w, x.ravel(), y.ravel(), 1.0)
        still |= d < 0
    seeds = np.union1d(seeds, np.flatnonzero(still & wet.ravel()))
    filled = drain(top, FALL * cell * 0.2, seeds, fixed=wet)
    up = filled - top
    return np.where(~wet & (up <= most), filled, z)
