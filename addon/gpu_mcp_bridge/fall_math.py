"""Waterfalls: a step in a stream or river, the pool under it, the way the water falls, and where it turns white.

The water keeps its height as far as the lip, drops, and runs level below until the valley has come down to it, so a fall
only ever takes ground away. Pure maths."""
import math

import numpy as np

from . import editable_math as M

LEAP = 1.5  # metres a second over the lip
G = 9.81


def _spot(w, at):
    """The nearest place on a river's line: how far off, and metres along it."""
    a, b = w["line"][:-1], w["line"][1:]
    e = b - a
    t = np.clip(((np.asarray(at, float) - a) * e).sum(1) / np.maximum((e * e).sum(1), 1e-12), 0, 1)
    off = np.hypot(*(a + e * t[:, None] - at).T)
    k = int(off.argmin())
    return float(off[k]), float(w["s"][k] + t[k] * (w["s"][k + 1] - w["s"][k]))


def _floor(w, flow):
    """For every place along a river, the lowest its water may be: it still has to run into the next pond, or reach its end."""
    low = np.full(len(w["s"]), float(w["level"][-1]))
    for q in (q for q in flow if q["kind"] == "pond" and q.get("on") == w["id"]):
        wet = np.flatnonzero(M.in_pond(q, w["line"]) < q["radius"])
        low[:wet[-1] + 1] = np.maximum(low[:wet[-1] + 1], q["level"][0])
    return low


def _step(spec, w, f, flow):
    """One fall cut into a river. Gives the river, longer by the two points of the step, and the fall."""
    off, s0 = _spot(w, f["at"])
    s, span = w["s"], float(w["s"][-1])
    s0 = float(np.clip(s0, min(2 * w["half"], span / 3), span - min(2 * w["half"], span / 3)))
    lip = float(np.interp(s0, s, w["level"]))
    most = lip - float(np.interp(s0, s, _floor(w, flow))) - 0.03
    high = min(f["height"], most)
    if high < 0.1:
        return w, {"id": f["id"], "river": w["id"], "most": max(most, 0.0), "height": 0.0, "off": off}
    here = np.sort(np.append(s[(np.abs(s - s0) > 0.1) | (s == s[0]) | (s == s[-1])], [s0, s0 + 0.02]))  # not two rows on top of each other
    line = np.stack([np.interp(here, s, w["line"][:, c]) for c in (0, 1)], -1)
    level = np.interp(here, s, w["level"])
    low = lip - high
    past = here > s0 + 1e-9
    level[past] = np.minimum(level[past], low)
    k = int(np.searchsorted(here, s0))
    ahead = line[min(np.searchsorted(here, s0 + w["half"]), len(here) - 1)] - line[max(np.searchsorted(here, s0 - w["half"]) - 1, 0)]
    way = ahead / max(np.hypot(*ahead), 1e-9)
    halves = np.interp(here, s, w["halves"]) if w.get("halves") is not None else np.full(len(here), float(w["half"]))
    half = float(halves[k] * (1 + w["ragged"] * M.noise(np.array([s0 / max(w["half"] * 4, 1)]), np.array([0.5]), w["key"])[0]))
    reach = LEAP * math.sqrt(2 * high / G)
    pool = half * 1.1 + 0.25 * high
    on = here - s0
    halves = halves * (1 + 0.3 * past * M.smooth(0, 0.5 * pool, on) * (1 - M.smooth(pool + reach, 3 * pool + reach, on)))
    meets = np.flatnonzero(past & (level < low - 1e-6))
    fall = {"id": f["id"], "river": w["id"], "most": most, "height": high, "off": off, "s": s0, "at": line[k], "way": way, "lip": lip, "low": low, "half": half,
            "land": line[k] + way * reach, "pool": pool, "deep": min(0.35 * high, 1.5 * w["depth"] + 0.3), "gorge": float(here[meets[0]] - s0) if len(meets) else span - s0, "mist": f["mist"], "key": M.stream_key(spec["seed"], "fall", f["id"])}
    new = {**w, "line": line, "s": here, "level": level, "halves": halves, "falls": [*w.get("falls", ()), fall]}
    return new, fall


