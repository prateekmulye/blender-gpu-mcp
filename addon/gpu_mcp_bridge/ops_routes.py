"""Trails and roads that find their own way, as a list of an editable world."""

import math

import bpy
import numpy as np

from . import building_parts as Q
from . import cave_math as C
from . import editable_math as M
from . import editable_parts as P
from . import ops_building as B
from . import ops_editable as E
from . import ops_maps as A
from . import ops_worlds as W
from . import route_math as R
from . import town_math as T
from . import building_looks as K
from . import shapes as S
from .ops import OpError
from .ops_water import _Kit

TRIES = (1.25, 1.5, 2, 2.5, 3, 4, 6, 8)


def _gravel(m):
    """Small stones pressed into earth, paler and finer where wheels run."""
    nt, bsdf = W._nodes(m)
    pos = W._node(nt, "ShaderNodeNewGeometry").outputs["Position"]
    stone = W._node(nt, "ShaderNodeTexVoronoi", {"Vector": pos, "Scale": 26.0, "Randomness": 1.0})
    each = W._node(nt, "ShaderNodeSeparateXYZ", {"Vector": stone.outputs["Color"]}).outputs["X"]
    broad, fine = K._noise(nt, pos, 0.7, 5.0), K._noise(nt, pos, 9.0, 6.0, 0.7)
    f = W._math(nt, "MULTIPLY", K._range(nt, each, 0.0, 1.0, 0.6, 1.45), W._math(nt, "MULTIPLY", K._range(nt, broad, 0.3, 0.7, 0.75, 1.2), K._range(nt, fine, 0.3, 0.7, 0.8, 1.2)))
    K._finish(nt, bsdf, f, 0.95)
    K._bump(nt, bsdf, W._math(nt, "SUBTRACT", W._math(nt, "MULTIPLY", fine, 0.5), stone.outputs["Distance"]), 0.6, 0.012)


E.MATERIALS["gravel"] = _gravel


# ---------------------------------------------------------------- where a route begins and ends

def _door(q):
    """The place on the ground before a building's front door, at the edge of its plot, and the way out from there."""
    plan = q["plan"]
    x = 0.0
    if plan.kind("front", 0, plan.door_bay) in ("door", "open"):
        _h, _o, _x, ks = plan.side("front", 0)
        if plan.door_bay in ks:
            x = plan.opening("front", 0, ks.index(plan.door_bay))["at"]
    y = plan.plot()[1]
    a, b = (np.array(T.turned(np.array(x), np.array(v), q["turn"]), float) + q["at"] for v in (y, y - 1))
    return a, b - a


def _object(name):
    o = bpy.data.objects.get(name)
    return o if o is not None and E.TAG not in o and o.name in E._scene().objects and (o.type in S.SURFACES or S.shows(o)) else None


class _Gone(OpError):
    """What a route goes to is not there."""


def _end(spec, r, name):
    """Places where a route may begin or end at something: {goals, way (out from it), tail}."""
    lead = max(R.bend_of(r) * 0.5, r["width"])
    site = T.site(spec) if spec["buildings"] or spec["towns"] else None
    for q in site.lots if site else ():
        if q["id"] == name:
            at, way = _door(q)
            return {"goals": [(at + way * (lead + r["width"] / 2 + R.shoulder(r))).tolist()], "way": way.tolist(), "tail": [at.tolist()]}
    for row in site.towns if site else ():
        if row["t"]["id"] == name and row["streets"]:
            ends = [st["line"][k].tolist() for st in row["streets"] for k in (0, -1)]
            return {"goals": ends}
    pad = next((q for q in spec["pads"] if q["id"] == name), None)
    if pad:
        return {"goals": [pad["at"]]}
    for i, q in enumerate(spec["routes"]):
        if q["id"] == name:
            if q is r or i > spec["routes"].index(r):
                raise _Gone(f"routes[{r['id']}] can only join a route that comes before it in the list")
            if not q.get("line"):
                raise _Lost(f"{r['id']} cannot join {name}: {name} has no way itself")
            off = [i for i in range(len(q["line"])) if not any(a <= i <= b for a, b, _w in q["spans"])]
            return {"goals": [q["line"][i] for i in off]}
    o = _object(name)
    if o is not None:
        tree, lo, hi = E._footprint(o)
        w = np.arange(48) * math.tau / 48
        far = float(np.hypot(*(hi - lo))) + 5
        out = []
        for a in w.tolist():
            x, y = (lo[0] + hi[0]) / 2 + far * math.cos(a), (lo[1] + hi[1]) / 2 + far * math.sin(a)
            near = tree.find_nearest((x, y, 0))[0]
            d = np.array([x - near.x, y - near.y])
            out.append((np.array(near[:2]) + d / np.hypot(*d) * (r["width"] / 2 + 0.5)).tolist())
        half = spec["size"] / 2
        out = [p for p in out if max(abs(p[0] - spec["center"][0]), abs(p[1] - spec["center"][1])) < half]
        if out:
            return {"goals": out}
    have = [q["id"] for k in ("buildings", "towns", "pads", "routes") for q in spec[k] if q is not r]
    raise _Gone(f"routes[{r['id']}]: there is no {name!r} to go to. Give [x, y], the name of an object of yours, or one of: {', '.join(have) or 'nothing yet'}")


