"""Rivers from springs, and dams with the lakes behind them, in an editable
world; and water_check, which follows the water over the scene as it is."""

import math

import bpy
import numpy as np

from . import editable_math as M
from . import editable_parts as P
from . import editable_water as L
from . import water_looks as K
from . import water_rings as T
from . import ops_editable as E
from . import fall_math as F
from . import river_math as R
from .flow_math import _accumulate, _flood, _outlets, _receivers
from .ops import OpError, _name


class _Kit:
    rules, default, name = {}, {}, ""

    def check(self, k, v, label, item):
        want = self.rules.get(k)
        if want is None:
            raise OpError(f"{label} does not take {k!r}; it takes {', '.join(sorted(self.rules))}")
        if v is None:
            return self.default.get(k)
        if want == "xy":
            if not isinstance(v, list) or len(v) != 2:
                raise OpError(f"{label}.{k} must be [x, y]")
            return [self._num(q, -20000, 20000, f"{label}.{k}") for q in v]
        return self._num(v, *want, f"{label}.{k}")

    @staticmethod
    def _num(v, lo, hi, label):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not lo <= v <= hi:
            raise OpError(f"{label} must be a number from {lo:g} to {hi:g}")
        return float(v)

    def whole(self, item, label, spec):
        if not spec["size"]:
            raise OpError(f"{label} needs ground: give the world a size")
        at, half = item["at"], spec["size"] / 2
        if at is not None and max(abs(a - c) for a, c in zip(at, spec["center"])) > half:
            raise OpError(f"{label}.at lies outside the ground, which reaches {half:g} m from {spec['center']}")

    def lay(self, spec):
        return None

    def stamp(self, spec):
        return None

    def keep_off(self, spec, x, y, wide, kind=None, tall=0.0):
        return np.ones(len(x), bool)

    def home(self, spec, ident):
        return None

    def settle(self, spec):
        """Give a place to everything that has none yet."""

    def look(self, p, old, held, clash):
        pass


class _Springs(_Kit):
    name = "springs"
    default = {"at": None, "width": 3.0, "depth": 0.6, "bank": 2.5, "ragged": 0.2, "fan": 0.5}
    rules = {"at": "xy", "width": (0.2, 2000), "depth": (0.05, 200), "bank": (0.1, 1000), "ragged": (0, 0.6), "fan": (0, 1)}

    def settle(self, spec):
        for r in spec["springs"]:
            if r["at"] is None:
                r["at"] = R.start(spec, [q for q in spec["springs"] if q["at"] is not None])

    def parts(self, spec):
        flow = M.waters(spec)
        out = []
        for w in flow:
            if w.get("spring"):
                seen = R.seen(w, flow)
                key = M.digest(M.VERSION, w["line"], w["level"], w["halves"], w["half"], w["depth"], w["bank"], w["ragged"], w["key"], seen, *([K.VERSION, M.land_key(spec)] if K.of(spec) else []))
                out.append((f"{w['id']}.water", key, lambda w=w, seen=seen: P.water(w, seen, spec, flow), f"{w['id']} water"))
        return out

    def look(self, p, old, held, clash):
        cell = p.spec["size"] / (p.spec["resolution"] - 1) if p.spec["size"] else 0
        thin = [r["id"] for r in p.spec["springs"] if r["width"] < 2 * cell and (not old or r not in old["springs"])]
        if thin:
            p.notes.append(f"{', '.join(thin)}: {2 * cell:.1f} m wide, not narrower, because the points of the ground are {cell:.1f} m apart; a higher resolution allows less")
        for w in M.waters(p.spec):
            if w["kind"] == "none" and any(r["id"] == w["id"] for r in p.spec["springs"]):
                clash(f"river:{w['id']}", "no_river", f"no river can start at the spring {w['id']}: {w['why']}. Give it another place, or leave out at and it finds one", ["allow"], [w["id"]])


