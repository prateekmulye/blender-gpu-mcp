"""A wood that changes over the years: plants seed themselves, grow, shade each other, and die. Only numpy, no bpy.

This is a model for making pictures, not a forecast. Its numbers were chosen to look right side by side and have not been
checked against measured woods. A plant keeps one place and one number for its whole life, and what happens
to it in a year comes from the seed, that place and that year alone. So any year can be opened first, a later year holds
the same trees grown older, and what happens in one part of a wood reaches another only as far as seeds fly and crowns
shade."""

import math

import numpy as np

from . import editable_math as M
from . import editable_plants as F
from . import plant_math as G

VERSION = 1
YEARS = 500
MOST = 20_000  # standing at one time
SPOTS = 250_000  # places looked at
PAIRS = 12_000_000

# years it may live, years until it seeds, years until it is about full size, metres its seeds fly, how readily it comes up
KINDS = {
    "birch": (90, 10, 30, 40.0, 1.6), "pine": (220, 15, 50, 30.0, 1.0), "oak": (420, 30, 90, 14.0, 1.2), "maple": (220, 20, 55, 25.0, 0.9),
    "broadleaf": (220, 20, 55, 20.0, 0.9), "blossom": (70, 8, 22, 14.0, 0.8), "bush": (30, 4, 8, 12.0, 1.0),
}
ASSUMED = [
    "made to look right, not checked against measured woods: do not use it to predict a real one",
    "each kind has one length of life, one age at which it seeds and one distance its seeds fly",
    "a place is as wet, warm and deep as the land there is today, in every year",
    "young plants die in shade, old ones of age, and any plant now and then of nothing in particular",
    "a few seeds of every kind blow in from outside the world each year",
]
CAUSES = ("age", "shade", "chance", "cleared")


def size_at(kind, age):
    """How big a plant of this age is, as a share of its full size."""
    full = np.array([KINDS[k][2] for k in kind], float) if not isinstance(kind, str) else KINDS[kind][2]
    return 0.12 + 0.88 * (1 - np.exp(-2.6 * np.maximum(np.asarray(age, float), 0) / full)) / (1 - math.exp(-2.6 * 3))


class Pairs:
    """For each place, the places within its reach, so that a year only looks round the plants that stand."""

    def __init__(self, x, y, reach, layer):
        got, n = [], 0
        for k in range(int(layer.max(initial=-1)) + 1):  # a bush reaches less far than an oak
            who = np.flatnonzero(layer == k)
            if not len(who):
                continue
            far = float(reach[who].max())
            i, j, d = F.close(x, y, x[who], y[who], far)
            ok = (i != who[j]) & (d < reach[who[j]])
            got.append((i[ok], who[j[ok]], d[ok]))
            n += int(ok.sum())
            if n > PAIRS:
                raise ValueError("the plants stand too close together for this much land")
        i, j, d = (np.concatenate(v) for v in zip(*got))
        by = np.argsort(j, kind="stable")
        self.i, self.d = i[by], d[by]
        self.lo = np.searchsorted(j[by], np.arange(len(x) + 1), "left")

    def round(self, who):
        """(place, plant, distance) for every place within reach of these plants."""
        lo, many = self.lo[who], self.lo[who + 1] - self.lo[who]
        at = np.arange(int(many.sum())) - np.repeat(np.cumsum(many) - many, many) + np.repeat(lo, many)
        return self.i[at], np.repeat(who, many), self.d[at]


def _seeds(x, y, far, tx, ty, weigh):
    """How many seeds fall on each place: the plants that seed, spread over the distance they fly. Nothing beyond three times that."""
    cell = far / 3
    x0, y0 = min(x.min(), tx.min(initial=np.inf)), min(y.min(), ty.min(initial=np.inf))
    nx, ny = (int((v.max() - o) / cell) + 2 for v, o in ((x, x0), (y, y0)))
    grid = np.zeros((nx, ny))
    np.add.at(grid, (((tx - x0) / cell).astype(int), ((ty - y0) / cell).astype(int)), weigh)
    k = np.exp(-0.5 * (np.arange(-9, 10) / 3) ** 2)
    k /= k.sum()
    pad = np.pad(grid, 9)
    pad = sum(w * pad[n:n + nx, :] for n, w in enumerate(k))
    pad = sum(w * pad[:, n:n + ny] for n, w in enumerate(k))
    return pad[((x - x0) / cell).astype(int), ((y - y0) / cell).astype(int)]


def _first(pairs, want, turn, hit):
    """Of the places that want a plant, those that come first among their neighbours. hit(i, j, d) says which pairs are too close."""
    left, take = want.copy(), np.zeros(len(want), bool)
    while left.any():
        i, j, d = pairs.round(np.flatnonzero(left))
        ok = left[i] & hit(i, j, d)
        i, j = i[ok], j[ok]
        late = np.zeros(len(want), bool)
        late[i[turn[i] > turn[j]]] = True
        late[j[turn[j] > turn[i]]] = True
        won = left & ~late
        take |= won
        left &= ~won
        left[i[won[j]]] = False
        left[j[won[i]]] = False
    return take


