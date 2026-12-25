"""Fish and birds that live in an editable world, as one of its lists.

A group is two things in the file: its ways (one closed line for each animal, which an artist can bend in edit mode) and
its body (a mesh all of them wear). A modifier on the ways draws the animals from the time alone."""

import math

import bpy
import numpy as np

from . import editable_math as M
from . import editable_plants as F
from . import fauna_build as B
from . import fauna_math as A
from . import ops_editable as E
from . import ops_worlds as W
from . import plant_build
from . import shapes as S
from .ops import OpError
from .ops_water import _Kit

MOST = 200
TABLE = {"goes": ("run", "tip", "bank"), "holds": ("fold", "legs", "beat"), "beats": ("count", "look", "bow")}
E.EXTRA.update({**{k: ("FLOAT_VECTOR", "vector") for k in (*TABLE, "own", "folded", "limb")}})
E.TIMES += [*TABLE, "own"]
ASK = ("kind", "count", "size", "at", "reach", "on", "height", "speed", "rest", "round", "awake", "together")


class _Animals(_Kit):
    name = "animals"
    plants = False  # nothing grows otherwise because of them
    default = {"kind": None, "count": 6, "size": None, "at": None, "reach": None, "on": None, "height": None, "speed": None, "rest": 8.0, "round": 60.0, "awake": None, "together": False}
    rules = {"kind": "kind", "count": "count", "size": (0.02, 20), "at": "xy", "reach": (0.5, 5000), "on": "places", "height": (0.5, 500), "speed": (0.02, 60), "rest": (1, 600), "round": (8, 600), "awake": "awake", "together": "bool"}

    def check(self, k, v, label, item):
        want = self.rules.get(k)
        if v is None or not isinstance(want, str) or want == "xy":
            return super().check(k, v, label, item)
        if want == "kind":
            if v not in A.KINDS:
                raise OpError(f"{label}.kind must be one of: {', '.join(A.KINDS)}")
            return v
        if want == "count":
            if isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= MOST:
                raise OpError(f"{label}.count must be a whole number from 1 to {MOST}")
            return v
        if want == "bool":
            if not isinstance(v, bool):
                raise OpError(f"{label}.{k} must be true or false")
            return v
        if want == "awake":
            if not isinstance(v, list) or len(v) != 2:
                raise OpError(f"{label}.awake must be [from, until] in seconds")
            v = [self._num(q, 0, 100000, f"{label}.awake") for q in v]
            if v[0] >= v[1]:
                raise OpError(f"{label}.awake must be [from, until], and until comes after from")
            return v
        if not isinstance(v, list) or not 1 <= len(v) <= 32:
            raise OpError(f"{label}.on lists 1 to 32 places: [x, y], the id of a bridge, or the name of an object of yours")
        out = []
        for q in v:
            if isinstance(q, str) and 0 < len(q) <= 63:
                out.append(q)
            elif isinstance(q, list) and len(q) == 2:
                out.append([self._num(x, -20000, 20000, f"{label}.on") for x in q])
            else:
                raise OpError(f"{label}.on lists places: [x, y], the id of a bridge, or the name of an object of yours")
        return out

    def whole(self, item, label, spec):
        super().whole(item, label, spec)
        if item["kind"] is None:
            raise OpError(f"{label} needs kind: {' or '.join(A.KINDS)}")
        if item["kind"] == "fish" and (item["on"] or item["height"]):
            raise OpError(f"{label}: on and height are for birds")
        if item["awake"] and item["awake"][1] - item["awake"][0] < item["round"]:
            raise OpError(f"{label}: awake is {item['awake'][1] - item['awake'][0]:g} s long and one round is {item['round']:g} s; make round shorter or awake longer")
        if item["rest"] > 0.8 * item["round"]:
            raise OpError(f"{label}: a rest of {item['rest']:g} s leaves no time to fly in a round of {item['round']:g} s")

    def home(self, spec, ident):
        own = ident.split(".")[0]
        return own if any(own == a["id"] for a in spec["animals"]) else None

    def aside(self, spec, ident):
        """The body is worn by the animals and is not a thing in the scene itself."""
        own, _, what = ident.partition(".")
        return own if what == "body" and any(own == a["id"] for a in spec["animals"]) else None

    def parts(self, spec):
        out = []
        for a in spec["animals"]:
            size = a["size"] or A.SIZES[a["kind"]]
            make = B.fish if a["kind"] == "fish" else B.bird
            out.append((f"{a['id']}.body", M.digest("animal", B.VERSION, a["kind"], size), lambda f=make, s=size: f(s), f"{a['id']} body"))
            out.append((f"{a['id']}.ways", M.digest("ways", A.VERSION, a), None, f"{a['id']}"))
        return out

    # ------------------------------------------------------------ after everything else has its place

    def after(self, p, old, there, clash):
        spec = p.spec
        if not spec["animals"]:
            return
        land = p.land
        x, y = E._axes(spec)
        top = E._once(M.land_key(spec), lambda: M.land_grid(spec, x, y))["top"]
        stands = _stands(p, there, land, top)
        was = {a["id"]: a for a in (old or {}).get("animals", [])}
        placed = []
        for a in spec["animals"]:
            part = next(q for q in p.parts if q.id == f"{a['id']}.ways")
            before = was.get(a["id"])
            on = self._perches(p, a, before, there, stands, land, top) if a["kind"] == "bird" else None
            key = M.digest("ways", A.VERSION, spec["seed"], a, land.z, [land.x0, land.y0, land.cell], top, land.shore, stands["key"], on and [on["key"]], [q["key"] for q in placed])
            got = E._once(key, lambda: _settle(spec, a, land, top, stands, on, placed))
            if not got["n"]:
                clash(f"animals:{a['id']}", "no_room", f"no place was found for {a['id']}: {got['why']}", [], [a["id"]])
                part.make = lambda: _ways([], a)
                continue
            if a["kind"] == "fish":
                self._elsewhere(p, a, before, there, land, got, clash)
            if got["n"] < a["count"]:
                p.notes.append(f"{got['n']} of {a['count']} {a['id']} find room without touching; {got['why']}")
            placed.append({"key": key, "clock": _clock(a), "bodies": got["bodies"], "id": a["id"]})
            part.make = lambda got=got: got["made"]
            part.key = M.digest(got["made"]["co"], *(got["made"][k] for k in (*TABLE, "own")), _clock(a))

    def _elsewhere(self, p, a, before, there, land, got, clash):
        """Fish never change to another water without a word."""
        size, x, y = a["size"] or A.SIZES["fish"], *got["made"]["co"][:, :2].mean(0)
        o = there.get(f"{a['id']}.ways", [None])[0] if before else None
        moved = False
        if o is not None and o.type == "MESH" and len(o.data.vertices):
            v = E._co(o.data).reshape(-1, 3)[::16] @ np.array(o.matrix_world, float)[:3, :3].T + np.array(o.matrix_world.translation)
            moved = not (land.at(got["wet"].astype(float), v[:, 0], v[:, 1]) > 0).any()
        lost = a["at"] is not None and got["off"] > 3 + 3 * size
        where = f"around [{x:.0f}, {y:.0f}]"
        if moved and (lost or a["at"] is not None and got["off"] > 0.5 and before["at"] == a["at"]) and p.way not in ("undo", "redo", "back_to"):
            clash(f"animals:{a['id']}:water", "other_water", f"the water of {a['id']} at [{a['at'][0]:g}, {a['at'][1]:g}] would be gone, and they would move to other water {where}, {got['off']:.0f} m away. Give them another at, or remove them, if that is not wanted", ["allow"], [a["id"]], at=[round(float(x), 2), round(float(y), 2)])
        elif moved:
            p.notes.append(f"{a['id']} swim in other water now, {where}")
        elif lost and (before is None or before["at"] != a["at"]):
            p.notes.append(f"there is no water for {a['id']} at [{a['at'][0]:g}, {a['at'][1]:g}]; they swim in the nearest that is deep enough, {got['off']:.0f} m away, {where}")

    def _perches(self, p, a, before, there, stands, land, top):
        size = a["size"] or A.SIZES["bird"]
        root, rows, gone = p.root, [], []
        ask = a["on"]
        bridges = {b["id"] for b in p.spec["bridges"]}
        if ask is None:
            for part in p.parts:
                if part.id.split(".")[0] in bridges and ".rail" in part.id:
                    rows.append(_shape(p, part, there))
        else:
            for v in ask:
                if isinstance(v, list):
                    q = np.array([v], float)
                    if not land.inside(q[:, 0], q[:, 1])[0]:
                        raise OpError(f"animals[{a['id']}].on: {v} lies outside the ground")
                    if land.at(land.shore, q[:, 0], q[:, 1])[0] < 0.1:
                        raise OpError(f"animals[{a['id']}].on: {v} is in the water, where no bird can stand")
                    rows.append({"spot": q[0]})
                    continue
                if v in bridges:
                    mine = [q for q in p.parts if q.id.split(".")[0] == v]
                    rails = [q for q in mine if ".rail" in q.id] or [q for q in mine if q.id.endswith(".deck")]
                    rows += [_shape(p, q, there) for q in rails]
                    continue
                o = E._named(root, v) if root is not None else bpy.data.objects.get(v)
                if o is not None and E.TAG not in o and (o.type in S.SURFACES or S.shows(o)) and o.users_scene:
                    p.refs[v] = o
                    rows.append(S.tris(o))
                elif before and before["on"] and v in before["on"]:
                    gone.append(v)
                else:
                    raise OpError(f"animals[{a['id']}].on: there is no {v!r} to perch on. Give [x, y], the name of an object of yours, or a bridge: {', '.join(sorted(bridges)) or 'there is none'}")
        if gone:
            p.notes.append(f"{', '.join(gone)}, where {a['id']} perched, {'is' if len(gone) == 1 else 'are'} not there any more; they {'use the other places' if rows else 'choose a place themselves'}. Give them another on to change that")
        home = np.array(a["at"] or p.spec["center"], float)
        spots = _spots([r for r in rows if r is not None and not isinstance(r, dict)], stands, land, size, home)
        spots += [np.r_[r["spot"], float(land.at(land.z, r["spot"][:1], r["spot"][1:])[0])] for r in rows if isinstance(r, dict)]
        if not spots:
            spots = _on_the_ground(stands, land, size, home, a["reach"])
        return {"spots": spots, "key": M.digest(np.round(np.array(spots), 4).tolist() if spots else [])}

    def finish(self, p, there):
        wanted = {a["id"]: a for a in p.spec["animals"]}
        for a in wanted.values():
            o, body = (there.get(f"{a['id']}.{k}", [None])[0] for k in ("ways", "body"))
            if o is None or o.type != "MESH":
                continue
            _wear(p, o, body, a)

    def state_of(self, spec, there):
        rows = []
        for a in spec["animals"]:
            o = there.get(f"{a['id']}.ways", [None])[0]
            got = _read(o) if o is not None and o.type == "MESH" else None
            rows.append({"id": a["id"], "kind": a["kind"], "asked": a["count"], **(_measure(got, a) if got else {"count": 0})})
        return rows