def _legs(spec, r):
    """The stretches of a route, one between every two places it must pass."""
    ends, met = {}, r["met"] or {}
    for k in ("from", "to"):
        try:
            ends[k] = {"goals": [r[k]]} if isinstance(r[k], list) else _end(spec, r, r[k])
        except _Gone:
            if k not in met:
                raise
            ends[k] = {"goals": [met[k]]}  # it was there when the route was asked for: the route still goes to that place
    stops = []
    for v in r["via"]:
        if isinstance(v, list):
            stops.append({"goals": [v]})
            continue
        b = next((q for q in spec["bridges"] if q["id"] == v), None)
        if b is None:
            if v in met.get("via", ()):
                continue
            raise OpError(f"routes[{r['id']}].via: there is no bridge {v!r} in this world; it has: {', '.join(q['id'] for q in spec['bridges']) or 'none'}")
        stops.append({"bridge": v, "ends": [np.array(b["from"], float), np.array(b["to"], float)]})
    a, z = (np.array(ends[k]["goals"], float) for k in ("from", "to"))
    toward = np.array(stops[0]["goals"][0] if "goals" in stops[0] else sum(stops[0]["ends"]) / 2, float) if stops else z[0] if len(z) == 1 else z[np.hypot(*(z - a[0]).T).argmin()]
    here = a[np.hypot(*(a - toward).T).argmin()]
    legs, out, first = [], ends["from"].get("way"), ends["from"].get("tail")
    lead = max(1.4 * R.bend_of(r), 1.0)  # room to turn into its direction
    for st in stops:
        if "goals" in st:
            legs.append({"start": here.tolist(), "goals": st["goals"], "out": out})
            here, out = np.array(st["goals"][0], float), None
        else:
            p, q = sorted(st["ends"], key=lambda e: float(np.hypot(*(e - here))))
            way = (q - p) / np.hypot(*(q - p))
            legs.append({"start": here.tolist(), "goals": [(p - way * lead).tolist()], "out": out, "into": way.tolist(), "over": st["bridge"], "across": [p.tolist(), q.tolist()]})
            here, out = q + way * lead, way.tolist()
    to = ends["to"]
    legs.append({"start": here.tolist(), "goals": to["goals"], "out": out, **({"into": [-v for v in to["way"]], "tail": to["tail"]} if "way" in to else {})})
    if first:
        legs[0]["head"] = first
    return legs


def _gone(spec, r):
    """The names a route was asked to go to or over that are not there any more."""
    out = [v for v in r["via"] if isinstance(v, str) and all(b["id"] != v for b in spec["bridges"])]
    for k in ("from", "to"):
        try:
            if isinstance(r[k], str):
                _end(spec, r, r[k])
        except _Gone:
            out.append(r[k])
        except _Lost:
            pass
    return sorted(set(out))


# ---------------------------------------------------------------- what stands in the way

def _put_down(o):
    """A copy of a part that the artist put somewhere else stands in the way like anything of theirs. One still on top of the first does not."""
    return E.is_copy(o) and not S.shows(o) and not E._on_top(o, bpy.data.objects[o.name[:-4]])


def _things(spec, r):
    """What a route goes round: buildings, stalls and everything of the artist's that stands on the ground."""
    rows = []
    if spec["buildings"] or spec["towns"]:
        for q in T.site(spec).lots:
            rows.append((q["id"], "plot", T.corners(q["plan"].plot(), q["at"], q["turn"])))
    ends = {v for v in (r["from"], r["to"]) if isinstance(v, str)}
    ids = [c.get(E.TAG) for c in bpy.data.collections if c.get(E.BOOK)]
    half, c = spec["size"] / 2, spec["center"]
    n = 0
    for o in sorted(E._scene().objects, key=lambda o: o.name):
        if E.TAG in o and not _put_down(o) or "bgmcp_scatter" in o or "bgmcp_terrain" in o or E.is_scan(o, spec) or not (o.type in S.SURFACES or S.shows(o)) or not o.visible_get() or n >= E.MAX_ARTIST:
            continue
        box = np.array([o.matrix_world @ v for v in map(_vector, o.bound_box)]) if not S.shows(o) else E._surface_points(o)
        box = np.vstack(box) if isinstance(box, tuple) else box
        if box is None or not len(box):
            continue
        lo, hi = box.min(0), box.max(0)
        if (hi[:2] < np.array(c) - half).any() or (lo[:2] > np.array(c) + half).any() or (hi - lo)[:2].max() > spec["size"] * 0.5:
            continue  # not here, or so wide that it is land or sky rather than something on the way
        mid = (lo + hi) / 2
        land = float(M.dry({**spec, "routes": []}, np.array([mid[0]]), np.array([mid[1]]))[0])
        if lo[2] > land + 4.5 or hi[2] < land - 0.5:
            continue  # high above, or buried
        n += 1
        rows.append((o.name, "object", o))
    return rows, ends


