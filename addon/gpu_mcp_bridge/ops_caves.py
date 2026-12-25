"""Caves and tunnels, as a list of an editable world."""

import math

import bpy
import numpy as np

from . import cave_math as C
from . import editable_math as M
from . import ops_editable as E
from . import ops_worlds as W
from .ops import OpError
from .ops_water import _Kit

MARK = "bgmcp_cave_open"  # on the ground: 1 for a face that lies across a mouth
OPENED = "bgmcp_cave_opened"  # on its mesh: a sum of the faces that were marked, to know what was shut by hand since


class _Caves(_Kit):
    name = "caves"
    default = {"from": None, "to": None, "via": [], "width": 4.0, "height": 3.0, "fall": -0.02, "through": False, "room": None, "rough": 0.5}
    rules = {"from": "xy", "to": "xy", "via": "line", "width": (1.0, 200), "height": (1.0, 200), "fall": (-0.5, 0.5), "through": "bool", "room": (1.0, 400), "rough": (0, 1)}

    def check(self, k, v, label, item):
        want = self.rules.get(k)
        if v is not None and want == "bool":
            if not isinstance(v, bool):
                raise OpError(f"{label}.{k} must be true or false")
            return v
        if v is not None and want == "line":
            if not isinstance(v, list) or len(v) > 32 or any(not isinstance(p, list) or len(p) != 2 for p in v):
                raise OpError(f"{label}.via lists at most 32 places [x, y]")
            return [[self._num(q, -20000, 20000, f"{label}.via") for q in p] for p in v]
        return super().check(k, v, label, item)

    def whole(self, item, label, spec):
        if not spec["size"]:
            raise OpError(f"{label} needs ground: give the world a size")
        if item["from"] is None or item["to"] is None:
            raise OpError(f"{label} needs from ([x, y] outside, at the foot of a hillside) and to ([x, y], where it ends)")
        half = spec["size"] / 2
        for p in (item["from"], item["to"], *item["via"]):
            if max(abs(a - c) for a, c in zip(p, spec["center"])) > half:
                raise OpError(f"{label}: {p} lies outside the ground, which reaches {half:g} m from {spec['center']}")
        if sum(math.dist(a, b) for a, b in zip([item["from"], *item["via"]], [*item["via"], item["to"]])) < 2 * item["width"]:
            raise OpError(f"{label} is too short: make it at least twice as long as it is wide")
        if item["room"] and item["through"]:
            raise OpError(f"{label}: a room lies at the end of a cave, and with through there is no end")
        face = C.cell(spec)
        if item["width"] < 2.5 * face:
            raise OpError(f"{label} is {item['width']:g} m wide and the faces of the ground are {face:.2g} m; make it at least {2.5 * face:.1f} m wide, or raise resolution")

    def lay(self, spec):
        return C.lay(spec)

    def stamp(self, spec):
        return [spec["caves"]]

    def keep_off(self, spec, x, y, wide, kind=None, tall=0.0):
        ok = np.ones(len(x), bool)
        for q in C.found(spec).values():
            for face, way in q["mouths"]:
                k = q["s"] <= face + 2 if way > 0 else q["s"] >= face - 2
                need = C.flat(spec, q["c"]) + np.broadcast_to(wide, x.shape)
                d, at = M.to_line(x, y, q["line"][k], q["s"][k], float(need.max(initial=0)) + 0.1)
                over = (at - face) * way  # past the mouth it is the hill again, but a tree's foot needs earth
                ok &= (d > need) | (over > 0.3 + np.minimum(np.broadcast_to(wide, x.shape), 1.5))
        return ok

    def home(self, spec, ident):
        own = ident.split(".")[0]
        return own if any(own == c["id"] for c in spec["caves"]) else None

    def parts(self, spec):
        out = []
        for q in C.found(spec).values():
            if q["mouths"]:
                c = q["c"]
                out.append((f"{c['id']}.rock", M.digest("cave", C.VERSION, c), None, f"{c['id']} rock"))
        return out

    def look(self, p, old, held, clash):
        """After the ground is known, with what was sculpted: whether each cave has a place, and the rock that fits the ground there."""
        p.openings = {}
        o = E._find(p.wid).get("ground", [None])[0]
        if p.spec["caves"] and o is not None and o.type == "MESH" and o.data.attributes.get(MARK) is not None and not _ours(p, o):
            raise OpError(f"the ground already has an attribute named {MARK}, which is not ours, and a cave needs that name; rename it first")
        ways, slid = C.found(p.spec), _slid(p) if p.spec["caves"] else None
        for n, q in enumerate(ways.values()):
            c, ident = q["c"], f"cave:{q['c']['id']}"
            if "why" in q:
                why = q["why"]
                if "wet" in why:
                    clash(ident, "mouth_in_water", f"the way into {c['id']} would lie in the water or on its bank at {_at(why['wet'])}", ["allow"], [c["id"]], at=why["wet"])
                elif "sharp" in why:
                    clash(ident, "sharp_turn", f"{c['id']} has no room to turn at {_at(why['sharp'])}: {c['width']:g} m wide it would run into itself there. Move that place or the next one further away, or make it narrower", ["allow"], [c["id"]], at=why["sharp"])
                elif "steep" in why:
                    clash(ident, "too_steep", f"{c['id']} would climb {why['steep']:.0%} between its two mouths, and more than {C.STEEP:.0%} cannot be walked. Start or end it at another height, or make it longer with via", ["allow"], [c["id"]], at=why["at"])
                else:
                    clash(ident, "no_hillside", f"{c['id']} finds no hillside to go into: along its way the ground is at best {why['low']:g} m too low, at {_at(why['at'])}. Start at the foot of a steeper or higher hill, or make it lower", ["allow"], [c["id"]], at=why["at"], short_by_m=why["low"])
                continue
            for d, v in q["past"]:
                p.notes.append(f"{c['id']} makes its turn wider and passes {d:.1f} m from {_at(v)}, so that its walls do not fold over")
            part = next((x for x in p.parts if x.id == f"{c['id']}.rock"), None)
            over, where = C.cover(q, p.land)
            if over < C.SHELL * 0.5:
                clash(f"{ident}:roof", "thin_roof", f"{c['id']} would break through the ground at {_at(where)}: " + (f"only {over:.1f} m of rock would be left above it" if over > 0 else f"its roof would stand {-over:.1f} m above the ground"), ["allow"], [c["id"]], at=where, short_by_m=round(C.SHELL - over, 2))
            for name in C.built_on(p.spec, q):
                clash(f"{ident}:{name}", "building_in_way", f"the level ground in front of {c['id']} would be dug where {name} stands. Move one of them", ["allow"], [c["id"], name], at=[round(float(v), 2) for v in q["line"][0 if q["mouths"][0][1] > 0 else -1]])
            for r in list(ways.values())[:n]:
                hit = r["mouths"] and C.meet(q, r)
                if hit:
                    clash(f"{ident}:{r['c']['id']}", "caves_meet", f"{c['id']} would run into {r['c']['id']} at {_at(hit)}; two caves cannot be joined yet", ["allow"], [c["id"], r["c"]["id"]], at=hit)
            part.split = "its mouth will not meet the ground where that changes"
            holes = [C.opening(p.spec, q, m, p.land, slid) for m in q["mouths"]]
            if any(h[1] is None for h in holes):
                raise OpError(f"caves[{c['id']}]: the ground could not be opened cleanly there; move its mouth a little or raise resolution")
            p.openings[c["id"]] = np.concatenate([h[0] for h in holes])
            part.key = M.digest(part.key, *(np.round(h[2], 5) for h in holes), np.round(q["z"], 5), np.round(q["line"], 5), q["ends"], p.spec["season"], p.spec["seed"], *M.palette(p.spec))
            part.make = lambda q=q: _rock(p.spec, q, p.land, _colours(p.spec, p.land), slid)

    def marks(self, p, there):
        """The ground is opened as a last step, so say it beforehand. What was shut by hand stays shut until the mouths change."""
        p.mouths = np.unique(np.concatenate([*p.openings.values(), []])).astype(np.int64)
        o = there.get("ground", [None])[0]
        if o is None or o.type != "MESH":
            return [("ground", "openings")]
        shown = any(m.type == "NODES" and m.node_group is not None and m.node_group == _group_of(p) for m in o.modifiers)
        was = _read(o.data)
        if not len(p.mouths):
            p.mouths = p.mouths if _ours(p, o) and (was is not None or shown or OPENED in o.data) else None
        elif not {"ground", ("ground", "shape")} & set(p.force) and "new mesh" not in p.update.get("ground", []):
            whole = shown and was is not None and np.array_equal(np.flatnonzero(was), p.mouths)
            if o.data.get(OPENED) == _sum(p.mouths) if OPENED in o.data else whole:
                if not whole:
                    p.notes.append("the mouths of the caves were shut by hand (the Cave mouths modifier on the ground, or its mark) and stay shut; world_own reset ground opens them again, and lets go of what was sculpted")
                p.mouths = None
        return [("ground", "openings")] if p.mouths is not None else []

    def finish(self, p, there):
        o = there.get("ground", [None])[0]
        if getattr(p, "mouths", None) is not None and o is not None and o.type == "MESH":
            _open(p, o, p.mouths)

    def state(self, spec):
        rows = []
        for c in spec["caves"]:
            q = C.found(spec)[c["id"]]
            if not q["mouths"]:
                rows.append({"id": c["id"], "way": None})
                continue
            a, b = q["ends"]
            at = np.linspace(a, b, 13)
            way = np.column_stack([np.interp(at, q["s"], v) for v in (*q["line"].T, q["z"])])
            land = _fine(spec)
            rows.append({"id": c["id"], "length_m": round(b - a, 1), "rock_above_m": round(C.cover(q, land)[0], 2),
                         "mouths": [{"at": [round(float(np.interp(f, q["s"], v)), 2) for v in (*q["line"].T, q["z"])]} for f, _w in q["mouths"]],
                         "way": np.round(way, 2).tolist()})
        return rows


