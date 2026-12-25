"""People on foot in an editable world, as one of its lists.

A group of people is two things in the file: the ways (one line for each, with where the feet are at every moment of a
round) and the figure all of them wear. A modifier on the ways draws them from the time alone: it bends the knees so that
each foot is where the table says, swings the arms against the legs, and gives everybody their own hair, clothes and bag."""

import math
from fractions import Fraction

import bpy
import numpy as np
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

from . import editable_math as M
from . import ops_editable as E
from . import ops_fauna as F
from . import ops_traffic as V
from . import ops_worlds as W
from . import people_build as B
from . import people_math as P
from . import people_steps as G
from . import route_math as R
from . import traffic_math as T
from .ops import OpError
from .ops_water import _Kit

VERSION = 1
MOST = 150
POINTS = 400_000  # of all ways of a group together
ALIKE = 0.05  # two whose feet are never further apart than this step in time
FEET = ("foot_l", "foot_r", "ball_l", "ball_r")
TABLE = (*FEET, "faces", "holds")
E.EXTRA.update({k: ("FLOAT_VECTOR", "vector") for k in (*TABLE, "legs", "arms", "wear")})
E.TIMES += TABLE


class _People(_Kit):
    name = "people"
    plants = False
    default = {"on": None, "count": 12, "height": 1.7, "speed": None, "round": None, "together": 0.3, "queue": None}
    rules = {"on": "names", "count": "count", "height": (0.3, 30), "speed": (0.2, 20), "round": (30, 600), "together": (0, 1), "queue": "queue"}

    def check(self, k, v, label, item):
        want = self.rules.get(k)
        if v is None or not isinstance(want, str):
            return super().check(k, v, label, item)
        if want == "count":
            if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= MOST:
                raise OpError(f"{label}.count must be a whole number from 0 to {MOST}")
            return v
        if want == "queue":
            if not isinstance(v, dict) or not {"at", "to"} <= set(v) <= {"at", "to", "count"}:
                raise OpError(f"{label}.queue takes at (where the first one stands), to (a place the others stand towards) and count")
            at, to = ([self._num(q, -20000, 20000, f"{label}.queue.{j}") for q in v[j]] if isinstance(v[j], list) and len(v[j]) == 2 else None for j in ("at", "to"))
            if at is None or to is None:
                raise OpError(f"{label}.queue.at and to must be [x, y]")
            n = v.get("count", 5)
            if isinstance(n, bool) or not isinstance(n, int) or not 2 <= n <= 30:
                raise OpError(f"{label}.queue.count must be a whole number from 2 to 30")
            if math.dist(at, to) < 0.1:
                raise OpError(f"{label}.queue.to must be another place than at")
            return {"at": at, "to": to, "count": n}
        if not isinstance(v, list) or not 1 <= len(v) <= 32 or not all(isinstance(q, str) and 0 < len(q) <= 63 for q in v):
            raise OpError(f"{label}.on lists 1 to 32 ids of routes")
        return list(dict.fromkeys(v))

    def whole(self, item, label, spec):
        if not spec["size"]:
            raise OpError(f"{label} needs ground: give the world a size")
        if not item["count"] and not item["queue"]:
            raise OpError(f"{label} has nobody: give it a count or a queue")
        half = spec["size"] / 2
        if item["queue"] and max(abs(v - c) for v, c in zip(item["queue"]["at"], spec["center"])) > half:
            raise OpError(f"{label}.queue.at lies outside the ground, which reaches {half:g} m from {spec['center']}")

    def home(self, spec, ident):
        own = ident.split(".")[0]
        return own if any(own == a["id"] for a in spec["people"]) else None

    def aside(self, spec, ident):
        own, _, what = ident.partition(".")
        return own if what == "body" and any(own == a["id"] for a in spec["people"]) else None

    def parts(self, spec):
        out = []
        for a in spec["people"]:
            out.append((f"{a['id']}.body", M.digest("person", B.VERSION), B.person, f"{a['id']} figure"))
            out.append((f"{a['id']}.ways", M.digest("people", VERSION, a), None, a["id"]))
        return out

    # ------------------------------------------------------------ after the paths and the cars have their place

    def after(self, p, old, there, clash):
        spec = p.spec
        was = {a["id"]: a for a in (old or {}).get("people", [])}
        taken, before = None, None
        for a in spec["people"]:
            part = next((q for q in p.parts if q.id == f"{a['id']}.ways"), None)
            paths = self._paths(p, a, was.get(a["id"]))
            cars, kerbs, laps = _cars(p, spec, paths, there)
            seconds = _round(a, laps, before)
            if before and seconds != before[1]:
                raise OpError(f"people[{a['id']}] repeat after {seconds:g} s and people[{before[0]}] after {before[1]:g} s, so they could run into each other: give both the same round")
            floor = {q["id"]: _Ground(p, q, a, there) for q in paths}
            key = M.digest("people", VERSION, P.VERSION, G.VERSION, spec["seed"], a, seconds, [[q["id"], q["line"].tolist(), q["half"]] for q in paths], [f.key for f in floor.values()], cars["key"], taken if taken is not None else 0)
            got = E._once(key, lambda: _walk(spec, a, paths, floor, seconds, cars, kerbs, taken))
            if not got["n"]:
                clash(f"people:{a['id']}", "no_room", f"nobody can walk on {', '.join(q['id'] for q in paths) or 'any path'}: {got['why'] or 'there is no trail; make one with routes'}", [], [a["id"]])
            elif got["n"] < got["asked"]:
                p.notes.append(f"{got['n']} of {got['asked']} {a['id']} have room: {got['why']}. A wider or longer path, or a longer round, takes more")
            if part is not None:
                part.make = lambda got=got: got["made"]
                part.key = M.digest(*(got["made"][k] for k in ("co", *TABLE, "own")), seconds, part.id, B.VERSION)
            at = _as_moved(p, part, there.get(f"{a['id']}.ways", [None])[0], got["at"], seconds)
            if at is not None:
                taken = at if taken is None else np.concatenate([taken, at])
            if got["n"] or at is not None:
                before = before or (a["id"], seconds)

    @staticmethod
    def _paths(p, a, before):
        ways, spec = R.found(p.spec), p.spec
        known, driven = {r["id"] for r in spec["routes"]}, {}
        for c in spec["traffic"]:
            for k in c["on"] or [k for k, q in ways.items() if q["r"]["kind"] != "trail" and T.lanes(q, c["size"])]:
                driven[k] = c["id"]
        label, gone, out = f"people[{a['id']}].on", [], []
        k0 = a["height"] / 1.75
        for k in a["on"] or [k for k, q in ways.items() if q["r"]["kind"] == "trail" and k not in driven and q["half"] >= 0.4 * k0]:
            q = ways.get(k)
            if q is None:
                if k not in known and not (before and before["on"] and k in before["on"]):
                    raise OpError(f"{label}: there is no route {k!r}. There {'is' if len(known) == 1 else 'are'}: {', '.join(sorted(known)) or 'none; make one with routes'}")
                gone.append(k)
                continue
            if k in driven:
                raise OpError(f"{label}: {driven[k]} drive on {k}. Give the people a trail beside it; they cross a road where their trail does")
            out.append({"id": k, "line": q["line"], "s": q["s"], "z": R.decks(spec, q), "half": q["half"]})
        if gone:
            p.notes.append(f"{', '.join(gone)}, where {a['id']} walked, {'is' if len(gone) == 1 else 'are'} not there any more{'; they use the other paths' if out else ''}")
        return out

    def finish(self, p, there):
        for a in p.spec["people"]:
            o, body = (there.get(f"{a['id']}.{k}", [None])[0] for k in ("ways", "body"))
            part = next(q for q in p.parts if q.id == f"{a['id']}.ways")
            if o is None or o.type != "MESH" or E._values(o.data, "own", "vector", 3) is None:
                continue
            each = F.each_of(p, o, part.id)
            made = part.made if part.made is not None else part.make and part.make()
            same = made and len(made["co"]) == len(o.data.vertices)
            round_ = made["round"] if same else F._setting(next(m for m in o.modifiers if m.type == "NODES"), "Round")
            F.fit(p, o, _group(p), {"Body": body, "Points in a way": each, "Round": float(round_)}, "People")
            F.note(p, o, each, body)

    def state_of(self, spec, there):
        rows = []
        for a in spec["people"]:
            o = there.get(f"{a['id']}.ways", [None])[0]
            got = _read(o) if o is not None and o.type == "MESH" else None
            rows.append({"id": a["id"], "asked": a["count"] + (a["queue"] or {}).get("count", 0), **(_measure(o, got) if got else {"count": 0})})
        return rows