def _vector(v):
    from mathutils import Vector
    return Vector(v)


def _blocked(spec, r):
    rows, ends = _things(spec, r)
    trees = {}

    def ask(x, y, room, who=False):
        hit = np.zeros(len(x), bool)
        for name, kind, what in rows:
            gap = room if name not in ends else 0.0 if kind == "plot" else min(room, r["width"] / 2)
            if kind == "plot":
                a, b = what[1] - what[0], what[3] - what[0]
                p, q = np.hypot(*a), np.hypot(*b)
                u, v = ((x - what[0, 0]) * a[0] + (y - what[0, 1]) * a[1]) / p, ((x - what[0, 0]) * b[0] + (y - what[0, 1]) * b[1]) / q
                d = np.hypot(np.maximum(np.maximum(-u, u - p), 0), np.maximum(np.maximum(-v, v - q), 0))
                got = d < gap if gap else d <= 0
            else:
                if name not in trees:
                    trees[name] = E._footprint(what)
                got = W._within(*trees[name], x, y, gap)
            if who and got.any():
                return name
            hit |= got
        return None if who else hit
    ask.key = [[name, what.tolist() if kind == "plot" else E._outline(what)] for name, kind, what in rows]
    return ask


# ---------------------------------------------------------------- the list

ASK = ("from", "to", "via", "width", "kind", "grade", "bend", "dig", "longest_bridge")


class _Lost(Exception):
    """What a route joins has no way itself."""


