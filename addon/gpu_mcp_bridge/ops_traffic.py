"""Cars on the roads of an editable world, as one of its lists.

Traffic is three things in the file: the ways (one line for each car, with what it does over a round), the body all cars
wear, and the traffic lights if there are any. A modifier on the ways draws the cars from the time alone."""

import math

import bpy
import numpy as np
from mathutils.bvhtree import BVHTree

from . import editable_math as M
from . import ops_editable as E
from . import ops_fauna as F
from . import ops_worlds as W
from . import route_math as R
from . import traffic_build as B
from . import traffic_math as T
from .ops import OpError
from .ops_water import _Kit

MOST = 200
SPEED = {"paved": 11.0, "gravel": 7.0}
TABLE = {"drives": ("run", "shown", "brake"), "trails": ("x", "y", "z"), "leans": ("roll", "rear", "steer")}
E.EXTRA.update({k: ("FLOAT_VECTOR", "vector") for k in (*TABLE, "hub", "shows")})
E.TIMES += [*TABLE, "shows"]


class _Traffic(_Kit):
    name = "traffic"
    plants = False  # nothing grows otherwise because of them
    default = {"on": None, "count": 8, "size": 4.3, "speed": None, "round": None, "signals": False, "side": "right"}
    rules = {"on": "names", "count": "count", "size": (0.5, 30), "speed": (0.5, 60), "round": (20, 600), "signals": "bool", "side": "side"}

    def check(self, k, v, label, item):
        want = self.rules.get(k)
        if v is None or not isinstance(want, str):
            return super().check(k, v, label, item)
        if want == "count":
            if isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= MOST:
                raise OpError(f"{label}.count must be a whole number from 1 to {MOST}")
            return v
        if want == "bool":
            if not isinstance(v, bool):
                raise OpError(f"{label}.{k} must be true or false")
            return v
        if want == "side":
            if v not in ("left", "right"):
                raise OpError(f"{label}.side must be left or right")
            return v
        if not isinstance(v, list) or not 1 <= len(v) <= 32 or not all(isinstance(q, str) and 0 < len(q) <= 63 for q in v):
            raise OpError(f"{label}.on lists 1 to 32 ids of routes")
        return list(dict.fromkeys(v))

    def whole(self, item, label, spec):
        if not spec["size"]:
            raise OpError(f"{label} needs ground: give the world a size")

    def home(self, spec, ident):
        own = ident.split(".")[0]
        return own if any(own == a["id"] for a in spec["traffic"]) else None

    def aside(self, spec, ident):
        own, _, what = ident.partition(".")
        return own if what == "body" and any(own == a["id"] for a in spec["traffic"]) else None

    def parts(self, spec):
        out = []
        for a in spec["traffic"]:
            out.append((f"{a['id']}.body", M.digest("car", B.VERSION, a["size"]), lambda s=a["size"]: B.car(s), f"{a['id']} body"))
            out.append((f"{a['id']}.ways", M.digest("cars", T.VERSION, a), None, a["id"]))
            if a["signals"]:
                out.append((f"{a['id']}.lights", M.digest("lights", T.VERSION, a), None, f"{a['id']} lights"))
        return out

    # ------------------------------------------------------------ after the roads have their place

    def after(self, p, old, there, clash):
        spec, taken = p.spec, {}
        was = {a["id"]: a for a in (old or {}).get("traffic", [])}
        for a in spec["traffic"]:
            part, lamps = (next((q for q in p.parts if q.id == f"{a['id']}.{k}"), None) for k in ("ways", "lights"))
            roads, single = self._roads(p, a, was.get(a["id"]))
            for r in roads:
                if r["id"] in taken:
                    raise OpError(f"traffic[{a['id']}] and traffic[{taken[r['id']]}] both drive on {r['id']}. Cars of two lists do not see each other: put them in one list, or give each its own roads with on")
                taken[r["id"]] = a["id"]
            floor = _Floor(p, roads, there)
            key = M.digest("cars", T.VERSION, spec["seed"], a, [[r["id"], r["line"].tolist(), r["lanes"], r["half"]] for r in roads], floor.key)
            got = E._once(key, lambda: _drive(spec, a, roads, floor))
            length, names = got["beside"]
            long_ = f"{' and '.join(names)} run on top of each other or close by for {length:.0f} m, which makes one long crossing" if length > 40 + 4 * a["size"] else ""
            if not got["n"]:
                why = f"no car can drive on {', '.join(r['id'] for r in roads) or 'any road'}: {got['why']}" + (f". {long_}; lead one of them another way" if long_ else "")
                clash(f"traffic:{a['id']}", "no_room", why, [], [a["id"]])
            elif got["n"] < a["count"]:
                p.notes.append(f"{got['n']} of {a['count']} {a['id']} fit in a round of {got['round']:g} s; with one more, {got['why']}. A longer round, more roads or fewer crossings take more")
            fresh = a["id"] not in was or was[a["id"]]["on"] != a["on"]
            if single and fresh:
                p.notes.append(f"{', '.join(single)}: too narrow for two lanes, so {a['id']} drive{'s' if len(single) == 1 else ''} there one way only, from its start to its end; {2 * (T.WIDE * a['size'] + 0.45):.1f} m would take two")
            if a["signals"] and not got["crossings"] and fresh:
                p.notes.append(f"no roads of {a['id']} cross, so there are no traffic lights")
            if long_ and got["n"] and fresh:
                p.notes.append(long_ + f", so few {a['id']} drive at once and some wait long; lead one of the roads another way")
            for q, made in ((part, got["made"]), (lamps, got["lamps"])):
                if q is not None:
                    q.make = lambda made=made: made
                    q.key = M.digest(*(made[k] for k in ("co", *TABLE, "own", "shows") if k in made), got["round"], q.id, B.VERSION)

    @staticmethod
    def _roads(p, a, before):
        ways, spec = R.found(p.spec), p.spec
        known = {r["id"]: r for r in spec["routes"]}
        label, gone, out, single = f"traffic[{a['id']}].on", [], [], []
        for k in a["on"] or [k for k, q in ways.items() if q["r"]["kind"] != "trail" and T.lanes(q, a["size"])]:
            q = ways.get(k)
            told = before and before["on"] and k in before["on"]
            if q is None:
                if k not in known and not told:
                    raise OpError(f"{label}: there is no route {k!r}. There {'is' if len(known) == 1 else 'are'}: {', '.join(known) or 'none; make one with routes'}")
                gone.append(k)
                continue
            n = T.lanes(q, a["size"]) if q["r"]["kind"] != "trail" else 0
            if not n:
                raise OpError(f"{label}: {k} is {'a trail' if q['r']['kind'] == 'trail' else f'''{2 * q['half']:g} m wide'''}, and a car {a['size']:g} m long needs a paved or gravel road at least {T.WIDE * a['size'] + 0.8:.1f} m wide")
            if n == 1:
                single.append(k)
            out.append({"id": k, "line": q["line"], "s": q["s"], "z": R.decks(spec, q), "half": q["half"], "lanes": n, "kind": q["r"]["kind"]})
        if gone:
            p.notes.append(f"{', '.join(gone)}, where {a['id']} drove, {'is' if len(gone) == 1 else 'are'} not there any more{'; they use the other roads' if out else ''}")
        return out, single

    def finish(self, p, there):
        for a in p.spec["traffic"]:
            o, body, lamps = (there.get(f"{a['id']}.{k}", [None])[0] for k in ("ways", "body", "lights"))
            part = next(q for q in p.parts if q.id == f"{a['id']}.ways")
            if o is not None and o.type == "MESH" and E._values(o.data, "own", "vector", 3) is not None:
                each = F.each_of(p, o, part.id)
                made = part.made if part.made is not None else part.make and part.make()
                round_ = made["round"] if made and len(made["co"]) == len(o.data.vertices) else F._setting(next(m for m in o.modifiers if m.type == "NODES"), "Round")
                F.fit(p, o, _group(p), {"Body": body, "Points in a way": each, "Round": float(round_), "Size": float(a["size"])}, "Cars")
                F.note(p, o, each, body)
                for k in ("ran", "wait"):
                    v, was = float((made or {}).get(k, 0.0)), o.get(f"bgmcp_{k}")
                    if was != v:
                        o[f"bgmcp_{k}"] = v
                        p.back.append(lambda o=o, k=k, was=was: o.__setitem__(f"bgmcp_{k}", was) if was is not None else o.pop(f"bgmcp_{k}", None))
                if lamps is not None and lamps.type == "MESH" and len(lamps.data.vertices):
                    F.fit(p, lamps, _signals(p), {"Cycle": float(T.cycle(round_))}, "Traffic lights")

    def state_of(self, spec, there):
        rows = []
        for a in spec["traffic"]:
            o = there.get(f"{a['id']}.ways", [None])[0]
            got = _read(o) if o is not None and o.type == "MESH" else None
            rows.append({"id": a["id"], "asked": a["count"], **(_measure(o, got, a) if got else {"count": 0})})
        return rows


