"""Buildings and small towns for editable worlds.

This file adds two lists to the description of a world, buildings and towns, and
nothing else: identity, plans, hand edits, undo and planting are ops_editable's.
A building's parts have ids such as temple.front.1.0.window (side, storey, bay
counted from the middle), a town's temple_town.3.roof (lot 3)."""

import heapq
import math

import bpy
import mathutils
import numpy as np

from . import building_looks, building_math as B, building_parts as Q, editable_math as M, ops_editable as E, ops_worlds as W, room_math as R, shapes as S, town_math as T, town_parts as F
from .ops import OpError, _name, _scene
from .plant_math import SPECIES

MAKER = 1  # raise when the same description would give other meshes
MAX_BAYS = 480  # bays times storeys of one building
COLORS = ("wood", "wall", "roof", "door", "stone", "trim")
TOUCHES = 0.06  # metres within which a thing counts as hanging on or standing against a part


# ---------------------------------------------------------------- reading a description

def _number(x, lo, hi, label):
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or not lo <= x <= hi:
        raise OpError(f"{label} must be a number from {lo:g} to {hi:g}")
    return float(x)


def _color(v, label):
    if isinstance(v, str) and len(v) == 7 and v[0] == "#":
        try:
            c = [int(v[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        except ValueError:
            raise OpError(f"{label} must be #rrggbb or three numbers from 0 to 1") from None
        return [round(q / 12.92 if q <= 0.04045 else ((q + 0.055) / 1.055) ** 2.4, 5) for q in c]
    if not isinstance(v, list) or len(v) != 3:
        raise OpError(f"{label} must be #rrggbb or three numbers from 0 to 1")
    return [_number(q, 0, 1, label) for q in v]


def _bay_name(v, label):
    try:
        side, storey, bay = v.split(".")
        ok = side in B.SIDES and 1 <= int(storey) <= 12 and -40 <= int(bay) <= 40
    except (AttributeError, ValueError):
        ok = False
    if not ok:
        raise OpError(f"{label}: a bay is named side.storey.number, like front.1.0 for the ground-floor bay in the middle of the front; sides are {', '.join(B.SIDES)}")
    return f"{side}.{int(storey)}.{int(bay)}"


def _setting(want, k, v, label, item):
    """One value of a building or town, in the form the description keeps."""
    label = f"{label}.{k}"
    if want == "bool":
        if not isinstance(v, bool):
            raise OpError(f"{label} must be true or false")
        return v
    if want == "xy":
        if not isinstance(v, list) or len(v) != 2:
            raise OpError(f"{label} must be [x, y]")
        return [_number(q, -20000, 20000, label) for q in v]
    if want == "bays":
        v = [v, (item.get("bays") or [None, None])[1]] if isinstance(v, int) and not isinstance(v, bool) else v
        if not isinstance(v, list) or len(v) != 2 or any(q is not None and (isinstance(q, bool) or not isinstance(q, int) or not 1 <= q <= 40) for q in v) or v[0] is None:
            raise OpError(f"{label} must be a whole number of bays along the front, or [along the front, front to back], 1 to 40 each")
        return v
    if want == "join":
        if not isinstance(v, str) or "." not in v or len(v) > 80:
            raise OpError(f"{label} names a socket, such as bridge1.to or workshop.right")
        return v
    if want == "colors":
        if not isinstance(v, dict) or set(v) - set(COLORS):
            raise OpError(f"{label} takes {', '.join(COLORS)}")
        now = dict(item.get("colors") or {})
        for q, c in v.items():
            now.pop(q, None)
            if c is not None:
                now[q] = _color(c, f"{label}.{q}")
        return now or None
    if want == "openings":
        rows = [{"bay": a, "kind": b} for a, b in v.items()] if isinstance(v, dict) else v
        if not isinstance(rows, list) or len(rows) > 200 or any(not isinstance(r, dict) or set(r) != {"bay", "kind"} for r in rows):
            raise OpError(f'{label} maps a bay to {", ".join(B.KINDS)}, like {{"front.1.0": "door"}}; null gives a bay back to the rules')
        now = {r["bay"]: r["kind"] for r in item.get("openings") or []}
        for r in rows:
            bay = _bay_name(r["bay"], label)
            now.pop(bay, None)
            if r["kind"] is not None:
                if r["kind"] not in B.KINDS:
                    raise OpError(f"{label}.{bay} must be one of: {', '.join(B.KINDS)}")
                now[bay] = r["kind"]
        return [{"bay": a, "kind": b} for a, b in sorted(now.items())]
    if want == "rooms":
        if not isinstance(v, dict) or len(v) > 200 or any(use is not None and use not in R.USES for use in v.values()):
            raise OpError(f'{label} maps a room to {", ".join(R.USES)}, like {{"1.0_0": "kitchen"}}; null gives a room back to the rules')
        now = {**(item.get("rooms") or {}), **v}
        return {a: now[a] for a in sorted(now) if now[a] is not None} or None
    if want == "styles":
        if not isinstance(v, list) or not 1 <= len(v) <= 12 or any(q not in B.STYLES for q in v):
            raise OpError(f"{label} must list 1 to 12 of: {', '.join(B.STYLES)}")
        return v
    if want == "lots":
        rows = [{**(b or {"style": None}), "lot": a} for a, b in v.items()] if isinstance(v, dict) and all(b is None or isinstance(b, dict) for b in v.values()) else v
        if not isinstance(rows, list) or len(rows) > 80:
            raise OpError(f'{label} maps a lot to what stands there, like {{"3": {{"style": "shop", "bays": 4}}}}')
        now = {r["lot"]: r for r in item.get("lots") or []}
        for r in rows:
            if not isinstance(r, dict) or not isinstance(r.get("lot"), (str, int)) or isinstance(r.get("lot"), bool):
                raise OpError(f"{label}: each needs lot, the number world_state shows after the town's id")
            n, old = str(r["lot"]), now.get(str(r["lot"]), {})
            new = {"lot": n, **{a: b for a, b in old.items() if a != "lot"}}
            for a, b in r.items():
                if a == "lot":
                    continue
                if a == "style" and b == "none":
                    new[a] = b
                elif a in ("at", "turn", "toward", "join", "level", "detail") or a not in B.RULES:
                    raise OpError(f"{label}[{n}] does not take {a!r}; a lot takes {', '.join(sorted(set(B.RULES) - {'at', 'turn', 'toward', 'join', 'level', 'detail'}))}, and style none leaves it empty")
                elif b is None:
                    new.pop(a, None)
                else:
                    new[a] = _setting(B.RULES[a], a, b, f"{label}[{n}]", new)
            now[n] = new
        return [now[n] for n in sorted(now) if len(now[n]) > 1]
    if isinstance(want[0], str):
        if v not in want:
            raise OpError(f"{label} must be one of: {', '.join(want)}")
        return v
    v = _number(v, *want, label)
    if k in ("storeys", "houses", "stalls"):
        if v != int(v):
            raise OpError(f"{label} must be a whole number")
        v = int(v)
    return v


class _Kit:
    """What ops_editable asks of a list that another file adds."""
    rules, name, default = {}, "", {}

    def settle(self, spec):
        if self.speaks(spec):
            _settle(spec)

    def check(self, k, v, label, item):
        want = self.rules.get(k)
        if want is None:
            raise OpError(f"{label} does not take {k!r}; it takes {', '.join(sorted(self.rules))}")
        return self.default.get(k) if v is None else _setting(want, k, v, label, item)

    # Both lists share one site, so the first of them that has items speaks for both.
    def speaks(self, spec):
        return self is next((k for k in (BUILDINGS, TOWNS) if spec.get(k.name)), None)

    def lay(self, spec):
        return T.lay(spec) if self.speaks(spec) else None

    def stamp(self, spec):
        return [[i, np.round(c, 4).tolist()] for i, c in T.footprints(spec)[0]] if self.speaks(spec) else None

    def keep_off(self, spec, x, y, wide, kind=None, tall=0.0):
        return T.keep_off(spec, x, y, np.broadcast_to(wide, x.shape), np.broadcast_to(CROWN.get(kind, 0.0) * tall, x.shape)) if self.speaks(spec) else np.ones(len(x), bool)

    def parts(self, spec):
        return _parts(spec) if self.speaks(spec) else []

    def home(self, spec, ident):
        return _owner(spec, ident) if any(ident.split(".")[0] == x["id"] for x in spec[self.name]) else None

    def look(self, p, old, held, clash):
        if self is next(k for k in (BUILDINGS, TOWNS) if p.spec[k.name] or old and old[k.name]):
            _look(p, old, held, clash)

    def gone(self, p):
        if self is BUILDINGS:  # for towns as well
            _gone(p)


CROWN = {k: 1.1 * v["wide"] for k, v in SPECIES.items()}  # half width of a plant for each metre of its height, with the leaves that stick out


def _bare(item):
    """A building without a way of its own reads as it did before there were any."""
    if item.get("construction") is None:
        item.pop("construction", None)


def _narrow(make, label, e, way, plain):
    """What to say when rooms do not fit, and the way out if it is the way of building that makes the walls too thick."""
    if way in (None, "own"):
        raise OpError(f"{label}.inside: {e}") from None
    try:
        make(None)
    except ValueError:
        raise OpError(f"{label}.inside: {e}") from None
    raise OpError(f"{label}{'' if 'doorway' in str(e) else '.inside'}: {e}. Built as {way} its walls are thicker. {plain}, or make it wider") from None


OWN = 'Give it construction "own" to leave it as it is'


def _settle(spec):
    """Whether everything can be built the way the world is built, said by name where it cannot."""
    look = spec.get("style") or {}
    if not look.get("construction"):
        return
    try:
        T.site(spec)
        return
    except ValueError as e:
        first = e
    for x in spec["buildings"]:
        make = lambda look: B.Plan(T.dressed(x, look), spec["seed"])
        try:
            make(look)
        except ValueError as e:
            _narrow(make, f"buildings[{x['id']}]", e, x.get("construction") or look["construction"], OWN)
    for t in spec["towns"]:
        make = lambda look: T.site({**spec, "style": look, "layers": [], "buildings": [], "towns": [t]})
        try:
            make(look)
        except ValueError as e:
            _narrow(make, f"towns[{t['id']}]", e, t.get("construction") or look["construction"], OWN)
    raise OpError(str(first))


class _Buildings(_Kit):
    rules, name, default = B.RULES, "buildings", {**B.DEFAULTS, "at": None}
    constructions = B.CONSTRUCTIONS

    def whole(self, item, label, spec):
        if item["at"] is None and item["join"] is None:
            raise OpError(f"{label} needs at ([x, y], the middle of the building) or join (a socket)")
        _bare(item)
        make = lambda way: B.Plan({**item, "construction": way}, spec["seed"])
        try:
            s = make(item.get("construction"))
        except ValueError as e:
            _narrow(make, label, e, item.get("construction"), "Leave construction out to have its own walls")
        if s.nx * s.ny * s.storeys > MAX_BAYS:
            raise OpError(f"{label} has {s.nx} x {s.ny} bays on {s.storeys} storeys; at most {MAX_BAYS} together")
        if item["join"]:
            try:
                T.site({**spec, "layers": []})
            except ValueError as e:
                raise OpError(f"{label}.join: {e}") from None


class _Towns(_Kit):
    rules, name, default = T.RULES, "towns", {**T.DEFAULTS, "at": None}

    def whole(self, item, label, spec):
        if item["at"] is None:
            raise OpError(f"{label} needs at ([x, y], the middle of the town)")
        for x in (item, *item["lots"]):
            _bare(x)
        if item["inside"] or any(o.get("inside") for o in item["lots"]):
            try:  # as the town is itself; settle looks at it built the way of the world
                T.site({**{k: v for k, v in spec.items() if k != "style"}, "layers": [], "buildings": [], "towns": [item]})
            except ValueError as e:
                raise OpError(f"{label}.inside: {e}") from None


BUILDINGS, TOWNS = _Buildings(), _Towns()
M.join("buildings", BUILDINGS)
M.join("towns", TOWNS)
E.MATERIALS.update(building_looks.MATERIALS)


# ---------------------------------------------------------------- parts

def _pose(at, turn, x, y, z, more=0.0):
    dx, dy = T.turned(x, y, turn)
    return (float(at[0] + dx) + 0.0, float(at[1] + dy) + 0.0, float(z) + 0.0), _wrap(turn + more)


def _wrap(deg):
    r = math.radians((deg + 180) % 360 - 180)
    return 0.0 if abs(r) < 1e-9 else r


def _made(kit, at, turn, helper=False):
    m = kit.done(at=at)
    m["yaw"] = turn
    if helper:
        m["helper"] = True
    return m


def _merged(rows):
    """Several parts as one mesh, each moved to its place."""
    k = Q.Kit()
    for make, at, turn in rows:
        one = make()
        if not one.co:
            continue
        slots = np.array([k.m(name) for name in one.mats])
        co = np.vstack(one.co)
        x, y = T.turned(co[:, 0], co[:, 1], turn)
        k.co.append(np.column_stack([x, y, co[:, 2]]) + at)
        k.loops.append(np.concatenate(one.loops) + k.n)
        k.sizes += one.sizes
        k.flags += one.flags
        k.slot.append(slots[np.concatenate(one.slot)])
        k.tint += one.tint
        k.n += len(co)
    return k


def _group(name):
    """Which of a light building's few meshes a part goes into."""
    last = name.split(".")[-1]
    if last.startswith("leaf") or name == "collision" or name.startswith("inside.") and last.rstrip("0123456789") in R.THINGS:
        return name  # what opens or can be moved stays a thing of its own
    if name.startswith("inside."):
        return "inside"
    if last in ("window", "door"):
        return "openings"
    return "roof" if name.startswith(("roof", "gable", "chimney", "porch_roof")) else "body"


def _parts(spec):
    out = []
    site = T.site(spec)
    for q in site.lots:
        plan, at, turn, level, ident = q["plan"], q["at"], q["turn"], q["level"], q["id"]
        # Where it came from does not matter to its meshes, only what it is and where it stands.
        what = {k: v for k, v in plan.b.items() if k not in ("at", "toward", "join", "level", "turn")}
        if not plan.inside:  # a shell is the same thing as before there were rooms
            what = {k: v for k, v in what.items() if k not in ("inside", "rooms")}
        key = M.digest("building", MAKER, spec["seed"], what, at, turn, level)
        rows = Q.parts(plan)
        if not plan.full:
            groups = {}
            for name, make, where, more in rows:
                groups.setdefault(_group(name), []).append((make, where, more))
            rows = [(n, (lambda g=g: _merged(g)), (0, 0, 0), 0.0) if "." not in n and n != "collision" else (n, *g[0]) for n, g in groups.items()]
        for name, make, (x, y, z), more in rows:
            place, way = _pose(at, turn, x, y, level + z, more)
            out.append((f"{ident}.{name}", M.digest(key, name), lambda make=make, place=place, way=way, helper=name == "collision": _made(make(), place, way, helper), f"{ident} {name.replace('.', ' ')}"))
    for r in site.towns:
        out += _town_parts(spec, site, r)
    return out


def _ground_at(spec, site, r, xy):
    """Height for something small in a town: the bed it stands on."""
    if not site.ground:
        return 0.0
    if "_z" not in r:
        lay = T.lay(spec)
        r["_z"] = lambda p: float(lay(p[:, 0], p[:, 1], M.dry(spec, p[:, 0], p[:, 1]), np.zeros(len(p)))[0][0])
    return round(r["_z"](np.array([xy], float)), 3)


def _town_parts(spec, site, r):
    t, town, out = r["t"], r["town"], []
    ident, seed = t["id"], spec["seed"]

    way = T.dressed(t, spec.get("style")).get("construction")
    finish = B.dress(way)
    if finish:
        dress = lambda k: Q._finished(k, finish)
    else:
        way, dress = None, lambda k: k

    def put(name, make, xy, turn, z=None, *what):
        what = (*what, "built as", way) if way else what
        at = r["out"](xy)
        z = _ground_at(spec, site, r, at) if z is None else z
        place, turned = (round(float(at[0]), 6), round(float(at[1]), 6), z), _wrap(t["turn"] + turn)
        out.append((f"{ident}.{name}", M.digest("thing", MAKER, seed, name, what, place, turned), lambda: _made(dress(make()), place, turned), f"{ident} {name.replace('.', ' ')}"))
    if town.square and t["layout"] != "courtyard":
        put("paving", lambda: F.paving(seed, town.square), (0, 0), 0, r["square"], town.square)
    for q in town.things:
        if q["kind"] == "gate":
            wide = q["wide"]
            put(q["id"], lambda wide=wide: F.gate(seed, wide), q["at"], q["turn"], None, wide)
            for n, s in (("leaf1", 1), ("leaf2", -1)):
                long = wide / 2 - 0.13
                put(f"{q['id']}.{n}", lambda s=s, long=long: F.gate_leaf(seed, long, s), (q["at"][0] - s * (wide / 2 - 0.11), q["at"][1]), q["turn"] + s * 96, None, wide)
        else:
            lift = 0.03 if town.square and t["layout"] != "courtyard" and max(abs(q["at"][0]), abs(q["at"][1])) < town.side / 2 - 0.3 else 0.0
            z = round(_ground_at(spec, site, r, r["out"](q["at"])) + lift, 3)
            key = M.stream_key(seed, ident, q["id"])
            kind = "crates" if q["kind"] == "woodpile" and way == "hull" else q["kind"]  # nobody burns logs on a ship
            put(q["id"], lambda kind=kind, key=key: F.MAKE[kind](int(key % 1000003)), q["at"], q["turn"], z, q["kind"])
    for f in town.fences:
        a, b = f["from"], f["to"]
        n = math.dist(a, b)
        put(f["id"], lambda n=n: F.fence(seed, n), a, math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])), None, round(n, 4))
    return out


