"""Woods of an editable world that change over the years, as one of its lists.

A row names layers of trees and bushes and a year. The layers stay what they are, with their ids, shapes and hand edits:
only which of their places are taken, and how big each plant is, comes from the years (ecology_math)."""

import math

import numpy as np

from . import ecology_math as Y
from . import editable_math as M
from . import editable_plants as F
from . import ops_editable as E
from .ops import OpError
from .ops_water import _Kit

ROWS = 40  # years told apart in what is remembered
CLEARINGS = 16


class _Ecology(_Kit):
    name = "ecology"
    plants = False
    default = {"layers": None, "year": 40, "start": "grown", "seeds": 1.0, "most": Y.MOST, "clear": []}
    told = False

    def check(self, k, v, label, item):
        if k not in self.default:
            raise OpError(f"{label} does not take {k!r}; it takes {', '.join(sorted(self.default))}")
        if v is None:
            return self.default[k] if k != "clear" else []
        if k in ("year", "most"):
            lo, hi = (0, Y.YEARS) if k == "year" else (1, Y.MOST)
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v != int(v) or not lo <= v <= hi:
                raise OpError(f"{label}.{k} must be a whole number from {lo} to {hi}")
            return int(v)
        if k == "start":
            if v not in ("grown", "bare"):
                raise OpError(f"{label}.start must be grown or bare")
            return v
        if k == "seeds":
            return self._num(v, 0, 10, f"{label}.seeds")
        if k == "layers":
            if not isinstance(v, list) or not 1 <= len(v) <= 16 or not all(isinstance(q, str) and q for q in v):
                raise OpError(f"{label}.layers lists 1 to 16 ids of layers")
            self.told = True
            return list(dict.fromkeys(v))
        if not isinstance(v, list) or len(v) > CLEARINGS:
            raise OpError(f"{label}.clear lists up to {CLEARINGS} clearings")
        out = []
        for i, q in enumerate(v):
            if not isinstance(q, dict) or set(q) != {"year", "at", "radius"}:
                raise OpError(f"{label}.clear[{i}] takes year, at and radius")
            at = q["at"]
            if not isinstance(at, list) or len(at) != 2:
                raise OpError(f"{label}.clear[{i}].at must be [x, y]")
            y = self._num(q["year"], 1, Y.YEARS, f"{label}.clear[{i}].year")
            if y != int(y):
                raise OpError(f"{label}.clear[{i}].year must be a whole number")
            out.append({"year": int(y), "at": [self._num(c, -20000, 20000, f"{label}.clear[{i}].at") for c in at], "radius": self._num(q["radius"], 0.1, 5000, f"{label}.clear[{i}].radius")})
        return out

    def whole(self, item, label, spec):
        told, self.told = self.told, False
        if not spec["size"]:
            raise OpError(f"{label} needs ground: give the world a size")
        have = {x["id"]: x for x in spec["layers"]}
        for k in item["layers"] or () if told else ():
            if k not in have:
                raise OpError(f"{label}.layers: there is no layer {k!r}. There {'is' if len(have) == 1 else 'are'}: {', '.join(have) or 'none'}")
            why = _no(have[k])
            if why:
                raise OpError(f"{label}.layers: {k} {why}")

    def settle(self, spec):
        taken = {}
        for e in spec["ecology"]:
            for k in members(spec, e):
                if k in taken:
                    raise OpError(f"ecology[{e['id']}] and ecology[{taken[k]}] both hold {k}; a layer has one course of years")
                taken[k] = e["id"]

    def parts(self, spec):
        return []

    def key(self, p, e):
        who = [x for x in p.spec["layers"] if x["id"] in members(p.spec, e)]
        _refs(p, who)
        thick = (p.spec.get("style") or {}).get("density")
        return M.digest("years", Y.VERSION, {k: v for k, v in e.items() if k != "past"}, who, [[E._outline(p.refs[a["object"]]), a["distance"]] for x in who for a in x["avoid"] if a["object"] in p.refs], *([] if thick is None else [thick]))

    def of(self, spec, ident):
        """The row that decides about a layer, if there is one."""
        return next((e for e in spec.get("ecology", ()) if ident in members(spec, e)), None)

    def stand(self, p, e, layer, land, gone, live):
        """What _plant_out needs for one layer: its places, those taken in this year, and how big each plant is."""
        if not hasattr(p, "woods"):
            p.woods = {}
        if e["id"] not in p.woods:
            p.woods[e["id"]] = _grow(p, e, land)
        got = p.woods[e["id"]]
        c, grow, z, nor, dropped, born = got[layer["id"]]
        keep = np.flatnonzero(~np.isnan(born))
        if gone:
            keep = keep[~np.isin(c["id"][keep], [q["id"] for q in gone])]
        for _i, o in live:
            t = o.matrix_world.translation
            keep = keep[np.hypot(c["x"][keep] - t.x, c["y"][keep] - t.y) >= layer["spacing"] * 0.999]
        size = np.where(np.isnan(born), 0, Y.size_at(layer["kind"], e["year"] - np.nan_to_num(born)))
        return c, keep, grow * size, z, nor, dropped

    def older(self, p, ident, hand):
        """The sizes of the plants that were moved by hand, as much older as the wood is now, or None if nothing changes,
        and the year each came up: once the model lets the plant of that place die, nothing else remembers it."""
        now, was = self.of(p.spec, ident), self.of(p.book["spec"], ident) if p.book else None
        there = set(hand["id"].tolist())
        births = {i: b for i, b in hand["births"].items() if i in there}
        if now is None or was is None or now["year"] == was["year"] or not len(hand["id"]):
            return None, births
        kind = next(x["kind"] for x in p.spec["layers"] if x["id"] == ident)
        then = {**now, "year": was["year"]}  # who stood there when it was moved, also if it would have died since

        def stood():
            c, *_rest, born = _grow(p, then, p.land, False)[ident]
            k = np.flatnonzero(~np.isnan(born))
            k = k[np.argsort(c["id"][k])]
            return {"id": c["id"][k], "born": born[k]}
        got = E._once(M.digest("stood", self.key(p, then), ident, p.land.z, p.land.shore, p.land.path), stood)
        stand = dict(zip(got["id"].tolist(), got["born"].tolist()))
        births = {**{i: stand[i] for i in hand["id"][~hand["added"]].tolist() if i in stand}, **births}
        ok = np.array([i in births for i in hand["id"].tolist()])
        born = np.array([births.get(i, 0) for i in hand["id"].tolist()], float)
        if not ok.any():
            return None, births
        out = hand["grow"].copy()
        out[ok] *= (Y.size_at(kind, now["year"] - born[ok]) / Y.size_at(kind, was["year"] - born[ok])).astype(np.float32)
        return out, births

    def state(self, spec):
        return [{"id": e["id"], "year": e["year"], "start": e["start"], "layers": members(spec, e), "years": e.get("past", []), "assumes": Y.ASSUMED} for e in spec["ecology"]]