# ---------------------------------------------------------------- heights

class _Floor:
    """What the wheels stand on: the roads and their bridges as they will be, and the ground beside them."""

    def __init__(self, p, roads, there):
        self.land, co, tri, keys, n = p.land, [], [], [], 0
        for part in p.parts:
            own, _, what = part.id.partition(".")
            if any(own == r["id"] for r in roads) and (what == "surface" or what.endswith(".deck")):
                got = F._shape(p, part, there)
                keys.append(part.key)
                if got is not None and len(got[1]):
                    co.append(got[0])
                    tri.append(np.asarray(got[1]) + n)
                    n += len(got[0])
        decks = {w for q in R.found(p.spec).values() for _a, _b, w in q["spans"] if w != "new"}
        for part in p.parts:  # a bridge of the world that a road goes over
            if part.id.partition(".")[0] in decks and part.id.endswith(".deck"):
                got = F._shape(p, part, there)
                keys.append(part.key)
                if got is not None and len(got[1]):
                    co.append(got[0])
                    tri.append(np.asarray(got[1]) + n)
                    n += len(got[0])
        self.tree = BVHTree.FromPolygons(np.vstack(co).tolist(), np.vstack(tri).tolist()) if co else None
        self.key = M.digest(keys, *(np.asarray(v) for v in co), *(np.asarray(v) for v in tri), *((p.land.z, [p.land.x0, p.land.y0, p.land.cell]) if p.land is not None else ()))

    def __call__(self, xy, about):
        out = self.land.at(self.land.z, xy[:, 0], xy[:, 1]).astype(float)
        if self.tree is not None:
            for i, ((x, y), z) in enumerate(zip(xy.tolist(), about.tolist())):
                hits = [self.tree.ray_cast((x + a, y + b, z + 1.2), (0, 0, -1), 2.6)[0] for a, b in ((-0.04, -0.03), (0.05, 0.02), (-0.01, 0.05))]  # a tyre is wider than the gap between two planks
                high = [h.z for h in hits if h is not None]
                if high and not max(high) < out[i] < max(high) + 0.25:  # gravel that fades lies just under the earth
                    out[i] = max(high)
        return out