class _Dams(_Kit):
    name = "dams"
    default = {"at": None, "height": 4.0, "thick": 1.2}
    rules = {"at": "xy", "height": (0.3, 300), "thick": (0.2, 60)}

    def settle(self, spec):
        for d in spec["dams"]:
            if d["at"] is None:
                d["at"] = R.dam_place(spec, d["height"], d["thick"])
                if d["at"] is None:
                    raise OpError(f"dams[{d['id']}] needs a river: add one with springs, such as {{\"springs\": [{{\"id\": \"river\"}}]}}")

    def lakes(self, spec):
        return [w for w in M.waters(spec) if w["kind"] == "lake"] if spec["dams"] else []

    def stamp(self, spec):
        return [[w["id"], np.round(w["ends"], 3).tolist(), w["thick"], round(w["crest"], 3)] for w in self.lakes(spec)]

    def keep_off(self, spec, x, y, wide, kind=None, tall=0.0):
        ok = np.ones(len(x), bool)
        for w in self.lakes(spec):
            (ax, ay), e = w["ends"][0], w["ends"][1] - w["ends"][0]
            t = np.clip(((x - ax) * e[0] + (y - ay) * e[1]) / float(e @ e), 0, 1)
            dx, dy = x - ax - t * e[0], y - ay - t * e[1]
            down = dx * w["way"][0] + dy * w["way"][1] > 0  # the wall slopes out on this side
            ok &= np.hypot(dx, dy) > np.where(down, R.toe(w), w["thick"] / 2) + 0.2 + wide
        return ok

    def home(self, spec, ident):
        own = ident.split(".")[0]
        return own if any(own == d["id"] for d in spec["dams"]) else None

    def parts(self, spec):
        out, new = [], [K.VERSION] if K.of(spec) else []
        for w in self.lakes(spec):
            i, base = w["id"], [M.VERSION, w["mid"], w["way"], w["ends"], w["crest"], w["level"], w["thick"], w["notch"]]
            foot = L.footing(spec, w)
            out.append((f"{i}.wall", M.digest(*base, foot, spec["seed"]), lambda w=w, foot=foot: L.wall(w, foot, spec["seed"]), f"{i} wall"))
            if w["lake"].any():
                out.append((f"{i}.lake", M.digest(*base, *new, w["lake"], w["deep"], w["field"].cell), lambda w=w: L.lake(w, K.of(spec)), f"{i} lake"))
                out.append((f"{i}.spill", M.digest(*base, *new, w["foot"]), lambda w=w: L.spill(w, K.of(spec)), f"{i} spillway water"))
        return out

    def look(self, p, old, held, clash):
        was = {w["id"]: w for w in self.lakes(old)} if old and old.get("dams") else {}
        had = {w["id"]: w.get("why") for w in M.waters(old)} if old and old.get("dams") else {}
        for w in M.waters(p.spec) if p.spec["dams"] else ():
            i = w["id"]
            if w["kind"] == "none" and any(d["id"] == i for d in p.spec["dams"]):
                clash(f"dam:{i}", "no_river", f"the dam {i} cannot stand there: {w['why']}", ["allow"], [i])
            if w["kind"] != "lake":
                continue
            if not w["fits"] and had.get(i) != w["why"]:
                most = R.tallest(p.spec, i)
                more = {"tallest_m": most, "instead": {"dams": [{"id": i, "at": next(d["at"] for d in p.spec["dams"] if d["id"] == i), "height": most}]}} if most >= 0.3 else {}
                clash(f"dam:{i}", "lake_runs_out", f"the dam '{i}' of {w['height']:g} m does not hold its lake: {w['why']}, near ({w['where'][0]:.1f}, {w['where'][1]:.1f})" + (f". Up to {most:g} m holds" if more else ""), ["allow"], [i], at=[round(v, 2) for v in w["where"]], **more)
            q = was.get(i)
            for pond in p.spec["ponds"]:
                if R.meets(w, pond) and not (q and R.meets(q, pond)):
                    clash(f"meets:{i}:{pond['id']}", "meets_pond", f"the lake behind {i} would reach the pond {pond['id']}, and the two stand at different heights", ["allow"], [i, pond["id"]])