def _clock(a):
    """The time an animal keeps: how long a round is, and between which moments it is awake."""
    if a["awake"] is None:
        return [a["round"], 0.0, 0.0]
    rounds = math.floor((a["awake"][1] - a["awake"][0]) / a["round"] + 1e-9)
    return [a["round"], a["awake"][0], rounds * a["round"]]


# ---------------------------------------------------------------- what stands where

def _shape(p, part, there):
    """World points and triangles of a part as it will be. What nobody changed by hand is taken as it is made, never read
    from the scene: Blender's rounding and its own triangles would tell who lives on it that something is new."""
    o = there.get(part.id, [None])[0]
    rec = p.book["parts"].get(part.id) if p.book else None
    m = part.made
    if m is None and part.make is not None:
        m = E._once(part.key + part.id, part.make)
    if o is not None and rec and rec["key"] == part.key:
        now = E._now(o, part.kind)
        if m is None or "co" not in m or len(o.modifiers) or o.data.shape_keys or any(now[k] != v for k, v in E._made_as(m).items()):
            return S.tris(o)
    if m is None:
        return None
    if "co" not in m or not len(m["sizes"]):
        return None
    first = np.r_[0, np.cumsum(m["sizes"])[:-1]]
    fan = [np.column_stack([m["loops"][first[m["sizes"] > k + 1]], m["loops"][first[m["sizes"] > k + 1] + k], m["loops"][first[m["sizes"] > k + 1] + k + 1]]) for k in range(1, int(m["sizes"].max()) - 1)]
    turn = m.get("yaw", 0.0)
    c, s = math.cos(turn), math.sin(turn)
    co = np.asarray(m["co"], float)
    co = np.column_stack([co[:, 0] * c - co[:, 1] * s, co[:, 0] * s + co[:, 1] * c, co[:, 2]]) + np.asarray(m["at"], float)
    return co, np.vstack(fan)