# ---------------------------------------------------------------- what a change would harm

def _tree(tris):
    if not len(tris):
        return None
    co = np.asarray(tris, float).reshape(-1, 3)
    return mathutils.bvhtree.BVHTree.FromPolygons(co.tolist(), np.arange(len(co)).reshape(-1, 3).tolist(), epsilon=0.0)


def _faces(o):
    co, f = S.tris(o)
    return co[f]


def _fan(made):
    """Triangles in the world of a part that has been made but is not in the scene yet."""
    co = made["co"].astype(float)
    x, y = T.turned(co[:, 0], co[:, 1], math.degrees(made.get("yaw", 0.0)))
    co = np.column_stack([x, y, co[:, 2]]) + made["at"]
    n = made["sizes"]
    start = np.concatenate([[0], np.cumsum(n)[:-1]])
    out = []
    for k in np.unique(n):
        s = start[n == k]
        for i in range(1, k - 1):
            out.append(np.stack([made["loops"][s], made["loops"][s + i], made["loops"][s + i + 1]], -1))
    f = np.vstack(out)
    return co[f]


def _box(tris):
    p = tris.reshape(-1, 3)
    return p.min(0), p.max(0)


def _meet(a, b, room=0.0):
    return bool((a[0] - room <= b[1]).all() and (b[0] - room <= a[1]).all())