class _Routes(_Kit):
    name = "routes"
    default = {"from": None, "to": None, "via": [], "width": 1.6, "kind": "trail", "grade": None, "bend": None, "dig": None, "longest_bridge": 40.0, "clear": 0.3, "rails": True,
               "line": None, "spans": None, "asked": None, "met": None}
    rules = {"from": "place", "to": "place", "via": "stops", "width": (0.4, 60), "kind": "kind", "grade": (0.01, 1), "bend": (0.5, 1000), "dig": (0.05, 100), "longest_bridge": (0, 400), "clear": (0, 100), "rails": "bool", "survey": "survey"}

    def check(self, k, v, label, item):
        want = self.rules.get(k)
        if item.get("met") and k in item["met"]:  # named again, so it has to be there
            item["met"] = {q: x for q, x in item["met"].items() if q != k}
        if v is None or want not in ("place", "stops", "kind", "bool"):
            return super().check(k, v, label, item)
        if want == "kind":
            if v not in R.KINDS:
                raise OpError(f"{label}.kind must be one of: {', '.join(R.KINDS)}")
            return v
        if want == "bool":
            if not isinstance(v, bool):
                raise OpError(f"{label}.{k} must be true or false")
            return v
        if want == "stops":
            if not isinstance(v, list) or len(v) > 16:
                raise OpError(f"{label}.via lists at most 16 places or ids of bridges")
            return [self._place(x, f"{label}.via") for x in v]
        return self._place(v, f"{label}.{k}")

    def _place(self, v, label):
        if isinstance(v, str) and 0 < len(v) <= 63:
            return v
        if not isinstance(v, list) or len(v) != 2:
            raise OpError(f"{label} must be [x, y] or the name of something")
        return [self._num(q, -20000, 20000, label) for q in v]

    def whole(self, item, label, spec):
        if not spec["size"]:
            raise OpError(f"{label} needs ground: give the world a size")
        half = spec["size"] / 2
        for k in ("from", "to"):
            if item[k] is None:
                raise OpError(f"{label} needs {k}: [x, y], or the name of a building, town, pad, earlier route or object of yours")
        for p in (item["from"], item["to"], *item["via"]):
            if isinstance(p, list) and max(abs(a - c) for a, c in zip(p, spec["center"])) > half:
                raise OpError(f"{label}: {p} lies outside the ground, which reaches {half:g} m from {spec['center']}")
        if isinstance(item["from"], list) and isinstance(item["to"], list) and not item["via"] and not item.get("survey") and math.dist(item["from"], item["to"]) < 2 * item["width"]:
            raise OpError(f"{label} is too short: its ends are closer than twice its width")
        if item["width"] > spec["size"] / 8:
            raise OpError(f"{label} is too wide for this ground")

    def settle(self, spec):
        for r in spec["routes"]:
            asked = M.digest(R.VERSION, [r[k] for k in ASK], *([r["survey"]["asked"]] if r.get("survey") else []))
            if r.get("survey"):
                got = self._trace(spec, r)
                r.update({"asked": asked, "line": got.get("line"), "spans": got.get("spans")})
                r["survey"].update({k: got.get(k) for k in ("off", "steep", "short", "bank", "dig", "why")})
                continue
            blocked = _blocked(spec, r)
            try:
                legs = _legs(spec, r)
            except _Lost:
                r.update({"asked": asked, "line": None, "spans": None})
                continue
            except _Gone:
                if r["line"] or r["asked"] != asked:
                    raise
                continue  # it had no way before either
            if r["line"] and r["asked"] == asked and not (R.fits(spec, r, blocked) or self._astray(r, legs)):
                continue
            got = None if R.wet(spec, r, blocked) else self._solve(spec, r, legs, blocked)
            r.update({"asked": asked, "line": None, "spans": None, **(got or {})})
        for r in spec["routes"]:
            self._remember(spec, r)

    @staticmethod
    def _remember(spec, r):
        """Where the things a route names were, for when they are gone."""
        met = {"via": [v for v in r["via"] if isinstance(v, str)]}
        for k, i in (("from", 0), ("to", -1)):
            if isinstance(r[k], str):
                at = (r["met"] or {}).get(k)
                if r["line"] and (at is None or r[k] not in _gone(spec, r)):
                    at = r["line"][i]
                if at is not None:
                    met[k] = at
        r["met"] = met if any(met.values()) else None

    @staticmethod
    def _trace(spec, r):
        r = {**r, "survey": {k: v for k, v in r["survey"].items() if k in ("line", "crs")}}
        key = ["traced", R.VERSION, M.land_key(R.without(spec, r["id"])), [r[k] for k in ASK], r["survey"]]
        return R.R._once("route", key, lambda: {"got": R.traced(spec, r)})["got"]

    @staticmethod
    def _solve(spec, r, legs, blocked, steepest=None):
        key = [R.VERSION, M.land_key(R.without(spec, r["id"])), [r[k] for k in ASK], legs, blocked.key, steepest]

        def make():
            got = R.solve(spec, r, legs, blocked, steepest)
            return {"got": got}
        return R.R._once("route", key, make)["got"]

    @staticmethod
    def _astray(r, legs):
        """What a route goes to may have moved."""
        for p, leg, name in ((r["line"][0], legs[0], r["from"]), (r["line"][-1], legs[-1], r["to"])):
            ends = [leg["start"]] if leg is legs[0] and name is r["from"] else leg.get("tail") or leg["goals"]
            if isinstance(name, str) and min(math.dist(p, q) for q in ends) > max(1.0, r["width"]):
                return f"{name} is no longer where it ended"
        over = {w: (r["line"][a], r["line"][b]) for a, b, w in r["spans"]}
        for leg in legs:
            if leg.get("over") in over and max(min(math.dist(p, q) for q in leg["across"]) for p in over[leg["over"]]) > 0.05:
                return f"{leg['over']} is no longer where it passed"
        return None

    def lay(self, spec):
        return R.lay(spec)

    def stamp(self, spec):
        return [[r["id"], r["line"], r["width"], r["clear"], r["kind"]] for r in spec["routes"]]

    def keep_off(self, spec, x, y, wide, kind=None, tall=0.0):
        ok = np.ones(len(x), bool)
        wide, tall = np.broadcast_to(wide, x.shape), np.broadcast_to(tall, x.shape)
        crown = B.CROWN.get(kind, 0.0) * tall
        ways = R.found(spec)
        for q in [*ways.values(), *({**q, "r": ways[q["of"][1]]["r"]} for q in R.bed(spec))]:
            r = q["r"]
            head = 2.4 if r["kind"] == "trail" else 4.5
            # branches begin at about a quarter of a tree's height, a pine's near the ground; where that is over one's head they may reach across
            low = (0.25 * tall < head) | (kind == "pine")
            need = q["half"] + r["clear"] + 0.4 * (r["kind"] != "trail") + np.maximum(wide, np.where(low, crown, 0.12 * tall ** 0.5))
            d, _ = M.to_line(x, y, q["line"], q["s"], float(need.max(initial=0)) + 0.1)
            ok &= d > need
        return ok

    def home(self, spec, ident):
        own = ident.split(".")[0]
        return own if any(own == r["id"] for r in spec["routes"]) else None

    def parts(self, spec):
        out, seed = [], spec["seed"]
        ways = R.found(spec)
        turns = R.corners(spec)
        for n, q in enumerate(ways.values()):
            r = q["r"]
            if r["kind"] != "trail":
                mine = [c for c in turns if r["id"] in c["legs"]]
                gaps = [(ways[(set(c["legs"]) - {r["id"]}).pop()], c) for c in mine]
                fades = C.before_mouth(spec, q["line"]) if r["kind"] == "gravel" else [False, False]
                key = M.digest("road", R.VERSION, seed, r["kind"], r["width"], q["line"], np.round(q["z"], 4), q["spans"], q["sink"], [[w["line"].tolist(), w["half"], np.round(w["z"], 4).tolist()] for w in list(ways.values())[:n]],
                               *([[w["line"].tolist(), w["half"], c["arc"].tolist(), np.round(c["arc_z"], 4).tolist(), np.round(c["z"], 4).tolist()] for w, c in gaps]),
                               *([["fades", *fades]] if any(fades) else []))
                out.append((f"{r['id']}.surface", key, lambda q=q, over=list(ways.values())[:n], gaps=gaps, fades=fades: surface(q, over, seed, gaps, fades), f"{r['id']} surface"))
            for b in q["bridges"]:
                b = {**b, "rails": r["rails"]}
                memo = {}

                def timber(name, b=b, memo=memo):
                    if not memo:
                        memo.update(P.bridge(b, [b["from"], b["to"]], b["zs"], seed))
                    return memo[name]
                for name in ("deck", "frame", *(("rail_left", "rail_right") if b["rails"] else ())):
                    out.append((f"{b['id']}.{name}", M.digest(R.VERSION, seed, b, name), lambda n=name, f=timber: f(n), f"{b['id'].replace('.', ' ')} {name.replace('_', ' ')}"))
        return out

    def look(self, p, old, held, clash):
        spec, was = p.spec, {r["id"]: r for r in (old or {}).get("routes", [])}
        for r in spec["routes"]:
            before = was.get(r["id"])
            if r.get("survey"):
                self._look_along(p, r, before, clash)
                continue
            gone = _gone(spec, r)
            if gone:
                one = len(gone) == 1
                p.notes.append(f"{r['id']} was asked to go by {', '.join(gone)}, which {'is' if one else 'are'} not there any more; it {'keeps its ends where they were' if r['line'] else 'has no way'}. Give it another from, to or via to change that")
            if r["line"]:
                if before and before["line"] and before["line"] != r["line"] and before["asked"] == r["asked"]:
                    why = R.fits(spec, before, _blocked(spec, r)) or self._astray(before, _legs(spec, r))
                    p.notes.append(f"{r['id']} goes another way now, because {why or 'the land there changed'}")
                under = R.hidden(spec, r["id"])
                if under and not (before and before["line"] == r["line"] and before["width"] == r["width"]):
                    p.notes.append(f"nothing of {r['id']} can be seen: it lies wholly on {' and '.join(under)}. Give it another way with from, to or via")
                continue
            if before and before["asked"] == r["asked"] and not before["line"]:
                continue  # said already
            try:
                blocked, legs = _blocked(spec, r), _legs(spec, r)
            except _Lost as e:
                clash(f"route:{r['id']}", "no_way", str(e), ["allow"], [r["id"]])
                continue
            wet = R.wet(spec, r, blocked)
            if wet:
                say = f"{r['id']} cannot reach {_say(wet['at'])}, which is in the water or on its bank" + (f"; {_say(wet['dry'])} is the nearest dry place" if wet["dry"] else "")
                clash(f"route:{r['id']}", "no_way", say, ["allow"], [r["id"]], **({"dry_place": wet["dry"]} if wet["dry"] else {}))
                continue
            g, least = R.grade_of(r), None
            for k in TRIES:
                if g * k > 1:
                    break
                if self._solve(spec, r, legs, blocked, round(g * k, 3)):
                    least = round(g * k, 3)
                    break
            say = f"no way was found for {r['id']} from {_say(r['from'])} to {_say(r['to'])} at most {g:.0%} steep, in bends of {R.bend_of(r):.1f} m, digging at most {R.dig_of(r):.1f} m deep"
            say += f". At {least:.0%} there is one" if least else ". Steeper does not help: water or something that stands there shuts it in" + ("; a larger longest_bridge may" if spec["ponds"] or spec["streams"] or spec["springs"] else "")
            clash(f"route:{r['id']}", "no_way", say, ["allow"], [r["id"]], **({"least_grade": least, "instead": {"routes": [{"id": r["id"], "grade": least}]}} if least else {}))

    @staticmethod
    def _look_along(p, r, before, clash):
        """What to ask and tell about a route that keeps to a survey."""
        v, spec = r["survey"], p.spec
        was = (before or {}).get("survey") or {}
        if not r["line"]:
            if not (before and before["asked"] == r["asked"] and was.get("why") == v["why"]):
                clash(f"route:{r['id']}", "no_way", f"{r['id']} cannot be laid along its survey: {v['why']}. allow leaves it out for now", ["allow"], [r["id"]])
            return
        line = np.array(r["line"])
        why = _blocked(spec, r)(line[:, 0], line[:, 1], r["width"] / 2 + 0.15, True)
        if why:
            p.notes.append(f"{why} stands on the line of {r['id']}, which goes through it: a surveyed road does not go round things")
        under = R.hidden(spec, r["id"])
        if under:
            p.notes.append(f"nothing of {r['id']} can be seen: it lies wholly on {' and '.join(under)}")
        if before and before["line"] == r["line"] and before["width"] == r["width"] and was.get("steep") == v["steep"]:
            return
        usual = R.grade_of({**r, "survey": None})
        if v["steep"]:
            p.notes.append(f"{r['id']} is up to {v['steep']:.0%} steep, because it keeps to its line; a {r['kind']} road usually keeps to {usual:.0%}. A larger dig or a smaller grade cuts deeper into the land")
        if v["dig"] > max(R._dig_of(r), v["bank"] or 0) + 0.05:
            p.notes.append(f"{r['id']} digs or fills up to {v['dig']:.1f} m to keep to its line")
        if (v["bank"] or 0) > R._dig_of(r):
            p.notes.append(f"{r['id']} is raised by {v['bank']:.1f} m at a bridge, because the water there runs higher than the land beside it. If that is not so in the real place, the line of the water lies beside its valley on this map")
        if v["short"]:
            p.notes.append(f"{r['id']} begins or ends in water: the {v['short']:g} m there are left out")
        if v["off"] > max(1.0, 0.5 * r["width"]):
            p.notes.append(f"{r['id']} is up to {v['off']:.1f} m beside its line, where its corners are too sharp for a road of {r['width']:g} m or a bridge goes straight across")

    def state(self, spec):
        """What is measured of each route, for world_state."""
        rows = []
        ways = R.found(spec)
        for r in spec["routes"]:
            q, gone = ways.get(r["id"]), _gone(spec, r)
            gone = {"gone": gone} if gone else {}
            if r.get("survey"):
                gone["survey"] = A.said(r["survey"])
            if q is None:
                rows.append({"id": r["id"], "way": None, **gone})
                continue
            dz = np.abs(np.diff(q["z"])) / np.maximum(np.diff(q["s"]), 1e-9)
            deep = (q["z"] - q["was"])[~q["on"]]
            rows.append({"id": r["id"], "from": r["from"], "to": r["to"], "length_m": round(float(q["s"][-1]), 1), "steepest": round(max([float(dz.max()), *(b["steepest"] for b in q["bridges"])]), 3), "climbs_m": round(float(np.maximum(np.diff(q["z"]), 0).sum()), 1),
                         "ground_faces_m": round(R.ground_cell(spec), 2), "tightest_bend_m": round(min(float(R.radius(q["line"]).min(initial=9999.0)), 9999.0), 1), "deepest_cut_m": round(float(max(-deep.min(initial=0), 0)), 2), "highest_bank_m": round(float(max(deep.max(initial=0), 0)), 2),
                         "bridges": [{"id": b["id"], "from": [round(v, 2) for v in b["from"]], "to": [round(v, 2) for v in b["to"]], "length_m": round(math.dist(b["from"], b["to"]), 1)} for b in q["bridges"]],
                         "passes": [[round(v, 1) for v in q["line"][i].tolist()] for i in np.linspace(0, len(q["line"]) - 1, 9).astype(int)], **gone})
        return rows