def nearest(flow, at):
    runs = [w for w in flow if w["kind"] == "stream"]
    near = min(((_spot(w, at)[0], n) for n, w in enumerate(runs)), default=None)
    return None if near is None else (runs[near[1]], near[0])


def cut(spec, flow):
    """Every water with the falls cut into the rivers. A river that joins below a fall comes down to meet it."""
    if not spec.get("falls"):
        return flow
    now = {w["id"]: w for w in flow}
    wanted = {}
    for f in spec["falls"]:
        got = f["at"] is not None and nearest(flow, f["at"])
        if got and got[1] <= max(4 * got[0]["half"], 0.05 * spec["size"]):
            wanted.setdefault(got[0]["id"], []).append((_spot(got[0], f["at"])[1], f))
    for ident, falls in wanted.items():
        for _, f in sorted(falls, key=lambda q: (q[0], q[1]["id"])):
            now[ident], _ = _step(spec, now[ident], f, flow)
        for w in list(now.values()):
            if w.get("into") == ident and w["kind"] == "stream" and w["ends"] == "river":
                q = now[ident]
                there = float(q["level"][np.hypot(*(q["line"] - w["line"][-1]).T).argmin()])
                if there < w["level"][-1] - 1e-6:
                    now[w["id"]] = {**w, "level": np.maximum(np.minimum(w["level"], there + (w["s"][-1] - w["s"]) * 0.12), there)}
    return [now[w["id"]] for w in flow]


def all_of(flow):
    return [f for w in flow for f in w.get("falls", ()) if f["height"]]