def _as_moved(p, part, o, at, seconds):
    """Where a list walks, for the next one to keep clear of: as the artist left it, if that is what stays."""
    if part is None or o is None or o.type != "MESH" or not E.stays(p, part, o) or E._now(o, part.kind)["shape"] == p.book["parts"][part.id]["base"]["shape"]:
        return at
    got = _read(o)
    return at if got is None else np.stack([G._resample(q[:-1, :2], round(seconds * P.RATE)) for q in got["co"]])


def _round(a, laps, before):
    """Seconds until all of it repeats: a whole number of the rounds of the cars they look out for."""
    each = Fraction(1)
    for v in laps.values():
        v = Fraction(v).limit_denominator(1000)
        each = Fraction(math.lcm(each.numerator, v.numerator), math.gcd(each.denominator, v.denominator)) if each != 1 else v
    each = float(each)
    fits = lambda v: abs(v / each - round(v / each)) * each < 2e-3
    if a["round"]:
        if not fits(a["round"]):
            raise OpError(f"people[{a['id']}].round must be a multiple of {each:g} s, because {' and '.join(laps)} repeat{'s' if len(laps) == 1 else ''} after that and the people look out for the cars")
        return a["round"]
    if each > 600:
        raise OpError(f"people[{a['id']}] cross the ways of {' and '.join(laps)}, which repeat together only after {each:g} s: give those the same round")
    if before and fits(before[1]):
        return before[1]
    return float(each * math.ceil(120 / each)) if each * math.ceil(120 / each) <= 600 else float(each)


# ---------------------------------------------------------------- cars they look out for

def _cars(p, spec, paths, there):
    """The cars whose roads these paths cross, at every moment of their round; where along each path the roads lie; and the rounds."""
    kerbs, laps, tables, keys = {}, {}, [], []
    ways = R.found(spec)
    for c in spec["traffic"]:
        roads = [ways[k] for k in c["on"] or [k for k, q in ways.items() if q["r"]["kind"] != "trail" and T.lanes(q, c["size"])] if k in ways]
        meets = False
        for q in paths:
            for r in roads:
                d = np.linalg.norm(q["line"][:, None] - r["line"][None], axis=-1).min(1)
                near = d < r["half"] + 0.3 + (r["s"][-1] / max(len(r["line"]) - 1, 1)) / 2
                edge = np.flatnonzero(np.diff(np.r_[0, near.astype(int), 0]))
                for i, j in zip(edge[::2], edge[1::2]):
                    kerbs.setdefault(q["id"], []).append((float(q["s"][i]), float(q["s"][j - 1])))
                    meets = True
        if not meets:
            continue
        part = next((q for q in p.parts if q.id == f"{c['id']}.ways"), None)
        o = there.get(f"{c['id']}.ways", [None])[0]
        got = _read_cars(o) if part is not None and E.stays(p, part, o) else None
        m = part.make() if part is not None and part.make is not None and (got is None or part.key != p.book["parts"][part.id]["key"]) else None
        if got is not None and m is not None and got["co"].size == m["co"].size:
            got["round"] = m["round"]  # they keep their ways and get the new time
        if got is None and m is not None:
            if len(m["co"]):
                got = {"round": m["round"], **{k: m[k].reshape(-1, m["each"], 3).astype(np.float32).astype(float) for k in ("co", "drives", "trails", "own")}}
        if got is None:
            continue
        laps[c["id"]] = got["round"]
        keys.append(M.digest(got["round"], *(np.asarray(got[k], np.float32) for k in ("co", "drives", "trails", "own"))))  # as they are, also after a hand edit
        tables.append((c["size"], got))
    for k, v in kerbs.items():
        out = []
        for lo, hi in sorted(v):
            if out and lo < out[-1][1] + 2.5:
                out[-1] = (out[-1][0], max(hi, out[-1][1]))
            else:
                out.append((lo, hi))
        kerbs[k] = out
    return {"key": M.digest(keys, kerbs), "tables": tables}, kerbs, laps