def _near(tree, points, room):
    return any(tree.find_nearest(p, room)[0] is not None for p in points)


def _some(tris, n=160):
    """Places on a thing: its corners, thinned out."""
    p = np.unique(np.round(tris.reshape(-1, 3), 4), axis=0)
    return p[np.linspace(0, len(p) - 1, min(n, len(p))).astype(int)].tolist()


def _rebuilt(before, fresh, single, smaller):
    """What another way of building changes besides the look, in words: smaller rooms, windows there is no space for, and where it does nothing. The buildings whose rooms get smaller go into `smaller`."""
    lost, same, open_, tight = [], [], [], []
    for q in fresh:
        new, name = q["plan"], q["plan"].b.get("construction")
        old = before.get(q["id"], new.twin)
        if not name or old is None and new.way or old is not None and old is not new.twin and old.b.get("construction") == name:
            continue
        if not new.way:
            if q["id"] in single:
                (open_ if new.s["walls"] == "open" and not new.finish else same if new.s["walls"] != "open" else []).append(q["id"])
            continue
        a, b, gone = new.differs(old)
        if a and b < a * 0.99:
            smaller.append((q["id"], a, b))
        lost += [f"{q['id']} {k}" for k in gone]
        tight += [f"{q['id']} {side} from {a:.2f} to {b:.2f} m" for side, a, b in new.tighter(old)]
    more, out = _few, []
    if smaller:
        out.append("the walls are thicker, so the rooms get smaller: " + more([f"{i} from {a:.0f} to {b:.0f} m2 of floor" for i, a, b in smaller]))
    if lost:
        out.append("thicker walls leave no space for a window in these bays, which are plain wall now: " + more(lost))
    if tight:
        out.append("thicker walls at a corner leave less space for a door, so these doorways get narrower: " + more(tight))
    if open_:
        out.append(f"{more(open_)}: has open walls, so this construction changes nothing on it")
    if same:
        out.append(f"{more(same)}: its style is built this way already, so its construction stays as it is")
    return out


def _few(rows):
    return ", ".join(rows[:6]) + (f" and {len(rows) - 6} more" if len(rows) > 6 else "")


def _gone(p):
    """Names the furniture that smaller rooms have no space for, once it is known what goes and what you keep."""
    houses = [x[0] + "." for x in getattr(p, "smaller", ())]
    left = sorted(i for i, _o, choice in p.remove if choice != "keep" and ".inside." in i and i.rpartition(".")[2].rstrip("0123456789") in R.THINGS and i.startswith(tuple(houses)))
    if left:
        p.notes.append("the smaller rooms leave no space for this furniture, which is taken out: " + _few(left))