def _smooth(z, k):
    if k < 1:
        return z
    w = np.hanning(2 * k + 3)[1:-1]
    return np.convolve(np.pad(z, k, mode="edge"), w / w.sum(), mode="valid")


# ---------------------------------------------------------------- the ways

def _drive(spec, a, roads, floor):
    size = a["size"]
    speed = a["speed"] or min((SPEED[r["kind"]] for r in roads), default=10.0)
    long = max((float(r["s"][-1]) for r in roads), default=0.0)
    first = min(600.0, max(60.0, math.ceil((1.5 * long / speed + 15) / 10) * 10.0))
    got = None
    for seconds in [a["round"]] if a["round"] else [q for q in (first, first * 1.5, first * 2, first * 3) if q <= 600]:  # a longer round where that lets more of them drive
        now = T.plan(roads, M.stream_key(spec["seed"], a["id"], "drive") % 2 ** 31, a["count"], size, speed, seconds, a["side"] == "left", a["signals"])
        if got is None or now["n"] > got["n"]:
            got = {**now, "seconds": seconds}
        if got["n"] == a["count"] or "longer" not in now["why"] and "within a round" not in now["why"]:
            break
    seconds = got["seconds"]
    crossings = len(got["net"].crossings)
    beside = max(((max(hi - lo for lo, hi in c.values()), sorted(c)) for c in got["net"].crossings), default=(0.0, []))
    rows, base, track = [], T.AXLES * size, 0.173 * size
    for i in range(got["n"]):
        p, (rear, went), run, length = got["paths"][i], got["rears"][i], got["runs"][i], got["trips"][i]["length"]
        way = p[:, :2] - rear
        way /= np.maximum(np.hypot(*way.T), 1e-9)[:, None]
        side = np.column_stack([way[:, 1], -way[:, 0]]) * track
        step = length / (len(p) - 1)
        rz = np.interp(np.arange(len(p)) * step - base, np.arange(len(p)) * step, p[:, 2])
        z = [_smooth(floor(q, about), round(0.35 / step)) for q, about in ((p[:, :2] + side, p[:, 2]), (p[:, :2] - side, p[:, 2]), (rear + side, rz), (rear - side, rz))]
        front, back = (z[0] + z[1]) / 2, (z[2] + z[3]) / 2
        roll = np.arctan2((z[0] - z[1] + z[2] - z[3]) / 2, 2 * track)
        t = np.gradient(p[:, :2], axis=0)
        steer = (np.arctan2(t[:, 1], t[:, 0]) - np.arctan2(way[:, 1], way[:, 0]) + math.pi) % math.tau - math.pi
        on = ~np.isnan(run)
        hold = np.interp(np.arange(len(run)), np.flatnonzero(on), run[on]) if not (on[0] and on[-1]) else np.where(on, run, 0.0)
        v = np.gradient(np.where(on, run, np.nan)) * (len(run) - 1) / seconds
        acc = np.gradient(v) * (len(run) - 1) / seconds
        with np.errstate(invalid="ignore"):
            brake = np.where(on & ((acc < -0.7) | (v < 0.1)), 1.0, 0.0)
        rows.append({"co": np.column_stack([p[:, :2], front]), "drives": np.column_stack([hold + base / 2, on, brake]), "trails": np.column_stack([rear - p[:, :2], back - front]),
                     "leans": np.column_stack([roll, went, _smooth(steer, round(0.5 / step))]), "own": np.tile([length, got["trips"][i]["kin"], 0.0], (len(p), 1))})
    posts = []
    if got["n"] and got["lights"]:
        net, lights = got["net"], got["lights"]
        for j, c in enumerate(net.crossings):
            for k, (lo, hi) in sorted(c.items()):
                r = net.roads[k]
                for way, s in ((1, lo), (-1, hi)):
                    if way < 0 and not net.two(k) or (s if way > 0 else r["s"][-1] - s) < 1.2 * size:
                        continue
                    q, h = net.lane(k, way, s, s)
                    mid = np.array([np.interp(s, r["s"], r["line"][:, n]) for n in (0, 1)])
                    at = mid + net.side * np.array([h[0, 1], -h[0, 0]]) * (r["half"] + 0.55)
                    posts.append(((*at, float(floor.land.at(floor.land.z, at[:1], at[1:])[0])), h[0], lights.times(j, k)))
    lamps = B.lights(posts)
    if len(lamps["co"]):
        at = lamps["co"].mean(0)
        lamps["co"], lamps["at"] = lamps["co"] - at, at.tolist()
    return {"n": got["n"], "why": got["why"], "round": seconds, "crossings": crossings, "beside": beside, "made": _ways(rows, seconds, got), "lamps": lamps}