def _read_cars(o):
    got = V._read(o) if o.type == "MESH" else None
    m = next((m for m in o.modifiers if m.type == "NODES"), None)
    return {"round": F._setting(m, "Round"), **got} if got and m is not None else None


def _where(tables, seconds):
    """Middle and direction of every car at each moment; one that is not on the road is far away."""
    out, size = [], (0.0, 0.0)
    n = round(seconds * P.RATE)
    t = np.arange(n) * (seconds / n)
    for long, got in tables:
        size = max(size[0], long), max(size[1], T.WIDE * long)
        n = got["co"].shape[1] - 1
        u = t / got["round"] % 1 * n
        i = np.minimum(u.astype(int), n - 1)
        for co, own, d, trail in zip(got["co"], got["own"], got["drives"], got["trails"]):
            run = d[i, 0] + (d[i + 1, 0] - d[i, 0]) * (u - i)
            mid, way = T.boxes(co, co[:, :2] + trail[:, :2], float(own[0, 0]), run - T.AXLES / 2 * long, long)
            mid = np.where((np.minimum(d[i, 1], d[i + 1, 1]) > 0.5)[:, None], mid, 1e6)
            out.append(np.stack([mid, way], 1))
    return out, size


# ---------------------------------------------------------------- heights

class _Ground:
    """How high one stands along a path: its surface and its bridges, and the land beside them. Kept in small tiles."""
    CELL, SIDE = 0.125, 32

    def __init__(self, p, q, a, there):
        self.land, co, tri, n = p.land, [], [], 0
        self.wide = q["half"] + 0.5
        ways = R.found(p.spec)
        spans = {w for _a, _b, w in ways[q["id"]]["spans"] if w != "new"}
        mid = [(np.asarray(v)[:-1] + np.asarray(v)[1:]) / 2 for v in (q["line"][:, 0], q["line"][:, 1])]
        long = np.linalg.norm(np.diff(q["line"][:, :2], axis=0), axis=1).max(initial=0)
        for part in p.parts:
            own, _, what = part.id.partition(".")
            if own in ways and (what == "surface" or what.endswith(".deck")) or own in spans and part.id.endswith(".deck"):
                got = F._shape(p, part, there)
                if got is None or not len(got[1]):
                    continue
                c, t = np.asarray(got[0], float), np.asarray(got[1])
                if own != q["id"]:  # another road: only where this path crosses it
                    lo, hi = c[t][..., :2].min(1), c[t][..., :2].max(1)
                    close = np.zeros(len(t), bool)
                    r = self.wide + 0.6 + long / 2
                    for x, y in zip(*mid):
                        close |= (lo[:, 0] < x + r) & (hi[:, 0] > x - r) & (lo[:, 1] < y + r) & (hi[:, 1] > y - r)
                    t = t[close]
                    if not len(t):
                        continue
                    used, t = np.unique(t, return_inverse=True)
                    c, t = c[used], t.reshape(-1, 3)
                co.append(c), tri.append(t + n)
                n += len(c)
        self.co, self.tri, self.q = co, tri, q
        self.key = M.digest(*co, *tri, q["z"], p.land.z, [p.land.x0, p.land.y0, p.land.cell])
        self.tiles = None

    def _lay(self):
        self.tree, self.tiles, self.at = None, {}, np.zeros((0, self.SIDE + 1, self.SIDE + 1))
        if not self.co:
            return
        tree = self.tree = BVHTree.FromPolygons(np.vstack(self.co).tolist(), np.vstack(self.tri).tolist())
        q, step = self.q, self.CELL * self.SIDE
        s = np.arange(0, q["s"][-1], 1.0)
        line = np.column_stack([np.interp(s, q["s"], v) for v in (*q["line"].T[:2], q["z"])])
        near = KDTree(len(line))
        for i, v in enumerate(line):
            near.insert((v[0], v[1], 0), i)
        near.balance()
        want = set()
        for dx in np.arange(-self.wide, self.wide + step, step / 2):
            for dy in np.arange(-self.wide, self.wide + step, step / 2):
                want |= set(map(tuple, np.floor((line[:, :2] + [min(dx, self.wide), min(dy, self.wide)]) / step).astype(int).tolist()))
        rows = []
        k = np.arange(self.SIDE + 1) * self.CELL
        for i, j in sorted(want):
            x, y = np.meshgrid(i * step + k, j * step + k, indexing="ij")
            z = self.land.at(self.land.z, x.ravel(), y.ravel()).astype(float)
            for m, (a, b) in enumerate(zip(x.ravel().tolist(), y.ravel().tolist())):
                _p, i0, d = near.find((a, b, 0))
                if d < self.wide + 0.6:
                    top = line[i0, 2]
                    z[m] = _top(tree, a, b, top, z[m])
            self.tiles[i, j] = len(rows)
            rows.append(z.reshape(x.shape))
        self.at = np.array(rows)
        lo = np.array(list(self.tiles)).min(0)
        size = np.array(list(self.tiles)).max(0) - lo + 1
        self.lo, self.map = lo, np.full(size, -1)
        for (i, j), n in self.tiles.items():
            self.map[i - lo[0], j - lo[1]] = n

    def __call__(self, xy):
        if self.tiles is None:
            self._lay()
        xy = np.asarray(xy, float)
        if not self.tiles:
            return self.land.at(self.land.z, xy[:, 0], xy[:, 1]).astype(float)
        u = xy / (self.CELL * self.SIDE)
        t = np.floor(u).astype(int)
        i = t - self.lo
        inside = ((i >= 0) & (i < self.map.shape)).all(1)
        n = np.where(inside, self.map[tuple(np.clip(i, 0, np.array(self.map.shape) - 1).T)], -1)
        c = (u - t) * self.SIDE
        k = np.minimum(c.astype(int), self.SIDE - 1)
        f = c - k
        g = self.at[np.maximum(n, 0)[:, None], k[:, :1] + [0, 0, 1, 1], k[:, 1:] + [0, 1, 0, 1]]
        z = (g * np.column_stack([(1 - f[:, 0]) * (1 - f[:, 1]), (1 - f[:, 0]) * f[:, 1], f[:, 0] * (1 - f[:, 1]), f[:, 0] * f[:, 1]])).sum(1)
        out = n < 0
        if out.any():
            z[out] = self.land.at(self.land.z, xy[out, 0], xy[out, 1])
        return z


    def exact(self, xy):
        """The same without the blur of the tiles, which hides the edge of a kerb."""
        z, xy = self(xy), np.asarray(xy, float)
        if self.tree is not None:
            land = self.land.at(self.land.z, xy[:, 0], xy[:, 1])
            z = np.array([_top(self.tree, x, y, about, low) for (x, y), about, low in zip(xy.tolist(), z.tolist(), land.tolist())])
        return z