def _look(p, old, held, clash):
    spec = p.spec
    site = T.site(spec)
    was = T.site(old) if old and (old["buildings"] or old["towns"]) else None
    before = {q["id"]: (q["plan"].b, q["at"], q["turn"], q["level"]) for q in was.lots} if was else {}
    fresh = [q for q in site.lots if before.get(q["id"]) != (q["plan"].b, q["at"], q["turn"], q["level"])]
    if p.way not in ("undo", "back_to"):
        p.smaller = []
        p.notes += _rebuilt({q["id"]: q["plan"] for q in was.lots} if was else {}, fresh, {x["id"] for x in spec["buildings"]}, p.smaller)
    rects = {q["id"]: T.corners(q["plan"].plot(), q["at"], q["turn"]) for q in site.lots}
    # --- does it stand on dry land that is there
    names = {q["id"] for q in fresh}
    dug = bool(old) and any(old[k] != spec[k] for k in ("ponds", "streams", "springs", "dams", "falls"))
    cut = bool(old) and any(old[k] != spec[k] for k in ("size", "center"))
    for q in site.lots if site.ground else ():
        if not (q["id"] in names or dug or cut):
            continue
        c = rects[q["id"]]
        half = spec["size"] / 2
        if (q["id"] in names or cut) and (np.abs(c - spec["center"]) > half).any():
            clash(f"edge:{q['id']}", "off_the_ground", f"{q['id']} would stand over the edge of the ground, which reaches {half:g} m from {spec['center']}", ["allow"], [q["id"]])
        if (q["id"] in names or dug) and any(spec[k] for k in ("ponds", "streams", "springs", "dams", "falls")):
            u, v = np.meshgrid(np.linspace(0, 1, 9), np.linspace(0, 1, 9))
            pts = c[0] + (c[1] - c[0]) * u.reshape(-1, 1) + (c[3] - c[0]) * v.reshape(-1, 1)
            shore = M.land(spec, pts[:, 0], pts[:, 1])["shore"]
            i = int(shore.argmin())
            if shore[i] < 0.15 and (q["id"] in names or shore[i] < M.land(old, pts[:, 0], pts[:, 1])["shore"].min() - 1e-6):
                clash(f"water:{q['id']}", "footing_in_water", f"{q['id']} would stand in the water at ({pts[i, 0]:.1f}, {pts[i, 1]:.1f}), {0.15 - shore[i]:.1f} m too close", ["allow"], [q["id"]],
                      at=[round(float(v), 3) for v in pts[i]], short_by_m=round(float(0.15 - shore[i]), 3))
    # --- does it stand in another building
    joined = {frozenset((b["id"], b["join"].rpartition(".")[0])) for b in spec["buildings"] if b["join"]}
    new = {q["id"] for q in fresh}
    lots = site.lots
    for i, a in enumerate(lots):
        for b in lots[i + 1:]:
            if not {a["id"], b["id"]} & new or frozenset((a["id"], b["id"])) in joined or a["town"] and a["town"] == b["town"]:
                continue
            deep = T.overlap(_walls(a), _walls(b))
            if deep:
                clash(f"overlap:{a['id']}:{b['id']}", "buildings_overlap", f"{b['id']} would stand {deep:.1f} m into {a['id']}. Move one of them, or join them", ["allow"], [a["id"], b["id"]], deep_m=round(deep, 2))
    yours = [] if p.way in ("undo", "back_to") else E._artists(p.root, p.wid, set(), p.spec)
    if not yours:
        return
    # --- your own things: would one end up inside a wall, or lose what it hangs on
    mine = [x for x in p.parts if x.kind == "mesh" and _owner(spec, x.id)]
    there = E._find(p.wid) if p.root is not None else {}
    known = p.book["parts"] if p.book else {}
    changing = [x for x in mine if known.get(x.id, {}).get("key") != x.key]
    gone = [i for i in known if known[i]["kind"] == "mesh" and i not in {x.id for x in p.parts} and old and _owner(old, i)]
    if not changing and not gone:
        return
    old_tris = {i: _faces(there[i][0]) for i in [*(x.id for x in changing), *gone] if there.get(i) and there[i][0].type == "MESH"}
    old_box = {i: _box(t) for i, t in old_tris.items() if len(t)}
    things = []
    for o in sorted(yours, key=lambda o: o.name)[:E.MAX_ARTIST]:
        t = _faces(o)
        if len(t):
            things.append((o, t, _box(t)))
    reach = [(_owner(spec, x.id), x) for x in changing]
    around = {q["id"]: (np.array([*rects[q["id"]].min(0) - 4, q["level"] - 2]), np.array([*rects[q["id"]].max(0) + 4, q["level"] + q["plan"].plate + 14])) for q in lots}
    for q in fresh:  # a thing shut in by the new walls touches nothing, so nothing else would mention it
        turn, half = math.radians(q["turn"]), np.array([q["plan"].w, q["plan"].d]) / 2
        for o, _t, box in things:
            mid = (np.array(box[0]) + np.array(box[1]))[:2] / 2 - q["at"]
            here = np.array([mid[0] * math.cos(turn) + mid[1] * math.sin(turn), mid[1] * math.cos(turn) - mid[0] * math.sin(turn)])
            if q["id"] not in before and (np.abs(here) < half).all() and (np.array(box[1]) - np.array(box[0]))[:2].max() < half.min() * 2 and q["level"] - 0.5 < box[1][2] < q["level"] + q["plan"].plate:
                p.notes.append(f"{o.name} is now shut in under or inside {q['id']}. If it is only a leftover, delete_object takes it away")
    made = {}

    def shape(x):
        if x.id not in made:
            if x.made is None:
                x.made = E._once(x.key + x.id, x.make)
            t = _fan(x.made)
            low = around.get(_owner(spec, x.id), [np.full(3, -np.inf)])[0][2] + 2.05
            made[x.id] = (t, _box(t), _tree(t), _tree(t[t[:, :, 2].min(1) > low]))  # the last without what goes into the floor
        return made[x.id]
    trees = {}

    def before_tree(i):
        if i not in trees:
            trees[i] = _tree(old_tris[i])
        return trees[i]
    for o, t, box in things:
        tree = pts = None
        held_by = [i for i, b in old_box.items() if _meet(b, box, TOUCHES)]
        if held_by:
            tree, pts = _tree(t), _some(t)
            held_by = [i for i in held_by if before_tree(i).overlap(tree) or _near(before_tree(i), pts, TOUCHES)]
        near = [x for own, x in reach if own not in around or _meet(around[own], box)]
        close = [x for x in near if _meet(shape(x)[1], box, TOUCHES)]
        if not close and not held_by:
            continue
        tree, pts = tree or _tree(t), pts or _some(t)
        crossed = {i for i in held_by if before_tree(i).overlap(tree)}
        into = [x.id for x in close if x.id not in crossed and shape(x)[3] is not None and shape(x)[3].overlap(tree)]
        if into and not crossed and _start_up_cube(o):
            if not any(n.startswith(o.name + " ") for n in p.notes):
                p.notes.append(f"{o.name}, Blender's own start-up cube, is in the way of {into[0]}. delete_object takes it away")
        elif into and not crossed:
            clash("in:" + o.name, "goes_through_your_object", f"{o.name} would have {into[0]} going through it. leave keeps your object where it is", ["leave"], [o.name, *into[:4]])
        elif held_by and not any(x.id not in crossed and _near(shape(x)[2], pts, TOUCHES) or x.id in crossed and shape(x)[2].overlap(tree) for x in close):
            rest = [i for i, got in there.items() if i not in old_tris and known.get(i, {}).get("kind") == "mesh" and _meet(_box(_faces(got[0])), box, TOUCHES)]
            if not any(_near(_tree(_faces(there[i][0])), pts, TOUCHES) for i in rest):
                clash("off:" + o.name, "loses_its_support", f"{o.name} hangs on or stands against {held_by[0]}, which would move away from it. leave keeps your object where it is; move it yourself afterwards", ["leave"], [o.name, held_by[0]])


def _walls(q):
    p = q["plan"]
    a, f, b = p.platform()
    return T.corners((-a, -f, a, b), q["at"], q["turn"])


def _owner(spec, ident):
    """The building or town a part belongs to. None for a part of something else."""
    one = ident.split(".")
    if any(one[0] == b["id"] for b in spec["buildings"]):
        return one[0]
    if any(one[0] == t["id"] for t in spec["towns"]):
        return ".".join(one[:2]) if len(one) > 2 and (one[1].isdigit() or one[1].startswith("stall")) else one[0]
    return None



# ---------------------------------------------------------------- looking at what stands

STEP = 0.35  # metres between the places a walker is tried
BODY = (0.24, (0.5, 1.05, 1.6))  # half width of a walker, and the heights it is felt at


def _sockets(q):
    """Places other things join on to, in the world."""
    p, st = q["plan"], q["plan"].steps()

    def at(x, y, z):
        dx, dy = T.turned(x, y, q["turn"])
        return [round(q["at"][0] + dx, 3), round(q["at"][1] + dy, 3), round(q["level"] + z, 3)]
    _h, _o, x, ks = p.side("front", 0)
    i = ks.index(p.door_bay) if p.door_bay in ks else len(ks) // 2
    mid = float(x[i] + x[i + 1]) / 2
    foot = -st["out"] - st["n"] * st["go"] if st else -p.platform()[1]
    out = {"landing": at(mid, foot, 0), "door": at(mid, -p.d / 2, p.floor), "left": at(-p.w / 2, 0, p.floor), "right": at(p.w / 2, 0, p.floor), "back": at(0, p.d / 2, p.floor)}
    roofs = dict(p.roofs())
    if "roof" in roofs:
        f = roofs["roof"]
        a, c = (f.C, f.A) if f.across else (f.A, f.C)
        for n, sx in (("eave_left", -1), ("eave_right", 1)):
            out[n] = at(sx * (a - 0.25), -c + 0.25, float(f.under(sx * (a - 0.25), -c + 0.25)) - 0.2)
    return out


def _leaf_way(q, name):
    """The leaf of a door: the sign it opens with. None if the name is not a leaf's."""
    bits = name.split(".")
    if len(bits) != 4 or not bits[3].startswith("leaf"):
        return None
    p = q["plan"]
    if bits[0] == "inside":
        w = _inner_door(q, name)
        return w and w["hand"]
    ks = p.side(bits[0], int(bits[1]) - 1)[3]
    h = p.opening(bits[0], int(bits[1]) - 1, ks.index(int(bits[2]))) if int(bits[2]) in ks else None
    return Q.leaves(h)[int(bits[3][4:]) - 1][2] if h and h["kind"] == "door" else None