def _fine(co, tri, cell):
    """Points all over some triangles, no further apart than a cell."""
    out, t = [co[np.unique(tri)]] if len(tri) else [], co[tri] if len(tri) else np.zeros((0, 3, 3))
    for _ in range(12):
        e = np.linalg.norm(t - np.roll(t, -1, 1), axis=2)[..., None]
        big = e[..., 0].max(1) > cell
        t = t[big]
        if not len(t) or len(t) > 400000:
            break
        k = e[big][..., 0].argmax(1)
        i = np.arange(len(t))
        a, b, c = t[i, k], t[i, (k + 1) % 3], t[i, (k + 2) % 3]
        mid = (a + b) / 2
        out.append(mid)
        t = np.concatenate([np.stack([a, mid, c], 1), np.stack([mid, b, c], 1)])
    return np.vstack(out) if out else np.zeros((0, 3))


def _stands(p, there, land, top):
    """The highest thing over each place, and the places in the water that something fills."""
    spec = p.spec
    tops, full = np.maximum(np.where(np.isfinite(top), top, -np.inf), land.z), np.zeros(land.z.shape, bool)
    layers = {q["id"] for q in spec["layers"]}
    wet = {w["id"] for w in M.waters(spec)}

    def put(v):
        i, j = np.round((v[:, 0] - land.x0) / land.cell).astype(int), np.round((v[:, 1] - land.y0) / land.cell).astype(int)
        ok = (i >= 0) & (j >= 0) & (i < land.n) & (j < land.n)
        i, j, z = i[ok], j[ok], v[ok, 2]
        np.maximum.at(tops, (j, i), z)
        hit = np.isfinite(top[j, i]) & (z < top[j, i]) & (z > land.z[j, i] + 0.03)
        full[j[hit], i[hit]] = True
    skins = {}
    for part in p.parts:
        own, _, what = part.id.partition(".")
        if part.kind not in ("mesh", "copy") or any(own == a["id"] for a in spec["animals"]) or ".leaves." in part.id:
            continue
        if own not in layers and (own in wet or what in ("water", "lake", "spill", "mist", "fall") or own == "rings"):
            continue
        if part.kind == "copy":
            got = S.tris(part.source) if part.source is not None else None
            if got is not None and len(got[0]):
                got = (got[0] - np.array(part.source.matrix_world.translation), got[1])
        else:
            got = _shape(p, part, there)
        if got is None or not len(got[0]):
            continue
        if own in layers:
            co = got[0]
            skins[part.id] = (float(np.percentile(np.hypot(co[:, 0], co[:, 1]), 98)), float(co[:, 2].max()), float(np.hypot(*co[co[:, 2] < co[:, 2].min() + 0.25 * np.ptp(co[:, 2])][:, :2].T).max()))
        else:
            put(_fine(*got, land.cell))
    for q in spec["layers"]:
        part = next((x for x in p.parts if x.id == q["id"]), None)
        m = part.made if part is not None and part.made is not None else E._stand(there.get(q["id"], [None])[0])
        if m is None or not len(m["co"]):
            continue
        for v in np.unique(m["variant"]):
            wide, high, foot = skins.get(f"{q['id']}.{v}", (0, 0, 0))
            k = m["variant"] == v
            at, grow = np.asarray(m["co"], float)[k], np.asarray(m["grow"], float)[k]
            if F.is_tree(q):
                wide = max(wide, F.crown_width(q) / 2)
            in_water = land.at(land.shore, at[:, 0], at[:, 1]) < 0
            if high * grow.max(initial=0) < 0.4 and not in_water.any():
                continue
            most = min(int(math.ceil(wide * grow.max(initial=0) / land.cell)), 40)
            if len(at) * (2 * most + 1) ** 2 > 4_000_000:
                most = max(0, int((math.sqrt(4_000_000 / len(at)) - 1) / 2))
            for dx in range(-most, most + 1):
                for dy in range(-most, most + 1):
                    r = math.hypot(dx, dy) * land.cell
                    near = r <= wide * grow + land.cell * 0.5
                    if near.any():
                        v3 = np.column_stack([at[near, 0] + dx * land.cell, at[near, 1] + dy * land.cell, at[near, 2] + high * grow[near]])
                        i, j = np.round((v3[:, 0] - land.x0) / land.cell).astype(int), np.round((v3[:, 1] - land.y0) / land.cell).astype(int)
                        ok = (i >= 0) & (j >= 0) & (i < land.n) & (j < land.n)
                        np.maximum.at(tops, (j[ok], i[ok]), v3[ok, 2])
                        base = ok & in_water[near] & (r <= foot * grow[near] + land.cell * 0.5)
                        full[j[base], i[base]] = True
    n = 0
    half, c = spec["size"] / 2, spec["center"]
    ours = {o for got in E._your_copies(p.wid).values() for o in got} if p.book else set()
    for o in sorted(E._scene().objects, key=lambda o: o.name):
        if E.TAG in o and o not in ours or "bgmcp_scatter" in o or "bgmcp_terrain" in o or E.is_scan(o, spec) or not (o.type in S.SURFACES or S.shows(o)) or not o.visible_get() or n >= E.MAX_ARTIST:
            continue
        got = E._surface_points(o)
        if got is None:
            continue
        lo, hi = np.vstack(got).min(0), np.vstack(got).max(0)
        if (hi[:2] < np.array(c) - half).any() or (lo[:2] > np.array(c) + half).any() or (hi - lo)[:2].max() > spec["size"] * 0.5:
            continue
        n += 1
        put(_fine(*S.tris(o), land.cell))
    return {"tops": tops, "full": full, "key": M.digest(np.round(np.where(np.isfinite(tops), tops, -1e6), 3), full)}