def _top(tree, x, y, about, low):
    """The height of what one stands on there, near a height it is known to be about, or low where there is only land."""
    hit = [h.z for h in (tree.ray_cast((x + a, y + b, about + 1.2), (0, 0, -1), 2.6)[0] for a, b in ((-0.03, -0.02), (0.04, 0.03))) if h is not None]  # a sole bridges the gap between two planks
    top = max(hit, default=low)
    return low if top < low < top + 0.25 else top  # gravel that fades lies just under the earth; a hill far above is not stood on


# ---------------------------------------------------------------- the ways

def _walk(spec, a, paths, floor, seconds, cars, kerbs, taken):
    k = a["height"] / 1.75
    asked = a["count"] + (a["queue"]["count"] if a["queue"] else 0)
    empty = {"n": 0, "asked": asked, "at": None, "made": _ways([], seconds)}
    if not paths:
        return {**empty, "why": ""}
    if a["count"] * seconds * G.RATE > POINTS:
        raise OpError(f"people[{a['id']}]: {a['count']} people with a round of {seconds:g} s are too much to keep; at most {int(POINTS / seconds / G.RATE)} with this round")
    queues = []
    if a["queue"]:
        q = a["queue"]
        way = min(paths, key=lambda w: np.linalg.norm(w["line"] - q["at"], axis=1).min())
        queues = [{"said": f"[{q['at'][0]:g}, {q['at'][1]:g}]", "at": [v / k for v in q["at"]], "to": [v / k for v in q["to"]], "way": way["id"], "count": q["count"]}]
    where, size = _where(cars["tables"], seconds)
    seed = M.stream_key(spec["seed"], a["id"], "walk") % 2 ** 31
    # solved as if they were 1.75 m tall in a world as much smaller or larger
    got = P.plan([{"id": w["id"], "line": w["line"] / k, "half": w["half"] / k} for w in paths], seed, a["count"], (a["speed"] or 1.3) / k, seconds, a["together"], queues, [c * [[[1 / k], [1]]] for c in where], (size[0] / k, size[1] / k),
                 {i: [(lo / k, hi / k) for lo, hi in v] for i, v in kerbs.items()}, None if taken is None else taken / k)
    if not got["n"]:
        return {**empty, "why": got["why"]}
    at = got["at"] * k
    return {"n": got["n"], "asked": asked, "why": got["why"], "at": at, "made": _ways(_feet(at, got["group"], got["on"], floor, k, seconds, seed), seconds)}