def _inner_door(q, name):
    """The wall between two rooms that a part such as inside.1.0_0_to_1_0.leaf1 belongs to, if it has a door."""
    _in, st, pair, _part = name.split(".")
    return next((w for w in q["plan"].inside.walls if w["st"] == int(st) - 1 and w["name"] == pair and w["door"] is not None), None) if q["plan"].inside else None


class _Around:
    """Every visible surface near some buildings, once, with whose it is."""

    def __init__(self, root, wid, lo, hi, skip):
        self.names, self.parts, self.tris, self.box, self.objects = [], [], [], [], []
        for o in _scene().objects:
            if not (o.type in S.SURFACES or S.shows(o)) or not o.visible_get() or o.hide_render or o in skip:
                continue
            tag = str(o.get(E.TAG, ""))
            part = tag[len(wid) + 1:] if tag.startswith(wid + "/") else None
            if part and (part.endswith(".water") or o.modifiers.get("World Scatter")):
                continue
            t = _faces(o)
            if not len(t):
                continue
            b = _box(t)
            if (b[1][:2] < lo).any() or (b[0][:2] > hi).any():
                continue
            self.names.append(o.name)
            self.parts.append(part)
            self.tris.append(t)
            self.box.append(b)
            self.objects.append(o)
        self.trees = {}

    def tree(self, i):
        if i not in self.trees:
            self.trees[i] = _tree(self.tris[i])
        return self.trees[i]

    def crossing(self, a, b, but=()):
        """The first thing a straight line runs into."""
        got = self.first(a, b, but)
        return got and got[1]

    def first(self, a, b, but=()):
        """The same with how far away it is: metres and thing, or None."""
        a, b = np.asarray(a, float), np.asarray(b, float)
        n = float(np.linalg.norm(b - a))
        lo, hi = np.minimum(a, b), np.maximum(a, b)
        best = None
        for i, bx in enumerate(self.box):
            if i in but or not _meet((lo, hi), bx, 0.01):
                continue
            hit = self.tree(i).ray_cast(a.tolist(), ((b - a) / n).tolist(), n)
            if hit[0] is not None and (best is None or hit[3] < best[0]):
                best = (hit[3], i)
        return best


def op_building_check(args):
    root = E._root(_world(args))
    if root is None:
        raise OpError(f"there is no editable world named {_world(args)!r}")
    book = E._book(root)
    spec, wid = book["spec"], book["id"]
    site = T.site(spec)
    want = args.get("id")
    lots = [q for q in site.lots if want is None or q["id"] == want or q["town"] == want]
    if not lots:
        have = [b["id"] for b in spec["buildings"]] + [t["id"] for t in spec["towns"]]
        raise OpError(f"{want!r} is not a building or town here; there is: {', '.join(have) or 'none'}" if want else "this world has no buildings yet; make one with building_make")
    rects = np.vstack([T.corners(q["plan"].plot(), q["at"], q["turn"]) for q in lots])
    lo, hi = rects.min(0) - 6, rects.max(0) + 6
    towns = [r for r in site.towns if any(q["town"] == r["t"]["id"] for q in lots)]
    for r in towns:
        for s in r["streets"]:
            lo, hi = np.minimum(lo, s["line"].min(0) - 1), np.maximum(hi, s["line"].max(0) + 1)
    there = E._find(wid)
    ground = there.get("ground", [None])[0]
    begin = None if args.get("from") is None else np.asarray(W._pair(args["from"], "from", -20000, 20000), float)
    fields = {}  # how far from each building outside a town a walk to it may go
    for q in lots:
        if not q["town"]:  # a house outside a town has a way in of its own: straight up to its door
            foot = np.array(_sockets(q)["landing"][:2])
            out = foot - np.array(q["at"])
            start = foot + out / max(np.hypot(*out), 1e-6) * 4
            own = np.vstack([T.corners(q["plan"].plot(), q["at"], q["turn"]), start])
            fields[q["id"]] = start, own.min(0) - 6, own.max(0) + 6  # no farther than its own plot
    around = _Around(root, wid, np.min([lo, *(f[1] for f in fields.values())], 0), np.max([hi, *(f[2] for f in fields.values())], 0), {ground} if ground else set())
    index = {n: i for i, n in enumerate(around.parts) if n}
    land = E._land_now(ground, spec) if ground is not None and spec["size"] else None
    problems, doors, passes, blocked = [], {}, {}, []

    def say(kind, about, text, **more):
        problems.append({"kind": kind, "about": about, "say": text, **more})
    for q in lots:
        _posts(q, there, say)
        for name in _hangs(q, there):
            doors[f"{q['id']}.{name}"] = _swing(q, name, there, around, index, say)
        _clear(q, around, index, there, say)
        got = _doorway(q, around, index, say)
        if got:
            passes[q["id"]] = got
    walks, note = [], None
    for q in lots if begin is not None else ():
        if T.overlap(_walls(q), begin + np.array([[-0.05, -0.05], [0.05, -0.05], [0.05, 0.05], [-0.05, 0.05]])):
            note, begin = f"from lies inside {q['id']}, so the walk began at the way in instead", None
            break
    alone = [q for q in lots if not q["town"]]
    ways = [(r, [q for q in lots if q["town"] == r["t"]["id"]], begin if begin is not None else r["streets"][0]["line"][0]) for r in towns]
    if begin is not None and alone:
        ways.append((None, alone, begin))
    for q in alone if begin is None else ():
        ways.append((None, [q], fields[q["id"]][0]))
    for r, some, start in ways:
        a, b = fields[some[0]["id"]][1:] if r is None and begin is None else (lo, hi)
        walks.append(_walk(np.asarray(start, float), some, around, index, land, a, b, say, r))
    indoors = {q["id"]: _indoors(q, around, index, say) for q in lots if q["plan"].inside}
    if len(indoors) > 3 and not any("not_reached" in v for v in indoors.values()):
        indoors = f"all {sum(len(v['rooms']) for v in indoors.values())} rooms of {len(indoors)} buildings reached from their front doors"
    loose = _loose(around, land, spec, wid, say)
    res = {"world": root.name, "buildings": len(lots), "ok": not problems, "problems": problems[:40], "walk": walks[0] if len(walks) == 1 else walks, **({"indoors": indoors} if indoors else {}),
           "doors": {k: v for k, v in doors.items() if v < 90} or f"all {len(doors)} leaves open to 90 degrees", "standing_checked": loose, **_warn([f"{x['about']}: {x['say']}" for x in problems])}
    if note:
        res["note"] = note
    if len(problems) > 40:
        res["more_problems"] = len(problems) - 40
    if len(lots) == 1:
        res["sockets"] = _sockets(lots[0])
        if passes:
            res["front_door"] = passes[lots[0]["id"]]
        res["bays"] = [lots[0]["plan"].nx, lots[0]["plan"].ny]
        res["free_openings"] = sorted(f"{s}.{st + 1}.{k}" for s in B.SIDES for st in range(lots[0]["plan"].storeys) for k in lots[0]["plan"].side(s, st)[3])[:80]
    return res