def _ways(rows, seconds, got):
    n = len(rows[0]["co"]) if rows else 0
    out = {"loops": np.zeros(0, np.int32), "sizes": np.zeros(0, np.int32), "slot": np.zeros(0, np.int32), "mats": [], "smooth": False, "at": [0.0, 0.0, 0.0], "each": n, "round": seconds, "wait": got.get("wait", 0.0), "ran": got.get("ran", 0)}
    for k in ("co", *TABLE, "own"):
        out[k] = np.vstack([r[k] for r in rows]).astype(np.float32) if rows else np.zeros((0, 3), np.float32)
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


def _measure(o, got, a):
    """What the lines in the file say, bent by hand or not."""
    size, shapes, on = a["size"], [], []
    for co, own, d, t in zip(got["co"], got["own"], got["drives"], got["trails"]):
        shapes.append(T.boxes(co, co[:, :2] + t[:, :2], float(own[0, 0]), d[:, 0] - T.AXLES / 2 * size, size))
        on.append(d[:, 1] > 0.5)
    near = np.inf
    for i in range(len(shapes)):
        for j in range(i):
            k = on[i] & on[j]
            if k.any():
                near = min(near, T.apart(*((s[0][k], s[1][k]) for s in (shapes[i], shapes[j])), size))
    seconds = F._setting(next(m for m in o.modifiers if m.type == "NODES"), "Round")
    laps = [np.abs(np.diff(np.concatenate([[0], w.astype(int), [0]]))).sum() for w in on]
    done = [bool(d[w, 0].max() > own[0, 0] - size * 1.0) for d, w, own in zip(got["drives"], on, got["own"])]
    starts = [int(np.flatnonzero(w & ~np.roll(w, 1))[0]) if not w.all() else 0 for w in on]
    return {"count": len(shapes), "round_s": round(float(seconds), 1), "closest_m": None if not np.isfinite(near) else round(near, 2), "longest_wait_s": round(float(o.get("bgmcp_wait", 0.0)), 1), "arrive": sum(done), "ran_a_red_light": int(o.get("bgmcp_ran", 0)),
            "trips_m": [round(float(q[0, 0]), 1) for q in got["own"]][:40], "same_moment_and_way": len(starts) - len({(s, round(float(c[0, 0]), 1), round(float(c[0, 1]), 1)) for s, c in zip(starts, got["co"])}), "most_at_once": int(np.sum(on, 0).max()) if laps else 0}