def _feet(at, group, on, floor, k, seconds, seed):
    """The steps of everybody, how tall they are, what tells them apart and the friend beside them. No two step in time."""
    rng = np.random.default_rng([seed, 11])
    kin, rows, seen = rng.random(), [], []
    mates = _beside(np.asarray(group), at)
    for i in range(len(at)):
        tall, first = k * float(np.clip(rng.normal(1.0, 0.045), 0.9, 1.1)), int(rng.integers(2))
        for turn in range(6):  # with the other foot first, then a little smaller, with shorter steps
            size = tall * (1 - 0.02 * (turn // 2))
            r = G.steps(at[i], seconds, size, floor[on[i]], first=(first + turn) % 2)
            ahead = _stride(r["ankle"][:, 1] - r["ankle"][:, 0], np.cos(r["yaw"]), np.sin(r["yaw"]), size)
            if all(np.abs(ahead - v).max() >= ALIKE for v in seen):
                break
        seen.append(ahead)
        own = (kin + i * 0.6180339887) % 1
        while mates[i] is not None and int(own * 11.9 % 1 * 4) == 1:  # who holds a phone out would have the hand in a friend's back
            own = (own + 0.021) % 1
        rows.append((r, size, own, mates[i]))
    return rows


def _stride(d, c, s, tall):
    """How far the right foot is ahead of the left at each moment, for somebody 1.75 m tall."""
    return (d[..., 0] * c + d[..., 1] * s) / tall


def _beside(group, at):
    """For each the place of a friend who walks along, or None."""
    out = []
    for i, g in enumerate(group):
        same = [j for j in np.flatnonzero(group == g) if j != i] if g >= 0 else []
        out.append(at[min(same, key=lambda j: abs(j - i))] if same else None)
    return out


def _ways(rows, seconds):
    n = len(rows[0][0]["root"]) if rows else 0
    out = {"loops": np.zeros(0, np.int32), "sizes": np.zeros(0, np.int32), "slot": np.zeros(0, np.int32), "mats": [], "smooth": False, "at": [0.0, 0.0, 0.0], "each": n, "round": seconds}
    cols = {k: [] for k in ("co", *TABLE, "own")}
    for r, tall, kin, mate in rows:
        root = r["root"]
        cols["co"].append(root)
        for j, side in enumerate("lr"):
            cols[f"foot_{side}"].append(r["ankle"][:, j] - root)
            cols[f"ball_{side}"].append(G.sole(r, j, tall, "ball") - root)
        c, s = np.cos(r["yaw"]), np.sin(r["yaw"])
        cols["faces"].append(np.column_stack([c, s, r["hips"]]))
        cols["holds"].append(np.column_stack([r["still"], r["flex"]]))
        side = np.zeros(n)
        if mate is not None:
            to = G._resample(mate, n - 1)
            to = np.concatenate([to, to[:1]]) - root[:, :2]
            side = np.clip((to[:, 0] * s - to[:, 1] * c) / (0.6 * P.BESIDE * tall), -1, 1)
        cols["own"].append(np.column_stack([np.full(n, kin), np.full(n, tall), side]))
    for k, v in cols.items():
        out[k] = np.vstack(v).astype(np.float32) if v else np.zeros((0, 3), np.float32)
    k = np.arange(len(out["co"]))
    k = k[(k + 1) % n != 0] if n else k
    out["edges"] = np.column_stack([k, k + 1]).astype(np.int32)
    return out


def _read(o):
    me = o.data
    own, each = E._values(me, "own", "vector", 3), int(o.get("bgmcp_each", 0))
    if own is None or not each or not len(me.vertices) or len(me.vertices) % each:
        return None
    m = np.array(o.matrix_world)
    shape = (-1, each, 3)
    co = E._co(me).reshape(-1, 3).astype(float) @ m[:3, :3].T + m[:3, 3]
    return {"co": co.reshape(shape), "own": own.reshape(shape), **{k: E._values(me, k, "vector", 3).reshape(shape).astype(float) for k in TABLE}}


def _measure(o, got):
    """What the lines in the file say, bent by hand or not."""
    at, n = got["co"][:, :-1, :2], len(got["co"])
    seconds = F._setting(next(m for m in o.modifiers if m.type == "NODES"), "Round")
    c, s = got["faces"][:, ::3, 0], got["faces"][:, ::3, 1]
    ahead = _stride((got["foot_r"] - got["foot_l"])[:, ::3], c, s, got["own"][:, ::3, 1])
    alike = [(i, j) for i in range(n) for j in range(i) if np.abs(ahead[i] - ahead[j]).max() < ALIKE]
    v = np.linalg.norm(np.diff(got["co"][:, :, :2], axis=1), axis=2) * (at.shape[1] / seconds)
    longest = 0
    for row in v < 0.05:
        k = np.flatnonzero(np.diff(np.r_[0, np.r_[row, row].astype(int), 0]))
        longest = max(longest, int((k[1::2] - k[::2]).max(initial=0)))
    return {"count": n, "round_s": round(float(seconds), 1), "closest_m": round(P.closest(at), 2) if n > 1 else None, "longest_stand_s": round(min(longest, v.shape[1]) * seconds / at.shape[1], 1),
            "never_move": int((v.max(1) < 0.05).sum()), "same_steps": len(alike), "walked_m": [round(float(q.sum() * seconds / at.shape[1]), 1) for q in v][:40]}


# ---------------------------------------------------------------- drawing them

GROUP = 1


def _group(p):
    """The node group that draws the people, one for this world."""
    nt, q = V._tree(p, "people", "people", (("Body", "NodeSocketObject", None), ("Points in a way", "NodeSocketInt", 2), ("Round", "NodeSocketFloat", 120.0)))
    if q is None:
        return nt
    gin, gout = nt.nodes.new("NodeGroupInput"), nt.nodes.new("NodeGroupOutput")
    ways, each, round_ = gin.outputs["Geometry"], gin.outputs["Points in a way"], gin.outputs["Round"]
    index = q.node("GeometryNodeInputIndex").outputs[0]
    clock = q.node("GeometryNodeInputSceneTime").outputs["Seconds"]
    place = q.node("GeometryNodeInputPosition").outputs[0]
    Z = (0.0, 0.0, 1.0)

    def sample(geometry, value, at, kind="FLOAT_VECTOR"):
        nd = q.node("GeometryNodeSampleIndex", {"Geometry": geometry}, data_type=kind, domain="POINT")
        nt.links.new(value, next(s for s in nd.inputs if s.enabled and s.name == "Value"))
        nt.links.new(at, nd.inputs["Index"])
        return next(o for o in nd.outputs if o.enabled)

    def keep(geometry, name, value, kind="FLOAT_VECTOR"):
        return q.node("GeometryNodeStoreNamedAttribute", {"Geometry": geometry, "Name": name, "Value": value}, data_type=kind, domain="POINT").outputs[0]
    add, scale, sub, unit, cross = lambda a, b: q.v("ADD", a, b), lambda a, b: q.v("SCALE", a, b), lambda a, b: q.v("SUBTRACT", a, b), lambda a: q.v("NORMALIZE", a), lambda a, b: q.v("CROSS_PRODUCT", a, b)
    dot = lambda a, b: q.v("DOT_PRODUCT", a, b)
    turned = lambda a, b, angle: add(scale(a, q.m("COSINE", angle)), scale(b, q.m("SINE", angle)))
    fract = lambda v, k: q.m("FRACT", q.m("MULTIPLY", v, k))

    # ---- everybody: what the table says now
    steps = q.m("SUBTRACT", each, 1.0)
    count = q.m("FLOOR", q.m("DIVIDE", q.node("GeometryNodeAttributeDomainSize", {"Geometry": ways}, component="MESH").outputs["Point Count"], each))
    u = q.m("MULTIPLY", q.m("FLOORED_MODULO", q.m("DIVIDE", clock, round_), 1.0), steps)
    i = q.m("MINIMUM", q.m("FLOOR", u), q.m("SUBTRACT", steps, 1.0))
    f = q.m("SUBTRACT", u, i)
    first = q.m("MULTIPLY", index, each)
    row = [q.m("ADD", first, k) for k in (q.m("FLOORED_MODULO", q.m("SUBTRACT", i, 1.0), steps), i, q.m("ADD", i, 1.0), q.m("FLOORED_MODULO", q.m("ADD", i, 2.0), steps))]
    f2, f3 = q.m("MULTIPLY", f, f), q.m("MULTIPLY", q.m("MULTIPLY", f, f), f)
    ease = q.m("SUBTRACT", q.m("MULTIPLY", f2, 3.0), q.m("MULTIPLY", f3, 2.0))
    into, outof = q.m("ADD", q.m("SUBTRACT", f3, q.m("MULTIPLY", f2, 2.0)), f), q.m("SUBTRACT", f3, f2)

    def now(value):
        """A smooth curve through the kept moments that never swings past them, so what stands stays."""
        a, b, c, d = (sample(ways, value, k) for k in row)
        x, y, z = sub(b, a), sub(c, b), sub(d, c)
        slope = lambda m, n: q.v("DIVIDE", scale(q.v("MAXIMUM", q.v("MULTIPLY", m, n), (0.0, 0.0, 0.0)), 2.0), add(m, n))
        return add(add(b, scale(y, ease)), add(scale(slope(x, y), into), scale(slope(y, z), outof)))
    crowd = q.node("GeometryNodePoints", {"Count": count}).outputs[0]
    faces, holds, own = now(q.named("faces")), now(q.named("holds")), now(q.named("own"))
    feet = [now(add(place, q.named(k))) for k in FEET]
    for name, value in (("root", now(place)), ("faces", faces), ("holds", holds), ("own", own), *zip(FEET, feet)):
        crowd = keep(crowd, name, value)

    # ---- everybody: hips, chest and head
    cx, sx, high = q.apart(q.named("faces"))
    still, _, _ = q.apart(q.named("holds"))
    kin, tall, mate = q.apart(q.named("own"))
    go = q.m("SUBTRACT", 1.0, still)
    front = unit(q.join(cx, sx, 0.0))
    left = cross(Z, front)
    lf, rf = q.named("foot_l"), q.named("foot_r")
    apart = q.m("DIVIDE", dot(sub(rf, lf), front), q.m("MULTIPLY", tall, 2.0))  # right foot ahead of the left, half of it
    slow = lambda every, k: q.sin(q.m("ADD", q.m("MULTIPLY", q.m("DIVIDE", clock, round_), q.m("MAXIMUM", q.m("ROUND", q.m("DIVIDE", round_, every)), 1.0)), q.m("MULTIPLY", kin, k)))
    lift = q.m("MINIMUM", q.m("MAXIMUM", q.m("DIVIDE", dot(sub(rf, lf), Z), tall), -0.12), 0.12)
    turn = q.m("MULTIPLY", apart, 0.28)
    pf = turned(front, left, turn)
    pr = scale(cross(Z, pf), -1.0)
    pr = unit(add(pr, scale(Z, q.m("MULTIPLY", q.m("MULTIPLY", lift, go), -0.55))))  # the hip sinks on the side whose foot is up
    middle = add(add(q.named("root"), scale(Z, high)), scale(left, q.m("MULTIPLY", q.m("MULTIPLY", slow(11.0, 17.0), 0.016), q.m("MULTIPLY", still, tall))))
    lean = q.m("MULTIPLY_ADD", go, 0.045, 0.01)
    cf = turned(front, left, q.m("MULTIPLY_ADD", apart, -0.3, q.m("MULTIPLY", q.m("MULTIPLY", slow(13.0, 5.0), 0.07), still)))
    cr = scale(cross(Z, cf), -1.0)
    cf = turned(cf, scale(Z, -1.0), lean)
    cu = cross(cr, cf)
    waist = add(middle, scale(cross(pr, pf), q.m("MULTIPLY", tall, 1.05 - B.HIP)))
    neck = add(waist, scale(cu, q.m("MULTIPLY", tall, B.NECK - 1.05)))
    pose = q.m("FLOOR", q.m("MULTIPLY", fract(kin, 11.9), 4.0))
    phone = q.m("COMPARE", pose, 1.0, 0.1)
    chat = q.m("MULTIPLY", mate, q.m("MULTIPLY", q.m("MAXIMUM", slow(9.0, 3.0), 0.0), -0.65))
    look = q.m("ADD", chat, q.m("MULTIPLY", q.m("MULTIPLY", slow(7.0, 29.0), q.m("MULTIPLY_ADD", still, 0.3, 0.1)), q.m("SUBTRACT", 1.0, q.m("MULTIPLY", phone, still))))
    hf = turned(front, left, look)
    hr = scale(cross(Z, hf), -1.0)
    hf = turned(hf, scale(Z, -1.0), q.m("MULTIPLY_ADD", q.m("MULTIPLY", phone, still), 0.42, 0.03))
    for name, value in (("po", middle), ("pr", pr), ("pf", pf), ("co", waist), ("cr", cr), ("cf", cf), ("ho", neck), ("hr", hr), ("hf", hf), ("more", q.join(apart, pose, 0.0))):
        crowd = keep(crowd, name, value)

    # ---- every side of everybody: 2 k is the left one, 2 k + 1 the right one
    limbs = q.node("GeometryNodePoints", {"Count": q.m("MULTIPLY", count, 2.0)}).outputs[0]
    who = q.m("FLOOR", q.m("MULTIPLY_ADD", index, 0.5, 0.125))
    right = q.m("SUBTRACT", index, q.m("MULTIPLY", who, 2.0))
    out = q.m("MULTIPLY_ADD", right, 2.0, -1.0)  # 1 right, -1 left
    of = lambda name: sample(crowd, q.named(name), who)
    kin, tall, _ = q.apart(of("own"))
    still, bend_l, bend_r = q.apart(of("holds"))
    pr, pf, cr, cf = (of(k) for k in ("pr", "pf", "cr", "cf"))
    ankle, ball = q.mix(right, of("foot_l"), of("foot_r")), q.mix(right, of("ball_l"), of("ball_r"))
    toe = sub(ball, ankle)
    fr = unit(cross(toe, Z))
    toe, tilt = unit(toe), math.atan2(G.ANKLE, G.REACH)
    ff = add(scale(toe, math.cos(tilt)), scale(cross(fr, toe), math.sin(tilt)))

    def bone(a, b, pole):
        """The frame of a bone that hangs from a to b: its right and its front."""
        up = unit(sub(a, b))
        r = unit(cross(pole, up))
        return r, cross(up, r)

    def joint(a, b, one, two, pole):
        """Where the knee is between hip and ankle."""
        v = sub(b, a)
        far = q.m("MINIMUM", q.v("LENGTH", v), q.m("MULTIPLY", q.m("ADD", one, two), 0.9995))
        e = unit(v)
        x = q.m("DIVIDE", q.m("ADD", q.m("MULTIPLY", far, far), q.m("SUBTRACT", q.m("MULTIPLY", one, one), q.m("MULTIPLY", two, two))), q.m("MULTIPLY", far, 2.0))
        h = q.m("SQRT", q.m("MAXIMUM", q.m("SUBTRACT", q.m("MULTIPLY", one, one), q.m("MULTIPLY", x, x)), 0.0))
        return add(add(a, scale(e, x)), scale(unit(sub(pole, scale(e, dot(pole, e)))), h))
    hip = add(of("po"), scale(pr, q.m("MULTIPLY", out, q.m("MULTIPLY", tall, G.HIP))))
    pole = unit(add(pf, ff))
    knee = joint(hip, ankle, q.m("MULTIPLY", tall, G.THIGH), q.m("MULTIPLY", tall, G.SHIN), pole)
    thigh, shin = bone(hip, knee, pole), bone(knee, ankle, pole)
    apart, pose, _ = q.apart(of("more"))
    swing = q.m("MULTIPLY", apart, q.m("MULTIPLY", out, -1.0))  # an arm goes with the other side's leg
    is_ = lambda n: q.m("COMPARE", pose, float(n), 0.1)
    phone, joined, pocket = q.m("MULTIPLY", is_(1), right), is_(2), is_(3)

    def held(walk, hang, *poses):
        rest = q.m("ADD", q.m("ADD", hang, q.m("MULTIPLY", phone, poses[0] - hang)), q.m("ADD", q.m("MULTIPLY", joined, poses[1] - hang), q.m("MULTIPLY", pocket, poses[2] - hang)))
        return q.blend(still, walk, rest)
    flex = held(q.m("MULTIPLY_ADD", swing, 0.85, -0.05), 0.02, 0.5, 0.12, -0.2)
    spread = held(0.09, 0.09, 0.1, 0.14, 0.3)
    elbow = held(q.m("MULTIPLY_ADD", swing, 0.4, 0.27), 0.18, 1.75, 0.85, 0.75)
    inward = held(0.12, 0.1, 0.3, 0.62, 0.35)
    cu = cross(cr, cf)
    socket = add(of("co"), scale(add(scale(cr, q.m("MULTIPLY", out, B.SHOULDER[0])), scale(cu, B.SHOULDER[1] - 1.05)), tall))
    hang = lambda angle, side: unit(add(turned(scale(cu, -1.0), cf, angle), scale(cr, q.m("MULTIPLY", out, side))))
    crook = add(socket, scale(hang(flex, spread), q.m("MULTIPLY", tall, B.SHOULDER[1] - B.ELBOW)))
    wrist = add(crook, scale(hang(q.m("ADD", flex, elbow), q.m("MULTIPLY", inward, -1.0)), q.m("MULTIPLY", tall, B.ELBOW - B.WRIST)))
    ahead = turned(cf, cu, flex)
    upper, fore = bone(socket, crook, ahead), bone(crook, wrist, turned(cf, cu, q.m("ADD", flex, elbow)))
    for name, value in (("to", hip), ("tr", thigh[0]), ("tf", thigh[1]), ("so", knee), ("sr", shin[0]), ("sf", shin[1]), ("fo", ball), ("fr", fr), ("ff", ff), ("uo", socket), ("ur", upper[0]), ("uf", upper[1]), ("eo", crook), ("er", fore[0]), ("ef", fore[1]),
                        ("toes", q.join(q.blend(right, bend_l, bend_r), 0.0, 0.0))):
        limbs = keep(limbs, name, value)

    # ---- the figures: what each wears, and every point carried along by its bones
    stand = keep(q.node("GeometryNodePoints", {"Count": count}).outputs[0], "who", index, "INT")
    worn = q.node("GeometryNodeObjectInfo", {"Object": gin.outputs["Body"]}, transform_space="ORIGINAL")
    herd = q.node("GeometryNodeInstanceOnPoints", {"Points": stand, "Instance": worn.outputs["Geometry"]}).outputs[0]
    herd = q.node("GeometryNodeRealizeInstances", {"Geometry": herd}).outputs[0]
    who = q.named("who", "INT")
    kin, tall, _ = q.apart(sample(crowd, q.named("own"), who))
    herd = keep(herd, "kin", kin, "FLOAT")
    herd = keep(herd, "size", tall, "FLOAT")
    kin, tall = q.named("kin", "FLOAT"), q.named("size", "FLOAT")
    what, _, _ = q.apart(q.named("wear"))
    less = lambda a, b: q.m("LESS_THAN", a, b)
    h, g = fract(kin, 7.13), fract(kin, 3.7)
    hair = q.m("ADD", q.m("ADD", float(B.CAP), q.m("MULTIPLY", less(h, 0.85), -1.0)), q.m("ADD", q.m("MULTIPLY", less(h, 0.7), -1.0), q.m("MULTIPLY", less(h, 0.42), -1.0)))
    bag = q.m("ADD", q.m("MULTIPLY", less(g, 0.25), float(B.PACK)), q.m("MULTIPLY", q.m("MULTIPLY", less(g, 0.42), q.m("SUBTRACT", 1.0, less(g, 0.25))), float(B.BAG)))
    phone = q.m("MULTIPLY", q.m("COMPARE", q.m("FLOOR", q.m("MULTIPLY", fract(kin, 11.9), 4.0)), 1.0, 0.1), float(B.PHONE))
    on = q.m("LESS_THAN", what, 0.5)
    for v in (hair, bag, phone):
        on = q.m("MAXIMUM", on, q.m("COMPARE", what, v, 0.1))
    herd = q.node("GeometryNodeDeleteGeometry", {"Geometry": herd, "Selection": q.m("LESS_THAN", on, 0.5)}, domain="POINT").outputs[0]
    x, y, z = q.apart(place)
    legs, arms = q.apart(q.named("legs")), q.apart(q.named("arms"))
    side = q.m("ADD", q.m("MULTIPLY", who, 2.0), q.m("LESS_THAN", x, 0.0))
    lane = q.m("MULTIPLY_ADD", q.m("LESS_THAN", x, 0.0), 2.0, -1.0)
    r_, f_ = q.m("MULTIPLY", x, -1.0), q.m("MULTIPLY", y, -1.0)

    def carried(source, at, names, middle, high, ahead=0.0, front=f_, up=z):
        """Where a point goes with a bone. middle, ahead and high: where the bone begins in the figure at rest."""
        o, r, f = (sample(source, q.named(k), at) for k in names)
        a = r_ if middle is None else q.m("SUBTRACT", r_, q.m("MULTIPLY", lane, middle))
        b = q.m("SUBTRACT", front, ahead)
        c = q.m("SUBTRACT", up, high)
        return add(o, scale(add(add(scale(r, a), scale(f, b)), scale(cross(r, f), c)), tall))
    rise = q.node("ShaderNodeMapRange", {"Value": z, "From Min": 0.96, "From Max": 1.16}, interpolation_type="SMOOTHSTEP").outputs[0]
    trunk = q.mix(rise, carried(crowd, who, ("po", "pr", "pf"), None, B.HIP), carried(crowd, who, ("co", "cr", "cf"), None, 1.05))
    head = carried(crowd, who, ("ho", "hr", "hf"), None, B.NECK)
    # toes bend about the ball of the foot
    bend, _, _ = q.apart(sample(limbs, q.named("toes"), side))
    past = q.m("MAXIMUM", q.m("SUBTRACT", f_, G.REACH), 0.0)
    back = q.m("MINIMUM", f_, G.REACH)
    part = q.m("MULTIPLY", bend, q.node("ShaderNodeMapRange", {"Value": f_, "From Min": G.REACH - 0.025, "From Max": G.REACH + 0.025}).outputs[0])
    c, s = q.m("COSINE", part), q.m("SINE", part)
    toe_f, toe_z = q.m("ADD", back, q.m("SUBTRACT", q.m("MULTIPLY", past, c), q.m("MULTIPLY", z, s))), q.m("ADD", q.m("MULTIPLY", past, s), q.m("MULTIPLY", z, c))
    foot = carried(limbs, side, ("fo", "fr", "ff"), G.HIP, 0.0, G.REACH, toe_f, toe_z)
    parts = ((legs[0], carried(limbs, side, ("to", "tr", "tf"), G.HIP, B.HIP)), (legs[1], carried(limbs, side, ("so", "sr", "sf"), G.HIP, B.KNEE)), (legs[2], foot),
             (arms[0], carried(limbs, side, ("uo", "ur", "uf"), *B.SHOULDER)), (arms[1], carried(limbs, side, ("eo", "er", "ef"), B.SHOULDER[0], B.ELBOW)), (arms[2], head))
    put = trunk
    for w, v in parts:
        put = add(put, scale(sub(v, trunk), w))
    herd = q.node("GeometryNodeSetPosition", {"Geometry": herd, "Position": put}).outputs[0]
    nt.links.new(herd, gout.inputs[0])
    return V._tidy(nt)


# ---------------------------------------------------------------- how they look

SKINS = ((0.62, 0.38, 0.27), (0.5, 0.29, 0.19), (0.36, 0.19, 0.11), (0.7, 0.46, 0.35), (0.17, 0.08, 0.045), (0.27, 0.135, 0.075))
HAIRS = ((0.012, 0.009, 0.008), (0.05, 0.026, 0.014), (0.13, 0.068, 0.03), (0.4, 0.26, 0.12), (0.02, 0.013, 0.01), (0.36, 0.35, 0.34), (0.16, 0.045, 0.018))
TOPS = ((0.55, 0.54, 0.5), (0.03, 0.045, 0.09), (0.42, 0.05, 0.04), (0.06, 0.13, 0.09), (0.02, 0.02, 0.023), (0.6, 0.38, 0.08), (0.1, 0.23, 0.42), (0.28, 0.2, 0.14), (0.45, 0.2, 0.22), (0.2, 0.21, 0.23))
TROUSERS = ((0.035, 0.055, 0.11), (0.018, 0.018, 0.02), (0.2, 0.16, 0.11), (0.07, 0.1, 0.17), (0.1, 0.1, 0.1), (0.36, 0.32, 0.25))
SHOES = ((0.02, 0.02, 0.02), (0.6, 0.6, 0.58), (0.12, 0.06, 0.03), (0.2, 0.21, 0.23))


def _pick(nt, k, colours):
    """One of a few colours for each person. They are the stops of a ramp, so an artist can change them."""
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.interpolation = "CONSTANT"
    for i, c in enumerate(colours):
        e = ramp.color_ramp.elements[i] if i < 2 else ramp.color_ramp.elements.new(i / len(colours))
        e.position, e.color = i / len(colours), (*c, 1)
    kin = W._node(nt, "ShaderNodeAttribute", attribute_name="kin").outputs["Fac"]
    nt.links.new(W._math(nt, "FRACT", W._math(nt, "MULTIPLY", kin, k)), ramp.inputs[0])
    return ramp.outputs[0]


def _tinted(nt, colour):
    tint = W._node(nt, "ShaderNodeAttribute", attribute_name="tint").outputs["Color"]
    return W._node(nt, "ShaderNodeVectorMath", {0: colour, 1: tint}, operation="MULTIPLY").outputs[0]


def _skin(m):
    nt, bsdf = W._nodes(m)
    nt.links.new(_tinted(nt, _pick(nt, 5.37, SKINS)), bsdf.inputs["Base Color"])
    for k, v in (("Roughness", 0.5), ("Subsurface Weight", 0.12), ("Subsurface Scale", 0.01)):
        bsdf.inputs[k].default_value = v


def _locks(m):
    nt, bsdf = W._nodes(m)
    nt.links.new(_pick(nt, 9.71, HAIRS), bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = 0.42


def _cloth(m, k, colours, bare, share, turn):
    """Cloth, and skin where somebody wears it short. bare: which of the two it is on the figure."""
    nt, bsdf = W._nodes(m)
    kin = W._node(nt, "ShaderNodeAttribute", attribute_name="kin").outputs["Fac"]
    short = W._math(nt, "LESS_THAN", W._math(nt, "FRACT", W._math(nt, "MULTIPLY", kin, turn)), share)
    far = W._node(nt, "ShaderNodeSeparateXYZ", {0: W._node(nt, "ShaderNodeAttribute", attribute_name="wear").outputs["Vector"]}).outputs["Y"]
    off = W._math(nt, "MULTIPLY", short, W._math(nt, "GREATER_THAN", far, bare - 0.5))
    a, b = _tinted(nt, _pick(nt, k, colours)), _pick(nt, 5.37, SKINS)
    mix = W._node(nt, "ShaderNodeVectorMath", {0: a, 1: W._node(nt, "ShaderNodeVectorMath", {0: W._node(nt, "ShaderNodeVectorMath", {0: b, 1: a}, operation="SUBTRACT").outputs[0], "Scale": off}, operation="SCALE").outputs[0]}, operation="ADD").outputs[0]
    nt.links.new(mix, bsdf.inputs["Base Color"])
    nt.links.new(W._math(nt, "MULTIPLY_ADD", off, -0.35, 0.85), bsdf.inputs["Roughness"])


def _shoe(m):
    nt, bsdf = W._nodes(m)
    nt.links.new(_tinted(nt, _pick(nt, 13.3, SHOES)), bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = 0.55


def _thing(m):
    nt, bsdf = W._nodes(m)
    nt.links.new(W._node(nt, "ShaderNodeAttribute", attribute_name="tint").outputs["Color"], bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = 0.4


E.MATERIALS.update({"person.skin": _skin, "person.hair": _locks, "person.top": lambda m: _cloth(m, 17.3, TOPS, 1, 0.45, 23.7), "person.legs": lambda m: _cloth(m, 19.9, TROUSERS, 2, 0.18, 29.3), "person.shoe": _shoe, "person.trim": _thing})
M.join("people", _People())