def _no(layer):
    """Why a layer cannot change over the years, or None."""
    if layer["kind"] not in Y.KINDS:
        return f"cannot: only trees and bushes made here can ({', '.join(Y.KINDS)})"
    if layer["under"]:
        return f"cannot: it only grows under {layer['under']}. Leave it out, and it follows those trees from year to year"
    return f"cannot: it grows on {layer['surface']}, and years work on the world's own ground" if layer["surface"] else None


def members(spec, e):
    """The ids of the layers of a row that are there: those it names, or every layer that can."""
    return [x["id"] for x in spec["layers"] if not _no(x) and (e["layers"] is None or x["id"] in e["layers"])]


def _refs(p, layers):
    for x in layers:
        for a in x["avoid"]:
            if a["object"] not in p.refs and not E._deleted(p.root, a["object"]):
                p.refs[a["object"]] = E._need(p.root, a["object"])


def _grow(p, e, land, tell=True):
    layers = [M.as_thick(p.spec, x) for x in p.spec["layers"] if x["id"] in members(p.spec, e)]
    _refs(p, layers)
    rows, out = [], []
    for x in layers:
        c, ok, grow, z, nor, dropped = E._places(p, x, land, None, [], [], True)
        k = np.flatnonzero(ok) if x["count"] is not None or (p.spec.get("style") or {}).get("density") != 0 else np.zeros(0, int)  # with none wanted no seed comes up either
        area = max(len(k) / M.PER_CELL * x["spacing"] ** 2, 1.0)  # what is left of the land after water, paths and the rest
        density = x["density"] if x["count"] is None else x["count"] / area
        most = M.STAND[-1] / x["spacing"] ** 2
        q = F.land_at(land, x, c["x"][k], c["y"][k], z[k], None)
        rows.append({"kind": x["kind"], **{n: c[n][k] for n in ("x", "y", "i", "j", "k", "rank")}, "key": c["key"], "wet": q["wet"], "warm": q["warm"], "deep": q["deep"], "gap": x["spacing"],
                     "wide": F.crown_width(x), "grow": grow[k], "share": M.share_for(min(density, most * 0.999), x["spacing"]), "density": density})
        out.append((x["id"], c, grow, z, nor, dropped, k))
    try:
        got = Y.run(rows, e, e["year"])
    except ValueError as err:
        raise OpError(f"ecology[{e['id']}]: {err}. Give the layers a wider spacing, or name fewer of them in layers") from None
    if tell and rows and np.isnan(got["born"]).all() and e["year"]:
        why = "seeds is 0, so nothing new comes up" if not e["seeds"] else "all of it was cleared or too little seeds itself on this land; try another year, or higher seeds"
        p.notes.append(f"in year {e['year']} nothing stands in {e['id']}: {why}")
    e["past"] = _short(got["past"], [x["id"] for x in layers])
    first, made = 0, {}
    for ident, c, grow, z, nor, dropped, k in out:
        born = np.full(len(c["x"]), np.nan)
        born[k] = got["born"][first:first + len(k)]
        first += len(k)
        made[ident] = (c, grow, z, nor, {**dropped, "spacing": int(len(k) - (~np.isnan(born)).sum())}, born)
    return made


def _short(past, names):
    """The years as they are told: some of them, each with all that happened since the one before."""
    step = max(1, math.ceil((len(past) - 1) / ROWS))
    step = next(s for s in (1, 2, 5, 10, 20, 50) if s >= step)
    out, since = [], dict.fromkeys(("came", *Y.CAUSES), 0)
    for q in past:
        since = {k: v + q[k] for k, v in since.items()}
        if q["year"] % step == 0 or q["year"] == past[-1]["year"] or q["cleared"]:
            out.append({"year": q["year"], "stand": dict(zip(names, q["stand"])), "came": since["came"], "died": {k: since[k] for k in Y.CAUSES}})
            since = dict.fromkeys(since, 0)
    return out


M.join("ecology", _Ecology())