def run(rows, e, years):
    """The wood year by year. rows: one dict for each layer with kind, x, y, key, i, j, k (its places), good (dict wet, warm,
    deep), gap, wide (half a full crown), grow (size against the others), share (how many of its places may fill at the start) and density (per square metre).

    Gives born (the year each plant came up, NaN where none stands), layer and the years as they passed."""
    n = [len(r["x"]) for r in rows]
    if sum(n) > SPOTS:
        raise ValueError(f"{sum(n):,} places are too many to follow over the years; the most is {SPOTS:,}")
    at = np.repeat(np.arange(len(rows)), n)
    x, y, grow = (np.concatenate([r[k] for r in rows]).astype(float) for k in ("x", "y", "grow"))
    life, ripe, _full, _far, _up = (np.array([KINDS[r["kind"]][q] for r in rows], float)[at] for q in range(5))
    names = np.array([r["kind"] for r in rows], object)[at] if len(rows) else np.zeros(0, object)
    gap, wide, mine = (np.array([v(r) for r in rows], float)[at] for v in (lambda r: r["gap"], lambda r: r["wide"], lambda r: G.LIKES[r["kind"]]["crowns"]))
    soil = np.concatenate([G.suits(r["kind"], r["wet"], r["warm"], r["deep"], np.full(len(r["x"]), G.LIKES[r["kind"]]["light"][0])) for r in rows])
    luck = lambda what: np.concatenate([M.rand(r["key"], r["i"], r["j"], r["k"], what) for r in rows])
    born = np.full(len(x), np.nan)
    past = []
    if not len(x):
        return {"born": born, "layer": at, "past": past}
    pairs = Pairs(x, y, np.maximum(1.25 * wide * grow, gap), at)
    close = lambda i, j, d: d < np.minimum(gap[i], gap[j])
    if e["start"] == "grown":
        full = np.concatenate([r["rank"] < r["share"] for r in rows]) & (luck(6) < soil)
        crowd = lambda i, j, d: d < np.maximum(np.minimum(gap[i], gap[j]), 0.7 * (1 - np.maximum(mine[i], mine[j])) * (wide[i] * grow[i] + wide[j] * grow[j]))
        old = _first(pairs, full, luck(7) + np.arange(len(x)) * 1e-12, crowd)
        born[old] = -np.floor(luck(8)[old] ** 1.5 * 0.7 * life[old]) - 1
    turn = luck(9) + np.arange(len(x)) * 1e-12
    tally = lambda: np.bincount(at[~np.isnan(born)], minlength=len(rows)).tolist()
    past.append({"year": 0, "stand": tally(), "came": 0, **{c: 0 for c in CAUSES}})
    for year in range(1, years + 1):
        row = {"year": year}
        stands = ~np.isnan(born)
        # cleared by a storm, a fire or a saw
        bare = np.zeros(len(x), bool)
        for q in e["clear"]:
            if q["year"] == year:
                bare |= np.hypot(x - q["at"][0], y - q["at"][1]) < q["radius"]
        hit = stands & bare
        born[hit], stands = np.nan, stands & ~hit
        row["cleared"] = int(hit.sum())
        # what light each place gets, under whatever is taller
        who = np.flatnonzero(stands)
        size = np.zeros(len(x))
        size[who] = size_at(names[who], year - born[who])
        crown, light = wide * grow * size, np.ones(len(x))
        i, j, d = pairs.round(who)
        t = np.clip(1.25 - d / crown[j], 0, 1) / 0.6 * (crown[j] > crown[i] * 1.05)
        np.multiply.at(light, i, 1 - 0.8 * np.minimum(t, 1))
        lit = np.concatenate([_light(r["kind"], light[at == k]) for k, r in enumerate(rows)])
        # who dies
        age, r = np.where(stands, year - born, 0), luck(1000 + year)
        p_age = 0.35 * np.clip(age / life - 0.65, 0, 1) ** 2 / 0.35 ** 2
        p_shade = p_age + 0.16 * (1 - lit * soil) ** 2 * (1 - 0.85 * size)
        p_any = p_shade + 0.15 / life
        dies = stands & (r < p_any)
        for c, k in (("age", r < p_age), ("shade", (r >= p_age) & (r < p_shade)), ("chance", r >= p_shade)):
            row[c] = int((dies & k).sum())
        born[dies], stands = np.nan, stands & ~dies
        # who comes up
        fall = np.zeros(len(x))
        for k, q in enumerate(rows):
            here = at == k
            seeds = here & stands & (year - born >= ripe)
            _l, _r, _f, far, up = KINDS[q["kind"]]
            per = (wide[seeds] * grow[seeds]) ** 2 * size[seeds] ** 2
            if not here.any():
                continue
            wander = 2 / math.sqrt(q["density"])
            crowd = _seeds(x[here], y[here], wander, x[here & stands], y[here & stands], np.ones(int((here & stands).sum()))) / (wander / 3) ** 2
            fall[here] = np.clip(1.25 - crowd / q["density"], 0, 1) * up * (0.0015 + 0.05 * _seeds(x[here], y[here], far, x[seeds], y[seeds], per) / wide[here][0] ** 2)
        want = ~stands & ~dies & ~bare & (luck(3000 + year) < 1 - np.exp(-e["seeds"] * fall * lit * soil))
        i, j, d = pairs.round(np.flatnonzero(stands))
        want[i[d < np.maximum(np.minimum(gap[i], gap[j]), 0.25 * crown[j])]] = False
        new = _first(pairs, want, turn, close)
        room = e["most"] - int(stands.sum())
        if new.sum() > room:  # the ones that came first in line
            k = np.flatnonzero(new)
            new[k[np.argsort(turn[k])[max(room, 0):]]] = False
        born[new] = year
        past.append({**row, "came": int(new.sum()), "stand": tally()})
    return {"born": born, "layer": at, "past": past}


def _light(kind, light):
    best, less = G.LIKES[kind]["light"]
    return np.exp(-(np.minimum(light - best, 0) / less) ** 2)