def _spots(shapes, stands, land, size, home):
    """Level places with nothing over them, on top of some things, the nearest to home first and far enough apart."""
    rows = []
    for co, tri in shapes:
        if not len(tri):
            continue
        t = co[tri]
        n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        area = np.linalg.norm(n, axis=1)
        t, n = t[area > 1e-9], n[area > 1e-9] / area[area > 1e-9][:, None]
        level = n[:, 2] > 0.96
        t = t[level if level.any() else n[:, 2] > 0.8]
        if not len(t):
            continue
        k = np.array([[a, b, 12 - a - b] for a in range(1, 11) for b in range(1, 12 - a)], float) / 12
        big = np.linalg.norm(t - np.roll(t, -1, 1), axis=2).max(1) > 0.5 * size
        q = np.vstack([t.mean(1), np.einsum("ka,nac->nkc", k, t[big][:4000]).reshape(-1, 3)])
        rows.append(q[q[:, 2] > q[:, 2].max() - max(1.0, 3 * size)])
    if not rows:
        return []
    q = np.vstack(rows)
    q = q[land.inside(q[:, 0], q[:, 1])]
    over = land.at(A.grow(stands["tops"], 1), q[:, 0], q[:, 1])
    q = q[over < q[:, 2] + 0.1 + 0.35 * land.cell]
    if not len(q):
        return []
    # a place on the edge of a thing has air under one foot: look for others at the same height on two sides
    out = []
    d = np.hypot(*(q[:, :2] - home).T) - 2.0 * q[:, 2]
    left = np.ones(len(q), bool)
    order = np.argsort(d, kind="stable")
    for i in order:
        if left[i]:
            out.append(q[i])
            left &= np.linalg.norm(q - q[i], axis=1) > 0.9 * size
            if len(out) >= 4 * MOST:
                break
    return out


def _on_the_ground(stands, land, size, home, reach):
    x, y = np.meshgrid(land.x0 + np.arange(land.n) * land.cell, land.y0 + np.arange(land.n) * land.cell)
    ok = (land.shore > 0.5) & (land.slope < 12) & (A.grow(stands["tops"], max(1, math.ceil(size / land.cell))) < land.z + 0.35 + 0.2 * land.cell)
    d = np.hypot(x - home[0], y - home[1])
    ok &= d < (reach or land.size / 3)
    k = np.flatnonzero(ok.ravel())
    k = k[np.argsort(d.ravel()[k], kind="stable")][:20000]
    q = np.column_stack([x.ravel()[k], y.ravel()[k], land.z.ravel()[k]])
    out, left = [], np.ones(len(q), bool)
    for i in range(len(q)):
        if left[i]:
            out.append(q[i])
            left &= np.hypot(*(q[:, :2] - q[i, :2]).T) > 2.0 * size
            if len(out) >= 2 * MOST:
                break
    return out


# ---------------------------------------------------------------- the ways

def _settle(spec, a, land, top, stands, on, placed):
    """A way for each animal, one after the other, so that one more never moves those there are."""
    size, seconds = a["size"] or A.SIZES[a["kind"]], a["round"]
    n = min(4096, max(240, int(seconds * A.RATE)))
    speed, clock = A.speed_of(a, size), _clock(a)
    rows, bodies, why = [], [], ""
    same, apart = ([b for q in placed if (q["clock"] == clock) == k for b in q["bodies"]] for k in (True, False))
    rng0 = np.random.default_rng([M.stream_key(spec["seed"], a["id"], "all") % 2 ** 63])

    met = []  # the first way there was, if others are on it

    def free(body):
        met.append(1)
        return all(A.closest(body, b, True) > 0 for b in same) and all(A.closest(body, b, True) > 0 for b in bodies)

    def open_way(p, length, most, lift=0.0):
        """What an animal ever passes, when none of those that keep another time ever pass there."""
        s = A.swept(p, length, most, lift)
        met.append(1)
        return s if all(A.closest((None, None, s), b, False) > 0 for b in apart) else None
    wet, off = None, 0.0
    if a["kind"] == "fish":
        w = A.Water(land, top, size, stands["full"], a["at"], a["reach"])
        if not len(w.cells):
            deep = float(w.deep.max())
            return {"n": 0, "bodies": [], "why": f"there is no water at least {w.need + 0.3 * size:.2f} m deep and wide enough for a fish {size:g} m long" + (f"; the deepest is {deep:.2f} m" if deep > 0 else "; this world has none")}
        wet, off = w.ok, float(np.hypot(*(w.xy(w.cells) - a["at"]).T).min()) if a["at"] else 0.0
        good = w.cells[w.room.ravel()[w.cells] >= 0.5 * w.room.ravel()[w.cells].max()]
        stops = rng0.choice(good, min(10, len(good)), replace=False)
        why = "the water is too small for more"
        for i in range(a["count"]):
            rng = np.random.default_rng([M.stream_key(spec["seed"], a["id"], i) % 2 ** 63])
            grown = float(rng.uniform(0.82, 1.0))
            found = None
            for _ in range(14):
                got = A.fish_way(w, rng, stops, n)
                if got is None:
                    continue
                p, length = got
                ever = open_way(p, length, (A.FAT / 2 + 0.03) * size * grown)
                for _k in range(6 if ever else 0):
                    t = A.fish_table(rng, size * grown, length, speed * float(rng.uniform(0.8, 1.2)), n, seconds, a["awake"] is not None)
                    at = A.fish_body(p, length, t["run"], size * grown)
                    step = np.linalg.norm(np.diff(at[:, 2], axis=0), axis=1).max()
                    body = at, np.full(n + 1, A.FAT / 2 * size * grown + 0.03 * size + step / 2), ever
                    if free(body):
                        found = p, length, t, body
                        break
                if found:
                    break
            if not found:
                break
            rows.append((*found[:3], grown, float(rng.random())))
            bodies.append(found[3])
        if not rows:
            why = _taken(a, placed, clock) if met else f"no way long enough to turn in was found for a fish {size:g} m long; give it wider water or make it smaller"
    else:
        air = A.Air(land, np.where(np.isfinite(stands["tops"]), stands["tops"], land.z), size)
        home = np.array(a["at"] or [on["spots"][0][0], on["spots"][0][1]] if on["spots"] else spec["center"], float)
        reach = a["reach"] or land.size * 0.45
        high = a["height"] or max(4.0, 8 * size)
        spots, lead, taken = list(on["spots"]), None, 0
        why = "there are no more places to perch with a clear way to them"
        tried = 0
        while spots and len(rows) < a["count"] and tried < 40:
            spot = spots.pop(0)
            tried += 1
            i = len(rows)
            rng = np.random.default_rng([M.stream_key(spec["seed"], a["id"], i) % 2 ** 63, int(round(spot[0] * 1000)) % 2 ** 31, int(round(spot[1] * 1000)) % 2 ** 31])
            found = None
            flock = a["together"] and lead is not None
            for k in range(160):
                slot = (0.0, 0.0)
                if flock:
                    rank = (i + 1) // 2 + (k // 8) * 0.5
                    slot = ((1 if (i + k) % 2 else -1) * rank * 1.25 * size, float(rng.uniform(-0.3, 0.5)) * size * rank)
                way = A.bird_way(air, rng, spot, home, reach, high, speed, n, lead["way"] if flock else None, slot)
                if way is None:
                    continue
                ever = open_way(way["p"], way["length"], 0.45 * size, B.HIP * size)
                if ever is None:
                    continue
                s, t, v = A.flight_time(way["length"], speed)
                if t[-1] > seconds - a["rest"] - 1.2:
                    continue
                if flock:  # the same moments as the first
                    s, t = lead["moments"][0] / lead["way"]["length"] * way["length"], lead["moments"][1]
                    begin, turn = min(lead["begin"] + 0.12 * i, seconds - t[-1] - 0.7), lead["turn"]
                else:
                    begin, turn = float(rng.uniform(0.5, seconds - t[-1] - 0.7)), int(rng.integers(n)) if a["awake"] is None else 0
                table = A.rolled(A.bird_table(rng, way, size, speed, n, seconds, begin, (s, t, v)), turn)
                at = A.at(way["p"], way["length"], table["run"])[:, None] + [0, 0, B.HIP * size]
                step = np.linalg.norm(np.diff(at[:, 0], axis=0), axis=1).max()
                body = at, size * (0.2 + 0.25 * (1 - table["fold"])) + step / 4 * (1 - table["fold"]), ever
                if free(body):
                    found = way, table, body
                    break
            if not found:
                continue
            if lead is None:
                lead = {"way": found[0], "moments": (s, t), "begin": begin, "turn": turn}
            grown = 1.0
            rows.append((found[0]["p"], found[0]["length"], found[1], grown, float(rng.random())))
            bodies.append(found[2])
        if not rows:
            why = _taken(a, placed, clock) if met else "no flight was found that leaves its perch, clears what stands around it and comes back" if on["spots"] else "there is no level, dry, open place to stand near there"
    return {"n": len(rows), "bodies": bodies, "why": why, "made": _ways(rows, a), "wet": wet, "off": off}