def _slid(p):
    """How far each point of the ground was pulled sideways by hand, or None. The land itself only knows heights."""
    o = E._find(p.wid).get("ground", [None])[0]
    n = p.spec["resolution"]
    if o is None or o.type != "MESH" or len(o.data.vertices) != n * n or p.land_was is None or (p.land_was.x0, p.land_was.y0, p.land_was.cell) != (p.land.x0, p.land.y0, p.land.cell):
        return None
    x, y = E._axes(p.spec)
    off = E._rest(o.data).reshape(-1, 3)[:, :2].astype(float) - (np.column_stack([x.ravel(), y.ravel()]) - p.spec["center"])
    return off if np.abs(off).max() > 1e-4 else None


def _fine(spec):
    x, y = E._axes(spec)
    m = E._once(M.land_key(spec), lambda: M.land_grid(spec, x, y))
    return E.Land(spec, m["z"], m["shore"], m["path"])


def _at(p):
    return f"({p[0]:.1f}, {p[1]:.1f})"


def _colours(spec, land):
    """The colour of the ground at any place, so that the rock can start with it."""
    x, y = E._axes(spec)
    c = E._once(M.digest("colour", M.VERSION, spec["seed"], spec["season"], spec["center"], land.z, land.shore, land.path, *M.palette(spec)),
                lambda: {"c": M.ground_colour(spec, x, y, land.z, land.shore, land.path, land.slope)})["c"].reshape(land.n, land.n, 3)
    return lambda u, v: np.stack([land.at(c[..., k], u, v) for k in range(3)], -1)