class _Falls(_Kit):
    name = "falls"
    default = {"at": None, "height": 3.0, "mist": 0.5}
    rules = {"at": "xy", "height": (0.3, 300), "mist": (0, 1)}

    def settle(self, spec):
        flow = M.waters({**spec, "falls": [f for f in spec["falls"] if f["at"] is not None]})
        for f in spec["falls"]:
            if f["at"] is None:
                at = F.place(spec, flow, f["height"], [q["at"] for q in spec["falls"] if q["at"] is not None])
                if at is None:
                    raise OpError(f"falls[{f['id']}]: there is no stream or river for it")
                f["at"] = [round(float(v), 3) for v in at]
                flow = M.waters({**spec, "falls": [q for q in spec["falls"] if q["at"] is not None]})

    def home(self, spec, ident):
        own = ident.split(".")[0]
        return own if any(own == f["id"] for f in spec["falls"]) else None

    def parts(self, spec):
        out = []
        for f in F.all_of(M.waters(spec)):
            i, base = f["id"], [M.VERSION, K.VERSION, f["at"], f["way"], f["lip"], f["low"], f["half"]]
            out.append((f"{i}.water", M.digest(*base, M.land_key(spec)), lambda f=f: K.falling(f, spec, P.Soup(["water"])), f"{i} falling water"))
            if f["mist"]:
                out.append((f"{i}.mist", M.digest(*base, f["pool"], f["mist"]), lambda f=f: K.mist(f, P.Soup(["water"])), f"{i} mist"))
        return out

    def look(self, p, old, held, clash):
        flow = M.waters(p.spec)
        done = {f["id"]: f for w in flow for f in w.get("falls", ())}
        for want in p.spec["falls"]:
            i, f = want["id"], done.get(want["id"])
            was = old and next((q for q in old.get("falls", ()) if q["id"] == i), None)
            if was == want:
                continue
            if f is None:
                clash(f"fall:{i}", "no_river", f"the waterfall {i} has no stream or river at ({want['at'][0]:.1f}, {want['at'][1]:.1f})", ["allow"], [i])
            elif f["height"] < want["height"] - 1e-6:
                most = math.floor(f["most"] * 20) / 20
                more = {"tallest_m": most, "instead": {"falls": [{"id": i, "at": want["at"], "height": most}]}} if most >= 0.3 else {}
                clash(f"fall:{i}", "too_high", f"the river {f['river']} comes down only {f['most']:.2f} m from there to where it ends, so the waterfall '{i}' cannot be {want['height']:g} m high" + (f"; {most:g} m fits" if more else ""), ["allow"], [i], at=[round(float(v), 2) for v in want["at"]], **more)
            else:
                p.notes.append(f"{i}: {f['height']:g} m high on {f['river']}. The river runs level in a cut for {f['gorge']:.0f} m below it, until the valley has come down as far")


class _Rings(_Kit):
    name = "rings"
    default = {"object": None, "frames": None, "drops": None, "strength": 1.0}
    rules = {"object": None, "frames": None, "drops": None, "strength": (0.05, 20)}

    def check(self, k, v, label, item):
        if k == "object":
            item["drops"] = None  # named again, it is watched again
            return None if v is None else _name({k: v}, k)
        if k == "frames":
            if item["object"]:
                item["drops"] = None
            if v is None:
                return None
            if not isinstance(v, list) or len(v) != 2 or any(isinstance(q, bool) or not isinstance(q, int) for q in v) or not 0 <= v[0] < v[1] <= 1_000_000:
                raise OpError(f"{label}.frames must be [first, last]")
            return v
        if k == "drops":
            if v is None:
                return None
            if not isinstance(v, list) or not 1 <= len(v) <= T.MOST:
                raise OpError(f"{label}.drops lists 1 to {T.MOST} touches, each [x, y, frame, how hard]")
            item["object"] = None
            out = []
            for q in v:
                if not isinstance(q, list) or len(q) not in (3, 4):
                    raise OpError(f"{label}.drops: each touch is [x, y, frame, how hard]")
                q = [*q, 0.5][:4]
                out.append([self._num(q[0], -20000, 20000, label + ".drops x"), self._num(q[1], -20000, 20000, label + ".drops y"), self._num(q[2], -1e6, 1e6, label + ".drops frame"), self._num(q[3], 0.01, 5, label + ".drops how hard")])
            return out
        return super().check(k, v, label, item)

    def whole(self, item, label, spec):
        if not spec["size"]:
            raise OpError(f"{label} needs ground: give the world a size")
        if item["object"] is None and item["drops"] is None:
            raise OpError(f"{label} needs an object to watch, or drops, a list of [x, y, frame, how hard]")

    def settle(self, spec):
        for r in spec["rings"]:
            if r["drops"] is None:
                r["drops"], r["found"] = T.watch(spec, r["object"], r["frames"])
            elif not r["object"]:
                r.pop("found", None)

    def parts(self, spec):
        return [(f"{r['id']}.touches", M.digest("touches", r["drops"], r["strength"], *(w["level"] for w in M.waters(spec) if w["kind"] != "none")), lambda r=r: T.carrier(spec, r), f"{r['id']} touches") for r in spec["rings"] if r["drops"]]

    def home(self, spec, ident):
        return T.HOME if any(ident == f"{r['id']}.touches" for r in spec["rings"]) else None

    def look(self, p, old, held, clash):
        flow = M.waters(p.spec)
        for r in p.spec["rings"]:
            if old and r in old.get("rings", ()):
                continue
            d = np.array(r["drops"], float).reshape(-1, 4)
            wet = int(np.isfinite(T.level_at(flow, d[:, 0], d[:, 1])).sum())
            if r["object"]:
                p.notes.append(f"{r['id']}: {r['object']} touches the water {r['found']} times" + (f"; the {T.MOST} strongest are used" if r["found"] > T.MOST else "") + ". If its movement changes, name the object again and it is watched again")
            if wet < len(d) or not len(d):
                p.notes.append(f"{r['id']}: {len(d) - wet} of {len(d)} touches are not on water" if len(d) else f"{r['id']}: no rings, because nothing touches the water")

    def finish(self, p, there):
        T.fit(p, there, [f"{w['id']}.{'lake' if w['kind'] == 'lake' else 'water'}" for w in M.waters(p.spec) if w["kind"] != "none"])