def _taken(a, placed, clock):
    others = [q["id"] for q in placed]
    if not others:
        return "every way that was tried is too near another part of itself"
    mixed = [q["id"] for q in placed if q["clock"] != clock]
    more = f". {', '.join(mixed)} keep another round or other hours, so all the places they ever pass are closed to {a['id']}; the same round and awake as theirs leaves far more room" if mixed else ""
    return f"{', '.join(others)} are in the way everywhere{more}"


def _ways(rows, a):
    n = len(rows[0][0]) if rows else 0
    out = {"loops": np.zeros(0, np.int32), "sizes": np.zeros(0, np.int32), "slot": np.zeros(0, np.int32), "mats": [], "smooth": False, "at": [0.0, 0.0, 0.0]}
    out["co"] = np.vstack([r[0] for r in rows]).astype(np.float32) if rows else np.zeros((0, 3), np.float32)
    k = np.arange(len(out["co"]))
    k = k[(k + 1) % n != 0] if n else k
    out["edges"] = np.column_stack([k, k + 1]).astype(np.int32)
    for name, fields in TABLE.items():
        out[name] = np.vstack([np.column_stack([r[2][f] for f in fields]) for r in rows]).astype(np.float32) if rows else np.zeros((0, 3), np.float32)
    out["own"] = np.vstack([np.tile([r[1], r[3], r[4]], (n, 1)) for r in rows]).astype(np.float32) if rows else np.zeros((0, 3), np.float32)
    out["each"] = n
    return out


def _read(o):
    me = o.data
    own = E._values(me, "own", "vector", 3)
    each = int(o.get("bgmcp_each", 0))
    if own is None or not each or not len(me.vertices) or len(me.vertices) % each:
        return None
    m = np.array(o.matrix_world)
    co = E._co(me).reshape(-1, 3).astype(float) @ m[:3, :3].T + m[:3, 3]
    shape = (-1, each, 3)
    return {"co": co.reshape(shape), "own": own.reshape(shape), **{k: E._values(me, k, "vector", 3).reshape(shape) for k in TABLE}}


def _measure(got, a):
    size = a["size"] or A.SIZES[a["kind"]]
    at = []
    for co, own, goes in zip(got["co"], got["own"], got["goes"]):
        at.append(A.fish_body(co, float(own[0, 0]), goes[:, 0].astype(float), size * own[0, 1]) if a["kind"] == "fish" else A.at(co, float(own[0, 0]), goes[:, 0].astype(float))[:, None])
    near = min((float(np.sqrt(((p[:, :, None] - q[:, None]) ** 2).sum(-1)).min()) for i, p in enumerate(at) for q in at[:i]), default=None)
    out = {"count": len(at), "round_s": a["round"], "lengths_m": [round(float(o[0, 0]), 1) for o in got["own"]][:20], "closest_m": None if near is None else round(near, 2)}
    if a["kind"] == "bird":
        out["perches"] = [[round(float(v), 2) for v in c[0]] for c in got["co"]][:40]
        out["highest_m"] = round(float(got["co"][..., 2].max()), 1)
        out["in_the_air"] = [round(float((h[:, 0] < 0.5).mean()), 2) for h in got["holds"]][:20]
    return out