def _say(v):
    return v if isinstance(v, str) else f"({v[0]:g}, {v[1]:g})"


ROUTES = _Routes()
M.join("routes", ROUTES)


# ---------------------------------------------------------------- what a road is made of

def surface(q, over, seed, gaps=(), fades=(False, False)):
    """The top of a road: a little higher in the middle, with its sides let into the ground, and kerbs along a paved one.
    An end that fades gets lost in the earth in patches instead of stopping in a straight edge."""
    r, half = q["r"], q["half"]
    k = Q.Kit()
    at = np.array([*q["line"][0], q["z"][0]])
    paved = r["kind"] == "paved"
    tint = np.array([0.2, 0.19, 0.175]) if paved else np.array([0.21, 0.175, 0.13])
    deep = -0.33 - 2 * q["sink"]
    most = min(max(3.6 * half, 2.5), 7.0, 0.4 * q["s"][-1])  # length of an end that fades
    for a, b in R._stretches(q):
        line, z = q["line"][a:b + 1], q["z"][a:b + 1]
        s = q["s"][a:b + 1]
        long = min(most, s[-1] - s[0] - 0.5)  # with a bridge near the end, only on the ground before it
        lost = [e for e, here in enumerate((a == 0, b == len(q["line"]) - 1)) if here and fades[e] and long > 0.5]
        if lost:  # points close enough together for patches
            t = np.unique(np.r_[s, *(e * (q["s"][-1] - long) + np.linspace(0, long, int(long / 0.1) + 1) for e in lost)])
            t = t[np.r_[True, np.diff(t) > 1e-3]]
            line, z, s = R._at(line, s, t), np.interp(t, s, z), t
        here = [w for w in over if w["r"]["kind"] != "trail" and (w["line"].min(0) - w["half"] - half < line.max(0)).all() and (line.min(0) < w["line"].max(0) + w["half"] + half).all()]
        if here:  # more points where they meet, so that it ends right at the other's edge
            t = np.arange(s[0], s[-1], 0.2)
            p = R._at(line, s, t)
            t = t[np.min([M.to_line(p[:, 0], p[:, 1], w["line"], w["s"], 3 * (w["half"] + half) + 1)[0] for w in here], 0) < np.inf]
            t = np.r_[s, t[np.abs(t[:, None] - s).min(1) > 0.05]] if len(t) else s
            t.sort()
            line, z, s = R._at(line, s, t), np.interp(t, s, z), t
        side = R._left(line, s)
        free, under = np.ones(len(line), bool), np.zeros((len(line), 7))
        off = np.array([-half, -half, -half * 0.5, 0, half * 0.5, half, half])
        rim_z = {-1: z, 1: z}
        high = np.repeat(z[:, None], 7, 1)
        if here:
            v = (line[:, None] + side[:, None] * off[None, :, None]).reshape(-1, 2)
            high = R.meet(q, here, *v.T, high.ravel()).reshape(-1, 7)
            rim_z = {-1: high[:, 0], 1: high[:, 6]}
        for w in here:  # an earlier road goes first; this one goes under its edge and stops
            v = (line[:, None] + side[:, None] * off[None, :, None]).reshape(-1, 2)
            d = M.to_line(v[:, 0], v[:, 1], w["line"], w["s"], w["half"] + 1)[0].reshape(-1, 7)
            free &= d.max(1) > w["half"] - 0.25
            under = np.where(d < w["half"] - 0.02, 0.012, under)
        cuts = np.flatnonzero(np.diff(np.concatenate([[0], free.astype(int), [0]])))
        for u, v in zip(cuts[::2], cuts[1::2]):
            if v - u < 2:
                continue
            n = v - u
            lift = np.array([deep, 0, 0.75 * 0.02 * half, 0.02 * half, 0.75 * 0.02 * half, 0, deep])
            co = np.empty((n, 7, 3))
            co[..., :2] = line[u:v, None] + side[u:v, None] * off[None, :, None]
            co[..., 2] = high[u:v] + lift - under[u:v]
            co = co - at
            i, j = np.meshgrid(np.arange(n - 1), np.arange(6), indexing="ij")
            f = np.stack([i * 7 + j, (i + 1) * 7 + j, (i + 1) * 7 + j + 1, i * 7 + j + 1], -1).reshape(-1, 4)
            if lost:
                gone = np.zeros(n, bool)
                for e in lost:
                    back = np.round((s[u:v] if e == 0 else q["s"][-1] - s[u:v]) / long, 9)
                    gone |= back < 1
                    _fade(k, q, co, back, off, tint, M.stream_key(seed, r["id"], "fade", e))
                keep = ~(gone[i] | gone[i + 1]).ravel()
                f, i, j = f[keep], i.ravel()[keep], j.ravel()[keep]
            wear = 0.92 + 0.16 * M.rand(M.stream_key(seed, r["id"], "wear"), a + u + i.ravel(), j.ravel())
            k.add(co.reshape(-1, 3), f, slot=k.m("paving" if paved else "gravel"), tint=tint * wear[:, None], smooth=True)
            if paved:
                for sgn in (-1, 1):
                    rim = line[u:v] + side[u:v] * sgn * (half + 0.07)
                    for i, j in _kerbed(rim, s[u:v], sgn, r["id"], gaps):
                        _kerb(k, R._at(rim, s[u:v], np.r_[i, s[u:v][(s[u:v] > i) & (s[u:v] < j)], j]), np.interp(np.r_[i, s[u:v][(s[u:v] > i) & (s[u:v] < j)], j], s[u:v], rim_z[sgn][u:v]), at, seed, (r["id"], sgn, int(a + u), *([round(i, 2)] if gaps else [])))
    for w, c in gaps:
        if c["b"] == r["id"]:
            _turn(k, c, at, paved, tint, deep, seed)
    if not k.co:  # all of it lies on an earlier road
        return {"co": np.zeros((0, 3), np.float32), "loops": np.zeros(0, np.int32), "sizes": np.zeros(0, np.int32), "slot": np.zeros(0, np.int32), "tint": np.zeros((0, 3), np.float32), "mats": [], "smooth": False, "at": at.tolist()}
    return {**k.done(at=at.tolist()), "crease": 40.0}  # its top stays flat to the light right up to its edge