SPRINGS, DAMS, FALLS, RINGS = _Springs(), _Dams(), _Falls(), _Rings()
M.join("springs", SPRINGS)
M.join("dams", DAMS)
M.join("falls", FALLS)
M.join("rings", RINGS)
E.NUM["ground"]["erosion"] = (0, 1)


# ---------------------------------------------------------------- following the water over the scene as it is

FINE = 513  # points along a side that are followed; a finer ground is thinned to this
SINK = 0.25  # metres of water a hollow must hold before it is named


class Flow:
    """The ground as it is in the scene, with the water on it, and the way every drop takes."""

    def __init__(self, world):
        root = E._root(world)
        if root is None:
            raise OpError(f"there is no editable world named {world!r}")
        self.book = E._book(root)
        self.spec, self.there = self.book["spec"], E._find(self.book["id"])
        if not self.spec["size"]:
            raise OpError(f"{world} has no ground of its own, so there is no land for water to run over")
        o = self.there.get("ground", [None])[0]
        land = E._land_now(o, self.spec) if o is not None and o.type == "MESH" else None
        if land is None:
            raise OpError("the world's ground is gone or was remeshed, so water cannot be followed over it")
        step = max(1, (land.n - 1) // (FINE - 1))
        self.land, self.n, self.cell = land, (land.n - 1) // step + 1, land.cell * step
        x, y = E._axes(self.spec)
        self.x, self.y, self.z = x[::step, ::step], y[::step, ::step], land.z[::step, ::step]
        self.mine = np.abs(E._sculpted(o.data)).reshape(land.n, land.n)[::step, ::step] > 0.01
        self.path = land.path[::step, ::step]
        self.top, self.body, self.names, self.rows = self.z.copy(), np.full(self.z.shape, -1), [], {}
        for w in M.waters(self.spec):
            self._water(w)
        still = np.isin(self.body, [i for i, k in enumerate(self.names) if k["kind"] == "pond" and not k.get("on")])
        order, self.fill, parent = _flood(self.top, np.union1d(_outlets(self.top, None), np.flatnonzero(still)))
        self.down, _ = _receivers(self.fill, parent)
        rim = _outlets(self.top, None)
        self.down[rim] = -1
        self.down[still.ravel()] = -1

    def mesh(self, ident):
        o = self.there.get(ident, [None])[0]
        if o is None or o.type != "MESH":
            return None
        co = E._rest(o.data).reshape(-1, 3).astype(float)
        m = np.array(o.matrix_world)
        return co @ m[:3, :3].T + m[:3, 3]

    def _rows(self, ident, co):
        """The rows of points across a river's surface, from its source down."""
        me = self.there[ident][0].data
        if not me.attributes.get("flow"):
            return None if len(co) % 7 else co.reshape(-1, 7, 3)
        run = E._values(me, "run", "value", 1)
        _, first, many = np.unique(run, return_index=True, return_counts=True)
        whole = first[many == len(K.OVER)]  # where it runs into other water, a row is cut short
        return co[whole[:, None] + np.arange(len(K.OVER))] if len(whole) > 1 else None

    def _water(self, w):
        x, y, i = self.x.ravel(), self.y.ravel(), len(self.names)
        if w["kind"] == "stream":
            co = self.mesh(w["id"] + ".water")
            rows = None if co is None else self._rows(w["id"] + ".water", co)
            if rows is None:
                return
            c = rows.shape[1]
            mid = (rows[:, (c - 1) // 2] + rows[:, c // 2]) / 2  # its middle, as it is in the scene
            line, level = mid[:, :2], mid[:, 2]
            half = np.hypot(*(rows[:, -1, :2] - rows[:, 0, :2]).T) / 2
            s = np.concatenate(([0], np.cumsum(np.hypot(*np.diff(line, axis=0).T))))
            d, at = M.to_line(x, y, line, s, float(half.max()) + self.cell)
            hit, h = d < np.maximum(np.interp(at, s, half), 0.75 * self.cell), np.interp(at, s, level)
            self.rows[w["id"]] = (w, line, level, s, half)
        elif w["kind"] in ("pond", "lake"):
            co = self.mesh(w["id"] + (".water" if w["kind"] == "pond" else ".lake"))
            if co is None:
                return
            h = np.full(len(x), float(np.median(co[:, 2])))
            hit = R.lake_edge(w, x, y, self.z.ravel())[1] if w["kind"] == "lake" else M.shore_of(w, x, y, 1.0)[0] < 0
            hit = hit & (self.z.ravel() < h)
        else:
            return
        self.names.append({"id": w["id"], "kind": w["kind"]})
        hit &= h > self.top.ravel() - (0.5 if w["kind"] == "stream" else 0)
        self.body.ravel()[hit] = i
        self.top.ravel()[hit] = np.maximum(self.top.ravel()[hit], h[hit])

    def cell_at(self, x, y):
        i, j = (int(np.clip(round((v - v0) / self.cell), 0, self.n - 1)) for v, v0 in ((x, self.land.x0), (y, self.land.y0)))
        return j * self.n + i

    def follow(self, k):
        """The way of a drop from cell k: the waters it runs through, and where it ends."""
        through, k = [], int(k)
        while True:
            b = int(self.body.ravel()[k])
            if b >= 0 and (not through or through[-1] != self.names[b]["id"]):
                through.append(self.names[b]["id"])
            if self.down[k] < 0:
                break
            k = int(self.down[k])
        j, i = divmod(k, self.n)
        if b >= 0 and self.names[b]["kind"] == "pond":
            return through, f"pond {self.names[b]['id']}", k
        side = min(((i, "west"), (self.n - 1 - i, "east"), (j, "south"), (self.n - 1 - j, "north")))[1]
        return through, f"{side} edge", k

    def spot(self, k):
        return [round(float(self.x.ravel()[k]), 2), round(float(self.y.ravel()[k]), 2)]


def _groups(mask):
    """Each joined patch of a mask, as arrays of cells."""
    left = mask.copy()
    while left.any():
        got = R._reach(left, int(np.flatnonzero(left.ravel())[0]))
        yield np.flatnonzero(got.ravel())
        left &= ~got


def _reason(f, cells):
    """Why a hollow may be there."""
    spec = f.spec
    if f.mine.ravel()[cells].any():
        return "sculpted by hand"
    x, y = f.x.ravel()[cells], f.y.ravel()[cells]
    near = 2 * f.cell
    for w in M.waters(spec):
        if w["kind"] in ("pond", "lake", "stream") and (M.shore_of(w, x, y, 1e3)[0] < w.get("bank", 0) + near).any():
            return f"beside {w['id']}"
    for q in spec["pads"]:
        if (np.hypot(x - q["at"][0], y - q["at"][1]) < q["radius"] + q["blend"] + near).any():
            return f"pad {q['id']}"
    for b in spec["bridges"]:
        if any((np.hypot(x - q[0], y - q[1]) < 2 * b["width"] + near).any() for q in (b["from"], b["to"])):
            return f"footing of {b['id']}"
    if (f.path.ravel()[cells] > 0.05).any():
        return "on a path"
    for h in spec["hills"]:
        if h["height"] < 0 and (np.hypot(x - h["at"][0], y - h["at"][1]) < h["radius"]).any():
            return f"hollow {h['id']}"
    for name in ("buildings", "towns"):
        if spec.get(name) and not M.KITS[name].keep_off(spec, x, y, near).all():
            return f"levelled for {name}"
    return None


def _falling(f, w, q, level, lip, there, problems):
    """One waterfall as it is in the scene: from the river above, over the rock, into the river below."""
    row = {"id": q["id"], "on": w["id"], "asked_m": q["height"]}
    co = f.mesh(q["id"] + ".water")
    if co is None or not there:
        return {**row, "gone": True}
    above, below = float(level[lip]), float(level[lip + 1])
    rock = f.land.at(f.land.z, co[:, 0], co[:, 1])
    row.update(height_m=round(above - below, 2), gap_above_m=round(above - float(co[:, 2].max()), 3), gap_below_m=round(float(co[:, 2].min()) - below, 3), points_in_rock=int((rock > co[:, 2] + 0.01)[co[:, 2] > below].sum()))
    for bad, what in ((abs(row["gap_above_m"]) > 0.05, "does not start at the river above"), (row["gap_below_m"] > 0.02, "stops above the river below"), (row["points_in_rock"], "runs into the rock")):
        if bad:
            problems.append({"kind": "broken_fall", "about": q["id"], "say": f"the waterfall {q['id']} {what}", "at": [round(float(v), 2) for v in q["at"]]})
    return row


def op_water_check(args):
    world = _world(args)
    f = Flow(world)
    problems, rivers, dams, falls, sinks = [], [], [], [], []
    flow = {w["id"]: w for w in M.waters(f.spec)}
    area = _accumulate(f.down) * f.cell ** 2
    for ident, (w, line, level, s, half) in f.rows.items():
        seen = R.seen(w, flow.values())
        shows = seen if len(seen) == len(level) else np.ones(len(level), bool)
        step = np.diff(level)
        up = step > 1e-3
        steep = -step > np.maximum(1.0 * np.diff(s), 0.05)
        inside = f.land.inside(line[:, 0], line[:, 1])
        bed = f.land.at(f.land.z, line[:, 0], line[:, 1])
        out = inside & shows & (bed > level - 0.01)
        for q in (q for q in w.get("falls", ()) if q["height"]):
            near = np.hypot(*(line - q["at"]).T)
            lip = int(np.where(near[:-1] < 0.5, -step, -np.inf).argmax())  # where it drops, beside the place the fall was cut
            down = np.arange(len(level)) > lip
            steep[lip] &= not near[lip] < 0.5
            out &= ~(down & (near < 3 * f.land.cell))  # behind the falling water
            falls.append(_falling(f, w, q, level, lip, near[lip] < 0.5, problems))
        end = int(np.flatnonzero(inside)[-1]) if inside.any() else 0
        c = [f.cell_at(*q) for q in line[max(0, end - 12):end + 1]]
        row = {"id": ident, "length_m": round(float(s[-1]), 1), "falls_m": round(float(level[0] - level[-1]), 2), "runs_uphill": int(up.sum()), "jumps": int(steep.sum()), "bed_above_water": int(out.sum()),
               "catchment_m2": round(float(area[c].max())), "ends_in": w.get("into") or f.follow(c[-1])[1]}
        rivers.append(row)
        for bad, what in ((up, "runs uphill"), (steep, "drops in a sudden step"), (out, "lies under its own bed")):
            if bad.any():
                i = int(np.flatnonzero(bad)[0])
                problems.append({"kind": what, "about": ident, "say": f"{ident} {what} at {int(bad.sum())} places, first at ({line[i, 0]:.1f}, {line[i, 1]:.1f})", "at": [round(float(v), 2) for v in line[i]]})
    for w in (w for w in flow.values() if w["kind"] == "lake"):
        co = f.mesh(w["id"] + ".lake")
        if co is None:
            continue
        level = float(np.median(co[:, 2]))
        wall = R._sides(None, *w["ends"], None, w["thick"], f.cell, f.x, f.y)
        own = np.flatnonzero((f.body == next(i for i, q in enumerate(f.names) if q["id"] == w["id"])).ravel())
        row = {"id": w["id"], "on": w["river"], "level": round(level, 3), "crest": round(w["crest"], 3), "lake_m2": 0, "volume_m3": 0, "catchment_m2": round(float(w["own"].sum() * w["field"].cell ** 2))}
        if len(own):
            low = (f.z < level) & ~wall
            deep = np.where(low, level - f.z, 0).ravel()[own]
            row.update(lake_m2=round(len(own) * f.cell ** 2), volume_m3=round(float(deep.sum()) * f.cell ** 2), deepest_m=round(float(deep.max()), 2))
            start = own[low.ravel()[own]]
            pool = R._reach(low, int(start[np.argmax(deep[low.ravel()[own]])])) if len(start) else low & False
            rim = np.zeros_like(pool)
            rim[[0, -1]] = rim[:, [0, -1]] = True
            q = w["field"]
            j, i = (np.clip(np.round((v - v0) / q.cell), 0, q.n - 1).astype(int) for v, v0 in ((f.y, q.y0), (f.x, q.x0)))
            past = ~w["own"][j, i] & ((f.x - w["mid"][0]) * w["way"][0] + (f.y - w["mid"][1]) * w["way"][1] > R.toe(w) + 2 * f.cell)
            gap = np.flatnonzero((pool & (rim | past)).ravel())
            if len(gap):
                k = int(gap[0])
                problems.append({"kind": "leaks", "about": w["id"], "say": f"the lake behind {w['id']} is not closed: water at its level would run out near ({f.spot(k)[0]}, {f.spot(k)[1]})", "at": f.spot(k)})
        dams.append(row)
    hollow = f.fill.reshape(f.z.shape) - f.top
    for cells in _groups(hollow > 0.02):
        deep = float(hollow.ravel()[cells].max())
        if deep < SINK:
            continue
        k = int(cells[hollow.ravel()[cells].argmax()])
        why = _reason(f, cells)
        sinks.append({"at": f.spot(k), "deep_m": round(deep, 2), "m2": round(len(cells) * f.cell ** 2, 1), "because": why or "unexplained"})
    sinks.sort(key=lambda q: -q["deep_m"])
    plain = [q for q in sinks if q["because"] == "unexplained"]
    if plain:
        problems.append({"kind": "unexplained_sink", "about": "ground", "at": plain[0]["at"],
                         "say": f"{len(plain)} hollows where water would stand and nothing says why, the deepest {plain[0]['deep_m']} m at ({plain[0]['at'][0]}, {plain[0]['at'][1]}). ground.erosion drains them; a pond fills one"})
    out = {"world": world, "ok": not problems, "rivers": rivers, "falls": falls, "dams": dams, "ponds": [w["id"] for w in flow.values() if w["kind"] == "pond"], "sinks": sinks[:40], "unexplained_sinks": len(plain), "problems": problems[:40]}
    if args.get("from"):
        rows = args["from"]
        if not isinstance(rows, list) or not 1 <= len(rows) <= 32:
            raise OpError("from lists 1 to 32 places, each [x, y]")
        out["water_from"] = []
        for q in rows:
            q = SPRINGS.check("at", q, "from", {}) or [math.inf, 0]
            if not f.land.inside(*q):
                raise OpError(f"from: {q} lies outside the ground")
            through, ends, k = f.follow(f.cell_at(*q))
            out["water_from"].append({"from": q, "through": through, "ends": ends, "at": f.spot(k)})
    if problems:
        out["warnings"] = [p["say"] for p in problems[:8]]
    return out


def _world(args):
    if args.get("world"):
        return _name(args, "world")
    have = [c.name for c in bpy.data.collections if c.get(E.BOOK)]
    if len(have) != 1:
        raise OpError(f"world must say which: {', '.join(have)}" if have else "there is no editable world here; make one with world_apply")
    return have[0]


OPS = {"water_check": op_water_check}