# ---------------------------------------------------------------- drawing them

class _Nodes:
    """Short words for geometry nodes."""

    def __init__(self, nt):
        self.nt = nt

    def node(self, kind, inputs=None, **props):
        return W._node(self.nt, kind, inputs, **props)

    def m(self, op, a, b=None, c=None):
        return self.node("ShaderNodeMath", {i: v for i, v in enumerate((a, b, c)) if v is not None}, operation=op).outputs[0]

    def v(self, op, a, b=None):
        nd = self.node("ShaderNodeVectorMath", {0: a}, operation=op)
        if b is not None:
            s = nd.inputs["Scale"] if op == "SCALE" else nd.inputs[1]
            if isinstance(b, bpy.types.NodeSocket):
                self.nt.links.new(b, s)
            else:
                s.default_value = b
        return next(o for o in nd.outputs if o.enabled)

    def apart(self, v):
        return self.node("ShaderNodeSeparateXYZ", {0: v}).outputs[:3]

    def join(self, x, y, z):
        return self.node("ShaderNodeCombineXYZ", {0: x, 1: y, 2: z}).outputs[0]

    def named(self, name, kind="FLOAT_VECTOR"):
        nd = self.node("GeometryNodeInputNamedAttribute", {"Name": name}, data_type=kind)
        return next(s for s in nd.outputs if s.enabled and s.name == "Attribute")

    def mix(self, t, a, b):
        return self.v("ADD", a, self.v("SCALE", self.v("SUBTRACT", b, a), t))

    def blend(self, t, a, b):
        return self.m("MULTIPLY_ADD", self.m("SUBTRACT", b, a), t, a)

    def sin(self, turns):
        return self.m("SINE", self.m("MULTIPLY", turns, math.tau))


GROUP = 1