def _fade(k, q, co, back, off, tint, key):
    """The end of a gravel road: the same top in a fine grid, that dips under the earth in patches, more of them the nearer its end."""
    rows = np.flatnonzero(back < 1)
    if not len(rows):
        return
    rows = np.unique(np.r_[rows, np.clip([rows[0] - 1, rows[-1] + 1], 0, len(back) - 1)])  # up to where the whole road stops
    half = off[-1]
    across = np.unique(np.r_[off[1:-1], np.linspace(-half, half, int(2 * half / 0.1) + 2)])
    across = across[np.r_[True, np.diff(across) > 1e-3]]
    m = len(across) + 2
    p = np.empty((len(rows), m, 3))
    for c in range(3):
        for n, i in enumerate(rows):
            p[n, 1:-1, c] = np.interp(across, off[1:-1], co[i, 1:-1, c])
    p[:, 0], p[:, -1] = co[rows, 0], co[rows, -1]
    on = np.clip(1 - back[rows], 0, 1)[:, None]  # from nothing where the whole road stops to 1 at its end
    x, y = p[:, 1:-1, 0], p[:, 1:-1, 1]
    patch = (0.5 * M.noise(x * 0.9, y * 0.9, key) + 0.75 * M.noise(x * 3.1, y * 3.1, key + 1)) * np.minimum(5 * on * (1 - on), 1)
    dip = M.smooth(0.42, 0.78, on + 0.45 * on * (across / half) ** 2 + patch)
    dip = np.maximum(dip, M.smooth(0.85, 0.95, on))
    p[:, 1:-1, 2] -= dip * (q["sink"] + 0.02 * half + 0.06)
    i, j = np.meshgrid(np.arange(len(rows) - 1), np.arange(m - 1), indexing="ij")
    f = np.stack([i * m + j, (i + 1) * m + j, (i + 1) * m + j + 1, i * m + j + 1], -1).reshape(-1, 4)
    under = np.pad(dip, ((0, 0), (1, 1)), mode="edge").ravel()
    f = f[(under[f] < 1).any(1)]  # what is wholly under the earth is left out
    wear = 0.92 + 0.16 * M.rand(key, np.arange(len(f)))
    k.add(p.reshape(-1, 3), f, slot=k.m("gravel"), tint=tint * wear[:, None], smooth=True)