def _rock(spec, q, land, colour, slid=None):
    got = C.build(spec, q, land, slid)
    at = np.round(got["at"], 3)
    co = got["co"]
    n = len(got["sizes"])
    first = np.r_[0, np.cumsum(got["sizes"])[:-1]]
    p = co[got["loops"]]
    up = np.cross(p[first + 1] - p[first], p[first + 2] - p[first])
    up /= np.maximum(np.linalg.norm(up, axis=1), 1e-12)[:, None]
    face = np.zeros(len(co))
    np.add.at(face, got["loops"], np.repeat(up[:, 2], got["sizes"]))
    lies = face / np.maximum(np.bincount(got["loops"], minlength=len(co)), 1)
    dirt, stone = np.array([0.15, 0.115, 0.08]), np.array([0.22, 0.18, 0.14])
    edge = co[got["rim"] == 1]
    bare = land.at(land.slope, edge[:, 0], edge[:, 1]) > 40
    if bare.any():  # the rock is what the bare earth beside it is made of
        stone = np.median(colour(edge[bare, 0], edge[bare, 1]), axis=0)
    wave = co[:, 2] / (0.16 * max(q["c"]["width"], 1.0)) + 1.5 * M.noise(co[:, 0] * 0.12, co[:, 1] * 0.12, M.stream_key(spec["seed"], "strata"))
    band = 0.5 + 0.5 * M.noise(wave * 2.0, np.full(len(co), 0.5), M.stream_key(spec["seed"], q["c"]["id"], "band"))
    flat = M.smooth(0.55, 0.85, lies)[:, None]
    tint = stone * (0.6 + 0.8 * band[:, None]) * (1 - flat) + dirt * flat
    rim = got["rim"][:, None]
    tint = tint * (1 - rim) + colour(co[:, 0], co[:, 1]) * rim
    return {"co": (co - at).astype(np.float32), "loops": got["loops"].astype(np.int32), "sizes": got["sizes"].astype(np.int32), "slot": np.zeros(n, np.int32), "tint": tint.astype(np.float32), "by": "vertex",
            "mats": ["rock"], "smooth": True, "at": at.tolist()}


# ---------------------------------------------------------------- opening the ground

def _group_of(p):
    """What hides the marked faces, or None when no cave of this world ever opened the ground."""
    return next((g for g in bpy.data.node_groups if g.get(E.TAG) == f"{p.wid}/openings"), None)