def _posts(q, there, say):
    """Posts stand in straight rows at even steps, measured where they are now."""
    rows = {}
    for i, got in there.items():
        if i.startswith(q["id"] + ".post.") and len(got) == 1:
            _p, st, x, y = i[len(q["id"]) + 1:].split(".")
            m = got[0].matrix_world.translation
            u, v = T.turned(m.x - q["at"][0], m.y - q["at"][1], -q["turn"])
            rows[(st, int(x), int(y))] = (u, v)
    p = q["plan"]
    for (st, x, y), (u, v) in rows.items():
        a, c = p.half(int(st) - 1)
        ex = float(np.clip((x + p.nx // 2 - p.nx / 2) * p.bay, -a, a))
        ey = float(np.clip((y + p.ny // 2 - p.ny / 2) * p.bay, -c, c))
        off = math.hypot(u - ex, v - ey)
        if off > 0.01:
            say("post_out_of_line", f"{q['id']}.post.{st}.{x}.{y}", f"stands {off:.2f} m off its row; it was moved by hand", by_m=round(off, 3))


def _hangs(q, there):
    n = len(q["id"]) + 1
    return [i[n:] for i, got in there.items() if i.startswith(q["id"] + ".") and len(got) == 1 and _leaf_way(q, i[n:]) is not None]


def _swing(q, name, there, around, index, say):
    """How far a leaf opens from shut, in degrees, before it meets something."""
    ident = f"{q['id']}.{name}"
    o, way = there[ident][0], _leaf_way(q, name)
    co = _faces(o)
    hinge = np.array(o.matrix_world.translation)
    bay = name.rpartition(".")[0]
    side, st, _k = bay.split(".")
    inner = _inner_door(q, name) if side == "inside" else None
    own = {index.get(f"{q['id']}.{n}") for n in (name, f"{bay}.door", *((f"{bay}.wall", "inside") if inner else (f"{side}.{st}.wall", f"{side}.{st}.timbers", "openings", "body")), *(f"{bay}.leaf{i}" for i in (1, 2)))}
    shut = _wrap(q["turn"] + (inner["turn"] if inner else B.TURN[side]))
    now = math.degrees((o.matrix_world.to_euler().z - shut) * way)
    now = (now + 180) % 360 - 180
    near = [i for i, b in enumerate(around.box) if i not in own and _meet((hinge - [3.4, 3.4, 0.1], hinge + [3.4, 3.4, 3.4]), b)]
    for deg in range(10, 91, 10):
        x, y = T.turned(co[..., 0] - hinge[0], co[..., 1] - hinge[1], (deg - now) * way)
        t = _tree(np.stack([x + hinge[0], y + hinge[1], co[..., 2] + 0.012], -1))
        for i in near:
            if around.tree(i).overlap(t):
                say("door_blocked", ident, f"opens only {deg - 10} degrees before it meets {around.names[i]}", by=around.names[i])
                return deg - 10
    return 90


def _clear(q, around, index, there, say):
    """Nothing stands across a doorway or right in front of a window."""
    p = q["plan"]
    for side in B.SIDES:
        for st in range(p.storeys):
            half, far, _x, ks = p.side(side, st)
            for i, k in enumerate(ks):
                h = p.opening(side, st, i)
                if h is None or h["kind"] == "open":
                    continue
                name = f"{q['id']}.{side}.{st + 1}.{k}"
                own = {index.get(n) for n in (f"{name}.window", f"{name}.door", f"{name}.leaf1", f"{name}.leaf2", f"{q['id']}.openings")}
                z = q["level"] + p.floor + st * p.high
                a = B.TURN[side]
                deep = p.thick + (0.5 if h["kind"] == "door" else 0.25)
                out = 0.55 if h["kind"] == "door" else 0.35
                hit = set()
                for u in (-0.3, 0.0, 0.3):
                    for v in (0.2, 0.5, 0.85):
                        ends = []
                        for y in (-out, deep):
                            x1, y1 = T.turned(h["at"] + u * h["w"], y - far, a)
                            x2, y2 = T.turned(x1, y1, q["turn"])
                            ends.append((q["at"][0] + x2, q["at"][1] + y2, z + h["lo"] + v * (h["hi"] - h["lo"])))
                        got = around.crossing(*ends, but=own)
                        eaves = v > 0.8 and (around.parts[got] or "").startswith(f"{q['id']}.roof") if got is not None else False  # its own low eaves may shade the top
                        if got is not None and not (h["kind"] == "window" and (eaves or _low(around.parts[got], h["lo"]))):
                            hit.add(around.names[got])
                if hit:
                    say("opening_blocked", name, f"the {h['kind']} has {', '.join(sorted(hit)[:3])} across it", by=sorted(hit)[:6])


LOW, STOOP, NARROW = 1.6, 1.9, 0.6  # a front door that nobody walks through, one that a tall person ducks under, and one that is too tight


def _doorway(q, around, index, say):
    """How wide and high the front door is between its frame, measured, with its leaves left out."""
    p = q["plan"]
    _half, far, _x, ks = p.side("front", 0)
    h = p.opening("front", 0, ks.index(p.door_bay)) if p.door_bay in ks else None
    if h is None or h["kind"] != "door":
        return None
    name = f"{q['id']}.front.1.{h['k']}"
    leaves = {index.get(f"{name}.leaf{i}") for i in (1, 2)}
    y, z = max(p.thick, 0.12) - 0.01 - far, q["level"] + p.floor

    def at(x, up):
        a, b = T.turned(x, y, q["turn"])
        return q["at"][0] + a, q["at"][1] + b, z + up
    side = lambda way: around.first(at(h["at"], 0.3), at(h["at"] + way * h["w"], 0.3), leaves)
    left, right, up = side(-1), side(1), around.first(at(h["at"] - h["w"] / 2 + 0.2, 0.3), at(h["at"] - h["w"] / 2 + 0.2, h["hi"] + 1), leaves)
    if not (left and right and up):
        return None  # its frame was taken out or moved
    wide, high = left[0] + right[0], up[0] + 0.3
    if high < LOW or wide < NARROW:
        say("door_too_small", f"{name}.door", f"is {wide:.2f} m wide and {high:.2f} m high inside its frame, and nobody walks through that", width_m=round(wide, 2), height_m=round(high, 2))
    return {"clear_width": round(wide, 2), "clear_height": round(high, 2), **({"note": "a tall person has to duck"} if LOW <= high < STOOP else {})}


def _low(part, lo):
    """A piece of furniture that belongs under a window: what stands on it may be seen through the window."""
    kind = (part or "").split(".")[-1].rstrip("0123456789")
    return kind in R.THINGS and part.split(".")[-4:-3] == ["inside"] and R.THINGS[kind][2] <= lo + 0.03


PACE, SLIM, FELT = 0.12, 0.22, (0.28, 0.75, 1.2, 1.65)  # indoors: metres between places, half width of a walker, heights it is felt at


def _indoors(q, around, index, say):
    """Walk from the front door through every room on every floor. Doors are pushed open; anything else that stands in the way counts."""
    p, inside = q["plan"], q["plan"].inside
    n = len(q["id"]) + 1
    lo, hi = T.corners((-p.w / 2 - 1, -p.d / 2 - 1, p.w / 2 + 1, p.d / 2 + 1), q["at"], q["turn"]).min(0), T.corners((-p.w / 2 - 1, -p.d / 2 - 1, p.w / 2 + 1, p.d / 2 + 1), q["at"], q["turn"]).max(0)
    box = (np.array([*lo, q["level"]]), np.array([*hi, q["level"] + p.plate + 4]))
    solid = [i for i, b in enumerate(around.box) if _meet(b, box) and not (around.parts[i] or "").split(".")[-1].startswith("leaf")]

    def tree(but=()):
        rows = [i for i in solid if i not in but]
        return _tree(np.concatenate([around.tris[i] for i in rows])), np.concatenate([np.full(len(around.tris[i]), i) for i in rows])

    def world(x, y):
        dx, dy = T.turned(x, y, q["turn"])
        return q["at"][0] + dx, q["at"][1] + dy

    def felt(find, who, x, y, z, heights=FELT):
        a, b = world(x, y)
        for h in heights:
            got = find((a, b, z + h), SLIM)
            if got[0] is not None:
                return int(who[got[2]])
        return -1
    all_, who = tree()
    reached, lost, begin = {}, [], 0.0
    for st, rooms in enumerate(inside.levels):
        z = q["level"] + p.floor + st * p.high + R.FLOOR
        if st and begin is not None:  # up the stairs, feeling for what stands on them or hangs over them
            own = {index.get(f"{q['id']}.{m}") for m in (f"inside.{st}.stairs", "inside")}
            t, of = tree(own)
            path = inside.stair.path()
            hit = next((h for x, y, up in path if (h := felt(t.find_nearest, of, x, y, z - p.high + up, (0.45, 0.9, 1.35, 1.7))) >= 0), None)
            if hit is not None:
                say("stairs_blocked", f"{q['id']}.inside.{st}.stairs", f"{around.names[hit]} is in the way on the stairs from floor {st} to floor {st + 1}", by=around.names[hit])
                begin = None
            else:
                begin += sum(math.dist(a, b) for a, b in zip(path, path[1:]))
        if begin is None:
            lost += [r.key for r in rooms]
            continue
        x0, y0, x1, y1 = inside.inner[st]
        xs, ys = np.arange(x0 + 0.06, x1, PACE), np.arange(y0 + 0.06, y1, PACE)
        stop = np.array([[felt(all_.find_nearest, who, x, y, z) for y in ys] for x in xs])
        free = stop < 0
        _room, at = inside.first(st)
        d = np.hypot(xs[:, None] - at[0], ys[None] - at[1])
        d[~free] = np.inf
        far = np.full(free.shape, np.inf)
        first = np.unravel_index(d.argmin(), d.shape)
        if d[first] <= 0.6:
            far[first] = begin
            heap = [(begin, *(int(v) for v in first))]
            while heap:
                c, i, j = heapq.heappop(heap)
                if c > far[i, j]:
                    continue
                for a, b in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)):
                    u, v = i + a, j + b
                    if 0 <= u < len(xs) and 0 <= v < len(ys) and free[u, v] and free[i, v] and free[u, j] and c + PACE * math.hypot(a, b) < far[u, v] - 1e-9:
                        far[u, v] = c + PACE * math.hypot(a, b)
                        heapq.heappush(heap, (far[u, v], u, v))
        for r in rooms:
            a, b, c, e = r.rect
            mine = np.ix_((xs > a + 0.3) & (xs < c - 0.3), (ys > b + 0.3) & (ys < e - 0.3))
            best = far[mine].min() if far[mine].size else np.inf
            if np.isfinite(best):
                reached[r.key] = round(float(best), 1)
                continue
            lost.append(r.key)
            near = set()
            for w, way in r.doors[:1]:
                m = np.array([w["at"], w["door"]] if w["way"] == "x" else [w["door"], w["at"]])
                close = np.hypot(xs[:, None] - m[0], ys[None] - m[1]) < 1.0
                near |= {around.names[int(i)] for i in np.unique(stop[close & (stop >= 0)]) if around.parts[int(i)] is None or around.parts[int(i)][n:].split(".")[-1].rstrip("0123456789") in R.THINGS}
            say("room_not_reached", f"{q['id']}.{r.key}", f"the {r.use.replace('_', ' ')} cannot be walked to from the front door" + (f"; near its door stand {', '.join(sorted(near)[:4])}" if near else ""), near=sorted(near)[:6])
        if inside.stair and st < p.storeys - 1:  # the foot of the next flight
            s = inside.stair
            d = np.hypot(xs[:, None] - (s.x0 + s.wide / 2), ys[None] - (s.y0 - 0.3))
            d[~np.isfinite(far)] = np.inf
            i = np.unravel_index(d.argmin(), d.shape)
            begin = float(far[i] + d[i]) if d[i] < 0.6 else None
            if begin is None:
                say("stairs_blocked", f"{q['id']}.inside.{st + 1}.stairs", f"the foot of the stairs on floor {st + 1} cannot be walked to")
    return {"rooms": reached, **({"not_reached": lost} if lost else {})}


def _walk(start, lots, around, index, land, lo, hi, say, r):
    """Try every place a person could stand, walk out from the way in, and see which doors are reached."""
    n, m = (int((b - a) / STEP) + 1 for a, b in zip(lo, hi))
    if n * m > 90_000:
        raise OpError("that is too much ground to walk at once; give id for one building or town")
    x, y = np.meshgrid(lo[0] + np.arange(n) * STEP, lo[1] + np.arange(m) * STEP, indexing="ij")
    flat = np.column_stack([x.ravel(), y.ravel()])
    if land is not None:
        z = land.at(land.z, flat[:, 0], flat[:, 1])
        ok = land.inside(flat[:, 0], flat[:, 1]) & (land.at(land.shore, flat[:, 0], flat[:, 1]) > 0)
    else:
        z, ok = np.full(len(flat), float(np.median([q["level"] for q in lots]))), np.ones(len(flat), bool)
    thin = set()
    keep = []
    for i, t in enumerate(around.tris):
        part = around.parts[i] or ""
        if part.endswith((".paving", ".steps")) or part.split(".")[-1].startswith("leaf") or around.box[i][1][2] - around.box[i][0][2] < 0.16:
            thin.add(i)
            continue
        here = t[(t[:, :, 2].min(1) < float(np.median(z)) + 14)]
        base = _ground_under(here, land, z)
        here = here[(here[:, :, 2].min(1) < base + 2.0) & (here[:, :, 2].max(1) > base + 0.25)]
        if len(here):
            keep.append((i, here))
    who = np.concatenate([np.full(len(t), i) for i, t in keep]) if keep else np.zeros(0, int)
    tree = _tree(np.concatenate([t for _i, t in keep])) if keep else None
    stop = np.full(len(flat), -1)
    feet = {q["id"]: np.array(_sockets(q)["landing"][:2]) for q in lots}
    if tree is not None:
        find = tree.find_nearest
        for i, (a, b, c) in enumerate(zip(flat[:, 0].tolist(), flat[:, 1].tolist(), z.tolist())):
            if ok[i]:
                for h in BODY[1]:
                    got = find((a, b, c + h), BODY[0])
                    if got[0] is not None:
                        stop[i] = who[got[2]]
                        break
    free = (ok & (stop < 0)).reshape(n, m)
    grade = z.reshape(n, m)

    def cell(p):
        i, j = (int(np.clip(round((v - a) / STEP), 0, k - 1)) for v, a, k in zip(p, lo, (n, m)))
        if free[i, j]:
            return i, j
        c = np.argwhere(free)
        if not len(c):
            return None
        d = np.hypot(c[:, 0] - i, c[:, 1] - j)
        return tuple(int(v) for v in c[d.argmin()]) if d.min() <= 3 else None
    first = cell(start)
    far = np.full((n, m), np.inf)
    if first is not None:
        far[first] = 0
        heap = [(0.0, *first)]
        while heap:
            d, i, j = heapq.heappop(heap)
            if d > far[i, j]:
                continue
            for a in (-1, 0, 1):
                for b in (-1, 0, 1):
                    u, v = i + a, j + b
                    if (a or b) and 0 <= u < n and 0 <= v < m and free[u, v] and free[i, v] and free[u, j]:
                        w = STEP * math.hypot(a, b)
                        if abs(grade[u, v] - grade[i, j]) <= 0.7 * w and d + w < far[u, v] - 1e-9:
                            far[u, v] = d + w
                            heapq.heappush(heap, (d + w, u, v))
    out = {"from": [round(float(v), 2) for v in start], "reached": {}, "not_reached": []}
    if r is not None:
        out["town"] = r["t"]["id"]
    for q in lots:
        if q["plan"].b["style"] == "stall" or "stall" in q["id"].split(".")[-1]:
            dx, dy = T.turned(0, -q["plan"].d / 2 - 0.75, q["turn"])
            feet[q["id"]] = np.array(q["at"]) + [dx, dy]
        p = feet[q["id"]]
        out_ = p - np.array(q["at"])
        c = cell(p + out_ / max(np.hypot(*out_), 1e-6) * 0.35)
        if c is not None and np.isfinite(far[c]):
            out["reached"][q["id"]] = round(float(far[c]), 1)
        else:
            i, j = (int(np.clip(round((v - a) / STEP), 0, k - 1)) for v, a, k in zip(p, lo, (n, m)))
            near = stop.reshape(n, m)[max(i - 4, 0):i + 5, max(j - 4, 0):j + 5]
            names = sorted({around.names[int(v)] for v in near[near >= 0]} - {around.names[index[k]] for k in index if k.startswith(q["id"] + ".")})
            out["not_reached"].append(q["id"])
            say("no_way_there", q["id"], "cannot be walked to from the way in" + (f"; near its door stand {', '.join(names[:4])}" if names else ""), near=names[:6])
    return out


def _ground_under(tris, land, z):
    if land is None or not len(tris):
        return float(np.median(z))
    mid = tris.mean(1)
    inside = land.inside(mid[:, 0], mid[:, 1])
    out = np.full(len(tris), float(np.median(z)))
    out[inside] = land.at(land.z, mid[inside, 0], mid[inside, 1])
    return out


def _loose(around, land, spec, wid, say):
    """Things that stand on nothing: your own objects and what a town is furnished with."""
    n = 0
    for i, (name, part) in enumerate(zip(around.names, around.parts)):
        if part is not None:
            own = _owner(spec, part)
            if own is None or part.split(".")[-1].rstrip("0123456789") not in (R.THINGS if ".inside." in part else F.MAKE):
                continue
        elif around.objects[i].animation_data and around.objects[i].animation_data.action:
            continue
        n += 1
        p = np.unique(around.tris[i].reshape(-1, 3), axis=0)
        low = p[p[:, 2] < p[:, 2].min() + 0.03]
        low = low[np.linspace(0, len(low) - 1, min(24, len(low))).astype(int)]
        gap = np.inf
        if land is not None:
            here = low[land.inside(low[:, 0], low[:, 1])]
            if len(here):
                gap = float((here[:, 2] - land.at(land.z, here[:, 0], here[:, 1])).min())
        elif spec["size"] is None:
            gap = float(low[:, 2].min())
        if gap <= E.TOUCH:
            continue
        pts = _some(around.tris[i], 120)
        held = False
        for j, b in enumerate(around.box):
            if j != i and _meet(b, around.box[i], E.TOUCH) and (_near(around.tree(j), pts, E.TOUCH) or around.tree(j).overlap(around.tree(i))):
                held = True
                break
            if j != i and not held and _meet(b, (around.box[i][0] - [0, 0, 3], around.box[i][1]), 0.0):
                for q in low[:8]:
                    hit = around.tree(j).ray_cast((q[0], q[1], q[2] + 0.02), (0, 0, -1), 3.0)
                    if hit[0] is not None:
                        gap = min(gap, hit[3] - 0.02)
        if not held and gap > E.TOUCH:
            say("unsupported", part or name, f"hangs in the air{f', {gap:.2f} m above what is under it' if np.isfinite(gap) else ''}, and touches nothing", **({"gap_m": round(gap, 3)} if np.isfinite(gap) else {}))
    return n


# ---------------------------------------------------------------- short requests

def _world(args):
    """The world a request is about: the one it names, or the only one there is."""
    if args.get("world"):
        return _name(args, "world")
    have = [c.name for c in bpy.data.collections if c.get(E.BOOK)]
    if len(have) > 1:
        raise OpError(f"world must say which: {', '.join(have)}")
    return have[0] if have else "World"


def _start_up_cube(o):
    """Blender's own cube, as every new file has it. Nobody made it, so nobody has to be asked."""
    return o.name == "Cube" and len(o.data.vertices) == 8 and tuple(o.dimensions) == (2, 2, 2) and o.matrix_world == mathutils.Matrix() and not (o.children or o.modifiers or o.animation_data or o.data.shape_keys)


def _floor(at):
    """How high the scene's own floor is at a place, looking down from far above. None where nothing there would carry a building:
    a cube or a table under its middle is a thing, not a floor."""
    dg = bpy.context.evaluated_depsgraph_get()
    seen = [_scene().ray_cast(dg, (at[0] + dx, at[1] + dy, 1e4), (0, 0, -1)) for dx in (-3, 0, 3) for dy in (-3, 0, 3)]
    z = np.array([where.z for hit, where, *_ in seen if hit])
    if len(z) < 7 or (np.abs(z - np.median(z)) < 0.3).sum() < 7:
        return None
    return round(float(np.median(z)), 4)


def _warn(told, notes=()):
    """What must be read even where a batch shows one line for each step."""
    told = [*told, *(n for n in notes if "delete_object" in n)]
    return {"warnings": told[:6] + ([f"and {len(told) - 6} more"] if len(told) > 6 else [])} if told else {}


def _said(args, rules):
    """The settings a request gives. An empty one says nothing, but for the way of building, where it means: that of the world."""
    return {k: v for k, v in args.items() if k in rules and (v is not None or k == "construction")}


def _short(args, key, rules):
    world = _world(args)
    root = E._root(world)
    ident = E._ident(args.get("id"), "a building" if key == "buildings" else "a town")
    row = {"id": ident, **_said(args, rules)}
    if args.get("remove"):
        row = {"id": ident, "remove": True}
    old = next((x for x in E._book(root)["spec"][key] if x["id"] == ident), None) if root else None
    sized = root is not None and E._book(root)["spec"]["size"]
    change = {key: [row]}
    if old is None and not args.get("remove"):
        if key == "buildings" and "at" not in row and "join" not in row:
            row["at"] = [0.0, 0.0]
        if key == "towns" and "at" not in row:
            row["at"] = [0.0, 0.0]
        if key == "buildings" and not sized and "level" not in row and "at" in row:
            z = _floor(E._changed(None, {key: [row]})[key][0]["at"])
            if z is not None:
                row["level"] = z
    ask = {"world": world, "change": change, "resolve": args.get("resolve") or {}}
    p = E._work(ask)
    res = E._brief(p)
    if p.conflicts or args.get("preview"):
        return {**_warn([f"nothing was written: {c['say']} (resolve id {c['id']}: {' or '.join(c['choices'])})" for c in p.conflicts], p.notes), "world": world, "id": ident, "changed": False, "conflicts": p.conflicts, "would_create": len(p.create), "would_update": sorted(p.update), "would_remove": res["remove"],
                "notes": p.notes, "next": "nothing was written. " + ("Ask the artist, then send the same request again with resolve, such as " + str({c["id"]: (c["choices"] or ["-"])[0] for c in p.conflicts[:2]}) if p.conflicts else "Send it again without preview to make it")}
    if not p.empty:
        E._commit(p, E._summary(ask))
    out = {"world": world, "id": ident, "changed": not p.empty, "revision": E._book(p.root)["revision"], "created": len(p.create), "updated": sorted(p.update)[:60], "removed": res["remove"][:60], "notes": p.notes,
           "triangles": res["cost"]["triangles_after"], **_warn([], p.notes)}
    if not args.get("remove"):
        site = T.site(p.spec)
        lots = [q for q in site.lots if q["id"] == ident or q["town"] == ident]
        if key == "buildings":
            q = lots[0]
            out.update(bays=[q["plan"].nx, q["plan"].ny], size_m=[round(q["plan"].w, 2), round(q["plan"].d, 2), round(max([q["plan"].plate + 0.0] + [float(f.top()) for _n, f in q["plan"].roofs()]), 2)], at=list(q["at"]), level=q["level"], sockets=_sockets(q))
            if q["plan"].inside:
                rooms = q["plan"].inside.rooms()
                out["rooms"] = {r.key: r.use for r in rooms}
                if q["plan"].b["inside"] == "furnished":
                    out["left_out"] = {r.key: r.left_out for r in rooms if r.left_out}
        else:
            out["lots"] = {q["id"].rpartition(".")[2]: q["plan"].b["style"] for q in lots}
    return out


def op_building_make(args):
    ident = args.get("id")
    town, dot, lot = ident.partition(".") if isinstance(ident, str) else ("", "", "")
    if not dot:
        return _short(args, "buildings", B.RULES)
    # A house in a town, by the name its parts carry in the scene: market.3.
    root = E._root(_world(args))
    spec = E._book(root)["spec"] if root else {"towns": []}
    there = next((t for t in spec["towns"] if t["id"] == town), None)
    if there is None or not (any(q["id"] == ident for q in T.site(spec).lots) or any(o["lot"] == lot for o in there.get("lots") or [])):
        raise OpError(f"no town here has a house {ident}. A house in a town is TOWN.NUMBER, such as market.3; a building of its own has an id without a dot")
    want = {"style": "none"} if args.get("remove") else _said(args, B.RULES)
    if not want:
        raise OpError(f"say what to change about {ident}, such as style or storeys")
    return {**_short({**{k: args[k] for k in ("world", "preview", "resolve") if k in args}, "id": town, "lots": {lot: want}}, "towns", T.RULES), "house": ident}


def op_town_make(args):
    return _short(args, "towns", T.RULES)


OPS = {"building_make": op_building_make, "town_make": op_town_make, "building_check": op_building_check}