def _kerbed(rim, s, side, ident, gaps):
    """The stretches of an edge that have a kerb: not in the mouth of another road and not where a round corner begins."""
    t = np.unique(np.r_[s, np.arange(s[0], s[-1], 0.1)])
    p, free = R._at(rim, s, t), np.ones(len(t), bool)
    for w, c in gaps:
        d, on = M.to_line(p[:, 0], p[:, 1], w["line"], w["s"], w["half"] + 1)
        free &= ~((d < w["half"]) & (on > 1e-6) & (on < w["s"][-1] - 1e-6))
        mine, lo, hi = c["legs"][ident]
        if mine == side:
            free &= (t < lo) | (t > hi)
    cuts = np.flatnonzero(np.diff(np.r_[0, free.astype(int), 0]))
    return [(float(t[i]), float(t[j - 1])) for i, j in zip(cuts[::2], cuts[1::2]) if j - i > 2]


def _turn(k, c, at, paved, tint, deep, seed):
    """A round corner: from under the edges of both roads out to its arc, with its side let into the ground and the kerb led round."""
    inner, arc, n = c["inner"], c["arc"], len(c["arc"])
    out = arc - inner
    far = np.hypot(*out.T)[:, None]
    mid = out[n // 2] / max(np.hypot(*out[n // 2]), 1e-9)
    out = np.where(far > 1e-3, out / np.maximum(far, 1e-9), mid)
    rows = [np.column_stack([inner - 0.06 * out, c["z"]])]
    for f in (0.34, 0.67, 1.0):
        rows.append(np.column_stack([inner + (arc - inner) * f, c["z"] + (c["arc_z"] - c["z"]) * f]))
    rows.append(rows[-1] + [0, 0, deep])
    co = np.stack(rows, 1).reshape(-1, 3) - at
    i, j = (v.ravel() for v in np.meshgrid(np.arange(n - 1), np.arange(4), indexing="ij"))
    f = np.stack([i * 5 + j, (i + 1) * 5 + j, (i + 1) * 5 + j + 1, i * 5 + j + 1], -1)
    e, g = inner[-1] - inner[0], mid
    if e[0] * g[1] - e[1] * g[0] < 0:
        f = f[:, ::-1]
    wear = 0.92 + 0.16 * M.rand(M.stream_key(seed, c["a"], c["b"], "wear"), i, j)
    k.add(co, f, slot=k.m("paving" if paved else "gravel"), tint=tint * wear[:, None], smooth=True)
    if paved:
        t = np.gradient(arc, axis=0)
        t /= np.maximum(np.hypot(*t.T), 1e-9)[:, None]
        side = np.column_stack([-t[:, 1], t[:, 0]])
        side *= np.sign((side[n // 2] @ mid) or 1)
        _kerb(k, arc + side * 0.07, c["arc_z"], at, seed, (c["a"], c["b"], round(float(arc[0, 0]), 2)))


def _kerb(k, line, z, at, seed, name):
    s = R.along(line)
    n = max(1, round(s[-1] / 0.9))
    t = np.linspace(0, s[-1], n + 1)
    p = np.column_stack([np.interp(t, s, line[:, 0]), np.interp(t, s, line[:, 1]), np.interp(t, s, z)]) - at
    shade = 0.85 + 0.3 * M.rand(M.stream_key(seed, "kerb", *name), np.arange(n))
    for i in range(n):
        d = (p[i + 1] - p[i]) / 2
        long = np.linalg.norm(d)
        if long < 1e-6:
            continue
        across = np.array([-d[1], d[0], 0]) / max(math.hypot(d[0], d[1]), 1e-9)
        k.box((p[i] + p[i + 1]) / 2 + [0, 0, -0.07], d * (1 - 0.006 / long), across * 0.07, np.array([0, 0, 0.17]), slot=k.m("masonry"), tint=np.array([0.33, 0.32, 0.3]) * shade[i])