# ---------------------------------------------------------------- drawing them

GROUP = 1


def _tree(p, what, name, sockets):
    tag = f"{p.wid}/{what}.{GROUP}"
    nt = next((g for g in bpy.data.node_groups if g.get(E.TAG) == tag), None)
    if nt is not None:
        return nt, None
    nt = bpy.data.node_groups.new(f"{p.world} {name}"[:63], "GeometryNodeTree")
    nt[E.TAG] = tag
    p.born.append(("node_groups", nt))
    nt.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    for label, kind, value in sockets:
        s = nt.interface.new_socket(label, in_out="INPUT", socket_type=kind)
        if value is not None:
            s.default_value = value
    nt.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    return nt, F._Nodes(nt)


def _tidy(nt):
    for k, nd in enumerate(nt.nodes):
        nd.location = (k % 24 * 180, -(k // 24) * 260)
    return nt


def _group(p):
    """The node group that draws the cars, one for this world."""
    nt, q = _tree(p, "traffic", "cars", (("Body", "NodeSocketObject", None), ("Points in a way", "NodeSocketInt", 2), ("Round", "NodeSocketFloat", 60.0), ("Size", "NodeSocketFloat", 4.3)))
    if q is None:
        return nt
    gin, gout = nt.nodes.new("NodeGroupInput"), nt.nodes.new("NodeGroupOutput")
    ways, each, size = gin.outputs["Geometry"], gin.outputs["Points in a way"], gin.outputs["Size"]
    steps = q.m("SUBTRACT", each, 1.0)
    count = q.m("FLOOR", q.m("DIVIDE", q.node("GeometryNodeAttributeDomainSize", {"Geometry": ways}, component="MESH").outputs["Point Count"], each))
    points = q.node("GeometryNodePoints", {"Count": count}).outputs[0]
    points = q.node("GeometryNodeStoreNamedAttribute", {"Geometry": points, "Name": "who", "Value": q.node("GeometryNodeInputIndex").outputs[0]}, data_type="INT", domain="POINT").outputs[0]
    worn = q.node("GeometryNodeObjectInfo", {"Object": gin.outputs["Body"]}, transform_space="ORIGINAL")
    herd = q.node("GeometryNodeInstanceOnPoints", {"Points": points, "Instance": worn.outputs["Geometry"]}).outputs[0]
    herd = q.node("GeometryNodeRealizeInstances", {"Geometry": herd}).outputs[0]
    u = q.m("MULTIPLY", q.m("FLOORED_MODULO", q.m("DIVIDE", q.node("GeometryNodeInputSceneTime").outputs["Seconds"], gin.outputs["Round"]), 1.0), steps)
    i = q.m("MINIMUM", q.m("FLOOR", u), q.m("SUBTRACT", steps, 1.0))
    f = q.m("SUBTRACT", u, i)
    first = q.m("MULTIPLY", q.named("who", "INT"), each)
    place = q.node("GeometryNodeInputPosition").outputs[0]

    def sample(value, index):
        nd = q.node("GeometryNodeSampleIndex", {"Geometry": ways}, data_type="FLOAT_VECTOR", domain="POINT")
        nt.links.new(value, next(s for s in nd.inputs if s.enabled and s.name == "Value"))
        nt.links.new(index, nd.inputs["Index"])
        return next(o for o in nd.outputs if o.enabled)
    now = q.m("ADD", first, i)
    drives = q.named("drives")
    run, shown, brake = q.apart(q.mix(f, sample(drives, now), sample(drives, q.m("ADD", now, 1.0))))
    shown = q.m("GREATER_THAN", shown, 0.999)
    length, kin, _ = q.apart(sample(q.named("own"), first))
    # the place of the front axle along its way, and what belongs to it
    u = q.m("MULTIPLY", q.m("MINIMUM", q.m("MAXIMUM", q.m("DIVIDE", run, length), 0.0), 1.0), steps)
    i = q.m("MINIMUM", q.m("FLOOR", u), q.m("SUBTRACT", steps, 1.0))
    f, here = q.m("SUBTRACT", u, i), q.m("ADD", first, i)
    on_way = lambda value: q.mix(f, sample(value, here), sample(value, q.m("ADD", here, 1.0)))
    front, trail = on_way(place), on_way(q.named("trails"))
    roll, went, steer = q.apart(on_way(q.named("leans")))
    # wheels turn about their own middle
    hub, (radius, steers, _) = q.named("hub"), q.apart(q.named("limb"))
    wheel = q.m("GREATER_THAN", radius, 0.0)
    x, y, z = q.apart(q.v("SUBTRACT", place, hub))
    turn = q.m("DIVIDE", q.blend(steers, went, run), q.m("MAXIMUM", radius, 0.001))
    c, s = q.m("COSINE", turn), q.m("SINE", turn)
    y, z = q.m("SUBTRACT", q.m("MULTIPLY", y, c), q.m("MULTIPLY", z, s)), q.m("ADD", q.m("MULTIPLY", y, s), q.m("MULTIPLY", z, c))
    turn = q.m("MULTIPLY", steer, steers)
    c, s = q.m("COSINE", turn), q.m("SINE", turn)
    x, y = q.m("SUBTRACT", q.m("MULTIPLY", x, c), q.m("MULTIPLY", y, s)), q.m("ADD", q.m("MULTIPLY", x, s), q.m("MULTIPLY", y, c))
    own = q.mix(wheel, place, q.v("ADD", hub, q.join(x, y, z)))
    x, y, z = q.apart(own)
    way = q.v("NORMALIZE", q.v("SCALE", trail, -1.0))
    right = q.v("NORMALIZE", q.v("CROSS_PRODUCT", way, (0.0, 0.0, 1.0)))
    up = q.v("CROSS_PRODUCT", right, way)
    c, s = q.m("COSINE", roll), q.m("SINE", roll)
    right, up = q.v("ADD", q.v("SCALE", right, c), q.v("SCALE", up, s)), q.v("SUBTRACT", q.v("SCALE", up, c), q.v("SCALE", right, s))
    at = q.v("ADD", front, q.v("SCALE", trail, 0.5))
    put = q.v("ADD", q.v("SUBTRACT", q.v("SCALE", up, z), q.v("SCALE", right, x)), q.v("SCALE", way, q.m("MULTIPLY", y, -1.0)))
    put = q.v("ADD", at, q.v("SCALE", put, shown))
    for name, value in (("kin", kin), ("brake", brake)):
        herd = q.node("GeometryNodeStoreNamedAttribute", {"Geometry": herd, "Name": name, "Value": value}, data_type="FLOAT", domain="POINT").outputs[0]
    herd = q.node("GeometryNodeSetPosition", {"Geometry": herd, "Position": put}).outputs[0]
    nt.links.new(herd, gout.inputs[0])
    return _tidy(nt)


def _signals(p):
    """The node group that says which lamps are lit."""
    nt, q = _tree(p, "signals", "traffic lights", (("Cycle", "NodeSocketFloat", 24.0),))
    if q is None:
        return nt
    gin, gout = nt.nodes.new("NodeGroupInput"), nt.nodes.new("NodeGroupOutput")
    a, b, kind = q.apart(q.named("shows"))
    cycle = gin.outputs["Cycle"]
    t = q.m("FLOORED_MODULO", q.m("SUBTRACT", q.node("GeometryNodeInputSceneTime").outputs["Seconds"], a), cycle)
    within = q.m("LESS_THAN", t, q.m("SUBTRACT", b, a))
    lit = q.m("ADD", q.m("MULTIPLY", within, q.m("GREATER_THAN", kind, 0.5)), q.m("MULTIPLY", q.m("SUBTRACT", 1.0, within), q.m("LESS_THAN", kind, -0.5)))
    out = q.node("GeometryNodeStoreNamedAttribute", {"Geometry": gin.outputs["Geometry"], "Name": "lit", "Value": lit}, data_type="FLOAT", domain="POINT").outputs[0]
    nt.links.new(out, gout.inputs[0])
    return _tidy(nt)


# ---------------------------------------------------------------- how they look

COLOURS = ((0.62, 0.63, 0.64), (0.02, 0.022, 0.026), (0.23, 0.24, 0.26), (0.8, 0.8, 0.78), (0.028, 0.075, 0.2), (0.35, 0.02, 0.018), (0.42, 0.44, 0.46), (0.03, 0.1, 0.07), (0.62, 0.36, 0.05), (0.1, 0.22, 0.34))


def _paint(m):
    """Another colour for each car. The colors are the stops of one ramp, so an artist can change them."""
    nt, bsdf = W._nodes(m)
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.interpolation = "CONSTANT"
    for i, c in enumerate(COLOURS):
        e = ramp.color_ramp.elements[i] if i < 2 else ramp.color_ramp.elements.new(i / len(COLOURS))
        e.position, e.color = i / len(COLOURS), (*c, 1)
    nt.links.new(W._node(nt, "ShaderNodeAttribute", attribute_name="kin").outputs["Fac"], ramp.inputs[0])
    nt.links.new(ramp.outputs[0], bsdf.inputs["Base Color"])
    for k, v in (("Roughness", 0.32), ("Metallic", 0.25), ("Coat Weight", 1.0), ("Coat Roughness", 0.04)):
        bsdf.inputs[k].default_value = v


def _glass(m):
    nt, bsdf = W._nodes(m)
    for k, v in (("Base Color", (0.012, 0.016, 0.018, 1)), ("Roughness", 0.03), ("IOR", 1.52)):
        bsdf.inputs[k].default_value = v


def _trim(m):
    nt, bsdf = W._nodes(m)
    tint = W._node(nt, "ShaderNodeAttribute", attribute_name="tint").outputs["Color"]
    nt.links.new(tint, bsdf.inputs["Base Color"])
    light = W._node(nt, "ShaderNodeSeparateXYZ", {0: tint}).outputs["X"]
    nt.links.new(W._node(nt, "ShaderNodeMapRange", {"Value": light, "From Min": 0.05, "From Max": 0.5, "To Min": 0.6, "To Max": 0.3}).outputs[0], bsdf.inputs["Roughness"])
    nt.links.new(W._node(nt, "ShaderNodeMapRange", {"Value": light, "From Min": 0.4, "From Max": 0.5, "To Min": 0.0, "To Max": 0.8}).outputs[0], bsdf.inputs["Metallic"])


def _lamp(m):
    """Headlights always shine a little; the red ones shine when the car brakes or stands."""
    nt, bsdf = W._nodes(m)
    tint = W._node(nt, "ShaderNodeAttribute", attribute_name="tint").outputs["Color"]
    white = W._math(nt, "GREATER_THAN", W._node(nt, "ShaderNodeSeparateXYZ", {0: tint}).outputs["Y"], 0.5)
    brake = W._node(nt, "ShaderNodeAttribute", attribute_name="brake").outputs["Fac"]
    nt.links.new(tint, bsdf.inputs["Base Color"])
    nt.links.new(tint, bsdf.inputs["Emission Color"])
    nt.links.new(W._math(nt, "ADD", W._math(nt, "MULTIPLY", white, 1.2), W._math(nt, "MULTIPLY", W._math(nt, "SUBTRACT", 1.0, white), W._math(nt, "MULTIPLY_ADD", brake, 5.0, 0.15))), bsdf.inputs["Emission Strength"])
    bsdf.inputs["Roughness"].default_value = 0.1
    bsdf.inputs["Coat Weight"].default_value = 1.0


def _signal(m):
    nt, bsdf = W._nodes(m)
    tint = W._node(nt, "ShaderNodeAttribute", attribute_name="tint").outputs["Color"]
    lit = W._node(nt, "ShaderNodeAttribute", attribute_name="lit").outputs["Fac"]
    nt.links.new(W._node(nt, "ShaderNodeVectorMath", {0: tint, "Scale": 0.12}, operation="SCALE").outputs[0], bsdf.inputs["Base Color"])
    nt.links.new(tint, bsdf.inputs["Emission Color"])
    nt.links.new(W._math(nt, "MULTIPLY", lit, 9.0), bsdf.inputs["Emission Strength"])
    bsdf.inputs["Roughness"].default_value = 0.2


E.MATERIALS.update({"car.paint": _paint, "car.glass": _glass, "car.trim": _trim, "car.lamp": _lamp, "car.signal": _signal})
M.join("traffic", _Traffic())