def _ours(p, o):
    """Whether a mark on the ground is that of a cave. The group is gone from a saved file if the modifier was taken off."""
    return OPENED in o.data or _group_of(p) is not None


def _sum(want):
    return M.digest(want.tolist())


def _read(me):
    a = me.attributes.get(MARK)
    if a is None:
        return None
    v = np.empty(len(me.polygons), bool)
    a.data.foreach_get("value", v)
    return v


def _open(p, o, want):
    """Mark the faces across the mouths and hide them. The mesh keeps every point, so what was sculpted and painted stays."""
    me, was, sum_ = o.data, _read(o.data), o.data.get(OPENED)
    group = _group_of(p)

    def back():
        _write(me, was)
        _note(me, sum_)
    p.back.append(back)
    if not len(want):
        _write(me, None)
        _note(me, None)
        if group is not None:
            def shut():  # without the mark it hides nothing, so it can wait until the change holds
                for m in [m for m in o.modifiers if m.type == "NODES" and m.node_group is not None and m.node_group == group]:
                    o.modifiers.remove(m)
                bpy.data.node_groups.remove(group)
            p.last.append(shut)
        return
    now = np.zeros(len(me.polygons), bool)
    now[want] = True
    _write(me, now)
    _note(me, _sum(want))
    group = group or _group(p, f"{p.wid}/openings")
    if not any(m.type == "NODES" and m.node_group == group for m in o.modifiers):
        m = o.modifiers.new("Cave mouths", "NODES")
        m.node_group = group
        o.modifiers.move(len(o.modifiers) - 1, 0)
        p.back.append(lambda: o.modifiers.remove(m))


def _note(me, sum_):
    if sum_ is not None:
        me[OPENED] = sum_
    elif OPENED in me:
        del me[OPENED]


def _write(me, value):
    a = me.attributes.get(MARK)
    if value is None:
        if a is not None:
            me.attributes.remove(a)
    else:
        a = a or me.attributes.new(MARK, "BOOLEAN", "FACE")
        a.data.foreach_set("value", value)
    me.update()


def _group(p, tag):
    nt = bpy.data.node_groups.new(f"{p.world} openings"[:63], "GeometryNodeTree")
    nt[E.TAG] = tag
    p.born.append(("node_groups", nt))
    nt.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    nt.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    i, o = nt.nodes.new("NodeGroupInput"), nt.nodes.new("NodeGroupOutput")
    mark = nt.nodes.new("GeometryNodeInputNamedAttribute")
    mark.data_type = "BOOLEAN"
    mark.inputs["Name"].default_value = MARK
    cut = nt.nodes.new("GeometryNodeDeleteGeometry")
    cut.domain = "FACE"
    nt.links.new(i.outputs[0], cut.inputs["Geometry"])
    nt.links.new(mark.outputs["Attribute"], cut.inputs["Selection"])
    nt.links.new(cut.outputs[0], o.inputs[0])
    for k, node in enumerate((i, mark, cut, o)):
        node.location = (k * 200, -120 * (node is mark))
    return nt


def _rock_look(m):
    """Layered rock: bands from the mesh, grain and cracks from noise, rougher where it is broken."""
    nt, bsdf = W._nodes(m)
    at = W._node(nt, "ShaderNodeNewGeometry").outputs["Position"]
    n = W._node(nt, "ShaderNodeTexNoise", {"Vector": at, "Scale": 2.2, "Detail": 10.0, "Roughness": 0.68}).outputs[0]
    flat = W._node(nt, "ShaderNodeMapping", {"Vector": at, "Scale": (0.5, 0.5, 2.6)}).outputs[0]
    layers = W._node(nt, "ShaderNodeTexNoise", {"Vector": flat, "Scale": 1.0, "Detail": 6.0, "Roughness": 0.6}).outputs[0]
    both = W._math(nt, "ADD", W._math(nt, "MULTIPLY", n, 0.85), W._math(nt, "MULTIPLY", layers, 0.35))
    W._colour_times(nt, bsdf, "tint", W._node(nt, "ShaderNodeMapRange", {"Value": both, "From Min": 0.35, "From Max": 0.85, "To Min": 0.4, "To Max": 1.6}).outputs[0])
    bsdf.inputs["Roughness"].default_value = 0.9
    bump = W._node(nt, "ShaderNodeBump", {"Height": both, "Strength": 0.8, "Distance": 0.2})
    nt.links.new(bump.outputs[0], bsdf.inputs["Normal"])


E.MATERIALS["rock"] = _rock_look
CAVES = _Caves()
M.join("caves", CAVES)