def _group(p, kind):
    """The node group that draws one kind of animal, one for this world."""
    tag = f"{p.wid}/animals.{kind}.{GROUP}"
    nt = next((g for g in bpy.data.node_groups if g.get(E.TAG) == tag), None)
    if nt is not None:
        return nt
    nt = bpy.data.node_groups.new(f"{p.world} {kind}"[:63], "GeometryNodeTree")
    nt[E.TAG] = tag
    p.born.append(("node_groups", nt))
    face = nt.interface
    face.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    face.new_socket("Body", in_out="INPUT", socket_type="NodeSocketObject")
    for name, kind_, value in (("Points in a way", "NodeSocketInt", 2), ("Round", "NodeSocketFloat", 60.0), ("Wakes at", "NodeSocketFloat", 0.0), ("Awake for", "NodeSocketFloat", 0.0), ("Size", "NodeSocketFloat", 0.5)):
        s = face.new_socket(name, in_out="INPUT", socket_type=kind_)
        s.default_value = value
    face.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    q = _Nodes(nt)
    gin, gout = nt.nodes.new("NodeGroupInput"), nt.nodes.new("NodeGroupOutput")
    ways, each, size = gin.outputs["Geometry"], gin.outputs["Points in a way"], gin.outputs["Size"]
    steps = q.m("SUBTRACT", each, 1.0)
    count = q.m("FLOOR", q.m("DIVIDE", q.node("GeometryNodeAttributeDomainSize", {"Geometry": ways}, component="MESH").outputs["Point Count"], each))
    points = q.node("GeometryNodePoints", {"Count": count}).outputs[0]
    points = q.node("GeometryNodeStoreNamedAttribute", {"Geometry": points, "Name": "who", "Value": q.node("GeometryNodeInputIndex").outputs[0]}, data_type="INT", domain="POINT").outputs[0]
    worn = q.node("GeometryNodeObjectInfo", {"Object": gin.outputs["Body"]}, transform_space="ORIGINAL")
    herd = q.node("GeometryNodeInstanceOnPoints", {"Points": points, "Instance": worn.outputs["Geometry"]}).outputs[0]
    herd = q.node("GeometryNodeRealizeInstances", {"Geometry": herd}).outputs[0]
    # the time of this animal, as a place in its table
    now = q.node("GeometryNodeInputSceneTime").outputs["Seconds"]
    since = q.m("SUBTRACT", now, gin.outputs["Wakes at"])
    held = q.m("MINIMUM", q.m("MAXIMUM", since, 0.0), gin.outputs["Awake for"])
    free = q.m("COMPARE", gin.outputs["Awake for"], 0.0, 1e-6)
    t = q.blend(free, held, since)
    u = q.m("MULTIPLY", q.m("FLOORED_MODULO", q.m("DIVIDE", t, gin.outputs["Round"]), 1.0), steps)
    i = q.m("MINIMUM", q.m("FLOOR", u), q.m("SUBTRACT", steps, 1.0))
    f = q.m("SUBTRACT", u, i)
    first = q.m("MULTIPLY", q.named("who", "INT"), each)
    place = q.node("GeometryNodeInputPosition").outputs[0]

    def sample(value, index):
        nd = q.node("GeometryNodeSampleIndex", {"Geometry": ways}, data_type="FLOAT_VECTOR", domain="POINT")
        nt.links.new(value, next(s for s in nd.inputs if s.enabled and s.name == "Value"))
        nt.links.new(index, nd.inputs["Index"])
        return next(o for o in nd.outputs if o.enabled)

    def table(name):
        a = q.m("ADD", first, i)
        v = q.named(name)
        return q.apart(q.mix(f, sample(v, a), sample(v, q.m("ADD", a, 1.0))))
    length, scale, kin = q.apart(sample(q.named("own"), first))

    def on_way(s):
        u = q.m("MULTIPLY", q.m("FLOORED_MODULO", q.m("DIVIDE", s, length), 1.0), steps)
        i = q.m("MINIMUM", q.m("FLOOR", u), q.m("SUBTRACT", steps, 1.0))
        a = q.m("ADD", first, i)
        return q.mix(q.m("SUBTRACT", u, i), sample(place, a), sample(place, q.m("ADD", a, 1.0)))
    run, tip, bank = table("goes")
    fold, legs, beat = table("holds")
    beats, look, bow = table("beats")
    own = q.v("SCALE", place, scale)
    limb, head, leg = q.apart(q.named("limb"))
    x, y, z = q.apart(own)
    if kind == "fish":
        s = q.m("SUBTRACT", run, y)
        back = q.m("ADD", q.m("DIVIDE", q.m("DIVIDE", y, size), scale), 0.5)  # 0 at the mouth, 1 at the end of the tail
        wide = q.m("MULTIPLY", q.m("MULTIPLY", q.m("MULTIPLY_ADD", q.m("MULTIPLY", back, back), 0.085, 0.012), size), q.m("MULTIPLY", beat, scale))
        x = q.m("ADD", x, q.m("MULTIPLY", wide, q.sin(q.m("SUBTRACT", beats, q.m("MULTIPLY", back, 0.85)))))
        z = q.m("ADD", z, q.m("MULTIPLY", q.m("MULTIPLY", limb, q.m("MULTIPLY", size, 0.045)), q.sin(q.m("MULTIPLY", beats, 1.0))))
        reach = q.m("MULTIPLY", size, 0.12)
        at = on_way(s)
        way = q.v("SUBTRACT", on_way(q.m("ADD", s, reach)), on_way(q.m("SUBTRACT", s, reach)))
        turned = q.join(x, 0.0, z)
    else:
        hip = q.m("MULTIPLY", q.m("MULTIPLY", size, B.HIP), scale)
        side = q.m("SIGN", x)
        root = q.m("MULTIPLY", q.m("MULTIPLY", size, 0.055), scale)
        out = q.m("SUBTRACT", q.m("ABSOLUTE", x), root)
        stroke = q.m("ADD", q.m("MULTIPLY", q.sin(beats), 0.62), q.m("MULTIPLY", q.m("MULTIPLY", limb, 0.45), q.sin(q.m("SUBTRACT", beats, 0.14))))
        lift = q.m("ADD", q.m("MULTIPLY", stroke, beat), 0.13)
        wing = q.join(q.m("MULTIPLY", side, q.m("MULTIPLY_ADD", out, q.m("COSINE", lift), root)), y, q.m("MULTIPLY_ADD", out, q.m("SINE", lift), z))
        is_wing = q.m("GREATER_THAN", limb, 0.0)
        flown = q.mix(is_wing, own, wing)
        kept = q.node("GeometryNodeInputNamedAttribute", {"Name": "folded"}, data_type="FLOAT_VECTOR")
        stood = q.v("SCALE", next(o for o in kept.outputs if o.enabled and o.name == "Attribute"), scale)
        stood = q.mix(next(o for o in kept.outputs if o.name == "Exists"), own, stood)  # a body of the artist's own may have only one shape
        both = q.mix(q.blend(is_wing, legs, fold), flown, stood)
        x, y, z = q.apart(both)
        neck = q.m("MULTIPLY", hip, -0.55)
        turn = q.m("MULTIPLY", look, head)
        c, s = q.m("COSINE", turn), q.m("SINE", turn)
        dy = q.m("SUBTRACT", y, neck)
        x, y = q.m("SUBTRACT", q.m("MULTIPLY", x, c), q.m("MULTIPLY", dy, s)), q.m("ADD", neck, q.m("ADD", q.m("MULTIPLY", x, s), q.m("MULTIPLY", dy, c)))
        nod = q.m("SUBTRACT", tip, q.m("MULTIPLY", q.m("MULTIPLY", bow, 0.9), q.m("SUBTRACT", 1.0, leg)))
        c, s, dz = q.m("COSINE", nod), q.m("SINE", nod), q.m("SUBTRACT", z, hip)
        y, dz = q.m("ADD", q.m("MULTIPLY", y, c), q.m("MULTIPLY", dz, s)), q.m("SUBTRACT", q.m("MULTIPLY", dz, c), q.m("MULTIPLY", y, s))
        c, s = q.m("COSINE", bank), q.m("SINE", bank)
        x, z = q.m("SUBTRACT", q.m("MULTIPLY", x, c), q.m("MULTIPLY", dz, s)), q.m("ADD", hip, q.m("ADD", q.m("MULTIPLY", x, s), q.m("MULTIPLY", dz, c)))
        at = on_way(run)
        reach = q.m("MULTIPLY", size, 0.6)
        way = q.v("SUBTRACT", on_way(q.m("ADD", run, reach)), on_way(q.m("SUBTRACT", run, reach)))
        way = q.v("MULTIPLY", way, (1.0, 1.0, 0.0))
        turned = q.join(x, y, z)
    way = q.v("NORMALIZE", way)
    right = q.v("NORMALIZE", q.v("CROSS_PRODUCT", way, (0.0, 0.0, 1.0)))
    up = q.v("CROSS_PRODUCT", right, way)
    x, y, z = q.apart(turned)
    put = q.v("ADD", q.v("SUBTRACT", at, q.v("SCALE", right, x)), q.v("SUBTRACT", q.v("SCALE", up, z), q.v("SCALE", way, y)))
    herd = q.node("GeometryNodeStoreNamedAttribute", {"Geometry": herd, "Name": "kin", "Value": kin}, data_type="FLOAT", domain="POINT").outputs[0]
    herd = q.node("GeometryNodeStoreNamedAttribute", {"Geometry": herd, "Name": "skin", "Value": q.v("DIVIDE", place, q.join(size, size, size))}, data_type="FLOAT_VECTOR", domain="POINT").outputs[0]
    herd = q.node("GeometryNodeSetPosition", {"Geometry": herd, "Position": put}).outputs[0]
    nt.links.new(herd, gout.inputs[0])
    for k, nd in enumerate(nt.nodes):
        nd.location = (k % 24 * 180, -(k // 24) * 260)
    return nt


def _setting(m, name):
    own, key, _path = plant_build.setting(m, name)
    return own.value if key == "value" else own.get(key[2:-2])


def _wear(p, o, body, a):
    """Put the modifier on a group's ways, or set it to the group's time."""
    if E._values(o.data, "own", "vector", 3) is None:
        return
    each = each_of(p, o, f"{a['id']}.ways")
    round_, wakes, awake = _clock(a)
    size = a["size"] or A.SIZES[a["kind"]]
    fit(p, o, _group(p, a["kind"]), {"Body": body, "Points in a way": each, "Round": float(round_), "Wakes at": float(wakes), "Awake for": float(awake), "Size": float(size)}, "Animals")
    note(p, o, each, body)


def each_of(p, o, ident):
    """How many points each way of a group has."""
    each = len(o.data.vertices)
    part = next((q for q in p.parts if q.id == ident), None)
    if part is not None and part.made is not None and len(part.made["co"]) == each and part.made.get("each"):
        return int(part.made["each"])
    return int(o.get("bgmcp_each", 0)) or each


def fit(p, o, group, want, name):
    """Give an object the modifier with this group, and set its inputs."""
    family = str(group[E.TAG]).rpartition("/")[2].split(".")[0]
    m = next((m for m in o.modifiers if m.type == "NODES" and m.node_group is not None and str(m.node_group.get(E.TAG, "")).startswith(f"{p.wid}/{family}.")), None)
    if m is None:
        m = o.modifiers.new(name, "NODES")
        p.back.append(lambda: o.modifiers.remove(m))
        m.node_group = group
    elif m.node_group != group:
        was_group = m.node_group
        p.back.append(lambda: setattr(m, "node_group", was_group))
        m.node_group = group
    for key, value in want.items():
        was = _setting(m, key)
        if was != value:
            plant_build.put(m, key, value)
            p.back.append(lambda key=key, was=was: plant_build.put(m, key, was))
    o.update_tag()


def note(p, o, each, body):
    """Remember how many points a way has and how many triangles all of them draw."""
    drawn = int(each and len(o.data.vertices) // each) * (sum(max(q.loop_total - 2, 0) for q in body.data.polygons) if body is not None and body.type == "MESH" else 0)
    for k, v in (("bgmcp_each", int(each)), ("bgmcp_herd", drawn)):
        was = o.get(k)
        if was != v:
            o[k] = v
            p.back.append(lambda k=k, was=was: o.__setitem__(k, was) if was is not None else o.pop(k, None))
    o.update_tag()


# ---------------------------------------------------------------- how they look

def _scales(m):
    """A koi: white with patches of red and some black, other patches on each fish."""
    nt, bsdf = W._nodes(m)
    kin = W._node(nt, "ShaderNodeAttribute", attribute_name="kin").outputs["Fac"]
    at = W._node(nt, "ShaderNodeAttribute", attribute_name="skin").outputs["Vector"]
    far = W._node(nt, "ShaderNodeCombineXYZ", {0: W._math(nt, "MULTIPLY", kin, 73.0), 1: W._math(nt, "MULTIPLY", kin, 31.0), 2: 0.0}).outputs[0]
    at = W._node(nt, "ShaderNodeVectorMath", {0: at, 1: far}, operation="ADD").outputs[0]
    big = W._node(nt, "ShaderNodeTexNoise", {"Vector": at, "Scale": 4.2, "Detail": 2.0, "Roughness": 0.4}).outputs[0]
    ink = W._node(nt, "ShaderNodeTexNoise", {"Vector": at, "Scale": 6.5, "Detail": 3.0, "Distortion": 0.4}).outputs[0]
    share = W._math(nt, "MULTIPLY_ADD", W._math(nt, "FRACT", W._math(nt, "MULTIPLY", kin, 7.13)), 0.16, 0.42)
    red = W._node(nt, "ShaderNodeMapRange", {"Value": W._math(nt, "SUBTRACT", big, share), "From Min": 0.0, "From Max": 0.02}).outputs[0]
    black = W._node(nt, "ShaderNodeMapRange", {"Value": ink, "From Min": 0.63, "From Max": 0.65}).outputs[0]

    def over(t, a, b):
        mix = nt.nodes.new("ShaderNodeMix")
        mix.data_type = "RGBA"
        for v, s in ((t, mix.inputs[0]), (a, mix.inputs[6]), (b, mix.inputs[7])):
            if isinstance(v, bpy.types.NodeSocket):
                nt.links.new(v, s)
            else:
                s.default_value = v
        return mix.outputs[2]
    base = W._node(nt, "ShaderNodeAttribute", attribute_name="tint").outputs["Color"]
    dark = W._node(nt, "ShaderNodeSeparateXYZ", {0: base}).outputs["X"]
    skin = over(black, over(red, base, (0.75, 0.1, 0.015, 1)), (0.012, 0.012, 0.016, 1))
    eye = W._math(nt, "LESS_THAN", dark, 0.05)
    nt.links.new(over(eye, skin, (0.005, 0.005, 0.005, 1)), bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = 0.28
    plates = W._node(nt, "ShaderNodeTexVoronoi", {"Vector": at, "Scale": 55.0, "Randomness": 0.25}).outputs["Distance"]
    bump = W._node(nt, "ShaderNodeBump", {"Height": plates, "Strength": 0.12, "Distance": 0.004})
    nt.links.new(bump.outputs[0], bsdf.inputs["Normal"])


def _feathers(m):
    nt, bsdf = W._nodes(m)
    at = W._node(nt, "ShaderNodeAttribute", attribute_name="skin").outputs["Vector"]
    long = W._node(nt, "ShaderNodeMapping", {"Vector": at, "Scale": (60.0, 9.0, 60.0)}).outputs[0]
    n = W._node(nt, "ShaderNodeTexNoise", {"Vector": long, "Scale": 1.0, "Detail": 4.0, "Roughness": 0.6}).outputs[0]
    kin = W._node(nt, "ShaderNodeAttribute", attribute_name="kin").outputs["Fac"]
    W._colour_times(nt, bsdf, "tint", W._math(nt, "MULTIPLY", W._node(nt, "ShaderNodeMapRange", {"Value": n, "From Min": 0.3, "From Max": 0.7, "To Min": 0.75, "To Max": 1.25}).outputs[0], W._math(nt, "MULTIPLY_ADD", kin, 0.35, 0.82)))
    bsdf.inputs["Roughness"].default_value = 0.62
    nt.links.new(W._node(nt, "ShaderNodeBump", {"Height": n, "Strength": 0.25, "Distance": 0.003}).outputs[0], bsdf.inputs["Normal"])


E.MATERIALS.update({"fish": _scales, "bird": _feathers})
M.join("animals", _Animals())