def place(spec, flow, height, taken=()):
    """Where a fall of this height needs the shortest gorge below it: where the valley is steepest."""
    best = None
    for w in (w for w in flow if w["kind"] == "stream"):
        s, level = w["s"], w["level"]
        low = _floor(w, flow)
        for k in range(len(s)):
            if s[k] < 0.12 * s[-1] or s[k] > 0.9 * s[-1] or level[k] - height < low[k] + 0.03 or any(np.hypot(*(w["line"][k] - q)) < 6 * w["half"] for q in taken):
                continue
            j = int(np.searchsorted(-level, height - level[k]))
            far = float(s[min(j, len(s) - 1)] - s[k])
            if best is None or far < best[0]:
                best = (far, w["line"][k])
    if best is None:  # nowhere fits: the middle of the longest, and the question says how high it can be
        w = max((w for w in flow if w["kind"] == "stream"), key=lambda w: w["s"][-1], default=None)
        return None if w is None else w["line"][len(w["s"]) // 2]
    return best[1]


def pool(w, x, y, bed):
    """The bed with the pool that falling water digs."""
    for f in w.get("falls", ()):
        if f["height"]:
            d = np.hypot(x - f["land"][0], y - f["land"][1]) / f["pool"]
            hit = np.isfinite(bed) & (bed < f["low"]) & (d < 1)
            bed = np.where(hit, bed - f["deep"] * (1 - M.smooth(0, 1, d)), bed)
    return bed


def white(flow, x, y, z):
    """How white the water is, 0 to 1: under a fall, and drawn out down the river from there."""
    out = np.zeros(len(x))
    for f in all_of(flow):
        dx, dy = x - f["land"][0], y - f["land"][1]
        along, over = dx * f["way"][0] + dy * f["way"][1], dy * f["way"][0] - dx * f["way"][1]
        r = f["pool"] * 0.55
        k = np.exp(-(np.where(along > 0, along / (r * (2.2 + 0.4 * f["height"])), along / r) ** 2) - (over / (r * 1.6)) ** 2)
        out = np.maximum(out, k * (np.abs(z - f["low"]) < 0.3) * min(1.0, 0.45 + 0.25 * f["height"]))
    return out


def ground_at(spec, x, y):
    """The height of the ground between its own points, as the mesh has it."""
    n, c = spec["resolution"], spec["size"] / (spec["resolution"] - 1)
    x0, y0 = (v - spec["size"] / 2 for v in spec["center"])
    i, j = (np.clip(np.floor((v - v0) / c), 0, n - 2).astype(int) for v, v0 in ((x, x0), (y, y0)))
    corner = np.concatenate([(j + b) * n + i + a for b in (0, 1) for a in (0, 1)])
    one, back = np.unique(corner, return_inverse=True)
    z = M.land(spec, x0 + one % n * c, y0 + one // n * c)["z"][back].reshape(4, -1)
    u, v = np.clip((x - x0) / c - i, 0, 1), np.clip((y - y0) / c - j, 0, 1)
    return (z[0] * (1 - u) + z[1] * u) * (1 - v) + (z[2] * (1 - u) + z[3] * u) * v


def curtain(f, spec, sheet=0):
    """The falling water as rows from the lip down: places, and the seconds each has been falling. It clears the rock, or slides on it."""
    many = max(9, min(49, int(2 * f["half"] / 0.12))) | 1
    over = np.linspace(-1, 1, many)
    side = np.array([-f["way"][1], f["way"][0]])
    leap = LEAP * (1 + 0.12 * sheet)
    metres = over * f["half"]
    push = 1 + 0.22 * M.noise(metres / 0.55, np.full(many, 3.1 + sheet), f["key"]) + 0.12 * M.noise(metres / 0.17, np.full(many, 7.7 + sheet), f["key"])  # no lip is a straight edge
    ends = math.sqrt(2 * f["height"] / G)
    far = leap * ends * 1.4 + 2.5 * spec["size"] / (spec["resolution"] - 1) + 0.5
    ahead = np.linspace(0, far, max(24, min(160, int(far / 0.04))))
    wide = f["half"] * 0.97 * (1 - 0.06 * M.smooth(0, 1, ahead / max(leap * ends, 1e-6)))
    xy = f["at"] + f["way"] * ahead[:, None, None] + side * (over[None, :] * wide[:, None])[..., None]
    free = f["lip"] - 0.5 * G * (ahead[:, None] / (leap * push)) ** 2
    rock = ground_at(spec, xy[..., 0].ravel(), xy[..., 1].ravel()).reshape(xy.shape[:2])
    z = np.maximum(free, rock + 0.05 + 0.04 * sheet)
    z = np.minimum(np.minimum.accumulate(z, 0), f["lip"])
    z = np.maximum(z, f["low"] - 0.05)
    # Rows are spread evenly over the way down, each strand by its own length.
    rows = max(12, min(80, int(f["height"] / 0.12) + 8))
    out = np.zeros((rows, many, 3))
    time = np.zeros((rows, many))
    for c in range(many):
        done = np.flatnonzero(z[:, c] <= f["low"] - 0.05 + 1e-9)
        k = int(done[0]) + 1 if len(done) else len(z)
        p = np.column_stack([xy[:k, c], z[:k, c]])
        run = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))])
        t = np.linspace(0, run[-1], rows)
        out[:, c] = np.stack([np.interp(t, run, p[:, a]) for a in range(3)], -1)
        drop = np.clip(f["lip"] - out[:, c, 2], 0, None)
        speed = np.sqrt(leap ** 2 + 2 * G * drop)
        time[:, c] = np.concatenate([[0], np.cumsum(np.diff(t) * 2 / (speed[1:] + speed[:-1]))])
    sway = M.noise(np.tile(metres / 0.8, (rows, 1)) + 9 * sheet, time * 5 + 20, f["key"])
    out[..., :2] += f["way"] * (0.09 * f["height"] ** 0.5 * M.smooth(0.05, 0.5, time) * (1 + sway))[..., None]  # only ever away from the rock
    return out, time, over
